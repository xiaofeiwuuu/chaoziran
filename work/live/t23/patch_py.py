import re, sys
p = 'live_map_v2.py'; s = open(p).read()
def rep(a, b, n=1):
    global s
    assert s.count(a) == n, (s.count(a), a[:70])
    s = s.replace(a, b)

# ---- 属性 id
rep("A_POS, A_MOVE, A_PICKUP, A_OBJVALUE, A_INCABINET, A_BOXSTATE, A_DIG, A_BOXOPEN = 1, 16, 34, 41, 59, 73, 174, 177\n",
"A_POS, A_MOVE, A_PICKUP, A_OBJVALUE, A_INCABINET, A_BOXSTATE, A_DIG, A_BOXOPEN = 1, 16, 34, 41, 59, 73, 174, 177\n"
"A_LIFE, A_TELEPORT, A_LIGHT, A_BROADCAST, A_BAG, A_FACE, A_GHOSTLOOP = 6, 23, 55, 88, 164, 274, 335   # TASK23：傩面 / 隐藏门 / 悬魂梯灯\n")

# ---- 状态
rep("        self.dug = set()\n        self.items_dirty",
"""        self.dug = set()
        self.hidden = set()           # 被服务器从场景里移除的布局实体 / 宝箱生成点（LifeState=4 后进了移除列表；开场就没刷出来，或等机关触发）
        self.open_log = []            # [(宝箱 id, 抓包时间, x, y, z)]：最近开的棺材（傩面出自哪口棺材用）
        self.bag = []                 # 我的背包（ActorBag）里的运行期实体 id
        self.nuo = {}                 # 傩面实体 rid -> {'t0','from','gone','placed'}
        self.face = None              # 面具台的 FaceInstallation 属性原始值（出现过才有）
        self.bcast = []               # 最近的 BroadcastEvent 原始值
        self.lamps = {}               # 悬魂梯灯：布局 id -> LightState
        self.loop = []                # GhostLoopInfo 原始值（悬魂梯这局点名的灯）
        self.nuo_dirty = True
        self.items_dirty""")

# ---- 分类：悬魂梯机关灯 -> site(slamp)；面具台 need；悬魂梯相关 hs
rep("SITE_TIP = {'mask': '需要“傩面”激活（游戏文案：需要傩面激活 / 激活祭坛后可挖宝）。配置里只有 1 个面具台、1 种傩面，没有 3 个槽位；要放几个待实测',",
"""NUO_NEED = 3                          # 面具台要放几个傩面：用户实测口径（配置表 / 布局里查不到数量字段）
NUO_PID = {i for i, n in DB.name.items() if n == '傩面'}       # 傩面物品 prefab（100254）：按名字认
SITE_TIP = {'mask': '集 %d 个“傩面”放到这里“激活”，再到旁边祭坛“传送”进天宫。数量按实测口径（%d）：配置里只有 1 个面具台、1 种傩面，查不到数量字段。傩面从棺材里随机出' % (NUO_NEED, NUO_NEED),
            'slamp': '悬魂梯的石灯（游戏文案“七星灯已点燃{0}盏”），可「开启 / 关闭」',""")
rep("""            if st == 'bagua' and ('阴' in n2 or '阳' in n2): ex['sub'] = '阴' if '阴' in n2 else '阳'
            return 'site', ex""",
"""            if st == 'bagua' and ('阴' in n2 or '阳' in n2): ex['sub'] = '阴' if '阴' in n2 else '阳'
            if st == 'mask': ex['need'] = NUO_NEED
            return 'site', ex
        if '机关灯' in n:                                                 # 悬魂梯机关灯（以前归在 mech 里，只有一个小点）
            return 'site', {'t': 'slamp', 'n': n, 'tip': SITE_TIP['slamp'], 'act': ITEM_ACT.get(pid, '开启')}""")

# ---- 隐藏门
rep("_meta_path = ROOT + '/maps/prop_render/meta.json'",
"""HID_WALL_MAX = 5.0                    # 传送门背后多少米内的堵门片算“它贴着的那堵墙”
def mark_hidden_doors(marks, blockers, floors):
    \"\"\"疑似隐藏门：通往“独立区域”（悬魂梯）的图内传送门。判据全部来自下发数据 / 配置表，不写死 prefab id：
      a) 它是传送门类（f12==6、交互“传送”），但配置表没给小地图图标（UGC2PrefabConfig f27 为空；同图的侧门都有 ui_img_man_2）-> 游戏小地图上不显示
      b) 它的“传送终点”落在独立区域层（悬魂梯）
      c) 背后 HID_WALL_MAX 米内正好有一块堵门片（kind=100）、朝向一致 -> 门就嵌在这堵封死的门洞墙上；这块堵门片记到 m['wall']
    运行期还有一条（见 apply_852 的 hidden）：开局服务器把这个实体移除了。
    堵门片本身的配置（名字 / 贴图 / 类型）和其它 57 块完全一样、运行期也没有任何状态属性，所以单看堵门片分不出来——能分出来的只有“门”这个实体。\"\"\"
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

_meta_path = ROOT + '/maps/prop_render/meta.json'""")
rep("""    blockers = BM.extract_blockers(msg, BLOCK_KINDS, LP._v3, with_y=True)
    for b in blockers: b['f'] = FL.floor_at(floors, b['x'], b['y'], b['z']) if floors else None
""", """    blockers = BM.extract_blockers(msg, BLOCK_KINDS, LP._v3, with_y=True)
    for b in blockers: b['f'] = FL.floor_at(floors, b['x'], b['y'], b['z']) if floors else None
    mark_hidden_doors(marks, blockers, floors)
""")

# ---- 模板实体表（坐标 100,100,100 的实体：运行期物品 / 宝椁的 lid 指向它）
rep("""def needs_floors(msg):""", """def template_ids(msg):
    return {(e.get('GBKPIAPPCME') or [None])[0] for e in msg.get('KMMNMELFDOI', []) if LP.is_placeholder(*LP._v3(e.get('HOCJJPLIFDP'))[::2])}

def needs_floors(msg):""")
rep("        GAME.rooms, GAME.ent, GAME.base = rooms, ent, None\n        GAME.floors = floors;",
    "        GAME.rooms, GAME.ent, GAME.base = rooms, ent, None; GAME.tpl = template_ids(msg); GAME.nuo_dirty = True\n        GAME.floors = floors;")
rep("        GAME.rooms, GAME.ent, GAME.base = rooms, ent, None\n        GAME.floors = None;",
    "        GAME.rooms, GAME.ent, GAME.base = rooms, ent, None; GAME.tpl = template_ids(msg); GAME.nuo_dirty = True\n        GAME.floors = None;")
rep("        self.ent = {}                 # 布局实体 id -> prefab id\n",
    "        self.ent = {}                 # 布局实体 id -> prefab id\n        self.tpl = set()              # 模板实体 id（坐标 100,100,100；运行期物品 / 宝椁的 lid 指向它）\n")
open(p, 'w').write(s); print('ok')
