"""Render full Shudao map from server layout + verify against screenshot.  Run: .venv/bin/python work/claude_map2/render.py"""
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
import sys; sys.path.insert(0,_ROOT + '/work/claude_map2')
from core import *
from PIL import Image, ImageDraw, ImageFont
E=D['KMMNMELFDOI']; R=rooms()
OFF={n:(0.0,0.0) for n in CELLS}; OFF['StoreroomB']=(5.97,3.12)   # local offset of footprint min-corner from pivot
HIDE={810028,810029,810030,810031,810037,810038,810039}             # door-blocker prefabs whose corridor arm is not drawn on the minimap
S=248/G; X0,X1,Z0,Z1=-66.0,60.0,-42.0,90.0
W,H=int((X1-X0)*S),int((Z1-Z0)*S)
C=np.array([[S,0,-X0*S],[0,-S,Z1*S],[0,0,1.]])          # world -> canvas
def ent(e): p=v3(e['HOCJJPLIFDP']); return p[0],p[2],v3(e.get('IKDJIBBHJEA'))[1]
ARM=2.95; HALF=3.35
def layer(r,T):
    im=tile(r['name'])[0]
    Mx=T@tile_to_world(r,0,*OFF[r['name']])
    L=cv2.warpAffine(im,Mx[:2],(int(T[0,2]*0+WW),int(HH)),flags=cv2.INTER_LINEAR,borderValue=(0,0,0,0))
    Ti=np.linalg.inv(tile_to_world(r,0,*OFF[r['name']]))
    for e in E:
        if e.get('EHDOEHGAENH',[0])[0]!=100 or e['PBNJGHJGPLN'][0] not in HIDE: continue
        x,z,yaw=ent(e); t=np.deg2rad(yaw); f=np.array([np.sin(t),np.cos(t)]); tg=np.array([f[1],-f[0]]); p=np.array([x,z])
        uv=Ti@np.array([*(p-f*1.5),1])
        if not(0<=uv[0]<im.shape[1] and 0<=uv[1]<im.shape[0]): continue
        poly=[p+tg*G/2+f*0.5,p-tg*G/2+f*0.5,p-tg*G/2-f*ARM,p+tg*G/2-f*ARM]
        pts=np.array([(T@np.array([*q,1]))[:2] for q in poly]).round().astype(np.int32)
        cv2.fillPoly(L,[pts],(0,0,0,0))
        a,b=[(T@np.array([*(p-f*(ARM+0.12)+s*tg*HALF),1]))[:2] for s in(-1,1)]
        cv2.line(L,tuple(int(v) for v in a.round()),tuple(int(v) for v in b.round()),(146,134,118,255),max(2,int(round(0.3*T[0,0]))))
    return L
def compose(T,w,h,bg=(22,16,14)):
    global WW,HH; WW,HH=w,h
    out=np.zeros((h,w,3),np.float32); out[:]=bg; alpha=np.zeros((h,w),np.float32)
    for r in sorted(R,key=lambda r:-CELLS[r['name']][0]*CELLS[r['name']][1]):
        L=layer(r,T).astype(np.float32); a=L[:,:,3:]/255
        out=out*(1-a)+L[:,:,:3]*a; alpha=np.maximum(alpha,a[:,:,0])
    return out.astype(np.uint8),alpha
