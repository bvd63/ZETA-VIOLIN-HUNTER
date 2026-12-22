"""Offline regressions for the US/Canada sweep. Each test uses an isolated database."""
import json
from pathlib import Path
import tempfile
import time
from datetime import datetime, timezone, timedelta
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx
import database
from config import Config
from discovery_queue import DiscoveryQueue
import facebook_sweep as sweep
from provider_state import read, write
from scrapers.apify_facebook import ApifyFacebookScraper, store


class SweepTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.object(database, 'DB_PATH', str(Path(temp.name)/'test.db')))
        self.enterContext(patch.multiple(Config, FACEBOOK_NORTH_AMERICA_PILOT_USD=0, FACEBOOK_NORTH_AMERICA_EXTRA_USD=0))

    def test_geography_and_priority(self):
        cities, by_slug = sweep.catalogue()
        self.assertEqual(len(cities), len(by_slug))
        regions = {(c.country,c.region) for c in cities}
        self.assertEqual({r for cc,r in regions if cc=='CA'},set('AB BC MB NB NL NS NT NU ON PE QC SK YT'.split()))
        self.assertEqual({r for cc,r in regions if cc=='US'},set('AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY'.split()))
        self.assertEqual({(c.country,c.region) for i in range(13) for c in sweep.batch(i).values()}, regions)
        self.assertEqual({c for i in range((len(cities)+4)//5) for c in sweep.batch(i).values()},set(cities))
        for i in range(len(sweep.FOCUS)):
            targets = sweep.batch(i)
            self.assertIn(by_slug[sweep.FOCUS[i]], targets.values())
            for url in targets:
                self.assertEqual(urlsplit(url).netloc, 'www.facebook.com')
                self.assertRegex(urlsplit(url).path, r'^/marketplace/[a-zA-Z0-9_-]+/search/$')
        self.assertIn('Owensboro', sweep.index_query(by_slug['bowling-green-ky'],0))
        self.assertGreater(sweep.FOCUS.count('billings-mt'), sweep.FOCUS.count('ottawa'))
        self.assertTrue({'JV5','JLP','JV45','Jazz Fusion','Zeta','Zetta'}<=set(sweep.ALIASES))
        self.assertTrue(any('5-string' in a for a in sweep.ALIASES))
        self.assertEqual(len(sweep.coverage()['planned_by_region']),64)

    def test_refused_or_uncertain_reservation(self):
        targets = sweep.batch(0)
        with store() as conn:
            sweep.tables(conn)
            self.assertIsNone(sweep.reserve_batch(conn,targets,0,time.time())[0])
        with store() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM apify_batch_targets').fetchone()[0],0)
        with patch('resource_monitor.apify_auxiliary_capacity', return_value={'account_headroom_usd':100}):
            with store() as conn:
                rid, _ = sweep.reserve_batch(conn,targets,0,time.time())
                self.assertTrue(rid)
            with store() as conn:
                self.assertIsNone(sweep.reserve_batch(conn,sweep.batch(1),1,time.time())[0])
            with store() as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM apify_jobs').fetchone()[0],1)

    def test_paid_allowance_requires_consent_and_real_capacity(self):
        account = {'account_usage_ceiling_usd':25, 'included_monthly_usd':5, 'usage_usd':1}
        write('apify:account',account)
        with patch('resource_monitor.apify_auxiliary_capacity',return_value={'account_headroom_usd':-1}):
            for allowance, ceiling, accepted in ((0,25,False), (99,5,False), (.29,25,False), (.31,25,True)):
                write('apify:account',{**account,'account_usage_ceiling_usd':ceiling})
                with patch.object(Config,'FACEBOOK_NORTH_AMERICA_EXTRA_USD',allowance), store() as conn:
                    sweep.tables(conn)
                    rid, _ = sweep.reserve_batch(conn,sweep.batch(0),0,time.time())
                    self.assertEqual(bool(rid),accepted)
            with store() as conn:
                conn.execute("UPDATE apify_jobs SET done=1")
                conn.commit()
            with patch.object(Config,'FACEBOOK_NORTH_AMERICA_EXTRA_USD',.31), store() as conn:
                self.assertIsNone(sweep.reserve_batch(conn,sweep.batch(1),1,time.time())[0])

    def test_one_time_pilot_stops_after_thirteen_batches(self):
        now = datetime.now(timezone.utc)
        account = {'account_usage_ceiling_usd':15,'included_monthly_usd':5,'usage_usd':.07,
                   'usage_cycle':{'startAt':(now-timedelta(hours=6)).isoformat(),'endAt':(now+timedelta(days=30)).isoformat()},
                   'checked':now.timestamp()-120}
        write('apify:account',account)
        with patch('resource_monitor.apify_auxiliary_capacity',return_value={'account_headroom_usd':-1}), patch.object(
                Config,'FACEBOOK_NORTH_AMERICA_PILOT_USD',3.90), patch.object(Config,'FACEBOOK_NORTH_AMERICA_EXTRA_USD',0):
            for i in range(14):
                with store() as conn:
                    sweep.tables(conn)
                    rid, _ = sweep.reserve_batch(conn,sweep.batch(i),i,time.time())
                    self.assertEqual(bool(rid),i<13)
                    conn.execute('UPDATE apify_jobs SET done=1')
                    conn.commit()
            with store() as conn:
                self.assertEqual(conn.execute("SELECT sum(cap) FROM apify_jobs").fetchone()[0],3900000)

    def test_pilot_respects_provider_exposure_without_rebilling_old_cycles(self):
        now = datetime.now(timezone.utc)
        account = {'account_usage_ceiling_usd':5,'usage_usd':.1,'checked':now.timestamp()-120,
                   'usage_cycle':{'startAt':(now-timedelta(hours=6)).isoformat(),'endAt':(now+timedelta(days=30)).isoformat()}}
        with store() as conn:
            sweep.tables(conn)
            before = sweep.pilot_capacity(conn,account,now.timestamp())
            conn.execute('INSERT INTO apify_jobs(id,cap,created) VALUES ("old",3300000,?)', (now.timestamp()-40*86400,))
            self.assertEqual(sweep.pilot_capacity(conn,account,now.timestamp()), before)
            conn.execute('INSERT INTO apify_jobs(id,cap,created) VALUES ("current",300000,?)', (now.timestamp()-3600,))
            self.assertAlmostEqual(sweep.pilot_capacity(conn,account,now.timestamp()), before-.30)
            self.assertLess(sweep.pilot_capacity(conn,dict(account,usage_usd=4.8),now.timestamp()),0)
            self.assertEqual(sweep.pilot_capacity(conn,dict(account,usage_cycle={}),now.timestamp()),0)
            self.assertEqual(conn.execute('SELECT count(*) FROM apify_jobs').fetchone()[0],2)

    def test_pilot_cannot_spend_the_rest_of_the_cycle(self):
        """December 5: a USD 5 ceiling cannot hold a pilot AND thirty days of searches."""
        now = datetime.now(timezone.utc)
        account = {'account_usage_ceiling_usd':5,'usage_usd':.07,'checked':now.timestamp()-120,
                   'usage_cycle':{'startAt':(now-timedelta(hours=6)).isoformat(),'endAt':(now+timedelta(days=30)).isoformat()}}
        with store() as conn:
            sweep.tables(conn)
            self.assertLess(sweep.pilot_capacity(conn,account,now.timestamp()),sweep.CAP_PER_BATCH)
            late = dict(account,usage_cycle={**account['usage_cycle'],'startAt':(now-timedelta(days=28)).isoformat(),
                                             'endAt':(now+timedelta(days=2)).isoformat()})
            self.assertGreater(sweep.pilot_capacity(conn,late,now.timestamp()),sweep.CAP_PER_BATCH)

    async def test_native_transport_queue_availability_and_attribution(self):
        requests = []
        first_url = next(iter(sweep.batch(0)))
        def respond(req):
            requests.append(req)
            if req.method=='POST':
                return httpx.Response(201,json={'data':{'id':'Run001'}})
            if '/actor-runs/' in req.url.path:
                return httpx.Response(200,json={'data':{'id':'Run001','status':'SUCCEEDED','defaultDatasetId':'Data001'}})
            base = {'marketplace_listing_title':'Zeta Jazz Fusion JV5 5-string',
                    'location':{'reverse_geocode':{'state':'KY'}}, 'is_live':True, 'is_pending':False}
            def row(i, **kwargs):
                return {**base, 'listingUrl':f'https://www.facebook.com/marketplace/item/{i}/', **kwargs}
            return httpx.Response(200,json=[row(111,facebookUrl=first_url,is_sold=False),
                row(111,facebookUrl=first_url,is_sold=False),row(222,facebookUrl=first_url,is_sold=True),
                row(333,is_sold=False),row(444,facebookUrl=first_url,is_pending=True)])
        with patch.object(ApifyFacebookScraper,'is_configured',return_value=True), patch.object(
            ApifyFacebookScraper,'make_client',side_effect=lambda **kw:httpx.AsyncClient(transport=httpx.MockTransport(respond),**kw)), patch(
            'resource_monitor.apify_auxiliary_capacity',return_value={'account_headroom_usd':100}):
            result = await sweep.native_tick()
        self.assertEqual(result['raw'],5)
        self.assertEqual(result['attributed_item_target_pairs'],3)
        submitted = json.loads(requests[0].content)
        self.assertEqual({u['url'] for u in submitted['startUrls']},set(sweep.batch(0)))
        self.assertEqual(submitted['resultsLimit'],sweep.RESULTS_PER_URL)
        with DiscoveryQueue(sweep.NS) as queue:
            queued = [r[0] for r in queue.conn.execute('SELECT key FROM discovery_queue')]
            self.assertEqual(len(queued),2)
            self.assertFalse(any('222' in u or '444' in u for u in queued))
            self.assertEqual(queue.conn.execute('SELECT count(*) FROM facebook_sweep_targets WHERE outcome="no_attributed_items"').fetchone()[0],len(sweep.batch(0))-1)
            self.assertEqual(queue.conn.execute('SELECT done FROM apify_jobs').fetchone()[0],1)
            receipt = json.loads(queue.conn.execute('SELECT result FROM facebook_sweep_receipts').fetchone()[0])
            self.assertEqual((receipt['targets_with_seller_state'],receipt['targets_with_items'],receipt['seller_states']),
                             (1,1,['KY']))

    async def test_gatineau_native_identity_with_unreadable_detail_reaches_normal_outbox(self):
        import main
        from database import Database
        from scrapers.apify_facebook import normalize
        url = 'https://www.facebook.com/marketplace/item/1410407240989800/'
        raw = {'listingUrl':url,'marketplace_listing_title':'Zeta violin 5 strings violon Midi',
               'listing_price':{'amount':'4000.00','formatted_amount':'CA$4,000'},
               'is_live':True,'is_sold':False,'is_pending':False,'is_hidden':False}
        item = {**normalize(raw), 'apify_observed_since':time.time()-30}
        old = {**item,'source':'search','_query_identity_unverified':True}
        with store() as conn:
            conn.execute('INSERT INTO apify_items(url,candidate) VALUES (?,?)',(url,json.dumps(item)))
            conn.commit()
        with DiscoveryQueue(sweep.NS) as queue:
            queue.put([old])
            queue.conn.execute('UPDATE discovery_queue SET next_attempt=?',(time.time()+3600,))
            queue.conn.commit()
        sweep.recover_previously_unverified_cards()
        with DiscoveryQueue(sweep.NS) as queue:
            selected = queue.claim(4)
            self.assertEqual(len(selected),1)
        db = Database()
        try:
            with patch.object(main,'verify_offer',return_value=('unknown','HTTP 400')):
                ready = await main._verify_search_hits(selected,db,None,{},sweep.NS)
            self.assertEqual([x['verification'] for x in ready],['unknown'])
            self.assertTrue(ready[0]['_direct_item_candidate'])
            self.assertEqual(ready[0]['price'],'4000.00 CAD')
            self.assertFalse(sweep.native_identity(dict(item,apify_is_pending=True),{},time.time()))
            self.assertFalse(sweep.native_identity(item,dict(item,apify_is_sold=True),time.time()))
            self.assertFalse(sweep.native_identity(item,dict(item,url=url.replace('1410407240989800','8')),time.time()))
            self.assertFalse(sweep.native_identity(dict(item,title='JLP folding chessboard'),{},time.time()))
            self.assertFalse(sweep.native_identity(item,{},time.time()+Config.APIFY_DETAIL_TTL_HOURS*3600+60))
            weak={'url':url.replace('1410407240989800','77'),'title':item['title'],'source':'search'}
            sweep.refresh_card_for_verification(weak,db.conn)
            self.assertTrue(weak['_query_identity_unverified'])
        finally:
            db.close()

    async def test_index_keeps_place_and_requires_item_urls(self):
        url = 'https://www.facebook.com/marketplace/item/888/'
        rows = [{'url':url,'title':'Zeta JV5'}, {'url':'https://www.facebook.com/groups/123','title':'Zeta'}]
        outcomes = [(rows,2,'serper'), RuntimeError('provider unavailable')]
        with patch.object(sweep,'index_attempt',side_effect=outcomes), patch('facebook_sweep.asyncio.sleep',new_callable=AsyncMock):
            result = await sweep.index_tick()
        self.assertEqual((result['state'],read('fb:sweep:index:offset')),('deferred',1))
        self.assertEqual(read('fb:sweep:index:cursor'),0)
        with DiscoveryQueue(sweep.NS) as queue:
            queued = queue.claim(10)
        self.assertEqual([r['url'] for r in queued],[url])
        self.assertTrue(queued[0]['_query_identity_unverified'])
        with patch.object(sweep,'index_attempt',return_value=([],0,'duckduckgo')) as attempt, patch('facebook_sweep.asyncio.sleep',new_callable=AsyncMock):
            self.assertEqual((await sweep.index_tick())['state'],'index_read')
        self.assertEqual((read('fb:sweep:index:cursor'),read('fb:sweep:index:offset')),(1,0))
        self.assertNotEqual(attempt.await_args_list[0].args[1].slug, sweep.FOCUS[0])

    async def test_brave_backup_requires_query_echo_and_reserves_paid_calls(self):
        city = sweep.catalogue()[0][0]
        q = sweep.index_query(city,0)
        data = {'query':{'original':q},'web':{'results':[{'url':'https://www.facebook.com/marketplace/item/7001/','title':'Zeta JV5'},
            {'url':'https://www.facebook.com/groups/123','title':'Zeta'}]}}
        with patch.object(Config,'BRAVE_API_KEY','fixture'), patch.object(Config,'BRAVE_MONTHLY_QUOTA',1000), patch(
                'search_budget.reserve_request',return_value=True) as reservation:
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:httpx.Response(200,json=data))) as client:
                rows, raw, engine = await sweep.brave_index(client,city,q,'en')
                self.assertEqual((len(rows),raw,engine),(1,2,'brave'))
                reservation.assert_called_with('brave',1000,manual=True,national=True)
                data['query']['original'] = 'unrelated'
                with self.assertRaisesRegex(ValueError,'query mismatch'):
                    await sweep.brave_index(client,city,q,'en')

    def test_brave_national_limit_uses_same_actual_quota(self):
        from search_budget import reserve_request
        self.assertTrue(reserve_request('brave',5000,manual=True,national=True))
        self.assertTrue(reserve_request('brave',5000,manual=True,national=True))
        self.assertFalse(reserve_request('brave',5000,manual=True,national=True))
        self.assertTrue(reserve_request('brave',5000,manual=True))
        self.assertTrue(reserve_request('brave',5000))

    async def test_challenge_and_unavailable_credit_are_not_zero_results(self):
        def respond(req):
            return httpx.Response(200, text='<form action="/anomaly">challenge</form>')
        city = sweep.catalogue()[0][0]
        with patch.object(Config,'SERPER_API_KEY',''), patch.object(Config,'BRAVE_API_KEY',''):
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
                with self.assertRaisesRegex(RuntimeError,'DuckDuckGo challenge page'):
                    await sweep.index_attempt(http,city,sweep.index_query(city,0))
        self.assertGreater(read('fb:sweep:ddg:retry'),time.time())


if __name__ == '__main__':
    unittest.main()
