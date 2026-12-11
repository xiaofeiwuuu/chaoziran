"""多层关卡（古蜀遗迹等，布局包里没有 CPHMHCPHKIN 门连接表）的房间 / 楼层判定。

全部按数据推，不写死层数：
  * 房间实体 = EHDOEHGAENH==40 且 prefab 在自动房间表里（roomdb：UGC2PrefabConfig 里 f12==40 且填了小地图贴图 f27，不看贴图前缀）
  * f27 有多张贴图的房间（PassageF→F1/F2，HoleRoom→1/2）跨多层：它占的标高 =
    自己的 y ∪ 自己的门位实体（EHDOEHGAENH==100、prefab 名以房间名开头、落在占地内）的 y，
    从低到高依次对应 f27 的第 1、2… 张贴图（第 1 张 = 最低层）
    门位只标出一层时（另一层没有封堵实体），按“实体标高是第几层”(锚点) + 层高补出其余层（见 ANCHOR）
  * 楼层 = 所有房间标高按 y 聚类（相邻差 > GAP 米就分层）
  * 地面层 = 出生点等实体比最高的房间层还高 GROUND_ABOVE 米以上时存在（没有房间，只有标记）
"""
import os, math
import numpy as np
import roomdb as RD

GAP = 3.0                 # 房间标高相差超过这个值就算不同楼层（实测层高 8.12m）
GROUND_ABOVE = 30.0       # 比最高房间层高出这么多的实体算“地面”
HYST = 0.8                # 玩家换层迟滞（米）：站在楼梯中点附近不来回跳
BELOW_MAX = 20.0          # 比最低层还低这么多（掉落 / 过场，实测 y≈-200）不算任何一层
K_ROOM, K_SLOT = 40, 100
PID_SPAWN = 10017
LAYER_H = 8.125           # 层高（米）：布局里只有一层房间、量不出层高时用（实测 -183.75/-191.88/-200/-208.13）
# 跨层房间的实体标高是它的第几层（0 = 最低层，-1 = 最高层）。只在“门位判不出、本局也没有同 prefab 可参考”时用。
# 依据：5 局布局里门位齐全的 PassageF 共 6 个，实体标高全在上层；HoleRoom 2 个，全在下层。
ANCHOR = {'DG_PassageF': -1, 'DG_HoleRoom': 0}
TILE_PX = 248.0           # 贴图 248px = 1 格（仅用于 CELLS 里没登记的新房型）


def _first(e, k, d=None):
    v = e.get(k)
    return v[0] if v else d


def room_prefabs(cfg_records=None):
    """prefab id -> {'name': 'DG_PassageF', 'tiles': ['PassageF1', 'PassageF2']}。现在直接取自动房间表（参数留着只为兼容旧调用）"""
    return RD.room_prefabs()


def cells_of(tile, cells, root=None):
    """占地格数：-> (cw, ch, 是否推测)。全部由 roomdb 按贴图尺寸推；“推测” = 不是家族单位像素的整数倍（压缩过 / 小数格 / 占位块）"""
    if tile not in cells:
        RD.image(tile)                                # 没登记过：读贴图（缺的话自动导出 / 占位块）顺便登记占地
        if tile not in cells: return None
    inf = RD.INFO.get(tile) or {}
    return cells[tile][0], cells[tile][1], not inf.get('exact', True) and inf.get('src') != 'override'


def footprint(x, z, yaw, w, d, off=(0.0, 0.0)):
    """房间占地（世界 xz 的轴对齐包围盒）。本地 [ox,ox+w]x[oz,oz+d]，绕轴心按 Unity yaw 顺时针转"""
    t = math.radians(yaw); c, s = math.cos(t), math.sin(t)
    pts = [(x + lx * c + lz * s, z - lx * s + lz * c)
           for lx in (off[0], off[0] + w) for lz in (off[1], off[1] + d)]
    xs, zs = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), max(xs), min(zs), max(zs)


def cluster(ys, gap=GAP):
    """一维聚类：排序后相邻差 > gap 就断开。返回各簇中位数（从高到低）"""
    ys = sorted(ys, reverse=True); out = []; cur = []
    for y in ys:
        if cur and cur[-1] - y > gap: out.append(cur); cur = []
        cur.append(y)
    if cur: out.append(cur)
    return [float(np.median(c)) for c in out]


