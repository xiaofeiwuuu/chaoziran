"""Software orthographic renderer for Unity prefabs in AssetBundles (UnityPy + numpy).
render(bundle_path, view='top'|'iso') -> (RGBA uint8 image, meta dict)
top view: image right = local +x, image up = local +z (looking down -y), so it can be yaw-rotated onto the map.
"""
import sys, os, json, math
import numpy as np
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
ROOT = _ROOT + '/'
sys.path.insert(0, ROOT)
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler
from UnityPy.environment import simplify_name
_CAB = json.load(open(ROOT + 'cab_index.json'))


def patch_env(env):
    """resolve external CABs through cab_index.json; return the SerializedFile, not the BundleFile"""
    import types
    orig = env.find_file

    def find_file(self, name, is_dependency=True):
        sn = simplify_name(name)
        cab = self.get_cab(sn)
        if cab: return cab
        p = _CAB.get(sn)
        if p and os.path.exists(p):
            self.load_file(p, is_dependency=is_dependency)
            cab = self.get_cab(sn)
            if cab: return cab
        return orig(name, is_dependency=is_dependency)
    env.find_file = types.MethodType(find_file, env)
    return env

TEX_KEYS = ['_BaseMap', '_MainTex', '_BaseColorMap', '_Albedo', '_AlbedoMap', '_DiffuseMap', '_Diffuse', '_MainTexture', '_ColorMap']
COL_KEYS = ['_BaseColor', '_Color', '_MainColor', '_TintColor']


def trs(t):
    p, q, s = t.m_LocalPosition, t.m_LocalRotation, t.m_LocalScale
    x, y, z, w = q.x, q.y, q.z, q.w
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4); M[:3, :3] = R * np.array([s.x, s.y, s.z]); M[:3, 3] = [p.x, p.y, p.z]
    return M


def _get(pairs, key):
    for k, v in pairs:
        if (k if isinstance(k, str) else getattr(k, 'name', str(k))) == key:
            return v
    return None


_texcache = {}


def mat_info(mat, log):
    """-> (texture ndarray RGBA float 0..1 or None, color rgba, cutout bool, scale/offset)"""
    sp = mat.m_SavedProperties
    tex = None; st = (1, 1, 0, 0); used = None
    names = [(k if isinstance(k, str) else getattr(k, 'name', str(k))) for k, _ in sp.m_TexEnvs]
    order = [k for k in TEX_KEYS if k in names] + [k for k in names if k not in TEX_KEYS and not any(b in k.lower() for b in ('normal', 'bump', 'mask', 'emis', 'noise', 'metal', 'occl', 'spec', 'detail', 'matcap', 'ramp', 'lut', 'cube', 'flow', 'dissol', 'distort'))]
    for k in order:
        te = _get(sp.m_TexEnvs, k)
        try:
            if te is None or not te.m_Texture or te.m_Texture.m_PathID == 0: continue
            t = te.m_Texture.read()
            key = (t.assets_file.name, t.object_reader.path_id)
            if key not in _texcache:
                im = t.image.convert('RGBA')
                if max(im.size) > 512: im.thumbnail((512, 512))
                _texcache[key] = np.asarray(im, np.float32) / 255
            tex = _texcache[key]; used = f'{k}={t.m_Name}'
            st = (te.m_Scale.x, te.m_Scale.y, te.m_Offset.x, te.m_Offset.y)
            break
        except Exception as ex:
            log.append(f'  tex {k} fail: {type(ex).__name__} {ex}')
    col = np.ones(4)
    for k in COL_KEYS:
        c = _get(sp.m_Colors, k)
        if c is not None:
            col = np.array([c.r, c.g, c.b, c.a]); break
    kws = ' '.join(list(getattr(mat, 'm_ValidKeywords', None) or [])) + ' ' + str(getattr(mat, 'm_ShaderKeywords', '') or '')
    rq = getattr(mat, 'm_CustomRenderQueue', -1)
    cutout = 'ALPHATEST' in kws.upper() or 2400 <= rq < 2500
    transparent = rq >= 2900
    cutoff = _get(sp.m_Floats, '_Cutoff'); cutoff = 0.5 if cutoff is None else float(cutoff)
    shader = ''
    try: shader = mat.m_Shader.read().m_ParsedForm.m_Name
    except Exception: pass
    return dict(tex=tex, col=col, cutout=cutout, transparent=transparent, cutoff=cutoff, st=st, used=used, shader=shader, name=mat.m_Name)


