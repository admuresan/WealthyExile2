# Read ARCHITECTURE.md before making changes.
"""Background listing scan so the UI can show progress, stop, and inspect errors."""
import copy
import threading

from app.services import store
from app.services.http_client import (
    HttpError,
    RequestCancelled,
    clear_trade_activity,
    current_trade_activity,
    set_cancel_check,
    set_trade_activity,
)
from app.services.listings import refresh_listing_ids, refresh_listings, scan_account, update_window
from app.services.matcher import catalog_rows, match_current
from app.services.prices import auto_refresh_seconds, prices_are_fresh, refresh_prices
from app.services.snapshots import list_snapshots, record_snapshot, wealth_series

_LOCK = threading.Lock()
_SCAN_SNAPSHOT_ID = None
_JOB = {
    'running': False,
    'cancel': False,
    'mode': None,
    'exist': None,
    'found': 0,
    'percent': 0.0,
    'eta_seconds': None,
    'message': '',
    'error': False,
    'error_detail': None,
    'stopped': False,
    'result': None,
    'live': None,
    'client_id': None,
}


def _owns_job(client_id):
    owner = _JOB.get('client_id')
    return bool(owner) and owner == (client_id or '')


def _public_status():
    return {
        'ok': True,
        'running': False,
        'cancel': False,
        'mode': None,
        'exist': None,
        'found': 0,
        'percent': 0.0,
        'eta_seconds': None,
        'message': '',
        'error': False,
        'error_detail': None,
        'stopped': False,
        'result': None,
        'live': None,
        'activity': '',
        'activity_kind': '',
        'wait_until': 0,
        'wait_seconds': 0,
    }


def scan_running():
    """Return whether any browser currently has a scan in progress."""
    with _LOCK:
        return bool(_JOB.get('running'))


def job_status(client_id=None):
    """Return scan status for the browser that started the job."""
    with _LOCK:
        if _JOB.get('client_id') and not _owns_job(client_id):
            return _public_status()
        payload = dict(_JOB)
        payload['ok'] = True
        payload.pop('client_id', None)
    activity = current_trade_activity()
    payload['activity'] = activity.get('text') or ''
    payload['activity_kind'] = activity.get('kind') or ''
    payload['wait_until'] = activity.get('wait_until') or 0
    payload['wait_seconds'] = activity.get('wait_seconds') or 0
    return payload


def reset_job(client_id=None):
    """Clear finished scan job state after the cache is wiped."""
    with _LOCK:
        if _JOB['running']:
            if _JOB.get('client_id') and not _owns_job(client_id):
                raise ValueError('A scan is already running')
            raise ValueError('Stop the scan before clearing the cache')
        _JOB.update({
            'running': False,
            'cancel': False,
            'mode': None,
            'exist': None,
            'found': 0,
            'percent': 0.0,
            'eta_seconds': None,
            'message': '',
            'error': False,
            'error_detail': None,
            'stopped': False,
            'result': None,
            'live': None,
            'client_id': None,
        })
    return job_status(client_id)


def request_stop(client_id=None):
    """Ask the running scan to stop at the next wait or request."""
    with _LOCK:
        running = bool(_JOB['running']) and _owns_job(client_id)
        if running:
            _JOB['cancel'] = True
            _JOB['message'] = _JOB.get('message') or 'Stopping scan…'
    if running:
        set_trade_activity('stop', 'Stopping scan')
    return job_status(client_id)


def start_refresh(ids=None, tab=None, client_id=None):
    """Start a fetch-only refresh for stored listing ids."""
    client_id = (client_id or '').strip()
    if not client_id:
        raise ValueError('Browser cache id is required')
    cache = copy.deepcopy(store.export_workspace())
    if not refresh_listing_ids(ids=ids, tab=tab):
        raise ValueError('No listing ids to refresh')
    with _LOCK:
        if _JOB['running']:
            raise ValueError('A scan is already running')
        _JOB.update({
            'running': True,
            'cancel': False,
            'mode': 'refresh',
            'exist': None,
            'found': 0,
            'percent': 0.0,
            'eta_seconds': None,
            'message': 'Working…',
            'error': False,
            'error_detail': None,
            'stopped': False,
            'result': None,
            'live': None,
            'client_id': client_id,
        })
    set_trade_activity('start', 'Starting listing refresh')
    thread = threading.Thread(
        target=_run_refresh,
        args=(ids, tab, cache),
        daemon=True,
    )
    thread.start()
    return job_status(client_id)


