# Read ARCHITECTURE.md before making changes.
"""Refresh poe.ninja prices about once an hour while the app is running."""
import os
import threading
import time

from app.services import store
from app.services.http_client import HttpError
from app.services.matcher import match_current
from app.services.prices import prices_are_fresh, refresh_prices
from app.services.scan_job import job_status

CHECK_SECONDS = 60
START_DELAY_SECONDS = 20
FAILURE_BACKOFF_SECONDS = 900

_STARTED = False
_START_LOCK = threading.Lock()
_STATE_LOCK = threading.Lock()
_STATE = {
    'running': False,
    'last_error': '',
    'retry_after': 0.0,
}


def start_price_scheduler():
    """Start the hourly refresh loop once in the serving process."""
    global _STARTED
    if not _should_start():
        return
    with _START_LOCK:
        if _STARTED:
            return
        _STARTED = True
    thread = threading.Thread(target=_loop, name='price-scheduler', daemon=True)
    thread.start()


def scheduler_status():
    """Return whether an automatic price refresh is in progress."""
    with _STATE_LOCK:
        return {
            'running': bool(_STATE['running']),
            'last_error': _STATE.get('last_error') or '',
        }


def maybe_auto_refresh():
    """Refresh prices when a league is saved and the last download is at least an hour old."""
    settings = store.load_settings()
    league = (settings.get('league') or '').strip()
    if not league:
        return False
    if job_status().get('running'):
        return False
    if prices_are_fresh(league):
        return False
    with _STATE_LOCK:
        if _STATE['running']:
            return False
        if time.time() < float(_STATE.get('retry_after') or 0):
            return False
        _STATE['running'] = True
        _STATE['last_error'] = ''
    try:
        print(f'auto price refresh starting for {league}', flush=True)
        refresh_prices(league)
        if not job_status().get('running'):
            match_current()
        print('auto price refresh finished', flush=True)
        return True
    except (ValueError, HttpError, OSError) as exc:
        with _STATE_LOCK:
            _STATE['last_error'] = str(exc)
            _STATE['retry_after'] = time.time() + FAILURE_BACKOFF_SECONDS
        print(f'auto price refresh failed: {exc}', flush=True)
        return False
    finally:
        with _STATE_LOCK:
            _STATE['running'] = False


def _loop():
    time.sleep(START_DELAY_SECONDS)
    while True:
        try:
            maybe_auto_refresh()
        except Exception as exc:
            print(f'auto price refresh loop error: {exc}', flush=True)
        time.sleep(CHECK_SECONDS)


def _should_start():
    """Skip the Flask reloader parent so only the serving process polls poe.ninja."""
    production = os.environ.get('PRODUCTION') == 'true' or os.environ.get('FLASK_ENV') == 'production'
    if production:
        return True
    return os.environ.get('WERKZEUG_RUN_MAIN') == 'true'
