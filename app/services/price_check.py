# Read ARCHITECTURE.md before making changes.
"""Search general Path of Exile 2 trade listings for items similar to one popup item."""
import json
import re
import urllib.parse

from app.services import store
from app.services.http_client import request_json, trade_hold_remaining
from app.services.item_popup import resolve_listing_item
from app.services.listings import TRADE_FETCH, TRADE_SEARCH, _live_listing, listed_price_text
from app.services.scan_job import scan_running

TRADE_STATS = 'https://www.pathofexile.com/api/trade2/data/stats'
TRADE_SITE = 'https://www.pathofexile.com/trade2/search/poe2/'
STATS_CACHE = 'trade_stats.json'
RESULT_LIMIT = 5
NUMBER_RE = re.compile(r'[+-]?\d+(?:\.\d+)?')
MOD_KINDS = (
    ('enchant_mods', 'enchant'),
    ('implicit_mods', 'implicit'),
    ('rune_mods', 'rune'),
    ('fractured_mods', 'fractured'),
    ('explicit_mods', 'explicit'),
    ('crafted_mods', 'crafted'),
    ('desecrated_mods', 'desecrated'),
    ('utility_mods', 'explicit'),
)
PROPERTY_FILTERS = {
    'armour': ('equipment_filters', 'ar'),
    'evasion rating': ('equipment_filters', 'ev'),
    'evasion': ('equipment_filters', 'ev'),
    'energy shield': ('equipment_filters', 'es'),
    'runic ward': ('equipment_filters', 'ward'),
    'ward': ('equipment_filters', 'ward'),
    'spirit': ('equipment_filters', 'spirit'),
    'block': ('equipment_filters', 'block'),
    'chance to block': ('equipment_filters', 'block'),
    'quality': ('type_filters', 'quality'),
    'attacks per second': ('equipment_filters', 'aps'),
    'attack speed': ('equipment_filters', 'aps'),
    'critical hit chance': ('equipment_filters', 'crit'),
    'critical chance': ('equipment_filters', 'crit'),
    'reload time': ('equipment_filters', 'reload_time'),
}
_STATS_INDEX = None


def price_check_filters(item):
    """Return selectable price-check rows for one resolved item."""
    rows = []
    rarity = str(item.get('rarity') or '').strip().lower()
    name = str(item.get('name') or '').strip()
    if rarity == 'unique' and name:
        rows.append(_filter_row(
            'name',
            'name',
            name,
            None,
            checked=True,
        ))
    if item.get('ilvl') not in (None, ''):
        rows.append(_filter_row(
            'ilvl',
            'item',
            'Item Level',
            item.get('ilvl'),
            checked=False,
        ))
    if item.get('quality') not in (None, ''):
        rows.append(_filter_row(
            'quality',
            'property',
            f"Quality: +{item.get('quality')}%",
            item.get('quality'),
            checked=False,
        ))
    for index, prop in enumerate(_property_rows(item)):
        rows.append(_filter_row(
            f'prop:{index}',
            'property',
            prop['text'],
            prop.get('value'),
            checked=False,
        ))
    for key, kind in MOD_KINDS:
        for index, line in enumerate(item.get(key) or []):
            text = _readable(line)
            if not text:
                continue
            rows.append(_filter_row(
                f'{key}:{index}',
                kind,
                text,
                _first_number(text),
                checked=True,
                source_key=key,
            ))
    for index, skill in enumerate(item.get('granted_skills') or []):
        text = _readable((skill or {}).get('text') if isinstance(skill, dict) else skill)
        if not text:
            continue
        rows.append(_filter_row(
            f'granted_skills:{index}',
            'skill',
            text,
            _first_number(text),
            checked=False,
            source_key='granted_skills',
        ))
    return rows


