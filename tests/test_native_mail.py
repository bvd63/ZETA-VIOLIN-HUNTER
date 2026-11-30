"""Exercise email decoding/UID checkpoints with an isolated SQLite file and fake IMAP."""
import json
import os
import ssl
import tempfile
import threading
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

import database
import native_mail as mail
from discovery_queue import DiscoveryQueue
from provider_state import read


LINKS = {
    'Willhaben': ('https://www.willhaben.at/iad/kaufen-und-verkaufen/d/geige-z%C3%A4ta-123456/', '123456'),
    'Kijiji': ('https://www.kijiji.ca/v-string-instrument/oshawa-durham-region/zeta-electric-violin-with-case/1736361026', '1736361026'),
    'Kleinanzeigen': ('https://www.kleinanzeigen.de/s-anzeige/zeta-jazz-violin-5-strings-rev-2-geige/3569583482-74-2148', '3569583482'),
    'Leboncoin': ('https://www.leboncoin.fr/ad/instruments_de_musique/3269447854', '3269447854'),
    'Reverb': ('https://reverb.com/fr/item/103084523-zeta-jazz-fusion', '103084523'),
    'Subito': ('https://www.subito.it/strumenti-musicali/violino-zeta-acoustic-pro-5-corde-taranto-667364110.htm', '667364110'),
    'Ricardo': ('https://www.ricardo.ch/de/a/zeta-elektro-geige-1264116010/', '1264116010'),
}
SETTINGS = {'NATIVE_MAIL_IMAP_HOST': 'imap.example.test', 'NATIVE_MAIL_IMAP_USER': 'collector@example.test',
            'NATIVE_MAIL_IMAP_PASSWORD': 'MOCKprivate', 'NATIVE_MAIL_IMAP_FOLDER': 'Saved searches'}


def message(text=None):
    msg = EmailMessage()
    msg['Subject'] = 'Zeta Jazz JLP sold or new, cannot be trusted'
    msg.set_content(LINKS['Leboncoin'][0] if text is None else text)
    return msg.as_bytes()


class IMAP:
    def __init__(self, messages):
        self.messages = messages
        self.validity = 1
        self.fetches = []
        self.searches = []
        self.login_args = None
        self.select_args = None

    def __enter__(self):
        self.thread = threading.get_ident()
        return self

    def __exit__(self, *args):
        return False

    def login(self, username, password):
        self.login_args = (username, password)
        return 'OK', []

    def select(self, folder, *, readonly):
        self.select_args = (folder, readonly)
        return 'OK', [str(len(self.messages)).encode()]

    def response(self, key):
        value = self.validity if key == 'UIDVALIDITY' else max(self.messages, default=0) + 1
        return key, [str(value).encode()]

    def uid(self, op, *args):
        if op == 'SEARCH':
            assert args[:2] == (None, 'UID')
            lo, hi = map(int, args[-1].split(':'))
            self.searches.append((lo, hi))
            return 'OK', [b' '.join(str(n).encode() for n in sorted(self.messages) if lo <= n <= hi)]
        assert op == 'FETCH'
        number, spec = int(args[0]), args[1]
        assert spec == f'(UID RFC822.SIZE BODY.PEEK[]<0.{mail.BYTE_LIMIT}>)'
        self.fetches.append(number)
        raw = self.messages[number]
        header = f'8 (BODY[]<0> {{{min(len(raw), mail.BYTE_LIMIT)}}}'.encode()
        # Real servers may put UID and size after the literal.
        return 'OK', [(header, raw[:mail.BYTE_LIMIT]), f' UID {number} RFC822.SIZE {len(raw)})'.encode()]


class NativeMailTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for target in [patch.object(database, 'DB_PATH', str(Path(temp.name) / 'native.db')),
                       patch.dict(os.environ, SETTINGS, clear=True)]:
            target.start()
            self.addCleanup(target.stop)
        self.mailbox = IMAP({1: message()})
        network = patch.object(mail.imaplib, 'IMAP4_SSL', return_value=self.mailbox)
        self.connect = network.start()
        self.addCleanup(network.stop)

    def test_recognizes_exact_hosts_and_all_seven_item_types(self):
        for platform, (url, uid) in LINKS.items():
            with self.subTest(platform=platform):
                self.assertEqual(mail.item_key(url + '?utm_source=mail#ref'), (platform, uid))
                self.assertEqual(mail.item_key(url.replace('https://www.', 'https://')), (platform, uid))
        for url in ('https://leboncoin.fr/ad/category/12/../345', 'https://kijiji.ca/b-canada/zeta/k0l0',
                    'https://ricardo.ch.evil.test/de/a/zeta-12', 'https://subito.it@evil.test/items/zeta-12.htm',
                    'http://reverb.com/item/123', 'https://evil.test/redirect?to=https://reverb.com/item/123',
                    'https://www.reverb.com/item/123/more', 'https://www.willhaben.at/iad/kaufen-und-verkaufen/d/a%2fb-12',
                    'https://www.willhaben.at/iad/kaufen-und-verkaufen/d/a%252fb-12',
                    'https://reverb.com:8443/item/12', 'https://reverb.com/item/12\nBAD',
                    'https://www.kleinanzeigen.de/s-anzeige/bad-slug/12-tail', 'https://reverb.com/item/12%5C..',
                    'https://www.leboncoin.fr/recherche?category=30', 'https://www.kijiji.ca/redirect/listing/12',
                    'https://www.ricardo.ch/fr/c/violons-12/', 'https://reverb.com/item/1/../2'):
            self.assertIsNone(mail.item_key(url), url)

    def test_mime_parts_attachments_queries_and_duplicates(self):
        msg = EmailMessage()
        msg['Subject'] = 'Zeta JLP no risk SOLD, 800 EUR'
        msg.set_content('No direct link here.')
        url = LINKS['Kleinanzeigen'][0]
        msg.add_alternative(f'<a href="{url}?secret=abc&amp;tracking=xyz#id">FAKE untrusted title</a>'
                            f'<a href="{url}">duplicate</a><a href="https://evil.test/?u={LINKS["Reverb"][0]}">tracking</a>'
                            f'<img src="{LINKS["Subito"][0]}">', subtype='html', cte='quoted-printable')
        msg.add_attachment(message(LINKS['Reverb'][0]), maintype='application', subtype='octet-stream',
                           filename='forward.eml')
        result = mail._candidates(msg.as_bytes())
        self.assertEqual(len(result), 1)
        item = result[0]
        self.assertTrue(item['_native_mail'] and item['_direct_item_candidate'] and item['_query_identity_unverified'])
        self.assertEqual((item['title'], item['description'], item['source'], item['url']), ('', '', 'search', url))
        for value in ('FAKE', 'SOLD', 'secret', '800', 'tracking', 'asserted', 'EUR'):
            self.assertNotIn(value, str(item))

    async def test_disabled_and_incomplete_do_not_login(self):
        with patch.dict(os.environ, clear=True):
            self.assertEqual((await mail.poll_native_mail())['state'], 'disabled')
            os.environ['NATIVE_MAIL_IMAP_HOST'] = 'mail.example'
            self.assertEqual((await mail.poll_native_mail())['state'], 'incomplete')
            self.assertEqual(read(mail.HEALTH_KEY)['state'], 'incomplete')
        self.connect.assert_not_called()

    async def test_imap_readonly_durable_resume_real_queue_and_uidvalidity(self):
        self.mailbox.messages[4] = message('jazz has sold: see https://evil.test/123 (no verified item)')
        first = await mail.poll_native_mail()
        self.assertEqual(first['state'], 'ok', first)
        self.assertEqual((first['messages'], first['links_queued'], first['no_item_links']), (2, 1, 1))
        self.assertFalse(first['backlog'])
        self.assertNotEqual(self.mailbox.thread, threading.get_ident())
        self.assertEqual(self.mailbox.select_args, ('"Saved searches"', True))
        self.assertTrue(self.connect.call_args.kwargs['ssl_context'].check_hostname)
        self.assertEqual(self.connect.call_args.kwargs['ssl_context'].verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(self.connect.call_args.kwargs['port'], 993)
        self.assertEqual(self.mailbox.fetches, [1, 4])
        second = await mail.poll_native_mail()
        self.assertEqual((second['messages'], second['links_queued'], second['messages_total']), (0, 0, 2))
        self.assertEqual(self.mailbox.fetches, [1, 4])
        self.mailbox.validity += 1
        self.mailbox.messages = {1: message(LINKS['Ricardo'][0])}
        third = await mail.poll_native_mail()
        self.assertEqual(third['messages_total'], 1)
        self.assertEqual(self.mailbox.fetches, [1, 4, 1])
        with DiscoveryQueue(mail.NAMESPACE) as queue:
            self.assertEqual({item['platform'] for item in queue.claim(10)}, {'Ricardo', 'Leboncoin'})

    async def test_queue_then_checkpoint_replays_without_duplicate_or_losing_lease(self):
        original = mail._checkpoint
        with patch.object(mail, '_checkpoint', side_effect=RuntimeError('MOCKprivate')):
            failed = await mail.poll_native_mail()
        self.assertEqual(failed['state'], 'error')
        self.assertNotIn('MOCKprivate', json.dumps(failed))
        with DiscoveryQueue(mail.NAMESPACE) as queue:
            claimed = queue.claim(1)
            self.assertEqual(len(claimed), 1)
        with patch.object(mail, '_checkpoint', wraps=original):
            replay = await mail.poll_native_mail()
        self.assertEqual(replay['links_queued'], 1)
        with DiscoveryQueue(mail.NAMESPACE) as queue:
            self.assertEqual(queue.due_count(), 0)
            n = queue.conn.execute('SELECT count(*) FROM discovery_queue').fetchone()[0]
            self.assertEqual(n, 1)
        self.assertEqual(self.mailbox.fetches, [1, 1])

    async def test_batch_limit_eventually_covers_all_uids_and_duplicate_links(self):
        self.mailbox.messages = {n: message() for n in range(1, 13)}
        first = await mail.poll_native_mail()
        self.assertTrue(first['backlog'], first)
        self.assertEqual(first['messages'], mail.MESSAGE_LIMIT)
        second = await mail.poll_native_mail()
        self.assertFalse(second['backlog'])
        self.assertEqual(second['messages_total'], 12)
        self.assertEqual(self.mailbox.fetches, list(range(1, 13)))
        with DiscoveryQueue(mail.NAMESPACE) as queue:
            self.assertEqual(queue.due_count(), 1)

    async def test_failed_uid_fetch_cannot_skip_to_next_or_advance_cursor(self):
        real_uid = self.mailbox.uid
        def wrong(op, *args):
            if op == 'FETCH':
                return 'OK', [(b'1 (BODY[] {3}', b'abc'), b'UID 999 RFC822.SIZE 3)']
            return real_uid(op, *args)
        with patch.object(self.mailbox, 'uid', side_effect=wrong):
            outcome = await mail.poll_native_mail()
        self.assertEqual((outcome['state'], outcome['error']), ('error', 'fetch_identity'))
        fixed = await mail.poll_native_mail()
        self.assertEqual(fixed['links_queued'], 1)
        self.assertEqual(self.mailbox.fetches, [1])

    async def test_oversize_and_malformed_message_preserved_for_review(self):
        self.mailbox.messages = {1: b'x' * (mail.BYTE_LIMIT + 1), 2: b'', 3: message()}
        result = await mail.poll_native_mail()
        self.assertEqual((result['state'], result['held_total'], result['links_queued']), ('partial', 2, 1))
        self.assertEqual(self.mailbox.fetches, [1, 2, 3])
        with DiscoveryQueue(mail.NAMESPACE) as queue:
            self.assertEqual(queue.conn.execute('SELECT uid,reason FROM native_mail_held ORDER BY uid').fetchall(),
                             [(1, 'oversized'), (2, 'invalid')])
        repeated = await mail.poll_native_mail()
        self.assertEqual((repeated['state'], repeated['held_total'], repeated['messages']), ('partial', 2, 0))

    async def test_sparse_billion_uid_mailbox_and_disabled_transition(self):
        uid = 2650000100
        self.mailbox.messages = {uid: message()}
        first = await mail.poll_native_mail()
        self.assertEqual((first['state'], first['messages'], first['backlog']), ('ok', 1, False))
        self.assertEqual(self.mailbox.searches, [(1, uid)])
        with patch.dict(os.environ, clear=True):
            with patch.object(mail, 'write', wraps=mail.write) as write_health:
                await mail.poll_native_mail()
                await mail.poll_native_mail()
                self.assertEqual(write_health.call_count, 1)
        self.assertEqual(read(mail.HEALTH_KEY)['state'], 'disabled')

    async def run_page(self, body, status=200, headers=None):
        import main
        from work_context import spending_scope

        item = mail._candidates(message(LINKS['Ricardo'][0]))[0]
        db = database.Database()
        dropped = {}
        try:
            with db.conn:
                db.conn.execute('DELETE FROM pending_alerts')
            with spending_scope('queue'), patch('offer_verifier.public_dns', new=AsyncMock(return_value=True)):
                async with httpx.AsyncClient(transport=httpx.MockTransport(
                        lambda req: httpx.Response(status, text=body, headers=headers))) as client:
                    await main._verify_search_hits([item], db, client, dropped)
            return len(db.pending()), dropped, item
        finally:
            db.close()

    async def test_closed_primary_overrides_buy_buttons_and_foreign_stock(self):
        heading = '<main><h1>Zeta Jazz Fusion JV5 electric violin</h1><p>Preis 300 CHF</p>'
        foreign = '<aside><a href="/de/a/geige-222/">Similar violin: Buy it now</a></aside>'
        for label in ('Verkauft', 'Der Artikel wurde erfolgreich verkauft.',
                      'Dieser Artikel wurde für CHF 300.00 verkauft.', 'Vendu', 'Venduto', 'Sold'):
            with self.subTest(label=label):
                count, drops, _ = await self.run_page(heading + '<strong>' + label + '</strong>' + foreign + '</main>')
                self.assertEqual((count, drops.get('dead_link')), (0, 1), drops)
        cached = '<main><h1>Zeta JV5 electric violin</h1>Price 900 CHF</main>'
        with patch('primary_page_reserve.fresh_primary_page', new=AsyncMock(return_value=cached)) as fallback:
            count, drops, _ = await self.run_page(heading + '<strong>Reserviert</strong></main>')
        self.assertEqual((count, drops.get('availability_conflict')), (0, 1))
        fallback.assert_not_awaited()

    async def test_recommendation_sold_status_and_inline_seller_terms_do_not_bury_live_item(self):
        for detail in ('<aside>This item is no longer available</aside>', '<nav>Verkauft</nav>',
                       '<p><b>Vendu</b> par un particulier</p>',
                       '<span>Sold</span> as is', '<p id="description">Case no longer available</p>',
                       '<p>Der Bogen ist nicht mehr verfügbar.</p>', '<strong hidden>Verkauft</strong>',
                       '<section data-testid="related"><strong>Sold</strong></section>',
                       '<div><a href="/de/a/other-234/">Other violin</a><p>Verkauft</p></div>'):
            with self.subTest(detail=detail):
                page = '<main><h1>Zeta Jazz Fusion JV5 electric violin</h1><p>Preis 300 CHF</p>' + detail + '</main>'
                count, drops, _ = await self.run_page(page)
                self.assertEqual(count, 1, (detail, drops))

    async def test_foreign_recommendation_cannot_supply_identity(self):
        for card in ('<section class="similar-items"><b>Zeta Jazz Fusion JV5 electric violin</b></section>',
                     '<div><a href="/de/a/other-234/">Zeta Jazz Fusion JV5 electric violin</a>'
                     '<strong>CHF 300</strong></div>',
                     '<div aria-label="suggested listings"><h2>Zeta Jazz Fusion JV5 electric violin</h2></div>'):
            with self.subTest(card=card):
                count, _, item = await self.run_page('<main><h1>Instrumentation</h1><p>Preis 20 CHF</p>' + card + '</main>')
                self.assertEqual(count, 0)
                self.assertNotIn('Jazz Fusion', item['description'])

    async def test_redirect_soft_mismatch_captcha_and_hard_gone(self):
        offer = '<main><h1>Zeta Jazz Fusion JV5 violin</h1>Price 900 EUR</main>'
        for head in ('<link rel="canonical" href="/de/a/other-1234/">',
                     '<meta property="og:url" content="https://reverb.com/item/1234">',
                     '<title>Ricardo Captcha</title>'):
            count, drops, _ = await self.run_page('<head>' + head + '</head>' + offer)
            self.assertEqual((count, drops.get('identity_unverified')), (0, 1))
        count, drops, _ = await self.run_page(offer, 302, {'Location': '/de/a/other-1234/'})
        self.assertEqual((count, drops.get('identity_unverified')), (0, 1))
        count, drops, _ = await self.run_page(offer, 410)
        self.assertEqual((count, drops.get('dead_link')), (0, 1))

    async def test_unsafe_settings_and_failed_auth_are_secret_free(self):
        with patch.dict(os.environ, {'NATIVE_MAIL_IMAP_FOLDER': 'X\r\nNOOP'}):
            result = await mail.poll_native_mail()
        self.assertEqual(result['error'], 'configuration')
        self.connect.assert_not_called()
        with patch.object(self.mailbox, 'login', side_effect=mail.imaplib.IMAP4.error('bad password: MOCKprivate')):
            result = await mail.poll_native_mail()
        self.assertEqual(result['state'], 'error')
        self.assertEqual(result['error'], 'authentication:error')
        self.assertNotIn('MOCKprivate', json.dumps(read(mail.HEALTH_KEY)))


if __name__ == '__main__':
    unittest.main()
