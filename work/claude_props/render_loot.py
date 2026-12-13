"""蜀道入口 loot map: verified room base (work/claude_map2/render.py) + rendered 3D prop markers.
Run: .venv/bin/python work/claude_props/render_loot.py"""
import sys, os, json, collections
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
sys.path.insert(0, _ROOT + '/work/claude_map2')
from render import *          # compose, C, W, H, S, E, R, ent, G  (coordinate semantics untouched)
from PIL import Image, ImageDraw, ImageFont, ImageFilter
PR = ROOT + 'maps/prop_render/'; IC = ROOT + 'maps/prop_icons/'
META = json.load(open(PR + 'meta.json'))
def font(n): return ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc', n)
def cv(x, z): q = C @ np.array([x, z, 1]); return float(q[0]), float(q[1])

# ---- entity classification -------------------------------------------------
def pos3(e): return v3(e['HOCJJPLIFDP'])
stat = collections.defaultdict(lambda: collections.Counter())
placed = collections.defaultdict(list)
for e in E:
    t = e['PBNJGHJGPLN'][0]; x, y, z = pos3(e); yaw = v3(e.get('IKDJIBBHJEA'))[1]
    if abs(x - 100) < .5 and abs(y - 100) < .5 and abs(z - 100) < .5: stat[t]['pool100'] += 1
    elif abs(x) < 1e-3 and abs(y) < 1e-3 and abs(z) < 1e-3: stat[t]['pool0'] += 1
    elif -235 <= y <= -190: stat[t]['dungeon'] += 1; placed[t].append((x, z, yaw))
    else: stat[t]['other_layer'] += 1

# ---- marker spec: prefab -> (mode, mag)  mode: top = top render rotated by yaw at real scale*mag;
#      iso = oblique render, upright, target px; icon = UI icon, target px
SPEC = collections.OrderedDict([
    (800141, ('top', 1.0)), (10170, ('top', 1.0)), (10171, ('icon', 34)), (10145, ('top', 1.0)),
    (10166, ('top', 2.6)), (10092, ('iso', 58)), (10086, ('icon', 44)), (10063, ('icon', 46)),
    (10100, ('icon', 92)), (100025, ('top', 5.0)),
])
ICON = {10171: 'icon_dicihui.png', 10086: 'u_icon_kele.png', 10063: 'icon_guaiwuchushengdian.png', 10100: 'ui_icon_minimap2_rukou.png'}
NAME = {800141: '可疑的土堆（可挖）', 10170: '陷阱地刺', 10171: '平面地刺（触发板）', 10145: '古蜀宝椁（宝箱）', 10166: '杂物罐', 10092: '通风口',
        10086: '废品随机器', 10063: '怪物生成点', 10100: '遗迹入口', 100025: '龙珠'}

def shadowed(im, r=5, a=150):
    """add a dark halo so markers stay readable on the room tiles"""
    pad = r * 3; c = Image.new('RGBA', (im.width + 2 * pad, im.height + 2 * pad), (0, 0, 0, 0)); c.alpha_composite(im, (pad, pad))
    sh = c.split()[3].filter(ImageFilter.GaussianBlur(r)).point(lambda v: min(255, int(v * a / 255 * 1.6)))
    out = Image.new('RGBA', c.size, (0, 0, 0, 0)); out.putalpha(sh); out.alpha_composite(c); return out

_cache = {}
def marker(t, yaw):
    mode, k = SPEC[t]; m = META.get(str(t), {})
    if mode != 'icon' and not m.get('ok'): mode, k = 'icon', 48
    key = (t, round(yaw) % 360 if mode == 'top' else 0)
    if key in _cache: return _cache[key]
    if mode == 'top':
        im = Image.open(PR + m['file'] + '.png').convert('RGBA'); s = S * k / m['ppm']
        px, py = m['pivot'][0] * s, m['pivot'][1] * s
        im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
        half = int(np.ceil(max(np.hypot(a, b) for a in (px, im.width - px) for b in (py, im.height - py)))) + 2
        c = Image.new('RGBA', (2 * half, 2 * half), (0, 0, 0, 0)); c.alpha_composite(im, (round(half - px), round(half - py)))
        im = c.rotate(-yaw, resample=Image.BICUBIC)        # Unity yaw is clockwise seen from above; PIL rotates CCW
    elif mode == 'iso':
        im = Image.open(PR + m['file'] + '_iso.png').convert('RGBA'); im.thumbnail((k, k), Image.LANCZOS)
    else:
        im = Image.open(IC + ICON[t]).convert('RGBA'); im.thumbnail((k, k), Image.LANCZOS)
    _cache[key] = shadowed(im); return _cache[key]

