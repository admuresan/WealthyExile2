# Read ARCHITECTURE.md before making changes.
"""Scrape publicly listed Path of Exile 2 trade items for one account."""
import math
import re
import urllib.parse
from datetime import datetime, timezone

from app.services.http_client import (
    estimate_request_interval,
    request_json,
    set_trade_activity,
    trade_hold_remaining,
)
from app.services import store
from app.services.ignore import item_ignored, load_rules, strip_ignored_items, uncut_gem_level
from app.services.trade_items import catalog_category

TRADE_SEARCH = 'https://www.pathofexile.com/api/trade2/search/poe2/'
TRADE_FETCH = 'https://www.pathofexile.com/api/trade2/fetch/'
TRADE_LEAGUES = 'https://www.pathofexile.com/api/trade2/data/leagues'
FETCH_BATCH = 10
SEARCH_CAP = 100
STALL_LIMIT = 15
INDEXED_WINDOWS = (
    ('1hour', 3600),
    ('3hours', 10800),
    ('12hours', 43200),
    ('1day', 86400),
    ('3days', 259200),
    ('1week', 604800),
    ('2weeks', 1209600),
    ('1month', 2592000),
    ('2months', 5184000),
)


class ScanProgress:
    """Track priced/unpriced discovery so the UI can show totals, ETA, and errors."""

    def __init__(self, on_progress=None):
        self.on_progress = on_progress
        self.buckets = {}
        self.expected_buckets = 0
        self.locked_exist = None
        self.phase = 'search'
        self.fetched = 0
        self.fetch_total = 0
        self.recheck_remaining = 0
        self.ignored = 0

    def bucket(self, name):
        if name not in self.buckets:
            self.buckets[name] = {'total': None, 'ids': {}, 'collect': True}
        return self.buckets[name]

    def found(self):
        ids = set()
        for bucket in self.buckets.values():
            ids.update(bucket['ids'])
        return len(ids)

    def lock_exist(self, total):
        """Keep the first full listing count for the rest of the scan."""
        if self.locked_exist is None and total is not None:
            self.locked_exist = int(total)

    def exist(self):
        if self.locked_exist is not None:
            return self.locked_exist
        known = [bucket['total'] for bucket in self.buckets.values() if bucket['total'] is not None]
        if not known:
            return None
        return sum(known)

    def totals_complete(self):
        if self.locked_exist is not None:
            return True
        if not self.buckets:
            return False
        if self.expected_buckets and len(self.buckets) < self.expected_buckets:
            return False
        return all(bucket['total'] is not None for bucket in self.buckets.values())

    def snapshot(self):
        exist = self.exist()
        found = self.found()
        percent = 0.0
        if exist:
            percent = min(100.0, round(100.0 * found / exist, 1))
        elif exist == 0:
            percent = 100.0
        eta = self.eta_seconds()
        if exist is None:
            message = 'Working…'
        else:
            counted = '' if self.totals_complete() else ' so far'
            message = (
                f'{exist} listings exist{counted}, {found} found, {self.ignored} ignored ({percent}%) '
                f'eta to completion: {format_eta(eta)}'
            )
        return {
            'exist': exist,
            'found': found,
            'ignored': self.ignored,
            'percent': percent,
            'eta_seconds': eta,
            'message': message,
            'phase': self.phase,
        }

    def emit(self):
        if self.on_progress:
            self.on_progress(self.snapshot())

    def eta_seconds(self):
        remaining_searches = 0
        if self.expected_buckets:
            remaining_searches += max(self.expected_buckets - len(self.buckets), 0)
        for bucket in self.buckets.values():
            if not bucket.get('collect', True):
                continue
            total = bucket['total']
            found = len(bucket['ids'])
            if total is None:
                remaining_searches += 1
                continue
            remaining_searches += expected_remaining_searches(total, found)
        unfetched = max(self.found() - self.fetched, 0)
        exist = self.exist()
        undiscovered = max((exist or 0) - self.found(), 0)
        remaining_fetches = math.ceil((unfetched + undiscovered) / FETCH_BATCH) if (unfetched or undiscovered) else 0
        remaining_fetches += math.ceil(self.recheck_remaining / FETCH_BATCH) if self.recheck_remaining else 0
        hold = trade_hold_remaining()
        search_gap = estimate_request_interval('search')
        fetch_gap = estimate_request_interval('fetch')
        return hold + remaining_searches * search_gap + remaining_fetches * fetch_gap


