#!/usr/bin/env python3
"""用真实对局核对一张新地图的贴图摆法：布局 .bin + 同一局的 pcap（里面有自己的坐标）
-> 玩家轨迹点落在“地面”（贴图不透明处）上的比例。摆法对了应该 > 90%。
  .venv/bin/python work/roomdb/calib.py <layout.bin> <pcap> [--uid N] [--png out.png] [--all]
pcap 里有多局时，只取“这份布局（按 spaceId 在 pcap 的 TCP 流里找）下发之后、下一份布局之前”的轨迹点；
--all = 不分局全算（老行为：别的局的点会被算到标高相近的楼层上，命中率没有意义）。
多层布局另外按房型分列命中率（哪些房型真的有人走过、摆得对不对）。
"""
import sys, os, time
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, ROOT + '/work/live')
args = sys.argv[1:]; sys.argv = sys.argv[:1]
import numpy as np, cv2
import live_map_v2 as V

def trail(pcap, uid, space=None):
    """-> [(x, y, z)]。space 给定时只留这一局的点"""
    V.UID = uid; pts = []; lays = []; now = [0.0]
    orig, orig_set = V._own_pos, V.set_layout
    def rec(g, x, y, z, ts, now_ms): pts.append((now[0], x, y, z)); return orig(g, x, y, z, ts, now_ms)
    V._own_pos = rec
    V.set_layout = lambda msg, *a, **k: lays.append((now[0], (msg.get('NCJFJOMJNMB') or [None])[0]))
    V.CATCHUP['on'] = False; tw = V.TcpWatch()
    stop = type('S', (), {'is_set': lambda s: False})()
    try:
        for r in V.pcap_records(pcap, False, stop):
            if r is None: continue
            now[0] = r[0]
            q = V.parse_ip(r[1], r[2])
            if not q: continue
            if q[0] == 'tcp': tw.feed(q[1], q[2], q[3]); continue
            if q[0] != 'udp': continue
            body = V.udp_payload(q[1], q[3])
            if body: V.apply_852(body, r[0], q[1])
    finally:
        V._own_pos, V.set_layout = orig, orig_set
    n = len(pts)
    if space is not None:
        t0 = [t for t, s in lays if s == space]
        if t0:
            t0 = t0[0]; t1 = min([t for t, s in lays if t > t0 and s != space] or [float('inf')])
            pts = [p for p in pts if t0 <= p[0] < t1]
            print('pcap 里共 %d 份布局、%d 个轨迹点；spaceId=%s 这一局（%s 起）%d 个' % (len(lays), n, space, time.strftime('%H:%M:%S', time.localtime(t0)), len(pts)))
        else:
            print('警告：pcap 里没找到 spaceId=%s 的布局包，无法分局 —— 用了全部 %d 个点（可能混进别的局）' % (space, n))
    return [p[1:] for p in pts]

def score(pts):
    """-> (按楼层 {label: [hit, n]}, 按房型 {名字: [hit, n]})"""
    g = V.GAME; fl = g.floors; fog = g.fog; res = {}; by = {}
    fps = {}
    for r in g.rooms:
        cw, ch = V.CELLS[r['name']]
        fps.setdefault(r['f'], []).append((V.FL.footprint(r['x'], r['z'], r['yaw'], cw * V.CELL_M, ch * V.CELL_M, V.BM.OFF.get(r['name'], (0.0, 0.0))), r.get('pf') or r['name']))
    for x, y, z in pts:
        f = V.FL.floor_at(fl, x, y, z)
        if f is None or f not in fog.floor or abs(y - fl[f]['y']) > 2.0: continue
        i, j = fog.cell(x, z); m = fog.floor[f]
        ok = 0 <= i < m.shape[1] and 0 <= j < m.shape[0] and m[max(0, j - 1):j + 2, max(0, i - 1):i + 2].any()
        a = res.setdefault(fl[f]['label'], [0, 0]); a[0] += bool(ok); a[1] += 1
        n = next((n for (x0, x1, z0, z1), n in fps.get(f, ()) if x0 <= x <= x1 and z0 <= z <= z1), '（不在任何房间占地内）')
        a = by.setdefault(n, [0, 0]); a[0] += bool(ok); a[1] += 1
    return res, by

if __name__ == '__main__':
    lay, pcap = args[0], args[1]
    uid = int(args[args.index('--uid') + 1]) if '--uid' in args else 27042035
    V.USE_CACHE = False; V.CACHE = '/tmp/calib_cache'
    V.set_layout(V.LP.decode_bytes(open(lay, 'rb').read()))
    pts = trail(pcap, uid, None if '--all' in args else V.GAME.layout.get('spaceId'))
    print('轨迹点 %d 个' % len(pts))
    if not V.GAME.floors: print('单层布局：暂不支持'); sys.exit()
    res, by = score(pts); tot = [sum(v[0] for v in res.values()), sum(v[1] for v in res.values())]
    fl = V.GAME.floors
    for f in fl:
        v = res.get(f['label'])
        if v: print('  %s (y=%.0f): %d / %d = %.1f%%' % (f['label'], f['y'], v[0], v[1], 100.0 * v[0] / max(1, v[1])))
        elif f['rooms']: print('  %s (y=%.0f): 这一局没到过，无法核对' % (f['label'], f['y']))
    print('合计: %.1f%%（贴近楼面 ±2m 的点 %d 个；其余 %d 个在地面 / 楼梯 / 坡道上）' % (100.0 * tot[0] / max(1, tot[1]), tot[1], len(pts) - tot[1]))
    print('按房型:')
    for n, v in sorted(by.items(), key=lambda kv: -kv[1][1]): print('  %-36s %4d / %4d = %5.1f%%' % (n, v[0], v[1], 100.0 * v[0] / max(1, v[1])))
    if '--png' in args:
        out = args[args.index('--png') + 1]; g = V.GAME; L = g.layout; time.sleep(0.2)
        for f in g.floors:
            if not f['rooms']: continue
            for _ in range(600):
                if g.bases.get(f['i']): break
                time.sleep(0.05)
            im = cv2.imdecode(np.frombuffer(g.bases[f['i']], np.uint8), cv2.IMREAD_COLOR)
            ib = L['floors'][f['i']].get('ib') or (L['X0'], L['X1'], L['Z0'], L['Z1']); k = im.shape[1] / (ib[1] - ib[0])   # 有 ib 的层：底图只覆盖自己的包围盒
            for x, y, z in pts:
                if V.FL.floor_at(g.floors, x, y, z) == f['i'] and abs(y - f['y']) <= 2.0:
                    cv2.circle(im, (int((x - ib[0]) * k), int((ib[3] - z) * k)), 4, (0, 255, 255), -1)
            p = out.replace('.png', '_%s.png' % f['label']); cv2.imwrite(p, cv2.resize(im, None, fx=0.4, fy=0.4, interpolation=cv2.INTER_AREA)); print('写', p)
