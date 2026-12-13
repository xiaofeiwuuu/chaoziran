#!/usr/bin/env python3
"""Render top-down layout maps from Unity scene asset bundles."""
import os, sys, json, math, time
import UnityPy
from UnityPy.helpers import TypeTreeHelper  # noqa

INDEX = None
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)))).replace('\\', '/')
CAB_INDEX_PATH = _ROOT + "/cab_index.json"


def load_index():
    global INDEX
    if INDEX is None:
        INDEX = json.load(open(CAB_INDEX_PATH)) if os.path.exists(CAB_INDEX_PATH) else {}
    return INDEX


def patch_env(env):
    import types
    from UnityPy.environment import simplify_name
    idx = load_index()
    orig = env.find_file

    def find_file(self, name, is_dependency=False):
        sn = simplify_name(name)
        p = idx.get(sn)
        if p and os.path.exists(p):
            return self.load_file(p, name=name, is_dependency=is_dependency)
        return orig(name, is_dependency=is_dependency)

    env.find_file = types.MethodType(find_file, env)
    return env


def quat_matrix(q):
    x, y, z, w = q.x, q.y, q.z, q.w
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]


class Node:
    __slots__ = ("pid", "father", "pos", "rot", "scale", "children", "world")

    def __init__(self):
        self.world = None


def collect(env):
    nodes = {}
    objects = list(env.objects)
    for o in objects:
        if o.type.name == "Transform":
            t = o.read()
            n = Node()
            n.pid = o.path_id
            n.father = t.m_Father.m_PathID
            n.pos = (t.m_LocalPosition.x, t.m_LocalPosition.y, t.m_LocalPosition.z)
            n.rot = t.m_LocalRotation
            n.scale = (t.m_LocalScale.x, t.m_LocalScale.y, t.m_LocalScale.z)
            nodes[n.pid] = n
    return nodes


def world_of(pid, nodes, cache, depth=0):
    if pid in cache:
        return cache[pid]
    n = nodes.get(pid)
    if n is None or depth > 200:
        return None
    if n.father and n.father in nodes:
        pm = world_of(n.father, nodes, cache, depth + 1)
    else:
        pm = ([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], (0.0, 0.0, 0.0))
    if pm is None:
        return None
    pmat, ppos = pm
    r = quat_matrix(n.rot)
    sx, sy, sz = n.scale
    px, py, pz = n.pos
    # local translation
    wx = ppos[0] + pmat[0][0] * px + pmat[0][1] * py + pmat[0][2] * pz
    wy = ppos[1] + pmat[1][0] * px + pmat[1][1] * py + pmat[1][2] * pz
    wz = ppos[2] + pmat[2][0] * px + pmat[2][1] * py + pmat[2][2] * pz
    m = [[0.0] * 3 for _ in range(3)]
    for i in range(3):
        for j in range(3):
            m[i][j] = pmat[i][0] * r[0][j] * sx + pmat[i][1] * r[1][j] * sy + pmat[i][2] * r[2][j] * sz
    out = (m, (wx, wy, wz))
    cache[pid] = out
    return out


def main(bundle_path, out_png=None, size=2048):
    t0 = time.time()
    env = patch_env(UnityPy.load(bundle_path))
    assets = [o for o in env.objects]
    nodes = collect(env)
    cache = {}
    items = []  # (name, cx, cy, cz, ex, ey, ez) world center + half extents
    for o in assets:
        tn = o.type.name
        if tn not in ("MeshRenderer", "SkinnedMeshRenderer"):
            continue
        try:
            r = o.read()
        except Exception:
            continue
        go = r.m_GameObject.read() if r.m_GameObject else None
        if go is None:
            continue
        tr = go.m_Transform
        if tr is None:
            continue
        pid = tr.m_PathID if hasattr(tr, "m_PathID") else tr.read().m_PathID
        w = world_of(pid, nodes, cache) if pid in nodes else None
        if w is None:
            continue
        (m, p) = w
        # mesh bounds
        ext = None
        if tn == "MeshRenderer":
            mf = go.m_MeshFilter
            if mf is not None:
                try:
                    mesh = mf.read().m_Mesh.read()
                    b = mesh.m_LocalAABB
                    c = b.m_Center
                    e = b.m_Extent
                    pts = []
                    for dx in (-1, 1):
                        for dy in (-1, 1):
                            for dz in (-1, 1):
                                vx = c.x + dx * e.x
                                vy = c.y + dy * e.y
                                vz = c.z + dz * e.z
                                pts.append((m[0][0]*vx+m[1][0]*vy+m[2][0]*vz,
                                            m[0][1]*vx+m[1][1]*vy+m[2][1]*vz,
                                            m[0][2]*vx+m[1][2]*vy+m[2][2]*vz))
                    xs = [q[0] for q in pts]; ys = [q[1] for q in pts]; zs = [q[2] for q in pts]
                    ext = ((min(xs)+max(xs))/2+p[0], (min(ys)+max(ys))/2+p[1], (min(zs)+max(zs))/2+p[2],
                           (max(xs)-min(xs))/2, (max(ys)-min(ys))/2, (max(zs)-min(zs))/2)
                except Exception:
                    ext = None
        if ext is None:
            ext = (p[0], p[1], p[2], 0.5, 0.5, 0.5)
        name = getattr(go, "m_Name", "")
        items.append((name, ) + ext)
    meta = {"bundle": bundle_path, "objects": len(items), "nodes": len(nodes), "seconds": round(time.time()-t0, 1)}
    print(json.dumps(meta))
    return items


if __name__ == "__main__":
    items = main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    print(items[:5])
