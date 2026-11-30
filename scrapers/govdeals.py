"""GovDeals public auction search, using the anonymous website API (no paid API)."""

import html
import json
import logging
import math
import re
import time
from datetime import datetime, timezone
from uuid import uuid4
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from filters import has_zeta_signal, is_zeta_violin
from keywords import market_queries
from native_candidates import detail_priority
from scrapers.base import BaseScraper, BROWSER_HEADERS
from discovery_queue import DiscoveryQueue, complete

log = logging.getLogger(__name__)
HOME = "https://www.govdeals.com/"
API = "https://maestro.lqdt1.com"
GOVDEALS_RX = re.compile(r"^https://(?:(?:www|prod-seo)\.)?(?:govdeals|allsurplus)\.com(?::443)?/(?:[a-z]{2}(?:-[a-z]{2})?/)?asset/(\d+)/(\d+)(?:[/?#]|$)", re.I)
DISPLAY_HELD = "licitație ascunsă/indisponibilă în detaliile primare; reverificare păstrată"
AUCTION_ENDED = "licitație încheiată conform detaliilor primare verificate anterior"


class IncompleteAuctionDetails(ValueError):
    """A successful but empty public API response is not proof of closure."""


class ConflictingAuctionDetails(IncompleteAuctionDetails):
    """Keep the candidate due until a current response identifies its lot."""


class NoContentAuctionDetails(IncompleteAuctionDetails):
    """HTTP 204 from the official detail route."""


def display_unavailable(asset):
    # The official asset component does not display a standard auction when
    # this explicit boolean is false. Missing/legacy flags are not negatives.
    return (isinstance(asset, dict)
            and all(re.fullmatch(r"[1-9]\d*", str(asset.get(k, ""))) for k in ("assetId", "accountId"))
            and asset.get("assetStatusCd") == "STA"
            and asset.get("canDisplayAsset") is False)


def _display_key(asset_id, account_id, business_id, site_id):
    if ((business_id, site_id) not in (("GD", 1), ("AD", 2))
            or not all(re.fullmatch(r"[1-9]\d*", str(v)) for v in (asset_id, account_id))):
        return None
    return f"availability:auction_display:{business_id}:{site_id}:{int(account_id)}:{int(asset_id)}"


def display_hold(asset_id, account_id, business_id="GD", site_id=1, *, conn=None):
    """Recover an exact lot's last primary negative after an unreadable refresh."""
    from provider_state import read
    key = _display_key(asset_id, account_id, business_id, site_id)
    if not key:
        return ""
    if conn is None:
        value = read(key, {})
    else:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='provider_state'").fetchone():
            return ""
        row = conn.execute("SELECT value FROM provider_state WHERE key=?", (key,)).fetchone()
        value = json.loads(row[0]) if row else {}
    if (isinstance(value, dict)
            and type(value.get("checked")) in (int, float)
            and math.isfinite(value["checked"]) and 0 <= value["checked"] <= time.time() + 5):
        return {"held": DISPLAY_HELD, "closed": AUCTION_ENDED}.get(value.get("state"), "")
    return ""


def auction_hold(url, conn=None):
    match = GOVDEALS_RX.match(url) if isinstance(url, str) else None
    if not match:
        return ""
    surplus = urlsplit(url).hostname.endswith("allsurplus.com")
    return display_hold(*match.groups(), "AD" if surplus else "GD", 2 if surplus else 1, conn=conn)


