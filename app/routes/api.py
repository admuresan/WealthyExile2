# Read ARCHITECTURE.md before making changes.
"""JSON API for settings, scans, prices, matching, and snapshots."""
from flask import Blueprint, jsonify, request

from app.content import CONTENT
from app.services import store
from app.services.http_client import HttpError
from app.services.listings import list_leagues as trade_leagues
from app.services.matcher import catalog_rows, match_current, set_manual_price, set_price_override
from app.services.scan_job import job_status, request_stop, reset_job, start_scan
from app.services.price_scheduler import scheduler_status
from app.services.prices import list_leagues as ninja_leagues
from app.services.prices import refresh_prices
from app.services.snapshots import clear_scan_cache, delete_snapshot, diff_snapshots, list_snapshots, wealth_series

bp = Blueprint('api', __name__, url_prefix='/api')


def _error(message, status=400):
    return jsonify({'ok': False, 'error': str(message)}), status


@bp.route('/content')
def content():
    return jsonify(CONTENT)


@bp.route('/state')
def state():
    settings = store.load_settings()
    listings = store.load_listings()
    prices = store.load_prices()
    matched = store.load_matched()
    leagues = _league_options(settings)
    return jsonify({
        'ok': True,
        'settings': settings,
        'leagues': leagues,
        'listings': {
            'scanned_at': listings.get('scanned_at'),
            'item_count': listings.get('item_count') or len(listings.get('items') or []),
            'tabs': listings.get('tabs') or [],
        },
        'prices': {
            'refreshed_at': prices.get('refreshed_at'),
            'entry_count': prices.get('entry_count') or len(prices.get('entries') or []),
            'rates': prices.get('rates') or {},
            'auto_refresh': scheduler_status(),
        },
        'price_catalog': catalog_rows(),
        'matched': matched,
        'snapshots': list_snapshots(),
        'wealth_series': wealth_series(),
        'manuals': store.load_manuals(),
        'overrides': store.load_overrides(),
    })


@bp.route('/clear-cache', methods=['POST'])
def clear_cache():
    try:
        reset_job()
        result = clear_scan_cache()
        listings = result.get('listings') or {}
        prices = store.load_prices()
        settings = store.load_settings()
        return jsonify({
            'ok': True,
            'settings': settings,
            'leagues': _league_options(settings),
            'prices': {
                'refreshed_at': prices.get('refreshed_at'),
                'entry_count': prices.get('entry_count') or len(prices.get('entries') or []),
                'rates': prices.get('rates') or {},
                'auto_refresh': scheduler_status(),
            },
            'matched': result.get('matched'),
            'listings': {
                'scanned_at': listings.get('scanned_at'),
                'item_count': listings.get('item_count') or len(listings.get('items') or []),
                'tabs': listings.get('tabs') or [],
            },
            'price_catalog': catalog_rows(),
            'snapshots': result.get('snapshots'),
            'wealth_series': result.get('wealth_series'),
            'overrides': store.load_overrides(),
            'manuals': store.load_manuals(),
        })
    except ValueError as exc:
        return _error(exc)


@bp.route('/settings', methods=['POST'])
def save_settings():
    payload = request.get_json(silent=True) or {}
    account = (payload.get('account') or '').strip()
    league = (payload.get('league') or '').strip()
    if not account:
        return _error('Account name is required')
    settings = store.save_settings(account, league)
    return jsonify({'ok': True, 'settings': settings})


@bp.route('/display-currency', methods=['POST'])
def display_currency():
    payload = request.get_json(silent=True) or {}
    try:
        settings = store.save_display_currency(payload.get('currency'))
        return jsonify({'ok': True, 'settings': settings})
    except ValueError as exc:
        return _error(exc)


@bp.route('/chart-size', methods=['POST'])
def chart_size():
    payload = request.get_json(silent=True) or {}
    try:
        settings = store.save_chart_size(payload.get('width'), payload.get('height'))
        return jsonify({'ok': True, 'settings': settings})
    except ValueError as exc:
        return _error(exc)


@bp.route('/scan-listings', methods=['POST'])
def scan_listings():
    settings = store.load_settings()
    payload = request.get_json(silent=True) or {}
    account = (payload.get('account') or settings.get('account') or '').strip()
    league = (payload.get('league') or settings.get('league') or '').strip()
    try:
        return jsonify(start_scan('full', account, league, match_after=True))
    except ValueError as exc:
        return _error(exc)


