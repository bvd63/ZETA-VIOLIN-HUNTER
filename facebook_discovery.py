"""Additive US Marketplace discovery through existing search-provider accounts."""
import json
import math
import re
from contextlib import closing, nullcontext
from urllib.parse import urlsplit

from config import Config
from database import connect
from keywords import ROTATING_MODEL_CODES, PREFERRED_QUERIES

US_REGIONS = (
    'Los Angeles California', 'New York New York', 'Chicago Illinois', 'Nashville Tennessee',
    'San Francisco California', 'Austin Texas', 'Seattle Washington', 'Boston Massachusetts',
    'Miami Florida', 'Denver Colorado', 'Phoenix Arizona', 'Atlanta Georgia',
    'Detroit Michigan', 'Minneapolis Minnesota', 'Houston Texas', 'Washington DC',
    'Portland Oregon', 'Cleveland Ohio', 'San Diego California', 'Las Vegas Nevada',
)
TERMS = ('Zeta violin', 'Zetta violin', 'Zeta 4-string', 'Zeta 5-strings', 'Zeta Jazz Fusion',
         'Strados violin') + tuple('Zeta ' + code for code in ROTATING_MODEL_CODES)


def queries(cursor: int, count: int, offset: int = 0) -> list:
    result = []
    for i in range(count):
        slot = cursor + i + offset
        cycle = slot // 2
        if slot % 2 == 0:
            # Broad preferred-model query, without a city restriction.
            term = PREFERRED_QUERIES[cycle % len(PREFERRED_QUERIES)]
            query = term + ' used violin Facebook Marketplace United States'
        else:
            term = TERMS[cycle % len(TERMS)]
            query = term + ' Facebook Marketplace ' + US_REGIONS[cycle % len(US_REGIONS)]
        result.append((query, ['facebook.com']))
    return result


def item_id(url: str) -> str:
    if not isinstance(url, str) or 'facebook.com' not in url.lower():
        return ''
    try:
        parts = urlsplit(url)
        if (parts.scheme != 'https' or parts.hostname not in ('facebook.com','www.facebook.com','m.facebook.com','web.facebook.com')
                or parts.username is not None or parts.password is not None or parts.port not in (None, 443)):
            return ''
    except ValueError:
        return ''
    match = re.fullmatch(r'/marketplace/item/([0-9]+)/?', parts.path)
    return match.group(1) if match else ''


def seed_detail_candidates(items: list) -> int:
    """Queue public index leads for the existing two-detail budget, never run an Actor."""
    if not Config.APIFY_TOKEN or not Config.APIFY_ENABLED:
        return 0
    from scrapers.apify_facebook import store, discovery_reason
    from scrapers.base import BaseScraper
    inserted = 0
    with store() as conn:
        for item in items:
            identifier = item_id(item.get('url',''))
            if not identifier:
                continue
            candidate = {**item, 'id':BaseScraper()._make_id('facebook_marketplace',identifier),
                         'url':f'https://www.facebook.com/marketplace/item/{identifier}/',
                         'platform':'Facebook Marketplace', 'provider':'web-index',
                         'apify_is_live':None,'apify_is_sold':None,'apify_is_pending':None,'apify_is_hidden':None}
            if discovery_reason(candidate):
                continue
            # Keep stronger Actor data and known verified details on conflicts.
            inserted += conn.execute('INSERT OR IGNORE INTO apify_items (url,candidate) VALUES (?,?)',
                                      (candidate['url'],json.dumps(candidate,ensure_ascii=False))).rowcount
        conn.commit()
    return inserted


def _cached_states(url, conn=None):
    identifier = item_id(url)
    if not identifier:
        return {}, {}, 0
    with (closing(connect()) if conn is None else nullcontext(conn)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='apify_items'").fetchone():
            return {}, {}, 0
        row = db.execute('SELECT candidate,details,checked FROM apify_items WHERE url=?',
                         (f'https://www.facebook.com/marketplace/item/{identifier}/',)).fetchone()
    if not row:
        return {}, {}, 0

    def bound(raw):
        try:
            value = json.loads(raw) if raw else None
        except (ValueError, TypeError):
            return {}
        return value if isinstance(value, dict) and item_id(value.get('url')) == identifier else {}

    return bound(row[0]), bound(row[1]), row[2]


def cached_offer(url: str) -> dict:
    _, details, checked = _cached_states(url)
    return {'listing': details, 'checked': checked} if details else {}


def availability_hold(url, conn=None):
    """Pause delivery for the exact item, including receipts already sent to Telegram."""
    candidate, details, _ = _cached_states(url, conn)
    if not candidate and not details:
        return False
    # Absence of a flag cannot lift a hold. For contradictory explicit flags
    # only a strictly newer observation from the Actor can reverse the negative.
    def observed(record):
        stamp = record.get('apify_observed_since')
        return stamp if type(stamp) in (int, float) and math.isfinite(stamp) and stamp >= 0 else -1

    for key, negative in (('apify_is_sold', True), ('apify_is_pending', True),
                          ('apify_is_hidden', True), ('apify_is_live', False)):
        cleared = not negative
        for current, other in ((candidate, details), (details, candidate)):
            if current.get(key) is negative and (other.get(key) is not cleared
                                                  or observed(other) <= observed(current)):
                return True
    return False
