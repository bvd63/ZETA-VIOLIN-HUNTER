"""Primary Canadian classified status, bound to the Kijiji item ID."""
import json
import re
from urllib.parse import parse_qs, urljoin, urlsplit

from native_mail import item_key


def removed_redirect(requested, destination):
    """Only Kijiji's same-ID removal redirect, not an arbitrary category page."""
    key = item_key(requested)
    if not key or key[0] != 'Kijiji':
        return False
    try:
        parts = urlsplit(destination)
        return (parts.scheme == 'https' and parts.hostname in ('www.kijiji.ca', 'kijiji.ca')
                and parts.port in (None, 443) and parts.username is None and parts.password is None
                and re.fullmatch(r'/b-[\w-]+/(?:[\w-]+/)*c[0-9]+l[0-9]+/?', parts.path) is not None
                and parse_qs(parts.query, keep_blank_values=True).get('adRemoved') == [key[1]])
    except (TypeError, ValueError):
        return False


def _reference(state, identifier):
    root = state.get('ROOT_QUERY')
    if not isinstance(root, dict):
        return ''
    refs = []
    for field, value in root.items():
        if not field.startswith('listing(') or not field.endswith(')') or not isinstance(value, dict):
            continue
        try:
            args = json.loads(field[len('listing('):-1])
        except (ValueError, RecursionError):
            continue
        if isinstance(args, dict) and args.get('id') == identifier and args.get('isExternalId') is False:
            refs.append(value.get('__ref'))
    if not refs:
        return ''
    return refs[0] if refs[0] and all(ref == refs[0] for ref in refs) else 'mismatch'


def inspect(soup, url, identifier, listing):
    # The translation dictionary in __NEXT_DATA__ contains a withdrawal
    # message on healthy adverts, including ACTIVE Zeta item 1746088200.
    script = soup.select_one('script#__NEXT_DATA__')
    try:
        data = json.loads(script.string) if script and script.string else {}
        props = data['props']['pageProps']
        if data.get('page') != '/vip/[...params]' or str(props['listingId']) != identifier:
            return 'mismatch', 'Kijiji: pagina nu corespunde anunțului cerut'
        state = props['__APOLLO_STATE__']
        ref = _reference(state, identifier)
        if not ref:
            return None
        if ref != 'StandardListing:' + identifier:
            return 'mismatch', 'Kijiji: referința paginii indică alt anunț'
        ad = state[ref]
        path = ad.get('url')
        if (ad.get('__typename') != 'StandardListing' or str(ad.get('id')) != identifier
                or not isinstance(path, str) or not path.strip()
                or item_key(urljoin(url, path)) != ('Kijiji', identifier)):
            return 'mismatch', 'Kijiji: identitatea ofertei din inventar este diferită'
    except (KeyError, TypeError, AttributeError, ValueError, RecursionError):
        return None
    found_identity = False
    for field in ('title', 'description'):
        if isinstance(ad.get(field), str) and ad[field].strip():
            listing[field] = ad[field].strip()
            listing['_primary_content_checked'] = True
            found_identity = True
    attrs = ad.get('attributes')
    entries = attrs.get('all') if isinstance(attrs, dict) else None
    if isinstance(entries, list):
        for attribute in entries:
            if isinstance(attribute, dict) and attribute.get('canonicalName') == 'condition':
                values = attribute.get('values')
                if isinstance(values, list) and len(values) == 1 and isinstance(values[0], str):
                    listing['condition'] = values[0]
    status = ad.get('status')
    if status in ('SOLD','DELETED','EXPIRED','REMOVED'):
        return 'closed', 'Kijiji: anunț încheiat în inventarul platformei'
    if status in ('PAUSED','RESERVED','PENDING'):
        return 'held', 'Kijiji: anunț rezervat sau suspendat'
    if ad.get('type') == 'WANTED':
        return 'non_sale', 'Kijiji: proprietarul caută să cumpere'
    if status == 'ACTIVE' and ad.get('type') == 'OFFER' and found_identity:
        return 'live', 'Kijiji: ofertă ACTIVE pentru ID-ul anunțului'
    return None
