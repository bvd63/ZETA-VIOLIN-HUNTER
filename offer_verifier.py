"""Verify purchase evidence, not just that a page returns HTTP 200. No AI/API fee."""

import html
import asyncio
import ipaddress
import json
import re
import socket
import time
from urllib.parse import urlsplit, parse_qs, urljoin
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup
from filters import is_editorial_url, classify
from liveness import looks_dead, UA, REVERB_ITEM_RX
from source_policy import is_disabled_source
import marketplace_status

from scrapers.govdeals import AUCTION_ENDED, GOVDEALS_RX, auction_hold
ITEM_PATH = re.compile(r"/(?:item|items|product|products|itm|lot|lots|asset|listing|listings|ad|offer|offers|annuncio|anzeige|jp/auction|auction-lot)/|/l/\d+[-/]|/sale/\d+/\d+/|/lot-[\w-]+|/marketplace/item/|/d/[^/]+/\d+\.html", re.I)
ARCHIVE_PATH = re.compile(r"/(?:price-result|realized-prices|auction-results|cozio-archive)/", re.I)
SALE_WORDS = re.compile(r"\b(?:for sale|wts|selling|current bid|minimum bid|place bid|buy now|buy it now|add to cart|make an offer|auction lot|price|prix|preis|à vendre|zu verkaufen|te koop|in vendita)\b", re.I)
EDITORIAL_TYPES = {"article", "newsarticle", "blogposting", "review", "reportagearticle"}


def is_item_url(url: str) -> bool:
    parts = urlsplit(url)
    from collection_pages import mercatino_item
    if mercatino_item(url) or marketplace_status.target(url):
        return True
    if ((parts.hostname or '').removeprefix('www.') == 'thomann.de'
            and re.fullmatch(r'/[a-z]{2}/classified_show\.html', parts.path)
            and re.fullmatch(r'\d+', parse_qs(parts.query).get('id', [''])[0])):
        return True
    if ITEM_PATH.search(parts.path):
        return True
    # These short paths are only item evidence on their own marketplace host.
    # Do not let a generic /p/ or /d/ page on another site become an offer.
    if parts.hostname in ("willhaben.at", "www.willhaben.at"):
        return bool(re.fullmatch(r"/iad/kaufen-und-verkaufen/d/[^/]+-\d+/?", parts.path))
    if parts.hostname in ("gumtree.com", "www.gumtree.com"):
        return bool(re.fullmatch(r"/p/(?:[^/]+/)+\d+/?", parts.path))
    return False


def public_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.port not in (None, 80, 443):
            return False
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or parts.username or parts.password or not host:
        return False
    if host in ("localhost", "metadata.google.internal") or host.endswith((".internal", ".local")):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host


async def public_dns(url: str) -> bool:
    """Reject local destinations behind hostnames, including redirects."""
    try:
        parts = urlsplit(url)
        addresses = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
            parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM), 3)
        return bool(addresses) and all(ipaddress.ip_address(row[4][0]).is_global for row in addresses)
    except (OSError, ValueError, asyncio.TimeoutError):
        return False


def _nodes(value):
    if isinstance(value, list):
        for entry in value:
            yield from _nodes(entry)
    elif isinstance(value, dict):
        yield value
        yield from _nodes(value.get("@graph", []))


def gardiner_sale_date(soup):
    for text in soup.find_all(string=re.compile(r'Sale Date:', re.I)):
        if text.parent.name in ('script', 'style') or any(p.name in ('aside', 'nav', 'footer') for p in text.parents):
            continue
        match = re.search(r'Sale Date:\s*(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(\d{4})', str(text), re.I)
        if match:
            try:
                return datetime.strptime(' '.join(match.groups()), '%d %B %Y').date()
            except ValueError:
                pass
    return None


def gardiner_lot_key(url):
    if not isinstance(url, str) or 'musicalinstrument-auctions.co.uk' not in url.lower():
        return ''
    try:
        parts = urlsplit(url)
        if (parts.scheme not in ('http', 'https') or parts.username is not None or parts.password is not None
                or parts.port not in (None, 80, 443) or parts.hostname not in
                ('www.musicalinstrument-auctions.co.uk', 'musicalinstrument-auctions.co.uk')):
            return ''
    except ValueError:
        return ''
    match = re.fullmatch(r'/sale/([1-9]\d*)/([1-9]\d*)/[^/]+/?', parts.path)
    return ':'.join(match.groups()) if match else ''


def _gardiner_indexed_sale(listing, key):
    title = ' '.join(str(listing.get('title') or '').split()).casefold()
    lot = key.split(':')[1]
    for field in ('_discovery_description', 'description'):
        content = str(listing.get(field) or '').strip()
        if not re.match(r'^Sold For:[ \t]*£\d[\d,]*(?:\.\d{2})?\s+'
                        r'(?:### Contact Form\s+)*# Auction Details\s+Sale Date:', content, re.I):
            continue
        headings = re.findall(r'(?m)(?:^|\[\.\.\.\] )# (\d+) :: ([^\r\n]+)', content)
        if len(headings) != 1 or headings[0][0] != lot or ' '.join(headings[0][1].split()).casefold() != title:
            continue
        # Two independent parts of the auctioneer's lot page identify this lot.
        # Search-card prices or a neighbouring auction result cannot bind it.
        dates = re.findall(r'(?im)^Sale Date:[ \t]*([^\r\n]+)', content)
        if len(dates) != 1:
            continue
        date = dates[0].strip()
        detail = re.search(r'(?im)^Lot Number (\d+)\. (.+?)\. Auctioned at [^\r\n]+? on ([^\r\n]+)$', content)
        if (detail and detail[1] == lot and ' '.join(detail[2].split()).casefold() == title
                and detail[3].strip().casefold() == date.casefold()):
            try:
                day = datetime.strptime(re.sub(r'(?<=\d)(st|nd|rd|th)\b', '', date, flags=re.I), '%d %B %Y').date()
            except ValueError:
                continue
            if day < datetime.now(ZoneInfo('Europe/London')).date():
                return 'Gardiner Houlgate: rezultatul indexat indică adjudecarea lotului la o dată trecută'
    return ''


def _reverb_item_id(url: str) -> str:
    if not isinstance(url, str):
        return ''
    try:
        parts = urlsplit(url)
        if (parts.scheme not in ('http','https') or parts.username or parts.password
                or parts.port not in (None,80,443)):
            return ''
    except ValueError:
        return ''
    if (parts.hostname or '').lower() not in ('reverb.com', 'www.reverb.com'):
        return ''
    match = re.match(r'^/(?:[a-z]{2}(?:-[a-z]{2})?/)?item/(\d+)(?:[-/]|$)', parts.path, re.I)
    return match[1] if match else ''


def _reverb_item(url: str) -> bool:
    return bool(_reverb_item_id(url))


def _offerup_item_id(url: str) -> str:
    if not isinstance(url, str) or 'offerup.com' not in url.lower():
        return ''
    try:
        parts = urlsplit(url)
        if (parts.scheme not in ('http', 'https') or parts.username or parts.password
                or parts.port not in (None, 80, 443)
                or (parts.hostname or '').lower() not in ('offerup.com', 'www.offerup.com')):
            return ''
    except ValueError:
        return ''
    match = re.fullmatch(r'/item/detail/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|\d+)/?', parts.path, re.I)
    return match[1].lower() if match else ''


def _willhaben_item_id(url: str) -> str:
    # Bind redirects and native recovery to the ORIGINAL offer, including
    # negative statuses. Another item's 404/SOLD cannot close this candidate.
    from willhaben_reader import _item_id
    try:
        p = urlsplit(url)
        if (p.scheme != 'https' or (p.hostname or '').lower() not in ('willhaben.at','www.willhaben.at')
                or p.username or p.password or p.port not in (None,443)):
            return ''
        return _item_id(p.path)  # Tracking parameters cannot erase the original ID.
    except (TypeError,ValueError,UnicodeError):
        return ''


