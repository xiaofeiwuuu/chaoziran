"""实时地图 v2：客户端渲染 + SSE 推送 + 物品价值分级。

服务端只做三件事：
  1. 解包（JeUdp 下行帧：未压缩小帧 + zstd 大帧 + 分片重组 → cmd 852 实体属性同步）
  2. 静态底图（房间拼图，按布局缓存到 work/live/cache/，只生成一次）
  3. SSE 推送 JSON 状态（自己坐标 / 物品 / 宝箱开启 / 土堆挖掘），浏览器 canvas 叠加绘制

实时:  sudo tcpdump -i <iface> -U -w /tmp/live.pcap 'udp or tcp'
       .venv/bin/python work/live/live_map_v2.py --follow /tmp/live.pcap --uid 27042035
回放:  .venv/bin/python work/live/live_map_v2.py --replay /tmp/live.pcap --uid 27042035
       （默认按真实时间回放；--pace 4 四倍速；--pace 0 一口气放完；--loop 循环）
浏览器: http://127.0.0.1:8878

说明文档: work/live/README_v2.md
"""
import sys, os, io, time, json, struct, threading, argparse, datetime, hashlib, zipfile, queue, math, collections

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
HERE = os.path.dirname(os.path.abspath(__file__))
for p in (ROOT + '/work/proto', ROOT + '/work/claude_map2', HERE):
    sys.path.insert(0, p)
import numpy as np, cv2, zstandard as zstd
from PIL import Image
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from decode import Schema, Decoder
from core import CELLS, G as CELL_M, tile_to_world
import layout_parse as LP
import basemap as BM                 # 底图渲染（含门洞封堵规则）；会把 ComputerRoom 注册进 CELLS
import floors as FL                  # 多层关卡（没有门连接表的布局）：房间 / 楼层判定
import fog as FG                     # 战争迷雾（已探索区域，多层关卡用）
import stairs as ST                  # 楼梯 / 跨层通道配对 + 各层连通分区（多层关卡用）
import roomdb as RD                  # 自动房间表（UGC2PrefabConfig -> 房间 prefab / 贴图 / 占地 / 地图名猜测）

CACHE = HERE + '/cache'
HTML_PATH = os.environ.get('LIVE_MAP_HTML') or HERE + '/live_map_v2.html'   # 开发时可指到另一份前端，不影响正在用的页面
S = 248 / CELL_M                      # 底图像素/米（与 v1 一致）
schema = Schema(); dec = Decoder(schema); zdec = zstd.ZstdDecompressor()

# 属性 id（枚举 LOCNFMJMODF，元数据里未混淆）
A_POS, A_MOVE, A_PICKUP, A_OBJVALUE, A_INCABINET, A_BOXSTATE, A_DIG, A_BOXOPEN = 1, 16, 34, 41, 59, 73, 174, 177
A_LIFE, A_TELEPORT, A_LIGHT, A_BROADCAST, A_BAG, A_FACE, A_GHOSTLOOP = 6, 23, 55, 88, 164, 274, 335   # TASK23：傩面 / 隐藏门 / 悬魂梯灯
K_ITEM, K_MOVEITEM, K_ACTOR, K_GAME = 1, 2, 4, 13
A_MAPEVENTS = 154

# ---------------------------------------------------------------- 配置表：prefab -> 名称 / 价值
def _rv(b, i):
    r = 0; s = 0
    while True:
        x = b[i]; i += 1; r |= (x & 0x7f) << s; s += 7
        if not x & 0x80: return r, i

def _pb(b):
    """宽容的 protobuf 解析：field -> [值...]；遇到解析不了的 wire type 就停"""
    out = {}; i = 0; n = len(b)
    try:
        while i < n:
            key, i = _rv(b, i); f, w = key >> 3, key & 7
            if w == 0: v, i = _rv(b, i)
            elif w == 5: v = struct.unpack('<f', b[i:i+4])[0]; i += 4
            elif w == 1: v = b[i:i+8]; i += 8
            elif w == 2:
                ln, i = _rv(b, i); v = b[i:i+ln]; i += ln
                try: v = v.decode('utf8')
                except Exception: pass
            else: break
            out.setdefault(f, []).append(v)
    except (IndexError, struct.error):
        pass
    return out

def cfg_records(name):
    """cfg/config__<name>.bin = [3 字节大端长度][protobuf 记录] 重复"""
    path = ROOT + '/cfg/config__%s.bin' % name
    if not os.path.exists(path): return []
    b = open(path, 'rb').read(); i = 0; out = []
    while i + 3 <= len(b):
        ln = int.from_bytes(b[i:i+3], 'big'); i += 3
        out.append(_pb(b[i:i+ln])); i += ln
    return out

class ItemDB:
    """prefab id --UGC2ItemConfig.f24--> 物件 id --GameObjDataConfig.f3--> 价值"""
    def __init__(self):
        self.name, self.value = {}, {}
        obj_val = {}
        for r in cfg_records('GameObjDataConfig'):
            i = (r.get(1) or [None])[0]; v = (r.get(3) or [0])[0]
            if isinstance(i, int) and isinstance(v, int): obj_val[i] = v
        for r in cfg_records('UGC2PrefabConfig'):
            i = (r.get(1) or [None])[0]; n = (r.get(2) or [None])[0]
            if isinstance(i, int) and isinstance(n, str): self.name[i] = n
        for r in cfg_records('UGC2ItemConfig'):
            i = (r.get(1) or [None])[0]; o = (r.get(24) or [None])[0]
            n = (r.get(2) or [None])[0]
            if isinstance(i, int) and isinstance(n, str): self.name.setdefault(i, n)
            if isinstance(i, int) and isinstance(o, int) and obj_val.get(o):
                self.value[i] = obj_val[o]

DB = ItemDB()
BLOCK_KINDS = BM.blocker_kinds(cfg_records)   # 封堵 prefab -> 画法（按配置表的小地图贴图名）
ROOM_PREFABS = RD.room_prefabs()              # 房间 prefab -> 名称 / 各层贴图（自动房间表；多层关卡用）
ST.OFFS = BM.OFF                              # 楼梯口取“占地中心”时要用贴图的轴心偏移

# ---------------------------------------------------------------- 状态
LOCK = threading.RLock()

class Game:
    def __init__(self):
        self.layout_ver = 0
        self.layout = None            # 发给前端的布局 JSON
        self.rooms = []
        self.ent = {}                 # 布局实体 id -> prefab id
        self.tpl = set()              # 模板实体 id（坐标 100,100,100；运行期物品 / 宝椁的 lid 指向它）
        self.base = None              # (ver, jpeg bytes)
        self.floors = None            # 多层关卡: [{'i','y','label','rooms','ground'}]（y 从高到低）；单层关卡 None
        self.bases = {}               # 多层关卡: 楼层下标 -> jpeg bytes
        self.fog = None               # 多层关卡: FG.Fog（每层一张已探索掩膜）；单层关卡 None
        self.nav = None               # 多层关卡: ST.Nav（每层的连通分区标号）；单层关卡 None
        self.reset_dynamic()
    def reset_dynamic(self):
        self.pos = None               # dict x,y,z,hd,w(服务器墙钟 ms),ts(抓包时间)
        self.trail = []               # [[x,z,w], ...]，None = 断开（传送/换层）
        self.pending = []             # 尚未推送的轨迹点
        self.my_rid = None
        self.my_floor = None          # 自己所在楼层下标（多层关卡；带迟滞）
        self.my_comp = None           # 自己所在的连通分区号（多层关卡；离开楼面时保持上一次的）
        self.mv = {}                  # 运行期实体 id -> {lid,x,y,z,val,holder,cab}
        self.opened = set()           # 协议判定已开的宝箱（布局实体 id）
        self.manual = {}              # 手动覆盖 id -> bool
        self.dug = set()
        self.hidden = set()           # 被服务器从场景里移除的布局实体 / 宝箱生成点（LifeState=4 后进了移除列表；开场就没刷出来，或等机关触发）
        self.open_log = []            # [(宝箱 id, 抓包时间, x, y, z)]：最近开的棺材（傩面出自哪口棺材用）
        self.bags = {}                # 玩家 rid -> 背包（ActorBag）里的运行期实体 id 列表
        self.mapev = None             # 对局实体的 MapEvents 原始值（“隐域显现”之类的地图事件；格式没核对，只记原值）
        self.nuo = {}                 # 傩面实体 rid -> {'t0','from','gone','placed'}
        self.face = None              # 面具台的 FaceInstallation 属性原始值（出现过才有）
        self.bcast = []               # 最近的 BroadcastEvent 原始值
        self.lamps = {}               # 悬魂梯灯：布局 id -> LightState
        self.loop = []                # GhostLoopInfo 原始值（悬魂梯这局点名的灯）
        self.nuo_dirty = True
        self.items_dirty = self.chest_dirty = True
        self.pos_times = collections.deque(maxlen=400)
        self.n_pos = 0
        if self.fog: self.fog.clear()   # 新对局 / 重播：探索记录清空（地面掩膜跟布局走，保留）

GAME = Game()
STAT = {'last_pkt_wall': 0.0, 'last_pkt_ts': 0.0, 'pkts': 0, 'msgs': 0, 'mode': '', 'src': '', 'done': False,
        'session': None}
UID = 27042035
FOG_OPT = {'r': FG.R_DEFAULT, 'room': False}   # --fog-r / --fog-room

# ---------------------------------------------------------------- SSE
class Hub:
    def __init__(self): self.clients = []; self.lock = threading.Lock()
    def add(self):
        q = queue.Queue(maxsize=4000)
        with self.lock: self.clients.append(q)
        return q
    def remove(self, q):
        with self.lock:
            if q in self.clients: self.clients.remove(q)
    def publish(self, event, data):
        msg = 'event: %s\ndata: %s\n\n' % (event, json.dumps(data, ensure_ascii=False, separators=(',', ':')))
        with self.lock:
            for q in self.clients:
                try: q.put_nowait(msg)
                except queue.Full: pass

HUB = Hub()

# ---------------------------------------------------------------- 布局 / 底图
SPRITE_PID = {'chest': 10145, 'trap': 10170, 'mound': 800141, 'dragon': 100025, 'shop': 10175, 'jar': 10166}
SPRITE_SCALE = {'dragon': 3.0, 'jar': 1.5, 'shop': 1.2, 'chest': 1.25, 'trap': 1.15, 'mound': 1.1}
MARK_PID = {10145: 'chest', 10170: 'trap', 10018: 'entrance', 10100: 'entrance', 800141: 'mound',
            100025: 'dragon', 10175: 'shop', 10166: 'jar'}
# 别的地图的同类标记：按配置表推（类型 f12 与手写那几个相同，且小地图图标 / 名字对得上），不用每张图手写 prefab id。
# 只看图标不行：“X宝椁宝箱怪”（f12==33 的怪）也用宝箱图标。
RD.load()
for _i, _pf in RD.PREFAB.items():
    _t = ' '.join(_pf['tex']); _k = _pf['kind']; _n = _pf['name']
    if _k == 49 and 'minimap2_baoxiang' in _t: MARK_PID.setdefault(_i, 'chest')
    elif _k == 6 and 'minimap2_rukou' in _t: MARK_PID.setdefault(_i, 'entrance')
    elif _k == 136 and '土堆' in _n: MARK_PID.setdefault(_i, 'mound')
    elif _k == 72 and _n == '杂物罐': MARK_PID.setdefault(_i, 'jar')
    elif _k == 57 and '地刺' in _n: MARK_PID.setdefault(_i, 'trap')
    elif _k == 136 and '雪堆' in _n: MARK_PID.setdefault(_i, 'mound')          # 昆仑：可疑的雪堆（和土堆同类型，能挖）
    elif _k == 146 and '宝箱生成点' in _n: MARK_PID.setdefault(_i, 'chest')    # 昆仑：宝椁不是布局实体，游戏小地图把宝椁图标画在“宝箱生成点”上（对照截图 2/2）
# ---- 按配置表名字 / 图标自动归类的新标记（不写死 prefab id）：
#   chest  名字带“椁”的可开容器（精绝宝椁 / 古蜀金椁 / 精绝金椁 / 巨型宝椁 …）。“X椁宝箱怪”(f12==33) 是怪、“…生成点”是刷新点，不算
#   mech   机关：t=xbow 连弩（名字带“弩”）/ trap 其它陷阱（名字带“陷阱”，地刺已在 trap 里）/ mech 名字带“机关”的其它东西
#   gate   出入口（f12==6 的传送门类，或名字 / 图标对得上）：t=exit 出口（chukou / “出口”）/ in 入口（rukou / “入口”）/ side 侧口（“侧门” / sidedoor）
# 这些新键（mech / gate）不参与画幅计算（bounds_floors），所以老地图的底图一个像素都不变。
#   双人棺（duo）：要两个人同时才能打开的大棺椁（巨型宝椁 810154 / 虫谷巨椁 810310 / 棺椁（惊魂逃生）1200000 …），图标是 ui_icon_pvpmap_box2
CHEST_NOT = ('生成点', '盖子', '碰撞', '怪', '空物体')
CHEST_NOT_KIND = (33, 13, 147)        # 33 怪；13 可拾取物品（棺材钉 …）；147 收集品 / 文档（一口棺材 …）——名字带“棺”但不是能开的箱子
DUO_PID = {810154, 810310, 1200000}
def is_chest_pf(pf):
    n = pf['name']
    return ('椁' in n or '棺' in n) and pf['kind'] not in CHEST_NOT_KIND and not any(w in n for w in CHEST_NOT)
