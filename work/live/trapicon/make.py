#!/usr/bin/env python3
"""孢子陷阱图标：游戏里它没有任何 2D 图标（UGC2PrefabConfig 810305 的 f4 / f27 / f31 都空），只有 3D 模型 YN_Prop_Trap01A_MD。
这里把模型（本目录的 .obj + 漫反射贴图，从 scene/yunnan/items/yn_prop_trap01a_md 及其依赖包导出）渲成 3/4 俯视图（透明底，不加框），存成 maps/prop_icons/trap_spore.png。
  .venv/bin/python work/live/trapicon/make.py"""
import os, subprocess, sys
from PIL import Image, ImageDraw
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(HERE + '/../../..')
tmp = HERE + '/_render.png'
subprocess.check_call([sys.executable, HERE + '/render_obj.py', HERE + '/YN_Prop_Trap01A.obj', HERE + '/YN_Prop_Trap01A_D.png', tmp, '35', '60'])
im = Image.open(tmp).convert('RGBA')          # 只要蘑菇本身，不加底框
im.resize((96, 96), Image.LANCZOS).save(ROOT + '/maps/prop_icons/trap_spore.png'); os.remove(tmp)
print('saved maps/prop_icons/trap_spore.png')
