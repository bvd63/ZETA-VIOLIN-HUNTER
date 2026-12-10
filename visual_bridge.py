"""Secondary bridge cue from localized DINO patches. Never grants eligibility."""
from functools import lru_cache

import numpy as np
from visual_model import DATA

def region(patches,layout,box):
    dx,dy,w,h=layout
    left,top,right,bottom=box
    x=max(0,min(15,int(dx+left*w)))
    y=max(0,min(15,int(dy+top*h)))
    end_x=min(16,max(x+1,int(np.ceil(dx+right*w))))
    end_y=min(16,max(y+1,int(np.ceil(dy+bottom*h))))
    return patches[y:end_y,x:end_x].astype(np.float32).mean(axis=(0,1))


@lru_cache(maxsize=1)
def references():
    with np.load(DATA/'zeta_bridge_references.npz',allow_pickle=False) as data:
        return data['vectors'],data['kinds'],data['ids']


def locate(description):
    _,patches,layout=description
    vectors,kinds,ids=references()
    dx,dy,w,h=layout
    windows=[]
    for size in (2,4,6):
        for y in range(int(np.ceil(dy)),int(dy+h)-size+1,2):
            for x in range(int(np.ceil(dx)),int(dx+w)-size+1,2):
                windows.append(patches[y:y+size,x:x+size].astype(np.float32).mean(axis=(0,1)))
    if not windows:
        return ''
    windows=np.stack(windows)
    windows/=np.maximum(np.linalg.norm(windows,axis=1,keepdims=True),1e-8)
    scores=windows@vectors.T
    hits=[]
    for kind in ('compact','strados'):
        indices=np.flatnonzero(kinds==kind)
        # Different photos of the same reference violin are one vote.
        peers=np.stack([scores[:,indices[ids[indices]==key]].max(axis=1) for key in set(ids[indices])])
        runner=np.sort(peers,axis=0)[-2]
        margin=runner-scores[:,kinds!=kind].max(axis=1)
        if np.any((runner>=.80)&(margin>=.07)):
            hits.append(kind)
    return hits[0] if len(hits)==1 else ''
