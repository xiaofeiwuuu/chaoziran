#!/usr/bin/env python3
"""回归：把所有能拿到的布局（.bin + pcap 里的 ZIP）各渲染一遍，输出每张底图的 md5 和布局 JSON 的摘要。
改代码前后各跑一次，对比两份输出：
  .venv/bin/python work/roomdb/regress.py /tmp/reg_before.json
  .venv/bin/python work/roomdb/regress.py /tmp/reg_after.json --diff /tmp/reg_before.json
用独立的临时缓存目录强制重画，不碰 work/live/cache。"""
import sys, os, json, time, hashlib, tempfile, glob
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, ROOT + '/work/live')
out_path = sys.argv[1]; argv = sys.argv[2:]; sys.argv = sys.argv[:1]
import live_map_v2 as V

SRC = [ROOT + '/work/capture/info.bin', ROOT + '/work/capture/layout_20773.bin',
       ROOT + '/work/layouts/40248.bin', ROOT + '/work/layouts/40112.bin', ROOT + '/work/layouts/40256.bin', ROOT + '/work/layouts/40080.bin',
       ROOT + '/work/layouts/62134.bin',       # 原来是 /tmp/live.pcap（12-10 晚的精绝 x3 + 昆仑），那份抓包 2026-12-11 按用户要求删了，改用提取好的布局
       ROOT + '/logs/udp.pcap', ROOT + '/work/capture/test.pcap']

def scan_pcap(path):
    got = []; orig = V.set_layout
    V.set_layout = lambda msg, *a, **k: got.append(msg)
    V.CATCHUP['on'] = False
    tw = V.TcpWatch(); size = os.path.getsize(path)
    try:
        f = open(path, 'rb'); stop = type('S', (), {'is_set': lambda s: False})()
        for rec in V.pcap_records(path, False, stop):
            if rec is None: continue
            ts, link, pkt = rec
            r = V.parse_ip(link, pkt)
            if r and r[0] == 'tcp': tw.feed(r[1], r[2], r[3])
    except SystemExit as e: print('  !', e)
    finally: V.set_layout = orig
    return got

def md5(b): return hashlib.md5(b).hexdigest()

def render(msg):
    V.CACHE = tempfile.mkdtemp(prefix='reg_cache_')
    with V.LOCK: V.GAME.layout = None; V.GAME.base = None; V.GAME.bases = {}
    V.set_layout(msg)
    lay = V.GAME.layout
    if lay is None: return {'none': True}
    t = time.time()
    while time.time() - t < 120:
        with V.LOCK:
            fl = V.GAME.layout.get('floors')
            done = all(f['base'] for f in fl if f['rooms']) if fl else V.GAME.base is not None
        if done: break
        time.sleep(0.05)
    with V.LOCK:
        lay = json.loads(json.dumps(V.GAME.layout)); fl = lay.get('floors')
        bases = {str(k): md5(v) for k, v in V.GAME.bases.items()} if fl else {'-': md5(V.GAME.base[1]) if V.GAME.base else None}
    files = sorted(os.path.basename(p) for p in glob.glob(V.CACHE + '/base_*.jpg'))
    for k in ('ver', 'base', 'cached', 'map', 'src', 'warn', 'family'): lay.pop(k, None)
    for f in fl or []: f.pop('base', None)
    return {'space': lay.get('spaceId'), 'rooms': lay.get('rooms'), 'floors': [f['label'] for f in fl] if fl else None,
            'bases': bases, 'cache_files': files, 'layout_md5': md5(json.dumps(lay, sort_keys=True).encode())}

res = {}
for s in SRC:
    if not os.path.exists(s): print(s, '不存在'); continue
    msgs = scan_pcap(s) if s.endswith('.pcap') else [V.LP.decode_bytes(open(s, 'rb').read())]
    print('%s: %d 份布局' % (s, len(msgs)), flush=True)
    for i, m in enumerate(msgs):
        r = render(m); res['%s#%d' % (os.path.relpath(s, ROOT) if s.startswith(ROOT) else s, i)] = r
        print('   ', i, r.get('space'), r.get('rooms'), r.get('floors'), r.get('bases'), flush=True)
json.dump(res, open(out_path, 'w'), indent=1, ensure_ascii=False)
if '--diff' in argv:
    old = json.load(open(argv[argv.index('--diff') + 1])); bad = 0
    for k in sorted(set(old) | set(res)):
        a, b = old.get(k), res.get(k)
        if a == b: print('一致 ', k, (b or {}).get('space')); continue
        bad += 1; print('不同 ', k)
        for f in set(a or {}) | set(b or {}):
            if (a or {}).get(f) != (b or {}).get(f): print('      %s: %s -> %s' % (f, (a or {}).get(f), (b or {}).get(f)))
    print('回归结果: %d 份布局, %d 份有差异' % (len(res), bad))
