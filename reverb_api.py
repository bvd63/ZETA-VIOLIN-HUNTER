"""Shared fixed-host Reverb API headers and conservative listing-state parsing."""
import re
import time
from urllib.parse import urlsplit
from config import Config
from scrapers.base import BROWSER_UA

API = 'https://api.reverb.com/api/listings'
CLOSED = frozenset(('sold','ended','expired','closed','deleted','cancelled','canceled'))


def build_headers() -> dict:
    headers = {'User-Agent':BROWSER_UA, 'Accept':'application/hal+json',
               'Content-Type':'application/hal+json', 'Accept-Version':'3.0'}
    if Config.REVERB_API_TOKEN:
        headers['Authorization'] = 'Bearer ' + Config.REVERB_API_TOKEN
    return headers


async def get_listing(client, item_id: str):
    if not isinstance(item_id,str) or not re.fullmatch(r'[0-9]+',item_id):
        raise ValueError('invalid Reverb listing ID')
    return await client.get(API + '/' + item_id, headers=build_headers(), follow_redirects=False)


def _web_id(url):
    if not isinstance(url,str):
        return ''
    try:
        parts = urlsplit(url)
        if (parts.scheme not in ('http','https') or (parts.hostname or '').lower() not in ('reverb.com','www.reverb.com')
                or parts.username or parts.password or parts.port not in (None,80,443)):
            return ''
        match = re.fullmatch(r'/(?:[a-z]{2}(?:-[a-z]{2})?/)?item/([0-9]+)(?:-[^/]*)?/?',parts.path,re.I)
        return match[1] if match else ''
    except (TypeError,ValueError):
        return ''


def listing_state(data, item_id: str) -> str:
    """Only a bound, well-formed listing and an explicit recognized state count."""
    if not isinstance(data,dict):
        return 'unknown'
    if 'id' in data:
        value = data['id']
        if (isinstance(value,bool) or not isinstance(value,(str,int))
                or not re.fullmatch(r'[0-9]+',str(value)) or str(value) != item_id):
            return 'unknown'
    links = data.get('_links')
    if '_links' in data and not isinstance(links,dict):
        return 'unknown'
    web = links.get('web') if isinstance(links,dict) else None
    if isinstance(links,dict) and 'web' in links:
        if not isinstance(web,dict) or 'href' not in web or _web_id(web['href']) != item_id:
            return 'unknown'
    state = data.get('state')
    if not isinstance(state,dict) or not isinstance(state.get('slug'),str):
        return 'unknown'
    slug = state['slug'].lower()
    return slug if slug == 'live' or slug in CLOSED else 'unknown'


def remember_availability(data):
    """Share only an ID-bound current primary state; never guess from missing data."""
    if not isinstance(data,dict):
        return None
    value = data.get('id')
    if isinstance(value,bool) or not isinstance(value,(int,str)) or not re.fullmatch(r'[0-9]+',str(value)):
        return None
    item_id = str(value)
    links = data.get('_links')
    web = links.get('web') if isinstance(links,dict) else None
    url = web.get('href') if isinstance(web,dict) else None
    if _web_id(url) != item_id:
        return None
    state = listing_state(data,item_id)
    if state == 'unknown':
        return None
    import json
    from provider_state import store
    key = 'availability:indexed_closed:reverb:' + item_id
    try:
        with store() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT value FROM provider_state WHERE key=?',(key,)).fetchone()
            before = json.loads(row[0]) if row else {}
            now = time.time()
            if state == 'live' and before.get('reason') and before.get('source') == 'primary_api':
                conn.execute('INSERT OR REPLACE INTO provider_state VALUES (?,?)',('reverb:reopened:'+item_id,json.dumps(now)))
            value = {} if state == 'live' else {'reason':'Reverb: API primar state=' + state,
                                                'observed':now,'source':'primary_api'}
            if not row or value != before:
                conn.execute('INSERT OR REPLACE INTO provider_state VALUES (?,?)',(key,json.dumps(value)))
            conn.commit()
    except Exception:
        return None
    return state


def reactivated(item_id):
    from provider_state import read
    stamp = float(read('reverb:reopened:'+item_id,0))
    return stamp


def gallery_urls(data):
    from visual_search import urls
    images = []
    for photo in data.get('photos') or []:
        links = photo.get('_links') if isinstance(photo,dict) else None
        if isinstance(links,dict):
            for size in ('large_crop','full','large','small_crop','thumbnail'):
                image = links.get(size)
                if isinstance(image,dict) and image.get('href'):
                    images.append(image['href'])
                    break
    return urls(images)
