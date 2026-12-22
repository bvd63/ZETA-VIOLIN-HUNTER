"""Two-stage Facebook collection, bounded before POST and durable across restarts.

Task input and run options are overridden explicitly: console caps are not API
caps. Never retry an uncertain run creation; keep its full budget reservation.
"""

import calendar
import asyncio
import json
import math
import logging
import re
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal

import httpx

from config import Config
from database import connect
from facebook_discovery import item_id as facebook_item_id
from facebook_regions import marketplace_search_url
from filters import classify, has_zeta_signal, has_violin_word, has_primary_identity
from keywords import STRING_VARIANTS, preference_matches
from scrapers.base import BaseScraper
from apify_costs import ensure_table, spent_micro, settle, unmetered_micro

log = logging.getLogger(__name__)
API = "https://api.apify.com/v2"
TERMINAL = {"SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"}
IDENTIFIER = re.compile(r"^[A-Za-z0-9]+$")


def _money(value: float) -> int:
    return int(Decimal(str(value)) * 1_000_000)


def _text(value: object) -> str:
    value = value.get('text') if isinstance(value,dict) else value
    return value if isinstance(value,str) else ''


def _flag(row: dict, camel: str, snake: str) -> object:
    value = row.get(camel, row.get(snake))
    return value if isinstance(value, bool) else None


def _price_amount(value: object):
    if isinstance(value,bool):
        return None
    if isinstance(value,(int,float)):
        try:
            return value if math.isfinite(value) and value >= 0 else None
        except OverflowError:
            return None
    if isinstance(value,str) and re.fullmatch(r'[0-9]+(?:[.,\s][0-9]+)*',value.strip()):
        return value.strip()
    return None


def listing_price_label(price, amount):
    if amount is None:
        return 'N/A'
    code = _text(price.get('currency') or price.get('currencyCode')).strip().upper()
    if not code:
        formatted = _text(price.get('formatted_amount') or price.get('formattedAmount')).strip()
        for prefix, currency in (('CA$', 'CAD'), ('C$', 'CAD'), ('US$', 'USD'), ('A$', 'AUD'),
                                 ('€', 'EUR'), ('£', 'GBP')):
            if formatted.startswith(prefix):
                code = currency
                break
        if not code and formatted:
            return formatted
    return f'{amount} {code or "USD"}'


def normalize(row: dict) -> dict:
    """Accept only actual public Facebook item URLs; support both observed schemas."""
    if not isinstance(row, dict) or row.get("error"):
        return {}
    # Official detail output can put the cross-post's GROUP URL in itemUrl
    # and the actual Marketplace item in facebookUrl. Inspect all observed
    # URL fields; a group/search URL is context, never an item identity.
    # Conflicting individual IDs are withheld rather than picking a winner.
    item_ids = set()
    for field in ('itemUrl', 'listingUrl', 'facebookUrl', 'url'):
        identifier = facebook_item_id(row.get(field))
        if identifier:
            item_ids.add(identifier)
    if len(item_ids) != 1:
        return {}
    item_id = next(iter(item_ids))
    declared_id = row.get('id')
    if declared_id is not None and (type(declared_id) not in (str,int)
            or not str(declared_id).isdigit() or str(declared_id) != item_id):
        return {}
    title = _text(row.get("listingTitle") or row.get("marketplace_listing_title") or row.get('title'))
    if not title:
        return {}
    price = row.get("listingPrice") or row.get("listing_price") or {}
    if not isinstance(price, dict):
        price = {}
    amount = _price_amount(price.get('amount'))
    if amount is None and _price_amount(row.get('priceValue')) is not None:
        price = {'amount': row['priceValue'], 'currency': row.get('priceCurrency') or 'USD'}
        amount = _price_amount(row['priceValue'])
    location = _text(row.get("locationText")) or _text(row.get('location_text'))
    if not location:
        raw_location = row.get("location")
        geo = raw_location.get("reverse_geocode", {}) if isinstance(raw_location, dict) else {}
        geo = geo if isinstance(geo, dict) else {}
        location = ", ".join(str(geo[k]) for k in ("city", "state") if geo.get(k))
    photo = row.get("primaryListingPhoto") or row.get("primary_listing_photo") or {}
    photos = row.get("listingPhotos") or row.get('listing_photos') or []
    if not photo and isinstance(photos, list) and photos:
        photo = photos[0]
    photo = photo if isinstance(photo, dict) else {}
    raw_image = photo.get("image")
    raw_image = raw_image if isinstance(raw_image, dict) else {}
    image = (photo.get("photo_image_url") or raw_image.get("uri", "") or row.get('primary_listing_photo_url')
             or row.get('imageUrl') or row.get('image_url') or '')
    image = image if isinstance(image, str) else ""
    return {
        "id": BaseScraper()._make_id("facebook_marketplace", item_id),
        "platform": "Facebook Marketplace", "title": title,
        "price": listing_price_label(price, amount),
        "location": location or "Unknown", "url": f"https://www.facebook.com/marketplace/item/{item_id}/",
        "description": (_text(row.get('description')) or _text(row.get('redacted_description')) or _text(
            row.get('moreDetails', {}).get('redacted_description') if isinstance(row.get('moreDetails'), dict) else '')),
        "condition": _text(row.get("condition")),
        "image_url": image, "relevance_score": 8, "provider": "apify",
        "_native_photos": [image] + [p.get("photo_image_url") or p.get("image", {}).get("uri") for p in
            (photos if isinstance(photos,list) else [])[:35] if isinstance(p,dict) and isinstance(p.get("image",{}),dict)],
        "apify_is_live": _flag(row, "isLive", "is_live"),
        "apify_is_sold": _flag(row, "isSold", "is_sold"),
        "apify_is_pending": _flag(row, "isPending", "is_pending"),
        "apify_is_hidden": _flag(row, "isHidden", "is_hidden"),
    }


