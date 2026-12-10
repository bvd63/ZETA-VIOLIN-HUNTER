"""Replay masked seller photographs through discovery, primary checking and notification formatting.

Run from the repo with PYTHONPATH=. and the same photo cache as visual_benchmark.
No platform, Telegram or Pushover requests. A temporary SQLite DB contains all state.
"""
import asyncio
import csv
import json
from pathlib import Path
import tempfile
from unittest.mock import AsyncMock,patch

import httpx
import database
from config import Config
from discovery_queue import DiscoveryQueue
from notifier import TelegramNotifier
from price_tracker import PriceTracker
from visual_model import DATA
from visual_search import QUEUE,assess,stage_cards
from ops.visual_benchmark import hidden_photo

async def replay(root):
    masks=json.loads((DATA/'zeta_visual_test_masks.json').read_text())
    examples=list(csv.DictReader((DATA/'zeta_visual_examples.csv').open()))
    output=[]
    with tempfile.TemporaryDirectory() as tmp, patch.object(database,'DB_PATH',tmp+'/replay.db'):
        from main import _deliver
        db=database.Database()
        prices=PriceTracker()
        try:
            for index,(ident,state) in enumerate([('84467854','live'),('103084523','live'),('101270413','live'),
                        ('69991738','live'),('91933196','live'),('69778830','live'),('84467854','sold')]):
                row=next(r for r in examples if r['reverb_id']==ident)
                # Opaque fake item ID and gallery URLs. No real model, brand, slug or metadata survives.
                key=str(7800000+index)
                url='https://reverb.com/item/'+key
                item={'id':key,'url':url,'title':'Violon électrique','platform':'Reverb','source':'search',
                      'description':'Instrument de seconde main'}
                images={}
                for j,num in enumerate(row['photos'].split()):
                    photo_url=f'https://images.example.com/photo/{j}'
                    raw=(root/ident/(num+'.jpg')).read_bytes()
                    images[photo_url]=hidden_photo(raw,masks.get(ident+'/'+num,[]))
                def response(request):
                    if request.url.host!='api.reverb.com' or request.url.path.rsplit('/',1)[-1]!=key:
                        raise AssertionError('unexpected destination')
                    return httpx.Response(200,json={'id':int(key),'state':{'slug':state},'title':item['title'],
                        'description':item['description'],'condition':{'display_name':'Good'},'make':'','model':'',
                        '_links':{'web':{'href':url}},'photos':[{'_links':{'large_crop':{'href':p}}} for p in images]})
                async def image(_http,p):
                    return images[p]
                delivered=[]
                async def telegram(method,payload):
                    delivered.append({'method':method,'photo':payload.get('photo'),'visual_label':'MARCĂ DE VERIFICAT' in
                        (payload.get('caption') or payload.get('text') or '')})
                    return {'ok':True,'result':{'message_id':123}}
                stage_cards([item])
                with DiscoveryQueue(QUEUE) as queue:
                    claimed=queue.claim(1)[0]
                async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as http:
                    from offer_verifier import verify_offer
                    async def current_again(item,_http):
                        return await verify_offer(item,http)
                    with patch('offer_verifier.public_dns',AsyncMock(return_value=True)),patch('visual_search.fetch_photo',image), \
                         patch('main._verify_delivery_offer',current_again),patch.object(Config,'SEND_PHOTOS',True):
                        status,_=await assess(claimed,http,db)
                        pending=db.pending()
                        notifier=TelegramNotifier('offline','offline')
                        with patch.object(notifier,'_request',side_effect=telegram):
                            await _deliver(notifier,db,prices,pending)
                output.append(dict(source_example=ident,primary_state=state,outcome=status,delivery=delivered))
                expected=state=='live' and row['family']!='control'
                assert not delivered and not pending,(ident,status,delivered)
                assert (status=='photo_review')==expected,(ident,status)
                if expected:
                    with DiscoveryQueue('visual:review') as saved:
                        assert saved.conn.execute('SELECT 1 FROM discovery_queue WHERE namespace=? AND key=?',
                            (saved.namespace,url)).fetchone(), ident
        finally:
            prices.close()
            db.close()
    return output


if __name__=='__main__':
    import sys
    print(json.dumps(asyncio.run(replay(Path(sys.argv[1]))),indent=2))
