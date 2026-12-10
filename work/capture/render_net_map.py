#!/usr/bin/env python3
"""Render a top-down map from decoded scene JSON (work/proto/decode.py --json output).

Usage:
  .venv/bin/python work/proto/decode.py --type GJIPJDLMBIB cap.pcap --json > scene.json
  .venv/bin/python work/capture/render_net_map.py scene.json out.png
"""
import json, sys, math
from PIL import Image, ImageDraw, ImageFont

def num(v, d=0.0):
    if isinstance(v, (int, float)): return float(v)
    if isinstance(v, list) and v: return num(v[0], d)
    return d

def first(d, key, dflt=None):
    v = d.get(key)
    if isinstance(v, list): return v[0] if v else dflt
    return v if v is not None else dflt

def collect(node, out, depth=0):
    """walk decoded json, collect areas/entities/chests by field-name signatures"""
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("POBAKKDMNIK",) and isinstance(v, list):
                out["areas"].extend(v)
            elif k in ("KMMNMELFDOI",) and isinstance(v, list):
                out["entities"].extend(v)
            elif k in ("LMONBGJIJIG", "FDKIKALHDON") and isinstance(v, list):
                out["chests"].extend(v)
            else:
                collect(v, out, depth + 1)
    elif isinstance(node, list):
        for x in node: collect(x, out, depth + 1)

def vec(d):
    if not isinstance(d, dict): return (0.0, 0.0, 0.0)
    return (num(first(d, "KJJAIIOLENN"), 0.0), num(first(d, "OAODCIEKHAH"), 0.0), num(first(d, "CFHCKMCEDLN"), 0.0))

def main():
    src = sys.argv[1]; dst = sys.argv[2] if len(sys.argv) > 2 else "work/capture/net_map.png"
    raw = open(src).read()
    # decode.py --json may print a banner line before json; grab the json array/object
    i = min([p for p in (raw.find("["), raw.find("{")) if p >= 0] or [0])
    data = json.loads(raw[i:])
    acc = {"areas": [], "entities": [], "chests": []}
    collect(data, acc)
    print("areas", len(acc["areas"]), "entities", len(acc["entities"]), "chests", len(acc["chests"]))

    boxes = []
    for a in acc["areas"]:
        for b in (a.get("CNGBNLHJIGP") or []):
            p = vec(first(b, "HOCJJPLIFDP")); s = vec(first(b, "PDOHCABMOBA")); r = vec(first(b, "CHFJOPHBKOF"))
            if s == (0,0,0): continue
            boxes.append((p, s, r))
    pts = [vec(e.get("HOCJJPLIFDP")) for e in acc["entities"]] + [vec(c.get("HOCJJPLIFDP")) for c in acc["chests"]]
    xs = [b[0][0] for b in boxes] + [p[0] for p in pts]
    zs = [b[0][2] for b in boxes] + [p[2] for p in pts]
    if not xs: print("nothing to render"); return
    minx, maxx, minz, maxz = min(xs), max(xs), min(zs), max(zs)
    span = max(maxx - minx, maxz - minz, 1) * 1.1
    cx, cz = (minx + maxx) / 2, (minz + maxz) / 2
    W = 1800; sc = W / span
    img = Image.new("RGB", (W, W), (14, 16, 20)); dr = ImageDraw.Draw(img, "RGBA")
    def tx(x): return (x - cx) * sc + W / 2
    def tz(z): return W / 2 - (z - cz) * sc
    for p, s, r in boxes:
        yaw = math.radians(-r[1])  # unity y rotation
        hx, hz = s[0] / 2, s[2] / 2
        corners = []
        for dx, dz in ((-hx,-hz),(hx,-hz),(hx,hz),(-hx,hz)):
            x = p[0] + dx * math.cos(yaw) - dz * math.sin(yaw)
            z = p[2] + dx * math.sin(yaw) + dz * math.cos(yaw)
            corners.append((tx(x), tz(z)))
        dr.polygon(corners, fill=(120, 190, 170, 40), outline=(150, 220, 200, 200))
    for e in acc["entities"]:
        p = vec(e.get("HOCJJPLIFDP"))
        dr.ellipse([tx(p[0])-2, tz(p[2])-2, tx(p[0])+2, tz(p[2])+2], fill=(200, 200, 210, 160))
    for c in acc["chests"]:
        p = vec(c.get("HOCJJPLIFDP"))
        x, z = tx(p[0]), tz(p[2])
        dr.ellipse([x-14, z-14, x+14, z+14], outline=(255, 60, 60, 255), width=4)
    try: f = ImageFont.load_default()
    except Exception: f = None
    dr.text((12, 10), "server scene: %d areas / %d entities / %d chests" % (len(boxes), len(acc["entities"]), len(acc["chests"])), fill=(255,255,255), font=f)
    img.save(dst); print("saved", dst)

if __name__ == "__main__":
    main()
