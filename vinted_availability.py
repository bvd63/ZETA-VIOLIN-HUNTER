"""Read the public Vinted item state without executing page scripts."""
import json
import re

from filters import has_zeta_brand, is_zeta_violin
from product_metadata import primary_condition


# On the US and UK control pages the primary panel arrives after ~1.5 MB.
MAX_PAGE_CHARS = 3 * 1024 * 1024
MARKETS = {'vinted.com', 'vinted.co.uk'}
ITEM_PATH = re.compile(r'/items/([0-9]+)(?:-[\w.~-]+)?/?')


def _objects(value):
    pending = [value]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            yield node
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)


def _stock_objects(soup, identifier):
    prefix = 'self.__next_f.push('
    for script in soup.find_all('script', src=False):
        raw = (script.string or '').strip()
        if (not raw.startswith(prefix) or len(raw) > 512_000 or identifier not in raw
                or ('isClosed' not in raw and 'is_reserved' not in raw)):
            continue
        raw = raw.removesuffix(';')
        if not raw.endswith(')'):
            continue
        try:
            chunk = json.loads(raw[len(prefix):-1])
        except (ValueError, RecursionError):
            continue
        if not (isinstance(chunk, list) and len(chunk) == 2 and chunk[0] == 1 and isinstance(chunk[1], str)):
            continue
        for line in chunk[1].splitlines():
            tag, sep, content = line.partition(':')
            if not sep or not re.fullmatch('[0-9a-fA-F]+', tag) or identifier not in content:
                continue
            try:
                data = json.loads(content)
            except (ValueError, RecursionError):
                continue
            for record in _objects(data):
                if str(record.get('itemId')) == identifier and type(record.get('isClosed')) is bool:
                    yield 'closed' if record['isClosed'] else 'open'
                ids = [str(record[k]) for k in ('item_id', 'id') if k in record]
                if not ids or any(value != identifier for value in ids):
                    continue
                if record.get('is_reserved') is True or record.get('is_hidden') is True:
                    yield 'held'
                elif (record.get('can_buy') is True and record.get('is_reserved') is False
                      and record.get('is_hidden') is False):
                    yield 'buyable'
                elif record.get('can_buy') is False:
                    yield 'unavailable'


def inspect(soup, key, listing, canonical, complete):
    from marketplace_status import target

    if not canonical:
        return None
    identifier = key[1].split(':', 1)[1]
    signals = set(_stock_objects(soup, identifier))
    if 'closed' in signals:
        return 'closed', 'Vinted: platforma indică închiderea acestui anunț'
    if 'held' in signals:
        return 'held', 'Vinted: anunț rezervat sau ascuns pentru acest ID'

    for panel in soup.select('[class*="item-page-sidebar-content"]'):
        summary = '[data-testid="item-page-summary-plugin"] h1'
        heading = panel.select_one(summary)
        if not heading or panel.find_parent(['aside', 'footer', 'nav']):
            continue
        for badge in panel.select('[role="presentation"][class*="Cell__success"]'):
            details = badge.find_next_sibling()
            if details is None or details.select_one(summary) is not heading:
                continue
            label = badge.get_text(' ', strip=True).casefold()
            if label == 'sold':
                return 'closed', 'Vinted: SOLD în panoul ofertei primare'
            if label == 'reserved':
                return 'held', 'Vinted: rezervat în panoul ofertei primare'
        listing['title'] = heading.get_text(' ', strip=True)
        listing['_primary_content_checked'] = True
        description = panel.select_one('[itemprop="description"]')
        if description:
            listing['description'] = description.get_text(' ', strip=True)

    # Only use a Product whose offer explicitly points to the requested item.
    # Recommendations and the seller's other instruments have their own IDs.
    offer_states = set()
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or '')
        except (ValueError, RecursionError):
            continue
        for product in _objects(data):
            if product.get('@type') != 'Product' or (product.get('url') and target(product['url']) != key):
                continue
            offer = product.get('offers')
            if not isinstance(offer, dict) or offer.get('@type') != 'Offer' or target(offer.get('url')) != key:
                continue
            name, desc = product.get('name'), product.get('description')
            if not isinstance(name, str) or not name.strip():
                continue
            listing.update(title=name.strip(), description=desc.strip() if isinstance(desc, str) else '',
                           _primary_content_checked=True)
            brand = product.get('brand')
            brand = brand.get('name') if isinstance(brand, dict) else brand
            if isinstance(brand, str) and brand.strip():
                listing['brand'] = brand.strip()
                listing.pop('brand_to_check', None)
                if not has_zeta_brand(brand) and is_zeta_violin(name, listing['description']):
                    listing['brand_to_check'] = brand.strip()[:100]
            condition, _ = primary_condition(product)
            if condition:
                listing['condition'] = condition
            price, currency = offer.get('price'), offer.get('priceCurrency')
            if (isinstance(price, (str, int, float)) and re.fullmatch(r'\d+(?:\.\d+)?', str(price))
                    and isinstance(currency, str) and re.fullmatch('[A-Z]{3}', currency)):
                listing['price'] = f'{price} {currency}'
            availability = str(offer.get('availability', ''))
            offer_states.add(availability.removeprefix('https://schema.org/').removeprefix('http://schema.org/'))
    negative = {'SoldOut', 'OutOfStock', 'Discontinued'}
    if offer_states and offer_states <= negative and 'buyable' not in signals:
        return 'closed', 'Vinted: oferta acestui anunț este epuizată sau închisă'
    if complete and signals == {'open', 'buyable'} and offer_states == {'InStock'}:
        return 'live', 'Vinted: anunț deschis, cumpărare activă și ofertă în stoc pentru același ID'
    if offer_states & negative or ('unavailable' in signals and 'buyable' in signals):
        return 'held', 'Vinted: stările primare pentru anunț se contrazic'
    return None
