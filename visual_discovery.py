"""Independent, rotating brandless discovery and primary Reverb reopen checks."""
import asyncio
import logging
import re
import time
from urllib.parse import urlsplit

import httpx
from config import Config
from discovery_queue import DiscoveryQueue
from filters import classify
from keywords import MODEL_CODES, MODEL_NAMES, SUPPLEMENTAL_MODEL_CODES
from provider_state import read, write, store
from visual_queries import round_number, term
from visual_search import stage_cards

log = logging.getLogger(__name__)


def targets():
    from scrapers.search_reserves import GROUPS
    from scrapers.shopify_dealers import STORES
    first = ['facebook.com/marketplace/item','leboncoin.fr','kleinanzeigen.de','kijiji.ca','ebay.ca',
             'willhaben.at','gumtree.com','facebook.com/marketplace/item','reverb.com','ebay.com',
             '2dehands.be','blocket.se','finn.no','dba.dk','tori.fi','olx.pl','olx.pt','olx.ua','olx.bg',
             'shopgoodwill.com','ebay.co.uk','ebay.de','ebay.fr','ebay.es','ebay.it']
    paths = first + [urlsplit(entry[1]).hostname.removeprefix('www.') for entry in STORES]
    for group in GROUPS:
        paths.extend(re.findall(r'site:([^ )]+)',group))
    return list(dict.fromkeys('facebook.com/marketplace/item' if path.startswith('facebook.com') else path for path in paths))


