# Read ARCHITECTURE.md before making changes.
"""Ignore rules that drop high-volume listings from scans, updates, and snapshots."""
import re
import uuid

from app.services import store

UNCUT_GEM_LEVEL = re.compile(
    r'uncut\s+(?:skill|support|spirit)\s+gem\s*\(\s*level\s*(\d+)\s*\)',
    re.IGNORECASE,
)

ANY_CATEGORY = 'any'

CATEGORY_OPTIONS = [
    ('any', 'Any'),
    ('weapon', 'Any Weapon'),
    ('weapon.onemelee', 'Any One-Handed Melee Weapon'),
    ('weapon.unarmed', 'Unarmed'),
    ('weapon.claw', 'Claw'),
    ('weapon.dagger', 'Dagger'),
    ('weapon.onesword', 'One-Handed Sword'),
    ('weapon.oneaxe', 'One-Handed Axe'),
    ('weapon.onemace', 'One-Handed Mace'),
    ('weapon.spear', 'Spear'),
    ('weapon.flail', 'Flail'),
    ('weapon.twomelee', 'Any Two-Handed Melee Weapon'),
    ('weapon.twosword', 'Two-Handed Sword'),
    ('weapon.twoaxe', 'Two-Handed Axe'),
    ('weapon.twomace', 'Two-Handed Mace'),
    ('weapon.warstaff', 'Quarterstaff'),
    ('weapon.talisman', 'Talisman'),
    ('weapon.ranged', 'Any Ranged Weapon'),
    ('weapon.bow', 'Bow'),
    ('weapon.crossbow', 'Crossbow'),
    ('weapon.caster', 'Any Caster Weapon'),
    ('weapon.wand', 'Wand'),
    ('weapon.sceptre', 'Sceptre'),
    ('weapon.staff', 'Staff'),
    ('weapon.rod', 'Fishing Rod'),
    ('weapon.trap', 'Trap'),
    ('armour', 'Any Armour'),
    ('armour.helmet', 'Helmet'),
    ('armour.chest', 'Body Armour'),
    ('armour.gloves', 'Gloves'),
    ('armour.boots', 'Boots'),
    ('armour.quiver', 'Quiver'),
    ('armour.shield', 'Any Shield'),
    ('armour.towershield', 'Tower Shield'),
    ('armour.targe', 'Targe'),
    ('armour.crestshield', 'Crest Shield'),
    ('armour.focus', 'Focus'),
    ('armour.buckler', 'Buckler'),
    ('accessory', 'Any Accessory'),
    ('accessory.amulet', 'Amulet'),
    ('accessory.belt', 'Belt'),
    ('accessory.ring', 'Ring'),
    ('gem', 'Any Gem'),
    ('gem.activegem', 'Skill Gem'),
    ('gem.supportgem', 'Support Gem'),
    ('gem.metagem', 'Meta Gem'),
    ('jewel', 'Any Jewel'),
    ('flask', 'Any Flask'),
    ('flask.life', 'Life Flask'),
    ('flask.mana', 'Mana Flask'),
    ('flask.charm', 'Charm'),
    ('map', 'Any Endgame Item'),
    ('map.waystone', 'Waystone'),
    ('map.fragment', 'Map Fragment'),
    ('map.logbook', 'Logbook'),
    ('map.breachstone', 'Breachstone'),
    ('map.barya', 'Barya'),
    ('map.bosskey', 'Pinnacle Key'),
    ('map.ultimatum', 'Ultimatum Key'),
    ('map.tablet', 'Tablet'),
    ('card', 'Divination Card'),
    ('sanctum.relic', 'Relic'),
    ('currency', 'Any Currency'),
    ('currency.omen', 'Omen'),
    ('currency.socketable', 'Any Augment'),
    ('currency.rune', 'Rune'),
    ('currency.soulcore', 'Soul Core'),
    ('currency.idol', 'Idol'),
]

TOP_CATEGORIES = (
    'weapon', 'armour', 'accessory', 'gem', 'jewel', 'flask',
    'map', 'card', 'sanctum.relic', 'currency',
)

