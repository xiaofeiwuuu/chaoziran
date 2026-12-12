#!/usr/bin/env python3
"""房间模型的碰撞体 -> 俯视“可走高度图”（离线跑一次，产物进 work/roomdb/nav/<家族>/<prefab>.npz，live/colnav.py 读）。
  .venv/bin/python work/roomdb/colnav_build.py QS            # 一个家族的全部房间 prefab
  .venv/bin/python work/roomdb/colnav_build.py QS QS_Chimebells_Map --png /tmp/x.png

游戏的碰撞在客户端本地算：房间 prefab 的 bundle 里带 MeshCollider（地面 / 墙 / 门框）、BoxCollider（柱子等）和 Doorway 门位。
做法（Recast 的简化版）：
  1) 所有非 trigger 碰撞体的三角形（房间本地坐标）体素化，分辨率 RES 米；法线接近竖直的面另记为“可站的面”
  2) 可站的面上方 CLEAR_LO..CLEAR_HI 米没有任何碰撞体 = 站得下人
  3) 从每个门位出发，在站得下人的体素里泛洪（水平 4 邻，高差 <= STEP 米）= 走得到的地方；
     另外收下“走不到但站得下人、且在楼面高度 ±PIT 米”的地方（要跳下去才到的坑）
  4) 每个俯视像素存它走得到的高度（最多 K 层）-> H[K, nz, nx]（float32，NaN = 没有）
产物坐标：像素 (j, i) <-> 本地 (x0 + (i + 0.5) * RES, z0 + (j + 0.5) * RES)，高度是相对房间实体的 y。
已知不含：服务端单独下发的摆件（编钟、罐子、柜子、封门墙体）——那些是实体，不在房间 prefab 里。
"""
import sys, os, glob, math, collections
import numpy as np
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, ROOT + '/work/live')
RES, K = 0.125, 6
CLEAR_LO, CLEAR_HI, STEP = [float(v) for v in os.environ.get('COLNAV_P', '0.5,1.7,0.4').split(',')]
UP = float(os.environ.get('COLNAV_UP', 0.5))                               # |法线.y| >= 这个算可站的面（坡度 <= 60°：通道房的台阶碰撞体是 56° 的斜面，玩家走得上去）
OUT = ROOT + '/work/roomdb/nav'
PIT = 0.6
DEBUG = {}                             # 最近一次 build() 的体素（排查用）
SCENE = ROOT + '/game-data/files/bundles/data/scene'
import re
BARE = re.compile(r'(Ground|Wall|Floor)', re.I)


def bundle_index():
    idx = {}
    for p in glob.glob(SCENE + '/**/*.ab_u_*', recursive=True):
        idx.setdefault(os.path.basename(p).split('.ab_u_')[0], p)
    return idx


def models(family):
    """-> {prefab 名: 模型名}：UGC2PrefabConfig 里类型 40（房间）、模型名以 <家族>_ 开头的"""
    from cfgdb import cfg_records
    out = {}
    for r in cfg_records('UGC2PrefabConfig'):
        if (r.get(12) or [None])[0] != 40 or not r.get(5): continue
        m = r[5][0].strip()
        if m.upper().startswith(family.upper() + '_'): out[r[2][0].strip()] = m
    return out


def _quat(q):
    x, y, z, w = q['x'], q['y'], q['z'], q['w']
    return np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)], [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)], [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])