def index_card_negative(url: str, snippet: str) -> dict:
    """Only an associated index-card snippet may use short Reverb status text."""
    if not isinstance(snippet,str):
        return {}
    text = BeautifulSoup(snippet,'lxml').get_text(' ',strip=True)
    if _offerup_item_id(url):
        lines = [BeautifulSoup(line, 'lxml').get_text(' ', strip=True) for line in snippet.splitlines()]
        if (not re.search(r'\bthis item has been sold\b', text, re.I)
                and not any(re.fullmatch(r'sold[.!]?', line, re.I) for line in lines)):
            return {}
        return {'_indexed_availability_url':url, '_indexed_availability_negative':'sold'}
    if not _reverb_item_id(url):
        return {}
    match = re.search(r'\b(this gear has sold|this listing has ended)\b',text,re.I)
    if not match:
        return {}
    return {'_indexed_availability_url':url, '_indexed_availability_negative':
            'sold' if match[1].casefold() == 'this gear has sold' else 'ended'}


def _offerup_title(value: str) -> str:
    title = re.sub(r'\s+', ' ', html.unescape(value)).strip()
    title = re.sub(r'\s+for sale in\s+.+?\s*[-–|]\s*offerup\s*$', '', title, flags=re.I)
    title = re.sub(r'\s+for sale in\s+[^,]+,\s*[A-Z]{2}$', '', title, flags=re.I)
    return re.sub(r'\s*[-–|]\s*offerup\s*$', '', title, flags=re.I).casefold()


def _offerup_stock_bound(url, product, offer):
    identifier = _offerup_item_id(url)
    refs = [ref for ref in (product.get('url'), offer.get('url')) if ref is not None]
    return bool(refs) and all(isinstance(ref, str) and ref.strip()
                              and _offerup_item_id(urljoin(url, ref)) == identifier for ref in refs)


def indexed_closed_reason(listing: dict) -> str:
    """A title-bound extracted status supplies negative evidence about an item.

    This is deliberately narrower than searching descriptions for 'sold'. A
    markdown primary heading and a standalone status before the description,
    or an explicitly URL-bound negative index card, are required. A successful
    current primary check can supersede this index.
    """
    url = listing.get('url', '')
    lot = gardiner_lot_key(url)
    if lot:
        return _gardiner_indexed_sale(listing, lot)
    offerup_id = _offerup_item_id(url)
    if offerup_id:
        bound_url = listing.get('_indexed_availability_url')
        if (_offerup_item_id(bound_url) == offerup_id
                and listing.get('_indexed_availability_negative') == 'sold'):
            return 'OfferUp: rezultatul indexat indică SOLD; verificarea primară actuală este necesară'
        title = _offerup_title(str(listing.get('title') or ''))
        for content in (listing.get('_discovery_description'), listing.get('description')):
            matched, size = False, 0
            for raw in str(content or '').splitlines():
                line = re.sub(r'\s+', ' ', html.unescape(raw)).strip()
                heading = re.match(r'^#{1,6}\s+(.+?)\s*#*$', line)
                value = heading.group(1).strip() if heading else line
                if re.match(r'^(?:description|details|other (?:listings|items)|similar|related|recommended|more from|you may also like)\b', value, re.I):
                    if matched:
                        break
                if heading and not matched:
                    if title and _offerup_title(value) == title:
                        matched = True
                    continue
                if not matched:
                    continue
                size += len(line)
                if size > 1200:
                    break
                if heading and not re.match(r'^(?:sold by\b|additional images\b)', value, re.I):
                    break
                if not heading and value.casefold() in ('sold', '**sold**', '__sold__'):
                    return 'OfferUp: textul indexat indică SOLD; verificarea primară actuală este necesară'
        return ''
    if not _reverb_item(url):
        return ''
    bound_url = listing.get('_indexed_availability_url')
    if (isinstance(bound_url, str) and _reverb_item(bound_url)
            and listing.get('_indexed_availability_negative') in ('sold', 'ended')):
        if _reverb_item_id(bound_url) == _reverb_item_id(listing['url']):
            return 'Reverb: rezultatul indexat indică SOLD/ended pentru acest URL; verificarea primară actuală este necesară'
    title = re.sub(r'\s+', ' ', html.unescape(str(listing.get('title', '')))).casefold().split(' | ')[0]
    if not title:
        return ''
    for content in (listing.get('_discovery_description'), listing.get('description')):
        matched, size = False, 0
        for line in str(content or '').splitlines():
            line = re.sub(r'\s+', ' ', html.unescape(line)).strip()
            heading = re.match(r'^#{1,6}\s+(.+?)\s*#*$', line)
            if heading:
                if heading.group(1).casefold() != title:
                    if matched:
                        break
                    continue
                matched = True
                continue
            if not matched:
                continue
            size += len(line)
            if size > 1200 or re.match(r'^(?:About this listing|Product specs|Promoted similar listings|Listed\s*:)', line, re.I):
                break
            if line.casefold() in ('sold', 'this gear has sold', 'this listing has ended'):
                return 'Reverb: textul extras indică SOLD; verificarea primară actuală este necesară'
    return ''


def availability_conflict(listing: dict, state: str) -> bool:
    from source_review import market_hold
    from config import Config
    from retail_catalog import product_key
    market = marketplace_status.target(listing.get('url', ''))
    if market and state in ('unknown', 'live'):
        if market[0] == 'Bonhams' and state != 'live':
            return True
        if market[0] == 'Kleinanzeigen' and (marketplace_status.kleinanzeigen_badge(listing.get('title'))
                or listing.get('_klein_badged_id') == market[1]):
            return True
    if state in ('unknown', 'live') and Config.CONDITION == 'used':
        key = product_key(listing.get('url', ''))
        if key:
            from filters import NEW_CONDITION_RX
            condition = str(listing.get('condition') or '')
            if (NEW_CONDITION_RX.search(condition) or condition == 'Condiție neconfirmată'
                    or key not in (listing.get('_catalog_page_used'), listing.get('_catalog_native_used'))):
                return True
    if state in ('unknown', 'live') and market_hold(listing.get('url', '')):
        return True
    from listing_feedback import ended_reason
    if state in ('unknown','live') and ended_reason(listing.get('url','')):
        return True
    if state == 'live' and gardiner_lot_key(listing.get('url')) and saved_indexed_closed_reason(listing):
        return True
    if state == 'unknown' and (listing.get('_availability_conflict')
            or indexed_closed_reason(listing) or saved_indexed_closed_reason(listing)):
        return True
    from ebay_primary import hold as ebay_hold
    negative = ebay_hold(listing.get('url', '')) if state in ('unknown', 'live') else None
    if negative:
        checked = listing.get('_ebay_primary_checked_at', 0)
        return state == 'unknown' or type(checked) not in (int, float) or negative['checked'] >= checked
    return False


def _indexed_state_key(listing: dict) -> str:
    lot = gardiner_lot_key(listing.get('url'))
    if lot:
        return 'availability:indexed_closed:gardiner:' + lot
    item_id = _reverb_item_id(listing.get('url', ''))
    if item_id:
        return 'availability:indexed_closed:reverb:' + item_id
    item_id = _offerup_item_id(listing.get('url', ''))
    return 'availability:indexed_closed:offerup:' + item_id if item_id else ''


def remember_indexed_closed(listing: dict) -> None:
    """Share URL-bound negative evidence across rediscovery and provider queues."""
    reason = indexed_closed_reason(listing)
    if reason:
        from provider_state import write
        write(_indexed_state_key(listing), {'reason': reason, 'observed': time.time()})


def saved_indexed_closed_reason(listing: dict, conn=None) -> str:
    key = _indexed_state_key(listing)
    if not key:
        return ''
    if conn is None:
        from provider_state import read
        value = read(key, {})
    else:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='provider_state'").fetchone():
            return ''
        row = conn.execute('SELECT value FROM provider_state WHERE key=?', (key,)).fetchone()
        value = json.loads(row[0]) if row else {}
    return str(value.get('reason') or '') if isinstance(value, dict) else ''


def offerup_hold(url, conn=None):
    return saved_indexed_closed_reason({'url':url}, conn) if _offerup_item_id(url) else ''