FILTER_SPECS = (
    {'id': 'rarity', 'label': 'Item Rarity', 'kind': 'option', 'options': [
        {'id': 'normal', 'text': 'Normal'},
        {'id': 'magic', 'text': 'Magic'},
        {'id': 'rare', 'text': 'Rare'},
        {'id': 'unique', 'text': 'Unique'},
        {'id': 'uniquefoil', 'text': 'Unique (Foil)'},
        {'id': 'nonunique', 'text': 'Any Non-Unique'},
    ]},
    {'id': 'name', 'label': 'Item Name', 'kind': 'text'},
    {'id': 'type', 'label': 'Base Type', 'kind': 'text'},
    {'id': 'ilvl', 'label': 'Item Level', 'kind': 'minmax'},
    {'id': 'quality', 'label': 'Item Quality', 'kind': 'minmax'},
    {'id': 'lvl', 'label': 'Level', 'kind': 'minmax'},
    {'id': 'gem_level', 'label': 'Gem Level', 'kind': 'minmax'},
    {'id': 'gem_sockets', 'label': 'Gem Sockets', 'kind': 'minmax'},
    {'id': 'stack_size', 'label': 'Stack Size', 'kind': 'minmax'},
    {'id': 'map_tier', 'label': 'Waystone Tier', 'kind': 'minmax'},
    {'id': 'identified', 'label': 'Identified', 'kind': 'option', 'options': [
        {'id': 'true', 'text': 'Yes'},
        {'id': 'false', 'text': 'No'},
    ]},
    {'id': 'corrupted', 'label': 'Corrupted', 'kind': 'option', 'options': [
        {'id': 'true', 'text': 'Yes'},
        {'id': 'false', 'text': 'No'},
    ]},
    {'id': 'fractured', 'label': 'Fractured', 'kind': 'option', 'options': [
        {'id': 'true', 'text': 'Yes'},
        {'id': 'false', 'text': 'No'},
    ]},
    {'id': 'mirrored', 'label': 'Mirrored', 'kind': 'option', 'options': [
        {'id': 'true', 'text': 'Yes'},
        {'id': 'false', 'text': 'No'},
    ]},
    {'id': 'sanctified', 'label': 'Sanctified', 'kind': 'option', 'options': [
        {'id': 'true', 'text': 'Yes'},
        {'id': 'false', 'text': 'No'},
    ]},
)

FILTER_IDS = {spec['id'] for spec in FILTER_SPECS}
CATEGORY_IDS = {row[0] for row in CATEGORY_OPTIONS}
CATEGORY_LABELS = dict(CATEGORY_OPTIONS)

TYPE_HINTS = (
    ('waystone', 'map.waystone'),
    ('tablet', 'map.tablet'),
    ('barya', 'map.barya'),
    ('inscribed ultimatum', 'map.ultimatum'),
    ('breachstone', 'map.breachstone'),
    ('logbook', 'map.logbook'),
    ('omen of ', 'currency.omen'),
    ('audience with the king', 'map.bosskey'),
    ('deadly fate', 'map.bosskey'),
    ('crisis fragment', 'map.fragment'),
    ('breach splinter', 'currency'),
    ('wombgift', 'currency'),
    ('scarlet hide', 'currency'),
    ('incurable hide', 'currency'),
    ('undying hide', 'currency'),
    ("'s saga", 'map.fragment'),
    ("'s crest of the", 'map.fragment'),
)

JEWEL_BASES = {
    'ruby', 'emerald', 'sapphire', 'diamond',
    'time-lost ruby', 'time-lost emerald', 'time-lost sapphire', 'time-lost diamond',
}

