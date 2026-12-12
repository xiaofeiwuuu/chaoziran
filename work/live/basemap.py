"""底图渲染（v2 与对比脚本共用）：房间贴图 + 门洞封堵规则。
规则来源 work/claude_map2/render.py（已对截图验证），这里做成按布局数据驱动：
  * 封堵实体 = 布局里 EHDOEHGAENH==100 的实体，prefab 在 UGC2PrefabConfig 里的小地图贴图(f27)决定画法：
      ui_img_Room_BlockArea2            -> 把所在走廊格朝该门的"短臂"整段抠掉，并在根部补一条墙线
      ui_img_Room_BlockDoor*/BlockPassage* -> 门洞处补一条墙线（贴图本身在门洞处留了缺口）
"""
import os, sys, re, json, numpy as np, cv2
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, ROOT + '/work/claude_map2')
import core
from core import G, tile_to_world

import roomdb as RD                                   # 自动房间表（UGC2PrefabConfig）：prefab -> 贴图 / 占地

RENDER_VER = 'blk3'                                   # 改渲染规则时改这里 -> 底图缓存自动失效
# 占地格数：全部由 roomdb 按贴图尺寸自动推（以前这里和 core.py 里手写的 Main/Nuclear/PassageE/HoleRoom… 都不用了；
# 自动值与手写值逐个核对过，完全一致）。core.CELLS 这个 dict 对象原地更新，老代码 from core import CELLS 不用改。
RD.adopt(core.CELLS)
CELLS = core.CELLS
OFF = {'StoreroomB': (5.97, 3.12)}                    # 贴图包围盒最小角相对轴心的本地偏移（实测例外，表里推不出来）
# PassageE 的封墙叠加贴图（EHDOEHGAENH==100，f27 = ui_img_Room_PassageE_Wall02A/B）：与所属 PassageE 同轴心同朝向，盖在它上面
# Wall02B 与 PassageE 同画幅(498px)，直接叠。
# Wall02A 导出的小图是 256x234，但游戏里按 1.5 倍画（原图应是 384x351，导出时被最大边 256 压缩过：351*256/384 = 234）。
# 对照 logs/ingame_gushu_1.jpg 拟合：等比 1.5 倍、顶边与 PassageE 顶边对齐、左移 24 贴图像素（≈1.2m）。
# 之前按 1:1 贴左上角是错的——封不住斜向岔路，底图会多出一截斜走廊（work/basefix/compare_gushu.py 可复现）。
_WA_S, _WA_DX = 1.5, -24.0
OVERLAY = {'PassageE_Wall02A': ((256 * _WA_S / 248, 234 * _WA_S / 248), (_WA_DX / 248 * G, (2 - 234 * _WA_S / 248) * G)),
           'PassageE_Wall02B': ((2, 2), (0.0, 0.0))}
for _n, (_c, _o) in OVERLAY.items():
    RD.override(_n, _c); OFF[_n] = _o
ROT = {}                                              # 贴图额外旋转 k*90
# 家族几何配置（work/roomdb/geom/*.json，目前只有昆仑秘境 TS）：真实占地 / 轴心偏移 / 旋转。只涉及配置里列出的贴图，别的家族不受影响
for _n, _g in RD.geom_tiles().items():
    RD.override(_n, _g['cells'])
    if tuple(_g['off']) != (0.0, 0.0): OFF[_n] = tuple(_g['off'])
    if _g['rot']: ROT[_n] = _g['rot']
    if _g.get('crop'): RD.CROP[_n] = tuple(_g['crop'])


def _tile(name):
    """core.tile 的数据驱动版：贴图路径 / 占地都问 roomdb（缺贴图自动导出，导不出用占位块），返回 (BGRA, 米/像素 u, 米/像素 v)"""
    if name not in core._T:
        im = RD.image(name); cw, ch = CELLS[name]
        core._T[name] = (im, cw * G / im.shape[1], ch * G / im.shape[0])
    return core._T[name]
