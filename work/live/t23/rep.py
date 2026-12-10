import pickle, collections, sys, os, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + '/..')
import live_map_v2 as V
d = pickle.load(open('/tmp/t23_scan.pkl', 'rb')); recs, ent, epos, EN = d['recs'], d['ent'], d['epos'], d['EN']
nm = lambda p: V.DB.name.get(p, '?')
hm = lambda t: datetime.datetime.fromtimestamp(t).strftime('%H:%M:%S')
print('template 100254 in layout:', [(i, e) for i, e in epos.items() if e[0] == 100254])
kinds = collections.Counter(o['kind'] for o in recs.values()); print('kinds', kinds)
# 属性直方图（按 kind）
h = collections.defaultdict(collections.Counter)
for o in recs.values():
    for k in o['a']: h[o['kind']][k] += 1
for kd, c in h.items(): print('kind', kd, [(k, EN.get(str(k)), n) for k, n in c.most_common()])
# prefab 直方图
pc = collections.Counter((o['kind'], ent.get(o['lid'])) for o in recs.values())
print('--- runtime entity prefabs')
for (kd, p), n in sorted(pc.items(), key=lambda x: (x[0][0] or 0, -x[1])): print('  kind', kd, p, nm(p), 'x', n)
print('=== details')
INT = {810302, 810303, 810353, 810354, 810355, 810352, 810321, 810322, 810310, 810336, 810154, 810335, 810358, 810340, 810357, 810304, 810341, 810342, 810318, 810195, 810306, None}
SKIP = {2, 3}
for (key, rid), o in recs.items():
    p = ent.get(o['lid'])
    if o['kind'] in (4, 13, 5): pass
    elif p not in INT: continue
    a = {k: v for k, v in o['a'].items() if k not in SKIP}
    if p in (810335, 810358, 810340, 810357) and set(a) <= {1}: continue
    print('rid', rid, 'kind', o['kind'], 'lid', o['lid'], p, nm(p), 'lay@', tuple(round(v, 1) for v in epos.get(o['lid'], (0, 0, 0, 0))[1:]), 'gone' if o.get('gone') else '', 'raw', str(o['raw'])[:200])
    for k, L in a.items():
        if o['kind'] == 4 and k in (1, 16, 9, 28, 61, 7, 4, 54, 120): continue
        s = ' | '.join('%s %s%s' % (hm(t), v[:14], (' ' + str(x)[:120]) if x else '') for t, v, x in L[:8])
        print('    ', k, EN.get(str(k)), 'n=%d' % len(L), s[:900])
