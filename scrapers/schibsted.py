"""
Schibsted / Vend "recommerce" marketplaces — FINN (NO), Tori (FI), DBA (DK),
Blocket (SE).

All four run the same "recommerce" search page and embed the result list as
schema.org JSON-LD (ItemList of Product with name, description, url, image,
offers.price/priceCurrency), so one parser covers all of them. DBA and Blocket
moved to this route from /soeg/ and /annonser/hela_sverige. A redirect from the
old address can drop the search words and return unrelated recent ads, so every
response must still carry the requested term.
"""

from keywords import whole_market_queries

import json
import logging
from html import unescape
from urllib.parse import parse_qs, urlsplit
from bs4 import BeautifulSoup
from scrapers.base import BaseScraper, BROWSER_HEADERS
from native_candidates import card_hints

log = logging.getLogger(__name__)

# (label, search url, query param, country, currency, keywords)
SITES = [
    ('FINN', 'https://www.finn.no/recommerce/forsale/search', 'q', 'Norway', 'NOK', 'no'),
    ('Tori', 'https://www.tori.fi/recommerce/forsale/search', 'q', 'Finland', 'EUR', 'fi'),
    ('DBA', 'https://www.dba.dk/recommerce/forsale/search', 'q', 'Denmark', 'DKK', 'da'),
    ('Blocket', 'https://www.blocket.se/recommerce/forsale/search', 'q', 'Sweden', 'SEK', 'sv'),
]


class SchibstedScraper(BaseScraper):
    name = "FINN/Tori/DBA/Blocket"

    async def search(self) -> list:
        if not hasattr(self, 'failures'):
            self.reset_health()
        results = {}
        sites = {}
        self.coverage_stats = {'sites': sites}

        async with self.make_client(headers=BROWSER_HEADERS) as client:
            for label, url, param, country, currency, language in SITES:
                terms = sites[label] = {}
                for kw in whole_market_queries(language):
                    entry = terms[kw] = {'state': 'attempted'}
                    self.record_discovery_query(f'{label} {kw!r}')
                    try:
                        resp = await client.get(url, params={param: kw})
                        entry['http'] = resp.status_code
                        if resp.status_code != 200:
                            entry['state'] = 'http_error'
                            log.warning(f"{label} '{kw}' HTTP {resp.status_code}")
                            continue
                        if getattr(resp, 'history', ()) and not self._same_search(str(resp.url), url, param, kw):
                            entry['state'] = 'redirect_mismatch'
                            self.content_failures.append(f'{label}: redirect changed search')
                            continue
                        products = self._extract_products(resp.text)
                    except Exception as e:
                        entry['state'] = type(e).__name__
                        self.content_failures.append(f'{label}: {type(e).__name__}')
                        log.warning(f"{label} '{kw}' error: {type(e).__name__}")
                        continue
                    if not products and not self._recognised(resp.text, kw):
                        entry['state'] = 'invalid_page'
                        self.content_failures.append(f'{label}: result page not recognised')
                        continue
                    self.fetched += len(products)
                    invalid = 0
                    for product in products:
                        try:
                            item = self._card(product, label, country, currency, kw)
                        except (ValueError, TypeError, AttributeError):
                            invalid += 1
                            continue
                        if item is None:
                            continue
                        previous = results.get(item['id'])
                        if previous is None or (previous['_query_identity_unverified']
                                                and not item['_query_identity_unverified']):
                            results[item['id']] = item
                    entry.update(state='partial' if invalid else 'valid', rows=len(products), invalid=invalid)
                    if invalid:
                        self.content_failures.append(f'{label}: malformed listing rows')

        log.info(f"FINN/Tori/DBA/Blocket: {len(results)} listings found")
        return list(results.values())

    @staticmethod
    def _same_search(final: str, url: str, param: str, keyword: str) -> bool:
        asked, got = urlsplit(url), urlsplit(final)
        return ((got.hostname or '').removeprefix('www.') == (asked.hostname or '').removeprefix('www.')
                and got.path.rstrip('/') == asked.path.rstrip('/')
                and parse_qs(got.query).get(param) == [keyword])

    @staticmethod
    def _recognised(html: str, keyword: str) -> bool:
        """The search form repeats the term, also with zero results. A challenge,
        a consent wall or the front page does not."""
        return keyword.casefold() in unescape(html).casefold()

    def _card(self, product: dict, label: str, country: str, currency: str, keyword: str) -> dict | None:
        item_url, title = product.get('url'), product.get('name')
        if not isinstance(item_url, str) or not item_url or not isinstance(title, str) or not title.strip():
            raise ValueError('missing product identity')
        title = title.strip()
        description = product.get('description')
        description = description.strip() if isinstance(description, str) else ''
        hints = card_hints(title, description, keyword)
        if hints is None or self._is_excluded(title) or not self._year_in_range(title + ' ' + description):
            return None
        offers = product.get('offers') or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        amount = offers.get('price')
        price = f"{amount} {offers.get('priceCurrency') or currency}" if amount else 'N/A'
        if price != 'N/A' and not self._price_in_range(price):
            return None
        image = product.get('image') or ''
        if isinstance(image, list):
            image = image[0] if image else ''
        return {
            **hints,
            'id': self._make_id(label.lower(), item_url),
            'platform': label,
            'title': title,
            'price': price,
            'location': country,
            'url': item_url,
            'description': description,
            'image_url': image if isinstance(image, str) else '',
            'relevance_score': self._relevance_score(title, description),
        }

    @staticmethod
    def _extract_products(html: str) -> list:
        """Return schema.org Product dicts from any JSON-LD ItemList on the page."""
        soup = BeautifulSoup(html, "lxml")
        products = []
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
            except (json.JSONDecodeError, TypeError):
                continue
            for block in data if isinstance(data, list) else [data]:
                if not isinstance(block, dict):
                    continue
                entity = block.get("mainEntity") if isinstance(block.get("mainEntity"), dict) else block
                for element in entity.get("itemListElement") or []:
                    item = element.get("item") if isinstance(element, dict) else None
                    if isinstance(item, dict) and item.get("@type") == "Product":
                        products.append(item)
        return products