def collect(bundle):
    """-> (三角形 [n, 3, 3]（本地坐标）, 门位 [(名, x, y, z)], 说明计数)"""
    import UnityPy
    env = UnityPy.load(bundle); objs = {o.path_id: o for o in env.objects}; GO = {}; TR = {}; note = collections.Counter()
    for o in env.objects:
        if o.type.name == 'GameObject':
            t = o.read_typetree(); GO[o.path_id] = (t['m_Name'], t['m_IsActive'], [c['component']['m_PathID'] for c in t['m_Component']])
        elif o.type.name == 'Transform': TR[o.path_id] = o.read_typetree()
    def local(t):
        M = np.eye(4); M[:3, :3] = _quat(t['m_LocalRotation']) @ np.diag([t['m_LocalScale'][k] for k in 'xyz']); M[:3, 3] = [t['m_LocalPosition'][k] for k in 'xyz']; return M
    W = {}; ACT = {}
    def world(pid):
        if pid not in W:
            t = TR[pid]; f = t['m_Father']['m_PathID']; W[pid] = (world(f) @ local(t)) if f in TR else np.eye(4)      # 根节点当原点（实体坐标就是它）
        return W[pid]
    def active(pid):
        if pid not in ACT:
            t = TR[pid]; f = t['m_Father']['m_PathID']; g = GO.get(t['m_GameObject']['m_PathID'])
            ACT[pid] = bool(g and g[1]) and (active(f) if f in TR else True)
        return ACT[pid]
    go_tr = {t['m_GameObject']['m_PathID']: pid for pid, t in TR.items()}
    MESH = {}
    def mesh(pid):
        if pid not in MESH:
            V = []; F = []
            for ln in objs[pid].read().export().splitlines():
                if ln.startswith('v '): a = ln.split(); V.append((-float(a[1]), float(a[2]), float(a[3])))       # UnityPy 导出 OBJ 时把 x 取反了
                elif ln.startswith('f '): F.append([int(p.split('/')[0]) - 1 for p in ln.split()[1:4]])
            MESH[pid] = (np.array(V, float).reshape(-1, 3), np.array(F, int).reshape(-1, 3))
        return MESH[pid]
    BOXF = ((0,1,3),(0,3,2),(4,5,7),(4,7,6),(0,1,5),(0,5,4),(2,3,7),(2,7,6),(0,2,6),(0,6,4),(1,3,7),(1,7,5))
    tris = []; doors = []
    for gid, (name, _, comps) in GO.items():
        if gid not in go_tr: continue
        tp = go_tr[gid]; M = world(tp)
        kinds = {objs[c].type.name for c in comps if c in objs}
        for c in comps:
            o = objs.get(c)
            if o is None: continue
            n = o.type.name
            if n == 'MeshFilter' and not kinds & {'MeshCollider', 'BoxCollider'} and BARE.search(name) and active(tp):
                # 地面 / 墙的渲染网格上没挂碰撞体（QS_HallwayTerracotta_Map：石地面的碰撞是游戏运行时加的）：按渲染网格算
                mp = o.read_typetree()['m_Mesh']
                if mp['m_FileID'] == 0 and mp['m_PathID'] in objs:
                    V, F = mesh(mp['m_PathID'])
                    if len(F): Vw = (M[:3, :3] @ V.T).T + M[:3, 3]; tris.append(Vw[F]); note['补（没挂碰撞体的地面 / 墙网格）'] += 1
            if n in ('MeshCollider', 'BoxCollider'):
                t = o.read_typetree()
                if t['m_IsTrigger'] or not t['m_Enabled'] or not active(tp): note['跳过（trigger / 关闭）'] += 1; continue
                if n == 'MeshCollider':
                    mp = t['m_Mesh']
                    if mp['m_FileID'] != 0 or mp['m_PathID'] not in objs: note['跳过（网格在别的包）: ' + name] += 1; continue
                    V, F = mesh(mp['m_PathID'])
                    if not len(F): note['空网格: ' + name] += 1; continue
                    Vw = (M[:3, :3] @ V.T).T + M[:3, 3]; tris.append(Vw[F]); note['MeshCollider'] += 1
                else:
                    c0 = np.array([t['m_Center'][k] for k in 'xyz']); s = np.array([t['m_Size'][k] for k in 'xyz']) / 2
                    cs = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]) * s + c0
                    Vw = (M[:3, :3] @ cs.T).T + M[:3, 3]; tris.append(Vw[np.array(BOXF)]); note['BoxCollider'] += 1
            elif n == 'MonoBehaviour':
                s = objs.get(o.read_typetree()['m_Script']['m_PathID'])
                if s is not None and s.read_typetree()['m_ClassName'] == 'Doorway': doors.append((name, float(M[0, 3]), float(M[1, 3]), float(M[2, 3])))
    return (np.concatenate(tris) if tris else np.zeros((0, 3, 3))), doors, note


