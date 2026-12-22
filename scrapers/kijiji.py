"""
Kijiji.ca scraper — Canada's largest classifieds.

Verified 2026-09-07: the search page is reachable from EU IPs and embeds an
Apollo cache in __NEXT_DATA__ (props.pageProps.__APOLLO_STATE__) with
"StandardListing:<id>" entries: title, description, url, imageUrls, price,
location, activationDate.
"""

from keywords import market_queries

import json
import logging
import re
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
from scrapers.base import BaseScraper, BROWSER_HEADERS
from native_candidates import card_hints

log = logging.getLogger(__name__)

SEARCH_URL = "https://www.kijiji.ca/b-canada/{slug}/k0l0"
# Musical Instruments category (c17): bare brand query with less noise
CATEGORY_URL = "https://www.kijiji.ca/b-musical-instruments/canada/{slug}/k0c17l0"

# (keyword, category-scoped)


class KijijiScraper(BaseScraper):
    name = "Kijiji"

    async def search(self) -> list:
        results = []
        seen_ids = set()
        if not hasattr(self, 'failures'):
            self.reset_health()
        reports = []
        self.coverage_stats = {'queries': reports}

        async with self.make_client(headers=BROWSER_HEADERS) as client:
            # Preserve every French slot; add English wording used outside Quebec.
            queries = list(dict.fromkeys(market_queries('fr', broad=True) + market_queries('en', broad=True)))
            for kw, in_category in [(q, q.lower() in ("zeta", "strados")) for q in queries]:
                slug = re.sub(r"[^a-z0-9]+", "-", kw.lower()).strip("-")
                url = (CATEGORY_URL if in_category else SEARCH_URL).format(slug=slug)
                report = {'keyword': kw, 'scope': 'instruments' if in_category else 'all', 'verified': False}
                reports.append(report)
                try:
                    self.record_discovery_query(kw + ' country=Canada scope=' + ('instruments' if in_category else 'all'))
                    resp = await client.get(url)
                    report['http'] = resp.status_code
                    if resp.status_code != 200:
                        log.warning(f"Kijiji '{kw}' HTTP {resp.status_code}")
                        continue
                    listings = self._extract(resp.text, url, report)
                    if not report['verified']:
                        self.content_failures.append('Kijiji: pagina de rezultate nu confirmă căutarea cerută')
                    self.fetched += len(listings)

                    invalid = 0
                    for ad in listings:
                        try:
                            item = self._card(ad, kw)
                        except (ValueError, TypeError, AttributeError, KeyError):
                            invalid += 1
                            continue
                        if item is not None and item["id"] not in seen_ids:
                            seen_ids.add(item["id"])
                            results.append(item)
                    if invalid:
                        report['invalid_rows'] = invalid
                        self.content_failures.append('Kijiji: malformed listing rows')
                except Exception as e:
                    report['error'] = type(e).__name__
                    self.content_failures.append('Kijiji: '+type(e).__name__)
                    log.warning(f"Kijiji '{kw}' error: {e}")

        log.info(f"Kijiji: {len(results)} listings found")
        return results

    def _card(self, ad: dict, kw: str) -> dict | None:
        item_id = str(ad.get("id") or "")
        title = (ad.get("title") or "").strip()
        description = (ad.get("description") or "").strip()
        url = ad.get("url") or ""
        if not item_id or not title or not url:
            return None
        hints = card_hints(title,description,kw)
        if hints is None:
            return None
        unique_id = self._make_id("kijiji", item_id)

        price = self._price(ad.get("price") or {})
        location = ((ad.get("location") or {}).get("name") or "").strip()
        location = ", ".join(p for p in [location, "Canada"] if p)
        images = ad.get("imageUrls") or []
        image_url = images[0] if images else ""

        if self._is_excluded(title):
            return None
        if price != "N/A" and not self._price_in_range(price):
            return None
        if not self._year_in_range(title + " " + description):
            return None

        return {
            "id": unique_id,
            "platform": "Kijiji",
            "title": title,
            "price": price,
            "location": location,
            "url": url if url.startswith("http") else f"https://www.kijiji.ca{url}",
            "description": description,
            "date_posted": str(ad.get("activationDate") or "")[:10],
            "image_url": image_url, "_native_photos": [x for x in images if isinstance(x,str)][:36],
            "relevance_score": self._relevance_score(title, description),
            **hints,
        }

    @staticmethod
    def _extract(html: str, requested='', report=None) -> list:
        soup = BeautifulSoup(html, "lxml")
        el = soup.find("script", id="__NEXT_DATA__")
        if not el or not el.string:
            log.warning("Kijiji: __NEXT_DATA__ not found (blocked or layout change)")
            return []
        try:
            data = json.loads(el.string)
        except json.JSONDecodeError as e:
            log.warning(f"Kijiji: __NEXT_DATA__ JSON error: {e}")
            return []
        state = data.get("props", {}).get("pageProps", {}).get("__APOLLO_STATE__", {}) or {}
        cards = [v for k, v in state.items() if "Listing:" in k and isinstance(v, dict) and v.get("title")]
        if report is not None:
            # Preserve every embedded card as a candidate. Only named result lists
            # attributed to the exact search count as evidence of fresh coverage.
            root = state.get('ROOT_QUERY', {})
            page = root.get('searchResultsPageByUrl:'+urlsplit(requested).path, {}) if isinstance(root, dict) else {}
            if not isinstance(page, dict):
                page = {}
            results = page.get('results')
            query = page.get('searchQuery')
            main = [v for k, v in results.items() if k.startswith('mainListings(')] if isinstance(results, dict) else []
            report['apollo_card_rows'] = len(cards)
            term = query.get('keywords') if isinstance(query, dict) else None
            if (data.get('page') == '/srp/[...categoryOrLocation]' and len(main) == 1
                    and isinstance(main[0], list) and isinstance(term, str) and query.get('seoUrl') == requested
                    and re.sub(r"[^a-z0-9]+", "-", term.lower()).strip("-") == urlsplit(requested).path.split('/')[-2]):
                report.update(verified=True, result_rows=len(main[0]), returned_keyword=term)
        return cards

    @staticmethod
    def _price(price: dict) -> str:
        amount = price.get("amount")
        if isinstance(amount, (int, float)) and amount > 0:
            return f"{amount / 100:.2f} CAD"  # Kijiji stores cents
        ptype = str(price.get("type") or "")
        return ptype.replace("_", " ").title() if ptype else "N/A"