def list_leagues():
    """Return current PoE 2 trade leagues."""
    data = request_json(TRADE_LEAGUES, retries=1, timeout=8)
    leagues = []
    for row in data.get('result') or []:
        if row.get('realm') in (None, 'poe2'):
            leagues.append({'id': row.get('id'), 'name': row.get('text') or row.get('id')})
    return leagues


def scan_account(account, league, on_progress=None, on_update=None, indexed=None, merge_existing=False):
    """Collect publicly listed items, fetching and publishing as ids are discovered."""
    account = (account or '').strip()
    league = (league or '').strip()
    if not account:
        raise ValueError('Account name is required')
    if not league:
        raise ValueError('League is required')

    previous = store.load_listings()
    rules = load_rules()
    previous_items = list(previous.get('items') or [])
    kept_previous, removed = strip_ignored_items(previous_items, rules)
    session = {
        'account': account,
        'league': league,
        'indexed': indexed,
        'merge_existing': merge_existing,
        'baseline': list(kept_previous) if merge_existing else [],
        'ignore_rules': rules,
        'previous_scanned_at': previous.get('scanned_at'),
        'items': {},
        'fetched_ids': set(),
        'seen_ids': set(),
        'ignored_ids': set(),
        'query_id': None,
        'on_update': on_update,
        'published': False,
        'removed': 0,
        'purged': False,
    }
    if merge_existing:
        for item_id in _purged_ids(previous_items, kept_previous):
            session['ignored_ids'].add(item_id)
        for item in session['baseline']:
            item_id = item.get('id')
            if item_id:
                session['items'][item_id] = item
        if removed:
            session['purged'] = True
            _publish_listings(session, complete=False)
    elif previous_items:
        if removed:
            previous['items'] = kept_previous
            previous['item_count'] = len(kept_previous)
            previous['tabs'] = _tab_summary(kept_previous)
            store.save_listings(previous)

    progress = ScanProgress(on_progress)
    progress.emit()
    _collect_ids(account, league, progress, session, indexed=indexed)
    if merge_existing:
        _recheck_unseen(progress, session)
    payload = _publish_listings(session, complete=True)
    return payload


def update_window(scanned_at):
    """Return the smallest site listed-time filter that still covers time since last sync."""
    if not scanned_at:
        raise ValueError('Run a full scan before Update')
    scanned = _parse_time(scanned_at)
    if scanned is None:
        raise ValueError('Run a full scan before Update')
    elapsed = max((datetime.now(timezone.utc) - scanned).total_seconds(), 0) + 120
    windows = _indexed_windows()
    for option, seconds in windows:
        if elapsed <= seconds:
            return option
    return None


def refresh_listing_ids(ids=None, tab=None):
    """Return stored listing ids for one display item or one tab."""
    listings = store.load_listings()
    items = listings.get('items') or []
    known = {str(item.get('id')): item for item in items if item.get('id')}
    wanted = []
    seen = set()
    if ids:
        for raw in ids:
            item_id = str(raw or '').strip()
            if item_id and item_id in known and item_id not in seen:
                wanted.append(item_id)
                seen.add(item_id)
        return wanted
    tab_name = None if tab is None else str(tab)
    for item in items:
        item_id = str(item.get('id') or '').strip()
        if not item_id or item_id in seen:
            continue
        if tab_name not in (None, '', '__all__') and str(item.get('tab') or '') != tab_name:
            continue
        wanted.append(item_id)
        seen.add(item_id)
    return wanted


def refresh_listings(ids=None, tab=None, on_progress=None, on_update=None):
    """Fetch stored listing ids and update or drop them. Does not search the trade site."""
    wanted = refresh_listing_ids(ids=ids, tab=tab)
    if not wanted:
        raise ValueError('No listing ids to refresh')
    listings = store.load_listings()
    items = {str(item.get('id')): dict(item) for item in (listings.get('items') or []) if item.get('id')}
    rules = load_rules()
    total = len(wanted)
    checked = 0
    set_trade_activity('recheck', f'Refreshing 0 of {total} listings')
    if on_progress:
        on_progress({'found': 0, 'exist': total, 'percent': 0.0, 'message': f'Refreshing 0 of {total} listings'})
    for index in range(0, total, FETCH_BATCH):
        chunk = wanted[index:index + FETCH_BATCH]
        rows = _fetch_listing_rows(chunk)
        for offset, item_id in enumerate(chunk):
            row = rows[offset] if offset < len(rows) else None
            item = _live_listing(row)
            if item and item_ignored(item, rules):
                item = None
            if item:
                live_id = str(item.get('id') or item_id)
                if live_id != item_id:
                    items.pop(item_id, None)
                items[live_id] = item
            else:
                items.pop(item_id, None)
        checked = min(index + len(chunk), total)
        set_trade_activity('recheck', f'Refreshing {checked} of {total} listings')
        payload = _save_refreshed_listings(listings, items)
        if on_progress:
            on_progress({
                'found': checked,
                'exist': total,
                'percent': (checked / total) * 100.0,
                'message': f'Refreshing {checked} of {total} listings',
            })
        if on_update:
            on_update(payload)
    return _save_refreshed_listings(listings, items)


