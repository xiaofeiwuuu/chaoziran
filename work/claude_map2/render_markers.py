"""Render the Shudao layout with labelled loot / trap / prop markers.
Run: .venv/bin/python work/claude_map2/render_markers.py
"""
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
import sys; sys.path.insert(0,_ROOT + '/work/claude_map2')
from core import *
from PIL import Image, ImageDraw, ImageFont
import json, numpy as np, cv2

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

pil=Image.fromarray(cv2.cvtColor(full,cv2.COLOR_BGR2RGB)); dr=ImageDraw.Draw(pil,'RGBA')
def font(n): return ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',n)
def cv(x,z): q=C@np.array([x,z,1]); return q[0],q[1]
for r in R:
    im=tile(r['name'])[0]; q=C@tile_to_world(r,0,*OFF[r['name']])@np.array([im.shape[1]/2,im.shape[0]/2,1])
    dr.text((q[0],q[1]-30),r['name'],font=font(17),fill=(235,235,235,160),anchor='ma')

COUNT={}
def mark(t,draw_fn,label):
    n=0
    for e in E:
        if e['PBNJGHJGPLN'][0]!=t: continue
        x,z,yaw=ent(e); draw_fn(*cv(x,z),e); n+=1
    COUNT[label]=COUNT.get(label,0)+n

def chest(u,v,e):
    dr.rectangle([u-20,v-14,u+20,v+14],fill=(225,180,60,255),outline=(40,30,0,255),width=2)
    dr.text((u,v+1),'椁',font=font(20),fill=(40,30,0,255),anchor='mm')
def spike(u,v,e):
    dr.polygon([(u,v-16),(u+14,v),(u,v+16),(u-14,v)],fill=(210,45,45,255),outline=(70,0,0,255))
def flatspike(u,v,e):
    dr.polygon([(u,v-13),(u+12,v+8),(u-12,v+8)],fill=(150,30,30,255),outline=(60,0,0,255))
def entr(u,v,e):
    dr.rectangle([u-18,v-18,u+18,v+18],fill=(80,190,225,255),outline=(0,40,60,255),width=2)
    dr.text((u,v+1),'入',font=font(20),fill=(0,40,60,255),anchor='mm')
def spawn(u,v,e):
    dr.ellipse([u-8,v-8,u+8,v+8],outline=(120,230,120,255),width=3)
def mound(u,v,e):
    dr.ellipse([u-11,v-11,u+11,v+11],fill=(150,110,60,255),outline=(60,40,20,255),width=2)
def jar(u,v,e):
    dr.ellipse([u-6,v-6,u+6,v+6],fill=(170,170,170,200),outline=(80,80,80,255))
def vent(u,v,e):
    dr.rectangle([u-7,v-7,u+7,v+7],outline=(120,200,210,220),width=2)
def shop(u,v,e):
    dr.rectangle([u-18,v-18,u+18,v+18],fill=(235,140,60,255),outline=(60,30,0,255),width=2)
    dr.text((u,v+1),'店',font=font(20),fill=(40,20,0,255),anchor='mm')
def dragon(u,v,e):
    dr.ellipse([u-9,v-9,u+9,v+9],fill=(220,80,220,255),outline=(60,0,60,255))
def torch(u,v,e):
    dr.ellipse([u-6,v-6,u+6,v+6],fill=(250,230,120,255),outline=(90,80,0,255))
def recycler(u,v,e):
    dr.rectangle([u-8,v-8,u+8,v+8],fill=(120,120,160,200),outline=(50,50,70,255))

mark(10145,chest,'古蜀宝椁')
mark(10170,spike,'陷阱地刺')
mark(10171,flatspike,'平面地刺')
mark(10018,entr,'遗迹入口')
mark(10100,entr,'遗迹入口')
mark(10017,spawn,'出生点')
mark(800141,mound,'可疑土堆')
mark(10166,jar,'杂物罐')
mark(10092,vent,'通风口')
mark(10175,shop,'商店')
mark(100025,dragon,'龙珠')
mark(10001,torch,'手电')
mark(10086,recycler,'废品随机器')

EXPL=[(10145,'古蜀宝椁（宝箱）'),(10170,'陷阱地刺'),(10171,'平面地刺'),(10018,'遗迹入口'),(10100,'遗迹入口'),(10017,'出生点'),(800141,'可疑土堆（可挖）'),(10166,'杂物罐'),(10092,'通风口'),(10175,'商店'),(100025,'龙珠'),(10001,'手电'),(10086,'废品随机器')]
lines=[('古蜀宝椁（宝箱）','古蜀宝椁',(225,180,60)),('陷阱地刺','陷阱地刺',(210,45,45)),('平面地刺','平面地刺',(150,30,30)),('遗迹入口','遗迹入口',(80,190,225)),('出生点','出生点',(120,230,120)),('可疑土堆（可挖）','可疑土堆',(150,110,60)),('杂物罐','杂物罐',(170,170,170)),('通风口','通风口',(120,200,210)),('商店','商店',(235,140,60)),('龙珠','龙珠',(220,80,220)),('手电','手电',(250,230,120)),('废品随机器','废品随机器',(120,120,160))]
dr.text((30,H-470),'蜀道入口 · 服务端布局还原（x→右, z→上, 1格=12.35m）',font=font(30),fill=(255,255,255,255))
x0=30
for i,(nm,key,col) in enumerate(lines):
    col_i=i//6; row=i%6
    x=x0+col_i*430; y=H-410+row*40
    dr.rectangle([x,y+4,x+24,y+28],fill=col+(255,))
    dr.text((x+32,y),'%s ×%d'%(nm,COUNT.get(key,0)),font=font(22),fill=(230,230,230,255))
dr.line([W-30-G*S,H-40,W-30,H-40],fill=(255,255,255,255),width=4)
dr.text((W-30-G*S/2,H-72),'12.35 m',font=font(22),fill=(255,255,255,255),anchor='ma')
out='maps/shudao_map_with_loot.png'
pil.save(out); print('saved',out,pil.size,COUNT)
