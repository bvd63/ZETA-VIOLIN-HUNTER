"""
eBay Browse API scraper — OAuth2 client credentials + search endpoint.
Replaces the dead Finding API (decommissioned 2025-02-05).

Setup: EBAY_CLIENT_ID + EBAY_CLIENT_SECRET in env vars.
Docs: https://developer.ebay.com/api-docs/buy/browse/resources/item_summary/methods/search

Prompt 15:
  * fieldgroups=EXTENDED → shortDescription (condition + item aspects), so the
    Zeta filter sees more than the title
  * X-EBAY-C-ENDUSERCTX contextualLocation=country=RO → shippingOptions tell us
    whether the seller ships to Romania
  * bare "zeta" query restricted to Musical Instruments & Gear (category 619)
  * 16 configured marketplaces; unsupported ones answer 400 once and are skipped
  * Original RO-context searches plus a protected whole-market pass (same terms/pages)
  * One description search per marketplace: "Electric violin" whose maker is
    named only in the seller's text never matches a title query
"""

from keywords import market_queries, VIOLIN_WORDS

import httpx
import logging
import base64
import time
from scrapers.base import BaseScraper
from config import Config
from provider_state import claim_window, reserve_work
from work_context import work_kind
from native_candidates import card_hints

log = logging.getLogger(__name__)

OAUTH_URL = "https://api.ebay.com/identity/v1/oauth2/token"
BROWSE_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
OAUTH_SCOPE = "https://api.ebay.com/oauth/api_scope"

# Verified 2026-09-07: MY, TW, PH answer 409 "marketplace is not supported".
MARKETPLACES = [
    "EBAY_US", "EBAY_GB", "EBAY_DE", "EBAY_FR", "EBAY_IT", "EBAY_ES", "EBAY_AU", "EBAY_CA",
    "EBAY_AT", "EBAY_CH", "EBAY_NL", "EBAY_PL", "EBAY_IE", "EBAY_BE", "EBAY_SG", "EBAY_HK",
]

# searchInDescription is documented for item_summary/search since Browse v1.3.0.
MARKET_LANGUAGE = {"EBAY_DE": "de", "EBAY_AT": "de", "EBAY_CH": "de", "EBAY_FR": "fr", "EBAY_BE": "fr",
                   "EBAY_IT": "it", "EBAY_ES": "es", "EBAY_NL": "nl", "EBAY_PL": "pl"}


def description_queries(marketplace: str) -> list:
    language = MARKET_LANGUAGE.get(marketplace)
    words = ["violin"] + ([VIOLIN_WORDS[language]] if language else [])
    return [f"zeta {word}" for word in words + (["Violine"] if language == "de" else [])]


# (query, category_ids or "")
MAX_PAGES = 2  # 100 newest results per query and marketplace