def _fetch_listing_rows(ids):
    """Fetch listing rows for stored ids without a search query."""
    joined = ','.join(ids)
    data = request_json(TRADE_FETCH + joined, retries=2, timeout=30)
    return list(data.get('result') or [])


def _save_refreshed_listings(listings, items):
    """Write refreshed listings and keep the last scan time."""
    kept = [item for item in items.values() if item.get('id')]
    kept, _removed = strip_ignored_items(kept)
    kept.sort(key=lambda row: (row.get('tab') or '', row.get('display_name') or ''))
    payload = {
        'scanned_at': listings.get('scanned_at'),
        'account': listings.get('account'),
        'league': listings.get('league'),
        'tabs': _tab_summary(kept),
        'items': kept,
        'item_count': len(kept),
        'indexed': listings.get('indexed'),
        'partial': False,
    }
    store.save_listings(payload)
    return payload


def format_eta(seconds):
    """Format an ETA in seconds for the status line."""
    if seconds is None:
        return '—'
    seconds = max(int(round(float(seconds))), 0)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f'{hours}h {minutes}m'
    if minutes:
        return f'{minutes}m {secs}s'
    return f'{secs}s'


def expected_remaining_searches(total, found, cap=SEARCH_CAP):
    """Estimate remaining 100-id random draws needed to see every listing in a bucket."""
    total = int(total or 0)
    found = int(found or 0)
    if total <= 0 or found >= total:
        return 0
    if total <= cap:
        return 0 if found >= total else 1
    missing = float(total - found)
    draws = 0
    while missing > 0.5 and draws < 10000:
        expected_new = min(cap, total) * (missing / float(total))
        if expected_new <= 0:
            break
        missing -= expected_new
        draws += 1
    return draws


def _collect_ids(account, league, progress, session, indexed=None):
    """Read the full listing count first, then split priced and unpriced draws."""
    extra_base = {}
    if indexed:
        extra_base['indexed'] = indexed
    first_extra = dict(extra_base, sale_type='any')
    progress.expected_buckets = 1
    progress.bucket('any:all')
    progress.emit()
    _search_bucket(account, league, first_extra, progress, session, 'any:all')
    total = int(progress.bucket('any:all').get('total') or 0)
    progress.lock_exist(total)
    progress.bucket('any:all')['collect'] = False
    progress.emit()
    if total <= SEARCH_CAP:
        return
    jobs = [
        (dict(extra_base, sale_type='priced'), 'priced:any'),
        (dict(extra_base, sale_type='unpriced'), 'unpriced:any'),
    ]
    progress.expected_buckets = 1 + len(jobs)
    for extra, name in jobs:
        progress.bucket(name)
    progress.emit()
    for extra, name in jobs:
        _search_bucket(account, league, extra, progress, session, name)
    for extra, name in jobs:
        _draw_bucket(account, league, extra, progress, session, name)


def _search_bucket(account, league, extra, progress, session, name):
    """Run one search, fetch newly discovered ids, and publish the visible listings."""
    bucket = progress.bucket(name)
    data = _search(account, league, extra)
    query_id = data.get('id')
    if query_id:
        session['query_id'] = query_id
    result = list(data.get('result') or [])
    total = int(data.get('total') or 0)
    if bucket['total'] is None:
        bucket['total'] = total
    before = len(bucket['ids'])
    new_ids = []
    for item_id in result:
        session['seen_ids'].add(item_id)
        if item_id not in bucket['ids']:
            # Keep ignored listing ids in the bucket so discovery can finish.
            bucket['ids'][item_id] = query_id
            if item_id in session['ignored_ids']:
                _remember_ignored_id(session, item_id)
            else:
                new_ids.append(item_id)
        elif item_id not in session['fetched_ids'] and item_id not in session['ignored_ids']:
            new_ids.append(item_id)
    progress.emit()
    if new_ids:
        _fetch_discovered(new_ids, query_id, progress, session)
    return len(bucket['ids']) - before


