"""Availability of an individual Bonhams lot, bound to its auction and lot number."""
from datetime import datetime
import json
import re
import time

from bs4 import BeautifulSoup


LOT_PATH = re.compile(r'/auctions?/([0-9]+)/lot/([0-9]+[a-z]?)(?:/[^/]+)?/?', re.I)


def lot_key(parts):
    if (parts.hostname not in ('bonhams.com', 'www.bonhams.com', 'cars.bonhams.com')
            or parts.scheme not in ('http', 'https') or parts.username is not None
            or parts.password is not None or parts.port not in (None, 443 if parts.scheme == 'https' else 80)):
        return None
    match = LOT_PATH.fullmatch(parts.path)
    if match:
        return 'Bonhams', match[1] + ':' + match[2].lower()
    return None


def _timestamp(field):
    value = field.get('datetime') if isinstance(field, dict) else None
    if isinstance(value, str):
        try:
            date = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if date.tzinfo is not None:
                return date.timestamp()
        except (ValueError, OverflowError, OSError):
            pass
    return None


def inspect(soup, identifier, listing):
    scripts = soup.select('script#__NEXT_DATA__[type="application/json"]')
    if len(scripts) != 1:
        return None
    try:
        page = json.loads(scripts[0].string or '')
        query = page['query']
        props = page['props']['pageProps']
        sale, lot = props['auction'], props['lot']
        sale_no, lot_no = identifier.split(':')
        if (str(query['auctionId']) != sale_no or str(query['lotId']).lower() != lot_no
                or str(sale['iSaleNo']) != sale_no or str(lot['iSaleNo']['iSaleNo']) != sale_no
                or str(lot['iSaleLotNo']) + str(lot.get('sSaleLotNoA') or '').lower() != lot_no):
            return 'mismatch', 'Bonhams: pagina identifică altă licitație sau alt lot'
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None
    if isinstance(lot.get('sDesc'), str) and lot['sDesc'].strip():
        listing['title'] = lot['sDesc'].strip()
        listing['_primary_content_checked'] = True
        description = lot.get('sCatalogDesc')
        if isinstance(description, str):
            listing['description'] = BeautifulSoup(description, 'lxml').get_text(' ', strip=True)
    dates = sale.get('dates')
    end = _timestamp(dates.get('end')) if isinstance(dates, dict) else None
    if sale.get('sSaleType') == 'ONLINE':
        # In a live saleroom hammerTime can be the start of the entire session.
        hammer = _timestamp(lot.get('hammerTime'))
        if hammer is not None:
            end = min(end, hammer) if end is not None else hammer
    if sale.get('sSaleStatus') in ('FINISHED', 'CANCELLED', 'CANCELED', 'CLOSED') or (end is not None and end <= time.time()):
        return 'closed', 'Bonhams: licitația sau termenul lotului s-a încheiat'
    if lot.get('isToBeSold') is False:
        return 'held', 'Bonhams: lotul nu este oferit la licitație'
    if lot.get('isToBeSold') is True and lot.get('sLotStatus') == 'NEW' and end is not None:
        listing['_bonhams_bid_until'] = end
        return 'live', 'Bonhams: lot oferit cu termen de licitație confirmat'
    return None