def collect(bundle, log, include_inactive=False, skip=()):
    """-> list of dict(v Nx3 world, uv Nx2, tris Mx3, mat info)"""
    env = patch_env(UnityPy.load(bundle))
    objs = list(env.objects)
    T = {}; GO = {}
    for o in objs:
        if o.type.name == 'Transform' or o.type.name == 'RectTransform':
            T[o.path_id] = o.read()
    world = {}
    def W(pid):
        if pid in world: return world[pid]
        t = T[pid]; f = t.m_Father.m_PathID
        M = trs(t)
        if f and f in T: M = W(f) @ M
        world[pid] = M; return M
    def active(pid):
        t = T[pid]
        try:
            if not t.m_GameObject.read().m_IsActive: return False
        except Exception: pass
        f = t.m_Father.m_PathID
        return active(f) if f and f in T else True
    roots = [pid for pid, t in T.items() if not t.m_Father.m_PathID or t.m_Father.m_PathID not in T]
    # choose the root with most descendants
    def count(pid): return 1 + sum(count(c.m_PathID) for c in T[pid].m_Children if c.m_PathID in T)
    roots.sort(key=count, reverse=True)
    root = roots[0]
    Rinv = np.linalg.inv(trs(T[root]))  # put root at identity: entity transform comes from the server
    inroot = set()
    def mark(pid):
        inroot.add(pid)
        for c in T[pid].m_Children:
            if c.m_PathID in T: mark(c.m_PathID)
    mark(root)
    log.append(f'root={T[root].m_GameObject.read().m_Name} transforms={len(T)} roots={len(roots)}')
    parts = []
    for o in objs:
        tn = o.type.name
        if tn not in ('MeshRenderer', 'SkinnedMeshRenderer'): continue
        try:
            r = o.read(); go = r.m_GameObject.read(); name = go.m_Name
            tpid = None
            for c in go.m_Component:
                cp = c.component if hasattr(c, 'component') else c[1]
                if cp.m_PathID in T: tpid = cp.m_PathID; break
            if tpid is None or tpid not in inroot: continue
            if any(s.lower() in name.lower() for s in skip): log.append(f' skip {name} (by name)'); continue
            if not include_inactive and (not active(tpid) or not getattr(r, 'm_Enabled', True)):
                log.append(f' skip {name} (inactive/disabled)'); continue
            mesh = None
            if tn == 'MeshRenderer':
                for c in go.m_Component:
                    cp = c.component if hasattr(c, 'component') else c[1]
                    if cp.type.name == 'MeshFilter':
                        mesh = cp.read().m_Mesh.read() if cp.read().m_Mesh.m_PathID else None
            else:
                mesh = r.m_Mesh.read() if r.m_Mesh.m_PathID else None
            if mesh is None: log.append(f' {name}: no mesh'); continue
            h = MeshHandler(mesh); h.process()
            v = np.array(h.m_Vertices, np.float64).reshape(-1, 3)
            uv = np.array(h.m_UV0, np.float64).reshape(len(v), -1)[:, :2] if h.m_UV0 is not None and len(h.m_UV0) else np.zeros((len(v), 2))
            vc = None
            if getattr(h, 'm_Colors', None) is not None and len(h.m_Colors):
                vc = np.array(h.m_Colors, np.float64).reshape(len(v), -1)
                if vc.max() > 1.5: vc = vc / 255
            M = Rinv @ W(tpid)
            skinned = False
            if tn == 'SkinnedMeshRenderer' and len(r.m_Bones) and getattr(h, 'm_BoneIndices', None) is not None and len(h.m_BoneIndices) and len(mesh.m_BindPose) == len(r.m_Bones):
                try:
                    BI = np.array(h.m_BoneIndices).reshape(len(v), -1); BW = np.array(h.m_BoneWeights, np.float64).reshape(len(v), -1)
                    bm = []
                    for b, bp in zip(r.m_Bones, mesh.m_BindPose):
                        B = np.array([[getattr(bp, f'e{i}{j}') for j in range(4)] for i in range(4)])
                        bm.append(Rinv @ W(b.m_PathID) @ B)
                    bm = np.array(bm); vh = np.c_[v, np.ones(len(v))]
                    out = np.zeros((len(v), 3))
                    for k in range(BI.shape[1]):
                        out += BW[:, k:k + 1] * np.einsum('nij,nj->ni', bm[BI[:, k]], vh)[:, :3]
                    if np.isfinite(out).all(): v = out; skinned = True
                except Exception as ex:
                    log.append(f'  skin fail {name}: {ex}')
            if not skinned:
                v = (np.c_[v, np.ones(len(v))] @ M.T)[:, :3]
            subs = h.get_triangles()
            mats = list(r.m_Materials)
            for si, tri in enumerate(subs):
                tri = np.array(tri, np.int64).reshape(-1, 3)
                if not len(tri): continue
                mi = dict(tex=None, col=np.array([.7, .7, .7, 1.]), cutout=False, transparent=False, cutoff=.5, st=(1, 1, 0, 0), used=None, shader='', name='(none)')
                if si < len(mats) and mats[si].m_PathID:
                    try: mi = mat_info(mats[si].read(), log)
                    except Exception as ex: log.append(f'  material fail {name}[{si}]: {type(ex).__name__} {ex}')
                else: log.append(f'  {name}[{si}]: no material')
                ext = v[np.unique(tri)].max(0) - v[np.unique(tri)].min(0)
                log.append(f' part {name}[{si}] {tn} v={len(v)} tri={len(tri)} size={np.round(ext, 2).tolist()} mat={mi["name"]} shader={mi["shader"]} tex={mi["used"]} col={np.round(mi["col"], 2).tolist()} cut={mi["cutout"]} transp={mi["transparent"]}')
                parts.append(dict(name=name, v=v, uv=uv, tri=tri, mat=mi, vc=vc))
        except Exception as ex:
            log.append(f' renderer fail: {type(ex).__name__} {ex}')
    return parts


