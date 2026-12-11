import sys, pickle, collections, math
sys.path.insert(0, 'work/live'); sys.argv = sys.argv[:1]
import live_map_v2 as V
def pname(pid): return (V.RD.PREFAB.get(pid) or {}).get('name') or '?'
out = pickle.load(open('/tmp/t26/chests.pkl', 'rb')); rot = pickle.load(open('/tmp/t26/rot.pkl', 'rb'))
SHORT = {810336: '宝', 810337: '金', 810338: '红', 810363: '宝', 810359: '封宝'}
tot = collections.Counter(); xh_stat = []; res = {}
def key(yaw, tilt): return (round(yaw * 2) / 2 % 360, bool(tilt))
for G in out:
    R = rot[G['space']]
    pool = {e: v for e, v in R.items() if v[0] in (810330, 810327) and abs(v[1][0] - 100) > .01}
    xh = [e for e, v in pool.items() if v[0] == 810327][0]
    mch = [c for c in G['ch'] if c['pid'] in (810336, 810337, 810338, 810363)]
    gs = collections.defaultdict(list); gc = collections.defaultdict(list)
    for e, v in pool.items(): gs[key(v[2][1] % 360, abs(v[2][0]) > .01 or abs(v[2][2]) > .01)].append(e)
    for c in mch: gc[key(c['yaw'], c['q'][0] or c['q'][2])].append(c)
    assert all(k in gs for k in gc), (G['space'], set(gc) - set(gs))
    st = collections.Counter(); pins = collections.Counter(); spres = {}
    for k in gs:
        S, C = gs[k], gc.get(k, []); types = collections.Counter(SHORT[c['pid']] for c in C)
        assert len(C) <= len(S), (G['space'], k)
        for c in C:
            if c.get('sp') and c['pos']: assert c['sp'][0] in S, (G['space'], c['rid'])
        if not C: lab = '空'
        elif len(C) == len(S) and len(types) == 1: lab = list(types)[0]
        elif len(C) == len(S): lab = '有箱(' + '/'.join('%s%d' % kv for kv in sorted(types.items())) + ')'
        else: lab = '%d点%d箱(' % (len(S), len(C)) + '/'.join('%s%d' % kv for kv in sorted(types.items())) + ')'
        cls = '确定类型' if lab in ('宝', '金', '红') else '确定为空' if lab == '空' else '确定有箱·类型在组内待定' if lab.startswith('有箱') else '候选'
        for e in S: spres[e] = (cls, lab); st[cls] += 1
        for c in C:
            t = SHORT[c['pid']]
            if t in ('金', '红'):
                pins['tot'] += 1
                if lab in ('金', '红'): pins['exact'] += 1
                else: pins['cand%d' % len(S)] += 1
    xc = [c for c in mch if c.get('sp') and c['sp'][0] == xh]
    xh_stat.append((G['space'], spres[xh], [SHORT[c['pid']] for c in xc]))
    tc = collections.Counter(SHORT[c['pid']] for c in mch)
    res[G['space']] = (G, pool, spres)
    print('| %s | %s | %d | %d | %d/%d/%d | %d | %d | %d | %d | %d/%d |' % (G['space'], G['t'], len(pool), len(mch), tc['宝'], tc['金'], tc['红'], st['确定类型'], st['确定为空'], st['确定有箱·类型在组内待定'], st['候选'], pins['exact'], pins['tot']))
    tot.update(st); tot['sp'] += len(pool); tot['ch'] += len(mch); tot.update({'p_' + k: v for k, v in pins.items()}); tot.update({'t_' + k: v for k, v in tc.items()})
print(dict(tot)); [print("XH", x) for x in xh_stat]
pickle.dump(res, open('/tmp/t26/res.pkl', 'wb'))
