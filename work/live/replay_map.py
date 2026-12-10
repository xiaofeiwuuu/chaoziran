"""Replay the captured match as a live map: own position + chest markers.
Usage: .venv/bin/python work/live/replay_map.py [--pcap logs/udp.pcap] [--uid 27042035] [--out logs/live]
"""
import sys, os, struct, json, datetime, argparse
sys.path.insert(0, '/Users/xiaofeiwu/Documents/my-test/game/work/proto')
sys.path.insert(0, '/Users/xiaofeiwu/Documents/my-test/game/work/capture')
sys.path.insert(0, '/Users/xiaofeiwu/Documents/my-test/game/work/claude_map2')
import numpy as np, cv2, zstandard as zstd
from PIL import Image, ImageDraw, ImageFont
from decode import Schema, Decoder
from core import D, rooms, CELLS, G
import decode_udp

S = 248 / G; X0, X1, Z0, Z1 = -66.0, 60.0, -42.0, 90.0
W, H = int((X1 - X0) * S), int((Z1 - Z0) * S)
def to_px(x, z): return (x - X0) * S, (Z1 - z) * S

schema = Schema(); dec = Decoder(schema)
zdec = zstd.ZstdDecompressor()
def frame_records(raw):
    """decode a cmd-852 frame -> list of (runtimeId, layoutId, kind_id, attrs dict)"""
    try: msg = dec.decode("JNEHOJNBJPA", raw[4:])
    except Exception: return []
    out = []
    for r in msg.get("IPHHIBLGEOL", []):
        rid = r.get("MGANIJPOKGJ", [None])[0]; lid = r.get("GBKPIAPPCME", [None])[0]
        kind = r.get("HNBAFLEAHAE", [None])[0]
        attrs = {}
        for a in r.get("CEHIKADCFOG", []):
            k = a.get("HHNFGDKELPA", [None])[0]; sc = a.get("LDIPJIKLJFH", [0])[0]
            vals = []
            for v in a.get("JHBODKBIJPF", []):
                vals.extend(v if isinstance(v, list) else [v])
            attrs[k] = (sc, vals)
        out.append((rid, lid, kind, attrs))
    return out

def pcap_frames(path, port=6236):
    for ts, pkt in decode_udp.read_pcap(path):
        r = decode_udp.parse_udp(pkt)
        if not r: continue
        src, sp, dst, dp, pay = r
        if port not in (sp, dp): continue
        idx = pay.find(b"\x28\xb5\x2f\xfd")
        if idx < 0: continue
        try: raw = zdec.decompress(pay[idx:], max_output_size=32_000_000)
        except Exception: continue
        if raw[:4] != b"\x00\x03\x03\x54": continue
        yield ts, raw

def base_map():
    """room rects from server layout, drawn in world->px"""
    img = Image.new("RGB", (W, H), (14, 16, 20)); dr = ImageDraw.Draw(img, "RGBA")
    R = rooms()
    for r in R:
        name = r["name"]; cw, ch = CELLS[name]
        cells = cw * G, ch * G
        from core import tile, tile_to_world
        T = np.array([[S, 0, -X0 * S], [0, -S, Z1 * S], [0, 0, 1.]])
        off = (5.97, 3.12) if name == "StoreroomB" else (0.0, 0.0)
        M = T @ tile_to_world(r, 0, *off)
        im = Image.open('/Users/xiaofeiwu/Documents/my-test/game/maps/room_tiles/ui_img_Room_%s.png' % name).convert("RGBA")
        im = im.resize((int((cells[0]) * S), int((cells[1]) * S)))
        # warp with cv2 for exact affine
        src = cv2.cvtColor(np.array(im), cv2.COLOR_RGBA2BGRA)
        out = cv2.warpAffine(src, M[:2], (W, H), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0, 0))
        ov = Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGRA2RGBA))
        img.paste(ov, (0, 0), ov)
    return img

def chests():
    out = []
    for e in D["KMMNMELFDOI"]:
        if e.get("PBNJGHJGPLN", [0])[0] != 10145: continue
        p = e.get("HOCJJPLIFDP", [{}])[0]
        x = p.get("KJJAIIOLENN", [0])[0]; z = p.get("CFHCKMCEDLN", [0])[0]
        if abs(x - 100) < 0.01 and abs(z - 100) < 0.01: continue
        out.append((x, z))
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pcap", default="logs/udp.pcap")
    ap.add_argument("--uid", type=int, default=27042035)
    ap.add_argument("--out", default="logs/live")
    ap.add_argument("--step", type=float, default=1.0)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    base = base_map()
    CH = chests()
    f = ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc', 26)
    frames = []
    last = 0.0; trail = []
    n = 0
    for ts, raw in pcap_frames(a.pcap):
        recs = frame_records(raw)
        me = None; others = []
        for rid, lid, kind, attrs in recs:
            pos = attrs.get(1)  # Position
            if not pos: continue
            sc, vals = pos
            if len(vals) < 3 or not sc: continue
            x, y, zz = vals[0]/sc, vals[1]/sc, vals[2]/sc
            if lid == a.uid: me = (x, zz)
            elif lid and lid > 100000000: others.append((x, zz))
        if me is None: continue
        if ts - last < a.step: continue
        last = ts
        trail.append(me); trail = trail[-400:]
        im = base.copy(); dr = ImageDraw.Draw(im, "RGBA")
        for cx, cz in CH:
            px, py = to_px(cx, cz)
            dr.rectangle([px-13, py-10, px+13, py+10], fill=(225,180,60,255), outline=(40,30,0,255), width=2)
            dr.text((px, py), '椁', font=f, fill=(40,30,0,255), anchor='mm')
        for i in range(1, len(trail)):
            p0 = to_px(*trail[i-1]); p1 = to_px(*trail[i])
            dr.line([p0, p1], fill=(80, 220, 160, 120), width=5)
        px, py = to_px(*me)
        dr.ellipse([px-11, py-11, px+11, py+11], fill=(80, 230, 140, 255), outline=(0, 60, 30, 255), width=3)
        dr.text((20, 16), datetime.datetime.fromtimestamp(ts).strftime('%H:%M:%S') +
                '   me=(%.1f, %.1f)   宝箱=%d' % (me[0], me[1], len(CH)), font=f, fill=(240, 240, 240))
        p = os.path.join(a.out, "f%04d.png" % n)
        im.save(p); frames.append(p); n += 1
        if n >= 60: break
    print("frames", len(frames), "chests", len(CH))
    if frames:
        ims = [Image.open(p).convert("P") for p in frames]
        ims[0].save(a.out + "/replay.gif", save_all=True, append_images=ims[1:], duration=400, loop=0)
        print("gif", a.out + "/replay.gif")

if __name__ == "__main__":
    main()
