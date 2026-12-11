#!/usr/bin/env python3
"""协议状态机回归：把存档 pcap 用 --pace 0 的方式整份回放，在每一局结束时（下一局开始前 / 文件末尾）
给 Game 状态拍一张快照（自己轨迹 / 物品 / 宝箱开启 / 隐藏 / 傩面 / 迷雾），输出各部分的摘要。
regress.py 只管底图像素；这个脚本管 apply_852 里那些启发式（BoxState 阶段、生成点匹配、傩面归属 …）。

改代码前后各跑一次，对比两份输出：
  .venv/bin/python work/roomdb/state_regress.py /tmp/st_before.json
  .venv/bin/python work/roomdb/state_regress.py /tmp/st_after.json --diff /tmp/st_before.json
  （默认回放 logs/pcap/*.pcap + work/capture/live_40248_snapshot.pcap；也可以在后面直接给 pcap 路径）
用独立的临时缓存目录，不碰 work/live/cache；不用磁盘上的缓存布局兜底。"""
import sys, os, json, time, hashlib, tempfile, glob, threading
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, ROOT + '/work/live')
out_path = sys.argv[1]; argv = sys.argv[2:]; sys.argv = sys.argv[:1]
import live_map_v2 as V

diff_with = None
if '--diff' in argv:
    i = argv.index('--diff'); diff_with = argv[i + 1]; del argv[i:i + 2]
SRC = argv or (sorted(glob.glob(ROOT + '/logs/pcap/*.pcap')) + [ROOT + '/work/capture/live_40248_snapshot.pcap'])

def md5(o): return hashlib.md5(json.dumps(o, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:12]

def snapshot():
    """当前对局的状态摘要。墙钟相关的字段（w / now / pkt_age / hz）去掉，其余逐字段比。"""
    with V.LOCK:
        g = V.GAME; s = json.loads(json.dumps(V.hello_snapshot(), default=str))
        n_mv = len(g.mv); n_msgs = V.STAT['msgs']
    lay = s.get('layout') or {}
    pos = dict(s.get('pos') or {}); pos.pop('w', None)
    trail = [None if p is None else [p[0], p[1]] + p[3:] for p in s.get('trail') or []]
    items = [{k: v for k, v in i.items() if k != 'ic'} for i in s.get('items') or []]    # ic（图标名）是展示字段，随导出的图标变，不算状态
    chest = {k: v for k, v in (s.get('chest') or {}).items() if k not in ('real', 'pend', 'none', 'sure', 'guess', 'pn', 'pc', 'tot', 'rn')}; nuo = s.get('nuo') or {}
    return {'space': lay.get('spaceId'), 'map': lay.get('map'), 'floors': len(lay.get('floors') or []) or None,
            'msgs': n_msgs, 'n_pos': (s.get('stat') or {}).get('n_pos'), 'mv': n_mv,
            'pos': pos, 'trail_n': len(trail), 'trail_md5': md5(trail),
            'items_n': len(items), 'items_sum': sum(i['v'] for i in items), 'items_md5': md5(items),
            'chest': chest, 'nuo_md5': md5(nuo), 'nuo': {k: nuo.get(k) for k in ('src', 'seen', 'have', 'placed', 'lost')},
            'fog_md5': md5(s.get('fog')), 'marks': {k: len(v) for k, v in (lay.get('marks') or {}).items()},
            'marks_md5': md5(lay.get('marks'))}

def run(path):
    V.CACHE = tempfile.mkdtemp(prefix='st_cache_'); V.USE_CACHE = False
    games = []
    with V.LOCK:
        V.GAME.__init__(); V.STAT.update(session=None, pkts=0, msgs=0, done=False)
        V.FLOWS.clear(); V.TCPW.flows.clear(); V.TCPW.seen.clear()
    orig = V.Game.reset_dynamic
    def hooked(self):
        if self is V.GAME and getattr(self, 'n_pos', 0): games.append(snapshot())    # 一局结束：下一局的连接来了
        orig(self)
    V.Game.reset_dynamic = hooked
    try:
        th = threading.Thread(target=V.feed, args=(path, True, 0, None, False), daemon=True); th.start()
        while th.is_alive() and not V.STAT['done']: time.sleep(0.1)
        if V.GAME.n_pos or V.GAME.layout: games.append(snapshot())
    finally:
        V.Game.reset_dynamic = orig
    return games

res = {}
for s in SRC:
    if not os.path.exists(s): print(s, '不存在'); continue
    t = time.time(); games = run(s); key = os.path.relpath(s, ROOT) if s.startswith(ROOT) else s
    print('%s: %d 局，%.1fs' % (key, len(games), time.time() - t), flush=True)
    for i, g in enumerate(games):
        res['%s#%d' % (key, i)] = g
        print('   #%d space=%s %s 位置 %s 物品 %d 件/%d 已开 %s 挖 %s 隐藏 %s' % (
            i, g['space'], g['map'], g['n_pos'], g['items_n'], g['items_sum'],
            len(g['chest'].get('opened', [])), len(g['chest'].get('dug', [])), len(g['chest'].get('hid', []))), flush=True)
json.dump(res, open(out_path, 'w'), indent=1, ensure_ascii=False)
if diff_with:
    old = json.load(open(diff_with)); bad = 0
    for k in sorted(set(old) | set(res)):
        a, b = old.get(k), res.get(k)
        if a == b: print('一致 ', k, (b or {}).get('space')); continue
        bad += 1; print('不同 ', k)
        for f in sorted(set(a or {}) | set(b or {})):
            if (a or {}).get(f) != (b or {}).get(f): print('      %s: %s -> %s' % (f, (a or {}).get(f), (b or {}).get(f)))
    print('状态回归: %d 局, %d 局有差异' % (len(res), bad))
    sys.exit(1 if bad else 0)
