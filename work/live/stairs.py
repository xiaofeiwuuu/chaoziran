"""楼梯 / 跨层通道配对 + 各层连通分区（多层关卡用；选路在前端做，这里只给数据）。

配对规则（全部按布局数据推，不写死层数 / 局）：
  * 跨层通道 = 小地图贴图(f27)有多张的房间实体（DG_PassageF→PassageF1/F2、DG_HoleRoom→HoleRoom1/2 …）。
    布局里它是**一个实体**（一个 id、一个 x/z/yaw），floors.extract 按标高把它拆成每层一条房间记录（同 id，不同贴图 / 楼层）。
  * 所以“上下层配对” = 同一个实体 id 的相邻两层记录；x/z/yaw 天然相同。verify() 另用纯坐标（占地重叠）独立再配一遍做互验。
  * 楼梯口坐标 = 房间本地坐标系里的固定点（MOUTH，下层口 / 上层口），按房间的 x/z/yaw 转到世界坐标。
    MOUTH 是用玩家真实换层轨迹标定的（work/stairs/trans_local.py：离开 / 到达楼面那一刻的位置，18 次换层，离散 < 1m）；
    没登记的新房型退回占地中心。
连通分区：每层地面掩膜（迷雾用的那张，0.5m 网格）把门洞封堵墙线烧进去后做 4 连通标号。
  楼梯口 / 宝箱 / 玩家各带一个分区号 c；同层同分区 = 走得到，不同分区 = 要绕别的层（前端选路用）。
"""
import math, re
import numpy as np, cv2
import roomdb as RD

# 房型（贴图名去掉末尾数字）-> ((下层口 lx, lz), (上层口 lx, lz), 中文名)。本地坐标：米，原点 = 房间轴心，与 floors.footprint 同语义
MOUTH = {
    'PassageF': ((6.9, 10.0), (4.9, 6.4), '木栈楼梯'),
    'HoleRoom': ((23.7, 6.8), (23.5, 14.8), '梯子（大洞房）'),
}
OFFS = {}             # 贴图键 -> 包围盒最小角相对轴心的偏移（live_map_v2 启动时指到 basemap.OFF；算“占地中心”用）
STAIR_COST = 12.0     # 走一段楼梯折算的路程（米）：层高 8.1m + 水平 ≈4m
SNAP = 4              # 点不在地面格上时，在这么多格（×0.5m）内找最近的地面格取分区号
MIN_COMP = 12         # 小于这么多格（3m²）的碎块不算分区


def _kind(tile): return re.sub(r'\d+$', '', tile)
def _rkind(r): return r.get('pf') or _kind(r['name'])      # 有几何配置的房型（昆仑）各层贴图名对不上号，按 prefab 名认


def to_world(r, lx, lz):
    t = math.radians(r['yaw']); c, s = math.cos(t), math.sin(t)
    return r['x'] + lx * c + lz * s, r['z'] - lx * s + lz * c


