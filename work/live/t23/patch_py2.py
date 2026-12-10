p = 'live_map_v2.py'; s = open(p).read()
def rep(a, b, n=1):
    global s
    assert s.count(a) == n, (s.count(a), a[:70])
    s = s.replace(a, b)
rep("        self.bag = []                 # 我的背包（ActorBag）里的运行期实体 id\n",
    "        self.bags = {}                # 玩家 rid -> 背包（ActorBag）里的运行期实体 id 列表\n        self.mapev = None             # 对局实体的 MapEvents 原始值（“隐域显现”之类的地图事件；格式没核对，只记原值）\n")
rep("""            if kind == K_ACTOR:
                if lid != UID: continue            # 只处理自己，不做其他玩家
                g.my_rid = rid
""", """            if kind == K_GAME:                     # 对局实体：广播 / 地图事件只记原始值（“{0}获得了傩面”“隐域显现”走的应该是这里，格式待实测）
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
""")
rep("K_ITEM, K_MOVEITEM, K_ACTOR = 1, 2, 4\n", "K_ITEM, K_MOVEITEM, K_ACTOR, K_GAME = 1, 2, 4, 13\nA_MAPEVENTS = 154\n")
rep("""                m = g.mv.get(rid)
                if m is None: m = g.mv[rid] = {'lid': lid}
                if lid: m['lid'] = lid
""", """                m = g.mv.get(rid)
                if m is None: m = g.mv[rid] = {'lid': lid}
                if lid: m['lid'] = lid
                if m['lid'] in g.hidden: g.hidden.discard(m['lid']); g.chest_dirty = True; print('[hidden] 布局实体 id=%s 又出现了（隐藏门 / 隐藏宝箱现身）' % m['lid'], flush=True)
                is_nuo = g.ent.get(m['lid']) in NUO_PID
""")
rep("""                            m['x'], m['y'], m['z'] = v[0] / sc, v[1] / sc, v[2] / sc
                            if 'val' in m: g.items_dirty = True
""", """                            m['x'], m['y'], m['z'] = v[0] / sc, v[1] / sc, v[2] / sc
                            if 'val' in m: g.items_dirty = True
                    elif k == A_TELEPORT:
                        v = _vals(a); sc = (a.get('LDIPJIKLJFH') or [0])[0] or 100     # 运行期才摆到位的东西（虫谷宝椁：Position 是占位的 (10000,0,0)，真位置走 Teleport）
                        if len(v) >= 3:
                            m['x'], m['y'], m['z'] = v[0] / sc, v[1] / sc, v[2] / sc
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
""")
rep("""                        if len(v) >= 2 and v[1] >= 4:
                            cid = m['lid']; how = ''
                            if cid is None:            # 运行期才刷出来的宝椁（昆仑 / 虫谷：布局里只有“宝箱生成点”）：按位置认最近的生成点
                                cid = _spawn_chest(g, m); how = '，按位置对到生成点' if cid is not None else ''
""", """                        if len(v) >= 2 and v[1] >= 6 and not v[0]: m['nospawn'] = 1      # [0, 6, …]：没人开、阶段 6，随后实体被移除 = 这个生成点本局没刷 / 被隐藏（以前被误记成“已开”）
                        elif len(v) >= 2 and v[1] >= 4:
                            cid = m['lid']; how = ''
                            if cid is None or cid in g.tpl:    # 运行期才刷出来的宝椁（昆仑 / 虫谷：布局里只有“宝箱生成点”，lid 是空的或指向模板实体）：按位置认最近的生成点
                                c2 = _spawn_chest(g, m)
                                if c2 is not None: cid = c2; how = '，按位置对到生成点'
                            if cid is not None and 'x' in m and abs(m['x']) < 5000 and not any(o[0] == cid for o in g.open_log):
                                g.open_log.append((cid, ts, m['x'], m['y'], m['z'])); del g.open_log[:-40]
""")
rep("""        gone = []
        for v in msg.get('KGHDONLJCDP', []): gone.extend(v if isinstance(v, list) else [v])
        for rid in gone:
            if g.mv.pop(rid, None) is not None: g.items_dirty = True
""", """                if is_nuo: _nuo_seen(g, rid, m, ts)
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
    \"\"\"ActorBag 属性（MAFBGJDPKPH = 内嵌 protobuf：repeated 2 = 一格 {1: 格号, 2: 运行期实体 id, …}）-> 背包里的实体 id 列表\"\"\"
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
    \"\"\"傩面实体（prefab 100254）有更新：第一次见就登记；第一次拿到真实坐标时找“刚开的棺材”\"\"\"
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
    \"\"\"傩面实体被移除：在面具台附近消失（它自己的坐标，或拿着它的是我而我在面具台旁）= 推断“已放上面具台”\"\"\"
    n = g.nuo[rid]; n['gone'] = ts; s = _mask_site(g); near = False
    if s:
        if 'x' in m and abs(m['x']) < 5000: near = math.hypot(m['x'] - s['x'], m['z'] - s['z']) <= NUO_PLACE_M
        mine = (m.get('holder') and m.get('holder') == g.my_rid) or rid in g.bags.get(g.my_rid, [])
        if not near and mine and g.pos: near = math.hypot(g.pos['x'] - s['x'], g.pos['z'] - s['z']) <= NUO_PLACE_M
    n['placed'] = bool(near); g.nuo_dirty = True
    print('[nuo] 傩面 rid=%s 消失：%s' % (rid, '在面具台旁 → 记为已放入（按位置推断）' if near else '不在面具台旁（卖掉 / 带出 / 未知）'), flush=True)

def nuo_snapshot(g):
    \"\"\"傩面进度（前端：面具台文案 x/3、右栏一行、天宫按钮点亮）+ 悬魂梯灯状态。
    src：'tpl' = 布局里有傩面模板实体（本图会出，实体一刷出来就能跟）；'seen' = 已经见到实体；None = 这份数据里没有傩面机制\"\"\"
    tpl = any(g.ent.get(i) in NUO_PID for i in g.tpl)
    its = []; cnt = collections.Counter()
    held_any = {r for b in g.bags.values() for r in b}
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
        if n.get('from') is not None: it['from'] = n['from']; it['fromN'] = DB.name.get(g.ent.get(n['from'])) or '棺材'
        its.append(it)
    have = cnt['placed'] + cnt['mine'] + cnt['held']
    return {'need': NUO_NEED, 'src': 'seen' if g.nuo else 'tpl' if tpl else None, 'seen': len(g.nuo), 'have': have,
            'placed': cnt['placed'], 'mine': cnt['mine'], 'held': cnt['held'], 'ground': cnt['ground'], 'cab': cnt['cab'], 'lost': cnt['gone'],
            'items': its, 'face': g.face, 'lamps': g.lamps, 'loop': g.loop, 'mapev': g.mapev}
""")
rep("    return {'opened': sorted(op), 'auto': sorted(c for c in g.opened if c is not None), 'dug': sorted(d for d in g.dug if d is not None)}",
    "    return {'opened': sorted(op), 'auto': sorted(c for c in g.opened if c is not None), 'dug': sorted(d for d in g.dug if d is not None),\n            'hid': sorted(h for h in g.hidden if h not in op)}")
rep("'chest': chest_snapshot(g), 'stat': stat_snapshot(g),", "'chest': chest_snapshot(g), 'nuo': nuo_snapshot(g), 'stat': stat_snapshot(g),")
rep("""                g.chest_dirty = False; evs.append(('chest', chest_snapshot(g)))
""", """                g.chest_dirty = False; evs.append(('chest', chest_snapshot(g)))
            if g.nuo_dirty:
                g.nuo_dirty = False; evs.append(('nuo', nuo_snapshot(g)))
""")
open(p, 'w').write(s); print('ok')
