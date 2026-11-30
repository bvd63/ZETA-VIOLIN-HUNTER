"""Share first-party Mercari availability across search, queues and alert retries."""
import json
import math
import re
from urllib.parse import urlsplit, urljoin

from provider_state import read, store

PREFIX = 'availability:mercari_jp:'
# A closed observation wins at equal time, including conflicts in one response.
RANK = {'live': 0, 'trading': 1, 'sold': 2}
_SCHEMA_STOCK = re.compile(
    r'(?:(?ai:https?://(?:www\.)?schema\.org)/)?(InStock|LimitedAvailability|PreOrder|SoldOut|OutOfStock|Discontinued)'
)


def stock_code(value):
    """Only official schema.org stock IRIs and their literal enum names."""
    match = _SCHEMA_STOCK.fullmatch(value) if isinstance(value, str) else None
    return match[1].lower() if match else ''


def item_key(url):
    if not isinstance(url, str) or 'mercari.com' not in url.lower():
        return ''
    try:
        parts = urlsplit(url)
        if (parts.scheme != 'https' or parts.hostname != 'jp.mercari.com' or parts.port not in (None, 443)
                or parts.username is not None or parts.password is not None):
            return ''
        match = re.fullmatch(r'/(?:en/|ja/)?(item/m[0-9]+|shops/product/[A-Za-z0-9_-]+)/?', parts.path)
        return match[1] if match else ''
    except ValueError:
        return ''


def binds_stock(url, product, offer, canonical):
    """A same-name recommendation or a price alone cannot identify stock."""
    key = item_key(url)
    urls = [obj['url'] for obj in (product, offer) if obj.get('url')]
    if urls and canonical:
        urls.append(canonical)
    if not (key and urls):
        return False
    number = key.rsplit('/', 1)[-1]
    for value in urls:
        if not isinstance(value, str):
            return False
        try:
            path = urlsplit(value).path.rstrip('/')
            if path.rsplit('/', 1)[-1] != number or item_key(urljoin(url, value)) != key:
                return False
        except ValueError:
            return False
    return True


def conflicting_stock(url, products, canonical):
    """Only genuinely distinct shop variants can be sold out and live together."""
    observed = {'closed': [], 'live': []}
    for product in products:
        offers = product.get('offers')
        offers = [offers] if isinstance(offers, dict) else offers
        if not isinstance(offers, list):
            continue
        for offer in offers:
            if not isinstance(offer, dict) or offer.get('offers') or not binds_stock(url, product, offer, canonical):
                continue
            code = stock_code(offer.get('availability'))
            if code not in ('instock','limitedavailability','soldout','discontinued','outofstock'):
                continue
            offered = offer.get('itemOffered')
            variant = {}
            for source in (product, offer, offered):
                if isinstance(source, dict):
                    for field in ('sku', 'productID', 'gtin', 'gtin8', 'gtin12', 'gtin13', 'gtin14'):
                        value = source.get(field)
                        if type(value) in (int, str) and str(value).strip():
                            identifier = str(value).strip()
                            if field.startswith('gtin'):
                                if re.fullmatch(r'(?:[0-9]{8}|[0-9]{12,14})', identifier):
                                    variant['gtin'] = identifier.zfill(14)
                            else:
                                variant[field] = identifier
            observed['live' if code in ('instock','limitedavailability') else 'closed'].append(variant)
    if not observed['live'] or not observed['closed']:
        return False
    if not item_key(url).startswith('shops/product/'):
        return True
    variants = observed['closed'] + observed['live']
    proven_separate = False
    for field in ('sku', 'productID', 'gtin'):
        closed = {v[field] for v in observed['closed'] if field in v}
        live = {v[field] for v in observed['live'] if field in v}
        if closed & live:
            return True
        if all(field in variant for variant in variants):
            proven_separate = True
    return not proven_separate


def record(states, observed):
    """Commit a whole native page at once. Keep a watermark after reopening."""
    if type(observed) not in (float, int) or not math.isfinite(observed) or observed <= 0 or not states:
        return
    rows = [(PREFIX + key, json.dumps({'state': state, 'at': observed, 'rank': RANK[state]}))
            for key, state in states.items() if state in RANK and key]
    if not rows:
        return
    with store() as conn:
        conn.executemany('''INSERT INTO provider_state VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value
            WHERE json_extract(excluded.value,'$.at')>json_extract(provider_state.value,'$.at')
               OR (json_extract(excluded.value,'$.at')=json_extract(provider_state.value,'$.at')
                  AND json_extract(excluded.value,'$.rank')>json_extract(provider_state.value,'$.rank'))''', rows)
        conn.commit()


def negative(url, conn=None):
    key = item_key(url)
    if not key:
        return ''
    if conn is None:
        row = read(PREFIX + key, {})
    else:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='provider_state'").fetchone():
            return ''
        value = conn.execute('SELECT value FROM provider_state WHERE key=?', (PREFIX + key,)).fetchone()
        row = json.loads(value[0]) if value else {}
    return row['state'] if row.get('state') in ('sold', 'trading') else ''