def start_scan(mode, account, league, match_after=True, refresh_if_needed=False, client_id=None):
    """Start a full scan, update, or scan-and-match job."""
    account = (account or '').strip()
    league = (league or '').strip()
    client_id = (client_id or '').strip()
    if not account:
        raise ValueError('Account name is required')
    if not league:
        raise ValueError('League is required')
    if not client_id:
        raise ValueError('Browser cache id is required')
    cache = copy.deepcopy(store.export_workspace())
    with _LOCK:
        if _JOB['running']:
            raise ValueError('A scan is already running')
        _JOB.update({
            'running': True,
            'cancel': False,
            'mode': mode,
            'exist': None,
            'found': 0,
            'percent': 0.0,
            'eta_seconds': None,
            'message': 'Working…',
            'error': False,
            'error_detail': None,
            'stopped': False,
            'result': None,
            'live': None,
            'client_id': client_id,
        })
    global _SCAN_SNAPSHOT_ID
    _SCAN_SNAPSHOT_ID = None
    set_trade_activity('start', 'Starting scan')
    thread = threading.Thread(
        target=_run_scan,
        args=(mode, account, league, match_after, refresh_if_needed, cache),
        daemon=True,
    )
    thread.start()
    return job_status(client_id)


def _cancelled():
    with _LOCK:
        return bool(_JOB.get('cancel'))


def _on_progress(snapshot):
    with _LOCK:
        if not _JOB['running']:
            return
        _JOB['exist'] = snapshot.get('exist')
        _JOB['found'] = snapshot.get('found') or 0
        _JOB['percent'] = snapshot.get('percent') or 0.0
        _JOB['eta_seconds'] = snapshot.get('eta_seconds')
        _JOB['message'] = snapshot.get('message') or _JOB['message']


def _record_scan_snapshot(matched):
    """Create the scan snapshot on the first results, then keep updating that same snapshot."""
    global _SCAN_SNAPSHOT_ID
    if not _SCAN_SNAPSHOT_ID and not (matched.get('priced') or matched.get('unpriced')):
        return
    snapshot = record_snapshot(
        matched,
        replace_id=_SCAN_SNAPSHOT_ID,
        merge_items=False,
        append=not _SCAN_SNAPSHOT_ID,
        kind='listings',
    )
    _SCAN_SNAPSHOT_ID = snapshot.get('id')


def _on_update(listings):
    matched = match_current(snapshot=False)
    _record_scan_snapshot(matched)
    live = _action_payload(matched, listings={
        'scanned_at': listings.get('scanned_at'),
        'item_count': listings.get('item_count'),
        'tabs': listings.get('tabs'),
    })
    with _LOCK:
        if _JOB['running']:
            _JOB['live'] = live


