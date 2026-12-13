import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
import sys; sys.path.insert(0,_ROOT + '/work/claude_map2')
from core import *
img=cv2.imread(ROOT+'logs/shots/shot_213232.png')
g=img.max(axis=2).astype(np.float32)
gb=cv2.GaussianBlur(g,(0,0),1.5)
bg=cv2.GaussianBlur(cv2.erode(gb,np.ones((241,241),np.uint8)),(0,0),60)
M=(gb>1.55*bg+6).astype(np.float32)
valid=np.zeros_like(M); valid[:, 640:2340]=1; valid[330:660,2330:]=0
cv2.imwrite('/tmp/mask.png',(M*valid*255).astype(np.uint8))
def w2s(a,bx,bz): return np.array([[a,0,bx],[0,-a,bz],[0,0,1.]])
def warp(room,k,ox,oz,flip,P):
    im=tile(room['name'])[0]
    Mx=P@tile_to_world(room,k,ox,oz,flip)
    return cv2.warpAffine(im[:,:,3].astype(np.float32)/255,Mx[:2],(img.shape[1],img.shape[0]),flags=cv2.INTER_LINEAR)
def score(A):
    return float((A*(2*M-1)*valid).sum()), float((A*valid).sum())
P=w2s(15.38,1956-24.7*15.38,618+42.76*15.38)
R=rooms(); best={}
for name in CELLS:
    inst=[r for r in R if r['name']==name]
    res=[]
    for k in range(4):
        W,H=local_size(name,k)
        offs=[(0,0)] if CELLS[name]==(1,1) else [(0,0),(-W,0),(0,-H),(-W,-H)]
        if name=='StoreroomB': offs=[(sx*5.97+(0 if sx>0 else -W), sz*3.12+(0 if sz>0 else -H)) for sx in(1,-1) for sz in(1,-1)]+[(sx*3.12+(0 if sx>0 else -W), sz*5.97+(0 if sz>0 else -H)) for sx in(1,-1) for sz in(1,-1)]+offs
        for (ox,oz) in offs:
            for flip in (0,1):
                sc=[score(warp(r,k,ox,oz,flip,P)) for r in inst]
                tot=sum(a for a,b in sc); vis=sum(b for a,b in sc)
                res.append((tot/max(vis,1),vis,k,round(ox,2),round(oz,2),flip))
    res.sort(reverse=True); best[name]=res[0]
    print(name,len(inst),[(round(a,3),int(b),k,ox,oz,f) for a,b,k,ox,oz,f in res[:5]])
json.dump(best,open(ROOT+'work/claude_map2/best.json','w'))
