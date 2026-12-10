import json, numpy as np, cv2
from PIL import Image
ROOT='/Users/xiaofeiwu/Documents/my-test/game/'
s=open(ROOT+'work/capture/layout.json').read()
D=json.loads(s[s.index('{'):])
G=12.35
NAMES={800004:'Main',800005:'Nuclear',800006:'PassageA',800007:'PassageB',800008:'PassageC',800009:'PassageD',800013:'PlatformRoom',800015:'Stash',800016:'StoreroomB'}
# local footprint (x0,x1,z0,z1) in prefab space, metres
LOCAL={k:(0,G,0,G) for k in (800004,800006,800007,800008,800009)}
LOCAL[800013]=(0,G,0,2*G); LOCAL[800015]=(0,2*G,0,2*G); LOCAL[800005]=(0,2*G,0,3*G)
LOCAL[800016]=(5.97,5.97+2*G,3.12,3.12+G)
def v3(o):
    if not o: return (0.,0.,0.)
    o=o[0]; return tuple(o.get(k,[0.0])[0] for k in('KJJAIIOLENN','OAODCIEKHAH','CFHCKMCEDLN'))
def l2w(px,pz,yaw,lx,lz):
    # Unity yaw: clockwise seen from above. local +x -> (cos, -sin), local +z -> (sin, cos)
    t=np.deg2rad(yaw); c,s_=np.cos(t),np.sin(t)
    return px+lx*c+lz*s_, pz-lx*s_+lz*c
def rooms():
    ids=set()
    for c in D['CPHMHCPHKIN']: ids|={c['HBLKOBICMOH'][0],c['OFBKGIJMCJI'][0]}
    out=[]
    for e in D['KMMNMELFDOI']:
        i=e['GBKPIAPPCME'][0]
        if i not in ids: continue
        t=e['PBNJGHJGPLN'][0]; p=v3(e['HOCJJPLIFDP']); yaw=v3(e.get('IKDJIBBHJEA'))[1]
        x0,x1,z0,z1=LOCAL[t]
        a=l2w(p[0],p[2],yaw,x0,z0); b=l2w(p[0],p[2],yaw,x1,z1)
        out.append(dict(id=i,type=t,name=NAMES[t],x=p[0],z=p[2],yaw=yaw,
            rect=(min(a[0],b[0]),max(a[0],b[0]),min(a[1],b[1]),max(a[1],b[1]))))
    return out
def doors():
    return [(c['HBLKOBICMOH'][0],c['OFBKGIJMCJI'][0],v3(c['ALBFACMBDEC'])[0],v3(c['ALBFACMBDEC'])[2]) for c in D['CPHMHCPHKIN']]
def shot():
    return cv2.imread(ROOT+'logs/shots/shot_213232.png')
def shot_mask(img):
    # vignette-normalised brightness threshold: background level estimated per row (20th percentile)
    g=cv2.GaussianBlur(img.max(axis=2).astype(np.float32),(0,0),2)
    bg=np.percentile(g[:,600:2380],4,axis=1)
    bg=cv2.GaussianBlur(bg.reshape(-1,1),(0,0),15).ravel()
    m=(g>(2.3*bg[:,None]+5)).astype(np.uint8)
    m[:, :600]=0; m[:, 2380:]=0
    return m
