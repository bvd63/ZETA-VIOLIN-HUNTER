"""
Zeta Violin Hunter Agent
Searches globally for Zeta electric violin listings and sends Telegram alerts.
"""

import asyncio
import logging
import warnings
import time
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import httpx
from aiohttp import web
from apscheduler.schedulers.asyncio import AsyncIOScheduler

# Python 3.12 (Railway image) warns on datetime.utcnow(); keep the logs readable.
warnings.filterwarnings("ignore", message=".*utcnow.*", category=DeprecationWarning)

from database import Database, connect  # noqa: E402
from notifier import TelegramNotifier  # noqa: E402
from filters import classify, has_primary_identity, has_zeta_signal  # noqa: E402
from native_candidates import incomplete_pickup_card, detail_priority  # noqa: E402
from liveness import is_live  # noqa: E402
from offer_verifier import verify_offer, is_item_url, GOVDEALS_RX, availability_conflict, remember_indexed_closed  # noqa: E402
from source_review import hold_reason as source_review_hold  # noqa: E402
from discovery_queue import stage, complete  # noqa: E402
from work_context import spending_scope  # noqa: E402
from candidate_audit import record_candidate  # noqa: E402
from dedup import is_duplicate  # noqa: E402
from fx import refresh_rates  # noqa: E402
from diagnostics import run_reachability  # noqa: E402
from telegram_commands import TelegramCommands  # noqa: E402

from scrapers.reverb import ReverbScraper  # noqa: E402
from scrapers.base import BaseScraper  # noqa: E402
from scrapers.gardiner import GardinerHoulgateScraper  # noqa: E402
from scrapers.ebay import EbayScraper  # noqa: E402
from scrapers.google import GoogleScraper  # noqa: E402
from scrapers.brave import BraveScraper  # noqa: E402
from scrapers.search_reserves import TavilyScraper, ExaScraper  # noqa: E402
from scrapers.duckduckgo import DuckDuckGoScraper  # noqa: E402
from scrapers.craigslist import CraigslistScraper  # noqa: E402
from scrapers.shopgoodwill import ShopGoodwillScraper  # noqa: E402
from scrapers.hibid import HiBidScraper  # noqa: E402
from scrapers.govdeals import GovDealsScraper, AllSurplusScraper  # noqa: E402
from scrapers.kijiji import KijijiScraper  # noqa: E402
from scrapers.serper import SerperScraper  # noqa: E402
from scrapers.apify_leboncoin import ApifyLeboncoinScraper  # noqa: E402
from scrapers.leboncoin_native import LeboncoinNativeScraper  # noqa: E402
from scrapers.marktplaats import MarktplaatsScraper  # noqa: E402
from scrapers.willhaben import WillhabenScraper  # noqa: E402
from scrapers.schibsted import SchibstedScraper  # noqa: E402
from scrapers.gumtree import GumtreeScraper  # noqa: E402
from scrapers.olx import OlxScraper  # noqa: E402
from scrapers.subito import SubitoScraper  # noqa: E402
from scrapers.shopify_dealers import ShopifyDealersScraper  # noqa: E402
from scrapers.mercari_jp import MercariJPScraper  # noqa: E402
from scrapers.mercatino import MercatinoScraper  # noqa: E402
from scrapers.guitar_center import GuitarCenterScraper  # noqa: E402
from scrapers.reddit_scraper import RedditScraper  # noqa: E402
from scrapers.facebook_marketplace import FacebookMarketplaceScraper  # noqa: E402
from scrapers.apify_facebook import ApifyFacebookScraper  # noqa: E402
from scrapers.facebook_international import FacebookInternationalScraper  # noqa: E402

from price_tracker import PriceTracker, parse_price_usd  # noqa: E402
from status_tracker import StatusTracker  # noqa: E402
from config import Config  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler()]
)
log = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
search_cycle_lock = asyncio.Lock()
status_tracker = StatusTracker()

DROP_REASON_LABELS = {
    "other_brand": "other-brand",
    "new_stock": "new-stock/dealer",
    "noise": "noise",
    "intent": "non-sale intent",
    "sold": "sold/ended",
    "non_zeta": "non-Zeta-violin",
    "availability_hold": "reserved/hidden/temporarily unavailable",
    "url": "invalid-url",
    "non_sale": "article/review without an instrument for sale",
    "unverified": "availability unknown (eligible route retained; delivery dedup applies)",
    "already_alerted": "same URL already delivered",
    "dead_link": "ended/expired page",
    "dead_cached": "known dead page (re-check after 7 days)",
    "liveness_deferred": "search-hit deferred to next cycle (liveness budget)",
    "availability_conflict": "indexed sold status; retained for primary availability recheck",
    "source_review": "source quarantined by owner; candidate retained without notifications",
    "malformed": "unreadable (kept out of the batch, other results continue)",
    "duplicate_flagged": "flagged as possible duplicate (still sent)",
}
MAX_LIVENESS_CHECKS = 60      # per scraper per cycle
LIVENESS_CONCURRENCY = 6
LIVENESS_TIMEOUT_SEC = 180
OUTBOX_OFFER_TIMEOUT_SEC = 90  # one hanging marketplace page cannot hold every saved alert
DEAD_CACHE_DAYS = 7


def verification_counts(counts: dict) -> dict:
    """Report retained work separately from actual rejection decisions."""
    deferred = {'liveness_deferred', 'identity_unverified', 'availability_conflict', 'source_review'}
    observed = {'unverified', 'duplicate_flagged'}
    return {
        'rejected': {k:v for k,v in counts.items() if k not in deferred | observed | {'collection_expanded'}},
        'deferred': {k:v for k,v in counts.items() if k in deferred},
        'observations': {k:v for k,v in counts.items() if k in observed},
        'collection_expanded': counts.get('collection_expanded', 0),
    }


def build_scrapers() -> list:
    return [
        ReverbScraper(),
        EbayScraper(Config.EBAY_CLIENT_ID, Config.EBAY_CLIENT_SECRET),
        GoogleScraper(Config.GOOGLE_API_KEY, Config.GOOGLE_CSE_ID),
        SerperScraper(),
        BraveScraper(),
        TavilyScraper(),
        ExaScraper(),
        DuckDuckGoScraper(),
        CraigslistScraper(),
        ShopGoodwillScraper(),
        HiBidScraper(),
        GovDealsScraper(),
        AllSurplusScraper(),
        GardinerHoulgateScraper(),
        KijijiScraper(),
        LeboncoinNativeScraper(),
        ApifyLeboncoinScraper(),
        MarktplaatsScraper(),
        WillhabenScraper(),
        SchibstedScraper(),
        GumtreeScraper(),
        OlxScraper(),
        SubitoScraper(),
        MercatinoScraper(),
        ShopifyDealersScraper(),
        MercariJPScraper(),
        GuitarCenterScraper(),          # runs only with US egress
        ApifyFacebookScraper() if Config.APIFY_TOKEN else FacebookMarketplaceScraper(),
        FacebookInternationalScraper(),
        RedditScraper(),
        # Disabled legacy adapters (see CLAUDE.md §2): Kleinanzeigen, Wallapop,
        # Maestronet, Violinist.com, Audiofanzine — covered by Google/Brave.
    ]


