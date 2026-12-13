"""对照游戏截图验证底图。 .venv/bin/python work/basefix/compare.py [--fit]"""
import sys, json, numpy as np, cv2
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
ROOT=_ROOT
sys.path.insert(0,ROOT+'/work/live')
import live_map_v2 as V, basemap as BM, layout_parse as LP
msg=json.load(open(ROOT+'/work/basefix/layout_0.json'))
def get_rooms():
    lay=LP.extract(msg); return [r for r in lay['rooms'] if r['name'] in BM.CELLS]
kinds=BM.blocker_kinds(V.cfg_records); blk=BM.extract_blockers(msg,kinds,LP._v3)
img=cv2.imread(ROOT+'/logs/ingame_ref.jpg'); Hh,Ww=img.shape[:2]
TH=35
def shot_mask():
    g=img.max(axis=2).astype(np.float32); gb=cv2.GaussianBlur(g,(0,0),1.2)
    bg=cv2.GaussianBlur(cv2.erode(gb,np.ones((241,241),np.uint8)),(0,0),60); M=(gb>1.5*bg+10)&(gb>TH)
    M=cv2.morphologyEx(M.astype(np.uint8),cv2.MORPH_OPEN,np.ones((7,7),np.uint8))>0
    valid=np.zeros(M.shape,bool); valid[25:990,560:1610]=True
    for (x0,y0,x1,y1) in [(1385,215,1465,285),(1365,520,1445,590),(660,455,835,620)]:   # 入口图标/宝椁图标/玩家+视锥+宝椁
        valid[y0:y1,x0:x1]=False
    return M,valid
M,valid=shot_mask()
def Pm(a,bx,bz): return np.array([[a,0,bx],[0,-a,bz],[0,0,1.]])
def iou(A): return (A&M&valid).sum()/max(1,((A|M)&valid).sum())
def fit(rooms,blk,p0,rules=True):
    """先在世界画布上渲染一次 alpha，再对每组参数只做一次 warp"""
    S0=10.0; X0,Z1=-140.0,50.0; W0,H0=int(180*S0),int(165*S0)
    C=np.array([[S0,0,-X0*S0],[0,-S0,Z1*S0],[0,0,1.]]); _,al0=BM.compose(rooms,blk,C,W0,H0,rules=rules); Ci=np.linalg.inv(C)
    sl=(slice(25,990),slice(560,1610)); Ms=M[sl]; vs=valid[sl]; sh=np.array([[1,0,-560],[0,1,-25],[0,0,1.]])
    def score(p):
        A=cv2.warpAffine(al0,(sh@Pm(*p)@Ci)[:2],(1050,965),flags=cv2.INTER_AREA)>0.5
        return (A&Ms&vs).sum()/max(1,((A|Ms)&vs).sum())
    best=(score(p0),p0)
    for step in (1.0,0.3,0.1,0.03):
        a0,bx0,bz0=best[1]
        for da in np.arange(-4,4.01,1)*step*0.03:
            for dx in np.arange(-5,5.01,1)*step*2:
                for dz in np.arange(-5,5.01,1)*step*2:
                    p=(a0+da,bx0+dx,bz0+dz); s=score(p)
                    if s>best[0]: best=(s,p)
    return best
if __name__=='__main__':
    rooms=get_rooms()
    pf=ROOT+'/work/basefix/P.json'
    if '--fit' in sys.argv:
        s,p=fit(rooms,blk,(6.88,1427,294)); json.dump(p,open(pf,'w')); print('fit',s,p)
    p=json.load(open(pf)); T=Pm(*p)
    old_rooms=[r for r in rooms if r['name']!='ComputerRoom']
    res={}
    for tag,rs,rules in (('before',old_rooms,False),('after',rooms,True)):
        ren,al=BM.compose(rs,blk,T,Ww,Hh,rules=rules); A=al>0.5
        res[tag]=(ren,A)
        print('%s: IoU %.4f  多画(红) %d px  少画(蓝) %d px  截图地图 %d px'%(tag,iou(A),(A&~M&valid).sum(),(M&~A&valid).sum(),(M&valid).sum()))
    def diff(A):
        d=np.zeros_like(img); d[A&M]=(90,90,90); d[A&~M&valid]=(0,0,255); d[M&~A&valid]=(255,128,0); return d
    x0,x1=540,1640
    lab=lambda im,t: cv2.putText(im.copy(),t,(x0+10,30),cv2.FONT_HERSHEY_SIMPLEX,0.8,(255,255,255),2)
    cv2.imwrite(ROOT+'/logs/v2_vs_ingame.png',np.vstack([lab(img,'in-game')[:,x0:x1],lab(res['after'][0],'v2 fixed')[:,x0:x1]]))
    cv2.imwrite(ROOT+'/logs/v2_vs_ingame_diff.png',np.vstack([lab(diff(res['before'][1]),'diff BEFORE (red=extra, blue=missing)')[:,x0:x1],lab(diff(res['after'][1]),'diff AFTER')[:,x0:x1]]))
    cv2.imwrite('/tmp/mask.png',(M&valid).astype(np.uint8)[:,x0:x1]*255)
