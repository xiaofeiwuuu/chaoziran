"""自动房间表：全部从 cfg/config__UGC2PrefabConfig.bin 推，不再手工维护 prefab 表。

  prefab id -> 名字(f2) / 类型(f12) / 小地图贴图名列表(f27)
  房间 prefab   = f12 == 40 且 f27 至少有一张贴图（ui_img_Room_* / ui_img_QS_* … 都算，不看前缀）
  贴图键 (key)  = 贴图名去掉 'ui_img_Room_' 前缀（老房型的键保持 'Main' / 'PassageA' …，底图缓存键不变）；
                  别的前缀（ui_img_QS_*）用全名
  占地格数      = 贴图像素 / 248 四舍五入（248px = 1 格 = 12.35m）；不是整数倍的记进 INEXACT（报告里列出，需要真实布局核对）
  OVERRIDE      = 极少数“贴图尺寸推不出来”的例外（目前只有 PassageE 的两张封墙叠加贴图，见 basemap.py）

缺贴图：ensure_tiles() 从本地 bundle 自动导出到 maps/room_tiles/（先查 maps/tex_index.json，没有就扫 icon_*map* 几个包）；
        本地 bundle 里也没有的（游戏按需下载，还没下到手机上）会明确打印出来，不再静默跳过。

命令行:
  .venv/bin/python work/live/roomdb.py            # 覆盖率报告
  .venv/bin/python work/live/roomdb.py --export   # 把表里所有缺的贴图都试着导出一遍（只看本地 bundle）
  .venv/bin/python work/live/roomdb.py --fetch    # 本地没有的 bundle 按资源清单从游戏 CDN 下到 work/bundles_extra/ 再导出（会联网）
  .venv/bin/python work/live/roomdb.py --json     # 写 maps/room_table.json
"""
import os, re, sys, json, struct, glob

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
TILES = ROOT + '/maps/room_tiles'
TEX_INDEX = ROOT + '/maps/tex_index.json'
TILE_PX = 248.0
K_ROOM, K_ANCHOR = 40, 14
PFX = 'ui_img_Room_'

# 家族前缀（房间 prefab 的资源名 f5 / 名字 f2 的前缀）-> 地图。DG 两张图共用，按是否多层再分（见 guess_map）
FAMILY_MAP = {'UN': '精绝古城', 'TS': '昆仑秘境', 'YN': '云南虫谷', 'QS': '秦陵龙宫', 'PVP': 'PVP', 'DG': '蜀道入口 / 古蜀遗迹'}
MAP_WORDS = ('精绝古城', '昆仑秘境', '云南虫谷', '虫谷', '秦陵龙宫', '古蜀遗迹', '蜀道')


# ---------------------------------------------------------------- 配置表解析（与 live_map_v2 同一格式；这里自带一份，独立脚本也能用）
def _rv(b, i):
    r = 0; s = 0
    while True:
        x = b[i]; i += 1; r |= (x & 0x7f) << s; s += 7
        if not x & 0x80: return r, i


def _pb(b):
    out = {}; i = 0; n = len(b)
    try:
        while i < n:
            key, i = _rv(b, i); f, w = key >> 3, key & 7
            if w == 0: v, i = _rv(b, i)
            elif w == 5: v = struct.unpack('<f', b[i:i + 4])[0]; i += 4
            elif w == 1: v = b[i:i + 8]; i += 8
            elif w == 2:
                ln, i = _rv(b, i); v = b[i:i + ln]; i += ln
                try: v = v.decode('utf8')
                except Exception: pass
            else: break
            out.setdefault(f, []).append(v)
    except (IndexError, struct.error):
        pass
    return out


def cfg_records(name):
    path = ROOT + '/cfg/config__%s.bin' % name
    if not os.path.exists(path): return []
    b = open(path, 'rb').read(); i = 0; out = []
    while i + 3 <= len(b):
        ln = int.from_bytes(b[i:i + 3], 'big'); i += 3
        out.append(_pb(b[i:i + ln])); i += ln
    return out