def _needs_primary_identity(listing: dict, state: str) -> bool:
    if listing.get("_visual_match") and state != "live":
        return True
    return (state == "unknown" and listing.get("source") == "search"
            and not listing.get("_primary_content_checked")
            and (listing.get('_query_identity_unverified') is True or not has_primary_identity(listing)))


async def _verify_search_hits(candidates: list, db: Database, http: httpx.AsyncClient, dropped: dict,
                              queue_namespace: str = None, *, deadline: float = None,
                              concurrency: int = None) -> list:
    """Liveness-check search-engine hits concurrently. Returns the live ones.
    Dead pages go to liveness_cache (re-checked after DEAD_CACHE_DAYS); hard
    404/410 and Reverb 'not live' are permanent (seen)."""
    sem = asyncio.Semaphore(concurrency or LIVENESS_CONCURRENCY)
    alive_listings = []
    if not candidates:
        return []

    async def check(listing: dict):
        if queue_namespace == 'search:Facebook North America':
            from facebook_sweep import refresh_card_for_verification
            refresh_card_for_verification(listing, db.conn)
        review = source_review_hold(listing.get('url',''))
        if review:
            return listing, ('review_hold', review)
        async with sem:
            return listing, await verify_offer(listing, http)

    tasks = [asyncio.create_task(check(c)) for c in candidates]
    try:
        done, pending = await asyncio.wait(tasks, timeout=deadline if deadline is not None else LIVENESS_TIMEOUT_SEC)
        if pending:
            log.warning("Liveness deadline: preserving completed checks; %s deferred", len(pending))
            dropped["liveness_deferred"] = dropped.get("liveness_deferred", 0) + len(pending)
        outcomes = [task.exception() or task.result() for task in tasks if task in done and not task.cancelled()]
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            dropped["liveness_deferred"] = dropped.get("liveness_deferred", 0) + 1
            continue
        listing, (state, why) = outcome
        record_candidate(listing, state, why)
        if state == 'review_hold':
            if queue_namespace:
                complete(queue_namespace, listing, 3600)
            dropped['source_review'] = dropped.get('source_review',0)+1
            continue
        if state == 'collection':
            children = listing.pop('_collection_leads', [])
            pages = listing.pop('_collection_pages', [])
            from discovery_queue import DiscoveryQueue
            with DiscoveryQueue(queue_namespace or 'search:Collections') as queue:
                queue.put(children + pages)
            if queue_namespace:
                complete(queue_namespace, listing, 3600)
            dropped['collection_expanded'] = dropped.get('collection_expanded', 0) + len(children)
            continue
        if availability_conflict(listing, state):
            if queue_namespace:
                complete(queue_namespace, listing, 3600)
            dropped['availability_conflict'] = dropped.get('availability_conflict', 0) + 1
            continue
        if _needs_primary_identity(listing, state):
            # Index text may describe a recommendation for a different lot.
            # Retain the candidate, but do not call that primary-item proof.
            if queue_namespace:
                complete(queue_namespace, listing, 3600)
            dropped["identity_unverified"] = dropped.get("identity_unverified", 0) + 1
            dropped["liveness_deferred"] = dropped.get("liveness_deferred", 0) + 1
            continue
        if state == "live" or (state == "unknown" and (is_item_url(listing.get("url", ""))
                or listing.get('_direct_item_candidate') or GOVDEALS_RX.search(listing.get("url", "")))):
            reason = classify(listing)
            if reason:
                if queue_namespace:
                    complete(queue_namespace, listing, 10 * 3600)
                dropped[reason] = dropped.get(reason, 0) + 1
                continue
            listing["liveness"] = why
            listing["verification"] = state
            if state == "live":
                db.touch_active(listing)
            else:
                dropped["unverified"] = dropped.get("unverified", 0) + 1
            if not db.was_url_alerted(listing.get("url", ""), listing.get("auction_end", "")):
                # Persist before returning to the cycle's sender. A process exit
                # between verification and delivery cannot lose this candidate.
                db.enqueue(listing)
                alive_listings.append(listing)
            if queue_namespace:
                complete(queue_namespace, listing, 3600 if state == "unknown" else 10 * 3600)
            continue
        if state == "unknown":
            if queue_namespace:
                complete(queue_namespace, listing, 3600)
            dropped["liveness_deferred"] = dropped.get("liveness_deferred", 0) + 1
            continue
        if queue_namespace:
            complete(queue_namespace, listing, 7 * 86400)
        if state == "non_sale":
            dropped["non_sale"] = dropped.get("non_sale", 0) + 1
            db.mark_dead(listing["id"], why)
            continue
        dropped["dead_link"] = dropped.get("dead_link", 0) + 1
        log.info(f"   dead link ({why}): {listing.get('title', '')[:60]} {listing.get('url', '')[:80]}")
        db.mark_dead(listing["id"], why)
        permanent = why.startswith("http 4") or why.startswith("reverb")
        if permanent:
            db.mark_seen(listing["id"], listing)
        else:
            db.mark_dead(listing["id"], why)
    return alive_listings