def run_price_check(source, item, filters, search=True):
    """Build a general-listing query and optionally search the trade site."""
    if scan_running():
        raise ValueError('Price check waits until the current scan finishes')
    hold = trade_hold_remaining()
    if hold > 1:
        raise ValueError(f'Trade site rate limit, wait {int(hold) + 1}s')
    resolved = resolve_listing_item(source, item)
    league = str((store.load_settings() or {}).get('league') or '').strip()
    if not league:
        raise ValueError('Save a league before checking prices')
    selected = [row for row in (filters or []) if isinstance(row, dict) and row.get('checked')]
    query, unmapped = build_trade_query(resolved, selected, filters)
    trade_url = trade_site_url(league, query)
    payload = {
        'trade_url': trade_url,
        'unmapped': unmapped,
        'query': query,
        'results': [],
        'total': 0,
    }
    if not search:
        return payload
    search_data = _search_general(league, query)
    ids = [str(item_id) for item_id in (search_data.get('result') or []) if item_id][:RESULT_LIMIT]
    query_id = str(search_data.get('id') or '').strip()
    if query_id:
        payload['trade_url'] = TRADE_SITE + urllib.parse.quote(league) + '/' + urllib.parse.quote(query_id)
    payload['total'] = int(search_data.get('total') or 0)
    payload['results'] = _fetch_results(ids, query_id)
    return payload


def build_trade_query(item, selected, filters=None):
    """Return a trade query for similar general listings, plus any unmapped filters."""
    rarity = str(item.get('rarity') or '').strip().lower()
    name = str(item.get('name') or '').strip()
    base_type = str(item.get('base_type') or item.get('type_line') or '').strip()
    type_line = str(item.get('type_line') or base_type).strip()
    query = {
        'status': {'option': 'any'},
        'stats': [{'type': 'and', 'filters': []}],
    }
    query_filters = {}
    type_filters = {}
    equipment_filters = {}
    misc_filters = {}
    unmapped = []
    include_name = _include_unique_name(filters if filters is not None else selected)

    if rarity == 'unique' and name and include_name:
        query['name'] = name
        if base_type:
            query['type'] = base_type
        type_filters['rarity'] = {'option': 'unique'}
    elif rarity == 'unique':
        if base_type or type_line:
            query['type'] = base_type or type_line
        type_filters['rarity'] = {'option': 'unique'}
    elif rarity in ('rare', 'magic'):
        if base_type or type_line:
            query['type'] = base_type or type_line
        type_filters['rarity'] = {'option': rarity}
    elif type_line or name:
        query['type'] = type_line or name
    if item.get('category') and rarity not in ('rare', 'magic', 'unique'):
        type_filters['category'] = {'option': item.get('category')}

    stats_index = _stats_index()
    for row in selected:
        kind = str(row.get('kind') or '').strip().lower()
        text = str(row.get('text') or '').strip()
        minimum = _as_number(row.get('min'))
        maximum = _as_number(row.get('max'))
        if kind == 'name' or str(row.get('id') or '') == 'name':
            continue
        if kind == 'item' or str(row.get('id') or '') == 'ilvl':
            type_filters['ilvl'] = _min_max(minimum, maximum)
            continue
        if kind == 'property' or str(row.get('id') or '') == 'quality':
            mapped = _map_property(text, minimum, maximum)
            if not mapped:
                unmapped.append(text or 'property')
                continue
            group, key, value = mapped
            if group == 'type_filters':
                type_filters[key] = value
            elif group == 'misc_filters':
                misc_filters[key] = value
            else:
                equipment_filters[key] = value
            continue
        stat_id = _match_stat(stats_index, text, kind)
        if not stat_id:
            unmapped.append(text or 'mod')
            continue
        stat_filter = {'id': stat_id, 'disabled': False}
        value = _min_max(minimum, maximum)
        if value:
            stat_filter['value'] = value
        query['stats'][0]['filters'].append(stat_filter)

    if type_filters:
        query_filters['type_filters'] = {'filters': type_filters}
    if equipment_filters:
        query_filters['equipment_filters'] = {'filters': equipment_filters}
    if misc_filters:
        query_filters['misc_filters'] = {'filters': misc_filters}
    if query_filters:
        query['filters'] = query_filters
    if not query['stats'][0]['filters']:
        query.pop('stats')
    return {'query': query, 'sort': {'price': 'asc'}}, unmapped