def _remember_display(asset, asset_id, account_id, business_id, site_id, checked):
    from provider_state import store
    key = _display_key(asset_id, account_id, business_id, site_id)
    # A sparse object cannot bind a negative or clear one for another lot.
    if (not key or type(checked) not in (int, float) or not math.isfinite(checked) or checked < 0
            or not all(asset.get(k) is not None for k in ("assetId", "accountId"))
            or not _id_equal(asset["assetId"], asset_id) or not _id_equal(asset["accountId"], account_id)):
        return
    closed = asset_closed_reason(asset)
    held = display_unavailable(asset)
    visible = (asset.get("assetStatusCd") in ("STA", "AUC") and asset.get("canDisplayAsset") is True
               and bool(asset.get("assetShortDesc")) and bool(_effective_end(asset, {})) and not closed)
    legacy_live = (asset.get("assetStatusCd") == "AUC" and "canDisplayAsset" not in asset
                   and bool(asset.get("assetShortDesc")) and bool(_effective_end(asset, {})) and not closed)
    if not (held or visible or legacy_live or closed):
        return
    state = "closed" if closed else "held" if held else "visible"
    with store() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT value FROM provider_state WHERE key=?", (key,)).fetchone()
        previous = json.loads(row[0]) if row else {}
        previous_time = previous.get("checked", 0) if isinstance(previous, dict) else 0
        prior = previous.get("state") if isinstance(previous, dict) else None
        rank = {"visible": 0, "held": 1, "closed": 2}
        if (type(previous_time) in (int, float) and
                (checked < previous_time or (checked == previous_time and rank.get(prior, -1) >= rank[state]))):
            return prior == state
        if (legacy_live and prior == "held") or (held and prior == "closed"):
            # An incomplete relist never erases a prior closure. Move its
            # watermark so an older in-flight visibility response cannot reopen it.
            state = prior
        conn.execute("INSERT OR REPLACE INTO provider_state VALUES (?,?)", (key, json.dumps({
            "state": state, "checked": checked})))
        conn.commit()
        return True


def auction_end(value: str, *, naive_utc: bool = False) -> str:
    """Detail dates without offsets are New York time; search UTC dates are UTC."""
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc if naive_utc else ZoneInfo("America/New_York"))
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError):
        return ""


def _id_equal(left, right):
    return str(left).strip() == str(right).strip()


def _text_field(data, key):
    value = data.get(key)
    return html.unescape(value).strip() if isinstance(value, str) else ""


def auction_card_priority(row):
    """Native search fields rank detail work. Only the detail can supply stock."""
    body = _text_field(row, "assetLongDescription")
    if "<" in body:
        body = BeautifulSoup(body, "lxml").get_text(" ", strip=True)
    return detail_priority({
        "title": _text_field(row, "assetShortDescription") or _text_field(row, "title"),
        "description": body, "brand": _text_field(row, "makebrand"),
        "model": _text_field(row, "model"), "categories": _text_field(row, "categoryDescription"),
    })


def stage_auction_details(namespace, items, limit):
    with DiscoveryQueue(namespace) as queue:
        queue.put(items)
        # Older cards may never recur in search. Upgrade just their ranking,
        # including leased cards, without changing when any claim becomes due.
        with queue.conn:
            queue.conn.execute("BEGIN IMMEDIATE")
            legacy = queue.conn.execute("""
                SELECT key,payload FROM discovery_queue WHERE namespace=?
                AND json_type(payload,'$._auction_rank_version') IS NULL
            """, (namespace,))
            updates = []
            for key, payload in legacy:
                row = json.loads(payload)
                rank = auction_card_priority(row)
                row.update(_auction_rank_version=1, _discovery_priority=rank)
                updates.append((rank, json.dumps(row), namespace, key))
            queue.conn.executemany("""
                UPDATE discovery_queue SET priority=?,payload=? WHERE namespace=? AND key=?
            """, updates)
        selected = queue.claim(limit)
        return selected, queue.due_count()


def _validate_identity(asset, expected):
    if not isinstance(asset, dict) or not isinstance(expected, dict):
        return
    for key in ("assetId", "accountId"):
        if asset.get(key) is not None and expected.get(key) is not None:
            if not _id_equal(asset[key], expected[key]):
                raise ConflictingAuctionDetails("auction detail identity mismatch")


def _effective_end(asset, row):
    detail_end = auction_end(asset.get("assetAuctionEndDate"))
    if detail_end:
        return detail_end
    if row.get("_deadline_conflict"):
        return ""
    if (asset.get("auctionId") is not None and row.get("auctionId") is not None
            and not _id_equal(asset["auctionId"], row["auctionId"])):
        return ""
    return auction_end(row.get("assetAuctionEndDateUtc"), naive_utc=True)


