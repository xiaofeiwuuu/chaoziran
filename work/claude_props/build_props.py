"""Render every prop once (top + iso) -> maps/prop_render/<name>.png, <name>_iso.png, meta.json"""
import sys, os, json, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from render_prop import *
import render_prop as rp
import prefabcfg
from PIL import Image
OUT = ROOT + 'maps/prop_render/'; os.makedirs(OUT, exist_ok=True)
ai = json.load(open(ROOT + 'asset_index.json')); cfg = prefabcfg.load()
import glob
for f in glob.glob(ROOT + 'game-data/files/bundles/data/scene/inside/**/*.ab_u_*', recursive=True):      # 索引建好之后才从手机补拉的包（秦陵 items）：按文件名补进来
    k = os.path.relpath(f, ROOT + 'game-data/files/bundles/data').rsplit('.ab_u_', 1)[0]
    ai.setdefault(k, f)
BASE = {}
for k, v in ai.items(): BASE.setdefault(k.rsplit('/', 1)[-1], []).append(k)
# prefab id -> (file name, fallback icon, explicit index key or None, options)
PROPS = {
    10145: ('古蜀宝椁', 'ui_icon_minimap2_baoxiang.png', None, {}),
    10170: ('陷阱地刺', 'icon_dicihui.png', None, {}),
    10171: ('平面地刺', 'icon_dicihui.png', None, {}),
    100025: ('龙珠', 'icon_longzhu_store.png', 'scene/inside/items/dg_luminous_md', {}),
    10100: ('遗迹入口_地下门框', 'ui_icon_minimap2_rukou.png', None, {}),
    10018: ('遗迹入口_地面门', 'ui_icon_minimap2_rukou.png', 'scene/outside/lc_outsidedoor', {}),
    10017: ('出生点', 'icon_guaiwuchushengdian.png', None, {'include_inactive': True}),
    800141: ('可疑的土堆', None, None, {}),
    10166: ('杂物罐', None, None, {}),
    10092: ('通风口', None, None, {}),
    10086: ('废品随机器', 'u_icon_kele.png', None, {}),
    10175: ('商店', None, None, {}),
    10001: ('手电', 'u_icon_shoudian.png', None, {'loose': ('s_d8/d8cd80bd7bfc93931b0191fe9566e20f', 'flashlight_1')}),
    10090: ('普通门', None, None, {}),
    10091: ('门框', None, None, {}),
    10177: ('维修台', None, None, {}),
    10023: ('载具', None, None, {}),
    804110: ('柜子_秦陵', None, None, {}),
    804111: ('柜子_博物馆', None, None, {}),
    804243: ('龙珠房大棺椁', None, None, {}),
    804102: ('传送门', None, None, {}),
    804103: ('传送门_现代', None, None, {}),
    11004: ('柜子_蜀道', None, None, {}),
    810329: ('柜子_虫谷', None, None, {}),
    810146: ('柜子_天池', None, None, {}),
    1500111: ('柜子_洛阳', None, None, {}),
}


def loose(bundle, pat, log):
    """render bare Mesh objects (no prefab available) with the first material whose name matches"""
    env = rp.patch_env(UnityPy.load(bundle)); meshes = []; mat = None
    for o in env.objects:
        if o.type.name == 'Mesh':
            m = o.read()
            if pat in m.m_Name.lower(): meshes.append(m)
        elif o.type.name == 'Material':
            m = o.read()
            if pat in m.m_Name.lower(): mat = m
    parts = []
    mi = rp.mat_info(mat, log) if mat is not None else None
    for m in meshes:
        h = MeshHandler(m); h.process()
        v = np.array(h.m_Vertices, np.float64).reshape(-1, 3)
        uv = np.array(h.m_UV0, np.float64).reshape(len(v), -1)[:, :2]
        for tri in h.get_triangles():
            tri = np.array(tri, np.int64).reshape(-1, 3)
            log.append(f' loose mesh {m.m_Name} v={len(v)} tri={len(tri)} mat={mi and mi["name"]} tex={mi and mi["used"]}')
            parts.append(dict(name=m.m_Name, v=v, uv=uv, tri=tri, mat=mi or dict(tex=None, col=np.array([.7, .7, .7, 1.]), cutout=False, transparent=False, cutoff=.5, st=(1, 1, 0, 0)), vc=None))
    return parts


META = {}
only = set(map(int, sys.argv[1:]))
if only and os.path.exists(OUT + 'meta.json'): META = json.load(open(OUT + 'meta.json'))
for pid, (fname, icon, key, opt) in PROPS.items():
    if only and pid not in only: continue
    res = cfg[pid]['res']; log = []; m = dict(prefab=pid, name=cfg[pid]['name'], file=fname, res=res, icon=icon, ok=False)
    try:
        if 'loose' in opt:
            k = opt['loose'][0]; m['bundle'] = os.path.relpath(ai[k], ROOT); m['source'] = 'loose mesh+material (no prefab bundle on device)'
            parts = loose(ai[k], opt['loose'][1], log)
        else:
            cands = [key] if key else BASE.get(res.lower(), [])
            if not cands: raise FileNotFoundError(f'no bundle named {res} in asset_index')
            m['bundle'] = os.path.relpath(ai[cands[0]], ROOT); m['source'] = 'prefab'
            parts = collect(ai[cands[0]], log, include_inactive=opt.get('include_inactive', False), skip=opt.get('skip', ()))
        if not parts: raise RuntimeError('no renderable mesh parts')
        m['parts'] = len(parts); m['untextured'] = sum(1 for p in parts if p['mat']['tex'] is None)
        for view, suf in (('top', ''), ('iso', '_iso')):
            img, mm = raster(parts, view, size=512)
            Image.fromarray(img).save(OUT + fname + suf + '.png')
            if view == 'top': m.update(ppm=mm['ppm'], pivot=mm['pivot'], size_m=mm['size_m'], coverage=mm['coverage'])
        m['ok'] = True
    except Exception as ex:
        m['error'] = f'{type(ex).__name__}: {ex}'; log.append(traceback.format_exc())
    m['log'] = log; META[str(pid)] = m
    print(pid, fname, 'OK' if m['ok'] else 'FAIL ' + m.get('error', ''), m.get('size_m') and [round(x, 2) for x in m['size_m']], 'parts', m.get('parts'), 'untex', m.get('untextured'), flush=True)
json.dump(META, open(OUT + 'meta.json', 'w'), ensure_ascii=False, indent=1)