def trade_site_url(league, query):
    """Return a trade-site URL with the same filters applied."""
    encoded = urllib.parse.quote(json.dumps(query, separators=(',', ':')))
    return TRADE_SITE + urllib.parse.quote(league) + '?q=' + encoded


def _search_general(league, query):
    url = TRADE_SEARCH + urllib.parse.quote(league)
    return request_json(url, method='POST', payload=query, retries=2, timeout=30)


def _fetch_results(ids, query_id):
    if not ids:
        return []
    joined = ','.join(ids)
    url = TRADE_FETCH + joined
    if query_id:
        url += '?query=' + urllib.parse.quote(str(query_id))
    data = request_json(url, retries=2, timeout=30)
    results = []
    for row in data.get('result') or []:
        item = _live_listing(row)
        if not item:
            continue
        results.append(_result_row(item))
        if len(results) >= RESULT_LIMIT:
            break
    return results


def _result_row(item):
    mods = []
    for key, kind in MOD_KINDS:
        for line in item.get(key) or []:
            text = _readable(line)
            if text:
                mods.append({'kind': kind, 'text': text})
    properties = []
    for prop in _property_rows(item):
        properties.append(prop['text'])
    amount = item.get('listed_amount')
    currency = str(item.get('listed_currency') or '').strip().lower()
    price = item.get('listed_price') or listed_price_text(amount, currency)
    return {
        'name': item.get('display_name') or item.get('name') or item.get('type_line') or 'Unknown item',
        'base_type': item.get('base_type') or item.get('type_line') or '',
        'rarity': str(item.get('rarity') or '').strip().lower() or 'normal',
        'icon': item.get('icon') or '',
        'listed_price': price or 'No listed price',
        'listed_amount': amount,
        'listed_currency': currency,
        'listed_currency_icon': _currency_icon(currency),
        'ilvl': item.get('ilvl'),
        'properties': properties,
        'mods': mods,
        'granted_skills': _granted_skill_rows(item),
    }


def _granted_skill_rows(item):
    """Return granted skill lines for a price-check result card."""
    rows = []
    for skill in item.get('granted_skills') or []:
        if isinstance(skill, dict):
            text = _readable(skill.get('text'))
            description = _readable(skill.get('description'))
        else:
            text = _readable(skill)
            description = ''
        if not text:
            continue
        rows.append({'text': text, 'description': description})
    return rows


def _currency_icon(currency):
    """Return the cached poe.ninja icon for a listed trade currency."""
    key = str(currency or '').strip().lower()
    if not key:
        return ''
    for entry in (store.load_prices() or {}).get('entries') or []:
        ninja_id = str(entry.get('ninja_id') or '').strip().lower()
        name = str(entry.get('name') or '').strip().lower()
        if key in (ninja_id, name) and entry.get('icon'):
            return entry.get('icon')
    return ''


def _include_unique_name(filters):
    """Use the unique name unless the name checkbox is present and unchecked."""
    for row in filters or []:
        if not isinstance(row, dict):
            continue
        if str(row.get('id') or '') == 'name' or str(row.get('kind') or '').strip().lower() == 'name':
            return bool(row.get('checked'))
    return True


def _filter_row(row_id, kind, text, value, checked=False, source_key=''):
    number = _as_number(value)
    return {
        'id': row_id,
        'kind': kind,
        'text': text,
        'value': number,
        'checked': bool(checked),
        'min': number if checked and number is not None else None,
        'max': None,
        'source_key': source_key,
    }


