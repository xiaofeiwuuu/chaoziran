"""战争迷雾 / 已探索区域（多层关卡用；每层一张独立的粗网格掩膜）。

模型（对照 logs/ingame_gushu_1.jpg 标定，见 README_v2.md“迷雾”一节）：
  玩家每移动 STEP 米揭示一次：以玩家为圆心、半径 R 米的圆 ∩ 本层地面，只取**与玩家脚下连通**的那一块
  （不会隔墙把没去过的相邻走廊点亮），再向外膨胀 1 格把墙线也带上。
  只有贴近楼面（|y − 楼层标高| ≤ Y_TOL）时才揭示：楼梯半空 / 夹层上的点不算这一层。
  room=True 时另外把玩家所在房间的整块占地揭示（游戏本身不这样，默认关）。

网格：CELL 米一格，原点 = 画幅左上角（X0, Z1），列 i -> x = X0 + i·CELL，行 j -> z = Z1 − j·CELL。
"""
import base64, math
import numpy as np, cv2

CELL = 0.5            # 米 / 格
PX = 2                # 生成地面掩膜时每格渲染几个像素（全是地面才算地面格）
R_DEFAULT = 10.0      # 揭示半径（米）
STEP = 1.0            # 移动超过这么多米才重新揭示一次
Y_TOL = 1.5           # 贴近楼面的容差（米）
SNAP = 3              # 玩家脚下不是地面格时，在这么多格内找最近的地面格当种子


def floor_mask(compose, rooms, blockers, b):
    """某层的地面掩膜（uint8 0/1，gh×gw）。compose = basemap.compose；b = (X0,X1,Z0,Z1)"""
    X0, X1, Z0, Z1 = b; k = PX / CELL
    gw, gh = int(math.ceil((X1 - X0) / CELL)), int(math.ceil((Z1 - Z0) / CELL))
    T = np.array([[k, 0, -X0 * k], [0, -k, Z1 * k], [0, 0, 1.]])
    bgr, al = compose(rooms, blockers, T, gw * PX, gh * PX)
    m = (al > 0.5).astype(np.uint8)                              # compose 返回的 alpha 已把封墙贴图盖掉的部分归零
    return cv2.erode(m, np.ones((PX, PX), np.uint8), anchor=(0, 0))[::PX, ::PX].copy()


def pack(m, rect=None):
    """掩膜（或其中一块 x,y,w,h）-> {'x','y','w','h','d'}；d = 按行打包的位图（每行补齐到整字节）的 base64"""
    if rect is None: rect = (0, 0, m.shape[1], m.shape[0])
    x, y, w, h = rect
    return {'x': int(x), 'y': int(y), 'w': int(w), 'h': int(h),
            'd': base64.b64encode(np.packbits(m[y:y + h, x:x + w] > 0, axis=1).tobytes()).decode()}


