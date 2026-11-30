"""Public second-hand violin/viola classifieds on Mercatino Musicale."""
import hashlib
import re
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from collection_pages import known_collection_url, mercatino_item_id, mercatino_public_url
from database import canonical_url
from discovery_queue import DiscoveryQueue
from scrapers.base import BaseScraper, BROWSER_HEADERS

SEARCH_URL = 'https://www.mercatinomusicale.com/ann/search.asp?ct=65&gp=2&kw=zeta&rp=6'
TERMINAL = re.compile(
    r'(?:^|[.!?:]\s*|\b(?:questo |il |lo |l[’\x27]))(?:annuncio\s+(?:scaduto|rimosso|chiuso)|'
    r'(?:violino|strumento|articolo|annuncio)\s+(?:non (?:è )?più disponibile|'
    r'(?:è (?:stato )?|già )venduto\b(?!\s+(?:da|con)\b)))', re.I)
SOLD_LABEL = re.compile(r'^\s*(?:\[|\()?\s*(?:già\s+)?vendut[oa](?:\s*$|\s*[]).!,:|–-])'
                        r'|(?:\[|\()vendut[oa][])]\s*$', re.I)
HELD_LABEL = re.compile(r'^\s*(?:\[|\()?\s*(?:prenotat[oa]|riservat[oa])(?:\s*$|\s*[]).!,:|–-])'
                        r'|(?:\[|\()(?:prenotat[oa]|riservat[oa])[])]\s*$', re.I)


def _text(node) -> str:
    return node.get_text(' ', strip=True) if node else ''


def _link(base: str, href: str) -> str:
    try:
        return urljoin(base, href)
    except ValueError:
        return ''


def search_page(soup, url: str) -> tuple[list, list]:
    """Extract primary results and pagination. Zero-match pages also show a full unrelated catalog."""
    warning = soup.select_one('#search_main > .boxmsg_warn .tit')
    if _text(warning).casefold() == 'la tua ricerca non ha prodotto risultati':
        return [], []
    result = soup.select_one('#search_main #search_result')
    if not result:
        raise ValueError('Mercatino: lista de rezultate nu este accesibilă')
    leads = {}
    for card in result.select('.box_prod a.box_prod_link[href]'):
        target = _link(url, card['href'])
        item_id = mercatino_item_id(target)
        if not item_id or item_id in leads:
            continue
        target = canonical_url(target)
        leads[item_id] = {
            'id': 'collection_' + hashlib.sha256(target.encode()).hexdigest()[:20],
            'platform': 'Mercatino Musicale', 'source': 'search', 'url': mercatino_public_url(target),
            'title': _text(card.select_one('.tit')) or 'Annuncio #' + item_id,
            'description': _text(card.select_one('.desc')),
            'price': 'See listing', 'location': _text(card.select_one('.place:not(.data)')) or 'Unknown',
            '_discovered_via': url, '_query_identity_unverified': True,
        }
    if not leads:
        raise ValueError('Mercatino: răspuns fără anunțuri identificabile sau confirmare zero')
    selected = result.select_one('#search_btm_pag .option.selected[data-value]')
    path = urlsplit(url)
    slug_page = re.search(r'[-_]pg(\d+)(?:[-_.]|$)', path.path, re.I)
    current = max((int(value) for value in (
        selected['data-value'] if selected else '', parse_qs(path.query).get('pg', [''])[0],
        slug_page[1] if slug_page else '') if re.fullmatch(r'[0-9]{1,6}', value)), default=1)
    pages = {}
    for option in result.select('#search_btm_pag a.option[data-value][href]'):
        page = option['data-value']
        target = _link(url, option['href'])
        if re.fullmatch(r'[0-9]{1,6}', page) and int(page) > current and known_collection_url(target):
            pages[page] = {'id': 'mercatino_search_' + hashlib.sha256(target.encode()).hexdigest()[:20],
                           'platform': 'Mercatino Musicale', 'source': 'search', 'url': mercatino_public_url(target),
                           'title': f'Rezultate Mercatino, pagina {page}', '_discovered_via': url,
                           '_query_identity_unverified': True, '_discovery_priority': 1}
    return list(leads.values()), list(pages.values())


