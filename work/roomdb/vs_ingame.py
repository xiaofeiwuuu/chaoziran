#!/usr/bin/env python3
"""把某一层底图配准到游戏内小地图截图上，做像素对照（上 = 游戏，下 = 同视野渲染 + 差异），并报告 IoU。

  .venv/bin/python work/roomdb/vs_ingame.py work/layouts/62134.bin logs/ingame_kunlun_1.jpg --floor B2 \
        --crop 1570,190,2610,1190 --out logs/kunlun_vs_ingame.png

做法：
  1. 游戏掩膜 G：截图里比背景亮（房间灰蓝）或偏红（主题房棕色）的像素；先去掉图例 / 提示条那几块 UI。
  2. 我们的掩膜 O：该层底图（BM.compose，与网页同一套渲染）里不是背景的像素。
  3. 配准：只搜 比例 + 平移（游戏小地图正北朝上，不转）。目标 = |G∩O| - |G∖O| - 0.5·|G 外侧一圈 ∩ O|，matchTemplate 一次算完所有平移。
  4. 游戏只画探索过的房间，所以整层 IoU 没意义：
        覆盖率 = |G∩O| / |G|                        游戏画出来的地方我们有没有
        IoU    = |G∩O'| / |G∪O'|，O' = O 里“游戏已探索的房间”（该房间占地 ≥ --seen 被 G 盖住）
"""
import sys, os, json, argparse
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, ROOT + '/work/live')
ap = argparse.ArgumentParser()
ap.add_argument('layout'); ap.add_argument('shot')
ap.add_argument('--floor', default='B2'); ap.add_argument('--crop', default='1570,190,2610,1190')
ap.add_argument('--out', default=ROOT + '/logs/kunlun_vs_ingame.png')
ap.add_argument('--smin', type=float, default=2.6); ap.add_argument('--smax', type=float, default=5.4)
ap.add_argument('--seen', type=float, default=0.35)
ap.add_argument('--ui', default='0,0,1040,110;0,840,260,1000;900,140,1040,400', help='截图裁剪区里要挖掉的 UI 矩形 x0,y0,x1,y1;…')
a = ap.parse_args(); sys.argv = sys.argv[:1]
import numpy as np, cv2
from PIL import Image
import live_map_v2 as V

msg = V.LP.decode_bytes(open(a.layout, 'rb').read())
rooms, floors, marks, ent, space, blockers, info = V.extract_layout_floors(msg)
fi = next(f['i'] for f in floors if f['label'] == a.floor)
rs, bl = V.floor_layers(rooms, blockers, fi)
fps = []
for r in rooms:
    if r['f'] != fi: continue
    cw, ch = V.CELLS[r['name']]
    fps.append((r, V.FL.footprint(r['x'], r['z'], r['yaw'], cw * V.CELL_M, ch * V.CELL_M, V.BM.OFF.get(r['name'], (0.0, 0.0)))))
X0 = min(f[1][0] for f in fps) - 12; X1 = max(f[1][1] for f in fps) + 12
Z0 = min(f[1][2] for f in fps) - 12; Z1 = max(f[1][3] for f in fps) + 12

def render(s):
    W, H = int((X1 - X0) * s), int((Z1 - Z0) * s)
    T = np.array([[s, 0, -X0 * s], [0, -s, Z1 * s], [0, 0, 1.]])
    bgr, _ = V.BM.compose(rs, list(bl), T, W, H, bg=(20, 16, 14))
    return bgr

# ---- 游戏掩膜
c = [int(v) for v in a.crop.split(',')]
shot = Image.open(a.shot).convert('RGB').crop(c); g = np.asarray(shot).astype(int)
bgc = np.median(g.reshape(-1, 3), axis=0)
lum = g.sum(2) - bgc.sum()
G = (lum > 60) | ((g[..., 0] - g[..., 2] > 2) & (g[..., 0] > 55))
for box in a.ui.split(';'):
    if box:
        x0, y0, x1, y1 = [int(v) for v in box.split(',')]; G[y0:y1, x0:x1] = False