def _bucket_complete(bucket):
    """A bucket is complete when every search id has been seen, including ignored listings."""
    total = int(bucket.get('total') or 0)
    found = len(bucket.get('ids') or {})
    return total <= 0 or found >= total


def _draw_bucket(account, league, extra, progress, session, name):
    """Repeat the same search until every listing in the bucket has been seen."""
    bucket = progress.bucket(name)
    empty_streak = 0
    while not _bucket_complete(bucket):
        gained = _search_bucket(account, league, extra, progress, session, name)
        total = int(bucket.get('total') or 0)
        if _bucket_complete(bucket):
            return
        if gained == 0:
            empty_streak += 1
            if empty_streak >= STALL_LIMIT:
                raise RuntimeError(
                    f'Search stalled after {progress.found()} discoveries: '
                    f'{name} bucket still missing {total - len(bucket["ids"])} of {total} listings'
                )
        else:
            empty_streak = 0


def _search(account, league, extra):
    trade_filters = {'account': {'input': account}}
    sale_type = extra.get('sale_type')
    if sale_type == 'unpriced':
        trade_filters['sale_type'] = {'option': 'unpriced'}
    elif sale_type == 'any':
        trade_filters['sale_type'] = {'option': 'any'}
    if extra.get('indexed'):
        trade_filters['indexed'] = {'option': extra['indexed']}

    filters = {'trade_filters': {'filters': trade_filters}}
    if extra.get('category'):
        filters['type_filters'] = {'filters': {'category': {'option': extra['category']}}}
    body = {
        'query': {
            'status': {'option': 'any'},
            'filters': filters,
        },
        'sort': {'price': 'asc'},
    }
    url = TRADE_SEARCH + urllib.parse.quote(league)
    return request_json(url, method='POST', payload=body, retries=2, timeout=30)


def _fetch_discovered(ids, query_id, progress, session):
    """Fetch newly discovered ids in site-sized batches and publish after each batch."""
    ignored = session.get('ignored_ids') or set()
    pending = [
        item_id for item_id in ids
        if item_id not in session['fetched_ids'] and item_id not in ignored
    ]
    for index in range(0, len(pending), FETCH_BATCH):
        chunk = pending[index:index + FETCH_BATCH]
        joined = ','.join(chunk)
        url = TRADE_FETCH + joined + '?query=' + urllib.parse.quote(str(query_id))
        data = request_json(url, retries=2, timeout=30)
        rows = list(data.get('result') or [])
        for index, item_id in enumerate(chunk):
            row = rows[index] if index < len(rows) else None
            item = _live_listing(row)
            if item and item_ignored(item, session.get('ignore_rules')):
                _remember_ignored_id(session, item_id, item.get('id'))
                item = None
            if item:
                live_id = item.get('id') or item_id
                session['items'][live_id] = item
            elif item_id in session['items']:
                session['items'].pop(item_id, None)
                session['removed'] = int(session.get('removed') or 0) + 1
            session['fetched_ids'].add(item_id)
        progress.fetched = len(session['fetched_ids'])
        progress.ignored = _ignored_count(session)
        progress.phase = 'fetch'
        progress.emit()
        _publish_listings(session, complete=False)


