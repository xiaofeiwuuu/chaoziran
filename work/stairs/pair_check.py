"""楼梯配对互验：每局列出楼梯对；坐标独立配对(A→B / B→A)；与玩家真实换层位置比；连通分区用轨迹检验。
用法: pair_check.py [spaceId ...]   （先跑 dump_layouts.py 和 trans.py）"""
import sys, os, glob, json, collections
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'live'))
import live_map_v2 as M
import stairs as ST
FG, BM, FL = M.FG, M.BM, M.FL
TR = json.load(open('/tmp/trans.json')) if os.path.exists('/tmp/trans.json') else {}
for p in sorted(glob.glob('/tmp/layouts/*.bin')):
    sp = os.path.basename(p).split('_')[1]
    if sys.argv[1:] and sp not in sys.argv[1:]: continue
    msg = M.LP.decode_bytes(open(p, 'rb').read())
    if msg.get('CPHMHCPHKIN'): continue
    rooms, floors, marks, ent, space, blockers, info = M.extract_layout_floors(msg)
    b = M.bounds_floors(rooms, marks); lab = lambda f: floors[f]['label']
    masks = {f['i']: FG.floor_mask(BM.compose, *M.floor_layers(rooms, blockers, f['i']), b) for f in floors if f['rooms']}
    fps = {}
    for r in rooms:
        cw, ch = M.CELLS[r['name']]; fps.setdefault(r['f'], []).append(FL.footprint(r['x'], r['z'], r['yaw'], cw * M.CELL_M, ch * M.CELL_M, BM.OFF.get(r['name'], (0.0, 0.0))))
    nav = ST.Nav(b, masks, {f: ST.door_lines([q for q in blockers if q['f'] == f], BM.HALF, BM.DOOR_W) for f in masks}, FG.CELL, fps)
    st = ST.links(rooms, floors, M.CELLS, M.CELL_M)
    pairs, probs = ST.verify(rooms, floors, M.CELLS, M.CELL_M, FL.footprint, BM.OFF)
    print('\n===== spaceId %s  楼层 %s  房间实体 %d' % (sp, [(f['label'], f['rooms']) for f in floors], len({r['id'] for r in rooms})))
    print('  楼梯 %d 对；坐标独立配对 %d 对；问题 %s' % (len(st), len(pairs), probs or '无'))
    assert {(s['ends'][0]['f'], s['id'], s['ends'][1]['f'], s['id']) for s in st} == pairs, 'id 配对与坐标配对不一致'
    print('  | # | 类型 | id | 上层口 | 下层口 | 分区(上/下) |'); print('  |---|---|---|---|---|---|')
    for k, s in enumerate(st):
        lo, hi = s['ends']; lo['c'] = nav.comp(lo['f'], lo['x'], lo['z']); hi['c'] = nav.comp(hi['f'], hi['x'], hi['z'])
        print('  | %d | %s | %s | %s (%.1f, %.1f) | %s (%.1f, %.1f) | %s / %s |' % (k + 1, s['kn'], s['id'], lab(hi['f']), hi['x'], hi['z'], lab(lo['f']), lo['x'], lo['z'], hi['c'], lo['c']))
    # 每层视角：A→B 与 B→A
    for f in floors:
        outs = [(s, e, s['ends'][1 - i]) for s in st for i, e in enumerate(s['ends']) if e['f'] == f['i']]
        print('  %s: 分区面积(m²) %s；楼梯 %d：%s' % (f['label'], nav.area.get(f['i'], {}), len(outs), '，'.join('(%.1f,%.1f)%s%s(%.1f,%.1f)' % (e['x'], e['z'], '↑' if o['f'] < f['i'] else '↓', lab(o['f']), o['x'], o['z']) for s, e, o in outs)))
    print('  并掉的房间内孤岛(m²):', nav.merged or '无')
    print('  宝箱:', [(lab(c['f']), c['x'], c['z'], '分区%s' % nav.comp(c['f'], c['x'], c['z'])) for c in marks['chest']])
    t = TR.get(sp)
    if not t: continue
    # 轨迹检验 1：真实换层位置到楼梯口的距离
    def on(y):
        for f in floors:
            if abs(y - f['y']) < 0.6: return f['i']
    last = None; errs = []; nt = 0; cchg = collections.Counter(); prevc = None; n_on = 0; n_none = 0
    for x, y, z, ts in t['pts']:
        f = on(y)
        if f is None: continue
        if floors[f]['ground']: last = None; prevc = None; continue
        c = nav.comp(f, x, z); n_on += 1
        if c is None: n_none += 1
        if last and f != last[0]:
            nt += 1; best = None
            for s in st:
                lo, hi = s['ends']
                for a, bb in ((lo, hi), (hi, lo)):
                    if a['f'] == last[0] and bb['f'] == f:
                        d = max(((a['x'] - last[1]) ** 2 + (a['z'] - last[2]) ** 2) ** .5, ((bb['x'] - x) ** 2 + (bb['z'] - z) ** 2) ** .5)
                        if best is None or d < best[0]: best = (d, s['id'])
            errs.append((lab(last[0]) + '→' + lab(f), best and round(best[0], 1), best and best[1]))
        elif last and prevc is not None and c is not None and c != prevc and ts - last[3] < 2:
            cchg[(lab(f), prevc, c)] += 1
        last = (f, x, z, ts)
        if c is not None: prevc = c
        if last and f != last[0]: prevc = c
    print('  轨迹: 换层 %d 次，离楼梯口最大偏差: %s' % (nt, errs))
    print('  轨迹: 楼面上的点 %d 个，取不到分区 %d 个；同层内分区突变（应为 0）: %s' % (n_on, n_none, dict(cchg) or 0))
