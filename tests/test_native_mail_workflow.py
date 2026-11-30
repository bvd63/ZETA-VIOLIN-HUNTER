"""Native alerts, primary verification, deduplication and receipt attribution."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

import database
from candidate_audit import record_candidate
from discovery_queue import DiscoveryQueue
from native_mail import NAMESPACE, _candidates
from offer_verifier import inspect_page, verify_offer
from pipeline_health import snapshot
from work_context import work_kind


URL = 'https://www.kleinanzeigen.de/s-anzeige/geige/3569583482-74-2148'
OTHER = 'https://www.kleinanzeigen.de/s-anzeige/geige/3569583483-74-2148'
ALIAS = URL.replace('/geige/', '/zeta-jazz-fusion/')


def from_mail(url):
    return _candidates(('Subject: Zeta JV5 in stock\r\n\r\n' + url).encode())[0]


class NativeWorkflowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(database, 'DB_PATH', str(Path(tmp.name) / 'native.db')))
        # main creates its status tracker at import time, including in a clean CI process.
        import main
        self.main = main
        self.db = database.Database()
        self.addCleanup(self.db.close)

    async def test_mail_tick_verifies_selected_primary_items_before_delivery(self):
        active = from_mail(URL)
        closed = from_mail(OTHER)
        with DiscoveryQueue(NAMESPACE) as queue:
            queue.put([active, closed])
        seen = []
        async def primary(item, http):
            seen.append((item['url'], work_kind.get()))
            if item['url'] == OTHER:
                return 'dead', 'primary item sold'
            markup = '<main><h1>Zeta Jazz Fusion JV5</h1><div id="description">Used electric violin</div></main>'
            return inspect_page(item, markup, 200, URL)
        with patch('native_mail.poll_native_mail', AsyncMock(return_value={'state': 'ok'})), \
                patch.object(self.main, '_local_now', return_value=datetime(2026, 11, 30, 12, 30)), \
                patch.object(self.main, 'verify_offer', side_effect=primary):
            await self.main.native_mail_tick()
        self.assertEqual(set(seen), {(URL, 'queue'), (OTHER, 'queue')})
        self.assertEqual([i['url'] for i in self.db.pending()], [URL])
        self.assertFalse(self.db.was_url_alerted(URL))
        with DiscoveryQueue(NAMESPACE) as queue:
            self.assertEqual(queue.due_count(), 0)

    async def test_cross_id_or_external_redirect_cannot_supply_item_content(self):
        calls = []
        def redirect(req):
            calls.append(str(req.url))
            return httpx.Response(302, headers={'Location': OTHER})
        candidate = from_mail(URL)
        with patch('offer_verifier.public_dns', AsyncMock(return_value=True)):
            async with httpx.AsyncClient(transport=httpx.MockTransport(redirect)) as http:
                state, _ = await verify_offer(candidate, http)
        self.assertEqual(calls, [URL])
        self.assertEqual(state, 'unknown')
        self.assertTrue(self.main._needs_primary_identity(candidate, state))
        for target in (OTHER, URL.replace('kleinanzeigen.de', 'example.com')):
            with self.subTest(target=target):
                state, _ = inspect_page(candidate, '<h1>Zeta JV5 violin</h1>', 200, target)
                self.assertEqual(state, 'unknown')
                self.assertEqual(candidate['title'], '')

    async def test_native_mail_preserves_core_window_and_claims(self):
        with DiscoveryQueue(NAMESPACE) as queue:
            queue.put([from_mail(URL)])
        with patch('native_mail.poll_native_mail', AsyncMock(return_value={'state':'ok'})), \
                patch.object(self.main, '_local_now', return_value=datetime(2026, 11, 30, 9, 58)), \
                patch.object(self.main, '_verify_search_hits', AsyncMock()) as verify:
            await self.main.native_mail_tick()
        verify.assert_not_awaited()
        with DiscoveryQueue(NAMESPACE) as queue:
            self.assertEqual(queue.due_count(), 1)

    def test_first_observation_and_delivery_across_changed_slug(self):
        mail = from_mail(URL)
        record_candidate(mail, 'discovered', discovery_source='Native mail')
        item = {'id': 'german-listing', 'platform': 'Kleinanzeigen', 'url': ALIAS,
                'title': 'Zeta Jazz Fusion violin', 'verification': 'live'}
        record_candidate(item, 'discovered', discovery_source='Brave Search')
        record_candidate(item, 'discovered', discovery_source='Exa Search')
        self.db.record_alert(item, 1200)
        record_candidate(item, 'delivered')
        record_candidate(mail, 'discovered', discovery_source='Native mail')
        report = snapshot(self.db.conn)['recent_native_mail_items']
        self.assertEqual(len(report), 1)
        record = report[0]
        self.assertEqual(record['collector'], 'Brave Search')
        self.assertEqual(record['availability_at_delivery'], 'live')
        self.assertLessEqual(record['mail_discovered_at'], record['collector_discovered_at'])
        self.assertLessEqual(record['collector_discovered_at'], record['telegram_accepted_at'])
        self.assertTrue(self.db.was_url_alerted(URL))
        self.assertTrue(self.db.was_url_alerted(URL.replace('www.', 'm.')))
        self.assertFalse(self.db.was_url_alerted(OTHER))


if __name__ == '__main__':
    unittest.main()
