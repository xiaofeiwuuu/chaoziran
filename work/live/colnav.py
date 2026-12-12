"""碰撞体可走图（work/roomdb/colnav_build.py 的产物）-> 一层楼的墙体栅格，只给寻路用。
房间 prefab 的碰撞体决定哪里走得到；没有产物的房间（终点房太大、别的家族还没跑）由调用方退回按颜色认墙。"""
import os, math
import numpy as np, cv2
import roomdb as RD
NAV_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'roomdb', 'nav'))
BELOW = 1.5                            # 一层楼面往下这么多米以内的可走面也算这层（门槛 / 下沉的坑）
_cache = {}; _tiles = None


def load(family, pname):
    """-> {'H': [K, nz, nx], 'x0', 'z0', 'res', 'doors'} 或 None"""
    key = (family, (pname or '').strip())
    if key not in _cache:
        p = '%s/%s/%s.npz' % (NAV_DIR, key[0], key[1]); d = None
        if os.path.exists(p):
            try:
                z = np.load(p); d = {'H': z['H'], 'x0': float(z['x0']), 'z0': float(z['z0']), 'res': float(z['res']), 'doors': z['doors']}
            except Exception as e: print('[colnav] %s 读不了: %r' % (p, e), flush=True)
        _cache[key] = d
    return _cache[key]


def family_of(r): return (r.get('pf') or r['name'].replace('ui_img_', '')).split('_')[0]


def level_dys(family, pname):
    """这个 prefab 各层相对实体的标高 -> {贴图键: dy}"""
    global _tiles
    if _tiles is None: RD.load(); _tiles = {pf['name']: pf for pf in RD.ROOMS.values()}
    pf = _tiles.get(pname)
    gl = RD.geom_levels(pname, family, pf['tiles']) if pf else None
    return {t: dy for dy, t in gl} if gl else {}


def band(r, family, layer_h):
    """房间记录 r（跨层房间每层一条）-> (实体标高, 这层收哪段相对高度 [lo, hi))；定不了返回 None"""
    dys = level_dys(family, r.get('pf'))
    if r['name'] not in dys: return None
    dy = dys[r['name']]; up = sorted(d for d in dys.values() if d > dy)
    return r['y'] - dy, dy - BELOW, (up[0] if up else dy + layer_h) - BELOW


def to_local(r, x, z):
    t = math.radians(r['yaw']); c, s = math.cos(t), math.sin(t); dx, dz = x - r['x'], z - r['z']
    return dx * c - dz * s, dx * s + dz * c


def walk2d(d, lo, hi):
    with np.errstate(invalid='ignore'): return ((d['H'] >= lo) & (d['H'] < hi)).any(axis=0)


def wall_grid(rooms, f, bb, cell, layer_h=15.0, sub=4):
    """-> (wall, cov)：按 cell 米的栅格（第 0 行 = Z1，与 fog / stairs 的掩膜同向）。cov = 这格有碰撞体数据，wall = 有数据且走不了。
    每格 sub x sub 个子像素（要求 cell / sub = 产物分辨率）；一格里走不了的子像素 >= sub 个（一条穿过它的墙线）就算墙"""
    X0, X1, Z0, Z1 = bb; gw, gh = int(math.ceil((X1 - X0) / cell)), int(math.ceil((Z1 - Z0) / cell)); k = sub / cell
    walk = np.zeros((gh * sub, gw * sub), np.uint8); cov = np.zeros_like(walk); n = 0
    for r in rooms:
        if r['f'] != f or not r.get('pf'): continue
        fam = family_of(r); d = load(fam, r['pf'])
        if d is None or abs(d['res'] * k - 1) > 1e-6: continue
        b = band(r, fam, layer_h)
        if b is None: continue
        m = walk2d(d, b[1], b[2]).astype(np.uint8)
        t = math.radians(r['yaw']); c, s = math.cos(t), math.sin(t); R = d['res']
        # 源像素 (i, j) -> 本地 (lx, lz) -> 世界 (X, Z) -> 画布 (u, v)；像素中心对像素中心
        lx0, lz0 = d['x0'] + 0.5 * R, d['z0'] + 0.5 * R
        A = np.array([[c * R * k, s * R * k, (r['x'] + lx0 * c + lz0 * s - X0) * k - 0.5],
                      [s * R * k, -c * R * k, (Z1 - (r['z'] - lx0 * s + lz0 * c)) * k - 0.5]])
        size = (walk.shape[1], walk.shape[0])
        walk |= cv2.warpAffine(m, A, size, flags=cv2.INTER_NEAREST); cov |= cv2.warpAffine(np.ones_like(m), A, size, flags=cv2.INTER_NEAREST); n += 1
    bad = (cov & (1 - walk)).reshape(gh, sub, gw, sub).sum(axis=(1, 3)); cv_ = cov.reshape(gh, sub, gw, sub).sum(axis=(1, 3))
    return (bad >= sub).astype(np.uint8), (cv_ >= sub * sub // 2).astype(np.uint8), n
