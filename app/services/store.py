# Read ARCHITECTURE.md before making changes.
"""JSON persistence for shared market data and per-browser user cache."""
import copy
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

_LOCK = threading.Lock()
_LOCAL = threading.local()

USER_FILES = {
    'settings.json',
    'listings.json',
    'matched.json',
    'snapshots.json',
    'manual_prices.json',
    'price_overrides.json',
}

DEFAULT_IGNORE_RULES = [
    {'id': 'ign-default-waystone', 'category': 'map.waystone', 'filters': {}},
    {'id': 'ign-default-skill-gem', 'category': 'gem.activegem', 'filters': {'gem_level': {'max': 19}}},
    {'id': 'ign-default-support-gem', 'category': 'gem.supportgem', 'filters': {}},
    {'id': 'ign-default-tablet', 'category': 'map.tablet', 'filters': {'rarity': 'nonunique'}},
    {'id': 'ign-default-ultimatum', 'category': 'map.ultimatum', 'filters': {}},
    {'id': 'ign-default-barya', 'category': 'map.barya', 'filters': {}},
]

DEFAULT_PRICE_REFRESH_HOURS = 6
PRICE_REFRESH_HOURS_MIN = 1
PRICE_REFRESH_HOURS_MAX = 168

DEFAULT_SETTINGS = {
    'account': '',
    'league': '',
    'display_currency': 'appropriate',
    'chart_width': None,
    'chart_height': None,
    'rate_width': None,
    'rate_height': None,
    'breakdown_width': None,
    'breakdown_height': None,
    'ignore_rules': DEFAULT_IGNORE_RULES,
    'price_refresh_hours': DEFAULT_PRICE_REFRESH_HOURS,
}

DISPLAY_CURRENCIES = ('appropriate', 'divine', 'chaos', 'exalted')
CHART_WIDTH_MIN = 240
CHART_WIDTH_MAX = 2400
CHART_HEIGHT_MIN = 72
CHART_HEIGHT_MAX = 900
RATE_WIDTH_MIN = 280
RATE_WIDTH_MAX = 900
RATE_HEIGHT_MIN = 200
RATE_HEIGHT_MAX = 700
BREAKDOWN_WIDTH_MIN = 200
BREAKDOWN_WIDTH_MAX = 1600
BREAKDOWN_HEIGHT_MIN = 120
BREAKDOWN_HEIGHT_MAX = 900

CACHE_FILES = (
    'settings.json',
    'listings.json',
    'prices.json',
    'manual_prices.json',
    'price_overrides.json',
    'leagues.json',
    'matched.json',
    'snapshots.json',
    'trade_filters.json',
    'trade_items.json',
    'trade_stats.json',
    'rate_limit.json',
    'poedb.json',
    'price_refresh.json',
)


def project_root():
    """Return the WealthyExile2 project root."""
    return Path(__file__).resolve().parent.parent.parent


def cache_dir():
    """Return the git-ignored cache directory, creating it if needed."""
    path = project_root() / 'cache'
    path.mkdir(parents=True, exist_ok=True)
    _migrate_legacy_instance(path)
    return path


def instance_dir():
    """Return the cache directory. Kept as an alias for older callers."""
    return cache_dir()


def _migrate_legacy_instance(cache_path):
    """Move JSON cache files out of the old instance folder if needed."""
    legacy = project_root() / 'instance'
    if not legacy.exists():
        return
    for name in CACHE_FILES:
        source = legacy / name
        dest = cache_path / name
        if source.exists() and not dest.exists():
            source.replace(dest)


def _path(name):
    return cache_dir() / name


def begin_workspace(payload=None):
    """Load one browser cache into this thread. User data is not read from disk."""
    payload = payload if isinstance(payload, dict) else {}
    _LOCAL.workspace = {
        'settings.json': payload.get('settings') if isinstance(payload.get('settings'), dict) else {},
        'listings.json': payload.get('listings') if isinstance(payload.get('listings'), dict) else {
            'scanned_at': None, 'tabs': [], 'items': [],
        },
        'matched.json': payload.get('matched') if isinstance(payload.get('matched'), dict) else {
            'matched_at': None, 'priced': [], 'unpriced': [], 'tabs': [], 'totals': {},
        },
        'snapshots.json': payload.get('snapshots') if isinstance(payload.get('snapshots'), list) else [],
        'manual_prices.json': payload.get('manuals') if isinstance(payload.get('manuals'), dict) else {},
        'price_overrides.json': payload.get('overrides') if isinstance(payload.get('overrides'), dict) else {},
    }
    return _LOCAL.workspace


def export_workspace():
    """Return the browser cache for the current thread."""
    workspace = getattr(_LOCAL, 'workspace', None) or {}
    return {
        'settings': load_settings() if workspace else default_settings(),
        'listings': workspace.get('listings.json') or {'scanned_at': None, 'tabs': [], 'items': []},
        'matched': workspace.get('matched.json') or {
            'matched_at': None, 'priced': [], 'unpriced': [], 'tabs': [], 'totals': {},
        },
        'snapshots': workspace.get('snapshots.json') or [],
        'manuals': workspace.get('manual_prices.json') or {},
        'overrides': workspace.get('price_overrides.json') or {},
    }