def _recheck_unseen(progress, session):
    """Fetch cached listing ids the Update search did not return, and drop confirmed removals."""
    unseen_items = []
    unseen_ids = set()
    ignored = session.get('ignored_ids') or set()
    for item in session.get('baseline') or []:
        item_id = item.get('id')
        if item_id and item_id not in session['seen_ids'] and item_id not in ignored and item_id not in unseen_ids:
            unseen_items.append(item)
            unseen_ids.add(item_id)
    values = _matched_total_values()
    unseen_items.sort(key=lambda item: _existing_total_value(item, values), reverse=True)
    unseen = [item.get('id') for item in unseen_items]
    query_id = session.get('query_id')
    progress.recheck_remaining = len(unseen)
    progress.phase = 'recheck'
    progress.emit()
    if not unseen:
        return
    if not query_id:
        raise RuntimeError('Update could not recheck existing listings because the search id was missing')
    total = len(unseen)
    set_trade_activity('recheck', f'Checking on 0 of {total} existing items')
    for index in range(0, total, FETCH_BATCH):
        chunk = unseen[index:index + FETCH_BATCH]
        checked = min(index + len(chunk), total)
        set_trade_activity('recheck', f'Checking on {checked} of {total} existing items')
        found = _fetch_listing_batch(chunk, query_id)
        for item_id in chunk:
            item = found.get(item_id)
            if item and item_ignored(item, session.get('ignore_rules')):
                _remember_ignored_id(session, item_id, item.get('id'))
                item = None
            if item:
                session['items'][item_id] = item
            elif item_id in session['items']:
                session['items'].pop(item_id, None)
                session['removed'] = int(session.get('removed') or 0) + 1
            session['fetched_ids'].add(item_id)
        progress.recheck_remaining = max(len(unseen) - (index + len(chunk)), 0)
        progress.fetched = len(session['fetched_ids'])
        progress.ignored = _ignored_count(session)
        progress.emit()
        _publish_listings(session, complete=False)
    set_trade_activity('fetch', 'Fetching listings')


def _matched_total_values():
    """Return current total values keyed by listing id."""
    matched = store.load_matched()
    values = {}
    for row in (matched.get('priced') or []) + (matched.get('unpriced') or []):
        item_id = row.get('id')
        if item_id:
            values[str(item_id)] = _row_total_value(row)
    return values


def _existing_total_value(item, values):
    """Return the current total value used to order an existing listing recheck."""
    item_id = str((item or {}).get('id') or '')
    if item_id in values:
        return values[item_id]
    return _row_total_value(item)


def _row_total_value(row):
    """Return computed total value, or listed total when the item is unpriced."""
    row = row or {}
    if row.get('total_divine') is not None:
        try:
            return float(row.get('total_divine'))
        except (TypeError, ValueError):
            pass
    if row.get('listed_divine') is not None:
        try:
            return float(row.get('listed_divine'))
        except (TypeError, ValueError):
            pass
    return 0.0


def _fetch_listing_batch(ids, query_id):
    """Fetch up to 10 listing ids. Missing or gone rows are omitted so callers can drop them."""
    joined = ','.join(ids)
    url = TRADE_FETCH + joined + '?query=' + urllib.parse.quote(str(query_id))
    data = request_json(url, retries=2, timeout=30)
    found = {}
    for row in data.get('result') or []:
        item = _live_listing(row)
        item_id = (item or {}).get('id')
        if item_id:
            found[item_id] = item
    return found


def _live_listing(row):
    """Return a normalized listing, or None when the trade site reports it gone."""
    if not row or row.get('gone'):
        return None
    return _normalize_item(row)


def _purged_ids(previous_items, kept_items):
    """Return stored listing ids dropped by the current ignore filters."""
    kept_ids = {item.get('id') for item in kept_items or [] if item.get('id')}
    purged = []
    for item in previous_items or []:
        item_id = item.get('id')
        if item_id and item_id not in kept_ids and item_id not in purged:
            purged.append(item_id)
    return purged


def _remember_ignored_id(session, item_id, live_id=None):
    """Keep a filtered-out listing id for discovery, and drop the listing itself."""
    ignored = session.setdefault('ignored_ids', set())
    ignored_found = session.setdefault('ignored_found_ids', set())
    if item_id:
        ignored_found.add(item_id)
        ignored.add(item_id)
        if item_id in session['items']:
            session['items'].pop(item_id, None)
            session['removed'] = int(session.get('removed') or 0) + 1
    if live_id and live_id != item_id:
        ignored.add(live_id)
        if live_id in session['items']:
            session['items'].pop(live_id, None)
            session['removed'] = int(session.get('removed') or 0) + 1


def _ignored_count(session):
    """Return how many discovered listings matched the ignore rules."""
    return len(session.get('ignored_found_ids') or set())


def _kept_listings(session):
    """Return listings that should be written, without filtered-out ids."""
    ignored = session.get('ignored_ids') or set()
    kept = []
    for item in session['items'].values():
        item_id = item.get('id')
        if item_id and item_id in ignored:
            continue
        kept.append(item)
    items, _removed = strip_ignored_items(kept, session.get('ignore_rules'))
    return items


