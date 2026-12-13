#!/usr/bin/env python3
"""Find bundles containing DunGen / dungeon-flow scripts."""
import os, json, time
from multiprocessing import Pool
import UnityPy

import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)))).replace('\\', '/')
ROOT = _ROOT + "/game-data/apk_assets/assets/android/data"
KW = ("dungen", "dungeon", "flow", "archetype", "tile")


def job(p):
    hits = set()
    ab = ""
    try:
        env = UnityPy.load(p)
        for o in env.objects:
            if o.type.name == "AssetBundle":
                try:
                    ab = o.read().m_Name
                except Exception:
                    pass
                break
        for o in env.objects:
            if o.type.name != "MonoBehaviour":
                continue
            try:
                d = o.read()
                s = d.m_Script
                if not s:
                    continue
                nm = s.read().m_Name
            except Exception:
                continue
            low = nm.lower()
            if any(k in low for k in KW):
                hits.add(nm)
        if hits:
            return (ab or os.path.basename(p)), sorted(hits)
    except Exception:
        return None
    return None


def main():
    files = sorted(os.path.join(dp, f) for dp, _, fs in os.walk(ROOT) for f in fs)
    t = time.time()
    res = {}
    with Pool(8) as pool:
        for r in pool.imap_unordered(job, files, chunksize=20):
            if r:
                res[r[0]] = r[1]
    json.dump(res, open(_ROOT + "/dungen_scan_apk.json", "w"), ensure_ascii=False, indent=1)
    print("hits", len(res), "%.0fs" % (time.time() - t))
    for k, v in list(res.items())[:60]:
        print(k, v)


if __name__ == "__main__":
    main()
