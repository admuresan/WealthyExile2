# Read ARCHITECTURE.md before making changes.
"""Shared HTTP helper with a descriptive User-Agent, trade throttling, and retries."""
import json
import threading
import time
import urllib.error
import urllib.request

from app.services import store

USER_AGENT = 'WealthyExile2/1.0 (local PoE2 listing scanner; contact: localhost)'
DEFAULT_TIMEOUT = 30
TRADE_SEARCH_GAP = 11.0
TRADE_FETCH_GAP = 6.0
TRADE_OTHER_GAP = 1.2
MAX_RETRIES = 2
MAX_RATE_WAIT = 900

_TRADE_LOCK = threading.RLock()
_TRADE_LAST = 0.0
_TRADE_HOLD_UNTIL = 0.0
_TRADE_POLICIES = {}
_TRADE_ENDPOINT_POLICY = {}
_TRADE_HITS = {}
_TRADE_STATE_LOADED = False
_ACTIVITY_LOCK = threading.Lock()
_ACTIVITY = {'kind': '', 'text': '', 'wait_until': 0.0}
_RECHECK_TEXT = ''


class HttpError(Exception):
    """Raised when a remote request fails after retries."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class RequestCancelled(Exception):
    """Raised when a scan stop request interrupts a trade wait or retry."""


_CANCEL_CHECK = None


def set_cancel_check(callback):
    """Install a callback that returns True when the current scan should stop."""
    global _CANCEL_CHECK
    _CANCEL_CHECK = callback


def _check_cancel():
    if _CANCEL_CHECK and _CANCEL_CHECK():
        raise RequestCancelled('Scan stopped')


def set_trade_activity(kind, text, wait_seconds=0):
    """Remember what the scanner is doing so the status line can show it."""
    global _RECHECK_TEXT
    wait_until = time.time() + max(float(wait_seconds or 0), 0) if wait_seconds else 0.0
    with _ACTIVITY_LOCK:
        _ACTIVITY['kind'] = kind or ''
        _ACTIVITY['text'] = text or ''
        _ACTIVITY['wait_until'] = wait_until
        if kind == 'recheck':
            _RECHECK_TEXT = text or ''
        elif kind not in ('wait', 'retry'):
            _RECHECK_TEXT = ''


def current_trade_activity():
    """Return the current scan activity, including a live rate-limit countdown."""
    with _ACTIVITY_LOCK:
        kind = _ACTIVITY.get('kind') or ''
        text = _ACTIVITY.get('text') or ''
        wait_until = float(_ACTIVITY.get('wait_until') or 0)
        recheck_text = _RECHECK_TEXT
    remaining = max(wait_until - time.time(), 0.0)
    if remaining > 0:
        seconds = int(remaining + 0.999)
        text = f'Waiting for rate limit: {seconds}s'
        kind = 'wait'
    elif recheck_text:
        kind = 'recheck'
        text = recheck_text
    return {
        'kind': kind,
        'text': text,
        'wait_until': wait_until if remaining > 0 else 0.0,
        'wait_seconds': remaining,
    }


def clear_trade_activity():
    """Clear the scan activity after a job finishes."""
    global _RECHECK_TEXT
    with _ACTIVITY_LOCK:
        _RECHECK_TEXT = ''
    set_trade_activity('', '')


def _current_recheck_text():
    """Return the Update existing-id progress text, if that fetch is running."""
    with _ACTIVITY_LOCK:
        return _RECHECK_TEXT


def _sleep_interruptible(seconds, wait_activity=False):
    """Sleep in short slices so a stop request can interrupt a rate-limit wait."""
    end = time.time() + max(float(seconds or 0), 0)
    while True:
        _check_cancel()
        remaining = end - time.time()
        if remaining <= 0:
            return
        if wait_activity and remaining >= 0.5:
            set_trade_activity('wait', '', remaining)
        time.sleep(min(remaining, 0.25))


def trade_hold_remaining():
    """Return seconds left on the current trade hold, if any."""
    _load_trade_state()
    return max(_TRADE_HOLD_UNTIL - time.time(), 0.0)


def estimate_request_interval(kind):
    """Estimate seconds between trade requests from the live windows and local gaps."""
    _load_trade_state()
    gap = TRADE_SEARCH_GAP if kind == 'search' else TRADE_FETCH_GAP if kind == 'fetch' else TRADE_OTHER_GAP
    endpoint = 'trade-search' if kind == 'search' else 'trade-fetch' if kind == 'fetch' else 'trade-other'
    policy = _TRADE_ENDPOINT_POLICY.get(endpoint) or endpoint
    info = _TRADE_POLICIES.get(policy) or {}
    interval = gap
    for rule in info.get('rules') or []:
        limit = int(rule.get('limit') or 0)
        period = int(rule.get('period') or 0)
        if limit and period:
            interval = max(interval, float(period) / float(limit))
    return interval


def request_json(url, method='GET', payload=None, retries=MAX_RETRIES, timeout=None):
    """Fetch JSON from a URL, retrying on rate limits and transient errors."""
    body = None
    headers = {
        'User-Agent': USER_AGENT,
        'Accept': 'application/json',
    }
    if payload is not None:
        body = json.dumps(payload).encode('utf-8')
        headers['Content-Type'] = 'application/json'

    last_error = None
    attempts = max(int(retries or 1), 1)
    request_timeout = timeout or DEFAULT_TIMEOUT
    for attempt in range(attempts):
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            _check_cancel()
            _wait_for_trade_slot(url, method)
            _note_request_activity(url, method)
            with urllib.request.urlopen(req, timeout=request_timeout) as response:
                raw = response.read().decode('utf-8')
                _note_trade_limits(url, method, response.headers)
                return json.loads(raw) if raw else {}
        except RequestCancelled:
            raise
        except urllib.error.HTTPError as exc:
            last_error = exc
            _note_trade_limits(url, method, exc.headers)
            if exc.code == 429 and attempt < attempts - 1:
                wait = _retry_wait(exc.headers, attempt)
                _hold_trade(url, wait)
                print(f'trade 429, retry after {wait:.1f}s', flush=True)
                set_trade_activity('wait', '', wait)
                _sleep_interruptible(wait, wait_activity=True)
                continue
            if exc.code in (500, 502, 503, 504) and attempt < attempts - 1:
                set_trade_activity('retry', 'Retrying request')
                _sleep_interruptible(min(2.0 * (attempt + 1), 8.0))
                continue
            detail = ''
            try:
                detail = exc.read().decode('utf-8', errors='replace')[:300]
            except Exception:
                detail = str(exc)
            retry_after = _header(exc.headers, 'Retry-After')
            if retry_after:
                detail = f'{detail} Retry-After: {retry_after}'
            raise HttpError(f'HTTP {exc.code} for {url}: {detail}', status=exc.code) from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt < attempts - 1:
                set_trade_activity('retry', 'Retrying request')
                _sleep_interruptible(min(1.5 * (attempt + 1), 4.0))
                continue
            raise HttpError(f'Request failed for {url}: {exc}') from exc
    raise HttpError(f'Request failed for {url}: {last_error}')


def _note_request_activity(url, method):
    if '/api/trade2/search/' in (url or '') and method == 'POST':
        set_trade_activity('search', 'Running search')
    elif '/api/trade2/fetch/' in (url or ''):
        recheck_text = _current_recheck_text()
        if recheck_text:
            set_trade_activity('recheck', recheck_text)
        else:
            set_trade_activity('fetch', 'Fetching listings')
    elif _is_trade_url(url):
        set_trade_activity('request', 'Contacting trade site')


def _is_trade_url(url):
    return 'pathofexile.com' in (url or '')


def _trade_gap(url, method):
    if '/api/trade2/search/' in url and method == 'POST':
        return TRADE_SEARCH_GAP
    if '/api/trade2/fetch/' in url:
        return TRADE_FETCH_GAP
    return TRADE_OTHER_GAP


def _endpoint_key(url, method):
    if '/api/trade2/search/' in url and method == 'POST':
        return 'trade-search'
    if '/api/trade2/fetch/' in url:
        return 'trade-fetch'
    return 'trade-other'


def _wait_for_trade_slot(url, method):
    """Serialize Path of Exile requests and stay inside the live rate-limit windows."""
    global _TRADE_LAST
    if not _is_trade_url(url):
        return
    gap = _trade_gap(url, method)
    endpoint = _endpoint_key(url, method)
    with _TRADE_LOCK:
        _load_trade_state()
        while True:
            now = time.time()
            policy = _TRADE_ENDPOINT_POLICY.get(endpoint) or endpoint
            wait = max(
                _TRADE_HOLD_UNTIL - now,
                gap - (now - _TRADE_LAST),
                _policy_wait(policy, now),
                _window_wait(policy, now),
                0,
            )
            if wait <= 0:
                break
            pause = min(wait, MAX_RATE_WAIT)
            if pause >= 1:
                print(f'trade rate-limit wait {pause:.1f}s', flush=True)
            set_trade_activity('wait', '', pause)
            _sleep_interruptible(pause, wait_activity=True)
        _TRADE_LAST = time.time()
        policy = _TRADE_ENDPOINT_POLICY.get(endpoint) or endpoint
        _TRADE_HITS.setdefault(policy, []).append(_TRADE_LAST)
        _save_trade_state()


def _policy_wait(policy, now):
    """Wait from the last observed X-Rate-Limit-*-State headers."""
    info = _TRADE_POLICIES.get(policy) or {}
    observed = float(info.get('observed_at') or 0)
    wait = 0.0
    for rule in info.get('rules') or []:
        timeout = float(rule.get('timeout') or 0)
        if timeout:
            wait = max(wait, timeout - (now - observed))
        limit = int(rule.get('limit') or 0)
        current = int(rule.get('current') or 0)
        period = int(rule.get('period') or 0)
        if timeout:
            continue
        if limit and current >= limit and period:
            wait = max(wait, float(period) - (now - observed) + 0.2)
        elif limit and current >= max(limit - 1, 1) and period:
            wait = max(wait, min(float(period), 11.0) - (now - observed))
    return max(wait, 0.0)


def _window_wait(policy, now):
    """Return how long to wait so local hits stay under every known rule."""
    info = _TRADE_POLICIES.get(policy) or {}
    rules = info.get('rules') or []
    hits = [stamp for stamp in _TRADE_HITS.get(policy) or [] if now - stamp < 1800]
    _TRADE_HITS[policy] = hits
    wait = 0.0
    for rule in rules:
        limit = int(rule.get('limit') or 0)
        period = int(rule.get('period') or 0)
        if not limit or not period:
            continue
        recent = [stamp for stamp in hits if now - stamp < period]
        if len(recent) >= max(limit - 1, 1):
            oldest = min(recent) if recent else now
            wait = max(wait, period - (now - oldest) + 0.15)
    return wait


def _hold_trade(url, seconds):
    global _TRADE_HOLD_UNTIL
    if not _is_trade_url(url):
        return
    with _TRADE_LOCK:
        _TRADE_HOLD_UNTIL = max(_TRADE_HOLD_UNTIL, time.time() + max(float(seconds or 0), 0))
        _save_trade_state()


def _retry_wait(headers, attempt):
    retry_after = _header(headers, 'Retry-After')
    if retry_after and str(retry_after).replace('.', '', 1).isdigit():
        return max(float(retry_after), 1.0)
    timeout = _active_timeout(headers)
    if timeout:
        return min(max(timeout, 1.0), MAX_RATE_WAIT)
    return min(6.0 * (attempt + 1), 30.0)


def _note_trade_limits(url, method, headers):
    """Follow Path of Exile rate-limit headers from the official API docs and forum posts."""
    if not _is_trade_url(url) or not headers:
        return
    endpoint = _endpoint_key(url, method)
    policy = _header(headers, 'X-Rate-Limit-Policy') or endpoint
    rules = []
    extra_wait = 0.0
    for rule_name in _rule_names(headers):
        limits = _parse_limit_header(_header(headers, f'X-Rate-Limit-{rule_name}'))
        states = _parse_limit_header(_header(headers, f'X-Rate-Limit-{rule_name}-State'))
        for index, (limit, period, restriction) in enumerate(limits):
            current = states[index][0] if index < len(states) else 0
            timeout = states[index][2] if index < len(states) else 0
            rules.append({
                'name': rule_name,
                'limit': limit,
                'period': period,
                'restriction': restriction,
                'current': current,
                'timeout': timeout,
            })
            if timeout:
                extra_wait = max(extra_wait, float(timeout))
            elif limit and current >= limit:
                extra_wait = max(extra_wait, float(period or 0))
            elif limit and current >= max(limit - 1, 1):
                extra_wait = max(extra_wait, min(float(period or 0), 11.0))
    retry_after = _header(headers, 'Retry-After')
    if retry_after and str(retry_after).replace('.', '', 1).isdigit():
        extra_wait = max(extra_wait, float(retry_after))
    with _TRADE_LOCK:
        _TRADE_ENDPOINT_POLICY[endpoint] = policy
        if rules:
            _TRADE_POLICIES[policy] = {'rules': rules, 'observed_at': time.time()}
            print('trade rate-limit rules', policy, rules, flush=True)
        _save_trade_state()
    if extra_wait:
        _hold_trade(url, extra_wait)


def _active_timeout(headers):
    timeout = 0.0
    if not headers:
        return timeout
    for rule_name in _rule_names(headers):
        for _current, _period, active in _parse_limit_header(_header(headers, f'X-Rate-Limit-{rule_name}-State')):
            timeout = max(timeout, float(active or 0))
    return timeout


def _rule_names(headers):
    raw = _header(headers, 'X-Rate-Limit-Rules') or 'ip,account'
    names = []
    for part in str(raw).split(','):
        name = part.strip()
        if name:
            names.append(name)
    return names or ['ip']


def _header(headers, name):
    if not headers:
        return None
    value = headers.get(name)
    if value:
        return value
    lower = name.lower()
    for key in headers.keys():
        if str(key).lower() == lower:
            return headers.get(key)
    return None


def _load_trade_state():
    """Restore the last observed rate-limit hold so a restart cannot ignore Retry-After."""
    global _TRADE_STATE_LOADED, _TRADE_HOLD_UNTIL, _TRADE_LAST, _TRADE_POLICIES, _TRADE_ENDPOINT_POLICY, _TRADE_HITS
    if _TRADE_STATE_LOADED:
        return
    _TRADE_STATE_LOADED = True
    payload = store.read_json('rate_limit.json', {})
    _TRADE_HOLD_UNTIL = max(_TRADE_HOLD_UNTIL, float(payload.get('hold_until') or 0))
    _TRADE_LAST = max(_TRADE_LAST, float(payload.get('last_request') or 0))
    _TRADE_POLICIES = payload.get('policies') or {}
    _TRADE_ENDPOINT_POLICY = payload.get('endpoint_policy') or {}
    _TRADE_HITS = payload.get('hits') or {}


def _save_trade_state():
    store.write_json('rate_limit.json', {
        'hold_until': _TRADE_HOLD_UNTIL,
        'last_request': _TRADE_LAST,
        'policies': _TRADE_POLICIES,
        'endpoint_policy': _TRADE_ENDPOINT_POLICY,
        'hits': _TRADE_HITS,
    })


def _parse_limit_header(value):
    rows = []
    for part in str(value or '').split(','):
        bits = [bit.strip() for bit in part.split(':') if bit.strip()]
        if len(bits) < 3:
            continue
        try:
            rows.append((int(bits[0]), int(bits[1]), int(bits[2])))
        except ValueError:
            continue
    return rows