def available(listing: dict) -> bool:
    return (listing.get("apify_is_live") is True and listing.get("apify_is_sold") is False
            and listing.get("apify_is_pending") is False and listing.get("apify_is_hidden") is not True)


def unavailable(listing: dict) -> bool:
    return (listing.get('apify_is_sold') is True or listing.get('apify_is_pending') is True
            or listing.get('apify_is_hidden') is True or listing.get('apify_is_live') is False)


def retain_known_negative_flags(listing: dict, *previous: dict) -> dict:
    """An omitted flag is not a reactivation of the same item."""
    listing = dict(listing)
    for old in previous:
        if not old or old.get('url') != listing.get('url'):
            continue
        for key,negative in (('apify_is_live',False),('apify_is_sold',True),
                             ('apify_is_pending',True),('apify_is_hidden',True)):
            if listing.get(key) is None and old.get(key) is negative:
                listing[key] = negative
    return listing


def unknown_candidate(candidate: dict, details: dict | None, checked: float, cutoff: float) -> dict | None:
    """Strong identity can reach the shared unknown-availability route.

    A saved discovery card never becomes verified detail. Explicit negative
    evidence wins, and a complete fresh primary result cannot borrow its title.
    """
    if details and details.get('url') != candidate.get('url'):
        details = None
    if unavailable(candidate) or (details and unavailable(details)):
        return None
    if details and details.get('url') == candidate.get('url'):
        if checked >= cutoff and all(details.get(k) is not None for k in
                ('apify_is_live','apify_is_sold','apify_is_pending')):
            return None
        if classify(details) in ('noise','other_brand','intent','new_stock'):
            return None
    if classify(candidate) or not has_primary_identity(candidate):
        return None
    result = {**candidate, 'source':'search', '_direct_item_candidate':True,
              '_facebook_unverified_details':True}
    for key in ('verification','liveness','_primary_content_checked','apify_checked_at'):
        result.pop(key,None)
    return result