def _record_offerup_primary(listing, reason, checked):
    from provider_state import store
    with store() as conn:
        conn.execute("""INSERT INTO provider_state(key,value) VALUES (?,?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value
            WHERE COALESCE(json_extract(value,'$.observed'),0) < ?
               OR (json_extract(value,'$.observed') = ? AND ? != '')""",
            (_indexed_state_key(listing), json.dumps({'reason':reason,'observed':checked}), checked, checked, reason))
        conn.commit()


def primary_closed_reason(soup, host: str, url: str = '') -> str:
    """Marketplace-specific primary status, never generic 'sold' in a sidebar."""
    if _offerup_item_id(url):
        primary = BeautifulSoup(str(soup.find('main') or soup), 'lxml')
        for node in primary.select('script, style, aside, nav, footer'):
            node.decompose()
        for node in list(primary.find_all(True)):
            if node.parent is None:
                continue
            labels = ' '.join(str(node.get(k) or '') for k in ('class','id','aria-label','data-testid'))
            if re.search(r'recommend|related|similar|suggested|promoted', labels, re.I):
                node.decompose()
        heading = primary.find('h1')
        if heading:
            from bs4.element import Tag, NavigableString
            for link in list(primary.find_all('a',href=True)):
                if link.parent is None:
                    continue
                other = _offerup_item_id(urljoin(url,link.get('href','')))
                if other and other != _offerup_item_id(url):
                    box = link.find_parent(('article','section')) or link.find_parent('div')
                    if box and box.find('h1') is not heading:
                        box.decompose()
            for node in heading.next_elements:
                if isinstance(node, Tag):
                    if (node.get('id', '').casefold() == 'description'
                            or node.get('itemprop') == 'description'
                            or str(node.get('data-testid') or '').casefold() in ('description', 'item-description', 'listing-description')
                            or str(node.get('aria-label') or '').casefold() == 'description'
                            or (node.name in ('h1','h2','h3','h4')
                                and re.match(r'^(?:description|details|other (?:listings|items)|similar|related|recommended|more from|you may also like)\b', node.get_text(' ', strip=True), re.I))):
                        break
                elif isinstance(node, NavigableString):
                    if (' '.join(str(node).split()).casefold() == 'sold'
                            and not node.find_parent('a')
                            and not any(re.match(r'^sold\s+by\b', parent.get_text(' ', strip=True), re.I)
                                        for parent in node.parents if parent.name in ('h1','h2','h3','h4','span','div','p'))
                            and not any(isinstance(sibling, NavigableString) and sibling.strip()
                                        for sibling in (node.parent.previous_sibling, node.parent.next_sibling))
                            and not any(isinstance(sibling, Tag) and re.match(r'^(?:by\b|as is\b|separately\b)',sibling.get_text(' ',strip=True),re.I)
                                        for sibling in (node.parent.previous_sibling, node.parent.next_sibling))
                            and node.parent.name in ('span','div','strong','p')):
                        return 'OfferUp: anunț marcat SOLD'
    if _reverb_item(url):
        primary = BeautifulSoup(str(soup.find('main') or soup), 'lxml')
        for node in primary.select('script, style, aside, nav, footer, [class*="recommend"], [id*="recommend"], [class*="related"], [id*="related"]'):
            node.decompose()
        for node in list(primary.find_all(True)):
            if node.parent is None:
                continue
            labels = ' '.join(str(node.get(key) or '') for key in ('class','id','aria-label','data-testid'))
            if re.search(r'recommend|related|similar|suggested|promoted', labels, re.I):
                node.decompose()
        heading = primary.find('h1')
        if heading:
            # Reverb's sale status precedes the seller's About this listing
            # prose. Buy controls belonging to recommendations cannot reopen it.
            for text in heading.find_all_next(string=True):
                value = ' '.join(str(text).split()).casefold()
                if value in ('about this listing', 'product specs', 'promoted similar listings'):
                    break
                if value in ('this gear has sold', 'this listing has ended'):
                    return 'Reverb: starea primară indică anunț vândut/încheiat'
    if host == 'invaluable.com' or host.endswith('.invaluable.com'):
        if soup.select_one('.closed-bid-lot-detail') or (soup.title and
                soup.title.get_text(' ',strip=True).casefold().startswith('sold at auction:')):
            return 'Invaluable: lot încheiat'
    if host == 'auctions.gardinerhoulgate.co.uk':
        for status in soup.select('span.h4.text-warning, strong'):
            if status.get_text(' ', strip=True).casefold() == 'closed':
                return 'Gardiner Houlgate: lot încheiat'
    if host.removeprefix('www.') == 'easyliveauction.com':
        for status in soup.select('.auction-section .lot-status .status'):
            if any(p.name in ('aside','nav','footer') or any(word in ' '.join(p.get('class', [])).lower()
                    for word in ('recommend','related','lot-nav-carousel')) for p in status.parents):
                continue
            if status.get_text(' ',strip=True).casefold() == 'closed':
                return 'Easy Live Auction: starea primară a lotului este Closed'
    if host.removeprefix('www.') == 'musicalinstrument-auctions.co.uk':
        date = gardiner_sale_date(soup)
        if date and date < datetime.now(ZoneInfo('Europe/London')).date():
            return 'Gardiner Houlgate: data licitației a trecut'
    if host == 'ha.com' or host.endswith('.ha.com'):
        for node in soup.find_all(string=re.compile(r'^\s*Sold on [A-Za-z]+ \d{1,2}, \d{4} for\s*:', re.I)):
            if node.parent.name not in ('script', 'style'):
                return 'Heritage: lot vândut, cu dată explicită'
    if host in ('8notes.com', 'www.8notes.com'):
        posts = soup.select('div.mmessage')
        if posts:
            original = posts[0].get_text('\n', strip=True).splitlines()
            signature = original[-1].strip() if original else ''
            if re.fullmatch(r'[A-Za-z][A-Za-z .-]{1,35}', signature):
                closed_index = -1
                for index, post in enumerate(posts[1:], 1):
                    lines = post.get_text('\n', strip=True).splitlines()
                    if lines and lines[-1].strip() == signature and re.search(
                        r'\b(?:just sold them both|the Zeta.{0,10}have (?:long )?been sold)\b',
                        ' '.join(lines[:-1]), re.I):
                        closed_index = index
                # A later explicit new offer can reopen the thread. Merely
                # being old/archived or discussing another sale never closes it.
                if closed_index >= 0 and not any(re.search(r'\b(?:for sale|I am selling|I have .{0,50}to sell)\b',
                        post.get_text(' ', strip=True), re.I) for post in posts[closed_index+1:]):
                    return 'forum: autorul anunțului confirmă vânzarea'
    return ''


