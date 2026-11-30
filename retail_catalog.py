"""Item-scoped condition and availability for mixed new/used violin dealers."""
import re
from urllib.parse import parse_qs, urlsplit

DOMAINS = {'electricviolinshop.com', 'stringworks.com', 'hotmusicsupply.com'}
PRODUCT = re.compile(r'/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:collections/[\w-]+/)?products/([a-z0-9][a-z0-9-]*)/?', re.I)
USED = re.compile(r'\b(?:pre[- ]?owned|second[- ]?hand|consign(?:ed|ment)|trade[- ]?in)\b|(?:^|[\[(|–—-]\s*)used\b|\bused\s+(?:zeta|electric violin|violin|instrument)\b|\bused\s*[\])]?$', re.I)
USED_TAGS = {'used', 'preowned', 'pre-owned', 'pre owned', 'consignment', 'pre-owned and trade-ins', 'second-hand', 'trade-in'}


def product_key(url):
    if not isinstance(url, str) or not any(host in url.lower() for host in DOMAINS):
        return ''
    try:
        parts = urlsplit(url)
        host = (parts.hostname or '').removeprefix('www.')
        if (host not in DOMAINS or parts.scheme != 'https' or parts.port not in (None, 443)
                or parts.username is not None or parts.password is not None):
            return ''
        if host == 'hotmusicsupply.com':
            match = re.fullmatch(r'/product/([a-z0-9][a-z0-9-]*)/?', parts.path, re.I)
        else:
            match = PRODUCT.fullmatch(parts.path)
        return host + '/' + match[1].lower() if match else ''
    except ValueError:
        return ''


def used_title(title):
    core = re.split(r'\b(?:with|includes?|including|comes with)\b', title, maxsplit=1, flags=re.I)[0].strip()
    if re.search(r'\b(?:never|not) (?:been )?(?:used|pre[- ]?owned)\b|\bused by\b', core, re.I):
        return False
    return bool(USED.search(core))


def native_used(product, title):
    tags = product.get('tags') or []
    tags = tags.split(',') if isinstance(tags, str) else tags
    words = {v.strip().lower() for v in tags if isinstance(v, str)} if isinstance(tags, list) else set()
    return (product.get('_collection') == 'used'
            or bool(words & USED_TAGS) or used_title(title))


def native_stock(product):
    variants = product.get('variants')
    flags = [v.get('available') if isinstance(v, dict) else None for v in variants] if isinstance(variants, list) else []
    explicit = product.get('available')
    if explicit is False:
        return '' if any(flag is True for flag in flags) else 'held'
    if explicit is True or any(flag is True for flag in flags):
        return 'live'
    if product.get('_collection') and flags and all(flag is False for flag in flags):
        return 'held'
    return ''


def page_evidence(main, url, key, listing, products, condition, ambiguous, complete):
    """Use matched primary offers and their own checkout controls, never a search snippet."""
    heading = main.find('h1')
    title = heading.get_text(' ', strip=True) if heading else ''
    if condition or ambiguous:
        listing.pop('_catalog_page_used', None)
        if condition in ('Used', 'Refurbished', 'Damaged') and not ambiguous:
            listing['_catalog_page_used'] = key
    elif used_title(title) or any(
        re.search(r'\b(?:this (?:pre[- ]?owned|used|second[- ]hand) (?:zeta|violin|instrument)|'
                  r'this (?:violin|instrument) (?:is|came in) on consignment)\b',
                  str(product.get('description') or ''), re.I) for product in products
    ):
        listing['_catalog_page_used'] = key
    if not complete:
        return None

    codes = []
    for product in products:
        offers = product.get('offers', [])
        offers = [offers] if isinstance(offers, dict) else offers
        if not isinstance(offers, list) or not offers:
            codes.append('')
            continue
        for offer in offers:
            code = ''
            if isinstance(offer, dict) and not offer.get('offers'):
                code = str(offer.get('availability', '')).rstrip('/').rsplit('/', 1)[-1].lower()
            codes.append(code)
    if any(code in ('instock', 'limitedavailability') for code in codes):
        return 'live', 'Comerciant: ofertă primară disponibilă'
    # A selected variant can be unavailable while a sibling is for sale.
    if 'variant' in parse_qs(urlsplit(url).query):
        return None
    if codes and all(code in ('soldout', 'outofstock', 'discontinued') for code in codes):
        return 'held', 'Comerciant: toate ofertele produsului sunt indisponibile'

    if any(code and code not in ('soldout', 'outofstock', 'discontinued') for code in codes):
        return None
    if not heading:
        return None
    scope = heading.find_parent('section') or main
    forms = [form for form in scope.select('form[action]') if form['action'].split('?')[0].rstrip('/') == '/cart/add'
             and not form.find_parent(['aside', 'article', 'nav', 'footer'])
             and not any(re.search(r'recommend|related|quick[-_]?add|product[-_]?card', ' '.join(p.get('class', [])), re.I)
                         for p in (form, *form.parents))]
    if len(forms) != 1 or scope.select_one('select[name="id"] option:nth-of-type(2), variant-selects, variant-radios'):
        return None
    buttons = forms[0].select('button[name="add"], input[type="submit"][name="add"]')
    if not buttons:
        return None
    def sold_button(button):
        label = ' '.join((button.get_text(' ', strip=True) or button.get('value', '')).lower().split())
        disabled = button.has_attr('disabled') or button.get('aria-disabled') == 'true'
        return disabled and label in ('sold out', 'out of stock', 'unavailable')
    if all(sold_button(button) for button in buttons):
        return 'held', 'Comerciant: butonul de cumpărare al produsului indică Sold out'
    return None
