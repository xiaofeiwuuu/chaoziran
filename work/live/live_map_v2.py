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
import traceback
import re, sys, os, io, time, json, struct, threading, argparse, datetime, hashlib, zipfile, queue, math, collections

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
import itemicons as IC               # 物品图标（配置表图标名 -> maps/item_icons/*.png）
import colnav as CN                  # 房间碰撞体可走图 -> 寻路用的墙体栅格
import netcap as NC                  # 抓包层：pcap 读取 / TCP 重组找布局 ZIP / JeUdp 下行帧重组
from netcap import pcap_records, parse_ip, Down, NET
import history as HI, subprocess, socket, atexit, glob

CACHE = HERE + '/cache'
# 前端：默认 v3（图标卡片 + 小地图 + 按“宝箱 → 金 → 紫”指路）；老页面留在 /v2。LIVE_MAP_HTML 可指到另一份前端（开发时不影响正在用的页面）
HTML_V2 = HERE + '/live_map_v2.html'
HTML_V3 = HERE + '/live_map_v3.html'
HTML_PATH = os.environ.get('LIVE_MAP_HTML') or (HTML_V3 if os.path.exists(HTML_V3) else HTML_V2)
S = 248 / CELL_M                      # 底图像素/米（与 v1 一致）
schema = Schema(); dec = Decoder(schema); zdec = NC.zdec

# 属性 id（枚举 LOCNFMJMODF，元数据里未混淆）
A_POS, A_MOVE, A_PICKUP, A_OBJVALUE, A_INCABINET, A_BOXSTATE, A_DIG, A_BOXOPEN = 1, 16, 34, 41, 59, 73, 174, 177
KIND_CHEST = 49                       # UGC2PrefabConfig f12：宝箱 / 宝椁
A_BOXLIKE = 23                        # 语义没查：7 局里所有宝箱 / 宝椁 / 巨椁实体都带它，物品都不带
A_LIFE, A_TELEPORT, A_LIGHT, A_BROADCAST, A_BAG, A_FACE, A_GHOSTLOOP = 6, 23, 55, 88, 164, 274, 335   # TASK23：傩面 / 隐藏门 / 悬魂梯灯
K_ITEM, K_MOVEITEM, K_ACTOR, K_GAME = 1, 2, 4, 13
K_MONSTER = 14                        # 怪物实体。只认“宝箱怪”（伪装成宝箱的怪），其余怪物不解析
A_CABUSE, A_TPDEST = 156, 242         # 秦陵 84336 实测：柜子被打开时 156 再发一次（开局先发一次空值）；传送球的 242 = 目的地坐标 ×100
KIND_CABINET = 125
BALL_NAMES = ('传送球', '现代传送球')    # 开局 ~20 s 在“传送球生成点”里随机挑几个刷出来（84336：18+ 个点里刷 3 个）
PANEL_NAME, REDDOOR_NAME = '终点房门板空碰撞', '走廊传终点房传送门'   # 门板被玩家打掉（261 -> LifeState 4 -> 移除）= 红门开了
A_MAPEVENTS = 154

# ---------------------------------------------------------------- 配置表：prefab -> 名称 / 价值（实现在 cfgdb.py）
from cfgdb import _rv, _pb, cfg_records, ItemDB, first
import cfgdb as CF

# ---------------------------------------------------------------- 协议字段（混淆名集中在这里）
# schema.json 的类型名 / 字段名是热更 DLL 里的混淆名。游戏更新后要是混淆名变了，只改这一处 + schema.json。
F_ENTS, F_DOORS, F_SPACE = 'KMMNMELFDOI', 'CPHMHCPHKIN', 'NCJFJOMJNMB'        # 布局 GJIPJDLMBIB：实体列表 / 门连接表 / spaceId
F_EID, F_PID, F_EPOS, F_EROT, F_ETYPE = 'GBKPIAPPCME', 'PBNJGHJGPLN', 'HOCJJPLIFDP', 'IKDJIBBHJEA', 'EHDOEHGAENH'   # 布局实体：id / prefab / 位置 / 旋转 / 类型(40 房间, 100 封堵)
F_RECS, F_GONE = 'IPHHIBLGEOL', 'KGHDONLJCDP'                                 # 852 帧 JNEHOJNBJPA：实体记录 / 移除列表
F_RID, F_LID, F_KIND, F_ATTRS = 'MGANIJPOKGJ', F_EID, 'HNBAFLEAHAE', 'CEHIKADCFOG'   # 852 记录：运行期 id / 布局实体 id(玩家是 uid) / 实体种类 / 属性列表
F_AID, F_AVALS, F_ASCALE, F_ABLOB = 'HHNFGDKELPA', 'JHBODKBIJPF', 'LDIPJIKLJFH', 'MAFBGJDPKPH'   # 属性：id / 值 / scale / 内嵌 protobuf

def ents_of(msg): return msg.get(F_ENTS, [])
def ent_id(e): return first(e, F_EID)
def ent_pid(e): return first(e, F_PID, 0)
def ent_type(e): return first(e, F_ETYPE, 0)
def ent_pos(e): return LP._v3(e.get(F_EPOS))
def ent_yaw(e): return LP._v3(e.get(F_EROT))[1]
def placed_pids(msg):
    """布局里真正摆出来的实体的 prefab（坐标 (100,100,100) 的模板实体不算）"""
    return [ent_pid(e) for e in ents_of(msg) if not LP.is_placeholder(*ent_pos(e)[::2])]
def multi_rooms(rooms, zf=()):
    """跨层房间（同一个房间实体被拆到好几层：戏楼 / 树屋 / 坡道…）-> [{'id', 'n': prefab 名, 'fs': [楼层下标…], 'bb': [x0, x1, z0, z1]}]。
    前端把它当“一个空间”：房间上挂分层牌子，走进去弹出这个房间各层的小图"""
    by = {}
    for r in rooms:
        if r['f'] in zf: continue
        o = by.setdefault(r['id'], {'id': r['id'], 'n': r['name'], 'fs': set(), 'bb': None}); fp = room_fp(r); o['fs'].add(r['f'])
        o['bb'] = list(fp) if o['bb'] is None else [min(o['bb'][0], fp[0]), max(o['bb'][1], fp[1]), min(o['bb'][2], fp[2]), max(o['bb'][3], fp[3])]
    return [dict(o, fs=sorted(o['fs']), bb=[round(v, 2) for v in o['bb']]) for o in by.values() if len(o['fs']) > 1]

def wall_marks(blockers):
    """家族配置里标了 mark 的封墙（秦陵：门口被石头堵死）-> [{'f', 'a': [x, z], 'b': [x, z]}]，前端在门口画醒目的“堵死”标记"""
    mk = {i for i, w in RD.geom_walls().items() if w.get('mark')}; out = []
    for b in blockers:
        if b.get('pid') not in mk or b.get('f') is None or not b['k'].startswith('door'): continue
        (p, q), = ST.door_lines([b], BM.HALF, BM.DOOR_W)
        out.append({'f': b['f'], 'a': [round(p[0], 2), round(p[1], 2)], 'b': [round(q[0], 2), round(q[1], 2)]})
    return out

def room_fp(r):
    """房间记录 -> 占地 (x0, x1, z0, z1)，世界坐标"""
    cw, ch = CELLS[r['name']]
    return FL.footprint(r['x'], r['z'], r['yaw'], cw * CELL_M, ch * CELL_M, BM.OFF.get(r['name'], (0.0, 0.0)))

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
        self.hd = None                # 自己的朝向（弧度，atan2(x, z)）：优先用上行 851 的视线方向，没有才用下行属性 16
        self.hd_up = -1e9             # 最近一次从上行 851 拿到朝向的抓包时间
        self.hd_dirty = False         # 朝向变了但还没推给页面（原地转身时没有位置包可以捎带）
        self.my_rid = None
        self.mates = {}               # 队友（只限大厅队伍名单里的人）：运行期 id -> {u, x, y, z, f, w}
        self.mates_dirty = False
        self.my_floor = None          # 自己所在楼层下标（多层关卡；带迟滞）
        self.my_comp = None           # 自己所在的连通分区号（多层关卡；离开楼面时保持上一次的）
        self.mv = {}                  # 运行期实体 id -> {lid,x,y,z,val,holder,cab}
        self.real = set()             # 服务器确实发来过宝箱实体的生成点（布局 id）；不在这里的只是“生成点”，本局不一定有箱子
        self.near = {}                # 宝箱生成点（布局 id）-> 我第一次走进 SPAWN_NEAR 米内的抓包时间
        self.empty = set()            # 走近了仍没有箱子实体的生成点 = 本局这里没刷
        self.boxes = set()            # 本局运行期刷出来的箱子实体 id（实体被移除后也留着：总数用）
        self.rname = {}               # 生成点（布局 id）-> 实际刷在这里的箱子名（虫谷宝椁 / 金椁 / 红椁）
        self.pcand = {}               # 生成点 -> [{箱名: 口数}, 同组点数]：同朝向的几个点里有哪几种箱（还分不出哪口在哪个点）
        self.yaw_miss = False         # 本局出现过朝向对不上任何生成点的箱子实体（只计一次）
        self.pool_miss = False        # 本局有箱子落在别的“箱池”的生成点上（spawn_pools 规则不成立，只计一次）
        self.batch = False            # 见过开局那批“停在场外”的箱子实体（没见过 = 抓包是中途开始的，不能按数量推断）
        self.opened = set()           # 协议判定已开的宝箱（布局实体 id）
        self.manual = {}              # 手动覆盖 id -> bool
        self.dug = set()
        self.cab_open = set()         # 打开过的柜子（布局实体 id）
        self.panel_gone = []          # 被打掉的终点房门板位置 [(x, z)]
        self.mimic = {}               # 宝箱怪 rid -> (x, y, z)（88091 一个样本：开局 20 s 下发，带真实坐标，与距离无关）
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
NET_KEYS = ('decode_fail', 'frag_lost', 'zstd_fail', 'tcp_evict_busy', 'chest_yaw_miss', 'chest_pool_miss', 'apply_fail', 'pump_fail', 'feed_dead', 'layout_fail', 'tcp_gap')   # 发给页面的丢弃计数（非 0 才发）：解不了的 852 / 丢片 / 解压失败 / 被挤掉的在收 ZIP 的 TCP 流
CFG_VER = CF.version_check()          # cfg/ 快照与手机镜像的资源版本是否一致（不一致 = 配置表过期）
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
    elif _k == 146 and '宝箱生成点' in _n: MARK_PID.setdefault(_i, 'chest')    # 生成点不是箱子（配置表里它没有小地图图标）：箱子是运行期实体，刷在其中一部分生成点上。标记带 spawn=1，有没有箱由 chest_snapshot 的 real / none / sure 说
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
FAKE_PID = {pid for pid, pf in RD.PREFAB.items() if pf['kind'] == 181}      # 假物品：120xxx 系列 34 种，每种都有同名真品（100xxx）。秦陵 84071 实测：不能捡（没有 PickUp / 入柜属性），出现 120 s 后自己消失
MIMIC_PID = {pid for pid, pf in RD.PREFAB.items() if '宝箱怪' in pf['name'] and '空碰撞' not in pf['name']}
POI_NAMES = {}                        # 实体名 -> {'n' 显示名, 'g' 图标字, 'tip'}：各家族几何配置 pois 的并集（地图上值得标出来的固定物件，如秦陵的龙珠房大棺椁）
EXTRA_SPRITES = set(); CAB_SPRITE = '11004'
for _fam in RD.load_geom().values():
    POI_NAMES.update(_fam.get('pois') or {})
    EXTRA_SPRITES.update(str(q['sprite']) for q in (_fam.get('pois') or {}).values() if q.get('sprite'))
    EXTRA_SPRITES.update(str(q['sprite']) for r in _fam.get('far') or () for q in (r.get('sketch') or {}).get('pois', ()) if q.get('sprite'))