def is_duo(pid, pf=None):
    pf = pf or RD.PREFAB.get(pid) or {}; n = pf.get('name', '')
    return pid in DUO_PID or any(w in n for w in ('双人', '巨型', '巨椁'))
CHEST_PID = {i for i, pf in RD.PREFAB.items() if is_chest_pf(pf)}
for _i in CHEST_PID: MARK_PID[_i] = 'chest'
DUO_CHEST = {i for i in CHEST_PID if is_duo(i)}
NEW_KEYS = ('mech', 'gate', 'site')
#   site   机关点位（按名字 / 类型认，不写死 prefab id）：t=mask 面具台（“…面具台”）/ altar 祭坛 / back 传回点（“X传回Y”）/ bagua 八卦阵 /
#          lamp 点灯处（“…点灯…”）/ tp 图内传送门（f12==6 但不是出入口，或名字带 传送门 / 传送球）。
#          带 to = 传送去哪（见 link_marks）；act = 配置表里的交互动词（激活 / 传送 / 传回 / 点亮）
TP_DEST = 10020                       # “传送终点”：紧跟在传送门实体后面（布局实体 id + 1）= 这扇门传到哪（8 份布局里 36 扇门全部成立）
ITEM_ACT, ITEM_NAME2 = {}, {}         # UGC2ItemConfig：prefab -> 交互动词（f18 第 1 个）/ 物件表里的名字（比 prefab 表详细：八卦阵-阴触发区域）
for _r in cfg_records('UGC2ItemConfig'):
    _i = (_r.get(1) or [None])[0]; _a = (_r.get(18) or [None])[0]; _n = (_r.get(2) or [None])[0]
    if isinstance(_i, int) and isinstance(_a, str): ITEM_ACT[_i] = _a
    if isinstance(_i, int) and isinstance(_n, str): ITEM_NAME2[_i] = _n
NUO_NEED = 3                          # 面具台要放几个傩面：用户实测口径（配置表 / 布局里查不到数量字段）
NUO_PID = {i for i, n in DB.name.items() if n == '傩面'}       # 傩面物品 prefab（100254）：按名字认
SITE_TIP = {'mask': '集 %d 个“傩面”放到这里“激活”，再到旁边祭坛“传送”进天宫。数量按实测口径（%d）：配置里只有 1 个面具台、1 种傩面，查不到数量字段。傩面从棺材里随机出' % (NUO_NEED, NUO_NEED),
            'slamp': '悬魂梯的石灯（游戏文案“七星灯已点燃{0}盏”），可「开启 / 关闭」',
            'altar': '面具台激活后，在祭坛上“传送”', 'back': '从这里传回', 'bagua': '八卦阵触发区（阴 / 阳），和八卦房宝箱有关',
            'lamp': '点亮命灯后可开启宝箱', 'tp': '图内传送门'}
MARK_KEYS = ('chest', 'trap', 'entrance', 'mound', 'dragon', 'shop', 'jar') + NEW_KEYS

def _classify_extra(pid):
    """-> (键, 附加字段) 或 None。只管 mech / gate；老的 7 类仍由 MARK_PID 决定（一个实体可以同时进 entrance 和 gate）"""
    pf = RD.PREFAB.get(pid)
    if not pf: return None
    n = pf['name']; k = pf['kind']; tex = ' '.join(pf['tex'])
    if k in (33, 15, 177) or '空碰撞' in n: return None                 # 怪 / 纯碰撞体 / 装饰
    if '冰块' in n and k in (143, 100): return 'mech', {'t': 'ice', 'n': n, 'ic': None}             # 昆仑：易碎的冰块（能打碎）
    if '冰雕怪生成点' in n: return 'mech', {'t': 'icemon', 'n': '冰雕怪（冻住的怪，靠近会活）', 'ic': None}
    if 'icon_guaiwuchushengdian' in tex and '昆仑' in n: return 'mech', {'t': 'spawn', 'n': n, 'ic': 'icon_guaiwuchushengdian'}   # 游戏小地图上的小红点
    if '弩' in n: return 'mech', {'t': 'xbow', 'n': n, 'ic': 'icon_lianlu' if 'icon_lianlu' in tex else None}
    if k == 6 or 'minimap2_chukou' in tex or 'minimap2_rukou' in tex:
        if 'minimap2_chukou' in tex or '出口' in n: t = 'exit'
        elif '侧门' in n or 'sidedoor' in tex: t = 'side'
        elif 'minimap2_rukou' in tex or '入口' in n: t = 'in'
        elif k == 6 and '传送' in n: return 'site', {'t': 'tp', 'n': n, 'tip': SITE_TIP['tp'], 'act': ITEM_ACT.get(pid, '传送')}       # 悬魂梯传送门：传送门类，但不是出入口
        else: return None
        return 'gate', {'t': t, 'n': n}
    if k not in (40, 8, 13):                                             # 机关点位（房间 / 传送终点 / 可拾取物品不算）
        st = 'mask' if '面具台' in n else 'back' if '传回' in n else 'bagua' if '八卦阵' in n else 'lamp' if '点灯' in n else \
             'altar' if n.endswith('祭坛') else 'tp' if ('传送门' in n or '传送球' in n) else None
        if st:
            n2 = ITEM_NAME2.get(pid, '')
            ex = {'t': st, 'n': n, 'tip': SITE_TIP[st]}
            if ITEM_ACT.get(pid): ex['act'] = ITEM_ACT[pid]
            if st == 'bagua' and ('阴' in n2 or '阳' in n2): ex['sub'] = '阴' if '阴' in n2 else '阳'
            if st == 'mask': ex['need'] = NUO_NEED
            return 'site', ex
        if '机关灯' in n:                                                 # 悬魂梯机关灯（以前归在 mech 里，只有一个小点）
            return 'site', {'t': 'slamp', 'n': n, 'tip': SITE_TIP['slamp'], 'act': ITEM_ACT.get(pid, '开启')}
    if '陷阱' in n and MARK_PID.get(pid) != 'trap': return 'mech', {'t': 'trap', 'n': n, 'ic': None}
    if '机关' in n and '门' not in n: return 'mech', {'t': 'mech', 'n': n, 'ic': None}
    return None
MARK_EXTRA = {i: c for i in RD.PREFAB for c in [_classify_extra(i)] if c}
UG_Y = -50.0                          # 标高低于它 = 在地下（出口按钮只去地下这一侧的门）

def add_marks(marks, pid, rec, y):
    """一个布局实体 -> 写进 marks（老的 7 类 + 新的 mech / gate）。rec = 已带 id/x/z/yaw(/y/f) 的记录"""
    kind = MARK_PID.get(pid)
    if kind:
        m = dict(rec)
        if kind == 'chest':
            m['n'] = DB.name.get(pid) or '宝箱'; m['pid'] = pid
            if '生成点' in m['n']:              # 宝箱生成点（昆仑）：游戏里显示成“昆仑宝椁”
                if '昆仑' in m['n']: m['n'] = '昆仑宝椁' + ('（水下）' if '水下' in m['n'] else '')
                else: m['n'] = m['n'].split('生成点')[0].replace('云南', '')      # 虫谷：八卦房宝箱 / 奖励房宝箱 / 悬魂梯宝箱 / 虫谷宝箱 …
                m['spawn'] = 1
            if pid in DUO_CHEST:              # 双人棺：需 2 人同时开启
                m['duo'] = 2
                if 'ui_icon_pvpmap_box2' in RD.PREFAB[pid]['tex']: m['ic'] = 'ui_icon_pvpmap_box2'
        elif kind == 'mound' and '雪堆' in (DB.name.get(pid) or ''): m['n'] = DB.name[pid]     # 昆仑：可疑的雪堆（别的图的土堆不带名字，布局 JSON 不变）
        marks[kind].append(m)
    ex = MARK_EXTRA.get(pid)
    if ex:
        m = dict(rec); m.update(ex[1]); m['pid'] = pid
        if ex[0] == 'gate': m['ug'] = y < UG_Y
        marks[ex[0]].append(m)

def link_marks(marks, epos, floor_of):
    """传送关系。epos = 布局实体 id -> (prefab, x, y, z)；floor_of(x, y, z) -> 楼层下标（单层关卡给 None）。
      1) 传送门（gate / site）后面紧跟的“传送终点”（id+1）-> m['to'] = {x, y, z, f}
      2) 两头都在地下的“出入口”（悬魂梯入口 / 出口：传回八卦房）不是出图的门 -> 从 gate 挪到 site（t=tp），出口按钮不再把它当出口
      3) “X传回Y”（天宫传回祭坛）和名字叫 Y 的点位互为两端：Y.to = 传回点（n=X），传回点.to = Y（n=Y）"""
    def dest(m):
        d = epos.get((m.get('id') or 0) + 1)
        if not d or d[0] != TP_DEST: return None
        return {'x': round(d[1], 2), 'y': round(d[2], 1), 'z': round(d[3], 2), 'f': floor_of(d[1], d[2], d[3])}
    keep = []
    for m in marks['gate']:
        to = dest(m)
        if to: m['to'] = to
        if to and m.get('ug') and to['y'] < UG_Y:
            s = dict(m, t='tp', tip=SITE_TIP['tp']); s.pop('ug', None); marks['site'].append(s)
        else: keep.append(m)
    marks['gate'][:] = keep
    for m in marks['site']:
        if m['t'] == 'tp' and 'to' not in m:
            to = dest(m)
            if to: m['to'] = to
    for b in marks['site']:
        if b['t'] != 'back': continue
        pre, _, tgt = b['n'].partition('传回')
        cs = [s for s in marks['site'] if s is not b and s['n'] == tgt]
        if not cs: continue
        a = min(cs, key=lambda s: (s['x'] - b['x']) ** 2 + (s['z'] - b['z']) ** 2)
        b['to'] = {'x': a['x'], 'y': a.get('y'), 'z': a['z'], 'f': a.get('f'), 'n': tgt}
        a['to'] = {'x': b['x'], 'y': b.get('y'), 'z': b['z'], 'f': b.get('f'), 'n': pre or None}

HID_WALL_MAX = 5.0                    # 传送门背后多少米内的堵门片算“它贴着的那堵墙”
def mark_hidden_doors(marks, blockers, floors):
    """疑似隐藏门：通往“独立区域”（悬魂梯）的图内传送门。判据全部来自下发数据 / 配置表，不写死 prefab id：
      a) 它是传送门类（f12==6、交互“传送”），但配置表没给小地图图标（UGC2PrefabConfig f27 为空；同图的侧门都有 ui_img_man_2）-> 游戏小地图上不显示
      b) 它的“传送终点”落在独立区域层（悬魂梯）
      c) 背后 HID_WALL_MAX 米内正好有一块堵门片（kind=100）、朝向一致 -> 门就嵌在这堵封死的门洞墙上；这块堵门片记到 m['wall']
    运行期还有一条（见 apply_852 的 hidden）：开局服务器把这个实体移除了。
    堵门片本身的配置（名字 / 贴图 / 类型）和其它 57 块完全一样、运行期也没有任何状态属性，所以单看堵门片分不出来——能分出来的只有“门”这个实体。"""
    if not floors: return
    zf = {f['i'] for f in floors if f.get('zone')}
    for m in marks['site']:
        if m['t'] != 'tp' or not m.get('to') or m['to'].get('f') not in zf or m.get('f') in zf: continue
        pf = RD.PREFAB.get(m['pid']) or {}
        ev = ['传送终点在独立区域“%s”' % floors[m['to']['f']]['label']]
        if not pf.get('tex'): ev.append('配置表没有小地图图标（f27 空）→ 游戏小地图不显示这扇门')
        t = math.radians(m.get('yaw', 0.0)); fx, fz = math.sin(t), math.cos(t); best = None
        for b in blockers:
            if b.get('f') != m.get('f') or not b['k'].startswith('door'): continue
            dx, dz = b['x'] - m['x'], b['z'] - m['z']; d = math.hypot(dx, dz)
            along = dx * fx + dz * fz; side = abs(dx * fz - dz * fx)
            if d <= HID_WALL_MAX and side < 1.0 and (best is None or d < best[0]): best = (d, along, b)
        if best:
            d, along, b = best
            m['wall'] = {'pid': b['pid'], 'n': DB.name.get(b['pid'], str(b['pid'])), 'x': b['x'], 'z': b['z'], 'yaw': b['yaw'], 'd': round(d, 1), 'h': b.get('h', BM.HALF)}
            ev.append('正对着一块堵门片 %s(%d) @(%.1f, %.1f)，相距 %.1fm、同一条轴线 → 门嵌在这堵封死的门洞上' % (m['wall']['n'], b['pid'], b['x'], b['z'], d))
        m['hid'] = 1; m['ev'] = ev

