# Read ARCHITECTURE.md before making changes.
"""Snapshot history and diffs for tracked wealth."""
import copy

from app.services import store

KIND_LISTINGS = 'listings'
KIND_PRICES = 'prices'
MAX_PER_KIND = 10
PRICE_EPSILON = 1e-9


def record_snapshot(matched, replace_id=None, merge_items=False, append=False, kind=KIND_LISTINGS):
    """Store a compact snapshot of the current matched wealth."""
    snapshots = _load_snapshots()
    listings = store.load_listings()
    kind = KIND_PRICES if kind == KIND_PRICES else KIND_LISTINGS
    snapshot = {
        'id': _unique_id(snapshots),
        'created_at': store.now_iso(),
        'kind': kind,
        'account': matched.get('account'),
        'league': matched.get('league'),
        'totals': matched.get('totals') or {},
        'tabs': matched.get('tabs') or [],
        'items': [_compact_item(item) for item in (matched.get('priced') or []) + (matched.get('unpriced') or [])],
        'listings': copy.deepcopy(listings),
        'matched': copy.deepcopy(matched),
    }
    replace_index = _find_snapshot_index(snapshots, replace_id) if replace_id else None
    if replace_index is not None:
        previous = snapshots[replace_index]
        snapshot['id'] = previous.get('id') or snapshot['id']
        snapshot['kind'] = _snapshot_kind(previous) or kind
        if merge_items:
            snapshot = _merge_snapshot(previous, snapshot)
        snapshots[replace_index] = snapshot
    elif kind == KIND_PRICES:
        if snapshots and not _snapshot_prices_changed(snapshots[-1], snapshot):
            return snapshots[-1]
        snapshots.append(snapshot)
    elif not append and snapshots and _snapshot_kind(snapshots[-1]) == KIND_LISTINGS and _same_wealth(snapshots[-1], snapshot):
        snapshot['id'] = snapshots[-1].get('id') or snapshot['id']
        snapshots[-1] = snapshot
    else:
        snapshots.append(snapshot)
    prepared = _prepare_snapshots(snapshots)
    store.save_snapshots(prepared)
    return prepared[-1] if prepared else snapshot


def _item_identity(item):
    return (item or {}).get('key') or (item or {}).get('id')


def _merge_rows(previous_rows, current_rows):
    """Keep previous rows, then update matching keys and insert new ones."""
    merged = {}
    order = []
    for row in list(previous_rows or []) + list(current_rows or []):
        key = _item_identity(row)
        if not key:
            continue
        if key not in merged:
            order.append(key)
        merged[key] = row
    return [merged[key] for key in order]


def _merge_matched(previous, current):
    """Merge matched priced and unpriced rows by item key."""
    previous = previous or {}
    current = current or {}
    rows = {}
    buckets = {}
    order = []
    for bucket, source in (
        ('priced', previous.get('priced')),
        ('unpriced', previous.get('unpriced')),
        ('priced', current.get('priced')),
        ('unpriced', current.get('unpriced')),
    ):
        for row in source or []:
            key = _item_identity(row)
            if not key:
                continue
            if key not in rows:
                order.append(key)
            rows[key] = row
            buckets[key] = bucket
    priced = [rows[key] for key in order if buckets.get(key) == 'priced']
    unpriced = [rows[key] for key in order if buckets.get(key) == 'unpriced']
    matched = copy.deepcopy(current or previous)
    matched['priced'] = priced
    matched['unpriced'] = unpriced
    matched['tabs'] = _tabs_from_rows(priced, unpriced)
    matched['totals'] = _totals_from_rows(priced, unpriced, matched.get('rates') or previous.get('rates') or {})
    return matched


def _tabs_from_rows(priced, unpriced):
    tabs = {}
    for item in list(priced or []) + list(unpriced or []):
        name = item.get('tab') or 'Unknown'
        row = tabs.setdefault(name, {
            'name': name,
            'count': 0,
            'priced': 0,
            'unpriced': 0,
            'total_divine': 0.0,
            'listed_divine': 0.0,
            'theoretical_divine': 0.0,
        })
        row['count'] += 1
        listed = item.get('listed_divine')
        if listed is not None:
            row['listed_divine'] += float(listed)
        row['theoretical_divine'] += _item_if_sold(item)
        if item.get('unit_divine') is None:
            row['unpriced'] += 1
        else:
            row['priced'] += 1
            row['total_divine'] += float(item.get('total_divine') or 0)
    return list(tabs.values())


