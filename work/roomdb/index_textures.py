#!/usr/bin/env python3
"""全量扫描本地 bundle，建「小地图贴图名 -> bundle 路径」索引（maps/tex_index.json）。
roomdb.ensure_tiles() 先查 icon_*map* 这几个包；查不到再用这份索引。只需在拉了新 bundle 之后重跑一次（约几分钟）。
用法: .venv/bin/python work/roomdb/index_textures.py"""
import os, re, json, time
from multiprocessing import Pool
import UnityPy

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
BUNDLES = ROOT + '/game-data/files/bundles'
PAT = re.compile(r'^(ui_img_|ui_icon_minimap|ui_icon_pvpmap|ui_pvp_|LY_ui_)', re.I)


def job(p):
    out = {}
    try:
        env = UnityPy.load(p)
        for o in env.objects:
            if o.type.name != 'Texture2D': continue
            try: n = o.peek_name()
            except Exception: n = None
            if n is None:
                try: n = o.read().m_Name
                except Exception: continue
            if n and PAT.search(n): out[n] = os.path.relpath(p, ROOT)
    except Exception:
        pass
    return out


def main():
    files = sorted(os.path.join(dp, f) for top in (BUNDLES, ROOT + '/work/bundles_extra') for dp, _, fs in os.walk(top) for f in fs)
    t = time.time(); idx = {}
    with Pool(8) as pool:
        for i, r in enumerate(pool.imap_unordered(job, files, chunksize=20)):
            idx.update(r)
    json.dump(idx, open(ROOT + '/maps/tex_index.json', 'w'), ensure_ascii=False, indent=0, sort_keys=True)
    print('bundles %d, textures %d, %.0fs' % (len(files), len(idx), time.time() - t))


if __name__ == '__main__':
    main()