def _publish_listings(session, complete=False):
    """Save the listings discovered so far and notify the UI."""
    items = _kept_listings(session)
    session['items'] = {item.get('id'): item for item in items if item.get('id')}
    items.sort(key=lambda row: (row.get('tab') or '', row.get('display_name') or ''))
    tabs = _tab_summary(items)
    payload = {
        'scanned_at': store.now_iso() if complete else session.get('previous_scanned_at'),
        'account': session['account'],
        'league': session['league'],
        'tabs': tabs,
        'items': items,
        'item_count': len(items),
        'indexed': session.get('indexed'),
        'partial': not complete,
    }
    if complete or items or session.get('published') or session.get('purged'):
        store.save_listings(payload)
        session['published'] = True
        if session.get('on_update'):
            session['on_update'](payload)
    return payload


def _indexed_windows():
    cached = store.read_json('trade_filters.json', {})
    windows = []
    for row in cached.get('indexed') or []:
        option = row.get('id')
        seconds = row.get('seconds')
        if option and seconds:
            windows.append((option, int(seconds)))
    return windows or list(INDEXED_WINDOWS)


def _parse_time(value):
    text = str(value or '').strip()
    if not text:
        return None
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _normalize_item(row):
    listing = row.get('listing') or {}
    item = row.get('item') or {}
    stash = listing.get('stash') or {}
    price = listing.get('price') or {}
    name = (item.get('name') or '').strip()
    type_line = (item.get('typeLine') or '').strip()
    base_type = (item.get('baseType') or type_line).strip()
    display = f'{name} {type_line}'.strip() if name else type_line or base_type
    stack = item.get('stackSize') or 1
    try:
        stack = int(stack)
    except (TypeError, ValueError):
        stack = 1
    listed_amount = price.get('amount')
    listed_currency = price.get('currency')
    listed_type = price.get('type')
    note = item.get('note') or ''
    extras = _item_filter_fields(item)
    if listed_amount in (None, '') or not listed_currency:
        parsed = _price_from_note(note)
        if parsed:
            listed_amount = parsed['amount']
            listed_currency = parsed['currency']
            listed_type = listed_type or parsed['type']
    return {
        'id': row.get('id') or item.get('id'),
        'name': name,
        'type_line': type_line,
        'base_type': base_type,
        'display_name': display,
        'match_name': name or type_line or base_type,
        'rarity': item.get('rarity') or '',
        'identified': bool(item.get('identified', True)),
        'ilvl': item.get('ilvl'),
        'stack': stack,
        'icon': item.get('icon'),
        'note': note,
        'tab': stash.get('name') or 'Unknown',
        'x': stash.get('x'),
        'y': stash.get('y'),
        'listed_amount': listed_amount,
        'listed_currency': listed_currency,
        'listed_type': listed_type,
        'listed_price': listed_price_text(listed_amount, listed_currency),
        'indexed': listing.get('indexed'),
        'frame_type': item.get('frameType'),
        'corrupted': bool(item.get('corrupted')),
        'category': extras.get('category') or catalog_category({
            'base_type': base_type,
            'type_line': type_line,
        }) or '',
        'quality': extras.get('quality'),
        'gem_level': extras.get('gem_level'),
        'gem_sockets': extras.get('gem_sockets'),
        'req_level': extras.get('req_level'),
        'map_tier': extras.get('map_tier'),
        'fractured': bool(item.get('fractured')),
        'mirrored': bool(item.get('mirrored')),
        'sanctified': bool(item.get('sanctified')),
        'foil': bool(item.get('foilVariation') or item.get('foil')),
        **_item_display_fields(item),
    }


def listing_needs_details(item):
    """Return True when a stored listing is missing popup display metadata."""
    if not item:
        return False
    if not item.get('detail_ready'):
        return True
    return 'granted_skills' not in item