def inspect_page(listing: dict, text: str, status: int, final_url: str, *, checked_at=None) -> tuple:
    """(state, reason). live/dead/non_sale/unknown; enrich only listing content."""
    from collection_pages import known_collection_url, mercatino_item_id
    market = marketplace_status.target(listing.get('url', ''))
    lot = gardiner_lot_key(listing.get('url'))
    if lot and gardiner_lot_key(final_url) != lot:
        listing['_availability_conflict'] = 'Gardiner Houlgate: redirecționare către alt lot'
        return 'unknown', listing['_availability_conflict']
    if market and marketplace_status.target(final_url) != market:
        if market[0] == 'Kijiji':
            from kijiji_availability import removed_redirect
            if removed_redirect(listing['url'], final_url):
                if checked_at is not None:
                    listing['_market_stock_observation'] = ('closed', checked_at)
                return 'dead', 'Kijiji: platforma a retras anunțul cu acest ID'
        listing['_availability_conflict'] = 'Redirecționare către alt ID de anunț'
        return 'unknown', listing['_availability_conflict']
    original_mercatino = mercatino_item_id(listing.get('url', ''))
    if original_mercatino:
        listing['_query_identity_unverified'] = True
        if original_mercatino != mercatino_item_id(final_url):
            return 'unknown', 'Mercatino: redirecționare către alt anunț'
    if listing.get('_native_mail'):
        from native_mail import item_key
        target = item_key(listing.get('url', ''))
        if not target or item_key(final_url) != target:
            return 'unknown', 'Alertă nativă: pagina nu corespunde anunțului original'
    from mercari_availability import binds_stock as mercari_binds_stock, conflicting_stock, item_key as mercari_key, stock_code
    original_mercari = mercari_key(listing.get('url', ''))
    if original_mercari and mercari_key(final_url) != original_mercari:
        return 'unknown', 'Mercari JP: redirecționare către alt anunț'
    original_offerup = _offerup_item_id(listing.get('url', ''))
    if original_offerup and _offerup_item_id(final_url) != original_offerup:
        listing['_availability_conflict'] = 'OfferUp: redirecționare către alt anunț'
        return 'unknown', 'OfferUp: redirecționare către alt anunț; necesită reverificare'
    original_reverb = _reverb_item_id(listing.get('url', ''))
    if original_reverb and _reverb_item_id(final_url) != original_reverb:
        return 'unknown', 'Reverb: redirecționare către alt anunț; necesită reverificare'
    original_willhaben = _willhaben_item_id(listing.get('url', ''))
    if original_willhaben and _willhaben_item_id(final_url) != original_willhaben:
        return 'unknown', 'Willhaben: redirecționare către alt anunț; necesită reverificare'
    from gumtree_reader import item_id as gumtree_id
    original_gumtree = gumtree_id(listing.get('url', ''))
    if original_gumtree and gumtree_id(final_url) != original_gumtree:
        return 'unknown', 'Gumtree: redirecționare către alt anunț; necesită reverificare'
    # Mercatino includes unrelated, sometimes expired ads in its recommendations.
    # Its actual item and empty-results banners are interpreted in their own DOM below.
    reason = looks_dead(status, listing["url"], final_url,
                        '' if market or original_offerup or original_mercatino or known_collection_url(final_url) or listing.get('_native_mail') else text)
    # A terminal phrase can coexist with a provider-bound SoldOut payload.
    # Keep the original verdict but capture that stronger evidence first.
    mercari_text_closed = bool(reason and original_mercari and status in (200, 203))
    if reason and not mercari_text_closed:
        if market and market[0] in ('Kijiji', 'Vinted', 'Bonhams') and status in (404, 410) and checked_at is not None:
            listing['_market_stock_observation'] = ('closed', checked_at)
        return "dead", reason
    if status >= 400:
        return "unknown", f"HTTP {status}; disponibilitatea nu poate fi verificată"
    if status not in (200, 203):
        return 'unknown', f'HTTP {status}; pagina ofertei nu poate fi verificată'
    if is_editorial_url(final_url):
        return "non_sale", "pagină editorială"
    if ARCHIVE_PATH.search(urlsplit(final_url).path):
        return "dead", "arhivă cu licitații încheiate"
    page_limit = 500000
    if market and market[0] == 'Vinted':
        from vinted_availability import MAX_PAGE_CHARS
        page_limit = MAX_PAGE_CHARS
    soup = BeautifulSoup(text[:page_limit], "lxml")
    if listing.get('_visual_detail_check'):
        from visual_search import primary_photos
        primary_photos(listing,soup,[],final_url)
    if original_offerup:
        for tag in soup.select('head link[rel~="canonical"][href], head meta[property="og:url"][content]'):
            address = urljoin(final_url, tag.get('href') or tag.get('content') or '')
            if _offerup_item_id(address) != original_offerup:
                listing['_availability_conflict'] = 'OfferUp: pagina canonică indică alt anunț'
                return 'unknown', listing['_availability_conflict']
    page_title = soup.title.get_text(' ',strip=True).casefold() if soup.title else ''
    if (page_title in ('just a moment...', 'just a moment', 'access denied', 'security check',
                       'facebook – log in or sign up', 'facebook - log in or sign up', 'log in to facebook')
            or soup.select_one('[class*="gv-Skeleton"], #challenge-running, #cf-challenge-running')):
        return 'unknown', 'pagină de acces / autentificare; oferta nu poate fi verificată'
    if market and listing.get('source') == 'search':
        listing.setdefault('_discovery_description', listing.get('description', ''))
        listing['description'] = ''
    market_status = marketplace_status.inspect(soup, final_url, market, listing, complete=len(text) <= page_limit) if market else None
    if market and market[0] == 'Kleinanzeigen':
        listing['_klein_stock_incomplete'] = market_status is None
    if market_status:
        stock, message = market_status
        if stock == 'non_sale':
            return 'non_sale', message
        if checked_at is not None and stock != 'mismatch':
            listing['_market_stock_observation'] = (stock, checked_at)
        if stock == 'closed':
            return 'dead', message
        if stock in ('held', 'mismatch'):
            listing['_availability_conflict'] = message
            return 'unknown', message
    if market and market[0] in ('Vinted', 'Bonhams'):
        if market_status and market_status[0] == 'live':
            if checked_at is not None:
                listing['_primary_available_at'] = checked_at
            return 'live', market_status[1]
        return 'unknown', market[0] + ': disponibilitatea ofertei nu a putut fi confirmată'
    if listing.get('_native_mail') or (market and market[0] in ('Kleinanzeigen', 'Kijiji')):
        from native_mail_primary import prepare_page
        native_status = prepare_page(soup, final_url)
        if native_status:
            if market and native_status[0] in ('dead', 'held') and checked_at is not None:
                listing['_market_stock_observation'] = ('closed' if native_status[0] == 'dead' else 'held', checked_at)
            if native_status[0] == 'held':
                listing['_availability_conflict'] = native_status[1]
                return 'unknown', native_status[1]
            return native_status
    item_page = is_item_url(final_url) or bool(listing.get('_direct_item_candidate'))
    from collection_pages import collection_leads
    next_pages = []
    try:
        leads = collection_leads(soup, final_url, item_page, next_pages=next_pages)
    except ValueError as exc:
        if known_collection_url(final_url):
            return 'unknown', str(exc)
        raise
    if leads is not None:
        listing['_collection_leads'] = leads
        if next_pages:
            listing['_collection_pages'] = next_pages
        return 'collection', 'pagină de rezultate; ofertele individuale necesită verificare'
    host = (urlsplit(final_url).hostname or "").lower()
    if original_mercatino:
        from scrapers.mercatino import inspect_item
        item_state = inspect_item(soup, listing, original_mercatino, checked_at)
        if item_state is not None:
            return item_state
    closed = primary_closed_reason(soup, host, final_url)
    if closed:
        if original_offerup:
            listing['_offerup_sold_badge'] = (closed, checked_at)
        return 'dead', closed
    if host == "craigslist.org" or host.endswith(".craigslist.org"):
        # Estate/garage events can end while the posting still returns HTTP 200.
        from scrapers.craigslist import CraigslistScraper, SALE_EVENT_RX
        if SALE_EVENT_RX.search(str(listing.get("title", ""))):
            dates = CraigslistScraper._sale_dates(soup)
            if not dates:
                return "unknown", "Craigslist: data vânzării nu poate fi verificată"
            if max(dates) < CraigslistScraper._local_today(soup):
                return "dead", "Craigslist: vânzare locală încheiată"
            body = soup.select_one("#postingbody")
            if body:
                listing["description"] = body.get_text(" \n", strip=True)
                listing["estate_sale"] = True
                listing["sale_end"] = max(dates).isoformat()
                return "live", "Craigslist: inventar și dată de vânzare verificate"
    from product_metadata import primary_microdata, is_primary_product, page_condition
    products, editorial = [], False
    for tag in soup.find_all("script", type="application/ld+json"):
        if any(p.name in ('aside','nav','footer') or any(word in ' '.join(p.get('class',[])).lower()
                for word in ('recommend','related')) for p in tag.parents):
            continue
        try:
            for node in _nodes(json.loads(tag.string or tag.get_text())):
                types = node.get("@type", [])
                if isinstance(types, str):
                    types = [types]
                if not isinstance(types,list):
                    types = []
                types = {str(t).lower() for t in types}
                editorial |= bool(types & EDITORIAL_TYPES)
                if "product" in types:
                    products.append(node)
        except (ValueError, TypeError):
            continue
    products.extend(primary_microdata(soup, final_url))
    # Ignore footer/recommendations, scripts and navigation when checking sale intent.
    main = soup.find("main") or soup.find(id="main-content") or soup.find(id="postingbody") or soup
    h1 = main.find("h1")
    if listing.get("source") == "search" and not market:
        listing.setdefault("_discovery_description", listing.get("description", ""))
        listing["description"] = ""
    if h1 and h1.get_text(strip=True):
        listing["title"] = h1.get_text(" ", strip=True)[:300]
    # Condition evidence must agree across JSON-LD/microdata representations;
    # a singleton without an actual URL/H1 match is not primary proof.
    primary_title = h1.get_text(' ',strip=True) if h1 else ''
    condition, condition_ambiguous = page_condition(products, final_url,primary_title)
    if condition:
        listing['condition'] = condition
    primary_products = [product for product in products if is_primary_product(product,final_url,primary_title)]
    from visual_search import primary_photos
    primary_photos(listing,soup,primary_products,final_url)
    if market and market[0] == 'Retail catalog':
        from retail_catalog import page_evidence
        market_status = page_evidence(main, final_url, market[1], listing, primary_products,
                                      condition, condition_ambiguous, len(text) <= page_limit)
        if market_status:
            stock, message = market_status
            if checked_at is not None:
                listing['_market_stock_observation'] = (stock, checked_at)
            if stock == 'held':
                listing['_availability_conflict'] = message
                return 'unknown', message

    def availability_code(offer):
        value = offer.get('availability', '')
        if original_mercari:
            return stock_code(value)
        return str(value).rsplit('/', 1)[-1].lower()

    closed_codes = ('soldout','outofstock','discontinued')
    all_closed = bool(primary_products)
    offerup_bound = bool(original_offerup)
    mercari_sold = False
    canonical_tag = soup.select_one('head link[rel~="canonical"][href]') if original_mercari else None
    canonical = canonical_tag['href'] if canonical_tag else ''
    if original_mercari and conflicting_stock(final_url, primary_products, canonical):
        listing['_availability_conflict'] = 'Mercari JP: stări contradictorii pentru aceeași ofertă'
        return 'unknown', listing['_availability_conflict']
    for product in primary_products:
        offers = product.get("offers") or []
        if isinstance(offers, dict):
            offers = [offers]
        if not isinstance(offers,list):
            offers = []
        all_closed &= bool(offers) and all(isinstance(offer,dict) and not offer.get('offers')
                    and availability_code(offer) in closed_codes for offer in offers)
        if offerup_bound:
            offerup_bound = bool(offers) and all(isinstance(offer, dict) and
                _offerup_stock_bound(final_url, product, offer) for offer in offers)
        if original_mercari and offers and all(isinstance(o, dict) and not o.get('offers')
                and availability_code(o) == 'soldout'
                and mercari_binds_stock(final_url, product, o, canonical) for o in offers):
            mercari_sold = True
    if all_closed:
        if market and market[0] == 'Retail catalog':
            listing['_availability_conflict'] = 'Comerciant: varianta consultată este indisponibilă'
            return 'unknown', listing['_availability_conflict']
        if mercari_sold and type(checked_at) in (int, float):
            listing['_mercari_stock_observation'] = ('sold', checked_at)
        closed_reason = 'toate ofertele primare sunt încheiate/indisponibile'
        if original_offerup and not offerup_bound:
            return 'unknown', 'OfferUp: stocul închis nu poate fi atribuit acestui anunț'
        if offerup_bound:
            listing['_offerup_sold_badge'] = ('OfferUp: ' + closed_reason, checked_at)
        return 'dead', closed_reason
    if mercari_text_closed:
        return 'dead', reason
    for product in primary_products:
        name = str(product.get("name") or "")
        offers = product.get("offers") or []
        offers = [offers] if isinstance(offers,dict) else offers
        if not isinstance(offers,list):
            offers = []
        for offer in offers:
            if not isinstance(offer,dict):
                continue
            availability = availability_code(offer)
            if availability in closed_codes and not offer.get('offers'):
                continue  # Another associated offer can still be available.
            if name:
                listing["title"] = html.unescape(name)[:300]
            if product.get("description"):
                listing["description"] = BeautifulSoup(str(product["description"]), "lxml").get_text(" ", strip=True)
            brand = product.get("brand") or ""
            if isinstance(brand, dict):
                brand = brand.get("name") or ""
            listing["brand"] = brand if isinstance(brand, str) else ""
            listing["model"] = product.get("model") if isinstance(product.get("model"), str) else ""
            category = product.get("category") or []
            listing["categories"] = [category] if isinstance(category, str) else category
            listing["_primary_content_checked"] = True
            if offer.get("price") is not None:
                listing["price"] = f"{offer['price']} {offer.get('priceCurrency', '')}".strip()
            if offer.get("price") is not None or availability in ("instock", "limitedavailability", "preorder"):
                if editorial:
                    return "non_sale", "articol cu linkuri către produse"
                if condition_ambiguous:
                    return 'unknown', 'condiție nou/folosit neconfirmată; date incomplete sau contradictorii'
                if availability in ('instock','limitedavailability','preorder') and type(checked_at) in (int,float):
                    listing['_primary_available_at']=checked_at
                    if original_offerup and availability in ('instock','limitedavailability'):
                        if _offerup_stock_bound(final_url, product, offer):
                            listing['_offerup_available_at'] = checked_at
                    if original_mercari and availability in ('instock', 'limitedavailability'):
                        # Matching an H1 alone or a cached price is insufficient
                        # to reopen a previously closed marketplace item.
                        if mercari_binds_stock(final_url, product, offer, canonical):
                            listing['_mercari_stock_observation'] = ('live', checked_at)
                if market and not market_status:
                    return 'unknown', 'Ofertă identificată; disponibilitatea nu a fost confirmată de platformă'
                return "live", "instrument cu ofertă structurată"
    if original_mercatino and not (primary_products and main.name == 'main'):
        return 'unknown', 'Mercatino: lipsesc detaliile primare ale anunțului'
    if editorial:
        return "non_sale", "articol / recenzie, fără ofertă proprie"
    for tag in main.find_all(["script", "style", "nav", "footer"]):
        tag.decompose()
    scoped = BeautifulSoup(str(main), "lxml")
    for related in scoped.select('aside, [class*="recommend"], [id*="recommend"], [class*="related"], [id*="related"]'):
        related.decompose()
    body = scoped.get_text(" ", strip=True)
    # Read the item body, not just the search-engine snippet. Never borrow
    # footer/recommended-product text as identity evidence.
    description = scoped.select_one('[itemprop="description"], #description, #postingbody')
    if description:
        listing["description"] = description.get_text(" \n", strip=True)
        listing["_primary_content_checked"] = True
    elif not market and (main is not soup or h1 is not None) and item_page:
        listing["description"] = scoped.get_text(" \n", strip=True)
        listing["_primary_content_checked"] = True
    if market:
        if market_status and market_status[0] == 'live' and not condition_ambiguous:
            if checked_at is not None:
                listing['_primary_available_at'] = checked_at
            return 'live', market_status[1]
        return 'unknown', 'Anunț individual; disponibilitatea nu a fost confirmată de platformă'
    if item_page and re.search(
            r"\b(?:auction ended|auction closed|sold for\s*:|sold amount\s*:|closed\s+auction date\s*:)", body, re.I):
        return "dead", "rezultat de licitație încheiată"
    if re.search(r"\b(?:closed|auction ended|sold amount)\s*[:(]", body, re.I) and listing.get("auction"):
        return "dead", "licitație încheiată"
    if host.removeprefix('www.') == 'musicalinstrument-auctions.co.uk' and item_page:
        date = gardiner_sale_date(scoped)
        if date and date >= datetime.now(ZoneInfo('Europe/London')).date() and re.search(r'Estimate:\s*£\s*\d',body,re.I):
            listing['auction'], listing['auction_sale_date'] = True, date.isoformat()
            if checked_at is not None and lot:
                listing['_gardiner_reopened'] = lot
            return 'live', 'Gardiner Houlgate: lot publicat într-o licitație viitoare; ora închiderii neconfirmată'
    if SALE_WORDS.search(body) or (host.removeprefix('www.') == 'thomann.de' and item_page
                                  and re.search(r'\bBiete\b', body)):
        # Dedicated item URLs or classifieds sales text + monetary amount.
        if item_page or re.search(r"[€$£¥]\s*\d|\d\s*(?:USD|EUR|GBP|JPY)\b", body):
            if condition_ambiguous:
                return 'unknown','condiție nou/folosit neconfirmată; date incomplete sau contradictorii'
            return "live", "pagină de vânzare / licitație"
    if item_page:
        return "unknown", "pagină de anunț; ofertă neverificată"
    return "non_sale", "nu am găsit o ofertă de vânzare"