_meta_path = ROOT + '/maps/prop_render/meta.json'
META = json.load(open(_meta_path)) if os.path.exists(_meta_path) else {}

def sprite_info():
    out = {}
    for kind, pid in SPRITE_PID.items():
        m = META.get(str(pid))
        if not m or not m.get('ok'): continue
        if not os.path.exists(ROOT + '/maps/prop_render/%s.png' % m['file']): continue
        out[kind] = {'url': '/sprite/%d.png' % pid, 'ppm': m['ppm'], 'piv': m['pivot'], 'k': SPRITE_SCALE.get(kind, 1.0)}
    return out

def extract_layout(msg):
    """LP.extract 给房间/门；这里另外带上每个标记的布局实体 id，并建 id->prefab 表和物品池"""
    lay = LP.extract(msg)
    RD.ensure_tiles({r['name'] for r in lay['rooms']})          # 缺的贴图先试着从 bundle 导出；还没有的用占位块画（会打印警告）
    rooms = [r for r in lay['rooms'] if FL.cells_of(r['name'], CELLS)]
    for pid, n in lay.get('unknown', {}).items():
        print('[layout] 警告：门连接表里的实体 prefab %s(%s) ×%d 不在自动房间表里（配置没填小地图贴图），没画' % (DB.name.get(pid, '?'), pid, n), flush=True)
    marks = {k: [] for k in MARK_KEYS}
    ent = {}; pool = {}; epos = {}
    for e in msg.get('KMMNMELFDOI', []):
        eid = (e.get('GBKPIAPPCME') or [None])[0]
        pid = (e.get('PBNJGHJGPLN') or [0])[0]
        ent[eid] = pid
        x, y, z = LP._v3(e.get('HOCJJPLIFDP'))
        epos[eid] = (pid, x, y, z)
        if LP.is_placeholder(x, z):
            # 坐标 (100,100,100) 的是“模板实体”：本图可能刷出的物品（运行期 MoveItem 的 tag2 指向它）
            if DB.value.get(pid): pool[pid] = {'pid': pid, 'n': DB.name.get(pid, str(pid)), 'v': DB.value[pid]}
            continue
        if pid in MARK_PID or pid in MARK_EXTRA:
            yaw = LP._v3(e.get('IKDJIBBHJEA'))[1]
            add_marks(marks, pid, {'id': eid, 'x': round(x, 2), 'z': round(z, 2), 'yaw': round(yaw, 1)}, y)
    link_marks(marks, epos, lambda x, y, z: None)
    blockers = BM.extract_blockers(msg, BLOCK_KINDS, LP._v3)
    return rooms, marks, ent, sorted(pool.values(), key=lambda p: -p['v']), lay.get('spaceId'), blockers

ZONE_FAR = 150.0                      # 房间占地离主体超过这么多米 = 独立区域（单独成层，不撑共用画幅）
ZONE_PAD = 10.0                       # 独立区域的归属范围 = 占地外扩这么多米

def family_cfg(msg):
    """这份布局所属家族的几何配置（work/roomdb/geom/<家族>.json）；没有返回 {}"""
    pids = [(e.get('PBNJGHJGPLN') or [0])[0] for e in msg.get('KMMNMELFDOI', [])
            if not LP.is_placeholder(*LP._v3(e.get('HOCJJPLIFDP'))[::2])]
    return RD.load_geom().get(RD.guess_map(pids, True)['family']) or {}

def make_zoner(msg):
    """floors.extract 用的回调：房间记录 -> 独立区域 [{'ids','label','box','yr','note'}]。
    两种来源：几何配置 zones 里点名的房间 prefab（悬魂梯：在主体正下方，按标高区间认）；占地离主体 > ZONE_FAR 米的房间（天宫：远在 1km 外）。
    老地图（蜀道 / 古蜀 / 精绝 / 昆仑）的房间都连成一片，也没有配置 zones -> 返回 []，行为不变。"""
    zc = family_cfg(msg).get('zones') or {}
    pn = {}; ey = {}
    for e in msg.get('KMMNMELFDOI', []):
        eid = (e.get('GBKPIAPPCME') or [None])[0]
        pn[eid] = (RD.PREFAB.get((e.get('PBNJGHJGPLN') or [0])[0]) or {}).get('name', ''); ey[eid] = LP._v3(e.get('HOCJJPLIFDP'))[1]
    def zoner(rooms):
        fp = {}
        for r in rooms:
            if r['name'] not in CELLS: continue
            cw, ch = CELLS[r['name']]
            q = FL.footprint(r['x'], r['z'], r['yaw'], cw * CELL_M, ch * CELL_M, BM.OFF.get(r['name'], (0.0, 0.0)))
            o = fp.get(r['id']); fp[r['id']] = q if o is None else (min(o[0], q[0]), max(o[1], q[1]), min(o[2], q[2]), max(o[3], q[3]))
        named = [i for i in fp if pn.get(i) in zc]
        ids = [i for i in fp if i not in named]; root = {i: i for i in ids}
        def find(i):
            while root[i] != i: root[i] = root[root[i]]; i = root[i]
            return i
        gap = lambda a, b: max(a[0] - b[1], b[0] - a[1], a[2] - b[3], b[2] - a[3], 0.0)
        for k, i in enumerate(ids):                # 单连通聚类（房间最多一两百个，O(n²) 无所谓）
            for j in ids[k + 1:]:
                if gap(fp[i], fp[j]) <= ZONE_FAR: root[find(i)] = find(j)
        groups = {}
        for i in ids: groups.setdefault(find(i), []).append(i)
        gs = sorted(groups.values(), key=len, reverse=True)
        pad = lambda q: [q[0] - ZONE_PAD, q[1] + ZONE_PAD, q[2] - ZONE_PAD, q[3] + ZONE_PAD]
        out = []
        for g in gs[1:]:                           # 最大的一簇是主体，其余各成一区
            q = [min(fp[i][0] for i in g), max(fp[i][1] for i in g), min(fp[i][2] for i in g), max(fp[i][3] for i in g)]
            out.append({'ids': set(g), 'label': '远区%d' % (len(out) + 1), 'box': pad(q), 'yr': None, 'note': '离主体很远的独立区域'})
        for i in named:
            c = zc[pn[i]]; yr = c.get('yr')
            out.append({'ids': {i}, 'label': c.get('label') or pn[i], 'box': pad(fp[i]), 'note': c.get('note', ''),
                        'yr': [round(ey[i] + yr[0], 1), round(ey[i] + yr[1], 1)] if yr else None})
        out.sort(key=lambda z: min(z['ids']))
        return out
    return zoner

def extract_layout_floors(msg):
    """没有门连接表(CPHMHCPHKIN)的布局：按 EHDOEHGAENH==40 + 房间 prefab 判房间，按 y 聚类分层（见 floors.py）。
    返回 (rooms, floors, marks, ent, spaceId, blockers, info)；rooms / marks / blockers 都带楼层下标 f"""
    rooms, floors, info = FL.extract(msg, ROOM_PREFABS, DB.name, CELLS, LP._v3, LP.is_placeholder, ROOT, CELL_M, BM.OFF, zoner=make_zoner(msg))
    marks = {k: [] for k in MARK_KEYS}
    ent = {}; epos = {}
    for e in msg.get('KMMNMELFDOI', []):
        eid = (e.get('GBKPIAPPCME') or [None])[0]
        pid = (e.get('PBNJGHJGPLN') or [0])[0]
        ent[eid] = pid
        x, y, z = LP._v3(e.get('HOCJJPLIFDP'))
        epos[eid] = (pid, x, y, z)
        if LP.is_placeholder(x, z): continue
        if (pid in MARK_PID or pid in MARK_EXTRA) and floors:
            yaw = LP._v3(e.get('IKDJIBBHJEA'))[1]
            add_marks(marks, pid, {'id': eid, 'x': round(x, 2), 'z': round(z, 2), 'yaw': round(yaw, 1),
                                   'y': round(y, 1), 'f': FL.floor_at(floors, x, y, z)}, y)
    if floors: link_marks(marks, epos, lambda x, y, z: FL.floor_at(floors, x, y, z))
    # 地下出入口按标高判出来的那层在该点没有房间、而相邻层有：归到有房间的那层
    # （云南虫谷的地下入口 810314 在 Startroom 的台阶平台上，比楼面高 8.4m，按标高会被算到上一层的空地上）
    def _in(f, x, z):
        for r in rooms:
            if r['f'] != f or r['name'] not in CELLS: continue
            cw, ch = CELLS[r['name']]
            x0, x1, z0, z1 = FL.footprint(r['x'], r['z'], r['yaw'], cw * CELL_M, ch * CELL_M, BM.OFF.get(r['name'], (0.0, 0.0)))
            if x0 - 1 <= x <= x1 + 1 and z0 - 1 <= z <= z1 + 1: return True
        return False
    for m in marks['gate']:
        f = m.get('f')
        if f is None or not m.get('ug') or floors[f].get('zone') or _in(f, m['x'], m['z']): continue
        alt = [g for g in (f - 1, f + 1) if 0 <= g < len(floors) and not floors[g].get('zone') and not floors[g].get('ground') and _in(g, m['x'], m['z'])]
        if len(alt) == 1: m['f'] = alt[0]
    blockers = BM.extract_blockers(msg, BLOCK_KINDS, LP._v3, with_y=True)
    for b in blockers: b['f'] = FL.floor_at(floors, b['x'], b['y'], b['z']) if floors else None
    mark_hidden_doors(marks, blockers, floors)
    return rooms, floors, marks, ent, (msg.get('NCJFJOMJNMB') or [None])[0], blockers, info

def outside_info(msg, floors):
    """地面层的外景底图（游戏小地图在地面显示的那张大图，挂在“X外景锚点”实体上）。
    只有家族几何配置里写了 outside（比例 / 分层）的地图才画：贴图中心 = 锚点实体，正北朝上，ppm 像素/米。
    -> {'f','bb':[x0,x1,z0,z1],'fit':[…],'layers':[{'url','n','ymax'}],'note'} 或 None"""
    g = next((f for f in floors if f.get('ground')), None)
    if g is None: return None
    ents = [((e.get('PBNJGHJGPLN') or [0])[0],) + tuple(LP._v3(e.get('HOCJJPLIFDP'))) for e in msg.get('KMMNMELFDOI', [])]
    ents = [e for e in ents if not LP.is_placeholder(e[1], e[3])]
    cfg = (RD.load_geom().get(RD.guess_map([e[0] for e in ents], True)['family']) or {}).get('outside')
    if not cfg: return None
    off = cfg.get('off') or (0.0, 0.0)             # 贴图中心相对锚点的偏移（米）；昆仑没有（中心 = 锚点）
    a = next((e for e in ents if e[0] == int(cfg['anchor'])), None)
    if a is None: return None
    texs = [l['tex'] for l in cfg['layers']]; RD.ensure_tiles(texs)
    layers = []; size = None
    for l in cfg['layers']:
        if not RD.has(l['tex']): continue
        size = size or Image.open(RD.path(l['tex'])).size
        layers.append({'url': '/outside/%s.png' % l['tex'], 'n': l.get('label', ''), 'ymax': l.get('ymax'), 'ymin': l.get('ymin')})
    if not layers: return None
    ppm = float(cfg.get('ppm', 1.0)); hw, hh = size[0] / ppm / 2, size[1] / ppm / 2
    bb = [a[1] + off[0] - hw, a[1] + off[0] + hw, a[3] + off[1] - hh, a[3] + off[1] + hh]
    top = max(f['y'] for f in floors if not f.get('ground'))
    up = [e for e in ents if e[2] > top + 60 and bb[0] <= e[1] <= bb[1] and bb[2] <= e[3] <= bb[3]] or [a]
    fit = [min(e[1] for e in up) - 45, max(e[1] for e in up) + 45, min(e[3] for e in up) - 45, max(e[3] for e in up) + 45]
    return {'f': g['i'], 'bb': [round(v, 1) for v in bb], 'fit': [round(v, 1) for v in fit], 'layers': layers, 'note': cfg.get('note', '')}

def floor_layers(rooms, blockers, f):
    """某一层的底图输入：该层房间 + PassageE 封墙叠加贴图（当作排在最后的“房间”盖上去）+ 该层封堵实体"""
    rs = [{k: r[k] for k in ('id', 'name', 'x', 'z', 'yaw')} for r in rooms if r['f'] == f]
    bl = []
    for b in blockers:
        if b['f'] != f: continue
        if b['k'].startswith('ov:'):
            rs.append({'id': None, 'name': b['k'][3:], 'x': b['x'], 'z': b['z'], 'yaw': b['yaw']})
        else:
            bl.append({k: b[k] for k in ('pid', 'k', 'x', 'z', 'yaw', 'h', 'w') if k in b})
    return rs, bl

