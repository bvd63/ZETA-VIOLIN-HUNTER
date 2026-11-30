"""Offline discovery regressions: full bodies, mixed sales, expiry and API budgets."""

import asyncio
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from bs4 import BeautifulSoup

TEMP = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = str(Path(TEMP.name) / "bot.db")
from config import Config
import database
database.DB_PATH = os.environ["DB_PATH"]
from filters import classify
from scrapers.craigslist import CraigslistScraper, MAX_ENRICH, SAPI_URL, UNSUPPORTED_RETRY_LIMIT
from scrapers.brave import BraveScraper
from scrapers.google import GoogleScraper, US_PRIORITY_QUERIES, GLOBAL_QUERIES, SITE_GROUPS, MATRIX_KEYWORDS
from offer_verifier import inspect_page
from notifier import TelegramNotifier


def listing(title: str = "Zeta electric violin", **kwargs) -> dict:
    return {"id": "fixture", "title": title, "platform": "Craigslist (phoenix)",
            "price": "$2000", "url": "https://www.craigslist.org/view/d/violin/token", **kwargs}


def compact(title: str, number: int = 1) -> list:
    return [number, 0, 1, 2000, "0:0:0~0~0", "", [13, f"token{number}"],
            [6, "fixture"], title]


def page(body: str, dates: str = "", extra: str = "") -> str:
    return f'<html><p class="attrgroup">{dates}</p>{extra}<section id="postingbody">{body}</section></html>'


