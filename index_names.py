#!/usr/bin/env python3
import os, json, time
from multiprocessing import Pool
import UnityPy

import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)))).replace('\\', '/')
ROOT = _ROOT + "/game-data/files/bundles"


def job(p):
    try:
        env = UnityPy.load(p)
        for o in env.objects:
            if o.type.name == "AssetBundle":
                return {o.read().m_Name: p}
    except Exception:
        return {}
    return {}


def main():
    files = sorted(os.path.join(dp, f) for dp, _, fs in os.walk(ROOT) for f in fs)
    t = time.time()
    idx = {}
    with Pool(8) as pool:
        for r in pool.imap_unordered(job, files, chunksize=20):
            idx.update(r)
    json.dump(idx, open(_ROOT + "/asset_index.json", "w"))
    print("names", len(idx), "%.0fs" % (time.time() - t))


if __name__ == "__main__":
    main()