def _run_refresh(ids, tab, cache):
    store.begin_workspace(cache)
    set_cancel_check(_cancelled)
    found = 0
    try:
        def on_progress(snapshot):
            _on_progress(snapshot)

        def on_update(listings):
            matched = match_current(snapshot=False)
            live = _action_payload(matched, listings={
                'scanned_at': listings.get('scanned_at'),
                'item_count': listings.get('item_count'),
                'tabs': listings.get('tabs'),
            })
            with _LOCK:
                if _JOB['running']:
                    _JOB['live'] = live

        payload = refresh_listings(ids=ids, tab=tab, on_progress=on_progress, on_update=on_update)
        found = payload.get('item_count') or 0
        matched = match_current(snapshot=True, kind='listings')
        result = _action_payload(matched, listings={
            'scanned_at': payload.get('scanned_at'),
            'item_count': payload.get('item_count'),
            'tabs': payload.get('tabs'),
        })
        with _LOCK:
            _JOB.update({
                'running': False,
                'cancel': False,
                'found': found,
                'percent': 100.0,
                'eta_seconds': 0,
                'message': 'Ready',
                'error': False,
                'error_detail': None,
                'stopped': False,
                'result': result,
                'live': result,
            })
    except RequestCancelled:
        found = _current_found()
        with _LOCK:
            live = _JOB.get('live')
            _JOB.update({
                'running': False,
                'cancel': False,
                'message': f'Refresh stopped after {found} listings',
                'error': False,
                'error_detail': None,
                'stopped': True,
                'result': live,
            })
    except Exception as exc:
        found = _current_found()
        detail = str(exc)
        if isinstance(exc, HttpError) and exc.status:
            detail = f'HTTP {exc.status}: {detail}' if not detail.startswith('HTTP ') else detail
        with _LOCK:
            live = _JOB.get('live')
            _JOB.update({
                'running': False,
                'cancel': False,
                'message': 'Refresh errored',
                'error': True,
                'error_detail': detail,
                'stopped': False,
                'result': live,
            })
    finally:
        set_cancel_check(None)
        clear_trade_activity()
        store.end_workspace()


def _run_scan(mode, account, league, match_after, refresh_if_needed, cache):
    store.begin_workspace(cache)
    set_cancel_check(_cancelled)
    found = 0
    try:
        store.save_settings(account, league)
        indexed = None
        merge_existing = False
        if mode == 'update':
            listings = store.load_listings()
            indexed = update_window(listings.get('scanned_at'))
            if indexed is None:
                mode = 'full'
            else:
                merge_existing = True
        if refresh_if_needed:
            settings = store.load_settings()
            max_age = auto_refresh_seconds(settings.get('price_refresh_hours'))
            if not prices_are_fresh(league, max_age):
                refresh_prices(league)
        payload = scan_account(
            account,
            league,
            on_progress=_on_progress,
            on_update=_on_update,
            indexed=indexed,
            merge_existing=merge_existing,
        )
        found = payload.get('item_count') or 0
        matched = match_current(snapshot=False) if match_after else store.load_matched()
        if match_after:
            _record_scan_snapshot(matched)
        result = _action_payload(matched, listings={
            'scanned_at': payload.get('scanned_at'),
            'item_count': payload.get('item_count'),
            'tabs': payload.get('tabs'),
        })
        with _LOCK:
            _JOB.update({
                'running': False,
                'cancel': False,
                'found': found,
                'percent': 100.0,
                'eta_seconds': 0,
                'message': 'Ready',
                'error': False,
                'error_detail': None,
                'stopped': False,
                'result': result,
                'live': result,
            })
    except RequestCancelled:
        found = _current_found()
        with _LOCK:
            live = _JOB.get('live')
            _JOB.update({
                'running': False,
                'cancel': False,
                'message': f'Scan stopped after {found} discoveries',
                'error': False,
                'error_detail': None,
                'stopped': True,
                'result': live,
            })
    except Exception as exc:
        found = _current_found()
        detail = str(exc)
        if isinstance(exc, HttpError) and exc.status:
            detail = f'HTTP {exc.status}: {detail}' if not detail.startswith('HTTP ') else detail
        with _LOCK:
            live = _JOB.get('live')
            _JOB.update({
                'running': False,
                'cancel': False,
                'message': f'Scan errored after {found} discoveries',
                'error': True,
                'error_detail': detail,
                'stopped': False,
                'result': live,
            })
    finally:
        set_cancel_check(None)
        clear_trade_activity()
        store.end_workspace()


def _current_found():
    with _LOCK:
        return int(_JOB.get('found') or 0)


def _action_payload(matched, listings=None):
    payload = {
        'ok': True,
        'matched': matched,
        'price_catalog': catalog_rows(),
        'snapshots': list_snapshots(),
        'wealth_series': wealth_series(),
        'overrides': store.load_overrides(),
        'manuals': store.load_manuals(),
    }
    if listings is not None:
        payload['listings'] = listings
    payload['cache'] = store.export_workspace()
    return payload
