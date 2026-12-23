# Read ARCHITECTURE.md before making changes.
"""Build item popup payloads from listings, catalog rows, and PoE2 poedb pages."""
import html
import re
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from app.services import store
from app.services.http_client import HttpError, USER_AGENT, request_json
from app.services.ignore import infer_category
from app.services.listings import (
    TRADE_FETCH,
    _live_listing,
    listing_needs_details,
)
from app.services.matcher import normalize_name
from app.services.scan_job import scan_running

POEDB_BASE = 'https://poe2db.tw/us/'
POEDB_CACHE = 'poedb.json'
POEDB_TIMEOUT = 8
GENERAL_POEDB_SLUGS = {
    '', 'currency', 'items', 'item', 'gems', 'gem', 'uniques', 'unique',
    'waystones', 'tablets', 'flasks', 'jewels', 'equipment', 'weapons',
    'armour', 'armor', 'accessories', 'maps', 'fragments',
}
DETAIL_KEYS = (
    'properties', 'additional_properties', 'requirements', 'implicit_mods',
    'explicit_mods', 'enchant_mods', 'crafted_mods', 'fractured_mods',
    'desecrated_mods', 'rune_mods', 'utility_mods', 'flavour_text',
    'descr_text', 'sec_descr_text', 'sockets', 'gem_tabs', 'granted_skills', 'max_stack',
    'inventory_w', 'inventory_h', 'duplicated', 'split', 'unidentified_tier',
    'detail_ready',
)
MOD_GROUPS = (
    ('enchant_mods', 'Enchant'),
    ('implicit_mods', 'Implicit'),
    ('rune_mods', 'Rune'),
    ('fractured_mods', 'Fractured'),
    ('explicit_mods', 'Explicit'),
    ('crafted_mods', 'Crafted'),
    ('desecrated_mods', 'Desecrated'),
    ('utility_mods', 'Utility'),
)
CURRENCY_HINTS = (
    'currency', 'omen', 'rune', 'soul core', 'idol', 'essence', 'catalyst',
    'distilled', 'liquid', 'emotion', 'breach', 'expedition', 'ritual',
    'delirium', 'verisium', 'forgermark', 'uncut',
)


