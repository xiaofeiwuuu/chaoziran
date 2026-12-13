"""古蜀遗迹（多层）底图 vs 游戏内截图 logs/ingame_gushu_1.jpg。
.venv/bin/python work/basefix/compare_gushu.py [--fit]
截图有战争迷雾（只亮走过的地方），所以给三个口径：
  全图 IoU（必然偏低：没走过的房间截图里是黑的）
  已揭示房间内 IoU（房间占地里 ≥90% 的底图地面在截图里是亮的 -> 认为整间已揭示，只在这些占地内比）
  截图亮区被底图覆盖的比例（与迷雾无关：截图里亮的地方我们都应该有地面）
"""
import sys, json, numpy as np, cv2
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
ROOT = _ROOT
sys.path.insert(0, ROOT + '/work/live')
import live_map_v2 as V, basemap as BM, layout_parse as LP, floors as FL
from core import G

msg = LP.decode_bytes(open(ROOT + '/work/capture/layout_20773.bin', 'rb').read())
rooms, floors, marks, ent, space, blockers, info = V.extract_layout_floors(msg)
img = cv2.imread(ROOT + '/logs/ingame_gushu_1.jpg'); Hh, Ww = img.shape[:2]
PF = ROOT + '/work/basefix/P_gushu.json'
ROI = (950, 150, 1900, 1120)          # 截图里地图所在的范围 x0,y0,x1,y1（原图像素）
# 不参与比较的图标：宝椁 x2、玩家 + 视锥 + 载具
ICONS = [(1265, 350, 1365, 430), (1565, 340, 1665, 425), (1700, 960, 1960, 1180)]

def shot_mask():
    g = img.max(axis=2).astype(np.float32); gb = cv2.GaussianBlur(g, (0, 0), 1.2)
    M = gb > 62                        # 亮地面 ≈ 95~125，迷雾里的地面 ≤ 50，背景 ≈ 25
    M = cv2.morphologyEx(M.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)) > 0
    valid = np.zeros(M.shape, bool); valid[ROI[1]:ROI[3], ROI[0]:ROI[2]] = True
    for x0, y0, x1, y1 in ICONS: valid[y0:y1, x0:x1] = False
    return M, valid

M, valid = shot_mask()
Pm = lambda a, bx, bz: np.array([[a, 0, bx], [0, -a, bz], [0, 0, 1.]])

def world_alpha(f, S0=10.0):
    b = V.bounds_floors(rooms, marks); X0, Z1 = b[0], b[3]
    W0, H0 = int((b[1] - b[0]) * S0), int((b[3] - b[2]) * S0)
    C = np.array([[S0, 0, -X0 * S0], [0, -S0, Z1 * S0], [0, 0, 1.]])
    rs, bl = V.floor_layers(rooms, blockers, f)
    bgr, al = BM.compose(rs, bl, C, W0, H0)
    return al, C

def coarse(al, C, S0=10.0):
    """粗配：枚举比例，模板匹配（只用截图亮区去找它在底图掩膜里的位置）"""
    best = (-1, None); sub = (M & valid)[ROI[1]:ROI[3], ROI[0]:ROI[2]].astype(np.float32)
    ys, xs = np.where(sub > 0); sub = sub[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    ox, oy = ROI[0] + xs.min(), ROI[1] + ys.min()
    for a in np.arange(5.0, 10.01, 0.05):
        A = cv2.resize(al, None, fx=a / S0, fy=a / S0, interpolation=cv2.INTER_AREA)
        A = cv2.copyMakeBorder(A, 300, 300, 300, 300, cv2.BORDER_CONSTANT, value=0)
        if A.shape[0] < sub.shape[0] or A.shape[1] < sub.shape[1]: continue
        # 亮区应全落在底图地面上：score = 亮区∩地面 − 亮区∩非地面（不惩罚迷雾里的地面）
        r = cv2.matchTemplate(A * 2 - 1, sub, cv2.TM_CCORR); _, mx, _, loc = cv2.minMaxLoc(r)
        if mx / sub.sum() > best[0]:
            # 底图画布像素 (u0,v0)*a/S0 + 300 偏移 -> 截图
            k = a / S0; bx = ox - (loc[0] - 300) + k * C[0, 2]; bz = oy - (loc[1] - 300) + k * C[1, 2]
            best = (mx / sub.sum(), (a, bx, bz))
    return best

def refine(al, C, p0):
    x0, y0, x1, y1 = ROI; Ms = M[y0:y1, x0:x1]; vs = valid[y0:y1, x0:x1]
    sh = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1.]]); Ci = np.linalg.inv(C)
    # 边缘对齐：截图亮区边界应落在底图地面边界上（迷雾边界是渐变的，被阈值切出来的假边界只占少数）
    def score(p):
        A = cv2.warpAffine(al, (sh @ Pm(*p) @ Ci)[:2], (x1 - x0, y1 - y0), flags=cv2.INTER_AREA) > 0.5
        return (A & Ms & vs).sum() - 3.0 * (Ms & ~A & vs).sum() - 0.25 * (A & ~Ms & vs).sum()
    best = (score(p0), p0)
    for step in (1.0, 0.3, 0.1, 0.03):
        a0, bx0, bz0 = best[1]
        for da in np.arange(-4, 4.01, 1) * step * 0.04:
            for dx in np.arange(-5, 5.01, 1) * step * 2:
                for dz in np.arange(-5, 5.01, 1) * step * 2:
                    p = (a0 + da, bx0 + dx, bz0 + dz); s = score(p)
                    if s > best[0]: best = (s, p)
    return best[1]

