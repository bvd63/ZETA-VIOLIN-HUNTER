"""Supplementary photo discovery. Text-confirmed offers take their original path."""
import asyncio
import hashlib
import logging
import re
from urllib.parse import urljoin, urlsplit

from database import canonical_url
from discovery_queue import DiscoveryQueue
from filters import capriccio_instrument, classify, has_violin_word, eligible_visual_brand
from offer_verifier import availability_conflict, is_item_url, public_dns, public_url, verify_offer
from source_review import hold_reason as source_review_hold

log = logging.getLogger(__name__)
QUEUE = 'visual:instrument'
REVIEW = 'visual:review'
def urls(values):
    result = []
    for value in values:
        if isinstance(value, dict):
            value = value.get('contentUrl') or value.get('url') or value.get('uri')
        if isinstance(value, str) and value.startswith('https://') and public_url(value) and value not in result:
            result.append(value)
    return result[:36]


def primary_photos(listing, soup, products, final_url):
    from native_mail import item_key
    def same(a,b):
        return canonical_url(a) == canonical_url(b) or bool(item_key(a) and item_key(a) == item_key(b))
    if not same(listing['url'], final_url):
        return
    images = []
    for product in products:
        entries = product.get('image', [])
        images.extend(entries if isinstance(entries,list) else [entries])
    tag = soup.select_one('meta[property="og:url"][content]')
    canonical = soup.select_one('link[rel="canonical"][href]')
    anchors = [urljoin(final_url,node[attr]) for node,attr in [(tag,'content'),(canonical,'href')] if node]
    if (products or is_item_url(final_url) or listing.get('_direct_item_candidate')) and anchors and all(same(final_url,value) for value in anchors):
        images.extend(urljoin(final_url,tag['content']) for tag in soup.select('meta[property="og:image"][content]'))
    images = urls(images)
    if images:
        listing['_primary_photos'] = images


def candidate(item, reason=None):
    if not isinstance(item,dict) or not item.get('url') or not item.get('id'):
        return False
    url = item['url']
    if not isinstance(url,str) or not public_url(url):
        return False
    if not item.get('_visual_instrument_query') and not has_violin_word(' '.join(str(item.get(k) or '') for k in ('title','description','categories'))):
        return False
    host = urlsplit(url).hostname or ''
    if (host == 'facebook.com' or host.endswith('.facebook.com')) and '/marketplace/item/' not in urlsplit(url).path:
        return False
    reason = classify(item) if reason is None else reason
    if re.search(r'\bcapriccio\b', str(item.get('title','')), re.I):
        return False
    if reason != 'non_zeta' or capriccio_instrument(str(item.get('title','')), str(item.get('brand',''))):
        return False
    if not eligible_visual_brand(item.get('brand')):
        return False
    return (is_item_url(url) or item.get('_direct_item_candidate') is True or item.get('source') != 'search'
            or item.get('_visual_index_candidate') is True)


def stage_cards(items):
    items = [item for item in items if candidate(item)]
    if items:
        with DiscoveryQueue(QUEUE) as queue:
            queue.put(items)
    return len(items)


def retain_photo_review(item):
    """Save the photo and tentative family outside the notification outbox."""
    with DiscoveryQueue(REVIEW) as review:
        review.put([item])


def saved_reviews(db, limit=10):
    """Newest unidentified photo leads for the owner's own look; never an alert."""
    import json
    from listing_feedback import active_ended, active_holds, offer_key
    with DiscoveryQueue(REVIEW) as review:
        rows = review.conn.execute("""SELECT payload,created FROM discovery_queue WHERE namespace=?
            ORDER BY created DESC,key LIMIT 300""",(REVIEW,)).fetchall()
    closed = set(active_ended(db.conn)) | set(active_holds(db.conn))
    found = []
    for payload, created in rows:
        try:
            item = json.loads(payload)
            url = item['url']
            if (not public_url(url) or offer_key(url) in closed or source_review_hold(url)
                    or db.was_url_alerted(url,item.get('auction_end',''))
                    # The text may have identified it since, or ruled it out.
                    or classify(item) not in ('non_zeta','brand_conflict')):
                continue
        except (ValueError,TypeError,KeyError,AttributeError):
            continue
        found.append(dict(item,_review_created=created))
    return found[:limit], len(found)


async def fetch_photo(http, url):
    for _ in range(3):
        if not url.startswith('https://') or not public_url(url) or not await public_dns(url):
            return None
        async with http.stream('GET',url,follow_redirects=False,timeout=10) as response:
            if response.is_redirect:
                url = urljoin(url,response.headers.get('location',''))
                continue
            if response.status_code != 200 or not response.headers.get('content-type','').lower().startswith('image/'):
                return None
            body = bytearray()
            async for chunk in response.aiter_bytes(65536):
                if len(body) + len(chunk) > 5_000_000:
                    return None
                body.extend(chunk)
            return bytes(body)
    return None


