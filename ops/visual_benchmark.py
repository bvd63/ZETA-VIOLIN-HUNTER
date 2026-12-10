"""Rebuild the gallery or run a photo-only held-out test against public Reverb examples.

Run with PYTHONPATH=. python ops/visual_benchmark.py <photo-cache> [--build].
Each cache entry is <listing id>/<photo index>.jpg. The manifest assigns the split
before extraction. Only pixels go to embed(), only vectors go to the matcher.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
from visual_model import DATA, embed, focused, match_photos


def download(root):
    """Fetch only photos named in the manifest, from the public Reverb CDN."""
    from urllib.parse import urlsplit
    import httpx
    rows=list(csv.DictReader((DATA/'zeta_visual_examples.csv').open()))
    with httpx.Client(timeout=35,follow_redirects=False) as http:
        for row in rows:
            ident=row['reverb_id']
            folder=root/ident
            folder.mkdir(parents=True,exist_ok=True)
            missing=[i for i in row['photos'].split() if not (folder/(i+'.jpg')).exists()]
            if not missing:
                continue
            response=http.get('https://api.reverb.com/api/listings/'+ident,headers={'Accept-Version':'3.0'})
            response.raise_for_status()
            item=response.json()
            if str(item.get('id'))!=ident:
                raise ValueError('primary listing ID mismatch')
            for i in missing:
                links=item['photos'][int(i)]['_links']
                url=(links.get('large_crop') or links.get('small_crop') or links['thumbnail'])['href']
                if urlsplit(url).hostname!='rvb-img.reverb.com' or urlsplit(url).scheme!='https':
                    raise ValueError('unknown image host')
                response=http.get(url)
                response.raise_for_status()
                if not response.headers.get('content-type','').startswith('image/'):
                    raise ValueError('photo unavailable')
                (folder/(i+'.jpg')).write_bytes(response.content)


def build_bridges(root):
    from visual_model import describe
    from visual_bridge import region
    vectors,kinds,ids=[],[],[]
    with (DATA/'zeta_bridge_regions.csv').open() as stream:
        for row in csv.DictReader(stream):
            photo=(root/row['reverb_id']/(row['photo']+'.jpg')).read_bytes()
            _,patches,layout=describe(photo)
            v=region(patches,layout,[float(row[k]) for k in ('left','top','right','bottom')])
            vectors.append(v/max(np.linalg.norm(v),1e-8))
            kinds.append(row['kind'])
            ids.append(row['reverb_id'])
    np.savez_compressed(DATA/'zeta_bridge_references.npz',vectors=vectors,kinds=kinds,ids=ids)


def hidden_photo(photo,boxes):
    from io import BytesIO
    from PIL import Image,ImageDraw,ImageStat
    if not boxes:
        return photo
    with Image.open(BytesIO(photo)) as source:
        frame=source.convert('RGB')
    w,h=frame.size
    for left,top,right,bottom in boxes:
        area=(max(0,int(left*w)-2),max(0,int(top*h)-2),min(w,int(right*w)+2),min(h,int(bottom*h)+2))
        if area[2]>area[0] and area[3]>area[1]:
            fill=tuple(int(x) for x in ImageStat.Stat(frame.crop(area)).median)
            ImageDraw.Draw(frame).rectangle(area,fill=fill)
    stream=BytesIO()
    frame.save(stream,format='PNG')
    return stream.getvalue()


def evaluate(root, build=False):
    masks=json.loads((DATA/'zeta_visual_test_masks.json').read_text())
    with (DATA/'zeta_visual_examples.csv').open() as stream:
        samples = list(csv.DictReader(stream))
    reference_ids = {row['reverb_id'] for row in samples if row['split'] == 'reference'}
    seen_photos = set()
    vectors, crops, families, ids = [], [], [], []
    tests = []
    for row in samples:
        ident = row['reverb_id']
        photos = []
        for number in row['photos'].split():
            photo = (root/ident/(number+'.jpg')).read_bytes()
            digest = hashlib.sha256(photo).digest()
            if row['split'] == 'reference':
                seen_photos.add(digest)
                if build:
                    vectors.append(embed(photo))
                    crop=focused(photo)
                    crops.append(vectors[-1] if crop is None else crop)
                    families.append(row['family'])
                    ids.append(ident)
            else:
                if ident in reference_ids or digest in seen_photos:
                    raise ValueError('Reference instrument or photo leaked into held-out test')
                photos.append(hidden_photo(photo,masks.get(ident+'/'+number,[])))
        if photos:
            tests.append((ident,row['family'],photos,row['split']))
    if build:
        build_bridges(root)
        np.savez_compressed(DATA/'zeta_focused_references.npz',vectors=crops,families=families,ids=ids)
        np.savez_compressed(DATA/'zeta_visual_references.npz', vectors=np.asarray(vectors),
                            families=np.asarray(families), ids=np.asarray(ids))
    results = []
    for ident,family,photos,split in tests:
        match = match_photos([embed(photo) for photo in photos],[focused(photo) for photo in photos])
        results.append({'id':ident,'split':split,'label':family,'match':match})
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache',type=Path)
    parser.add_argument('--build',action='store_true')
    parser.add_argument('--download',action='store_true')
    args=parser.parse_args()
    if args.download:
        download(args.cache)
    print(json.dumps(evaluate(args.cache,args.build),indent=2))
