"""游戏配置表读取（cfg/config__<Name>.bin）+ 物品名 / 价值表 + 配置版本核对。
live_map_v2.py 把 _pb / cfg_records / ItemDB 原样再导出（V.cfg_records(...) 的老脚本不用改）。"""
import os, json, struct

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))

def _rv(b, i):
    r = 0; s = 0
    while True:
        x = b[i]; i += 1; r |= (x & 0x7f) << s; s += 7
        if not x & 0x80: return r, i

def _pb(b):
    """宽容的 protobuf 解析：field -> [值...]；遇到解析不了的 wire type 就停"""
    out = {}; i = 0; n = len(b)
    try:
        while i < n:
            key, i = _rv(b, i); f, w = key >> 3, key & 7
            if w == 0: v, i = _rv(b, i)
            elif w == 5: v = struct.unpack('<f', b[i:i+4])[0]; i += 4
            elif w == 1: v = b[i:i+8]; i += 8
            elif w == 2:
                ln, i = _rv(b, i); v = b[i:i+ln]; i += ln
                try: v = v.decode('utf8')
                except UnicodeDecodeError: pass
            else: break
            out.setdefault(f, []).append(v)
    except (IndexError, struct.error):
        pass
    return out

def cfg_records(name):
    """cfg/config__<name>.bin = [3 字节大端长度][protobuf 记录] 重复"""
    path = ROOT + '/cfg/config__%s.bin' % name
    if not os.path.exists(path): return []
    b = open(path, 'rb').read(); i = 0; out = []
    while i + 3 <= len(b):
        ln = int.from_bytes(b[i:i+3], 'big'); i += 3
        out.append(_pb(b[i:i+ln])); i += ln
    return out

def first(rec, field, default=None):
    """配置记录 / 解码后的消息里某个字段的第一个值（字段都是 [值...]）"""
    v = rec.get(field)
    return v[0] if v else default

class ItemDB:
    """prefab id --UGC2ItemConfig.f24--> 物件 id --GameObjDataConfig.f3--> 价值"""
    def __init__(self):
        self.name, self.value = {}, {}
        obj_val = {}
        for r in cfg_records('GameObjDataConfig'):
            i = first(r, 1); v = first(r, 3, 0)
            if isinstance(i, int) and isinstance(v, int): obj_val[i] = v
        for r in cfg_records('UGC2PrefabConfig'):
            i = first(r, 1); n = first(r, 2)
            if isinstance(i, int) and isinstance(n, str): self.name[i] = n
        for r in cfg_records('UGC2ItemConfig'):
            i = first(r, 1); o = first(r, 24); n = first(r, 2)
            if isinstance(i, int) and isinstance(n, str): self.name.setdefault(i, n)
            if isinstance(i, int) and isinstance(o, int) and obj_val.get(o):
                self.value[i] = obj_val[o]

# ---------------------------------------------------------------- 配置版本核对
# cfg/ 是从某一版 config.ab 手动拆出来的快照；游戏热更后它会过期，表现是“地图上的名字 / 价值 / 房型悄悄不对”，没有任何报错。
# 两个参照：根目录 assetsversion.json（拆 cfg 时一起留下的那份）和手机镜像里的 game-data/files/bundles/assetsversion.json
# （重新 pull 之后会变新）。两者的资源版本不一致 = 手机上的游戏已经更新、cfg 还是旧的。
VER_KEYS = ('resid', 'ver', 'dataver', 'patchver', 'patchbuild', 'datametamd5', 'il2cppabmd5')

def _asset_ver(path):
    try: d = json.load(open(path, encoding='utf-8-sig'))      # 文件带 BOM
    except (OSError, ValueError): return None
    if not isinstance(d, dict): return None
    return {k: d[k] for k in VER_KEYS if k in d} or None

def version_check():
    """-> {'cfg': {...}|None, 'device': {...}|None, 'stale': bool, 'warn': 文案|None}"""
    cfg_v = _asset_ver(ROOT + '/assetsversion.json')
    dev_v = _asset_ver(ROOT + '/game-data/files/bundles/assetsversion.json')
    stale = bool(cfg_v and dev_v and cfg_v != dev_v); warn = None
    if stale:
        diff = ', '.join('%s %s→%s' % (k, cfg_v.get(k), dev_v.get(k)) for k in sorted(set(cfg_v) | set(dev_v)) if cfg_v.get(k) != dev_v.get(k))
        warn = '配置表可能过期：cfg/ 拆自旧版本（%s）。物品名 / 价值 / 房型可能不对，需要重新拆 config.ab' % diff
    return {'cfg': cfg_v, 'device': dev_v, 'stale': stale, 'warn': warn}
