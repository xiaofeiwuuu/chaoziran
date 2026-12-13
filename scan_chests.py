#!/usr/bin/env python3
"""Scan all bundles for GameObjects whose names look like chests / loot / spawn points."""
import os, re, json, time
from multiprocessing import Pool
import UnityPy

import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)))).replace('\\', '/')
ROOT = _ROOT + "/game-data/files/bundles"
PAT = re.compile(r"(chest|宝箱|box|treasure|loot|garbage|spawn|born)", re.I)


def job(p):
    out = []
    try:
        env = UnityPy.load(p)
        abname = ""
        for o in env.objects:
            if o.type.name == "AssetBundle":
                try:
                    abname = o.read().m_Name
                except Exception:
                    pass
                break
        for o in env.objects:
            if o.type.name != "GameObject":
                continue
            try:
                n = o.read().m_Name
            except Exception:
                continue
            if PAT.search(n):
                out.append(n)
        if out:
            return abname or p, out
    except Exception:
        return None
    return None


def main():
    files = sorted(os.path.join(dp, f) for dp, _, fs in os.walk(ROOT) for f in fs)
    t = time.time()
    res = {}
    with Pool(8) as pool:
        for i, r in enumerate(pool.imap_unordered(job, files, chunksize=20)):
            if r:
                res[r[0]] = r[1]
    json.dump(res, open(_ROOT + "/chest_scan.json", "w"), ensure_ascii=False)
    print("bundles with hits", len(res), "%.0fs" % (time.time() - t))
    for k, v in list(res.items())[:40]:
        print(k, v[:6])


if __name__ == "__main__":
    main()