if __name__ == '__main__':
    full, _ = compose(C, W, H)
    for (x, z, yaw) in placed[10090]:                      # doors: teal bars, same as render.py
        t = np.deg2rad(yaw); d = np.array([np.cos(t), -np.sin(t)]) * 2.6
        a, b = [(C @ np.array([x + s * d[0], z + s * d[1], 1]))[:2] for s in (-1, 1)]
        cv2.line(full, tuple(int(v) for v in a), tuple(int(v) for v in b), (125, 150, 40), 9)
    pil = Image.fromarray(cv2.cvtColor(full, cv2.COLOR_BGR2RGB)).convert('RGBA'); dr = ImageDraw.Draw(pil, 'RGBA')
    for r in R:
        im = tile(r['name'])[0]; q = C @ tile_to_world(r, 0, *OFF[r['name']]) @ np.array([im.shape[1] / 2, im.shape[0] / 2, 1])
        dr.text((q[0], q[1]), r['name'], font=font(15), fill=(235, 235, 235, 70), anchor='mm')
    COUNT = {}; OUTSIDE = []
    for t in SPEC:
        n = 0
        for (x, z, yaw) in placed[t]:
            u, v = cv(x, z)
            if not (0 <= u < W and 0 <= v < H): OUTSIDE.append((t, x, z)); continue
            im = marker(t, yaw); pil.alpha_composite(im, (int(round(u - im.width / 2)), int(round(v - im.height / 2)))); n += 1
        COUNT[t] = n
    dr = ImageDraw.Draw(pil, 'RGBA')
    def callout(t, text, col, dy=-1):
        for i, (x, z, yaw) in enumerate(placed[t]):
            u, v = cv(x, z); off = 62 if t != 100025 else 50
            tw = dr.textlength(text, font=font(24)); y0 = v + dy * off - (34 if dy < 0 else 0)
            dr.rounded_rectangle([u - tw / 2 - 10, y0, u + tw / 2 + 10, y0 + 34], 8, fill=(10, 10, 14, 215), outline=col, width=2)
            dr.text((u, y0 + 17), text, font=font(24), fill=col, anchor='mm')
    callout(10145, '古蜀宝椁', (255, 215, 90, 255)); callout(100025, '龙珠', (255, 225, 120, 255)); callout(10100, '遗迹入口', (130, 220, 245, 255))
    # ---- legend ----
    rows = [t for t in (10145, 100025, 10100, 10170, 10171, 800141, 10166, 10092, 10086, 10063)]
    lx, ly, rh = 30, H - 60 - len(rows) * 62 - 120, 62
    dr.rounded_rectangle([lx - 14, ly - 14, lx + 640, H - 24], 14, fill=(8, 8, 12, 225), outline=(90, 90, 100, 255), width=2)
    dr.text((lx, ly), '蜀道入口 · 道具分布图', font=font(34), fill=(255, 255, 255, 255))
    dr.text((lx, ly + 44), '底图=服务端布局（x→右, z→上, 1格=12.35m）；标记=道具 3D 模型渲染', font=font(17), fill=(190, 190, 200, 255))
    y = ly + 84
    for t in rows:
        m = META.get(str(t), {}); real = SPEC[t][0] != 'icon' and m.get('ok')
        th = Image.open(PR + m['file'] + '_iso.png').convert('RGBA') if real else Image.open(IC + ICON[t]).convert('RGBA')
        th.thumbnail((54, 54), Image.LANCZOS); pil.alpha_composite(th, (lx + 30 - th.width // 2, y + 28 - th.height // 2))
        dr.text((lx + 74, y + 14), f'{NAME[t]} ×{COUNT[t]}', font=font(24), fill=(240, 240, 240, 255))
        tag, col = ('模型渲染', (120, 220, 140, 255)) if real else ('图标(无模型)', (240, 170, 90, 255))
        note = {'top': '俯视·按朝向' + ('' if SPEC[t][1] == 1 else f'·放大{SPEC[t][1]:g}×'), 'iso': '斜视·非等比', 'icon': ''}[SPEC[t][0]] if real else ''
        dr.text((lx + 626, y + 18), f'{tag} {note}'.strip(), font=font(16), fill=col, anchor='ra')
        y += rh
    dr.text((lx, y + 6), '绿条=普通门；未标注比例的标记为真实尺寸。地图只画地下层(y≈-200)的实体。', font=font(16), fill=(170, 170, 180, 255))
    dr.line([W - 30 - G * S, H - 40, W - 30, H - 40], fill=(255, 255, 255, 255), width=4)
    dr.text((W - 30 - G * S / 2, H - 74), '12.35 m', font=font(22), fill=(255, 255, 255, 255), anchor='ma')
    out = ROOT + 'maps/shudao_loot_map.png'; pil.convert('RGB').save(out)
    json.dump(dict(count=COUNT, outside=OUTSIDE, stat={str(t): dict(c) for t, c in stat.items() if t in SPEC or t in (10001, 10017, 10018, 10175, 10023, 10177)}),
              open(ROOT + 'work/claude_props/loot_stats.json', 'w'), ensure_ascii=False, indent=1)
    print('saved', out, pil.size, COUNT, 'outside', OUTSIDE)
    for t, c in sorted(stat.items()):
        if t in SPEC or t in (10001, 10017, 10018, 10175, 10023, 10177): print(t, dict(c))
