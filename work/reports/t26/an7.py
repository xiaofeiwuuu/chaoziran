import sys, pickle, collections, math
sys.path.insert(0, 'work/live'); sys.argv = sys.argv[:1]
import live_map_v2 as V
def pname(pid): return (V.RD.PREFAB.get(pid) or {}).get('name') or V.DB.name.get(pid) or '?'
res = pickle.load(open('/tmp/t26/res.pkl', 'rb')); vals = pickle.load(open('/tmp/t26/vals.pkl', 'rb'))
games = pickle.load(open('/tmp/t26/live_chonggu.pkl', 'rb'))
SHORT = {810336: '宝椁', 810337: '金椁', 810338: '红椁', 810363: '宝椁(810363)', 810359: '封印宝椁', 810310: '巨椁'}
bytype = collections.defaultdict(list); q = collections.Counter()
lines = []
for g in games:
    if g['space'] not in res: continue
    G, pool, spres = res[g['space']]
    key = max(g['sessions'], key=lambda k: g['sessions'][k]['n']); vd = vals.get(key, {})
    lines.append('\n#### %s（%s 开局，%.0f 秒）' % (G['space'], G['t'], G['dur']))
    lines.append('| 实体 rid | 类型（prefab） | 下发 | 朝向 | 开局按朝向的候选点 | 实际位置（拿到坐标的时刻） | 对上的生成点 | 开箱 | 开出的东西 |')
    lines.append('|---|---|---|---|---|---|---|---|---|')
    for c in G['ch']:
        t = SHORT[c['pid']]
        last = [b for b in c['box'] if b[1][1] in (4, 5)]
        drop = ''
        if last:
            b = last[-1][1]; it = vd.get(b[4])
            ent = g['ents'].get(it[0]) if it else None
            drop = '%s %s（BoxState[5]=%s，品质位=%s）' % (pname(ent[0]) if ent else '?', it[1] if it else '?', b[5], b[3])
            bytype[t].append((b[5], it[1] if it else None, b[3])); q[(t, b[3])] += 1
        if c['pid'] in (810336, 810337, 810338, 810363):
            k = [e for e, v in pool.items() if abs((v[2][1] - c['yaw'] + 180) % 360 - 180) < .3 and (bool(c['q'][0] or c['q'][2]) == (abs(v[2][0]) > .01 or abs(v[2][2]) > .01))]
            cand = '%d 个点' % len(k) + ('（唯一）' if len(k) == 1 else '')
        else: cand = '—'
        pos = '(%.1f, %.1f, %.1f) @+%.0fs，我距 %.0fm' % (*c['pos'], c['tpos'], c['med']) if c['pos'] else ('场外占位 (10000,0,0)' + ('；阶段 6 隐藏' if c['ns'] else ''))
        sp = ('%s %s，偏差 %.2fm' % (c['sp'][0], pname(c['sp'][1]).replace('云南', '').replace('宝箱生成点', '点'), c['sp'][2])) if c['pos'] and c['pid'] != 810310 else ('布局自带坐标 (%.1f, %.1f, %.1f)' % c['lay'] if c['pid'] == 810310 else '')
        lines.append('| %s | %s（%s） | +%.0fs | %.1f° | %s | %s | %s | %s | %s |' % (c['rid'], t, c['pid'], c['t0'], c.get('yaw', 0), cand, pos, sp, ('+%.0fs' % c['open']) if c['open'] else '', drop))
    st = collections.Counter(v[0] for v in spres.values())
    lines.append('\n生成点（虫谷点 + 悬魂梯点 共 %d 个）开局即可判定：%s。' % (len(pool), '，'.join('%s %d' % kv for kv in st.items())))
open('/tmp/t26/per_game.md', 'w').write('\n'.join(lines))
print('开出物价值 vs BoxState[5]:')
for t, v in bytype.items():
    iv = [x[1] for x in v if x[1] is not None]
    print(' ', t, 'n=%d' % len(v), 'BoxState[5]==物品价值:', sum(1 for x in v if x[0] == x[1]), '/', len(iv), ' 价值: 中位 %s 均值 %.0f min %s max %s' % (sorted(iv)[len(iv)//2], sum(iv)/len(iv), min(iv), max(iv)), sorted(iv))
print(dict(q))
print(len(lines))
