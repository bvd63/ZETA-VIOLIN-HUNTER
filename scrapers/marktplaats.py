"""
Marktplaats (NL) + 2dehands / 2ememain (BE) scraper — Adevinta's classifieds.

Verified 2026-09-07: both sites expose the same open JSON search API used by
their own frontend, reachable from EU datacenter IPs without auth:
  GET https://www.marktplaats.nl/lrp/api/search?query=...&limit=30
  GET https://www.2dehands.be/lrp/api/search?query=...&limit=30
"""

import logging
from urllib.parse import urljoin, urlsplit

import httpx

from filters import is_valid_listing_url
from keywords import market_queries
from scrapers.base import BaseScraper, BROWSER_UA
from native_candidates import card_hints

log = logging.getLogger(__name__)

SITES = [
    ("Marktplaats", "https://www.marktplaats.nl", "Netherlands"),
    ("2dehands", "https://www.2dehands.be", "Belgium"),
]

# (keyword, l1CategoryId or None). 728 = Muziek en Instrumenten — lets the bare
# brand query skip the "Linea Zeta" shoes.

DUTCH_MONTHS = {"jan": 1, "feb": 2, "mrt": 3, "maa": 3, "apr": 4, "mei": 5, "jun": 6, "jul": 7,
                "aug": 8, "sep": 9, "okt": 10, "nov": 11, "dec": 12,
                "fév": 2, "mar": 3, "avr": 4, "mai": 5, "juin": 6, "juil": 7, "aoû": 8, "oct": 10, "déc": 12}

HEADERS = {
    "User-Agent": BROWSER_UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "nl-NL,nl;q=0.9,en;q=0.8",
}