def _item_display_fields(item):
    """Keep the trade fields needed to draw an item popup."""
    return {
        'detail_ready': True,
        'properties': _plain_stat_lines(item.get('properties')),
        'additional_properties': _plain_stat_lines(item.get('additionalProperties')),
        'requirements': _plain_stat_lines(item.get('requirements')),
        'implicit_mods': _plain_mods(item.get('implicitMods')),
        'explicit_mods': _plain_mods(item.get('explicitMods')),
        'enchant_mods': _plain_mods(item.get('enchantMods')),
        'crafted_mods': _plain_mods(item.get('craftedMods')),
        'fractured_mods': _plain_mods(item.get('fracturedMods')),
        'desecrated_mods': _plain_mods(item.get('desecratedMods')),
        'rune_mods': _plain_mods(item.get('runeMods')),
        'utility_mods': _plain_mods(item.get('utilityMods')),
        'flavour_text': _plain_mods(item.get('flavourText')),
        'descr_text': _plain_text(item.get('descrText')),
        'sec_descr_text': _plain_text(item.get('secDescrText')),
        'sockets': _plain_sockets(item.get('sockets')),
        'gem_tabs': _plain_gem_tabs(item.get('gemTabs')),
        'granted_skills': _plain_granted_skills(item),
        'max_stack': item.get('maxStackSize'),
        'inventory_w': item.get('w'),
        'inventory_h': item.get('h'),
        'duplicated': bool(item.get('duplicated')),
        'split': bool(item.get('split')),
        'unidentified_tier': item.get('unidentifiedTier'),
    }


def _plain_stat_lines(rows):
    lines = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        values = []
        for value in row.get('values') or []:
            if isinstance(value, (list, tuple)) and value:
                text = _plain_text(value[0])
            else:
                text = _plain_text(value)
            if text:
                values.append(text)
        name = _plain_text(row.get('name'))
        if not name and not values:
            continue
        lines.append({
            'name': name,
            'values': values,
            'display_mode': row.get('displayMode'),
        })
    return lines


def _plain_mods(rows):
    lines = []
    for row in rows or []:
        if isinstance(row, dict):
            text = _plain_text(row.get('description') or row.get('text') or row.get('name'))
        else:
            text = _plain_text(row)
        if text:
            lines.append(text)
    return lines


def _plain_sockets(rows):
    sockets = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        sockets.append({
            'group': row.get('group'),
            'attr': row.get('attr') or '',
            's_colour': row.get('sColour') or '',
        })
    return sockets


def _plain_granted_skills(item):
    """Keep granted skill lines and the matching skill text from a trade item."""
    item = item or {}
    socketed = [row for row in (item.get('socketedItems') or []) if isinstance(row, dict)]
    skills = []
    for row in item.get('grantedSkills') or []:
        if not isinstance(row, dict):
            name = _plain_text(row)
            if name:
                skills.append({'text': name, 'name': name, 'level': None, 'icon': '', 'description': '', 'gem_tabs': []})
            continue
        label = _plain_text(row.get('name'))
        values = []
        for value in row.get('values') or []:
            if isinstance(value, (list, tuple)) and value:
                text = _plain_text(value[0])
            else:
                text = _plain_text(value)
            if text:
                values.append(text)
        grant = ', '.join(values)
        text = f'{label}: {grant}' if label and grant else (label or grant)
        if not text:
            continue
        skill_name, level = _granted_skill_identity(grant)
        detail = _granted_skill_detail(socketed, skill_name)
        skills.append({
            'text': text,
            'name': skill_name or grant or label,
            'level': level,
            'icon': row.get('icon') or '',
            'description': detail.get('description') or '',
            'gem_tabs': detail.get('gem_tabs') or [],
        })
    return skills


def _granted_skill_identity(grant):
    """Read the skill name and level from a Grants Skill value."""
    text = str(grant or '').strip()
    match = re.match(r'level\s+(\d+)\s+(.+)$', text, re.IGNORECASE)
    if match:
        return match.group(2).strip(), int(match.group(1))
    return text, None


def _granted_skill_detail(socketed, skill_name):
    """Return stored skill text for a granted skill when the trade payload includes it."""
    wanted = str(skill_name or '').strip().lower()
    if not wanted:
        return {}
    for row in socketed or []:
        names = {
            str(row.get('typeLine') or '').strip().lower(),
            str(row.get('baseType') or '').strip().lower(),
            str(row.get('name') or '').strip().lower(),
        }
        if wanted not in names:
            continue
        description = _plain_text(row.get('secDescrText') or '')
        if not description:
            descr = _plain_text(row.get('descrText') or '')
            if descr and 'skills panel' not in descr.lower():
                description = descr
        return {
            'description': description,
            'gem_tabs': _plain_gem_tabs(row.get('gemTabs')),
        }
    return {}


