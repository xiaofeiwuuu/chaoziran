import sys; sys.path.insert(0,'/Users/xiaofeiwu/Documents/my-test/game/work/claude_map')
from common import *
R=rooms(); img=shot(); M=shot_mask(img)
s,ox,oy=15.25,1580,1268
o=img.copy()
for r in R:
    x0,x1,z0,z1=r['rect']
    cv2.rectangle(o,(int(ox+x0*s),int(oy-z1*s)),(int(ox+x1*s),int(oy-z0*s)),(0,255,255),2)
    cv2.putText(o,f"{r['id']%1000} {r['name'][:5]}{r['name'][-1]} {int(r['yaw'])}",(int(ox+x0*s)+6,int(oy-z1*s)+22),cv2.FONT_HERSHEY_SIMPLEX,0.55,(0,255,0),2)
    cv2.circle(o,(int(ox+r['x']*s),int(oy-r['z']*s)),7,(255,0,255),-1)
for a,b,x,z in doors(): cv2.circle(o,(int(ox+x*s),int(oy-z*s)),8,(0,0,255),2)
cv2.imwrite('/tmp/overlay.png',o[:, 500:2400]); cv2.imwrite('/tmp/mask.png',M[:, 500:2400]*255)