NUO_NEED = 1                          # 一个面具台放几个傩面：配置 / 布局里每个祭坛只有 1 个面具台、1 种傩面，查不到数量字段 → 按 1 个写。
                                      # 2026-12-11 以前是 3（当时用户的印象），用户确认那是误会；实际放几个才开天宫还没有实测
NUO_PID = {i for i, n in DB.name.items() if n == '傩面'}       # 傩面物品 prefab（100254）：按名字认
SITE_TIP = {'mask': '集 %d 个“傩面”放到这里“激活”，再到旁边祭坛“传送”进天宫。数量按配置里的面具台个数（%d）写，没有实测过。傩面从棺材里随机出' % (NUO_NEED, NUO_NEED),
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
    if n in POI_NAMES: return 'site', {'t': 'poi', 'n': POI_NAMES[n].get('n', n), 'g': POI_NAMES[n].get('g', '★'), 'tip': POI_NAMES[n].get('tip', ''), 'sp': 'm%s' % POI_NAMES[n]['sprite'] if POI_NAMES[n].get('sprite') else None}   # 家族配置点名的固定物件（类型不限）
    if k == 125: return 'mech', {'t': 'cab', 'n': n, 'ic': None}             # 柜子（各家族都有：DG/LY/TS/YN/QS）。能打开；里面有没有东西协议里没看出来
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
             'altar' if n.endswith('祭坛') else 'tp' if ('传送门' in n or '传送球' in n) else 'poi' if n in POI_NAMES else None
        if st:
            n2 = ITEM_NAME2.get(pid, '')
            ex = {'t': st, 'n': POI_NAMES[n].get('n', n), 'g': POI_NAMES[n].get('g', '★'), 'tip': POI_NAMES[n].get('tip', '')} if st == 'poi' else {'t': st, 'n': n, 'tip': SITE_TIP[st]}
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
    for key in sorted(EXTRA_SPRITES):          # 家族配置点名的模型图（大棺椁 / 王座）：键 = 'm' + meta.json 的键，按真实尺寸和朝向画
        m = META.get(key)
        if m and m.get('ok') and os.path.exists(ROOT + '/maps/prop_render/%s.png' % m['file']):
            out['m' + key] = {'url': '/sprite/%s.png' % key, 'ppm': m['ppm'], 'piv': m['pivot'], 'k': 1.0}
    m = META.get(CAB_SPRITE)                    # 柜子：俯视是一块木板，认不出来 -> 用斜视图当固定大小的图标（各家族共用蜀道那只，秦陵的柜子贴图包本地没有）
    if m and m.get('ok') and os.path.exists(ROOT + '/maps/prop_render/%s_iso.png' % m['file']): out['cab'] = {'url': '/sprite/%s_iso.png' % CAB_SPRITE, 'icon': True}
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
    for e in ents_of(msg):
        eid = ent_id(e)
        pid = ent_pid(e)
        ent[eid] = pid
        x, y, z = ent_pos(e)
        epos[eid] = (pid, x, y, z)
        if LP.is_placeholder(x, z):
            # 坐标 (100,100,100) 的是“模板实体”：本图可能刷出的物品（运行期 MoveItem 的 tag2 指向它）
            if DB.value.get(pid): pool[pid] = {'pid': pid, 'n': DB.name.get(pid, str(pid)), 'v': DB.value[pid]}
            continue
        if pid in MARK_PID or pid in MARK_EXTRA:
            yaw = ent_yaw(e)
            add_marks(marks, pid, {'id': eid, 'x': round(x, 2), 'z': round(z, 2), 'yaw': round(yaw, 1)}, y)
    link_marks(marks, epos, lambda x, y, z: None)
    blockers = BM.extract_blockers(msg, BLOCK_KINDS, LP._v3)
    return rooms, marks, ent, sorted(pool.values(), key=lambda p: -p['v']), lay.get('spaceId'), blockers

ZONE_FAR = 150.0                      # 房间占地离主体超过这么多米 = 独立区域（单独成层，不撑共用画幅）
ZONE_PAD = 10.0                       # 独立区域的归属范围 = 占地外扩这么多米

def family_cfg(msg):
    """这份布局所属家族的几何配置（work/roomdb/geom/<家族>.json）；没有返回 {}"""
    pids = placed_pids(msg)
    return RD.load_geom().get(RD.guess_map(pids, True)['family']) or {}

def room_names(msg, rooms):
    """特殊房间的显示名（家族几何配置 room_names：贴图名里的关键词 -> 中文名）-> [{'n','f','x','z'}]，位置 = 这层占地中心。
    走廊 / 过道这类通用房型不写进配置，就不标；没有配置的家族返回 []"""
    names = family_cfg(msg).get('room_names') or {}
    if not names: return []
    keys = sorted(names, key=len, reverse=True); out = []; seen = set()
    for r in rooms:
        if r['name'] not in CELLS: continue
        k = next((k for k in keys if k in r['name']), None)
        if not k or (r['id'], r['f']) in seen: continue
        seen.add((r['id'], r['f'])); q = room_fp(r)
        out.append({'n': names[k], 'f': r['f'], 'x': round((q[0] + q[1]) / 2, 1), 'z': round((q[2] + q[3]) / 2, 1), 'w': round(min(q[1] - q[0], q[3] - q[2]), 1)})
    return out

def make_zoner(msg):
    """floors.extract 用的回调：房间记录 -> 独立区域 [{'ids','label','box','yr','note'}]。
    两种来源：几何配置 zones 里点名的房间 prefab（悬魂梯：在主体正下方，按标高区间认）；占地离主体 > ZONE_FAR 米的房间（天宫：远在 1km 外）。
    老地图（蜀道 / 古蜀 / 精绝 / 昆仑）的房间都连成一片，也没有配置 zones -> 返回 []，行为不变。"""
    zc = family_cfg(msg).get('zones') or {}; far = family_cfg(msg).get('far') or []
    pn = {}; ey = {}; exz = {}
    for e in ents_of(msg):
        eid = ent_id(e); _p = ent_pos(e)
        pn[eid] = (RD.PREFAB.get(ent_pid(e)) or {}).get('name', ''); ey[eid] = _p[1]; exz[eid] = (_p[0], _p[2])
    near_ents = {}                        # far 规则点名的 prefab -> [(x, z)]
    for rule in far:
        if rule.get('near'): near_ents[rule['near']] = [exz[i] for i in pn if pn[i] == rule['near']]
    def zoner(rooms):
        fp = {}; rname = {}
        for r in rooms:
            if r['name'] not in CELLS: continue
            rname[r['id']] = r['name']; q = room_fp(r)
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
        # 主体 = 最大的一簇——但规则点名的远区房型（秦陵博物馆 has=Modern）占多数的簇不算：几座博物馆相隔 < ZONE_FAR 会并成一簇，
        # 加起来可以和主体一样大甚至更大（88060：两簇各 103 间，博物馆群被当成主体，真正的主图成了“远区1”）
        has = [r['has'] for r in far if r.get('has')]
        farish = lambda g: bool(has) and 2 * sum(1 for i in g if any(h in rname.get(i, '') for h in has)) > len(g)
        gs = sorted(groups.values(), key=lambda g: (not farish(g), len(g)), reverse=True)
        pad = lambda q: [q[0] - ZONE_PAD, q[1] + ZONE_PAD, q[2] - ZONE_PAD, q[3] + ZONE_PAD]
        out = []; far_gs = []
        for g in gs[1:]:                  # 规则带 split 的远区（秦陵博物馆：几座之间隔 100~200 m 空地，互不相通，< ZONE_FAR 会被并成一座）按 split 米再拆
            sp = next((float(r['split']) for r in far if r.get('split') and r.get('has') and any(r['has'] in rname.get(i, '') for i in g)), None)
            if sp is None: far_gs.append(g); continue
            rt = {i: i for i in g}
            def fd(i):
                while rt[i] != i: rt[i] = rt[rt[i]]; i = rt[i]
                return i
            for k, i in enumerate(g):
                for j in g[k + 1:]:
                    if gap(fp[i], fp[j]) <= sp: rt[fd(i)] = fd(j)
            sub = {}
            for i in g: sub.setdefault(fd(i), []).append(i)
            far_gs.extend(sub.values())
        for g in far_gs:                           # 最大的一簇是主体，其余各成一区
            q = [min(fp[i][0] for i in g), max(fp[i][1] for i in g), min(fp[i][2] for i in g), max(fp[i][3] for i in g)]
            z = {'ids': set(g), 'label': '远区%d' % (len(out) + 1), 'box': pad(q), 'yr': None, 'note': '离主体很远的独立区域'}
            for rule in far:              # 家族几何配置给远区起名（秦陵：终点房 / 博物馆），见 geom/QS.json 的 far
                hit = None
                if rule.get('has') and any(rule['has'] in rname.get(i, '') for i in g): hit = []
                elif rule.get('near'):
                    hit = [(x, zz) for x, zz in near_ents.get(rule['near'], ()) if max(q[0] - x, x - q[1], q[2] - zz, zz - q[3], 0.0) <= ZONE_FAR] or None
                if hit is None: continue
                p = float(rule.get('pad', 0)); b = z['box']
                for x, zz in hit: b[0] = min(b[0], x - p); b[1] = max(b[1], x + p); b[2] = min(b[2], zz - p); b[3] = max(b[3], zz + p)
                z['label'] = rule['label']; z['note'] = rule.get('note', z['note']); z['named'] = True
                if rule.get('overview'): z['ov'] = True
                sk = rule.get('sketch')
                if sk and hit:            # 画不出来的房间（配置没填贴图）：按读包量出来的范围画一个示意框，rel / pois 都相对 near 实体
                    ex, ez = hit[0]; r4 = sk['rel']
                    z['sketch'] = {'box': [round(ex + r4[0], 1), round(ex + r4[1], 1), round(ez + r4[2], 1), round(ez + r4[3], 1)], 'n': sk.get('n', rule['label']),
                                   'pois': [{'n': q['n'], 'x': round(ex + q['dx'], 1), 'z': round(ez + q['dz'], 1), 'sp': 'm%s' % q['sprite'] if q.get('sprite') else None, 'yaw': q.get('yaw', 0), 'txt': bool(q.get('txt'))} for q in sk.get('pois', ())]}
                    if sk.get('img') and os.path.exists(ROOT + '/maps/scene_render/%s.png' % sk['img']): z['sketch']['img'] = '/scene/%s.png' % sk['img']
                break
            out.append(z)
        cnt = collections.Counter(z['label'] for z in out if z.get('named'))
        seq = collections.Counter()
        for z in sorted((z for z in out if z.get('named')), key=lambda z: min(z['ids'])):
            if cnt[z['label']] > 1: seq[z['label']] += 1; z['label'] += str(seq[z['label']])
            z.pop('named', None)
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
    for e in ents_of(msg):
        eid = ent_id(e)
        pid = ent_pid(e)
        ent[eid] = pid
        x, y, z = ent_pos(e)
        epos[eid] = (pid, x, y, z)
        if LP.is_placeholder(x, z): continue
        if (pid in MARK_PID or pid in MARK_EXTRA) and floors:
            yaw = ent_yaw(e)
            add_marks(marks, pid, {'id': eid, 'x': round(x, 2), 'z': round(z, 2), 'yaw': round(yaw, 1),
                                   'y': round(y, 1), 'f': FL.floor_at(floors, x, y, z)}, y)
    if floors: link_marks(marks, epos, lambda x, y, z: FL.floor_at(floors, x, y, z))
    # 地下出入口按标高判出来的那层在该点没有房间、而相邻层有：归到有房间的那层
    # （云南虫谷的地下入口 810314 在 Startroom 的台阶平台上，比楼面高 8.4m，按标高会被算到上一层的空地上）
    def _in(f, x, z):
        for r in rooms:
            if r['f'] != f or r['name'] not in CELLS: continue
            x0, x1, z0, z1 = room_fp(r)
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
    return rooms, floors, marks, ent, first(msg, F_SPACE), blockers, info

def outside_info(msg, floors):
    """地面层的外景底图（游戏小地图在地面显示的那张大图，挂在“X外景锚点”实体上）。
    只有家族几何配置里写了 outside（比例 / 分层）的地图才画：贴图中心 = 锚点实体，正北朝上，ppm 像素/米。
    -> {'f','bb':[x0,x1,z0,z1],'fit':[…],'layers':[{'url','n','ymax'}],'note'} 或 None"""
    g = next((f for f in floors if f.get('ground')), None)
    if g is None: return None
    ents = [(ent_pid(e),) + tuple(ent_pos(e)) for e in ents_of(msg)]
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
            bl.append({k: b[k] for k in ('pid', 'k', 'x', 'z', 'yaw', 'h', 'w', 'fit') if k in b})
    return rs, bl

def bounds_floors(rooms, marks):
    """所有楼层共用一个画幅（切层时视图不跳）：全部房间占地 ∪ 全部标记（含地面层的入口）"""
    xs, zs = [], []
    for r in rooms:
        x0, x1, z0, z1 = room_fp(r)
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
        x0, x1, z0, z1 = room_fp(r)
        xs += [x0, x1]; zs += [z0, z1]
    return round(min(xs) - pad, 2), round(max(xs) + pad, 2), round(min(zs) - pad, 2), round(max(zs) + pad, 2)

BB_PAD = 3.0                          # 每层包围盒外扩（米）
TIGHT_PAD = 8.0                       # 画幅只按房间算时的外扩（米）
CANVAS_MAX_PX = 250e6                 # 兜底：没配 canvas=rooms 的地图，老算法的共用画幅超过这么多像素（浏览器基本解不动）也改成只按房间算。
                                      # 不能设低：精绝 84MP、昆仑 138MP 的画幅同样被地面标记撑大了，但它们的底图要保持逐像素不变（回归）
BASE_MAX_PX = 3800                    # 按楼层包围盒裁的底图：长边最多这么多像素（超了就降这一层的像素/米）
FLOOR_VER = 'fl10'                     # 多层底图的规则版本（改了就让多层缓存失效；不影响单层关卡的缓存键）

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
    pids = placed_pids(msg)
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
    unk = sorted({p for p in pids if p and p not in DB.name})
    if unk: warn.append('布局里有 %d 种 prefab 配置表不认识（%s%s）——游戏可能更新过，cfg/ 需要重新拆' % (
        len(unk), ', '.join(str(p) for p in unk[:6]), ' …' if len(unk) > 6 else ''))
    if CFG_VER['warn']: warn.append(CFG_VER['warn'])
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
            if not msg.get(F_ENTS): continue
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
        _bb(r['f'], *room_fp(r))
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
            fps.setdefault(r['f'], []).append(room_fp(r))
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
            fams = collections.Counter((r.get('pf') or r['name'].replace('ui_img_', '')).split('_')[0] for r in rooms)       # 老地图的房间记录没有 pf
            fam = fams.most_common(1)[0][0] if fams else None
            wrgb = (RD.GEOM.get(fam) or {}).get('wall_rgb')              # 家族配置：墙在贴图里的颜色（秦陵）。有它才建墙体掩膜，只给寻路用
            def wall_mask(f, bb):
                PXW = 8; X0, X1, Z0, Z1 = bb; k = PXW / FG.CELL
                gw, gh = int(math.ceil((X1 - X0) / FG.CELL)), int(math.ceil((Z1 - Z0) / FG.CELL))
                T = np.array([[k, 0, -X0 * k], [0, -k, Z1 * k], [0, 0, 1.]])
                bgr, al = BM.compose(*floor_layers(rooms, blockers, f), T, gw * PXW, gh * PXW)       # 带封墙：补上的门洞也算墙
                d = np.abs(bgr.astype(np.int16) - np.array(wrgb[::-1], np.int16)).sum(-1)
                w = ((d < (RD.GEOM[fam].get('wall_tol', 45))) & (al > 0.5)).astype(np.uint8)
                w = (w.reshape(gh, PXW, gw, PXW).sum(axis=(1, 3)) >= PXW).astype(np.uint8)
                # 有碰撞体可走图的房间（work/roomdb/nav/，colnav.py）以碰撞体为准；没有的（终点房等）留着按颜色认的结果
                cw, cov, n = CN.wall_grid(rooms, f, bb, FG.CELL, float(RD.GEOM[fam].get('layer_h', 15.0)))
                if n:
                    w = np.where(cov > 0, cw, w).astype(np.uint8)
                    for (ax, az), (bx, bz) in ST.door_lines([q for q in blockers if q['f'] == f], BM.HALF, BM.DOOR_W):      # 封门墙是服务端实体，不在房间模型里：照封堵线补回去
                        cv2.line(w, (int((ax - X0) / FG.CELL), int((Z1 - az) / FG.CELL)), (int((bx - X0) / FG.CELL), int((Z1 - bz) / FG.CELL)), 1, 1)
                COLNAV[f] = n
                return w
            COLNAV = {}
            if wrgb:
                nav.walls = {}
                for f in masks:
                    try: nav.walls[f] = wall_mask(f, b)
                    except Exception as e: print('[path] 楼层 %s 的墙体掩膜建不出来: %r' % (f, e), flush=True)
                if COLNAV: print('[path] 墙体栅格：%d 个房间用碰撞体可走图，其余按贴图颜色' % sum(COLNAV.values()), flush=True)
            def zone_nav(f):                  # 独立区域只为寻路建掩膜（不进迷雾 / 连通分区，那两样的输出不变）
                if f not in zf or f not in bbs: return None
                z = ST.Nav(bbs[f], {f: FG.floor_mask(BM.compose, *floor_layers(rooms, blockers, f), bbs[f])},
                           {f: ST.door_lines([q for q in blockers if q['f'] == f], BM.HALF, BM.DOOR_W)}, FG.CELL, None)
                if wrgb: z.walls = {f: wall_mask(f, bbs[f])}
                return z
            nav.zone_src = zone_nav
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
        for r in rooms: fl[r['f']].setdefault('rects', []).append([round(v, 1) for v in room_fp(r)])   # 每层的房间占地：总览把小层拆成几块、塞进主层的空白处用
        for f in fl:
            if f.get('sketch'): f.setdefault('rects', []).append(f['sketch']['box'])      # 示意框也算这层的占地（总览排版 / 拆块用）
        for f, (ib, s_) in ibs.items(): fl[f]['ib'] = ib      # 有 ib 的层：底图只覆盖 ib 这块世界范围（前端按它摆，不是铺满共用画幅）
        if outside: fl[outside['f']]['out'] = outside
        GAME.layout = {'ver': ver, 'X0': b[0], 'X1': b[1], 'Z0': b[2], 'Z1': b[3], 'S': S,
                       'W': int((b[1] - b[0]) * S), 'H': int((b[3] - b[2]) * S),
                       'marks': marks, 'sprites': sprite_info(), 'spaceId': space,
                       'rooms': len({r['id'] for r in rooms}), 'base': None, 'floors': fl,
                       'stairs': stairs, 'stairCost': ST.STAIR_COST, 'mrooms': multi_rooms(rooms, zf), 'rnames': room_names(msg, rooms)}
        wm = wall_marks(blockers)
        if wm: GAME.layout['walls'] = wm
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
            url = '/base.jpg?v=%d&s=%s&f=%d&h=%08x' % (ver, space, f['i'], __import__('zlib').crc32(data))      # h = 内容校验：改了画法 / 几何后同一局的地址也变，浏览器不会拿旧图
            with LOCK:
                if GAME.layout_ver != ver: return
                GAME.bases[f['i']] = data; GAME.layout['floors'][f['i']]['base'] = url
            print('[base] v%d 楼层 %s %.0f KB, %.2fs' % (ver, f['label'], len(data) / 1024, time.time() - t), flush=True)
            HUB.publish('base', {'ver': ver, 'url': url, 'f': f['i']})
    threading.Thread(target=work, daemon=True).start()

def template_ids(msg):
    return {ent_id(e) for e in ents_of(msg) if LP.is_placeholder(*ent_pos(e)[::2])}

def needs_floors(msg):
    """布局判定（按数据，不看是哪张图）：
      没有门连接表 CPHMHCPHKIN                         -> 多层那套（EHDOEHGAENH==40 + 自动房间表，按 y 聚类分层）
      有门连接表，但房间里有跨层房型（多张贴图）或标高不止一层 -> 也走多层那套（蜀道式只会画一层、每个房间一张贴图）
      有门连接表、单层、每个房间一张贴图               -> 蜀道式（原逻辑）"""
    if not msg.get(F_DOORS): return '没有门连接表'
    ys = []; multi = set()
    for e in ents_of(msg):
        pid = ent_pid(e)
        if ent_type(e) != FL.K_ROOM or pid not in ROOM_PREFABS: continue
        x, y, z = ent_pos(e)
        if LP.is_placeholder(x, z): continue
        ys.append(y)
        if len(ROOM_PREFABS[pid]['tiles']) > 1: multi.add(ROOM_PREFABS[pid]['name'])
    if multi: return '有门连接表，但含跨层房型 %s' % sorted(multi)
    if len(FL.cluster(ys)) > 1: return '有门连接表，但房间分布在 %d 个标高' % len(FL.cluster(ys))
    return None

INJECT = []                           # --inject：测试用，往每份布局里塞几个假实体 [(pid, x, y, z)]；塞了就不写布局缓存
def inject_entities(msg):
    ents = msg.setdefault(F_ENTS, [])
    nid = max([(e.get(F_EID) or [0])[0] or 0 for e in ents] + [0])
    for pid, x, y, z in INJECT:
        nid += 1
        ents.append({F_EID: [nid], F_PID: [pid], F_EROT: [{}],
                     F_EPOS: [{'KJJAIIOLENN': [x], 'OAODCIEKHAH': [y], 'CFHCKMCEDLN': [z]}],
                     F_ETYPE: [(RD.PREFAB.get(pid) or {}).get('kind', 0)]})
        print('[inject] 测试实体 id=%s prefab=%s(%s) @ (%.1f, %.1f, %.1f)' % (nid, pid, DB.name.get(pid, '?'), x, y, z), flush=True)

def set_layout(msg, raw=None, src='live'):
    """raw = 原始 protobuf 字节（有的话落盘做缓存）；src = live（抓包）/ file（--layout）/ cache（磁盘缓存兜底）"""
    if INJECT: inject_entities(msg); raw = None        # raw=None -> save_layout_cache 不落盘，假实体不会污染缓存
    why = needs_floors(msg)
    if why:
        if msg.get(F_DOORS): print('[layout] %s -> 按多层关卡处理' % why, flush=True)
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

# ---------------------------------------------------------------- JeUdp 下行重组（实现在 netcap.py）
FLOWS = NC.UdpFlows()
def udp_payload(key, pay):
    """任意 UDP 包 -> 完整的 cmd 852 消息体（不是则 None）。不按端口过滤：对局服端口每局都变。"""
    if pay[1:2] and pay[1] & 0x1f == 4:
        if pay[14:19] == _UID_MAGIC: _own_uid(pay)
        elif pay[14:18] == _LOOK_MAGIC: _own_look(pay)
    body = FLOWS.payload(key, pay)
    if not body or body[:4] != b'\x00\x03\x03\x54': return None
    return body

# ---------------------------------------------------------------- 自己的 uid：从手机上行包里认，不用手填
# 进对局后约 2.6 秒，手机会发一条上行 cmd 2054：protobuf 字段 1 = 自己的 uid（3 份抓包 59 局里 58 局各一条，
# 全部来自手机、全部是同一个 uid）。上行帧头比下行多 4 字节，所以载荷在偏移 14。
# 游戏里显示的“工号”是另一套编号，和这个内部 uid 不是一个数，所以不能让人照着游戏界面填。
_UID_MAGIC = b'\x00\x03\x08\x06\x08'
UID_FILE = CACHE + '/my_uid.txt'
def _own_uid(pay):
    global UID
    v = 0; sh = 0
    for c in pay[19:29]:
        v |= (c & 0x7f) << sh; sh += 7
        if not c & 0x80: break
    else: return
    if not 10000 <= v < 1 << 40 or v == UID: return
    with LOCK:
        print('[uid] 从上行包认出自己的 uid=%d（原来是 %s）' % (v, UID), flush=True)
        UID = v; GAME.my_rid = None
    if STAT['mode'] == 'follow' and not HIST['child_mode']:      # 只有实时跟读才记下来；回放别人的旧抓包不改
        try: open(UID_FILE, 'w').write(str(v))
        except OSError: pass
def saved_uid():
    try: return int(open(UID_FILE).read().strip())
    except (OSError, ValueError): return None

# ---------------------------------------------------------------- 自己的朝向：上行 cmd 851（UGCMove）的视线方向
# 下行属性 16 只在走动时才更新，原地转身地图上的朝向不动。自己设备发出去的 851 每秒约 30 条，站着转视角也发：
# 字段 1 = 移动方向（站着时为空），字段 3 = 当前视线方向，字段 4 = 上一条的视线方向。向量是 3 个分量，
# 标签 0x0d / 0x15 / 0x1d 后面跟 zigzag varint，÷100 = 单位向量。和下行朝向对比：中位差 3°（2026-12-13_2155.pcap，2271 个样本）。
# 只读自己发出去的包，不发任何东西。
_LOOK_MAGIC = b'\x00\x03\x03\x53'
def _look_vec(b):
    """851 的消息体 -> 字段 3 的 (x, y, z)，解不出来返回 None"""
    i, n = 0, len(b)
    while i + 1 < n:
        tag, ln = b[i], b[i + 1]; i += 2
        if tag & 7 != 2 or ln & 0x80 or i + ln > n: return None      # 顶层只有短的子消息
        if tag == 0x1a:
            v = [0, 0, 0]; j, e = i, i + ln
            while j < e:
                k = b[j]; j += 1; x = sh = 0
                while j < e:
                    c = b[j]; j += 1; x |= (c & 0x7f) << sh; sh += 7
                    if not c & 0x80: break
                if k not in (0x0d, 0x15, 0x1d): return None
                v[(k >> 3) - 1] = ((x >> 1) ^ -(x & 1)) / 100.0
            return v
        i += ln
    return None
def _own_look(pay):
    v = _look_vec(pay[18:])
    if not v or v[0] * v[0] + v[2] * v[2] < 0.03: return          # 几乎垂直看天 / 看地：水平方向不可信
    hd = round(math.atan2(v[0], v[2]), 3)
    with LOCK:
        g = GAME; g.hd_up = STAT.get('last_pkt_ts') or 0
        if g.hd is not None and abs((hd - g.hd + math.pi) % (2 * math.pi) - math.pi) < 0.02: return
        g.hd = hd; g.hd_dirty = True
        if g.pos: g.pos['hd'] = hd

# ---------------------------------------------------------------- cmd 852 -> 状态
def _vals(a):
    out = []
    for v in (a.get(F_AVALS) or []): out.extend(v if isinstance(v, list) else [v])
    return out

def _xyz(a, default_scale):
    """属性里的三个整数 / scale -> (x, y, z)；不够 3 个值返回 None"""
    v = _vals(a); sc = first(a, F_ASCALE, 0) or default_scale
    return (v[0] / sc, v[1] / sc, v[2] / sc) if len(v) >= 3 else None

DECODE_WARN_AT = (1, 20, 200, 2000)   # 第几次解码失败时打日志（其余只计数，页面状态栏能看到）
def apply_852(body, ts, key):
    """一条 cmd 852 消息体 -> 更新 GAME。按实体类型分给 _apply_game / _apply_actor / _apply_item，最后处理移除列表"""
    try: msg = dec.decode('JNEHOJNBJPA', body[4:])
    except Exception as e:                # schema 对不上（游戏更新后最先坏在这里）：以前是悄悄丢掉，现在计数 + 提示
        NET['decode_fail'] += 1
        if NET['decode_fail'] in DECODE_WARN_AT:
            print('[852] 第 %d 条解不了的消息（%d 字节）: %r —— 一直涨的话多半是游戏更新、协议 schema 变了' % (NET['decode_fail'], len(body), e), flush=True)
        return
    now_ms = time.time() * 1000.0
    with LOCK:
        g = GAME
        if STAT['session'] != key:
            if STAT['session'] is not None:
                print('[session] 新对局连接 %s，清空动态状态' % (key,), flush=True)
                g.reset_dynamic(); HUB.publish('reset', {})
            STAT['session'] = key
        STAT['msgs'] += 1
        for r in msg.get(F_RECS, []):
            try: _apply_rec(g, r, ts, now_ms)
            except Exception as e:           # 解码器遇到线型不符不抛异常、而是塞进占位值，到这里取数才炸：按记录兜住，别让抓包线程死掉
                NET['apply_fail'] += 1
                if NET['apply_fail'] in DECODE_WARN_AT: print('[852] 第 %d 条处理失败的记录: %r' % (NET['apply_fail'], e), flush=True); traceback.print_exc()
        gone = []
        for v in msg.get(F_GONE, []): gone.extend(v if isinstance(v, list) else [v])
        for rid in gone:
            if g.mimic.pop(rid, None): g.chest_dirty = True
            _apply_gone(g, rid, ts)

def _apply_rec(g, r, ts, now_ms):
    """一条实体记录 -> 更新 GAME（apply_852 按记录兜住异常）"""
    rid = first(r, F_RID); lid = first(r, F_LID); kind = first(r, F_KIND)
    attrs = r.get(F_ATTRS, [])
    if kind == K_GAME: _apply_game(g, attrs)
    elif kind == K_ACTOR: _apply_actor(g, rid, lid, attrs, ts, now_ms)
    elif kind in (K_MOVEITEM, K_ITEM): _apply_item(g, rid, lid, attrs, ts)
    elif kind == K_MONSTER and g.ent.get(lid) in MIMIC_PID:
        for a in attrs:
            if first(a, F_AID) == A_POS:
                p = _xyz(a, 1000)
                if p and abs(p[0]) < 5000:
                    if rid not in g.mimic and g.layout:      # 宝箱怪蹲在某个宝箱生成点上（88091：与生成点 100524 重合，误差 0.0 m）：这个点不会再有真箱子，记成“没刷”，不参与几率推断 / 指路
                        for c in g.layout['marks'].get('chest', []):
                            if c.get('spawn') and abs(c.get('y', p[1]) - p[1]) < 5 and math.hypot(c['x'] - p[0], c['z'] - p[2]) < 1.5: g.empty.add(c['id'])
                    o = g.mimic.get(rid); g.mimic[rid] = p
                    if o is None or math.hypot(o[0] - p[0], o[2] - p[2]) > 0.5 or abs(o[1] - p[1]) > 1: g.chest_dirty = True      # 追人时每个坐标包都来：挪了半米以上才值得重发
                    else: g.mimic[rid] = o

def _apply_game(g, attrs):
    """对局实体：广播 / 地图事件只记原始值（“{0}获得了傩面”“隐域显现”走的应该是这里，格式待实测）"""
    for a in attrs:
        k = first(a, F_AID)
        if k == A_BROADCAST:
            v = _vals(a); g.bcast.append(v); del g.bcast[:-20]
            print('[event] BroadcastEvent %s' % v, flush=True)
        elif k == A_MAPEVENTS:
            v = _vals(a)
            if v != g.mapev: g.mapev = v; g.nuo_dirty = True; print('[event] MapEvents %s' % v, flush=True)

def _apply_actor(g, rid, lid, attrs, ts, now_ms):
    """玩家实体。背包所有玩家都记（傩面在谁包里）；坐标：自己全处理，大厅队伍名单（PARTY）里的队友只记位置，其余玩家不解析"""
    for a in attrs:
        if first(a, F_AID) == A_BAG:
            b = _bag_rids(a)
            if b != g.bags.get(rid): g.bags[rid] = b; g.nuo_dirty = True
    if lid != UID:
        if lid in PARTY: _mate_pos(g, rid, lid, attrs, now_ms)
        return
    g.my_rid = rid
    for a in attrs:
        k = first(a, F_AID)
        if k == A_POS:
            p = _xyz(a, 1000)
            if p: _own_pos(g, p[0], p[1], p[2], ts, now_ms)
        elif k == A_MOVE:
            v = _vals(a)               # [移动方向 xyz, 视线方向 xyz] ×10000
            if len(v) >= 6 and (v[3] or v[5]) and ts - g.hd_up > 1.0:      # 上行 851 有朝向时用上行的（更快，原地转身也有）
                g.hd = round(math.atan2(v[3], v[5]), 3)
                if g.pos: g.pos['hd'] = g.hd

def _apply_item(g, rid, lid, attrs, ts):
    """运行期物件（MoveItem / Item）：位置、价值、拾取 / 入柜、宝箱开启、土堆挖掘、灯、面具台 …"""
    m = g.mv.get(rid)
    if m is None: m = g.mv[rid] = {'lid': lid, 't': ts}
    if lid: m['lid'] = lid
    if m['lid'] in g.hidden:
        g.hidden.discard(m['lid']); g.chest_dirty = True
        print('[hidden] 布局实体 id=%s 又出现了（隐藏门 / 隐藏宝箱现身）' % m['lid'], flush=True)
    for a in attrs:
        k = first(a, F_AID)
        if k == A_POS:
            p = _xyz(a, 1000)
            if p:
                m['x'], m['y'], m['z'] = p
                if 'val' in m: g.items_dirty = True
        elif k == A_TELEPORT:
            p = _xyz(a, 100)           # 运行期才摆到位的东西（虫谷宝椁：Position 是占位的 (10000,0,0)，真位置走 Teleport）
            if p:
                m['x'], m['y'], m['z'] = p; g.chest_dirty = True
                if 'val' in m: g.items_dirty = True
        elif k == A_ROT:
            v = _vals(a)
            if len(v) >= 4 and (v[1] or v[3]):
                m['yaw'] = math.degrees(2 * math.atan2(v[1], v[3])) % 360
                if m.get('ck'): g.chest_dirty = True
        elif k == A_LIFE:
            v = _vals(a)
            if v and v[0] == 4: m['dead'] = 1
        elif k == A_LIGHT:
            v = _vals(a)
            if v and m['lid'] is not None and m['lid'] not in g.tpl and g.lamps.get(m['lid']) != v[0]:
                g.lamps[m['lid']] = v[0]; g.nuo_dirty = True
        elif k == A_GHOSTLOOP:
            g.loop = _vals(a); g.nuo_dirty = True
        elif k == A_FACE:
            v = _vals(a)
            if v != g.face:
                g.face = v; g.nuo_dirty = True
                print('[nuo] 面具台属性 FaceInstallation = %s（lid=%s，格式待核对）' % (v, m['lid']), flush=True)
        elif k == A_OBJVALUE:
            v = _vals(a)
            if v: m['val'] = v[0]; g.items_dirty = True
        elif k == A_PICKUP:
            v = _vals(a); m['holder'] = v[0] if v else 0; g.items_dirty = True
        elif k == A_INCABINET:
            v = _vals(a); m['cab'] = v[0] if v else 0; g.items_dirty = True
        elif k == A_BOXSTATE:
            _box_state(g, rid, m, _vals(a), ts)
        elif k == A_BOXOPEN:
            v = _vals(a)
            if v and v[0] == 3 and m['lid'] not in g.opened:
                g.opened.add(m['lid']); g.chest_dirty = True
        elif k == A_CABUSE:
            m['n156'] = m.get('n156', 0) + 1
            if m['n156'] >= 2 and m['lid'] not in g.cab_open and (RD.PREFAB.get(g.ent.get(m['lid'])) or {}).get('kind') == KIND_CABINET:
                g.cab_open.add(m['lid']); g.chest_dirty = True
        elif k == A_TPDEST:
            p = _xyz(a, 100)
            if p and (RD.PREFAB.get(g.ent.get(m['lid'])) or {}).get('name') in BALL_NAMES: m['to'] = p; g.chest_dirty = True
        elif k == A_DIG:
            v = _vals(a)
            if v and v[0] >= 2 and m['lid'] not in g.dug:
                g.dug.add(m['lid']); g.chest_dirty = True
    if g.ent.get(m['lid']) in FAKE_PID: g.chest_dirty = True
    if g.ent.get(m['lid']) in NUO_PID: _nuo_seen(g, rid, m, ts)
    # 宝箱实体出现了 -> 它对应的布局宝箱 / 生成点记为“确认有箱”
    if 'ck' not in m:      # 是不是箱子：模板 prefab 的类型是 49（古蜀 / 精绝 / 昆仑 / 虫谷宝椁、金椁都是）。属性 23 走近了才发，不能靠它
        if m['lid'] is not None: g.chest_dirty = True          # 新的箱子实体（多半还停在场外）：待定位数量变了
        m['ck'] = 1 if (RD.PREFAB.get(g.ent.get(m['lid'])) or {}).get('kind') == KIND_CHEST or any(first(a, F_AID) == A_BOXLIKE for a in attrs) else 0
    if m.get('ck') and '_real' not in m and 'x' in m and g.layout:
        cid = m['lid'] if any(c['id'] == m['lid'] for c in g.layout['marks'].get('chest', [])) else _spawn_chest(g, m)
        if cid is not None:
            m['_real'] = cid
            if cid != m['lid'] and DB.name.get(g.ent.get(m['lid'])): g.rname[cid] = DB.name[g.ent[m['lid']]]
            if cid not in g.real: g.real.add(cid); g.chest_dirty = True
    if m.get('ck') and rid not in g.boxes and g.layout and not any(c['id'] == m['lid'] for c in g.layout['marks'].get('chest', [])):
        g.boxes.add(rid); g.chest_dirty = True
        if abs(m.get('x', 0)) >= 5000: g.batch = True


# 生成点 ≠ 箱子：虫谷大图 16~22 个主体生成点，每局只有 11~15 口箱（18 局实测）。箱子实体开局一次发完、停在场外 (10000,0,0)，
# 我走到水平 30~44m 时服务器才给真实坐标（150+ 次里最小 30.0m；更远的是被别人开掉时给的）。两条线索把箱子对到具体生成点：
#   1) 朝向：停在场外时位置是假的，旋转（属性 2）是真的，而且等于它所在生成点在布局里的朝向（定位到的箱子 100% 吻合，误差 ≤ 0.06°）
#   2) 走近：走进 SPAWN_NEAR 米过了 SPAWN_WAIT 秒还没有箱子实体落在这个生成点上 = 本局这里没刷
A_ROT = 2                             # 旋转四元数 (x, y, z, w) × 10000
SPAWN_YAW_TOL = 0.5                   # 朝向算“同一个”的容差（度）；不同朝向之间最小也差 1.8°
SPAWN_NEAR, SPAWN_DY, SPAWN_WAIT = 24.0, 15.0, 3.0     # 水平 / 垂直（米）/ 等待（秒）。隔层也会现身（垂直差 20m 的实测现身过），垂直放到 15m
SPAWN_BATCH_S = 60.0                  # 开局那一批箱子实体的时间窗（秒）；之后才出现的不参与推断
SPAWN_LATE = ('奖励房',)               # 这些生成点的箱子不在开局那批实体里（天宫奖励房：进去之后才刷），不参与推断
SPAWN_SEAL = ('八卦房',)               # 这些生成点只刷“封印宝椁”（一下发就带隐藏状态 BoxState 阶段 6），封印宝椁也只刷在这里（22 / 22，其余 152 口无一落在八卦房）
SEAL_S = 5.0                          # 实体下发后这么多秒内收到“隐藏”状态才算封印宝椁
def _spawn_seen(g, x, y, z, ts):
    """我的位置更新：记下走近过的宝箱生成点；走近后等了 SPAWN_WAIT 秒仍没有箱子实体 -> empty"""
    if not g.layout: return
    for c in g.layout['marks'].get('chest', []):
        if not c.get('spawn') or c['id'] in g.empty: continue
        t = g.near.get(c['id'])
        if t is None:
            if abs(c.get('y', y) - y) <= SPAWN_DY and math.hypot(c['x'] - x, c['z'] - z) <= SPAWN_NEAR: g.near[c['id']] = ts
        elif ts - t >= SPAWN_WAIT and c['id'] not in g.real and c['id'] not in g.opened:
            g.empty.add(c['id']); g.chest_dirty = True

def _yaw_diff(a, b): return abs((a - b + 180) % 360 - 180)

_POOL = None
def spawn_pool(pid):
    """prefab（生成点或箱子）属于哪个“箱池”：家族配置 spawn_pools = {池名: {spawn: [生成点 prefab…], chest: [箱子 prefab…]}}。
    池里的箱子只刷在池里的生成点上，池外的箱子只刷在池外的点上（秦陵博物馆：7 局 30 口无一例外）。没配的都是 None"""
    global _POOL
    if _POOL is None:
        _POOL = {}
        for cfg in RD.load_geom().values():
            for name, q in ((cfg or {}).get('spawn_pools') or {}).items():
                for x in list(q.get('spawn', [])) + list(q.get('chest', [])): _POOL[int(x)] = name
    return _POOL.get(pid)

def spawn_deduce(g, real):
    """哪些宝箱生成点本局有箱。-> (none, sure, guess, pname)，都只含“还没有箱子实体落位”的生成点：
      none 肯定没有 / sure 肯定有 / guess = {id: [k, n]}：同组 n 个点里有 k 口 / pname = {id: 箱名}（sure 里能确定是哪种椁的）
    同类（封印 / 普通）同朝向的生成点和箱子实体分成一组：组里没定位的箱子 k 口、没排除的点 n 个 -> k = 0 全没有，k >= n 全有，否则 n 选 k。
    没抓到开局那批（中途才开始抓）或有箱子朝向对不上任何生成点时不按朝向推，只报走近排除的"""
    none = {c for c in g.empty if c not in real}; sure, guess, pname = set(), {}, {}; g.pcand = {}
    marks = (g.layout or {}).get('marks', {}).get('chest', []); cids = {c['id'] for c in marks}
    spn = lambda c: DB.name.get(c.get('pid')) or ''
    sp = [c for c in marks if c.get('spawn') and not any(w in spn(c) for w in SPAWN_LATE)]
    es = [m for m in g.mv.values() if m.get('ck') and m.get('lid') not in cids]
    if not g.batch or not sp or not es: return none, sure, guess, pname
    t0 = min(m.get('t', 0) for m in es)
    es = [m for m in es if m.get('t', 0) - t0 <= SPAWN_BATCH_S]
    if any('yaw' not in m for m in es): return none, sure, guess, pname
    cpool = lambda c: spawn_pool(c.get('pid')); mpool = lambda m: spawn_pool(g.ent.get(m['lid']))
    byid = {c['id']: c for c in marks}
    if any(m.get('_real') in byid and byid[m['_real']].get('spawn') and cpool(byid[m['_real']]) != mpool(m) for m in es):
        if not g.pool_miss: g.pool_miss = True; NET['chest_pool_miss'] += 1      # 箱池规则被这一局打破：本局不分池，退回只按朝向
        cpool = mpool = lambda _: None
    groups = []                                                      # [(封印?, 箱池), 朝向, [生成点…], [箱子实体…]]
    def grp(seal, yaw):
        for gr in groups:
            if gr[0] == seal and _yaw_diff(gr[1], yaw) <= SPAWN_YAW_TOL: return gr
    for c in sp:
        seal = (any(w in spn(c) for w in SPAWN_SEAL), cpool(c)); gr = grp(seal, c.get('yaw') or 0)
        if gr is None: gr = [seal, c.get('yaw') or 0, [], []]; groups.append(gr)
        gr[2].append(c)
    for m in es:
        gr = grp((bool(m.get('seal')), mpool(m)), m['yaw'])
        if gr is None:                                               # 规则不成立（游戏改了？）：整局不按朝向推，页面顶栏会显示这个计数
            if not g.yaw_miss: g.yaw_miss = True; NET['chest_yaw_miss'] += 1
            return none, sure, guess, pname
        gr[3].append(m)
    for _, _, cs, ms in groups:
        un = [m for m in ms if m.get('_real') is None]
        rest = [c for c in cs if c['id'] not in real]
        far = [c for c in rest if c['id'] not in g.empty]
        if len(un) > len(far): far = rest                            # 走近排除过头了（不该发生）：这一组退回只按朝向
        names = collections.Counter(DB.name.get(g.ent.get(m['lid'])) or '宝箱' for m in un)
        for c in rest:
            if c not in far or not un: none.add(c['id'])
            elif len(un) >= len(far):
                sure.add(c['id'])
                if len(names) == 1: pname[c['id']] = next(iter(names))
                else: g.pcand[c['id']] = [dict(names), len(far)]        # 这几个点各有一口箱，但哪口是哪种还分不出：给出种类清单
            else:
                none.discard(c['id']); guess[c['id']] = [len(un), len(far)]; g.pcand[c['id']] = [dict(names), len(far)]
    return none, sure, guess, pname

BOX_DONE, BOX_NOSPAWN = 4, 6          # BoxState 阶段：1 开始 2 进行 4 完成 5 结束；6 且没有开箱者 = 生成点本局没刷 / 被隐藏
def _box_state(g, rid, m, v, ts):
    """BoxState = [开箱者, 阶段, 进度%, ...]"""
    if len(v) < 2: return
    if v[1] >= BOX_NOSPAWN and not v[0]:   # [0, 6, …]：没人开、阶段 6，随后实体被移除（以前被误记成“已开”）
        m['nospawn'] = 1
        if ts - m.get('t', ts) <= SEAL_S and not m.get('seal'): m['seal'] = 1; g.chest_dirty = True     # 一下发就是“隐藏”状态：封印宝椁（只刷在八卦房生成点）
        return
    if v[1] < BOX_DONE: return
    cid = m['lid']; how = ''
    if cid is None or cid in g.tpl:        # 运行期才刷出来的宝椁（昆仑 / 虫谷：布局里只有“宝箱生成点”，lid 是空的或指向模板实体）：按位置认最近的生成点
        c2 = _spawn_chest(g, m)
        if c2 is not None: cid = c2; how = '，按位置对到生成点'
    if cid is not None and 'x' in m and abs(m['x']) < 5000 and not any(o[0] == cid for o in g.open_log):
        g.open_log.append((cid, ts, m['x'], m['y'], m['z'])); del g.open_log[:-40]
    if cid is None:                        # 认不出是哪个：不记（以前会把 None 塞进 opened，chest_snapshot 排序时崩掉，推送线程就死了）
        if not m.get('_warned'):
            m['_warned'] = 1
            print('[chest] 有个宝箱开了，但它不是布局实体、附近也没有宝箱生成点（rid=%s），没法标' % rid, flush=True)
    elif cid not in g.opened:
        g.opened.add(cid); g.chest_dirty = True
        print('[chest] id=%s 已开（协议 BoxState%s）' % (cid, how), flush=True)

def _apply_gone(g, rid, ts):
    """服务器把一个运行期实体移除了"""
    if g.mates.pop(rid, None): g.mates_dirty = True
    m = g.mv.pop(rid, None)
    if m is None: return
    g.items_dirty = True
    if (RD.PREFAB.get(g.ent.get(m.get('lid'))) or {}).get('name') == PANEL_NAME and 'x' in m:
        g.panel_gone.append((m['x'], m['z'])); g.chest_dirty = True
        print('[door] 终点房门板被打开 (%.0f, %.0f)：红门可以进了' % (m['x'], m['z']), flush=True)
        return
    if m.get('to') or g.ent.get(m.get('lid')) in FAKE_PID: g.chest_dirty = True
    if rid in g.nuo: _nuo_gone(g, rid, m, ts)
    if m.get('dead') or m.get('nospawn'):      # 被服务器移除的布局实体 / 生成点（不是被人开掉的）：记成“隐藏 / 未刷出”
        hid = m['lid'] if (m.get('lid') is not None and m['lid'] not in g.tpl) else _spawn_chest(g, m)
        if hid is not None and hid not in g.opened and hid not in g.hidden:
            g.hidden.add(hid); g.chest_dirty = True
            print('[hidden] 布局实体 id=%s %s 被服务器移除（LifeState=4 / BoxState 阶段 6）：本局开场没刷出，或等机关触发' % (hid, DB.name.get(g.ent.get(hid), '')), flush=True)

def _bag_rids(a):
    """ActorBag 属性（MAFBGJDPKPH = 内嵌 protobuf：repeated 2 = 一格 {1: 格号, 2: 运行期实体 id, …}）-> 背包里的实体 id 列表"""
    out = []
    for blob in a.get(F_ABLOB) or []:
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

# ---------------------------------------------------------------- 队友位置（只限自己大厅队伍里的人）
# 名单来源：大厅 TCP 连接上服务器推的一条小消息（3 字节长度 + 30 00 04 00 4f + 若干 {1: uid}），内容只有 uid。
# 3 份抓包 156 条推送，人数 1 或 2；59 局里 35 局对局内玩家 == 名单（两人组队打两人局），22 局是 4 人局、名单外另有 2~3 个
# 匹配来的路人。名单外的玩家一律不解析坐标：既是原来的约定，也保证万一有对抗模式时不会把对手画出来。
PARTY = set()
_PARTY_MAGIC = b'\x30\x00\x04\x00\x4f'
def party_scan(pay):
    """一个 TCP 段 -> 发现队伍名单推送就更新 PARTY"""
    i = pay.find(_PARTY_MAGIC)
    if i < 3: return
    end = i - 3 + int.from_bytes(pay[i - 3:i], 'big'); j = i + 5; out = set()
    if end > len(pay) or end - j > 200: return
    while j < end:
        if pay[j] != 0x0a or j + 2 > end: return
        sub = pay[j + 2:j + 2 + pay[j + 1]]; j += 2 + pay[j + 1]
        if len(sub) < 2 or sub[0] != 0x08: return
        v = 0; sh = 0
        for c in sub[1:]:
            v |= (c & 0x7f) << sh; sh += 7
            if not c & 0x80: break
        out.add(v)
    if j != end or not out or out == PARTY: return
    with LOCK:
        PARTY.clear(); PARTY.update(out)
        for rid in [r for r, m in GAME.mates.items() if m['u'] not in PARTY]: del GAME.mates[rid]; GAME.mates_dirty = True
    print('[party] 队伍名单更新：%d 人' % len(out), flush=True)

def _mate_pos(g, rid, lid, attrs, now_ms):
    for a in attrs:
        if first(a, F_AID) != A_POS: continue
        p = _xyz(a, 1000)
        if not p: continue
        m = g.mates.get(rid) or {'u': lid, 'f': None}
        m.update(x=round(p[0], 2), y=round(p[1], 2), z=round(p[2], 2), w=round(now_ms, 1))
        if g.floors: m['f'] = FL.floor_at(g.floors, p[0], p[1], p[2], m['f'])
        g.mates[rid] = m; g.mates_dirty = True

def mates_snapshot(g):
    """给页面的队友列表：不带 uid，只带序号（按 uid 排，局内稳定）"""
    order = {u: i + 1 for i, u in enumerate(sorted(u for u in PARTY if u != UID))}
    return [{'i': order.get(m['u'], 0), 'x': m['x'], 'z': m['z'], 'f': m['f'], 'w': m['w']} for m in g.mates.values() if m['u'] in order]

def _own_pos(g, x, y, z, ts, now_ms):
    brk = False
    if g.pos is not None:
        dx, dz, dy = x - g.pos['x'], z - g.pos['z'], y - g.pos['y']
        brk = dx * dx + dz * dz > 40 * 40 or abs(dy) > 60       # 传送 / 上下层切换
    hd = g.hd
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
    _spawn_seen(g, x, y, z, ts)

_IC_CACHE = {}
def item_icon(pid):
    """prefab -> 已导出的图标名（没有 -> None）。查一次文件系统后缓存"""
    if pid not in _IC_CACHE: _IC_CACHE[pid] = IC.icon_of(pid)
    return _IC_CACHE[pid]

def items_snapshot(g):
    out = []
    for rid, m in g.mv.items():
        if 'x' not in m: continue
        pid = g.ent.get(m.get('lid'))
        # 只认服务器下发的 ObjValue：随身装备（琵琶/铲子等）没有该属性，配置表里的数是商店价，不算战利品
        v = m.get('val'); src = 'pkt'
        if not v or v <= 0: continue
        if pid in FAKE_PID: continue                   # 假物品不进物品列表 / 总额 / 指路，另在 dyn.fakes 里给前端打叉
        holder = m.get('holder') or 0
        st = 2 if m.get('cab') else (1 if holder else 0)   # 0 地上  1 被拿着  2 已入柜
        out.append({'id': rid, 'pid': pid, 'n': DB.name.get(pid) or ('#%s' % pid), 'v': v,
                    'x': round(m['x'], 2), 'y': round(m['y'], 1), 'z': round(m['z'], 2),
                    'st': st, 'mine': bool(holder and holder == g.my_rid), 'src': src})
        ic = item_icon(pid)
        if ic: out[-1]['ic'] = ic                      # 图标：/itemicon/<ic>.png（v3 前端用；没有就画色块）
        if g.floors: out[-1]['f'] = FL.floor_at(g.floors, m['x'], m['y'], m['z'])
    out.sort(key=lambda i: -i['v'])
    return out

def dyn_snapshot(g):
    """秦陵这类图的运行期点位：传送球（刷在哪、通到哪）、红门开没开、开过的柜子、宝箱怪"""
    fl = lambda p: FL.floor_at(g.floors, p[0], p[1], p[2]) if g.floors else None
    def cp(p):            # 连通分区号（前端选路用）；独立区域 / 没有分区数据 -> None（前端当通配）
        try: return g.nav.comp(fl(p), p[0], p[2]) if g.nav and fl(p) is not None else None
        except Exception: return None
    balls = []
    for rid, m in g.mv.items():
        if m.get('to') and 'x' in m and abs(m['x']) < 5000:
            t = m['to']; balls.append({'id': rid, 'n': (RD.PREFAB.get(g.ent.get(m['lid'])) or {}).get('name', '传送球'), 'x': round(m['x'], 1), 'z': round(m['z'], 1), 'f': fl((m['x'], m['y'], m['z'])), 'c': cp((m['x'], m['y'], m['z'])),
                                       'to': {'x': round(t[0], 1), 'z': round(t[2], 1), 'f': fl(t), 'c': cp(t)}})
    doors = [d['id'] for d in (g.layout or {}).get('marks', {}).get('site', []) if d.get('n') == REDDOOR_NAME and any(math.hypot(d['x'] - x, d['z'] - z) < 4 for x, z in g.panel_gone)]
    fakes = [{'id': rid, 'n': DB.name.get(g.ent.get(m['lid'])) or '?', 'v': m.get('val') or 0, 'x': round(m['x'], 1), 'z': round(m['z'], 1), 'f': fl((m['x'], m['y'], m['z'])), 'ic': item_icon(g.ent.get(m['lid']))}
             for rid, m in sorted(g.mv.items()) if g.ent.get(m.get('lid')) in FAKE_PID and 'x' in m and abs(m['x']) < 5000 and not m.get('dead')]
    return {'fakes': fakes, 'balls': sorted(balls, key=lambda b: b['id']), 'dopen': sorted(doors), 'cab': sorted(c for c in g.cab_open if c is not None),
            'mimic': [{'id': r, 'x': round(p[0], 1), 'z': round(p[2], 1), 'f': fl(p)} for r, p in sorted(g.mimic.items())]}

def chest_snapshot(g):
    op = {c for c in g.opened if c is not None}
    for cid, val in g.manual.items():
        (op.add if val else op.discard)(cid)
    cids = {c['id'] for c in (g.layout or {}).get('marks', {}).get('chest', [])}
    # park：布局里有这口棺材，但它的运行期实体位置被停在场外（Position = (10000,0,0)，虫谷巨椁）——还没现身，疑似要先激活机关
    park = sorted({m['lid'] for m in g.mv.values() if m.get('lid') in cids and abs(m.get('x', 0)) >= 5000} - op)
    # pend：箱子实体已经下发、但位置还停在场外 (10000,0,0) 的个数。开局所有生成点的箱子一次发完，走近（或被人开掉）才给真实坐标；
    # 7 局里“箱子实体数 = 主体生成点数”有 5 局严格成立 -> 前端用它判断剩下那些没定位的生成点是不是都有箱
    box = [m for m in g.mv.values() if m.get('ck') and m.get('lid') not in cids]       # 运行期刷出来的箱子实体（不含布局里本来就有的）
    pend = sum(1 for m in box if '_real' not in m)
    # 生成点：real 已刷出（箱子实体落在这里）/ none 本局没刷 / sure 肯定有、还没走近 / guess 同朝向的 n 个点里有 k 口（见 spawn_deduce）
    real = g.real | op
    none, sure, guess, pname = spawn_deduce(g, real)
    return {'none': sorted(none), 'sure': sorted(sure), 'guess': {str(k): v for k, v in guess.items()}, 'pn': {str(k): v for k, v in pname.items()}, 'pc': {str(k): v for k, v in g.pcand.items()},
            'tot': len(g.boxes), 'rn': {str(k): v for k, v in g.rname.items()},
            'opened': sorted(op), 'auto': sorted(c for c in g.opened if c is not None), 'dug': sorted(d for d in g.dug if d is not None),
            'hid': sorted(h for h in g.hidden if h not in op and h not in g.real), 'park': park, 'real': sorted(real), 'pend': pend, 'dyn': dyn_snapshot(g)}

def stat_snapshot(g):
    now = time.time(); now_ms = now * 1000
    hz = sum(1 for t in g.pos_times if now_ms - t <= 3000) / 3.0
    return {'now': round(now_ms, 1), 'pkt_age': round(now - STAT['last_pkt_wall'], 2) if STAT['last_pkt_wall'] else -1,
            'cap': datetime.datetime.fromtimestamp(STAT['last_pkt_ts']).strftime('%H:%M:%S') if STAT['last_pkt_ts'] else '',
            'hz': round(hz, 1), 'n_pos': g.n_pos, 'pkts': STAT['pkts'], 'msgs': STAT['msgs'],
            'mode': STAT['mode'], 'done': STAT['done'], 'uid': UID, 'hist': not HIST['child_mode'], 'title': HIST['title'],
            'net': {k: NET[k] for k in NET_KEYS if NET[k]}, 'cfgwarn': CFG_VER['warn']}

def hello_snapshot():
    with LOCK:
        g = GAME
        return {'layout': g.layout, 'pos': g.pos, 'trail': g.trail[-3000:], 'items': items_snapshot(g),
                'chest': chest_snapshot(g), 'nuo': nuo_snapshot(g), 'mates': mates_snapshot(g), 'stat': stat_snapshot(g), 'fog': g.fog.snapshot() if g.fog else None}

def pump():
    """30Hz 合并推送：坐标立即发（最多延迟 33ms），物品/宝箱变化限 5Hz，状态 1Hz"""
    last_items = last_stat = last_fog = last_chest = 0.0
    while True:
        time.sleep(1 / 30)
        try: last_items, last_stat, last_fog, last_chest = _pump_once(last_items, last_stat, last_fog, last_chest)
        except Exception as e:               # 快照算挂了不能让推送线程死掉（页面会整个不动且没有任何提示）：计数，顶栏显示
            NET['pump_fail'] += 1
            if NET['pump_fail'] in DECODE_WARN_AT: print('[pump] 第 %d 次推送失败: %r' % (NET['pump_fail'], e), flush=True); traceback.print_exc()

_MATES_AT = [0.0]
_HD_AT = [0.0]
def _pump_once(last_items, last_stat, last_fog, last_chest):
    if True:
        now = time.time(); evs = []
        with LOCK:
            g = GAME
            if g.pending:
                evs.append(('pos', {'p': g.pos, 'pts': g.pending})); g.pending = []; g.hd_dirty = False
            elif g.hd_dirty and now - _HD_AT[0] > 0.06:             # 原地转身：没有位置包，单独推朝向（限 15Hz）
                _HD_AT[0] = now; g.hd_dirty = False; evs.append(('hd', g.hd))
            if g.items_dirty and now - last_items > 0.2:
                last_items = now; evs.append(('items', items_snapshot(g))); g.items_dirty = False
            if (g.chest_dirty or g.nuo_dirty) and now - last_chest > 0.2:      # 和物品一样限 5Hz：宝箱怪追人 / 有人背着傩面走时每个包都置脏，以前是 30Hz 全量重算
                last_chest = now
                if g.chest_dirty: evs.append(('chest', chest_snapshot(g))); g.chest_dirty = False
                if g.nuo_dirty: evs.append(('nuo', nuo_snapshot(g))); g.nuo_dirty = False
            if g.mates_dirty and now - _MATES_AT[0] > 0.2:
                _MATES_AT[0] = now; evs.append(('mates', mates_snapshot(g))); g.mates_dirty = False
            if g.fog and g.fog.dirty and now - last_fog > 0.2:      # 迷雾：只发变化的矩形，限 5Hz
                last_fog = now; evs.append(('fog', {'ver': g.layout_ver, 'p': g.fog.patches()}))
            if now - last_stat > 1.0:
                last_stat = now; evs.append(('stat', stat_snapshot(g)))
        for e, d in evs: HUB.publish(e, d)
        return last_items, last_stat, last_fog, last_chest

# ---------------------------------------------------------------- TCP：布局 ZIP（重组实现在 netcap.py）
def _on_layout(msg, data):
    """实时地图的默认处理：追赶阶段只记最新一份，否则立刻画。set_layout 在调用时才取（回归脚本会临时换掉 V.set_layout）"""
    if CATCHUP['on']: CATCHUP['msg'] = (msg, data); CATCHUP['n'] += 1
    else: set_layout(msg, data)

class TcpWatch(NC.TcpWatch):
    def __init__(self, on_layout=None):
        super().__init__(on_layout or _on_layout, LP.decode_bytes)

TCPW = TcpWatch()
# --follow 启动时文件里往往已经有好几局（实测 255MB / 7 局）。以前把每一局的布局都画一遍、每一局的 852 消息都解一遍（5.7s，
# 其中 80% 花在早就结束的对局上），期间页面上旧地图一张张闪过。现在“追赶阶段”只重组 TCP 找布局（≈1s），UDP 先攒着：
# 每发现一份新布局，就把它之前 KEEP_BEFORE 秒以前攒的包丢掉（那是上一局的）；读到文件末尾后只画最后一份布局、只解最后一局的包。
CATCHUP = {'on': False, 'msg': None, 'n': 0}
KEEP_BEFORE = 60.0            # 布局包之前保留多少秒的 UDP（对局连接都是在布局下发之后才建的，留 60s 余量）
CATCHUP_MAX = 96 << 20        # 攒的 UDP 超过这么多字节（一直没见到布局）就放弃快速启动，按老办法全量处理

RESTART = threading.Event()
FAST_START = True             # --full-scan 关掉

# ---------------------------------------------------------------- 历史对局（目录在 history.py；点一局 = 另起一个只回放那一局的子服务）
HIST = {'lock': threading.Lock(), 'files': [], 'busy': False, 'child': None, 'port': None, 'child_mode': False, 'title': '', 'seek': 0}
def _hist_meta(msg):
    return {'space': first(msg, F_SPACE), 'map': RD.guess_map(placed_pids(msg), needs_floors(msg))['name']}
def _hist_scan():
    try:
        paths = []
        for p in [STAT.get('src')] + sorted(glob.glob(ROOT + '/logs/pcap/*.pcap'), reverse=True):
            if p and os.path.exists(p) and os.path.realpath(p) not in [os.path.realpath(q) for q in paths]: paths.append(p)
        files = [{'path': p, 'name': os.path.basename(p), 'live': p == STAT.get('src'), 'games': None} for p in paths]
        with HIST['lock']: HIST['files'] = files
        # logs/pcap/.hist_from（可选，一行 epoch 秒）：早于它的对局不进目录——用户清掉旧对局后，正在抓的文件里可能还留着那几局
        try: cut = float(open(ROOT + '/logs/pcap/.hist_from').read().strip())
        except Exception: cut = 0
        seen = set()              # 正在抓的文件和它的归档副本内容相同：同一局（spaceId + 布局包时刻）只列一次，先到先得（正在抓的排第一）
        for f in files:
            try: d = HI.index(f['path'], LP.decode_bytes, _hist_meta, CACHE)
            except Exception as e:
                print('[hist] %s 建目录失败: %r' % (f['name'], e), flush=True); d = {'games': [], 'last': 0}
            gs = [g for g in d['games'] if g['t'] >= cut and (g['space'], int(g['t'])) not in seen]
            seen.update((g['space'], int(g['t'])) for g in gs)
            with HIST['lock']: f['games'] = gs; f['last'] = d.get('last', 0)
    finally: HIST['busy'] = False
def hist_list(rescan):
    """对局目录（后台扫，扫完之前 games = null）。rescan = 打开面板时重扫一遍：没变的文件走缓存，正在抓的只补扫新增部分"""
    with HIST['lock']:
        if rescan and not HIST['busy']:
            HIST['busy'] = True; threading.Thread(target=_hist_scan, daemon=True).start()
        return {'busy': HIST['busy'], 'keep': hist_keep(), 'files': [{'name': f['name'], 'live': f['live'], 'mb': round(os.path.getsize(f['path']) / 1e6) if os.path.exists(f['path']) else 0,
                 'del': (not f['live']) and not _pcap_busy(f['path']) and os.path.dirname(os.path.realpath(f['path'])) == os.path.realpath(PCAP_DIR), 'games': f['games'] and [{'t': g['t'], 'space': g['space'], 'map': g['map']} for g in f['games']]} for f in HIST['files']]}
PCAP_DIR = ROOT + '/logs/pcap'
AUTO_PCAP = __import__('re').compile(r'^\d{4}-\d{2}-\d{2}_\d{4}\.pcap$')      # start.sh 自动起名的抓包；手动归档的（带说明的名字）不会被自动清理
def _pcap_busy(p):
    """这个抓包是不是还在被写（别的服务 / tcpdump 正在用）：2 分钟内改过就算。这样的文件不删"""
    try: return time.time() - os.path.getmtime(p) < 120
    except OSError: return False
def hist_keep(days=None):
    """自动清理的保留天数（logs/pcap/.keep_days；0 = 不自动清）。给 days 就写入"""
    f = PCAP_DIR + '/.keep_days'
    if days is not None:
        try: open(f, 'w').write('%d\n' % max(0, min(365, int(days))))
        except Exception as e: print('[hist] 写 .keep_days 失败: %r' % e, flush=True)
    try: return max(0, int(open(f).read().strip()))
    except Exception: return 7
def hist_autoclean():
    """启动时：删掉 logs/pcap 里超过保留天数的自动抓包（只碰 start.sh 起名的文件，不碰正在跟读的那个）"""
    days = hist_keep(); out = []
    if days <= 0: return out
    live = os.path.realpath(STAT.get('src') or '')
    for p in glob.glob(PCAP_DIR + '/*.pcap'):
        try:
            if not AUTO_PCAP.match(os.path.basename(p)) or os.path.realpath(p) == live or _pcap_busy(p): continue
            if time.time() - os.path.getmtime(p) < days * 86400: continue
            os.remove(p); out.append(os.path.basename(p))
            c = CACHE + '/hist_%s.json' % os.path.basename(p)
            if os.path.exists(c): os.remove(c)
        except Exception as e: print('[hist] 自动清理 %s 失败: %r' % (p, e), flush=True)
    if out: print('[hist] 自动清理：删了 %d 个超过 %d 天的抓包 %s' % (len(out), days, out), flush=True)
    return out
def hist_delete(name):
    """删一个归档抓包（name = 文件名；'*' = 全部归档）。只删 logs/pcap 目录里的、不是正在跟读的文件 -> {'ok': [文件名], 'err'}"""
    live = os.path.realpath(STAT.get('src') or ''); ok = []; err = ''
    for p in sorted(glob.glob(PCAP_DIR + '/*.pcap')):
        b = os.path.basename(p)
        if name != '*' and b != name: continue
        if os.path.realpath(p) == live or _pcap_busy(p): err = '%s 正在抓包 / 刚写过，不能删（先停止抓包）' % b; continue
        if os.path.dirname(os.path.realpath(p)) != os.path.realpath(PCAP_DIR): continue
        try:
            os.remove(p); ok.append(b)
            c = CACHE + '/hist_%s.json' % b
            if os.path.exists(c): os.remove(c)
        except Exception as e: err = '%s 删不掉: %s' % (b, e)
    if ok:
        _hist_kill()                      # 正在回放的可能就是被删的文件
        print('[hist] 删除抓包 %s' % ok, flush=True)
        with HIST['lock']: HIST['files'] = [f for f in HIST['files'] if not (f['name'] in ok and not f['live'])]
    elif not err: err = '没有这个文件'
    return {'ok': ok, 'err': err}
def _hist_kill():
    c = HIST['child']
    if c and c.poll() is None:
        c.terminate()
        try: c.wait(3)
        except Exception: c.kill()
    HIST['child'] = None
atexit.register(_hist_kill)
def hist_open(fi, gi, pace):
    """另起一个子服务回放第 fi 个文件的第 gi 局 -> {'port'} 或 {'err'}。同时只留一个子服务"""
    with HIST['lock']:
        try: f = HIST['files'][fi]; g = f['games'][gi]
        except Exception: return {'err': '没有这一局（目录还没扫完？）'}
        _hist_kill()
        s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()
        title = '%s %s #%s' % (datetime.datetime.fromtimestamp(g['t']).strftime('%m-%d %H:%M'), g['map'] or '', g['space'])
        cmd = [sys.executable, os.path.abspath(__file__), '--replay', f['path'], '--uid', str(UID), '--port', str(port), '--pace', '%g' % pace,
               '--seek', str(g['off']), '--from', '%.3f' % (g['t'] - 5), '--child', title, '--no-cache']
        if g.get('end'): cmd += ['--until', '%.3f' % (g['end'] - 6)]
        log = open(CACHE + '/hist_child.log', 'w')
        HIST['child'] = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT); HIST['port'] = port
    for _ in range(150):                               # 等子服务开始监听（导入配置表要 2~3 秒）
        if HIST['child'] is None or HIST['child'].poll() is not None: return {'err': '回放服务没起来，看 work/live/cache/hist_child.log'}
        try: socket.create_connection(('127.0.0.1', port), 0.2).close(); return {'port': port, 'title': title}
        except OSError: time.sleep(0.2)
    return {'err': '回放服务启动超时'}