async def assess(item,http,db):
    from visual_model import describe, focused, match_photos
    from visual_bridge import locate
    if source_review_hold(item['url']) or db.was_url_alerted(item['url'],item.get('auction_end','')):
        return 'held_or_delivered',86400
    if not item.get('_visual_index_candidate') or is_item_url(item['url']):
        item['_direct_item_candidate'] = True
    item['_visual_detail_check'] = True
    from work_context import spending_scope
    with spending_scope('queue'):
        state,why = await verify_offer(item,http)
    if state in ('dead','collection','non_sale'):
        return 'closed_or_non_sale',7*86400
    if state != 'live' or availability_conflict(item,state):
        return 'unverified_stock',6*3600
    # A retried legacy match can never establish identity on this pass.
    item.pop('_visual_match', None)
    item.pop('_visual_verified_photos', None)
    reason = classify(item)
    if not reason:
        if item.get('source') == 'search' and not item.get('_primary_content_checked'):
            from filters import has_primary_identity
            if item.get('_query_identity_unverified') or not has_primary_identity(item):
                return 'primary_identity_pending',6*3600
        item.update(verification=state,liveness=why)
        db.enqueue(item)
        return 'text_identified',86400
    if reason == 'brand_conflict':
        retain_photo_review(item)
        return 'brand_conflict_review',86400
    if not candidate(item,reason):
        return 'ineligible',7*86400
    # Search engine thumbnails are never evidence. Only accept attributed primary
    # galleries or native cards produced by the marketplace itself.
    photos = urls(item.get('_primary_photos') or item.get('_native_photos') or [])
    if not photos and item.get('source') != 'search':
        photos = urls([item.get('image_url')])
    import time
    import numpy as np
    conn=db.conn
    now=time.time()
    conn.execute("""CREATE TABLE IF NOT EXISTS visual_gallery_cache (
        photo_key TEXT PRIMARY KEY, due REAL NOT NULL, vector BLOB, bridge TEXT, crop BLOB)""")
    conn.execute("CREATE INDEX IF NOT EXISTS visual_photo_expiry ON visual_gallery_cache(due)")
    conn.execute("DELETE FROM visual_gallery_cache WHERE due < ?",(now-86400,))
    conn.commit()
    vectors,origins,hints,crops=[],[],[],[]
    attempted=0
    missed=False
    more=False
    for photo in photos:
        key=hashlib.sha256(('dino14-q8-bridge1|'+canonical_url(item['url'])+'|'+photo).encode()).hexdigest()
        row=conn.execute('SELECT vector,bridge,crop FROM visual_gallery_cache WHERE photo_key=? AND due>?',(key,now)).fetchone()
        if row:
            if row[0] is None:
                missed=True
                continue
            vector=np.frombuffer(row[0],dtype=np.float32)
            bridge=row[1]
            crop=np.frombuffer(row[2],dtype=np.float32) if row[2] else None
        elif attempted>=6:
            more=True
            continue
        else:
            attempted+=1
            vector=None
            crop=None
            bridge=''
            try:
                raw=await fetch_photo(http,photo)
                if raw:
                    description=await asyncio.to_thread(describe,raw)
                    vector=description[0]
                    crop=await asyncio.to_thread(focused,raw)
                    bridge=await asyncio.to_thread(locate,description)
            except (ValueError,OSError) as exc:
                log.debug('Visual photo unavailable (%s)',type(exc).__name__)
            conn.execute('INSERT OR REPLACE INTO visual_gallery_cache VALUES (?,?,?,?,?)',
                         (key,now+(7*86400 if vector is not None else 2*3600),
                          vector.astype(np.float32).tobytes() if vector is not None else None,bridge,
                          crop.astype(np.float32).tobytes() if crop is not None else None))
            conn.commit()
            if vector is None:
                missed=True
                continue
        vectors.append(vector)
        origins.append(photo)
        hints.append(bridge)
        crops.append(crop)
    result = match_photos(vectors,crops)
    if not result:
        if more:
            return 'more_photos_pending',150
        if not vectors:
            return 'no_readable_photos',6*3600
        return ('partial_gallery',6*3600) if missed else ('below_visual_threshold',7*86400)
    photo = origins[result['index']]
    item['_visual_verified_photos'] = origins
    item['_visual_match'] = {'version':1,'item':canonical_url(item['url']),'family':result['family'],
                            'photo':photo,'views':result['views']}
    if hints[result['index']]:
        item['_visual_match']['bridge_hint']=hints[result['index']]
    item['image_url'] = photo
    retain_photo_review(item)
    return 'photo_review',86400


async def visual_tick():
    import httpx
    from database import Database
    from provider_state import write
    import time
    db = Database()
    counts = {}
    try:
        with DiscoveryQueue(QUEUE) as queue:
            async with httpx.AsyncClient(timeout=12, follow_redirects=False) as http:
                for item in queue.claim(4):
                    try:
                        status, delay = await asyncio.wait_for(assess(item,http,db),60)
                    except Exception as exc:
                        status,delay = 'retry_'+type(exc).__name__,1800
                    counts[status] = counts.get(status,0)+1
                    queue.finish(item,delay)
            if counts:
                write('visual:worker:health',{'checked':time.time(),'counts':counts,'due':queue.due_count()})
                log.info('Photo verification %s, due=%d',counts,queue.due_count())
    finally:
        db.close()
