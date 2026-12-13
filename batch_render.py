#!/usr/bin/env python3
"""Batch top-down renders of every level map bundle."""
import os, sys, json, math, glob, time
from PIL import Image, ImageDraw
import render_scene

import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)))).replace('\\', '/')
SCENE = _ROOT + "/game-data/files/bundles/data/scene"
OUT = _ROOT + "/maps/levels"


def render(bundle, out_png, px=1800, margin=0.03):
    items = render_scene.main(bundle)
    if not items:
        return None
    items = [i for i in items if not (i[4] == 0.5 and i[5] == 0.5 and i[6] == 0.5)]
    if not items:
        return None

    def pct(vals, q):
        v = sorted(vals)
        return v[max(0, min(len(v) - 1, int(q * (len(v) - 1))))]

    xs0 = [i[1] - i[4] for i in items]; xs1 = [i[1] + i[4] for i in items]
    zs0 = [i[3] - i[6] for i in items]; zs1 = [i[3] + i[6] for i in items]
    minx, maxx = pct(xs0, 0.01), pct(xs1, 0.99)
    minz, maxz = pct(zs0, 0.01), pct(zs1, 0.99)
    span = max(maxx - minx, maxz - minz) * (1 + margin * 2) or 1
    cx, cz = (minx + maxx) / 2, (minz + maxz) / 2
    scale = px / span

    def tx(x): return (x - cx) * scale + px / 2
    def tz(z): return px / 2 - (z - cz) * scale

    img = Image.new("RGB", (px, px), (14, 16, 20))
    dr = ImageDraw.Draw(img, "RGBA")

    step = 20 if span > 400 else 10
    g = math.floor((cx - span / 2) / step) * step
    while g < cx + span / 2:
        X = tx(g); Z = tz(g)
        dr.line([(X, 0), (X, px)], fill=(255, 255, 255, 16))
        dr.line([(0, Z), (px, Z)], fill=(255, 255, 255, 16))
        g += step

    zmin = min(i[2] for i in items); zmax = max(i[2] for i in items); zn = (zmax - zmin) or 1
    big = span * 0.45
    drawn = 0
    # big ground-like objects first (dim), then everything else
    ordered = sorted(items, key=lambda i: (max(i[4], i[6]) > big, -i[2]))
    for name, cxx, cyy, czz, exx, eyy, ezz in ordered:
        w = exx * 2; d = ezz * 2
        if max(w, d) > big * 2.2:
            continue
        x0, x1 = tx(cxx - exx), tx(cxx + exx)
        z0, z1 = tz(czz + ezz), tz(czz - ezz)
        if x1 - x0 < 1 and z1 - z0 < 1:
            continue
        t = (cyy - zmin) / zn
        if max(w, d) > big:          # ground / sky / mass
            col = (60, 70, 90, 60)
        elif eyy * 2 < 1.2:          # floor plate
            col = (120, 190, 170, 90)
        elif eyy * 2 > 4:            # wall / tall prop
            col = (235, 225, 205, 190)
        else:
            col = (215, 160, 90, 150)
        dr.rectangle([x0, z0, x1, z1], fill=col, outline=(10, 10, 12, 90))
        drawn += 1
    img.save(out_png)
    return {"bundle": os.path.basename(bundle), "objects": drawn, "bounds": [round(minx), round(maxx), round(minz), round(maxz)], "span": round(span)}


def main():
    os.makedirs(OUT, exist_ok=True)
    idx = {}
    for path in sorted(glob.glob(os.path.join(SCENE, "**", "*_map.ab_u_*"), recursive=True)):
        rel = os.path.relpath(path, SCENE).split("/")
        level = rel[0]
        name = os.path.basename(path).split(".ab_u_")[0]
        sub = [x for x in rel[1:-1]]
        tag = "__".join([level] + sub + [name])
        out = os.path.join(OUT, f"{tag}.png")
        if os.path.exists(out):
            continue
        t0 = time.time()
        try:
            meta = render(path, out)
        except Exception as e:
            print("ERR", path, e, flush=True)
            continue
        if meta:
            meta["seconds"] = round(time.time() - t0, 1)
            idx[f"{level}/{name}"] = meta
            print(f"{level}/{name} objects={meta['objects']} span={meta['span']} {meta['seconds']}s", flush=True)
    json.dump(idx, open(os.path.join(OUT, "index.json"), "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
