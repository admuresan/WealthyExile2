# Read ARCHITECTURE.md before making changes.
"""Match scanned listings to poe.ninja prices by item name."""
from collections import defaultdict

from app.services import store
from app.services.ignore import CATEGORY_IDS, CATEGORY_LABELS, strip_ignored_items
from app.services.listings import fill_listed_price
from app.services.snapshots import record_snapshot
from app.services.trade_items import catalog_category


def normalize_name(value):
    """Normalize an item name for matching."""
    return ' '.join((value or '').strip().lower().replace('\u2019', "'").split())


def price_key(entry):
    """Stable catalog key for a scraped price row."""
    return '|'.join([
        normalize_name(entry.get('name')),
        normalize_name(entry.get('base_type') or entry.get('name')),
        str(entry.get('variant') or ''),
        '1' if entry.get('corrupted') else '0',
    ])


def pretty_category(value):
    """Turn ninja category ids into readable labels."""
    text = str(value or 'Other').strip() or 'Other'
    if text.startswith('[') and text.endswith(']'):
        inner = text[1:-1]
        text = inner.split('|')[-1] if '|' in inner else inner
    spaced = []
    for index, char in enumerate(text):
        if index and char.isupper() and text[index - 1].islower():
            spaced.append(' ')
        spaced.append(char)
    return ''.join(spaced)


PRICE_CURRENCIES = ('divine', 'chaos', 'exalted')
TRADE_CATEGORY_IDS = {key for key in CATEGORY_IDS if key != 'any'}
NINJA_CATEGORY_IDS = {
    'gloves': 'armour.gloves',
    'body armour': 'armour.chest',
    'helmet': 'armour.helmet',
    'boots': 'armour.boots',
    'socketless boots': 'armour.boots',
    'ring': 'accessory.ring',
    'amulet': 'accessory.amulet',
    'belt': 'accessory.belt',
    'tablet': 'map.tablet',
    'charm': 'flask.charm',
    'relic': 'sanctum.relic',
    'jewel': 'jewel',
    'flask': 'flask',
    'currency': 'currency',
    'vaal': 'currency',
    'runes': 'currency',
    'essences': 'currency',
    'verisium': 'currency',
    'forgemarks': 'currency',
    'abyss': 'currency',
    'breach': 'currency',
    'delirium': 'currency',
    'expedition': 'currency',
    'ritual': 'currency',
    'fragments': 'map.fragment',
    'uncutgems': 'gem',
    'lineagesupportgems': 'gem.supportgem',
    'bow': 'weapon.bow',
    'two hand mace': 'weapon.twomace',
    'one hand mace': 'weapon.onemace',
    'spear': 'weapon.spear',
    'tower shield': 'armour.towershield',
    'buckler': 'armour.buckler',
    'quarterstaff': 'weapon.warstaff',
    'crest shield': 'armour.crestshield',
    'staff': 'weapon.staff',
    'wand': 'weapon.wand',
    'crossbow': 'weapon.crossbow',
    'talisman': 'weapon.talisman',
    'focus': 'armour.focus',
    'sceptre': 'weapon.sceptre',
    'quiver': 'armour.quiver',
    'two hand sword': 'weapon.twosword',
    'one hand sword': 'weapon.onesword',
    'targe': 'armour.targe',
    'dagger': 'weapon.dagger',
    'claw': 'weapon.claw',
    'trap': 'weapon.trap',
    'flail': 'weapon.flail',
}


def normalize_currency(value):
    """Accept divine, chaos, or exalted, including short labels."""
    currency = str(value or 'divine').strip().lower()
    aliases = {
        'div': 'divine',
        'd': 'divine',
        'divine orb': 'divine',
        'c': 'chaos',
        'chaos orb': 'chaos',
        'ex': 'exalted',
        'exa': 'exalted',
        'exalted orb': 'exalted',
    }
    currency = aliases.get(currency, currency)
    if currency not in PRICE_CURRENCIES:
        raise ValueError('Currency must be exalted, chaos, or divine')
    return currency


def parse_stored_price(value):
    """Read a stored manual or override price. Bare numbers are divine."""
    if value in (None, ''):
        return None
    if isinstance(value, dict):
        amount = _as_float(value.get('amount'))
        if amount is None:
            return None
        try:
            currency = normalize_currency(value.get('currency') or 'divine')
        except ValueError:
            currency = 'divine'
        return {'amount': amount, 'currency': currency}
    amount = _as_float(value)
    if amount is None:
        return None
    return {'amount': amount, 'currency': 'divine'}