async def verify_offer(listing: dict, client) -> tuple:
    listing.pop('_gardiner_reopened', None)
    listing.pop('_availability_conflict', None)
    listing.pop('_offerup_sold_badge', None)
    listing.pop('_offerup_available_at', None)
    remember_indexed_closed(listing)
    closed = indexed_closed_reason(listing) or saved_indexed_closed_reason(listing)
    listing.pop('_mercari_stock_observation', None)
    listing.pop('_market_stock_observation', None)
    listing.pop('_catalog_page_used', None)
    market = marketplace_status.target(listing.get('url', ''))
    started = time.time()
    listing.pop('_bonhams_bid_until', None)
    if market and market[0] == 'Kleinanzeigen' and marketplace_status.kleinanzeigen_badge(listing.get('title')):
        listing['_klein_badged_id'] = market[1]
    state, reason = await _verify_offer(listing, client)
    if market:
        observation = listing.pop('_market_stock_observation', None)
        if (market[0] == 'Kleinanzeigen' and observation is None and state in ('unknown', 'live')
                and (listing.get('_klein_badged_id') == market[1] or marketplace_status.kleinanzeigen_badge(listing.get('title')))):
            # An incomplete fetch can replace the title. Keep this ad on hold
            # across search providers until a newer first-party observation.
            observation = ('held', started)
        if observation and (observation[0] != 'live' or state == 'live'):
            if market[0] == 'Kleinanzeigen' and observation[0] == 'live':
                listing.pop('_klein_badged_id', None)
            marketplace_status.remember(market, *observation, valid_until=listing.get('_bonhams_bid_until'))
        held = marketplace_status.hold(listing['url'])
        if observation and observation[0] in ('held', 'closed') and not held:
            # A slower response can arrive after an explicitly reopened listing.
            # Do not bury the offer using superseded evidence.
            listing['_availability_conflict'] = market[0]+': a sosit o observație mai nouă pentru acest ID'
            return 'unknown', listing['_availability_conflict']
        if held == 'unverified' and state == 'live':
            return 'unknown', 'Bonhams: termenul lotului trebuie reverificat'
        if held in ('closed', 'held') and state in ('live', 'unknown'):
            if held == 'closed':
                return 'dead', market[0]+': anunț încheiat pentru același ID'
            listing['_availability_conflict'] = market[0]+': anunț indisponibil pentru același ID'
            return 'unknown', listing['_availability_conflict']
    from mercari_availability import item_key as mercari_key, negative as mercari_negative, record as mercari_record
    mercari = mercari_key(listing.get('url', ''))
    observation = listing.pop('_mercari_stock_observation', None)
    if mercari and state == 'unknown' and listing.get('_availability_conflict'):
        return state, reason
    if mercari and observation:
        stock, checked = observation
        mercari_record({mercari: stock}, checked)
        if stock == 'sold' and not mercari_negative(listing['url']):
            listing['_availability_conflict'] = 'Mercari JP: stări primare contradictorii; reverificare necesară'
            return 'unknown', listing['_availability_conflict']
    if mercari and state in ('live', 'unknown'):
        closure = mercari_negative(listing['url'])
        if closure == 'sold':
            return 'dead', 'Mercari JP: vândut conform stării primare a aceluiași ID'
        if closure == 'trading':
            listing['_availability_conflict'] = 'Mercari JP: tranzacție în curs pentru același ID'
            return 'unknown', listing['_availability_conflict']
    if state=='live':
        from listing_feedback import clear_ended_with_primary
        stamp = '_offerup_available_at' if _offerup_item_id(listing.get('url')) else '_primary_available_at'
        clear_ended_with_primary(listing.get('url',''),listing.get(stamp))
    from listing_feedback import ended_reason
    owner_closed=ended_reason(listing.get('url','')) if state in ('unknown','live') else ''
    if owner_closed:
        listing['_availability_conflict']=owner_closed
        return 'unknown',owner_closed+'; '+reason
    if state in ('unknown', 'live'):
        held = auction_hold(listing.get('url', ''))
        if held == AUCTION_ENDED:
            return 'dead', AUCTION_ENDED
        if held:
            listing['_availability_conflict'] = 'GovDeals/AllSurplus: ' + held
            return 'unknown', listing['_availability_conflict'] + '; ' + reason
    from ebay_primary import hold as ebay_hold, target as ebay_target, remember as ebay_remember
    ebay_record = ebay_hold(listing.get('url', ''))
    if ebay_record and ebay_record['state'] == 'held':
        if state == 'live' and listing.get('_primary_content_checked'):
            # A new bound primary HTML offer can recover an old API hold when
            # the API refresh is unavailable. Redirect-ID guards apply below.
            ebay_remember(ebay_target(listing['url']), {'state': 'live', 'reason': reason,
                'listing': {}}, time.time())
        elif state == 'unknown':
            listing['_availability_conflict'] = ebay_record['reason']
            return state, ebay_record['reason'] + '; ' + reason
    if _offerup_item_id(listing.get('url', '')):
        badge = listing.pop('_offerup_sold_badge', None)
        checked = listing.pop('_offerup_available_at', None)
        if state == 'dead' and badge:
            if badge[1] is not None:
                _record_offerup_primary(listing, *badge)
            else:
                # An extraction may have come from a cache. Preserve its negative
                # as indexed evidence without claiming a new direct observation.
                from provider_state import write
                write(_indexed_state_key(listing), {'reason':'Extragere a paginii: '+badge[0],
                                                     'observed':time.time()})
        elif state == 'live' and checked:
            _record_offerup_primary(listing, '', checked)
        closed = saved_indexed_closed_reason(listing)
        if closed and state in ('unknown', 'live'):
            listing['_availability_conflict'] = closed
            return 'unknown', closed + '; ' + reason
        if state == 'live' and not checked:
            return 'unknown', 'OfferUp: anunț identificat, disponibilitate neconfirmată'
        return state, reason
    if state == 'live' and closed and gardiner_lot_key(listing.get('url')) and not listing.pop('_gardiner_reopened', None):
        listing['_availability_conflict'] = closed
        return 'unknown', closed + '; ' + reason
    if state == 'live' and closed:
        from provider_state import write
        write(_indexed_state_key(listing), {})
    if state == 'unknown' and closed:
        listing['_availability_conflict'] = closed
        return state, closed + '; ' + reason
    return state, reason