def links(rooms, floors, cells, cell_m):
    """-> [{'id','kind','kn','ends':[下层口, 上层口]}]，口 = {'f','x','z'}。三层及以上的房间按相邻层两两成对。"""
    by = {}
    for r in rooms: by.setdefault(r['id'], []).append(r)
    out = []
    for eid, rs in by.items():
        rs = sorted(rs, key=lambda r: r['y'])
        g = RD.geom(rs[0]['pf']) if rs[0].get('pf') else None
        if g and g.get('links'):
            # 几何配置里写明的通道口（本地坐标 + 相对实体标高 dy）。实体标高 = 该房间任一层记录的 y - 它的 dy
            lv = {t: float(dy) for dy, t in g.get('levels', [])}
            y0 = rs[0]['y'] - float(lv.get(rs[0]['name'], 0.0))
            fy = lambda dy: min(floors, key=lambda f: abs(f['y'] - (y0 + dy)) if not (f.get('ground') or f.get('zone')) else 1e9)['i']
            kind = re.sub(r'^[A-Z]+_|_Map$', '', rs[0]['pf'])
            for k in g['links']:
                fl, fh = fy(k['lo'][0]), fy(k['hi'][0])
                if fl == fh: continue
                pl, ph = to_world(rs[0], *k['lo'][1:]), to_world(rs[0], *k['hi'][1:])
                out.append({'id': eid, 'kind': kind, 'kn': k.get('kn') or '跨层通道（%s）' % kind, 'exact': bool(k.get('exact')),
                            'ends': [{'f': fl, 'x': round(pl[0], 2), 'z': round(pl[1], 2)}, {'f': fh, 'x': round(ph[0], 2), 'z': round(ph[1], 2)}]})
            continue
        if len({r['f'] for r in rs}) < 2: continue
        kind = _kind(rs[0]['name']); m = MOUTH.get(kind)
        if rs[0].get('pf'): kind = re.sub(r'^[A-Z]+_|_Map$', '', rs[0]['pf'])
        for lo, hi in zip(rs, rs[1:]):
            if lo['f'] == hi['f']: continue
            if m: pl, ph, kn = to_world(lo, *m[0]), to_world(hi, *m[1]), m[2]
            else:
                cw, ch = cells[lo['name']]; ox, oz = OFFS.get(lo['name'], (0.0, 0.0))
                pl = ph = to_world(lo, ox + cw * cell_m / 2, oz + ch * cell_m / 2); kn = '跨层通道（%s，位置取房间中心）' % kind
            out.append({'id': eid, 'kind': kind, 'kn': kn, 'exact': bool(m),
                        'ends': [{'f': lo['f'], 'x': round(pl[0], 2), 'z': round(pl[1], 2)},
                                 {'f': hi['f'], 'x': round(ph[0], 2), 'z': round(ph[1], 2)}]})
    out.sort(key=lambda s: (s['ends'][1]['f'], s['ends'][0]['x'], s['ends'][0]['z']))
    return out


def number(stairs, floors):
    """楼梯口编号（总览视图的连线 / 标签用）：每层独立编号 1..n，写进每个口的 n / tag（如 B3-1）。
    同层内按“从北到南（z 大 → 小）、再从西到东（x 小 → 大）”排，也就是地图上从上到下、从左到右的阅读顺序；
    坐标完全相同时按实体 id。只依赖布局数据，所以同一局在任何一端、任何时候编号都一样。"""
    by = {}
    for s in stairs:
        for e in s['ends']: by.setdefault(e['f'], []).append((e, s['id']))
    for f, es in by.items():
        es.sort(key=lambda t: (-t[0]['z'], t[0]['x'], t[1]))
        for n, (e, _) in enumerate(es, 1):
            e['n'] = n; e['tag'] = '%s-%d' % (floors[f]['label'], n)
    return stairs


def verify(rooms, floors, cells, cell_m, footprint, off=None):
    """独立互验：不看实体 id，只按坐标 —— 每层每个多贴图房型的房间，去相邻层找占地重叠 > 50% 的同房型房间。
    返回 (pairs, problems)：pairs = {(f_lo, id_lo, f_hi, id_hi)}；A→B 与 B→A 不一致 / 找不到对面 / id 不同都记进 problems。"""
    off = off or {}
    def fp(r):
        cw, ch = cells[r['name']]
        return footprint(r['x'], r['z'], r['yaw'], cw * cell_m, ch * cell_m, off.get(r['name'], (0.0, 0.0)))
    def iou(a, b):
        w = min(a[1], b[1]) - max(a[0], b[0]); h = min(a[3], b[3]) - max(a[2], b[2])
        if w <= 0 or h <= 0: return 0.0
        return w * h / min((a[1] - a[0]) * (a[3] - a[2]), (b[1] - b[0]) * (b[3] - b[2]))
    ids = {}
    for r in rooms: ids.setdefault(r['id'], set()).add(r['f'])
    multi = [r for r in rooms if len(ids[r['id']]) > 1]
    fwd = {}; problems = []
    for r in multi:
        for d in (-1, 1):                     # d=+1：往下一层找；-1：往上一层找
            want = [q for q in multi if q['f'] == r['f'] + d and _rkind(q) == _rkind(r) and iou(fp(r), fp(q)) > 0.5]
            has = (r['f'] + d) in ids[r['id']]
            if has and len(want) != 1: problems.append('楼层 %d id=%s 往 %+d 层按坐标找到 %d 个对面' % (r['f'], r['id'], d, len(want)))
            if not has and want: problems.append('楼层 %d id=%s 往 %+d 层按坐标多配出 id=%s' % (r['f'], r['id'], d, want[0]['id']))
            for q in want:
                fwd[(r['f'], r['id'], d)] = (q['f'], q['id'])
                if q['id'] != r['id']: problems.append('坐标配对到了不同实体: %s vs %s' % (r['id'], q['id']))
    pairs = set()
    for (f, i, d), (f2, i2) in fwd.items():
        if fwd.get((f2, i2, -d)) != (f, i): problems.append('A→B 与 B→A 不一致: 楼层 %d id=%s ↔ 楼层 %d id=%s' % (f, i, f2, i2))
        pairs.add((max(f, f2), i, min(f, f2), i2) if f > f2 else (max(f, f2), i2, min(f, f2), i))
    return pairs, problems


