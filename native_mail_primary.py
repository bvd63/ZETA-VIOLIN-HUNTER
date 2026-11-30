"""Bind visible status and description to the item linked by a saved-search email."""

import re
from urllib.parse import urljoin

from bs4.element import Comment, Tag

from liveness import DEAD_MARKERS, looks_dead
from native_mail import item_key

_RECOMMENDATION = re.compile(r'recommend|related|similar|suggested|promoted|sponsored|cross.sell|more.from.seller', re.I)
_DESCRIPTION = re.compile(r'description|beschreibung|descrizione|seller.bio|seller.profile|seller.rating|review|feedback', re.I)
_CLOSED = re.compile(
    r'(?:(?:statut|status|stato)\s*:\s*)?(?:sold(?: out)?|ended|expired|verkauft|beendet|abgelaufen|'
    r'vendu[e]?|annonce terminée|annonce désactivée|vendut[oa]|annuncio scaduto|annuncio rimosso)[.!]?', re.I)
_HELD = re.compile(r'(?:(?:statut|status|stato)\s*:\s*)?(?:reserved|pending|reserviert|réservé[e]?|riservat[oa]|prenotat[oa])[.!]?', re.I)
# Primary status banner on Ricardo item 1264116010. "Verkauft von" is a seller label.
_RICARDO_CLOSED = re.compile(r'\b(?:der artikel wurde erfolgreich verkauft|dieser artikel wurde für (?:chf|fr\.)\s*[\d.,’\' ]+ verkauft)\b', re.I)
_CONTINUATION = re.compile(r'^(?:by|as\s+is|separately|von|durch|par|séparément|da|separatamente)\b', re.I)


def _labels(tag):
    return ' '.join(str(tag.get(k) or '') for k in ('class', 'id', 'aria-label', 'data-testid', 'itemprop'))


def _trim_foreign(soup, url, target):
    for node in soup.find_all(True):
        if node.parent is None:
            continue
        labels = _labels(node)
        primary_sidebar = node.name == 'aside' and re.search(r'buybox|purchase.panel|listing.status|auction.status', labels, re.I)
        if (node.name in ('nav', 'footer', 'style', 'template') or (node.name == 'aside' and not primary_sidebar)
                or _RECOMMENDATION.search(labels)):
            node.decompose()
    heading = soup.find('h1')
    for link in soup.find_all('a', href=True):
        if link.parent is None:
            continue
        other = item_key(urljoin(url, link['href']))
        if not other or other == target:
            continue
        box = link.find_parent(('li', 'article', 'div', 'section'))
        if (box and not any(node is heading for node in box.find_all('h1'))
                and not _DESCRIPTION.search(_labels(box))
                and not box.select_one('#description, [itemprop="description"], [data-testid*="description"]')):
            box.decompose()
        else:
            link.decompose()


def prepare_page(soup, url):
    """Trim foreign cards in place before ANY status, JSON-LD or identity check."""
    target = item_key(url)
    if not target:
        return 'unknown', 'Alertă nativă: ID primar absent'
    # A soft redirect may return 200 at the requested URL while embedding the
    # canonical identity of a different ad. Neither item's state is transferable.
    for selector, attribute in (('link[rel~="canonical"]', 'href'), ('meta[property="og:url"]', 'content')):
        for node in soup.head.select(selector) if soup.head else ():
            canonical = item_key(urljoin(url, node.get(attribute, '')))
            if canonical and canonical != target:
                return 'unknown', 'Alertă nativă: ID canonic diferit'
    if soup.title and 'captcha' in soup.title.get_text(' ', strip=True).casefold():
        return 'unknown', 'Alertă nativă: acces condiționat de CAPTCHA'

    _trim_foreign(soup, url, target)
    main = soup.find('main')
    for string in (soup.body or soup).find_all(string=True):
        if string.parent.name in ('script', 'style') or isinstance(string, Comment) or not string.strip():
            continue
        parent = string.parent
        ancestors = list(string.parents)
        if any(tag.name in ('a', 'head', 'form', 'noscript') or tag.has_attr('hidden')
               or tag.get('aria-hidden') == 'true' or re.search(r'display\s*:\s*none', tag.get('style', ''), re.I)
               or _DESCRIPTION.search(_labels(tag)) for tag in ancestors):
            continue
        label = ' '.join(string.split())
        if len(label) > 280:
            continue
        if target[0] == 'Ricardo' and _RICARDO_CLOSED.search(label):
            return 'dead', 'Ricardo: vânzare confirmată de bannerul anunțului'
        if main and not any(tag is main for tag in ancestors):
            continue
        if _CLOSED.fullmatch(label) or _HELD.fullmatch(label):
            # Inline "sold <em>by</em> ..." and "<b>Sold</b> as is" describe
            # the seller or the terms. They are not terminal status badges.
            container = parent if parent.get_text(' ', strip=True) != label else parent.parent
            if isinstance(container, Tag):
                text = container.get_text(' ', strip=True)
                tail = text.partition(label)[2].lstrip()
                if _CONTINUATION.match(tail):
                    continue
            if _HELD.fullmatch(label):
                return 'held', 'Alertă nativă: anunț rezervat pe pagina primară'
            return 'dead', 'Alertă nativă: anunț încheiat pe pagina primară'
        # A bare German/French 'no longer available' inside a sentence
        # about a case or bow is not a status for the violin.
        if (label.casefold().strip(' .!') in DEAD_MARKERS or re.match(
                r'^(?:sorry[,! ]+|leider[,! ]+)?(?:this (?:item|listing|ad|auction|posting|page)|'
                r'dies(?:er artikel|e anzeige|es angebot)|cette annonce|cet article|questo annuncio)\b', label, re.I)):
            if looks_dead(200, url, url, label):
                return 'dead', 'Alertă nativă: pagina primară indică un anunț indisponibil'
    return None