@bp.route('/update-listings', methods=['POST'])
def update_listings():
    settings = store.load_settings()
    payload = request.get_json(silent=True) or {}
    account = (payload.get('account') or settings.get('account') or '').strip()
    league = (payload.get('league') or settings.get('league') or '').strip()
    try:
        return jsonify(start_scan('update', account, league, match_after=True))
    except ValueError as exc:
        return _error(exc)


@bp.route('/scan-status')
def scan_status():
    return jsonify(job_status())


@bp.route('/scan-stop', methods=['POST'])
def scan_stop():
    return jsonify(request_stop())


@bp.route('/refresh-prices', methods=['POST'])
def prices_refresh():
    settings = store.load_settings()
    payload = request.get_json(silent=True) or {}
    league = (payload.get('league') or settings.get('league') or '').strip()
    try:
        prices = refresh_prices(league)
        matched = match_current()
        payload = _action_payload(matched)
        payload['prices'] = {
            'refreshed_at': prices.get('refreshed_at'),
            'entry_count': prices.get('entry_count'),
            'rates': prices.get('rates'),
            'errors': prices.get('errors') or [],
            'auto_refresh': scheduler_status(),
        }
        return jsonify(payload)
    except (ValueError, HttpError) as exc:
        return _error(exc, 502 if isinstance(exc, HttpError) else 400)


@bp.route('/scan-and-match', methods=['POST'])
def scan_and_match():
    settings = store.load_settings()
    payload = request.get_json(silent=True) or {}
    account = (payload.get('account') or settings.get('account') or '').strip()
    league = (payload.get('league') or settings.get('league') or '').strip()
    try:
        return jsonify(start_scan(
            'full',
            account,
            league,
            match_after=True,
            refresh_if_needed=True,
        ))
    except ValueError as exc:
        return _error(exc)


@bp.route('/manual-price', methods=['POST'])
def manual_price():
    payload = request.get_json(silent=True) or {}
    try:
        amount = payload.get('amount')
        if amount is None:
            amount = payload.get('divine')
        matched = set_manual_price(payload.get('key'), amount, payload.get('currency') or 'divine')
        return jsonify(_action_payload(matched))
    except (ValueError, TypeError) as exc:
        return _error(exc)


@bp.route('/price-override', methods=['POST'])
def price_override():
    payload = request.get_json(silent=True) or {}
    try:
        amount = payload.get('amount')
        if amount is None:
            amount = payload.get('divine')
        matched = set_price_override(payload.get('key'), amount, payload.get('currency') or 'divine')
        return jsonify(_action_payload(matched))
    except (ValueError, TypeError) as exc:
        return _error(exc)


@bp.route('/snapshots/diff')
def snapshot_diff():
    earlier = request.args.get('earlier')
    later = request.args.get('later')
    try:
        return jsonify({'ok': True, 'diff': diff_snapshots(earlier, later)})
    except ValueError as exc:
        return _error(exc)


@bp.route('/snapshots/delete', methods=['POST'])
def snapshot_delete():
    payload = request.get_json(silent=True) or {}
    snapshot_id = payload.get('id') or request.args.get('id')
    try:
        result = delete_snapshot(snapshot_id)
        listings = result.get('listings') or {}
        return jsonify({
            'ok': True,
            'deleted_id': result.get('deleted_id'),
            'restored': result.get('restored'),
            'matched': result.get('matched'),
            'listings': {
                'scanned_at': listings.get('scanned_at'),
                'item_count': listings.get('item_count') or len(listings.get('items') or []),
                'tabs': listings.get('tabs') or [],
            },
            'price_catalog': catalog_rows(),
            'snapshots': result.get('snapshots'),
            'wealth_series': result.get('wealth_series'),
            'overrides': store.load_overrides(),
            'manuals': store.load_manuals(),
        })
    except ValueError as exc:
        return _error(exc)


def _action_payload(matched, listings=None):
    payload = {
        'ok': True,
        'matched': matched,
        'price_catalog': catalog_rows(),
        'snapshots': list_snapshots(),
        'wealth_series': wealth_series(),
        'overrides': store.load_overrides(),
    }
    if listings is not None:
        payload['listings'] = listings
    return payload


def _league_options(settings):
    cached = store.load_leagues()
    if cached:
        return cached
    try:
        leagues = trade_leagues()
        if leagues:
            store.save_leagues(leagues)
            return leagues
    except HttpError:
        pass
    try:
        leagues = ninja_leagues()
        if leagues:
            store.save_leagues(leagues)
            return leagues
    except HttpError:
        pass
    league = settings.get('league')
    return [{'id': league, 'name': league}] if league else []