def _totals_from_rows(priced, unpriced, rates):
    divine = sum(float(item.get('total_divine') or 0) for item in priced or [])
    listed_sale = 0.0
    theoretical = 0.0
    for item in list(priced or []) + list(unpriced or []):
        listed = item.get('listed_divine')
        if listed is None:
            theoretical += float(item.get('total_divine') or 0)
        else:
            listed_sale += float(listed)
            theoretical += float(listed)
    chaos_rate = float((rates or {}).get('chaos') or 0)
    return {
        'divine': divine,
        'chaos': divine * chaos_rate if chaos_rate else None,
        'listed_divine': listed_sale,
        'theoretical_divine': theoretical,
        'priced_count': len(priced or []),
        'unpriced_count': len(unpriced or []),
        'item_count': len(priced or []) + len(unpriced or []),
    }


def _merge_snapshot(previous, current):
    """Keep the existing snapshot and merge newly scanned items into it."""
    previous = previous or {}
    current = current or {}
    merged = copy.deepcopy(current)
    merged['id'] = previous.get('id') or current.get('id')
    merged['kind'] = previous.get('kind') or current.get('kind') or KIND_LISTINGS
    merged['items'] = _merge_rows(previous.get('items'), current.get('items'))
    listings_prev = previous.get('listings') or {}
    listings_cur = current.get('listings') or {}
    listings = copy.deepcopy(listings_cur or listings_prev)
    listings['items'] = _merge_rows(listings_prev.get('items'), listings_cur.get('items'))
    listings['item_count'] = len(listings.get('items') or [])
    if listings_cur.get('tabs') or listings_prev.get('tabs'):
        listings['tabs'] = listings_cur.get('tabs') or listings_prev.get('tabs')
    merged['listings'] = listings
    if previous.get('matched') or current.get('matched'):
        merged['matched'] = _merge_matched(previous.get('matched'), current.get('matched'))
        merged['tabs'] = merged['matched'].get('tabs') or merged.get('tabs')
        merged['totals'] = merged['matched'].get('totals') or merged.get('totals')
        merged['items'] = [
            _compact_item(item)
            for item in (merged['matched'].get('priced') or []) + (merged['matched'].get('unpriced') or [])
        ]
    else:
        priced = [item for item in merged['items'] if item.get('unit_divine') is not None]
        unpriced = [item for item in merged['items'] if item.get('unit_divine') is None]
        merged['tabs'] = _tabs_from_rows(priced, unpriced)
        merged['totals'] = _totals_from_rows(priced, unpriced, {})
    return merged


def list_snapshots():
    """Return snapshot summaries newest first."""
    chronological = _load_snapshots()
    rows = []
    previous = None
    for snap in chronological:
        totals = snap.get('totals') or {}
        divine = totals.get('divine') or 0
        delta = None if previous is None else divine - ((previous.get('totals') or {}).get('divine') or 0)
        rows.append({
            'id': snap.get('id'),
            'created_at': snap.get('created_at'),
            'kind': _snapshot_kind(snap),
            'account': snap.get('account'),
            'league': snap.get('league'),
            'divine': divine,
            'delta': delta,
            'chaos': totals.get('chaos'),
            'priced_count': totals.get('priced_count') or 0,
            'unpriced_count': totals.get('unpriced_count') or 0,
            'item_count': totals.get('item_count') or 0,
        })
        previous = snap
    rows.reverse()
    return rows


def wealth_series():
    """Return chronological wealth points for the graph."""
    points = []
    rates = (store.load_prices() or {}).get('rates') or {}
    for snap in _load_snapshots():
        totals = snap.get('totals') or {}
        computed = float(totals.get('divine') or 0)
        theoretical = totals.get('theoretical_divine')
        if theoretical is None:
            theoretical = _theoretical_from_snapshot(snap, computed, rates)
        points.append({
            'id': snap.get('id'),
            'created_at': snap.get('created_at'),
            'kind': _snapshot_kind(snap),
            'divine': computed,
            'theoretical_divine': float(theoretical or 0),
        })
    return points