class EbayScraper(BaseScraper):
    name = "eBay"

    def __init__(self, client_id: str, client_secret: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self._token: str = ""
        self._token_expires: float = 0.0

    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    async def _get_token(self, client: httpx.AsyncClient) -> str:
        now = time.time()
        if self._token and now < self._token_expires:
            return self._token
        if not self.is_configured():
            return ""
        credentials = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode()
        try:
            resp = await client.post(
                OAUTH_URL,
                headers={"Content-Type": "application/x-www-form-urlencoded",
                         "Authorization": f"Basic {credentials}"},
                data={"grant_type": "client_credentials", "scope": OAUTH_SCOPE},
                timeout=15,
            )
            if resp.status_code != 200:
                log.error(f"eBay OAuth failed: {resp.status_code} — {resp.text[:300]}")
                return ""
            data = resp.json()
            self._token = data.get("access_token", "")
            self._token_expires = now + int(data.get("expires_in", 7200)) - 1800
            log.info("eBay OAuth token acquired")
            return self._token
        except Exception as e:
            log.error(f"eBay OAuth error: {e}")
            return ""

    async def search(self) -> list:
        if not self.is_configured():
            log.warning("eBay CLIENT_ID or CLIENT_SECRET not set — skipping eBay.")
            self.skipped = True
            return []

        results = []
        seen_ids = set()
        self.coverage_stats = {'contexts': {'RO': {'attempts': 0, 'raw': 0},
                                            'global': {'attempts': 0, 'raw': 0, 'state': 'not_started'}}}

        async with self.make_client(timeout=20, follow_redirects=True) as client:
            token = await self._get_token(client)
            if not token:
                return []

            for marketplace in MARKETPLACES:
                marketplace_ok = True
                for kw, category in [(q, "619") for q in market_queries(broad=True, limit=10)]:
                    if not marketplace_ok:
                        break
                    # Newest first + up to MAX_PAGES pages so a relevant item ranked
                    # 51st by "best match" is not invisible.
                    for page in range(MAX_PAGES):
                        params = {"q": kw, "limit": 50, "offset": page * 50, "fieldgroups": "EXTENDED",
                                  "sort": "newlyListed", "filter": "buyingOptions:{FIXED_PRICE|AUCTION}"}
                        if category:
                            params["category_ids"] = category
                        more = await self._page(client, token, marketplace, kw, params, seen_ids, results)
                        if more is None:          # auth/marketplace problem → stop this marketplace
                            marketplace_ok = False
                            break
                        if not more:
                            break

            # RO end-user context can hide offers which do not ship directly
            # to Romania. Keep every original RO request/shipping observation,
            # then add the same complete plan without a shipping context.
            auxiliary = work_kind.get() != 'core'
            guard = 'ebay:global:aux:last_run' if auxiliary else 'ebay:global:last_run'
            if claim_window(guard, 10 * 3600):
                self.coverage_stats['contexts']['global']['state'] = 'fresh'
                self._wide_paused = False
                for marketplace in MARKETPLACES:
                    if self._wide_paused:
                        break
                    marketplace_ok = True
                    for kw in market_queries(broad=True, limit=10):
                        if not marketplace_ok or self._wide_paused:
                            break
                        for page in range(MAX_PAGES):
                            params = {'q': kw, 'limit': 50, 'offset': page * 50, 'fieldgroups': 'EXTENDED',
                                      'sort': 'newlyListed', 'filter': 'buyingOptions:{FIXED_PRICE|AUCTION}', 'category_ids': '619'}
                            more = await self._page(client, token, marketplace, kw, params, seen_ids, results,
                                                    shipping_context=False)
                            if more is None:
                                marketplace_ok = False
                                break
                            if not more:
                                break
                await self._description_pass(client, token, seen_ids, results)
                if self._wide_paused:
                    self.coverage_stats['contexts']['global']['state'] = 'partial; extra allowance/access deferred'
            else:
                self.coverage_stats['contexts']['global']['state'] = 'guarded; original RO plan still attempted'

        log.info(f"eBay Browse API: {len(results)} listings found across {len(MARKETPLACES)} marketplaces")
        return results

    async def _description_pass(self, client, token, seen_ids, results):
        """Newest instrument listings whose title OR seller text names Zeta and a violin."""
        from visual_queries import round_number
        if round_number.get() is not None:
            return
        self.coverage_stats['contexts']['description'] = {'attempts': 0, 'raw': 0}
        for marketplace in MARKETPLACES:
            for kw in description_queries(marketplace):
                if self._wide_paused:
                    return
                params = {'q': kw, 'limit': 50, 'offset': 0, 'fieldgroups': 'EXTENDED', 'sort': 'newlyListed',
                          'filter': 'buyingOptions:{FIXED_PRICE|AUCTION},searchInDescription:true', 'category_ids': '619'}
                if await self._page(client, token, marketplace, kw, params, seen_ids, results,
                                    shipping_context=False, context='description') is None:
                    break

    async def _page(self, client, token, marketplace, kw, params, seen_ids, results, *, shipping_context=True, context=''):
        """Fetch one result page. Returns True if a full page came back (more may
        follow), False if fewer, None to abandon the marketplace."""
        if not hasattr(self, 'failures'):
            self.reset_health()
        for _attempt in range(2):
                    try:
                        described = context == 'description'
                        allowance = ('ebay_description', 1, 3968, 64, 1984) if described else ('ebay_global', 1, 39680, 640, 19840)
                        if not shipping_context and not reserve_work(*allowance, auxiliary=work_kind.get() != 'core'):
                            self._wide_paused = True
                            self.content_failures.append('eBay global: extra allowance deferred; original RO searches retained')
                            return None
                        context = context or ('RO' if shipping_context else 'global')
                        if not hasattr(self, 'coverage_stats'):
                            self.coverage_stats = {'contexts': {'RO': {'attempts': 0, 'raw': 0}, 'global': {'attempts': 0, 'raw': 0}}}
                        self.coverage_stats['contexts'][context]['attempts'] += 1
                        self.record_discovery_query(f'{kw!r} marketplace={marketplace} context={context} category={params.get("category_ids")} offset={params.get("offset")}')
                        headers = {'Authorization': f'Bearer {self._token or token}', 'X-EBAY-C-MARKETPLACE-ID': marketplace}
                        if shipping_context:
                            headers['X-EBAY-C-ENDUSERCTX'] = 'contextualLocation=country=RO'
                        resp = await client.get(
                            BROWSE_URL,
                            headers=headers,
                            params=params,
                        )

                        if resp.status_code == 401:
                            self._token = ""
                            token = await self._get_token(client)
                            if not token:
                                return None
                            continue  # retry once with the fresh token
                        if resp.status_code == 429:
                            log.warning(f"eBay rate limit hit on {marketplace}")
                            if not shipping_context:
                                self._wide_paused = True
                                self.content_failures.append('eBay global: HTTP429; extra pass paused without retry')
                            return None
                        if described and resp.status_code == 400:
                            # Optional extra search: a site without it is not a broken eBay.
                            self.failures.pop()
                            self.requests_recovered += 1
                            unsupported = self.coverage_stats['contexts'][context].setdefault('unsupported', [])
                            unsupported.append(marketplace)
                            log.warning("eBay %s: description search refused: %s", marketplace, resp.text[:200])
                            return None
                        if resp.status_code in (400, 409) and "marketplace" in resp.text.lower():
                            log.info(f"eBay {marketplace}: not supported by Browse API — skipping")
                            return None
                        if resp.status_code != 200:
                            log.warning(f"eBay {marketplace} '{kw}': HTTP {resp.status_code} — {resp.text[:200]}")
                            return False

                        payload = resp.json()
                        items = payload.get('itemSummaries') if isinstance(payload, dict) else None
                        if items is None and isinstance(payload, dict) and type(payload.get('total')) is int and payload['total'] == 0:
                            items = []  # actual eBay empty-result contract
                        if not isinstance(items, list) or payload.get('errors') or not items and payload.get('total', 0) != 0:
                            self.content_failures.append(f'eBay {context}: invalid/incomplete search schema')
                            return False
                        self.fetched += len(items)
                        self.coverage_stats['contexts'][context]['raw'] += len(items)

                        for item in items:
                            try:
                                listing = self._card(item, marketplace, kw, shipping_context, seen_ids)
                            except (ValueError, TypeError, AttributeError, KeyError, IndexError):
                                self.content_failures.append(f'eBay {context}: invalid row retained as partial coverage')
                                continue
                            if listing is not None:
                                results.append(listing)
                        return len(items) >= 50
                    except Exception as e:
                        log.warning(f"eBay {marketplace} '{kw}' error: {e}")
                        return False
        return False

    def _card(self, item, marketplace, kw, shipping_context, seen_ids) -> dict | None:
        if not isinstance(item, dict):
            raise ValueError('invalid row')
        ebay_item_id = item.get("itemId", "")
        url = item.get("itemWebUrl", "")
        if not url or not ebay_item_id:
            return None
        # Dedup on eBay's itemId — the same item has different URLs per marketplace
        unique_id = self._make_id("ebay", ebay_item_id)
        if unique_id in seen_ids:
            return None
        seen_ids.add(unique_id)

        title = item.get("title", "")
        # A pure auction can carry only its current bid.
        price_obj = item.get("price") or item.get("currentBidPrice") or {}
        price = f"{price_obj.get('value', '?')} {price_obj.get('currency', '')}".strip()
        condition = item.get("condition", "")
        loc = item.get("itemLocation", {}) or {}
        location = ", ".join(p for p in [loc.get("city", ""), loc.get("country", "")] if p)
        description = item.get("shortDescription") or item.get("subtitle") or ""
        image_url = ((item.get("image") or {}).get("imageUrl")
                     or ((item.get("thumbnailImages") or [{}])[0]).get("imageUrl", ""))
        # With contextualLocation=country=RO, shippingOptions are only
        # returned when the seller ships to Romania.
        ships_to_ro = bool(item.get("shippingOptions")) if shipping_context else None

        if self._is_excluded(title):
            return None
        if self._is_excluded_location(location + " " + loc.get("country", "")):
            return None
        if not self._price_in_range(price):
            return None
        if not self._year_in_range(f"{title} {description}"):
            return None

        return {
            "id": unique_id,
            "platform": f"eBay ({marketplace})",
            "title": title,
            "price": price,
            "location": location,
            "url": url,
            "description": description,
            "condition": condition,
            "seller": str((item.get("seller") or {}).get("username") or ""),
            "ships_to_ro": ships_to_ro,
            "date_posted": str(item.get("itemCreationDate") or "")[:10],
            "relevance_score": self._relevance_score(title, description),
            "image_url": image_url,
            "_native_photos": [image_url] + [image.get("imageUrl") for image in
                (item.get("additionalImages") or [])[:35] if isinstance(image,dict)],
            **(card_hints(title, description, kw) or {'_native_search_query': kw, '_query_identity_unverified': True}),
        }
