"""回归：同一份布局分别用旧 / 新代码重渲底图（不读缓存），输出 md5。用法: regress.py <模块名> <输出 json>"""
import sys, os, glob, json, hashlib, time, tempfile, importlib
HERE = os.path.dirname(os.path.abspath(__file__)) + '/..'
sys.path.insert(0, HERE)
V = importlib.import_module(sys.argv[1])
real = V.CACHE; V.CACHE = tempfile.mkdtemp(prefix='t23reg_')      # 底图强制重渲；布局缓存也写到临时目录，不动真缓存
out = {}
for p in sorted(glob.glob(real + '/layout_*.bin')):
    raw = open(p, 'rb').read(); msg = V.LP.decode_bytes(raw)
    V.GAME.layout = None; V.GAME.base = None; V.GAME.bases = {}
    V.set_layout(msg, None, 'file')
    L = V.GAME.layout
    if not L: out[os.path.basename(p)] = None; continue
    need = [f['i'] for f in L.get('floors', []) if f['rooms']] if L.get('floors') else None
    t = time.time()
    while time.time() - t < 240:
        if (need is None and V.GAME.base) or (need is not None and all(i in V.GAME.bases for i in need)): break
        time.sleep(0.2)
    md = {'base': hashlib.md5(V.GAME.base[1]).hexdigest()} if need is None else {str(i): hashlib.md5(V.GAME.bases[i]).hexdigest() for i in need if i in V.GAME.bases}
    out[os.path.basename(p)] = {'space': L['spaceId'], 'map': L['map'], 'md5': md, 'marks': {k: len(v) for k, v in L['marks'].items()},
                                'marks_json': {k: hashlib.md5(json.dumps(v, sort_keys=True, ensure_ascii=False).encode()).hexdigest() for k, v in L['marks'].items()}}
json.dump(out, open(sys.argv[2], 'w'), ensure_ascii=False, indent=1)
