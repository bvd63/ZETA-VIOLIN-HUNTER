"""Native discovery cards must reach primary verification, never become alerts alone.

All HTTP is simulated and each test owns a temporary SQLite database.
"""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import database
from config import Config
from discovery_queue import DiscoveryQueue
from offer_verifier import inspect_page
from scrapers.marktplaats import MarktplaatsScraper
from scrapers.kijiji import KijijiScraper
from scrapers.olx import OlxScraper


class Response:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload
        self.text = payload if isinstance(payload, str) else json.dumps(payload)

    def json(self):
        return self.payload


class Client:
    def __init__(self, payload):
        self.response = Response(payload)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def get(self, *args, **kwargs):
        return self.response


async def adapter_cards(kind, title, query='Zeta'):
    if kind == 'marktplaats':
        scraper = MarktplaatsScraper()
        card = {'itemId': '123456', 'title': title, 'description': '',
                'vipUrl': '/v/muziek-en-instrumenten/violen/m123456'}
        with patch('scrapers.marktplaats.market_queries', return_value=[query]), \
             patch('scrapers.marktplaats.SITES', [('Marktplaats', 'https://www.marktplaats.nl', 'Netherlands')]), \
             patch.object(scraper, 'make_client', return_value=Client({'listings': [card]})):
            return scraper, await scraper.search()
    if kind == 'kijiji':
        scraper = KijijiScraper()
        card = {'id': '123456', 'title': title, 'description': '', 'url': '/v-violin/123456'}
        state = {'props': {'pageProps': {'__APOLLO_STATE__': {'StandardListing:123456': card}}}}
        page = '<script id="__NEXT_DATA__">' + json.dumps(state) + '</script>'
        with patch('scrapers.kijiji.market_queries', return_value=[query]), \
             patch.object(scraper, 'make_client', return_value=Client(page)):
            return scraper, await scraper.search()
    scraper = OlxScraper()
    card = {'id': '123456', 'title': title, 'description': '',
            'url': 'https://www.olx.pl/d/oferta/violin-ID123456.html'}
    with patch('scrapers.olx.whole_market_queries', return_value=[query]), \
         patch('scrapers.olx.SITES', [('OLX PL', 'www.olx.pl', 'Poland', 'pl')]), \
         patch.object(scraper, 'make_client', return_value=Client({'data': [card]})):
        return scraper, await scraper.search()


def product_page(title='Zeta Jazz Fusion JV-4 violin', body='Used Zeta 4 string electric violin for sale'):
    return f'<main><h1>{title}</h1><div id="description">{body}</div><p>Price €1500</p></main>'