BASE_SUFFIX_HINTS = (
    ('quarterstaff', 'weapon.warstaff'),
    ('crossbow', 'weapon.crossbow'),
    ('tower shield', 'armour.towershield'),
    ('crest shield', 'armour.crestshield'),
    ('buckler', 'armour.buckler'),
    ('targe', 'armour.targe'),
    ('shield', 'armour.shield'),
    ('focus', 'armour.focus'),
    ('amulet', 'accessory.amulet'),
    ('belt', 'accessory.belt'),
    ('ring', 'accessory.ring'),
    ('charm', 'flask.charm'),
    ('talisman', 'weapon.talisman'),
    ('sceptre', 'weapon.sceptre'),
    ('wand', 'weapon.wand'),
    ('staff', 'weapon.staff'),
    ('bow', 'weapon.bow'),
    ('trap', 'weapon.trap'),
    ('spear', 'weapon.spear'),
    ('flail', 'weapon.flail'),
    ('dagger', 'weapon.dagger'),
    ('claw', 'weapon.claw'),
    ('longsword', 'weapon'),
    ('greatsword', 'weapon'),
    ('broadsword', 'weapon'),
    ('sword', 'weapon'),
    ('blade', 'weapon'),
    ('axe', 'weapon'),
    ('mace', 'weapon'),
    ('greathelm', 'armour.helmet'),
    ('helmet', 'armour.helmet'),
    ('helm', 'armour.helmet'),
    ('tiara', 'armour.helmet'),
    ('crown', 'armour.helmet'),
    ('mask', 'armour.helmet'),
    ('hood', 'armour.helmet'),
    ('circlet', 'armour.helmet'),
    ('boots', 'armour.boots'),
    ('shoes', 'armour.boots'),
    ('sabatons', 'armour.boots'),
    ('greaves', 'armour.boots'),
    ('slippers', 'armour.boots'),
    ('leggings', 'armour.boots'),
    ('gloves', 'armour.gloves'),
    ('mitts', 'armour.gloves'),
    ('wraps', 'armour.gloves'),
    ('gauntlets', 'armour.gloves'),
    ('cuirass', 'armour.chest'),
    ('vestments', 'armour.chest'),
    ('jacket', 'armour.chest'),
    ('mantle', 'armour.chest'),
    ('garb', 'armour.chest'),
    ('coat', 'armour.chest'),
    ('armour', 'armour.chest'),
    ('mail', 'armour.chest'),
    ('hide', 'armour.chest'),
    ('plate', 'armour.chest'),
    ('robe', 'armour.chest'),
    ('raiment', 'armour.chest'),
    ('regalia', 'armour.chest'),
    ('life flask', 'flask.life'),
    ('mana flask', 'flask.mana'),
    ('flask', 'flask'),
    ('quiver', 'armour.quiver'),
)


def filter_catalog():
    """Return the trade-site category and filter choices used by ignore rules."""
    cached = store.read_json('trade_filters.json', {})
    categories = []
    labels = dict(CATEGORY_LABELS)
    cached_categories = cached.get('category_options') or []
    if cached_categories:
        categories = [
            {'id': row.get('id') or ANY_CATEGORY, 'text': row.get('text') or labels.get(row.get('id'), row.get('id'))}
            for row in cached_categories
            if isinstance(row, dict)
        ]
    if not categories:
        categories = [{'id': key, 'text': text} for key, text in CATEGORY_OPTIONS]
    return {
        'categories': categories,
        'filters': [dict(spec) for spec in FILTER_SPECS],
    }


def load_rules():
    """Return the saved ignore rules from this browser's settings."""
    settings = store.load_settings()
    return normalize_rules(settings.get('ignore_rules'))


def normalize_rules(raw):
    """Clean ignore rules and drop empty or invalid entries."""
    rules = []
    seen = set()
    for row in raw or []:
        rule = normalize_rule(row)
        if not rule:
            continue
        key = _rule_key(rule)
        if key in seen:
            continue
        seen.add(key)
        rules.append(rule)
    return rules


def normalize_rule(raw):
    """Return one cleaned ignore rule, or None when it cannot be used."""
    if not isinstance(raw, dict):
        return None
    category = str(raw.get('category') or ANY_CATEGORY).strip() or ANY_CATEGORY
    if category not in CATEGORY_IDS:
        return None
    filters = {}
    source = raw.get('filters') if isinstance(raw.get('filters'), dict) else {}
    for key, value in source.items():
        if key not in FILTER_IDS:
            continue
        cleaned = _clean_filter(key, value)
        if cleaned is not None:
            filters[key] = cleaned
    if category == ANY_CATEGORY and not filters:
        return None
    rule_id = str(raw.get('id') or '').strip() or uuid.uuid4().hex
    return {'id': rule_id, 'category': category, 'filters': filters}


def item_ignored(item, rules=None):
    """Return whether a listing matches any ignore rule."""
    rules = load_rules() if rules is None else rules
    if not item or not rules:
        return False
    return any(rule_matches(item, rule) for rule in rules)


