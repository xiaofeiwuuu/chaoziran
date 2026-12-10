"""每局布局里的多贴图房间（PassageF / HoleRoom）：实体 y、占地内自己的门位 y、现规则判出的层"""
import sys, os, glob
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'live'))
import live_map_v2 as M
FL = M.FL
for p in sorted(glob.glob('/tmp/layouts/*.bin')):
    msg = M.LP.decode_bytes(open(p, 'rb').read())
    if msg.get('CPHMHCPHKIN'): continue
    rooms, floors, *_ = M.extract_layout_floors(msg)
    print('=====', os.path.basename(p), [(f['label'], f['y'], f['rooms']) for f in floors])
    slots = []
    for e in msg['KMMNMELFDOI']:
        pid = (e.get('PBNJGHJGPLN') or [0])[0]
        if (e.get('EHDOEHGAENH') or [0])[0] == 100: slots.append((M.DB.name.get(pid, ''), *M.LP._v3(e.get('HOCJJPLIFDP'))))
    for e in msg['KMMNMELFDOI']:
        pid = (e.get('PBNJGHJGPLN') or [0])[0]
        if (e.get('EHDOEHGAENH') or [0])[0] != 40 or pid not in M.ROOM_PREFABS or len(M.ROOM_PREFABS[pid]['tiles']) < 2: continue
        x, y, z = M.LP._v3(e.get('HOCJJPLIFDP')); yaw = M.LP._v3(e.get('IKDJIBBHJEA'))[1]; pf = M.ROOM_PREFABS[pid]
        if M.LP.is_placeholder(x, z): continue
        cw, ch = M.CELLS[pf['tiles'][0]]
        x0, x1, z0, z1 = FL.footprint(x, z, yaw, cw * M.CELL_M, ch * M.CELL_M)
        own = sorted({round(s[2], 2) for s in slots if s[0].startswith(pf['name']) and x0 - .6 <= s[1] <= x1 + .6 and z0 - .6 <= s[3] <= z1 + .6})
        eid = (e.get('GBKPIAPPCME') or [None])[0]
        print('  %s id=%s y=%.2f yaw=%.0f (%.2f,%.2f) 门位y=%s -> %s' % (pf['name'], eid, y, yaw, x, z, own, [(r['name'], r['y'], floors[r['f']]['label']) for r in rooms if r['id'] == eid]))