class GovDealsClient:
    """Only public search/detail routes; key read from public JS, never committed."""
    def __init__(self, client, business_id: str = "GD", site_id: int = 1):
        self.client = client
        self.headers = {}
        self.business_id = business_id
        self.site_id = site_id

    async def initialize(self) -> None:
        response = await self.client.get(HOME, headers=BROWSER_HEADERS)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "lxml")
        key = None
        # The November frontend moved its public configuration out of main.js.
        # Read strict JSON only; never evaluate website JavaScript or follow a
        # configuration-provided destination with the public API credential.
        for inline in soup.find_all('script', src=False):
            assignment = re.search(r'\b__APP_CONFIG__\s*=\s*', inline.get_text())
            if not assignment:
                continue
            try:
                config, _ = json.JSONDecoder().raw_decode(inline.get_text()[assignment.end():])
                endpoint = urlsplit(config.get('maestroUrl', ''))
                candidate = config.get('maestroApiKey')
                if (endpoint.scheme != 'https' or endpoint.hostname != 'maestro.lqdt1.com'
                        or endpoint.username or endpoint.password or endpoint.port not in (None, 443)
                        or endpoint.path not in ('', '/') or endpoint.query or endpoint.fragment
                        or not isinstance(candidate, str) or not re.fullmatch(r'[^\s]{1,512}', candidate)):
                    raise ValueError('invalid public API configuration')
                key = candidate
                break
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValueError('GovDeals public page configuration invalid') from exc
        if key:
            self.headers = {**BROWSER_HEADERS, 'x-api-key':key, 'x-user-id':'-1',
                            'x-api-correlation-id':str(uuid4())}
            return
        script = soup.find("script", src=re.compile(r"(?:^|/)main\.[^/]+\.js$"))
        if not script:
            raise ValueError("GovDeals public frontend script not found")
        js = await self.client.get(urljoin(HOME, script["src"]), headers=BROWSER_HEADERS)
        js.raise_for_status()
        key = re.search(r'maestroApiKey\s*:\s*"([^"\s]+)"', js.text)
        if not key:
            raise ValueError("GovDeals anonymous frontend configuration changed")
        self.headers = {**BROWSER_HEADERS, "x-api-key": key.group(1), "x-user-id": "-1",
                        "x-api-correlation-id": str(uuid4())}

    async def search(self, query: str, page: int = 1) -> list:
        response = await self.client.post(f"{API}/search/list", headers=self.headers, json={
            "businessId": self.business_id, "siteId": self.site_id, "searchText": query, "page": page,
            "displayRows": 100, "sortField": "latestonline", "sortOrder": "desc",
            "requestType": "search", "responseStyle": "", "facets": [], "facetsFilter": [],
            "timeType": "atauction", "isQAL": False, "accountIds": [], "categoryIds": "",
        })
        response.raise_for_status()
        data = response.json()
        if data.get("isAPIFailureActive"):
            raise ValueError("GovDeals reports a search failure")
        if not isinstance(data.get("assetSearchResults"), list):
            raise ValueError("GovDeals search response changed")
        return data["assetSearchResults"]

    async def asset(self, asset_id: str, account_id: str) -> dict:
        checked = time.time()
        response = await self.client.post(f"{API}/assets/{asset_id}/{account_id}/false",
            headers=self.headers, json={"businessId": self.business_id, "siteId": self.site_id})
        response.raise_for_status()
        if response.status_code == 204:
            raise NoContentAuctionDetails("HTTP 204 empty auction detail")
        if not response.content.strip():
            raise IncompleteAuctionDetails(f"HTTP {response.status_code} empty auction detail")
        data = response.json()
        if not isinstance(data, dict) or not data:
            raise IncompleteAuctionDetails("empty auction detail")
        _validate_identity(data, {"assetId": asset_id, "accountId": account_id})
        if asset_closed_reason(data) and (data.get("assetId") is None or data.get("accountId") is None):
            raise ConflictingAuctionDetails("closed response has no matching pair of lot identifiers")
        if _remember_display(data, asset_id, account_id, self.business_id, self.site_id, checked) is False:
            raise ConflictingAuctionDetails("a newer primary observation supersedes this response")
        return data