def regional_plan(cursor: int) -> list:
    """Keep one proven search each round and rotate a second region/term."""
    anchor = (("sanfrancisco", "zeta strados"), ("chicago", "zeta violin"))[cursor % 2]
    regions = ("losangeles", "seattle", "chicago", "sanfrancisco")
    terms = ("zeta violin", "zeta strados", "zeta jazz fusion", "zetta violin") + tuple(
        f"zeta {variant} violin" for variant in STRING_VARIANTS)
    secondary = (regions[cursor % len(regions)], terms[(cursor // len(regions)) % len(terms)])
    return [{"url": marketplace_search_url(city, term)}
            for city, term in dict.fromkeys((anchor, secondary))]


def search_geography(targets, rows):
    """Count only item rows explicitly attributed to a submitted search URL."""
    counts = {url: {'item_rows': 0, 'states': {}, 'missing_state': 0} for url in sorted(targets)}
    identifiers = {url: set() for url in counts}
    unattributed = invalid = 0
    for row in rows:
        listing = normalize(row)
        if not listing:
            invalid += 1
            continue
        url = row.get('facebookUrl')
        if not isinstance(url, str) or url not in counts:
            unattributed += 1
            continue
        target = counts[url]
        target['item_rows'] += 1
        identifiers[url].add(listing['id'])
        location = row.get('location')
        geo = location.get('reverse_geocode') if isinstance(location, dict) else None
        state = geo.get('state') if isinstance(geo, dict) else None
        if isinstance(state, str) and state.strip():
            state = state.strip()[:80]
            target['states'][state] = target['states'].get(state, 0) + 1
        else:
            target['missing_state'] += 1
    for url, target in counts.items():
        target['unique_items'] = len(identifiers[url])
    return {'raw_rows': len(rows), 'unattributed_items': unattributed, 'invalid_rows': invalid,
            'targets': counts}


@contextmanager
def store():
    conn = connect()
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS apify_state (key TEXT PRIMARY KEY, value TEXT)")
        ensure_table(conn)
        conn.execute("""CREATE TABLE IF NOT EXISTS apify_jobs (
            id TEXT PRIMARY KEY, phase TEXT, run_id TEXT, period TEXT,
            cap INTEGER, created REAL, done INTEGER DEFAULT 0)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS apify_items (
            url TEXT PRIMARY KEY, candidate TEXT, details TEXT, checked REAL DEFAULT 0)""")
        conn.execute('''CREATE TABLE IF NOT EXISTS apify_item_attempts (
            url TEXT PRIMARY KEY, failures INTEGER NOT NULL DEFAULT 0,
            next_attempt REAL NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '')''')
        conn.execute('''CREATE TABLE IF NOT EXISTS apify_batch_targets (
            reservation TEXT, url TEXT, PRIMARY KEY(reservation,url))''')
        conn.commit()
        yield conn
    finally:
        conn.close()


def discovery_reason(listing: dict) -> str:
    """A card is incomplete; plausible instruments need the existing detail stage."""
    reason = classify(listing)
    text = str(listing.get("title") or "") + " " + str(listing.get("description") or "")
    if reason == "non_zeta" and (has_zeta_signal(text) or has_violin_word(text)):
        return ""
    return reason


class ApifyFacebookScraper(BaseScraper):
    name = "Facebook Marketplace"

    def is_configured(self) -> bool:
        return bool(Config.APIFY_ENABLED and Config.APIFY_TOKEN and
                    IDENTIFIER.fullmatch(Config.APIFY_DISCOVERY_TASK_ID) and
                    IDENTIFIER.fullmatch(Config.APIFY_DETAILS_TASK_ID))

    def _reserve(self, phase: str, cap: float) -> str:
        """Atomic, fail-closed reservation; never refund a potentially charged run."""
        from provider_state import read
        from resource_monitor import apify_paused_until
        paused = apify_paused_until(read('apify:account', {}) or {})
        if paused:
            # A refused POST would still consume the guard, the rotation and a
            # local reservation, then leave the outage looking like a network error.
            reason = f"Apify account limit reached; Facebook native search paused until {paused:%Y-%m-%d}"
            if reason not in self.failures:
                self.failures.append(reason)
            return ''
        with store() as conn:
            conn.execute("BEGIN IMMEDIATE")
            period = datetime.now(timezone.utc).strftime("%Y-%m")
            used = spent_micro(conn, period) - spent_micro(conn, period, 'north_america')
            units = _money(cap)
            if phase=='leboncoin':
                local = spent_micro(conn, period, phase)
                if local+units>_money(Config.APIFY_LEBONCOIN_MONTHLY_LIMIT_USD):
                    self.failures.append('Leboncoin phase allowance protected; Facebook budget unchanged')
                    conn.rollback()
                    return ''
            if units <= 0 or used + units > _money(Config.APIFY_MONTHLY_LIMIT_USD):
                self.failures.append("Apify monthly budget reserved; collection skipped")
                conn.rollback()
                return ""
            auxiliary = phase == 'regional' or getattr(self, 'manual_fresh', False) or getattr(self, 'auxiliary_work', False)
            if phase == 'regional':
                local = spent_micro(conn, period, phase)
                last = conn.execute("SELECT value FROM apify_state WHERE key='last_regional_discovery'").fetchone()
                if (local+units>_money(Config.APIFY_REGIONAL_MONTHLY_LIMIT_USD)
                        or last and time.time()-float(last[0])<Config.APIFY_GUARD_HOURS*3600):
                    conn.rollback()
                    return ''
            if auxiliary:
                now = datetime.now(timezone.utc)
                days_left = calendar.monthrange(now.year, now.month)[1] - now.day + 1
                pair_cap = Config.APIFY_DISCOVERY_CAP_USD + Config.APIFY_DETAILS_CAP_USD
                protected = _money(days_left * Config.RUNS_PER_DAY * pair_cap)
                account = {}
                if conn.execute("SELECT 1 FROM sqlite_master WHERE name='provider_state'").fetchone():
                    row = conn.execute("SELECT value FROM provider_state WHERE key='apify:account'").fetchone()
                    account = json.loads(row[0]) if row else {}
                account_safe = False
                try:
                    raw_end = account['usage_cycle']['endAt']
                    if not isinstance(raw_end, str):
                        raise ValueError('account cycle unavailable')
                    end = datetime.fromisoformat(raw_end.replace('Z', '+00:00'))
                    account_days = max(0, (end - now).total_seconds() / 86400)
                    account_protected = math.ceil(account_days) * Config.RUNS_PER_DAY * pair_cap
                    # The cached account meter cannot include later/uncertain jobs.
                    # Preserve their full cap until authenticated settlement exists.
                    since_meter = unmetered_micro(conn,account.get('checked',0))
                    account_safe = (not account.get('error') and account.get('checked', 0) > time.time() - 12 * 3600
                                    and _money(account['included_monthly_usd'] - account['usage_usd'])
                                    >= units + _money(account_protected) + since_meter)
                except (KeyError, TypeError, ValueError):
                    account_safe = False
                if used + units + protected > _money(Config.APIFY_MONTHLY_LIMIT_USD) or not account_safe:
                    self.failures.append('Apify extra work deferred: scheduled capacity/account credit protected')
                    conn.rollback()
                    return ''
            if phase == "details" and conn.execute(
                    "SELECT 1 FROM apify_jobs WHERE phase='details' AND done=0 AND created>?",
                    (time.time() - 300,)).fetchone():
                # A lost POST response can still mean a running paid job.
                self.failures.append("Apify detail launch uncertain; retry deferred")
                conn.rollback()
                return ""
            if phase == "discovery":
                guard_key = 'last_manual_discovery' if auxiliary else 'last_discovery'
                row = conn.execute("SELECT value FROM apify_state WHERE key=?", (guard_key,)).fetchone()
                if row and time.time() - float(row[0]) < Config.APIFY_GUARD_HOURS * 3600:
                    conn.rollback()
                    return ""
                conn.execute("INSERT OR REPLACE INTO apify_state VALUES (?,?)", (guard_key, str(time.time())))
                conn.execute("INSERT OR REPLACE INTO apify_state VALUES ('cursor',?)", (str(self._cursor + 1),))
            if phase == 'regional':
                conn.execute("INSERT OR REPLACE INTO apify_state VALUES ('last_regional_discovery',?)",(str(time.time()),))
                conn.execute("INSERT OR REPLACE INTO apify_state VALUES ('regional_cursor',?)",(str(self._regional_cursor+2),))
            reservation = uuid.uuid4().hex
            conn.execute("INSERT INTO apify_jobs (id,phase,period,cap,created) VALUES (?,?,?,?,?)",
                         (reservation, phase, period, units, time.time()))
            conn.commit()
            return reservation

    async def _request(self, client: httpx.AsyncClient, method: str, path: str, **kwargs) -> object:
        response = await client.request(method, API + path, **kwargs)
        if response.status_code == 401:
            from apify_auth import mark_rejected
            mark_rejected(401)
        if response.status_code >= 400:
            raise RuntimeError(f"Apify HTTP {response.status_code}")
        return response.json()

    async def read_run(self, client: httpx.AsyncClient, run_id: str) -> list:
        """Read an existing run, including partial output, without starting a new one."""
        if not IDENTIFIER.fullmatch(run_id):
            raise ValueError("Invalid Apify run ID")
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            result = await self._request(client, "GET", f"/actor-runs/{run_id}", params={"waitForFinish": 20})
            run = result["data"]
            if run.get("status") in TERMINAL:
                break
        else:
            raise TimeoutError("Apify run still pending; will resume its ID")
        if run["status"] != "SUCCEEDED":
            self.failures.append("Apify partial run: " + str(run["status"]))
        settle(run_id, run)
        message = str(run.get("statusMessage", "")).lower()
        if "maximum" in message and any(word in message for word in ("charge", "cost", "budget")):
            self.failures.append("Apify run cost cap reached; partial coverage")
        dataset = run.get("defaultDatasetId", "")
        if not IDENTIFIER.fullmatch(dataset):
            raise ValueError("Apify run has no readable dataset")
        rows = await self._request(client, "GET", f"/datasets/{dataset}/items",
                                   params={"format": "json", "clean": "true", "limit": 100})
        if not isinstance(rows, list):
            raise ValueError("Apify dataset is not a list")
        if len(rows) == 100:
            self.failures.append("Apify dataset read limit reached; partial coverage")
        if any(isinstance(row, dict) and row.get("error") for row in rows):
            self.failures.append("Apify partial coverage: dataset contains collection errors")
        return rows

    async def _start(self, client: httpx.AsyncClient, phase: str, urls: list, cap: float, *, reservation=None) -> tuple:
        if reservation is None:
            reservation = self._reserve(phase, cap)
        if not reservation:
            return "", []
        # Keep the submitted URLs when resuming a billed run after restart.
        with store() as conn:
            conn.executemany('INSERT OR IGNORE INTO apify_batch_targets VALUES (?,?)',
                             [(reservation, target['url']) for target in urls])
            if phase == 'details':
                conn.executemany('''INSERT INTO apify_item_attempts (url,next_attempt,error) VALUES (?,?,?)
                    ON CONFLICT(url) DO UPDATE SET next_attempt=excluded.next_attempt,error=excluded.error''',
                    [(target['url'], time.time()+18*3600, 'detail POST may be billed; awaiting outcome') for target in urls])
            conn.commit()
        task = Config.APIFY_DETAILS_TASK_ID if phase == 'details' else Config.APIFY_DISCOVERY_TASK_ID
        if phase in ('discovery','regional','north_america'):
            for target in urls:
                self.record_discovery_query(target["url"])
        limits = {'discovery':5, 'regional':2}
        if phase == 'north_america':
            from facebook_sweep import RESULTS_PER_URL
            limits[phase] = RESULTS_PER_URL
        try:
            result = await self._request(client, "POST", f"/actor-tasks/{task}/runs",
                params={"maxTotalChargeUsd": cap, "timeout": 180, "memory": 4096, "restartOnError": "false"},
                json={"startUrls": urls, "resultsLimit": limits.get(phase, len(urls)),
                      "includeListingDetails": phase == "details"})
        except RuntimeError as exc:
            if str(exc) in ("Apify HTTP 402", "Apify HTTP 403"):
                # An explicit refusal created no run, so nothing can be billed.
                # Timeouts, 408 and 5xx stay uncertain and keep the full cap.
                with store() as conn:
                    conn.execute("UPDATE apify_jobs SET cap=0,done=1 WHERE id=? AND run_id IS NULL", (reservation,))
                    conn.commit()
            raise
        run_id = result["data"]["id"]
        if not isinstance(run_id, str) or not IDENTIFIER.fullmatch(run_id):
            raise ValueError("Apify did not return a run ID; reservation retained")
        with store() as conn:
            conn.execute("UPDATE apify_jobs SET run_id=? WHERE id=?", (run_id, reservation))
            conn.commit()
        log.info("Apify %s run %s, reserved maximum $%.3f", phase, run_id, cap)
        return reservation, await self.read_run(client, run_id)

    def _consume(self, reservation: str, phase: str, rows: list, *, resumed=False, expired=False) -> set:
        observed = set()
        with store() as conn:
            expected = {row[0] for row in conn.execute('SELECT url FROM apify_batch_targets WHERE reservation=?', (reservation,))}
            job=conn.execute('SELECT created,run_id FROM apify_jobs WHERE id=? AND phase=?',(reservation,phase)).fetchone()
            if phase in ('discovery', 'regional', 'north_america') and job and job[1] and hasattr(self, '_geography'):
                report = search_geography(expected, rows)
                report.update(phase=phase, run_id=job[1],
                              dataset='expired' if expired else 'resumed' if resumed else 'fresh')
                self._geography.append(report)
                log.info('Apify search result geography %s', json.dumps(report, ensure_ascii=False))
            for row in rows:
                listing = normalize(row)
                if not listing:
                    continue
                self.fetched += 1
                observed_negative = unavailable(listing)
                url=listing['url']
                if phase=='details' and expected and url not in expected:
                    self.failures.append('Apify detail returned an unexpected item ID; requested candidates retained')
                    continue
                observed_since=(job[0] if job and type(job[0]) in (int,float)
                                and math.isfinite(job[0]) and 0<=job[0]<=time.time() else None)
                if observed_since is not None:
                    listing['apify_observed_since']=observed_since
                previous = conn.execute('SELECT candidate,details,checked FROM apify_items WHERE url=?',
                                        (listing['url'],)).fetchone()
                if previous:
                    old_candidate=json.loads(previous[0])
                    old_detail=json.loads(previous[1]) if previous[1] else {}
                    changed=False
                    bound_previous=[old for old in (old_candidate,old_detail) if old.get('url')==url]
                    for old in bound_previous:
                        stamp=old.get('apify_observed_since')
                        if unavailable(old) and not (type(stamp) in (int,float) and math.isfinite(stamp) and 0<=stamp<=time.time()):
                            # One-time conservative migration, NOT a new crawl.
                            # Persist this boundary so future fresh runs can
                            # recover; never relabel it on each old reimport.
                            old['apify_observed_since']=(previous[2] if type(previous[2]) in (int,float)
                                and math.isfinite(previous[2]) and 0<previous[2]<=time.time() else time.time())
                            changed=True
                    if changed:
                        conn.execute('UPDATE apify_items SET candidate=?,details=? WHERE url=?',
                                     (json.dumps(old_candidate),json.dumps(old_detail) if old_detail else None,url))
                    stamps=[old.get('apify_observed_since') for old in bound_previous]
                    newest=max((stamp for stamp in stamps if type(stamp) in (int,float)
                                and math.isfinite(stamp) and 0<=stamp<=time.time()),default=-1)
                    previous_negative=any(unavailable(old) for old in bound_previous)
                    if ((observed_since is not None and observed_since<newest)
                            or previous_negative and not observed_negative and (observed_since is None or observed_since<=newest)
                            or observed_since is not None and listing.get('apify_is_sold') is not True
                            and any(old.get('apify_is_sold') is True and old.get('apify_observed_since')==observed_since for old in bound_previous)):
                        observed.add(url)
                        log.info('Apify %s older/conflicting observation ignored for %s; newer evidence retained',phase,url)
                        continue
                    listing = retain_known_negative_flags(listing,old_candidate,old_detail)
                if phase in ('discovery','regional','north_america'):
                    if not previous and unavailable(listing):
                        # A first-seen SOLD/hidden card is still evidence. Keep
                        # its bound negative so a later index hit cannot seed
                        # this same ID as a new UNKNOWN violin.
                        conn.execute('INSERT INTO apify_items(url,candidate,details,checked) VALUES (?,?,?,?)',
                                     (url,json.dumps(listing),json.dumps(listing),time.time()))
                    # Keep new negative evidence for an existing URL even when
                    # it is no longer an eligible discovery result. Otherwise
                    # stale verified details/unknown cards could still alert.
                    if previous and unavailable(listing):
                        flags = {k:listing[k] for k in ('apify_is_live','apify_is_sold','apify_is_pending','apify_is_hidden')
                                 if listing.get(k) is not None}
                        if observed_since is not None:flags['apify_observed_since']=observed_since
                        candidate = {**json.loads(previous[0]), **flags}
                        old_detail = json.loads(previous[1]) if previous[1] else {}
                        if old_detail.get('url') != listing['url']:
                            old_detail = candidate
                        detail = {**old_detail, **flags}
                        conn.execute('UPDATE apify_items SET candidate=?,details=?,checked=? WHERE url=?',
                                     (json.dumps(candidate),json.dumps(detail),
                                      time.time() if observed_negative else previous[2],listing['url']))
                    elif previous and available(listing) and previous[1] and unavailable(json.loads(previous[1])):
                        # An explicitly reactivated card invalidates an old
                        # hold; full detail is checked again in the same slots.
                        conn.execute('UPDATE apify_items SET details=NULL,checked=0 WHERE url=?',(listing['url'],))
                    reason = discovery_reason(listing)
                    if not unavailable(listing):
                        from visual_search import candidate as visual_candidate, QUEUE
                        if visual_candidate(listing):
                            from discovery_queue import DiscoveryQueue
                            DiscoveryQueue.ensure_schema(conn)
                            DiscoveryQueue.stage(conn,QUEUE,[listing])
                    if reason or listing["apify_is_sold"] is True or listing["apify_is_pending"] is True:
                        log.info("Apify discovery %s rejected: %s", listing["url"], reason or "sold/pending")
                        continue
                url = listing["url"]
                observed.add(url)
                if phase in ('discovery','regional','north_america'):
                    conn.execute("INSERT INTO apify_items (url,candidate) VALUES (?,?) ON CONFLICT(url) DO UPDATE SET candidate=excluded.candidate",
                                 (url, json.dumps(listing, ensure_ascii=False)))
                else:
                    # Detail output may be partial/generic. Never erase the
                    # original discovery evidence used to select later retries.
                    conn.execute("INSERT OR IGNORE INTO apify_items (url,candidate) VALUES (?,?)",
                                 (url, json.dumps(listing, ensure_ascii=False)))
                if phase == "details":
                    incomplete = any(listing[key] is None for key in ("apify_is_live", "apify_is_sold", "apify_is_pending"))
                    if incomplete:
                        self.failures.append("Apify detail availability missing; candidate withheld")
                        observed.discard(url)
                    listing["apify_checked_at"] = datetime.now(timezone.utc).isoformat()
                    conn.execute("UPDATE apify_items SET details=?, checked=? WHERE url=?",
                                 (json.dumps(listing, ensure_ascii=False), 0 if incomplete else time.time(), url))
                    if not incomplete:
                        current = conn.execute('SELECT candidate FROM apify_items WHERE url=?',(url,)).fetchone()
                        if current:
                            saved = json.loads(current[0])
                            saved.update({k:listing[k] for k in
                                ('apify_is_live','apify_is_sold','apify_is_pending','apify_is_hidden')
                                if listing.get(k) is not None})
                            conn.execute('UPDATE apify_items SET candidate=? WHERE url=?',(json.dumps(saved),url))
                        conn.execute('DELETE FROM apify_item_attempts WHERE url=?', (url,))
            if phase == 'details':
                if expected - observed:
                    self.failures.append('Apify requested detail missing/incomplete; retained with per-item retry')
                for url in expected - observed:
                    previous = conn.execute('SELECT failures FROM apify_item_attempts WHERE url=?', (url,)).fetchone()
                    failures = min(8, (previous[0] if previous else 0) + 1)
                    delay = min(72 * 3600, 18 * 3600 * 2 ** (failures - 1))
                    conn.execute('INSERT OR REPLACE INTO apify_item_attempts VALUES (?,?,?,?)',
                                 (url, failures, time.time() + delay, 'detail missing/no_items; not sold proof'))
                    log.warning('Apify detail %s deferred for %sh; candidate retained', url, delay // 3600)
            if phase == 'north_america':
                from facebook_sweep import consume_native
                receipt = consume_native(conn,reservation,observed,report,
                    'expired' if expired else 'partial' if self.failures else 'dataset_read')
            conn.execute("UPDATE apify_jobs SET done=1 WHERE id=?", (reservation,))
            conn.commit()
        if phase == 'north_america':
            log.info('Facebook national receipt %s', json.dumps(receipt))
        return observed

    async def search(self) -> list:
        if not hasattr(self, "failures"):
            self.reset_health()
        if not self.is_configured():
            self.skipped = True
            log.info("Apify Facebook not configured or disabled; skipping")
            return []
        cutoff = time.time() - Config.APIFY_DETAIL_TTL_HOURS * 3600
        self._geography = []
        regional_coverage = {'kind':'additional_actor','planned':0,'attempted':0,'state':'not_attempted'}
        discovery_finished = False
        try:
            with store() as conn:
                row = conn.execute("SELECT value FROM apify_state WHERE key='cursor'").fetchone()
                self._cursor = int(row[0]) if row else 0
                row = conn.execute("SELECT value FROM apify_state WHERE key='regional_cursor'").fetchone()
                self._regional_cursor = int(row[0]) if row else 0
                pending = conn.execute("SELECT id,phase,run_id FROM apify_jobs WHERE done=0 AND run_id IS NOT NULL AND phase IN ('discovery','details','regional')").fetchall()
                regional_pending = [job for job in pending if job[1]=='regional']
                pending = [job for job in pending if job[1]!='regional']
            async with self.make_client(timeout=30, follow_redirects=False,
                    headers={"Authorization": "Bearer " + Config.APIFY_TOKEN}) as client:
                from apify_auth import check_access, REASON
                if not await check_access(client):
                    raise RuntimeError(REASON)  # preserve the existing cached delivery path below
                if pending:
                    for reservation, phase, run_id in pending:
                        try:
                            rows = await self.read_run(client, run_id)
                        except RuntimeError as exc:
                            if str(exc) not in ("Apify HTTP 404", "Apify HTTP 410"):
                                raise
                            self._consume(reservation, phase, [], resumed=True, expired=True)
                            self.failures.append("Apify expired run; reservation retained, results unavailable")
                            continue
                        self._consume(reservation, phase, rows, resumed=True)
                else:
                    reservation, rows = await self._start(client, "discovery", regional_plan(self._cursor), Config.APIFY_DISCOVERY_CAP_USD)
                    if reservation:
                        self._consume(reservation, "discovery", rows)
                        discovery_finished = True
                    else:
                        self.skipped = True
                        log.info("Apify discovery skipped: guard or monthly reservation limit")
                with store() as conn:
                    queue = []
                    for url, candidate in conn.execute('''SELECT i.url,i.candidate FROM apify_items i
                            LEFT JOIN apify_item_attempts a ON a.url=i.url
                            WHERE i.checked<? AND coalesce(a.next_attempt,0)<=?
                            ORDER BY i.checked,i.url''', (cutoff, time.time())):
                        listing = json.loads(candidate)
                        # Temporary holds are not terminal. After the unchanged
                        # detail TTL they can use the same two retry slots even
                        # if discovery never returns their URL again.
                        identity = {**listing, **{k:None for k in
                            ('apify_is_live','apify_is_sold','apify_is_pending','apify_is_hidden')}}
                        if discovery_reason(identity) or listing["apify_is_sold"] is True:
                            continue
                        queue.append((bool(classify(identity)), not bool(preference_matches(listing)), {"url": url}))
                    # One preferred slot, one oldest eligible slot: old Strados
                    # and uncertain identities remain queued without starvation.
                    queue.sort(key=lambda entry: entry[0])
                    preferred = min(queue, key=lambda entry: entry[:2]) if queue else None
                    chosen = [preferred] if preferred else []
                    chosen += [entry for entry in queue if entry is not preferred][:1]
                    queue = [entry[2] for entry in chosen]
                if queue:
                    reservation, rows = await self._start(client, "details", queue, Config.APIFY_DETAILS_CAP_USD)
                    if reservation:
                        self._consume(reservation, "details", rows)
                        self.skipped = False
                # An interrupted OPTIONAL run can never take the original US
                # discovery branch or extend the whole source past its deadline.
                if regional_pending:
                    reservation,phase,run_id = regional_pending[0]
                    regional_coverage.update(state='resuming_existing_run',run_id=run_id)
                    try:
                        rows = await asyncio.wait_for(self.read_run(client,run_id),timeout=25)
                        self._consume(reservation,phase,rows,resumed=True)
                        regional_coverage.update(state='existing_dataset_read',raw_rows=len(rows))
                    except Exception as exc:
                        if isinstance(exc,RuntimeError) and str(exc) in ('Apify HTTP 404','Apify HTTP 410'):
                            self._consume(reservation,phase,[],resumed=True,expired=True)
                            regional_coverage.update(state='expired_output_reservation_retained',error=str(exc))
                        else:
                            regional_coverage.update(state='existing_run_retained',error=type(exc).__name__)
                if (not regional_pending and Config.APIFY_REGIONAL_ENABLED and discovery_finished and not self.health_error()
                        and not getattr(self,'auxiliary_work',False)
                        and not getattr(self,'manual_fresh',False)):
                    from facebook_regions import regional_plan as extra_regions
                    planned = extra_regions(self._regional_cursor)
                    regional_coverage.update(planned=2,targets=planned)
                    previous_failures = len(self.failures)
                    before_queries = self.discovery_queries_attempted
                    try:
                        reservation,rows = await asyncio.wait_for(self._start(client,'regional',
                            [{'url':v['url']} for v in planned],Config.APIFY_REGIONAL_CAP_USD),timeout=25)
                    except Exception as exc:
                        reservation,rows = '',[]
                        regional_coverage['error'] = type(exc).__name__
                    regional_coverage['attempted'] = self.discovery_queries_attempted-before_queries
                    if reservation:
                        self._consume(reservation,'regional',rows)
                        regional_coverage.update(attempted=2,state='dataset_read',raw_rows=len(rows))
                    else:
                        regional_coverage['state'] = ('post_or_read_interrupted_reservation_retained' if regional_coverage['attempted']
                                                      else 'budget_or_guard_deferred')
                        # Optional extension did not run. Report its exact
                        # reason separately; do not mark the completed original
                        # US collection as an access failure.
                        regional_coverage['reasons'] = self.failures[previous_failures:]
                        del self.failures[previous_failures:]
        except Exception as exc:
            # No credential-bearing exception strings or response bodies in logs.
            label = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            self.failures.append("Apify collection deferred: " + label)
            log.warning("Apify collection deferred (%s); reservations and known run IDs retained", label)
        ready = []
        verified_count = unknown_count = 0
        try:
            with store() as conn:
                # Reapply current rules to every fresh verified record, including
                # previously rejected instruments. Main's delivery DB deduplicates.
                for candidate, details, checked in conn.execute('SELECT candidate,details,checked FROM apify_items ORDER BY url'):
                    candidate = json.loads(candidate)
                    listing = json.loads(details) if details else None
                    if listing and listing.get('url') != candidate.get('url'):
                        self.failures.append('Apify cached detail ID mismatch; original candidate retained')
                        conn.execute('UPDATE apify_items SET checked=0 WHERE url=?',(candidate['url'],))
                        listing = None
                    fallback = unknown_candidate(candidate,listing,checked,cutoff)
                    if fallback:
                        ready.append(fallback)
                        unknown_count += 1
                        continue
                    if not listing or checked < cutoff:
                        continue
                    if unavailable(candidate):
                        continue
                    reason = classify(listing)
                    if available(listing) and not reason:
                        ready.append(listing)
                        verified_count += 1
                        log.info("Apify detail %s eligible", listing["url"])
                    else:
                        log.info("Apify detail %s withheld: %s", listing["url"], reason or "availability unconfirmed/sold/pending/hidden")
                conn.commit()
        except Exception as exc:
            self.failures.append("Apify cache unavailable: " + type(exc).__name__)
        self.coverage_stats = {'cached_verified_details':verified_count,'strong_unverified_candidates':unknown_count,
                               'additional_regions':regional_coverage, 'search_geography':self._geography}
        log.info("Apify Facebook: %d fetched, %d verified, %d strong unverified candidates; %s",
                 self.fetched,verified_count,unknown_count,self.health_error() or "OK")
        return ready