class _TextExtractor(HTMLParser):
    """Collect visible text from a poedb HTML page."""

    def __init__(self):
        super().__init__()
        self.parts = []
        self._skip = 0
        self.title = ''
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'noscript'):
            self._skip += 1
        if tag == 'title':
            self._in_title = True
        if tag in ('p', 'div', 'br', 'li', 'h1', 'h2', 'h3', 'tr', 'section'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript') and self._skip:
            self._skip -= 1
        if tag == 'title':
            self._in_title = False
        if tag in ('p', 'div', 'li', 'h1', 'h2', 'h3', 'tr'):
            self.parts.append('\n')

    def handle_data(self, data):
        if self._skip:
            return
        text = data.strip()
        if not text:
            return
        if self._in_title:
            self.title += text
        self.parts.append(text + ' ')

    def text(self):
        raw = html.unescape(''.join(self.parts))
        lines = [' '.join(line.split()) for line in raw.splitlines()]
        return [line for line in lines if line]


def resolve_listing_item(source, item):
    """Return the stored listing for a popup or price-check click, fetching details if needed."""
    resolved = _resolve_item(source, dict(item or {}))
    return _maybe_enrich_listing(resolved)


def build_item_popup(source, item):
    """Return a popup payload for one clicked stash, snapshot, prices, or unpriced row."""
    source = str(source or '').strip().lower() or 'stash'
    clicked = dict(item or {})
    if not clicked:
        raise ValueError('Item is required')
    members = clicked.get('members') if isinstance(clicked.get('members'), list) else []
    members = [dict(member) for member in members if isinstance(member, dict)]
    if len(members) > 1:
        unique_group = _rarity_key(clicked) == 'unique' or any(_rarity_key(member) == 'unique' for member in members)
        if unique_group:
            try:
                active = int(clicked.get('variant_index') or 0)
            except (TypeError, ValueError):
                active = 0
            active = max(0, min(active, len(members) - 1))
            variants = []
            for index, member in enumerate(members):
                clean = dict(member)
                clean.pop('members', None)
                popup = _build_single_popup(source, clean, enrich=(index == active))
                popup['variant_label'] = _variant_label(clean, index, len(members))
                variants.append(popup)
            payload = dict(variants[active])
            payload['variants'] = variants
            payload['combined_count'] = len(variants)
            payload['variant_index'] = active
            return payload
        first = dict(members[0])
        first.pop('members', None)
        if clicked.get('stack') not in (None, ''):
            first['stack'] = clicked.get('stack')
        popup = _build_single_popup(source, first)
        if clicked.get('stack') not in (None, ''):
            popup.setdefault('main', {})['stack'] = str(clicked.get('stack'))
        return popup
    return _build_single_popup(source, clicked)


def _variant_label(member, index, total):
    """Return a short tab label for one combined unique."""
    listed = str(member.get('listed_price') or '').strip()
    tab = str(member.get('tab') or '').strip()
    parts = [str(index + 1)]
    if tab:
        parts.append(tab)
    if listed:
        parts.append(listed)
    label = ' · '.join(parts)
    return label if total > 1 else str(index + 1)


def _build_single_popup(source, item, enrich=True):
    """Return a popup payload for one listing."""
    clicked = dict(item or {})
    if not clicked:
        raise ValueError('Item is required')
    resolved = _resolve_item(source, clicked)
    if enrich:
        resolved = _maybe_enrich_listing(resolved)
    poedb = _lookup_poedb(resolved)
    layout = _layout_for(resolved)
    if layout == 'generic' and _poedb_looks_like_gear(poedb):
        layout = 'equipment'
    card_names = poedb.get('card_names') or []
    if not resolved.get('rarity') and (
        poedb.get('flavour')
        or (resolved.get('name') and card_names and normalize_name(card_names[0]) == normalize_name(resolved.get('name')))
    ):
        resolved['rarity'] = 'Unique'
    if not resolved.get('granted_skills'):
        fallback_skills = _poedb_granted_skills(poedb)
        if fallback_skills:
            resolved['granted_skills'] = fallback_skills
    popup = {
        'source': source,
        'layout': layout,
        'rarity': _rarity_key(resolved),
        'title': _title_for(resolved, layout),
        'subtitle': _subtitle_for(resolved, layout),
        'icon': resolved.get('icon') or '',
        'flags': _flags_for(resolved),
        'main': _main_for(layout, resolved, poedb),
        'details': _details_for(layout, resolved, poedb),
        'poedb_url': poedb.get('url') if poedb.get('ok') else '',
        'poedb_label': 'poedb info',
        'needs_details': _popup_needs_details(resolved),
        'price_check': {
            'filters': _price_check_filters(resolved),
        },
    }
    return popup


def _resolve_item(source, clicked):
    listing = _find_listing(clicked)
    catalog = _find_catalog(clicked)
    merged = {}
    if catalog:
        merged.update({
            'name': catalog.get('name'),
            'display_name': catalog.get('name'),
            'base_type': catalog.get('base_type') or catalog.get('name'),
            'type_line': catalog.get('base_type') or catalog.get('name'),
            'match_name': catalog.get('name'),
            'category': catalog.get('category'),
            'category_label': catalog.get('category_label'),
            'icon': catalog.get('icon'),
            'variant': catalog.get('variant'),
            'corrupted': catalog.get('corrupted'),
            'scraped_divine': catalog.get('scraped_divine'),
            'override_divine': catalog.get('override_divine'),
            'effective_divine': catalog.get('effective_divine'),
            'key': catalog.get('key'),
        })
    if listing:
        merged.update(listing)
    merged.update({key: value for key, value in clicked.items() if value not in (None, '', [], {})})
    if listing:
        _copy_listing_details(merged, listing)
        for key in ('id', 'tab', 'x', 'y', 'note', 'indexed', 'listed_price', 'listed_amount', 'listed_currency'):
            if listing.get(key) not in (None, ''):
                merged[key] = listing.get(key)
    if not merged.get('display_name'):
        merged['display_name'] = merged.get('name') or merged.get('type_line') or merged.get('base_type') or 'Unknown item'
    if not merged.get('match_name'):
        merged['match_name'] = merged.get('name') or merged.get('type_line') or merged.get('display_name')
    if not merged.get('category'):
        merged['category'] = infer_category(merged)
    if source == 'prices' and catalog:
        merged['catalog'] = True
    return merged


def _find_listing(clicked):
    listings = store.load_listings().get('items') or []
    matched = store.load_matched()
    rows = list(matched.get('priced') or []) + list(matched.get('unpriced') or [])
    wanted_ids = {
        str(clicked.get('id') or ''),
        str(clicked.get('key') or ''),
    }
    wanted_ids.discard('')
    for row in rows + listings:
        row_id = str(row.get('id') or row.get('key') or '')
        if row_id and row_id in wanted_ids:
            listing = next((item for item in listings if str(item.get('id') or '') == str(row.get('id') or row_id)), None)
            merged = dict(listing or {})
            merged.update(row)
            _copy_listing_details(merged, listing)
            return merged
    name = normalize_name(clicked.get('display_name') or clicked.get('name') or clicked.get('match_name'))
    tab = str(clicked.get('tab') or '')
    if not name:
        return None
    matches = []
    for row in rows + listings:
        row_name = normalize_name(row.get('display_name') or row.get('name') or row.get('match_name'))
        if row_name != name:
            continue
        if tab and str(row.get('tab') or '') not in ('', tab):
            continue
        matches.append(row)
    found = None
    if len(matches) == 1:
        found = dict(matches[0])
    elif matches and tab:
        found = dict(matches[0])
    if not found:
        return None
    listing = next((item for item in listings if str(item.get('id') or '') == str(found.get('id') or found.get('key') or '')), None)
    _copy_listing_details(found, listing)
    return found


def _copy_listing_details(target, listing):
    """Keep stored popup fields from the listing fetch, including empty lists."""
    if not target or not listing:
        return target
    for key in DETAIL_KEYS:
        if key in listing:
            target[key] = listing.get(key)
    return target


def _find_catalog(clicked):
    from app.services.matcher import catalog_rows
    rows = (catalog_rows().get('rows') or [])
    key = str(clicked.get('key') or '')
    if key:
        for row in rows:
            if str(row.get('key') or '') == key:
                return row
    names = {
        normalize_name(clicked.get('name')),
        normalize_name(clicked.get('display_name')),
        normalize_name(clicked.get('match_name')),
        normalize_name(clicked.get('ninja_name')),
    }
    names.discard('')
    base_names = {
        normalize_name(clicked.get('base_type')),
        normalize_name(clicked.get('type_line')),
    }
    base_names.discard('')
    for row in rows:
        row_name = normalize_name(row.get('name'))
        row_base = normalize_name(row.get('base_type'))
        if row_name and row_name in names:
            if clicked.get('variant') and row.get('variant') and clicked.get('variant') != row.get('variant'):
                continue
            return row
        if row_name and row_name in base_names and row_name == row_base:
            return row
    return None


def _listing_fetch_id(item):
    """Return a trade listing id, ignoring catalog keys and other non-listing ids."""
    item_id = str((item or {}).get('id') or '').strip()
    if re.fullmatch(r'[0-9a-fA-F]{64}', item_id):
        return item_id
    return ''


def _maybe_enrich_listing(item):
    if not _listing_fetch_id(item) or not listing_needs_details(item):
        return item
    if not _needs_listing_details(item):
        return item
    if scan_running():
        return item
    try:
        enriched = _fetch_listing_details(item)
    except (HttpError, ValueError, OSError):
        return item
    if not enriched:
        return item
    _store_enriched_listing(enriched)
    merged = dict(item)
    merged.update(enriched)
    return merged


def _needs_listing_details(item):
    layout = _layout_for(item)
    return layout in ('equipment', 'gem', 'waystone', 'tablet', 'flask', 'jewel', 'generic')


def _popup_needs_details(item):
    """Return True when this listing still needs a fetch before its popup is complete."""
    if not _listing_fetch_id(item) or not listing_needs_details(item):
        return False
    return _needs_listing_details(item)


def _fetch_listing_details(item):
    item_id = _listing_fetch_id(item)
    if not item_id:
        return None
    data = request_json(TRADE_FETCH + item_id, retries=1, timeout=30)
    rows = data.get('result') or []
    row = rows[0] if rows else None
    live = _live_listing(row)
    if not live:
        return None
    merged = dict(item)
    merged.update(live)
    if item.get('tab') and not live.get('tab'):
        merged['tab'] = item.get('tab')
    return merged


def _store_enriched_listing(enriched):
    listings = store.load_listings()
    items = list(listings.get('items') or [])
    item_id = str(enriched.get('id') or '')
    changed = False
    for index, row in enumerate(items):
        if str(row.get('id') or '') != item_id:
            continue
        merged = dict(row)
        merged.update(enriched)
        items[index] = merged
        changed = True
        break
    if changed:
        listings['items'] = items
        store.save_listings(listings)
    matched = store.load_matched()
    matched_changed = False
    for bucket in ('priced', 'unpriced'):
        rows = list(matched.get(bucket) or [])
        for index, row in enumerate(rows):
            if str(row.get('id') or row.get('key') or '') != item_id:
                continue
            merged = dict(row)
            for key in DETAIL_KEYS:
                if key == 'granted_skills':
                    if 'granted_skills' in enriched:
                        merged[key] = enriched.get(key) or []
                    continue
                if enriched.get(key) not in (None, '', [], {}):
                    merged[key] = enriched.get(key)
            for key in (
                'name', 'type_line', 'base_type', 'display_name', 'rarity', 'ilvl',
                'quality', 'gem_level', 'gem_sockets', 'req_level', 'map_tier',
                'category', 'identified', 'corrupted', 'fractured', 'mirrored',
                'sanctified', 'foil', 'icon',
            ):
                if enriched.get(key) not in (None, ''):
                    merged[key] = enriched.get(key)
            rows[index] = merged
            matched_changed = True
        matched[bucket] = rows
    if matched_changed:
        store.save_matched(matched)


def _layout_for(item):
    category = str(item.get('category') or infer_category(item) or '').lower()
    hay = ' '.join([
        str(item.get('display_name') or ''),
        str(item.get('type_line') or ''),
        str(item.get('base_type') or ''),
        str(item.get('name') or ''),
        category,
        str(item.get('category_label') or ''),
    ]).lower()
    frame = _as_int(item.get('frame_type'))
    if category.startswith('gem') or frame == 4 or 'uncut ' in hay and ' gem' in hay:
        return 'gem'
    if 'waystone' in hay or category == 'map.waystone':
        return 'waystone'
    if 'tablet' in hay or category == 'map.tablet':
        return 'tablet'
    if category.startswith('flask') or 'charm' in hay or 'flask' in hay:
        return 'flask'
    if category.startswith('jewel') or hay.endswith(' jewel') or ' jewel' in hay:
        return 'jewel'
    if (
        category.startswith('currency')
        or category.startswith('map.fragment')
        or frame == 5
        or _hay_has_currency_hint(hay)
    ):
        if _has_mods(item) and not category.startswith('currency'):
            return 'equipment'
        return 'currency'
    if item.get('catalog') and _rarity_key(item) == 'unique':
        return 'equipment'
    if item.get('catalog') and _catalog_looks_like_gear(item):
        return 'equipment'
    if item.get('catalog') and not _has_mods(item):
        return 'currency'
    if (
        category.startswith(('weapon', 'armour', 'accessory'))
        or _has_mods(item)
        or frame in (0, 1, 2, 3)
    ):
        return 'equipment'
    return 'generic'


GEAR_LABELS = (
    'amulet', 'belt', 'ring', 'helmet', 'gloves', 'boots', 'body armour',
    'body armor', 'shield', 'buckler', 'focus', 'quiver', 'jewel', 'flask',
    'charm', 'wand', 'staff', 'bow', 'crossbow', 'sword', 'axe', 'mace',
    'dagger', 'claw', 'spear', 'flail', 'sceptre', 'talisman', 'quarterstaff',
    'targe', 'relic', 'tablet', 'cuffs', 'bracers', 'mitts', 'wraps',
    'gauntlets',
)


def _is_granted_skill_line(line):
    """Return True when a mod line is a granted skill."""
    return bool(re.match(r'grants skill\b', str(line or '').strip(), re.I))


def _poedb_granted_skills(poedb):
    """Return granted skills listed on a poedb unique card when the listing has none."""
    skills = []
    for line in (poedb or {}).get('mods') or []:
        text = str(line or '').strip()
        if not _is_granted_skill_line(text):
            continue
        grant = text.split(':', 1)[-1].strip() if ':' in text else text
        match = re.match(r'level\s+(\d+)\s+(.+)$', grant, re.I)
        skills.append({
            'text': text,
            'name': match.group(2).strip() if match else grant,
            'level': int(match.group(1)) if match else None,
            'icon': '',
            'description': '',
            'gem_tabs': [],
        })
    return skills


def _hay_has_currency_hint(hay):
    """Return True when a currency word appears as its own term in the item text."""
    text = str(hay or '').lower()
    for hint in CURRENCY_HINTS:
        if re.search(r'(^|[^a-z])' + re.escape(hint) + r'([^a-z]|$)', text):
            return True
    return False


def _has_mods(item):
    return any(item.get(key) for key, _label in MOD_GROUPS)


def _catalog_looks_like_gear(item):
    hay = ' '.join([
        str(item.get('category') or ''),
        str(item.get('category_label') or ''),
        str(item.get('base_type') or ''),
    ]).lower()
    return any(label in hay for label in GEAR_LABELS)


def _poedb_looks_like_gear(poedb):
    if not poedb or not poedb.get('ok'):
        return False
    item_class = str(poedb.get('item_class') or '').lower()
    if item_class.startswith('stackable') or item_class in ('currency', 'gem', 'skill gem', 'support gem'):
        return False
    return bool(poedb.get('mods') or poedb.get('flavour') or item_class)


def _rarity_key(item):
    rarity = str(item.get('rarity') or '').strip().lower()
    if rarity:
        return rarity
    category = str(item.get('category') or item.get('category_label') or '').lower()
    if 'unique' in category:
        return 'unique'
    frame = _as_int(item.get('frame_type'))
    mapped = {0: 'normal', 1: 'magic', 2: 'rare', 3: 'unique', 4: 'gem', 5: 'currency'}.get(frame)
    if mapped:
        return mapped
    layout_hint = str(item.get('category') or '').lower()
    if layout_hint.startswith('gem'):
        return 'gem'
    if layout_hint.startswith('currency'):
        return 'currency'
    return 'normal'


def _title_for(item, layout):
    if layout == 'currency':
        return item.get('display_name') or item.get('name') or item.get('type_line') or 'Currency'
    name = (item.get('name') or '').strip()
    if name:
        return name
    return item.get('display_name') or item.get('type_line') or item.get('base_type') or 'Item'


def _subtitle_for(item, layout):
    type_line = (item.get('type_line') or item.get('base_type') or '').strip()
    title = _title_for(item, layout)
    if type_line and type_line != title:
        return type_line
    if layout == 'currency':
        return item.get('category_label') or _pretty_category(item.get('category')) or 'Currency'
    return ''


def _flags_for(item):
    flags = []
    if item.get('identified') is False:
        flags.append('Unidentified')
    if item.get('corrupted'):
        flags.append('Corrupted')
    if item.get('fractured'):
        flags.append('Fractured')
    if item.get('mirrored'):
        flags.append('Mirrored')
    if item.get('sanctified'):
        flags.append('Sanctified')
    if item.get('foil'):
        flags.append('Foil')
    if item.get('duplicated'):
        flags.append('Duplicated')
    if item.get('split'):
        flags.append('Split')
    return flags


def _main_for(layout, item, poedb):
    if layout == 'currency':
        return _currency_main(item, poedb)
    if layout == 'gem':
        return _gem_main(item, poedb)
    if layout == 'waystone':
        return _waystone_main(item, poedb)
    if layout == 'tablet':
        return _tablet_main(item, poedb)
    if layout == 'flask':
        return _flask_main(item, poedb)
    if layout == 'jewel':
        return _equipment_main(item, poedb, jewel=True)
    if layout == 'equipment':
        return _equipment_main(item, poedb)
    return _generic_main(item, poedb)


def _currency_main(item, poedb):
    description = item.get('descr_text') or poedb.get('description') or ''
    usage = item.get('sec_descr_text') or poedb.get('usage') or ''
    stack = item.get('stack')
    max_stack = item.get('max_stack') or poedb.get('max_stack')
    stack_text = ''
    if stack not in (None, ''):
        stack_text = str(stack)
        try:
            if max_stack not in (None, '') and int(stack) <= int(max_stack):
                stack_text = f'{stack} / {max_stack}'
        except (TypeError, ValueError):
            pass
    elif max_stack not in (None, ''):
        stack_text = f'1 / {max_stack}'
    return {
        'kind': 'currency',
        'stack': stack_text,
        'description': description or 'This item is used as a crafting or exchange material.',
        'usage': usage,
        'properties': _visible_properties(item, skip_quality=False),
        'prices': _price_lines(item),
    }


def _gem_main(item, poedb):
    return {
        'kind': 'gem',
        'level': item.get('gem_level'),
        'quality': item.get('quality'),
        'properties': _visible_properties(item),
        'requirements': _stat_lines(item.get('requirements')),
        'description': item.get('descr_text') or poedb.get('description') or '',
        'secondary': item.get('sec_descr_text') or poedb.get('usage') or '',
        'gem_tabs': item.get('gem_tabs') or [],
        'mods': _mod_sections(item),
        'granted_skills': item.get('granted_skills') or [],
        'prices': _price_lines(item),
    }


def _waystone_main(item, poedb):
    return {
        'kind': 'waystone',
        'tier': item.get('map_tier'),
        'item_level': item.get('ilvl'),
        'properties': _visible_properties(item),
        'mods': _mod_sections(item),
        'granted_skills': item.get('granted_skills') or [],
        'description': item.get('descr_text') or poedb.get('description') or '',
        'prices': _price_lines(item),
    }


def _tablet_main(item, poedb):
    main = _equipment_main(item, poedb)
    main['kind'] = 'tablet'
    main['description'] = item.get('descr_text') or poedb.get('description') or ''
    return main


def _flask_main(item, poedb):
    main = _equipment_main(item, poedb)
    main['kind'] = 'flask'
    main['description'] = item.get('descr_text') or poedb.get('description') or ''
    main['usage'] = item.get('sec_descr_text') or poedb.get('usage') or ''
    return main


def _equipment_main(item, poedb, jewel=False):
    mods = _mod_sections(item)
    if not mods and poedb.get('mods') and _rarity_key(item) == 'unique':
        lines = [line for line in poedb.get('mods') if not _is_granted_skill_line(line)]
        if lines:
            mods = [{'label': 'Unique', 'kind': 'explicit', 'lines': lines}]
    return {
        'kind': 'jewel' if jewel else 'equipment',
        'item_level': item.get('ilvl'),
        'quality': item.get('quality'),
        'properties': _visible_properties(item),
        'requirements': _stat_lines(item.get('requirements')),
        'mods': mods,
        'granted_skills': item.get('granted_skills') or [],
        'flavour': item.get('flavour_text') or poedb.get('flavour') or [],
        'sockets': item.get('sockets') or [],
        'prices': _price_lines(item),
        'unidentified': item.get('identified') is False,
    }


def _generic_main(item, poedb):
    return {
        'kind': 'generic',
        'item_level': item.get('ilvl'),
        'properties': _visible_properties(item),
        'requirements': _stat_lines(item.get('requirements')),
        'mods': _mod_sections(item),
        'granted_skills': item.get('granted_skills') or [],
        'description': item.get('descr_text') or poedb.get('description') or '',
        'usage': item.get('sec_descr_text') or poedb.get('usage') or '',
        'flavour': item.get('flavour_text') or poedb.get('flavour') or [],
        'prices': _price_lines(item),
    }


def _details_for(layout, item, poedb):
    used = _main_labels(layout)
    sections = []
    location = _detail_rows([
        ('Tab', item.get('tab')),
        ('Position', _slot_text(item)),
        ('Stack', item.get('stack') if layout != 'currency' else None),
        ('Inventory size', _size_text(item)),
    ])
    if location:
        sections.append({'title': 'Location', 'rows': location})
    market = _detail_rows([
        ('Listed price', item.get('listed_price')),
        ('Unit value', _divine_text(item.get('unit_divine'))),
        ('Total value', _divine_text(item.get('total_divine'))),
        ('Price source', item.get('price_source')),
        ('Catalog name', item.get('ninja_name')),
        ('Scraped value', _divine_text(item.get('scraped_divine'))),
        ('Override value', _divine_text(item.get('override_divine'))),
        ('Used value', _divine_text(item.get('effective_divine'))),
        ('Variant', item.get('variant')),
    ])
    if market:
        sections.append({'title': 'Market', 'rows': market})
    identity = _detail_rows([
        ('Listing id', item.get('id') or (None if item.get('catalog') else item.get('key'))),
        ('Catalog key', item.get('key') if item.get('catalog') and not item.get('id') else None),
        ('Name', item.get('display_name')),
        ('Base type', item.get('base_type') if 'base' not in used else None),
        ('Rarity', item.get('rarity')),
        ('Category', item.get('category_label') or _pretty_category(item.get('category'))),
        ('Identified', _yes_no(item.get('identified')) if item.get('identified') is not None else None),
        ('Item level', item.get('ilvl') if layout not in ('equipment', 'jewel', 'tablet', 'waystone') else None),
        ('Quality', _quality_text(item.get('quality')) if layout == 'currency' else None),
        ('Gem level', item.get('gem_level') if layout != 'gem' else None),
        ('Required level', item.get('req_level')),
        ('Waystone tier', item.get('map_tier') if layout != 'waystone' else None),
        ('Frame type', item.get('frame_type')),
        ('Indexed', item.get('indexed')),
        ('Note', item.get('note')),
    ])
    if identity:
        sections.append({'title': 'Identity', 'rows': identity})
    leftover_props = []
    if layout == 'currency':
        leftover_props = _stat_lines(item.get('properties')) + _stat_lines(item.get('additional_properties'))
    extra = _detail_rows([
        ('Sockets', _socket_text(item)),
        ('Max stack', item.get('max_stack') if layout != 'currency' else None),
        ('Poedb class', poedb.get('item_class')),
        ('Poedb drop level', poedb.get('drop_level')),
    ])
    extra_rows = extra + [{'label': row['label'], 'value': row['value']} for row in leftover_props]
    if extra_rows:
        sections.append({'title': 'More metadata', 'rows': extra_rows})
    return sections


def _price_check_filters(item):
    from app.services.price_check import price_check_filters
    return price_check_filters(item)


def _main_labels(layout):
    if layout in ('equipment', 'jewel', 'tablet', 'flask'):
        return {'base'}
    return set()


def _visible_properties(item, skip_quality=True):
    skip = {'level'} if item.get('gem_level') is not None else set()
    if skip_quality and item.get('quality') is not None:
        skip.add('quality')
    lines = []
    for row in _stat_lines(item.get('properties')) + _stat_lines(item.get('additional_properties')):
        label = (row.get('label') or '').lower()
        if any(token in label for token in skip):
            continue
        lines.append(row)
    return lines


def _stat_lines(rows):
    lines = []
    for row in rows or []:
        name = str(row.get('name') or '').strip()
        values = [str(value) for value in (row.get('values') or []) if str(value).strip()]
        mode = row.get('display_mode')
        if mode == 3 or (not name and values):
            text = ', '.join(values)
            label = ''
        elif name and values:
            text = ', '.join(values)
            label = name
        elif name:
            continue
        else:
            continue
        lines.append({'label': label, 'value': text, 'text': f'{label}: {text}' if label else text})
    return lines


def _mod_sections(item):
    sections = []
    for key, label in MOD_GROUPS:
        lines = [_readable_mod(line) for line in (item.get(key) or []) if str(line).strip()]
        if not lines:
            continue
        kind = 'implicit' if key in ('implicit_mods', 'enchant_mods', 'rune_mods') else 'explicit'
        if key == 'fractured_mods':
            kind = 'fractured'
        if key == 'crafted_mods':
            kind = 'crafted'
        if key == 'desecrated_mods':
            kind = 'desecrated'
        sections.append({'label': label, 'kind': kind, 'lines': lines})
    return sections


def _price_lines(item):
    rows = []
    if item.get('listed_price'):
        rows.append({'label': 'Listed', 'value': item.get('listed_price')})
    if item.get('effective_divine') is not None and item.get('catalog'):
        rows.append({'label': 'Used', 'value': _divine_text(item.get('effective_divine'))})
    elif item.get('unit_divine') is not None:
        rows.append({'label': 'Unit', 'value': _divine_text(item.get('unit_divine'))})
    return rows


def _detail_rows(pairs):
    rows = []
    for label, value in pairs:
        if value in (None, '', [], {}):
            continue
        rows.append({'label': label, 'value': str(value)})
    return rows


def _slot_text(item):
    if item.get('x') in (None, '') or item.get('y') in (None, ''):
        return ''
    return f"{item.get('x')}, {item.get('y')}"


def _size_text(item):
    if item.get('inventory_w') in (None, '') or item.get('inventory_h') in (None, ''):
        return ''
    return f"{item.get('inventory_w')} x {item.get('inventory_h')}"


def _socket_text(item):
    sockets = item.get('sockets') or []
    if sockets:
        return str(len(sockets))
    if item.get('gem_sockets') not in (None, ''):
        return str(item.get('gem_sockets'))
    return ''


def _divine_text(value):
    if value in (None, ''):
        return ''
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    digits = 3 if abs(number) < 0.1 else 1
    text = f'{number:.{digits}f}'.rstrip('0').rstrip('.')
    return f'{text} divine'


def _quality_text(value):
    if value in (None, ''):
        return ''
    return f'+{value}%' if not str(value).startswith('+') else str(value)


def _yes_no(value):
    return 'Yes' if value else 'No'


def _pretty_category(value):
    text = str(value or '').strip()
    if not text:
        return ''
    return text.replace('.', ' / ').replace('_', ' ')


def _readable_mod(value):
    text = str(value or '')
    text = re.sub(r'\[([^\]|]+)\|([^\]]+)\]', r'\2', text)
    text = re.sub(r'\[([^\]]+)\]', r'\1', text)
    return ' '.join(text.split())


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _lookup_poedb(item):
    cache = store.read_json(POEDB_CACHE, {})
    for name in _poedb_candidates(item):
        cached = cache.get(name)
        if isinstance(cached, dict) and cached.get('checked'):
            if cached.get('ok'):
                return cached
            continue
        found = _check_poedb_name(name)
        cache[name] = found
        store.write_json(POEDB_CACHE, cache)
        if found.get('ok'):
            return found
    return {'ok': False}


def _poedb_candidates(item):
    rarity = _rarity_key(item)
    layout = _layout_for(item)
    names = [
        item.get('name'),
        item.get('match_name'),
        item.get('ninja_name'),
    ]
    if layout in ('currency', 'gem'):
        names.extend([
            item.get('type_line'),
            item.get('base_type'),
            item.get('display_name'),
        ])
    else:
        names.extend([
            item.get('display_name') if rarity == 'unique' else None,
            item.get('type_line'),
            item.get('base_type'),
        ])
    cleaned = []
    seen = set()
    for name in names:
        text = str(name or '').strip()
        if not text:
            continue
        key = normalize_name(text)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
    return cleaned


def _check_poedb_name(name):
    slug = _poedb_slug(name)
    result = {
        'ok': False,
        'checked': True,
        'name': name,
        'url': '',
        'description': '',
        'usage': '',
        'mods': [],
        'flavour': [],
        'item_class': '',
        'drop_level': '',
        'max_stack': '',
    }
    if not slug or slug.lower() in GENERAL_POEDB_SLUGS:
        return result
    url = POEDB_BASE + slug
    page = _fetch_poedb(url)
    if not page:
        return result
    title = page.get('title') or ''
    html_text = page.get('html') or ''
    blob = (title + ' ' + html_text[:4000]).lower()
    if 'poe2db' not in blob and 'path of exile 2' not in blob:
        return result
    if 'page not found' in blob or 'search result' in blob:
        return result
    parsed = _parse_poedb_card(html_text, name)
    if not parsed.get('matched'):
        return result
    result.update(parsed)
    result['ok'] = True
    result['url'] = url
    result['title'] = title
    result.pop('matched', None)
    return result


def _poedb_slug(name):
    text = str(name or '').strip()
    text = text.replace('\u2019', "'")
    text = re.sub(r'\s+', ' ', text)
    text = text.replace(' ', '_')
    text = re.sub(r"[^A-Za-z0-9_\-']", '', text)
    return urllib.parse.quote(text, safe="_-'")


def _fetch_poedb(url):
    request = urllib.request.Request(url, headers={
        'User-Agent': USER_AGENT,
        'Accept': 'text/html,application/xhtml+xml',
    })
    try:
        with urllib.request.urlopen(request, timeout=POEDB_TIMEOUT) as response:
            if response.status != 200:
                return None
            raw = response.read()
            charset = response.headers.get_content_charset() or 'utf-8'
    except (urllib.error.URLError, TimeoutError, ValueError):
        return None
    try:
        html_text = raw.decode(charset, errors='replace')
    except LookupError:
        html_text = raw.decode('utf-8', errors='replace')
    title_match = re.search(r'<title[^>]*>(.*?)</title>', html_text, re.I | re.S)
    title = _strip_html(title_match.group(1) if title_match else '')
    return {'title': title, 'html': html_text}


def _parse_poedb_card(html_text, name):
    parsed = {
        'matched': False,
        'description': '',
        'usage': '',
        'mods': [],
        'flavour': [],
        'item_class': '',
        'drop_level': '',
        'max_stack': '',
        'card_names': [],
    }
    start = html_text.find('itemHeader')
    if start < 0:
        return parsed
    end = html_text.find('itemboximage', start)
    card = html_text[start:end if end > start else start + 12000]
    names = [_strip_html(block) for block in re.findall(r'<div class="itemName[^"]*"[^>]*>(.*?)</div>', card, re.S)]
    names = [text for text in names if text]
    parsed['card_names'] = names
    wanted = normalize_name(name)
    if not any(normalize_name(text) == wanted or normalize_name(text).startswith(wanted + ' ') or wanted.startswith(normalize_name(text) + ' ') for text in names):
        return parsed
    parsed['matched'] = True
    properties = [_strip_html(block) for block in re.findall(r'<div class="property">(.*?)</div>', card, re.S)]
    for prop in properties:
        lower = prop.lower()
        if lower.startswith('stack size:'):
            match = re.search(r'/\s*(\d+)', prop)
            if match:
                parsed['max_stack'] = match.group(1)
        elif not parsed['item_class'] and ':' not in prop:
            parsed['item_class'] = prop
    implicits = [_strip_html(block) for block in re.findall(r'<div class="implicitMod">(.*?)</div>', card, re.S)]
    explicits = []
    for block in re.findall(r'<div class="explicitMod">(.*?)</div>', card, re.S):
        if 'class="secondary' in block:
            continue
        text = _strip_html(block)
        if text:
            explicits.append(text)
    parsed['mods'] = [text for text in implicits + explicits if text][:16]
    gem_text = re.search(r'<div class="secDescrText">(.*?)</div>', card, re.S)
    if gem_text:
        parsed['description'] = _strip_html(gem_text.group(1))
    elif explicits and (parsed.get('item_class') or '').lower().startswith('stackable'):
        parsed['description'] = explicits[0]
        parsed['mods'] = []
    elif explicits and not implicits and len(explicits) == 1 and len(explicits[0]) > 40:
        parsed['description'] = explicits[0]
        parsed['mods'] = []
    usage = re.search(r'<div class="default fst-italic">(.*?)</div>', card, re.S)
    if usage:
        parsed['usage'] = _strip_html(usage.group(1))
    flavour = re.search(r'<div class="FlavourText">(.*?)</div>', card, re.S)
    if flavour:
        parsed['flavour'] = [line.strip() for line in _strip_html(flavour.group(1).replace('<br/>', '\n').replace('<br>', '\n')).split('\n') if line.strip()]
        if not parsed['flavour']:
            text = _strip_html(flavour.group(1))
            if text:
                parsed['flavour'] = [text]
    drop = re.search(r'DropLevel</[^>]+>\s*([^<]+)', html_text)
    if drop:
        parsed['drop_level'] = drop.group(1).strip()
    return parsed


def _strip_html(value):
    text = re.sub(r'<br\s*/?>', '\n', str(value or ''), flags=re.I)
    text = re.sub(r'<[^>]+>', '', text)
    text = html.unescape(text)
    return ' '.join(text.split())
