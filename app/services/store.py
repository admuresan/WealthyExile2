# Read ARCHITECTURE.md before making changes.
"""JSON persistence for settings, listings, prices, manuals, and snapshots."""
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

_LOCK = threading.Lock()

DEFAULT_SETTINGS = {
    'account': '',
    'league': '',
    'display_currency': 'appropriate',
    'chart_width': None,
    'chart_height': None,
}

DISPLAY_CURRENCIES = ('appropriate', 'divine', 'chaos', 'exalted')
CHART_WIDTH_MIN = 240
CHART_WIDTH_MAX = 2400
CHART_HEIGHT_MIN = 72
CHART_HEIGHT_MAX = 900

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
    'rate_limit.json',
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


def read_json(name, default):
    """Read a JSON file or return default when missing or invalid."""
    path = _path(name)
    if not path.exists():
        return default
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return default


def write_json(name, data):
    """Atomically write a JSON file."""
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


def load_settings():
    data = read_json('settings.json', {})
    merged = dict(DEFAULT_SETTINGS)
    if isinstance(data, dict):
        merged['account'] = str(data.get('account') or '').strip()
        merged['league'] = str(data.get('league') or '').strip()
        currency = str(data.get('display_currency') or DEFAULT_SETTINGS['display_currency'])
        if currency not in DISPLAY_CURRENCIES:
            currency = DEFAULT_SETTINGS['display_currency']
        merged['display_currency'] = currency
        merged['chart_width'] = _chart_dim(data.get('chart_width'), CHART_WIDTH_MIN, CHART_WIDTH_MAX)
        merged['chart_height'] = _chart_dim(data.get('chart_height'), CHART_HEIGHT_MIN, CHART_HEIGHT_MAX)
    return merged


def save_settings(account, league):
    current = load_settings()
    data = {
        'account': (account or '').strip(),
        'league': (league or '').strip(),
        'display_currency': current.get('display_currency') or DEFAULT_SETTINGS['display_currency'],
        'chart_width': current.get('chart_width'),
        'chart_height': current.get('chart_height'),
    }
    write_json('settings.json', data)
    return data


def save_display_currency(currency):
    """Remember which currency the wealth totals use."""
    current = load_settings()
    choice = (currency or '').strip()
    if choice not in DISPLAY_CURRENCIES:
        raise ValueError('Currency must be appropriate, divine, chaos, or exalted')
    current['display_currency'] = choice
    write_json('settings.json', current)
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
