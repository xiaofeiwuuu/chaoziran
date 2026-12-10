#!/usr/bin/env python3
"""Draw top-down PNG from render_scene items."""
import sys, math
from PIL import Image, ImageDraw
import render_scene


def render(bundle, out_png, px=2048, margin=0.04):
    items = render_scene.main(bundle)
    if not items:
        print("no items")
        return
    xs0 = [i[1] - i[4] for i in items]
    xs1 = [i[1] + i[4] for i in items]
    zs0 = [i[3] - i[6] for i in items]
    zs1 = [i[3] + i[6] for i in items]
    minx, maxx = min(xs0), max(xs1)
    minz, maxz = min(zs0), max(zs1)
    w = maxx - minx or 1
    d = maxz - minz or 1
    span = max(w, d) * (1 + margin * 2)
    cx = (minx + maxx) / 2
    cz = (minz + maxz) / 2
    scale = px / span

    def tx(x):
        return (x - cx) * scale + px / 2

    def tz(z):
        return px / 2 - (z - cz) * scale  # north up (unity +z = north)

    img = Image.new("RGB", (px, px), (18, 20, 26))
    dr = ImageDraw.Draw(img, "RGBA")
    # grid every 10m
    step = 10
    g0 = int(math.floor((cx - span / 2) / step) * step)
    for gx in range(g0, int(cx + span / 2) + step, step):
        X = tx(gx)
        dr.line([(X, 0), (X, px)], fill=(255, 255, 255, 18))
    g0 = int(math.floor((cz - span / 2) / step) * step)
    for gz in range(g0, int(cz + span / 2) + step, step):
        Z = tz(gz)
        dr.line([(0, Z), (px, Z)], fill=(255, 255, 255, 18))

    zmin = min(i[2] for i in items)
    zmax = max(i[2] for i in items)
    zn = (zmax - zmin) or 1
    # draw tall-first? draw low first
    for name, cxx, cyy, czz, exx, eyy, ezz in sorted(items, key=lambda i: -i[2]):
        x0 = tx(cxx - exx); x1 = tx(cxx + exx)
        z0 = tz(czz + ezz); z1 = tz(czz - ezz)
        if x1 - x0 < 1.2 and z1 - z0 < 1.2:
            continue
        t = (cyy - zmin) / zn
        col = (int(90 + 150 * t), int(130 + 80 * (1 - abs(t - .5) * 2)), int(230 - 150 * t), 170)
        dr.rectangle([x0, z0, x1, z1], fill=col)
    img.save(out_png)
    print("saved", out_png, "objects", len(items), "bounds", round(minx), round(maxx), round(minz), round(maxz))


if __name__ == "__main__":
    render(sys.argv[1], sys.argv[2])