async def _run_scraper_with_resilience(scraper, db: Database, price_tracker: PriceTracker,
                                       semaphore: asyncio.Semaphore) -> dict:
    """Run one scraper with timeout + retry, filter, verify, detect price drops.
    Returns {name, new, drops, status, raw, duration}. NOTE: new listings are
    NOT marked seen here — run_search_cycle does that after Telegram delivery."""
    async with semaphore:
        retries = 0 if getattr(scraper,'incremental',False) else max(0, Config.SCRAPER_RETRIES)
        for attempt in range(1, retries + 2):
            started = datetime.utcnow()
            scraper.fetched = 0
            scraper.skipped = False
            scraper.reset_health()
            try:
                log.info(f"🔍 Searching: {scraper.name} (attempt {attempt}/{retries + 1})")
                listings = await asyncio.wait_for(
                    scraper.search(), timeout=max(1, Config.SCRAPER_TIMEOUT_SEC)
                )
                fetched = max(int(getattr(scraper, "fetched", 0) or 0), len(listings))
                if getattr(scraper, "skipped", False) and not listings:
                    fetched = -1  # skipped (guard/unconfigured): ignored by the watchdog
                    log.info(f"   {scraper.name}: skipped this cycle")
                else:
                    log.info(f"   Found {len(listings)} candidate listings from {scraper.name} ({fetched} items fetched)")

                new_listings, drops, dropped = [], [], {}
                to_verify = []
                seen_in_run = set()
                recent_alerts = db.recent_alerts(days=60)

                # Side queues for photos and Facebook details never block the text route.
                try:
                    if getattr(scraper, 'search_engine', False):
                        from facebook_discovery import seed_detail_candidates
                        seeded = seed_detail_candidates(listings)
                        if seeded:
                            log.info('   %s public Facebook leads queued for existing detail budget', seeded)
                    from visual_search import stage_cards
                    stage_cards(listings)
                except Exception as exc:
                    log.error("Side queue for %s unavailable (%s); search continues", scraper.name, type(exc).__name__)
                for listing in listings:
                    # One malformed card must not discard the source's other results.
                    try:
                        for field in ("title", "description", "price", "location", "url", "condition"):
                            value = listing.get(field)
                            if isinstance(value, (int, float)):
                                listing[field] = str(value)
                            elif value is not None and not isinstance(value, str):
                                raise TypeError(f"{field} is {type(value).__name__}")
                        remember_indexed_closed(listing)
                        record_candidate(listing, 'discovered', discovery_source=scraper.name)
                        reason = classify(listing)
                        native_clue = has_zeta_signal(str(listing.get('title') or '') + ' ' +
                                                      str(listing.get('description') or '')) or listing.get('_query_identity_unverified') is True
                        if ((reason == "non_zeta" and (listing.get("source") == "search" or native_clue))
                                or (not reason and listing.get('_query_identity_unverified') is True)
                                or incomplete_pickup_card(listing, reason)):
                            # Native cards can be as incomplete as index snippets.
                            # Preserve provenance and require primary-page identity;
                            # a blocked bare brand/model card must never alert alone.
                            if listing.get('source') != 'search':
                                listing['_native_card_source'] = listing.get('source') or scraper.name
                                listing['_direct_item_candidate'] = True
                                listing['source'] = 'search'
                            listing["_discovery_priority"] = detail_priority(listing)
                            reason = None
                        if reason:
                            record_candidate(listing, 'rejected', reason)
                            dropped[reason] = dropped.get(reason, 0) + 1
                            log.debug(f"   drop[{reason}] {listing.get('title', '')[:70]}")
                            continue
                        if listing.get("source") == "search" and db.dead_recently(listing["id"], DEAD_CACHE_DAYS, url=listing.get("url", "")):
                            dropped["dead_cached"] = dropped.get("dead_cached", 0) + 1
                            continue
                        if listing["id"] in seen_in_run:
                            continue
                        seen_in_run.add(listing["id"])
                        if listing.get("source") != "search":
                            db.touch_active(listing)  # still live on its platform this cycle
                        url_delivered = db.was_url_alerted(listing.get("url", ""), listing.get("auction_end", ""))
                        new_auction = bool(listing.get("auction_end")) and not url_delivered
                        # A primary Reverb LIVE response can reopen an item whose
                        # old terminal check marked it seen without ever delivering.
                        # Keep all history and the stronger URL-delivery dedup.
                        reopened_reverb = (scraper.name == 'Reverb' and listing.get('_reverb_api_live') is True
                                           and listing.get('source') != 'search' and not url_delivered)
                        if (db.is_seen(listing["id"]) and not new_auction and not reopened_reverb
                                and not db.awaiting_photo_identity(listing.get('url',''))) or url_delivered:
                            if listing.get("source") == "search":
                                to_verify.append(listing)
                                continue
                            # Price-drop re-alerts only for instruments the owner actually received
                            if db.was_alerted(listing["id"]):
                                info = price_tracker.update_price(listing)
                                if info:
                                    db.enqueue_price_drop(listing, info)
                                    drops.append((listing, info))
                            continue
                        if listing.get("source") == "search":
                            if db.dead_recently(listing["id"], DEAD_CACHE_DAYS, url=listing.get("url", "")):
                                dropped["dead_cached"] = dropped.get("dead_cached", 0) + 1
                                continue
                            to_verify.append(listing)
                            continue
                        new_listings.append(listing)
                    except Exception as exc:
                        dropped["malformed"] = dropped.get("malformed", 0) + 1
                        log.error("Listing from %s could not be processed (%s): %.120s", scraper.name,
                                  type(exc).__name__, listing.get("url", "") if isinstance(listing, dict) else "")

                if to_verify or getattr(scraper, "search_engine", False):
                    namespace = "search:" + scraper.name
                    for item in to_verify:
                        if db.was_url_alerted(item.get("url", ""), item.get("auction_end", "")):
                            item["_discovery_priority"] = 3
                        else:
                            item['_discovery_priority'] = min(item.get('_discovery_priority',2), detail_priority(item))
                    to_verify, deferred = stage(namespace, to_verify, MAX_LIVENESS_CHECKS)
                    dropped["liveness_deferred"] = dropped.get("liveness_deferred", 0) + deferred
                    if to_verify and fetched < 0:
                        fetched = 0  # index skipped, but saved detail work resumed
                    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as http:
                        new_listings.extend(await _verify_search_hits(to_verify, db, http, dropped, namespace))

                # Same instrument already alerted from another platform / relisted?
                # Two sellers can list the same model at similar prices, so NEVER
                # suppress — annotate the alert instead.
                for listing in new_listings:
                    price_usd, _ = parse_price_usd(listing.get("price", ""))
                    listing["price_usd"] = price_usd
                    dup = is_duplicate(listing.get("title", ""), price_usd, recent_alerts)
                    if dup:
                        dropped["duplicate_flagged"] = dropped.get("duplicate_flagged", 0) + 1
                        listing["duplicate_of"] = dup
                        log.info(f"   possible duplicate of [{dup.get('platform')}] {dup.get('title', '')[:50]}: "
                                 f"{listing.get('title', '')[:50]}")
                    recent_alerts.append({"title": listing.get("title", ""), "price_usd": price_usd,
                                          "platform": listing.get("platform", ""), "url": listing.get("url", "")})

                counts = verification_counts(dropped)
                for group, action in (('rejected','Filtered out'), ('deferred','Deferred'),
                                      ('observations','Observed')):
                    for reason, count in counts[group].items():
                        if count:
                            log.info(f"   {action} {count} {DROP_REASON_LABELS.get(reason, reason)} listing(s) from {scraper.name}")
                if counts['collection_expanded']:
                    log.info('   Expanded %s individual collection leads from %s',
                             counts['collection_expanded'], scraper.name)
                log.info(f"   ✅ {len(new_listings)} NEW listings from {scraper.name}"
                         + (f", {len(drops)} price drop(s)" if drops else ""))
                return {
                    "name": scraper.name, "new": new_listings, "drops": drops,
                    "status": len(new_listings), "raw": fetched,
                    "duration": (datetime.utcnow() - started).total_seconds(),
                    "error": scraper.health_error(),
                    "details": {"requests_ok": scraper.requests_ok, "requests_attempted": scraper.requests_attempted,
                                "requests_recovered": getattr(scraper, "requests_recovered", 0),
                                **counts, "coverage": getattr(scraper, "coverage_stats", {}),
                                "discovery_queries_attempted": getattr(scraper, "discovery_queries_attempted", 0),
                                "auxiliary_work": getattr(scraper, "auxiliary_work", False),
                                "manual_fresh": getattr(scraper, "manual_fresh", False)},
                }

            except asyncio.TimeoutError:
                log.warning(
                    f"   ⏱️ Timeout in {scraper.name} after {Config.SCRAPER_TIMEOUT_SEC}s "
                    f"(attempt {attempt}/{retries + 1})"
                )
            except Exception as e:
                log.error(f"   ❌ Error in {scraper.name} (attempt {attempt}/{retries + 1}): {e}", exc_info=True)

            if attempt <= retries:
                await asyncio.sleep(min(2 * attempt, 5))

        return {"name": scraper.name, "new": [], "drops": [], "status": "ERROR", "raw": 0, "duration": 0}


