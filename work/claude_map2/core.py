import json, numpy as np, cv2, itertools
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
ROOT=_ROOT + '/'
s=open(ROOT+'work/capture/layout.json').read()
D=json.loads(s[s.index('{'):])
G=12.35
NAMES={800004:'Main',800005:'Nuclear',800006:'PassageA',800007:'PassageB',800008:'PassageC',800009:'PassageD',800013:'PlatformRoom',800015:'Stash',800016:'StoreroomB'}
CELLS={'Main':(1,1),'Nuclear':(2,3),'PassageA':(1,1),'PassageB':(1,1),'PassageC':(1,1),'PassageD':(1,1),'PlatformRoom':(1,2),'Stash':(2,2),'StoreroomB':(2,1)}
def v3(o):
    if not o: return (0.,0.,0.)
    o=o[0]; return tuple(o.get(k,[0.0])[0] for k in('KJJAIIOLENN','OAODCIEKHAH','CFHCKMCEDLN'))
def doors():
    return [(c['HBLKOBICMOH'][0],c['OFBKGIJMCJI'][0],v3(c['ALBFACMBDEC'])[0],v3(c['ALBFACMBDEC'])[2]) for c in D['CPHMHCPHKIN']]
def rooms():
    ids=set()
    for a,b,_,_ in doors(): ids|={a,b}
    out=[]
    for e in D['KMMNMELFDOI']:
        i=e['GBKPIAPPCME'][0]
        if i in ids:
            p=v3(e['HOCJJPLIFDP']); out.append(dict(id=i,name=NAMES[e['PBNJGHJGPLN'][0]],x=p[0],z=p[2],yaw=v3(e.get('IKDJIBBHJEA'))[1]))
    return out
_T={}
def tile(name):
    if name not in _T:
        im=cv2.imread(ROOT+f'maps/room_tiles/ui_img_Room_{name}.png',cv2.IMREAD_UNCHANGED)
        cw,ch=CELLS[name]; _T[name]=(im, cw*G/im.shape[1], ch*G/im.shape[0])  # metres per px (u,v)
    return _T[name]
def tile_to_world(room,k,ox,oz,flip=0):
    """3x3 matrix: tile pixel (u,v,1) -> world (x,z,1).
    image frame: a=u*su (right), b=(h-v)*sv (up); optional mirror; rotate k*90 ccw; put bbox min at local (ox,oz);
    then Unity yaw (clockwise from above): world = pivot + (lx*c+lz*s, -lx*s+lz*c)."""
    im,su,sv=tile(room['name']); h,w=im.shape[:2]; W,H=w*su,h*sv
    A=np.array([[su,0,0],[0,-sv,H],[0,0,1.]])
    if flip: A=np.array([[-1,0,W],[0,1,0],[0,0,1.]])@A
    R=[np.array([[1,0,0],[0,1,0],[0,0,1.]]),np.array([[0,-1,H],[1,0,0],[0,0,1.]]),np.array([[-1,0,W],[0,-1,H],[0,0,1.]]),np.array([[0,1,0],[-1,0,W],[0,0,1.]])][k]
    S=np.array([[1,0,ox],[0,1,oz],[0,0,1.]])
    t=np.deg2rad(room['yaw']); c,s_=np.cos(t),np.sin(t)
    Y=np.array([[c,s_,room['x']],[-s_,c,room['z']],[0,0,1.]])
    return Y@S@R@A
def local_size(name,k):
    cw,ch=CELLS[name]; return (cw*G,ch*G) if k%2==0 else (ch*G,cw*G)