def rule_matches(item, rule):
    """Return whether one listing matches one ignore rule."""
    category = rule.get('category') or ANY_CATEGORY
    if category != ANY_CATEGORY and not _category_matches(item, category):
        return False
    filters = rule.get('filters') or {}
    for key, expected in filters.items():
        if not _filter_matches(item, key, expected):
            return False
    return True


def fully_ignored_categories(rules=None):
    """Return category ids ignored by a category-only rule."""
    rules = load_rules() if rules is None else rules
    ignored = set()
    for rule in rules:
        if rule.get('filters'):
            continue
        category = rule.get('category') or ANY_CATEGORY
        if category == ANY_CATEGORY:
            continue
        ignored.add(category)
        for child, _label in CATEGORY_OPTIONS:
            if child.startswith(category + '.'):
                ignored.add(child)
    return ignored


def search_categories(rules=None):
    """Return trade categories to search, or [None] for one mixed search."""
    ignored = fully_ignored_categories(rules)
    if not ignored:
        return [None]
    selected = []
    for top in TOP_CATEGORIES:
        if top in ignored:
            continue
        children = [key for key, _label in CATEGORY_OPTIONS if key.startswith(top + '.')]
        ignored_children = [key for key in children if key in ignored]
        if not ignored_children:
            selected.append(top)
            continue
        remaining_children = [key for key in children if key not in ignored]
        if top in ('map', 'gem', 'flask', 'weapon', 'armour', 'accessory'):
            selected.extend(remaining_children or [])
            continue
        selected.append(top)
    return selected or [None]


def strip_ignored_items(items, rules=None):
    """Return listings that are not covered by the current ignore rules."""
    rules = load_rules() if rules is None else rules
    kept = []
    removed = 0
    for item in items or []:
        if item_ignored(item, rules):
            removed += 1
            continue
        kept.append(item)
    return kept, removed


def apply_ignore_to_listings():
    """Drop ignored listings from the current cache and refresh tabs."""
    listings = store.load_listings()
    kept, removed = strip_ignored_items(listings.get('items') or [])
    if not removed:
        return listings, 0
    listings['items'] = kept
    listings['item_count'] = len(kept)
    listings['tabs'] = _tab_summary(kept)
    store.save_listings(listings)
    return listings, removed


def rule_summary(rule):
    """Return a short label for one ignore rule."""
    category = CATEGORY_LABELS.get(rule.get('category') or ANY_CATEGORY, 'Any')
    parts = [category]
    filters = rule.get('filters') or {}
    for spec in FILTER_SPECS:
        value = filters.get(spec['id'])
        if value is None:
            continue
        parts.append(f"{spec['label']}: {_filter_text(spec, value)}")
    return ' · '.join(parts)


def _clean_filter(key, value):
    spec = next((row for row in FILTER_SPECS if row['id'] == key), None)
    if not spec:
        return None
    if spec['kind'] == 'text':
        text = str(value or '').strip()
        return text or None
    if spec['kind'] == 'option':
        option = str(value or '').strip()
        allowed = {row['id'] for row in spec.get('options') or []}
        return option if option in allowed else None
    if spec['kind'] == 'minmax':
        if not isinstance(value, dict):
            return None
        cleaned = {}
        for bound in ('min', 'max'):
            number = _as_number(value.get(bound))
            if number is not None:
                cleaned[bound] = number
        return cleaned or None
    return None


def _filter_text(spec, value):
    if spec['kind'] == 'minmax' and isinstance(value, dict):
        low = value.get('min')
        high = value.get('max')
        if low is not None and high is not None:
            return f'{low}-{high}'
        if low is not None:
            return f'{low}+'
        return f'up to {high}'
    if spec['kind'] == 'option':
        for option in spec.get('options') or []:
            if option['id'] == value:
                return option['text']
    return str(value)


def _category_matches(item, category):
    item_category = infer_category(item)
    if not item_category:
        return False
    return item_category == category or item_category.startswith(category + '.')