class CraigslistTests(unittest.TestCase):
    def setUp(self):
        from discovery_queue import DiscoveryQueue
        with DiscoveryQueue("Craigslist") as queue:
            queue.conn.execute("DELETE FROM discovery_queue")
            queue.conn.commit()
        self.config = patch.multiple(Config, FILTER_TEXT_YEARS=False, CONDITION="used",
                                     MIN_PRICE=0, MAX_PRICE=99999, GOOGLE_QUERIES_PER_RUN=48,
                                     CRAIGSLIST_MAX_US_CITIES=0, CRAIGSLIST_COUNTRIES="US,CA")
        self.config.start()
        self.addCleanup(self.config.stop)

    def search(self, titles: list, pages: dict, cap: int = MAX_ENRICH) -> tuple:
        requests = []
        scraper = CraigslistScraper()

        def handler(request):
            requests.append(request)
            if request.url.path == "/Areas":
                return httpx.Response(200, json=[{"AreaID": 18, "Hostname": "phoenix", "Country": "US"}])
            if request.url.path.endswith("/search/full"):
                # Generic estate title discovered by a brand in its description.
                selected = titles if request.url.params["query"] == scraper.plan_queries()[0][0] else []
                return httpx.Response(200, json={"data": {"decode": {"minPostingId": 100},
                                                       "items": [compact(t, i+1) for i, t in enumerate(selected)]}})
            token = request.url.path.rsplit("/", 1)[-1]
            status, text = pages.get(token, (200, page("Used electric violin made by Zeta.")))
            return httpx.Response(status, text=text)

        original = scraper.make_client
        with patch.object(scraper, "make_client", side_effect=lambda **kw: original(transport=httpx.MockTransport(handler), **kw)), \
                patch("scrapers.craigslist.MAX_ENRICH", cap):
            results = asyncio.run(scraper.search())
        return scraper, results, requests

    def test_same_four_searches_span_all_sale_categories(self):
        scraper, _, requests = self.search([], {})
        searches = [r for r in requests if r.url.path.endswith("/search/full")]
        self.assertEqual(len(searches), 4)
        self.assertEqual([r.url.params["searchPath"] for r in searches].count("sss"), 3)
        self.assertEqual(scraper.coverage_stats["areas"], 1)
        self.assertIn("violin", searches[0].url.params["query"])

    def run_unsupported(self, countries, reply, scraper=None):
        scraper = scraper or CraigslistScraper()
        scraper.reset_health()
        areas = [{'AreaID': n + 1, 'Hostname': f'fixture{n}', 'Country': country}
                 for n, country in enumerate(countries)]
        requests, counts = [], Counter()
        def handler(req):
            if req.url.path == '/Areas':
                return httpx.Response(200, json=areas)
            if not req.url.path.endswith('/search/full'):
                return httpx.Response(200, text=page('Used Zeta electric violin in excellent condition.'))
            key = (int(req.url.params['batch'].split('-')[0]), req.url.params['query'])
            requests.append(key)
            counts[key] += 1
            return reply(key, counts[key])
        original = scraper.make_client
        with patch.object(scraper, 'make_client', side_effect=lambda **kw:
                          original(transport=httpx.MockTransport(handler), **kw)), \
             patch('scrapers.craigslist.asyncio.sleep', new_callable=AsyncMock):
            items = asyncio.run(scraper.search())
        return scraper, requests, items

    def isolated_search_history(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(database, 'DB_PATH', str(Path(folder.name) / 'fixture.db')))

    @staticmethod
    def unsupported():
        return httpx.Response(400, json={'errors': [{'code': 0, 'message': 'That url is unsupported '}]})

    def test_exact_unsupported_response_only(self):
        request = httpx.Request('GET', SAPI_URL)
        error = {'code': 0, 'message': 'That url is unsupported '}
        for payload in ({}, {'errors': error}, {'errors': [error, error]}, {'errors': ['That url is unsupported']},
                        {'errors': [{**error, 'code': False}]}, {'errors': [{**error, 'code': 1}]},
                        {'errors': [{**error, 'message': 'unsupported country'}]}):
            self.assertFalse(CraigslistScraper._unsupported_search(httpx.Response(400, json=payload, request=request)))
        for code, headers, endpoint in ((429, {}, SAPI_URL), (400, {'Retry-After':'10'}, SAPI_URL),
                                       (400, {}, 'https://example.com/web/v8/postings/search/full')):
            response = httpx.Response(code, json={'errors':[error]}, headers=headers,
                                      request=httpx.Request('GET', endpoint))
            self.assertFalse(CraigslistScraper._unsupported_search(response))

    def test_delayed_unsupported_only_after_all_original_queries_and_collects_recovered_violin(self):
        from craigslist_queries import pending_count
        self.isolated_search_history()
        query = CraigslistScraper.plan_queries()[0][0]
        def response(key, attempt):
            if key[1] == query:
                if attempt == 1 or key[0] == 2:
                    return self.unsupported()
                return httpx.Response(200, json={'data':{'items':[compact('Zeta JV5 violin')], 'decode':{}}})
            return httpx.Response(200, json={'data':{'items':[]}})
        scraper, requests, found = self.run_unsupported(['US','CA'], response)
        self.assertEqual((len(set(requests[:8])), len(requests), len(found)), (8,10,1))
        coverage = scraper.coverage_stats
        stats = coverage['unsupported_400_retry']
        self.assertEqual((stats['attempted'], stats['recovered'], stats['failed']), (2,1,1))
        self.assertEqual((coverage['search_valid'], coverage['search_failed'], pending_count()), (7,1,1))
        self.assertEqual(coverage['search_regions']['US']['unsupported_400_recovered'],1)
        self.assertEqual(coverage['search_regions']['CA']['unsupported_400_failed'],1)
        self.assertEqual(coverage['failed_searches'][0]['attempts'],2)

    def test_unsupported_budget_preserves_every_query_and_rotates_pending_jobs(self):
        from craigslist_queries import pending_count
        self.isolated_search_history()
        countries = ['US'] * 8 + ['CA'] * 2
        total = 4 * len(countries)
        reply = lambda key, attempt: self.unsupported()
        first, calls, _ = self.run_unsupported(countries, reply)
        self.assertEqual(len(set(calls[:total])),total)
        self.assertEqual(len(calls), total + UNSUPPORTED_RETRY_LIMIT)
        self.assertEqual(pending_count(), total)
        held = set(calls[:total]) - set(calls[total:])
        self.assertEqual(first.coverage_stats['unsupported_400_retry']['deferred_by_limit'],len(held))
        # A whole-source replay in the same cycle has no new bonus allowance.
        again, calls, _ = self.run_unsupported(countries, reply, first)
        self.assertEqual(len(calls), total)
        self.assertEqual(again.coverage_stats['unsupported_400_retry']['already_retried'], UNSUPPORTED_RETRY_LIMIT)
        second, calls, _ = self.run_unsupported(countries, reply)
        self.assertTrue(held.issubset(set(calls[total:])))
        self.assertEqual(second.coverage_stats['search_failed'],total)
        self.assertEqual(pending_count(),total)

    def test_no_retry_chain_and_new_429_preserves_cooldown(self):
        from craigslist_queries import stage_queries
        self.isolated_search_history()
        first, second = (q for q, _ in CraigslistScraper.plan_queries()[:2])
        def response(key, attempt):
            if key[1] == first:
                return httpx.Response(403) if attempt == 1 else self.unsupported()
            if key[1] == second:
                return self.unsupported() if attempt == 1 else httpx.Response(429, headers={'Retry-After':'7200'})
            return httpx.Response(200, json={'data':{'items':[]}})
        scraper, requests, _ = self.run_unsupported(['US'],response)
        self.assertEqual(len(requests),6)
        self.assertEqual(scraper.coverage_stats['unsupported_400_retry']['eligible'],1)
        due = next(x['due'] for x in stage_queries([]).values() if x['error']=='HTTP 429')
        later, requests, _ = self.run_unsupported(['US'], lambda *_: httpx.Response(200,json={'data':{'items':[]}}))
        self.assertEqual(len(requests),3)
        self.assertEqual(later.coverage_stats['search_deferred'],1)
        self.assertEqual(next(iter(stage_queries([]).values()))['due'],due)

    def test_deferred_details_resume_when_next_index_is_empty(self):
        _, first, _ = self.search([f"Zeta Strados electric violin {i}" for i in range(5)], {}, cap=2)
        _, second, requests = self.search([], {}, cap=2)
        self.assertEqual(len(first), 2)
        self.assertEqual(len(second), 2)
        self.assertTrue(set(item["url"] for item in first).isdisjoint(item["url"] for item in second))
        self.assertEqual(len([r for r in requests if r.url.path.endswith("/search/full")]), 4)

    def test_unbranded_title_keeps_zeta_after_character_600(self):
        body = "Instrument details. " * 60 + "This electric violin was made by Zeta Music Systems."
        _, found, _ = self.search(["Electric violin 5 strings"], {"token1": (200, page(body))})
        self.assertEqual(len(found), 1)
        self.assertIn("Zeta Music Systems", found[0]["description"])
        self.assertGreater(len(found[0]["description"]), 600)

    def test_generic_posting_later_matched_by_model_query_gets_its_body_checked(self):
        self.isolated_search_history()
        queries=CraigslistScraper.plan_queries()
        def response(key, attempt):
            rows=[compact('Studio equipment')] if key[1] in (queries[2][0],queries[3][0]) else []
            return httpx.Response(200,json={'data':{'decode':{},'items':rows}})
        scraper,requests,found=self.run_unsupported(['US'],response)
        self.assertEqual(len(requests),4)
        self.assertEqual(len(found),1)
        self.assertEqual(found[0]['discovery_path'],'sss')
        self.assertEqual(scraper.coverage_stats['detail_checked'],1)

    def test_mixed_response_saves_good_cards_and_retains_only_the_incomplete_search(self):
        from craigslist_queries import stage_queries
        self.isolated_search_history()
        q=CraigslistScraper.plan_queries()[0][0]
        def response(key,attempt):
            first=compact('Zeta JV5'); first[1]=10**30
            malformed=compact('Second violin',2); malformed[6]=[13,None]
            rows=[first,malformed] if key[1]==q else []
            return httpx.Response(200,json={'data':{'decode':{'minPostedDate':1000},'items':rows}})
        scraper,_,found=self.run_unsupported(['US'],response)
        self.assertEqual([(item['title'],item['date_posted']) for item in found],[('Zeta JV5','')])
        self.assertEqual((scraper.fetched,scraper.coverage_stats['undecoded_rows']), (2,1))
        self.assertEqual((scraper.coverage_stats['search_valid'],scraper.coverage_stats['search_failed']), (3,1))
        pending=list(stage_queries([]).values())
        self.assertEqual([p['work'][1] for p in pending],[q])

    def test_cancellation_keeps_already_received_posting_and_unfinished_exact_queries(self):
        from craigslist_queries import stage_queries
        from discovery_queue import DiscoveryQueue
        self.isolated_search_history()
        scraper=CraigslistScraper()
        scraper.reset_health()
        first=scraper.plan_queries()[0][0]
        async def exercise():
            decoded=asyncio.Event()
            never=asyncio.Event()
            async def handler(request):
                if request.url.path=='/Areas':
                    return httpx.Response(200,json=[{'AreaID':18,'Hostname':'phoenix','Country':'US'}])
                if request.url.params['query']==first:
                    return httpx.Response(200,json={'data':{'decode':{},'items':[compact('Zeta Jazz Fusion')]}})
                await never.wait()
            original_decode=scraper._decode
            def observe(data,host):
                rows=original_decode(data,host)
                decoded.set()
                return rows
            original_client=scraper.make_client
            with patch.object(scraper,'make_client',side_effect=lambda **kw:original_client(transport=httpx.MockTransport(handler),**kw)), \
                 patch.object(scraper,'_decode',side_effect=observe):
                task=asyncio.create_task(scraper.search())
                try:
                    await asyncio.wait_for(decoded.wait(),timeout=3)
                finally:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
        asyncio.run(exercise())
        with DiscoveryQueue('Craigslist') as queue:
            self.assertEqual([row['title'] for row in queue.claim(10)],['Zeta Jazz Fusion'])
        self.assertEqual({p['work'][1] for p in stage_queries([]).values()},
                         {q for q,_ in scraper.plan_queries() if q!=first})

    def test_http_200_with_provider_error_is_not_a_valid_empty_search(self):
        self.isolated_search_history()
        def response(key, attempt):
            return httpx.Response(200,json={'errors':[{'code':0,'message':'That url is unsupported'}],
                                            'data':{'items':[]}})
        scraper,requests,found=self.run_unsupported(['US'],response)
        self.assertEqual((len(requests),len(found)), (4,0))
        stats=scraper.coverage_stats
        self.assertEqual((stats['search_valid'],stats['search_failed'],stats['search_pending']), (0,4,4))

    def test_generic_estate_title_and_unrelated_goods_keep_explicit_zeta(self):
        future = (datetime.now(timezone.utc) + timedelta(days=5)).date().isoformat()
        body = "GLASSWARE, JACKETS, SKIS, PEDALS, ELECTRICAL ZETA VIOLIN, FURNITURE"
        _, found, _ = self.search(["ESTATE SALE"], {"token1": (200, page(body, f"dates: {future}"))})
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]["estate_sale"])
        self.assertEqual(found[0]["sale_end"], future)

    def test_past_estate_dates_with_http_200_are_withheld(self):
        scraper, found, _ = self.search(["ESTATE SALE"], {"token1": (200, page("Zeta electric violin", "dates: 2020-08-20 2020-08-22"))})
        self.assertEqual(found, [])
        self.assertEqual(scraper.coverage_stats["detail_dead"], 1)

    def test_estate_post_without_sale_dates_is_unverified(self):
        scraper, found, _ = self.search(["ESTATE SALE"], {"token1": (200, page("Zeta electric violin"))})
        self.assertEqual(found, [])
        self.assertEqual(scraper.coverage_stats["detail_unverified"], 1)

    def test_bad_or_expired_detail_cannot_become_alert(self):
        for status, body in ((403, "blocked"), (200, "This posting has expired."), (200, "captcha")):
            with self.subTest(status=status, body=body):
                _, found, _ = self.search(["Zeta Strados electric violin"], {"token1": (status, body)})
                self.assertEqual(found, [])

    def test_removed_individual_postings_are_dead_without_source_access_alarm(self):
        async def check(status, url, redirect=False):
            scraper=CraigslistScraper()
            def handler(request):
                if redirect and request.url.path.startswith('/view/'):
                    return httpx.Response(302,headers={'Location':'https://phoenix.craigslist.org/msg/d/violin/1234567890.html'})
                return httpx.Response(status,text='posting unavailable')
            async with scraper.make_client(transport=httpx.MockTransport(handler)) as client:
                item=listing(url=url)
                self.assertFalse(await scraper._enrich(client,item))
                self.assertNotIn('verification',item)
            self.assertEqual(scraper.coverage_stats['detail_dead'],1)
            self.assertEqual(scraper.coverage_stats['detail_unverified'],0)
            self.assertEqual(scraper.health_error(),'')
            self.assertEqual(scraper.requests_attempted,scraper.requests_ok)
        for status in (404,410):
            for url,redirect in [(listing()['url'],False),
                     ('https://phoenix.craigslist.org/msg/d/violin/1234567890.html',False),
                     (listing()['url'],True)]:
                with self.subTest(status=status,url=url,redirect=redirect):
                    asyncio.run(check(status,url,redirect))

    def test_terminal_posting_cannot_hide_search_or_access_failure(self):
        urls=['https://sapi.craigslist.org/web/v8/postings/search/full',
              'https://reference.craigslist.org/Areas','https://phoenix.craigslist.org/search/msa',
              'https://craigslist.org.evil/view/d/violin/token','https://other.example/view/d/violin/token']
        async def check(status,url):
            scraper=CraigslistScraper()
            async with scraper.make_client(transport=httpx.MockTransport(
                    lambda r:httpx.Response(status,text='unavailable'))) as client:
                await client.get(url)
                # A terminal item later in the same batch cannot clear an
                # earlier failed search/reference/access request.
                if status in (404,410):
                    await client.get(listing()['url'])
            self.assertIn('HTTP '+str(status),scraper.health_error())
        for status in (404,410):
            for url in urls:
                with self.subTest(status=status,url=url):asyncio.run(check(status,url))
        for status in (403,429,500):
            with self.subTest(status=status):asyncio.run(check(status,listing()['url']))

    def test_detail_cap_applies_even_to_conclusive_titles(self):
        scraper, found, requests = self.search([f"Zeta Strados electric violin {i}" for i in range(5)], {}, cap=2)
        self.assertEqual(len(found), 2)
        self.assertEqual(scraper.coverage_stats["detail_deferred"], 3)
        self.assertEqual(sum("/view/d/" in r.url.path for r in requests), 2)

    def test_case_and_synthony_titles_do_not_buy_detail_requests(self):
        _, found, requests = self.search(["Zeta violin case", "Zeta Synthony Electric Violin Midi Interface - Trade?"], {})
        self.assertEqual(found, [])
        self.assertEqual(sum("/view/d/" in r.url.path for r in requests), 0)

    def test_local_midnight_uses_posting_offset(self):
        soup = BeautifulSoup('<time class="date timeago" datetime="2026-10-01T12:00:00-0700"></time>', "lxml")
        instant = datetime(2026, 10, 6, 1, tzinfo=timezone.utc)
        with patch("scrapers.craigslist.datetime", wraps=datetime) as clock:
            clock.now.side_effect = lambda tz: instant.astimezone(tz)
            self.assertEqual(CraigslistScraper._local_today(soup).isoformat(), "2026-10-05")

    def test_posting_date_is_not_an_event_date(self):
        soup = BeautifulSoup('<p class="attrgroup">posted: 2026-10-01</p><time class="date" datetime="2026-10-01T12:00:00Z"></time>', "lxml")
        self.assertEqual(CraigslistScraper._sale_dates(soup), [])

    def test_mixed_inventory_does_not_join_unrelated_zeta_and_violin(self):
        for body in ("Zeta jacket, Yamaha violin", "Zeta phi beta violin poster",
                     "Zeta electric violin case, skis", "manual for Zeta electric violin",
                     "Zeta guitar and violin", "Zeta Synthony MIDI interface, violin"):
            with self.subTest(body=body):
                self.assertNotEqual(classify(listing("ESTATE SALE", description=body)), "")

    def test_inventory_evidence_does_not_override_absence_or_non_sale(self):
        for suffix in ("; violin is not included", "; not for sale"):
            self.assertNotEqual(classify(listing("ESTATE SALE", description="Zeta electric violin" + suffix)), "")

    def test_search_engine_craigslist_estate_also_checks_event_dates(self):
        item = listing("ESTATE SALE", source="search", description="Zeta electric violin")
        text = page("Zeta electric violin", "dates: 2020-08-22")
        self.assertEqual(inspect_page(item, text, 200, item["url"])[0], "dead")

    def test_estate_alert_exposes_instrument_and_date(self):
        item = listing("ESTATE SALE", description="Furniture, Zeta electric violin with case, skis",
                       estate_sale=True, sale_end="2099-10-06")
        message = TelegramNotifier("", "")._format_listing(1, item)
        self.assertIn("În inventar: Zeta electric violin with case", message)
        self.assertIn("2099-10-06", message)
        self.assertIn("confirmă ridicarea sau expedierea", message)

    def test_us_web_priority_does_not_expand_request_budget(self):
        with patch.object(Config, "BRAVE_QUERIES_PER_RUN", 16):
            for scraper in (GoogleScraper("fake", "fake"), BraveScraper()):
                plan, _ = scraper.plan_queries(0)
                self.assertLessEqual(len(plan), 48 if isinstance(scraper, GoogleScraper) else 16)
                for query in US_PRIORITY_QUERIES:
                    self.assertIn(query, [q for q, _ in plan])
        all_queries = GLOBAL_QUERIES + [f"({k}) ({g})" for k in MATRIX_KEYWORDS for g in SITE_GROUPS]
        self.assertLessEqual(max(map(len, all_queries)), 600)
        self.assertLessEqual(max(len(q.split()) for q in all_queries), 75)

    def test_brave_extra_snippet_brand_is_retained_without_spell_correction(self):
        scraper = BraveScraper()
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(200, json={"web": {"results": [{"url": "https://example.com/item/violin",
                "title": "Electric violin", "description": "Used musical instrument",
                "extra_snippets": ["Owned since 2001. Zeta Strados 5-string electric violin."]}]}})

        original = scraper.make_client
        with patch.object(Config, "BRAVE_API_KEY", "fake"), patch.object(Config, "BRAVE_QUERIES_PER_RUN", 1), \
                patch.object(scraper, "_should_run", return_value=True), patch.object(scraper, "_kv_get", return_value=""), \
                patch.object(scraper, "_kv_set"), patch("scrapers.brave.reserve_request", return_value=True), \
                patch("scrapers.brave.asyncio.sleep"), \
                patch.object(scraper, "make_client", side_effect=lambda **kw: original(transport=httpx.MockTransport(handler), **kw)):
            found = asyncio.run(scraper.search())
        self.assertIn("Zeta Strados", found[0]["description"])
        self.assertEqual(requests[0].url.params["spellcheck"], "false")
        self.assertEqual(requests[0].url.params["extra_snippets"], "true")


if __name__ == "__main__":
    unittest.main()