class NativeRecallTests(unittest.IsolatedAsyncioTestCase):
    async def test_marktplaats_bad_row_keeps_later_violin_and_real_query_counts(self):
        import httpx
        scraper = MarktplaatsScraper()
        offer = {'itemId': 'm2465082144', 'title': 'Zeta Jazz Viool 5 Snaren',
                 'vipUrl': '/v/violen/m2465082144-zeta', 'location': 'broken',
                 'pictures': {'bad': True}, 'priceInfo': 'unknown'}
        def response(req):
            if req.url.host == 'www.2dehands.be':
                return httpx.Response(403)
            if req.url.params['query'] == 'strados':
                return httpx.Response(200, json={'listings': []})
            return httpx.Response(200, json={'listings': [None, offer], 'originalQuery': 'zeta'})
        client = scraper.make_client(transport=httpx.MockTransport(response))
        with patch('scrapers.marktplaats.market_queries', return_value=['zeta', 'strados']), \
                patch.object(scraper, 'make_client', return_value=client):
            items = await scraper.search()
        self.assertEqual([(x['title'], x['price'], x['location']) for x in items],
                         [('Zeta Jazz Viool 5 Snaren', 'N/A', 'Netherlands')])
        self.assertEqual((scraper.discovery_queries_attempted, scraper.requests_attempted,
                          scraper.requests_ok, scraper.fetched), (4, 4, 2, 2))
        sites = scraper.coverage_stats['sites']
        self.assertEqual(sites['Marktplaats']['zeta']['invalid'], 1)
        self.assertEqual(sites['Marktplaats']['zeta']['state'], 'partial')
        self.assertEqual(sites['Marktplaats']['strados']['state'], 'valid')
        self.assertEqual(sites['2dehands']['zeta']['state'], 'http_error')
        self.assertIn('403', scraper.health_error())
        self.assertIn('malformed', scraper.health_error())

    async def test_marktplaats_partial_page_and_query_evidence(self):
        scraper = MarktplaatsScraper()
        first = {'itemId': 'm123456', 'description': 'Zeta Jazz Fusion JV5',
                 'vipUrl': '/v/violen/m123456-zeta'}
        full = {**first, 'title': 'Zeta Jazz Fusion'}
        generic = {**first, 'itemId': 'm123457', 'description': 'electric violin',
                   'vipUrl': '/v/violen/m123457-electric'}
        client = Client({})
        client.get = AsyncMock(side_effect=[
            Response({'error': 'missing listings'}),
            Response({'listings': [first, {**full, 'itemId': 'm123458', 'vipUrl': ''}],
                      'hasErrors': True}),
            Response({'listings': [full, generic], 'originalQuery': 'keyboards'}),
        ])
        with patch('scrapers.marktplaats.SITES', [('Marktplaats', 'https://www.marktplaats.nl', 'Netherlands')]), \
                patch('scrapers.marktplaats.market_queries', return_value=['JV5', 'Jazz Fusion', 'Zeta']), \
                patch.object(scraper, 'make_client', return_value=client):
            items = await scraper.search()
        self.assertEqual([v['title'] for v in items], ['Zeta Jazz Fusion'])
        states = scraper.coverage_stats['sites']['Marktplaats']
        self.assertEqual([v['state'] for v in states.values()], ['invalid_page', 'partial', 'partial'])
        self.assertEqual(states['Jazz Fusion']['invalid'], 1)
        self.assertIn('hasErrors', scraper.health_error())
        self.assertIn('echo mismatch', scraper.health_error())
        self.assertFalse(items[0]['_query_identity_unverified'])

    async def test_marktplaats_rejects_redirected_landing_and_unreadable_json(self):
        import httpx
        scraper = MarktplaatsScraper()
        def response(req):
            if req.url.path == '/search':
                return httpx.Response(200, json={'listings': []})
            if req.url.params.get('query') == 'zeta':
                return httpx.Response(302, headers={'Location': '/search'})
            return httpx.Response(200, text='<html>Invalid JSON</html>')
        client = scraper.make_client(transport=httpx.MockTransport(response))
        with patch('scrapers.marktplaats.SITES', [('2dehands', 'https://www.2dehands.be', 'Belgium')]), \
                patch('scrapers.marktplaats.market_queries', return_value=['zeta', 'strados']), \
                patch.object(scraper, 'make_client', return_value=client):
            self.assertEqual(await scraper.search(), [])
        states = scraper.coverage_stats['sites']['2dehands']
        self.assertEqual(states['zeta']['state'], 'redirect_mismatch')
        self.assertEqual(states['strados']['state'], 'JSONDecodeError')
        self.assertEqual(scraper.discovery_queries_attempted, 2)
        self.assertIn('redirect', scraper.health_error())

    async def test_olx_keeps_instruments_after_malformed_rows_and_counts_requests(self):
        scraper = OlxScraper()
        offer = {'id': 42, 'title': 'Zeta Jazz Fusion JV5', 'description': 'Używane skrzypce',
                 'url': 'https://www.olx.pl/d/oferta/skrzypce-IDabc.html', 'params': [None],
                 'location': {'city': 'unknown'}, 'photos': [{'link': 3}]}
        pages = [Response({'data': [None, offer]}), Response({'data': []}), Response({'message': 'unavailable'})]
        client = Client({})
        client.get = AsyncMock(side_effect=pages)
        with patch('scrapers.olx.whole_market_queries', return_value=['zeta', 'strados', 'JV5']), \
                patch('scrapers.olx.SITES', [('OLX PL', 'www.olx.pl', 'Poland', 'pl')]), \
                patch.object(scraper, 'make_client', return_value=client):
            items = await scraper.search()
        self.assertEqual([(i['title'], i['price'], i['location']) for i in items],
                         [('Zeta Jazz Fusion JV5', 'N/A', 'Poland')])
        self.assertEqual(scraper.fetched, 2)
        self.assertEqual(scraper.discovery_queries_attempted, 3)
        terms = scraper.coverage_stats['countries']['OLX PL']
        self.assertEqual([r['state'] for r in terms.values()], ['partial', 'valid', 'invalid_page'])
        self.assertEqual(terms['zeta']['invalid'], 1)
        self.assertTrue(scraper.health_error())

    async def test_olx_description_only_lead_and_richer_duplicate(self):
        scraper = OlxScraper()
        base = {'id': 17, 'url': 'https://www.olx.pl/d/oferta/jv5-IDx.html'}
        first = {**base, 'title': '', 'description': 'Zeta Jazz Fusion JV5 skrzypce'}
        richer = {**first, 'title': 'Zeta Jazz Fusion JV5'}
        another = {**first, 'id': 18, 'url': 'https://www.olx.pl/d/oferta/jv5-IDy.html'}
        client = Client({})
        client.get = AsyncMock(side_effect=[Response({'data': [first, another]}), Response({'data': [richer]})])
        with patch('scrapers.olx.whole_market_queries', return_value=['zeta', 'Jazz Fusion']), \
                patch('scrapers.olx.SITES', [('OLX PL', 'www.olx.pl', 'Poland', 'pl')]), \
                patch.object(scraper, 'make_client', return_value=client):
            items = await scraper.search()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]['title'], richer['title'])
        self.assertFalse(items[0]['_query_identity_unverified'])
        self.assertTrue(items[1]['_query_identity_unverified'])

    async def test_olx_refusal_and_wrong_country_do_not_count_as_empty_searches(self):
        import httpx
        request = httpx.Request('GET', 'https://www.olx.pl/api/v1/offers/?query=zeta')
        redirected = httpx.Response(200, json={'data': []}, request=request)
        redirected.history = [httpx.Response(302)]
        client = Client({})
        client.get = AsyncMock(side_effect=[httpx.Response(403), redirected])
        scraper = OlxScraper()
        with patch('scrapers.olx.whole_market_queries', return_value=['zeta']), \
                patch('scrapers.olx.SITES', [('OLX PL', 'www.olx.pl', 'Poland', 'pl'),
                                             ('OLX PT', 'www.olx.pt', 'Portugal', 'pt')]), \
                patch.object(scraper, 'make_client', return_value=client):
            self.assertEqual(await scraper.search(), [])
        pl, pt = scraper.coverage_stats['countries'].values()
        self.assertEqual(pl['zeta'], {'state': 'http_error', 'http': 403})
        self.assertEqual(pt['zeta']['state'], 'redirect_mismatch')
        self.assertEqual(scraper.discovery_queries_attempted, 2)

    async def test_new_strong_web_preference_and_oldest_fairness(self):
        scraper = MarktplaatsScraper()
        namespace = 'search:' + scraper.name
        old = [{'url': f'https://example.com/item/homonym-{n}', 'title': 'Zeta racing handlebar',
                'source': 'search', '_discovery_priority': 1} for n in range(80)]
        preferred = {'id': 'web-preferred', 'url': 'https://example.com/item/web-preferred',
                     'title': 'Zeta Jazz Fusion JLP electric violin', 'description': '', 'source': 'search'}
        with DiscoveryQueue(namespace) as queue:
            queue.put(old)
            for n, item in enumerate(old):
                queue.conn.execute('UPDATE discovery_queue SET created=?,next_attempt=? WHERE namespace=? AND key=?',
                                   (n + 1, n + 1, namespace, item['url']))
            queue.conn.commit()
        scraper.search = AsyncMock(return_value=[preferred])
        with patch('main.MAX_LIVENESS_CHECKS', 20), \
             patch('main._verify_search_hits', new_callable=AsyncMock, return_value=[]) as verify:
            await self.main._run_scraper_with_resilience(scraper, self.db, self.prices, asyncio.Semaphore(1))
        selected = verify.await_args.args[0]
        selected_urls = {item['url'] for item in selected}
        self.assertEqual(len(selected), 20)
        self.assertIn(preferred['url'], selected_urls)
        self.assertTrue({item['url'] for item in old[:5]} <= selected_urls)
        self.assertEqual(preferred.get('_discovery_priority'), 0)
        with DiscoveryQueue(namespace) as queue:
            self.assertEqual(queue.conn.execute('SELECT count(*) FROM discovery_queue WHERE namespace=?',
                                               (namespace,)).fetchone()[0], 81)

    async def test_first_reads_share_web_slots_with_artist_pages_and_oldest_leads(self):
        namespace = 'search:real-offer-first-check'
        bio = [{'url':f'https://example.com/artist/ponty-{i}', 'title':'Jean-Luc Ponty biography',
                '_discovery_priority':0} for i in range(20)]
        offers = [{'url':f'https://example.com/item/violin-{i}', 'title':'Zeta Strados violon',
                   '_discovery_priority':1} for i in range(5)]
        delivered = dict(offers[0],url='https://example.com/item/delivered',_discovery_priority=3)
        leased = dict(offers[0],url='https://example.com/item/leased')
        recheck = dict(offers[0],url='https://example.com/item/recheck')
        sculpture = dict(offers[0],url='https://example.com/item/bronze',title='Modernist Bronze Violin Sculpture')
        closed = dict(offers[0],url='https://reverb.com/item/888888-old-violin')
        previously_verified = dict(offers[0],url='https://example.com/item/other-source-verified')
        from provider_state import write
        from candidate_audit import record_candidate
        write('availability:indexed_closed:reverb:888888', {'reason':'Reverb primary SOLD'})
        record_candidate(previously_verified,'live','previous verified page')
        record_candidate(offers[0],'unknown','previous source could not read')
        records = bio + [delivered,leased,recheck,sculpture,closed,previously_verified] + offers
        with DiscoveryQueue(namespace) as queue:
            queue.put(records)
            for i, item in enumerate(records):
                queue.conn.execute('UPDATE discovery_queue SET next_attempt=?,created=?,attempts=? WHERE namespace=? AND key=?',
                                   (200 if item==leased else i, i, int(item==recheck), namespace, item['url']))
            queue.conn.commit()
        with DiscoveryQueue(namespace) as queue:
            selected = [x['url'] for x in queue.claim(12,now=100)]
            self.assertEqual(len(set(selected)),12)
            self.assertEqual(selected[:3], [x['url'] for x in bio[:3]])
            self.assertEqual(selected[3:6], [x['url'] for x in offers[:3]])
            self.assertEqual(selected[6:], [x['url'] for x in bio[3:9]])
            self.assertEqual(queue.conn.execute('SELECT count(*) FROM discovery_queue WHERE namespace=?',(namespace,)).fetchone()[0],len(records))
            second = {x['url'] for x in queue.claim(12,now=100)}
            self.assertFalse(set(selected) & second)
            self.assertTrue({x['url'] for x in offers[3:]} <= second)

    async def test_legacy_web_preference_promotes_due_but_not_delivered_or_leased(self):
        namespace = 'search:legacy-web-priority'
        old = [{'url': f'https://example.com/item/legacy-noise-{n}', 'title': 'Zeta racing handlebar',
                'source': 'search', '_discovery_priority': 2} for n in range(80)]
        preferred = {'url': 'https://example.com/item/legacy-jlp', 'title': 'Zeta JLP violin',
                     'source': 'search', '_discovery_priority': 2}
        delivered = {**preferred, 'url': 'https://example.com/item/delivered', '_discovery_priority': 3}
        leased = {**preferred, 'url': 'https://example.com/item/leased'}
        with DiscoveryQueue(namespace) as queue:
            queue.put(old + [preferred, delivered, leased])
            for n, item in enumerate(old + [preferred, delivered]):
                queue.conn.execute('UPDATE discovery_queue SET created=?,next_attempt=? WHERE namespace=? AND key=?',
                                   (n + 1, n + 1, namespace, item['url']))
            queue.conn.execute('UPDATE discovery_queue SET next_attempt=9999999999,attempts=3 WHERE namespace=? AND key=?',
                               (namespace, leased['url']))
            queue.conn.commit()
        with DiscoveryQueue(namespace) as queue:
            selected = queue.claim(20)
            urls = {item['url'] for item in selected}
            self.assertIn(preferred['url'], urls)
            self.assertTrue({item['url'] for item in old[:5]} <= urls)
            self.assertNotIn(delivered['url'], urls)
            self.assertNotIn(leased['url'], urls)
            rows = dict(queue.conn.execute('SELECT key,priority FROM discovery_queue WHERE namespace=?', (namespace,)))
            self.assertEqual(rows[preferred['url']], 0)
            self.assertEqual(rows[delivered['url']], 3)
            self.assertEqual(rows[leased['url']], 2)
            self.assertEqual(queue.conn.execute('SELECT next_attempt,attempts FROM discovery_queue WHERE namespace=? AND key=?',
                                               (namespace, leased['url'])).fetchone(), (9999999999, 3))
            self.assertEqual(len(rows), 83)

    async def test_existing_native_backlog_reprioritizes_without_rediscovery_or_lease_reset(self):
        namespace='search:legacy-native-priority'
        old=[{'url':f'https://example.com/item/old-{n}', 'title':'ZETA RACING handlebar',
              '_native_card_source':'MercariJP', '_discovery_priority':2} for n in range(80)]
        preferred={'url':'https://example.com/item/old-jv4','title':'JV-4',
                   '_native_card_source':'MercariJP','_discovery_priority':2}
        leased={**preferred,'url':'https://example.com/item/still-leased','title':'JLP5'}
        with DiscoveryQueue(namespace) as queue:
            queue.put(old+[preferred,leased])
            queue.conn.execute('UPDATE discovery_queue SET next_attempt=9999999999,attempts=3 WHERE namespace=? AND key=?',
                               (namespace,leased['url']))
            queue.conn.commit()
        with DiscoveryQueue(namespace) as queue:  # restart without any new put
            selected=queue.claim(20)
            self.assertIn(preferred['url'],{x['url'] for x in selected})
            self.assertNotIn(leased['url'],{x['url'] for x in selected})
            self.assertTrue(any('/old-0' in x['url'] for x in selected))
            self.assertEqual(queue.conn.execute('SELECT priority FROM discovery_queue WHERE namespace=? AND key=?',
                                               (namespace,preferred['url'])).fetchone()[0],0)
            self.assertEqual(queue.conn.execute('SELECT next_attempt,attempts FROM discovery_queue WHERE namespace=? AND key=?',
                                               (namespace,leased['url'])).fetchone(),(9999999999,3))
            self.assertEqual(queue.conn.execute('SELECT count(*) FROM discovery_queue WHERE namespace=?',
                                               (namespace,)).fetchone()[0],82)

    async def test_sparse_preferred_models_are_not_buried_by_homonym_backlog(self):
        from native_candidates import detail_priority
        from keywords import preference_matches
        preferred = ['JV-4','JV 5','JV44','JV-45','JVS 4','JLP5','Jean Luc Ponty','Zeta sunburst','Zeta Jazz Fusion']
        items = [{'url':f'https://example.com/item/noise-{n}', 'title':'ZETA RACING handlebar',
                  'description':'', '_discovery_priority':2} for n in range(80)]
        for number,title in enumerate(preferred + ['Electric violin','Zeta','Zeta Strados violin']):
            item={'url':f'https://example.com/item/instrument-{number}', 'title':title, 'description':''}
            item['_discovery_priority']=detail_priority(item)
            items.append(item)
        for title in preferred:
            self.assertTrue(preference_matches({'title':title}),title)
        self.assertEqual(detail_priority({'title':'Zeta Strados sunburst violin'}),1)
        self.assertEqual(detail_priority({'title':'Zeta SV244'}),1)
        self.assertEqual(detail_priority({'title':'Rare instrument','description':'Zeta CV44'}),1)
        self.assertEqual(detail_priority({'title':'Instrument','brand':'Zeta','model':'SV244'}),1)
        with DiscoveryQueue('search:priority-regression') as queue:
            queue.put(items)
            selected=queue.claim(20)
            self.assertTrue({x['url'] for x in items[80:]} <= {x['url'] for x in selected})
            self.assertTrue(any('noise-' in x['url'] for x in selected))
            self.assertEqual(queue.conn.execute('SELECT count(*) FROM discovery_queue WHERE namespace=?',
                                              (queue.namespace,)).fetchone()[0],len(items))

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(database, 'DB_PATH', str(Path(self.tmp.name) / 'native.db'))
        self.db_patch.start()
        import main
        self.main = main
        from price_tracker import PriceTracker
        self.db = database.Database()
        with DiscoveryQueue('search:setup'):
            pass
        self.prices = PriceTracker()

    async def asyncTearDown(self):
        self.prices.close()
        self.db.close()
        self.db_patch.stop()
        self.tmp.cleanup()

    async def run_card(self, kind, title, page=None, state=None):
        scraper, cards = await adapter_cards(kind, title)
        self.assertEqual(len(cards), 1, f'{kind}: candidate not retained from query')
        scraper.search = AsyncMock(return_value=cards)
        async def verify(item, _http):
            if state:
                return 'unknown', state
            return inspect_page(item, page, 200, item['url'])
        with patch('main.verify_offer', side_effect=verify) as primary, patch.object(Config, 'SCRAPER_RETRIES', 0):
            result = await self.main._run_scraper_with_resilience(scraper, self.db, self.prices, asyncio.Semaphore(1))
        return scraper, cards[0], result, primary

    async def test_incomplete_brand_and_model_cards_are_verified(self):
        for kind, title in [('marktplaats', 'Zeta'), ('kijiji', 'JV-4'), ('olx', 'Zeta')]:
            with self.subTest(adapter=kind):
                self.db.conn.execute('DELETE FROM pending_alerts')
                self.db.conn.execute('DELETE FROM discovery_queue')
                self.db.conn.commit()
                scraper, card, result, primary = await self.run_card(kind, title, product_page())
                self.assertEqual(len(result['new']), 1)
                self.assertEqual([x['url'] for x in self.db.pending()], [card['url']])
                self.assertFalse(self.db.was_url_alerted(card['url']))

    async def test_generic_violin_returned_by_brand_query_reaches_primary(self):
        for kind in ('marktplaats', 'kijiji', 'olx'):
            with self.subTest(adapter=kind):
                self.db.conn.execute('DELETE FROM pending_alerts')
                self.db.conn.execute('DELETE FROM discovery_queue')
                self.db.conn.commit()
                scraper, card, result, primary = await self.run_card(kind, 'Electric violin', product_page())
                self.assertEqual(len(result['new']), 1)
                self.assertEqual([x['url'] for x in self.db.pending()], [card['url']])

    async def test_generic_violin_from_unrelated_query_is_not_broadly_admitted(self):
        for kind in ('marktplaats', 'kijiji', 'olx'):
            with self.subTest(adapter=kind):
                _, cards = await adapter_cards(kind, 'Electric violin', query='Yamaha')
                self.assertEqual(cards, [])

    async def test_primary_accessory_album_or_other_product_never_enters_outbox(self):
        examples = [('Zeta pickup', 'Zeta violin pickup for sale'),
                    ('Jean-Luc Ponty CD', 'Zeta violin music album for sale'),
                    ('Zeta coffee table', 'Wood coffee table for sale')]
        for kind, (title, body) in zip(('marktplaats', 'kijiji', 'olx'), examples):
            with self.subTest(adapter=kind):
                self.db.conn.execute('DELETE FROM pending_alerts')
                self.db.conn.execute('DELETE FROM discovery_queue')
                self.db.conn.commit()
                _, _, result, primary = await self.run_card(kind, 'Zeta', product_page(title, body))
                primary.assert_awaited_once()
                self.assertEqual(result['new'], [])
                self.assertEqual(self.db.pending(), [])

    async def test_original_pickup_does_not_hide_a_complete_instrument(self):
        pages = [
            product_page('Zeta Jazz Fusion JV5 electric violin',
                         'Used five string Zeta violin for sale with original pickup included.'),
            product_page('Zeta pickup',
                         'Used Zeta 4 string electric violin for sale. Original pickup included.'),
        ]
        for kind, page in zip(('marktplaats', 'kijiji'), pages):
            with self.subTest(adapter=kind):
                self.db.conn.execute('DELETE FROM pending_alerts')
                self.db.conn.execute('DELETE FROM discovery_queue')
                self.db.conn.commit()
                _, card, result, primary = await self.run_card(kind, 'Zeta', page)
                primary.assert_awaited_once()
                self.assertEqual(len(result['new']), 1)
                self.assertEqual([x['url'] for x in self.db.pending()], [card['url']])

    async def test_vague_pickup_title_with_complete_violin_in_same_sentence(self):
        page = product_page('Zeta pickup',
                            'Used Zeta 4 string electric violin for sale with original pickup included.')
        _, card, result, primary = await self.run_card('marktplaats', 'Zeta', page)
        primary.assert_awaited_once()
        self.assertEqual(len(result['new']), 1)
        self.assertEqual([x['url'] for x in self.db.pending()], [card['url']])

    async def test_pickup_card_requires_primary_identity(self):
        pages = [
            (product_page('Zeta pickup',
                          'Used Zeta 4 string electric violin for sale with original pickup included.'), True),
            (product_page('Zeta pickup', 'Zeta violin pickup for sale'), False),
        ]
        for page, eligible in pages:
            with self.subTest(eligible=eligible):
                self.db.conn.execute('DELETE FROM pending_alerts')
                self.db.conn.execute('DELETE FROM discovery_queue')
                self.db.conn.commit()
                _, card, result, primary = await self.run_card('marktplaats', 'Zeta pickup', page)
                primary.assert_awaited_once()
                self.assertEqual(len(result['new']), int(eligible))
                self.assertEqual([x['url'] for x in self.db.pending()], [card['url']] if eligible else [])

    async def test_blocked_pickup_card_is_durable_not_an_alert(self):
        scraper, card, result, primary = await self.run_card('marktplaats', 'Zeta pickup', state='HTTP 403')
        primary.assert_awaited_once()
        self.assertEqual(result['new'], [])
        self.assertEqual(self.db.pending(), [])
        self.assertFalse(self.db.is_seen(card['id']))
        self.assertFalse(self.db.was_url_alerted(card['url']))
        self.db.close()
        self.db = database.Database()
        with DiscoveryQueue('search:' + scraper.name) as queue:
            queue.conn.execute('UPDATE discovery_queue SET next_attempt=0')
            queue.conn.commit()
            saved = queue.claim(1)
        self.assertEqual([x['url'] for x in saved], [card['url']])
        self.assertTrue(saved[0]['_direct_item_candidate'])

    async def test_inaccessible_weak_card_survives_restart_without_alert_or_seen(self):
        for kind in ('marktplaats', 'kijiji', 'olx'):
            with self.subTest(adapter=kind):
                self.db.conn.execute('DELETE FROM discovery_queue')
                self.db.conn.commit()
                failure = 'HTTP 403' if kind != 'kijiji' else 'timeout'
                card_title = 'Electric violin' if kind == 'kijiji' else 'Zeta'
                scraper, card, result, primary = await self.run_card(kind, card_title, state=failure)
                primary.assert_awaited_once()
                self.assertEqual(result['new'], [])
                self.assertEqual(self.db.pending(), [])
                self.assertFalse(self.db.is_seen(card['id']))
                self.assertFalse(self.db.was_url_alerted(card['url']))
                self.db.close()
                self.db = database.Database()  # restart/read the durable queue
                namespace = 'search:' + scraper.name
                with DiscoveryQueue(namespace) as queue:
                    queue.conn.execute('UPDATE discovery_queue SET next_attempt=0 WHERE namespace=?', (namespace,))
                    queue.conn.commit()
                    saved = queue.claim(1)
                self.assertEqual([x['url'] for x in saved], [card['url']])
                self.assertEqual(saved[0]['source'], 'search')
                self.assertTrue(saved[0]['_direct_item_candidate'])
                self.assertEqual(saved[0]['_native_card_source'], scraper.name)
                self.assertEqual(saved[0]['_native_search_query'], 'Zeta')
                self.assertEqual(saved[0]['_query_identity_unverified'], card_title == 'Electric violin')
                async def verify(item, _http):
                    return inspect_page(item, product_page(), 200, item['url'])
                with patch('main.verify_offer', side_effect=verify):
                    recovered = await self.main._verify_search_hits(saved, self.db, None, {}, namespace)
                self.assertEqual(len(recovered), 1)
                self.assertEqual([x['url'] for x in self.db.pending()], [card['url']])
                self.db.discard_pending(card['url'])


if __name__ == '__main__':
    unittest.main()