core.tile = _tile                                     # tile_to_world 里用的也是它
def _invalidate(): core._T.clear(); _OV_DONE.clear()   # 占地重算（导出了新贴图 / 标定了家族格距）后贴图缓存作废
RD._on_refresh.append(_invalidate)
HIDE_FALLBACK = {810027, 810028, 810029, 810030, 810031, 810037, 810038, 810039, 810042}
ARM, HALF, DOOR_W = 2.95, 3.35, 0.4
WALL_BLUE, WALL_RED = (140, 128, 115, 255), (116, 118, 127, 255)   # BGRA

WALL_HALF = {}                                        # 通用封墙 prefab -> 墙线半长（米）；没登记的用 HALF
WALL_FIT = {}                                         # 封墙 prefab -> [r, g, b, 容差]：不画估出来的线，改成在图上找门洞缺口、用旁边墙的颜色和粗细补齐（秦陵）
WALL_W = {}                                           # 封墙 prefab -> 墙线宽（米）。登记了的：线居中压在实体位置上（两侧房间贴图的门洞缺口一起盖住）；没登记的照旧（DOOR_W，偏向门内侧）

def blocker_kinds(cfg_records):
    """prefab id -> 'area' | 'door'，从 UGC2PrefabConfig 的 f27 读"""
    out = {}
    for r in cfg_records('UGC2PrefabConfig'):
        i = (r.get(1) or [None])[0]; s = (r.get(27) or [''])[0]
        if not isinstance(i, int) or not isinstance(s, str): continue
        if s == 'ui_img_Room_BlockArea2': out[i] = 'area'
        elif s.startswith('ui_img_Room_BlockDoor') or s.startswith('ui_img_Room_BlockPassage'):
            out[i] = 'door' + ('R' if s.endswith('Red') else 'B')
        elif s[len('ui_img_Room_'):] in OVERLAY and s.startswith('ui_img_Room_'):
            out[i] = 'ov:' + s[len('ui_img_Room_'):]
        elif re.match(r'ui_img_Room_\w*Wall(Red|Blue)$', s) and (r.get(12) or [0])[0] == 100:
            # 通用封墙（精绝古城 UN_SmallWall / UN_BigWall …）：按门洞墙线画，线长 = 贴图宽 / 20 像素每米
            sz = RD._png_size(RD.path(RD.key_of(s))) if RD.has(RD.key_of(s)) or not RD.ensure_tiles([RD.key_of(s)])[1] else None
            out[i] = 'door' + ('R' if s.endswith('Red') else 'B'); WALL_HALF[i] = round((sz[0] if sz else 98) / RD.PX_PER_M / 2, 2)
    for i, w in RD.geom_walls().items():              # 家族几何配置里登记的封墙（昆仑秘境：贴图是图标 ui_icon_TS_BlueWall，上面的规则认不出）
        out[i] = 'door' + ('R' if w.get('red') else 'B'); WALL_HALF[i] = w.get('half', HALF)
        if w.get('w'): WALL_W[i] = w['w']
    for d in RD.GEOM.values():
        if d.get('wall_rgb'):
            for i, w in d.get('walls', {}).items():
                if w.get('fit'): WALL_FIT[int(i)] = list(d['wall_rgb']) + [int(d.get('wall_tol', 45))]
    if not out: out = {i: 'area' for i in HIDE_FALLBACK}
    return out

def extract_blockers(msg, kinds, v3, with_y=False):
    out = []
    for e in msg.get('KMMNMELFDOI', []):
        if (e.get('EHDOEHGAENH') or [0])[0] != 100: continue
        pid = (e.get('PBNJGHJGPLN') or [0])[0]; k = kinds.get(pid)
        if not k or (k.startswith('ov:') and not with_y): continue
        p = v3(e.get('HOCJJPLIFDP')); yaw = v3(e.get('IKDJIBBHJEA'))[1]
        if abs(p[0] - 100) < .01 and abs(p[2] - 100) < .01: continue
        out.append({'pid': pid, 'k': k, 'x': round(p[0], 2), 'z': round(p[2], 2), 'yaw': round(yaw, 1)})
        if with_y: out[-1]['y'] = round(p[1], 2)       # 多层关卡按 y 归层；旧关卡不带（缓存键不变）
        if pid in WALL_HALF: out[-1]['h'] = WALL_HALF[pid]   # 只有通用封墙带（地宫的封堵实体不带，缓存键不变）
        if pid in WALL_W: out[-1]['w'] = WALL_W[pid]
        if pid in WALL_FIT: out[-1]['fit'] = WALL_FIT[pid]
    return out