def _theoretical_from_snapshot(snap, computed, rates):
    """Value listed items at listed prices and keep computed value for the rest."""
    items = snap.get('items') or []
    matched = snap.get('matched') or {}
    if not items:
        items = (matched.get('priced') or []) + (matched.get('unpriced') or [])
    listings = ((snap.get('listings') or {}).get('items') or [])
    listing_by_key = {}
    for item in listings:
        key = item.get('id') or item.get('key')
        if key:
            listing_by_key[str(key)] = item
    if not items:
        return computed
    theoretical = 0.0
    saw_listed = False
    for item in items:
        listed = item.get('listed_divine')
        if listed is None:
            source = listing_by_key.get(str(item.get('key') or item.get('id') or '')) or item
            listed = _listed_amount_to_divine(source, rates)
        if listed is None:
            theoretical += float(item.get('total_divine') or 0)
        else:
            saw_listed = True
            theoretical += float(listed)
    return theoretical if saw_listed else computed


def _listed_amount_to_divine(item, rates):
    amount = item.get('listed_amount')
    currency = str(item.get('listed_currency') or '').lower()
    if amount in (None, '') or not currency:
        return None
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return None
    if currency in ('divine', 'divine orb'):
        return amount
    rate = (rates or {}).get(currency)
    if rate:
        return amount / float(rate)
    return None


def diff_snapshots(earlier_id, later_id):
    """Compare two snapshots and return quantity changes, plus price changes on pricing updates."""
    snapshots = {row.get('id'): row for row in _load_snapshots()}
    earlier = snapshots.get(earlier_id)
    later = snapshots.get(later_id)
    if not earlier or not later:
        raise ValueError('Both snapshots are required')

    left = _inventory(earlier.get('items') or [])
    right = _inventory(later.get('items') or [])
    added = []
    removed = []
    changed = []
    rows = []
    include_prices = _snapshot_kind(later) == KIND_PRICES
    for name in set(left) | set(right):
        before = left.get(name)
        after = right.get(name)
        qty_before = int((before or {}).get('stack') or 0)
        qty_after = int((after or {}).get('stack') or 0)
        qty_changed = qty_before != qty_after
        price_changed = include_prices and _inventory_price_changed(before, after)
        if not qty_changed and not price_changed:
            continue
        row = _diff_row(after or before, before, after)
        rows.append(row)
        if not before:
            added.append(after)
        elif not after:
            removed.append(before)
        else:
            changed.append({
                'key': name,
                'name': name,
                'tab': row.get('tab'),
                'before': before,
                'after': after,
                'delta_divine': row.get('change_divine') or 0,
            })
    earlier_total = (earlier.get('totals') or {}).get('divine') or 0
    later_total = (later.get('totals') or {}).get('divine') or 0
    delta_divine = later_total - earlier_total
    duration_seconds = _duration_seconds(earlier.get('created_at'), later.get('created_at'))
    rows.sort(key=lambda row: (
        0 if row.get('status') == 'lost' else 1 if row.get('status') == 'gained' else 2,
        -abs(row.get('quantity_delta') or 0),
        -abs(row.get('change_divine') or 0),
        row.get('display_name') or '',
    ))
    return {
        'earlier': _summary(earlier),
        'later': _summary(later),
        'kind': _snapshot_kind(later),
        'delta_divine': delta_divine,
        'duration_seconds': duration_seconds,
        'divine_per_hour': _divine_per_hour(delta_divine, duration_seconds),
        'tab_breakdown': [
            row for row in _tab_delta(earlier, later)
            if row.get('delta') or row.get('theoretical_delta') or row.get('item_delta')
        ],
        'added': sorted(added, key=lambda row: row.get('display_name') or ''),
        'removed': sorted(removed, key=lambda row: row.get('display_name') or ''),
        'changed': sorted(changed, key=lambda row: abs(row.get('delta_divine') or 0), reverse=True),
        'rows': rows,
    }


