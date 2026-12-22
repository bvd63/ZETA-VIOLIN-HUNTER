"""
Craigslist scraper — internal JSON search API ("sapi") across ALL areas.

Why (verified 2026-09-07):
  * RSS is gone (403 "blocked"), geo.craigslist.org/iso/us lists only "www",
    search-page HTML is JS-rendered and its JSON-LD items have no URL.
  * The frontend itself calls
      https://sapi.craigslist.org/web/v8/postings/search/full
        ?batch={AreaID}-0-360-0-0&cc=US&lang=en&query=...&searchPath=msa|sss
    which answers plain JSON, ~15 ms per call, no blocking observed at
    concurrency 10 (1400 calls in 28 s).
  * Area IDs come from the official list https://reference.craigslist.org/Areas
    (413 US + ~55 CA areas).

Search responses contain titles, not full descriptions. Brand/model queries
search all for-sale categories, including estate sales. Their unbranded titles
and generic electric-violin hits need a verified posting page (cap MAX_ENRICH).

Item format (compact arrays):
  [postingIdOffset, postedOffset, categoryId, price, "locIdx:descIdx:nbIdx~lat~lon",
   imgKey, [13, token], [4, "3:imgKey", ...], [6, slug], [10, "$price"], title]
  postingId  = decode.minPostingId  + item[0]
  posted_ts  = decode.minPostedDate + item[1]
  canonical URL = https://www.craigslist.org/view/d/{slug}/{token}
"""

from keywords import MODEL_CODES, ARTISTS

import asyncio
import httpx
import logging
import re
from datetime import date, datetime, timezone
from bs4 import BeautifulSoup
from scrapers.base import BaseScraper, BROWSER_UA
from config import Config
from filters import has_zeta_signal, has_violin_word, is_zeta_violin, is_other_brand, has_noise, classify, violin_in_bundle
from liveness import looks_dead
from discovery_queue import stage, complete
from craigslist_queries import stage_queries, finish_queries, query_key, pending_count
from provider_state import read, write
from http_limits import retry_after_seconds
import time

log = logging.getLogger(__name__)

SAPI_URL = "https://sapi.craigslist.org/web/v8/postings/search/full"
AREAS_URL = "https://reference.craigslist.org/Areas"

# (AreaID, hostname, country) fallback if the reference list is unreachable.
STATIC_AREAS = [
    (1, "sfbay", "US"), (2, "seattle", "US"), (3, "newyork", "US"), (4, "boston", "US"),
    (7, "losangeles", "US"), (11, "chicago", "US"), (12, "sacramento", "US"),
    (43, "fresno", "US"), (96, "modesto", "US"),
]

# (query, searchPath). "msa" = musical instruments (all), "sss" = all for sale.

# Max posting pages fetched per cycle (full descriptions)
MAX_ENRICH = 150
UNSUPPORTED_RETRY_LIMIT = 32
UNSUPPORTED_RETRY_DELAY = 5
SALE_EVENT_RX = re.compile(r"\b(?:estate|garage|yard|moving|rummage)\s+sales?\b", re.I)

HEADERS = {
    "User-Agent": BROWSER_UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.craigslist.org/",
}