def asset_closed_reason(asset: dict, row: dict = None, *, now: datetime = None) -> str:
    """Only explicit status/deadline evidence closes a lot; missing data does not."""
    asset = asset if isinstance(asset, dict) else {}
    row = row if isinstance(row, dict) else {}
    if not asset:
        return ""
    _validate_identity(asset, row)
    if str(asset.get("assetStatusCd", "")).upper() in ("SOA", "SOLD", "CLO", "CLOSED", "CAN"):
        return "stare explicită de licitație încheiată"
    end = _effective_end(asset, row)
    if end and datetime.fromisoformat(end) <= (now or datetime.now(timezone.utc)):
        return "termen de licitație depășit"
    return ""


def parse_asset(asset: dict, row: dict = None, *, now: datetime = None,
                platform: str = "GovDeals", host: str = "www.govdeals.com") -> dict:
    if not isinstance(asset, dict) or not asset:
        return {}
    row = row or {}
    _validate_identity(asset, row)
    title = _text_field(asset, "assetShortDesc")
    if not title and not row.get("_deadline_conflict") and (
            asset.get("auctionId") is None or row.get("auctionId") is None
            or _id_equal(asset["auctionId"], row["auctionId"])):
        title = _text_field(row, "assetShortDescription")
    end = _effective_end(asset, row)
    if not end or asset_closed_reason(asset, row, now=now) or display_unavailable(asset):
        return {}
    asset_id = asset.get("assetId") or row.get("assetId")
    account_id = asset.get("accountId") or row.get("accountId")
    if not asset_id or not account_id or not title:
        return {}
    description = BeautifulSoup(asset.get("assetLongDesc") or "", "lxml").get_text(" ", strip=True)
    currency = asset.get("currencyCode") or row.get("currencyCode") or "USD"
    bid = row.get("currentBid")
    detail_end = auction_end(asset.get("assetAuctionEndDate"))
    row_end = auction_end(row.get("assetAuctionEndDateUtc"), naive_utc=True)
    if detail_end and row_end and detail_end != row_end:
        bid = None
    photos = asset.get("assetPhotos") or []
    photo = urljoin("https://files.lqdt1.com", photos[0]) if photos and isinstance(photos[0], str) else ""
    # The native detail owns these fields. Never promote maker/model from an
    # old search card, an unidentified response or neighbouring catalog items.
    metadata = {}
    if asset.get("assetId") and asset.get("accountId"):
        for source, dest in (("makebrand", "brand"), ("model", "model"), ("assetCategory", "categories")):
            value = _text_field(asset, source)
            if value:
                metadata[dest] = value
    return {
        "id": BaseScraper()._make_id(platform.lower(), f"{account_id}/{asset_id}/{asset.get('auctionId', '')}"),
        "platform": platform, "title": title,
        **metadata,
        "price": f"{bid} {currency} (current bid)" if bid is not None else "See listing",
        "url": f"https://{host}/en/asset/{asset_id}/{account_id}",
        "location": ", ".join(str(asset.get(k) or row.get(k) or "") for k in ("city", "state", "country")).strip(", "),
        "description": description, "condition": "Brand New" if asset.get("assetConditionCd") in ("NW", "NEW") else "Used/See Description",
        "seller": asset.get("companyName", ""), "auction": True, "auction_end": end,
        "pickup_only": asset.get("willShip") is False, "ships_to_ro": None,
        "image_url": photo, "relevance_score": BaseScraper()._relevance_score(title, description),
        "mixed_lot": bool(re.search(r"\bviolas?\b", title, re.I)),
    }