async def _verify_offer(listing: dict, client) -> tuple:
    listing.pop("_primary_content_checked", None)
    listing.pop('_primary_available_at',None)
    checked_started=time.time()
    url = listing.get("url", "")
    from collection_pages import mercatino_item_id, mercatino_public_url
    if urlsplit(url).hostname == 'mercatinomusicale.com':
        url = listing['url'] = mercatino_public_url(url)
    original_mercatino = mercatino_item_id(url)
    primary_market = marketplace_status.target(url)
    if original_mercatino:
        listing['_query_identity_unverified'] = True
    if (urlsplit(url).hostname or '').lower() == 'auctions.gardinerhoulgate.co.uk':
        from database import canonical_url
        url = listing['url'] = canonical_url(url)
    if is_disabled_source(url):
        return "non_sale", "sursă eliminată la cererea proprietarului"
    if not public_url(url):
        return "non_sale", "URL public invalid"
    from leboncoin_api import cached_offer as leboncoin_offer, closed_reason as leboncoin_closed
    from leboncoin_api import item_id as leboncoin_id
    native=leboncoin_offer(url)
    from listing_feedback import ended_reason
    lbc_observed=0
    if leboncoin_id(url) and (not native or time.time() - native['checked'] > 6 * 3600 or ended_reason(url)):
        from leboncoin_native import refresh_primary
        try:
            started=time.time()
            refreshed=await refresh_primary(url)
            if (isinstance(refreshed,dict) and refreshed.get('_leboncoin_observed_state')=='live'
                    and refreshed.get('_leboncoin_primary_checked') is True
                    and leboncoin_id(refreshed.get('url',''))==leboncoin_id(url)):
                lbc_observed=started
        except Exception:
            pass  # prior negative evidence survives an unreadable refresh
        native=leboncoin_offer(url)
    native_closed=leboncoin_closed(url)
    if native_closed:
        return 'dead','Leboncoin: '+native_closed
    if native:
        verified=native['listing']
        if verified.get('_leboncoin_observed_state')=='dead':
            return 'dead','Leboncoin: état indisponible vérifié sur le même identifiant'
        if verified.get('_leboncoin_observed_state')=='held':
            listing['_availability_conflict']='Leboncoin: rezervat/ascuns la verificarea primară'
            return 'unknown',listing['_availability_conflict']
        if (verified.get('_leboncoin_observed_state')=='live'
                or verified.get('_leboncoin_primary_checked') is True):
            origin=listing.get('source')
            listing.update(verified)
            if origin:
                listing['source']=origin
            listing['_primary_content_checked']=True
            if verified.get('_leboncoin_observed_state')=='live':
                listing['_primary_available_at']=lbc_observed
                route = 'API mobil public' if verified.get('_leboncoin_verification_source')=='native mobile API' else 'Actor'
                return 'live','Leboncoin: detalii primare și stare activă verificate prin '+route
            return 'unknown','Leboncoin: identitate verificată în API primar; disponibilitate neconfirmată'
    from facebook_discovery import cached_offer
    facebook = cached_offer(url)
    if facebook:
        verified = facebook['listing']
        if verified.get('apify_is_sold') is True:
            return 'dead', 'Facebook: vândut la verificarea detaliilor'
        if (verified.get('apify_is_pending') is True or verified.get('apify_is_hidden') is True
                or verified.get('apify_is_live') is False):
            origin = listing.get('source')
            listing.update(verified)
            if origin:
                listing['source'] = origin
            return 'unknown', 'Facebook: rezervat, ascuns sau momentan indisponibil'
        from scrapers.apify_facebook import available
        if facebook['checked'] >= time.time() - 6 * 3600 and available(verified):
            origin = listing.get('source')
            listing.update(verified)
            if origin:
                listing['source'] = origin
            listing['_primary_content_checked'] = True
            listing['_primary_available_at']=verified.get('apify_observed_since',0)
            return 'live', 'Facebook: detalii verificate prin Apify'
    if is_editorial_url(url):
        return "non_sale", "pagină editorială"
    if ARCHIVE_PATH.search(urlsplit(url).path):
        return "dead", "arhivă cu licitații încheiate"
    if not await public_dns(url):
        return "unknown", "destinația publică nu poate fi verificată"
    from ebay_primary import target as ebay_target, fetch_primary as ebay_fetch
    ebay = ebay_target(url)
    if ebay:
        try:
            primary = await ebay_fetch(url)
            if primary:
                if primary['state'] == 'held':
                    listing['_availability_conflict'] = primary['reason']
                    return 'unknown', primary['reason']
                if primary.get('listing'):
                    listing.update(primary['listing'])
                    listing['_primary_content_checked'] = True
                    listing['_ebay_primary_checked_at'] = primary['checked']
                    if primary['state']=='live':listing['_primary_available_at']=primary['checked']
                    return primary['state'], primary['reason']
        except Exception:
            pass  # auth/transport/schema/quota failures retain the HTML/unknown route
    gov = GOVDEALS_RX.search(url)
    if gov:
        from scrapers.govdeals import (GovDealsClient, parse_asset, asset_closed_reason,
                                      IncompleteAuctionDetails, ConflictingAuctionDetails, display_unavailable, display_hold)
        try:
            is_surplus = (urlsplit(url).hostname or "").endswith("allsurplus.com")
            api = GovDealsClient(client, "AD" if is_surplus else "GD", 2 if is_surplus else 1)
            await api.initialize()
            data = await api.asset(*gov.groups())
            closed = asset_closed_reason(data)
            if closed:
                return 'dead', 'GovDeals: ' + closed
            held = display_hold(*gov.groups(), api.business_id, api.site_id)
            if display_unavailable(data) or held:
                listing['_availability_conflict'] = 'GovDeals/AllSurplus: ' + (held or 'lot momentan ascuns; reverificare păstrată')
                return 'unknown', listing['_availability_conflict']
            verified = parse_asset(data, platform="AllSurplus" if is_surplus else "GovDeals",
                                   host="www.allsurplus.com" if is_surplus else "www.govdeals.com")
            if not verified:
                closed = asset_closed_reason(data)
                return ("dead", "GovDeals: " + closed) if closed else (
                    "unknown", "GovDeals: date primare incomplete; necesită reverificare")
            listing.update({k: v for k, v in verified.items() if k not in ("id", "source")})
            listing["_primary_content_checked"] = True
            listing['_primary_available_at']=checked_started
            return "live", "GovDeals: licitație activă verificată prin API"
        except ConflictingAuctionDetails as exc:
            listing['_availability_conflict'] = str(exc)
            return 'unknown', 'GovDeals/AllSurplus: ' + str(exc)
        except IncompleteAuctionDetails:
            return 'unknown', 'GovDeals: API răspunde fără detaliile lotului; necesită reverificare'
        except Exception:
            return "unknown", "GovDeals: API indisponibil"
    reverb = REVERB_ITEM_RX.search(url)
    host = (urlsplit(url).hostname or "").lower()
    if reverb and (host == "reverb.com" or host.endswith(".reverb.com")):
        try:
            from reverb_api import get_listing, listing_state, remember_availability
            response = await get_listing(client, reverb.group(1))
            if response.status_code == 404:
                return "dead", "reverb: not found"
            if response.status_code == 200:
                try:
                    data = response.json()
                except (ValueError, TypeError):
                    data = None
                state = listing_state(data, reverb.group(1))
                if state != 'unknown':
                    remember_availability(data)
                if state not in ('unknown', 'live'):
                    return "dead", f"reverb state={state}"
                if state == "live":
                    if (any(data.get(k) is not None and not isinstance(data[k],str)
                            for k in ('title','description','make','model','finish'))
                            or any(data.get(k) is not None and not isinstance(data[k],dict)
                                   for k in ('condition','price'))):
                        raise ValueError('invalid Reverb listing attributes')
                    from scrapers.reverb import identity_fields
                    from filters import is_zeta_violin
                    identity = identity_fields(data)
                    api_title = (data.get('title') or '').strip()
                    api_description = BeautifulSoup(data.get('description') or '', 'lxml').get_text(' ',strip=True)
                    if not api_title and not is_zeta_violin('',api_description,brand=identity['brand'],
                                                          model=identity['model'],categories=identity['categories']):
                        # Live status alone does not identify the offered object.
                        # Keep weak discovery in the queue if HTML is blocked.
                        listing['_query_identity_unverified'] = True
                        raise ValueError('Reverb primary item identity missing')
                    listing["title"] = api_title
                    listing["description"] = api_description
                    listing.update(identity)
                    from reverb_api import gallery_urls, reactivated
                    listing["_primary_photos"] = gallery_urls(data)
                    if reopened_at := reactivated(reverb.group(1)):
                        listing['_reverb_reactivated'] = reopened_at
                    listing["_primary_content_checked"] = True
                    listing['_primary_available_at']=checked_started
                    listing["condition"] = (data.get("condition") or {}).get("display_name", "")
                    price = data.get("price") or {}
                    if price.get("amount") is not None:
                        listing["price"] = f"{price['amount']} {price.get('currency', '')}"
                    # Search rows no longer carry the seller's location; the item does.
                    from scrapers.reverb import ReverbScraper
                    location = ReverbScraper._location(data)
                    if location != "Unknown":
                        listing["location"] = location
                        if ReverbScraper()._is_excluded_location(location):
                            return "non_sale", "Reverb: localizare exclusă"
                    return "live", "Reverb: anunț activ verificat prin API"
        except Exception:
            pass
    try:
        current = url
        from mercari_availability import item_key as mercari_key
        original_mercari = mercari_key(url)
        for _ in range(5):
            if original_mercari and mercari_key(current) != original_mercari:
                return 'unknown', 'Mercari JP: redirecționare către alt anunț'
            if original_mercatino and mercatino_item_id(current) != original_mercatino:
                return 'unknown', 'Mercatino: redirecționare către alt anunț'
            if listing.get('_native_mail'):
                from native_mail import item_key
                if not item_key(url) or item_key(current) != item_key(url):
                    return 'unknown', 'Alertă nativă: redirecționare către altă ofertă'
            if ebay:
                observed_ebay = ebay_target(current)
                if not observed_ebay or (observed_ebay['id'], observed_ebay['variation']) != (ebay['id'], ebay['variation']):
                    return 'unknown', 'eBay: redirecționare către alt anunț sau variație; necesită reverificare'
            original_reverb = _reverb_item_id(listing.get('url', ''))
            if original_reverb and _reverb_item_id(current) != original_reverb:
                return 'unknown', 'Reverb: redirecționare către alt anunț; necesită reverificare'
            original_willhaben = _willhaben_item_id(listing.get('url', ''))
            if original_willhaben and _willhaben_item_id(current) != original_willhaben:
                return 'unknown', 'Willhaben: redirecționare către alt anunț; necesită reverificare'
            from gumtree_reader import item_id as gumtree_id
            original_gumtree = gumtree_id(listing.get('url', ''))
            if original_gumtree and gumtree_id(current) != original_gumtree:
                return 'unknown', 'Gumtree: redirecționare către alt anunț; necesită reverificare'
            if is_disabled_source(current):
                return "non_sale", "redirecționare către o sursă eliminată"
            if not public_url(current):
                return "non_sale", "redirect către URL nepublic"
            if current != url and not await public_dns(current):
                return "non_sale", "redirect către destinație nepublică sau neverificată"
            response_started=time.time()
            response = await client.get(current, follow_redirects=False, headers={"User-Agent": UA})
            if response.is_redirect and response.headers.get("location"):
                from urllib.parse import urljoin
                destination = urljoin(current, response.headers["location"])
                if primary_market and primary_market[0] == 'Vinted' and marketplace_status.target(destination) != primary_market:
                    listing['_availability_conflict'] = 'Vinted: redirecționare către altă ofertă sau altă piață'
                    return 'unknown', listing['_availability_conflict']
                if primary_market and primary_market[0] == 'Kijiji':
                    from kijiji_availability import removed_redirect
                    if marketplace_status.target(current) == primary_market and removed_redirect(url, destination):
                        listing['_market_stock_observation'] = ('closed', response_started)
                        return 'dead', 'Kijiji: platforma a retras anunțul cu acest ID'
                    if marketplace_status.target(destination) != primary_market:
                        listing['_availability_conflict'] = 'Kijiji: redirecționare fără dovadă de retragere pentru acest ID'
                        return 'unknown', listing['_availability_conflict']
                if response.status_code == 308 and _willhaben_item_id(listing.get('url','')):
                    from willhaben_reader import expired_redirect
                    if expired_redirect(listing['url'],destination):
                        return 'dead', 'Willhaben: redirecționarea primară confirmă ID-ul anunțului expirat'
                current = destination
                continue
            state, reason = inspect_page(listing, response.text, response.status_code, current,checked_at=response_started)
            if state == 'unknown' and listing.get('_availability_conflict') and (
                    original_mercari or listing.get('_native_mail') or marketplace_status.target(url)):
                # A fresh primary reservation overrides older fallback/cache content.
                return state, reason
            if (state == 'unknown' and primary_market and primary_market[0] == 'Kleinanzeigen'
                    and response.status_code == 200 and listing.pop('_klein_stock_incomplete', False)):
                # A partial rendering can expose the title/price but omit the ad
                # status. Revalidate the same public item once before alerting.
                probe = dict(listing)
                observed = time.time()
                try:
                    again = await client.get(current, follow_redirects=False, timeout=5,
                        headers={'User-Agent': UA, 'Accept':'text/html', 'Cache-Control':'no-cache'})
                    reason = f'Kleinanzeigen: disponibilitate neconfirmată după reverificare (HTTP {again.status_code})'
                    if again.status_code in (200, 404, 410) and marketplace_status.target(str(again.url)) == primary_market:
                        verdict, detail = inspect_page(probe, again.text, again.status_code, str(again.url), checked_at=observed)
                        if probe.get('_market_stock_observation') or probe.get('_availability_conflict'):
                            listing.update(probe)
                            return verdict, 'Reverificare Kleinanzeigen: ' + detail
                except httpx.HTTPError as exc:
                    reason = 'Kleinanzeigen: disponibilitate neconfirmată după reverificare (' + type(exc).__name__ + ')'
            if (state == 'unknown' and (urlsplit(current).hostname or '').lower()
                    in ('willhaben.at','www.willhaben.at')):
                try:
                    from willhaben_reader import fetch as private_read
                    from urllib.parse import urlunsplit
                    parts = urlsplit(current)
                    private_url = urlunsplit((parts.scheme,parts.netloc,parts.path,'',''))
                    private = await private_read(private_url,client)
                    if private is not None and private[0] == 308 and len(private) > 3:
                        from willhaben_reader import expired_redirect
                        if expired_redirect(listing['url'],private[3]):
                            return 'dead', 'Willhaben: redirecționarea primară US confirmă ID-ul anunțului expirat'
                    if private is not None and private[0] in (200,404,410):
                        code, rendered, final = private[:3]
                        state, reason = inspect_page(listing, rendered, code, final)
                        reason = 'Private US native: ' + reason
                except Exception:
                    pass  # Existing independent reserve remains; never invent stock.
            if (state == 'unknown' and response.status_code in (247,403)
                    and (urlsplit(current).hostname or '').lower() in ('gumtree.com','www.gumtree.com')):
                try:
                    from public_node_fetch import fetch as node_fetch
                    code, rendered, final = await node_fetch(current)
                    state, reason = inspect_page(listing, rendered, code, final)
                    reason = 'Public Node: ' + reason
                except Exception:
                    pass  # Keep the existing independent reserve and unknown route.
            if state == 'unknown' and original_gumtree:
                try:
                    from gumtree_reader import fetch as private_gumtree
                    from urllib.parse import urlunsplit
                    parts = urlsplit(current)
                    private = await private_gumtree(urlunsplit((parts.scheme,parts.netloc,parts.path,'','')), client)
                    if private is not None and private[0] in (200,404,410):
                        state, reason = inspect_page(listing, private[1], private[0], private[2])
                        reason = 'Private US native: ' + reason
                except Exception:
                    pass  # Blocked/limited access is unknown, never a fabricated sold result.
            if state == 'unknown' and (urlsplit(current).hostname or '').removeprefix('www.') == 'musicalinstrument-auctions.co.uk':
                try:
                    from browser_fetch import PublicSearchBrowser
                    async with PublicSearchBrowser() as browser:
                        code, rendered = await browser.fetch(current)
                    state, reason = inspect_page(listing, rendered, code, current)
                    reason = 'Public Chromium: ' + reason
                except Exception:
                    pass  # failed access remains unknown, never proof of sold
            if state == 'unknown' and not (listing.get('_native_mail') and listing.get('_availability_conflict')):
                from primary_page_reserve import fresh_primary_page
                recovered = await fresh_primary_page(current, client)
                if recovered:
                    state, reason = inspect_page(listing, recovered, 200, current)
                    reason = 'Exa live: ' + reason
            return state, reason
        return "unknown", "prea multe redirecționări"
    except Exception:
        return "unknown", "pagina nu a putut fi accesată"