class CraigslistScraper(BaseScraper):
    name = "Craigslist"

    def __init__(self):
        # A scraper instance belongs to one cycle, including any whole-source retry.
        self._unsupported_retried = set()

    @staticmethod
    def _unsupported_search(response: httpx.Response) -> bool:
        """The same public URL sometimes returns this exact error, then a valid page."""
        if (response.status_code != 400 or response.request.url.host != 'sapi.craigslist.org'
                or response.request.url.path != '/web/v8/postings/search/full'
                or 'Retry-After' in response.headers):
            return False
        try:
            payload = response.json()
        except ValueError:
            return False
        errors = payload.get('errors') if isinstance(payload, dict) else None
        if not isinstance(errors, list) or len(errors) != 1 or not isinstance(errors[0], dict):
            return False
        error = errors[0]
        return (type(error.get('code')) is int and error['code'] == 0
                and str(error.get('message', '')).strip() == 'That url is unsupported')

    @staticmethod
    def _missing_posting(response: httpx.Response) -> bool:
        host, path = response.request.url.host, response.request.url.path
        return (response.status_code in (404,410)
                and (host == 'craigslist.org' or host.endswith('.craigslist.org'))
                and bool(re.fullmatch(r'/view/d/[^/]+/[^/]+/?|/(?:[^/]+/)*d/[^/]+/\d+\.html',path)))

    async def _response_is_healthy(self, response: httpx.Response) -> bool:
        # A removed individual posting is a terminal item result, not a broken
        # search/access route. API/search errors and access blocks still count.
        return self._missing_posting(response) or await super()._response_is_healthy(response)

    @staticmethod
    def plan_queries() -> list:
        """Four requests per area; brand/model discovery spans every sale category."""
        aliases = [*MODEL_CODES, *[f'("{artist}" violin)' for artist in ARTISTS]]
        # Bare Zeta outside instruments mostly finds tyres/clothes. The API's
        # default full-text search still finds a brand in estate-sale inventories.
        return [('(zeta | zetta) (violin | fiddle | midi | strados | "jazz fusion" | "4 string" | "5 string")', "sss"),
                ('strados | "jazz fusion"', "sss"),
                ('"electric violin" | "midi violin" | "electric fiddle" | "5-string violin" | "4-string violin"', "msa"),
                (" | ".join(aliases), "sss")]

    async def search(self) -> list:
        results: list = []
        seen_ids: set = set()
        candidates: list = []
        self.coverage_stats = {"detail_checked": 0, "detail_unverified": 0,
                               "detail_dead": 0, "detail_deferred": 0, "undecoded_rows": 0}

        async with self.make_client(timeout=15, follow_redirects=True, headers=HEADERS) as client:
            areas = await self._load_areas(client)
            if Config.CRAIGSLIST_MAX_US_CITIES > 0:
                areas = areas[:Config.CRAIGSLIST_MAX_US_CITIES]

            sem = asyncio.Semaphore(max(4, min(16, Config.CRAIGSLIST_CONCURRENCY)))
            # Craigslist documents the '|' OR operator: all codes in one query,
            # keeping exactly four requests per area rather than multiplying traffic.
            queries = self.plan_queries()
            work = [(area, q, path) for area in areas for q, path in queries]
            pending = stage_queries(work)
            unsupported = {}
            observations = {}
            planned_keys = {query_key(w) for w in work}
            extras = [v['work'] for key,v in sorted(pending.items(),key=lambda kv:kv[1].get('last_attempt',0))
                      if key not in planned_keys and v.get('due',0)<=time.time()][:8]
            work += extras
            self.coverage_stats.update(planned_searches=len(areas)*len(queries), resumed_searches=len(extras),
                                       search_valid=0, search_failed=0, search_recovered=0, search_deferred=0,
                                       search_regions={}, failed_searches=[], query_definitions=queries)
            log.info(f"Craigslist: {len(areas)} areas × {len(queries)} queries = {len(work)} requests")

            async def fetch(area: tuple, query: str, path: str, *, delayed=False) -> tuple:
                area_id, host, country = area
                work_item = (area, query, path)
                key = query_key(work_item)
                observation = observations.setdefault(key, {'area':area_id,'host':host,'country':country,
                                                            'query':query,'path':path,'attempts':0})
                saved = pending.get(key,{})
                if saved.get('error')=='HTTP 429' and saved.get('due',0)>time.time():
                    self.coverage_stats['search_deferred'] += 1
                    region = self.coverage_stats['search_regions'].setdefault(country,{'attempted':0,'valid':0,'failed':0,'deferred':0})
                    region['deferred'] += 1
                    self.content_failures.append(f'Craigslist {host}: Retry-After active; exact query retained')
                    return [],None  # do not move the existing due timestamp
                async with sem:
                    resp = None
                    first_failure = 'HTTP 400 (sapi.craigslist.org)' if delayed else None
                    for attempt in range(1 if delayed else 2):
                        observation['attempts'] += 1
                        self.record_discovery_query(f'country={country} area={area_id} host={host} path={path} attempt={observation["attempts"]} {query}')
                        try:
                            resp = await client.get(SAPI_URL, params={
                                'batch':f'{area_id}-0-360-0-0','cc':country,'lang':'en','query':query,'searchPath':path},
                                timeout=5 if delayed else 15)
                            observation['http'] = resp.status_code
                            if not delayed and not attempt and self._unsupported_search(resp):
                                unsupported[key] = (work_item, time.monotonic())
                                observation['initial_unsupported_400'] = True
                            if delayed or resp.status_code not in (403,408,500,502,503,504) or attempt:
                                break
                            first_failure = f'HTTP {resp.status_code} ({resp.request.url.host})'
                        except (httpx.TransportError,httpx.TimeoutException) as exc:
                            observation['error'] = type(exc).__name__
                            resp = None
                            observation.pop('http', None)
                            if attempt or delayed:
                                break
                            first_failure = ''
                        await asyncio.sleep(1)
                error = ''
                decoded = []
                try:
                    if resp is None or resp.status_code != 200:
                        raise ValueError('HTTP '+str(resp.status_code) if resp is not None else observation.get('error','transport'))
                    payload = resp.json()
                    data = payload.get('data') if isinstance(payload,dict) else None
                    if (not isinstance(data,dict) or 'items' not in data
                            or (data['items'] is not None and not isinstance(data['items'],list))
                            or (data['items'] and not isinstance(data.get('decode'),dict))):
                        raise ValueError('invalid Craigslist search response')
                    observation['raw_rows'] = len(data['items'] or [])
                    self.fetched += observation['raw_rows']
                    decoded = self._decode(data,host)
                    missing = observation['raw_rows'] - len(decoded)
                    if missing:
                        self.coverage_stats['undecoded_rows'] += missing
                        error = f'{missing} of {observation["raw_rows"]} result rows unreadable'
                    if payload.get('errors'):
                        error = 'Craigslist reported an error in the search response' + (f'; {error}' if error else '')
                    if first_failure is not None and not error:
                        if first_failure and first_failure in self.failures:
                            self.failures.remove(first_failure)
                        self.requests_recovered += 1
                        self.coverage_stats['search_recovered'] += 1
                except (ValueError,TypeError,AttributeError) as exc:
                    error = str(exc)
                observation['error'] = error
                if delayed:
                    observation['unsupported_retry'] = 'failed' if error else 'recovered'
                delay = retry_after_seconds(resp.headers.get('Retry-After')) if resp is not None and resp.status_code==429 else 3600
                for item in decoded:
                    item["discovery_path"] = path
                return decoded, ((area,query,path),error,delay)

            def save_completed(tasks):
                outcomes = []
                cards = []
                for task in tasks:
                    if not task.done() or task.cancelled():
                        continue  # stage_queries already retained the exact work.
                    if error := task.exception():
                        self.content_failures.append('Craigslist batch interrupted; unfinished queries retained')
                        log.warning('Craigslist batch item failed: %s',type(error).__name__)
                        continue
                    decoded,outcome = task.result()
                    if outcome is not None:
                        outcomes.append(outcome)
                    for item in decoded:
                        if item["id"] in seen_ids:
                            continue
                        title = item["title"]
                        # 'Electric violin with amp and pedals' names the violin
                        # beside other gear; only its description names the maker.
                        if (is_other_brand(title) or has_noise(title)) and not violin_in_bundle(title):
                            continue
                        # A full-text brand query can return 'ESTATE SALE' whose
                        # Zeta is only in its inventory, not in its title.
                        if (has_zeta_signal(title) or item["discovery_path"] == "sss"
                                or has_violin_word(title)):
                            # A generic music-category hit may have appeared earlier.
                            # Deduplicate only after a query qualifies the posting.
                            seen_ids.add(item["id"])
                            item["_discovery_priority"] = (0 if is_zeta_violin(title) else
                                1 if SALE_EVENT_RX.search(title) else 2)
                            cards.append(item)
                if cards:
                    from discovery_queue import DiscoveryQueue
                    with DiscoveryQueue(self.name) as queue:
                        queue.put(cards)
                    candidates.extend(cards)
                # Save candidate cards before acknowledging their completed searches.
                finish_queries(outcomes)

            async def run_batch(chunk, *, delayed=False):
                tasks = [asyncio.create_task(fetch(a, q, p, delayed=delayed)) for a, q, p in chunk]
                try:
                    await asyncio.gather(*tasks, return_exceptions=True)
                finally:
                    save_completed(tasks)

            for start in range(0, len(work), 200):
                await run_batch(work[start:start + 200])
            # Every original search is already attempted and checkpointed. Among due
            # failures, queue attempts include prior unsuccessful bonus retries: those
            # still awaiting their first extra chance rank ahead of repeated failures.
            now = time.time()
            def retry_order(key):
                saved = pending.get(key, {})
                due = bool(saved.get('attempts')) and saved.get('due', 0) <= now
                return (not due, saved.get('attempts', 0), saved.get('last_attempt', 0), key)

            already_retried = unsupported.keys() & self._unsupported_retried
            remaining = max(0, UNSUPPORTED_RETRY_LIMIT - len(self._unsupported_retried))
            selected = sorted(unsupported.keys() - already_retried, key=retry_order)[:remaining]
            if selected:
                ready = max(unsupported[key][1] for key in selected) + UNSUPPORTED_RETRY_DELAY
                await asyncio.sleep(max(0, ready - time.monotonic()))
                self._unsupported_retried.update(selected)
                await run_batch([unsupported[key][0] for key in selected], delayed=True)

            retry_stats = {'limit': UNSUPPORTED_RETRY_LIMIT, 'eligible': len(unsupported), 'attempted': len(selected),
                           'already_retried': len(already_retried), 'reserved_this_cycle': len(self._unsupported_retried),
                           'deferred_by_limit': len(unsupported) - len(already_retried) - len(selected),
                           'recovered': 0, 'failed': 0}
            self.coverage_stats['unsupported_400_retry'] = retry_stats
            for key, obs in observations.items():
                if not obs['attempts']:
                    continue  # existing 429 cooldown is already counted as deferred
                region = self.coverage_stats['search_regions'].setdefault(
                    obs['country'], {'attempted':0, 'valid':0, 'failed':0, 'deferred':0})
                region['attempted'] += 1
                error = obs.get('error', 'unfinished Craigslist search')
                outcome = 'failed' if error else 'valid'
                self.coverage_stats['search_' + outcome] += 1
                region[outcome] += 1
                if obs.get('initial_unsupported_400'):
                    state = obs.get('unsupported_retry', 'already_retried' if key in already_retried else 'deferred_by_limit')
                    metric = 'unsupported_400_' + state
                    region[metric] = region.get(metric, 0) + 1
                    if state in ('recovered', 'failed'):
                        retry_stats[state] += 1
                if error:
                    self.coverage_stats['failed_searches'].append(obs)
                    self.content_failures.append(f'Craigslist {obs["host"]} {obs["path"]}: {error}; exact query retained')
                    log.warning('Craigslist %s %r failed (%s); exact query retained', obs['host'], obs['query'], error)
            self.coverage_stats['search_pending'] = pending_count()
            log.info('Craigslist coverage: planned=%s valid=%s failed=%s recovered=%s pending=%s regions=%s unsupported400=%s',
                     len(areas)*len(queries),self.coverage_stats['search_valid'],self.coverage_stats['search_failed'],
                     self.coverage_stats['search_recovered'],self.coverage_stats['search_pending'],
                     self.coverage_stats['search_regions'], retry_stats)

            # Proven title signals first, then estate inventory and unbranded
            # violins. The cap also applies to strong titles, not just the tail.
            candidates.sort(key=lambda x: x.get("date_posted", ""), reverse=True)
            candidates.sort(key=lambda x: 0 if is_zeta_violin(x["title"]) else
                            1 if SALE_EVENT_RX.search(x["title"]) else
                            2 if has_violin_word(x["title"]) else 3)
            to_enrich, deferred = stage(self.name, candidates, MAX_ENRICH)
            self.coverage_stats["detail_deferred"] = deferred
            self.coverage_stats["areas"] = len(areas)
            self.coverage_stats["candidates"] = len(candidates)
            log.info(f"Craigslist: {len(candidates)} candidates; fetching {len(to_enrich)} pages; "
                     f"{self.coverage_stats['detail_deferred']} deferred by detail cap")
            enrich_sem = asyncio.Semaphore(8)

            async def enrich(item: dict) -> bool:
                async with enrich_sem:
                    return await self._enrich(client, item)

            verified = await asyncio.gather(*[enrich(item) for item in to_enrich], return_exceptions=True)

            for item, success in zip(to_enrich, verified):
                # An unavailable detail page is retried, even when it disappears
                # from tomorrow's search. The 10h refresh keeps the normal
                # twice-daily recheck, including unchanged index snippets.
                complete(self.name, item, 10 * 3600 if success is True else 3600)
                if success is not True:
                    if isinstance(success, BaseException):
                        log.warning("Craigslist detail failed for %s: %s", item["url"], type(success).__name__)
                    continue
                text = f"{item['title']} {item.get('description', '')}"
                reason = classify(item)
                if reason:
                    log.info("Craigslist detail %s withheld: %s (%s)", item["url"], reason, item["title"][:100])
                    continue
                if item["price"] != "N/A" and not self._price_in_range(item["price"]):
                    continue
                if not self._year_in_range(text):
                    continue
                item["relevance_score"] = self._relevance_score(item["title"], item.get("description", ""))
                log.info("Craigslist detail %s eligible (%s)", item["url"], item["title"][:100])
                results.append(item)

        log.info(f"Craigslist: {len(results)} listings found")
        return results

    def _decode(self, data: dict, host: str) -> list:
        """Turn sapi compact arrays into listing dicts (no filtering)."""
        out = []
        decode = data.get("decode")
        if not isinstance(decode, dict):
            return out
        min_posting_id = decode.get("minPostingId", 0) or 0
        min_posted = decode.get("minPostedDate", 0) or 0
        locations = decode.get("locations") or []
        descriptions = decode.get("locationDescriptions") or []

        for it in data.get("items", []) or []:
            if not isinstance(it, list) or len(it) < 5:
                continue
            title = it[-1] if isinstance(it[-1], str) else ""
            if not title or type(it[0]) is not int:
                continue
            posting_id = min_posting_id + it[0]
            token = slug = price = image = ""
            for x in it:
                if isinstance(x, list) and x:
                    if x[0] == 13 and len(x) > 1 and type(x[1]) in (str, int):
                        token = str(x[1])
                    elif x[0] == 6 and len(x) > 1 and type(x[1]) in (str, int):
                        slug = str(x[1])
                    elif x[0] == 10 and len(x) > 1:
                        price = str(x[1])
                    elif x[0] == 4 and len(x) > 1 and isinstance(x[1], str):
                        key = x[1].split(":", 1)[-1]
                        image = f"https://images.craigslist.org/{key}_600x450.jpg"
            if not price and len(it) > 3 and isinstance(it[3], (int, float)) and it[3]:
                price = f"${it[3]}"
            if not (token and slug):
                continue

            area_host, place = host, ""
            try:
                loc_idx, desc_idx = str(it[4]).split("~")[0].split(":")[:2]
                loc = locations[int(loc_idx)]
                if isinstance(loc, list) and len(loc) > 1:
                    area_host = str(loc[1])
                place = str(descriptions[int(desc_idx)]) if int(desc_idx) < len(descriptions) else ""
            except Exception:
                pass

            posted = ""
            if type(it[1]) is int and type(min_posted) is int and min_posted:
                try:
                    posted = datetime.fromtimestamp(min_posted + it[1], tz=timezone.utc).strftime("%Y-%m-%d")
                except (ValueError, OverflowError, OSError):
                    pass  # The optional date cannot invalidate this or its sibling postings.

            out.append({
                "id": self._make_id("craigslist", str(posting_id)),
                "platform": f"Craigslist ({area_host})",
                "title": title,
                "price": price or "N/A",
                "location": ", ".join(p for p in [place.title() if place else "", area_host] if p),
                "url": f"https://www.craigslist.org/view/d/{slug}/{token}",
                "description": "",
                "date_posted": posted,
                "image_url": image,
                "relevance_score": 1,
            })
        return out

    async def _enrich(self, client: httpx.AsyncClient, item: dict) -> bool:
        """Fetch the posting page for the full description and first image."""
        if not hasattr(self, "coverage_stats"):
            self.coverage_stats = {"detail_checked": 0, "detail_unverified": 0,
                                   "detail_dead": 0, "detail_deferred": 0}
        try:
            resp = await client.get(item["url"], headers={**HEADERS, "Accept": "text/html,*/*;q=0.8"})
            if resp.status_code != 200:
                self.coverage_stats['detail_dead' if self._missing_posting(resp) else 'detail_unverified'] += 1
                log.info("Craigslist detail %s withheld: HTTP %s", item["url"], resp.status_code)
                return False
            dead = looks_dead(resp.status_code, item["url"], str(resp.url), resp.text)
            if dead:
                self.coverage_stats["detail_dead"] += 1
                log.info("Craigslist detail %s withheld: %s", item["url"], dead)
                return False
            soup = BeautifulSoup(resp.text, "lxml")
            body = soup.select_one("#postingbody")
            if body is None:
                self.coverage_stats["detail_unverified"] += 1
                self.failures.append("Craigslist posting body missing")
                return False
            for junk in body.select(".print-information, .print-qrcode-container"):
                junk.decompose()
            text = body.get_text(" \n", strip=True).replace("QR Code Link to This Post", "").strip()
            if not text:
                self.coverage_stats["detail_unverified"] += 1
                self.failures.append("Craigslist posting body empty")
                return False
            item["description"] = text
            if SALE_EVENT_RX.search(item["title"]):
                sale_dates = self._sale_dates(soup)
                if not sale_dates:
                    self.coverage_stats["detail_unverified"] += 1
                    log.info("Craigslist detail %s withheld: sale dates unavailable", item["url"])
                    return False
                if max(sale_dates) < self._local_today(soup):
                    self.coverage_stats["detail_dead"] += 1
                    log.info("Craigslist detail %s withheld: estate/garage sale ended", item["url"])
                    return False
                item["sale_end"] = max(sale_dates).isoformat()
                item["estate_sale"] = True
            self.coverage_stats["detail_checked"] += 1
            item["verification"] = "live"
            if not item.get("image_url"):
                img = soup.select_one(".gallery img, .slide img, #thumbs img")
                if img and img.get("src"):
                    item["image_url"] = img["src"]
            return True
        except Exception as e:
            self.coverage_stats["detail_unverified"] += 1
            log.warning("Craigslist detail %s withheld: %s", item.get("url", ""), type(e).__name__)
            return False

    @staticmethod
    def _sale_dates(soup: BeautifulSoup) -> list[date]:
        """Advertised event dates, never the posting/publication timestamp."""
        dates = []
        for group in soup.select(".attrgroup"):
            text = group.get_text(" ", strip=True)
            if not re.match(r"(?:sale\s+)?dates?\s*:", text, re.I):
                continue
            for value in re.findall(r"\b20\d{2}-\d{2}-\d{2}\b", text):
                try:
                    dates.append(datetime.fromisoformat(value).date())
                except ValueError:
                    continue
        return dates

    @staticmethod
    def _local_today(soup: BeautifulSoup) -> date:
        """Posting timestamps carry the area's UTC offset, not Romania's date."""
        for tag in soup.select("time.date[datetime]"):
            try:
                posted = datetime.fromisoformat(tag["datetime"])
                if posted.tzinfo is not None:
                    return datetime.now(posted.tzinfo).date()
            except ValueError:
                continue
        return datetime.now(timezone.utc).date()

    async def _load_areas(self, client: httpx.AsyncClient) -> list:
        wanted = {c.strip().upper() for c in Config.CRAIGSLIST_COUNTRIES.split(",") if c.strip()}
        try:
            resp = await client.get(AREAS_URL)
            if resp.status_code != 200:
                log.warning('Craigslist area reference HTTP %s; checking saved complete list',resp.status_code)
                raise ValueError('reference HTTP '+str(resp.status_code))
            areas = []
            payload = resp.json()
            if not isinstance(payload,list):
                raise ValueError('invalid area reference')
            for a in payload:
                if not isinstance(a,dict):
                    raise ValueError('invalid area row')
                country = str(a.get("Country", "")).upper()
                if wanted and country not in wanted:
                    continue
                if a.get("AreaID") and a.get("Hostname"):
                    if (type(a['AreaID']) not in (int,str) or not str(a['AreaID']).isdigit()
                            or int(a['AreaID'])<=0 or not re.fullmatch(r'[a-z0-9-]+',str(a['Hostname']))):
                        raise ValueError('invalid area identity')
                    areas.append((int(a["AreaID"]), str(a["Hostname"]), country))
            if not areas:
                raise ValueError('no requested areas in reference')
            write('craigslist:areas:'+','.join(sorted(wanted)),areas)
            return areas
        except Exception as e:
            log.warning('Craigslist area reference unresolved (%s); checking saved complete list',type(e).__name__)
            cached = read('craigslist:areas:'+','.join(sorted(wanted)),[])
            if cached:
                self.content_failures.append('area reference unavailable; last validated complete region list used')
                return [tuple(a) for a in cached]
            self.content_failures.append('area reference unavailable; limited static regions only')
            return [a for a in STATIC_AREAS if not wanted or a[2] in wanted]
