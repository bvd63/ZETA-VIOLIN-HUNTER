"""First-party stock for supported individual marketplace listings."""
import json
import re
import time
from urllib.parse import unquote, urljoin, urlsplit

from native_mail import item_key as mail_item_key
from retail_catalog import product_key as retail_key
from provider_state import stock_record, record_stock

PREFIX = 'availability:marketplace_item:'
RANK = {'live': 0, 'held': 1, 'closed': 2}
VINTAGE_PATH = re.compile(r'/l/[\w-]+/([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})/?', re.I)


def target(url):
    if not isinstance(url, str):
        return None
    retail = retail_key(url)
    if retail:
        return ('Retail catalog', retail)
    lower = url.lower()
    if not any(domain in lower for domain in ('kleinanzeigen.de', 'kijiji.ca', 'vintageandrare.com', 'vinted.', 'bonhams.com')):
        return None
    try:
        parts = urlsplit(url)
        if (parts.hostname or '').endswith('bonhams.com'):
            from bonhams_availability import lot_key
            return lot_key(parts)
        if 'vinted.' in (parts.hostname or ''):
            from vinted_availability import MARKETS, ITEM_PATH
            host = (parts.hostname or '').removeprefix('www.')
            if (host not in MARKETS or parts.scheme != 'https' or parts.port not in (None, 443)
                    or parts.username is not None or parts.password is not None):
                return None
            path = unquote(parts.path, errors='strict')
            if path.count('/') != parts.path.count('/'):
                return None
            match = ITEM_PATH.fullmatch(path)
            return ('Vinted', host + ':' + match[1]) if match else None
        if (parts.hostname or '').removeprefix('www.') in ('kleinanzeigen.de', 'm.kleinanzeigen.de', 'kijiji.ca'):
            return mail_item_key(url)
        if (parts.scheme != 'https' or parts.hostname not in ('vintageandrare.com', 'www.vintageandrare.com')
                or parts.port not in (None, 443) or parts.username is not None or parts.password is not None):
            return None
        match = VINTAGE_PATH.fullmatch(parts.path)
        return ('Vintage & Rare', match[1].lower()) if match else None
    except (ValueError, UnicodeError):
        return None


def hold(url, conn=None):
    key = target(url)
    if key:
        record = stock_record(PREFIX + ':'.join(key), conn)
        state = record.get('state')
        if state in ('held', 'closed'):
            return state
        if key[0] == 'Bonhams' and not (state == 'live' and record.get('until', 0) > time.time()):
            return 'unverified'
    return ''


def remember(key, state, observed, *, valid_until=None):
    record_stock(PREFIX, {':'.join(key): state}, observed, RANK, valid_until=valid_until)


def kleinanzeigen_badge(title):
    status = re.match(r'^(Gelöscht|Verkauft|Abgelaufen|Reserviert)\s*[•·]\s*\S', title.strip() if isinstance(title, str) else '', re.I)
    if status:
        if status[1].casefold() == 'reserviert':
            return 'held', 'Kleinanzeigen: Reserviert în titlul anunțului'
        return 'closed', 'Kleinanzeigen: '+status[1]+' în titlul anunțului'


def _kleinanzeigen(soup, identifier, listing, canonical):
    product = soup.select_one('#viewad-product')
    heading = product.select_one('#viewad-title') if product else None
    if canonical and not heading:
        main = soup.find('main') or soup.body or soup
        headings = [h for h in main.find_all('h1') if not h.find_parent(('aside','nav','footer','a'))
                    and not any(re.search(r'recommend|related|similar|suggest', ' '.join(p.get('class', [])), re.I)
                                for p in h.parents)]
        if len(headings) == 1:
            heading = headings[0]
    if heading:
        listing['title'] = heading.get_text(' ', strip=True)
        listing['_primary_content_checked'] = True
        # A translated string in a script or a sold accessory mentioned in the
        # description has no bearing on the violin. This is the main title badge.
        status = kleinanzeigen_badge(listing['title'])
        if status:
            return status
    if canonical:
        # Some templates leave the visible heading unbadged and put the
        # platform status only in the browser or share title for this item.
        for tag in soup.select('head title, head meta[property="og:title"][content]'):
            badge = kleinanzeigen_badge(tag.get('content') or tag.get_text(' ', strip=True))
            if badge:
                return badge
    if product:
        body = product.select_one('#viewad-description-text, [itemprop="description"]')
        if body:
            listing['description'] = body.get_text(' ', strip=True)
    for script in soup.find_all('script', src=False):
        text = script.string or ''
        _, marker, rest = text.partition('Belen.Search.ViewAdView.init({')
        if not marker:
            continue
        end = re.search(r'(?m)^\s*}\s*\)\s*;', rest)
        if not end:
            continue
        config = rest[:end.start()]
        ids = re.findall(r"""(?m)^([ \t]*)adId\s*:\s*['"]([0-9]+)['"]\s*,?\s*$""", config)
        if len(ids) != 1 or ids[0][1] != identifier:
            return 'mismatch', 'Kleinanzeigen: configurația paginii indică alt ID sau un ID ambiguu'
        indent = re.escape(ids[0][0])
        fields = re.findall('(?m)^'+indent+r'(showDeletedVeil|showPausedVeil|adExpired|contactPosterEnabled)\s*:\s*(true|false)\s*,?[ \t]*$', config)
        flags = dict(fields)
        if len(fields) != len(flags):
            continue
        if flags.get('showDeletedVeil') == 'true' or flags.get('adExpired') == 'true':
            return 'closed', 'Kleinanzeigen: anunț șters sau expirat pentru același ID'
        if flags.get('showPausedVeil') == 'true':
            return 'held', 'Kleinanzeigen: anunț pus pe pauză'
        if (product and flags.get('contactPosterEnabled') == 'true' and
                all(flags.get(k) == 'false' for k in ('showDeletedVeil', 'showPausedVeil', 'adExpired'))):
            return 'live', 'Kleinanzeigen: anunț publicat și contact activ pentru același ID'
    return None


