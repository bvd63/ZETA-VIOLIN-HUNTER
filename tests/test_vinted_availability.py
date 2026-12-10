"""US item 10831194709 and UK sold violin 10550068534, with scrubbed page data."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

import database
import marketplace_status as stock
from alert_receipts import AlertReceipts
from filters import classify
from liveness import is_live
from notifier import TelegramNotifier
from offer_verifier import availability_conflict, inspect_page, verify_offer
from vinted_availability import MAX_PAGE_CHARS

ID = '10831194709'
URL = 'https://www.vinted.com/items/' + ID + '-custom-green-zeta-strados-modern-electric-violin'
UK = 'https://www.vinted.co.uk/items/10550068534-violin'


def page(url=URL, *, item=ID, closed=False, buy=True, reserved=False, hidden=False, brand='Stentor',
         availability='InStock', offer_url=None, canonical=None, badge='', prefix='', tail='', extra=None):
    record = [{'itemId':item, 'isClosed':closed}, {'id':item, 'can_buy':buy, 'is_reserved':reserved, 'is_hidden':hidden}]
    if extra:
        record.append(extra)
    chunk = json.dumps([1, 'aa:' + json.dumps(record)])
    name = 'Custom Green Zeta Strados Modern Electric Violin'
    offer = {'@type':'Offer', 'url':offer_url or url, 'availability':availability, 'price':99,
             'priceCurrency':'USD', 'itemCondition':'https://schema.org/UsedCondition'}
    product = {'@type':'Product', 'name':name, 'description':'Used electric violin','brand':{'name':brand},'offers':offer}
    return (f'<head><link rel="canonical" href="{canonical or url}"></head>' + prefix
            + '<main><div class="test_item-page-sidebar-content">'
            + f'{badge}<div><div data-testid="item-page-summary-plugin"><h1>{name}</h1></div></div></div></main>'
            + '<script>self.__next_f.push(' + chunk + ')</script>'
            + '<script type="application/ld+json">' + json.dumps(product) + '</script>' + tail)


class VintedTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(database, 'DB_PATH', str(Path(tmp.name) / 'alerts.db')))

    def examine(self, markup, url=URL):
        listing = {'url':url, 'source':'search', 'title':'Zeta sample', 'description':'unverified'}
        verdict, _ = inspect_page(listing, markup, 200, url, checked_at=100)
        return verdict, listing

    def test_streamed_primary_offer_preserves_candidate_and_discloses_conflicting_brand(self):
        state, item = self.examine(page(prefix='<script>' + ' ' * 750_000 + '</script>'))
        self.assertEqual(state, 'live')
        self.assertEqual((item['price'], item['condition'], item['brand_to_check']), ('99 USD', 'Used', 'Stentor'))
        self.assertEqual(classify(item), 'brand_conflict')
        msg = TelegramNotifier('', '')._format_listing(1, {**item, 'verification':state})
        self.assertIn('MARCĂ DE VERIFICAT', msg.splitlines()[0])
        self.assertIn('Stentor', msg)
        self.assertNotIn('FAKE', msg)
        _, agreed = self.examine(page(brand='ZETA Music Systems'))
        self.assertNotIn('brand_to_check', agreed)
        self.assertNotIn('CANDIDAT ZETA', TelegramNotifier('', '')._format_listing(1, agreed).splitlines()[0])

    def test_sold_reserved_hidden_and_other_item_controls(self):
        self.assertEqual(self.examine(page(UK, item='10550068534', closed=True, buy=False), UK)[0], 'dead')
        for flags in (dict(reserved=True),dict(hidden=True)):
            verdict, item = self.examine(page(**flags))
            self.assertEqual(verdict, 'unknown')
            self.assertTrue(item['_availability_conflict'])
        for flags in (dict(buy=False),dict(closed='false'),dict(availability=''),dict(offer_url=UK)):
            self.assertEqual(self.examine(page(**flags))[0], 'unknown')
        self.assertEqual(self.examine(page(extra={'itemId':'12345','isClosed':True}))[0], 'live')
        self.assertEqual(self.examine(page(item='12345', closed=True))[0], 'unknown')
        self.assertEqual(self.examine(page(canonical=UK, closed=True))[0], 'unknown')
        self.assertEqual(self.examine(page(availability='https://schema.org/SoldOut', buy=False))[0], 'dead')
        self.assertTrue(self.examine(page(availability='SoldOut'))[1].get('_availability_conflict'))
        self.assertEqual(self.examine(page(availability='https://example.org/SoldOut'))[0], 'unknown')
        self.assertEqual(self.examine(page(tail=' '*MAX_PAGE_CHARS))[0], 'unknown')

    def test_primary_sold_badge_and_recommendation(self):
        label = '<div role="presentation" class="web_ui__Cell__success">Sold</div>'
        self.assertEqual(self.examine(page(badge=label))[0], 'dead')
        self.assertEqual(self.examine(page(badge='<aside>'+label+'</aside>'))[0], 'live')
        self.assertEqual(self.examine(page(badge='<div data-testid="similar-items">'+label+'</div>'))[0], 'live')
        self.assertEqual(self.examine(page(badge='<div itemprop="description">sold separately</div>'))[0], 'live')

    def test_only_bound_public_host_and_path_can_set_state(self):
        self.assertEqual(stock.target(URL+'?referrer=catalog'), ('Vinted', 'vinted.com:'+ID))
        self.assertNotEqual(stock.target(URL), stock.target(URL.replace('.com','.co.uk')))
        for url in (URL.replace('www.', 'example@www.'),URL.replace('.com/', '.com.example.net/'),
                    URL.replace('.com/','.com:1234/'), URL.replace('/items/','/catalog/'), URL+'%2fother'):
            self.assertIsNone(stock.target(url))

    async def test_legacy_liveness_reads_the_streamed_sold_flag(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(
                200, text=page(UK, item='10550068534', closed=True, buy=False, prefix=' ' * 650_000)))) as client:
            self.assertFalse((await is_live(UK, client))[0])

    async def test_closed_or_reserved_blocks_both_reminder_queues_through_transient_failure(self):
        receipts = AlertReceipts()
        self.addCleanup(receipts.close)
        rid = receipts.prepare('chat', {'url':URL}, 'test')
        receipts.delivered(rid, 1, now=100)
        async def check(code, body='', location=None):
            headers = {'Location':location} if location else {}
            with patch('offer_verifier.public_dns', AsyncMock(return_value=True)), \
                    patch('primary_page_reserve.fresh_primary_page', AsyncMock(return_value=None)):
                async with httpx.AsyncClient(transport=httpx.MockTransport(
                        lambda req:httpx.Response(code, text=body, headers=headers))) as client:
                    return await verify_offer({'url':URL,'title':'Zeta electric violin','source':'search'},client)
        for code, markup, verdict in [(200,page(closed=True),'dead'),(410,'','dead'),(200,page(reserved=True),'unknown')]:
            self.assertEqual((await check(code,markup))[0], verdict)
            self.assertIn(stock.hold(URL), ('closed','held'))
            await check(403)
            self.assertTrue(availability_conflict({'url':URL},'live'))
            self.assertFalse(receipts.is_pending(rid))
            self.assertFalse(receipts.claim_due('chat',now=5_000))
            self.assertFalse(receipts.claim_push_due('chat',now=5_000))
            self.assertEqual((await check(200,page()))[0], 'live')
            self.assertTrue(receipts.is_pending(rid))
        self.assertEqual((await check(302,location=UK))[0], 'unknown')


if __name__ == '__main__':
    unittest.main()
