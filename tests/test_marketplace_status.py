"""Reproduce the Kleinanzeigen and Vintage & Rare alerts of 30 November."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import database
import marketplace_status as stock
from alert_receipts import AlertReceipts
from offer_verifier import availability_conflict, inspect_page, verify_offer

DE_ID = '3556953321'
DE = 'https://www.kleinanzeigen.de/s-anzeige/zeta-violin-geige-5-strings-zeta-rev-2/'+DE_ID+'-74-2152'
VR_ID = '3f57a383-fa96-41ff-99fb-5c5fadbe4506'
VR = 'https://www.vintageandrare.com/l/zeta-violins-jazz-fusion-5-string/'+VR_ID


def german(flags, identifier=DE_ID):
    return (f'<head><link rel="canonical" href="{DE}"></head><main><article id="viewad-product">'
            '<h1 id="viewad-title" data-soldlabel="Verkauft">Zeta Geige 5 Strings</h1>'
            '<div id="viewad-description-text">Jazz Fusion mit Koffer</div><p>Preis 2.800 €</p>'
            '<button disabled>Nachricht schreiben</button></article></main>'
            '<script>Belen.Search.ViewAdView.init({\n'
            + f"    adId:'{identifier}',\n" + ''.join(f'    {k}: {v},\n' for k,v in flags.items())+'    });</script>')


LIVE = dict(showDeletedVeil='false', adExpired='false', showPausedVeil='false', contactPosterEnabled='true')


def vintage(state, quantity, *, entity=VR_ID, stock_id=VR_ID, panel=''):
    row = {'id':{'uuid':entity}, 'type':'listing', 'attributes':{'state':state,'deleted':False,
           'title':'Zeta JV5','description':'Used Jazz Fusion with case'}, 'relationships':{
           'currentStock':{'data':{'type':'stock','id':{'uuid':stock_id}}}}}
    payload = {'marketplaceData':{'entities':{'listing':{entity:row},
               'stock':{stock_id:{'type':'stock','id':{'uuid':stock_id},'attributes':{'quantity':quantity}}}}}}
    script = 'window.__PRELOADED_STATE__ = '+json.dumps(json.dumps(payload))+';'
    return (f'<head><link rel="canonical" href="{VR}"></head><main><h1>Zeta JV5</h1>Price €2500'
            +panel+'</main><script>'+script+'</script>')


class MarketplaceStatusTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = patch.object(database,'DB_PATH',str(Path(tmp.name)/'incident.db'))
        path.start()
        self.addCleanup(path.stop)

    def examine(self, url, html):
        item = {'url': url, 'source':'search','title':'Index title', 'description':'old snippet'}
        verdict, _ = inspect_page(item, html, 200, url, checked_at=100)
        return verdict, item

    def test_rendered_deletion_pause_expiry_and_reopened_ad(self):
        for flag, verdict in [('showDeletedVeil','dead'),('adExpired','dead'),('showPausedVeil','unknown')]:
            state, data = self.examine(DE+'?utm_source=index', german({**LIVE, flag:'true'}))
            self.assertEqual(state, verdict)
            self.assertEqual(data['_market_stock_observation'][0], 'closed' if verdict=='dead' else 'held')
        state, data = self.examine(DE, german(LIVE))
        self.assertEqual(state, 'live')  # translation label and disabled button alone are not sold
        self.assertEqual(data['_primary_available_at'], 100)
        self.assertIn('Jazz Fusion',data['description'])

    def test_visible_primary_vintage_badge_precedes_price_and_conflicting_published_data(self):
        panel = ('<div class="ListingPage_productOrderPanel__x"><h1 class="ListingPage_orderPanelTitle__y">Zeta JV5</h1>'
                 '<div class="OrderPanel_inlineStatusBadgeSold__z">SOLD</div></div>')
        self.assertEqual(self.examine(VR, vintage('published', 1,panel=panel))[0], 'dead')
        state, data = self.examine(VR, vintage('published', 1,panel='<aside class="recommended">'+panel+'</aside>'))
        self.assertEqual(state, 'live')
        self.assertEqual(data['description'],'Used Jazz Fusion with case')
        self.assertEqual(self.examine(VR, vintage('closed', 1))[0], 'dead')
        self.assertEqual(self.examine(VR, vintage('published', 0))[1]['_market_stock_observation'][0], 'held')

    def test_german_deleted_heading_is_primary_not_a_recommendation_or_translation(self):
        sample=german({}).split('<script>')[0]
        self.assertEqual(self.examine(DE,sample.replace('>Zeta Geige','>Gelöscht • Zeta Geige'))[0],'dead')
        active=german(LIVE).replace('Jazz Fusion mit Koffer','Koffer verkauft • Geige verfügbar')
        self.assertEqual(self.examine(DE,active)[0],'live')
        other=sample.replace('>Zeta Geige','>Gelöscht • Zeta Geige').replace('href="'+DE,'href="'+DE.replace(DE_ID,'99999999'))
        self.assertEqual(self.examine(DE,other)[0],'unknown')
        self.assertEqual(self.examine(DE,sample+'<aside><h1>Gelöscht • Andere Geige</h1></aside>')[0],'unknown')

    async def test_partial_german_item_rechecked_once_before_unknown_delivery(self):
        partial=german({}).split('<script>')[0]
        for second,expected in ((german({**LIVE,'showDeletedVeil':'true'}),'dead'),
                                (german(LIVE),'live'),(partial,'unknown')):
            with self.subTest(expected=expected):
                ident={'dead':'3437633598','live':'3530461705','unknown':'3437633599'}[expected]
                url=DE.replace(DE_ID,ident)
                calls=[]
                def handle(req):
                    calls.append(req)
                    return httpx.Response(200,text=(partial if len(calls)==1 else second).replace(DE_ID,ident))
                with patch('offer_verifier.public_dns',AsyncMock(return_value=True)), \
                     patch('primary_page_reserve.fresh_primary_page',AsyncMock(return_value=None)):
                    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                        item={'url':url,'source':'search','title':'Zeta Geige'}
                        state,_=await verify_offer(item,client)
                self.assertEqual(state,expected)
                self.assertEqual([str(r.url) for r in calls],[url,url])
                self.assertEqual(calls[-1].headers['Cache-Control'],'no-cache')
                self.assertEqual(bool(stock.hold(url)),expected=='dead')

    def test_other_item_or_price_only_cannot_authorize_sale_or_stock(self):
        self.assertEqual(stock.target(VR+'?ref=kijiji.ca'), ('Vintage & Rare', VR_ID))
        self.assertEqual(stock.target(DE.replace('www.', 'm.')), ('Kleinanzeigen', DE_ID))
        other = '00000000-0000-0000-0000-000000000099'
        self.assertEqual(self.examine(VR,vintage('closed', 0, entity=other))[0], 'unknown')
        self.assertEqual(self.examine(VR,vintage('published', 5, stock_id=other))[0], 'unknown')
        self.assertEqual(self.examine(DE,german(LIVE, identifier='123'))[0], 'unknown')
        self.assertEqual(self.examine(VR,vintage('closed',0).replace('href="'+VR, 'href="'+VR.replace(VR_ID,other)))[0], 'unknown')
        for url in (DE,VR):
            self.assertEqual(self.examine(url,'<main><h1>Zeta fiddle</h1>Price €2500 Buy now</main>')[0], 'unknown')

    async def test_closed_then_403_then_reopened_gates_initial_alert_and_both_reminders(self):
        for url,closed,opened in [(DE,german({**LIVE, 'showDeletedVeil':'true'}),german(LIVE)),
                                  (VR,vintage('closed',0),vintage('published',1))]:
            receipts = AlertReceipts()
            self.addCleanup(receipts.close)
            receipt = receipts.prepare('chat',{'url':url},'test')
            receipts.delivered(receipt, 1, now=1000)
            async def check(status, markup):
                with patch('offer_verifier.public_dns', AsyncMock(return_value=True)), \
                        patch('primary_page_reserve.fresh_primary_page', AsyncMock(return_value=None)):
                    async with httpx.AsyncClient(transport=httpx.MockTransport(
                            lambda req: httpx.Response(status,text=markup))) as client:
                        return await verify_offer({'url':url,'source':'search','title':'Zeta JV5'},client)
            self.assertEqual((await check(200,closed))[0], 'dead')
            self.assertEqual((await check(403,''))[0], 'dead')
            self.assertTrue(availability_conflict({'url':url+'?utm_source=replay'}, 'live'))
            self.assertFalse(receipts.is_pending(receipt))
            future = time.time()+3600
            self.assertNotIn(receipt, [r['id'] for r in receipts.claim_due('chat', now=future)])
            self.assertNotIn(receipt, [r['id'] for r in receipts.claim_push_due('chat', now=future)])
            stock.remember(stock.target(url), 'live', 1)  # old arrival cannot reopen
            self.assertTrue(stock.hold(url))
            self.assertEqual((await check(200,opened))[0], 'live')
            self.assertTrue(receipts.is_pending(receipt))


if __name__ == '__main__':
    unittest.main()