def _property_rows(item):
    rows = []
    skip = {'level'} if item.get('gem_level') is not None else set()
    if item.get('quality') is not None:
        skip.add('quality')
    for row in list(item.get('properties') or []) + list(item.get('additional_properties') or []):
        name = str(row.get('name') or '').strip()
        values = [str(value) for value in (row.get('values') or []) if str(value).strip()]
        if not name and not values:
            continue
        label = name.lower()
        if any(token in label for token in skip):
            continue
        if name and values:
            text = f"{name}: {', '.join(values)}"
        elif values:
            text = ', '.join(values)
        else:
            continue
        rows.append({'text': text, 'value': _first_number(text), 'label': name})
    return rows


def _map_property(text, minimum, maximum):
    label = str(text or '').split(':', 1)[0].strip().lower()
    mapped = PROPERTY_FILTERS.get(label)
    if not mapped:
        return None
    group, key = mapped
    value = _min_max(minimum, maximum)
    if not value:
        number = _first_number(text)
        value = _min_max(number, None)
    if not value:
        return None
    return group, key, value


def _stats_index():
    global _STATS_INDEX
    if _STATS_INDEX is not None:
        return _STATS_INDEX
    catalog = store.read_json(STATS_CACHE, {})
    if not (catalog.get('result') or []):
        catalog = request_json(TRADE_STATS, retries=2, timeout=30)
        if catalog.get('result'):
            store.write_json(STATS_CACHE, catalog)
    index = {}
    for group in catalog.get('result') or []:
        kind = str(group.get('id') or '').strip().lower()
        for entry in group.get('entries') or []:
            stat_id = str(entry.get('id') or '').strip()
            text = str(entry.get('text') or '').strip()
            if not stat_id or not text:
                continue
            for key in _stat_keys(text):
                index.setdefault((kind, key), stat_id)
                index.setdefault(('', key), stat_id)
    _STATS_INDEX = index
    return index


def _match_stat(index, text, kind):
    keys = _stat_keys(text)
    kinds = []
    if kind:
        kinds.append(kind)
    kinds.extend(['explicit', 'implicit', 'fractured', 'crafted', 'enchant', 'rune', 'desecrated', ''])
    seen = set()
    for current in kinds:
        if current in seen:
            continue
        seen.add(current)
        for key in keys:
            stat_id = index.get((current, key))
            if stat_id:
                return stat_id
    return ''


def _stat_keys(text):
    base = _normalize_stat_text(text)
    if not base:
        return []
    keys = [base]
    if base.endswith(' (local)'):
        keys.append(base[:-8].strip())
    else:
        keys.append(base + ' (local)')
    folded = _fold_plurals(base)
    if folded not in keys:
        keys.append(folded)
        if not folded.endswith(' (local)'):
            keys.append(folded + ' (local)')
    return keys


def _normalize_stat_text(text):
    cleaned = _readable(text).lower()
    cleaned = NUMBER_RE.sub('#', cleaned)
    if cleaned.startswith('+'):
        cleaned = cleaned[1:]
    cleaned = cleaned.replace('+#', '#').replace('+%', '%')
    return ' '.join(cleaned.split())


def _fold_plurals(text):
    return re.sub(r'\bslots\b', 'slot', text)


def _readable(value):
    text = str(value or '')
    text = re.sub(r'\[([^\]|]+)\|([^\]]+)\]', r'\2', text)
    text = re.sub(r'\[([^\]]+)\]', r'\1', text)
    return ' '.join(text.split())


def _first_number(text):
    match = NUMBER_RE.search(_readable(text))
    if not match:
        return None
    return _as_number(match.group(0))


def _as_number(value):
    if value in (None, ''):
        return None
    try:
        number = float(str(value).replace('+', '').replace('%', '').strip())
    except (TypeError, ValueError):
        return None
    if number.is_integer():
        return int(number)
    return number


def _min_max(minimum, maximum):
    value = {}
    if minimum is not None:
        value['min'] = minimum
    if maximum is not None:
        value['max'] = maximum
    return value
