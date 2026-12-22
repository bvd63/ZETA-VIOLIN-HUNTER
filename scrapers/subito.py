"""
Subito.it scraper — Italian classifieds, nationwide search.

Verified 2026-09-07: the ads live in
  __NEXT_DATA__ → props.pageProps.initialState.items.originalList (+ galleryList)
NOT in ".items.list" (always empty). Appending a city name to the query text
("Zeta violino Milan") kills results, so we search nationwide once per keyword.
"""

from keywords import whole_market_queries

import httpx
import json
import logging
from bs4 import BeautifulSoup
from scrapers.base import BaseScraper, BROWSER_UA
from native_candidates import card_hints

log = logging.getLogger(__name__)

SEARCH_URL = "https://www.subito.it/annunci-italia/vendita/usato/"


HEADERS = {
    "User-Agent": BROWSER_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7",
}


class SubitoScraper(BaseScraper):
    name = "Subito"

    async def search(self) -> list:
        if not hasattr(self, 'failures'):
            self.reset_health()
        results = {}
        terms = {}
        self.coverage_stats = {'queries': terms}

        async with self.make_client(timeout=15, follow_redirects=True, headers=HEADERS) as client:
            for kw in whole_market_queries("it", limit=8):
                entry = terms[kw] = {'state': 'attempted'}
                self.record_discovery_query(f'{kw!r} country=IT')
                try:
                    resp = await client.get(SEARCH_URL, params={"q": kw})
                    entry['http'] = resp.status_code
                    if resp.status_code != 200:
                        entry['state'] = 'http_error'
                        log.warning(f"Subito '{kw}' HTTP {resp.status_code}")
                        continue
                    ads = self._extract_ads(resp.text)
                except Exception as e:
                    entry['state'] = type(e).__name__
                    self.content_failures.append(f'Subito: {type(e).__name__}')
                    log.warning(f"Subito '{kw}' error: {type(e).__name__}")
                    continue
                if ads is None:
                    entry['state'] = 'invalid_page'
                    self.content_failures.append('Subito: result list missing')
                    continue
                self.fetched += len(ads)
                invalid = 0
                for ad in ads:
                    try:
                        item = self._card(ad, kw)
                    except (ValueError, TypeError, AttributeError):
                        invalid += 1
                        continue
                    if item is None:
                        continue
                    previous = results.get(item['id'])
                    if previous is None or (previous['_query_identity_unverified']
                                            and not item['_query_identity_unverified']):
                        results[item['id']] = item
                entry.update(state='partial' if invalid else 'valid', rows=len(ads), invalid=invalid)
                if invalid:
                    self.content_failures.append('Subito: malformed listing rows')

        log.info(f"Subito: {len(results)} listings found")
        return list(results.values())

    def _card(self, ad: dict, keyword: str) -> dict | None:
        item_url = (ad.get("urls") or {}).get("default") or ""
        title = (ad.get("subject") or "").strip()
        body = (ad.get("body") or "").strip()
        if not item_url or not title:
            raise ValueError('missing ad identity')
        hints = card_hints(title, body, keyword)
        if hints is None or self._is_excluded(title) or not self._year_in_range(title + " " + body):
            return None
        price = self._extract_price_from_features(ad) or "N/A"
        if price != "N/A" and not self._price_in_range(price):
            return None
        geo = ad.get("geo") or {}
        location = ", ".join(p for p in [((geo.get("town") or {}).get("value") or ""),
                                         ((geo.get("region") or {}).get("value") or ""), "Italy"] if p)
        return {
            **hints,
            "id": self._make_id("subito", item_url),
            "platform": "Subito",
            "title": title,
            "price": price,
            "location": location,
            "url": item_url,
            "description": body,
            "date_posted": str(ad.get("date") or "")[:10],
            "image_url": self._extract_image(ad),
            "relevance_score": self._relevance_score(title, body),
        }

    def _extract_ads(self, html: str) -> list | None:
        """Embedded ads, [] for a confirmed empty search, None when the page has no result list."""
        soup = BeautifulSoup(html, "lxml")
        el = soup.find("script", id="__NEXT_DATA__")
        if not el or not el.string:
            log.warning("Subito: __NEXT_DATA__ not found (blocked or layout change)")
            return None
        try:
            data = json.loads(el.string)
        except json.JSONDecodeError as e:
            log.warning(f"Subito: __NEXT_DATA__ JSON error: {e}")
            return None
        items = (
            data.get("props", {}).get("pageProps", {}).get("initialState", {}).get("items", {})
        )
        if not isinstance(items, dict) or not any(isinstance(items.get(key), list)
                                                  for key in ("originalList", "galleryList")):
            return None
        ads = []
        for key in ("originalList", "galleryList"):
            for entry in items.get(key) or []:
                # entries are either the ad itself or {"item": ad}
                ad = entry.get("item") if isinstance(entry, dict) and isinstance(entry.get("item"), dict) else entry
                if isinstance(ad, dict) and ad.get("subject"):
                    ads.append(ad)
        return ads

    def _extract_price_from_features(self, ad: dict) -> str:
        try:
            values = ((ad.get("features") or {}).get("/price") or {}).get("values") or []
            if values and isinstance(values[0], dict):
                return str(values[0].get("value", "")).strip()
        except Exception as e:
            log.debug(f"Subito price parse error: {e}")
        return ""

    def _extract_image(self, ad: dict) -> str:
        try:
            images = ad.get("images") or []
            if images and isinstance(images[0], dict):
                scale = images[0].get("scale") or []
                if scale and isinstance(scale[-1], dict):
                    return scale[-1].get("secureuri") or scale[-1].get("uri") or ""
                return images[0].get("cdn_base_url") or ""
        except Exception as e:
            log.debug(f"Subito image parse error: {e}")
        return ""
