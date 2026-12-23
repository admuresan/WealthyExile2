# Read ARCHITECTURE.md before making changes.
"""Official Path of Exile 2 trade item catalog used to categorize listings."""
from app.services import store
from app.services.http_client import request_json

TRADE_ITEMS = 'https://www.pathofexile.com/api/trade2/data/items'
TRADE_ITEMS_CACHE = 'trade_items.json'
GROUP_CATEGORIES = {
    'accessory': 'accessory',
    'armour': 'armour',
    'weapon': 'weapon',
    'jewel': 'jewel',
    'flask': 'flask',
    'gem': 'gem',
    'currency': 'currency',
    'sanctum': 'sanctum.relic',
    'wombgift': 'currency',
}
_INDEX = None


def catalog_category(item):
    """Return the trade category for an exact official base type."""
    item = item or {}
    index = _item_index()
    for key in (item.get('base_type'), item.get('type_line'), item.get('baseType'), item.get('typeLine')):
        found = index.get(_normalize(key))
        if found:
            return found
    return ''


def _item_index():
    """Load the official trade item catalog, fetching it when the shared cache is empty."""
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    cached = store.read_json(TRADE_ITEMS_CACHE, {})
    by_type = cached.get('by_type') if isinstance(cached, dict) else None
    if isinstance(by_type, dict) and by_type:
        _INDEX = by_type
        return _INDEX
    data = request_json(TRADE_ITEMS, retries=1, timeout=30)
    by_type = _build_index(data.get('result') or [])
    store.write_json(TRADE_ITEMS_CACHE, {'by_type': by_type})
    _INDEX = by_type
    return _INDEX


def _build_index(groups):
    """Map each official base type onto a trade category id."""
    index = {}
    for group in groups or []:
        if not isinstance(group, dict):
            continue
        group_id = str(group.get('id') or '').strip().lower()
        for entry in group.get('entries') or []:
            if not isinstance(entry, dict):
                continue
            item_type = str(entry.get('type') or '').strip()
            if not item_type:
                continue
            index[_normalize(item_type)] = _category_for_type(group_id, item_type)
    return index


def _category_for_type(group_id, item_type):
    """Return the trade category for one official catalog base type."""
    text = item_type.lower()
    if group_id == 'map':
        return _map_category(text)
    if group_id == 'currency' and text.startswith('omen of '):
        return 'currency.omen'
    if group_id == 'flask' and text.endswith(' charm'):
        return 'flask.charm'
    return GROUP_CATEGORIES.get(group_id) or ''


def _map_category(item_type):
    """Return the trade category for one official map-group base type."""
    if item_type.endswith(' tablet'):
        return 'map.tablet'
    if item_type.startswith('waystone'):
        return 'map.waystone'
    if item_type == 'expedition logbook':
        return 'map.logbook'
    if item_type == 'breachstone':
        return 'map.breachstone'
    if item_type.endswith(' barya'):
        return 'map.barya'
    if item_type == 'inscribed ultimatum':
        return 'map.ultimatum'
    if 'invitation' in item_type:
        return 'map.bosskey'
    return 'map.fragment'


def _normalize(value):
    """Normalize a base type for catalog lookup."""
    return ' '.join(str(value or '').strip().lower().replace('\u2019', "'").split())