def bounds_floors(rooms, marks):
    """所有楼层共用一个画幅（切层时视图不跳）：全部房间占地 ∪ 全部标记（含地面层的入口）"""
    xs, zs = [], []
    for r in rooms:
        cw, ch = CELLS[r['name']]
        x0, x1, z0, z1 = FL.footprint(r['x'], r['z'], r['yaw'], cw * CELL_M, ch * CELL_M, BM.OFF.get(r['name'], (0.0, 0.0)))
        xs += [x0, x1]; zs += [z0, z1]
    for k, ms in marks.items():
        if k in NEW_KEYS: continue            # 新加的标记类不撑画幅：画幅变了底图就得重画（老地图 md5 回归）
        for m in ms: xs.append(m['x']); zs.append(m['z'])
    return min(xs) - 14, max(xs) + 14, min(zs) - 14, max(zs) + 14

def bounds_of(rooms):
    xs, zs = [], []
    for r in rooms:
        cw, ch = CELLS[r['name']]; w, d = cw * CELL_M, ch * CELL_M
        xs += [r['x'], r['x'] + w, r['x'] - w]; zs += [r['z'], r['z'] + d, r['z'] - d]
    if not xs: return -78.0, 72.0, -50.0, 130.0
    return min(xs) - 14, max(xs) + 14, min(zs) - 14, max(zs) + 34   # 北侧多留：出生点/车

def bounds_rooms(rooms, pad):
    """只按房间占地算的画幅（+ pad 米）"""
    xs, zs = [], []
    for r in rooms:
        cw, ch = CELLS[r['name']]
        x0, x1, z0, z1 = FL.footprint(r['x'], r['z'], r['yaw'], cw * CELL_M, ch * CELL_M, BM.OFF.get(r['name'], (0.0, 0.0)))
        xs += [x0, x1]; zs += [z0, z1]
    return round(min(xs) - pad, 2), round(max(xs) + pad, 2), round(min(zs) - pad, 2), round(max(zs) + pad, 2)

BB_PAD = 3.0                          # 每层包围盒外扩（米）
TIGHT_PAD = 8.0                       # 画幅只按房间算时的外扩（米）
CANVAS_MAX_PX = 250e6                 # 兜底：没配 canvas=rooms 的地图，老算法的共用画幅超过这么多像素（浏览器基本解不动）也改成只按房间算。
                                      # 不能设低：精绝 84MP、昆仑 138MP 的画幅同样被地面标记撑大了，但它们的底图要保持逐像素不变（回归）
BASE_MAX_PX = 3800                    # 按楼层包围盒裁的底图：长边最多这么多像素（超了就降这一层的像素/米）
FLOOR_VER = 'fl3'                     # 多层底图的规则版本（改了就让多层缓存失效；不影响单层关卡的缓存键）

def build_base(rooms, b, blockers=(), tag='v2', s=None):
    X0, X1, Z0, Z1 = b
    S = globals()['S'] if s is None else s         # s：这张底图自己的像素/米（按楼层包围盒裁的底图用；不给 = 全局 S，缓存键也不变）
    W, H = int((X1 - X0) * S), int((Z1 - Z0) * S)
    # 缓存键 = 布局(房间+封堵实体) + 渲染规则版本：规则一改旧缓存自动失效
    key = hashlib.md5(json.dumps([rooms, b, list(blockers), tag, BM.RENDER_VER] + ([round(s, 4)] if s is not None else []), sort_keys=True).encode()).hexdigest()[:16]
    path = '%s/base_%s.jpg' % (CACHE, key)
    if os.path.exists(path): return open(path, 'rb').read()
    T = np.array([[S, 0, -X0 * S], [0, -S, Z1 * S], [0, 0, 1.]])
    bgr, _ = BM.compose(rooms, list(blockers), T, W, H, bg=(20, 16, 14))
    img = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    buf = io.BytesIO(); img.save(buf, 'JPEG', quality=88); data = buf.getvalue()
    os.makedirs(CACHE, exist_ok=True)
    with open(path, 'wb') as f: f.write(data)
    return data

def layout_meta(msg, rooms, multi, src, raw):
    """布局 JSON 里与渲染无关的附加字段：猜的地图名 / 来源（live=抓包, file=--layout, cache=磁盘缓存）/ 警告"""
    pids = [(e.get('PBNJGHJGPLN') or [0])[0] for e in msg.get('KMMNMELFDOI', [])
            if not LP.is_placeholder(*LP._v3(e.get('HOCJJPLIFDP'))[::2])]
    g = RD.guess_map(pids, multi)
    warn = []
    ph = sorted({r['name'] for r in rooms} & RD.PLACEHOLDER)
    if ph: warn.append('缺贴图（占位块）: ' + ', '.join(ph))
    gs = RD.describe(r['name'] for r in rooms)
    if gs: warn.append('占地靠推测: ' + ', '.join('%s=%s' % kv for kv in gs.items()))
    gs = RD.geom_status([RD.ROOMS[p]['name'] for p in set(pids) if p in RD.ROOMS], g['family'])
    if gs:                                # 有家族几何配置（昆仑秘境）：逐房型说清楚哪些还没核实
        if gs['guess']: warn.append('几何靠推测（没有轨迹 / 门位佐证）: ' + ', '.join(gs['guess']))
        if gs['none']: warn.append('几何配置里还没有的房型（按贴图尺寸 + 家族默认摆，跑 work/roomdb/calib_geom.py 核对）: ' + ', '.join(gs['none']))
    if g['family'] and g['family'] not in RD.VERIFIED: warn.append('%s 家族的格距 / 轴心还没用真实对局核对过（抓到一局后跑 work/roomdb/calib.py）' % g['family'])
    return {'map': g['name'], 'family': g['family'], 'src': src, 'cached': src == 'cache', 'warn': warn}

def save_layout_cache(lay, blockers, raw):
    """布局落盘：cache/layout_<spaceId>.json（前端字段 + 封堵 + 保存时间）+ .bin（原始 protobuf，重启时按它完整重建）"""
    space = lay.get('spaceId')
    if raw is None or space is None or lay.get('cached'): return
    try:
        os.makedirs(CACHE, exist_ok=True)
        with open('%s/layout_%s.bin' % (CACHE, space), 'wb') as f: f.write(raw)
        d = dict(lay); d.pop('sprites', None)
        d.update(blockers=list(blockers), saved=time.strftime('%Y-%m-%d %H:%M:%S'), raw='layout_%s.bin' % space,
                 cap=datetime.datetime.fromtimestamp(STAT['last_pkt_ts']).strftime('%Y-%m-%d %H:%M:%S') if STAT['last_pkt_ts'] else None)
        with open('%s/layout_%s.json' % (CACHE, space), 'w') as f: json.dump(d, f, ensure_ascii=False)
    except Exception as e:
        print('[cache] 布局缓存写入失败: %r' % (e,), flush=True)

def load_cached_layout(why):
    """抓包里（暂时）没有布局时的兜底：用最近一次落盘的布局，页面上会明确提示这是缓存。已有布局就什么都不做。"""
    if not USE_CACHE or GAME.layout is not None: return False
    import glob
    cands = sorted(glob.glob(CACHE + '/layout_*.bin'), key=os.path.getmtime, reverse=True)
    for p in cands:
        try:
            raw = open(p, 'rb').read(); msg = LP.decode_bytes(raw)
            if not msg.get('KMMNMELFDOI'): continue
            print('[cache] %s：改用最近一次的缓存布局 %s（%s 保存）——可能不是当前这一局' % (
                why, os.path.basename(p), time.strftime('%m-%d %H:%M:%S', time.localtime(os.path.getmtime(p)))), flush=True)
            set_layout(msg, raw, 'cache'); return GAME.layout is not None
        except Exception as e:
            print('[cache] %s 读不了: %r' % (p, e), flush=True)
    print('[cache] %s，也没有可用的缓存布局（work/live/cache/layout_*.bin）' % why, flush=True)
    return False

USE_CACHE = True                      # --no-cache 关掉

def set_layout_floors(msg, raw=None, src='live'):
    """多层关卡：每层一张底图（/base.jpg?f=<楼层下标>），布局 JSON 多一个 floors 数组，标记带 f"""
    rooms, floors, marks, ent, space, blockers, info = extract_layout_floors(msg)
    if not rooms:
        print('[layout] 警告：没认出任何房间实体（EHDOEHGAENH==40 且 prefab 在自动房间表里）：spaceId=%s，跳过。%s' % (
            space, ('没贴图配置的房间类 prefab: %s' % info['unknown']) if info.get('unknown') else ''), flush=True); return
    zf = {f['i'] for f in floors if f.get('zone')}             # 独立区域（天宫 / 悬魂梯）：不进共用画幅，没有迷雾 / 连通分区
    main = [r for r in rooms if r['f'] not in zf]
    b = bounds_floors(main, {k: [m for m in ms if m.get('f') not in zf] for k, ms in marks.items()} if zf else marks)
    # 画幅只按主体房间算（tight）：几何配置写了 canvas=rooms（云南虫谷），或者老算法的画幅大到浏览器解不动（CANVAS_MAX_PX 兜底）。
    # 云南虫谷 90032 原来是 1570x1766m = 每层 3.1 万 x 3.5 万像素 / 17MB：天宫场景在 1km 外，地面入口 / 商店标记又在 500m 外。
    # tight 时每层底图另按自己的包围盒裁（floors[i].ib），前端按世界坐标摆。
    tight = family_cfg(msg).get('canvas') == 'rooms' or (b[1] - b[0]) * (b[3] - b[2]) * S * S > CANVAS_MAX_PX
    if tight: b = bounds_rooms(main, TIGHT_PAD)
    fog = None; nav = None; stairs = []
    try: outside = outside_info(msg, floors)
    except Exception as e:
        print('[outside] 外景底图失败: %r' % (e,), flush=True); outside = None
    bbs = {}                              # 每层自己的包围盒（世界坐标，房间占地 ∪ 该层标记，外扩 BB_PAD 米）：总览视图按它裁底图、排版
    def _bb(f, x0, x1, z0, z1):
        o = bbs.get(f)
        bbs[f] = [x0, x1, z0, z1] if o is None else [min(o[0], x0), max(o[1], x1), min(o[2], z0), max(o[3], z1)]
    for r in rooms:
        cw, ch = CELLS[r['name']]
        _bb(r['f'], *FL.footprint(r['x'], r['z'], r['yaw'], cw * CELL_M, ch * CELL_M, BM.OFF.get(r['name'], (0.0, 0.0))))
    for ms in marks.values():
        for m in ms:
            if m.get('f') in bbs and not tight and m['f'] not in zf: _bb(m['f'], m['x'], m['x'], m['z'], m['z'])   # tight / 独立区域：只按房间占地
    own = {f for f in bbs if tight or f in zf}     # 这些层的底图按自己的包围盒裁（不是整张共用画幅）
    bbs = {f: [round(o[0] - BB_PAD, 2), round(o[1] + BB_PAD, 2), round(o[2] - BB_PAD, 2), round(o[3] + BB_PAD, 2)] if f in own else
              [round(max(b[0], o[0] - BB_PAD), 2), round(min(b[1], o[1] + BB_PAD), 2), round(max(b[2], o[2] - BB_PAD), 2), round(min(b[3], o[3] + BB_PAD), 2)]
           for f, o in bbs.items()}
    ibs = {f: (bbs[f], min(S, BASE_MAX_PX / max(bbs[f][1] - bbs[f][0], bbs[f][3] - bbs[f][2]))) for f in own}   # 楼层 -> (底图世界范围, 像素/米)：长边不超过 BASE_MAX_PX
    try:                                  # 迷雾：每层的地面掩膜（0.5m 网格，三层共 ≈0.1s）+ 房间占地；换布局 = 新的空白探索记录
        masks = {f['i']: FG.floor_mask(BM.compose, *floor_layers(rooms, blockers, f['i']), b) for f in floors if f['rooms'] and f['i'] not in zf}
        fps = {}
        for r in main:
            cw, ch = CELLS[r['name']]
            fps.setdefault(r['f'], []).append(FL.footprint(r['x'], r['z'], r['yaw'], cw * CELL_M, ch * CELL_M, BM.OFF.get(r['name'], (0.0, 0.0))))
        fog = FG.Fog(b, masks, fps, r=FOG_OPT['r'], room=FOG_OPT['room'])
    except Exception as e:
        print('[fog] 地面掩膜生成失败，本局不带迷雾: %r' % (e,), flush=True); masks = fps = None
    try:                                  # 楼梯配对（见 stairs.py）+ 连通分区：楼梯口 / 宝箱各带一个分区号 c，前端选路用
        stairs = ST.links(rooms, floors, CELLS, CELL_M)
        ST.number(stairs, floors)             # 每层独立编号 B3-1、B3-2…（总览视图的连线 / 标签用）
        _, probs = ST.verify(rooms, floors, CELLS, CELL_M, FL.footprint, BM.OFF)
        for q in probs: print('[stairs] 配对互验有出入: %s' % q, flush=True)
        if masks:
            nav = ST.Nav(b, masks, {f: ST.door_lines([q for q in blockers if q['f'] == f], BM.HALF, BM.DOOR_W) for f in masks}, FG.CELL, fps)
            for s in stairs:
                for e in s['ends']: e['c'] = nav.comp(e['f'], e['x'], e['z'])
            for ms in marks.values():
                for m in ms: m['c'] = nav.comp(m['f'], m['x'], m['z']) if m.get('f') is not None else None
    except Exception as e:
        print('[stairs] 楼梯 / 连通分区生成失败，本局不带楼梯标注: %r' % (e,), flush=True); stairs = []; nav = None
    with LOCK:
        GAME.layout_ver += 1; ver = GAME.layout_ver
        GAME.rooms, GAME.ent, GAME.base = rooms, ent, None; GAME.tpl = template_ids(msg); GAME.nuo_dirty = True
        GAME.floors = floors; GAME.bases = {}; GAME.my_floor = None; GAME.fog = fog; GAME.nav = nav; GAME.my_comp = None
        if GAME.pos:
            GAME.my_floor = GAME.pos['f'] = FL.floor_at(floors, GAME.pos['x'], GAME.pos['y'], GAME.pos['z'])
            _own_comp(GAME, GAME.pos['x'], GAME.pos['y'], GAME.pos['z'])
            if fog and GAME.my_floor is not None: fog.reveal(GAME.my_floor, GAME.pos['x'], GAME.pos['y'], GAME.pos['z'], floors[GAME.my_floor]['y'])
        fl = [dict(f, base=None, bb=bbs.get(f['i'])) for f in floors]
        for f, (ib, s_) in ibs.items(): fl[f]['ib'] = ib      # 有 ib 的层：底图只覆盖 ib 这块世界范围（前端按它摆，不是铺满共用画幅）
        if outside: fl[outside['f']]['out'] = outside
        GAME.layout = {'ver': ver, 'X0': b[0], 'X1': b[1], 'Z0': b[2], 'Z1': b[3], 'S': S,
                       'W': int((b[1] - b[0]) * S), 'H': int((b[3] - b[2]) * S),
                       'marks': marks, 'sprites': sprite_info(), 'spaceId': space,
                       'rooms': len({r['id'] for r in rooms}), 'base': None, 'floors': fl,
                       'stairs': stairs, 'stairCost': ST.STAIR_COST}
        if fog: GAME.layout['fog'] = fog.info()       # 前端据此建迷雾画布；没有这个键 = 不支持迷雾（按钮不出现）
        GAME.layout.update(layout_meta(msg, rooms, True, src, raw))
        GAME.items_dirty = GAME.chest_dirty = True
        lay = dict(GAME.layout)
    save_layout_cache(lay, blockers, raw)
    print('[layout] v%d 多层 rooms=%d blockers=%d %s spaceId=%s' % (ver, lay['rooms'], len(blockers), {k: len(v) for k, v in marks.items()}, space), flush=True)
    for f in floors:
        print('[layout]   楼层 %d %-3s y=%8.2f 房间贴图 %d%s' % (f['i'], f['label'], f['y'], f['rooms'], '（无房间实体，只有标记）' if f['ground'] else ''), flush=True)
    for s in stairs:
        lo, hi = s['ends']
        print('[stairs]   %s id=%s  %s(%.1f,%.1f) 分区%s  <->  %s(%.1f,%.1f) 分区%s' % (s['kn'], s['id'], hi.get('tag'), hi['x'], hi['z'], hi.get('c'),
                                                                                  lo.get('tag'), lo['x'], lo['z'], lo.get('c')), flush=True)
    if info['guessed']: print('[layout]   占地按贴图尺寸推测的新房型: %s' % info['guessed'], flush=True)
    for w in lay.get('warn') or []: print('[layout]   警告：%s' % w, flush=True)
    if info['skipped']: print('[layout]   警告：缺贴图、用占位块画的房型: %s' % info['skipped'], flush=True)
    if info.get('unknown'): print('[layout]   警告：房间类实体但配置表没填小地图贴图，没画: %s' % info['unknown'], flush=True)
    if info.get('unresolved'): print('[layout]   提示：跨层房型没有登记锚点，按默认“实体标高 = 最低层、其余往上排”处理: %s' % info['unresolved'], flush=True)
    print('[layout]   地图猜测: %s（来源 %s）' % (lay.get('map'), src), flush=True)
    HUB.publish('layout', lay)
    def work():
        for f in floors:
            if not f['rooms']: continue
            t = time.time(); rs, bl = floor_layers(rooms, blockers, f['i'])
            try: data = build_base(rs, *((ibs[f['i']][0], bl, 'v2' + FLOOR_VER, ibs[f['i']][1]) if f['i'] in ibs else (b, bl, 'v2' + FLOOR_VER)))
            except Exception as e:
                print('[base] 楼层 %s 生成失败: %r' % (f['label'], e), flush=True); continue
            url = '/base.jpg?v=%d&s=%s&f=%d' % (ver, space, f['i'])
            with LOCK:
                if GAME.layout_ver != ver: return
                GAME.bases[f['i']] = data; GAME.layout['floors'][f['i']]['base'] = url
            print('[base] v%d 楼层 %s %.0f KB, %.2fs' % (ver, f['label'], len(data) / 1024, time.time() - t), flush=True)
            HUB.publish('base', {'ver': ver, 'url': url, 'f': f['i']})
    threading.Thread(target=work, daemon=True).start()

