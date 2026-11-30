"""
OLX scraper — Poland, Portugal, Bulgaria, Ukraine (olx.ro deliberately
excluded: owner does not buy in Romania).

The four sites use the same offers endpoint. Access from Railway varies:
  GET https://www.olx.pl/api/v1/offers/?offset=0&limit=40&query=...
"""

import logging
import re

import httpx

from keywords import market_queries
from scrapers.base import BaseScraper, BROWSER_UA
from native_candidates import card_hints

log = logging.getLogger(__name__)

# (platform label, host, country, keywords)
SITES = [
    ('OLX PL', 'www.olx.pl', 'Poland', 'pl'),
    ('OLX PT', 'www.olx.pt', 'Portugal', 'pt'),
    ('OLX BG', 'www.olx.bg', 'Bulgaria', 'bg'),
    ('OLX UA', 'www.olx.ua', 'Ukraine', 'uk'),
]

HEADERS = {
    "User-Agent": BROWSER_UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}


class OlxScraper(BaseScraper):
    name = "OLX"

    async def search(self) -> list:
        if not hasattr(self, 'failures'):
            self.reset_health()
        results = {}
        countries = {}
        self.coverage_stats = {'countries': countries}

        async with self.make_client(headers=HEADERS) as client:
            for label, host, country, language in SITES:
                terms = {}
                countries[label] = terms
                for keyword in market_queries(language, broad=True):
                    self.record_discovery_query(f'{label} {keyword!r}')
                    entry = terms[keyword] = {'state': 'attempted'}
                    try:
                        response = await client.get(
                            f"https://{host}/api/v1/offers/",
                            params={"offset": 0, "limit": 40, "query": keyword},
                        )
                        entry['http'] = response.status_code
                        if response.status_code != 200:
                            entry['state'] = 'http_error'
                            log.warning("%s %r HTTP %s", label, keyword, response.status_code)
                            continue
                        page = response.json()
                    except (httpx.HTTPError, ValueError) as exc:
                        entry['state'] = type(exc).__name__
                        self.content_failures.append(f'{label} search: {type(exc).__name__}')
                        continue
                    if getattr(response, 'history', ()):
                        final = response.url
                        if (final.host.removeprefix('www.') != host.removeprefix('www.')
                                or final.path.rstrip('/') != '/api/v1/offers'
                                or final.params.get('query') != keyword):
                            entry['state'] = 'redirect_mismatch'
                            self.content_failures.append(f'{label}: redirect did not preserve search')
                            continue
                    offers = page.get('data') if isinstance(page, dict) else None
                    if not isinstance(offers, list):
                        entry['state'] = 'invalid_page'
                        self.content_failures.append(f'{label}: missing offers array')
                        continue

                    self.fetched += len(offers)
                    invalid = 0
                    for offer in offers:
                        try:
                            item = self._card(offer, label, host, country, keyword)
                        except ValueError:
                            invalid += 1
                            continue
                        if item is None:
                            continue
                        previous = results.get(item['id'])
                        # A later term can return a fuller card for the same offer.
                        if previous is None or (previous['_query_identity_unverified']
                                                and not item['_query_identity_unverified']):
                            results[item['id']] = item
                    entry.update(state='partial' if invalid else 'valid', rows=len(offers), invalid=invalid)
                    if invalid:
                        self.content_failures.append(f'{label}: malformed offer rows')

        log.info("OLX: %s distinct candidates", len(results))
        return list(results.values())

    def _card(self, offer, label, host, country, keyword):
        if not isinstance(offer, dict):
            raise ValueError('invalid offer')
        item_id = offer.get('id')
        url = offer.get('url')
        if type(item_id) not in (str, int) or not item_id or not isinstance(url, str) or not url.strip():
            raise ValueError('missing offer identity')
        title = offer.get('title')
        title = title.strip() if isinstance(title, str) else ''
        description = offer.get('description')
        description = self._clean(description) if isinstance(description, str) else ''
        if not (title or description):
            raise ValueError('missing offer text')
        hints = card_hints(title, description, keyword)
        if hints is None or self._is_excluded(title) or not self._year_in_range(title + ' ' + description):
            return None
        if not title:
            hints['_query_identity_unverified'] = True
        price = self._price(offer.get('params'))
        if price != 'N/A' and not self._price_in_range(price):
            return None
        location = offer.get('location')
        city = location.get('city') if isinstance(location, dict) else None
        city_name = city.get('name') if isinstance(city, dict) else None
        return {
            'id': self._make_id('olx', f'{host}:{item_id}'),
            'platform': label, 'title': title, 'price': price,
            'location': f'{city_name}, {country}' if isinstance(city_name, str) and city_name else country,
            'url': url.strip(), 'description': description,
            'date_posted': str(offer.get('created_time') or '')[:10],
            'image_url': self._image(offer.get('photos')),
            'relevance_score': self._relevance_score(title, description),
            **hints,
        }

    @staticmethod
    def _clean(text: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()

    @staticmethod
    def _price(params: list) -> str:
        if not isinstance(params, list):
            return 'N/A'
        for p in params:
            if isinstance(p, dict) and p.get("key") == "price" and isinstance(p.get("value"), dict):
                v = p["value"]
                if v.get("label"):
                    return str(v["label"])
                if v.get("value"):
                    return f"{v['value']} {v.get('currency', '')}".strip()
        return "N/A"

    @staticmethod
    def _image(photos: list) -> str:
        if isinstance(photos, list):
            for photo in photos:
                link = photo.get('link') if isinstance(photo, dict) else None
                if isinstance(link, str) and link:
                    return link.replace("{width}", "800").replace("{height}", "600")
        return ""
