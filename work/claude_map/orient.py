import sys; sys.path.insert(0,'/Users/xiaofeiwu/Documents/my-test/game/work/claude_map')
from common import *
import collections
R=rooms(); img=shot(); M=shot_mask(img); H,W=M.shape
s,ox,oy=15.25,1580,1268
def tile(name): return np.array(Image.open(ROOT+f'maps/room_tiles/ui_img_Room_{name}.png').convert('RGBA'))
def orient(a,o):  # o=(flip,k): optional horizontal flip then k x 90deg clockwise
    if o[0]: a=a[:, ::-1]
    return np.rot90(a,-o[1])
res=collections.defaultdict(list)
for r in R:
    x0,x1,z0,z1=r['rect']
    px0,px1,py0,py1=int(round(ox+x0*s)),int(round(ox+x1*s)),int(round(oy-z1*s)),int(round(oy-z0*s))
    cx0,cx1,cy0,cy1=max(px0,600),min(px1,2380),max(py0,0),min(py1,H)
    vis=(cx1-cx0)*(cy1-cy0)/((px1-px0)*(py1-py0)) if cx1>cx0 and cy1>cy0 else 0
    if vis<0.6: print(r['id'],r['name'],'not visible enough',round(vis,2)); continue
    t=tile(r['name']); sc={}
    for f in (0,1):
        for k in range(4):
            a=orient(t,(f,k))
            if (a.shape[0]>a.shape[1]*1.2)!=((py1-py0)>(px1-px0)*1.2) and abs(a.shape[0]-a.shape[1])>20: continue
            a=cv2.resize(a,(px1-px0,py1-py0),interpolation=cv2.INTER_AREA)
            am=(a[...,3]>128)[cy0-py0:cy1-py0,cx0-px0:cx1-px0]; mm=M[cy0:cy1,cx0:cx1]>0
            # screen orientation -> local orientation: undo yaw (k_local = k - yaw/90)
            kl=(k-int(round(r['yaw']/90)))%4
            sc[(f,kl)]=((am&mm).sum())/max(1,(am|mm).sum())
    top=sorted(sc.items(),key=lambda kv:-kv[1])
    print(r['id'],r['name'],int(r['yaw']),' '.join(f'{k}:{v:.3f}' for k,v in top[:4]))
    res[r['name']].append(sc)
print()
for n,l in res.items():
    keys=set.intersection(*[set(x) for x in l])
    agg={k:np.mean([x[k] for x in l]) for k in keys}
    print(n,len(l),' '.join(f'{k}:{v:.3f}' for k,v in sorted(agg.items(),key=lambda kv:-kv[1])[:4]))
