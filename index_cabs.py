#!/usr/bin/env python3
"""Build index: internal CAB name -> file path, for all pulled bundles."""
import os, sys, json, time
from multiprocessing import Pool
import UnityPy

import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)))).replace('\\', '/')
ROOT = _ROOT + "/game-data/files/bundles"


def walk():
    for dp, _, fns in os.walk(ROOT):
        for fn in fns:
            yield os.path.join(dp, fn)


def job(p):
    try:
        env = UnityPy.load(p)
        out = {}
        for name, bf in env.files.items():
            for cab in getattr(bf, "files", {}):
                out[cab.lower()] = p
        return out
    except Exception:
        return {}


if __name__ == "__main__":
    files = sorted(walk())
    print("files", len(files), flush=True)
    t = time.time()
    idx = {}
    with Pool(8) as pool:
        for i, r in enumerate(pool.imap_unordered(job, files, chunksize=20)):
            idx.update(r)
            if i % 1000 == 0:
                print(i, len(idx), "%.0fs" % (time.time() - t), flush=True)
    json.dump(idx, open(_ROOT + "/cab_index.json", "w"))
    print("done", len(idx), "%.0fs" % (time.time() - t))
