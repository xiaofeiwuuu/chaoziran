import pickle, sys, os, math, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + '/..')
import live_map_v2 as V
LP = V.LP
d = pickle.load(open('/tmp/t23_scan.pkl', 'rb')); recs = d['recs']
msg = LP.decode_bytes(d['lays'][-1])
print('door table CPHMHCPHKIN:', len(msg.get('CPHMHCPHKIN', [])), 'top keys', {k: len(v) for k, v in msg.items()})
E_ = []
for e in msg['KMMNMELFDOI']:
    eid = e['GBKPIAPPCME'][0]; pid = (e.get('PBNJGHJGPLN') or [0])[0]
    x, y, z = LP._v3(e.get('HOCJJPLIFDP')); yaw = LP._v3(e.get('IKDJIBBHJEA'))[1]
    E_.append((eid, pid, x, y, z, yaw, (e.get('EHDOEHGAENH') or [0])[0], e))
print('entity keys', collections.Counter(k for e in E_ for k in e[7]))
P = V.RD.PREFAB
def show(e): return '%6d %6d %-22s k=%-3d (%7.1f,%7.1f,%7.1f) yaw=%5.0f' % (e[0], e[1], V.DB.name.get(e[1], '?')[:22], e[6], e[2], e[3], e[4], e[5])
print('--- blockers kind=100 by prefab')
c = collections.Counter((e[1], V.DB.name.get(e[1])) for e in E_ if e[6] == 100 and not LP.is_placeholder(e[2], e[4])); print(c)
print('--- 悬魂梯相关 + 传送终点 + 侧门')
for e in E_:
    n = V.DB.name.get(e[1], '')
    if LP.is_placeholder(e[2], e[4]): continue
    if '悬魂' in n or e[1] in (10020, 810195) or '侧门' in n or '八卦' in n or 'BaGua' in n or 'LongStair' in n or '入口' in n: print(show(e))
print('--- B2 八卦房附近 30m 内全部实体 (y -205..-195)')
for e in sorted(E_, key=lambda e: e[0]):
    if -206 < e[3] < -194 and math.hypot(e[2] + 14, e[4] + 75) < 32: print(show(e))
print('--- 悬魂梯区 y<-290 全部实体')
for e in sorted(E_, key=lambda e: e[0]):
    if e[3] < -290 and not LP.is_placeholder(e[2], e[4]): print(show(e))
# 配置
print('--- cfg')
for r in V.cfg_records('UGC2PrefabConfig'):
    i = (r.get(1) or [None])[0]
    if i in (810335, 810358, 810340, 810357, 810353, 810354, 810355, 810352, 810318, 810304, 810195, 810193, 10020): print('Prefab', {k: (v if len(str(v)) < 200 else str(v)[:200]) for k, v in r.items()})
for r in V.cfg_records('UGC2ItemConfig'):
    i = (r.get(1) or [None])[0]
    if i in (810335, 810358, 810340, 810357, 810353, 810354, 810355, 810352, 810318, 810304, 810321, 810322, 100254, 810302, 810310, 810336, 810154): print('Item', {k: (v if len(str(v)) < 300 else str(v)[:300]) for k, v in r.items()})
