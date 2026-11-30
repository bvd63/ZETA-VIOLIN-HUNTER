"""Treat inventories as discovery inputs, never as individual instruments."""
import hashlib
import json
import re
from urllib.parse import urljoin, urlsplit

from database import canonical_url
from source_policy import is_disabled_source

MERCATINO_ITEM = re.compile(r'/mm/a_[^/]+_id(\d+)\.html$', re.I)


def _mercatino_path(url: str) -> str:
    try:
        parts = urlsplit(url)
        if (parts.scheme not in ('http', 'https') or parts.username is not None
                or parts.password is not None or parts.port not in (None, 80, 443)
                or parts.hostname not in ('mercatinomusicale.com', 'www.mercatinomusicale.com')):
            return ''
        return parts.path
    except ValueError:
        return ''


def mercatino_item_id(url: str) -> str:
    match = MERCATINO_ITEM.fullmatch(_mercatino_path(url))
    return match[1] if match else ''


def mercatino_item(url: str) -> bool:
    return bool(mercatino_item_id(url))


def known_collection_url(url: str) -> bool:
    path = _mercatino_path(url)
    return path.startswith('/mm/s_') or path.lower() == '/ann/search.asp'


def mercatino_public_url(url: str) -> str:
    """The bare-domain redirect drops the item path. Keep the working www host on alerts."""
    if mercatino_item(url) or known_collection_url(url):
        return urlsplit(url)._replace(scheme='https', netloc='www.mercatinomusicale.com').geturl()
    return url


def collection_leads(soup, url: str, item_page: bool, *, next_pages=None) -> list | None:
    """None means not a proven collection; [] is a recognized empty list.

    An ItemList nested in a product recommendation is not primary-page proof.
    Only explicit collection types/known routes on non-item pages qualify.
    """
    parts = urlsplit(url)
    host = (parts.hostname or '').lower().removeprefix('www.')
    known = known_collection_url(url)
    if known and (parts.path.lower() == '/ann/search.asp' or soup.select_one('#search_main')):
        from scrapers.mercatino import search_page
        leads, pages = search_page(soup, url)
        if next_pages is not None:
            next_pages.extend(pages)
        return leads
    collection = known
    if not item_page and not known:
        primary_product = False
        from product_metadata import same_product_url, primary_microdata
        h1 = soup.find('h1')
        for tag in soup.find_all('script', type='application/ld+json'):
            try:
                roots = json.loads(tag.string or tag.get_text())
                roots = roots if isinstance(roots, list) else [roots]
                for root in roots:
                    if not isinstance(root, dict):
                        continue
                    nodes = root.get('@graph', [root])
                    if not isinstance(nodes, list):
                        continue
                    for node in nodes:
                        if not isinstance(node, dict):
                            continue
                        types = node.get('@type', [])
                        types = [types] if isinstance(types, str) else types
                        collection |= bool(set(types) & {'SearchResultsPage', 'CollectionPage', 'ItemList'})
                        if 'Product' in types and node.get('offers'):
                            name = str(node.get('name') or '')
                            primary_product |= bool(
                                (node.get('url') and same_product_url(str(node['url']), url))
                                or (not node.get('url') and name and h1 and
                                    name.casefold() in h1.get_text(' ', strip=True).casefold()))
            except (ValueError, TypeError):
                continue
        if primary_product or primary_microdata(soup, url):
            return None  # recommendation ItemLists never turn a primary product into a search page
    if not collection:
        return None
    from offer_verifier import is_item_url, public_url
    results, seen = [], set()
    for a in soup.select('a[href]'):
        try:
            target = canonical_url(urljoin(url, a['href']))
        except ValueError:
            continue
        if ((urlsplit(target).hostname or '').removeprefix('www.') != host
                or not public_url(target) or is_disabled_source(target)
                or target in seen or not is_item_url(target)):
            continue
        seen.add(target)
        title = a.get_text(' ', strip=True)
        image = a.find('img')
        if not title and image:
            title = str(image.get('alt') or '')
        title = title or urlsplit(target).path.rsplit('/', 1)[-1].replace('-', ' ')
        results.append({'id': 'collection_' + hashlib.sha256(target.encode()).hexdigest()[:20],
                        'platform': host, 'title': title[:300], 'description': '', 'source': 'search',
                        'url': mercatino_public_url(target) if known else target,
                        'price': 'See listing', 'location': 'Unknown', 'image_url': '',
                        '_discovered_via': url, '_discovery_priority': 2})
    return results