def stored_price_to_divine(value, rates):
    """Convert a stored price into divine using current ninja rates."""
    parsed = parse_stored_price(value)
    if not parsed:
        return None
    amount = parsed['amount']
    currency = parsed['currency']
    if currency == 'divine':
        return amount
    rate = _as_float((rates or {}).get(currency))
    if not rate:
        return None
    return amount / rate


def _store_user_price(amount, currency, rates):
    """Validate a user-entered price and keep the original amount and currency."""
    if amount in (None, ''):
        return None
    value = float(amount)
    if value < 0:
        raise ValueError('Price cannot be negative')
    currency = normalize_currency(currency)
    if currency != 'divine':
        rate = _as_float((rates or {}).get(currency))
        if not rate:
            raise ValueError('Refresh prices before entering a chaos or exalted value')
    return {'amount': value, 'currency': currency}


def catalog_rows():
    """Return the current scraped price list with overrides applied."""
    prices = store.load_prices()
    overrides = store.load_overrides()
    rates = prices.get('rates') or {}
    rows = []
    seen = set()
    for entry in prices.get('entries') or []:
        key = price_key(entry)
        if key in seen:
            continue
        seen.add(key)
        scraped = _as_float(entry.get('divine'))
        override = parse_stored_price(overrides.get(key)) if key in overrides else None
        override_value = stored_price_to_divine(overrides.get(key), rates) if override else None
        rows.append({
            'key': key,
            'name': entry.get('name'),
            'base_type': entry.get('base_type') or entry.get('name'),
            'category': entry.get('category') or 'Other',
            'category_label': pretty_category(entry.get('category') or 'Other'),
            'scraped_divine': scraped,
            'override_amount': override['amount'] if override else None,
            'override_currency': override['currency'] if override else 'divine',
            'override_divine': override_value,
            'effective_divine': override_value if override_value is not None else scraped,
            'icon': entry.get('icon'),
            'source': entry.get('source'),
            'variant': entry.get('variant'),
            'corrupted': bool(entry.get('corrupted')),
        })
    rows.sort(key=lambda row: ((row.get('category_label') or '').lower(), (row.get('name') or '').lower()))
    categories = []
    seen_cats = set()
    for row in rows:
        label = row.get('category_label') or 'Other'
        if label in seen_cats:
            continue
        seen_cats.add(label)
        categories.append({'id': label, 'name': label, 'count': sum(1 for item in rows if item.get('category_label') == label)})
    return {
        'refreshed_at': prices.get('refreshed_at'),
        'categories': categories,
        'rows': rows,
        'override_count': sum(1 for row in rows if row.get('override_divine') is not None),
    }


def set_price_override(item_key, amount, currency='divine'):
    """Save or clear a catalog override. Scraped ninja values stay unchanged."""
    overrides = store.load_overrides()
    key = (item_key or '').strip()
    if not key:
        raise ValueError('Price key is required')
    stored = _store_user_price(amount, currency, (store.load_prices() or {}).get('rates') or {})
    if stored is None:
        overrides.pop(key, None)
    else:
        overrides[key] = stored
    store.save_overrides(overrides)
    return match_current(kind='prices')


def match_current(snapshot=True, kind='listings'):
    """Join the latest listings and prices, apply manuals, and snapshot."""
    listings = store.load_listings()
    prices = store.load_prices()
    manuals = store.load_manuals()
    overrides = store.load_overrides()
    catalog = _build_catalog(prices.get('entries') or [])
    rates = prices.get('rates') or {}

    priced = []
    unpriced = []
    kept, removed = strip_ignored_items(listings.get('items') or [])
    if removed:
        listings['items'] = kept
        listings['item_count'] = len(kept)
        store.save_listings(listings)
    items = listings.get('items') or []
    for item in items:
        fill_listed_price(item)
        row = _price_item(item, catalog, manuals, overrides, rates)
        category = row.get('category') or ''
        if category and category != 'other' and item.get('category') != category:
            item['category'] = category
        if row.get('unit_divine') is None:
            unpriced.append(row)
        else:
            priced.append(row)
    if items:
        listings['items'] = items
        store.save_listings(listings)

    priced.sort(key=lambda row: row.get('total_divine') or 0, reverse=True)
    unpriced.sort(key=lambda row: (row.get('tab') or '', row.get('display_name') or ''))
    tabs = _tab_totals(priced, unpriced)
    categories = _category_totals(priced, unpriced)
    totals = _wealth_totals(priced, unpriced, rates)
    payload = {
        'matched_at': store.now_iso(),
        'account': listings.get('account'),
        'league': listings.get('league'),
        'listings_scanned_at': listings.get('scanned_at'),
        'prices_refreshed_at': prices.get('refreshed_at'),
        'priced': priced,
        'unpriced': unpriced,
        'tabs': tabs,
        'categories': categories,
        'totals': totals,
        'rates': rates,
    }
    store.save_matched(payload)
    if snapshot and listings.get('items'):
        record_snapshot(payload, kind=kind)
    return payload