def inspect_item(soup, listing: dict, item_id: str, checked_at) -> tuple | None:
    """Read only the primary ad. An ordinary Product page can still use the shared verifier."""
    heading = soup.select_one('#ann_head')
    for tag in soup.select('link[rel~=canonical][href], meta[property="og:url"][content]'):
        canonical = _link(listing['url'], tag.get('href') or tag.get('content', ''))
        if mercatino_item_id(canonical) != item_id:
            return 'unknown', 'Mercatino: identificatorul paginii diferă de anunțul cerut'
    missing = soup.select_one('.ann_notfound_main .boxmsg_warn .tit')
    if _text(missing).casefold() == 'annuncio non trovato' and not heading:
        return 'dead', 'Mercatino: anunțul a fost retras sau a expirat'
    if not heading:
        return None
    title = _text(heading.select_one('h1'))
    code = re.fullmatch(r'Codice annuncio:\s*#\s*(\d+)', _text(heading.select_one('.code')), re.I)
    if not title or not code or code[1] != item_id or missing:
        return 'unknown', 'Mercatino: identitatea anunțului nu poate fi confirmată'
    details = soup.select_one('#anndesk_wrap')
    if not details:
        return 'unknown', 'Mercatino: detaliile anunțului lipsesc'
    listing['title'] = title
    listing['description'] = _text(details.select_one('.ann_desc_body'))
    listing['_primary_content_checked'] = True
    listing['condition'] = _text(heading.select_one('.cond'))
    amount = details.select_one('#ann_maindata #przdata .prz')
    listing['price'] = amount.get_text(strip=True) if amount else 'See listing'
    listing['location'] = _text(details.select_one('.ann_contactdata_map .address')) or 'Unknown'
    image = details.select_one('#ann_prvw_img_0')
    if image:
        image_url = image.get('data-src') or image.get('src', '')
        if image_url.startswith('https://pics.mercatinomusicale.com/'):
            listing['image_url'] = image_url
    # Italian seller attribution "venduto da" and sold recommendations occur on live items.
    # Only explicit terminal text about the actual ad/instrument can override its contact control.
    description = listing['description']
    if (HELD_LABEL.search(title) or HELD_LABEL.search(description)):
        listing['_availability_conflict'] = 'Mercatino: rezervat la verificarea ofertei'
        return 'unknown', listing['_availability_conflict']
    if (SOLD_LABEL.search(title) or SOLD_LABEL.search(description) or TERMINAL.search(title) or TERMINAL.search(description)
            or re.search(r'(?:^|[–|:([\s-])vendut[oa][!)\]. ]*$', title, re.I)
            or re.fullmatch(r'(?:già\s+)?vendut[oa][!. ]*', description, re.I)):
        if re.search(r'\b(?:ancora|di nuovo|tuttora) disponibile\b', description, re.I):
            listing['_availability_conflict'] = 'Mercatino: stări contradictorii în textul primar'
            return 'unknown', listing['_availability_conflict']
        return 'dead', 'Mercatino: vânzarea anunțului este încheiată'
    for button in details.select('#ann_maindata #mainbtn .cta'):
        target = button.get('onclick', '') + ' ' + button.get('href', '')
        target_id = re.search(r'[?&]ida=(\d+)(?=[&#\s\x27"\)]|$)', target)
        if _text(button).casefold() == 'contatta il venditore' and target_id:
            if target_id[1] != item_id:
                listing['_availability_conflict'] = 'Mercatino: opțiunea de contact indică alt anunț'
                return 'unknown', listing['_availability_conflict']
            if type(checked_at) in (int, float):
                listing['_primary_available_at'] = checked_at
            return 'live', 'Mercatino: anunț publicat cu opțiune de contact pentru același ID'
    return 'unknown', 'Mercatino: anunț identificat, disponibilitate neconfirmată'


class MercatinoScraper(BaseScraper):
    name = 'Mercatino Musicale'

    async def search(self) -> list:
        async with self.make_client(headers=BROWSER_HEADERS) as client:
            self.record_discovery_query('zeta; Italia; Violini / Viole; Annunci Usato')
            try:
                response = await client.get(SEARCH_URL)
                response.raise_for_status()
                if not known_collection_url(str(response.url)):
                    raise ValueError('Mercatino: redirecționare în afara căutării')
                leads, pages = search_page(BeautifulSoup(response.content, 'lxml'), str(response.url))
            except (httpx.HTTPError, ValueError) as exc:
                self.content_failures.append(str(exc) if isinstance(exc, ValueError)
                                             else 'Mercatino: cerere nereușită ' + type(exc).__name__)
                return []
        # Remaining results pages use the existing bounded, restart-safe detail queue.
        if pages:
            with DiscoveryQueue('search:' + self.name) as queue:
                queue.put(pages)
        self.fetched = len(leads)
        self.coverage_stats = {'first_page_individual_items': len(leads),
                               'additional_pages_queued': len(pages)}
        return leads
