"""Searches must reach the requested term, and one bad row must not hide a violin."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx

import database
from filters import classify
from keywords import whole_market_queries, market_queries
from scrapers.ebay import EbayScraper, MARKETPLACES, description_queries
from scrapers.hibid import HiBidScraper
from scrapers.kijiji import KijijiScraper
from scrapers.schibsted import SITES, SchibstedScraper
from scrapers.subito import SubitoScraper


def products(*items):
    """Shape of the current FINN/Tori/DBA/Blocket result page."""
    rows = [{'@type': 'ListItem', 'position': i, 'item': item} for i, item in enumerate(items, 1)]
    data = {'@context': 'https://schema.org', '@type': 'CollectionPage',
            'mainEntity': {'@type': 'ItemList', 'itemListElement': rows}}
    return '<script type="application/ld+json">' + json.dumps(data) + '</script>'


def product(title, item, host='www.dba.dk', price='4500', **extra):
    return {'@type': 'Product', 'name': title, 'description': title,
            'offers': {'@type': 'Offer', 'price': price, 'priceCurrency': 'DKK'},
            'url': f'https://{host}/recommerce/forsale/item/{item}', **extra}


class Case(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dbpatch = patch.object(database, 'DB_PATH', str(Path(self.temp.name) / 'test.db'))
        self.dbpatch.start()

    async def asyncTearDown(self):
        self.dbpatch.stop()
        self.temp.cleanup()

    async def run_scraper(self, scraper, handler):
        original = scraper.make_client
        with patch.object(scraper, 'make_client', side_effect=lambda **kw:
                          original(transport=httpx.MockTransport(handler), **kw)):
            return await scraper.search()


class NordicTests(Case):
    def test_all_four_sites_use_the_same_current_route(self):
        self.assertEqual({(url.split('/', 3)[3], param) for _, url, param, *_ in SITES},
                         {('recommerce/forsale/search', 'q')})

    async def test_local_zeta_violin_query_and_later_rows_survive_a_bad_row(self):
        seen = []

        def handler(request):
            term = request.url.params['q']
            seen.append((request.url.host, term))
            hit = [product('Zeta el-violin', 7), {'@type': 'Product', 'name': 7}, product('Zeta Strados', 8)]
            return httpx.Response(200, text=f'<title>{term} | Til salg</title>'
                                  + (products(*hit) if request.url.host == 'www.dba.dk' else ''))
        scraper = SchibstedScraper()
        found = await self.run_scraper(scraper, handler)
        self.assertEqual({i['title'] for i in found}, {'Zeta el-violin', 'Zeta Strados'})
        self.assertIn(('www.finn.no', 'Zeta fiolin'), seen)
        self.assertIn(('www.blocket.se', 'Zeta fiol'), seen)
        self.assertIn('malformed', scraper.health_error())
        states = {e['state'] for e in scraper.coverage_stats['sites']['FINN'].values()}
        self.assertEqual(states, {'valid'})  # a confirmed zero-result page is healthy

    async def test_redirect_which_drops_the_term_is_not_a_healthy_search(self):
        def handler(request):
            if request.url.params.get('q'):
                return httpx.Response(302, headers={'Location': f'https://{request.url.host}/recommerce/forsale/search'})
            return httpx.Response(200, text='<title>Til salg</title>' + products(product('Zeta køkken', 9)))
        scraper = SchibstedScraper()
        self.assertEqual(await self.run_scraper(scraper, handler), [])
        self.assertIn('redirect changed search', scraper.health_error())
        self.assertEqual(scraper.fetched, 0)

    async def test_page_without_the_term_or_results_is_reported(self):
        scraper = SchibstedScraper()
        await self.run_scraper(scraper, lambda request: httpx.Response(200, text='<title>Er du et menneske?</title>'))
        self.assertIn('not recognised', scraper.health_error())


class QueryTests(unittest.TestCase):
    def test_whole_market_plan_only_adds_the_local_violin_term(self):
        for language, expected in (('it', 'Zeta violino'), ('pl', 'Zeta skrzypce'), ('sv', 'Zeta fiol')):
            regular = market_queries(language, broad=True)
            queries = whole_market_queries(language)
            self.assertEqual(queries[0], expected)
            self.assertEqual([q for q in queries if q in regular], [expected] * (expected in regular) + [q for q in regular if q != expected])

    def test_ebay_description_queries_cover_each_market_language(self):
        self.assertEqual(description_queries('EBAY_US'), ['zeta violin'])
        self.assertEqual(description_queries('EBAY_DE'), ['zeta violin', 'zeta Geige', 'zeta Violine'])
        self.assertLessEqual(2 * sum(len(description_queries(m)) for m in MARKETPLACES), 64)


class EbayDescriptionTests(Case):
    ROW = {'itemId': 'v1|155000000001|0', 'itemWebUrl': 'https://www.ebay.com/itm/155000000001',
           'title': 'Vintage electric violin 5 string', 'condition': 'Used'}

    async def search(self, description, queries=('zeta',)):
        calls = []

        def handler(request):
            if request.url.path.endswith('/oauth2/token'):
                return httpx.Response(200, json={'access_token': 'fixture', 'expires_in': 7200})
            calls.append(request)
            if 'searchInDescription' in request.url.params['filter']:
                return description(request)
            return httpx.Response(200, json={'total': 0})
        scraper = EbayScraper('fixture', 'fixture')
        with patch('scrapers.ebay.market_queries', return_value=list(queries)), \
             patch('scrapers.ebay.MARKETPLACES', ['EBAY_US', 'EBAY_GB']):
            return scraper, await self.run_scraper(scraper, handler), calls

    async def test_brand_only_in_the_sellers_text_becomes_a_candidate_for_the_item_page(self):
        scraper, found, calls = await self.search(
            lambda request: httpx.Response(200, json={'total': 2, 'itemSummaries': [{'title': ['bad']}, self.ROW]}))
        self.assertEqual([i['title'] for i in found], [self.ROW['title']])
        self.assertTrue(found[0]['_query_identity_unverified'])
        self.assertEqual(classify({**found[0], 'description': 'Made by Zeta in Oakland, plays well.'}), '')
        extra = [c for c in calls if 'searchInDescription' in c.url.params['filter']]
        self.assertEqual(extra[0].url.params['filter'], 'buyingOptions:{FIXED_PRICE|AUCTION},searchInDescription:true')
        self.assertEqual(len(extra), 2)

    async def test_refused_optional_search_leaves_ebay_healthy_and_visible(self):
        scraper, _, _ = await self.search(lambda request: httpx.Response(400, json={'errors': [{'errorId': 12000}]}))
        self.assertEqual(scraper.health_error(), '')
        self.assertEqual(scraper.coverage_stats['contexts']['description']['unsupported'], ['EBAY_US', 'EBAY_GB'])

    def test_pure_auction_shows_its_current_bid(self):
        row = {**self.ROW, 'currentBidPrice': {'value': '410.00', 'currency': 'USD'}}
        self.assertEqual(EbayScraper('a', 'b')._card(row, 'EBAY_US', 'zeta', False, set())['price'], '410.00 USD')


class RowIsolationTests(Case):
    async def test_hibid_keeps_later_lots_and_labels_canadian_bids(self):
        lots = [{'id': 1, 'lead': ['bad']},
                {'id': 2, 'lead': 'Zeta electric violin', 'lotState': {'status': 'OPEN', 'bidCount': 2, 'highBid': 310},
                 'auction': {'auctioneer': {'name': 'House', 'city': 'Guelph', 'country': 'Canada'}}}]
        scraper = HiBidScraper()
        found = await self.run_scraper(scraper, lambda request: httpx.Response(
            200, json={'data': {'lotSearch': {'pagedResults': {'results': lots}}}}))
        self.assertEqual([i['price'] for i in found], ['310 CAD (current bid)'])
        self.assertIn('malformed', scraper.health_error())

    async def test_hibid_missing_result_list_is_not_an_empty_market(self):
        scraper = HiBidScraper()
        await self.run_scraper(scraper, lambda request: httpx.Response(200, json={'data': {'lotSearch': None}}))
        self.assertIn('result list missing', scraper.health_error())

    async def test_subito_distinguishes_layout_change_from_no_ads(self):
        def page(items):
            data = {'props': {'pageProps': {'initialState': {'items': items}}}}
            return httpx.Response(200, text='<script id="__NEXT_DATA__">' + json.dumps(data) + '</script>')
        scraper = SubitoScraper()
        self.assertEqual(await self.run_scraper(scraper, lambda request: page({'originalList': []})), [])
        self.assertEqual(scraper.health_error(), '')
        scraper = SubitoScraper()
        await self.run_scraper(scraper, lambda request: page({}))
        self.assertIn('result list missing', scraper.health_error())
        ad = {'subject': 'Violino Zeta Strados', 'body': 'usato', 'urls': {'default': 'https://www.subito.it/a-1.htm'}}
        scraper = SubitoScraper()
        found = await self.run_scraper(scraper, lambda request: page({'originalList': [{'subject': 5, 'urls': 3}, ad]}))
        self.assertEqual([i['title'] for i in found], ['Violino Zeta Strados'])

    async def test_kijiji_bad_card_does_not_hide_the_next(self):
        state = {'StandardListing:1': {'id': 1, 'title': 'Zeta', 'url': '/v-1', 'location': 'text'},
                 'StandardListing:2': {'id': 2, 'title': 'Zeta violin', 'url': '/v-2'}}
        page = '<script id="__NEXT_DATA__">' + json.dumps({'props': {'pageProps': {'__APOLLO_STATE__': state}}}) + '</script>'
        found = await self.run_scraper(KijijiScraper(), lambda request: httpx.Response(200, text=page))
        self.assertEqual([i['title'] for i in found], ['Zeta violin'])


if __name__ == '__main__':
    unittest.main()