def set_manual_price(item_key, amount, currency='divine'):
    """Save or clear a manual price for an unmatched item."""
    manuals = store.load_manuals()
    key = (item_key or '').strip()
    if not key:
        raise ValueError('Item key is required')
    stored = _store_user_price(amount, currency, (store.load_prices() or {}).get('rates') or {})
    if stored is None:
        manuals.pop(key, None)
    else:
        manuals[key] = stored
    store.save_manuals(manuals)
    return match_current(kind='prices')


def item_key(item):
    """Stable key for manuals: listing id when present, otherwise name+tab+slot."""
    if item.get('id'):
        return str(item['id'])
    return '|'.join([
        item.get('display_name') or '',
        item.get('tab') or '',
        str(item.get('x') or ''),
        str(item.get('y') or ''),
    ])


def _build_catalog(entries):
    by_name = defaultdict(list)
    for entry in entries:
        by_name[normalize_name(entry.get('name'))].append(entry)
        base = normalize_name(entry.get('base_type'))
        if base and base != normalize_name(entry.get('name')):
            by_name[base].append(entry)
    return by_name


def _price_item(item, catalog, manuals, overrides, rates):
    key = item_key(item)
    fill_listed_price(item)
    listed_divine = _listed_to_divine(item, rates)
    row = dict(item)
    row['key'] = key
    row['listed_divine'] = listed_divine
    row['listed_price'] = item.get('listed_price')
    row['unit_divine'] = None
    row['total_divine'] = None
    row['price_source'] = None
    row['ninja_name'] = None
    row['scraped_divine'] = None
    row['override_divine'] = None

    if key in manuals:
        unit = stored_price_to_divine(manuals[key], rates)
        if unit is not None:
            row['unit_divine'] = unit
            row['total_divine'] = unit * (item.get('stack') or 1)
            row['price_source'] = 'manual'
            _attach_category(row, _find_price(item, catalog))
            return row

    match = _find_price(item, catalog)
    if match:
        scraped = float(match['divine'])
        override = _override_for_match(match, overrides, rates)
        unit = override if override is not None else scraped
        row['scraped_divine'] = scraped
        row['override_divine'] = override
        row['unit_divine'] = unit
        row['total_divine'] = unit * (item.get('stack') or 1)
        row['price_source'] = 'override' if override is not None else 'ninja'
        row['ninja_name'] = match.get('name')
        if match.get('icon') and not row.get('icon'):
            row['icon'] = match.get('icon')
    _attach_category(row, match)
    return row


def _override_for_match(match, overrides, rates):
    key = price_key(match)
    if key in overrides:
        return stored_price_to_divine(overrides[key], rates)
    return None


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _find_price(item, catalog):
    rarity = (item.get('rarity') or '').lower()
    identified = item.get('identified', True)
    base = normalize_name(item.get('base_type'))
    candidates = []

    if rarity == 'unique' and identified and item.get('name'):
        candidates = list(catalog.get(normalize_name(item.get('name'))) or [])
        exact = [row for row in candidates if normalize_name(row.get('base_type')) == base]
        if exact:
            candidates = exact
    elif rarity != 'unique':
        for key in (
            item.get('match_name'),
            item.get('type_line'),
            item.get('base_type'),
            item.get('display_name'),
        ):
            found = catalog.get(normalize_name(key)) or []
            # Currency and stackables match by name. Rares stay unmatched unless ninja has that exact name.
            usable = [row for row in found if row.get('source') == 'exchange' or normalize_name(row.get('name')) == normalize_name(key)]
            if rarity == 'rare':
                usable = [row for row in found if row.get('source') == 'exchange']
            if usable:
                candidates = usable
                break

    if not candidates:
        return None
    corrupted = bool(item.get('corrupted'))
    same_corrupt = [row for row in candidates if bool(row.get('corrupted')) == corrupted]
    pool = same_corrupt or candidates
    pool = sorted(pool, key=lambda row: float(row.get('divine') or 0))
    return pool[0]


def _listed_to_divine(item, rates):
    amount = item.get('listed_amount')
    currency = (item.get('listed_currency') or '').lower()
    if amount in (None, '') or not currency:
        return None
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return None
    aliases = {
        'divine orb': 'divine',
        'chaos orb': 'chaos',
        'exalted orb': 'exalted',
        'exalted': 'exalted',
        'orb of chance': 'chance',
    }
    currency = aliases.get(currency, currency)
    if currency in ('divine', 'divine orb'):
        return amount
    rate = (rates or {}).get(currency)
    if rate:
        # ninja rates are units per divine
        return amount / float(rate)
    return None


