"""Regression cases for model preferences and Mercari's first-page search plan."""

import asyncio
import json
import time
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

import database
from config import Config
from discovery_queue import DiscoveryQueue
from filters import classify
from keywords import is_low_interest, preference_matches
from native_candidates import detail_priority
from offer_verifier import inspect_page
from scrapers.mercari_jp import MercariJPScraper


def listing(**fields):
    return {"title": "Instrument", "description": "", "model": "", "condition": "Used",
            "price": "1600 EUR", "url": "https://example.com/item/123", **fields}


class PreferenceTests(unittest.TestCase):
    def test_model_in_title_description_or_metadata_across_eight_languages(self):
        for model in ("Jazz Fusion", "JV5", "JV45", "Jean-Luc Ponty", "JLP5"):
            for word in ("violin", "violon", "viool", "Geige", "violino", "小提琴", "バイオリン", "바이올린"):
                for field in ("title", "description", "model"):
                    with self.subTest(model=model, word=word, field=field):
                        row = listing(title=f"Zeta {word}")
                        row[field] = f"{row[field]} {model}".strip()
                        self.assertEqual(classify(row), "")
                        self.assertEqual(detail_priority(row), 0)

    def test_indexed_jazz_summary_must_be_replaced_by_primary_text(self):
        row = listing(source="search", title="Zeta Geige", description="Zeta JV5")
        self.assertFalse(preference_matches(row))
        html = '<main><h1>Zeta Geige</h1><p id="description">Modell: Jazz Fusion, gebraucht.</p></main>'
        inspect_page(row, html, 200, row["url"])
        self.assertEqual(row["description"], "Modell: Jazz Fusion, gebraucht.")
        self.assertEqual(detail_priority(row), 0)

    def test_comparison_genre_compatibility_and_accessories_are_not_the_model(self):
        for body in ("Compatible with the JV5.", "Son proche, similaire à la Jazz Fusion.",
                     "Ähnlich wie die Zeta JV45.", "Fits Zeta Jazz Fusion and JV5.",
                     "Used with JV5 pickup.", "JV5用の弓", "I play jazz fusion.",
                     "I also own a JV5.", "Not the JV45 model.", "The JV5 is not for sale.",
                     "Compared to the Jazz Fusion, this instrument is lighter."):
            with self.subTest(body=body):
                self.assertFalse(preference_matches(listing(title="Zeta violin", description=body)))
        for title, body in (("Case for Zeta JV5 violin", "Hard shell case, fits Jazz Fusion."),
                            ("Pickup only", "Fits the JV45 violin."), ("Zeta violin case", "Model: JV45.")):
            with self.subTest(title=title):
                self.assertNotEqual(classify(listing(title=title, description=body)), "")
                self.assertFalse(preference_matches(listing(title=title, description=body)))

    def test_actual_model_survives_comparison_and_strados_remains_eligible(self):
        for body in ("My model JV5, unlike the Strados, has five strings.",
                     "Sounds like a Strados. I am selling a Jazz Fusion.",
                     "I have not played this JV5 in a long time.",
                     "Used JV-45 with its original bridge and case."):
            with self.subTest(body=body):
                row = listing(title="Zeta violin", description=body)
                self.assertTrue(preference_matches(row))
                self.assertFalse(is_low_interest(row))
        for row in (listing(title="Zeta Strados violin", description="Similar to a Jazz Fusion."),
                    listing(title="Zeta violin", description="Model: Strados. Similar to Jazz Fusion.", finish="Sunburst"),
                    listing(title="ZETA バイオリン", description="ストラドス")):
            self.assertEqual(classify(row), "")
            self.assertTrue(is_low_interest(row))
            self.assertFalse(preference_matches(row))
        self.assertEqual(classify(listing(title="Zeta violin", description="CV44")), "")

    def test_primary_model_field_is_independent_and_overrides_incidental_history(self):
        for row in (listing(title="Zeta electric violin fits in a case", model="JV5", description="Good condition"),
                    listing(title="Zeta Jazz Fusion JV5", description="I own a Strados too."),
                    listing(title="Zeta Jazz Fusion JV5", description="Includes a case for my old Strados.")):
            self.assertEqual(classify(row), "")
            self.assertFalse(is_low_interest(row))
            self.assertTrue(preference_matches(row))


class MercariHealthTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        isolated = patch.object(database, "DB_PATH", str(Path(folder.name) / "mercari.db"))
        isolated.start()
        self.addCleanup(isolated.stop)

    async def run_mercari(self, search, constructor_error=None):
        scraper = MercariJPScraper()
        client = SimpleNamespace(search=search)

        def make_client():
            if constructor_error:
                raise constructor_error
            return client

        with patch.dict(sys.modules, {"mercapi": SimpleNamespace(Mercapi=make_client)}):
            cards = await scraper.search()
        return scraper, cards

    async def test_eight_valid_empty_queries(self):
        query = AsyncMock(return_value=SimpleNamespace(items=[]))
        scraper, cards = await self.run_mercari(query)
        self.assertEqual(cards, [])
        self.assertEqual(scraper.health_error(), "")
        self.assertEqual(scraper.requests_attempted, 8)
        self.assertEqual(scraper.discovery_queries_attempted, 8)
        self.assertEqual(scraper.requests_ok, 8)
        coverage = scraper.coverage_stats
        self.assertEqual((coverage["valid"], coverage["empty"], coverage["failed"]), (8, 8, 0))
        self.assertEqual(coverage["plan_status"], "complete")
        self.assertEqual([x["keyword"] for x in coverage["queries"]],
                         [call.args[0] for call in query.await_args_list])
        self.assertEqual([row["status"] for row in coverage["queries"]], ["empty"] * 8)

    async def test_quote_and_legacy_prices_survive_price_limits_without_sentinel(self):
        prices = [{"price": 9999999, "is_no_price": True, "real_price": None},
                  {"price": 9999999, "is_no_price": True}, {"price": 9999999},
                  {}, {"price": 0}, {"price": 9999999, "is_no_price": False},
                  {"price": 100000}, {"price": 200000, "real_price": 100000}]
        rows = [SimpleNamespace(id_=f"m12345{i}", name="Zeta JV5 violin", **fields)
                for i, fields in enumerate(prices)]
        query = AsyncMock(return_value=SimpleNamespace(items=rows))
        with patch.object(Config, "MIN_PRICE", 10), patch.object(Config, "MAX_PRICE", 2000):
            _, cards = await self.run_mercari(query)
        self.assertEqual([row["price"] for row in cards], ["See listing"] * 5 + ["100000 JPY"] * 2)
        self.assertNotIn("https://jp.mercari.com/item/m123455", [card["url"] for card in cards])
        self.assertEqual(query.await_count, 8)

    async def test_seller_declared_new_used_like_new_and_unknown_conditions(self):
        grades = [1, 2, 3, 4, 5, 6, "2", None, 0, 17, True, {}]
        rows = [SimpleNamespace(id_=f"m12345{i}", name="Zeta JV5 violin", price=100000,
                                item_condition_id=grade) for i, grade in enumerate(grades)]
        rows.append(SimpleNamespace(id_="m99999", name="Zeta JV5 violin", price=100000))
        query = AsyncMock(return_value=SimpleNamespace(items=rows))
        _, cards = await self.run_mercari(query)
        self.assertEqual([row["condition"] for row in cards],
                         ["New"] + ["Used"] * 6 + [""] * 6)
        with patch.object(Config, "CONDITION", "used"):
            self.assertEqual([classify(row) for row in cards], ["new_stock"] + [""] * 12)
        self.assertEqual(query.await_count, 8)

    async def test_all_timeouts_are_unavailable(self):
        scraper, cards = await self.run_mercari(AsyncMock(side_effect=TimeoutError))
        self.assertEqual(cards, [])
        self.assertIn("TimeoutError", scraper.health_error())
        self.assertEqual(scraper.discovery_queries_attempted, 8)
        self.assertEqual(scraper.requests_ok, 0)
        coverage = scraper.coverage_stats
        self.assertEqual((coverage["valid"], coverage["empty"], coverage["failed"]), (0, 0, 8))
        self.assertEqual(coverage["plan_status"], "unavailable")

    async def test_next_page_is_reported_and_inconsistent_empty_is_not_valid_zero(self):
        item = SimpleNamespace(id_="m123456", name="Zeta JV5 violin", price=200000)
        good = SimpleNamespace(items=[item], meta=SimpleNamespace(num_found=29, next_page_token="page2"))
        missing = SimpleNamespace(items=[], meta=SimpleNamespace(num_found=29))
        scraper, cards = await self.run_mercari(AsyncMock(side_effect=[good] + [missing] * 7))
        self.assertEqual(len(cards), 1)
        coverage = scraper.coverage_stats
        self.assertEqual((coverage["valid"], coverage["empty"], coverage["failed"]), (1, 0, 7))
        self.assertEqual(coverage["further_pages_reported"], 1)
        self.assertEqual(coverage["queries"][1]["reported_total"], 29)
        self.assertEqual(coverage["plan_status"], "partial")

    async def test_explicit_closed_id_wins_in_either_order_without_losing_other_items(self):
        active = SimpleNamespace(id_="m123456", name="Zeta JV5 violin", status="ITEM_STATUS_ON_SALE", price=200000)
        other = SimpleNamespace(id_="m789012", name="Zeta JV45 violin", price=200000)
        for status in ("ITEM_STATUS_SOLD_OUT", "ITEM_STATUS_TRADING"):
            closed = SimpleNamespace(id_="m123456", status=status)
            for first, second in ((closed, active), (active, closed)):
                pages = [SimpleNamespace(items=[first, other]), SimpleNamespace(items=[None, second])]
                pages += [SimpleNamespace(items=[])] * 6
                scraper, cards = await self.run_mercari(AsyncMock(side_effect=pages))
                self.assertEqual([card["url"] for card in cards], ["https://jp.mercari.com/item/m789012"])
                self.assertEqual(scraper.coverage_stats["distinct_closed_ids"], 1)

    async def test_partial_access_preserves_later_cards_and_bounds_health_details(self):
        item = SimpleNamespace(id_="m123456", name="Zeta JV5 electric violin", price=200000)
        sold = SimpleNamespace(id_="m654321", name="Zeta JV45", status="ITEM_STATUS_SOLD_OUT", price=180000)
        query = AsyncMock(side_effect=[None, SimpleNamespace(), {"items": []}, TimeoutError(),
                                       SimpleNamespace(items=[None, item, sold]), SimpleNamespace(items=[]),
                                       SimpleNamespace(items=[item]), SimpleNamespace(items=[None])])
        scraper, cards = await self.run_mercari(query)
        self.assertEqual([card["url"] for card in cards], ["https://jp.mercari.com/item/m123456"])
        self.assertEqual(cards[0]["price"], "200000 JPY")
        self.assertEqual(scraper.fetched, 5)
        self.assertEqual(scraper.requests_attempted, 8)
        self.assertEqual(scraper.requests_ok, 4)
        coverage = scraper.coverage_stats
        self.assertEqual((coverage["valid"], coverage["empty"], coverage["failed"], coverage["partial"]),
                         (2, 1, 5, 1))
        self.assertEqual(coverage["invalid_cards"], 2)
        self.assertEqual(coverage["plan_status"], "partial")
        self.assertIn("schema", scraper.health_error())
        self.assertEqual([entry["keyword"] for entry in coverage["queries"]],
                         [call.args[0] for call in query.await_args_list])

    async def test_missing_dependency_and_failed_initialization_are_observable(self):
        search = AsyncMock()
        scraper, cards = await self.run_mercari(search, RuntimeError("test"))
        self.assertEqual(cards, [])
        self.assertEqual(scraper.requests_attempted, 0)
        self.assertEqual(scraper.coverage_stats["planned"], 8)
        self.assertIn("RuntimeError", scraper.health_error())
        self.assertFalse(scraper.skipped)
        search.assert_not_awaited()
        with patch.dict(sys.modules, {"mercapi": None}):
            scraper = MercariJPScraper()
            await scraper.search()
        self.assertIn("ModuleNotFoundError", scraper.health_error())
        self.assertEqual(scraper.coverage_stats["plan_status"], "unavailable")

    async def test_upstream_reported_total_can_be_smaller_than_received_cards(self):
        goods = [SimpleNamespace(id_=f"m{i}", name="Zeta JV5 electric violin", price=200000) for i in (101, 102)]
        pages = [SimpleNamespace(items=goods, meta=SimpleNamespace(num_found=n)) for n in (0, 1, 2)]
        query = AsyncMock(side_effect=pages + [SimpleNamespace(items=[])] * 5)
        scraper, cards = await self.run_mercari(query)
        self.assertEqual((scraper.fetched, len(cards), scraper.coverage_stats['valid']), (6, 2, 8))
        self.assertEqual(scraper.coverage_stats['pages_below_returned_row_count'], 2)
        self.assertEqual(scraper.coverage_stats['keyword_match_unverified_rows'], 4)
        self.assertEqual([row.get('keyword_attribution') for row in scraper.coverage_stats['queries'][:3]],
                         ['unverified', 'unverified', None])
        self.assertEqual(query.await_count, 8)

    def old_listing(self, suffix='item/m123456'):
        return listing(id='old-' + suffix, platform='Mercari JP', url='https://jp.mercari.com/' + suffix,
                       title='Zeta Jazz Fusion JV5 electric violin', source='search', _direct_item_candidate=True)

    async def test_negative_card_stops_old_persisted_queue_outbox_and_last_mile(self):
        import main
        from mercari_availability import negative
        from notifier import TelegramNotifier
        from work_context import spending_scope
        for status, reason, expected_counter in [('ITEM_STATUS_SOLD_OUT', 'sold', 'dead_link'),
                                                ('ITEM_STATUS_TRADING', 'trading', 'availability_conflict')]:
            with self.subTest(status=status):
                old = self.old_listing()
                namespace = 'search:Mercari JP:' + reason
                with DiscoveryQueue(namespace) as queue:
                    queue.put([old])
                rows = [SimpleNamespace(id_='m123456', status=status)]
                q = AsyncMock(return_value=SimpleNamespace(items=rows))
                _, fresh = await self.run_mercari(q)
                self.assertEqual((q.await_count, fresh, negative(old['url'])), (8, [], reason))
                with DiscoveryQueue(namespace) as queue:
                    staged = queue.claim(1)
                db = database.Database()
                try:
                    with patch('offer_verifier.public_dns', new=AsyncMock(return_value=True)), spending_scope('queue'):
                        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(403))) as http:
                            dropped = {}
                            self.assertEqual(await main._verify_search_hits(staged, db, http, dropped, namespace), [])
                        self.assertEqual(dropped.get(expected_counter), 1, dropped)
                    self.assertEqual(db.pending(), [])
                    notifier = TelegramNotifier('test-token', 'chat')
                    with patch.object(notifier, '_request', new=AsyncMock()) as api:
                        self.assertFalse(await notifier._send_violin({**old, 'verification':'live'}, 'test'))
                        api.assert_not_awaited()
                finally:
                    db.close()

    async def test_negative_does_not_cross_hosts_ids_or_reopen_from_unbound_stock(self):
        from mercari_availability import item_key, negative, record
        from offer_verifier import verify_offer
        from work_context import spending_scope
        item = self.old_listing()
        url = item['url']
        key = item_key(url)
        now = time.time()
        record({key: 'sold'}, now - 3)
        record({key: 'live'}, now - 4)
        self.assertEqual(negative(url), 'sold')
        for other in (url.replace('/item/', '/shops/product/'), url.replace('jp.', 'us.'), url + '/not-the-item',
                      url.replace('m123456', 'm123457'), url.replace('jp.mercari.com', 'jp.mercari.com.example.test')):
            self.assertFalse(negative(other), other)
        def product(product_url, availability='InStock', other_offer=''):
            value = {'@type':'Product','name':item['title'], 'offers':{'@type':'Offer','price':'200000',
                     'availability':'https://schema.org/'+availability}}
            if product_url:
                value['url'] = product_url
            if other_offer:
                value['offers']['url'] = other_offer
            return '<main><h1>' + item['title'] + '</h1>Price</main><script type="application/ld+json">' + json.dumps(value) + '</script>'
        with patch('offer_verifier.public_dns', new=AsyncMock(return_value=True)), spending_scope('queue'):
            for body in (product(''), product(url, 'PreOrder'), product(url, other_offer='https://example.com/item/1'),
                         product(url.replace('m123456','m123457')), '<main><h1>'+item['title']+'</h1>Price 1000</main>'):
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _, page=body: httpx.Response(200,text=page))) as http:
                    state, _ = await verify_offer(dict(item), http)
                    self.assertEqual(state, 'dead', body)
                    self.assertEqual(negative(url), 'sold')
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200,text=product(url)))) as http:
                self.assertEqual((await verify_offer(dict(item), http))[0], 'live')
        self.assertFalse(negative(url))
        record({key: 'sold'}, now - 1)  # old delayed query cannot close the newer live observation
        self.assertFalse(negative(url))

    async def test_search_observation_time_is_per_request_and_closed_wins_later_query(self):
        from mercari_availability import item_key, negative, record
        from provider_state import read
        item = self.old_listing()
        key = item_key(item['url'])
        index = 0
        async def result(keyword):
            nonlocal index
            index += 1
            if index == 1:
                # A concurrent primary-detail response was observed after
                # query one began, before the next request begins.
                record({key: 'live'}, time.time())
                return SimpleNamespace(items=[])
            card = SimpleNamespace(id_='m123456',name=item['title'],
                                   status='ITEM_STATUS_SOLD_OUT' if index == 2 else 'ITEM_STATUS_ON_SALE')
            return SimpleNamespace(items=[card])
        _, cards = await self.run_mercari(AsyncMock(side_effect=result))
        self.assertFalse(cards)
        self.assertEqual(read('availability:mercari_jp:' + key)['state'], 'sold')
        self.assertEqual(negative(item['url']), 'sold')
        genuine = SimpleNamespace(id_='m123456', name=item['title'], status='ITEM_STATUS_ON_SALE')
        _, fresh = await self.run_mercari(AsyncMock(return_value=SimpleNamespace(items=[genuine])))
        self.assertEqual([row['url'] for row in fresh], [item['url']])
        self.assertFalse(negative(item['url']))

    async def test_bound_primary_web_soldout_carries_across_restart_and_403(self):
        from mercari_availability import negative
        from offer_verifier import verify_offer
        from work_context import spending_scope
        row = self.old_listing()
        def page(url, status):
            return ('<h1>'+row['title']+'</h1><script type="application/ld+json">'+json.dumps({
                    '@type':'Product','name':row['title'],'url':url,'offers':{'@type':'Offer','price':'20000',
                    'availability':'https://schema.org/'+status}})+'</script>')
        with spending_scope('queue'), patch('offer_verifier.public_dns', new=AsyncMock(return_value=True)):
            for document in (page('', 'SoldOut'), page(row['url'], 'OutOfStock'), page(row['url']+'9', 'SoldOut')):
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _, p=document:httpx.Response(200,text=p))) as http:
                    await verify_offer(dict(row), http)
                self.assertFalse(negative(row['url']), document)
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _:httpx.Response(200,text=page(row['url'],'SoldOut') + '<p>売り切れました</p>'))) as client:
                self.assertEqual((await verify_offer(dict(row),client))[0],'dead')
            self.assertEqual(negative(row['url']),'sold')
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _:httpx.Response(403))) as client:
                self.assertEqual((await verify_offer(dict(row),client))[0],'dead')

    async def check_mercari_products(self, item, products):
        from offer_verifier import verify_offer
        from work_context import spending_scope
        body = '<h1>'+item['title']+'</h1><script type="application/ld+json">'+json.dumps(products)+'</script>'
        with spending_scope('queue'), patch('offer_verifier.public_dns', new=AsyncMock(return_value=True)):
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _:httpx.Response(200, text=body))) as client:
                return await verify_offer(dict(item), client)

    async def test_official_stock_iri_and_short_enum_only(self):
        from mercari_availability import item_key, negative, record
        row = self.old_listing()
        key = item_key(row['url'])
        async def check(value):
            return (await self.check_mercari_products(row, {'@type':'Product','name':row['title'],'url':row['url'],
                    'offers':{'@type':'Offer','availability':value,'price':'100000'}}))[0]

        for pattern in ('https://fake.example/{}', 'https://schema.org.evil.test/{}', 'https://x@schema.org/{}',
                        'https://schema.org:999/{}', 'https://schema.org/{}?next=1', 'https://schema.org/{}#junk',
                        'ftp://schema.org/{}', 'https://schema.org/elsewhere/{}'):
            with self.subTest(pattern=pattern):
                record({key:'sold'}, time.time())
                self.assertEqual(await check(pattern.format('InStock')), 'dead')
                self.assertEqual(negative(row['url']), 'sold')
                record({key:'live'}, time.time())
                self.assertNotEqual(await check(pattern.format('SoldOut')), 'dead')
                self.assertFalse(negative(row['url']))
        for fmt in ('{}', 'http://schema.org/{}', 'https://www.schema.org/{}', 'HTTPS://SCHEMA.ORG/{}'):
            self.assertEqual(await check(fmt.format('SoldOut')), 'dead')
            self.assertEqual(negative(row['url']), 'sold')
            self.assertEqual(await check(fmt.format('InStock')), 'live')
            self.assertFalse(negative(row['url']))
        record({key:'sold'}, time.time())
        self.assertEqual(negative('https://JP.MERCARI.COM:443/item/m123456'), 'sold')
        self.assertFalse(negative('https://JP.MERCARI.COM:8443/item/m123456'))

    async def test_fragment_or_query_does_not_supply_an_item_id(self):
        from mercari_availability import item_key, negative, record
        row = self.old_listing()
        for url in ('#recommendation','?a=b','','./'):
            with self.subTest(url=url):
                record({item_key(row['url']):'sold'}, time.time())
                product = {'@type':'Product','name':row['title'],'offers':{'@type':'Offer',
                           'url':url, 'availability':'InStock','price':'100000'}}
                self.assertEqual((await self.check_mercari_products(row, product))[0], 'dead')
                self.assertEqual(negative(row['url']), 'sold')

    async def test_contradictory_c2c_and_shop_stock_bound_to_variant_identity(self):
        from mercari_availability import item_key, negative, record
        for path, skus, expected in [('item/m123456', ('A','B'), 'unknown'),
                                     ('shops/product/shopXYZ', ('A','A'), 'unknown'),
                                     ('shops/product/shopXYZ', ('','B'), 'unknown'),
                                     ('shops/product/shopXYZ', ('A','B'), 'live')]:
            row = self.old_listing(path)
            products = [{'@type':'Product','url':row['url'],'name':row['title'],
                        'offers':{'@type':'Offer','availability':availability,'price':'120000','sku':sku}}
                        for sku, availability in zip(skus, ('InStock','SoldOut'))]
            for sequence in (products, list(reversed(products))):
                with self.subTest(path=path,skus=skus,first=sequence[0]['offers']['availability']):
                    record({item_key(row['url']):'sold'}, time.time())
                    state, reason = await self.check_mercari_products(row, sequence)
                    self.assertEqual(state, expected, reason)
                    self.assertEqual(negative(row['url']), 'sold' if expected == 'unknown' else '')
                    if expected == 'unknown':
                        self.assertIn('contradictorii', reason)

    async def test_alarms_pause_resume_same_id_without_false_acknowledgement(self):
        from alert_receipts import AlertReceipts
        from mercari_availability import item_key, record
        receipts = AlertReceipts()
        self.addCleanup(receipts.close)
        first, other = self.old_listing(), self.old_listing('item/m654321')
        receipt, other_receipt = [receipts.prepare('chat', row, 'test') for row in (first, other)]
        for rid in (receipt, other_receipt):
            receipts.delivered(rid, 1, now=1000)
        receipts.push_starting(receipt)
        receipts.push_sent(receipt, 'a' * 30, now=1000)
        now = time.time()
        key = item_key(first['url'])
        record({key: 'trading'}, now)
        self.assertFalse(receipts.is_pending(receipt))
        self.assertTrue(receipts.is_pending(other_receipt))
        self.assertEqual([row['id'] for row in receipts.claim_due('chat', now=now+86400)], [other_receipt])
        self.assertNotIn(receipt, [row['id'] for row in receipts.claim_push_due('chat', now=now+86400)])
        self.assertTrue(receipts.push_active('chat')[0]['review_held'])
        receipts.push_finished(receipt)  # the Pushover cancel-by-tag endpoint accepted the cancellation
        self.assertIsNone(receipts.conn.execute('SELECT acknowledged_at FROM alert_receipts WHERE id=?',(receipt,)).fetchone()[0])
        record({key: 'live'}, now-1)
        self.assertFalse(receipts.is_pending(receipt))
        record({key: 'live'}, now+1)
        self.assertTrue(receipts.is_pending(receipt))
        self.assertIn(receipt, [row['id'] for row in receipts.claim_due('chat', now=now+86401)])
        self.assertIn(receipt, [row['id'] for row in receipts.claim_push_due('chat', now=now+86401)])

    async def test_market_hold_arrives_while_telegram_and_pushover_posts_are_in_flight(self):
        from alert_receipts import AlertReceipts
        from mercari_availability import item_key, record
        from source_review import set_hold, clear_hold
        receipts = AlertReceipts()
        self.addCleanup(receipts.close)
        now = time.time()
        for n, action in enumerate(('open','ack','closed','merchant')):
            with self.subTest(action=action):
                chat = 'race-' + action
                row = self.old_listing(f'item/m{8000+n}')
                event = receipts.prepare(chat, row, 'test')
                receipts.push_starting(event)
                # The two outgoing requests started before the marketplace
                # changed state. Their acceptance callbacks arrive afterwards.
                record({item_key(row['url']):'trading'}, now)
                if action == 'ack':
                    receipts.acknowledge(event, chat)
                if action == 'closed':
                    receipts.close_technically(event, chat, 'operator closed')
                if action == 'merchant':
                    set_hold('jp.mercari.com','owner quarantine')
                receipts.delivered(event, 1, now=now)
                receipts.push_sent(event, 'a'*30, now=now)
                receipts.push_finished(event)
                self.assertFalse(receipts.is_pending(event))
                self.assertEqual(receipts.claim_due(chat, now=now+86400), [])
                self.assertEqual(receipts.claim_push_due(chat, now=now+86400), [])
                timers = receipts.conn.execute(
                    'SELECT next_reminder,push_next_attempt,acknowledged_at FROM alert_receipts WHERE id=?',
                    (event,)).fetchone()
                if action == 'open':
                    self.assertTrue(all(v is not None for v in timers[:2]))
                else:
                    self.assertEqual(timers[:2], (None,None))
                self.assertEqual(timers[2] is not None, action == 'ack')
                record({item_key(row['url']):'live'}, now + 1)
                if action == 'open':
                    self.assertTrue(receipts.is_pending(event))
                    self.assertEqual([r['id'] for r in receipts.claim_due(chat, now=now+86400)], [event])
                    self.assertEqual([r['id'] for r in receipts.claim_push_due(chat, now=now+5)], [event])
                else:
                    self.assertFalse(receipts.is_pending(event))
                    self.assertEqual(receipts.claim_due(chat, now=now+86400), [])
                    self.assertEqual(receipts.claim_push_due(chat, now=now+86400), [])
                if action == 'merchant':
                    clear_hold('jp.mercari.com')
                    self.assertEqual(receipts.claim_due(chat, now=now+86400), [])
                    self.assertEqual(receipts.claim_push_due(chat, now=now+86400), [])

    async def test_failed_pushover_callback_during_trading_remains_retryable_after_live(self):
        from alert_receipts import AlertReceipts
        from mercari_availability import item_key, record
        receipts = AlertReceipts()
        self.addCleanup(receipts.close)
        row = self.old_listing()
        event = receipts.prepare('retry', row, 'test')
        receipts.push_starting(event)
        now = time.time()
        record({item_key(row['url']):'trading'}, now)
        receipts.push_failed(event)
        self.assertFalse(receipts.claim_push_due('retry', now=now+86400))
        record({item_key(row['url']):'live'}, now+1)
        self.assertEqual([r['id'] for r in receipts.claim_push_due('retry', now=now+86400)], [event])

    async def test_cancel_retains_received_items_and_propagates_cancellation(self):
        item = SimpleNamespace(id_="m123456", name="Zeta JV5 electric violin", price=200000)
        query = AsyncMock(side_effect=[SimpleNamespace(items=[item]), asyncio.CancelledError()])
        with tempfile.TemporaryDirectory() as folder, patch.object(database, "DB_PATH", str(Path(folder) / "db")):
            with self.assertRaises(asyncio.CancelledError):
                await self.run_mercari(query)
            with DiscoveryQueue("search:Mercari JP") as queue:
                retained = queue.claim(10)
        self.assertEqual(len(retained), 1)
        self.assertEqual(retained[0]["url"], "https://jp.mercari.com/item/m123456")
        self.assertTrue(retained[0]["_direct_item_candidate"])
        self.assertEqual(query.await_count, 2)


if __name__ == "__main__":
    unittest.main()