class Fog:
    def __init__(self, b, masks, room_fp=None, r=R_DEFAULT, room=False):
        """masks: 楼层下标 -> 地面掩膜；room_fp: 楼层下标 -> [(x0,x1,z0,z1)]（房间占地，room=True 时用）"""
        self.b = b; self.X0, self.Z1 = b[0], b[3]
        self.floor = masks; self.room_fp = room_fp or {}; self.r = float(r); self.room = room
        any_m = next(iter(masks.values())); self.gh, self.gw = any_m.shape
        self.total = {f: int(m.sum()) for f, m in masks.items()}
        self.clear()

    def clear(self):
        self.seen = {f: np.zeros((self.gh, self.gw), np.uint8) for f in self.floor}
        self.dirty = {}; self.last = None; self.rooms_in = set()

    def info(self): return {'cell': CELL, 'gw': self.gw, 'gh': self.gh, 'r': self.r, 'room': self.room}
    def cell(self, x, z): return int((x - self.X0) / CELL), int((self.Z1 - z) / CELL)

    def _mark(self, f, x0, y0, sub):
        s = self.seen[f][y0:y0 + sub.shape[0], x0:x0 + sub.shape[1]]
        if not (sub & ~s & 1).any(): return False
        s |= sub
        d = self.dirty.get(f); r = (x0, y0, x0 + sub.shape[1], y0 + sub.shape[0])
        self.dirty[f] = r if d is None else (min(d[0], r[0]), min(d[1], r[1]), max(d[2], r[2]), max(d[3], r[3]))
        return True

    def reveal(self, f, x, y, z, fy):
        """玩家到了 (x,y,z)，所在楼层 f（标高 fy）。有新揭示返回 True"""
        m = self.floor.get(f)
        if m is None or abs(y - fy) > Y_TOL: self.last = None; return False
        if self.last and self.last[0] == f and (x - self.last[1]) ** 2 + (z - self.last[2]) ** 2 < STEP * STEP: return False
        self.last = (f, x, z)
        ci, cj = self.cell(x, z); n = int(math.ceil(self.r / CELL)) + 1
        x0, y0, x1, y1 = max(0, ci - n), max(0, cj - n), min(self.gw, ci + n + 1), min(self.gh, cj + n + 1)
        if x1 <= x0 or y1 <= y0: return False
        win = m[y0:y1, x0:x1].copy(); disk = np.zeros_like(win)
        cv2.circle(disk, (ci - x0, cj - y0), int(round(self.r / CELL)), 1, -1); win &= disk
        si, sj = ci - x0, cj - y0
        if not (0 <= si < win.shape[1] and 0 <= sj < win.shape[0] and win[sj, si]):    # 脚下不是地面格：就近找
            js, is_ = np.nonzero(win[max(0, sj - SNAP):sj + SNAP + 1, max(0, si - SNAP):si + SNAP + 1])
            if not len(js): return False
            js += max(0, sj - SNAP); is_ += max(0, si - SNAP)
            k = int(np.argmin((js - sj) ** 2 + (is_ - si) ** 2)); si, sj = int(is_[k]), int(js[k])
        ff = np.zeros((win.shape[0] + 2, win.shape[1] + 2), np.uint8)
        cv2.floodFill(win, ff, (si, sj), 2, flags=4)
        comp = cv2.dilate((win == 2).astype(np.uint8), np.ones((3, 3), np.uint8))
        ch = self._mark(f, x0, y0, comp)
        if self.room:                                   # 可选：所在房间整间揭示
            for k, (rx0, rx1, rz0, rz1) in enumerate(self.room_fp.get(f, ())):
                if (f, k) in self.rooms_in or not (rx0 <= x <= rx1 and rz0 <= z <= rz1): continue
                self.rooms_in.add((f, k))
                a, bq = self.cell(rx0, rz1); c, d = self.cell(rx1, rz0)
                a, bq, c, d = max(0, a), max(0, bq), min(self.gw, c + 1), min(self.gh, d + 1)
                ch |= self._mark(f, a, bq, cv2.dilate(m[bq:d, a:c], np.ones((3, 3), np.uint8)))
        return ch

    def pct(self, f):
        t = self.total.get(f) or 0
        return round(100.0 * int((self.seen[f] & self.floor[f]).sum()) / t, 1) if t else 0.0

    def patches(self):
        """取走自上次以来变化的矩形（每层一块，内容是该矩形的当前状态，不是增量）"""
        out = []
        for f, (x0, y0, x1, y1) in self.dirty.items():
            p = pack(self.seen[f], (x0, y0, x1 - x0, y1 - y0)); p['f'] = f; p['pct'] = self.pct(f); out.append(p)
        self.dirty = {}
        return out

    def snapshot(self):
        """全量（新连接用）：每层只发已探索部分的包围盒"""
        out = []
        for f, s in self.seen.items():
            ys, xs = np.nonzero(s)
            if not len(ys): continue
            p = pack(s, (xs.min(), ys.min(), xs.max() - xs.min() + 1, ys.max() - ys.min() + 1)); p['f'] = f; p['pct'] = self.pct(f)
            out.append(p)
        return out
