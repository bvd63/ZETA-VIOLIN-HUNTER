"""Photo discovery retains leads. Phone alerts need independent instrument identity."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import numpy as np
from bs4 import BeautifulSoup
import database
from config import Config
from discovery_queue import DiscoveryQueue
from filters import classify,has_zeta_signal
from keywords import market_queries
from notifier import TelegramNotifier
from reverb_api import remember_availability,reactivated
from visual_discovery import in_scope,index_target,targets
from visual_model import match_gallery
from visual_queries import round_number
from visual_search import QUEUE,primary_photos,stage_cards,assess

class VisualTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p=patch.object(database,'DB_PATH',str(Path(tmp.name)/'test.db'));p.start()
        self.addCleanup(p.stop)
        self.db=database.Database()
        self.addCleanup(self.db.close)
        self.url='https://reverb.com/item/234-vintage'
        self.photos=['https://rvb-img.reverb.com/example1.jpg','https://rvb-img.reverb.com/example2.jpg']
        self.item={'id':'item','title':'Electric violin','description':'Used, five strings','url':self.url,
                   'platform':'Reverb','source':'search','_direct_item_candidate':True}
        from visual_model import gallery
        vectors,families,_=gallery()
        self.vectors=list(vectors[families=='jazz'][:2])

    def api_item(self,state):
        return {'id':234,'state':{'slug':state},'title':'Electric violin','description':'Used instrument',
                'make':'','model':'','_links':{'web':{'href':self.url}},
                'photos':[{'_links':{'large_crop':{'href':p}}} for p in self.photos]}

    async def test_query_isolation_and_negatives(self):
        base=market_queries('fr')
        token=round_number.set(0)
        try:
            self.assertEqual(market_queries('fr'),['violon électrique'])
        finally:
            round_number.reset(token)
        self.assertEqual(market_queries('fr'),base)
        for code in ('JV - 204','JV204','JV5','JLP4','EV04','SV14','PV244','JV45'):
            self.assertTrue(has_zeta_signal(code),code)
        self.assertIn('kleinanzeigen.de',targets())
        self.assertIn('leboncoin.fr',targets())
        self.assertIn('kijiji.ca',targets())
        path,q=index_target(0)
        self.assertIn('electric violin',q)
        self.assertTrue(in_scope('https://www.facebook.com/marketplace/item/123/',path))
        self.assertFalse(in_scope('https://www.facebook.com/groups/123/',path))
        self.assertFalse(in_scope('https://facebook.com.invalid/marketplace/item/123/',path))
        for title in ('Zeta JV5 electric violin','Used violin case only','Capriccio electric violin','SOLD electric violin'):
            self.assertEqual(stage_cards([{**self.item,'title':title}]),0,title)
        from visual_search import candidate
        self.assertTrue(candidate(dict(self.item,brand='Marque inconnue')))
        self.assertFalse(candidate(dict(self.item,brand='Yamaha')))
        self.assertEqual(stage_cards([self.item]),1)
        with DiscoveryQueue(QUEUE) as queue:
            self.assertEqual(len(queue.claim(2)),1)

    async def test_matching_photos_with_hidden_identity_are_saved_without_phone_delivery(self):
        from visual_search import REVIEW
        transport=httpx.MockTransport(lambda req:httpx.Response(200,json=self.api_item('live')))
        with patch('offer_verifier.public_dns',AsyncMock(return_value=True)), patch('visual_search.fetch_photo',AsyncMock(side_effect=[b'photo 1',b'photo 2'])), \
             patch('visual_model.describe',side_effect=[(v,None,None) for v in self.vectors]), patch('visual_bridge.locate',return_value=''), patch('visual_model.focused',return_value=None):
            async with httpx.AsyncClient(transport=transport) as http:
                status,_=await assess(dict(self.item),http,self.db)
        self.assertEqual(status,'photo_review')
        self.assertEqual(self.db.pending(),[])
        with DiscoveryQueue(REVIEW) as review:
            item, = review.claim(2)
        self.assertIn(item['image_url'],self.photos)
        self.assertEqual(classify(item),'non_zeta')
        bot=TelegramNotifier('test','test')
        with patch.object(bot,'_request',AsyncMock()) as api:
            self.assertFalse(await bot._send_violin(item,'stale photo-only alert'))
            self.assertFalse(await bot.send_price_drops([(item,{})]))
            api.assert_not_awaited()
        self.assertFalse(self.db.was_url_alerted(self.url))
        item['model']='JV-204'
        item['_primary_content_checked']=True
        with patch('visual_search.verify_offer',AsyncMock(return_value=('live','primary'))):
            self.assertEqual((await assess(item,None,self.db))[0],'text_identified')
        self.assertNotIn('_visual_match',self.db.pending()[0])

    async def test_owner_can_ask_for_saved_photo_leads_without_any_alert(self):
        from telegram_commands import TelegramCommands
        from visual_search import retain_photo_review
        lead=dict(self.item,_visual_match={'family':'jazz','photo':self.photos[0],'views':2})
        retain_photo_review(lead)
        retain_photo_review(dict(lead,url='https://reverb.com/item/235-guitar',title='Gibson guitar, no violin'))
        retain_photo_review(dict(lead,url='https://reverb.com/item/236-zeta',title='Zeta Jazz violin'))  # text route owns it
        commands=TelegramCommands.__new__(TelegramCommands)
        commands.database_factory=database.Database
        text=commands._photo_text()
        self.assertIn(self.url,text)
        self.assertIn('Jazz / JV',text)
        self.assertIn('1 potriviri',text)
        self.assertNotIn('/235',text)
        self.assertNotIn('/236',text)
        self.assertEqual(self.db.pending(),[])
        with patch.object(database.Database,'was_url_alerted',return_value=True):
            self.assertIn('Nicio potrivire',commands._photo_text())

    async def test_reported_instruments_and_cross_brand_violins(self):
        from visual_search import candidate
        for title in ('Jay Turser JTG-2 Violin Shape Electric Guitar',
                      'Ibanez AF95VLS Violin Sunburst','Romain Toutant Electric Violin',
                      'K-Garage elektrische silent viool 4/4','5-snarige 4/4 altviool',
                      'Höfner violin-shaped bass', 'Viola elettrica', 'Zeta JV5 electric guitar'):
            item=dict(self.item,title=title,_visual_instrument_query=True)
            self.assertTrue(classify(item),title)
            self.assertFalse(candidate(item),title)
        for title in ('Zeta JV5 violon avec étui','Zeta Jazz Fusion Violin with guitar amp',
                      'Zeta Strados Geige','Zeta Jazz Fusion sunburst','JV-204 electric violin'):
            self.assertEqual(classify(dict(self.item,title=title)),'',title)

    async def test_all_nine_reported_telegram_titles_block_delivery_even_with_a_photo_match(self):
        titles = (
            'Romain Toutant Electric Violin',
            'Jay Turser JTG-2 Violin-shape Electric Guitar',
            'K.Garage elektrische silent viool 4/4 + koffer, strijkstok',
            'Een witte viool en een zwarte electrische viool beide 4/4',
            'Elektrische Viool 4/4',
            'Ibanez AF95VLS Violin Sunburst',
            '5 snarige 4/4 altviool compleet met toebehoren.',
            'Carlo Giordano 4/4 E-Violine 4-saitig',
            'PROJECT Unbranded MIJ violin style electric guitar (Violin Burst)',
        )
        bot = TelegramNotifier('fixture','owner')
        with patch.object(bot,'_request',AsyncMock()) as api:
            for title in titles:
                with self.subTest(title=title):
                    item=dict(self.item,title=title,verification='live',_visual_verified_photos=self.photos,
                              _visual_instrument_query=True,_visual_match={'item':database.canonical_url(self.url),
                              'version':1,'family':'jazz','photo':self.photos[0],'views':6})
                    self.assertTrue(classify(item))
                    self.assertFalse(await bot._send_violin(item,'saved photo-only alert'))
            api.assert_not_awaited()

    async def test_genre_is_not_a_model_on_broad_violin_queries(self):
        item=dict(self.item, _visual_instrument_query=True, description='Great for jazz fusion.')
        self.assertEqual(classify(item),'non_zeta')
        self.assertEqual(classify(dict(item,model='Jazz Fusion')),'')
        self.assertEqual(classify(dict(item,model='Jazz Fusion',brand='Another maker')),'brand_conflict')
        self.assertEqual(classify(dict(item,description='Electric violin, original Zeta Jazz Standard.')),'')

    async def test_legacy_alarm_retirement_preserves_ack_and_allows_later_identity(self):
        from alert_receipts import AlertReceipts, PHOTO_HEADING
        r=AlertReceipts()
        self.addCleanup(r.close)
        old=r.prepare('owner',self.item,PHOTO_HEADING+'\nElectric violin')
        r.delivered(old,2,now=1000)
        self.db.record_alert(self.item,100)
        r.push_starting(old)
        other=dict(self.item,url='https://reverb.com/item/9999')
        verified=r.prepare('owner',other,'Zeta Jazz Fusion JV5')
        r.delivered(verified,3,now=1000)
        self.assertEqual(r.retire_photo_alerts(),1)
        self.assertEqual(r.retire_photo_alerts(),0)
        self.assertEqual(r.conn.execute('SELECT acknowledged_at,next_reminder,push_next_attempt FROM alert_receipts WHERE id=?',(old,)).fetchone(),(None,None,None))
        self.assertTrue(next(x for x in r.push_active('owner') if x['id']==old)['technically_closed'])
        self.assertEqual([x['id'] for x in r.claim_due('owner',now=10**10)],[verified])
        self.assertNotIn(old,[x['id'] for x in r.claim_push_due('owner',now=10**10)])
        self.assertFalse(self.db.was_url_alerted(self.url))
        self.assertTrue(r.is_pending(verified))
        new=r.prepare('owner',dict(self.item,model='JV5'),'Confirmed by primary model')
        self.assertNotEqual(old,new)
        self.assertFalse(r.was_delivered(new))
        self.db.record_alert(self.item,100)
        self.assertTrue(self.db.was_url_alerted(self.url))

    async def test_later_gallery_pages_reuse_vectors_without_displacing_text_search(self):
        item=dict(self.item,_native_photos=[f'https://example.com/photo-{i}.jpg' for i in range(7)])
        fetch=AsyncMock(side_effect=lambda _,p:p.encode())
        with patch('visual_search.verify_offer',AsyncMock(return_value=('live','primary'))), \
             patch('visual_search.fetch_photo',fetch),patch('visual_model.describe',return_value=(self.vectors[0],None,None)), \
             patch('visual_bridge.locate',return_value=''),patch('visual_model.focused',return_value=None), \
             patch('visual_model.match_photos',side_effect=[None,{'index':6,'family':'uncertain','views':2}]):
            self.assertEqual((await assess(item,None,self.db))[0],'more_photos_pending')
            self.assertEqual(fetch.await_count,6)
            self.assertEqual((await assess(item,None,self.db))[0],'photo_review')
            self.assertEqual(fetch.await_count,7)
            self.assertEqual(self.db.pending(),[])
            self.assertEqual(item['image_url'],item['_native_photos'][6])

    async def test_index_failure_retained_and_tavily_can_recover_in_existing_allowance(self):
        from visual_discovery import index_slot,index_outcome,spare_tavily
        from provider_state import store
        slot=index_slot(0)
        index_outcome(slot,False)
        with store() as conn:
            conn.execute('UPDATE visual_index_backlog SET due=0');conn.commit()
        self.assertEqual(index_slot(3),slot)
        url='https://www.facebook.com/marketplace/item/123/'
        transport=httpx.MockTransport(lambda req:httpx.Response(200,json={'results':[{'url':url,'title':'Electric fiddle','content':'Used'}]}))
        async with httpx.AsyncClient(transport=transport) as http:
            with patch.object(Config,'TAVILY_API_KEY','fixture'),patch('provider_state.reserve_work',return_value=True):
                rows=await spare_tavily('electric fiddle','facebook.com/marketplace/item',http,{})
            self.assertEqual(rows[0]['url'],url)
            with patch.object(Config,'TAVILY_API_KEY','fixture'),patch('provider_state.reserve_work',return_value=False):
                self.assertIsNone(await spare_tavily('x','kijiji.ca',http,{}))
        index_outcome(slot,True)
        self.assertNotEqual(index_slot(7),slot)

    async def test_reopened_once_and_item_binding(self):
        old={'id':'old','platform':'Reverb','url':self.url,'title':'Zeta violin'}
        self.db.record_alert(old,10)
        remember_availability(self.api_item('ended'))
        self.assertFalse(reactivated('234'))
        self.assertTrue(self.db.was_url_alerted(self.url))
        remember_availability(self.api_item('live'))
        stamp=reactivated('234')
        self.assertTrue(stamp)
        self.assertFalse(self.db.was_url_alerted(self.url))
        remember_availability(self.api_item('live'))
        self.assertEqual(stamp,reactivated('234'))
        self.db.record_alert(old,10)
        self.assertTrue(self.db.was_url_alerted(self.url))
        self.assertFalse(reactivated('235'))

    async def test_primary_gallery_never_uses_another_offer_or_thumbnail(self):
        for url in ('https://www.facebook.com/marketplace/item/123/','https://www.leboncoin.fr/ad/instruments_de_musique/123',
                    'https://www.kleinanzeigen.de/s-anzeige/elektrische-geige/12345-74-7',
                    'https://www.kijiji.ca/v-violin/city/violin/12345','https://www.ebay.com/itm/123456789012'):
            item={'url':url,'image_url':'https://example.com/index.jpg'}
            soup=BeautifulSoup('<meta property="og:url" content="'+url+'"><meta property="og:image" content="https://example.com/primary.jpg"><aside><img src="https://example.com/other.jpg"></aside>','lxml')
            primary_photos(item,soup,[],url)
            self.assertEqual(item['_primary_photos'],['https://example.com/primary.jpg'])
            item.pop('_primary_photos')
            primary_photos(item,soup,[],'https://another.example/item/987654321')
            self.assertNotIn('_primary_photos',item)

    async def test_bad_image_or_model_leaves_text_path_independent(self):
        self.assertIsNone(match_gallery([]))
        unknown=AsyncMock(return_value=('unknown','blocked'))
        with patch('visual_search.verify_offer',unknown),patch('visual_search.fetch_photo',AsyncMock()) as fetch:
            self.assertEqual((await assess(self.item,None,self.db))[0],'unverified_stock')
            fetch.assert_not_awaited()
        known=dict(self.item,title='Zeta Jazz Fusion JV5 violin',source='native')
        with patch('visual_search.verify_offer',AsyncMock(return_value=('live','primary'))),patch('visual_model.describe') as embed:
            self.assertEqual((await assess(known,None,self.db))[0],'text_identified')
            embed.assert_not_called()
        forged=dict(self.item,_visual_match={'family':'jazz','version':1,'photo':self.photos[0],'item':'wrong'})
        self.assertEqual(classify(forged),'non_zeta')

if __name__=='__main__':
    unittest.main()