G = cv2.morphologyEx(G.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
n, lab, st, _ = cv2.connectedComponentsWithStats(G)                       # 只留大块（去掉零星噪点）
for i in range(1, n):
    if st[i, cv2.CC_STAT_AREA] < 400: G[lab == i] = 0
ring = cv2.dilate(G, np.ones((15, 15), np.uint8)) - G
K = (2.0 * G - 0.5 * ring).astype(np.float32)
gh, gw = G.shape

# ---- 配准：比例 × 平移
best = None; hi = render(8.0); Ohi = (np.abs(hi.astype(int) - np.array([20, 16, 14])).sum(2) > 24).astype(np.float32)
for s in np.arange(a.smin, a.smax + 1e-6, 0.02):
    O = cv2.resize(Ohi, None, fx=s / 8.0, fy=s / 8.0, interpolation=cv2.INTER_AREA)
    O = cv2.copyMakeBorder(O, gh, gh, gw, gw, cv2.BORDER_CONSTANT, value=0)
    res = cv2.matchTemplate(O, K, cv2.TM_CCORR)
    _, mx, _, loc = cv2.minMaxLoc(res)
    if best is None or mx > best[0]: best = (mx, s, loc[0] - gw, loc[1] - gh)
_, s, ox, oy = best                                                        # 截图裁剪区 (u,v) <-> 我们的图 (u+ox, v+oy)，比例 s 像素/米
our = render(s); oh, ow = our.shape[:2]
view = np.full((gh, gw, 3), (20, 16, 14), np.uint8)
sx0, sy0 = max(0, ox), max(0, oy); sx1, sy1 = min(ow, ox + gw), min(oh, oy + gh)
view[sy0 - oy:sy1 - oy, sx0 - ox:sx1 - ox] = our[sy0:sy1, sx0:sx1]
O = (np.abs(view.astype(int) - np.array([20, 16, 14])).sum(2) > 24)
Gb = G.astype(bool)

# ---- 已探索的房间
w2p = lambda x, z: ((x - X0) * s - ox, (Z1 - z) * s - oy)
seen = np.zeros_like(Gb); rows = []
for r, (x0, x1, z0, z1) in fps:
    u0, v0 = w2p(x0, z1); u1, v1 = w2p(x1, z0)
    u0, v0, u1, v1 = [int(round(v)) for v in (u0, v0, u1, v1)]
    box = np.zeros_like(Gb); box[max(0, v0):max(0, v1), max(0, u0):max(0, u1)] = True
    m = box & O
    cov = (m & Gb).sum() / max(1, m.sum()) if m.sum() else 0.0
    rows.append((cov, r['name'], r['id']))
    if cov >= a.seen: seen |= box
Os = O & seen
cover = (Gb & O).sum() / max(1, Gb.sum()); iou = (Gb & Os).sum() / max(1, (Gb | Os).sum())
only_g = Gb & ~O; only_o = Os & ~Gb
print('配准: 比例 %.2f 像素/米, 偏移 (%d,%d)' % (s, ox, oy))
print('覆盖率 |G∩O|/|G| = %.1f%%   已探索房间 IoU = %.1f%%   游戏有我们没有 %.1f%%   我们有游戏没有(已探索房间内) %.1f%%' % (
    cover * 100, iou * 100, only_g.sum() / max(1, Gb.sum()) * 100, only_o.sum() / max(1, Os.sum()) * 100))
# 只看“整间都探索完”的房间（占地 ≥90% 被 G 盖住）：这部分不受迷雾边缘影响，才是轮廓准不准的指标
full = np.zeros_like(Gb)
for (cov, _, _), (r, (x0, x1, z0, z1)) in zip(rows, fps):
    if cov >= 0.9:
        u0, v0 = w2p(x0, z1); u1, v1 = w2p(x1, z0)
        full[max(0, int(round(v0))):max(0, int(round(v1))), max(0, int(round(u0))):max(0, int(round(u1)))] = True
iou_full = (Gb & O & full).sum() / max(1, ((Gb | O) & full).sum())
print('整间探索完的房间 %d 间：占地内 IoU = %.1f%%' % (sum(1 for c_, _, _ in rows if c_ >= 0.9), iou_full * 100))
print('已探索房间 %d / %d' % (sum(1 for c_, _, _ in rows if c_ >= a.seen), len(rows)))
json.dump({'scale': s, 'ox': ox, 'oy': oy, 'crop': c, 'X0': X0, 'Z1': Z1, 'cover': cover, 'iou': iou, 'floor': a.floor},
          open(os.path.splitext(a.out)[0] + '.json', 'w'))

# ---- 标记也画到“同视野渲染”上（不参与 IoU）：宝箱 = 黄圈，刷怪口 = 红点，连弩 = 红三角 —— 对照游戏里的图标位置
view_m = view.copy()
for m in marks.get('chest', []):
    if m.get('f') == fi: u, v = w2p(m['x'], m['z']); cv2.circle(view_m, (int(u), int(v)), 16, (60, 210, 255), 3)
for m in marks.get('mech', []):
    if m.get('f') != fi: continue
    u, v = [int(q) for q in w2p(m['x'], m['z'])]
    if m['t'] == 'spawn': cv2.circle(view_m, (u, v), 4, (70, 70, 230), -1)
    elif m['t'] == 'xbow': cv2.drawMarker(view_m, (u, v), (70, 70, 230), cv2.MARKER_TRIANGLE_UP, 12, 2)
view = view_m
# ---- 出图：上 = 游戏；中 = 同视野渲染；下 = 差异（白 = 都有，红 = 游戏有我们没有，蓝 = 我们有游戏没有（仅已探索房间），暗灰 = 我们画了但游戏没探索）
diff = np.full((gh, gw, 3), (14, 16, 20), np.uint8)
diff[O & ~seen] = (60, 56, 52); diff[Gb & O] = (225, 225, 225); diff[only_g] = (60, 60, 235); diff[only_o] = (235, 140, 60)
top = cv2.cvtColor(np.asarray(shot), cv2.COLOR_RGB2BGR)
def cap(img, t):
    img = img.copy(); cv2.rectangle(img, (0, 0), (gw, 26), (0, 0, 0), -1)
    cv2.putText(img, t, (8, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (120, 230, 255), 1, cv2.LINE_AA); return img
sheet = np.vstack([cap(top, 'IN-GAME (%s)' % os.path.basename(a.shot)), cap(view, 'OURS %s  same view  %.2f px/m' % (a.floor, s)),
                   cap(diff, 'DIFF cover %.1f%% IoU(seen) %.1f%% IoU(fully seen) %.1f%% red=game only blue=ours only' % (cover * 100, iou * 100, iou_full * 100))])
cv2.imwrite(a.out, sheet); cv2.imwrite('/tmp/t20_G.png', G * 255)
print('->', a.out)