async def _watchdog(scrapers: list, notifier: TelegramNotifier) -> None:
    """Warn on Telegram when a configured scraper keeps fetching nothing or
    keeps erroring — this is exactly how Reverb/Craigslist/Subito silently
    died for months before Prompt 13."""
    streaks = status_tracker.get_streaks()
    threshold = max(2, Config.WATCHDOG_ZERO_STREAK)
    alerts = []
    for scraper in scrapers:
        if not scraper.is_configured() or scraper.skipped:
            continue
        st = streaks.get(scraper.name)
        if not st:
            continue
        err, zero = st["error"], st["zero"]
        if err >= 2:
            if err == 2 or err % 10 == 0:
                alerts.append(f"{scraper.name}: erori sau acoperire parțială în {err} cicluri consecutive")
            continue  # an access failure must not become a 'zero results' warning
        if zero >= threshold and (zero == threshold or zero % 10 == 0):
            alerts.append(f"{scraper.name}: 0 rezultate brute în {zero} cicluri consecutive")
    if alerts:
        log.warning("WATCHDOG: " + "; ".join(alerts))
        try:
            await notifier.send_watchdog(alerts)
        except Exception as e:
            log.error(f"Watchdog Telegram error: {e}")


async def _verify_delivery_offer(listing: dict, http) -> tuple:
    # Queued direct collector offers remain item candidates after a restart,
    # even when the marketplace uses an unfamiliar item URL structure.
    if listing.get('source') != 'search':
        listing['_direct_item_candidate'] = True
    state, reason = await verify_offer(listing, http)
    if state == 'collection':
        from discovery_queue import DiscoveryQueue
        with DiscoveryQueue('search:Collections') as queue:
            queue.put(listing.pop('_collection_leads', []) + listing.pop('_collection_pages', []))
        state = 'non_sale'  # children are retained; the list itself is not a product
    record_candidate(listing, state, reason)
    return state, reason


async def _deliver(notifier: TelegramNotifier, db: Database, price_tracker: PriceTracker, listings: list) -> int:
    """Send listings; mark as seen/alerted ONLY the delivered ones."""
    unique, urls = [], set()
    from database import canonical_url, delivery_url
    from native_mail import item_key
    for listing in listings:
        url = canonical_url(listing.get("url", ""))
        identity = item_key(url) or delivery_url(listing.get('url', ''))
        review = source_review_hold(listing.get('url',''))
        if review:
            if not db.was_url_alerted(listing.get('url',''),listing.get('auction_end','')):
                retained = dict(listing)
                retained.pop('verification', None)
                retained.pop('liveness', None)
                db.enqueue(retained)
            record_candidate(listing,'review_hold',review)
            continue
        if identity in urls or db.was_url_alerted(listing.get("url", ""), listing.get("auction_end", "")):
            if db.was_url_alerted(listing.get("url", ""), listing.get("auction_end", "")):
                db.discard_pending(listing.get("url", ""))
            continue
        urls.add(identity)
        if listing.get('source') != 'search':
            listing['_direct_item_candidate'] = True
        db.enqueue(listing)
        unique.append(listing)
    if not unique:
        return 0
    # Every new direct offer now gets a primary-page/API availability check.
    # Persist first: interrupted checks are recovered by the minute delivery job.
    ready = []
    semaphore = asyncio.Semaphore(LIVENESS_CONCURRENCY)
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as http:
        async def check(item):
            from collection_pages import known_collection_url
            if known_collection_url(item.get('url', '')):
                item.pop('verification', None)  # an old queued list may have been labelled live
            if not item.get('_visual_match') and item.get('verification') in ('live','unknown'):
                return None if availability_conflict(item, item['verification']) else item
            async with semaphore:
                if item.get('source') != 'search':
                    item['_direct_item_candidate'] = True
                state, why = await _verify_delivery_offer(item, http)
                if state in ('dead','non_sale') or classify(item):
                    db.discard_pending(item.get('url',''))
                    if state == 'dead':
                        db.mark_dead(item['id'],why)
                    return None
                if _needs_primary_identity(item,state) or availability_conflict(item,state):
                    return None  # keep the delivery pending, never mark it seen
                item['verification'],item['liveness'] = state,why
                if state == 'live':
                    db.touch_active(item)
                return item
        tasks = [asyncio.create_task(check(item)) for item in unique]
        try:
            done, _ = await asyncio.wait(tasks,timeout=LIVENESS_TIMEOUT_SEC)
            for task in tasks:
                if task in done and not task.cancelled():
                    if task.exception():
                        log.warning('Offer check deferred (%s)',type(task.exception()).__name__)
                    elif task.result():
                        ready.append(task.result())
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
    for item in ready:
        item['price_context'] = price_tracker.record_listing(item)
        item['price_usd'] = item['price_context'].get('price_usd')
    delivered = await notifier.send_listings(ready) if ready else []
    for listing in delivered:
        db.mark_seen(listing["id"], listing)
        db.record_alert(listing, listing.get("price_usd"))
        record_candidate(listing, 'delivered', 'Telegram accepted; acknowledgement tracked separately')
    if len(delivered) < len(unique):
        log.warning(f"   {len(unique) - len(delivered)} listing(s) not delivered; unresolved eligible offers remain queued")
    return len(delivered)


async def notification_tick() -> None:
    with spending_scope('queue'):
        await _notification_tick()


async def _notification_tick() -> None:
    """Retry delivery and remind until acknowledged; never runs paid searches."""
    notifier = TelegramNotifier(Config.TELEGRAM_BOT_TOKEN, Config.TELEGRAM_CHAT_ID)
    try:
        await notifier.send_reminders()
    except Exception:
        log.exception("Telegram reminder tick failed")
    if search_cycle_lock.locked():
        return
    async with search_cycle_lock:
        db, prices = Database(), PriceTracker()
        try:
            # Recovery should not depend on finding the same instrument again.
            await _retry_outbox(notifier, db, prices, due=True)
        except Exception:
            log.exception("Telegram queued delivery retry failed")
        finally:
            prices.close()
            db.close()


async def _retry_outbox(notifier, db: Database, prices: PriceTracker, *, due: bool) -> int:
    """Verify and send saved offers, then saved price drops.

    Each row stands alone: an unreadable offer or a page that crashes its parser
    is deferred, and neither the remaining offers nor the search cycle stop.
    """
    sent, started = 0, time.monotonic()
    work = [(listing, None) for listing in db.pending(due=due)]
    work += db.pending_price_drops(due=due)
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as http:
        for position, (listing, info) in enumerate(work):
            if time.monotonic() - started > LIVENESS_TIMEOUT_SEC:
                log.warning("Outbox deadline: %s saved offer(s) wait for the next pass", len(work) - position)
                break
            url = listing.get("url", "") if isinstance(listing, dict) else ""
            try:
                outcome = await _retry_saved_offer(notifier, db, prices, http, listing, info)
            except Exception as exc:
                log.error("Saved offer deferred after %s: %s", type(exc).__name__, url[:120], exc_info=True)
                outcome = None
            if outcome is None:
                db.defer_pending(url, drop=info is not None)
            sent += outcome or 0
    return sent


