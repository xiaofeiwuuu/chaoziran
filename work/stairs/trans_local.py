import json, sys, os, math
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'live'))
import live_map_v2 as M
FL = M.FL
print('多贴图房型:', {i: p for i, p in M.ROOM_PREFABS.items() if len(p['tiles']) > 1})
print('名字带 Fork/StoreroomC:', {i: p for i, p in M.ROOM_PREFABS.items() if 'Fork' in p['name'] or 'StoreroomC' in p['name']})
D = json.load(open('/tmp/trans.json'))
for sp, o in D.items():
    fl = o['floors']
    if not fl: continue
    multi = [k for k in o['k40'] if k[6] and len(M.ROOM_PREFABS[k[0]]['tiles']) > 1]
    def on(y):
        for f in fl:
            if abs(y - f['y']) < 0.6: return f['i']
    def loc(k, wx, wz):
        t = math.radians(k[5]); c, s = math.cos(t), math.sin(t); dx, dz = wx - k[2], wz - k[4]
        return dx * c - dz * s, dx * s + dz * c
    def inside(k, wx, wz):
        cw, ch = M.CELLS[M.ROOM_PREFABS[k[0]]['tiles'][0]]
        lx, lz = loc(k, wx, wz); return -1 <= lx <= cw * M.CELL_M + 1 and -1 <= lz <= ch * M.CELL_M + 1
    last = None; path = []
    for x, y, z, ts in o['pts']:
        f = on(y)
        if f is None: path.append((x, y, z, ts)); continue
        if last and f != last[0] and last[0] != 0:
            lo, hi = ((last[1], last[2]), (x, z)) if f < last[0] else ((x, z), (last[1], last[2]))   # lo = 低层端
            ks = [k for k in multi if inside(k, *lo) or inside(k, *hi)]
            if ks:
                k = ks[0]; print('%s %s->%s %s id=%s yaw=%.0f 低层端 local(%.1f,%.1f) 高层端 local(%.1f,%.1f)' % (sp, fl[last[0]]['label'], fl[f]['label'], k[1], k[7], k[5], *loc(k, *lo), *loc(k, *hi)))
            else:
                print('%s %s->%s 不在任何跨层房间内! 离开(%.1f,%.1f) 到达(%.1f,%.1f) %.1fs' % (sp, fl[last[0]]['label'], fl[f]['label'], last[1], last[2], x, z, ts - last[3]))
                for p in path[::12]: print('      ', p)
        last = (f, x, z, ts); path = []
