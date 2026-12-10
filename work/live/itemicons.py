#!/usr/bin/env python3
"""物品图标：配置表里的图标名 -> 从游戏 icon bundle 导出 PNG（maps/item_icons/<图标名>.png，最长边 128）。
  .venv/bin/python work/live/itemicons.py            # 导出缺的（扫本地 icon 包）
  .venv/bin/python work/live/itemicons.py --report   # 只看覆盖率
图标名来源：UGC2PrefabConfig f4 / f31，UGC2ItemConfig f49（带价值的 579 个 prefab 全部有图标名）。
实时地图用 icon_of(prefab id) 取图标名，/itemicon/<名>.png 取图；没导出的图标前端退回成色块。"""
import os, sys, re, glob, json
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfgdb as CF

OUT = ROOT + '/maps/item_icons'
SIZE = 128
# 先扫最可能的几个包（2 秒内拿到大多数），剩下缺的再扫全部 icon 包
BUNDLE_GLOBS = ['game-data/files/bundles/data/icon/icon_ingameitem_*.ab*', 'game-data/files/bundles/data/icon/icon_ugc_item*.ab*',
                'game-data/files/bundles/data/icon/icon_common*.ab*', 'game-data/files/bundles/data/icon/*.ab*',
                'game-data/apk_assets/assets/android/data/icon/*.ab*']

_ICON = None
def icons():
    """prefab id -> 图标名"""
    global _ICON
    if _ICON is None:
        _ICON = {}
        for r in CF.cfg_records('UGC2PrefabConfig'):
            i = CF.first(r, 1); ic = CF.first(r, 4) or CF.first(r, 31)
            if isinstance(i, int) and isinstance(ic, str) and ic: _ICON[i] = ic
        for r in CF.cfg_records('UGC2ItemConfig'):
            i = CF.first(r, 1); ic = CF.first(r, 49)
            if isinstance(i, int) and isinstance(ic, str) and ic: _ICON.setdefault(i, ic)
    return _ICON

def fname(icon): return re.sub(r'[^A-Za-z0-9_.-]+', '_', icon)[:120] + '.png'
def path(icon): return '%s/%s' % (OUT, fname(icon))
def icon_of(pid):
    """prefab id -> 已经导出的图标名（没有图标 / 还没导出 -> None）"""
    ic = icons().get(pid)
    if not ic: return None
    if os.path.exists(path(ic)): return ic
    if ic.endswith('_Cifu') and os.path.exists(path(ic[:-5])): return ic[:-5]      # “赐福”变体没有单独导出：用原版图标
    return None

def export(want):
    """want = 图标名集合；扫 bundle，把名字对得上的 Sprite / Texture2D 存成 PNG。返回导出了几张"""
    import UnityPy
    os.makedirs(OUT, exist_ok=True)
    low = {w.lower(): w for w in want}; n = 0
    files = list(dict.fromkeys(p for g in BUNDLE_GLOBS for p in sorted(glob.glob(ROOT + '/' + g))))
    for bp in files:
        if not low: break
        try: env = UnityPy.load(bp)
        except Exception as e:
            print('  读不了 %s: %r' % (os.path.basename(bp), e)); continue
        for typ in ('Sprite', 'Texture2D'):            # 先 Sprite（图集里裁好的），再整张贴图
            for o in env.objects:
                if o.type.name != typ: continue
                try: name = o.peek_name() or ''
                except Exception: continue
                w = low.get(name.lower())
                if not w: continue
                try:
                    im = o.read().image.convert('RGBA')
                    if max(im.size) > SIZE: im.thumbnail((SIZE, SIZE))
                    im.save(path(w)); del low[name.lower()]; n += 1
                except Exception as e:
                    print('  %s 导出失败: %r' % (name, e))
    return n

def main():
    db = CF.ItemDB(); ic = icons()
    valued = {p: ic[p] for p in db.value if p in ic}
    want = set(ic[p] for p in db.name if p in ic) if '--all' in sys.argv else set(valued.values())
    miss = {w for w in want if not os.path.exists(path(w))}
    print('带价值的 prefab %d 个，图标 %d 种，已导出 %d，缺 %d' % (len(valued), len(set(valued.values())), len(want) - len(miss), len(miss)))
    if '--report' not in sys.argv and miss:
        n = export(miss); miss = {w for w in want if not os.path.exists(path(w))}
        print('本次导出 %d 张 -> %s；仍缺 %d' % (n, os.path.relpath(OUT, ROOT), len(miss)))
    if miss:
        byname = {}
        for p, w in valued.items():
            if w in miss: byname.setdefault(w, []).append(db.name.get(p, str(p)))
        print('缺图标的物品（前 30）:', ', '.join('%s(%s)' % (v[0], k) for k, v in sorted(byname.items())[:30]))

if __name__ == '__main__':
    main()