def infer_category(item):
    """Return the best trade category for a stored listing."""
    hay = _item_text(item)
    if 'uncut support gem' in hay:
        return 'gem.supportgem'
    if 'uncut skill gem' in hay or 'uncut spirit gem' in hay:
        return 'gem.activegem'
    stored = str((item or {}).get('category') or '').strip()
    if stored:
        return stored
    frame = item.get('frame_type')
    try:
        frame = int(frame)
    except (TypeError, ValueError):
        frame = None
    if frame == 4:
        return 'gem'
    if frame == 6:
        return 'card'
    hay = ' '.join([
        str(item.get('display_name') or ''),
        str(item.get('type_line') or ''),
        str(item.get('base_type') or ''),
        str(item.get('name') or ''),
    ]).lower()
    for needle, category in TYPE_HINTS:
        if needle in hay:
            return category
    if frame == 5:
        return 'currency'
    inferred = _category_from_base(item)
    if inferred:
        return inferred
    return ''


def _base_name(item):
    """Return the item base type used for category inference."""
    item = item or {}
    return str(item.get('base_type') or item.get('baseType') or item.get('type_line') or item.get('typeLine') or '').strip().lower()


def _base_has_suffix(base, suffix):
    """Return True when a base type is or ends with a category word."""
    return base == suffix or base.endswith(' ' + suffix)


def _category_from_base(item):
    """Infer a trade category from the item base type."""
    base = _base_name(item)
    if not base:
        return ''
    if base in JEWEL_BASES:
        return 'jewel'
    for suffix, category in BASE_SUFFIX_HINTS:
        if _base_has_suffix(base, suffix):
            return category
    return ''


def _filter_matches(item, key, expected):
    if key == 'rarity':
        rarity = str(item.get('rarity') or '').strip().lower()
        if expected == 'nonunique':
            return rarity != 'unique'
        if expected == 'uniquefoil':
            return rarity == 'unique' and bool(item.get('foil'))
        return rarity == expected
    if key == 'name':
        hay = ' '.join([
            str(item.get('name') or ''),
            str(item.get('display_name') or ''),
        ]).lower()
        return str(expected).lower() in hay
    if key == 'type':
        hay = ' '.join([
            str(item.get('base_type') or ''),
            str(item.get('type_line') or ''),
        ]).lower()
        return str(expected).lower() in hay
    if key in ('identified', 'corrupted', 'fractured', 'mirrored', 'sanctified'):
        actual = bool(item.get(key))
        return actual is (expected == 'true')
    actual = _item_number(item, key)
    if actual is None:
        return False
    if not isinstance(expected, dict):
        return False
    low = expected.get('min')
    high = expected.get('max')
    if low is not None and actual < low:
        return False
    if high is not None and actual > high:
        return False
    return True


def uncut_gem_level(item):
    """Read the uncut gem level from the item name, such as Uncut Skill Gem (Level 19)."""
    match = UNCUT_GEM_LEVEL.search(_item_text(item, raw=True))
    if not match:
        return None
    return _as_number(match.group(1))


def _item_text(item, raw=False):
    item = item or {}
    parts = [
        item.get('display_name'),
        item.get('type_line'),
        item.get('typeLine') if raw else None,
        item.get('base_type'),
        item.get('baseType') if raw else None,
        item.get('name'),
    ]
    return ' '.join(str(part or '') for part in parts).lower()


def _item_number(item, key):
    mapping = {
        'ilvl': item.get('ilvl'),
        'quality': item.get('quality'),
        'lvl': item.get('req_level') or item.get('lvl'),
        'gem_level': item.get('gem_level'),
        'gem_sockets': item.get('gem_sockets'),
        'stack_size': item.get('stack'),
        'map_tier': item.get('map_tier'),
    }
    value = mapping.get(key)
    if key == 'gem_level' and value in (None, ''):
        value = uncut_gem_level(item)
    return _as_number(value)


def _as_number(value):
    if value in (None, ''):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _rule_key(rule):
    filters = rule.get('filters') or {}
    packed = []
    for key in sorted(filters):
        packed.append((key, str(filters[key])))
    return (rule.get('category'), tuple(packed))


def _tab_summary(items):
    tabs = {}
    for item in items:
        name = item.get('tab') or 'Unknown'
        tabs.setdefault(name, {'name': name, 'count': 0})
        tabs[name]['count'] += 1
    return sorted(tabs.values(), key=lambda row: row['name'].lower())
