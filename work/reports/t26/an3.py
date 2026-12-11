import sys, pickle, collections, datetime, math, json
sys.path.insert(0, 'work/live'); args = sys.argv[1:]; sys.argv = sys.argv[:1]
import live_map_v2 as V
RD = V.RD
def pname(pid): return (RD.PREFAB.get(pid) or {}).get('name') or V.DB.name.get(pid) or '?'
def hm(ts): return datetime.datetime.fromtimestamp(ts).strftime('%H:%M:%S')
def qyaw(q): return (2 * math.degrees(math.atan2(q[1], q[3]))) % 360
def ad(a, b): d = abs(a - b) % 360; return min(d, 360 - d)
games = pickle.load(open('/tmp/t26/live_chonggu.pkl', 'rb'))
CH = {810336, 810337, 810338, 810359, 810360, 810363, 810365, 810366, 1310013, 810310, 810154}
out = []
for g in games:
    if not any(pid == 810330 for pid, *_ in g['ents'].values()): continue
    s = max(g['sessions'].values(), key=lambda s: s['n'])
    sps = [(eid, pid, pos, yaw % 360, ex) for eid, (pid, pos, yaw, et, ex) in g['ents'].items() if '宝箱生成点' in pname(pid) and not (abs(pos[0]-100) < .01 and abs(pos[2]-100) < .01)]
    G = {'space': g['space'], 't': hm(g['ts']), 'dur': s['t1'] - s['t0'], 'sps': sps, 'ch': []}
    for rid, m in sorted(s['mv'].items()):
        if m['pid'] not in CH: continue
        c = {'rid': rid, 'pid': m['pid'], 'n': pname(m['pid']), 't0': m['t0'] - s['t0'], 'q': None, 'pos': None, 'tpos': None, 'box': [], 'open': None, 'ns': None, 'gone': (m['gone'] - s['t0']) if 'gone' in m else None, 'a1': []}
        for ts, aid, vals, sc, blob, ex in m['h']:
            if aid == 2 and c['q'] is None: c['q'] = vals; c['yaw'] = qyaw(vals)
            if aid == 2 and vals != c['q']: c['q2'] = vals
            if aid == 1 and abs(vals[0]) < 5e6: c['a1'].append((ts - s['t0'], [v / (sc or 1000) for v in vals]))
            if aid == 23 and c['pos'] is None: c['pos'] = [v / (sc or 100) for v in vals[:3]]; c['tpos'] = ts - s['t0']; c['tabs'] = ts
            if aid == 73:
                if not c['box'] or c['box'][-1][1][1] != vals[1]: c['box'].append((ts - s['t0'], vals))
                if vals[1] >= 6 and not vals[0]: c['ns'] = 1
                if vals[1] == 4 and c['open'] is None: c['open'] = ts - s['t0']
        if m['pid'] == 810310:
            e = g['ents'][m['lid']]; c['lay'] = e[1]
        if c['pos']:
            best = min(sps, key=lambda sp: math.dist(sp[2], c['pos']))
            c['sp'] = (best[0], best[1], math.dist(best[2], c['pos']), best[3])
            me = min(s['me'], key=lambda p: abs(p[0] - c['tabs'])) if s['me'] else None
            c['med'] = math.dist(me[1], c['pos']) if me else None
        G['ch'].append(c)
    out.append(G)
pickle.dump(out, open('/tmp/t26/chests.pkl', 'wb'))
for G in out:
    if args and str(G['space']) not in args: continue
    print('\n=== %s %s 时长 %.0fs 生成点 %d' % (G['space'], G['t'], G['dur'], len(G['sps'])))
    for eid, pid, pos, yaw, ex in sorted(G['sps'], key=lambda x: (x[1], x[0])):
        exs = {k: v for k, v in ex.items() if k not in ('PDOHCABMOBA', 'IJKPAONMKCK', 'CPKIDLODDCJ', 'KLODOMMPEHJ')}
        print('  SP %6s %s %-10s (%7.1f,%7.1f,%7.1f) yaw=%6.1f %s' % (eid, pid, pname(pid), *pos, yaw, exs))
    for c in G['ch']:
        print('  CH %s %s %s t0=+%.1f q=%s yaw=%.1f %s%s%s %s' % (c['rid'], c['pid'], c['n'], c['t0'], c['q'], c.get('yaw', -1),
              ('定位+%.0fs (%.1f,%.1f,%.1f) 我距%.0fm -> SP %s %s d=%.2fm spyaw=%.1f Δyaw=%.1f ' % (c['tpos'], *c['pos'], c['med'] or -1, c['sp'][0], pname(c['sp'][1]), c['sp'][2], c['sp'][3], ad(c['sp'][3], c['yaw']))) if c['pos'] else '未定位 ',
              '未刷(阶段6) ' if c['ns'] else '', ('开于+%.0fs ' % c['open']) if c['open'] else '', [b[1] for b in c['box']][-1:] ))
