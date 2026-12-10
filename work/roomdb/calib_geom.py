#!/usr/bin/env python3
"""从一份带门连接表(CPHMHCPHKIN)的布局里反推每种房型的几何，并和家族几何配置（work/roomdb/geom/<家族>.json）对照。
不需要轨迹：门的位置换到房间本地坐标后，直接给出占地范围、轴心偏移、跨了哪几层；
再看每张贴图的墙线在哪些门位上留了缺口，判断贴图朝向(rot)和“哪张贴图在哪一层”。
  .venv/bin/python work/roomdb/calib_geom.py work/layouts/62134.bin          # 报告 + 与配置的出入
  .venv/bin/python work/roomdb/calib_geom.py <layout.bin> --json out.json    # 另存推导结果（新房型抄进 geom/*.json 用）
轨迹命中率（work/roomdb/calib.py）是第二道检查：昆仑的贴图大多是实心方块，命中率只能查出“占地 / 楼层错了”，查不出朝向错。
"""
import sys, os, json, math, collections
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, ROOT + '/work/live')
args = sys.argv[1:]; sys.argv = sys.argv[:1]
import numpy as np, cv2
import roomdb as RD, layout_parse as LP

def f1(e, k, d=None):
    v = e.get(k); return v[0] if v else d

def to_local(r, x, z):
    t = math.radians(r['yaw']); c, s = math.cos(t), math.sin(t); dx, dz = x - r['x'], z - r['z']
    return round(dx * c - dz * s, 1) + 0.0, round(dx * s + dz * c, 1) + 0.0

def tile_px(t):
    """贴图 -> (BGRA, 还原后的 (宽, 深) 米)：家族单位像素 = pitch 米"""
    im = cv2.imread(RD.path(t), cv2.IMREAD_UNCHANGED) if RD.has(t) else None
    g = (RD.INFO.get(t) or {}).get('grid'); fam = (RD.INFO.get(t) or {}).get('family')
    return im, (g[0] * RD.pitch(fam), g[1] * RD.pitch(fam)) if g else None

def gap(im, W, D, k, x, z):
    """本地点 (x,z)（相对占地最小角）在贴图边上是不是墙线缺口。rot=k。不在边上返回 None"""
    h, w = im.shape[:2]; W0, D0 = (W, D) if k % 2 == 0 else (D, W)
    a, b = [(x, z), (z, D0 - x), (W0 - x, D0 - z), (W0 - z, x)][k]
    onx = abs(a) < .2 or abs(a - W0) < .2; onz = abs(b) < .2 or abs(b - D0) < .2
    if not (onx or onz): return None
    pu, pv = w / W0, h / D0; u, v = a * pu, (D0 - b) * pv; n = wall = 0
    for t in np.linspace(-1.2, 1.2, 13):
        for ins in (.15, .35):
            uu, vv = (min(max(u, ins * pu), w - 1 - ins * pu), v + t * pv) if onx else (u + t * pu, min(max(v, ins * pv), h - 1 - ins * pv))
            ui, vi = int(round(uu)), int(round(vv))
            if 0 <= ui < w and 0 <= vi < h:
                px = im[vi, ui]; n += 1; wall += bool(px[3] < 128 or px[1] > 108)      # 墙线 = 透明 / 亮色（地面是暗色）
    return n and wall / n < .35