class MarktplaatsScraper(BaseScraper):
    name = "Marktplaats/2dehands"

    async def search(self) -> list:
        if not hasattr(self, 'failures'):
            self.reset_health()
        results = {}
        sites = {}
        self.coverage_stats = {'sites': sites}

        async with self.make_client(headers=HEADERS) as client:
            for site_name, base, country in SITES:
                terms = sites[site_name] = {}
                for keyword in market_queries("nl", broad=True):
                    params = {"query": keyword, "limit": 30, "offset": 0}
                    if keyword.lower() in ("zeta", "strados"):
                        params["l1CategoryId"] = 728
                    self.record_discovery_query(f'{site_name} {keyword!r}')
                    entry = terms[keyword] = {'state': 'attempted'}
                    try:
                        resp = await client.get(f"{base}/lrp/api/search", params=params)
                        entry['http'] = resp.status_code
                        if resp.status_code != 200:
                            entry['state'] = 'http_error'
                            if resp.status_code < 400:
                                self.content_failures.append(f'{site_name}: search HTTP {resp.status_code}')
                            continue
                        if getattr(resp, 'history', ()):
                            final = resp.url
                            host = urlsplit(base).hostname
                            if (final.host.removeprefix('www.') != host.removeprefix('www.')
                                    or final.path.rstrip('/') != '/lrp/api/search'
                                    or final.params.get('query') != keyword
                                    or any(k in final.params and final.params[k] != str(v)
                                           for k, v in params.items())):
                                entry['state'] = 'redirect_mismatch'
                                self.content_failures.append(f'{site_name}: redirect changed search')
                                continue
                        page = resp.json()
                    except (httpx.HTTPError, ValueError) as exc:
                        entry['state'] = type(exc).__name__
                        self.content_failures.append(f'{site_name}: {type(exc).__name__}')
                        continue

                    rows = page.get('listings') if isinstance(page, dict) else None
                    if not isinstance(rows, list):
                        entry['state'] = 'invalid_page'
                        self.content_failures.append(f'{site_name}: missing listings array')
                        continue

                    self.fetched += len(rows)
                    echoed = page.get('originalQuery')
                    mismatch = isinstance(echoed, str) and echoed.strip().casefold() != keyword.strip().casefold()
                    if mismatch:
                        self.content_failures.append(f'{site_name}: query echo mismatch')
                    invalid = 0
                    for ad in rows:
                        try:
                            item = self._card(ad, site_name, base, country, '' if mismatch else keyword)
                        except ValueError:
                            invalid += 1
                            continue
                        if item is None:
                            continue
                        previous = results.get(item['id'])
                        if previous is None or (previous['_query_identity_unverified']
                                                and not item['_query_identity_unverified']):
                            results[item['id']] = item
                    if invalid:
                        self.content_failures.append(f'{site_name}: malformed listing rows')
                    if page.get('hasErrors') is True:
                        self.content_failures.append(f'{site_name}: search returned hasErrors')
                    partial = bool(invalid or mismatch or page.get('hasErrors') is True)
                    entry.update(state='partial' if partial else 'valid', rows=len(rows), invalid=invalid)

        log.info("Marktplaats/2dehands: %s distinct candidates", len(results))
        return list(results.values())

    def _card(self, ad, site_name, base, country, keyword):
        if not isinstance(ad, dict):
            raise ValueError('invalid listing row')
        item_id = ad.get('itemId')
        if type(item_id) not in (str, int) or not item_id or not str(item_id).strip():
            raise ValueError('missing item ID')
        title = ad.get('title')
        title = title.strip() if isinstance(title, str) else ''
        description = ad.get('description')
        description = description.strip() if isinstance(description, str) else ''
        if not (title or description):
            raise ValueError('missing listing text')
        hints = card_hints(title, description, keyword)
        if hints is None or self._is_excluded(title) or not self._year_in_range(title + ' ' + description):
            return None
        vip = ad.get('vipUrl')
        url = urljoin(base, vip.strip()) if isinstance(vip, str) else ''
        if not is_valid_listing_url(url):
            raise ValueError('missing item link')
        if not title:
            hints['_query_identity_unverified'] = True
        price_info = ad.get('priceInfo')
        price = self._price(price_info) if isinstance(price_info, dict) else 'N/A'
        if price != 'N/A' and not self._price_in_range(price):
            return None
        location = ad.get('location')
        city = location.get('cityName') if isinstance(location, dict) else None
        return {
            'id': self._make_id(site_name.lower(), str(item_id)),
            'platform': site_name, 'title': title, 'price': price,
            'location': f'{city}, {country}' if isinstance(city, str) and city else country,
            'url': url, 'description': description,
            'date_posted': self._date(str(ad.get('date') or '')),
            'image_url': self._image(ad),
            'relevance_score': self._relevance_score(title, description),
            **hints,
        }

    @staticmethod
    def _date(raw: str) -> str:
        """'26 aug 26' / '26 aug. 2026' → '2026-08-26'; 'Vandaag'/'Gisteren'/'Eergisteren' → ISO."""
        from datetime import date, timedelta
        import re
        low = raw.strip().lower()
        if not low:
            return ""
        today = date.today()
        if low.startswith(("vandaag", "aujourd", "today")):
            return today.isoformat()
        if low.startswith(("gisteren", "hier", "yesterday")):
            return (today - timedelta(days=1)).isoformat()
        if low.startswith(("eergisteren", "avant-hier")):
            return (today - timedelta(days=2)).isoformat()
        m = re.match(r"(\d{1,2})\s+([a-zéû]+)\.?\s+(\d{2,4})", low)
        if m:
            month = DUTCH_MONTHS.get(m.group(2)[:3]) or DUTCH_MONTHS.get(m.group(2)[:4])
            year = int(m.group(3))
            year = year + 2000 if year < 100 else year
            if month:
                try:
                    return date(year, month, int(m.group(1))).isoformat()
                except ValueError:
                    return ""
        return raw[:10]

    @staticmethod
    def _price(price_info: dict) -> str:
        cents = price_info.get("priceCents")
        if isinstance(cents, (int, float)) and cents > 0:
            return f"{cents / 100:.2f} EUR"
        ptype = str(price_info.get("priceType") or "")
        return ptype.replace("_", " ").title() if ptype and ptype not in ("FIXED", "MIN_BID") else "N/A"

    @staticmethod
    def _image(ad: dict) -> str:
        for key in ("imageUrls", "pictures"):
            imgs = ad.get(key) or []
            if isinstance(imgs, list) and imgs:
                first = imgs[0]
                if isinstance(first, str):
                    return ("https:" + first) if first.startswith("//") else first
                if isinstance(first, dict):
                    for k in ("extraExtraLargeUrl", "extraLargeUrl", "largeUrl", "mediumUrl", "url"):
                        if isinstance(first.get(k), str) and first[k]:
                            v = first[k]
                            return ("https:" + v) if v.startswith("//") else v
        return ""