def room_T(r):
    n = r['name']; return tile_to_world(r, ROT.get(n, 0), *OFF.get(n, (0.0, 0.0)))

def _pt(T, q): return (T @ np.array([q[0], q[1], 1.0]))[:2]

def layer(r, blockers, T, W, H, rules=True):
    im = core.tile(r['name'])[0]; M = room_T(r)
    # 边缘用 REPLICATE 再按贴图外框裁剪：否则双线性插值会把格子边缘和透明边混合，拼缝处出现暗线
    L = cv2.warpAffine(im, (T @ M)[:2], (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    h, w = im.shape[:2]; fp = np.zeros((H, W), np.uint8)
    cv2.fillPoly(fp, [np.array([_pt(T @ M, q) for q in ((0, 0), (w, 0), (w, h), (0, h))]).round().astype(np.int32)], 1)
    L[fp == 0] = 0
    if not rules: return L
    Mi = np.linalg.inv(M); lw = max(2, int(round(0.3 * T[0, 0])))
    for b in blockers:
        if b['k'] != 'area': continue
        t = np.deg2rad(b['yaw']); f = np.array([np.sin(t), np.cos(t)]); tg = np.array([f[1], -f[0]]); p = np.array([b['x'], b['z']])
        uv = Mi @ np.array([*(p - f * 1.5), 1])
        if not (0 <= uv[0] < im.shape[1] and 0 <= uv[1] < im.shape[0]): continue
        poly = [p + tg * G / 2 + f * 0.5, p - tg * G / 2 + f * 0.5, p - tg * G / 2 - f * ARM, p + tg * G / 2 - f * ARM]
        cv2.fillPoly(L, [np.array([_pt(T, q) for q in poly]).round().astype(np.int32)], (0, 0, 0, 0))
        a, c = [_pt(T, p - f * (ARM + 0.12) + s * tg * HALF) for s in (-1, 1)]
        cv2.line(L, tuple(int(v) for v in a.round()), tuple(int(v) for v in c.round()), WALL_BLUE, lw)
    return L

_OV_DONE = set()
def _prep_overlays(rooms, bg):
    """封墙叠加贴图的深色填充统一成底图背景色（原图是另一种深蓝，叠上去会留色块）"""
    for n in {r['name'] for r in rooms if r['name'] in OVERLAY} - _OV_DONE:
        im = core.tile(n)[0]; dark = (im[:, :, :3].max(2) < 60) & (im[:, :, 3] > 0)
        im[dark, :3] = bg; _OV_DONE.add(n)

def _fit_wall(out, alpha, b, T, reach=6.3, side=0.9, min_gap=0.5):
    """把一个门洞补成墙：沿墙线方向（过封墙实体、垂直于朝向）在两侧 side 米内逐行找“墙行”（这一行里墙色像素够多），
    每个墙行里把过中心的那段缺口用该行墙色的中位数填上。结果 = 和两边的墙同色同粗细。一行墙都没找到返回 False（调用方退回画线）"""
    H, W = out.shape[:2]; rgb = np.array(b['fit'][:3][::-1], np.int16); tol = b['fit'][3]
    t = np.deg2rad(b['yaw']); f = np.array([np.sin(t), np.cos(t)]); tg = np.array([f[1], -f[0]])
    c = np.array(_pt(T, np.array([b['x'], b['z']]))); dt = np.array(_pt(T, np.array([b['x'], b['z']]) + tg)) - c; dn = np.array(_pt(T, np.array([b['x'], b['z']]) + f)) - c
    s = float(np.hypot(*dt)) or 1.0; dt = dt / s; dn = dn / (float(np.hypot(*dn)) or 1.0)
    n = int(reach * s); js = np.arange(-n, n + 1); done = False
    for o in range(-int(side * s), int(side * s) + 1):
        xs = np.rint(c[0] + dt[0] * js + dn[0] * o).astype(int); ys = np.rint(c[1] + dt[1] * js + dn[1] * o).astype(int)
        ok = (xs >= 0) & (xs < W) & (ys >= 0) & (ys < H)
        if ok.sum() < len(js) * 0.6: continue
        px = out[ys[ok], xs[ok]].astype(np.int16); wl = np.zeros(len(js), bool)
        wl[ok] = (np.abs(px - rgb).sum(1) < tol) & (alpha[ys[ok], xs[ok]] > 0.5)
        if wl.sum() < len(js) * 0.25 or wl[n]: continue             # 不是墙行 / 中心本来就是墙
        l = n
        while l > 0 and not wl[l - 1]: l -= 1
        r = n
        while r < 2 * n and not wl[r + 1]: r += 1
        if l == 0 or r == 2 * n or (r - l + 1) < min_gap * s: continue   # 缺口一直开到尽头：不是门洞（走廊敞口另算）
        seg = np.zeros(len(js), bool); seg[l:r + 1] = True; seg &= ok
        col = np.median(out[ys[wl & ok], xs[wl & ok]], axis=0).astype(np.uint8)
        out[ys[seg], xs[seg]] = col; done = True
    return done

def compose(rooms, blockers, T, W, H, bg=(20, 16, 14), rules=True):
    """返回 (BGR uint8, alpha float 0..1)。T: 世界(x,z,1) -> 画布像素"""
    _prep_overlays(rooms, bg)
    out = np.zeros((H, W, 3), np.uint8); out[:] = bg; alpha = np.zeros((H, W), np.float32)
    rs = [r for r in rooms if r['name'] in CELLS]
    for r in sorted(rs, key=lambda r: -CELLS[r['name']][0] * CELLS[r['name']][1]):
        # 只在该房间的包围盒里 warp/合成（整幅画布逐房间合成在 4500x4700 的底图上要几十秒）
        im = core.tile(r['name'])[0]; h, w = im.shape[:2]; TM = T @ room_T(r)
        c = np.array([_pt(TM, q) for q in ((0, 0), (w, 0), (w, h), (0, h))])
        x0, y0 = np.floor(c.min(0)).astype(int) - 3; x1, y1 = np.ceil(c.max(0)).astype(int) + 3
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        if x1 <= x0 or y1 <= y0: continue
        Tr = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1.]]) @ T
        L = layer(r, blockers, Tr, x1 - x0, y1 - y0, rules).astype(np.float32); a = L[:, :, 3:] / 255
        sl = (slice(y0, y1), slice(x0, x1))
        out[sl] = (out[sl] * (1 - a) + L[:, :, :3] * a).astype(np.uint8); alpha[sl] = np.maximum(alpha[sl], a[:, :, 0])
        if r['name'] in OVERLAY:                      # 封墙贴图的深色填充 = 把地面盖掉：alpha 归零（返回的 alpha 只表示地面；下面的门洞墙线也不会画到被封掉的地方）
            alpha[sl][(a[:, :, 0] > 0.5) & (L[:, :, :3].max(2) < 60)] = 0
    if rules:                                         # 门洞封堵（BlockDoor*/BlockPassage*）：最后统一补墙线，免得被相邻格盖住
        lw = max(2, int(round(DOOR_W * T[0, 0]))); ln = np.zeros((H, W, 3), np.uint8); lm = np.zeros((H, W), np.uint8)
        for b in blockers:
            if not b['k'].startswith('door'): continue
            if b.get('fit') and _fit_wall(out, alpha, b, T): continue
            t = np.deg2rad(b['yaw']); f = np.array([np.sin(t), np.cos(t)]); tg = np.array([f[1], -f[0]])
            p = np.array([b['x'], b['z']]) - (0 if 'w' in b else f * DOOR_W / 2)
            a, c = [tuple(int(v) for v in _pt(T, p + s * tg * b.get('h', HALF)).round()) for s in (-1, 1)]
            col = WALL_RED if b['k'] == 'doorR' else WALL_BLUE
            lwb = max(2, int(round(b['w'] * T[0, 0]))) if 'w' in b else lw
            cv2.line(ln, a, c, col[:3], lwb); cv2.line(lm, a, c, 1, lwb)
        lm = (lm > 0) & (alpha > 0.5)                 # 只画在已有地面上：窄门洞不会两端探出墙外
        out[lm] = ln[lm]
    return out, alpha