def template_ids(msg):
    return {(e.get('GBKPIAPPCME') or [None])[0] for e in msg.get('KMMNMELFDOI', []) if LP.is_placeholder(*LP._v3(e.get('HOCJJPLIFDP'))[::2])}

def needs_floors(msg):
    """布局判定（按数据，不看是哪张图）：
      没有门连接表 CPHMHCPHKIN                         -> 多层那套（EHDOEHGAENH==40 + 自动房间表，按 y 聚类分层）
      有门连接表，但房间里有跨层房型（多张贴图）或标高不止一层 -> 也走多层那套（蜀道式只会画一层、每个房间一张贴图）
      有门连接表、单层、每个房间一张贴图               -> 蜀道式（原逻辑）"""
    if not msg.get('CPHMHCPHKIN'): return '没有门连接表'
    ys = []; multi = set()
    for e in msg.get('KMMNMELFDOI', []):
        pid = (e.get('PBNJGHJGPLN') or [0])[0]
        if (e.get('EHDOEHGAENH') or [0])[0] != FL.K_ROOM or pid not in ROOM_PREFABS: continue
        x, y, z = LP._v3(e.get('HOCJJPLIFDP'))
        if LP.is_placeholder(x, z): continue
        ys.append(y)
        if len(ROOM_PREFABS[pid]['tiles']) > 1: multi.add(ROOM_PREFABS[pid]['name'])
    if multi: return '有门连接表，但含跨层房型 %s' % sorted(multi)
    if len(FL.cluster(ys)) > 1: return '有门连接表，但房间分布在 %d 个标高' % len(FL.cluster(ys))
    return None

INJECT = []                           # --inject：测试用，往每份布局里塞几个假实体 [(pid, x, y, z)]；塞了就不写布局缓存
def inject_entities(msg):
    ents = msg.setdefault('KMMNMELFDOI', [])
    nid = max([(e.get('GBKPIAPPCME') or [0])[0] or 0 for e in ents] + [0])
    for pid, x, y, z in INJECT:
        nid += 1
        ents.append({'GBKPIAPPCME': [nid], 'PBNJGHJGPLN': [pid], 'IKDJIBBHJEA': [{}],
                     'HOCJJPLIFDP': [{'KJJAIIOLENN': [x], 'OAODCIEKHAH': [y], 'CFHCKMCEDLN': [z]}],
                     'EHDOEHGAENH': [(RD.PREFAB.get(pid) or {}).get('kind', 0)]})
        print('[inject] 测试实体 id=%s prefab=%s(%s) @ (%.1f, %.1f, %.1f)' % (nid, pid, DB.name.get(pid, '?'), x, y, z), flush=True)

def set_layout(msg, raw=None, src='live'):
    """raw = 原始 protobuf 字节（有的话落盘做缓存）；src = live（抓包）/ file（--layout）/ cache（磁盘缓存兜底）"""
    if INJECT: inject_entities(msg); raw = None        # raw=None -> save_layout_cache 不落盘，假实体不会污染缓存
    why = needs_floors(msg)
    if why:
        if msg.get('CPHMHCPHKIN'): print('[layout] %s -> 按多层关卡处理' % why, flush=True)
        return set_layout_floors(msg, raw, src)
    rooms, marks, ent, pool, space, blockers = extract_layout(msg)
    if not rooms:
        print('[layout] 警告：有门连接表，但没有一个房间 prefab 在自动房间表里：spaceId=%s，跳过' % space, flush=True); return
    b = bounds_of(rooms)
    with LOCK:
        GAME.layout_ver += 1; ver = GAME.layout_ver
        GAME.rooms, GAME.ent, GAME.base = rooms, ent, None; GAME.tpl = template_ids(msg); GAME.nuo_dirty = True
        GAME.floors = None; GAME.bases = {}; GAME.my_floor = None; GAME.fog = None; GAME.nav = None; GAME.my_comp = None
        if GAME.pos: GAME.pos.pop('f', None); GAME.pos.pop('c', None)
        GAME.layout = {'ver': ver, 'X0': b[0], 'X1': b[1], 'Z0': b[2], 'Z1': b[3], 'S': S,
                       'W': int((b[1] - b[0]) * S), 'H': int((b[3] - b[2]) * S),
                       'marks': marks, 'sprites': sprite_info(), 'spaceId': space,
                       'rooms': len(rooms), 'base': None}
        GAME.layout.update(layout_meta(msg, rooms, False, src, raw))
        GAME.items_dirty = GAME.chest_dirty = True
        lay = dict(GAME.layout)
    save_layout_cache(lay, blockers, raw)
    print('[layout] v%d rooms=%d blockers=%d %s spaceId=%s 地图猜测: %s（来源 %s）' % (ver, len(rooms), len(blockers), {k: len(v) for k, v in marks.items()}, space, lay.get('map'), src), flush=True)
    for w in lay.get('warn') or []: print('[layout]   警告：%s' % w, flush=True)
    HUB.publish('layout', lay)
    def work():
        t = time.time()
        try: data = build_base(rooms, b, blockers)
        except Exception as e:
            print('[base] 生成失败:', e, flush=True); return
        with LOCK:
            if GAME.layout_ver != ver: return
            GAME.base = (ver, data); GAME.layout['base'] = '/base.jpg?v=%d&s=%s' % (ver, GAME.layout.get('spaceId'))
        print('[base] v%d %.0f KB, %.2fs' % (ver, len(data) / 1024, time.time() - t), flush=True)
        HUB.publish('base', {'ver': ver, 'url': '/base.jpg?v=%d&s=%s' % (ver, GAME.layout.get('spaceId'))})
    threading.Thread(target=work, daemon=True).start()

# ---------------------------------------------------------------- JeUdp 下行重组
class Down:
    """下行数据包: [0]=校验 [1]=类型/flags [2:4]=seq(LE) ...
       flags: 低 4 位=4 数据；0x10=ACK；0x80=zstd；0x40=后面还有分片；0x20=续片(头 8 字节，否则 10 字节)"""
    def __init__(self):
        self.seen = set(); self.order = collections.deque(); self.frag = None
    def feed(self, p):
        t = p[1]; seq = p[2] | p[3] << 8
        if seq in self.seen: return None          # 可靠 UDP 的重传
        self.seen.add(seq); self.order.append(seq)
        if len(self.order) > 8192: self.seen.discard(self.order.popleft())
        if t & 0x20:
            if self.frag is None: return None
            self.frag[1] += p[8:]
            if t & 0x40: return None
            z, body = self.frag[0], bytes(self.frag[1]); self.frag = None
        else:
            body = p[10:]; z = t & 0x80
            if t & 0x40:
                self.frag = [z, bytearray(body)]; return None
        if z:
            try: body = zdec.decompress(body, max_output_size=32_000_000)
            except Exception: return None
        return body

FLOWS = {}
def udp_payload(key, pay):
    """任意 UDP 包 -> 完整的 cmd 852 消息体（不是则 None）。不按端口过滤：对局服端口每局都变。"""
    if len(pay) < 12: return None
    t = pay[1]
    if t & 0x0f != 4 or t & 0x10: return None
    d = FLOWS.get(key)
    if d is None:
        # 只有看起来像下行数据帧的才建流：channel=3 明文头 / zstd 魔数
        head = pay[10:14]
        if not (head[:2] == b'\x00\x03' or head == b'\x28\xb5\x2f\xfd'): return None
        if len(FLOWS) > 64: FLOWS.clear()
        d = FLOWS[key] = Down()
    body = d.feed(pay)
    if not body or body[:4] != b'\x00\x03\x03\x54': return None
    return body

# ---------------------------------------------------------------- cmd 852 -> 状态
def _vals(a):
    out = []
    for v in (a.get('JHBODKBIJPF') or []): out.extend(v if isinstance(v, list) else [v])
    return out

