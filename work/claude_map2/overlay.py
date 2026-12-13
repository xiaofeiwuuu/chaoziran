import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
import sys; sys.path.insert(0,_ROOT + '/work/claude_map2')
from fit import *
out=img.copy()
for r in R:
    _,_,k,ox,oz,f=best[r['name']]
    A=warp(r,k,ox,oz,f,P)
    edge=cv2.morphologyEx((A>0.5).astype(np.uint8),cv2.MORPH_GRADIENT,np.ones((5,5),np.uint8))
    out[edge>0]=(0,255,255)
    q=P@np.array([r['x'],r['z'],1]); cv2.circle(out,(int(q[0]),int(q[1])),8,(0,0,255),-1)
    c=P@tile_to_world(r,k,ox,oz,f)@np.array([tile(r['name'])[0].shape[1]/2,tile(r['name'])[0].shape[0]/2,1])
    cv2.putText(out,f"{r['id']%1000}{r['name'][:2]+r['name'][-1]}{int(r['yaw'])}",(int(c[0])-60,int(c[1])),0,0.7,(255,255,255),2)
for a,b,x,z in doors():
    q=P@np.array([x,z,1]); cv2.circle(out,(int(q[0]),int(q[1])),7,(0,255,0),2)
cv2.imwrite('/tmp/ov.png',out[:, 560:2400])