def _inventory(items):
    """Group identical snapshot items for display and sum their stack quantities."""
    groups = {}
    for item in items or []:
        name = (item.get('display_name') or '').strip() or 'Unknown'
        rarity = str(item.get('rarity') or '').strip().lower()
        unit = item.get('unit_divine')
        unit_key = 'unpriced' if unit is None else f'{float(unit):.6f}'
        group_key = name if rarity in ('rare', 'magic') else f'{name}|{rarity}|{unit_key}'
        if rarity in ('rare', 'magic'):
            group_key = f'{group_key}|{item.get("key") or name}'
        row = groups.get(group_key)
        if row is None:
            row = {
                'key': item.get('key') or group_key,
                'display_name': name,
                'tab': item.get('tab') or '',
                'stack': 0,
                'unit_divine': item.get('unit_divine'),
                'total_divine': 0.0,
                'listed_divine': 0.0,
                'theoretical_divine': 0.0,
                'listed_count': 0,
                'price_source': item.get('price_source'),
                'rarity': item.get('rarity') or '',
                'tabs': [],
                'members': [],
            }
            groups[group_key] = row
        stack = int(item.get('stack') or 1)
        row['stack'] += stack
        if item.get('total_divine') is not None:
            row['total_divine'] += float(item.get('total_divine') or 0)
        if item.get('unit_divine') is not None:
            row['unit_divine'] = item.get('unit_divine')
        listed = item.get('listed_divine')
        if listed is not None:
            row['listed_divine'] += float(listed)
            row['listed_count'] += 1
        row['theoretical_divine'] += _item_if_sold(item)
        tab = item.get('tab')
        if tab and tab not in row['tabs']:
            row['tabs'].append(tab)
            row['tab'] = ', '.join(row['tabs'])
        row['members'].append({
            'id': item.get('key'),
            'key': item.get('key'),
            'display_name': name,
            'tab': item.get('tab') or '',
            'stack': stack,
            'rarity': item.get('rarity') or '',
            'unit_divine': item.get('unit_divine'),
            'total_divine': item.get('total_divine'),
            'listed_price': item.get('listed_price'),
            'listed_divine': item.get('listed_divine'),
        })
    for row in groups.values():
        if row.get('unit_divine') is None and row.get('listed_count') and row.get('stack'):
            row['unit_divine'] = float(row.get('listed_divine') or 0) / float(row['stack'])
        if len(row.get('members') or []) < 2:
            row['members'] = []
    return groups


def delete_snapshot(snapshot_id):
    """Remove one snapshot and restore current state when needed."""
    snapshot_id = (snapshot_id or '').strip()
    if not snapshot_id:
        raise ValueError('Snapshot id is required')
    snapshots = _load_snapshots()
    index = _find_snapshot_index(snapshots, snapshot_id)
    if index is None:
        raise ValueError('Snapshot not found')
    was_latest = index == len(snapshots) - 1
    del snapshots[index]
    snapshots = _prepare_snapshots(snapshots)
    if was_latest:
        if snapshots:
            _restore_state(snapshots[-1])
            snapshots[-1]['listings'] = copy.deepcopy(store.load_listings())
            snapshots[-1]['matched'] = copy.deepcopy(store.load_matched())
        else:
            _restore_empty_state()
    store.save_snapshots(snapshots)
    return {
        'deleted_id': snapshot_id,
        'restored': was_latest,
        'snapshots': list_snapshots(),
        'wealth_series': wealth_series(),
        'matched': store.load_matched(),
        'listings': store.load_listings(),
    }


def _load_snapshots():
    snapshots = store.load_snapshots()
    if not isinstance(snapshots, list):
        snapshots = []
    changed = _uniquify_ids(snapshots)
    needs_prepare = _snapshots_need_prepare(snapshots)
    prepared = _prepare_snapshots(snapshots)
    if changed or needs_prepare:
        store.save_snapshots(prepared)
        return prepared
    return prepared


def _uniquify_ids(snapshots):
    seen = {}
    changed = False
    for snap in snapshots:
        snap_id = str(snap.get('id') or '')
        if not snap_id:
            snap['id'] = _unique_id(snapshots)
            snap_id = snap['id']
            changed = True
        if snap_id in seen:
            seen[snap_id] += 1
            candidate = f'{snap_id}-{seen[snap_id]}'
            existing = {row.get('id') for row in snapshots}
            while candidate in seen or candidate in existing:
                seen[snap_id] += 1
                candidate = f'{snap_id}-{seen[snap_id]}'
            snap['id'] = candidate
            seen[candidate] = 1
            changed = True
        else:
            seen[snap_id] = 1
    return changed


def _unique_id(snapshots):
    base = store.now_iso().replace(':', '').replace('-', '').replace('+', 'Z')
    existing = {row.get('id') for row in snapshots}
    if base not in existing:
        return base
    suffix = 2
    while f'{base}-{suffix}' in existing:
        suffix += 1
    return f'{base}-{suffix}'