if __name__=='__main__':
    full,_=compose(C,W,H)
    # doors (10090) teal bars
    for e in E:
        if e['PBNJGHJGPLN'][0]==10090:
            x,z,yaw=ent(e); t=np.deg2rad(yaw); d=np.array([np.cos(t),-np.sin(t)])*2.6
            a,b=[(C@np.array([x+s*d[0],z+s*d[1],1]))[:2] for s in(-1,1)]
            cv2.line(full,tuple(int(v) for v in a),tuple(int(v) for v in b),(125,150,40),9)
    pil=Image.fromarray(cv2.cvtColor(full,cv2.COLOR_BGR2RGB)); dr=ImageDraw.Draw(pil,'RGBA')
    font=lambda n: ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',n)
    def cv(x,z): q=C@np.array([x,z,1]); return q[0],q[1]
    for r in R:
        im=tile(r['name'])[0]; q=C@tile_to_world(r,0,*OFF[r['name']])@np.array([im.shape[1]/2,im.shape[0]/2,1])
        dr.text((q[0],q[1]-34),f"{r['name']}\n#{r['id']} yaw{int(r['yaw'])}",font=font(17),fill=(235,235,235,150),anchor='ma',align='center')
    for e in E:
        t=e['PBNJGHJGPLN'][0]; x,z,yaw=ent(e); u,v=cv(x,z)
        if t==10170: dr.polygon([(u,v-20),(u+17,v),(u,v+20),(u-17,v)],fill=(200,40,40,255),outline=(60,0,0,255))
        elif t==10063: dr.pieslice([u-15,v-15,u+15,v+15],180,360,fill=(200,40,40,255),outline=(60,0,0,255))
        elif t==10145: dr.rectangle([u-22,v-16,u+22,v+16],fill=(215,175,60,255),outline=(40,30,0,255),width=3); dr.text((u,v),'椁',font=font(22),fill=(40,30,0,255),anchor='mm')
        elif t==10100: dr.rectangle([u-20,v-20,u+20,v+20],fill=(90,200,230,255),outline=(0,40,60,255),width=3); dr.text((u,v),'入',font=font(24),fill=(0,40,60,255),anchor='mm')
    Pj=json.load(open(ROOT+'work/claude_map2/P.json')); a,bx,bz=Pj['a'],Pj['bx'],Pj['bz']
    vx0,vz0=(640-bx)/a,(bz-0)/a; vx1,vz1=(2340-bx)/a,(bz-1260)/a
    dr.rectangle([*cv(vx0,vz0),*cv(vx1,vz1)],outline=(255,220,0,200),width=3)
    dr.text((cv(vx0,vz0)[0]+10,cv(vx0,vz0)[1]+8),'黄框 = 截图 shot_213232 的可见范围（框外为截图未显示、仅来自服务端数据）',font=font(24),fill=(255,220,0,230))
    y=H-250
    dr.text((30,y),'蜀道入口 · 服务端布局 GJIPJDLMBIB 还原（x→右, z→上, 1格=12.35m）',font=font(30),fill=(255,255,255,255)); y+=48
    for col,txt in [((215,175,60),'椁 古蜀宝椁 (prefab 10145)'),((90,200,230),'入 遗迹入口 (prefab 10100)'),((200,40,40),'红菱形 = prefab 10170 (×4)    红半圆 = prefab 10063 (×8)'),((40,150,125),'青色条 = 门 (prefab 10090, ×6)')]:
        dr.rectangle([30,y+4,54,y+28],fill=col+(255,)); dr.text((66,y),txt,font=font(24),fill=(230,230,230,255)); y+=38
    # scale bar
    dr.line([W-30-G*S,H-40,W-30,H-40],fill=(255,255,255,255),width=4); dr.text((W-30-G*S/2,H-75),'12.35 m',font=font(22),fill=(255,255,255,255),anchor='ma')
    pil.save(ROOT+'maps/claude_map.png'); print('saved maps/claude_map.png',pil.size)
    # ---------- verification against screenshot
    img=cv2.imread(ROOT+'logs/shots/shot_213232.png'); Pm=np.array([[a,0,bx],[0,-a,bz],[0,0,1.]])
    ren,al=compose(Pm,img.shape[1],img.shape[0])
    g=img.max(axis=2).astype(np.float32); gb=cv2.GaussianBlur(g,(0,0),1.5)
    bg=cv2.GaussianBlur(cv2.erode(gb,np.ones((241,241),np.uint8)),(0,0),60); M=(gb>1.55*bg+6)
    valid=np.zeros(M.shape,bool); valid[:,640:2340]=True
    # exclude non-map overlays: flashlight cone + its glare, grid-noise patches flagged by mask far from any geometry
    cone=np.zeros(M.shape,np.uint8); cv2.fillPoly(cone,[np.array([[1750,480],[1960,640],[1750,760]])],1); valid&=cone==0
    far=cv2.dilate((al>0.5).astype(np.uint8),np.ones((61,61),np.uint8))==0; valid&=~(far&M)   # ignore background speckle far from map
    A=al>0.5; inter=(A&M&valid).sum(); uni=((A|M)&valid).sum()
    print('IoU in view: %.4f   render-only px %d   shot-only px %d   of %d map px'%(inter/uni,(A&~M&valid).sum(),(M&~A&valid).sum(),(M&valid).sum()))
    eA=cv2.morphologyEx(A.astype(np.uint8),cv2.MORPH_GRADIENT,np.ones((3,3),np.uint8))>0
    Mc=cv2.morphologyEx(M.astype(np.uint8),cv2.MORPH_OPEN,np.ones((9,9),np.uint8)); eM=cv2.morphologyEx(Mc,cv2.MORPH_GRADIENT,np.ones((3,3),np.uint8))>0
    dt=cv2.distanceTransform((~eM).astype(np.uint8),cv2.DIST_L2,5); d=dt[eA&valid]
    print('outline distance render->shot px: median %.1f  mean %.1f  p90 %.1f  p95 %.1f   (1px=%.3fm)'%(np.median(d),d.mean(),np.percentile(d,90),np.percentile(d,95),1/a))
    ov=img.copy(); ov[eA]=(0,255,255)
    diff=np.zeros_like(img); diff[A&M]=(90,90,90); diff[A&~M&valid]=(0,0,255); diff[M&~A&valid]=(255,128,0)
    for e in E:
        t=e['PBNJGHJGPLN'][0]
        if t in (10170,10063,10145,10100):
            x,z,_=ent(e); q=Pm@np.array([x,z,1]); cv2.drawMarker(ov,(int(q[0]),int(q[1])),(0,255,0),cv2.MARKER_CROSS,26,3)
    cv2.imwrite(ROOT+'maps/claude_map_overlay.png',np.vstack([ov,ren,diff]))
    cv2.imwrite('/tmp/v1.png',ov[:,560:2400]); cv2.imwrite('/tmp/v2.png',ren[:,560:2400]); cv2.imwrite('/tmp/v3.png',diff[:,560:2400])
    cv2.imwrite('/tmp/full_small.png',cv2.resize(cv2.imread(ROOT+'maps/claude_map.png'),None,fx=0.6,fy=0.6,interpolation=cv2.INTER_AREA))
