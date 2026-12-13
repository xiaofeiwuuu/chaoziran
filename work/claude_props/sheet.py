"""maps/prop_render_sheet.png: enlarged overview of every prop render (top + oblique) with Chinese names."""
import json, os
from PIL import Image, ImageDraw, ImageFont
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
ROOT = _ROOT + '/'; PR = ROOT + 'maps/prop_render/'; IC = ROOT + 'maps/prop_icons/'
M = json.load(open(PR + 'meta.json'))
def font(n): return ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc', n)
ORDER = [10145, 100025, 10170, 800141, 10166, 10092, 10090, 10091, 10018, 10017, 10001, 10175, 10177, 10023, 10171, 10100, 10086]
NOTE = {10001: '白模：贴图所在 CAB 不在本地', 10017: '编辑器占位体（10063 怪物生成点同模型）', 10175: '只有招牌面片（机体属于载具模型）',
        10171: 'prefab 只引用 Unity 内置网格 → 图标', 10100: 'prefab 是空节点（无网格）→ 图标', 10086: '本地无此 bundle → 图标',
        10018: '地面层入口建筑（不在地下层）', 10023: '地面层载具', 10177: '在载具上', 10170: '各状态网格叠加显示'}
CW, CH, COLS = 620, 400, 3
rows = (len(ORDER) + COLS - 1) // COLS
sh = Image.new('RGBA', (COLS * CW + 20, rows * CH + 90), (24, 24, 30, 255)); dr = ImageDraw.Draw(sh)
dr.text((24, 20), '蜀道入口 · 道具模型渲染总览（左=正交俯视，右=斜视）', font=font(34), fill=(255, 255, 255, 255))
for i, pid in enumerate(ORDER):
    m = M[str(pid)]; x0, y0 = 10 + (i % COLS) * CW, 80 + (i // COLS) * CH
    dr.rounded_rectangle([x0 + 6, y0 + 6, x0 + CW - 6, y0 + CH - 6], 12, fill=(44, 44, 54, 255), outline=(80, 80, 95, 255))
    ims = [Image.open(PR + m['file'] + s + '.png').convert('RGBA') for s in ('', '_iso')] if m['ok'] else [Image.open(IC + m['icon']).convert('RGBA')]
    slot = (CW - 40) // 2
    for j, im in enumerate(ims):
        if not m['ok'] and max(im.size) < 200: im = im.resize((im.width * 200 // max(im.size), im.height * 200 // max(im.size)), Image.LANCZOS)
        im.thumbnail((slot - 20, 250), Image.LANCZOS)
        cx = x0 + 20 + slot * j + slot // 2 if m['ok'] else x0 + CW // 2
        sh.alpha_composite(im, (cx - im.width // 2, y0 + 150 - im.height // 2))
    ok = m['ok']; tag, col = ('模型渲染', (120, 220, 140, 255)) if ok else ('退回图标', (240, 170, 90, 255))
    if pid == 10001: tag, col = '模型渲染·白模', (230, 220, 120, 255)
    dr.text((x0 + 22, y0 + 290), f"{m['name']}", font=font(28), fill=(255, 255, 255, 255))
    dr.text((x0 + CW - 22, y0 + 296), tag, font=font(20), fill=col, anchor='ra')
    sz = ' · %.2f×%.2f×%.2f m' % tuple(m['size_m']) if ok else ''
    dr.text((x0 + 22, y0 + 328), f"#{pid} · {m['res']}{sz}", font=font(16), fill=(180, 180, 195, 255))
    if pid in NOTE: dr.text((x0 + 22, y0 + 354), NOTE[pid], font=font(16), fill=(150, 170, 210, 255))
sh.convert('RGB').save(ROOT + 'maps/prop_render_sheet.png'); print(sh.size)