def apply_852(body, ts, key):
    try: msg = dec.decode('JNEHOJNBJPA', body[4:])
    except Exception: return
    now_ms = time.time() * 1000.0
    with LOCK:
        g = GAME
        if STAT['session'] != key:
            if STAT['session'] is not None:
                print('[session] 新对局连接 %s，清空动态状态' % (key,), flush=True)
                g.reset_dynamic(); HUB.publish('reset', {})
            STAT['session'] = key
        STAT['msgs'] += 1
        for r in msg.get('IPHHIBLGEOL', []):
            rid = (r.get('MGANIJPOKGJ') or [None])[0]
            lid = (r.get('GBKPIAPPCME') or [None])[0]
            kind = (r.get('HNBAFLEAHAE') or [None])[0]
            attrs = r.get('CEHIKADCFOG', [])
            if kind == K_GAME:                     # 对局实体：广播 / 地图事件只记原始值（“{0}获得了傩面”“隐域显现”走的应该是这里，格式待实测）
                for a in attrs:
                    k = (a.get('HHNFGDKELPA') or [None])[0]
                    if k == A_BROADCAST:
                        v = _vals(a); g.bcast.append(v); del g.bcast[:-20]
                        print('[event] BroadcastEvent %s' % v, flush=True)
                    elif k == A_MAPEVENTS:
                        v = _vals(a)
                        if v != g.mapev: g.mapev = v; g.nuo_dirty = True; print('[event] MapEvents %s' % v, flush=True)
                continue
            if kind == K_ACTOR:
                for a in attrs:                    # 背包：所有玩家都记（傩面在谁包里）
                    if (a.get('HHNFGDKELPA') or [None])[0] == A_BAG:
                        b = _bag_rids(a)
                        if b != g.bags.get(rid): g.bags[rid] = b; g.nuo_dirty = True
                if lid != UID: continue            # 其余只处理自己，不做其他玩家
                g.my_rid = rid
                for a in attrs:
                    k = (a.get('HHNFGDKELPA') or [None])[0]
                    if k == A_POS:
                        v = _vals(a); sc = (a.get('LDIPJIKLJFH') or [0])[0] or 1000
                        if len(v) >= 3: _own_pos(g, v[0] / sc, v[1] / sc, v[2] / sc, ts, now_ms)
                    elif k == A_MOVE:
                        v = _vals(a)               # [移动方向 xyz, 视线方向 xyz] ×10000
                        if len(v) >= 6 and (v[3] or v[5]) and g.pos:
                            g.pos['hd'] = round(math.atan2(v[3], v[5]), 3)
            elif kind in (K_MOVEITEM, K_ITEM):
                m = g.mv.get(rid)
                if m is None: m = g.mv[rid] = {'lid': lid}
                if lid: m['lid'] = lid
                if m['lid'] in g.hidden: g.hidden.discard(m['lid']); g.chest_dirty = True; print('[hidden] 布局实体 id=%s 又出现了（隐藏门 / 隐藏宝箱现身）' % m['lid'], flush=True)
                is_nuo = g.ent.get(m['lid']) in NUO_PID
                for a in attrs:
                    k = (a.get('HHNFGDKELPA') or [None])[0]
                    if k == A_POS:
                        v = _vals(a); sc = (a.get('LDIPJIKLJFH') or [0])[0] or 1000
                        if len(v) >= 3:
                            m['x'], m['y'], m['z'] = v[0] / sc, v[1] / sc, v[2] / sc
                            if 'val' in m: g.items_dirty = True
                    elif k == A_TELEPORT:
                        v = _vals(a); sc = (a.get('LDIPJIKLJFH') or [0])[0] or 100     # 运行期才摆到位的东西（虫谷宝椁：Position 是占位的 (10000,0,0)，真位置走 Teleport）
                        if len(v) >= 3:
                            m['x'], m['y'], m['z'] = v[0] / sc, v[1] / sc, v[2] / sc; g.chest_dirty = True
                            if 'val' in m: g.items_dirty = True
                    elif k == A_LIFE:
                        v = _vals(a)
                        if v and v[0] == 4: m['dead'] = 1
                    elif k == A_LIGHT:
                        v = _vals(a)
                        if v and m['lid'] is not None and m['lid'] not in g.tpl and g.lamps.get(m['lid']) != v[0]: g.lamps[m['lid']] = v[0]; g.nuo_dirty = True
                    elif k == A_GHOSTLOOP:
                        g.loop = _vals(a); g.nuo_dirty = True
                    elif k == A_FACE:
                        v = _vals(a)
                        if v != g.face: g.face = v; g.nuo_dirty = True; print('[nuo] 面具台属性 FaceInstallation = %s（lid=%s，格式待核对）' % (v, m['lid']), flush=True)
                    elif k == A_OBJVALUE:
                        v = _vals(a)
                        if v: m['val'] = v[0]; g.items_dirty = True
                    elif k == A_PICKUP:
                        v = _vals(a); m['holder'] = v[0] if v else 0; g.items_dirty = True
                    elif k == A_INCABINET:
                        v = _vals(a); m['cab'] = v[0] if v else 0; g.items_dirty = True
                    elif k == A_BOXSTATE:
                        v = _vals(a)               # [开箱者, 阶段(1开始 2进行 4完成 5结束), 进度%, ...]
                        if len(v) >= 2 and v[1] >= 6 and not v[0]: m['nospawn'] = 1      # [0, 6, …]：没人开、阶段 6，随后实体被移除 = 这个生成点本局没刷 / 被隐藏（以前被误记成“已开”）
                        elif len(v) >= 2 and v[1] >= 4:
                            cid = m['lid']; how = ''
                            if cid is None or cid in g.tpl:    # 运行期才刷出来的宝椁（昆仑 / 虫谷：布局里只有“宝箱生成点”，lid 是空的或指向模板实体）：按位置认最近的生成点
                                c2 = _spawn_chest(g, m)
                                if c2 is not None: cid = c2; how = '，按位置对到生成点'
                            if cid is not None and 'x' in m and abs(m['x']) < 5000 and not any(o[0] == cid for o in g.open_log):
                                g.open_log.append((cid, ts, m['x'], m['y'], m['z'])); del g.open_log[:-40]
                            if cid is None:            # 认不出是哪个：不记（以前会把 None 塞进 opened，chest_snapshot 排序时崩掉，推送线程就死了）
                                if not m.get('_warned'): m['_warned'] = 1; print('[chest] 有个宝箱开了，但它不是布局实体、附近也没有宝箱生成点（rid=%s），没法标' % rid, flush=True)
                            elif cid not in g.opened:
                                g.opened.add(cid); g.chest_dirty = True
                                print('[chest] id=%s 已开（协议 BoxState%s）' % (cid, how), flush=True)
                    elif k == A_BOXOPEN:
                        v = _vals(a)
                        if v and v[0] == 3 and m['lid'] not in g.opened:
                            g.opened.add(m['lid']); g.chest_dirty = True
                    elif k == A_DIG:
                        v = _vals(a)
                        if v and v[0] >= 2 and m['lid'] not in g.dug:
                            g.dug.add(m['lid']); g.chest_dirty = True
                if is_nuo: _nuo_seen(g, rid, m, ts)
        gone = []
        for v in msg.get('KGHDONLJCDP', []): gone.extend(v if isinstance(v, list) else [v])
        for rid in gone:
            m = g.mv.pop(rid, None)
            if m is None: continue
            g.items_dirty = True
            if rid in g.nuo: _nuo_gone(g, rid, m, ts)
            if m.get('dead') or m.get('nospawn'):      # 被服务器移除的布局实体 / 生成点（不是被人开掉的）：记成“隐藏 / 未刷出”
                hid = m['lid'] if (m.get('lid') is not None and m['lid'] not in g.tpl) else _spawn_chest(g, m)
                if hid is not None and hid not in g.opened and hid not in g.hidden:
                    g.hidden.add(hid); g.chest_dirty = True
                    print('[hidden] 布局实体 id=%s %s 被服务器移除（LifeState=4 / BoxState 阶段 6）：本局开场没刷出，或等机关触发' % (hid, DB.name.get(g.ent.get(hid), '')), flush=True)

def _bag_rids(a):
    """ActorBag 属性（MAFBGJDPKPH = 内嵌 protobuf：repeated 2 = 一格 {1: 格号, 2: 运行期实体 id, …}）-> 背包里的实体 id 列表"""
    out = []
    for blob in a.get('MAFBGJDPKPH') or []:
        try: raw = bytes.fromhex(blob) if isinstance(blob, str) else bytes(blob)
        except ValueError: continue
        for slot in _pb(raw).get(2, []):
            if isinstance(slot, str): slot = slot.encode('utf8')
            if isinstance(slot, (bytes, bytearray)):
                r = (_pb(slot).get(2) or [None])[0]
                if isinstance(r, int) and r: out.append(r)
    return out

def _mask_site(g):
    return next((s for s in (g.layout or {}).get('marks', {}).get('site', []) if s['t'] == 'mask'), None)

NUO_FROM_M, NUO_FROM_S, NUO_PLACE_M = 8.0, 90.0, 8.0      # 傩面出自哪口棺材：出现位置离“刚开的棺材”多近 / 多久之内；在面具台多近消失算“放上去了”
def _nuo_seen(g, rid, m, ts):
    """傩面实体（prefab 100254）有更新：第一次见就登记；第一次拿到真实坐标时找“刚开的棺材”"""
    n = g.nuo.get(rid)
    if n is None:
        n = g.nuo[rid] = {'t0': ts}
        print('[nuo] 发现傩面实体 rid=%s（lid=%s）' % (rid, m.get('lid')), flush=True)
    if 'from' not in n and 'x' in m and abs(m['x']) < 5000:
        best = None
        for cid, t, x, y, z in g.open_log:
            d = math.hypot(x - m['x'], z - m['z'])
            if ts - t <= NUO_FROM_S and d <= NUO_FROM_M and abs(y - m['y']) <= 6 and (best is None or d < best[0]): best = (d, cid)
        n['from'] = best[1] if best else None; n['at'] = (round(m['x'], 1), round(m['y'], 1), round(m['z'], 1))
        print('[nuo] 傩面 rid=%s 出现在 %s：%s' % (rid, n['at'], ('出自棺材 id=%s（%.1fm 内刚开）' % (best[1], best[0])) if best else '附近没有刚开的棺材（来源不明）'), flush=True)
    g.nuo_dirty = True

def _nuo_gone(g, rid, m, ts):
    """傩面实体被移除：在面具台附近消失（它自己的坐标，或拿着它的是我而我在面具台旁）= 推断“已放上面具台”"""
    n = g.nuo[rid]; n['gone'] = ts; s = _mask_site(g); near = False
    if s:
        if 'x' in m and abs(m['x']) < 5000: near = math.hypot(m['x'] - s['x'], m['z'] - s['z']) <= NUO_PLACE_M
        mine = (m.get('holder') and m.get('holder') == g.my_rid) or rid in g.bags.get(g.my_rid, [])
        if not near and mine and g.pos: near = math.hypot(g.pos['x'] - s['x'], g.pos['z'] - s['z']) <= NUO_PLACE_M
    n['placed'] = bool(near); g.nuo_dirty = True
    print('[nuo] 傩面 rid=%s 消失：%s' % (rid, '在面具台旁 → 记为已放入（按位置推断）' if near else '不在面具台旁（卖掉 / 带出 / 未知）'), flush=True)

def nuo_snapshot(g):
    """傩面进度（前端：面具台文案 x/3、右栏一行、天宫按钮点亮）+ 悬魂梯灯状态。
    src：'tpl' = 布局里有傩面模板实体（本图会出，实体一刷出来就能跟）；'seen' = 已经见到实体；None = 这份数据里没有傩面机制"""
    tpl = any(g.ent.get(i) in NUO_PID for i in g.tpl)
    its = []; cnt = collections.Counter()
    held_any = {r for b in g.bags.values() for r in b}
    cname = {c['id']: c.get('n') for c in (g.layout or {}).get('marks', {}).get('chest', [])}
    for rid, n in g.nuo.items():
        m = g.mv.get(rid); it = {'id': rid}
        if m is None: st = 'placed' if n.get('placed') else 'gone'
        else:
            h = m.get('holder') or 0
            st = 'cab' if m.get('cab') else 'mine' if (h and h == g.my_rid) or rid in g.bags.get(g.my_rid, []) else 'held' if h or rid in held_any else 'ground'
            if 'x' in m and abs(m['x']) < 5000:
                it.update(x=round(m['x'], 2), y=round(m['y'], 1), z=round(m['z'], 2))
                if g.floors: it['f'] = FL.floor_at(g.floors, m['x'], m['y'], m['z'])
        it['st'] = st; cnt[st] += 1
        if n.get('from') is not None: it['from'] = n['from']; it['fromN'] = cname.get(n['from']) or DB.name.get(g.ent.get(n['from'])) or '棺材'
        its.append(it)
    have = cnt['placed'] + cnt['mine'] + cnt['held']
    lamp_ids = [s['id'] for s in (g.layout or {}).get('marks', {}).get('site', []) if s['t'] == 'slamp']   # LightState 很多实体都有（房间灯光），只要悬魂梯灯
    return {'need': NUO_NEED, 'src': 'seen' if g.nuo else 'tpl' if tpl else None, 'seen': len(g.nuo), 'have': have,
            'placed': cnt['placed'], 'mine': cnt['mine'], 'held': cnt['held'], 'ground': cnt['ground'], 'cab': cnt['cab'], 'lost': cnt['gone'],
            'items': its, 'face': g.face, 'lamps': {i: g.lamps[i] for i in lamp_ids if i in g.lamps}, 'loop': g.loop, 'mapev': g.mapev}

