"""Render Shudao map with in-game item icons as markers."""
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
import sys; sys.path.insert(0,_ROOT + '/work/claude_map2')
from core import *
from PIL import Image, ImageDraw, ImageFont
import numpy as np, cv2, os

E=D['KMMNMELFDOI']; R=rooms()
OFF={n:(0.0,0.0) for n in CELLS}; OFF['StoreroomB']=(5.97,3.12)
HIDE={810028,810029,810030,810031,810037,810038,810039}
S=248/G; X0,X1,Z0,Z1=-66.0,60.0,-42.0,90.0
W,H=int((X1-X0)*S),int((Z1-Z0)*S)
C=np.array([[S,0,-X0*S],[0,-S,Z1*S],[0,0,1.]])
def ent(e):
    p=v3(e['HOCJJPLIFDP']); return p[0],p[2],v3(e.get('IKDJIBBHJEA'))[1]
ARM=2.95; HALF=3.35
def layer(r,T):
    im=tile(r['name'])[0]
    Mx=T@tile_to_world(r,0,*OFF[r['name']])
    L=cv2.warpAffine(im,Mx[:2],(WW,HH),flags=cv2.INTER_LINEAR,borderValue=(0,0,0,0))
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

full,_=compose(C,W,H)
for e in E:
    if e['PBNJGHJGPLN'][0]==10090:
        x,z,yaw=ent(e); t=np.deg2rad(yaw); d=np.array([np.cos(t),-np.sin(t)])*2.6
        a,b=[(C@np.array([x+s*d[0],z+s*d[1],1]))[:2] for s in(-1,1)]
        cv2.line(full,tuple(int(v) for v in a),tuple(int(v) for v in b),(125,150,40),9)
pil=Image.fromarray(cv2.cvtColor(full,cv2.COLOR_BGR2RGB)).convert("RGBA")
def font(n): return ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',n)
def cv(x,z): q=C@np.array([x,z,1]); return float(q[0]),float(q[1])

ICON={10145:"ui_icon_minimap2_baoxiang.png",10170:"icon_dicihui.png",10171:"icon_dicihui.png",
      10018:"ui_icon_minimap2_rukou.png",10100:"ui_icon_minimap2_rukou.png",
      10017:"icon_guaiwuchushengdian.png",100025:"icon_longzhu_store.png",
      10001:"u_icon_shoudian.png",10092:"u_icon_kele.png",10086:"u_icon_kele.png",
      10166:"u_icon_kele.png"}
SIZE={10145:84,10170:68,10171:60,10018:84,10100:84,10017:64,100025:88,10001:68,10092:56,10086:56,10166:46}
COUNT={}
def paste_icon(path,px,py,size,alpha=255):
    im=Image.open(path).convert("RGBA"); im.thumbnail((size,size))
    if alpha<255:
        a=im.split()[3].point(lambda v:int(v*alpha/255)); im.putalpha(a)
    pil.alpha_composite(im,(int(px-im.width/2),int(py-im.height/2)))
for t,fn in ICON.items():
    path="maps/prop_icons/"+fn
    if not os.path.exists(path): print("missing",path); continue
    n=0
    for e in E:
        if e['PBNJGHJGPLN'][0]!=t: continue
        x,z,yaw=ent(e); u,v=cv(x,z)
        if not(0<=u<W and 0<=v<H): continue
        paste_icon(path,u,v,SIZE.get(t,44)); n+=1
    COUNT[t]=n
dr=ImageDraw.Draw(pil,'RGBA')
NAMES={10145:"古蜀宝椁（宝箱）",10170:"陷阱地刺",10171:"平面地刺",10018:"遗迹入口",10100:"遗迹入口",
       10017:"出生点",100025:"龙珠",10001:"手电",10092:"通风口",10086:"废品随机器",10166:"杂物罐"}
legend=[(10145,"ui_icon_minimap2_baoxiang.png"),(10170,"icon_dicihui.png"),(10171,"icon_dicihui.png"),
        (10018,"ui_icon_minimap2_rukou.png"),(10017,"icon_guaiwuchushengdian.png"),(100025,"icon_longzhu_store.png"),
        (10001,"u_icon_shoudian.png"),(10092,"u_icon_kele.png"),(10166,"u_icon_kele.png")]
dr.text((30,H-470),'蜀道入口 · 服务端布局 + 游戏内道具图标（x→右, z→上, 1格=12.35m）',font=font(28),fill=(255,255,255,255))
x0=30
seen=set()
row=0
for t,fn in legend:
    if fn in seen and t not in (10171,): continue
    seen.add(fn)
    path="maps/prop_icons/"+fn
    if os.path.exists(path):
        im=Image.open(path).convert("RGBA"); im.thumbnail((34,34))
        pil.alpha_composite(im,(x0,H-408+row*44))
    dr.text((x0+44,H-410+row*44),'%s ×%d%s'%(NAMES[t],COUNT.get(t,0),'（占位/未放置）' if COUNT.get(t,0)==0 else ''),font=font(22),fill=(230,230,230,255))
    row+=1
    if row>=6: row=0; x0+=400
dr.text((x0,H-410+row*44),'（灰色小点=杂物罐/通风口 用可乐图标占位）',font=font(16),fill=(160,160,160,255))
dr.line([W-30-G*S,H-40,W-30,H-40],fill=(255,255,255,255),width=4)
dr.text((W-30-G*S/2,H-74),'12.35 m',font=font(22),fill=(255,255,255,255),anchor='ma')
out='maps/shudao_map_icons.png'
pil.convert("RGB").save(out); print("saved",out,pil.size,COUNT)
