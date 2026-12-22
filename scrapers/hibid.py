"""
HiBid.com scraper — the largest US/CA online auction platform for estate,
consignment and business liquidation auctions (thousands of auction houses).

Verified 2026-09-07: hibid.com/graphql answers unauthenticated `lotSearch`
queries from EU IPs (the HTML search page is a JS shell). Lot URL:
https://hibid.com/lot/{id}
"""

from keywords import market_queries

import logging
from scrapers.base import BaseScraper, BROWSER_UA
from native_candidates import card_hints

log = logging.getLogger(__name__)

GRAPHQL_URL = "https://hibid.com/graphql"

# Broad queries; description search + local Zeta-signal filter do the work.
PAGE_LENGTH = 100

QUERY = """
query LotSearch($text: String!, $pageLength: Int!) {
  lotSearch(input: {searchText: $text, status: OPEN}, pageLength: $pageLength) {
    pagedResults {
      results {
        id lead description itemId lotNumber bidAmount pictureCount
        featuredPicture { fullSizeLocation thumbnailLocation }
        auction { id eventName eventDateEnd auctioneer { name state country city } }
        lotState { status bidCount highBid minBid timeLeftSeconds isArchived }
      }
    }
  }
}
"""

HEADERS = {
    "User-Agent": BROWSER_UA,
    "Content-Type": "application/json",
    "Accept": "application/json",
    "Origin": "https://hibid.com",
    "Referer": "https://hibid.com/lots",
}


class HiBidScraper(BaseScraper):
    name = "HiBid"

    async def search(self) -> list:
        if not hasattr(self, "failures"):
            self.reset_health()
        results = []
        seen_ids = set()

        async with self.make_client(headers=HEADERS) as client:
            for q in market_queries("en", broad=True, limit=8, extra=("electric violin",)):
                try:
                    resp = await client.post(GRAPHQL_URL, json={
                        "query": QUERY, "variables": {"text": q, "pageLength": PAGE_LENGTH},
                    })
                    if resp.status_code != 200:
                        log.warning(f"HiBid '{q}' HTTP {resp.status_code}: {resp.text[:150]!r}")
                        continue
                    data = resp.json()
                    if data.get("errors"):
                        self.failures.append("HiBid GraphQL error")
                        log.warning(f"HiBid '{q}' GraphQL errors: {str(data['errors'])[:200]}")
                        continue
                    if not isinstance((((data.get("data") or {}).get("lotSearch") or {}).get("pagedResults") or {}).get("results"), list):
                        self.content_failures.append("HiBid: result list missing")
                        continue
                    lots = (((data.get("data") or {}).get("lotSearch") or {}).get("pagedResults") or {}).get("results") or []
                    self.fetched += len(lots)

                    invalid = 0
                    for lot in lots:
                        try:
                            item = self._card(lot, q)
                        except (ValueError, TypeError, AttributeError):
                            invalid += 1
                            continue
                        if item is not None and item["id"] not in seen_ids:
                            seen_ids.add(item["id"])
                            results.append(item)
                    if invalid:
                        self.content_failures.append(f"HiBid: {invalid} malformed lots")
                except Exception as e:
                    self.content_failures.append(f"HiBid: {type(e).__name__}")
                    log.warning(f"HiBid '{q}' error: {e}")

        log.info(f"HiBid: {len(results)} listings found")
        return results

    def _card(self, lot: dict, q: str) -> dict | None:
        lot_id = str(lot.get("id") or "")
        title = (lot.get("lead") or "").strip()
        description = (lot.get("description") or "").strip()
        if not lot_id or not title:
            raise ValueError('missing lot identity')
        hints = card_hints(title, description, q)
        if hints is None:
            return None
        state = lot.get("lotState") or {}
        if state.get("isArchived") or str(state.get("status", "OPEN")).upper() not in ("OPEN", "BIDDING", ""):
            return None
        unique_id = self._make_id("hibid", lot_id)

        # bidAmount is a placeholder (123.45) on lots without bids — ignore it
        if (state.get("bidCount") or 0) > 0 and state.get("highBid"):
            price = f"{state['highBid']} USD (current bid)"
        elif state.get("minBid"):
            price = f"{state['minBid']} USD (min bid)"
        else:
            price = "N/A"
        auction = lot.get("auction") or {}
        house = auction.get("auctioneer") or {}
        location = ", ".join(p for p in [house.get("city", ""), house.get("state", ""), house.get("country", "")] if p)
        # A Canadian house bids in Canadian dollars.
        if str(house.get("country") or "").strip().upper() in ("CA", "CAN", "CANADA"):
            price = price.replace(" USD ", " CAD ")
        pic = lot.get("featuredPicture") or {}
        image_url = pic.get("fullSizeLocation") or pic.get("thumbnailLocation") or ""

        if self._is_excluded(title):
            return None
        if not self._year_in_range(title + " " + description):
            return None

        return {
            **hints,
            "id": unique_id,
            "auction": True,
            "platform": f"HiBid ({house.get('name', 'auction')})"[:60],
            "title": title,
            "price": price,
            "location": location or "USA",
            "url": f"https://hibid.com/lot/{lot_id}",
            "description": description,
            "auction_name": str(auction.get('eventName') or ''),
            "auction_date": str(auction.get('eventDateEnd') or '')[:10],
            "date_posted": "",
            "image_url": image_url,
            "relevance_score": self._relevance_score(title, description),
        }
