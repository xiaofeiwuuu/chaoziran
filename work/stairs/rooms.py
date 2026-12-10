import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'live'))
import live_map_v2 as M
msg = M.LP.decode_bytes(open(sys.argv[1], 'rb').read())
rooms, floors, marks, ent, space, blockers, info = M.extract_layout_floors(msg)
print(floors, info)
for r in sorted(rooms, key=lambda r: (r['f'], r['name'])): print(r)
print('--- raw PassageF + slots')
for e in msg['KMMNMELFDOI']:
    pid = (e.get('PBNJGHJGPLN') or [0])[0]
    nm = M.DB.name.get(pid, '')
    if 'PassageF' in nm:
        print(pid, nm, (e.get('EHDOEHGAENH') or [0])[0], ['%.2f' % v for v in M.LP._v3(e.get('HOCJJPLIFDP'))], M.LP._v3(e.get('IKDJIBBHJEA'))[1], (e.get('GBKPIAPPCME') or [None])[0])
