import sys; sys.path.insert(0,'/Users/xiaofeiwu/Documents/my-test/game/work/claude_map')
from common import *
R=rooms(); img=shot(); M=shot_mask(img); H,W=M.shape
cv2.imwrite('/tmp/mask.png',M*255)
# door-consistency check: every door must lie on the boundary of both rooms' rects
byid={r['id']:r for r in R}; bad=0
for a,b,x,z in doors():
    for i in (a,b):
        x0,x1,z0,z1=byid[i]['rect']; e=1e-1+0.05
        on=(x0-e<=x<=x1+e and z0-e<=z<=z1+e) and (min(abs(x-x0),abs(x-x1),abs(z-z0),abs(z-z1))<0.2)
        if not on: bad+=1; print('door off',a,b,x,z,i,byid[i]['name'],byid[i]['rect'])
print('door endpoint checks failed:',bad,'of',2*len(doors()))
# overlaps between rects
for i,r in enumerate(R):
    for q in R[i+1:]:
        ox=min(r['rect'][1],q['rect'][1])-max(r['rect'][0],q['rect'][0]); oz=min(r['rect'][3],q['rect'][3])-max(r['rect'][2],q['rect'][2])
        if ox>0.5 and oz>0.5: print('OVERLAP',r['id'],r['name'],q['id'],q['name'],round(ox,2),round(oz,2))
def render(s,ox,oy):
    m=np.zeros((H,W),np.uint8)
    for r in R:
        x0,x1,z0,z1=r['rect']
        cv2.rectangle(m,(int(round(ox+x0*s)),int(round(oy-z1*s))),(int(round(ox+x1*s)),int(round(oy-z0*s))),1,-1)
    return m
def score(p):
    m=render(*p); m[:, :600]=0; m[:, 2380:]=0
    # screenshot mask must be inside rendered rects; rects' interiors partially empty (cross shapes), so use precision of screenshot mask
    inter=(m&M).sum(); return inter/ M.sum() - 0.3*(m.sum()-inter)/m.sum()
best=None
for s in np.arange(14.6,15.8,0.05):
    for ox in np.arange(1560,1600,2):
        for oy in np.arange(1250,1300,2):
            sc=score((s,ox,oy))
            if best is None or sc>best[0]: best=(sc,s,ox,oy)
print(best)