def extract(msg, prefabs, names, cells, v3, is_placeholder, root, cell_m, off=None, zoner=None):
    """-> (rooms, floors, info)
    rooms : [{'id','name'(贴图名),'x','z','yaw','y','f'(楼层下标)}]   一个跨层房间在每层各出一条
    floors: [{'i','y','label','rooms','ground'}]  按 y 从高到低
    """
    off = off or {}
    ents = msg.get('KMMNMELFDOI', [])
    raw = []; slots = []; high = []; guessed = set(); skipped = {}; unknown = {}; unresolved = {}
    for e in ents:
        pid = _first(e, 'PBNJGHJGPLN', 0); kind = _first(e, 'EHDOEHGAENH', 0)
        x, y, z = v3(e.get('HOCJJPLIFDP'))
        if is_placeholder(x, z): continue
        if kind == K_ROOM and pid in prefabs:
            raw.append((e, pid, x, y, z))
        elif kind == K_ROOM:                       # 房间类实体，但配置表里没填小地图贴图：画不了，记下来报警（不再静默跳过）
            n = '%s(%s)' % (names.get(pid, '?'), pid); unknown[n] = unknown.get(n, 0) + 1
        elif kind == K_SLOT:
            slots.append((names.get(pid, ''), x, y, z))
    if not raw: return [], [], {'guessed': [], 'skipped': {}, 'unknown': unknown, 'unresolved': {}, 'placeholder': []}
    RD.ensure_tiles({t for _, pid, _, _, _ in raw for t in prefabs[pid]['tiles']})   # 缺的贴图先试着从 bundle 导出
    # 层高：房间实体标高聚类后的相邻差（取最小）；只有一层时用实测值
    ry = cluster([y for _, _, _, y, _ in raw])
    layer_h = min([a - b for a, b in zip(ry, ry[1:])] or [LAYER_H])
    rooms = []; multi = []; anchor = {}; pits = []
    for e, pid, x, y, z in raw:
        pf = prefabs[pid]; yaw = v3(e.get('IKDJIBBHJEA'))[1]; eid = _first(e, 'GBKPIAPPCME')
        gl = RD.geom_levels(pf['name'], pf.get('family'), pf['tiles'])
        if gl:                                     # 该家族有几何配置（昆仑秘境）：每层画哪张贴图照配置 / 家族默认，不看门位实体
            for dy, t in gl:
                if not RD.has(t): skipped[pf['name']] = skipped.get(pf['name'], 0) + 1
                c = cells_of(t, cells, root)
                if c and c[2]: guessed.add(t)
                rooms.append({'id': eid, 'name': t, 'x': x, 'z': z, 'yaw': yaw, 'y': round(y + dy, 2), 'pf': pf['name']})
            g = ((RD.GEOM.get(pf.get('family')) or {}).get('prefabs') or {}).get(pf['name']) or {}
            if g.get('pit') and g.get('size'):     # 凹地（虫谷湖泊房的湖底）：占地范围内比楼面低 pit 米以内仍算本层，不按标高判成下一层
                pits.append((eid, footprint(x, z, yaw, g['size'][0], g['size'][1], tuple(g.get('off', (0.0, 0.0)))), y, float(g['pit'])))
            continue
        tiles = [t for t in pf['tiles'] if RD.has(t)]
        if not tiles:                              # 一张贴图都没有：用第 1 张的名字画占位块（至少能看到房间在哪），并记进 skipped
            skipped[pf['name']] = skipped.get(pf['name'], 0) + 1; tiles = pf['tiles'][:1]
        for t in tiles:
            c = cells_of(t, cells, root)
            if c and c[2]: guessed.add(t)
        levels = [y]
        if len(tiles) > 1:
            cw, ch = cells[tiles[0]]
            x0, x1, z0, z1 = footprint(x, z, yaw, cw * cell_m, ch * cell_m, off.get(tiles[0], (0.0, 0.0)))
            own = [sy for n, sx, sy, sz in slots
                   if n.startswith(pf['name']) and x0 - .6 <= sx <= x1 + .6 and z0 - .6 <= sz <= z1 + .6]
            levels = sorted(cluster([y] + own))
            if len(levels) == len(tiles):          # 门位把每一层都标出来了：顺便记下“实体标高是第几层”（同 prefab 的其它实体判不出时用）
                anchor.setdefault(pf['name'], min(range(len(levels)), key=lambda i: abs(levels[i] - y)))
            else:
                levels = None                      # 门位只落在一层（另一层的门全开着，没有封堵实体）：下面按锚点补
        multi.append((eid, tiles, x, z, yaw, y, levels, pf['name']))
    for eid, tiles, x, z, yaw, y, levels, pname in multi:
        if levels is None:
            # 跨层房间的门位不全 —— 之前的做法是“只在自己的标高画第 1 张”，结果：
            #   PassageF（实体标高 = 上层）下层那张带木栈楼梯的 PassageF1 被画到了上层，真正该有它的下层缺一块、上层的 PassageF2 也没了。
            # 现在：实体标高在各层里的位置（锚点）取本局同 prefab 已判出的，没有就查 ANCHOR，然后按层高往上 / 往下排。
            a = anchor.get(pname, ANCHOR.get(pname))
            if a is None:
                # 新的跨层房型（门位标不全、也没登记锚点）：默认“实体标高 = 最低一层，其余贴图按层高往上排”，并报警。
                # 依据：精绝古城 40248 这局的 ManorStartRoom / LibraryTile 按这个默认摆，玩家轨迹正好落在上层那张贴图里；地宫的 HoleRoom 也是这样。
                unresolved[pname] = unresolved.get(pname, 0) + 1; a = 0
            a = a % len(tiles); levels = [y + (i - a) * layer_h for i in range(len(tiles))]
        # f27 的贴图顺序是从低到高（第 1 张 = 最低一层）。用玩家轨迹验证过：
        # PassageF1 的楼梯口 / HoleRoom2 的窄走道分别与 -108 / -92 层的轨迹重合，反过来则有 26% 的点落在贴图空白处
        for t, ly in zip(tiles, sorted(levels)):
            rooms.append({'id': eid, 'name': t, 'x': x, 'z': z, 'yaw': yaw, 'y': round(ly, 2)})
    # 独立区域（云南虫谷的天宫 / 悬魂梯）：离主体很远、或配置里点名的房间不进楼层聚类，各自单独成“层”，排在普通楼层后面
    zones = (zoner(rooms) if zoner else None) or []
    zid = {i: k for k, zn in enumerate(zones) for i in zn['ids']}
    main = [r for r in rooms if r['id'] not in zid]
    if not main: zones = []; zid = {}; main = rooms
    fy = cluster([r['y'] for r in main])
    for r in main:
        r['f'] = min(range(len(fy)), key=lambda i: abs(fy[i] - r['y']))
    floors = [{'y': round(y, 2), 'rooms': sum(1 for r in main if r['f'] == i), 'ground': False} for i, y in enumerate(fy)]
    # 地面层：出生点（没有就用全部实体）明显高于最高的房间层
    top = fy[0]
    for e in ents:
        x, y, z = v3(e.get('HOCJJPLIFDP'))
        if not is_placeholder(x, z) and y > top + GROUND_ABOVE: high.append((_first(e, 'PBNJGHJGPLN', 0), y))
    if high:
        sp = [y for p, y in high if p == PID_SPAWN] or [y for p, y in high]
        floors.insert(0, {'y': round(float(np.median(sp)), 2), 'rooms': 0, 'ground': True})
        for r in main: r['f'] += 1
    for k, zn in enumerate(zones):
        rs = [r for r in rooms if zid.get(r['id']) == k]
        for r in rs: r['f'] = len(floors)
        floors.append({'y': round(float(np.median([r['y'] for r in rs])), 2), 'rooms': len(rs), 'ground': False, 'zone': True,
                       'label': zn['label'], 'box': [round(v, 2) for v in zn['box']], 'yr': zn.get('yr'), 'note': zn.get('note', '')})
        for k2 in ('ov', 'sketch'):                 # 家族配置给这个区域加的：放进总览 / 示意框
            if zn.get(k2): floors[-1][k2] = zn[k2]
    fof = {r['id']: r['f'] for r in rooms if 'f' in r}
    for eid, (x0, x1, z0, z1), y, dep in pits:
        if eid in fof: floors[fof[eid]].setdefault('pits', []).append([round(v, 2) for v in (x0, x1, z0, z1, y - dep, y + 1.0)])
    b = 0
    for i, f in enumerate(floors):
        f['i'] = i
        if f.get('zone'): continue
        if f['ground']: f['label'] = '地面'
        else: b += 1; f['label'] = 'B%d' % b
    return rooms, floors, {'guessed': sorted(guessed), 'skipped': skipped, 'unknown': unknown, 'unresolved': unresolved,
                           'placeholder': sorted({r['name'] for r in rooms} & RD.PLACEHOLDER)}