def build(T, doors):
    """三角形 + 门位 -> (H[K, nz, nx], x0, z0, 说明)"""
    lo = T.reshape(-1, 3).min(0) - RES; hi = T.reshape(-1, 3).max(0) + RES
    nx, ny, nz = (np.ceil((hi - lo) / RES).astype(int) + 1)
    if nx * ny * nz > 4e8: raise RuntimeError('体素太多 %d x %d x %d' % (nx, ny, nz))
    V = np.zeros((nz, nx, ny), bool); U = np.zeros((nz, nx, ny), bool)
    nrm = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); ln = np.linalg.norm(nrm, axis=1); up = np.abs(nrm[:, 1]) / np.maximum(ln, 1e-12) >= UP
    emax = np.maximum.reduce([np.linalg.norm(T[:, a] - T[:, b], axis=1) for a, b in ((0, 1), (1, 2), (2, 0))])
    for t, e, u, l in zip(T, emax, up, ln):
        if l < 1e-10: continue
        n = int(math.ceil(e / (RES * 0.45))) + 1
        a, b = np.meshgrid(np.arange(n + 1), np.arange(n + 1)); m = a + b <= n; a = a[m] / n; b = b[m] / n
        P = t[0] + np.outer(a, t[1] - t[0]) + np.outer(b, t[2] - t[0])
        I = np.floor((P - lo) / RES).astype(int)
        V[I[:, 2], I[:, 0], I[:, 1]] = True
        if u: U[I[:, 2], I[:, 0], I[:, 1]] = True
    a, b = int(round(CLEAR_LO / RES)), int(round(CLEAR_HI / RES))
    C = np.concatenate([np.zeros((nz, nx, 1), int), np.cumsum(V, axis=2)], axis=2)            # C[k] = V[:k] 的和
    k = np.arange(ny); k0 = np.minimum(k + a, ny); k1 = np.minimum(k + b + 1, ny)
    Wk = U & ((C[:, :, k1] - C[:, :, k0]) == 0)
    # 从门位泛洪
    st = int(round(STEP / RES)); seen = np.zeros_like(Wk); q = collections.deque(); seeded = 0
    for name, x, y, z in doors:
        i0, j0, kk = int((x - lo[0]) / RES), int((z - lo[2]) / RES), int((y - lo[1]) / RES); r = int(2.0 / RES); best = None
        for j in range(max(0, j0 - r), min(nz, j0 + r + 1)):
            for i in range(max(0, i0 - r), min(nx, i0 + r + 1)):
                ks = np.nonzero(Wk[j, i, max(0, kk - 6):kk + 7])[0]
                if len(ks):
                    d = (i - i0) ** 2 + (j - j0) ** 2
                    if best is None or d < best[0]: best = (d, j, i, max(0, kk - 6) + int(ks[0]))
        if best: q.append(best[1:]); seen[best[1:]] = True; seeded += 1
    while q:
        j, i, kk = q.popleft()
        for dj, di in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            jj, ii = j + dj, i + di
            if not (0 <= jj < nz and 0 <= ii < nx): continue
            k_lo = max(0, kk - st)
            for d in np.nonzero(Wk[jj, ii, k_lo:kk + st + 1])[0]:
                c = (jj, ii, k_lo + int(d))
                if not seen[c]: seen[c] = True; q.append(c)
    # 走不到、但站得下人、又正好在楼面高度上的地方也算（通道房高台两侧的坑：只能从台上跳下去，玩家确实在里面走）。
    # 只收楼面高度 ±PIT 米：柜顶、天花板上面这些“站得下人”的面不会混进来
    walked = int(seen.sum())
    for y in sorted({round(d[2], 1) for d in doors}):
        kk = int((y - lo[1]) / RES); a_, b_ = max(0, kk - int(PIT / RES)), kk + int(PIT / RES) + 1
        seen[:, :, a_:b_] |= Wk[:, :, a_:b_]
    DEBUG.update(V=V, U=U, Wk=Wk, seen=seen, lo=lo, pit=int(seen.sum()) - walked)
    # 每个像素走得到的高度，合并相邻体素（同一层楼面占 1~2 个体素）
    H = np.full((K, nz, nx), np.nan, np.float32); over = 0
    for j, i in zip(*np.nonzero(seen.any(axis=2))):
        ks = np.nonzero(seen[j, i])[0]; hs = [ks[0]]
        for kk in ks[1:]:
            if kk - hs[-1] > 2: hs.append(kk)
            else: hs[-1] = kk
        if len(hs) > K: over += 1; hs = hs[:K]
        H[:len(hs), j, i] = lo[1] + (np.array(hs) + 0.5) * RES
    return H, float(lo[0]), float(lo[2]), {'voxels': (int(nx), int(ny), int(nz)), 'seeded': seeded, 'doors': len(doors), 'reach_px': int(seen.any(axis=2).sum()), 'over_K': over}


