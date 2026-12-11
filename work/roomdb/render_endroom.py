import sys, os, json, glob, time, pickle
import numpy as np
sys.path.insert(0, 'work/claude_props')
import render_prop as rp
from PIL import Image
S = '/private/tmp/claude-501/s/129855843032/scratchpad/'
b = glob.glob('game-data/files/bundles/data/scene/inside/qingshihuang/qs_endroom_map.ab_u_*')[0]
pk = S + 'endparts.pkl'
if os.path.exists(pk): parts = pickle.load(open(pk, 'rb'))
else:
    parts = rp.collect(b, []); pickle.dump(parts, open(pk, 'wb'))
X0, X1, Z0, Z1 = -6, 100, -52, 52
def crop(ylo, yhi, skip=()):
    out = []; nt = 0
    for p in parts:
        if any(s in p['name'] for s in skip): continue
        v = p['v']; tri = p['tri']; c = v[tri].mean(1)
        ok = (c[:, 0] > X0) & (c[:, 0] < X1) & (c[:, 2] > Z0) & (c[:, 2] < Z1) & (c[:, 1] > ylo) & (c[:, 1] < yhi)
        ext = v[tri].max(1) - v[tri].min(1); ok &= (ext[:, [0, 2]].max(1) < 70)          # 巨大的远景面片不要
        if ok.any(): q = dict(p); q['tri'] = tri[ok]; out.append(q); nt += int(ok.sum())
    return out, nt
for tag, ylo, yhi in ((sys.argv[1], float(sys.argv[2]), float(sys.argv[3])),):
    ps, nt = crop(ylo, yhi); t = time.time()
    # 加四个角的定位三角形（透明）不方便，直接记录 raster 的 lo/hi：用返回的 pivot + ppm 反算
    img, mm = rp.raster(ps, 'top', ppm=8, ss=2, pad=0)
    Image.fromarray(img).save(S + 'end_%s.png' % tag)
    json.dump({'ppm': mm['ppm'], 'pivot': mm['pivot'], 'size': img.shape[:2], 'parts': len(ps), 'tris': nt, 'names': sorted({p['name'] for p in ps})[:400]}, open(S + 'end_%s.json' % tag, 'w'), ensure_ascii=False)
    print(tag, len(ps), 'parts', nt, 'tris', img.shape, '%.0fs' % (time.time() - t), mm['pivot'])