def floor_of(floors, y, cur=None):
    """y -> 楼层下标。相邻两层以中点为界；cur 给定时带迟滞（越过中点 HYST 米才换层）。
    比最低层还低 BELOW_MAX 米以上返回 cur（过场 / 掉落，不换层）。"""
    if not floors: return None
    n = len(floors)
    while n and floors[n - 1].get('zone'): n -= 1       # 独立区域排在最后，不参与按标高判层
    if not n: return cur
    if y < floors[n - 1]['y'] - BELOW_MAX: return cur
    if cur is not None and 0 <= cur < n:
        hi = (floors[cur - 1]['y'] + floors[cur]['y']) / 2 + HYST if cur > 0 else float('inf')
        lo = (floors[cur]['y'] + floors[cur + 1]['y']) / 2 - HYST if cur < n - 1 else float('-inf')
        if lo <= y <= hi: return cur
    for i in range(n - 1):
        if y > (floors[i]['y'] + floors[i + 1]['y']) / 2: return i
    return n - 1


def floor_at(floors, x, y, z, cur=None):
    """(x,y,z) -> 楼层下标。先看独立区域（xz 落在它的范围内、标高在它的区间里），否则按标高（floor_of）。"""
    if not floors: return None
    for f in floors:
        if not f.get('zone'): continue
        x0, x1, z0, z1 = f['box']; yr = f.get('yr')
        if x0 <= x <= x1 and z0 <= z <= z1 and (not yr or yr[0] <= y <= yr[1]): return f['i']
    for f in floors:
        for x0, x1, z0, z1, y0, y1 in f.get('pits', ()):
            if x0 <= x <= x1 and z0 <= z <= z1 and y0 <= y <= y1: return f['i']
    if cur is not None and 0 <= cur < len(floors) and floors[cur].get('zone'): cur = None
    return floor_of(floors, y, cur)
