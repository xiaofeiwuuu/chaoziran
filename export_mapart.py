#!/usr/bin/env python3
"""Export map selection / loading art for the czr maps."""
import os, re, json
from multiprocessing import Pool
import UnityPy

import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)))).replace('\\', '/')
ROOTS = [_ROOT + "/game-data/files/bundles",
         _ROOT + "/game-data/apk_assets/assets/android/data"]
OUT = _ROOT + "/maps/map_art"
PAT = re.compile(r"^ui_(shudao|kunlun|jingjue|gushuyiji|liyuan|qllg|yncg)", re.I)


def job(p):
    got = []
    try:
        env = UnityPy.load(p)
        for o in env.objects:
            if o.type.name != "Texture2D":
                continue
            try:
                d = o.read()
            except Exception:
                continue
            n = getattr(d, "m_Name", "") or ""
            if not PAT.search(n):
                continue
            try:
                img = d.image
            except Exception:
                continue
            if img is None:
                continue
            os.makedirs(OUT, exist_ok=True)
            fn = re.sub(r"[^A-Za-z0-9_.-]+", "_", n)[:110] + ".png"
            try:
                img.save(os.path.join(OUT, fn))
            except Exception:
                pass
            got.append(n)
    except Exception:
        return []
    return got


def main():
    files = []
    for r in ROOTS:
        for dp, _, fs in os.walk(r):
            for f in fs:
                files.append(os.path.join(dp, f))
    with Pool(8) as pool:
        res = [x for sub in pool.imap_unordered(job, files, chunksize=20) for x in sub]
    print("exported", len(res))


if __name__ == "__main__":
    main()