def one(family, pname, model, idx, png=None):
    b = idx.get(model.lower())
    if not b: print('  %-34s 本地没有模型包 %s' % (pname, model.lower())); return False
    T, doors, note = collect(b)
    if not len(T) or not doors: print('  %-34s 没有碰撞体或门位: %s' % (pname, dict(note))); return False
    H, x0, z0, info = build(T, doors)
    os.makedirs('%s/%s' % (OUT, family), exist_ok=True)
    np.savez_compressed('%s/%s/%s.npz' % (OUT, family, pname), H=H, x0=x0, z0=z0, res=RES,
                        doors=np.array([d[1:] for d in doors], np.float32), door_names=np.array([d[0] for d in doors]))
    ys = sorted({round(float(d[2]), 1) for d in doors})
    print('  %-34s 三角形 %6d 门位 %2d（标高 %s）可走像素 %6d  %s  %s' % (pname, len(T), len(doors), ys, info['reach_px'], info['voxels'], {k: v for k, v in note.items() if k.startswith('跳过（网') or k.startswith('空') or k.startswith('补')}), flush=True)
    if png:
        import cv2
        img = np.zeros(H.shape[1:] + (3,), np.uint8); img[~np.isnan(H[0])] = (150, 150, 150); img[~np.isnan(H[1])] = (150, 200, 150)
        for d in doors: cv2.circle(img, (int((d[1] - x0) / RES), int((d[3] - z0) / RES)), 3, (80, 220, 80), -1)
        cv2.imwrite(png, cv2.resize(img[::-1], None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST))
    return True


if __name__ == '__main__':
    a = [x for x in sys.argv[1:] if not x.startswith('--')]; png = sys.argv[sys.argv.index('--png') + 1] if '--png' in sys.argv else None
    if png: a = [x for x in a if x != png]
    fam = a[0]; ms = models(fam); idx = bundle_index(); ok = 0
    want = a[1:] or sorted(ms)
    print('%s：%d 个房间 prefab' % (fam, len(want)))
    for p in want:
        if p not in ms: print('  %s 不在配置表里' % p); continue
        try: ok += bool(one(fam, p, ms[p], idx, png))
        except Exception as e: print('  %-34s 失败: %r' % (p, e))
    print('写出 %d / %d -> %s/%s/' % (ok, len(want), OUT, fam))
