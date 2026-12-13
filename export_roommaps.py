#!/usr/bin/env python3
"""Export minimap / room map textures from the game's UI bundles."""
import os, re, sys, json
import UnityPy
from PIL import Image

import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)))).replace('\\', '/')
ROOT = _ROOT + "/game-data/files/bundles/data"
OUT = _ROOT + "/maps/room_tiles"

PAT = re.compile(r"(ui_img_Room|Room_|_Map|Map\d|minimap)", re.I)


def export_bundle(path, outdir):
    n = 0
    try:
        env = UnityPy.load(path)
    except Exception as e:
        return 0
    for o in env.objects:
        if o.type.name != "Texture2D":
            continue
        try:
            d = o.read()
        except Exception:
            continue
        name = getattr(d, "m_Name", "") or ""
        if not PAT.search(name):
            continue
        w = getattr(d, "m_Width", 0) or 0
        h = getattr(d, "m_Height", 0) or 0
        if w < 128 or h < 128:
            continue
        try:
            img = d.image
        except Exception:
            continue
        if img is None:
            continue
        os.makedirs(outdir, exist_ok=True)
        fn = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)[:120] + ".png"
        img.save(os.path.join(outdir, fn))
        n += 1
    return n


def main():
    total = 0
    hits = []
    paths = []
    for d in (ROOT, os.path.join(ROOT, "icon")):
        for fn in sorted(os.listdir(d)):
            if not (fn.startswith("icon") or "map" in fn.lower()):
                continue
            p = os.path.join(d, fn)
            if os.path.isfile(p):
                paths.append((fn, p))
    for fn, p in paths:
        n = export_bundle(p, OUT)
        if n:
            hits.append((fn, n))
            total += n
            print(fn, n, flush=True)
    print("total", total)


if __name__ == "__main__":
    main()
