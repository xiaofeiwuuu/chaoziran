"""渲染某局每层底图（缩小版）到 logs/stairs_<tag>_<space>_<层>.png；并报告同层房间占地重叠
用法: render.py <layout.bin> <tag> [--old]   （--old = 用 /tmp/floors.py.bak 的旧规则）"""
import sys, os, importlib.util
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'live'))
if '--old' in sys.argv:
    import importlib.util as U; sp = U.spec_from_file_location('floors', '/tmp/oldfl/floors.py'); m = U.module_from_spec(sp); sp.loader.exec_module(m); sys.modules['floors'] = m
import numpy as np, cv2
import live_map_v2 as M
msg = M.LP.decode_bytes(open(sys.argv[1], 'rb').read()); tag = sys.argv[2]
rooms, floors, marks, ent, space, blockers, info = M.extract_layout_floors(msg)
b = M.bounds_floors(rooms, marks); X0, X1, Z0, Z1 = b; k = 10.0
T = np.array([[k, 0, -X0 * k], [0, -k, Z1 * k], [0, 0, 1.]]); W, H = int((X1 - X0) * k), int((Z1 - Z0) * k)
for f in floors:
    if not f['rooms']: continue
    rs, bl = M.floor_layers(rooms, blockers, f['i'])
    bgr, al = M.BM.compose(rs, bl, T, W, H)
    p = '%s/logs/stairs_%s_%s_%s.png' % (M.ROOT, tag, space, f['label']); cv2.imwrite(p, bgr); print(p, len(rs))
    fr = [r for r in rooms if r['f'] == f['i']]
    for i, a in enumerate(fr):
        ca = M.CELLS[a['name']]; A = M.FL.footprint(a['x'], a['z'], a['yaw'], ca[0] * M.CELL_M, ca[1] * M.CELL_M, M.BM.OFF.get(a['name'], (0, 0)))
        for c in fr[i + 1:]:
            cc = M.CELLS[c['name']]; C = M.FL.footprint(c['x'], c['z'], c['yaw'], cc[0] * M.CELL_M, cc[1] * M.CELL_M, M.BM.OFF.get(c['name'], (0, 0)))
            ox = min(A[1], C[1]) - max(A[0], C[0]); oz = min(A[3], C[3]) - max(A[2], C[2])
            if ox > 1 and oz > 1 and ('PassageF' in a['name'] or 'PassageF' in c['name']): print('   重叠', f['label'], a['name'], a['id'], c['name'], c['id'], round(ox, 1), round(oz, 1))