async def _retry_saved_offer(notifier, db: Database, prices: PriceTracker, http, listing: dict, info: dict):
    """Messages sent, or None while the offer needs a later primary check."""
    url = listing.get("url", "")
    remove = db.discard_pending if info is None else db.finish_price_drop
    if source_review_hold(url):
        return 0
    reason = classify(listing)
    if reason:
        if info is None and listing.get('_visual_match') and reason == 'non_zeta':
            from visual_search import retain_photo_review
            retain_photo_review(listing)
        remove(url)
        return 0
    try:
        state, why = await asyncio.wait_for(_verify_delivery_offer(listing, http), OUTBOX_OFFER_TIMEOUT_SEC)
    except asyncio.TimeoutError:
        # Same meaning as any unreadable page: an identified violin still alerts,
        # labelled with unconfirmed availability.
        state, why = 'unknown', 'verificarea paginii a depășit timpul permis'
    if state in ("dead", "non_sale") or classify(listing):
        remove(url)
        return 0
    if _needs_primary_identity(listing, state) or availability_conflict(listing, state):
        return None  # keep pending; a search snippet is not item proof
    listing["verification"], listing["liveness"] = state, why
    if info is None:
        return await _deliver(notifier, db, prices, [listing])
    if not await notifier.send_price_drops([(listing, info)]):
        return 0  # Telegram outage: the next minute retries
    db.finish_price_drop(url)
    return 1


async def pushover_tick() -> None:
    # Separate scheduler job: a slow/unreachable backup provider cannot delay
    # Telegram retries/reminders, and search never holds this job's lock.
    try:
        from pushover_notifier import PushoverNotifier
        await PushoverNotifier().tick(Config.TELEGRAM_CHAT_ID)
    except Exception as exc:
        log.warning("Pushover notification tick failed (%s)", type(exc).__name__)


async def resource_tick() -> None:
    try:
        from resource_monitor import tick
        await tick(TelegramNotifier(Config.TELEGRAM_BOT_TOKEN, Config.TELEGRAM_CHAT_ID))
    except Exception as exc:
        log.warning("Resource monitor failed (%s); search remains active", type(exc).__name__)


async def reverb_incremental_tick() -> None:
    """Extra brand-only discovery, using the SAME validation/delivery pipeline.

    No paid index or Actor is run. Separate status cannot conceal a missed core
    cycle. Failed sends remain in the usual outbox and use minute retries.
    """
    if not Config.REVERB_INCREMENTAL_ENABLED or search_cycle_lock.locked():
        return
    from provider_state import claim_window, reserve, write
    local = _local_now()
    hours = {int(h) for h in Config.SEARCH_HOURS.split(',') if h.strip().isdigit()}
    if (local.hour in hours and local.minute < 10) or ((local.hour+1)%24 in hours and local.minute >= 50):
        return
    if not claim_window('reverb:incremental:last_attempt', 14*60):
        return
    # Two pages, at most one transport/5xx retry each; reserve the upper bound.
    if not reserve('reverb_incremental', 4, 384*31, 384):
        write('reverb:incremental:health', {'checked':time.time(), 'error':'separate native-request allowance protected'})
        return
    async with search_cycle_lock:
        with spending_scope('queue'):
            db, prices = Database(), PriceTracker()
            started = time.time()
            try:
                scraper = ReverbScraper()
                scraper.incremental = True
                scraper.auxiliary_work = True
                # Per-call retry remains in Reverb; no whole-source retry of
                # this extra job (the untouched full cycle keeps its policy).
                result = await _run_scraper_with_resilience(scraper, db, prices, asyncio.Semaphore(1))
                notifier = TelegramNotifier(Config.TELEGRAM_BOT_TOKEN, Config.TELEGRAM_CHAT_ID)
                sent = await _deliver(notifier, db, prices, result['new'])
                for listing, info in result['drops']:
                    db.enqueue_price_drop(listing, info)
                health = {'checked':time.time(), 'started':started, 'duration_seconds':time.time()-started,
                          'raw':result['raw'], 'candidates':len(result['new']), 'sent':sent,
                          'error':result.get('error') or ('source failed' if result['status']=='ERROR' else ''),
                          'details':result.get('details',{}), 'paid_searches':0, 'actors':0}
                write('reverb:incremental:health', health)
                log.info('Reverb incremental: raw=%s candidates=%s sent=%s error=%s; no paid discovery',
                         health['raw'],health['candidates'],sent,health['error'])
            except Exception as exc:
                write('reverb:incremental:health', {'checked':time.time(),'started':started,'error':type(exc).__name__})
                log.warning('Reverb incremental deferred (%s); ordinary schedule/outbox preserved',type(exc).__name__)
            finally:
                prices.close()
                db.close()


async def native_mail_tick() -> None:
    """Poll the dedicated inbox independently. Keep discovery durable if the core is busy."""
    from native_mail import poll_native_mail
    health = await poll_native_mail()
    if health.get('state') not in ('disabled', 'incomplete'):
        await verify_background_candidates('search:Native mail', 'native_mail:verification')


async def facebook_verification_tick() -> None:
    from facebook_sweep import NS, recover_previously_unverified_cards
    if Config.FACEBOOK_NORTH_AMERICA_ENABLED:
        recover_previously_unverified_cards()
        await verify_background_candidates(NS, 'fb:sweep:verification')


async def verify_background_candidates(namespace, health_key) -> None:
    from discovery_queue import DiscoveryQueue
    from provider_state import write
    if search_cycle_lock.locked():
        return
    local = _local_now()
    hours = {int(h) for h in Config.SEARCH_HOURS.split(',') if h.strip().isdigit()}
    if (local.hour in hours and local.minute < 10) or ((local.hour + 1) % 24 in hours and local.minute >= 55):
        return
    async with search_cycle_lock:
        with spending_scope('queue'):
            with DiscoveryQueue(namespace) as queue:
                if not queue.due_count():
                    return
                selected = queue.claim(4)
            db = Database()
            try:
                dropped = {}
                async with httpx.AsyncClient(timeout=10, follow_redirects=False) as http:
                    ready = await _verify_search_hits(selected, db, http, dropped, namespace,
                                                      deadline=25, concurrency=2)
                write(health_key, {'checked': time.time(), 'claimed': len(selected),
                      'queued_for_delivery': len(ready), **verification_counts(dropped)})
                log.info('%s: %d details claimed, %d eligible queued for delivery', namespace, len(selected), len(ready))
            finally:
                db.close()