def _spawn_chest(g, m, tol=4.0):
    """运行期宝椁 m（有坐标的话）-> 最近的“宝箱生成点”标记的布局 id；4m 内没有返回 None"""
    if 'x' not in m or not g.layout: return None
    best = None
    for c in g.layout['marks'].get('chest', []):
        if not c.get('spawn') or ('y' in c and abs(c['y'] - m['y']) > tol): continue
        d = math.hypot(c['x'] - m['x'], c['z'] - m['z'])
        if d <= tol and (best is None or d < best[0]): best = (d, c['id'])
    return best[1] if best else None

def _own_comp(g, x, y, z):
    """自己所在的连通分区（贴近楼面时才更新；楼梯半空 / 跳起时保持上一次的）。换层后第一次落到楼面之前是 None"""
    f = g.my_floor
    if g.nav is None or f is None: g.my_comp = None
    elif abs(y - g.floors[f]['y']) <= FG.Y_TOL:
        c = g.nav.comp(f, x, z)
        if c is not None: g.my_comp = (f, c)
    if g.my_comp and g.my_comp[0] != f: g.my_comp = None
    if g.pos is not None: g.pos['c'] = g.my_comp[1] if g.my_comp else None

def _own_pos(g, x, y, z, ts, now_ms):
    brk = False
    if g.pos is not None:
        dx, dz, dy = x - g.pos['x'], z - g.pos['z'], y - g.pos['y']
        brk = dx * dx + dz * dz > 40 * 40 or abs(dy) > 60       # 传送 / 上下层切换
    hd = g.pos.get('hd') if g.pos else None
    g.pos = {'x': round(x, 3), 'y': round(y, 2), 'z': round(z, 3), 'w': round(now_ms, 1), 'ts': ts, 'hd': hd}
    pt = [g.pos['x'], g.pos['z'], g.pos['w']]
    if g.floors:                                   # 多层关卡：坐标和轨迹点带楼层下标
        g.my_floor = FL.floor_at(g.floors, x, y, z, g.my_floor)
        g.pos['f'] = g.my_floor; pt.append(g.my_floor)
        _own_comp(g, x, y, z)
        if g.fog and g.my_floor is not None:       # 迷雾：贴近楼面时揭示周围（内部按移动 1m 节流）
            g.fog.reveal(g.my_floor, x, y, z, g.floors[g.my_floor]['y'])
    if brk: g.trail.append(None); g.pending.append(None)
    g.trail.append(pt); g.pending.append(pt)
    if len(g.trail) > 6000: del g.trail[:1000]
    g.pos_times.append(now_ms); g.n_pos += 1

def items_snapshot(g):
    out = []
    for rid, m in g.mv.items():
        if 'x' not in m: continue
        pid = g.ent.get(m.get('lid'))
        # 只认服务器下发的 ObjValue：随身装备（琵琶/铲子等）没有该属性，配置表里的数是商店价，不算战利品
        v = m.get('val'); src = 'pkt'
        if not v or v <= 0: continue
        holder = m.get('holder') or 0
        st = 2 if m.get('cab') else (1 if holder else 0)   # 0 地上  1 被拿着  2 已入柜
        out.append({'id': rid, 'pid': pid, 'n': DB.name.get(pid) or ('#%s' % pid), 'v': v,
                    'x': round(m['x'], 2), 'y': round(m['y'], 1), 'z': round(m['z'], 2),
                    'st': st, 'mine': bool(holder and holder == g.my_rid), 'src': src})
        if g.floors: out[-1]['f'] = FL.floor_at(g.floors, m['x'], m['y'], m['z'])
    out.sort(key=lambda i: -i['v'])
    return out

def chest_snapshot(g):
    op = {c for c in g.opened if c is not None}
    for cid, val in g.manual.items():
        (op.add if val else op.discard)(cid)
    cids = {c['id'] for c in (g.layout or {}).get('marks', {}).get('chest', [])}
    # park：布局里有这口棺材，但它的运行期实体位置被停在场外（Position = (10000,0,0)，虫谷巨椁）——还没现身，疑似要先激活机关
    park = sorted({m['lid'] for m in g.mv.values() if m.get('lid') in cids and abs(m.get('x', 0)) >= 5000} - op)
    return {'opened': sorted(op), 'auto': sorted(c for c in g.opened if c is not None), 'dug': sorted(d for d in g.dug if d is not None),
            'hid': sorted(h for h in g.hidden if h not in op), 'park': park}

def stat_snapshot(g):
    now = time.time(); now_ms = now * 1000
    hz = sum(1 for t in g.pos_times if now_ms - t <= 3000) / 3.0
    return {'now': round(now_ms, 1), 'pkt_age': round(now - STAT['last_pkt_wall'], 2) if STAT['last_pkt_wall'] else -1,
            'cap': datetime.datetime.fromtimestamp(STAT['last_pkt_ts']).strftime('%H:%M:%S') if STAT['last_pkt_ts'] else '',
            'hz': round(hz, 1), 'n_pos': g.n_pos, 'pkts': STAT['pkts'], 'msgs': STAT['msgs'],
            'mode': STAT['mode'], 'done': STAT['done'], 'uid': UID}

def hello_snapshot():
    with LOCK:
        g = GAME
        return {'layout': g.layout, 'pos': g.pos, 'trail': g.trail[-3000:], 'items': items_snapshot(g),
                'chest': chest_snapshot(g), 'nuo': nuo_snapshot(g), 'stat': stat_snapshot(g), 'fog': g.fog.snapshot() if g.fog else None}

def pump():
    """30Hz 合并推送：坐标立即发（最多延迟 33ms），物品/宝箱变化限 5Hz，状态 1Hz"""
    last_items = last_stat = last_fog = 0.0
    while True:
        time.sleep(1 / 30)
        now = time.time(); evs = []
        with LOCK:
            g = GAME
            if g.pending:
                evs.append(('pos', {'p': g.pos, 'pts': g.pending})); g.pending = []
            if g.items_dirty and now - last_items > 0.2:
                g.items_dirty = False; last_items = now; evs.append(('items', items_snapshot(g)))
            if g.chest_dirty:
                g.chest_dirty = False; evs.append(('chest', chest_snapshot(g)))
            if g.nuo_dirty:
                g.nuo_dirty = False; evs.append(('nuo', nuo_snapshot(g)))
            if g.fog and g.fog.dirty and now - last_fog > 0.2:      # 迷雾：只发变化的矩形，限 5Hz
                last_fog = now; evs.append(('fog', {'ver': g.layout_ver, 'p': g.fog.patches()}))
            if now - last_stat > 1.0:
                last_stat = now; evs.append(('stat', stat_snapshot(g)))
        for e, d in evs: HUB.publish(e, d)

# ---------------------------------------------------------------- TCP：布局 ZIP
class TcpWatch:
    """重组 TCP 流，找携带布局的 ZIP（PK\\x03\\x04 … PK\\x05\\x06）。没出现 ZIP 头的流不留缓存。"""
    def __init__(self, on_layout=None):
        self.flows = {}; self.seen = set()
        self.on_layout = on_layout        # (msg, raw) -> None；不给 = 实时地图的默认处理（追赶阶段只记最新一份，否则立刻画）
    def feed(self, key, seq, pay):
        if not pay: return
        f = self.flows.get(key)
        if f is None:
            if len(self.flows) > 256: self.flows.clear()
            f = self.flows[key] = {'next': seq, 'segs': {}, 'buf': bytearray(), 'scan': 0}
        if seq == f['next']:
            f['buf'] += pay; f['next'] = (f['next'] + len(pay)) & 0xffffffff
            while f['next'] in f['segs']:
                seg = f['segs'].pop(f['next']); f['buf'] += seg; f['next'] = (f['next'] + len(seg)) & 0xffffffff
        elif (seq - f['next']) & 0xffffffff < 0x40000000:
            f['segs'][seq] = pay
            if len(f['segs']) > 3000: del self.flows[key]
            return
        else:
            return                                   # 重传的旧段
        self.scan(f)
    def scan(self, f):
        buf = f['buf']
        while True:
            off = buf.find(b'PK\x03\x04')
            if off < 0:
                if len(buf) > 3: del buf[:-3]
                f['scan'] = 0; return
            if off > 0: del buf[:off]; f['scan'] = 0
            eocd = buf.find(b'PK\x05\x06', f['scan'])
            if eocd < 0 or len(buf) < eocd + 22:
                if eocd < 0: f['scan'] = max(0, len(buf) - 3)
                if len(buf) > 8_000_000: del buf[:4]; f['scan'] = 0   # 误命中的假 ZIP 头
                return
            clen = struct.unpack('<H', buf[eocd+20:eocd+22])[0]
            blob = bytes(buf[:eocd + 22 + clen])
            if self.try_zip(blob):
                del buf[:eocd + 22]; f['scan'] = 0
            else:
                f['scan'] = eocd + 4
    def try_zip(self, blob):
        try:
            z = zipfile.ZipFile(io.BytesIO(blob)); data = z.read(z.namelist()[0])
        except Exception:
            return False
        h = hashlib.md5(data).hexdigest()
        if h in self.seen: return True
        try: msg = LP.decode_bytes(data)
        except Exception: return True
        if msg.get('KMMNMELFDOI'):
            self.seen.add(h)
            if self.on_layout: self.on_layout(msg, data)
            elif CATCHUP['on']: CATCHUP['msg'] = (msg, data); CATCHUP['n'] += 1     # 启动追赶：只记最新的布局，追上后再画
            else: set_layout(msg, data)
        return True

TCPW = TcpWatch()
# --follow 启动时文件里往往已经有好几局（实测 255MB / 7 局）。以前把每一局的布局都画一遍、每一局的 852 消息都解一遍（5.7s，
# 其中 80% 花在早就结束的对局上），期间页面上旧地图一张张闪过。现在“追赶阶段”只重组 TCP 找布局（≈1s），UDP 先攒着：
# 每发现一份新布局，就把它之前 KEEP_BEFORE 秒以前攒的包丢掉（那是上一局的）；读到文件末尾后只画最后一份布局、只解最后一局的包。
CATCHUP = {'on': False, 'msg': None, 'n': 0}
KEEP_BEFORE = 60.0            # 布局包之前保留多少秒的 UDP（对局连接都是在布局下发之后才建的，留 60s 余量）
CATCHUP_MAX = 96 << 20        # 攒的 UDP 超过这么多字节（一直没见到布局）就放弃快速启动，按老办法全量处理

# ---------------------------------------------------------------- pcap 读取（增量 tail）
def pcap_records(path, follow, stop):
    """增量读取：只读新追加的字节（v1 每 0.3s 把整个文件重读一遍）"""
    while not os.path.exists(path):
        if stop.is_set(): return
        time.sleep(0.2)
    f = open(path, 'rb'); buf = bytearray(); endian = None; nano = False; link = 1; idle = 0.0; caught = False
    try: ino = os.stat(path).st_ino
    except OSError: ino = None
    while not stop.is_set():
        # 抓包文件被重建（新开一局重启 tcpdump）时必须立刻从头读，
        # 否则会从旧偏移继续读，把新文件开头的布局包漏掉（用上一局的布局画图）。
        try:
            st = os.stat(path)
            if st.st_ino != ino or st.st_size < f.tell():
                f.close(); f = open(path, 'rb'); buf = bytearray(); endian = None; ino = st.st_ino
                print('[pcap] 文件被重写，从头读取', flush=True)
        except OSError:
            pass
        chunk = f.read(1 << 20)
        if chunk:
            buf += chunk; idle = 0.0
        else:
            if not follow: return
            if not caught: caught = True; yield None     # 哨兵：已读到文件末尾（启动追赶结束），只给一次
            time.sleep(0.01); idle += 0.01
            if idle > 1.0:                           # 文件被截断/重新开始抓
                idle = 0.0
                try:
                    if os.path.getsize(path) < f.tell():
                        f.close(); f = open(path, 'rb'); buf = bytearray(); endian = None
                        print('[pcap] 文件被重写，从头读取', flush=True)
                except OSError: pass
            continue
        off = 0
        if endian is None:
            if len(buf) < 24: continue
            magic = bytes(buf[:4])
            if magic in (b'\xd4\xc3\xb2\xa1', b'\x4d\x3c\xb2\xa1'): endian = '<'
            elif magic in (b'\xa1\xb2\xc3\xd4', b'\xa1\xb2\x3c\x4d'): endian = '>'
            else: raise SystemExit('不是 pcap 文件（pcapng 请用 tcpdump -w 或 editcap -F pcap 转换）: %r' % magic)
            nano = magic in (b'\x4d\x3c\xb2\xa1', b'\xa1\xb2\x3c\x4d')
            link = struct.unpack(endian + 'I', buf[20:24])[0]; off = 24
        n = len(buf)
        while off + 16 <= n:
            ts, tu, incl, _ = struct.unpack_from(endian + 'IIII', buf, off)
            if off + 16 + incl > n: break
            pkt = bytes(buf[off + 16: off + 16 + incl]); off += 16 + incl
            yield ts + tu / (1e9 if nano else 1e6), link, pkt
        del buf[:off]

