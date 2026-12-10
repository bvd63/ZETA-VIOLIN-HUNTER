"""Photo-only nearest-neighbour retrieval against labeled instrument and control views."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import os

import numpy as np
from PIL import Image, ImageOps

DATA = Path(__file__).parent / 'data'
MODEL_SHA256 = '3afdc8bc63b50558d6e5770f5b799bb82455c2311183a2de43803f343a29d917'
FAMILIES = {'jazz': 'Jazz / JV', 'jlp': 'JLP / Jean-Luc Ponty', 'strados': 'Strados',
            'other_zeta': 'alte modele Zeta'}


@lru_cache(maxsize=1)
def session():
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    options.enable_cpu_mem_arena = False
    return ort.InferenceSession(os.getenv('ZETA_VISUAL_MODEL', '/opt/zeta/dinov2.onnx'),
                                options, providers=['CPUExecutionProvider'])


def describe(photo: bytes):
    """The model receives only decoded pixels. No URL, filename, EXIF or listing text."""
    with Image.open(BytesIO(photo)) as source:
        if source.width * source.height > 24_000_000 or min(source.size) < 70:
            raise ValueError('unsupported image size')
        source.thumbnail((1000, 1000))
        image = ImageOps.exif_transpose(source).convert('RGB')
    # Preserve the outline and scroll/tailpiece even in a long, narrow photo.
    w,h=image.size
    scale=16/max(w,h)
    layout=((16-w*scale)/2,(16-h*scale)/2,w*scale,h*scale)
    image = ImageOps.pad(image, (224,224), Image.Resampling.BICUBIC, color=(125,125,125))
    pixels = np.asarray(image, dtype=np.float32) / 255
    pixels -= np.array([.485,.456,.406], dtype=np.float32)
    pixels /= np.array([.229,.224,.225], dtype=np.float32)
    features = session().run(None, {'pixel_values':pixels.transpose(2,0,1)[None]})[0][0]
    vector = features[0]
    return vector / max(np.linalg.norm(vector), 1e-8), features[1:].reshape(16,16,-1).astype(np.float16),layout


def focused(photo):
    """Remove a uniform studio backdrop; a crop never counts as another camera angle."""
    with Image.open(BytesIO(photo)) as source:
        if source.width * source.height > 24_000_000 or min(source.size)<70:
            return None
        frame=ImageOps.exif_transpose(source).convert('RGB')
    preview=frame.copy()
    preview.thumbnail((200,200))
    rgb=np.asarray(preview,dtype=np.float32)
    corners=np.stack([np.median(part,axis=(0,1)) for part in
        (rgb[:5,:5],rgb[-5:,:5],rgb[:5,-5:],rgb[-5:,-5:])])
    bg=np.median(corners,axis=0)
    if np.sum(np.linalg.norm(corners-bg,axis=1)<32)<3:
        return None
    mask=np.linalg.norm(rgb-bg,axis=2)>60
    y,x=np.nonzero(mask)
    if len(x)<75 or mask.mean()>.75:
        return None
    left,right=np.percentile(x,[1,99]);top,bottom=np.percentile(y,[1,99])
    h,w=mask.shape
    box=(max(0,(left-4)/w),max(0,(top-4)/h),min(1,(right+4)/w),min(1,(bottom+4)/h))
    if (box[2]-box[0])*(box[3]-box[1])>.86:
        return None
    crop=frame.crop(tuple(round(a*(frame.width if i%2==0 else frame.height)) for i,a in enumerate(box)))
    if min(crop.size)<70:
        return None
    if crop.width>crop.height*1.35:
        crop=crop.transpose(Image.Transpose.ROTATE_90)
    crop.thumbnail((640,640))
    buf=BytesIO();crop.save(buf,format='PNG')
    return describe(buf.getvalue())[0]


def embed(photo: bytes):
    return describe(photo)[0]


@lru_cache(maxsize=2)
def gallery(file='zeta_visual_references.npz'):
    with np.load(DATA / file, allow_pickle=False) as data:
        return data['vectors'], data['families'], data['ids']


@lru_cache(maxsize=2)
def instrument_direction(file):
    """Balanced ridge fit on reference listings only. Each instrument has one vote."""
    x,families,ids=gallery(file)
    y=np.where(families=='control',-1.,1.)
    weights=np.asarray([1./np.sum(ids==ident) for ident in ids])
    for label in (-1,1):
        select=y==label
        weights[select] *= len(y)/(2*weights[select].sum())
    center=np.average(x,axis=0,weights=weights)
    design=x-center
    root=np.sqrt(weights)
    coefficients=np.linalg.solve((design@design.T)*np.outer(root,root)+np.eye(len(x))*.28,root*y)
    return center,design.T@(root*coefficients)


def compare(vector, reference=None):
    vectors, families, ids = gallery() if reference is None else reference
    scores = vectors @ vector
    positive = families != 'control'
    best = int(np.argmax(np.where(positive, scores, -2)))
    score = float(scores[best])
    margin = score - float(scores[~positive].max())
    rivals = positive & (families != families[best])
    family = str(families[best]) if score - float(scores[rivals].max()) >= .035 else 'uncertain'
    supporting_ids = set(ids[positive & (scores > scores[~positive].max())])
    return {'score':round(score,4), 'margin':round(margin,4), 'family':family,
            'references':len(supporting_ids),
            'reference':str(ids[best])}


def match_gallery(photos,reference=None):
    """Ignore missing/poor views. Keep the actual matched photo index for the alert."""
    results = [dict(compare(v,reference), index=i) for i,v in enumerate(photos) if v is not None]
    matches = [r for r in results if r['score'] >= .72 and r['margin'] >= .045
               or r['score'] >= .78 and r['margin'] >= .035]
    # Near-identical re-uploads do not constitute a second angle.
    distinct = []
    for row in sorted(matches,key=lambda r:r['score']+r['margin'],reverse=True):
        if all(float(photos[row['index']] @ photos[other['index']]) < .985 for other in distinct):
            distinct.append(row)
    consensus = []
    for row in sorted(results,key=lambda r:r['score'],reverse=True):
        if row['score'] >= .50 and row['margin'] >= .015 and all(
                float(photos[row['index']] @ photos[other['index']]) < .985 for other in consensus):
            consensus.append(row)
    multi_angle = (len(consensus) >= 3 and consensus[0]['score'] >= .77
                   and sum(row['references'] >= 3 and row['margin'] >= .04 for row in consensus) >= 2)
    if not distinct and not multi_angle:
        return None
    best = distinct[0] if distinct else consensus[0]
    if len(distinct) < 2 and not multi_angle:
        support = any(row['index'] != best['index'] and row['score'] >= .50 and row['margin'] >= .075
                      and float(photos[row['index']] @ photos[best['index']]) < .985 for row in results)
        strong = best['score'] >= .80 and best['margin'] >= .06 and support
        if not strong and not (best['score'] >= .86 and best['margin'] >= .10):
            return None
    family = best['family']
    if family == 'uncertain' or sum(r['family'] == family for r in distinct) < 2:
        family = 'uncertain'
    return dict(best,family=family,views=len(consensus) if multi_angle else len(distinct),match=True)


def smoke_check():
    import hashlib
    from visual_bridge import locate
    path=Path(os.environ['ZETA_VISUAL_MODEL'])
    if hashlib.sha256(path.read_bytes()).hexdigest()!=MODEL_SHA256:
        raise ValueError('unexpected model digest')
    sample=BytesIO()
    Image.new('RGB',(128,180),(40,62,70)).save(sample,format='PNG')
    desc=describe(sample.getvalue())
    if desc[0].shape!=(384,) or abs(np.linalg.norm(desc[0])-1)>.001:
        raise ValueError('invalid model output')
    for name in ('zeta_visual_references.npz','zeta_focused_references.npz'):
        compare(desc[0],gallery(name))
    locate(desc)


def match_photos(vectors,crops):
    match=match_gallery(vectors)
    if match:
        return match
    # Require two different photographs plus a matching positive exemplar before
    # a linear combination of prototypes may recover an unusual instrument.
    if len(vectors)>=2:
        center,direction=instrument_direction('zeta_visual_references.npz')
        order=sorted(range(len(vectors)),key=lambda i:float((vectors[i]-center)@direction),reverse=True)
        first=order[0]
        if float((vectors[first]-center)@direction)>=.75:
            corroborated=any(float((vectors[j]-center)@direction)>=.45 and
                             float(vectors[first]@vectors[j])<.985 for j in order[1:])
            anchor=compare(vectors[first])
            if corroborated and anchor['score']>=.58 and anchor['margin']>=.035:
                return dict(anchor,index=first,family='uncertain',views=2,match=True)
    if not any(crop is not None for crop in crops):
        return None
    # One vector per physical view in each pass. Two crops of the same photo
    # cannot corroborate each other. Use the actual matching image in the alert.
    return match_gallery([v if c is None else c for v,c in zip(vectors,crops)],gallery('zeta_focused_references.npz'))