async def detail_queue_tick() -> None:
    """Bounded extra primary-page work; no search or paid recovery calls."""
    if not Config.DETAIL_WORKER_ENABLED or search_cycle_lock.locked():
        return
    from zoneinfo import ZoneInfo
    local = datetime.now(ZoneInfo(Config.SEARCH_TIMEZONE))
    hours = {int(h) for h in Config.SEARCH_HOURS.split(',') if h.strip().isdigit()}
    if (local.hour in hours and local.minute < 10) or ((local.hour + 1) % 24 in hours and local.minute >= 55):
        return
    from discovery_queue import DiscoveryQueue
    from provider_state import read, write
    async with search_cycle_lock:
        with spending_scope('queue'):
            db, prices = Database(), PriceTracker()
            try:
                names = [row[0] for row in db.conn.execute('''SELECT DISTINCT namespace FROM discovery_queue
                    WHERE next_attempt<=? ORDER BY namespace''', (time.time(),))
                    if row[0].startswith('search:') or row[0] in ('GovDeals', 'AllSurplus', 'Craigslist')]
                if not names:
                    return
                cursor = int(read('detail_worker:cursor', 0))
                namespace = names[cursor % len(names)]
                write('detail_worker:cursor', cursor + 1)
                with DiscoveryQueue(namespace) as queue:
                    candidates = queue.claim(Config.DETAIL_WORKER_BATCH)
                for item in candidates:
                    item.setdefault('id', BaseScraper()._make_id('queue', item['url']))
                    item.setdefault('platform', namespace.removeprefix('search:'))
                    item.setdefault('description', '')
                    item.setdefault('price', 'See listing')
                    item.setdefault('location', 'Unknown')
                    item['source'] = 'search'
                    if namespace in ('GovDeals', 'AllSurplus', 'Craigslist'):
                        item['_direct_item_candidate'] = True
                async with httpx.AsyncClient(timeout=15, follow_redirects=True) as http:
                    ready = await _verify_search_hits(candidates, db, http, {}, namespace, deadline=45, concurrency=3)
                write('detail_worker:health', {'checked': time.time(), 'namespace': namespace,
                                              'claimed': len(candidates), 'eligible': len(ready), 'queued': len(ready), 'error': ''})
                # Verification already persisted ready offers in the outbox.
                # The minute delivery job sends them; network/Telegram backoff
                # must not extend this worker's lock or delay a scheduled search.
                log.info('Detail worker %s: %s claimed, %s eligible queued for minute delivery; no paid discovery',
                         namespace, len(candidates), len(ready))
            except Exception as exc:
                write('detail_worker:health', {'checked': time.time(), 'error': type(exc).__name__})
                log.warning('Detail worker deferred (%s); claims remain recoverable', type(exc).__name__)
            finally:
                prices.close()
                db.close()


def source_problem(name: str, error: str) -> str:
    if name == "Google Search" and "API_PROJECT_NOT_ELIGIBLE" in error:
        return "Google: proiectul nu are acces la Custom Search API; nu este epuizare de credite."
    if name == "Google Search" and "403" in error:
        return "Google: API refuză accesul proiectului (403)."
    if name == "Willhaben" and "403" in error:
        return "Willhaben: site-ul blochează accesul serverului (403)."
    return f"{name}: {error[:160]}"


async def run_search_cycle(*, force_discovery: bool = False, scheduled: bool = False):
    with spending_scope('core' if scheduled else 'auxiliary'):
        return await _run_search_cycle(force_discovery=force_discovery, scheduled=scheduled)


async def _run_search_cycle(*, force_discovery: bool = False, scheduled: bool = False):
    """Run one full search cycle across ALL platforms. Concurrent triggers
    queue behind the lock (a scheduled run is never lost)."""
    if search_cycle_lock.locked():
        log.info("Search cycle already running — this trigger will wait for it to finish.")

    async with search_cycle_lock:
        log.info("=" * 80)
        log.info(f"🎻 STARTING ZETA VIOLIN HUNT at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        status_tracker.start_cycle('core' if scheduled else 'auxiliary')
        log.info("=" * 80)

        if not Config.EGRESS_COUNTRY:
            await detect_egress()  # retry — remaining regional collectors use it
        await refresh_rates()
        db = Database()
        notifier = TelegramNotifier(Config.TELEGRAM_BOT_TOKEN, Config.TELEGRAM_CHAT_ID)
        price_tracker = PriceTracker()
        scrapers = build_scrapers()
        for scraper in scrapers:
            scraper.manual_fresh = force_discovery
            scraper.auxiliary_work = not scheduled
        mode = 'scheduled/core' if scheduled else 'manual fresh/auxiliary' if force_discovery else 'guarded/auxiliary'
        log.info("Discovery mode: %s; spending limits remain active", mode)

        total_sent = 0
        all_drops = []
        platform_stats = {}
        sources_ok = sources_error = sources_zero = 0
        source_issues = []

        try:
            # Retry durable messages even if their source disappears this cycle.
            try:
                total_sent += await _retry_outbox(notifier, db, price_tracker, due=False)
            except Exception:
                log.exception("Saved deliveries deferred; the search itself continues")
            semaphore = asyncio.Semaphore(max(1, Config.SCRAPER_CONCURRENCY))
            tasks = [
                asyncio.create_task(_run_scraper_with_resilience(scraper, db, price_tracker, semaphore))
                for scraper in scrapers
            ]

            for task in asyncio.as_completed(tasks):
                result = await task
                name, new_listings, drops, status = result["name"], result["new"], result["drops"], result["status"]
                all_drops.extend(drops)
                platform_stats[name] = status
                if status == "ERROR" or result.get("error"):
                    sources_error += 1
                    source_issues.append(source_problem(name, result.get("error") or "eroare / timeout"))
                elif result["raw"] == 0:
                    sources_zero += 1
                elif result["raw"] > 0:
                    sources_ok += 1

                status_tracker.record_scraper(
                    name,
                    raw=result["raw"],
                    new=len(new_listings),
                    error="ERROR" if status == "ERROR" else result.get("error", ""),
                    duration=result["duration"],
                    details=result.get("details", {}),
                )

                # Send immediately per-platform so results are not lost on container restarts.
                if new_listings:
                    try:
                        log.info(f"📬 Sending {len(new_listings)} listing(s) from {name} to Telegram...")
                        total_sent += await _deliver(notifier, db, price_tracker, new_listings)
                    except Exception as e:
                        log.error(f"Telegram send error for {name}: {e}", exc_info=True)

            if all_drops:
                try:
                    unique_drops = {item[0].get("url", ""): item for item in all_drops}
                    all_drops = list(unique_drops.values())
                    for listing, info in all_drops:
                        db.enqueue_price_drop(listing, info)
                    checked_drops = []
                    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as http:
                        for listing, info in all_drops:
                            if source_review_hold(listing.get('url','')):
                                continue
                            if listing.get('source') != 'search':
                                listing['_direct_item_candidate'] = True
                            state, why = await _verify_delivery_offer(listing, http)
                            if state in ('dead', 'non_sale') or classify(listing):
                                db.finish_price_drop(listing.get('url', ''))
                                continue
                            if _needs_primary_identity(listing, state) or availability_conflict(listing,state):
                                continue
                            listing['verification'], listing['liveness'] = state, why
                            checked_drops.append((listing, info))
                    delivered_drops = await notifier.send_price_drops(checked_drops) if checked_drops else []
                    total_sent += len(delivered_drops)
                    for listing, info in delivered_drops:
                        db.finish_price_drop(listing.get("url", ""))
                except Exception as e:
                    log.error(f"Telegram price-drop send error: {e}")

            if not total_sent and not all_drops:
                log.info("\n✅ No new listings found this cycle.")
                try:
                    pending_count = db.conn.execute("SELECT count(*) FROM pending_alerts").fetchone()[0]
                    await notifier.send_no_changes(sources_ok, sources_error, sources_zero,
                                                   error_details=source_issues, pending=pending_count)
                except Exception as e:
                    log.error(f"Telegram no-changes send error: {e}")
        finally:
            price_tracker.close()
            db.close()
            log.info("=" * 80)
            log.info("SEARCH CYCLE COMPLETE")
            log.info("=" * 80)
            for platform, count in platform_stats.items():
                log.info(f"  {platform}: {count}")
            log.info("=" * 80)
            status_tracker.end_cycle(total_sent=total_sent, total_ai_rejected=sources_error)
            try:
                await _watchdog(scrapers, notifier)
            except Exception as e:
                log.error(f"Watchdog error: {e}")
            await resource_tick()
            try:
                await _maybe_weekly_digest(notifier)
            except Exception as e:
                log.error(f"Weekly digest error: {e}")
        return total_sent


def _local_now() -> datetime:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(Config.SEARCH_TIMEZONE))
    except Exception:
        return datetime.utcnow()