def parse_ip(link, pkt):
    if link == 1:
        if len(pkt) < 14: return None
        eth = struct.unpack('>H', pkt[12:14])[0]; o = 14
        if eth == 0x8100: o += 4; eth = struct.unpack('>H', pkt[o-2:o])[0]
        if eth != 0x0800: return None
    elif link == 0: o = 4
    elif link in (12, 101): o = 0
    elif link == 113: o = 16
    else: return None
    if len(pkt) < o + 20 or pkt[o] >> 4 != 4: return None
    ihl = (pkt[o] & 0xf) * 4; proto = pkt[o + 9]; t = o + ihl
    src, dst = pkt[o+12:o+16], pkt[o+16:o+20]
    if proto == 17:
        if len(pkt) < t + 8: return None
        sp, dp = struct.unpack('>HH', pkt[t:t+4])
        return 'udp', (src, sp, dst, dp), 0, pkt[t+8:]
    if proto == 6:
        if len(pkt) < t + 20: return None
        sp, dp, seq = struct.unpack('>HHI', pkt[t:t+8])
        return 'tcp', (src, sp, dst, dp), seq, pkt[t + (pkt[t+12] >> 4) * 4:]
    return None

RESTART = threading.Event()
FAST_START = True             # --full-scan 关掉

def feed(path, replay, pace, from_hms, loop, until_hms=None):
    first = True
    while True:
        if not first:                                # 重播：清空动态状态，布局/底图保留
            print('[replay] 重新开始', flush=True)
            with LOCK:
                GAME.reset_dynamic(); STAT['session'] = None; STAT['pkts'] = STAT['msgs'] = 0
                FLOWS.clear(); TCPW.flows.clear()
            HUB.publish('reset', {})
        first = False
        RESTART.clear(); STAT['done'] = False
        t0 = wall0 = None; from_ts = None; until_ts = None; day = None
        held = collections.deque(); held_bytes = 0; seen_n = 0; t_start = time.time()
        CATCHUP.update(on=(not replay and FAST_START), msg=None, n=0)
        def flush(why):
            nonlocal held_bytes
            CATCHUP['on'] = False; msg, n = CATCHUP['msg'], len(held); CATCHUP['msg'] = None
            if msg is not None: set_layout(*msg)
            for ts_, key_, pay_ in held:
                STAT['pkts'] += 1; STAT['last_pkt_ts'] = ts_
                body_ = udp_payload(key_, pay_)
                if body_: apply_852(body_, ts_, key_)
            held.clear(); held_bytes = 0; STAT['last_pkt_wall'] = time.time()
            print('[follow] %s：%.2fs，跳过了 %d 份旧布局，补放最后一局的 UDP %d 个' % (why, time.time() - t_start, max(0, CATCHUP['n'] - 1), n), flush=True)
        for rec in pcap_records(path, not replay, RESTART):
            if rec is None:                          # 读到文件末尾
                if CATCHUP['on']: flush('已追上抓包文件末尾')
                elif not replay and t_start: print('[follow] 已追上抓包文件末尾：%.2fs（全量处理）' % (time.time() - t_start), flush=True)
                t_start = 0
                load_cached_layout('抓包文件里没有布局包（抓包是进图之后才开始的？）')
                continue
            ts, link, pkt = rec
            if day is None:
                day = datetime.date.fromtimestamp(ts)
                if from_hms:
                    hh, mm, ss = [int(x) for x in from_hms.split(':')]
                    from_ts = datetime.datetime.combine(day, datetime.time(hh, mm, ss)).timestamp()
                if until_hms:
                    hh, mm, ss = [int(x) for x in until_hms.split(':')]
                    until_ts = datetime.datetime.combine(day, datetime.time(hh, mm, ss)).timestamp()
            r = parse_ip(link, pkt)
            if not r: continue
            proto, key, seq, pay = r
            if proto == 'tcp':                       # 布局 ZIP 不受 --from 影响，保证能拿到底图
                TCPW.feed(key, seq, pay); continue
            if from_ts and ts < from_ts: continue
            if until_ts and ts > until_ts: break     # --until：回放到这一刻停住（状态保留，方便对着某个瞬间看 / 截图）
            if CATCHUP['on']:                        # 启动追赶：UDP 先攒着，新布局出现就丢掉上一局的
                if CATCHUP['n'] != seen_n:
                    seen_n = CATCHUP['n']
                    while held and held[0][0] < ts - KEEP_BEFORE: held_bytes -= len(held.popleft()[2])
                held.append((ts, key, pay)); held_bytes += len(pay)
                if held_bytes > CATCHUP_MAX: flush('一直没见到布局包，改回全量处理')
                continue
            if replay and pace > 0:
                if t0 is None: t0, wall0 = ts, time.time()
                delay = (ts - t0) / pace - (time.time() - wall0)
                while delay > 0 and not RESTART.is_set():
                    time.sleep(min(delay, 0.05)); delay = (ts - t0) / pace - (time.time() - wall0)
            STAT['pkts'] += 1; STAT['last_pkt_wall'] = time.time(); STAT['last_pkt_ts'] = ts
            body = udp_payload(key, pay)
            if body:
                if replay and GAME.layout is None: load_cached_layout('回放已经有对局数据，但还没见到布局包')
                apply_852(body, ts, key)
        if not replay: return
        load_cached_layout('回放的抓包里没有布局包')
        if RESTART.is_set(): continue
        STAT['done'] = True
        print('[replay] 回放结束：位置推送 %d 次，852 消息 %d 条（页面上点 ↻ 可重播）' % (GAME.n_pos, STAT['msgs']), flush=True)
        if loop: time.sleep(3.0)
        else: RESTART.wait()

# ---------------------------------------------------------------- HTTP
class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, TimeoutError)): return
        super().handle_error(request, client_address)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, ctype, body, cache='no-store'):
        self.send_response(code); self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body))); self.send_header('Cache-Control', cache)
        self.end_headers(); self.wfile.write(body)
    def _json(self, obj): self._send(200, 'application/json', json.dumps(obj, ensure_ascii=False).encode())
    def do_GET(self):
        u = urlparse(self.path); path = u.path; q = parse_qs(u.query)
        try:
            if path == '/':
                self._send(200, 'text/html; charset=utf-8', open(HTML_PATH, 'rb').read())
            elif path == '/events': self.sse()
            elif path == '/base.jpg':
                if 'f' in q:                             # 多层关卡：按楼层取
                    try: data = GAME.bases.get(int(q['f'][0]))
                    except ValueError: data = None
                    if not data: return self._send(404, 'text/plain', b'no base for this floor')
                    return self._send(200, 'image/jpeg', data, 'no-store')
                b = GAME.base
                if not b: return self._send(404, 'text/plain', b'no base yet')
                self._send(200, 'image/jpeg', b[1], 'no-store')
            elif path.startswith('/sprite/'):
                m = META.get(path[8:].split('.')[0])
                f = ROOT + '/maps/prop_render/%s.png' % m['file'] if m else None
                if not f or not os.path.exists(f): return self._send(404, 'text/plain', b'')
                self._send(200, 'image/png', open(f, 'rb').read(), 'max-age=86400')
            elif path.startswith('/icon/'):
                f = ROOT + '/maps/prop_icons/' + os.path.basename(path)
                if not f.endswith('.png') or not os.path.exists(f): return self._send(404, 'text/plain', b'')
                self._send(200, 'image/png', open(f, 'rb').read(), 'max-age=86400')
            elif path.startswith('/outside/'):           # 外景底图（原始贴图，前端按世界坐标摆）
                n = os.path.basename(path)
                f = RD.TILES + '/' + n
                if not n.startswith('ui_') or not n.endswith('.png') or not os.path.exists(f): return self._send(404, 'text/plain', b'')
                self._send(200, 'image/png', open(f, 'rb').read(), 'max-age=86400')
            elif path == '/toggle':
                try: cid = int(q.get('id', ['0'])[0])
                except ValueError: cid = 0
                with LOCK:
                    cur = GAME.manual.get(cid, cid in GAME.opened)
                    GAME.manual[cid] = not cur; GAME.chest_dirty = True
                print('[chest] 手动切换 id=%s -> %s' % (cid, '已开' if not cur else '未开'), flush=True)
                self._json({'id': cid, 'opened': not cur})
            elif path == '/restart':
                RESTART.set(); self._json({'ok': True})
            elif path == '/state': self._json(hello_snapshot())
            else: self._send(404, 'text/plain', b'not found')
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
    def sse(self):
        q = HUB.add()
        try:
            self.send_response(200); self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-store'); self.send_header('X-Accel-Buffering', 'no')
            self.end_headers()
            hello = 'event: hello\ndata: %s\n\n' % json.dumps(hello_snapshot(), ensure_ascii=False, separators=(',', ':'))
            self.wfile.write(hello.encode()); self.wfile.flush()
            while True:
                try: msg = q.get(timeout=10)
                except queue.Empty: msg = ': ping\n\n'
                parts = [msg]
                while len(parts) < 200:               # 积压时一次写完
                    try: parts.append(q.get_nowait())
                    except queue.Empty: break
                self.wfile.write(''.join(parts).encode()); self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            HUB.remove(q); self.close_connection = True

def main():
    global UID, FAST_START, USE_CACHE
    ap = argparse.ArgumentParser(description='实时地图 v2（客户端渲染 + SSE）')
    ap.add_argument('--follow', help='正在写入的 pcap（tcpdump -U -w）')
    ap.add_argument('--replay', help='回放已有 pcap')
    ap.add_argument('--uid', type=int, default=27042035)
    ap.add_argument('--port', type=int, default=8878)
    ap.add_argument('--pace', type=float, default=1.0, help='回放倍速；0 = 不等待一口气放完')
    ap.add_argument('--from', dest='from_', default=None, help='回放起点 HH:MM:SS')
    ap.add_argument('--until', default=None, help='回放终点 HH:MM:SS（到点停住，状态保留）')
    ap.add_argument('--loop', action='store_true', help='回放结束后自动重播')
    ap.add_argument('--layout', default=None, help='初始布局 info.bin（可选；正常由 TCP ZIP 自动获得）')
    ap.add_argument('--fog-r', type=float, default=FG.R_DEFAULT, help='迷雾揭示半径（米，默认 %g；多层关卡）' % FG.R_DEFAULT)
    ap.add_argument('--fog-room', action='store_true', help='迷雾：走进一个房间就把整间揭示（游戏本身不这样，默认关）')
    ap.add_argument('--full-scan', action='store_true', help='--follow 启动时按老办法把文件里每一局都完整处理一遍（默认只处理最后一局，启动快 3 倍）')
    ap.add_argument('--inject', action='append', default=[], metavar='PID@X,Y,Z',
                    help='测试用：往布局里注入一个假实体（可重复），例如 --inject 810154@-70,-215,40；注入后不写布局缓存')
    ap.add_argument('--no-cache', action='store_true', help='抓包里没有布局时不要用磁盘上的缓存布局兜底（页面保持“尚未收到布局包”）')
    a = ap.parse_args()
    FAST_START = not a.full_scan; USE_CACHE = not a.no_cache
    for spec in a.inject:
        try: _p, _xyz = spec.split('@'); INJECT.append((int(_p),) + tuple(float(v) for v in _xyz.split(',')))
        except ValueError: print('--inject 格式应为 PID@X,Y,Z：%s' % spec); return 2
    src = a.follow or a.replay
    if not src: print('需要 --follow 或 --replay'); return 2
    UID = a.uid
    FOG_OPT['r'] = max(1.0, a.fog_r); FOG_OPT['room'] = a.fog_room
    STAT['mode'] = 'replay' if a.replay else 'follow'; STAT['src'] = src
    print('[cfg] 物品名 %d 条，带价值的 prefab %d 个' % (len(DB.name), len(DB.value)), flush=True)
    if a.layout and os.path.exists(a.layout):
        try: _raw = open(a.layout, 'rb').read(); set_layout(LP.decode_bytes(_raw), _raw, 'file')
        except Exception as e: print('初始布局失败:', e)
    elif a.layout: print('--layout %s 不存在' % a.layout, flush=True)
    threading.Thread(target=feed, args=(src, bool(a.replay), a.pace, a.from_, a.loop, a.until), daemon=True).start()
    threading.Thread(target=pump, daemon=True).start()
    print('打开 http://127.0.0.1:%d   (%s %s, uid=%d)' % (a.port, STAT['mode'], src, UID), flush=True)
    srv = None; port = a.port
    for cand in range(a.port, a.port + 12):
        try:
            srv = QuietServer(('127.0.0.1', cand), Handler); port = cand; break
        except OSError:
            continue
    if srv is None:
        print('端口 %d-%d 都被占用，请先结束旧的服务：pkill -f live_map_v2.py' % (a.port, a.port + 11), flush=True)
        return 3
    if port != a.port:
        print('端口 %d 被占用，改用 %d' % (a.port, port), flush=True)
        print('open http://127.0.0.1:%d' % port, flush=True)
    srv.serve_forever()

if __name__ == '__main__':
    sys.exit(main())
