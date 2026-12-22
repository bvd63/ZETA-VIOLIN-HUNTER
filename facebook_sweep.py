"""Additional US/Canadian Marketplace discovery. Public-index and native observations stay separate."""
import asyncio
import csv
from collections import defaultdict, namedtuple
from datetime import datetime, timezone
from functools import lru_cache
import json
import logging
import math
from pathlib import Path
import time
import uuid

import httpx
from config import Config
from discovery_queue import DiscoveryQueue
from facebook_discovery import item_id, seed_detail_candidates
from facebook_regions import marketplace_search_url
from keywords import ROTATING_MODEL_CODES, STRING_VARIANTS
from provider_state import claim_window, read, write

log = logging.getLogger(__name__)
PHASE = 'north_america'
NS = 'search:Facebook North America'
CITY = namedtuple('City', 'country region name slug')
# Ordered by evidence: recent Zeta sales in MT/KY, then documented fiddle communities.
# References and the source of the public locality identifiers are in docs/apify-facebook.md.
FOCUS = ('billings-mt', 'bowling-green-ky', 'billings-mt', 'bowling-green-ky', 'gatineau-qc', 'sydney-ns', 'ottawa', 'nashville', 'flint-mi', 'oakland')
ALIASES = tuple(dict.fromkeys(('JV5', 'Jazz Fusion', 'JLP', 'JV45', 'Jean Luc Ponty', 'Zeta', 'Zetta',
          'Zeta sunburst', 'Jazz Standard', 'Zeta fiddle', 'Zeta violon', 'Zeta electric violin',
          *ROTATING_MODEL_CODES, *('Zeta '+variant for variant in STRING_VARIANTS))))
BATCH = 6  # Five broad geographic slots and one evidence-weighted revisit.
RESULTS_PER_URL = 4
CAP_PER_BATCH = 0.30  # 12 URLs x 4 cards at the published free-plan rate.
INTERVAL_MINUTES = 3