class _Pred:
    """_search 的前驱表：内部按整数编号存，对外仍按 (i, j) 查"""
    __slots__ = ('P', 'W')
    def __init__(self, P, W): self.P = P; self.W = W
    def __contains__(self, t): return t[1] * self.W + t[0] in self.P
    def __getitem__(self, t): v = self.P[t[1] * self.W + t[0]]; return (v % self.W, v // self.W)

class Nav:
    """每层的连通分区标号。masks: 楼层下标 -> 地面掩膜(0/1)；doors: 楼层下标 -> [((x,z),(x,z))] 封堵墙线（世界坐标）；
    fps: 楼层下标 -> [(x0,x1,z0,z1)] 房间占地（用来并掉“整块落在一个房间里的孤岛”）"""
    def __init__(self, b, masks, doors, cell, fps=None):
        self.X0, self.Z1, self.cell = b[0], b[3], cell
        self.lab = {}; self.area = {}; self.merged = {}
        for f, m in masks.items():
            m = m.copy()
            for a, c in doors.get(f, ()): cv2.line(m, self._ij(*a), self._ij(*c), 0, 2)
            n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=4)
            area = {i: int(st[i, cv2.CC_STAT_AREA]) for i in range(1, n)}
            to = {i: i for i in area}
            # 房间内部的孤岛：贴图里的台阶 / 平台边（如 plateCRoom 的石台）会在掩膜上留一条缝，把一个房间切成两块，
            # 实际走得过去（20879 B3 的轨迹验证过）。规则：整块都落在**某一个房间占地**里的分区，并进同一房间里最大的另一块。
            # 被 PassageE 封墙切出去的那部分通常连着别的房间，不是孤岛，不会被并。
            for i in sorted(area, key=lambda i: area[i]):
                if area[i] < MIN_COMP: continue
                x0 = st[i, cv2.CC_STAT_LEFT]; y0 = st[i, cv2.CC_STAT_TOP]; x1 = x0 + st[i, cv2.CC_STAT_WIDTH]; y1 = y0 + st[i, cv2.CC_STAT_HEIGHT]
                for (rx0, rx1, rz0, rz1) in (fps or {}).get(f, ()):
                    a, bq = self._ij(rx0, rz1); c, d = self._ij(rx1, rz0)
                    if not (a - 1 <= x0 and x1 <= c + 2 and bq - 1 <= y0 and y1 <= d + 2): continue
                    sub = lab[max(0, bq):d + 1, max(0, a):c + 1]; ids, cnt = np.unique(sub[(sub > 0) & (sub != i)], return_counts=True)
                    ids = [(int(k), int(n_)) for k, n_ in zip(ids, cnt) if n_ >= MIN_COMP]
                    if ids:
                        to[i] = max(ids, key=lambda t: t[1])[0]; self.merged.setdefault(f, []).append(round(area[i] * cell * cell, 1))
                    break
            def root(i):
                while to[i] != i: i = to[i]
                return i
            tot = {}
            for i in area: tot[root(i)] = tot.get(root(i), 0) + area[i]
            keep = np.zeros(n, np.int32); k = 0; self.area[f] = {}
            for i in sorted(tot, key=lambda i: -tot[i]):                                # 按面积从大到小重新编号 1,2,3…
                if tot[i] < MIN_COMP: continue
                k += 1; keep[i] = k; self.area[f][k] = round(tot[i] * cell * cell, 1)
            for i in area:
                if to[i] != i: keep[i] = keep[root(i)]
            self.lab[f] = keep[lab]

    def _ij(self, x, z): return int((x - self.X0) / self.cell), int((self.Z1 - z) / self.cell)

    def path(self, f, x0, z0, x1, z1, limit=120000):
        """在 f 层的地面掩膜上找一条从 (x0,z0) 到 (x1,z1) 的路（世界坐标折线 [[x,z],…]，含两端）；这层没有掩膜返回 None。
        网格 = 掩膜 2×2 合并（约 1 m 一格），8 邻域 A*。格子代价：地面 1 + 贴墙惩罚（离墙越近越贵，路会走在过道中间）；
        非地面格也能走但很贵（×25）—— 掩膜上的细缝 / 端点不在地面上时不至于无路，真正隔开的地方代价高到会绕行。
        返回前做一遍视线化简（两点之间整段都在地面上就拉直），不然是一格一格的锯齿"""
        lab = self.lab.get(f)
        if lab is None:                   # 独立区域（博物馆…）不在主掩膜里：第一次问到时单独建一份（zone_src 由 set_layout_floors 给），建不出来返回 None
            if not hasattr(self, '_zone'): self._zone = {}
            if f not in self._zone:
                try: self._zone[f] = self.zone_src(f) if getattr(self, 'zone_src', None) else None
                except Exception as e: print('[path] 区域 %s 的地面掩膜建不出来: %r' % (f, e), flush=True); self._zone[f] = None
            z = self._zone[f]
            return z.path(f, x0, z0, x1, z1, limit) if z is not None and f in z.lab else None
        g = self._grid.get(f) if hasattr(self, '_grid') else None
        if g is None:
            if not hasattr(self, '_grid'): self._grid = {}
            m = (lab > 0).astype(np.uint8); wl = (getattr(self, 'walls', None) or {}).get(f)
            if wl is not None:            # 有墙体掩膜（秦陵：贴图整块不透明，墙只是另一种颜色）：0.5 m 一格，墙格不可走
                fl = (m & (wl[:m.shape[0], :m.shape[1]] == 0)).astype(np.uint8); step = 1
                d = cv2.distanceTransform(fl, cv2.DIST_L2, 3)
                cost = np.where(fl > 0, 1.0 + 2.5 / (d + 0.6), 25.0).astype(np.float32)
                cost[(m > 0) & (fl == 0)] = np.inf                       # 墙：不可走（端点附近除外，见下）
            else:
                h, w = m.shape; h2, w2 = (h + 1) // 2, (w + 1) // 2
                mm = np.zeros((h2 * 2, w2 * 2), np.uint8); mm[:h, :w] = m
                fl = mm.reshape(h2, 2, w2, 2).max(axis=(1, 3)); step = 2
                d = cv2.distanceTransform(fl, cv2.DIST_L2, 3)
                cost = np.where(fl > 0, 1.0 + 2.5 / (d + 0.6), 25.0).astype(np.float32)
            g = self._grid[f] = (fl, cost, step)
        fl, cost, step = g; H, W = fl.shape; c2 = self.cell * step
        if step == 1 and limit == 120000: limit = 500000
        ij = lambda x, z: (min(W - 1, max(0, int((x - self.X0) / c2))), min(H - 1, max(0, int((self.Z1 - z) / c2))))
        (si, sj), (ti, tj) = self._snap(cost, *ij(x0, z0)), self._snap(cost, *ij(x1, z1))
        if (si, sj) == (ti, tj): return [[x0, z0], [x1, z1]]
        P = self._search(cost, (si, sj), [(ti, tj)], limit, True)
        if (ti, tj) not in P: return None
        return self._trace(P, cost, step, (si, sj), (ti, tj), x0, z0, x1, z1)

    @staticmethod
    def _snap(cost, i, j, near=3, far=40):
        """端点陷在墙里（跨层房间的楼梯口取的是房间中心，那一层在碰撞体图上可能是挑空的）：near 格内有地面就不动（_search 会按 25 的代价穿过去），
        否则挪到 far 格内最近的地面格；再远就不管了（照旧，多半无路）"""
        H, W = cost.shape
        w = cost[max(0, j - near):j + near + 1, max(0, i - near):i + near + 1]
        if (w < 25).any(): return i, j
        j0, i0 = max(0, j - far), max(0, i - far); w = cost[j0:j + far + 1, i0:i + far + 1]
        js, is_ = np.nonzero(w < 25)
        if not len(js): return i, j
        k = int(np.argmin((js + j0 - j) ** 2 + (is_ + i0 - i) ** 2))
        return int(is_[k] + i0), int(js[k] + j0)

    def paths_from(self, f, x0, z0, targets, limit=900000):
        """同一个起点到多个终点：只搜一次（Dijkstra，终点全到了就停），比逐条 A* 快一个量级。-> 与 targets 等长的 [折线 或 None]。
        箭头多的大图（秦陵 20+ 条）逐条算要几秒，人一动又得全部重算，请求越积越多"""
        lab = self.lab.get(f)
        if not targets: return []
        if lab is None:                   # 独立区域：让 path() 把那份掩膜建出来，再整批交给它
            first = self.path(f, x0, z0, targets[0][0], targets[0][1]); z = getattr(self, '_zone', {}).get(f)
            return z.paths_from(f, x0, z0, targets, limit) if z is not None and f in z.lab else [first] + [None] * (len(targets) - 1)
        if not hasattr(self, '_grid') or f not in self._grid:
            self.path(f, x0, z0, targets[0][0], targets[0][1])              # 借它把这层的网格建出来
        fl, cost, step = self._grid[f]; H, W = fl.shape; c2 = self.cell * step
        ij = lambda x, z: (min(W - 1, max(0, int((x - self.X0) / c2))), min(H - 1, max(0, int((self.Z1 - z) / c2))))
        s0 = self._snap(cost, *ij(x0, z0)); ts = [self._snap(cost, *ij(x, z)) for x, z in targets]
        # 搜到“代价 > 最远目标直线距离的 4 倍 + 200”为止：走不到的目标（隔断的分区）不设上限会把整张网格连同场外都淹一遍（几十万格，十几秒）
        far = max(math.hypot(t[0] - s0[0], t[1] - s0[1]) for t in ts)
        P = self._search(cost, s0, ts, limit, False, 4.0 * far + 200)
        out = []; slow = 0
        for t, (x1, z1) in zip(ts, targets):
            if t == s0: out.append([[x0, z0], [x1, z1]])
            elif t in P: out.append(self._trace(P, cost, step, s0, t, x0, z0, x1, z1))
            elif slow < 2: slow += 1; out.append(self.path(f, x0, z0, x1, z1, 150000))      # 没搜到的：最多补两条定向搜索，其余当作无路
            else: out.append(None)
        return out

    def _search(self, cost, s0, ts, limit, astar, dmax=float('inf')):
        """-> 前驱表（按 (i, j) 查上一格）。astar = 单终点带启发；否则 Dijkstra 到 ts 全部定下来为止。
        内圈不碰 numpy：代价表摊平成 Python 列表（每张网格只转一次），格子用 j * W + i 的整数编号 —— 逐格取 numpy 标量 + 元组作键要慢 3 倍以上"""
        import heapq
        H, W = cost.shape; si, sj = s0; ti, tj = ts[0]
        INF = float('inf'); NEAR = 3      # 端点落在墙格里 / 贴着墙（宝箱靠墙放）：端点 NEAR 格以内的墙格按 25 算，不然起步就无路
        fc = getattr(self, '_flat', None)
        if fc is None: fc = self._flat = {}
        ent = fc.get(id(cost))
        if ent is None or ent[0] is not cost:
            if len(fc) > 64: fc.clear()
            ent = fc[id(cost)] = (cost, cost.ravel().tolist())
        cl = ent[1]; ov = {}
        for ei, ej in [s0] + list(ts):
            for b in range(max(0, ej - NEAR), min(H, ej + NEAR + 1)):
                for a in range(max(0, ei - NEAR), min(W, ei + NEAR + 1)):
                    if cl[b * W + a] == INF: ov[b * W + a] = 25.0
        us = sj * W + si
        D = {us: 0.0}; P = {}; pq = [(0.0, si, sj)]; n = 0; SQ = 1.41421356; left = {t[1] * W + t[0] for t in ts} - {us}
        hyp = math.hypot; pop = heapq.heappop; push = heapq.heappush; Dget = D.get; ovget = ov.get
        NB = ((1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1), (1, 1, SQ), (1, -1, SQ), (-1, 1, SQ), (-1, -1, SQ))
        while pq:
            fsc, i, j = pop(pq); n += 1
            if n > limit: break
            u = j * W + i; d0 = D[u]
            if astar:
                if i == ti and j == tj: break
                if fsc - hyp(ti - i, tj - j) > d0 + 1e-6: continue
            else:
                if fsc > d0 + 1e-6: continue
                if d0 > dmax: break
                if u in left:
                    left.discard(u)
                    if not left: break
            for di, dj, k in NB:
                a = i + di; b = j + dj
                if a < 0 or a >= W or b < 0 or b >= H: continue
                v = b * W + a; c = cl[v]
                if c == INF:
                    c = ovget(v, INF)
                    if c == INF: continue
                if di and dj and (cl[j * W + a] == INF or cl[b * W + i] == INF): continue       # 不从两堵墙的对角缝里钻
                nd = d0 + k * c
                if nd < Dget(v, 1e18):
                    D[v] = nd; P[v] = u; push(pq, (nd + (hyp(ti - a, tj - b) if astar else 0.0), a, b))
        return _Pred(P, W)

    def _trace(self, P, cost, step, s0, t, x0, z0, x1, z1):
        c2 = self.cell * step
        cells = [t]
        while cells[-1] != s0: cells.append(P[cells[-1]])
        cells.reverse()
        ent = getattr(self, '_flat', {}).get(id(cost)); W = cost.shape[1]      # 和 _search 共用摊平的代价表（逐格取 numpy 标量很慢）
        cl = ent[1] if ent is not None and ent[0] is cost else cost.ravel().tolist()
        thr = 2.2 if step == 2 else 3.2   # 视线化简：整段都在地面上、且不贴墙才拉直（0.5 m 格的门洞只有 3~4 格宽，阈值放宽到“不压墙”）
        def clear(a, b):
            ax, ay = a; dx = b[0] - ax; dy = b[1] - ay
            n_ = int(max(abs(dx), abs(dy))) * 2 + 1
            for t_ in range(0, n_ + 1, 6):       # 先稀疏地扫一遍：拉不直的线段（占绝大多数）在这里就被否掉；判定结果和逐点扫完全一样
                u = t_ / n_
                if cl[int(round(ay + dy * u)) * W + int(round(ax + dx * u))] > thr: return False
            for t_ in range(n_ + 1):
                u = t_ / n_
                if cl[int(round(ay + dy * u)) * W + int(round(ax + dx * u))] > thr: return False
            return True
        out = [cells[0]]; k = 0; far = 60 * (2 // step if step == 1 else 1)
        while k < len(cells) - 1:
            q = min(len(cells) - 1, k + far)
            while q > k + 1 and not clear(cells[k], cells[q]): q -= 1
            out.append(cells[q]); k = q
        k = 1                              # 贴墙走的一段拉不直，会留下一格一个点：同方向的连续点并掉（折线形状不变，只是点少）
        while k < len(out) - 1:
            (ax, ay), (bx, by), (cx, cy) = out[k - 1], out[k], out[k + 1]
            if (bx - ax) * (cy - by) == (by - ay) * (cx - bx) and (bx - ax) * (cx - bx) + (by - ay) * (cy - by) > 0: del out[k]
            else: k += 1
        w2 = lambda c: [round(self.X0 + (c[0] + 0.5) * c2, 1), round(self.Z1 - (c[1] + 0.5) * c2, 1)]
        return [[round(x0, 1), round(z0, 1)]] + [w2(c) for c in out[1:-1]] + [[round(x1, 1), round(z1, 1)]]

    def comp(self, f, x, z):
        """(f,x,z) 所在分区号；不在地面上就取 SNAP 格内最近的；找不到返回 None"""
        lab = self.lab.get(f)
        if lab is None: return None
        i, j = self._ij(x, z); h, w = lab.shape
        if 0 <= i < w and 0 <= j < h and lab[j, i]: return int(lab[j, i])
        i0, j0 = max(0, i - SNAP), max(0, j - SNAP)
        win = lab[j0:j + SNAP + 1, i0:i + SNAP + 1]
        if win.size == 0: return None
        js, is_ = np.nonzero(win)
        if not len(js): return None
        k = int(np.argmin((js + j0 - j) ** 2 + (is_ + i0 - i) ** 2))
        return int(win[js[k], is_[k]])


def door_lines(blockers, half, door_w):
    """封堵实体（basemap 的 door* 画法）-> 墙线端点（与 basemap.compose 里补的墙线同一位置）"""
    out = []
    for b in blockers:
        if not b['k'].startswith('door'): continue
        t = math.radians(b['yaw']); fx, fz = math.sin(t), math.cos(t); tx, tz = fz, -fx
        sh = 0.0 if 'w' in b else door_w / 2          # 登记了线宽的封墙（昆仑）线居中，与 basemap.compose 一致
        px, pz = b['x'] - fx * sh, b['z'] - fz * sh
        h = b.get('h', half)
        out.append(((px + tx * h, pz + tz * h), (px - tx * h, pz - tz * h)))
    return out
