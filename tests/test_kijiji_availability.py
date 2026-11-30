"""Same-ID stock, legacy withdrawal evidence, and search attribution in Canada."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

import database
import marketplace_status
from filters import classify
from kijiji_availability import removed_redirect
from liveness import is_live
from offer_verifier import inspect_page, verify_offer
from scrapers.kijiji import KijijiScraper


ID = '1746088200'
OTHER = '1744758407'
PATH = '/v-string-instrument/gatineau/very-professional-fine-zeta-midi-5-strings-2001/' + ID
URL = 'https://www.kijiji.ca' + PATH
CATEGORY = 'https://www.kijiji.ca/b-string-instrument/gatineau/c616l1700186'
SEARCH = 'https://www.kijiji.ca/b-canada/zeta-violin/k0l0'


def document(page, props, body=''):
    payload = {'page': page, 'props': {'pageProps': props}, 'messages': {
        'removed': 'This ad is no longer available', 'sold': 'Sold'}}
    return '<main>' + body + '</main><script id="__NEXT_DATA__">' + json.dumps(payload) + '</script>'


def primary(*, ref=ID, row_id=ID, page_id=ID, path=PATH, status='ACTIVE', kind='OFFER',
            title='Zeta MIDI 5 strings 2001', desc='Electric fine Zeta five-string violin, mint condition', body=''):
    field = 'listing(' + json.dumps({'id': ID, 'isExternalId': False}) + ')'
    state = {'ROOT_QUERY': {field: {'__ref': 'StandardListing:' + ref}}, 'StandardListing:' + ID: {
        '__typename': 'StandardListing', 'id': row_id, 'url': path, 'status': status, 'type': kind,
        'title': title, 'description': desc, 'attributes': {'all': [
            {'canonicalName': 'condition', 'values': ['Used - Like new']}]}
    }, 'StandardListing:' + OTHER: {'id': OTHER, 'status': 'SOLD', 'title': 'Other instrument'}}
    return document('/vip/[...params]', {'listingId': page_id, '__APOLLO_STATE__': state}, body)


class KijijiAvailabilityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(database, 'DB_PATH', str(Path(tmp.name) / 'kijiji.db')))

    def examine(self, markup, code=200, final=URL):
        item = {'url': URL, 'title': 'Search result', 'description': 'Old Zeta Jazz Fusion', 'source': 'search'}
        state, reason = inspect_page(item, markup, code, final, checked_at=100)
        return state, item

    def test_translation_and_sold_recommendation_do_not_close_the_primary_offer(self):
        state, item = self.examine(primary(body='<aside class="recommended">Sold</aside>'))
        self.assertEqual(state, 'live')
        self.assertEqual(item['_primary_available_at'], 100)
        self.assertEqual(item['condition'], 'Used - Like new')
        self.assertEqual(classify(item), '')
        self.assertIn('five-string violin', item['description'])
        self.assertEqual(self.examine(primary(body='<section><b>Sold</b></section>'))[0], 'dead')
        for kwargs in [dict(title='Dyson SV25 vacuum', desc='Vacuum cleaner'),
                       dict(title='2013 Centurion sv244', desc='Wakeboard motorboat')]:
            state, item = self.examine(primary(**kwargs))
            self.assertEqual(state, 'live')
            self.assertTrue(classify(item))

    def test_same_id_stock_role_and_missing_or_unrelated_data(self):
        for status, result in [('SOLD','dead'), ('EXPIRED','dead'), ('RESERVED','unknown'), (None,'unknown')]:
            with self.subTest(status=status):
                self.assertEqual(self.examine(primary(status=status))[0], result)
        self.assertEqual(self.examine(primary(kind='WANTED'))[0], 'non_sale')
        for kwargs in [dict(ref=OTHER), dict(row_id=OTHER), dict(page_id=OTHER), dict(path=None),
                       dict(path=PATH.replace(ID, OTHER))]:
            state, item = self.examine(primary(**kwargs))
            self.assertEqual(state, 'unknown')
            self.assertTrue(item.get('_availability_conflict'))
        self.assertEqual(self.examine(primary(title='',desc=''))[0], 'unknown')

    def test_only_exact_kijiji_removal_redirect_proves_an_item_closed(self):
        for item_id in (ID, OTHER):
            self.assertTrue(removed_redirect(URL.replace(ID, item_id), CATEGORY + '?adRemoved=' + item_id))
        for destination in [CATEGORY, CATEGORY+'?adRemoved='+OTHER, CATEGORY+'?adRemoved='+ID+'&adRemoved='+OTHER,
                            CATEGORY.replace('www.kijiji.ca','notkijiji.ca')+'?adRemoved='+ID,
                            CATEGORY.replace('www.','me@www.')+'?adRemoved='+ID,
                            CATEGORY.replace('.ca/', '.ca:8080/')+'?adRemoved='+ID]:
            self.assertFalse(removed_redirect(URL, destination))
            self.assertEqual(self.examine(primary(), final=destination)[0], 'unknown')

    async def test_redirect_or_gone_then_denial_cannot_reopen_but_matching_active_can(self):
        async def check(code, markup='', location=None):
            headers = {'Location':location} if location else {}
            with patch('offer_verifier.public_dns', AsyncMock(return_value=True)), \
                    patch('primary_page_reserve.fresh_primary_page', AsyncMock(return_value=None)):
                async with httpx.AsyncClient(transport=httpx.MockTransport(
                        lambda req: httpx.Response(code, text=markup, headers=headers))) as client:
                    return await verify_offer({'url':URL,'title':'Zeta MIDI 5 strings','source':'search'}, client)
        for code in (302, 404, 410):
            self.assertEqual((await check(code, location=CATEGORY+'?adRemoved='+ID if code==302 else None))[0], 'dead')
            self.assertEqual(marketplace_status.hold(URL), 'closed')
            self.assertEqual((await check(403))[0], 'dead')
            self.assertEqual((await check(200, primary()))[0], 'live')
            self.assertFalse(marketplace_status.hold(URL))

    async def test_legacy_liveness_uses_primary_stock_as_well(self):
        for status, expected in [('ACTIVE', True), ('SOLD', False)]:
            async with httpx.AsyncClient(transport=httpx.MockTransport(
                    lambda req: httpx.Response(200, text=primary(status=status)))) as client:
                self.assertEqual((await is_live(URL, client))[0], expected)

    def test_only_the_old_kijiji_translation_verdict_allows_a_primary_recheck(self):
        db = database.Database()
        self.addCleanup(db.close)
        db.mark_dead('sample', "marker 'This ad is no longer available'")
        self.assertFalse(db.dead_recently('sample', url=URL))
        self.assertTrue(db.dead_recently('sample', url=URL.replace('kijiji.ca','example.com')))
        self.assertTrue(db.dead_recently('sample'))
        db.mark_dead('sample', 'http 410')
        self.assertTrue(db.dead_recently('sample', url=URL))

    def test_fresh_query_echo_is_distinct_from_other_embedded_cards(self):
        field = 'searchResultsPageByUrl:/b-canada/zeta-violin/k0l0'
        query = {'seoUrl':SEARCH, 'keywords':'zeta violin'}
        page = {'searchQuery':query, 'results':{'mainListings({})':[]}}
        state = {'ROOT_QUERY':{field:page}, 'StandardListing:'+OTHER:{'title':'Zeta five string'}}
        for term, verified in [('zeta violin', True), ('electric guitars', False)]:
            query['keywords'] = term
            html = document('/srp/[...categoryOrLocation]', {'__APOLLO_STATE__':state})
            report = {'verified':False}
            self.assertEqual(len(KijijiScraper._extract(html, SEARCH, report)), 1)
            self.assertEqual(report['verified'], verified)
            self.assertEqual(report.get('result_rows'), 0 if verified else None)


if __name__ == '__main__':
    unittest.main()