# ---------------------------------------------------------------- 贴图键 / 文件
def key_of(tex): return tex[len(PFX):] if tex.startswith(PFX) else tex
def tex_of(key): return key if key.startswith('ui_') else PFX + key
def _fn(tex): return re.sub(r'[^A-Za-z0-9_.-]+', '_', tex)[:120] + '.png'      # 与 export_roommaps.py 的文件名规则一致
def path(key): return '%s/%s' % (TILES, _fn(tex_of(key)))
def has(key): return os.path.exists(path(key))


def _png_size(p):
    """只读 PNG 头（不解码）：(w, h)"""
    with open(p, 'rb') as f: h = f.read(24)
    if h[:8] != b'\x89PNG\r\n\x1a\n': return None
    return struct.unpack('>II', h[16:24])


# ---------------------------------------------------------------- 表
PREFAB = {}       # 所有 prefab: id -> {'name','kind','tex':[贴图全名…],'res'}
ROOMS = {}        # 房间 prefab: id -> {'name','tiles':[key…],'family'}
CELLS = {}        # key -> (cw, ch)
INFO = {}         # key -> {'px':(w,h),'cells':(cw,ch),'exact':bool,'src':'auto'|'override'}
INEXACT = {}      # key -> (w/248, h/248)：不是整数倍的
OVERRIDE = {}     # key -> (cw, ch)：手工例外（basemap 注册）
_warned = set()
_on_refresh = []  # 占地重算后的回调（basemap 用来清贴图缓存）
PLACEHOLDER = set()   # 本地没有贴图、用占位块画的键


def adopt(cells_dict):
    """把占地表换成外面的 dict 对象（basemap 传 core.CELLS：老代码 from core import CELLS 拿到的就是同一个对象）。
    外面已有的手写条目留作兜底；自动表里有的以自动表为准，两者不一致会打印出来。"""
    global CELLS
    load()
    for k, v in CELLS.items():
        if k in cells_dict and tuple(cells_dict[k]) != tuple(v) and k not in OVERRIDE:
            warn_once('cells', '占地自动表与手写表不一致 %s: 手写 %s / 自动 %s（用自动）' % (k, cells_dict[k], v))
        cells_dict[k] = v
    CELLS = cells_dict