def end_workspace():
    """Drop the thread-local browser cache."""
    _LOCAL.workspace = None


def read_json(name, default):
    """Read shared disk cache, or the current browser workspace for user data."""
    if name in USER_FILES:
        workspace = getattr(_LOCAL, 'workspace', None)
        if not workspace or name not in workspace:
            return default
        data = workspace.get(name)
        return default if data is None else data
    path = _path(name)
    if not path.exists():
        return default
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return default


def write_json(name, data):
    """Write shared disk cache, or the current browser workspace for user data."""
    if name in USER_FILES:
        workspace = getattr(_LOCAL, 'workspace', None)
        if workspace is None:
            raise RuntimeError('User cache is stored in the browser, not on the server')
        workspace[name] = data
        return
    path = _path(name)
    tmp = path.with_suffix(path.suffix + '.tmp')
    with _LOCK:
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
        tmp.replace(path)


def now_iso():
    """Return the current UTC timestamp."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _chart_dim(value, minimum, maximum):
    if value in (None, ''):
        return None
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    if number < minimum or number > maximum:
        return None
    return number


def default_ignore_rules():
    """Return a copy of the ignore rules given to a new browser."""
    return copy.deepcopy(DEFAULT_IGNORE_RULES)


def default_settings():
    """Return a copy of the settings used when this browser has none saved."""
    data = dict(DEFAULT_SETTINGS)
    data['ignore_rules'] = default_ignore_rules()
    data['price_refresh_hours'] = DEFAULT_PRICE_REFRESH_HOURS
    return data


def parse_price_refresh_hours(value, fallback=DEFAULT_PRICE_REFRESH_HOURS):
    """Return a whole hour count inside the allowed range, or the fallback."""
    try:
        hours = int(round(float(value)))
    except (TypeError, ValueError):
        return fallback
    if hours < PRICE_REFRESH_HOURS_MIN or hours > PRICE_REFRESH_HOURS_MAX:
        return fallback
    return hours


def load_settings():
    data = read_json('settings.json', {})
    merged = default_settings()
    if isinstance(data, dict):
        merged['account'] = str(data.get('account') or '').strip()
        merged['league'] = str(data.get('league') or '').strip()
        currency = str(data.get('display_currency') or DEFAULT_SETTINGS['display_currency'])
        if currency not in DISPLAY_CURRENCIES:
            currency = DEFAULT_SETTINGS['display_currency']
        merged['display_currency'] = currency
        merged['chart_width'] = _chart_dim(data.get('chart_width'), CHART_WIDTH_MIN, CHART_WIDTH_MAX)
        merged['chart_height'] = _chart_dim(data.get('chart_height'), CHART_HEIGHT_MIN, CHART_HEIGHT_MAX)
        merged['rate_width'] = _chart_dim(data.get('rate_width'), RATE_WIDTH_MIN, RATE_WIDTH_MAX)
        merged['rate_height'] = _chart_dim(data.get('rate_height'), RATE_HEIGHT_MIN, RATE_HEIGHT_MAX)
        merged['breakdown_width'] = _chart_dim(data.get('breakdown_width'), BREAKDOWN_WIDTH_MIN, BREAKDOWN_WIDTH_MAX)
        merged['breakdown_height'] = _chart_dim(data.get('breakdown_height'), BREAKDOWN_HEIGHT_MIN, BREAKDOWN_HEIGHT_MAX)
        if isinstance(data.get('ignore_rules'), list):
            merged['ignore_rules'] = data.get('ignore_rules')
        if 'price_refresh_hours' in data:
            merged['price_refresh_hours'] = parse_price_refresh_hours(data.get('price_refresh_hours'))
    return merged


def persist_missing_setting_defaults():
    """Write default ignore rules and pricing frequency when this browser has not saved them yet."""
    raw = read_json('settings.json', {})
    settings = load_settings()
    missing_rules = not isinstance(raw, dict) or not isinstance(raw.get('ignore_rules'), list)
    missing_hours = not isinstance(raw, dict) or 'price_refresh_hours' not in raw
    if missing_rules or missing_hours:
        write_json('settings.json', settings)
    return settings


def save_settings(account, league, price_refresh_hours=None):
    current = load_settings()
    hours = current.get('price_refresh_hours') or DEFAULT_PRICE_REFRESH_HOURS
    if price_refresh_hours is not None:
        hours = parse_price_refresh_hours(price_refresh_hours, fallback=None)
        if hours is None:
            raise ValueError('Pricing update frequency must be a whole number of hours from 1 to 168')
    data = {
        'account': (account or '').strip(),
        'league': (league or '').strip(),
        'display_currency': current.get('display_currency') or DEFAULT_SETTINGS['display_currency'],
        'chart_width': current.get('chart_width'),
        'chart_height': current.get('chart_height'),
        'rate_width': current.get('rate_width'),
        'rate_height': current.get('rate_height'),
        'breakdown_width': current.get('breakdown_width'),
        'breakdown_height': current.get('breakdown_height'),
        'ignore_rules': current.get('ignore_rules') if isinstance(current.get('ignore_rules'), list) else default_ignore_rules(),
        'price_refresh_hours': hours,
    }
    write_json('settings.json', data)
    save_shared_price_refresh_hours(hours)
    return data


def load_shared_price_refresh_hours():
    """Return the shared automatic price refresh interval in hours."""
    data = read_json('price_refresh.json', {})
    if isinstance(data, dict) and 'hours' in data:
        return parse_price_refresh_hours(data.get('hours'))
    return DEFAULT_PRICE_REFRESH_HOURS


def save_shared_price_refresh_hours(hours):
    """Remember the automatic price refresh interval for the background loop."""
    parsed = parse_price_refresh_hours(hours, fallback=None)
    if parsed is None:
        raise ValueError('Pricing update frequency must be a whole number of hours from 1 to 168')
    write_json('price_refresh.json', {'hours': parsed})
    return parsed


def save_display_currency(currency):
    """Remember which currency the wealth totals use."""
    current = load_settings()
    choice = (currency or '').strip()
    if choice not in DISPLAY_CURRENCIES:
        raise ValueError('Currency must be appropriate, divine, chaos, or exalted')
    current['display_currency'] = choice
    write_json('settings.json', current)
    return current


def save_price_refresh_hours(hours):
    """Remember how often this browser wants shared prices refreshed."""
    current = load_settings()
    parsed = parse_price_refresh_hours(hours, fallback=None)
    if parsed is None:
        raise ValueError('Pricing update frequency must be a whole number of hours from 1 to 168')
    current['price_refresh_hours'] = parsed
    write_json('settings.json', current)
    save_shared_price_refresh_hours(parsed)
    return current


def save_chart_size(width, height):
    """Remember the wealth chart size."""
    current = load_settings()
    chart_width = _chart_dim(width, CHART_WIDTH_MIN, CHART_WIDTH_MAX)
    chart_height = _chart_dim(height, CHART_HEIGHT_MIN, CHART_HEIGHT_MAX)
    if chart_width is None or chart_height is None:
        raise ValueError('Chart size must be a width of 240-2400 and a height of 72-900')
    current['chart_width'] = chart_width
    current['chart_height'] = chart_height
    write_json('settings.json', current)
    return current


def save_rate_size(width, height):
    """Remember the rates matrix size."""
    current = load_settings()
    rate_width = _chart_dim(width, RATE_WIDTH_MIN, RATE_WIDTH_MAX)
    rate_height = _chart_dim(height, RATE_HEIGHT_MIN, RATE_HEIGHT_MAX)
    if rate_width is None or rate_height is None:
        raise ValueError('Rates size must be a width of 280-900 and a height of 200-700')
    current['rate_width'] = rate_width
    current['rate_height'] = rate_height
    write_json('settings.json', current)
    return current


def save_breakdown_size(width, height):
    """Remember the stash breakdown size."""
    current = load_settings()
    breakdown_width = _chart_dim(width, BREAKDOWN_WIDTH_MIN, BREAKDOWN_WIDTH_MAX)
    breakdown_height = _chart_dim(height, BREAKDOWN_HEIGHT_MIN, BREAKDOWN_HEIGHT_MAX)
    if breakdown_width is None or breakdown_height is None:
        raise ValueError('Breakdown size must be a width of 200-1600 and a height of 120-900')
    current['breakdown_width'] = breakdown_width
    current['breakdown_height'] = breakdown_height
    write_json('settings.json', current)
    return current


def save_ignore_rules(rules):
    """Remember which listing types this browser ignores."""
    from app.services.ignore import normalize_rules
    current = load_settings()
    current['ignore_rules'] = normalize_rules(rules)
    write_json('settings.json', current)
    return current


def load_listings():
    return read_json('listings.json', {'scanned_at': None, 'tabs': [], 'items': []})


def save_listings(payload):
    write_json('listings.json', payload)
    return payload


def load_prices():
    return read_json('prices.json', {'refreshed_at': None, 'league': None, 'entries': [], 'rates': {}})


def save_prices(payload):
    write_json('prices.json', payload)
    return payload


def load_manuals():
    return read_json('manual_prices.json', {})


def save_manuals(payload):
    write_json('manual_prices.json', payload)
    return payload


def load_overrides():
    return read_json('price_overrides.json', {})


def save_overrides(payload):
    write_json('price_overrides.json', payload)
    return payload


def load_leagues():
    return read_json('leagues.json', [])


def save_leagues(payload):
    write_json('leagues.json', payload)
    return payload


def load_matched():
    return read_json('matched.json', {'matched_at': None, 'priced': [], 'unpriced': [], 'tabs': [], 'totals': {}})


def save_matched(payload):
    write_json('matched.json', payload)
    return payload


def load_snapshots():
    return read_json('snapshots.json', [])


def save_snapshots(payload):
    write_json('snapshots.json', payload)
    return payload
