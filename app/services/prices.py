# Read ARCHITECTURE.md before making changes.
"""Collect Path of Exile 2 economy prices from poe.ninja."""
import threading
import time
import urllib.parse
from datetime import datetime, timezone

from app.services.http_client import HttpError, request_json
from app.services import store

NINJA_LEAGUES = 'https://poe.ninja/poe2/api/economy/leagues'
EXCHANGE_URL = 'https://poe.ninja/poe2/api/economy/exchange/current/overview'
STASH_URL = 'https://poe.ninja/poe2/api/economy/stash/current/item/overview'
REQUEST_GAP = 0.25
AUTO_REFRESH_SECONDS = store.DEFAULT_PRICE_REFRESH_HOURS * 3600
_REFRESH_LOCK = threading.Lock()

EXCHANGE_TYPES = [
    'Currency', 'Fragments', 'Abyss', 'UncutGems', 'LineageSupportGems',
    'Essences', 'SoulCores', 'Idols', 'Runes', 'Ritual', 'Expedition',
    'Delirium', 'Breach', 'Verisium', 'Forgemarks',
]
STASH_TYPES = [
    'UniqueWeapons', 'UniqueArmours', 'UniqueAccessories', 'UniqueFlasks',
    'UniqueCharms', 'UniqueJewels', 'UniqueSanctumRelics', 'UniqueTablets',
    'PrecursorTablets',
]


def list_leagues():
    """Return poe.ninja PoE 2 economy leagues."""
    data = request_json(NINJA_LEAGUES, retries=1, timeout=8)
    if isinstance(data, list):
        return [{'id': row.get('id'), 'name': row.get('name') or row.get('id')} for row in data]
    return []


def auto_refresh_seconds(hours=None):
    """Return the automatic price refresh interval in seconds."""
    if hours is None:
        hours = store.load_shared_price_refresh_hours()
    parsed = store.parse_price_refresh_hours(hours)
    return parsed * 3600


def prices_are_fresh(league, max_age_seconds=None):
    """Return True when cached prices already cover this league and are recent."""
    league = (league or '').strip()
    prices = store.load_prices()
    if not league or prices.get('league') != league or not prices.get('entries'):
        return False
    if max_age_seconds is None:
        max_age_seconds = auto_refresh_seconds()
    age = price_age_seconds(prices.get('refreshed_at'))
    return age is not None and age < max_age_seconds


def price_age_seconds(refreshed_at):
    """Return the age of a stored refresh timestamp, or None when it cannot be read."""
    stamp = _parse_iso(refreshed_at)
    if stamp is None:
        return None
    return max((datetime.now(timezone.utc) - stamp).total_seconds(), 0.0)


def refresh_prices(league):
    """Download every supported poe.ninja overview and store a name index."""
    league = (league or '').strip()
    if not league:
        raise ValueError('League is required')
    with _REFRESH_LOCK:
        return _refresh_prices(league)


def _refresh_prices(league):
    """Fetch every overview for one league. Caller must hold the refresh lock."""
    entries = []
    rates = {'divine': 1.0}
    primary = 'divine'
    errors = []

    for category in EXCHANGE_TYPES:
        try:
            payload = _fetch_overview(EXCHANGE_URL, league, category)
            rates.update(_rates_from_core(payload.get('core') or {}))
            primary = (payload.get('core') or {}).get('primary') or primary
            entries.extend(_exchange_entries(payload, category))
        except HttpError as exc:
            errors.append(f'{category}: {exc}')
        time.sleep(REQUEST_GAP)

    for category in STASH_TYPES:
        try:
            payload = _fetch_overview(STASH_URL, league, category)
            rates.update(_rates_from_core(payload.get('core') or {}))
            primary = (payload.get('core') or {}).get('primary') or primary
            entries.extend(_stash_entries(payload, category))
        except HttpError as exc:
            errors.append(f'{category}: {exc}')
        time.sleep(REQUEST_GAP)

    if not entries:
        raise HttpError('poe.ninja returned no prices: ' + '; '.join(errors[:4]))

    for entry in entries:
        if entry.get('source') != 'exchange':
            continue
        divine = entry.get('divine')
        ninja_id = str(entry.get('ninja_id') or '').lower()
        if divine and ninja_id and ninja_id not in rates:
            rates[ninja_id] = 1.0 / float(divine)

    result = {
        'refreshed_at': store.now_iso(),
        'league': league,
        'primary': primary,
        'rates': rates,
        'entries': entries,
        'entry_count': len(entries),
        'errors': errors,
    }
    store.save_prices(result)
    return result


def _fetch_overview(base, league, category):
    query = urllib.parse.urlencode({'league': league, 'type': category})
    return request_json(f'{base}?{query}')


def _rates_from_core(core):
    rates = {}
    raw = core.get('rates') or {}
    for key, value in raw.items():
        try:
            rates[str(key).lower()] = float(value)
        except (TypeError, ValueError):
            continue
    if core.get('primary'):
        rates[str(core.get('primary')).lower()] = 1.0
    return rates


def _exchange_entries(payload, category):
    core = payload.get('core') or {}
    # PoE 2 exchange overviews put most item names on the top-level items list.
    item_rows = list(payload.get('items') or []) + list(core.get('items') or [])
    items = {row.get('id'): row for row in item_rows if row.get('id')}
    entries = []
    for line in payload.get('lines') or []:
        item_id = line.get('id')
        meta = items.get(item_id) or {}
        name = meta.get('name') or item_id
        value = _as_float(line.get('primaryValue'))
        if not name or value is None:
            continue
        entries.append({
            'name': name,
            'base_type': name,
            'category': meta.get('category') or category,
            'divine': value,
            'icon': meta.get('image'),
            'source': 'exchange',
            'ninja_id': item_id,
            'variant': None,
            'corrupted': False,
        })
    # Primary currency is often omitted from lines.
    primary = core.get('primary')
    if primary and primary in items:
        meta = items[primary]
        entries.append({
            'name': meta.get('name') or primary,
            'base_type': meta.get('name') or primary,
            'category': meta.get('category') or category,
            'divine': 1.0,
            'icon': meta.get('image'),
            'source': 'exchange',
            'ninja_id': primary,
            'variant': None,
            'corrupted': False,
        })
    return entries


def _stash_entries(payload, category):
    entries = []
    for line in payload.get('lines') or []:
        name = (line.get('name') or '').strip()
        value = _as_float(line.get('primaryValue'))
        if not name or value is None:
            continue
        entries.append({
            'name': name,
            'base_type': (line.get('baseType') or name).strip(),
            'category': line.get('category') or category,
            'divine': value,
            'icon': line.get('icon'),
            'source': 'stash',
            'ninja_id': line.get('itemId') or line.get('detailsId'),
            'variant': line.get('variant'),
            'corrupted': bool(line.get('corrupted')),
        })
    return entries


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_iso(value):
    text = str(value or '').strip()
    if not text:
        return None
    try:
        stamp = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)