def _find_snapshot_index(snapshots, snapshot_id):
    found = None
    for index, snap in enumerate(snapshots):
        if snap.get('id') == snapshot_id:
            found = index
    return found


def _restore_state(snap):
    listings = snap.get('listings')
    matched = snap.get('matched')
    if isinstance(listings, dict) and isinstance(matched, dict):
        store.save_listings(copy.deepcopy(listings))
        store.save_matched(copy.deepcopy(matched))
        return
    store.save_listings(_listings_from_snapshot(snap))
    store.save_matched(_matched_from_snapshot(snap))


def _restore_empty_state():
    store.save_listings({'scanned_at': None, 'tabs': [], 'items': []})
    store.save_matched({'matched_at': None, 'priced': [], 'unpriced': [], 'tabs': [], 'totals': {}})


def clear_scan_cache():
    """Delete saved snapshots, listing ids, and matched scan state."""
    store.save_snapshots([])
    _restore_empty_state()
    return {
        'snapshots': list_snapshots(),
        'wealth_series': wealth_series(),
        'matched': store.load_matched(),
        'listings': store.load_listings(),
    }


def _listings_from_snapshot(snap):
    items = [_listing_item(item) for item in snap.get('items') or []]
    tabs = []
    for tab in snap.get('tabs') or []:
        tabs.append({'name': tab.get('name'), 'count': tab.get('count') or 0})
    if not tabs:
        counts = {}
        for item in items:
            name = item.get('tab') or 'Unknown'
            counts[name] = counts.get(name, 0) + 1
        tabs = [{'name': name, 'count': count} for name, count in counts.items()]
    return {
        'scanned_at': snap.get('created_at'),
        'account': snap.get('account'),
        'league': snap.get('league'),
        'tabs': tabs,
        'items': items,
        'item_count': len(items),
    }


def _matched_from_snapshot(snap):
    prices = store.load_prices()
    priced = []
    unpriced = []
    for item in snap.get('items') or []:
        row = _listing_item(item)
        row['key'] = item.get('key')
        row['unit_divine'] = item.get('unit_divine')
        row['total_divine'] = item.get('total_divine')
        row['price_source'] = item.get('price_source')
        row['listed_amount'] = item.get('listed_amount')
        row['listed_currency'] = item.get('listed_currency')
        row['listed_type'] = item.get('listed_type')
        row['listed_price'] = item.get('listed_price')
        row['listed_divine'] = item.get('listed_divine')
        row['ninja_name'] = None
        row['scraped_divine'] = item.get('unit_divine') if item.get('price_source') == 'ninja' else None
        row['override_divine'] = item.get('unit_divine') if item.get('price_source') == 'override' else None
        if row.get('unit_divine') is None:
            unpriced.append(row)
        else:
            priced.append(row)
    priced.sort(key=lambda row: row.get('total_divine') or 0, reverse=True)
    unpriced.sort(key=lambda row: (row.get('tab') or '', row.get('display_name') or ''))
    return {
        'matched_at': snap.get('created_at'),
        'account': snap.get('account'),
        'league': snap.get('league'),
        'listings_scanned_at': snap.get('created_at'),
        'prices_refreshed_at': prices.get('refreshed_at'),
        'priced': priced,
        'unpriced': unpriced,
        'tabs': snap.get('tabs') or [],
        'totals': snap.get('totals') or {},
        'rates': prices.get('rates') or {},
    }


def _listing_item(item):
    return {
        'id': item.get('key'),
        'name': item.get('display_name'),
        'type_line': item.get('display_name'),
        'base_type': item.get('display_name'),
        'display_name': item.get('display_name'),
        'match_name': item.get('display_name'),
        'rarity': item.get('rarity'),
        'identified': True,
        'stack': item.get('stack') or 1,
        'tab': item.get('tab'),
        'key': item.get('key'),
    }


def _compact_item(item):
    return {
        'key': item.get('key'),
        'display_name': item.get('display_name'),
        'tab': item.get('tab'),
        'stack': item.get('stack') or 1,
        'unit_divine': item.get('unit_divine'),
        'total_divine': item.get('total_divine'),
        'price_source': item.get('price_source'),
        'rarity': item.get('rarity'),
        'listed_amount': item.get('listed_amount'),
        'listed_currency': item.get('listed_currency'),
        'listed_type': item.get('listed_type'),
        'listed_price': item.get('listed_price'),
        'listed_divine': item.get('listed_divine'),
    }