def _plain_gem_tabs(rows):
    tabs = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        page_properties = []
        stats = []
        for page in row.get('pages') or []:
            if not isinstance(page, dict):
                continue
            page_properties.extend(_plain_stat_lines(page.get('properties')))
            for stat in page.get('stats') or []:
                text = _plain_text(stat)
                if text:
                    stats.append(text)
        tabs.append({
            'name': _plain_text(row.get('name')),
            'properties': _plain_stat_lines(row.get('properties')) + page_properties,
            'descr_text': _plain_text(row.get('descrText') or row.get('secDescrText')),
            'stats': stats,
        })
    return tabs


def _plain_text(value):
    text = str(value or '')
    text = re.sub(r'<[^>]+>', '', text)
    text = re.sub(r'\[([^\]|]+)\|([^\]]+)\]', r'\2', text)
    text = re.sub(r'\[([^\]]+)\]', r'\1', text)
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    return ' '.join(text.split())


def _item_filter_fields(item):
    """Read trade filter fields from a fetched item payload."""
    extras = {
        'category': _category_from_item(item),
        'quality': None,
        'gem_level': None,
        'gem_sockets': None,
        'req_level': None,
        'map_tier': None,
    }
    sockets = item.get('gemSockets') or item.get('sockets') or []
    if isinstance(sockets, list) and sockets:
        extras['gem_sockets'] = len(sockets)
    for prop in item.get('properties') or []:
        name = str(prop.get('name') or '').lower()
        values = prop.get('values') or []
        text = ''
        if values and values[0]:
            text = str(values[0][0] or '')
        number = _first_number(text)
        if 'quality' in name and extras['quality'] is None:
            extras['quality'] = number
        elif name == 'level' and extras['gem_level'] is None:
            extras['gem_level'] = number
        elif 'waystone tier' in name or name == 'map tier':
            extras['map_tier'] = number
    if extras['gem_level'] is None:
        extras['gem_level'] = uncut_gem_level(item)
    for req in item.get('requirements') or []:
        if str(req.get('name') or '').lower() == 'level':
            values = req.get('values') or []
            if values and values[0]:
                extras['req_level'] = _first_number(values[0][0])
    return extras


def _category_from_item(item):
    category = item.get('category')
    if isinstance(category, dict):
        for key, value in category.items():
            if value:
                return str(key)
        return ''
    return str(category or '').strip()


def _first_number(value):
    text = str(value or '')
    digits = []
    for char in text:
        if char.isdigit() or (char == '.' and digits):
            digits.append(char)
        elif digits:
            break
    if not digits:
        return None
    try:
        return float(''.join(digits))
    except ValueError:
        return None


NOTE_PRICE = re.compile(
    r'~?\s*(b/o|price)\s+([0-9]*\.?[0-9]+)\s+([A-Za-z][A-Za-z0-9_-]*)',
    re.IGNORECASE,
)


def listed_price_text(amount, currency):
    """Return the stored listed price as amount plus currency."""
    if amount in (None, '') or not currency:
        return None
    try:
        number = float(amount)
    except (TypeError, ValueError):
        return None
    text = str(int(number)) if number.is_integer() else str(number)
    return f'{text} {currency}'


def _price_from_note(note):
    """Read a listed price from a trade note when the fetch payload omitted it."""
    match = NOTE_PRICE.search(str(note or ''))
    if not match:
        return None
    try:
        amount = float(match.group(2))
    except (TypeError, ValueError):
        return None
    return {
        'type': '~' + match.group(1).lower(),
        'amount': amount,
        'currency': match.group(3).lower(),
    }


def fill_listed_price(item):
    """Ensure a stored listing has listed amount, currency, and display text."""
    if not isinstance(item, dict):
        return item
    amount = item.get('listed_amount')
    currency = item.get('listed_currency')
    listed_type = item.get('listed_type')
    if amount in (None, '') or not currency:
        parsed = _price_from_note(item.get('note') or '')
        if parsed:
            amount = parsed['amount']
            currency = parsed['currency']
            listed_type = listed_type or parsed['type']
            item['listed_amount'] = amount
            item['listed_currency'] = currency
            item['listed_type'] = listed_type
    item['listed_price'] = listed_price_text(amount, currency)
    return item


def _tab_summary(items):
    tabs = {}
    for item in items:
        name = item.get('tab') or 'Unknown'
        tabs.setdefault(name, {'name': name, 'count': 0})
        tabs[name]['count'] += 1
    return sorted(tabs.values(), key=lambda row: row['name'].lower())