async def _maybe_weekly_digest(notifier: TelegramNotifier) -> None:
    """Send the weekly overview once, right after the search of the digest day
    (so listing_activity is fully updated)."""
    if not Config.WEEKLY_DIGEST_DAY:
        return
    now = _local_now()
    if now.strftime("%a").lower()[:3] != Config.WEEKLY_DIGEST_DAY[:3]:
        return
    today = now.strftime("%Y-%m-%d")
    conn = connect()
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)")
        row = conn.execute("SELECT value FROM kv WHERE key = 'digest_sent'").fetchone()
        if row and row[0] == today:
            return
    finally:
        conn.close()
    if await send_weekly_digest(notifier):
        conn = connect()
        try:
            conn.execute("INSERT OR REPLACE INTO kv VALUES ('digest_sent', ?, ?)", (today, datetime.utcnow().isoformat()))
            conn.commit()
        finally:
            conn.close()


async def send_weekly_digest(notifier: TelegramNotifier = None):
    """Overview of live Zeta listings, disappeared ones and price stats."""
    notifier = notifier or TelegramNotifier(Config.TELEGRAM_BOT_TOKEN, Config.TELEGRAM_CHAT_ID)
    db = Database()
    try:
        active = db.active_listings(days=3)
        gone = db.gone_since(days_active=3, days_gone=14)
    finally:
        db.close()
    stats = status_tracker.get_status().get("price_stats") or {}
    log.info(f"📰 Weekly digest: {len(active)} active, {len(gone)} gone")
    return await notifier.send_digest(active, gone, stats)


def _authorized(request) -> bool:
    import hmac
    if not Config.SEARCH_TOKEN:
        return False
    supplied = request.headers.get("X-Search-Token", "")
    return hmac.compare_digest(supplied.encode(), Config.SEARCH_TOKEN.encode())


async def handle_search(request):
    """HTTP endpoint to trigger manual search (always authenticated)."""
    if not _authorized(request):
        return web.json_response({"status": "error", "message": "unauthorized"}, status=401)
    if search_cycle_lock.locked():
        return web.json_response({"status": "busy", "message": "A search cycle is already running."}, status=409)
    try:
        fresh = request.query.get("fresh", "0") == "1"
        count = await run_search_cycle(force_discovery=True) if fresh else await run_search_cycle()
        return web.json_response({
            "status": "success",
            "message": f"Search completed. Delivered {count} listing/price-drop alerts.",
            "discovery_mode": "manual_fresh" if fresh else "guarded",
            "timestamp": datetime.now().isoformat()
        })
    except Exception as e:
        log.error(f"Manual search error: {e}", exc_info=True)
        return web.json_response({"status": "error", "message": str(e)}, status=500)


async def handle_health(request):
    return web.json_response({"status": "healthy"})


async def handle_reverb_search(request):
    """Authenticated bounded brand check; no force flag or paid discovery."""
    if not _authorized(request):
        return web.json_response({'status':'unauthorized'},status=401)
    if search_cycle_lock.locked():
        return web.json_response({'status':'busy'},status=409)
    from provider_state import read
    before = read('reverb:incremental:last_attempt',0)
    await reverb_incremental_tick()
    after = read('reverb:incremental:last_attempt',0)
    return web.json_response({'status':'attempted' if after!=before else 'guarded',
                              'details':read('reverb:incremental:health',{})})


async def handle_ready(request):
    from operations import readiness
    # Public, deliberately contains no listings, chat IDs, quotas or credentials.
    state = readiness(status_tracker.last_scheduled_cycle_started())
    return web.json_response(state, status=200 if state['status'] == 'ready' else 503)


async def handle_status(request):
    if not _authorized(request):
        return web.json_response({"status": "error", "message": "unauthorized"}, status=401)
    try:
        from facebook_sweep import coverage
        return web.json_response({**status_tracker.get_status(), "facebook_north_america": coverage()})
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)


async def detect_egress() -> None:
    """Log where the container's traffic comes out (IP + country) and store the
    country in Config.EGRESS_COUNTRY. Decides whether US-only / non-EEA
    scrapers can run without a proxy. Never fatal."""
    for url in ("https://ipapi.co/json/", "https://ipinfo.io/json"):
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                resp = await client.get(url, headers={"User-Agent": "ZetaViolinHunter/1.0"})
                if resp.status_code != 200:
                    continue
                data = resp.json()
                country = str(data.get("country_code") or data.get("country") or "").upper()
                city = data.get("city", "")
                ip = data.get("ip", "")
                if country:
                    Config.EGRESS_COUNTRY = country
                    log.info(f"🌍 Egress IP {ip} — {city}, {country}"
                             + (" → US-only scrapers enabled" if country == "US" else
                                " → US-only sites (Guitar Center, OfferUp, Mercari US, Etsy, Facebook) need US_PROXY_URL"))
                    return
        except Exception as e:
            log.debug(f"egress detection via {url} failed: {e}")
    log.warning("🌍 Could not detect egress country — will retry at the next cycle")


def _parse_hours(raw: str) -> str:
    hours = sorted({int(h) for h in raw.split(",") if h.strip().isdigit() and 0 <= int(h) <= 23})
    return ",".join(str(h) for h in hours) or "12"


def _log_task_exception(task: asyncio.Task) -> None:
    if task.cancelled():
        return
    exc = task.exception()
    if exc:
        log.error(f"Background task {task.get_name()} crashed: {exc!r}", exc_info=exc)


async def _startup_cycle() -> None:
    """Run a cycle at container start unless one ran recently (deploys and
    crash loops must not re-scrape everything and re-spend quotas)."""
    last = status_tracker.last_scheduled_cycle_started()
    if last and datetime.utcnow() - last < timedelta(hours=Config.STARTUP_RUN_GUARD_HOURS):
        log.info(f"⏭️ Startup cycle skipped — last cycle started {last:%Y-%m-%d %H:%M} UTC "
                 f"(< {Config.STARTUP_RUN_GUARD_HOURS:g}h ago). Next scheduled run stands.")
        return
    await run_search_cycle(scheduled=True)