CROP = {}        # 贴图键 -> (x0, y0, x1, y1) 像素；basemap 按几何配置填
def image(key):
    """贴图（BGRA uint8）。本地没有 -> 先试着从 bundle 导出；还没有 -> 248px 的占位块（半透明灰底 + 边框 + 问号），并登记进 PLACEHOLDER"""
    import cv2, numpy as np
    if not has(key): ensure_tiles([key])
    im = cv2.imread(path(key), cv2.IMREAD_UNCHANGED) if has(key) else None
    if im is None:
        PLACEHOLDER.add(key); n = int(TILE_PX)
        im = np.zeros((n, n, 4), np.uint8); im[:] = (70, 60, 55, 170)
        cv2.rectangle(im, (3, 3), (n - 4, n - 4), (60, 170, 240, 255), 3)
        cv2.putText(im, '?', (n // 2 - 28, n // 2 + 30), cv2.FONT_HERSHEY_SIMPLEX, 3.0, (60, 170, 240, 255), 6, cv2.LINE_AA)
        CELLS.setdefault(key, (1, 1)); INFO.setdefault(key, {'px': (n, n), 'cells': (1, 1), 'how': 'placeholder', 'exact': False, 'src': 'placeholder'})
        warn_once('ph', '贴图 %s 本地没有（bundle 里也没有）：用 1 格占位块画，位置 = 房间轴心，大小不可信' % tex_of(key))
        return im
    if im.ndim == 2: im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGRA)
    elif im.shape[2] == 3: im = cv2.cvtColor(im, cv2.COLOR_BGR2BGRA)
    if key not in CELLS: _cell(key)
    c = CROP.get(key)                # 几何配置的 crop：只用贴图里有内容的那一块（秦陵终点房传送厅：1024x512 的左半全透明）
    if c: im = im[c[1]:c[3], c[0]:c[2]]
    return im


def _family(name, res):
    for s in (res, name):
        m = re.match(r'^([A-Z]{2,3})_', s or '')
        if m: return m.group(1)
    return ''


def _first(r, k, d=None):
    v = r.get(k)
    return v[0] if v else d


def load(force=False):
    if PREFAB and not force: return
    PREFAB.clear(); ROOMS.clear()
    for r in cfg_records('UGC2PrefabConfig'):
        i = _first(r, 1); n = _first(r, 2, '')
        if not isinstance(i, int): continue
        if not isinstance(n, str): n = ''
        tex = [s for s in r.get(27, []) if isinstance(s, str) and s]
        res = _first(r, 5, ''); res = res if isinstance(res, str) else ''
        PREFAB[i] = {'name': n, 'kind': _first(r, 12), 'tex': tex, 'res': res}
        if PREFAB[i]['kind'] == K_ROOM:
            tiles = []
            for t in tex:                                   # 去重但保持顺序（表里有 ['X','X'] / ['A','B','','B'] 这种）
                k = key_of(t)
                if k not in tiles: tiles.append(k)
            ROOMS[i] = {'name': n, 'tiles': tiles, 'family': _family(n, res)}
    # 配置表没填小地图贴图(f27)的房间 prefab（云南虫谷 YN_LongStairMapPre_Map）：家族几何配置里写了 tiles 的照它补上
    by_name = {pf['name']: pf for pf in ROOMS.values()}
    for fam, d in load_geom().items():
        for pname, g in d.get('prefabs', {}).items():
            pf = by_name.get(pname)
            if pf is not None and not pf['tiles'] and g.get('tiles'):
                pf['tiles'] = list(g['tiles']); pf['family'] = pf['family'] or fam
    refresh_cells()


UNIT = {}         # 家族 -> 贴图里 1 格是多少像素（自动推：DG 248 / QS 240 / YN 280 / TS 200 …）
PITCH = {}        # 家族 -> 1 格多少米。默认 = 单位像素 / PX_PER_M（见 pitch()）；set_pitch 可按真实布局覆盖
PX_PER_M = 20.0   # 小地图贴图统一是 20 像素/米：地宫 248px = 12.35m(20.08)，精绝 240px = 12.00m（40248 这局房间轴心全在 12m 网格上）
CELL_M = 12.35    # 地宫(DG) 1 格 = 12.35m = 248px（已对截图验证）
FIT, CLAMP = 0.04, (512, 1024)
_fam_of = {}      # key -> 家族


def _derive_units():
    """每个家族的“1 格像素数”：在 180..300 里找一个 u，让该家族最多的贴图边长是 u 的整数倍（被压到 512/1024 的边不算）"""
    dims = {}
    for pf in ROOMS.values():
        for k in pf['tiles']:
            _fam_of.setdefault(k, pf['family'])
            if not has(k): continue
            sz = _png_size(path(k))
            if sz: dims.setdefault(pf['family'], set()).add((k, sz))
    for fam, ds in dims.items():
        ok = lambda d, u, tol: d not in CLAMP and round(d / u) >= 1 and abs(d / u - round(d / u)) < tol * round(d / u)
        best = (0, 0, 0.0, 248)                                      # (严格对得上的边数, 宽松对得上的边数, -总相对误差, u)
        for u in range(180, 301, 4):
            hit = [abs(d / u - round(d / u)) / round(d / u) for _, sz in ds for d in sz if ok(d, u, FIT)]
            best = max(best, (sum(1 for _, sz in ds for d in sz if ok(d, u, 0.012)), len(hit), -round(sum(hit), 4), u))
        best = best[1:]
        tot = sum(1 for _, sz in ds for d in sz if d not in CLAMP)
        UNIT[fam] = best[2] if best[0] * 2 > tot else 248            # 少于一半的边对得上就不信，退回 248
    UNIT['DG'] = 248


def refresh_cells():
    """按 maps/room_tiles 里现有的贴图重算占地（导出了新贴图后再调一次）"""
    _derive_units()
    for pf in ROOMS.values():
        for k in pf['tiles']:
            if k not in OVERRIDE: CELLS.pop(k, None); INFO.pop(k, None); INEXACT.pop(k, None)
            _cell(k)
    for fn in _on_refresh: fn()
    for k, c in OVERRIDE.items():
        CELLS[k] = c; INFO.setdefault(k, {})['cells'] = c; INFO[k]['src'] = 'override'; INEXACT.pop(k, None)


def _cell(key):
    """占地（单位：地宫格 = 12.35m；可以是小数）。三种情况：
      exact : 宽高都是家族单位像素 u 的整数倍（±4%）             -> 整数格
      scaled: 有一边正好是 512/1024（导出时被压缩过，如 Nuclear 341x512）-> 按宽高比找最小的整数格 (cw,ch)，且 cw*u 不小于现有像素
      frac  : 都不是                                              -> 小数格 = 像素 / u
    后两种记进 INEXACT（报告里列出，等真实布局核对）。家族的“1 格多少米”默认 12.35，可用 set_pitch 改。"""
    if key in OVERRIDE or key in CELLS: return CELLS.get(key)
    p = path(key)
    if not os.path.exists(p): return None
    sz = _png_size(p)
    if not sz: return None
    w, h = sz; fam = _fam_of.get(key, ''); u = float(UNIT.get(fam, 248)); fw, fh = w / u, h / u
    rw, rh = max(1, round(fw)), max(1, round(fh))
    if abs(fw - rw) < FIT * rw and abs(fh - rh) < FIT * rh: c, how = (rw, rh), 'exact'
    else:
        c, how = (round(fw, 3), round(fh, 3)), 'frac'
        if w in CLAMP or h in CLAMP:
            for n in range(2, 60):                                   # 按 cw+ch 从小到大找
                hit = [(a, n - a) for a in range(1, n) if abs(a / (n - a) - w / h) < 0.012 * (w / h)
                       and a * u >= w * (1 - FIT) and (n - a) * u >= h * (1 - FIT)]
                if hit: c, how = hit[0], 'scaled'; break
    k = pitch(fam) / CELL_M
    cc = c if k == 1 else (round(c[0] * k, 3), round(c[1] * k, 3))
    CELLS[key] = cc; INFO[key] = {'px': (w, h), 'cells': cc, 'grid': c, 'how': how, 'unit': int(u), 'family': fam, 'exact': how == 'exact', 'src': 'auto'}
    if how != 'exact': INEXACT[key] = (round(fw, 2), round(fh, 2))
    return cc


def pitch(family):
    """某个家族 1 格的米数：地宫 12.35（实测）；别的家族 = 单位像素 / 20（精绝 240px -> 12m 已用真实布局验证；云南 280px -> 14m、
    昆仑 ≈200px -> 10m、秦陵 240px -> 12m 是按同一比例推的，还没有真实布局核对）"""
    if family in PITCH: return PITCH[family]
    if family in ('DG', '', None) or UNIT.get(family, 248) == 248: return CELL_M
    return UNIT[family] / PX_PER_M


def set_pitch(family, metres):
    """某个家族 1 格的米数（用真实布局标定出来后调用）；该家族所有贴图的占地跟着缩放"""
    load()
    if abs(pitch(family) - metres) < 1e-6: return
    PITCH[family] = metres; refresh_cells()


def describe(keys):
    """一批贴图键里“占地靠推测”的那些：-> {key: 'scaled (2,3)' …}（布局摘要 / 日志用）"""
    return {k: '%s %s' % (INFO[k].get('how'), tuple(INFO[k].get('grid') or INFO[k]['cells'])) for k in sorted(set(keys))
            if k in INFO and not INFO[k].get('exact') and INFO[k].get('src') != 'override' and INFO[k].get('family') not in VERIFIED}


# 已经用真实对局（截图 / 玩家轨迹）核对过摆法的家族：DG = 蜀道 + 古蜀；UN = 精绝古城（40248 这局轨迹 3526 个点 100% 落在地面上，work/roomdb/calib.py）
VERIFIED = {'DG', 'UN', 'TS', 'YN', 'QS'}   # TS = 昆仑秘境：逐房型的核实程度见 work/roomdb/geom/TS.json 的 ok 字段（geom_status）；YN = 云南虫谷（90032 这局，geom/YN.json）；QS = 秦陵龙宫（84336 这局 B3 / B4 2860 个点 100%，geom/QS.json）


def override(key, cells):
    """登记一个手工例外（贴图尺寸推不出占地的，如被压缩过的叠加贴图）"""
    OVERRIDE[key] = cells; CELLS[key] = cells
    INFO.setdefault(key, {}).update(cells=cells, src='override'); INEXACT.pop(key, None)


def cells(key):
    load()
    return CELLS.get(key) or _cell(key)


def room_names():
    """prefab id -> 第 1 张贴图的键（蜀道式单层布局用；等价于以前手写的 NAMES 表）"""
    load()
    return {i: pf['tiles'][0] for i, pf in ROOMS.items() if pf['tiles']}


def room_prefabs():
    """prefab id -> {'name','tiles','family'}（多层布局用；等价于以前的 floors.room_prefabs）"""
    load()
    return {i: {'name': pf['name'], 'tiles': list(pf['tiles']), 'family': pf['family']} for i, pf in ROOMS.items() if pf['tiles']}


# ---------------------------------------------------------------- 家族几何配置（work/roomdb/geom/<家族>.json）
# 贴图尺寸推不出来的东西都放这里：真实占地（被压缩过的贴图）、轴心偏移、跨层房型每层画哪张、楼梯口、封墙 prefab。
# 目前只有 TS（昆仑秘境）；没有配置的家族（DG / UN …）完全不走这条路，行为不变。
GEOM_DIR = ROOT + '/work/roomdb/geom'
GEOM = {}         # 家族 -> 配置 dict
_geom_loaded = False


def load_geom(force=False):
    global _geom_loaded
    if _geom_loaded and not force: return GEOM
    _geom_loaded = True; GEOM.clear()
    for p in sorted(glob.glob(GEOM_DIR + '/*.json')):
        try:
            d = json.load(open(p)); GEOM[d['family']] = d
        except Exception as e:
            print('[roomdb] 几何配置 %s 读不了: %r' % (p, e), flush=True)
    return GEOM


def geom(pname, family=None):
    """房间 prefab 名 -> 它在家族几何配置里的条目（没有返回 None）"""
    load_geom()
    for fam, d in GEOM.items():
        if family and fam != family: continue
        g = d.get('prefabs', {}).get(pname)
        if g: return g
    return None


def geom_levels(pname, family, tiles):
    """跨层摆法：-> [(dy, 贴图键)…]；该家族没有几何配置返回 None（走 floors.py 原来的门位 / 锚点逻辑）。
    配置里写了 levels 的照配置；没写的按家族默认：去掉状态变体（X_0 / X_1，X 也在列表里），剩下的按 f27 顺序从实体标高起每层 +layer_h。"""
    load_geom(); fam = GEOM.get(family)
    if not fam: return None
    g = fam.get('prefabs', {}).get(pname)
    if g and g.get('levels'): return [(float(dy), t) for dy, t in g['levels']]
    keep = [t for t in tiles if not (re.match(r'^(.*)_\d+$', t) and re.match(r'^(.*)_\d+$', t).group(1) in tiles)]
    h = float(fam.get('layer_h', 10.0))
    return [(i * h, t) for i, t in enumerate(keep or tiles[:1])]


def geom_tiles():
    """几何配置里登记了占地的贴图：-> {贴图键: {'cells': (cw, ch)（单位 = 地宫格 12.35m）, 'off': (ox, oz), 'rot': k}}"""
    load_geom(); load(); out = {}
    by_name = {pf['name']: pf for pf in ROOMS.values()}
    for fam, d in GEOM.items():
        for pname, g in d.get('prefabs', {}).items():
            if not g.get('size') or pname not in by_name: continue
            w, dp = g['size']
            for t in by_name[pname]['tiles']:
                out[t] = {'cells': (round(w / CELL_M, 4), round(dp / CELL_M, 4)), 'off': tuple(g.get('off', (0.0, 0.0))), 'rot': int(g.get('rot', 0)), 'crop': g.get('crop')}
    return out


def geom_walls():
    """几何配置里登记的封墙 prefab：-> {prefab id: {'half': 墙线半长, 'w': 线宽（米）, 'red': bool}}"""
    load_geom()
    return {int(i): w for d in GEOM.values() for i, w in d.get('walls', {}).items()}


def geom_status(pnames, family):
    """布局摘要用：这一局出现的房型里，几何还没核实的 -> {'guess': [...], 'door': [...], 'none': [...跨层但配置里没有的]}"""
    load_geom(); load(); fam = GEOM.get(family)
    if not fam: return None
    by_name = {pf['name']: pf for pf in ROOMS.values()}; out = {'guess': [], 'door': [], 'none': []}
    for n in sorted(set(pnames)):
        g = fam.get('prefabs', {}).get(n)
        if g: 
            if g.get('ok') in out: out[g['ok']].append(n)
        elif n in by_name and (len(by_name[n]['tiles']) > 1 or any(not (INFO.get(t) or {}).get('exact', True) for t in by_name[n]['tiles'])):
            out['none'].append(n)
    return out


def warn_once(tag, text):
    if (tag, text) in _warned: return
    _warned.add((tag, text)); print('[roomdb] ' + text, flush=True)


# ---------------------------------------------------------------- 缺贴图 -> 从 bundle 导出
_tex_idx = None
_tried = set()     # 已经试过导出的键（每个进程每张只试一次）
def _index():
    global _tex_idx
    if _tex_idx is None:
        try: _tex_idx = json.load(open(TEX_INDEX))
        except Exception: _tex_idx = {}
    return _tex_idx


def _export(bundle, want):
    """从一个 bundle 里导出 want（贴图全名集合）里有的 Texture2D。返回导出的名字集合"""
    try: import UnityPy
    except ImportError:
        warn_once('unitypy', '没装 UnityPy，无法自动导出贴图'); return set()
    done = set()
    try: env = UnityPy.load(bundle)
    except Exception: return done
    for o in env.objects:
        if o.type.name != 'Texture2D': continue
        try:
            n = o.peek_name() if hasattr(o, 'peek_name') else None
            if n is not None and n not in want: continue
            d = o.read(); n = d.m_Name
            if n not in want or n in done: continue
            os.makedirs(TILES, exist_ok=True); d.image.save('%s/%s' % (TILES, _fn(n))); done.add(n)
        except Exception:
            continue
    return done


def ensure_tiles(keys):
    """keys 里缺的贴图从本地 bundle 导出。返回 (exported_keys, still_missing_keys)"""
    load()
    miss = {tex_of(k): k for k in keys if not has(k) and k not in _tried}
    if not miss: return [], sorted(k for k in keys if not has(k))
    _tried.update(miss.values())
    got = set(); idx = _index()
    by_bundle = {}
    for t in miss:
        if t in idx: by_bundle.setdefault(ROOT + '/' + idx[t], set()).add(t)
    for b, want in by_bundle.items():
        if os.path.exists(b): got |= _export(b, want)
    rest = set(miss) - got
    extra = sorted(glob.glob(EXTRA + '/*'))                 # 另外下载的包（roomdb.py --fetch）：每次都看
    if rest and not idx:                                    # 没建过全量索引：退回扫小地图那几个包
        extra += sorted(glob.glob(ROOT + '/game-data/files/bundles/data/icon/icon_*map*') +
                        glob.glob(ROOT + '/game-data/files/bundles/data/icon/icon_base.*'))
    for b in extra:
        if not rest: break
        d = _export(b, rest); got |= d; rest -= d
    for t in rest: warn_once('miss', '缺贴图 %s：本地 bundle 里没有（游戏按需下载；进一次对应地图后重新 pull bundle，再跑 work/roomdb/index_textures.py）' % t)
    if got:
        for t in got: PLACEHOLDER.discard(miss[t])
        refresh_cells()
        print('[roomdb] 自动导出贴图 %d 张 -> maps/room_tiles/: %s' % (len(got), sorted(got)), flush=True)
    return sorted(miss[t] for t in got), sorted(miss[t] for t in rest)


# ---------------------------------------------------------------- 本地没有的 bundle：按资源清单从游戏 CDN 取（只在命令行 --fetch 时做，服务端不会自己联网）
EXTRA = ROOT + '/work/bundles_extra'
CDN = 'http://file.preternatural.cn/res/res901/android/'      # 抓包里游戏自己下 bundle 用的就是这个明文 HTTP 地址


def locate_bundles(texs):
    """贴图全名 -> (bundle 相对路径 'data/icon/icon_minimap3.ab', md5)。查本地资源清单 meta_assets_v2.bytes"""
    metas = sorted(glob.glob(ROOT + '/game-data/files/bundles/data/meta_assets_v2.bytes_u_*'), key=os.path.getmtime)
    if not metas: return {}
    b = open(metas[-1], 'rb').read(); out = {}
    for t in texs:
        m = re.search(re.escape(t.encode()) + rb'[^A-Za-z0-9_]', b)
        if not m: continue
        j = b.rfind(b'.ab', 0, m.start()); k = b.rfind(b'data/', 0, j)
        h = re.search(rb'\x00([0-9a-f]{32})', b[j:j + 200])
        if k >= 0 and h and m.start() - j < 200000: out[t] = (b[k:j + 3].decode('latin1'), h.group(1).decode())
    return out


def fetch_missing(keys):
    """缺的贴图所在的 bundle 从 CDN 下到 work/bundles_extra/（校验 md5），再导出。返回 (下载的包, 导出的键, 仍缺的键)"""
    import urllib.request, hashlib
    load()
    loc = locate_bundles([tex_of(k) for k in keys if not has(k)])
    done = []
    for rel, md5 in sorted(set(loc.values())):
        dst = '%s/%s_u_%s' % (EXTRA, os.path.basename(rel), md5)
        if os.path.exists(dst): continue
        url = '%s%s_u_%s' % (CDN, rel, md5)
        try:
            data = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'UnityPlayer'}), timeout=120).read()
        except Exception as e:
            print('[roomdb] 下载失败 %s: %r' % (url, e)); continue
        if hashlib.md5(data).hexdigest() != md5:
            print('[roomdb] md5 不符，丢弃 %s' % url); continue
        os.makedirs(EXTRA, exist_ok=True); open(dst, 'wb').write(data); done.append(os.path.basename(dst))
        print('[roomdb] 已下载 %s（%d KB）-> work/bundles_extra/' % (os.path.basename(dst), len(data) // 1024))
    _tried.clear()
    got, rest = ensure_tiles(keys)
    return done, got, rest


# ---------------------------------------------------------------- 地图名猜测
def guess_map(pids, multi_floor=None):
    """pids: 布局里出现的 prefab id（可重复）。先看“X外景锚点 / X宝藏房间”这类名字里的地图名，再看房间家族前缀占比。"""
    load()
    fam = {}; words = {}
    for p in pids:
        pf = PREFAB.get(p)
        if not pf: continue
        if p in ROOMS and ROOMS[p]['family']: fam[ROOMS[p]['family']] = fam.get(ROOMS[p]['family'], 0) + 1
        if pf['kind'] in (K_ANCHOR, K_ROOM, 6):
            for w in MAP_WORDS:
                if w in pf['name']: words[w] = words.get(w, 0) + 1
    top = max(fam, key=fam.get) if fam else ''
    name = FAMILY_MAP.get(top, '')
    if top == 'DG' and multi_floor is not None: name = '古蜀遗迹' if multi_floor else '蜀道入口'
    if top in ('', 'DG') or not name:                       # 家族判不出 / 通用地宫：名字里的地图名说了算
        for w in words:
            if w not in ('古蜀遗迹', '蜀道') or not name:
                name = {'虫谷': '云南虫谷', '蜀道': '蜀道入口'}.get(w, w); break
    return {'name': name or '未知', 'family': top, 'families': fam, 'sure': bool(top and top != 'DG') or bool(words)}


# ---------------------------------------------------------------- 报告
def report():
    load()
    rooms = {i: pf for i, pf in ROOMS.items()}
    no_tex = [i for i, pf in rooms.items() if not pf['tiles']]
    full = [i for i, pf in rooms.items() if pf['tiles'] and all(has(k) for k in pf['tiles'])]
    part = [i for i, pf in rooms.items() if pf['tiles'] and not all(has(k) for k in pf['tiles'])]
    keys = sorted({k for pf in rooms.values() for k in pf['tiles']})
    miss = [k for k in keys if not has(k)]
    fam = {}
    for i, pf in rooms.items():
        f = fam.setdefault(pf['family'] or '(其它)', [0, 0]); f[0] += 1; f[1] += i in full
    return {'prefabs': len(PREFAB), 'rooms': len(rooms), 'ready': len(full), 'missing_tile': len(part), 'no_tex': len(no_tex),
            'tiles': len(keys), 'tiles_have': len(keys) - len(miss), 'tiles_missing': miss,
            'inexact': {k: v for k, v in INEXACT.items() if k in keys}, 'family': fam,
            'no_tex_prefabs': {i: rooms[i]['name'] for i in no_tex}}


def main():
    load()
    keys = sorted({k for pf in ROOMS.values() for k in pf['tiles']} |
                  {key_of(t) for pf in PREFAB.values() for t in pf['tex'] if t.startswith(PFX)})
    if '--fetch' in sys.argv:
        done, got, rest = fetch_missing(keys)
        print('下载 bundle %d 个，导出 %d 张；仍缺 %d 张' % (len(done), len(got), len(rest)))
    elif '--export' in sys.argv:
        got, rest = ensure_tiles(keys)
        print('导出 %d 张；本地 bundle 里没有的 %d 张' % (len(got), len(rest)))
    r = report()
    print('UGC2PrefabConfig: %d 个 prefab，其中房间 prefab（f12==40）%d 个' % (r['prefabs'], r['rooms']))
    print('  贴图齐全可直接画: %d   缺贴图: %d   配置里没填贴图: %d' % (r['ready'], r['missing_tile'], r['no_tex']))
    print('  房间贴图 %d 种，本地有 %d 种' % (r['tiles'], r['tiles_have']))
    print('  按家族（齐全/总数）: ' + '  '.join('%s %d/%d(%s)' % (k, v[1], v[0], FAMILY_MAP.get(k, '?')) for k, v in sorted(r['family'].items())))
    if r['tiles_missing']: print('  缺的贴图（本地 bundle 里没有）: ' + ' '.join(r['tiles_missing']))
    if r['no_tex_prefabs']: print('  没填贴图的房间 prefab: %s' % r['no_tex_prefabs'])
    if r['inexact']:
        print('  每格像素（按家族自动推）: %s' % {k: v for k, v in sorted(UNIT.items()) if k})
        print('  占地不是“家族单位像素整数倍”的贴图 %d 种（scaled=按宽高比还原, frac=小数格；需真实布局核对）:' % len(r['inexact']))
        if '-v' in sys.argv:
            for k, v in sorted(r['inexact'].items()): print('     %-44s %-3s %4sx%-4s px /%d = %.2f x %.2f -> %-6s %s' % (k, INFO[k]['family'], *INFO[k]['px'], INFO[k]['unit'], v[0], v[1], INFO[k]['how'], CELLS[k]))
        else: print('     （加 -v 看明细）')
    if '--json' in sys.argv:
        out = {str(i): dict(pf, cells=[CELLS.get(k) for k in pf['tiles']], have=[has(k) for k in pf['tiles']]) for i, pf in sorted(ROOMS.items())}
        json.dump(out, open(ROOT + '/maps/room_table.json', 'w'), ensure_ascii=False, indent=1)
        print('已写 maps/room_table.json')


if __name__ == '__main__':
    main()