def room_polys(f, T):
    out = []
    for r in rooms:
        if r['f'] != f: continue
        im = BM.core.tile(r['name'])[0]; h, w = im.shape[:2]; TM = T @ BM.room_T(r)
        out.append((r, np.array([BM._pt(TM, q) for q in ((0, 0), (w, 0), (w, h), (0, h))]).round().astype(np.int32)))
    return out

if __name__ == '__main__':
    res = {}
    for f in floors:
        if not f['rooms']: continue
        al, C = world_alpha(f['i']); s, p = coarse(al, C); res[f['i']] = (s, p, al, C)
        print('粗配 %s: 截图亮区落在该层地面上的净得分 %.3f  a=%.2f px/m' % (f['label'], s, p[0]))
    fi = max(res, key=lambda i: res[i][0]); _, p, al, C = res[fi]
    print('=> 截图是 %s' % floors[fi]['label'])
    if '--fit' in sys.argv:
        p = refine(al, C, p); json.dump({'floor': fi, 'p': p}, open(PF, 'w'))
    else:
        try: p = json.load(open(PF))['p']
        except Exception: pass
    T = Pm(*p)
    print('截图→世界: u = %.4f·x + %.2f, v = −%.4f·z + %.2f（px/m；无旋转）  1 格 = %.1f px' % (p[0], p[1], p[0], p[2], p[0] * G))
    rs, bl = V.floor_layers(rooms, blockers, fi)
    ren, a2 = BM.compose(rs, bl, T, Ww, Hh); A = a2 > 0.5
    iou = lambda R: (A & M & R).sum() / max(1, ((A | M) & R).sum())
    print('全图 IoU（含迷雾，偏低是预期）: %.4f' % iou(valid))
    print('截图亮区被底图地面覆盖: %.4f（亮 %d px，其中底图没有地面 %d px）' % ((A & M & valid).sum() / (M & valid).sum(), (M & valid).sum(), (M & ~A & valid).sum()))
    full = np.zeros(M.shape, bool); rows = []
    for r, poly in room_polys(fi, T):
        fp = np.zeros(M.shape, np.uint8); cv2.fillPoly(fp, [poly], 1); fp = (fp > 0) & valid
        na = (A & fp).sum(); lit = (A & M & fp).sum() / max(1, na)
        rows.append((r, lit, iou(fp), (M & ~A & fp).sum(), (A & ~M & fp).sum(), na))
        if lit >= 0.90: full |= fp
    print('已揭示房间（≥90%% 亮）内 IoU: %.4f   多画 %d px / 少画 %d px' % (iou(full), (A & ~M & full).sum(), (M & ~A & full).sum()))
    print('按房间（lit = 该房间底图地面在截图里亮的比例；extra = 截图亮但底图没地面的 px）:')
    for r, lit, i, miss, extra, na in sorted(rows, key=lambda t: -t[1]):
        print('  %-12s id=%-6s (%.1f,%.1f) yaw=%-5.0f lit=%.2f IoU=%.3f 截图多出=%d' % (r['name'], r['id'], r['x'], r['z'], r['yaw'], lit, i, miss))
    d = np.zeros_like(img); d[A & M] = (90, 90, 90); d[A & ~M & valid] = (60, 40, 30); d[A & ~M & full] = (0, 0, 255); d[M & ~A & valid] = (255, 128, 0)
    x0, y0, x1, y1 = ROI[0] - 60, ROI[1] - 60, ROI[2] + 60, ROI[3] + 60
    lab = lambda im, t: cv2.putText(im.copy(), t, (x0 + 10, y0 + 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    cv2.imwrite(ROOT + '/logs/gushu_vs_ingame.png', np.vstack([lab(img, 'in-game (fog of war)')[y0:y1, x0:x1], lab(ren, 'ours ' + floors[fi]['label'] + ' (same view)')[y0:y1, x0:x1]]))
    cv2.imwrite(ROOT + '/logs/gushu_vs_ingame_diff.png', lab(d, 'grey=both  dark=ours only (fogged)  red=ours only in revealed rooms  orange=shot only')[y0:y1, x0:x1])
    cv2.imwrite('/tmp/gushu/mask.png', (M & valid).astype(np.uint8)[y0:y1, x0:x1] * 255)