def _clock(v, day, first_ts):
    """--from / --until：HH:MM:SS（抓包第一天的钟点，比第一个包早就算第二天）或抓包时间戳（秒，小数）"""
    if ':' not in v: return float(v)
    hh, mm, ss = [int(x) for x in v.split(':')]
    t = datetime.datetime.combine(day, datetime.time(hh, mm, ss)).timestamp()
    return t + 86400 if t < first_ts else t

def feed(path, replay, pace, from_hms, loop, until_hms=None):
    first = True
    while True:
        if not first:                                # 重播：清空动态状态，布局/底图保留
            print('[replay] 重新开始', flush=True)
            with LOCK:
                GAME.reset_dynamic(); STAT['session'] = None; STAT['pkts'] = STAT['msgs'] = 0
                FLOWS.clear(); TCPW.flows.clear(); TCPW.seen.clear()      # seen 不清的话含多局的抓包第二遍所有布局都被去重跳过，地图停在最后一局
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
        for rec in pcap_records(path, not replay, RESTART, HIST['seek']):
            if rec is None:                          # 读到文件末尾
                if CATCHUP['on']: flush('已追上抓包文件末尾')
                elif not replay and t_start: print('[follow] 已追上抓包文件末尾：%.2fs（全量处理）' % (time.time() - t_start), flush=True)
                t_start = 0
                load_cached_layout('抓包文件里没有布局包（抓包是进图之后才开始的？）')
                continue
            ts, link, pkt = rec
            if day is None:
                day = datetime.date.fromtimestamp(ts)
                if from_hms: from_ts = _clock(from_hms, day, ts)
                if until_hms: until_ts = _clock(until_hms, day, ts)
            r = parse_ip(link, pkt)
            if not r: continue
            proto, key, seq, pay = r
            if proto == 'tcp':                       # 布局 ZIP 不受 --from 影响，保证能拿到底图
                if len(pay) < 300 and _PARTY_MAGIC in pay: party_scan(pay)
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
        if any(NET.values()): print('[net] 丢弃 / 淘汰计数: %s' % dict(NET), flush=True)
        if loop: time.sleep(3.0)
        else: RESTART.wait()