def index_target(slot):
    if slot % 5 == 0:
        from facebook_regions import regional_entry
        region = regional_entry(slot//5)
        loc = region['city'] + ' ' + region['country']
        query = term(region['language'],(slot//5)//12)
        return 'facebook.com/marketplace/item','site:facebook.com/marketplace/item/ '+query+' '+loc
    paths = targets()
    site_slot = slot-slot//5-1
    path = paths[site_slot % len(paths)]
    cycle = site_slot // len(paths)
    if path.startswith('facebook.') or path == 'kijiji.ca':
        languages = ('en','fr','de','es') if path.startswith('facebook.') else ('en','fr')
        language = languages[cycle % len(languages)]
    else:
        language = next((lang for suffix,lang in [('.de','de'),('.at','de'),('.fr','fr'),('.es','es'),
            ('.nl','nl'),('.be','nl'),('.it','it'),('.pl','pl'),('.jp','ja'),('.kr','ko'),('.no','no'),
            ('.fi','fi'),('.se','sv'),('.dk','da'),('.pt','pt'),('.ua','uk'),('.bg','bg')]
            if path.split('/')[0].endswith(suffix)), 'en')
    return path, 'site:'+path+' '+term(language,cycle)


def in_scope(url,path):
    parts=urlsplit(url)
    domain,_,prefix=path.partition('/')
    host=parts.hostname or ''
    return (host == domain or host.endswith('.'+domain)) and (not prefix or parts.path.startswith('/'+prefix+'/'))


def index_slot(slot):
    with store() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS visual_index_backlog (
            slot INTEGER PRIMARY KEY, due REAL NOT NULL)""")
        conn.commit()
        if slot%4==3:
            row=conn.execute('SELECT slot FROM visual_index_backlog WHERE due<=? ORDER BY due LIMIT 1',
                             (time.time(),)).fetchone()
            if row:
                return row[0]
    key='visual:index:next_target'
    target=int(read(key,slot))
    write(key,target+1)
    return target


def index_outcome(slot,success):
    with store() as conn:
        if success:
            conn.execute('DELETE FROM visual_index_backlog WHERE slot=?',(slot,))
        else:
            conn.execute('INSERT OR REPLACE INTO visual_index_backlog VALUES (?,?)',(slot,time.time()+3600))
        conn.commit()


async def spare_tavily(query,path,http,status):
    from scrapers.search_reserves import TavilyScraper
    from provider_state import reserve_work
    from http_limits import retry_after_seconds
    from offer_verifier import public_url,index_card_negative
    search=TavilyScraper()
    if not search.is_configured() or read('tavily:retry_after',0)>time.time():
        status['tavily']='unavailable'
        return None
    scheduled=(Config.TAVILY_QUERIES_PER_RUN+len(search.extra_queries(0)))*Config.RUNS_PER_DAY*31
    if not reserve_work('tavily',1,search.rolling_limit(),search.daily_limit,scheduled,auxiliary=True,
                        counters=(('tavily:visual',1,8,2),)):
        status['tavily']='scheduled capacity protected'
        return None
    host=path.partition('/')[0]
    response=await http.post(search.api,headers=search.headers(),json=search.payload(query,[host]))
    status['tavily']=response.status_code
    if response.status_code in (401,402,403,429):
        write('tavily:retry_after',time.time()+retry_after_seconds(response.headers.get('retry-after','')))
    if response.status_code!=200:
        return None
    data=response.json()
    if not isinstance(data,dict) or not isinstance(data.get('results'),list):
        return None
    rows=[]
    for hit in data['results']:
        if not isinstance(hit,dict) or not isinstance(hit.get('title'),str):
            continue
        url=hit.get('url')
        if isinstance(url,str) and public_url(url):
            snippet=str(hit.get('content') or '')[:6000]
            rows.append(dict(url=url,title=hit['title'],description=snippet,**index_card_negative(url,snippet)))
    return rows


async def indexed_search(slot,http):
    from scrapers.duckduckgo import SEARCH_URL,parse_results
    from scrapers.base import BROWSER_HEADERS,BaseScraper
    from scrapers.serper import API,parse_response,payload
    from scrapers.facebook_international import reserve_region
    from http_limits import retry_after_seconds
    target=index_slot(slot)
    # Persist before transport: timeouts and process exits remain eligible for retry.
    index_outcome(target,False)
    path,query = index_target(target)
    rows = None
    status = {}
    if read('visual:ddg:cooldown',0) < time.time():
        try:
            response = await http.post(SEARCH_URL,data={'q':query},headers=BROWSER_HEADERS)
            response.raise_for_status()
            rows,_ = parse_results(response.text,query)
            status['duckduckgo']='ok'
        except (ValueError,httpx.HTTPError) as exc:
            status['duckduckgo']=type(exc).__name__
            write('visual:ddg:cooldown',time.time()+3600)
    if rows is None and Config.SERPER_API_KEY and read('serper:retry_after',0) < time.time():
        refusal={}
        if reserve_region(visual=True,report=refusal):
            try:
                response = await http.post(API,headers={'X-API-KEY':Config.SERPER_API_KEY},json=payload(query,{}))
                status['serper']=response.status_code
                if response.status_code == 200:
                    rows,_ = parse_response(response.json(),query)
                elif response.status_code in (401,402,403,429):
                    write('serper:retry_after',time.time()+retry_after_seconds(response.headers.get('retry-after','')))
            except (ValueError,httpx.HTTPError) as exc:
                status['serper']=type(exc).__name__
        else:
            status['serper']=refusal.get('reason','capacity')
    if rows is None:
        rows=await spare_tavily(query,path,http,status)
    items=[]
    for row in rows or []:
        if in_scope(row['url'],path):
            items.append(dict(row,id=BaseScraper()._make_id('visual-web',row['url']),platform=urlsplit(row['url']).hostname,
                              source='search',_visual_instrument_query=True,_visual_index_candidate=True))
    stage_cards(items)
    preserve_text(items)
    if rows is not None:
        index_outcome(target,True)
    return dict(query=query,providers=status,returned=len(rows or []),in_scope=len(items),verified_search=rows is not None)


def preserve_text(items):
    eligible = [i for i in items if not classify(i)]
    if eligible:
        from visual_queries import round_number
        token = round_number.set(None)
        try:
            with DiscoveryQueue('search:Reverb' if eligible[0].get('platform') == 'Reverb' else 'search:Visual discovery') as q:
                for item in eligible:
                    item['source']='search'
                q.put(eligible)
        finally:
            round_number.reset(token)


async def native_search(slot):
    from scrapers.reverb import ReverbScraper
    from scrapers.leboncoin_native import LeboncoinNativeScraper
    from scrapers.kijiji import KijijiScraper
    from scrapers.subito import SubitoScraper
    from scrapers.marktplaats import MarktplaatsScraper
    from scrapers.schibsted import SchibstedScraper
    from scrapers.mercari_jp import MercariJPScraper
    from scrapers.olx import OlxScraper
    from scrapers.ebay import EbayScraper
    collectors = (ReverbScraper,LeboncoinNativeScraper,KijijiScraper,MarktplaatsScraper,SubitoScraper,
                  ReverbScraper,SchibstedScraper,MercariJPScraper,OlxScraper,EbayScraper)
    index,turn = slot % len(collectors),slot // len(collectors)
    kind=collectors[index]
    scraper=kind(Config.EBAY_CLIENT_ID,Config.EBAY_CLIENT_SECRET) if kind is EbayScraper else kind()
    scraper.reset_health()
    if isinstance(scraper,ReverbScraper):
        aliases = ('JV-204','JV 204',*MODEL_CODES,*SUPPLEMENTAL_MODEL_CODES,*MODEL_NAMES,'Jean-Luc Ponty')
        scraper.supplemental_query = term('en',turn) if index == 0 else aliases[turn % len(aliases)]
    token=round_number.set(turn)
    try:
        items = await asyncio.wait_for(scraper.search(),90)
        for item in items:
            item['_direct_item_candidate']=True
            item['_visual_instrument_query']=True
            if not item.get('_native_photos') and item.get('image_url'):
                item['_native_photos']=[item['image_url']]
        count=stage_cards(items)
        preserve_text(items)
        return dict(source=scraper.name,returned=len(items),staged=count,raw=scraper.fetched,
                    errors=scraper.health_error(),query=getattr(scraper,'supplemental_query',None))
    finally:
        round_number.reset(token)


async def discovery_tick(search_lock):
    # The scheduler passes its own lock, including when started as python main.py.
    # Allow short detail checks to finish before giving the slot back to a core cycle.
    for _ in range(10):
        if not search_lock.locked():
            break
        await asyncio.sleep(4)
    if search_lock.locked():
        log.info('Photo discovery deferred during active work; both cursors retained')
        return
    async def run(name,fn):
        key='visual:'+name+':cursor'
        cursor=int(read(key,0))
        try:
            info=await fn(cursor)
        except Exception as exc:
            info={'error':type(exc).__name__}
        # Round-robin after an attempt; failed sites recur on their next round and never starve others.
        write(key,cursor+1)
        write('visual:'+name+':health',dict(info,checked=time.time(),slot=cursor))
        log.info('Photo discovery %s %s',name,info)
    async with httpx.AsyncClient(timeout=15,follow_redirects=False) as http:
        await asyncio.gather(run('native',native_search),run('index',lambda slot:indexed_search(slot,http)))


async def reopened_tick():
    from reverb_api import get_listing, remember_availability, reactivated
    from scrapers.reverb import identity_fields
    from scrapers.base import BaseScraper
    prefix='availability:indexed_closed:reverb:'
    with store() as conn:
        rows=conn.execute("""SELECT substr(p.key,?),json_extract(p.value,'$.source') FROM provider_state p
                LEFT JOIN provider_state prior ON prior.key='reverb:recheck:'||substr(p.key,?)
                WHERE p.key LIKE ? AND json_extract(p.value,'$.source')='primary_api'
                AND coalesce(CAST(prior.value AS REAL),0)<? ORDER BY coalesce(CAST(prior.value AS REAL),0),
                p.key LIMIT 3""",(len(prefix)+1,len(prefix)+1,prefix+'%',time.time()-86400)).fetchall()
    checked=0
    reopened=0
    async with httpx.AsyncClient(timeout=12) as http:
        for ident,_ in rows:
            write('reverb:recheck:'+ident,time.time())
            try:
                response=await get_listing(http,ident)
                response.raise_for_status()
                raw=response.json()
                if str(raw.get('id')) != ident:
                    continue
                state=remember_availability(raw)
                checked+=int(state is not None)
                if state != 'live' or not reactivated(ident):
                    continue
                item={**identity_fields(raw),'id':BaseScraper()._make_id('reverb',ident),'platform':'Reverb',
                      'url':raw['_links']['web']['href'],'title':str(raw.get('title') or ''),
                      'description':str(raw.get('description') or ''),'_reverb_reactivated':True,
                      'source':'search','_direct_item_candidate':True}
                with DiscoveryQueue('search:Reverb') as queue:
                    queue.put([item])
                reopened+=1
            except (ValueError,TypeError,KeyError,httpx.HTTPError):
                continue
    write('reverb:recheck:health',{'checked':checked,'attempts':len(rows),'reopened':reopened,'at':time.time()})