def _entity(entities, kind, identifier):
    records = entities.get(kind) if isinstance(entities, dict) else None
    row = records.get(identifier) if isinstance(records, dict) else None
    if (isinstance(row, dict) and row.get('type') == kind and isinstance(row.get('id'), dict)
            and row['id'].get('uuid') == identifier):
        return row
    return {}


def _vintage(soup, identifier, listing, canonical):
    sold_panel = False
    if canonical:
        for panel in soup.select('[class*="ListingPage_productOrderPanel"]'):
            if any(parent.name in ('aside', 'footer', 'nav') or re.search(
                    r'recommend|related|similar', ' '.join(parent.get('class', [])), re.I) for parent in panel.parents):
                continue
            if panel.select_one('h1[class*="ListingPage_orderPanelTitle"]') and any(
                    node.get_text(' ', strip=True).casefold() == 'sold'
                    for node in panel.select('[class*="StatusBadgeSold"]')):
                sold_panel = True
                break
    if sold_panel:
        return 'closed', 'Vintage & Rare: SOLD în panoul de cumpărare al anunțului'
    for script in soup.find_all('script', src=False):
        text = (script.string or '').strip()
        prefix = 'window.__PRELOADED_STATE__'
        if not text.startswith(prefix):
            continue
        assignment, sep, payload = text.partition('=')
        if not sep or assignment.strip() != prefix:
            continue
        try:
            data = json.loads(payload.strip().removesuffix(';'))
            if isinstance(data, str):
                data = json.loads(data)
            entities = data['marketplaceData']['entities']
        except (ValueError, TypeError, KeyError, RecursionError):
            continue
        row = _entity(entities, 'listing', identifier)
        attr = row.get('attributes')
        if not isinstance(attr, dict):
            continue
        for field in ('title', 'description'):
            if isinstance(attr.get(field), str) and attr[field].strip():
                listing[field] = attr[field]
                listing['_primary_content_checked'] = True
        if attr.get('deleted') is True or attr.get('state') == 'closed':
            return 'closed', 'Vintage & Rare: anunț închis în inventarul platformei'
        stock = _entity(entities, 'stock', identifier).get('attributes')
        relation = row.get('relationships')
        current = relation.get('currentStock') if isinstance(relation, dict) else None
        linked = current.get('data') if isinstance(current, dict) else None
        if (isinstance(linked, dict) and linked.get('type') == 'stock' and isinstance(linked.get('id'), dict)
                and linked['id'].get('uuid') == identifier and isinstance(stock, dict)
                and type(stock.get('quantity')) is int):
            if stock['quantity'] == 0:
                return 'held', 'Vintage & Rare: stoc zero pentru anunț'
            if stock['quantity'] > 0 and attr.get('state') == 'published' and attr.get('deleted') is False:
                return 'live', 'Vintage & Rare: anunț publicat cu stoc disponibil'
    return None


def inspect(soup, url, key, listing, *, complete=True):
    try:
        canonicals = [urljoin(url, tag[attr]) for selector, attr in
                      (('head link[rel~="canonical"][href]', 'href'), ('head meta[property="og:url"][content]', 'content'))
                      for tag in soup.select(selector)]
    except ValueError:
        return 'mismatch', 'Adresă canonică nevalidă'
    if any(target(link) != key for link in canonicals):
        return 'mismatch', 'ID canonic diferit de cel al anunțului'
    if key[0] == 'Bonhams':
        from bonhams_availability import inspect as inspect_bonhams
        return inspect_bonhams(soup, key[1], listing)
    if key[0] == 'Retail catalog':
        return None  # The shared Product/Offer parser supplies stock and condition.
    if key[0] == 'Vinted':
        from vinted_availability import inspect as inspect_vinted
        return inspect_vinted(soup, key, listing, bool(canonicals), complete)
    if key[0] == 'Kleinanzeigen':
        return _kleinanzeigen(soup, key[1], listing, bool(canonicals))
    if key[0] == 'Kijiji':
        from kijiji_availability import inspect as inspect_kijiji
        return inspect_kijiji(soup, url, key[1], listing)
    return _vintage(soup, key[1], listing, bool(canonicals))
