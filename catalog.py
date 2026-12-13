#!/usr/bin/env python3
"""Build labelled contact sheets of the exported room/minimap tiles."""
import os, re, math
from PIL import Image, ImageDraw, ImageFont

import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)))).replace('\\', '/')
SRC = _ROOT + "/maps/room_tiles"
OUT = _ROOT + "/maps"

FONT_PATH = "/System/Library/Fonts/PingFang.ttc"


def font(size):
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except Exception:
        return ImageFont.load_default()


def theme_of(name):
    n = re.sub(r"^ui_img_(Room_)?", "", name)
    m = re.match(r"([A-Za-z]{2,5})_", n)
    return (m.group(1).upper() if m else "OTHER")


def main():
    files = sorted(f for f in os.listdir(SRC) if f.endswith(".png"))
    groups = {}
    for f in files:
        groups.setdefault(theme_of(f), []).append(f)
    for th, fl in sorted(groups.items()):
        cols = 6
        cell, cap = 220, 22
        rows = math.ceil(len(fl) / cols)
        W, H = cols * cell, rows * (cell + cap) + 40
        sheet = Image.new("RGBA", (W, H), (22, 24, 30, 255))
        dr = ImageDraw.Draw(sheet)
        f_big = font(20)
        dr.text((10, 8), f"{th}  room minimap tiles  ({len(fl)})", font=f_big, fill=(240, 240, 240, 255))
        for i, f in enumerate(fl):
            im = Image.open(os.path.join(SRC, f)).convert("RGBA")
            im.thumbnail((cell - 8, cell - 8))
            x = (i % cols) * cell + (cell - im.width) // 2
            y = (i // cols) * (cell + cap) + 40 + (cell - im.height) // 2
            sheet.alpha_composite(im, (x, y))
            label = re.sub(r"^ui_img_(Room_)?", "", f[:-4])[:30]
            dr.text(((i % cols) * cell + 6, (i // cols) * (cell + cap) + 40 + cell - 2),
                    label, font=font(12), fill=(190, 190, 200, 255))
        out = os.path.join(OUT, f"catalog_{th}.png")
        sheet.convert("RGB").save(out)
        print(out, len(fl))


if __name__ == "__main__":
    main()