def main():
    RD.load(); msg = LP.decode_bytes(open(args[0], 'rb').read())
    ents = {}
    for e in msg.get('KMMNMELFDOI', []):
        x, y, z = LP._v3(e.get('HOCJJPLIFDP'))
        if LP.is_placeholder(x, z): continue
        ents[f1(e, 'GBKPIAPPCME')] = dict(pid=f1(e, 'PBNJGHJGPLN', 0), kind=f1(e, 'EHDOEHGAENH', 0), x=x, y=y, z=z, yaw=LP._v3(e.get('IKDJIBBHJEA'))[1])
    doors = collections.defaultdict(collections.Counter); count = collections.Counter()
    for r in ents.values():
        if r['kind'] == 40 and r['pid'] in RD.ROOMS: count[r['pid']] += 1
    if not msg.get('CPHMHCPHKIN'): print('这份布局没有门连接表，推不了'); return
    for c in msg['CPHMHCPHKIN']:
        p = LP._v3(c.get('ALBFACMBDEC'))
        for i in (f1(c, 'HBLKOBICMOH'), f1(c, 'OFBKGIJMCJI')):
            r = ents.get(i)
            if r and r['pid'] in RD.ROOMS: doors[r['pid']][to_local(r, p[0], p[2]) + (round(p[1] - r['y'], 1),)] += 1
    out = {}; diffs = []
    for pid in sorted(count):
        pf = RD.ROOMS[pid]; ds = doors.get(pid, {}); g = RD.geom(pf['name'], pf['family'])
        if not pf['tiles']:                     # 配置表没填小地图贴图的房间 prefab（以前这里直接 IndexError）
            print('%-34s ×%-2d 配置表没填贴图（f27 为空），跳过；门位(本地): %s' % (pf['name'], count[pid], sorted(ds))); continue
        im0, auto = tile_px(pf['tiles'][0])
        size = tuple(g['size']) if g and g.get('size') else auto; off = tuple(g.get('off', (0, 0))) if g else (0, 0)
        xs = [d[0] for d in ds]; zs = [d[1] for d in ds]; dys = sorted({d[2] for d in ds})
        res = {'n': count[pid], 'tiles': pf['tiles'], 'door_bbox': [min(xs), max(xs), min(zs), max(zs)] if ds else None, 'door_dy': dys, 'auto_size': auto}
        note = []
        if ds and size:                         # 门都应该落在占地的边上
            bad = [d for d in ds if not (abs(d[0] - off[0]) < .2 or abs(d[0] - off[0] - size[0]) < .2 or abs(d[1] - off[1]) < .2 or abs(d[1] - off[1] - size[1]) < .2)]
            if bad: note.append('有 %d 个门位不在占地 %sx%s@%s 的边上: %s' % (len(bad), size[0], size[1], off, sorted(bad)[:4]))
            if min(xs) < off[0] - .2 or max(xs) > off[0] + size[0] + .2 or min(zs) < off[1] - .2 or max(zs) > off[1] + size[1] + .2:
                note.append('门位超出占地')
        lv = RD.geom_levels(pf['name'], pf['family'], pf['tiles']) or [(0.0, pf['tiles'][0])]
        miss = [dy for dy in dys if not any(abs(dy - l) < 1 for l, _ in lv)]
        if miss and not (g and g.get('levels')): note.append('门在 dy=%s，但按默认摆法没有这一层' % miss)
        best = {}
        if size:
            for t in pf['tiles']:               # 每张贴图：在哪个 (dy, rot) 上门位全是缺口
                im, _ = tile_px(t)
                if im is None: continue
                sc = {}
                for dy in dys:
                    for k in range(4):
                        if size[0] != size[1] and k % 2: continue
                        q = [gap(im, size[0], size[1], k, d[0] - off[0], d[1] - off[1]) for d in ds if d[2] == dy]; q = [v for v in q if v is not None]
                        if q: sc[(dy, k)] = (sum(q), len(q))
                best[t] = sc
            for dy, t in lv:
                sc = best.get(t, {}); k0 = int(g.get('rot', 0)) if g else 0; me = sc.get((dy, k0))
                if me and me[0] < me[1]:
                    alt = [(k, v) for (d, k), v in sc.items() if d == dy and v[0] == v[1]]
                    note.append('%s@dy%+g rot=%d 只有 %d/%d 个门位是缺口%s' % (t, dy, k0, me[0], me[1], '；rot=%s 全对' % [k for k, _ in alt] if alt else ''))
        res['gap'] = {t: {'dy%+g,rot%d' % k: '%d/%d' % v for k, v in sc.items()} for t, sc in best.items()}
        res['config'] = g; res['note'] = note; out[pf['name']] = res
        tag = (g or {}).get('ok', '—（配置里没有）')
        print('%-34s ×%-2d 占地 %-9s 轴心偏移 %-10s 门 dy=%s 层=%s  [%s]' % (pf['name'], count[pid], '%gx%g' % size if size else '?', off, dys, [(d, t.split('_')[-1]) for d, t in lv], tag))
        if ds: print('      门位(本地): %s' % sorted(ds))
        for n in note: print('      !! ' + n); diffs.append((pf['name'], n))
    print('\n%d 种房型，%d 处需要看' % (len(out), len(diffs)))
    if '--json' in args:
        json.dump(out, open(args[args.index('--json') + 1], 'w'), ensure_ascii=False, indent=1, default=str); print('已写', args[args.index('--json') + 1])

if __name__ == '__main__':
    main()
