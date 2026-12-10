import sys, os, glob, math, numpy as np, cv2
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'live'))
import live_map_v2 as M
FG, BM, FL = M.FG, M.BM, M.FL
for p in sorted(glob.glob('/tmp/layouts/*.bin')):
    sp = os.path.basename(p).split('_')[1]
    if sp not in sys.argv[1:]: continue
    msg = M.LP.decode_bytes(open(p, 'rb').read())
    rooms, floors, marks, ent, space, blockers, info = M.extract_layout_floors(msg)
    b = M.bounds_floors(rooms, marks)
    for f in floors:
        if not f['rooms']: continue
        rs, bl = M.floor_layers(rooms, blockers, f['i'])
        m = FG.floor_mask(BM.compose, rs, bl, b)
        m2 = m.copy()
        for q in bl:
            if not q['k'].startswith('door'): continue
            t = np.deg2rad(q['yaw']); fw = np.array([np.sin(t), np.cos(t)]); tg = np.array([fw[1], -fw[0]])
            pp = np.array([q['x'], q['z']]) - fw * BM.DOOR_W / 2
            a, c = [(int((v[0] - b[0]) / FG.CELL), int((b[3] - v[1]) / FG.CELL)) for v in (pp + tg * BM.HALF, pp - tg * BM.HALF)]
            cv2.line(m2, a, c, 0, 2)
        for name, mm in (('raw', m), ('door', m2)):
            n, lab, st, _ = cv2.connectedComponentsWithStats(mm, connectivity=4)
            big = [(i, int(st[i, cv2.CC_STAT_AREA])) for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= 40]
            print(sp, f['label'], name, 'comps>=10m2:', len(big), sorted([a for _, a in big], reverse=True)[:12], 'doors', sum(1 for q in bl if q['k'].startswith('door')))
        n, lab = cv2.connectedComponents(m2, connectivity=4)
        col = np.random.RandomState(1).randint(60, 255, (n, 3)).astype(np.uint8); col[0] = 0
        img = cv2.resize(col[lab], None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
        for c in marks['chest']:
            if c['f'] == f['i']: cv2.circle(img, (int((c['x'] - b[0]) / FG.CELL * 3), int((b[3] - c['z']) / FG.CELL * 3)), 8, (0, 215, 255), 2)
        cv2.imwrite('/tmp/comp_%s_%s.png' % (sp, f['label']), img)