async def main():
    log.info("🎻 Zeta Violin Hunter starting up...")
    log.info(f"   DB: {Config.DB_PATH} | US proxy: {'yes' if Config.US_PROXY_URL else 'no'} | "
             f"Brave: {'yes' if Config.BRAVE_API_KEY else 'no'} | condition: {Config.CONDITION}")
    if Config.APIFY_TOKEN:
        log.info("   Apify Facebook: %s | monthly reserved cap $%.2f (UTC calendar month)",
                 "configured" if ApifyFacebookScraper().is_configured() else "disabled/missing task IDs",
                 Config.APIFY_MONTHLY_LIMIT_USD)
    # Apply before delivery, Telegram reminders or Pushover polling can start.
    from alert_receipts import AlertReceipts
    receipts = AlertReceipts()
    try:
        log.info('Unconfirmed alert retirement: %d closed; similarity matches go to review', receipts.retire_photo_alerts())
    finally:
        receipts.close()
    await detect_egress()
    if Config.STARTUP_DIAGNOSTICS:
        asyncio.create_task(run_reachability(), name="reachability").add_done_callback(_log_task_exception)

    app = web.Application()
    app.router.add_post('/search', handle_search)
    app.router.add_post('/search/reverb', handle_reverb_search)
    app.router.add_get('/health', handle_health)
    app.router.add_get('/health/ready', handle_ready)
    app.router.add_get('/status', handle_status)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', Config.PORT)
    await site.start()
    log.info(f"🌐 HTTP server started on port {Config.PORT}")
    log.info("   POST /search - Trigger manual search" + (" (X-Search-Token required)" if Config.SEARCH_TOKEN else ""))
    log.info("   GET /health - Health check")
    log.info("   GET /status - Detailed status dashboard")

    # First search in background (guarded) so the health endpoint is available immediately.
    asyncio.create_task(_startup_cycle(), name="startup-cycle").add_done_callback(_log_task_exception)

    hours = _parse_hours(Config.SEARCH_HOURS)
    scheduler = AsyncIOScheduler()
    from facebook_sweep import tick as facebook_sweep_tick, INTERVAL_MINUTES
    scheduler.add_job(facebook_sweep_tick, "interval", minutes=(1 if Config.FACEBOOK_NORTH_AMERICA_PILOT_USD > 0 else INTERVAL_MINUTES), id="facebook-north-america",
                      max_instances=1, coalesce=True, misfire_grace_time=60)
    # Detail verification owns the search lock for up to 25 seconds. Keep its
    # minute out of phase with delivery, which skips a tick when that lock is busy.
    scheduler.add_job(facebook_verification_tick, "interval", minutes=1, id="facebook-national-details",
                      start_date=datetime.now(scheduler.timezone) + timedelta(seconds=30),
                      max_instances=1, coalesce=True, misfire_grace_time=30)
    scheduler.add_job(resource_tick, "interval", hours=1, id="resource-monitor", max_instances=1, coalesce=True)
    from operations import backup_tick
    scheduler.add_job(backup_tick, "interval", hours=24, id="sqlite-backup", max_instances=1, coalesce=True)
    asyncio.create_task(backup_tick(), name="sqlite-backup").add_done_callback(_log_task_exception)
    asyncio.create_task(resource_tick(), name="resource-monitor").add_done_callback(_log_task_exception)
    scheduler.add_job(notification_tick, "interval", minutes=1, id="telegram-notifications",
                      max_instances=1, coalesce=True, misfire_grace_time=60)
    scheduler.add_job(pushover_tick, "interval", minutes=1, id="pushover-notifications",
                      max_instances=1, coalesce=True, misfire_grace_time=60)
    scheduler.add_job(detail_queue_tick, 'interval', minutes=10, id='detail-queue',
                      max_instances=1, coalesce=True, misfire_grace_time=60)
    scheduler.add_job(native_mail_tick, 'interval', minutes=3, id='native-market-alerts',
                      max_instances=1, coalesce=True, misfire_grace_time=60)
    from visual_discovery import discovery_tick, reopened_tick
    from visual_search import visual_tick
    scheduler.add_job(discovery_tick, 'interval', minutes=10, id='visual-discovery', args=[search_cycle_lock],
                      start_date=datetime.now(scheduler.timezone)+timedelta(seconds=35),
                      max_instances=1, coalesce=True, misfire_grace_time=90)
    scheduler.add_job(visual_tick, 'interval', minutes=2, id='visual-photo-verification',
                      start_date=datetime.now(scheduler.timezone)+timedelta(seconds=55),
                      max_instances=1, coalesce=True, misfire_grace_time=60)
    scheduler.add_job(reopened_tick, 'cron', minute=42, id='reverb-reopened', max_instances=1, coalesce=True)
    scheduler.add_job(reverb_incremental_tick, 'cron', minute='0,15,30,45', id='reverb-incremental',
                      max_instances=1, coalesce=True, misfire_grace_time=60)
    # misfire_grace_time: if the loop is busy at 12:00:00 the run must still happen
    # (default grace is 1 s, which silently DROPS the only run of the day).
    job = scheduler.add_job(run_search_cycle, "cron", hour=hours, minute=0, timezone=Config.SEARCH_TIMEZONE,
                            misfire_grace_time=3600, coalesce=True, max_instances=1, kwargs={'scheduled': True})
    scheduler.start()
    log.info("🔔 Telegram reminders: first after %smin, then every %smin until Am văzut; delivery retries every minute",
             Config.ALERT_FIRST_REMINDER_MINUTES, Config.ALERT_REPEAT_MINUTES)
    log.info(f"⏰ Scheduled daily at {hours}:00 {Config.SEARCH_TIMEZONE} "
             f"(next run {job.next_run_time:%Y-%m-%d %H:%M %Z}); "
             f"Google {Config.GOOGLE_QUERIES_PER_RUN}/run (≤{Config.GOOGLE_DAILY_QUOTA}/day), "
             f"Brave {Config.BRAVE_QUERIES_PER_RUN}/run"
             + (f"; weekly digest after the {Config.WEEKLY_DIGEST_DAY} search" if Config.WEEKLY_DIGEST_DAY else ""))

    # Telegram commands (/cauta /status /active) via long polling
    commands = TelegramCommands(
        Config.TELEGRAM_BOT_TOKEN, Config.TELEGRAM_CHAT_ID,
        on_search=run_search_cycle,
        is_searching=search_cycle_lock.locked,
        status_tracker=status_tracker,
        database_factory=Database,
        notifier=TelegramNotifier(Config.TELEGRAM_BOT_TOKEN, Config.TELEGRAM_CHAT_ID),
    )
    asyncio.create_task(commands.run(), name="telegram-commands").add_done_callback(_log_task_exception)

    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, SystemExit):
        log.info("Agent stopped.")
        scheduler.shutdown()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
