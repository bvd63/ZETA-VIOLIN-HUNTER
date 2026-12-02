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

    def test_mixed_retailer_429_never_uses_indexed_secondhand_or_stock_claims(self):
        from retail_catalog import native_stock, native_used, product_key
        from config import Config
        url = 'https://electricviolinshop.com/products/zeta-strados-modern-5-gloss-white'
        item = {'url':url, 'title':'Used ZETA SV25 Strados Modern', 'description':'in stock',
                'condition':'Used', 'source':'search'}
        state, _ = inspect_page(item, '', 429, url)
        self.assertEqual(state, 'unknown')
        with patch.object(Config, 'CONDITION', 'used'):
            self.assertTrue(availability_conflict(item, state))
            key = product_key(url)
            self.assertFalse(availability_conflict({**item, '_catalog_native_used':key}, state))
            self.assertTrue(availability_conflict({**item, '_catalog_native_used':key, 'condition':'New'}, 'live'))
            self.assertTrue(availability_conflict({**item, '_catalog_native_used':key+'-other'}, state))
            self.assertFalse(availability_conflict({**item, 'url':'https://example.com/item/zeta'}, state))
        self.assertEqual(product_key('https://www.electricviolinshop.com/fr/collections/used/products/zeta-strados-modern-5-gloss-white'), key)
        self.assertFalse(product_key('https://electricviolinshop.com.example.com/products/zeta'))
        self.assertTrue(native_used({'_collection':'used'}, 'ZETA JV5'))
        self.assertFalse(native_used({'_collection':'outlet-preowned-and-trade-in-deals'}, 'ZETA JV5'))
        self.assertFalse(native_used({}, 'Vintage sunburst ZETA with used case'))
        self.assertFalse(native_used({}, 'ZETA violin never used'))
        self.assertEqual(native_stock({'available':False}), 'held')
        self.assertEqual(native_stock({'variants':[{'available':False}]}), '')
        self.assertEqual(native_stock({'_collection':'used','variants':[{'available':False}]}), 'held')
        self.assertEqual(native_stock({'available':False,'variants':[{'available':True}]}), '')
        self.assertEqual(native_stock({'variants':[{'available':False},{'available':True}]}), 'live')


    async def test_capriccio_and_unconfirmed_ev04_do_not_enter_the_alert_outbox(self):
        import main
        from config import Config
        from discovery_queue import DiscoveryQueue
        from filters import classify, has_zeta_signal
        from retail_catalog import product_key
        db = database.Database()
        self.addCleanup(db.close)
        cap = {'id':'capriccio', 'url':'https://www.ebay.com/itm/168306459602', 'source':'search',
               'title':'Capriccio Violin Outfit - Model CV44',
               'description':'UP FOR AUCTION. Capriccio Violin Outfit Model CV44. SIZE 4/4.'}
        ev = {'id':'ev04', 'url':'https://www.hotmusicsupply.com/product/zeta-ev04-acoustic-pro-4-string-acoustic-electric-violin',
              'title':'ZETA EV04 Acoustic Pro 4-string acoustic-electric violin','source':'search',
              'description':'$119.20 Original price. Current price: $60.08.'}
        self.assertTrue(has_zeta_signal('CV44'))
        self.assertEqual(classify(cap),'non_zeta')
        self.assertEqual(classify({**cap,'title':'Violon 4/4 CV-44 par Capriccio'}),'non_zeta')
        self.assertEqual(classify({**cap,'title':'ZETA CV44 violon'}),'')
        self.assertEqual(classify({**cap,'title':'ZETA JV5 and Capriccio violin outfit'}),'')
        together = {**cap,'description':'Second instrument included: a ZETA Jazz Fusion violon.'}
        self.assertEqual(classify(together),'non_zeta')
        self.assertEqual(classify({**together,'_primary_content_checked':True}),'')
        for extra in ('Comes with Zeta pickup.', 'Similar to a Zeta violin.', 'Compatible with a Zeta violin.'):
            self.assertEqual(classify({**cap,'description':extra,'_primary_content_checked':True}),'non_zeta')
        self.assertFalse(product_key(ev['url'].replace('.com/', '.com.example/')))
        namespace = 'search:Tavily Search'
        with DiscoveryQueue(namespace) as queue:
            queue.put([cap, ev])
            due = queue.claim(12)
        with patch.object(Config,'CONDITION','used'), patch('main.verify_offer', AsyncMock(return_value=('unknown','HTTP 403'))):
            counts = {}
            self.assertEqual(await main._verify_search_hits(due, db, None, counts, namespace), [])
            self.assertEqual((counts['availability_conflict'],counts['identity_unverified']), (1,1))
            self.assertFalse(db.pending())
        with DiscoveryQueue(namespace) as queue:
            self.assertEqual(queue.conn.execute('SELECT count(*) FROM discovery_queue WHERE namespace=?', (namespace,)).fetchone()[0], 2)
        from offer_verifier import inspect_page
        evidence = '<main><h1>Used ZETA EV04</h1><p>Used instrument</p></main>'
        available = ev.copy()
        inspect_page(available, evidence, 200, ev['url'], checked_at=1)
        self.assertEqual(available.get('_catalog_page_used'), product_key(ev['url']))
        self.assertFalse(availability_conflict(available, 'unknown'))

    def test_primary_retailer_used_and_other_variants(self):
        url = 'https://www.stringworks.com/products/zeta-jazz'
        def page(codes, condition='UsedCondition', title='ZETA Jazz Fusion'):
            offers = [{'availability':'https://schema.org/'+code, 'price':'1000',
                       'itemCondition':'https://schema.org/'+condition} for code in codes]
            product = json.dumps({'@type':'Product', 'name':title, 'url':url, 'offers':offers})
            return f'<main><h1>{title}</h1><script type="application/ld+json">{product}</script></main>'
        closed, c = self.examine(url, page(['SoldOut', 'OutOfStock']))
        self.assertEqual(closed, 'unknown')
        self.assertEqual(c['_market_stock_observation'], ('held',100))
        self.assertTrue(availability_conflict(c, closed))
        live, item = self.examine(url, page(['SoldOut', 'InStock']))
        self.assertEqual(live, 'live')
        self.assertFalse(availability_conflict(item, live))
        self.assertEqual(item['_market_stock_observation'], ('live',100))
        self.assertTrue(availability_conflict(self.examine(url, page(['InStock'],'NewCondition'))[1], 'live'))
        variant, item = self.examine(url+'?variant=42', page(['SoldOut']))
        self.assertEqual(variant,'unknown')
        self.assertNotIn('_market_stock_observation',item)

    def test_primary_buy_button_ignores_recommendations_and_alternate_options(self):
        url = 'https://electricviolinshop.com/products/zeta-strados-modern-5-gloss-white'
        button = '<form action="/cart/add"><button name="add" disabled>Sold out</button></form>'
        html = '<main><section><h1>Pre-owned ZETA</h1>'+button+'</section></main>'
        self.assertEqual(self.examine(url,html)[1]['_market_stock_observation'], ('held',100))
        for rest in ('<aside>'+button+'</aside>', '<div class="product-card">'+button+'</div>',
                     '<select name="id"><option>1</option><option>2</option></select>'+button):
            state, item = self.examine(url,'<main><section><h1>Pre-owned ZETA</h1>'+rest+'</section></main>')
            self.assertEqual(state,'unknown')
            self.assertNotIn('_market_stock_observation',item)

    async def test_mixed_retailer_backlog_retains_unknown_and_held_survives_restart(self):
        import main
        from discovery_queue import DiscoveryQueue
        url = 'https://electricviolinshop.com/products/zeta-strados-modern-5-gloss-white'
        listing = {'url':url, 'id':'retail-233','title':'Zeta SV25 Strados Modern 5 string violin',
                   'description':'A Zeta violin','source':'search'}
        db = database.Database()
        self.addCleanup(db.close)
        namespace = 'search:Brave Search'
        with DiscoveryQueue(namespace) as q:
            q.put([listing])
            claims = q.claim(1)
        with patch('main.verify_offer', AsyncMock(return_value=('unknown','HTTP 429'))):
            drops = {}
            self.assertEqual(await main._verify_search_hits(claims,db,None,drops,namespace), [])
            self.assertEqual(drops['availability_conflict'],1)
        with DiscoveryQueue(namespace) as q:
            self.assertEqual(q.conn.execute('SELECT count(*) FROM discovery_queue WHERE namespace=?',(namespace,)).fetchone()[0],1)
        self.assertEqual(db.pending(),[])
        key = stock.target(url)
        stock.remember(key,'held',200)
        stock.remember(key,'live',180)
        self.assertEqual(stock.hold(url), 'held')
        self.assertEqual(stock.hold(url+'-other'), '')
        stock.remember(key,'live',201)
        self.assertFalse(stock.hold(url))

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

    async def test_december_alerts_at_dispatch(self):
        from notifier import TelegramNotifier
        bot = TelegramNotifier('test', 'chat')
        bot._request = AsyncMock(return_value={'ok': True, 'result':{'message_id':7}})
        for ident in ('3559324497','3566878884','3557817254','3580026666'):
            item = {'url':DE.replace(DE_ID, ident), 'title':'Gelöscht • Zeta Jazz Fusion Violin',
                    'verification':'unknown'}
            self.assertFalse(await bot._send_violin(item, 'test', photo=False))
        bon = {'url':'https://bonhams.com/auctions/14779/lot/301/', 'title':'Vanessa-Mae’s Zeta JV-204'}
        for state in ('unknown','live','dead'):
            self.assertFalse(await bot._send_violin({**bon,'verification':state}, 'test', photo=False))
        bot._request.assert_not_awaited()
        good = {'url':DE.replace(DE_ID,'3587173712'), 'title':'Zeta Jazz Fusion Geige', 'verification':'live'}
        self.assertTrue(await bot._send_violin(good, 'test', photo=False))
        bot._request.assert_awaited_once()

    async def test_german_badge_survives_partial_read_and_confirmed_live_can_reopen(self):
        item = {'url':DE, 'source':'search', 'title':'Gelöscht • Zeta Jazz Fusion Geige'}
        for page,blocked in ((german({}).split('<script>')[0], True), (german(LIVE), False)):
            with patch('offer_verifier.public_dns',AsyncMock(return_value=True)), patch('primary_page_reserve.fresh_primary_page',AsyncMock(return_value=None)):
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200,text=page))) as client:
                    state, _ = await verify_offer(item,client)
            self.assertEqual(availability_conflict(item,state), blocked)
            self.assertEqual(availability_conflict({'url':DE,'title':'Zeta Geige'},'unknown'), blocked)
        primary = german(LIVE).replace('</head>', '<title>Verkauft · Zeta Geige</title></head>')
        self.assertEqual(self.examine(DE,primary)[0], 'dead')
        for title in ('Reserviert • Zeta', ' Abgelaufen · Zeta'):
            self.assertTrue(availability_conflict({'url':DE, 'title':title}, 'unknown'))
        self.assertFalse(availability_conflict({'url':DE,'title':'Zeta Geige','description':'Gelöscht • andere Anzeige'}, 'unknown'))

    async def test_bonhams_archive_and_current_lot_through_delivery_and_reminders(self):
        from datetime import datetime, timezone
        url = 'https://bonhams.com/auctions/14779/lot/301/'
        canonical = 'https://www.bonhams.com/auction/14779/lot/301/vanessa-maes-zeta/'
        self.assertEqual(stock.target(url),stock.target(canonical))
        for invalid in (url.replace('.com/', '.com.example/'), url.replace('bonhams.com','user@bonhams.com'),
                        url.replace('301/','301/more/nested/')):
            self.assertIsNone(stock.target(invalid))
        future = time.time() + 86400
        iso = lambda ts: datetime.fromtimestamp(ts, timezone.utc).isoformat()
        sale = {'iSaleNo':14779,'sSaleType':'PUBLIC','sSaleStatus':'FINISHED',
                'dates':{'end':{'datetime':'2007-01-18T23:59:59+00:00'}}}
        lot = {'iSaleNo':{'iSaleNo':14779},'iSaleLotNo':301,'sSaleLotNoA':'','sDesc':'Zeta JV-204',
               'sCatalogDesc':'<p>Used 1993 Zeta violin.</p>', 'sLotStatus':'BI','isToBeSold':False}
        def html(sale, lot):
            data = {'query':{'auctionId':'14779','lotId':'301'},'props':{'pageProps':{'auction':sale,'lot':lot}}}
            return (f'<head><link rel="canonical" href="{canonical}"></head><h1>Similar items</h1>'
                    '<aside>Already sold in 1995</aside><script type="application/json" id="__NEXT_DATA__">'+json.dumps(data)+'</script>')
        item = {'source':'search','url':url,'title':'Vanessa-Mae ZETA Quartet JV-204'}
        async def verify(code, body):
            with patch('offer_verifier.public_dns',AsyncMock(return_value=True)), patch('primary_page_reserve.fresh_primary_page',AsyncMock(return_value=None)):
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(code,text=body))) as client:
                    return (await verify_offer(item,client))[0]
        self.assertEqual(await verify(403,''), 'unknown')
        self.assertTrue(availability_conflict(item,'unknown'))
        self.assertEqual(await verify(200,html(sale,lot)), 'dead')
        self.assertEqual(stock.hold(canonical),'closed')
        sale.update(sSaleStatus='READY',dates={'end':{'datetime':iso(future)}})
        lot.update(isToBeSold=True, sLotStatus='NEW',hammerTime={'datetime':'2007-01-18T11:00:00+00:00'})
        state = await verify(200,html(sale,lot))
        self.assertEqual(state, 'live')
        self.assertEqual(item['title'], 'Zeta JV-204')
        self.assertFalse(availability_conflict(item,state))
        self.assertEqual(await verify(403,''), 'unknown')
        self.assertTrue(availability_conflict(item,'unknown'))
        receipts = AlertReceipts()
        self.addCleanup(receipts.close)
        receipt = receipts.prepare('chat', item,'test')
        receipts.delivered(receipt)
        self.assertTrue(receipts.is_pending(receipt))
        with patch('marketplace_status.time.time',return_value=future+1):
            self.assertFalse(receipts.is_pending(receipt))
            self.assertEqual(receipts.claim_due('chat'),[])
            self.assertEqual(receipts.claim_push_due('chat'),[])
            self.assertTrue(availability_conflict(item,'live'))
        self.assertEqual(self.examine(url, html(sale,{**lot, 'iSaleLotNo':999}))[0],'unknown')
        self.assertEqual(self.examine(url, html({**sale,'iSaleNo':22},lot))[0],'unknown')
        self.assertEqual(self.examine(url, html({**sale, 'sSaleType':'ONLINE'},lot))[0],'dead')
        self.assertEqual(self.examine(url, html({**sale,'dates':{}},lot))[0],'unknown')
        self.assertEqual(self.examine(url,'<h1>ZETA JV5</h1><p>Price $2000, place bid</p>')[0],'unknown')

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
