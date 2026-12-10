"""Mercari Japan first-page discovery through the existing mercapi wrapper."""

import asyncio
import logging
import time
from urllib.parse import quote

from keywords import market_queries
from mercari_availability import item_key, record, RANK
from native_candidates import card_hints
from scrapers.base import BaseScraper

log = logging.getLogger(__name__)


def item_url(item_id):
    section = "item" if item_id.startswith("m") and item_id[1:].isdigit() else "shops/product"
    return f"https://jp.mercari.com/{section}/{quote(item_id, safe='')}"


class MercariJPScraper(BaseScraper):
    name = "Mercari JP"

    def _candidate(self, item, item_id: str, keyword: str) -> dict | None:
        name = getattr(item, "name", None)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("missing item name")
        hints = card_hints(name, "", keyword)
        if hints is None or self._is_excluded(name):
            return None

        # Mercari uses 9999999 for listings inviting offers. Old wrappers
        # may omit the flag, so the ambiguous sentinel stays unpriced.
        no_price = getattr(item, "is_no_price", None)
        amount = getattr(item, "real_price", getattr(item, "price", None))
        yen = str(amount or "").strip()
        if no_price is True or (yen == "9999999" and no_price is not False):
            yen = ""
        price = f"{yen} JPY" if yen.isdecimal() and yen != "0" else "See listing"
        if not self._price_in_range(price) or not self._year_in_range(name):
            return None

        # Mercari's condition IDs are seller-declared. Grade 2 ("like new")
        # explicitly permits use. Missing/other grades carry no condition.
        grade = str(getattr(item, "item_condition_id", "") or "")
        condition = ""
        if grade == "1":
            condition = "New"
        elif grade in {"2", "3", "4", "5", "6"}:
            condition = "Used"

        # C2C items have numeric m-prefixed IDs. Shops products use opaque IDs.
        thumbnails = getattr(item, "thumbnails", None) or []
        created = getattr(item, "created", None)
        return {
            "id": self._make_id("mercari_jp", item_id),
            "platform": self.name,
            "title": name,
            "price": price,
            "condition": condition,
            "location": "Japan",
            "url": item_url(item_id),
            "description": "",
            "date_posted": created.strftime("%Y-%m-%d") if hasattr(created, "strftime") else "",
            "image_url": str(thumbnails[0]) if thumbnails else "", "_native_photos": list(thumbnails or [])[:36],
            "relevance_score": self._relevance_score(name),
            **hints,
        }

    async def search(self) -> list:
        self.reset_health()
        self.fetched = 0
        queries = market_queries("ja", broad=True, limit=8)
        coverage = self.coverage_stats = {
            "region": "JP", "scope": "first_page_per_query", "planned": len(queries),
            "queries": [], "valid": 0, "empty": 0, "further_pages_reported": 0,
            "failed": 0, "partial": 0, "invalid_cards": 0, "plan_status": "unavailable",
            "pages_below_returned_row_count": 0, "keyword_match_unverified_rows": 0,
        }
        try:
            from mercapi import Mercapi
            client = Mercapi()
        except Exception as exc:
            reason = f"Mercari JP initialization: {type(exc).__name__}"
            self.content_failures.append(reason)
            log.warning(reason)
            return []

        results, closed_ids = {}, {}
        for keyword in queries:
            self.record_discovery_query(f"{keyword!r} country=JP page=1")
            self.requests_attempted += 1
            observation = {"keyword": keyword, "status": "attempted"}
            coverage["queries"].append(observation)
            try:
                observed = time.time()
                page = await client.search(keyword)
                items = getattr(page, "items", None)
                if not isinstance(items, list):
                    raise ValueError("invalid result list")
                meta = getattr(page, "meta", None)
                total = getattr(meta, "num_found", None)
                if type(total) is int:
                    observation["reported_total"] = total
                    if total > 0 and not items:
                        raise ValueError("missing first page")
                    if total < len(items):
                        observation["total_below_returned_rows"] = True
                        observation["keyword_attribution"] = "unverified"
                        coverage["pages_below_returned_row_count"] += 1
                        coverage["keyword_match_unverified_rows"] += len(items)
                if getattr(meta, "next_page_token", None):
                    coverage["further_pages_reported"] += 1
                    observation["has_next_page"] = True
            except asyncio.CancelledError:
                observation["status"] = "cancelled"
                # The orchestrator owns cancellation. Keep earlier candidates
                # available to the existing primary-page verification worker.
                if results:
                    from discovery_queue import DiscoveryQueue
                    with DiscoveryQueue("search:" + self.name) as queue:
                        queue.put([{**item, "source": "search", "_direct_item_candidate": True}
                                   for item in results.values()])
                log.warning("Mercari JP cancelled at %r; retained %d candidates", keyword, len(results))
                raise
            except Exception as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                reason = f"HTTP {status}" if isinstance(status, int) else type(exc).__name__
                coverage["failed"] += 1
                observation.update(status="failed", error=reason)
                self.failures.append(f"Mercari JP query: {reason}")
                log.warning("Mercari JP %r failed: %s", keyword, reason)
                continue

            self.requests_ok += 1
            self.fetched += len(items)
            invalid = 0
            primary_states = {}
            for item in items:
                try:
                    item_id = getattr(item, "id_", None) or getattr(item, "id", None) or getattr(item, "item_id", None)
                    if type(item_id) is int:
                        item_id = str(item_id)
                    if not isinstance(item_id, str) or not item_id.strip() or item_id in (".", ".."):
                        raise ValueError("missing or invalid item ID")
                    status = str(getattr(item, "status", "") or "").lower().removeprefix("item_status_")
                    key = item_key(item_url(item_id))
                    state = {"sold": "sold", "soldout": "sold", "sold_out": "sold",
                             "trading": "trading", "on_sale": "live"}.get(status)
                    if state in ('sold', 'trading'):
                        if RANK[state] >= RANK.get(closed_ids.get(item_id), -1):
                            closed_ids[item_id] = state
                            if key:
                                primary_states[key] = state
                        results.pop(item_id, None)
                        continue
                    if item_id in closed_ids:
                        continue
                    if key and state == 'live' and isinstance(getattr(item, 'name', None), str) and item.name.strip():
                        primary_states[key] = state
                    candidate = self._candidate(item, item_id, keyword)
                except (AttributeError, IndexError, KeyError, TypeError, ValueError, OverflowError):
                    invalid += 1
                    continue
                if candidate:
                    results.setdefault(item_id, candidate)

            record(primary_states, observed)
            observation["rows"] = len(items)
            if invalid:
                coverage["invalid_cards"] += invalid
                outcome = "failed" if invalid == len(items) else "partial"
                coverage[outcome] += 1
                observation.update(status=outcome, invalid_cards=invalid)
                self.content_failures.append("Mercari JP invalid card schema")
            else:
                coverage["valid"] += 1
                coverage["empty"] += int(not items)
                observation["status"] = "rows" if items else "empty"
            log.info("Mercari JP %r: %s, raw=%d, invalid=%d", keyword, observation["status"], len(items), invalid)

        coverage["distinct_closed_ids"] = len(closed_ids)
        if coverage["valid"] == len(queries) and queries:
            coverage["plan_status"] = "complete"
        elif coverage["valid"] or coverage["partial"]:
            coverage["plan_status"] = "partial"
        log.info("Mercari JP %s: %d/%d valid queries, %d empty, %d raw, %d candidates",
                 coverage["plan_status"], coverage["valid"], len(queries), coverage["empty"],
                 self.fetched, len(results))
        return list(results.values())