class GovDealsScraper(BaseScraper):
    name = "GovDeals"
    business_id = "GD"
    site_id = 1
    host = "www.govdeals.com"

    async def search(self) -> list:
        results, candidates_by_id = [], {}
        query_responses = []
        async with self.make_client(headers=BROWSER_HEADERS) as http:
            api = GovDealsClient(http, self.business_id, self.site_id)
            await api.initialize()
            for query in market_queries(broad=True, limit=6, extra=("electric violin",)):
                for page in (1, 2):
                    self.record_discovery_query(f'native business={self.business_id} site={self.site_id} keyword={query!r} page={page}')
                    try:
                        rows = await api.search(query, page)
                        query_responses.append({'keyword': query, 'page': page, 'rows': len(rows)})
                    except Exception as exc:
                        self.content_failures.append("auction search " + type(exc).__name__)
                        log.warning("%s query failed (%s); continuing other queries", self.name, type(exc).__name__)
                        continue
                    self.fetched += len(rows)
                    for row in rows:
                        if row.get("accountId") is None or row.get("assetId") is None:
                            continue
                        identity = (str(row["accountId"]), str(row["assetId"]))
                        title = row.get("assetShortDescription", "")
                        # Search may match a model/violin only inside a mixed
                        # lot's description. Queue it; the detail + final shared
                        # classifier decides identity, never a title-only gate.
                        candidate = {**row, "title": title,
                            "url": f"https://{self.host}/en/asset/{identity[1]}/{identity[0]}",
                            "_discovery_priority": auction_card_priority(row), "_auction_rank_version": 1}
                        old = candidates_by_id.get(identity)
                        if old is not None:
                            already_conflicted = bool(old.get("_deadline_conflict"))
                            old_end = auction_end(old.get("assetAuctionEndDateUtc"), naive_utc=True)
                            new_end = auction_end(candidate.get("assetAuctionEndDateUtc"), naive_utc=True)
                            conflict = (old.get("_deadline_conflict") or old_end != new_end
                                or (old.get("auctionId") is not None and candidate.get("auctionId") is not None
                                    and not _id_equal(old["auctionId"], candidate["auctionId"])))
                            if new_end and (not old_end or new_end > old_end):
                                old = candidate
                            if conflict:
                                old["_deadline_conflict"] = True
                                if not already_conflicted:
                                    log.warning("%s conflicting discovery rows for %s; primary deadline required", self.name, old["url"])
                            candidate = old
                        candidates_by_id[identity] = candidate
                    if len(rows) < 100:
                        break
            candidates = list(candidates_by_id.values())
            selected, deferred = stage_auction_details(self.name, candidates, 30)
            self.coverage_stats = {"candidates": len(candidates), "detail_deferred": deferred,
                                   "detail_checked": 0, "detail_unverified": 0,
                                   "detail_visibility_held": 0, "detail_closed": 0, "detail_http_204": 0,
                                   "query_responses": query_responses}
            for row in selected:
                try:
                    detail = await api.asset(str(row["assetId"]), str(row["accountId"]))
                    _validate_identity(detail, row)
                    held = display_hold(str(row["assetId"]), str(row["accountId"]), self.business_id, self.site_id)
                    if asset_closed_reason(detail, row) or held == AUCTION_ENDED:
                        self.coverage_stats["detail_checked"] += 1
                        self.coverage_stats["detail_closed"] += 1
                        complete(self.name, row, 10 * 3600)
                        continue
                    if display_unavailable(detail) or held:
                        self.coverage_stats["detail_checked"] += 1
                        self.coverage_stats["detail_visibility_held"] += 1
                        complete(self.name, row, 3600)
                        continue
                    listing = parse_asset(detail, row, platform=self.name, host=self.host)
                    self.coverage_stats["detail_checked"] += 1
                    incomplete = not listing
                    complete(self.name, row, 3600 if incomplete else 10 * 3600)
                    if incomplete:
                        self.coverage_stats["detail_unverified"] += 1
                        self.content_failures.append("auction detail incomplete; retained for retry")
                    if listing and (has_zeta_signal(listing["title"] + " " + listing["description"])
                                    or is_zeta_violin(listing["title"], listing["description"],
                                        brand=listing.get("brand", ""), model=listing.get("model", ""),
                                        categories=listing.get("categories", ()))):
                        results.append(listing)
                except Exception as exc:
                    complete(self.name, row, 3600)
                    self.coverage_stats["detail_unverified"] += 1
                    if isinstance(exc, NoContentAuctionDetails):
                        self.coverage_stats["detail_http_204"] += 1
                    failure = str(exc) if isinstance(exc, IncompleteAuctionDetails) else type(exc).__name__
                    self.content_failures.append("auction detail " + failure)
                    log.warning("%s detail failed (%s) %s; retained for retry", self.name, failure, row['url'])
        return results


class AllSurplusScraper(GovDealsScraper):
    name = "AllSurplus"
    business_id = "AD"
    site_id = 2
    host = "www.allsurplus.com"
