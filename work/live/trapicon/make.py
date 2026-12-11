#!/usr/bin/env python3
"""孢子陷阱图标：游戏里它没有任何 2D 图标（UGC2PrefabConfig 810305 的 f4 / f27 / f31 都空），只有 3D 模型 YN_Prop_Trap01A_MD。
这里把模型（本目录的 .obj + 漫反射贴图，从 scene/yunnan/items/yn_prop_trap01a_md 及其依赖包导出）渲成 3/4 俯视图，
套上和官方陷阱图标（icon_dici / icon_lianlu）同一路数的暗红菱形底，存成 maps/prop_icons/trap_spore.png。
  .venv/bin/python work/live/trapicon/make.py"""
import os, subprocess, sys
from PIL import Image, ImageDraw
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(HERE + '/../../..')
tmp = HERE + '/_render.png'
subprocess.check_call([sys.executable, HERE + '/render_obj.py', HERE + '/YN_Prop_Trap01A.obj', HERE + '/YN_Prop_Trap01A_D.png', tmp, '35', '60'])
N = 340; im = Image.new('RGBA', (N, N)); d = ImageDraw.Draw(im); c = N / 2; r = N * 0.44
d.polygon([(c, c - r), (c + r, c), (c, c + r), (c - r, c)], fill=(74, 14, 18, 215), outline=(150, 34, 40, 255), width=5)
for a, b in (((c - r - 12, c - 12), (c - r + 22, c + 22)), ((c + r + 12, c - 12), (c + r - 22, c + 22)), ((c - 12, c - r - 12), (c + 22, c - r + 22)), ((c - 12, c + r + 12), (c + 22, c + r - 22))): pass
m = Image.open(tmp).convert('RGBA').resize((int(N * 0.56), int(N * 0.56)), Image.LANCZOS)
im.alpha_composite(m, ((N - m.width) // 2, (N - m.height) // 2))
im.resize((85, 85), Image.LANCZOS).save(ROOT + '/maps/prop_icons/trap_spore.png'); os.remove(tmp)
print('saved maps/prop_icons/trap_spore.png')