@lru_cache(maxsize=1)
def catalogue():
    regions = defaultdict(list)
    by_slug = {}
    with Path(__file__).with_name('data').joinpath('facebook_north_america.csv').open(encoding='utf-8') as f:
        reader = csv.reader(f)
        next(reader)
        for country, region, name, slug in reader:
            city = CITY(country, region, name, slug)
            regions[country, region].append(city)
            by_slug[slug] = city
    # Visit a first city in every jurisdiction before the second cities.
    # Interleave the countries so Canadian territories aren't at the end of a US pass.
    us = sorted(k for k in regions if k[0] == 'US')
    ca = sorted(k for k in regions if k[0] == 'CA')
    order = []
    for i, key in enumerate(us):
        order.append(key)
        if i % 4 == 0 and i//4 < len(ca):
            order.append(ca[i//4])
    cities = [regions[key][i] for i in range(max(map(len, regions.values())))
              for key in order if i < len(regions[key])]
    return cities, by_slug


def batch(number):
    cities, by_slug = catalogue()
    slots = []
    for index in range(number*(BATCH-1), (number+1)*(BATCH-1)):
        lap, position = divmod(index, len(cities))
        slots.append((cities[position], ALIASES[(position+lap) % len(ALIASES)]))
    focus = by_slug[FOCUS[number % len(FOCUS)]]
    slots.append((focus, ALIASES[(number//len(FOCUS)) % len(ALIASES)]))
    return {marketplace_search_url(city.slug, term):city for city, alias in slots for term in (('Zeta violon' if city.country=='CA' and city.region=='QC' else 'Zeta violin'), alias)}


def tables(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS facebook_sweep_targets (
        channel TEXT, url TEXT, country TEXT, region TEXT, city TEXT, attempted REAL,
        returned REAL, item_count INTEGER, locations TEXT, outcome TEXT,
        PRIMARY KEY(channel,url))''')
    conn.execute("""CREATE TABLE IF NOT EXISTS facebook_sweep_receipts (
        reservation TEXT PRIMARY KEY, batch INTEGER, result TEXT)""")


def mark(conn, channel, url, city, stamp):
    conn.execute('''INSERT INTO facebook_sweep_targets VALUES (?,?,?,?,?,?,NULL,NULL,NULL,'requested')
        ON CONFLICT(channel,url) DO UPDATE SET attempted=excluded.attempted, outcome='requested'
        WHERE excluded.attempted>=facebook_sweep_targets.attempted''',
        (channel, url, city.country, city.region, city.name, stamp))


def pilot_capacity(conn, account, now):
    """Use the verified billing cycle for an explicitly funded, one-time pilot."""
    try:
        start = datetime.fromisoformat(account['usage_cycle']['startAt'].replace('Z','+00:00'))
        checked = account['checked']
        end = datetime.fromisoformat(account['usage_cycle']['endAt'].replace('Z','+00:00'))
        if (start.tzinfo is None or end.tzinfo is None or not start.timestamp() <= checked <= now < end.timestamp()
                or (end-start).total_seconds() > 32*86400 or now-checked >= 12*3600):
            return 0
        ceiling, usage = account['account_usage_ceiling_usd'], account['usage_usd']
        if any(type(x) not in (int,float) or not math.isfinite(x) or x < 0 for x in (ceiling,usage)):
            return 0
    except (ValueError, KeyError, TypeError, AttributeError):
        return 0
    # A previous-cycle reservation is still kept in the full ledger. Include
    # a seven-day overlap for delayed settlement and newly posted monetary events
    # of ANY age. Confirmed costs preceding the meter are already in its usage.
    micro = conn.execute("""SELECT coalesce(sum(coalesce(c.cost,j.cap)),0) FROM apify_jobs j
        LEFT JOIN apify_verified_costs c ON c.run_id=j.run_id
        LEFT JOIN apify_cost_changes d ON d.run_id=j.run_id
        WHERE j.created>=? OR (c.run_id IS NULL AND j.created>=?)
        OR (c.run_id IS NOT NULL AND coalesce(d.changed,c.checked,?)>=?)""",
        (checked, start.timestamp()-7*86400, checked, checked)).fetchone()[0]
    # Scheduled Facebook work keeps its share until the cycle ends. A three-day
    # reserve let the December 5 pilot spend USD 3.53 in one day; the account
    # ceiling then stopped every scheduled search from December 15 to January 4.
    daily = Config.RUNS_PER_DAY * (Config.APIFY_DISCOVERY_CAP_USD + Config.APIFY_DETAILS_CAP_USD
                                   + (Config.APIFY_REGIONAL_CAP_USD if Config.APIFY_REGIONAL_ENABLED else 0))
    if Config.APIFY_LEBONCOIN_ENABLED:
        from scrapers.apify_leboncoin import CAP as leboncoin_cap
        daily += Config.RUNS_PER_DAY * leboncoin_cap
    return ceiling - usage - micro/1_000_000 - math.ceil((end.timestamp()-now)/86400)*daily


def reserve_batch(conn, targets, cursor, now, report=None):
    from resource_monitor import apify_auxiliary_capacity
    # Respect real account credit and existing provider reservations. Interrupted
    # POSTs keep their reservation; absent IDs never cause an immediate retry.
    conn.execute('BEGIN IMMEDIATE')
    row = conn.execute("SELECT value FROM apify_state WHERE key='north_america_cursor'").fetchone()
    if (int(row[0]) if row else 0) != cursor:
        return None, 'another worker advanced'
    if conn.execute("SELECT 1 FROM apify_jobs WHERE phase=? AND done=0 AND (run_id IS NOT NULL OR created>?)",
                    (PHASE, now-3600)).fetchone():
        return None, 'previous run pending'
    account = {}
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='provider_state'").fetchone():
        raw = conn.execute("SELECT value FROM provider_state WHERE key='apify:account'").fetchone()
        if raw:
            account = json.loads(raw[0])
    capacity = apify_auxiliary_capacity(conn, account)
    if 'account_headroom_usd' not in capacity:
        return None, 'account credit unverified'
    # Existing calendar allocation belongs to the original jobs. Extra work uses
    # only verified included credit above their remaining account-cycle reserve.
    from apify_costs import spent_micro
    period = datetime.fromtimestamp(now, timezone.utc).strftime('%Y-%m')
    other_caps = ((Config.APIFY_REGIONAL_MONTHLY_LIMIT_USD if Config.APIFY_REGIONAL_ENABLED else 0, 'regional'),
                  (Config.APIFY_LEBONCOIN_MONTHLY_LIMIT_USD if Config.APIFY_LEBONCOIN_ENABLED else 0, 'leboncoin'))
    other_protected = sum(max(0, cap - spent_micro(conn, period, phase)/1_000_000) for cap, phase in other_caps)
    included_room = capacity['account_headroom_usd'] - other_protected
    if report is not None:
        report.update(included_usd=account.get('included_monthly_usd'), metered_usd=account.get('usage_usd'),
                      included_surplus_after_reserves_usd=round(included_room, 4), batch_max_usd=CAP_PER_BATCH)
    if included_room < CAP_PER_BATCH:
        # Only an explicit operator allowance can extend beyond included credit.
        # The account ceiling bounds what a request may use; it never grants spending by itself.
        allowance = Config.FACEBOOK_NORTH_AMERICA_EXTRA_USD
        ceiling = account.get('account_usage_ceiling_usd')
        pilot = Config.FACEBOOK_NORTH_AMERICA_PILOT_USD
        # The first 13 batches include one centre in each jurisdiction. Advancing
        # the same durable cursor at reservation time also spends that pilot slot
        # when the response to a paid POST is lost. No calendar reset renews it.
        pilot_slot = (math.isfinite(pilot) and cursor < 13 and
                      (cursor+1)*round(CAP_PER_BATCH*1_000_000) <= round(max(0, min(pilot, 3.90))*1_000_000))
        if (not pilot_slot and (not math.isfinite(allowance) or allowance <= 0)
                or type(ceiling) not in (int, float) or not math.isfinite(ceiling)):
            return None, 'insufficient verified surplus'
        ceiling_room = included_room + ceiling - account['included_monthly_usd']
        reserved = conn.execute('''SELECT coalesce(sum(coalesce(c.cost,j.cap)),0) FROM apify_jobs j
            LEFT JOIN apify_verified_costs c ON c.run_id=j.run_id
            WHERE phase=? AND created>=?''', (PHASE, now-31*86400)).fetchone()[0]
        if pilot_slot:
            ceiling_room = pilot_capacity(conn, account, now)
            if report is not None:
                report.update(pilot_usable_usd=round(ceiling_room,4), account_ceiling_usd=ceiling)
        if ceiling_room < CAP_PER_BATCH or not pilot_slot and allowance - reserved/1_000_000 < CAP_PER_BATCH:
            return None, 'national allowance or provider ceiling reached'
    rid = uuid.uuid4().hex
    conn.execute('INSERT INTO apify_jobs (id,phase,created,cap,period) VALUES (?,?,?,?,?)',
                 (rid, PHASE, now, round(CAP_PER_BATCH*1_000_000), period))
    conn.execute('INSERT INTO facebook_sweep_receipts(reservation,batch) VALUES (?,?)',(rid,cursor))
    conn.executemany('INSERT INTO apify_batch_targets VALUES (?,?)', [(rid, url) for url in targets])
    for url, city in targets.items():
        mark(conn, 'native', url, city, now)
    conn.execute("INSERT OR REPLACE INTO apify_state VALUES ('north_america_cursor',?)",(str(cursor+1),))
    conn.commit()
    return rid, ''


def native_identity(candidate, detail, now):
    from filters import classify, has_primary_identity
    from scrapers.apify_facebook import available, unavailable
    stamp = candidate.get('apify_observed_since')
    identifier = item_id(candidate.get('url'))
    if (not identifier or candidate.get('provider') != 'apify' or type(stamp) not in (int,float)
            or not now-Config.APIFY_DETAIL_TTL_HOURS*3600 <= stamp <= now or not available(candidate)
            or classify(candidate) or not has_primary_identity(candidate)):
        return False
    if detail and (item_id(detail.get('url')) != identifier or unavailable(detail)
                   or classify(detail) in ('noise','other_brand','intent','new_stock')):
        return False
    return True


def card_candidate(item, detail, now):
    candidate = {**item, 'source':'search', '_query_identity_unverified':True, '_facebook_unverified_details':True}
    if native_identity(item, detail, now):
        from keywords import is_low_interest
        candidate.update(_query_identity_unverified=False, _direct_item_candidate=True, _discovery_priority=2 if is_low_interest(item) else 0,
                         _national_native_identity_at=item['apify_observed_since'])
    return candidate


def refresh_card_for_verification(listing, conn):
    """Use only the current, ID-bound native card to establish instrument identity."""
    identifier = item_id(listing.get('url'))
    if not identifier:
        return
    url = f'https://www.facebook.com/marketplace/item/{identifier}/'
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='apify_items'").fetchone():
        return
    row = conn.execute('SELECT candidate,details FROM apify_items WHERE url=?',(url,)).fetchone()
    if row:
        item, detail = json.loads(row[0]), json.loads(row[1]) if row[1] else {}
        if item.get('url') == url and native_identity(item, detail, time.time()):
            listing.update(card_candidate(item, detail, time.time()))
            return
    listing['_query_identity_unverified'] = True
    listing.pop('_national_native_identity_at',None)


def recover_previously_unverified_cards():
    """Revisit eligible pilot cards held under the previous identity rule, once."""
    from provider_state import store
    key = 'fb:sweep:native-identity-recovery:1'
    if read(key,False):
        return
    now = time.time()
    with store() as conn:
        conn.execute('BEGIN IMMEDIATE')
        if conn.execute('SELECT 1 FROM provider_state WHERE key=?',(key,)).fetchone():
            return
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if {'apify_items','discovery_queue'} <= names:
            rows = conn.execute("""SELECT q.key,i.candidate,i.details FROM discovery_queue q JOIN apify_items i
                ON i.url=json_extract(q.payload,'$.url') WHERE q.namespace=?
                AND json_extract(q.payload,'$._query_identity_unverified')=1
                AND json_extract(i.candidate,'$.apify_observed_since')>=?""",(NS,now-Config.APIFY_DETAIL_TTL_HOURS*3600)).fetchall()
            for queue_key, raw, detail in rows:
                item = json.loads(raw)
                candidate = card_candidate(item, json.loads(detail) if detail else {}, now)
                if candidate.get('_national_native_identity_at'):
                    conn.execute('UPDATE discovery_queue SET payload=?,priority=?,next_attempt=min(next_attempt,?) WHERE namespace=? AND key=?',
                                 (json.dumps(candidate),candidate['_discovery_priority'],now,NS,queue_key))
        conn.execute('INSERT INTO provider_state VALUES (?,?)',(key,'true'))
        conn.commit()


def consume_native(conn, reservation, observed, report, outcome):
    # The stock writes, queue, evidence and done flag commit together in _consume.
    for url, stats in report['targets'].items():
        conn.execute('''UPDATE facebook_sweep_targets SET returned=?, item_count=?, locations=?, outcome=?
            WHERE channel='native' AND url=? AND attempted=(SELECT created FROM apify_jobs WHERE id=?)''',
            (time.time(), stats['unique_items'], json.dumps(stats['states']),
             outcome if outcome!='dataset_read' or stats['item_rows'] else 'no_attributed_items', url, reservation))
    targets = report['targets']
    states = sorted({state for stats in targets.values() for state in stats['states']})
    receipt = {'run_id':report['run_id'], 'outcome':outcome, 'targets':len(targets),
               'targets_with_items':sum(bool(stats['unique_items']) for stats in targets.values()),
               'targets_with_seller_state':sum(bool(stats['states']) for stats in targets.values()),
               'seller_states':states, 'unattributed_item_rows':report['unattributed_items'],
               'raw_rows':report['raw_rows'], 'retained_distinct_items':len(observed)}
    conn.execute('UPDATE facebook_sweep_receipts SET result=? WHERE reservation=?',(json.dumps(receipt),reservation))
    from scrapers.apify_facebook import unavailable
    candidates = []
    for url in observed:
        row = conn.execute('SELECT candidate,details FROM apify_items WHERE url=?',(url,)).fetchone()
        if not row:
            continue
        item = json.loads(row[0])
        if unavailable(item) or row[1] and unavailable(json.loads(row[1])):
            continue
        candidates.append(card_candidate(item, json.loads(row[1]) if row[1] else {}, time.time()))
    DiscoveryQueue.ensure_schema(conn)
    DiscoveryQueue.stage(conn, NS, candidates)
    row = conn.execute('SELECT batch FROM facebook_sweep_receipts WHERE reservation=?',(reservation,)).fetchone()
    return dict(receipt, batch=row[0] if row else None, queued=len(candidates))


async def native_tick():
    from apify_auth import check_access
    from scrapers.apify_facebook import ApifyFacebookScraper, store
    scraper = ApifyFacebookScraper()
    if not scraper.is_configured():
        return {'state':'not_configured'}
    scraper.reset_health()
    scraper._geography = []
    with store() as conn:
        tables(conn)
        pending = conn.execute('SELECT id,run_id FROM apify_jobs WHERE phase=? AND done=0 AND run_id IS NOT NULL ORDER BY created LIMIT 1', (PHASE,)).fetchone()
        row = conn.execute("SELECT value FROM apify_state WHERE key='north_america_cursor'").fetchone()
        cursor = int(row[0]) if row else 0
    async with scraper.make_client(timeout=30, follow_redirects=False, headers={'Authorization':'Bearer '+Config.APIFY_TOKEN}) as client:
        if not await check_access(client):
            return {'state':'authentication unavailable'}
        if pending:
            rid, run = pending
            try:
                rows = await scraper.read_run(client,run)
            except RuntimeError as exc:
                if str(exc) not in ('Apify HTTP 404','Apify HTTP 410'):
                    raise
                scraper._consume(rid,PHASE,[],resumed=True,expired=True)
                return {'state':'dataset expired'}
        else:
            targets = batch(cursor)
            funding = {}
            with store() as conn:
                rid, why = reserve_batch(conn,targets,cursor,time.time(),funding)
            if not rid:
                return {'state':why, 'next_batch':cursor, **funding}
            rid, rows = await scraper._start(client, PHASE, [{'url':url} for url in targets], CAP_PER_BATCH, reservation=rid)
        scraper._consume(rid,PHASE,rows,resumed=bool(pending))
        return {'state':'partial' if scraper.failures else 'dataset_read','raw':len(rows),
                'attributed_item_target_pairs':sum(s['unique_items'] for s in scraper._geography[-1]['targets'].values())}


def index_query(city, sweep):
    # Keep words local to the item; the requested locality is never attributed to a seller.
    signals = ('Zeta OR Zetta OR JV5 OR JV45 OR JLP OR "Jazz Fusion"',
               '"Jean Luc Ponty" OR Strados OR JV44 OR JLP5 OR "Zeta violin" OR "Zeta violon"')
    area = '"'+city.name+'" ' + city.region
    if city.slug == 'bowling-green-ky':
        area = '("Bowling Green" OR Owensboro) Kentucky'
    return f'site:facebook.com/marketplace/item/ ({signals[sweep%len(signals)]}) {area}'


async def brave_index(client, city, query, language):
    from html import unescape
    from offer_verifier import index_card_negative
    from search_budget import reserve_request
    from scrapers.brave import BRAVE_API

    if not Config.BRAVE_API_KEY or float(read('fb:sweep:brave:retry', 0)) > time.time():
        raise ValueError('unavailable or in cooldown')
    if not reserve_request('brave', Config.BRAVE_MONTHLY_QUOTA, manual=True, national=True):
        raise ValueError('scheduled capacity or national allowance')
    response = await client.get(BRAVE_API, headers={'X-Subscription-Token':Config.BRAVE_API_KEY, 'Accept':'application/json'},
                                params={'q':query, 'count':20, 'country':city.country,'search_lang':language,
                                        'spellcheck':'false', 'text_decorations':'false'})
    if response.status_code != 200:
        from http_limits import retry_after_seconds
        delay = retry_after_seconds(response.headers.get('Retry-After','')) if response.status_code == 429 else 3600
        write('fb:sweep:brave:retry', time.time()+delay)
        raise ValueError('HTTP '+str(response.status_code))
    data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get('query'), dict) or data['query'].get('original') != query:
        raise ValueError('query mismatch')
    web = data.get('web')
    values = web.get('results') if isinstance(web, dict) else None
    if not isinstance(values,list):
        raise ValueError('web results missing')
    rows = []
    for value in values:
        if not isinstance(value,dict) or not item_id(value.get('url')) or not isinstance(value.get('title'),str):
            continue
        description = unescape(str(value.get('description') or ''))
        rows.append({'url':value['url'], 'title':unescape(value['title']), 'description':description,
                     **index_card_negative(value['url'], description)})
    return rows, len(values), 'brave'


async def index_attempt(client, city, query):
    from http_limits import retry_after_seconds
    from scrapers.duckduckgo import SEARCH_URL, parse_results
    from scrapers.serper import API, parse_response, payload
    from scrapers.facebook_international import reserve_region

    now = time.time()
    language = 'fr' if city.country == 'CA' and city.region == 'QC' else 'en'
    failures = []
    if float(read('fb:sweep:ddg:retry', 0)) <= now:
        try:
            response = await client.post(SEARCH_URL, data={'q': query, 'kl': city.country.lower() + '-' + language})
            response.raise_for_status()
            if response.status_code != 200:
                raise ValueError(f'HTTP {response.status_code}')
            rows, raw = parse_results(response.text, query)
            return rows, raw, 'duckduckgo'
        except (httpx.HTTPError, ValueError) as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            reason = 'HTTP ' + str(status) if status else str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            delay = 6*3600
            if status == 429:
                delay = max(delay, retry_after_seconds(exc.response.headers.get('Retry-After','')))
            write('fb:sweep:ddg:retry', now + delay)
            failures.append('DuckDuckGo ' + reason)
    else:
        failures.append('DuckDuckGo cooldown')
    if not Config.SERPER_API_KEY or max(float(read('serper:retry_after',0)), float(read('fb:sweep:serper:retry',0))) > now:
        failures.append('Serper unavailable or in cooldown')
    else:
        refusal = {}
        if reserve_region(national=True, report=refusal):
            try:
                response = await client.post(API, headers={'X-API-KEY': Config.SERPER_API_KEY},
                    json=payload(query, {'gl':city.country.lower(), 'hl':language}))
                response.raise_for_status()
                rows, raw = parse_response(response.json(), query)
                return rows, raw, 'serper'
            except (httpx.HTTPError, ValueError) as exc:
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                reason = 'HTTP ' + str(status) if status else type(exc).__name__
                delay = max(3600,retry_after_seconds(response.headers.get('Retry-After',''))) if status == 429 else 3600
                write('fb:sweep:serper:retry', now + delay)
                failures.append('Serper ' + reason)
        else:
            failures.append('Serper ' + refusal.get('reason','capacity'))
    try:
        return await brave_index(client, city, query, language)
    except httpx.HTTPError as exc:
        failures.append('Brave ' + type(exc).__name__)
    except ValueError as exc:
        failures.append('Brave ' + str(exc)[:65])
    raise RuntimeError(', '.join(failures))


async def index_tick():
    from provider_state import store
    from scrapers.base import BaseScraper, BROWSER_HEADERS
    number = int(read('fb:sweep:index:cursor', 0))
    offset = int(read('fb:sweep:index:offset', 0))
    _, by_slug = catalogue()
    focus = by_slug[FOCUS[number % len(FOCUS)]]
    cities = list(dict.fromkeys([focus, *batch(number).values()]))
    async with httpx.AsyncClient(timeout=12, headers=BROWSER_HEADERS, follow_redirects=False) as client:
        for i in range(offset, len(cities)):
            city = cities[i]
            q = index_query(city, number*(BATCH-1)//len(catalogue()[0]))
            now = time.time()
            try:
                rows, raw, engine = await index_attempt(client, city, q)
            except RuntimeError as exc:
                return {'state':'deferred', 'reason':str(exc), 'city':city.name, 'batch':number, 'offset':i,
                        'completed_this_tick':i-offset}
            items = [{**r,'id':BaseScraper()._make_id('facebook_marketplace', item_id(r['url'])), 'source':'search',
                      'platform':'Facebook Marketplace','_query_identity_unverified':True} for r in rows if item_id(r['url'])]
            from offer_verifier import remember_indexed_closed
            for item in items:
                remember_indexed_closed(item)
            with store() as conn:
                tables(conn)
                DiscoveryQueue.ensure_schema(conn)
                conn.execute('BEGIN IMMEDIATE')
                mark(conn,engine,q,city,now)
                DiscoveryQueue.stage(conn, NS, items)
                conn.execute("""UPDATE facebook_sweep_targets SET returned=?,item_count=?,outcome='index_read'
                            WHERE channel=? AND url=?""",(time.time(),len({item_id(r['url']) for r in items}),engine,q))
                more = i+1 < len(cities)
                conn.executemany('INSERT OR REPLACE INTO provider_state VALUES (?,?)', (
                    ('fb:sweep:index:cursor', str(number if more else number+1)),
                    ('fb:sweep:index:offset', str(i+1 if more else 0))))
                conn.commit()
            seed_detail_candidates(items)
            log.info('Facebook North America index %s %s-%s %s raw=%d item_links=%d',engine,city.country,city.region,city.name,raw,len(items))
            if i+1 < len(cities):
                await asyncio.sleep(1)
    return {'state':'index_read', 'batch':number, 'cities':len(cities)-offset}


def pilot_open():
    if Config.FACEBOOK_NORTH_AMERICA_PILOT_USD <= 0:
        return False
    from scrapers.apify_facebook import store
    with store() as conn:
        row = conn.execute("SELECT value FROM apify_state WHERE key='north_america_cursor'").fetchone()
        return int(row[0]) < 13 if row else True


async def tick():
    if not Config.FACEBOOK_NORTH_AMERICA_ENABLED:
        return
    async def run(channel, fn):
        try:
            result = await fn()
        except Exception as exc:
            reason = str(exc) if isinstance(exc,RuntimeError) and str(exc).startswith('Apify HTTP ') else type(exc).__name__
            result = {'state':'unavailable','reason':reason}
        write('fb:sweep:'+channel+':health', {**result,'at':time.time()})
        log.info('Facebook North America %s: %s', channel, result)
    native_interval = 45 if pilot_open() else INTERVAL_MINUTES*60-15
    work = []
    if claim_window('fb:sweep:native:lease', native_interval):
        work.append(run('native',native_tick))
    if claim_window('fb:sweep:index:lease', INTERVAL_MINUTES*60-15):
        work.append(run('index',index_tick))
    await asyncio.gather(*work)


def coverage():
    from provider_state import store
    cities, _ = catalogue()
    with store() as conn:
        tables(conn)
        rows = conn.execute('''SELECT channel,country,region,max(attempted),max(returned),
            count(DISTINCT city),count(DISTINCT CASE WHEN item_count>0 AND returned>=attempted THEN city END)
            FROM facebook_sweep_targets GROUP BY channel,country,region ORDER BY channel,country,region''').fetchall()
    return {'localities':len(cities),'jurisdictions':len({(c.country,c.region) for c in cities}),
            'native':read('fb:sweep:native:health',{}),'index':read('fb:sweep:index:health',{}),
            'planned_by_region':dict(sorted((f'{cc}-{rr}',sum(c.country==cc and c.region==rr for c in cities)) for cc,rr in {(c.country,c.region) for c in cities})),
            'regions':[dict(zip(('channel','country','region','last_attempt','last_result','requested_cities',
                                 'cities_with_attributed_items'),r)) for r in rows]}
