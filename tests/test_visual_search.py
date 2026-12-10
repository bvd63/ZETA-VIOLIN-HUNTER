"""Visual matching adds an alert route; it cannot grant availability or manufacture an identity."""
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

    async def test_multiple_views_reach_the_existing_outbox_with_hidden_text(self):
        from main import _deliver
        from price_tracker import PriceTracker
        transport=httpx.MockTransport(lambda req:httpx.Response(200,json=self.api_item('live')))
        with patch('offer_verifier.public_dns',AsyncMock(return_value=True)), patch('visual_search.fetch_photo',AsyncMock(side_effect=[b'photo 1',b'photo 2'])), \
             patch('visual_model.describe',side_effect=[(v,None,None) for v in self.vectors]), patch('visual_bridge.locate',return_value=''), patch('visual_model.focused',return_value=None):
            async with httpx.AsyncClient(transport=transport) as http:
                status,_=await assess(dict(self.item),http,self.db)
        self.assertEqual(status,'visual_queued')
        item=self.db.pending()[0]
        self.assertEqual(classify(item),'')
        self.assertIn(item['image_url'],self.photos)
        text=TelegramNotifier('test','test')._format_listing(1,item)
        self.assertIn('MARCĂ DE VERIFICAT',text)
        self.assertNotIn('VIOARĂ ZETA GĂSITĂ',text)
        sent=[]
        async def send(items):
            sent.extend(items)
            return items
        notifier=AsyncMock()
        notifier.send_listings.side_effect=send
        self.assertFalse(self.db.was_url_alerted(self.url))
        tracker=PriceTracker()
        try:
            # Unknown or a fresh SOLD state cannot escape the visual delivery guard.
            with patch('main._verify_delivery_offer',AsyncMock(return_value=('unknown','offline'))):
                self.assertEqual(await _deliver(notifier,self.db,tracker,[item]),0)
            with patch('main._verify_delivery_offer',AsyncMock(return_value=('dead','sold'))):
                self.assertEqual(await _deliver(notifier,self.db,tracker,[item]),0)
            self.assertFalse(sent)
            with patch('main._verify_delivery_offer',AsyncMock(return_value=('live','primary'))):
                self.assertEqual(await _deliver(notifier,self.db,tracker,[item]),1)
            self.assertTrue(self.db.was_url_alerted(self.url))
        finally:
            tracker.close()

    async def test_later_gallery_pages_reuse_vectors_without_displacing_text_search(self):
        item=dict(self.item,_native_photos=[f'https://example.com/photo-{i}.jpg' for i in range(7)])
        fetch=AsyncMock(side_effect=lambda _,p:p.encode())
        with patch('visual_search.verify_offer',AsyncMock(return_value=('live','primary'))), \
             patch('visual_search.fetch_photo',fetch),patch('visual_model.describe',return_value=(self.vectors[0],None,None)), \
             patch('visual_bridge.locate',return_value=''),patch('visual_model.focused',return_value=None), \
             patch('visual_model.match_photos',side_effect=[None,{'index':6,'family':'uncertain','views':2}]):
            self.assertEqual((await assess(item,None,self.db))[0],'more_photos_pending')
            self.assertEqual(fetch.await_count,6)
            self.assertEqual((await assess(item,None,self.db))[0],'visual_queued')
            self.assertEqual(fetch.await_count,7)
            self.assertEqual(self.db.pending()[0]['image_url'],item['_native_photos'][6])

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
