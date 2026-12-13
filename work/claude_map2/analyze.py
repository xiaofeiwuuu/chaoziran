import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
import sys; sys.path.insert(0,_ROOT + '/work/claude_map2')
from fit import *
E=D['KMMNMELFDOI']
K={n:(0,0.0,0.0,0) for n in CELLS}; K['Stash']=(0,0,0,0); K['StoreroomB']=(0,5.97,3.12,0)
# ---- 1. refine screen transform with red icons (independent control points)
b,g_,r_=[img[:,:,i].astype(int) for i in range(3)]
mx=np.maximum(g_,b)
red=((r_-mx>0.5*r_)&(r_>18)&(valid>0)).astype(np.uint8)
red=cv2.morphologyEx(red,cv2.MORPH_CLOSE,np.ones((7,7),np.uint8))
n,lab,st,cen=cv2.connectedComponentsWithStats(red)
blobs=[(cen[i],st[i,4],st[i,2],st[i,3]) for i in range(1,n) if st[i,4]>250]
ents={t:[(v3(e['HOCJJPLIFDP'])[0],v3(e['HOCJJPLIFDP'])[2]) for e in E if e['PBNJGHJGPLN'][0]==t] for t in (10170,10063,10145,10100)}
pairs=[]
for c,a,w,h in blobs:
    best_=None
    for t in (10170,10063):
        for (x,z) in ents[t]:
            q=P@np.array([x,z,1]); d=np.hypot(q[0]-c[0],q[1]-c[1])
            if d<40 and (best_ is None or d<best_[0]): best_=(d,t,x,z)
    if best_: pairs.append((c[0],c[1],best_[2],best_[3],best_[1]))
print('diamond pairs',len(pairs))
src=np.array([[p[2],p[3]] for p in pairs]); dst=np.array([[p[0],p[1]] for p in pairs])
if __name__=='__main__':
    # mask-based refinement of (a,bx,bz)
    Rv=rooms()
    def tot(p):
        Pp=w2s(*p); s=0
        for r in Rv:
            k,ox,oz,f=K[r['name']]; A=warp(r,k,ox,oz,f,Pp); s+=(A*(2*M-1)*valid).sum()
        return s
    p0=np.array([P[0,0],P[0,2],P[1,2]]); bestp=p0; bs=tot(p0)
    for it in range(4):
        for i,steps in enumerate([np.linspace(-0.2,0.2,21)/(2**it),np.linspace(-12,12,25)/(2**it),np.linspace(-12,12,25)/(2**it)]):
            cur=bestp.copy()
            for d in steps:
                p=cur.copy(); p[i]+=d
                if i==0: # keep map centre fixed when changing scale
                    p[1]=cur[1]+(cur[0]-p[0])*(-15); p[2]=cur[2]-(cur[0]-p[0])*45
                s=tot(p)
                if s>bs: bs,bestp=s,p
    print('refined P (a,bx,bz)',bestp,'from',p0,'score',bs)
    Pr=w2s(*bestp)
    for u,v,x,z,t in pairs:
        q=(Pr@np.array([x,z,1]))[:2]; print('icon',t,(x,z),'shot',(round(u,1),round(v,1)),'pred',np.round(q,1),'d=',np.round(q-np.array([u,v]),1),'px')
    dm=[p for p in pairs if p[4]==10170]
    A_=[];b_=[]
    for u,v,x,z,t in dm: A_+= [[x,1,0],[-z,0,1]]; b_+=[u,v]
    sol=np.linalg.lstsq(np.array(A_),np.array(b_),rcond=None)[0]; print('icon-only LSQ P',sol, 'rms px',np.sqrt(np.mean((np.array(A_)@sol-np.array(b_))**2)))
    json.dump(dict(a=bestp[0],bx=bestp[1],bz=bestp[2]),open(ROOT+'work/claude_map2/P.json','w'))
    # ---- 2. blocker stub visibility
    for e in E:
        if e.get('EHDOEHGAENH',[0])[0]!=100: continue
        p=v3(e['HOCJJPLIFDP']); yaw=v3(e.get('IKDJIBBHJEA'))[1]; t=np.deg2rad(yaw); f=(np.sin(t),np.cos(t))
        bx_,bz_=p[0]-f[0]*1.5,p[2]-f[1]*1.5
        own=None
        for r in Rv:
            k,ox,oz,fl=K[r['name']]; Tinv=np.linalg.inv(tile_to_world(r,k,ox,oz,fl)); uv=Tinv@np.array([bx_,bz_,1]); im=tile(r['name'])[0]
            if 0<=uv[0]<im.shape[1] and 0<=uv[1]<im.shape[0]: own=(r,im[int(uv[1]),int(uv[0]),3]>128)
        if not own: continue
        q=Pr@np.array([bx_,bz_,1]); x,y=int(q[0]),int(q[1])
        vis='?' if not(8<=x<img.shape[1]-8 and 8<=y<img.shape[0]-8) or valid[y,x]==0 else int(M[y-6:y+7,x-6:x+7].mean()>0.5)
        print(e['PBNJGHJGPLN'][0],own[0]['name'],own[0]['id'],int(own[0]['yaw']),(p[0],p[2]),'tileHasArm',own[1],'shotShows',vis)