def _snapshot_kind(snap):
    """Return listings or prices for a snapshot."""
    kind = str((snap or {}).get('kind') or '').strip().lower()
    return KIND_PRICES if kind == KIND_PRICES else KIND_LISTINGS


def _infer_kind(snap, previous):
    """Keep a stored kind, or treat an older untyped snapshot as prices when only values moved."""
    stored = str((snap or {}).get('kind') or '').strip().lower()
    if stored in (KIND_LISTINGS, KIND_PRICES):
        return stored
    if previous and _same_item_stacks(previous, snap) and _snapshot_prices_changed(previous, snap):
        return KIND_PRICES
    return KIND_LISTINGS


def _same_item_stacks(previous, current):
    left = _stack_map(previous)
    right = _stack_map(current)
    return left == right and bool(left or right)


def _stack_map(snap):
    rows = {}
    for item in (snap or {}).get('items') or []:
        key = _item_identity(item) or (item.get('display_name') or '')
        if not key:
            continue
        rows[key] = int(item.get('stack') or 1)
    return rows


def _price_map(snap):
    rows = {}
    for item in (snap or {}).get('items') or []:
        key = _item_identity(item) or (item.get('display_name') or '')
        if not key:
            continue
        rows[key] = (
            _as_price(item.get('unit_divine')),
            _as_price(item.get('total_divine')),
            _as_price(item.get('listed_divine')),
        )
    return rows


def _as_price(value):
    if value is None or value == '':
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _prices_differ(left, right):
    if left is None and right is None:
        return False
    if left is None or right is None:
        return True
    return abs(float(left) - float(right)) > PRICE_EPSILON


def _snapshot_prices_changed(previous, current):
    """Return True when any stored item price or total changed."""
    before = _price_map(previous)
    after = _price_map(current)
    if set(before) != set(after):
        return True
    for key, values in after.items():
        old = before.get(key) or (None, None, None)
        if any(_prices_differ(old[index], values[index]) for index in range(3)):
            return True
    previous_total = _as_price(((previous or {}).get('totals') or {}).get('divine'))
    current_total = _as_price(((current or {}).get('totals') or {}).get('divine'))
    return _prices_differ(previous_total, current_total)


def _inventory_price_changed(before, after):
    if not before or not after:
        return False
    return (
        _prices_differ(_as_price(before.get('unit_divine')), _as_price(after.get('unit_divine')))
        or _prices_differ(_as_price(before.get('total_divine')), _as_price(after.get('total_divine')))
        or _prices_differ(_as_price(before.get('listed_divine')), _as_price(after.get('listed_divine')))
    )


def _snapshots_need_prepare(snapshots):
    counts = {}
    last_index = len(snapshots) - 1
    previous = None
    for index, snap in enumerate(snapshots):
        stored = str((snap or {}).get('kind') or '').strip().lower()
        inferred = _infer_kind(snap, previous)
        if stored != inferred:
            return True
        counts[inferred] = counts.get(inferred, 0) + 1
        if counts[inferred] > MAX_PER_KIND:
            return True
        if index != last_index and (snap.get('listings') is not None or snap.get('matched') is not None):
            return True
        previous = snap
    return False


def _prepare_snapshots(snapshots):
    """Keep the latest full snapshot, compact older ones, and retain 10 of each kind."""
    rows = list(snapshots or [])
    previous = None
    for snap in rows:
        snap['kind'] = _infer_kind(snap, previous)
        previous = snap
    keep = [False] * len(rows)
    counts = {}
    for index in range(len(rows) - 1, -1, -1):
        kind = _snapshot_kind(rows[index])
        counts[kind] = counts.get(kind, 0) + 1
        if counts[kind] <= MAX_PER_KIND:
            keep[index] = True
    kept = [snap for snap, wanted in zip(rows, keep) if wanted]
    last_index = len(kept) - 1
    for index, snap in enumerate(kept):
        if index == last_index:
            continue
        snap.pop('listings', None)
        snap.pop('matched', None)
    return kept


def _same_wealth(previous, current):
    return (
        previous.get('account') == current.get('account')
        and previous.get('league') == current.get('league')
        and (previous.get('totals') or {}).get('divine') == (current.get('totals') or {}).get('divine')
        and (previous.get('totals') or {}).get('item_count') == (current.get('totals') or {}).get('item_count')
        and previous.get('created_at', '')[:13] == current.get('created_at', '')[:13]
    )


