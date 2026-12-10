import json, sys, os, collections
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'live'))
import live_map_v2 as M
D = json.load(open('/tmp/trans.json'))
for sp, o in D.items():
    fl = o['floors']
    if not fl: continue
    print('=====', sp, [(f['label'], f['y']) for f in fl])
    c = collections.Counter((k[1], k[3], k[6]) for k in o['k40'])
    print('  kind40:', sorted(c.items()))
    multi = [k for k in o['k40'] if k[6] and len(M.ROOM_PREFABS[k[0]]['tiles']) > 1]
    def on(y):
        for f in fl:
            if abs(y - f['y']) < 0.6: return f['i']
        return None
    last = None; path = []
    for x, y, z, ts in o['pts']:
        f = on(y)
        if f is None: path.append((x, y, z)); continue
        if last and f != last[0]:
            lx, lz, lt = last[1], last[2], last[3]
            near = min(multi, key=lambda k: min((k[2]-lx)**2+(k[4]-lz)**2, (k[2]-x)**2+(k[4]-z)**2)) if multi else None
            d = near and (min((near[2]-lx)**2+(near[4]-lz)**2, (near[2]-x)**2+(near[4]-z)**2))**.5
            print('  %s->%s 离开(%.1f,%.1f) 到达(%.1f,%.1f) 水平%.1fm 用时%.1fs 中间点%d  最近跨层房 %s id=%s (%.1f,%.1f) 距%.1f' % (
                fl[last[0]]['label'], fl[f]['label'], lx, lz, x, z, ((x-lx)**2+(z-lz)**2)**.5, ts-lt, len(path),
                near and near[1], near and near[7], near[2] if near else 0, near[4] if near else 0, d or -1))
        last = (f, x, z, ts); path = []