# ---------------------------------------------------------------- HTTP
class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, TimeoutError)): return
        super().handle_error(request, client_address)

PATH_CACHE = {}
GUARDED = ('/toggle', '/restart', '/state', '/events', '/path', '/history', '/history/open', '/history/delete', '/history/keep')
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, ctype, body, cache='no-store'):
        self.send_response(code); self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body))); self.send_header('Cache-Control', cache)
        self.end_headers(); self.wfile.write(body)
    def _json(self, obj): self._send(200, 'application/json', json.dumps(obj, ensure_ascii=False).encode())
    def _allowed(self, path):
        """只给本机页面用。Host 不是 127.0.0.1 / localhost -> 拒绝（DNS 重绑定）；
        会改状态 / 读状态的接口，浏览器声明是跨站请求（别的网页里的 <img> / fetch）-> 拒绝。curl / CDP 脚本不带这些头，照常放行。"""
        host = (self.headers.get('Host') or '').rsplit(':', 1)[0]
        if host not in ('127.0.0.1', 'localhost'): return False
        if path in GUARDED:
            if (self.headers.get('Sec-Fetch-Site') or 'none') not in ('same-origin', 'none'): return False
            o = self.headers.get('Origin')
            if o and urlparse(o).netloc != self.headers.get('Host'): return False
        return True
    def do_GET(self):
        u = urlparse(self.path); path = u.path; q = parse_qs(u.query)
        if not self._allowed(path): return self._send(403, 'text/plain', b'forbidden')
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
            elif path == '/path':                       # 指路箭头沿着路走：?v=<布局版本>&q=f,x0,z0,x1,z1|f,…  ->  {'v', 'paths': [[[x,z],…] 或 null]}
                with LOCK: nav = GAME.nav; ver = GAME.layout_ver
                parts = (q.get('q', [''])[0].split('|'))[:48]; groups = {}; got = {}
                if len(PATH_CACHE) > 1200:               # 淘汰最早的一半；整表清空的话另一个请求线程刚算完的会被读成“无路”
                    for k in list(PATH_CACHE)[:600]: PATH_CACHE.pop(k, None)
                for part in parts:                      # 同一个起点的归成一组，一次搜完（人在动的时候二十几条箭头同一个起点）
                    if (ver, part) in PATH_CACHE: got[part] = PATH_CACHE[(ver, part)]; continue
                    try: f, x0, z0, x1, z1 = part.split(','); groups.setdefault((int(f), float(x0), float(z0)), []).append((part, float(x1), float(z1)))
                    except Exception: PATH_CACHE[(ver, part)] = got[part] = None
                for (f, x0, z0), ts in groups.items():
                    try: res = nav.paths_from(f, x0, z0, [(t[1], t[2]) for t in ts]) if nav else [None] * len(ts)
                    except Exception as e: print('[path] 算不出: %r' % (e,), flush=True); res = [None] * len(ts)
                    for t, r in zip(ts, res): PATH_CACHE[(ver, t[0])] = got[t[0]] = r
                out = [got.get(part) for part in parts]
                self._json({'v': ver, 'paths': out})
            elif path.startswith('/scene/'):           # 场景俯视渲染图（终点房）
                nm = os.path.basename(path)[:-4]; f = ROOT + '/maps/scene_render/%s.png' % nm
                if not re.fullmatch(r'[A-Za-z0-9_]+', nm) or not os.path.exists(f): return self._send(404, 'text/plain', b'')
                self._send(200, 'image/png', open(f, 'rb').read(), 'max-age=3600')
            elif path.startswith('/sprite/'):
                key = path[8:].split('.')[0]; iso = key.endswith('_iso'); m = META.get(key[:-4] if iso else key)
                f = ROOT + '/maps/prop_render/%s%s.png' % (m['file'], '_iso' if iso else '') if m else None
                if not f or not os.path.exists(f): return self._send(404, 'text/plain', b'')
                self._send(200, 'image/png', open(f, 'rb').read(), 'max-age=86400')
            elif path.startswith('/icon/'):
                f = ROOT + '/maps/prop_icons/' + os.path.basename(path)
                if not f.endswith('.png') or not os.path.exists(f): return self._send(404, 'text/plain', b'')
                self._send(200, 'image/png', open(f, 'rb').read(), 'max-age=86400')
            elif path == '/v2':
                self._send(200, 'text/html; charset=utf-8', open(HTML_V2, 'rb').read())
            elif path.startswith('/itemicon/'):          # 物品图标（work/live/itemicons.py 从游戏 icon 包导出）
                f = IC.OUT + '/' + os.path.basename(path)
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
                if STAT['mode'] != 'replay': self._json({'ok': False, 'err': '只有回放能重播'})      # 实时跟读时 RESTART 就是读包循环的停止信号，置了抓包线程就退出
                else: RESTART.set(); self._json({'ok': True})
            elif path == '/state': self._json(hello_snapshot())
            elif path == '/history': self._json(hist_list(bool(q.get('scan'))) if not HIST['child_mode'] else {'busy': False, 'files': []})
            elif path in ('/history/delete', '/history/keep'):
                # 会删文件：只认本页面发来的 fetch（same-origin）或不带这个头的本机脚本；直接在地址栏敲 / 别处跳转过来的一律拒绝
                if HIST['child_mode'] or self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin'): return self._send(403, 'text/plain', b'forbidden')
                if path == '/history/keep':
                    try: return self._json({'keep': hist_keep(int(q['d'][0]))})
                    except Exception: return self._json({'err': '参数不对'})
                r = hist_delete((q.get('name') or [''])[0]); self._json(r)
            elif path == '/history/open':
                if HIST['child_mode']: return self._json({'err': '回放页面里不能再开回放'})
                try: fi, gi, pace = int(q['f'][0]), int(q['g'][0]), max(0.0, min(200.0, float(q.get('pace', ['0'])[0])))
                except Exception: return self._json({'err': '参数不对'})
                self._json(hist_open(fi, gi, pace))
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
    ap.add_argument('--uid', type=int, default=None, help='自己的内部 uid（不是游戏里显示的工号）。一般不用给：会从手机上行包里自动认出来并记住')
    ap.add_argument('--port', type=int, default=8878)
    ap.add_argument('--pace', type=float, default=1.0, help='回放倍速；0 = 不等待一口气放完')
    ap.add_argument('--from', dest='from_', default=None, help='回放起点 HH:MM:SS，或抓包时间戳（秒）')
    ap.add_argument('--until', default=None, help='回放终点 HH:MM:SS 或抓包时间戳（到点停住，状态保留）')
    ap.add_argument('--seek', type=int, default=0, help='从 pcap 的这个字节偏移开始读（记录边界；历史对局用，见 history.py）')
    ap.add_argument('--child', default=None, metavar='标题', help='作为“历史对局”的子服务运行：页面显示这个标题，不再提供历史按钮')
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
    UID = a.uid or saved_uid() or UID
    FOG_OPT['r'] = max(1.0, a.fog_r); FOG_OPT['room'] = a.fog_room
    STAT['mode'] = 'replay' if a.replay else 'follow'; STAT['src'] = src
    HIST['seek'] = a.seek; HIST['child_mode'] = a.child is not None; HIST['title'] = a.child or ''
    if a.follow and not HIST['child_mode']: hist_autoclean()      # 只在真正跟读抓包时清（回放 / 测试不删东西）
    if HIST['child_mode']:                            # 子回放服务：主服务没了（被 kill 也算）就自己退出，不留孤儿进程
        def _watch_parent():
            if os.name == 'nt':                       # Windows：父进程死了 getppid 不会变成 1，改成等父进程句柄
                import ctypes
                h = ctypes.windll.kernel32.OpenProcess(0x00100000, False, os.getppid())      # SYNCHRONIZE
                if h: ctypes.windll.kernel32.WaitForSingleObject(h, 0xFFFFFFFF)
                os._exit(0)
            while os.getppid() != 1: time.sleep(2)
            os._exit(0)
        threading.Thread(target=_watch_parent, daemon=True).start()
    print('[cfg] 物品名 %d 条，带价值的 prefab %d 个' % (len(DB.name), len(DB.value)), flush=True)
    if CFG_VER['warn']: print('[cfg] 警告：%s' % CFG_VER['warn'], flush=True)
    if a.layout and os.path.exists(a.layout):
        try: _raw = open(a.layout, 'rb').read(); set_layout(LP.decode_bytes(_raw), _raw, 'file')
        except Exception as e: print('初始布局失败:', e)
    elif a.layout: print('--layout %s 不存在' % a.layout, flush=True)
    def feed_guard():
        try: feed(src, bool(a.replay), a.pace, a.from_, a.loop, a.until)
        except BaseException as e:           # 含 SystemExit（不是 pcap 文件）：非主线程里会被悄悄吞掉，这里打出来并让顶栏显示
            NET['feed_dead'] += 1; print('[feed] 抓包线程退出: %r' % (e,), flush=True); traceback.print_exc()
    threading.Thread(target=feed_guard, daemon=True).start()
    threading.Thread(target=pump, daemon=True).start()
    print('打开 http://127.0.0.1:%d   (%s %s, uid=%d)' % (a.port, STAT['mode'], src, UID), flush=True)
    srv = None; port = a.port
    for cand in range(a.port, a.port + 12):
        try:
            srv = QuietServer(('127.0.0.1', cand), Handler); port = cand; break
        except OSError:
            continue
    if srv is None:
        print('端口 %d-%d 都被占用，请先结束旧的服务（Mac：pkill -f live_map_v2.py；Windows：任务管理器里结束 python）' % (a.port, a.port + 11), flush=True)
        return 3
    if port != a.port:
        print('端口 %d 被占用，改用 %d' % (a.port, port), flush=True)
        print('open http://127.0.0.1:%d' % port, flush=True)
    srv.serve_forever()

if __name__ == '__main__':
    try: rc = main()
    except KeyboardInterrupt:           # Ctrl+C：正常停止，不刷一屏调用栈
        print('\n已停止', flush=True); rc = 0
    sys.exit(rc)