def view_matrix(view):
    if view == 'top':  # sx=x, sy(up)=z, depth(toward camera)=y
        return np.array([[1, 0, 0], [0, 0, 1], [0, 1, 0.]])
    az, el = np.deg2rad(215), np.deg2rad(32)   # camera direction (from object toward camera)
    d = np.array([np.sin(az) * np.cos(el), np.sin(el), np.cos(az) * np.cos(el)])
    right = np.cross([0, 1, 0], d); right /= np.linalg.norm(right)
    up = np.cross(d, right)
    return np.array([right, up, d])


def raster(parts, view='top', ppm=None, size=512, ss=2, pad=6, light=None):
    V = view_matrix(view)
    allv = np.concatenate([p['v'][np.unique(p['tri'])] for p in parts]) @ V.T
    lo, hi = allv.min(0), allv.max(0)
    ext = np.maximum(hi[:2] - lo[:2], 1e-6)
    if ppm is None: ppm = (size - 2 * pad) / ext.max()
    k = ppm * ss
    w, h = int(math.ceil(ext[0] * k)) + 2 * pad * ss, int(math.ceil(ext[1] * k)) + 2 * pad * ss
    col = np.zeros((h, w, 4), np.float32); zb = np.full((h, w), -1e18)
    L = np.array([0.35, 0.85, -0.4]) if light is None else np.array(light); L = L / np.linalg.norm(L)
    for p in parts:
        m = p['mat']
        if m['transparent'] and m['tex'] is None: continue
        P = p['v'] @ V.T
        sx = (P[:, 0] - lo[0]) * k + pad * ss; sy = (hi[1] - P[:, 1]) * k + pad * ss; sz = P[:, 2]
        tri = p['tri']; a, b, c = p['v'][tri[:, 0]], p['v'][tri[:, 1]], p['v'][tri[:, 2]]
        n = np.cross(b - a, c - a); nl = np.linalg.norm(n, axis=1); n = n / np.maximum(nl, 1e-12)[:, None]
        cam = V[2]
        flip = np.sign(n @ cam); flip[flip == 0] = 1
        shade = 0.5 + 0.5 * np.clip((n * flip[:, None]) @ L, 0, 1) + 0.12 * np.clip((n * flip[:, None]) @ cam, 0, 1)
        tex = m['tex']; st = m['st']
        for ti in range(len(tri)):
            i0, i1, i2 = tri[ti]
            x0, y0, x1, y1, x2, y2 = sx[i0], sy[i0], sx[i1], sy[i1], sx[i2], sy[i2]
            den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
            if abs(den) < 1e-9: continue
            xa, xb = max(int(min(x0, x1, x2)), 0), min(int(max(x0, x1, x2)) + 1, w - 1)
            ya, yb = max(int(min(y0, y1, y2)), 0), min(int(max(y0, y1, y2)) + 1, h - 1)
            if xa > xb or ya > yb: continue
            gx, gy = np.meshgrid(np.arange(xa, xb + 1) + .5, np.arange(ya, yb + 1) + .5)
            w0 = ((y1 - y2) * (gx - x2) + (x2 - x1) * (gy - y2)) / den
            w1 = ((y2 - y0) * (gx - x2) + (x0 - x2) * (gy - y2)) / den
            w2 = 1 - w0 - w1
            inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
            if not inside.any(): continue
            z = w0 * sz[i0] + w1 * sz[i1] + w2 * sz[i2]
            sub = zb[ya:yb + 1, xa:xb + 1]
            ok = inside & (z > sub)
            if not ok.any(): continue
            if tex is not None:
                u = w0 * p['uv'][i0, 0] + w1 * p['uv'][i1, 0] + w2 * p['uv'][i2, 0]
                v = w0 * p['uv'][i0, 1] + w1 * p['uv'][i1, 1] + w2 * p['uv'][i2, 1]
                u = u * st[0] + st[2]; v = v * st[1] + st[3]
                th, tw = tex.shape[:2]
                tx = np.mod(np.floor(u * tw), tw).astype(int); ty = np.mod(np.floor((1 - v) * th), th).astype(int)
                c4 = tex[ty, tx] * m['col'][None, None, :]
            else:
                c4 = np.broadcast_to(m['col'].astype(np.float32), ok.shape + (4,)).copy()
            if m['cutout'] or m['transparent']:
                ok = ok & (c4[..., 3] > (m['cutoff'] if m['cutout'] else 0.3))
                if not ok.any(): continue
            rgb = np.clip(c4[..., :3] * shade[ti], 0, 1)
            csub = col[ya:yb + 1, xa:xb + 1]
            csub[ok, :3] = rgb[ok]; csub[ok, 3] = 1
            sub[ok] = z[ok]
    # downsample
    if ss > 1:
        h2, w2 = h // ss * ss, w // ss * ss
        c = col[:h2, :w2]; c = np.concatenate([c[..., :3] * c[..., 3:], c[..., 3:]], -1)
        c = c.reshape(h2 // ss, ss, w2 // ss, ss, 4).mean((1, 3))
        a = c[..., 3:]; col = np.concatenate([np.where(a > 0, c[..., :3] / np.maximum(a, 1e-6), 0), a], -1)
    img = (np.clip(col, 0, 1) * 255).astype(np.uint8)
    # pivot (prefab origin) position in output pixels
    o = np.zeros(3) @ V.T
    meta = dict(ppm=float(ppm), pivot=[float((o[0] - lo[0]) * ppm + pad), float((hi[1] - o[1]) * ppm + pad)],
                size_m=[float(x) for x in (np.concatenate([p['v'][np.unique(p['tri'])] for p in parts]).max(0) - np.concatenate([p['v'][np.unique(p['tri'])] for p in parts]).min(0))],
                coverage=float((img[..., 3] > 0).mean()))
    return img, meta


if __name__ == '__main__':
    from PIL import Image
    ai = json.load(open(ROOT + 'asset_index.json'))
    key = sys.argv[1]; log = []
    parts = collect(ai[key], log)
    print('\n'.join(log))
    for view in ('top', 'iso'):
        img, meta = raster(parts, view)
        out = f'/tmp/prop_{key.rsplit("/", 1)[-1]}_{view}.png'
        Image.fromarray(img).save(out); print(out, img.shape, meta)