def _item_if_sold(item):
    """Listed price when present, otherwise the computed item value."""
    listed = item.get('listed_divine')
    if listed is not None:
        return float(listed)
    return float(item.get('total_divine') or 0)


def _attach_category(row, match=None):
    """Store the trade category id and label used by the stash breakdown."""
    category = group_category(row, match)
    row['category'] = category
    row['category_label'] = category_label(category)
    return row


def group_category(item, match=None):
    """Return the grouping category: stored trade category, official catalog, poe.ninja, then other."""
    stored = str((item or {}).get('category') or '').strip()
    if stored in TRADE_CATEGORY_IDS:
        return stored
    catalog = catalog_category(item)
    if catalog in TRADE_CATEGORY_IDS:
        return catalog
    mapped = ninja_trade_category(match)
    if mapped:
        return mapped
    return 'other'


def ninja_trade_category(match):
    """Map a poe.ninja catalog category onto a trade category id."""
    if not match:
        return ''
    label = _ninja_category_label(match.get('category'))
    ninja_id = str(match.get('ninja_id') or '').strip().lower()
    if label == 'ritual' and ninja_id.startswith('omen-'):
        return 'currency.omen'
    return NINJA_CATEGORY_IDS.get(label) or ''


def _ninja_category_label(value):
    """Normalize a poe.ninja category label for grouping."""
    text = str(value or '').strip()
    if text.startswith('[') and text.endswith(']'):
        inner = text[1:-1]
        text = inner.split('|')[-1] if '|' in inner else inner
    return ' '.join(text.replace('_', ' ').split()).lower()


def category_label(category):
    """Return a readable label for a trade category id."""
    key = str(category or '').strip() or 'other'
    if key == 'other':
        return 'Other'
    label = CATEGORY_LABELS.get(key) or key.replace('.', ' / ').replace('_', ' ')
    if label.lower().startswith('any '):
        label = label[4:]
    return label or 'Other'


def categories_are_stale(listings, matched):
    """Return True when stored match rows need a category rematch."""
    if not (matched or {}).get('categories'):
        return True
    catalog = _build_catalog((store.load_prices() or {}).get('entries') or [])
    matched_rows = {}
    for row in ((matched or {}).get('priced') or []) + ((matched or {}).get('unpriced') or []):
        matched_rows[item_key(row)] = row.get('category') or 'other'
    for item in (listings or {}).get('items') or []:
        inferred = group_category(item, _find_price(item, catalog))
        if matched_rows.get(item_key(item)) != inferred:
            return True
    return False


def _group_totals(priced, unpriced, key_fn, name_fn):
    groups = {}
    for item in priced + unpriced:
        key = key_fn(item)
        groups.setdefault(key, {
            'id': key,
            'name': name_fn(item, key),
            'count': 0,
            'priced': 0,
            'unpriced': 0,
            'total_divine': 0.0,
            'listed_divine': 0.0,
            'theoretical_divine': 0.0,
        })
        groups[key]['count'] += 1
        listed = item.get('listed_divine')
        if listed is not None:
            groups[key]['listed_divine'] += float(listed)
        groups[key]['theoretical_divine'] += _item_if_sold(item)
        if item.get('total_divine') is None:
            groups[key]['unpriced'] += 1
        else:
            groups[key]['priced'] += 1
            groups[key]['total_divine'] += float(item['total_divine'])
    return sorted(groups.values(), key=lambda row: row['total_divine'], reverse=True)


def _tab_totals(priced, unpriced):
    return _group_totals(
        priced,
        unpriced,
        lambda item: item.get('tab') or 'Unknown',
        lambda item, key: key,
    )


def _category_totals(priced, unpriced):
    return _group_totals(
        priced,
        unpriced,
        lambda item: item.get('category') or 'other',
        lambda item, key: item.get('category_label') or category_label(key),
    )


def _wealth_totals(priced, unpriced, rates):
    divine = sum(float(item.get('total_divine') or 0) for item in priced)
    listed_sale = 0.0
    theoretical = 0.0
    for item in priced + unpriced:
        listed = item.get('listed_divine')
        if listed is None:
            theoretical += float(item.get('total_divine') or 0)
        else:
            listed_sale += float(listed)
            theoretical += float(listed)
    chaos_rate = float(rates.get('chaos') or 0)
    return {
        'divine': divine,
        'chaos': divine * chaos_rate if chaos_rate else None,
        'listed_divine': listed_sale,
        'theoretical_divine': theoretical,
        'priced_count': len(priced),
        'unpriced_count': len(unpriced),
        'item_count': len(priced) + len(unpriced),
    }