def _summary(snap):
    totals = snap.get('totals') or {}
    return {
        'id': snap.get('id'),
        'created_at': snap.get('created_at'),
        'kind': _snapshot_kind(snap),
        'divine': totals.get('divine') or 0,
        'item_count': totals.get('item_count') or 0,
    }


def _diff_row(meta, before, after):
    before = before or {}
    after = after or {}
    qty_before = int(before.get('stack') or 0)
    qty_after = int(after.get('stack') or 0)
    value_before = before.get('total_divine') or 0
    value_after = after.get('total_divine') or 0
    listed_before = before.get('theoretical_divine') or 0
    listed_after = after.get('theoretical_divine') or 0
    quantity_delta = qty_after - qty_before
    price = after.get('unit_divine') if after else before.get('unit_divine')
    price_before = before.get('unit_divine') if before else None
    if quantity_delta < 0:
        status = 'lost'
    elif quantity_delta > 0:
        status = 'gained'
    else:
        status = 'price'
    return {
        'key': meta.get('key') or meta.get('display_name'),
        'display_name': after.get('display_name') or before.get('display_name') or meta.get('name'),
        'tab': after.get('tab') or before.get('tab') or meta.get('tab'),
        'rarity': after.get('rarity') or before.get('rarity') or meta.get('rarity') or '',
        'quantity_before': qty_before,
        'quantity_after': qty_after,
        'quantity_delta': quantity_delta,
        'status': status,
        'price': price,
        'price_before': price_before,
        'change_divine': value_after - value_before,
        'change_theoretical': listed_after - listed_before,
        'unpriced': price is None,
        'members': after.get('members') or before.get('members') or meta.get('members') or [],
        'stack': qty_after or qty_before,
    }


def _item_if_sold(item):
    """Listed price when present, otherwise the computed item value."""
    listed = (item or {}).get('listed_divine')
    if listed is not None:
        return float(listed)
    return float((item or {}).get('total_divine') or 0)


def _tab_values(snap):
    """Return computed and if-sold totals for each tab in a snapshot."""
    items = snap.get('items') or []
    if not items:
        matched = snap.get('matched') or {}
        items = (matched.get('priced') or []) + (matched.get('unpriced') or [])
    tabs = {}
    if items:
        for item in items:
            name = item.get('tab') or 'Unknown'
            row = tabs.setdefault(name, {
                'total_divine': 0.0,
                'theoretical_divine': 0.0,
                'count': 0,
            })
            row['count'] += 1
            row['total_divine'] += float(item.get('total_divine') or 0)
            row['theoretical_divine'] += _item_if_sold(item)
        return tabs
    for tab in snap.get('tabs') or []:
        name = tab.get('name')
        if not name:
            continue
        computed = float(tab.get('total_divine') or 0)
        theoretical = tab.get('theoretical_divine')
        tabs[name] = {
            'total_divine': computed,
            'theoretical_divine': computed if theoretical is None else float(theoretical),
            'count': int(tab.get('count') or 0),
        }
    return tabs


def _tab_delta(earlier, later):
    left = _tab_values(earlier)
    right = _tab_values(later)
    names = sorted(set(left) | set(right))
    rows = []
    for name in names:
        before = left.get(name) or {}
        after = right.get(name) or {}
        computed_before = before.get('total_divine') or 0
        computed_after = after.get('total_divine') or 0
        listed_before = before.get('theoretical_divine') or 0
        listed_after = after.get('theoretical_divine') or 0
        rows.append({
            'name': name,
            'delta': computed_after - computed_before,
            'theoretical_delta': listed_after - listed_before,
            'item_delta': int(after.get('count') or 0) - int(before.get('count') or 0),
            'total_divine': computed_after,
            'theoretical_divine': listed_after,
        })
    rows.sort(key=lambda row: max(abs(row['delta']), abs(row['theoretical_delta'])), reverse=True)
    return rows


def _duration_seconds(start, end):
    from datetime import datetime
    try:
        a = datetime.fromisoformat(start)
        b = datetime.fromisoformat(end)
        return max(0, int((b - a).total_seconds()))
    except (TypeError, ValueError):
        return 0


def _divine_per_hour(delta_divine, duration_seconds):
    seconds = int(duration_seconds or 0)
    if seconds <= 0:
        return None
    return float(delta_divine or 0) / (seconds / 3600.0)
