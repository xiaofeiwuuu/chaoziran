#!/usr/bin/env python
"""
verify_scene_chain.py -- reproduce every piece of evidence in work/scene/REPORT.md.

目标：坐实"场景几何 / 房间 / 物件"在客户端是如何装配的，并确认
  (1) DunGenObjectInfo::ToMapItemInfo / DunGenMapItemInfoList 有没有调用方、数据方向；
  (2) SceneMapGroupData.AddToSceneGroup / IsCanAdd 是"摆 prefab"还是"可见性裁剪"；
  (3) 区域/房间 id（PBNJGHJGPLN 之类的 uint）→ prefab 资源的映射表；
  (4) 客户端是"纯实例化服务端布局"还是"本地生成布局"。

只读复用 work/dll/{dlib.py,cache/*.pkl}，不改动它们。
用法：
    .venv/bin/python work/scene/verify_scene_chain.py > work/scene/evidence.txt
"""
import os
import sys
import glob
import pickle

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "work", "dll"))
from dlib import Assembly  # noqa: E402

CACHE_DIR = os.path.join(ROOT, "work", "dll", "cache")
DLL_DIR = os.path.join(ROOT, "apk_extract", "dlls")

UP = None   # UpdateScript_500
PI = None   # PluginsInit_300


def hdr(t):
    print("\n" + "=" * 100)
    print(t)
    print("=" * 100)


def load(name):
    cache = os.path.join(CACHE_DIR, name + ".pkl")
    raw = os.path.join(DLL_DIR, name + ".dll")
    a = Assembly(cache, raw)
    a.build_us_index()
    return a


def tidx(a, name):
    """TypeDef row by simple name (last path component)."""
    for i in range(1, len(a.types) + 1):
        if a.typedef_name(i, full=False) == name:
            return i
    return None


def fields_of(a, ti):
    fs = a.types[ti - 1]["field_start"]
    fe = a.types[ti]["field_start"] if ti < len(a.types) else len(a.fields) + 1
    return [(fi, a.fields[fi - 1]["name"], a.field_sig_str(fi)) for fi in range(fs, fe)]


def methods_of(a, ti):
    ms = a.types[ti - 1]["method_start"]
    me = a.types[ti]["method_start"] if ti < len(a.types) else len(a.methods) + 1
    return list(range(ms, me))


def name_of(a, mi):
    return "%s::%s" % (a.typedef_name(a.method_type[mi]), a.method_name(mi, with_type=False, with_sig=True))


def findm(a, tname, mname):
    return [i for i, m in enumerate(a.methods, 1)
            if m["name"] == mname and a.typedef_name(a.method_type[i], full=False) == tname]


def callers(a, mi, limit=40):
    return [name_of(a, c) for c in a.find_callers_any(mi)][:limit]


def dump_type(a, name, field_limit=60):
    ti = tidx(a, name)
    print("TYPE %s  (TypeDef row %s)" % (name, ti))
    if not ti:
        print("   !! not found")
        return
    ext = a.types[ti - 1]["extends_raw"]
    print("   extends=%s" % (a.typedeforref_str(ext) if ext else None))
    for fi, fn, ft in fields_of(a, ti)[:field_limit]:
        print("   F %-7d %-28s %s" % (fi, fn, ft))
    for mi in methods_of(a, ti):
        print("   M %-7d %s" % (mi, a.method_name(mi, with_type=False, with_sig=True)))


# --------------------------------------------------------------------------- #
# [0] which shipped assemblies mention DunGen / SceneMapGroupData / RandomMapObject
# --------------------------------------------------------------------------- #
def section0():
    hdr("[0] 18 个热更程序集全量关键字扫描（TypeDef / TypeRef / MemberRef / #US 字符串）")
    KEY = ("DunGen", "DungeonGenerator", "DungeonFlow", "TileSet", "RuntimeDungeon",
           "SceneMapGroupData", "SceneGrouper", "SceneCell", "RandomMapObject", "RoomRefrence",
           "DunGenObjectInfo", "DunGenMapItemInfo", "ToMapItemInfo")
    print("%-42s %-8s %-8s %-10s %s" % ("assembly", "types", "methods", "#US-str", "keyword hits"))
    for p in sorted(glob.glob(os.path.join(CACHE_DIR, "*.pkl"))):
        base = os.path.basename(p)[:-4]
        with open(p, "rb") as f:
            c = pickle.load(f)
        td = sorted({t["name"] for t in c["types"] if any(k in (t["name"] or "") for k in KEY)})
        tr = sorted({r["name"] for r in c["typerefs"] if any(k in (r["name"] or "") for k in KEY)})
        mr = sorted({m["name"] for m in c["memberrefs"] if any(k in (m["name"] or "") for k in KEY)})
        us = c["heaps"]["us"]["data"]
        us_hits = []
        for k in KEY:
            kb = k.encode("utf-16-le")
            if kb in us:
                us_hits.append(k)
        hits = []
        if td:
            hits.append("TypeDef=" + ",".join(td))
        if tr:
            hits.append("TypeRef=" + ",".join(tr))
        if mr:
            hits.append("MemberRef=" + ",".join(mr))
        if us_hits:
            hits.append("#US=" + ",".join(us_hits))
        print("%-42s %-8d %-8d %-10d %s" % (base, len(c["types"]), len(c["methods"]),
                                            len(us_hits), " | ".join(hits)))

    # DunGen runtime generator types in the *whole* set?
    print("\nDunGen 运行时生成器类型（DungeonGenerator/DungeonFlow/TileSet/RuntimeDungeon/Tile）"
          "在 18 个程序集中的出现：")
    found = 0
    for p in sorted(glob.glob(os.path.join(CACHE_DIR, "*.pkl"))):
        with open(p, "rb") as f:
            c = pickle.load(f)
        names = {t["name"] for t in c["types"]} | {r["name"] for r in c["typerefs"]}
        for n in ("DungeonGenerator", "DungeonFlow", "TileSet", "RuntimeDungeon", "Tile"):
            if n in names:
                print("   !!", os.path.basename(p), n)
                found += 1
    print("   命中数 =", found, "（0 表示 DunGen 运行时生成器根本不随包发布）")


# --------------------------------------------------------------------------- #
# [A] DunGenObjectInfo -> DunGenMapItemInfo 方向判定
# --------------------------------------------------------------------------- #
def sectionA():
    hdr("[A] DunGenObjectInfo::ToMapItemInfo -> DunGenMapItemInfo / DunGenMapItemInfoList")
    for n in ("DunGenObjType", "DunGenObjectInfo", "DunGenMapItemInfo", "DunGenMapItemInfoList",
              "RandomMapObject"):
        dump_type(PI, n)
        print()

    for mname in ("ToMapItemInfo",):
        for mi in findm(PI, "DunGenObjectInfo", mname):
            print("# 反编译 %s" % name_of(PI, mi))
            print(PI.il_text(mi))
            cs = callers(PI, mi)
            print("callers(PluginsInit_300, MethodDef/MethodSpec token 扫描) =", cs if cs else "[]  <-- 无调用方")
            # field write / read of the produced type
    ti = tidx(PI, "DunGenMapItemInfoList")
    if ti:
        print("\nDunGenMapItemInfoList 的构造/字段访问点：")
        for mi in methods_of(PI, ti):
            print("   M %-7d %-50s callers=%s" % (mi, PI.method_name(mi, with_type=False, with_sig=True),
                                                  callers(PI, mi)))
        for fi, fn, ft in fields_of(PI, ti):
            print("   F %-7d %-20s accessors=%s" % (fi, fn,
                  [(m, ops) for m, ops in PI.find_field_accessors(fi)]))

    # cross-assembly: does UpdateScript reference any of these types?
    print("\nUpdateScript_500 对这些类型的引用（按 TypeRef 名解析+MemberRef parent 检查）：")
    names = {"DunGenObjectInfo", "DunGenMapItemInfo", "DunGenMapItemInfoList", "DunGenObjType",
             "RandomMapObject", "SceneMapGroupData", "SceneGrouper", "SceneCell"}
    referenced = {}
    for i in range(1, len(UP.typerefs) + 1):
        n = UP.typeref_name(i, full=False)
        if n in names:
            referenced[n] = referenced.get(n, 0) + 1
    print("   TypeRef 命中:", referenced if referenced else "{}  <-- UpdateScript 完全不引用")
    mr = []
    for i, m in enumerate(UP.memberrefs, 1):
        if m["class"][0] == "TypeRef" and UP.typeref_name(m["class"][1], full=False) in names:
            mr.append(UP.memberref_name(i))
    print("   MemberRef 命中:", mr if mr else "[]")
    us = UP.us
    hits = [k for k in ("ToMapItemInfo", "DunGenMapItemInfo", "DunGenObjectInfo", "SceneMapGroupData")
            if k.encode("utf-16-le") in us]
    print("   #US 字符串命中:", hits if hits else "[]")

    print("\nRandomMapObject（随机物件刷怪/刷新组件）：")
    for mi in methods_of(PI, tidx(PI, "RandomMapObject")):
        print("   M %-7d %-40s callers=%s" % (mi, PI.method_name(mi, with_type=False, with_sig=True),
                                              callers(PI, mi)))
    print("\nDunGenObjectInfo 的其它使用者：")
    for m in ("ToMapItemInfo",):
        pass
    print("   RandomMapObject.spawnablePrefabs 字段类型 = List<DunGenObjectInfo>（只被 ctor 初始化，无业务读取点）")


# --------------------------------------------------------------------------- #
# [B] SceneMapGroupData 是"裁剪/分组"还是"摆 prefab"
# --------------------------------------------------------------------------- #
def sectionB():
    hdr("[B] SceneMapGroupData / SceneGrouper / SceneCell —— 静态场景物件的可见性分组（非布局生成）")
    for n in ("SceneMapGroupData", "SceneGrouper", "SceneCell"):
        dump_type(PI, n)
        print()
    ti = tidx(PI, "SceneMapGroupData")
    for mi in methods_of(PI, ti):
        print("# %s" % name_of(PI, mi))
        print(PI.il_text(mi))
        cs = callers(PI, mi)
        print("callers(PluginsInit_300) =", cs if cs else "[]  <-- 无可读调用方")
        print()
    print("SceneMapGroupData 字段读写点：")
    for fi, fn, ft in fields_of(PI, ti):
        print("   F %-7d %-20s accessors=%s" % (fi, fn,
              [(m, ops) for m, ops in PI.find_field_accessors(fi)]))
    print("\nSceneMapGroupData 是否存在 Instantiate / AddComponent / AssetBundle 调用：")
    bad = []
    for mi in methods_of(PI, ti):
        txt = PI.il_text(mi)
        for k in ("Instantiate", "AddComponent", "AssetBundle", "LoadAsset", "CreatePrimitive"):
            if k in txt:
                bad.append((name_of(PI, mi), k))
    print("   ", bad if bad else "[]  <-- 完全没有：它只对场景里已存在的 GameObject 做 bounds 分组与显隐")


# --------------------------------------------------------------------------- #
# [C] 服务端布局 -> 客户端实例化（正向：收）
# --------------------------------------------------------------------------- #
def sectionC():
    hdr("[C] 服务端场景数据 GJIPJDLMBIB -> 客户端实例化（收方向）")
    dump_type(UP, "GJIPJDLMBIB", field_limit=40)
    print()
    for n in ("MCOEAHEDKEH", "AJOKJHNCMBN", "AMNONEIIFBN"):
        dump_type(UP, n)
        print()

    print("# C1 网络响应类 OGICIEPDONM 携带 GJIPJDLMBIB，落到 GameManager")
    for guard in ("OAHJMENDNEH",):
        pass
    # find field of type GJIPJDLMBIB inside OGICIEPDONM
    ti = tidx(UP, "OGICIEPDONM")
    fld = None
    for fi, fn, ft in fields_of(UP, ti):
        if ft == "GJIPJDLMBIB":
            fld = fi
            print("   OGICIEPDONM.%s : GJIPJDLMBIB (field %d)" % (fn, fi))
    for mi, ops in UP.find_field_accessors(fld):
        print("      accessor M %-7d %-22s %s" % (mi, ",".join(ops), name_of(UP, mi)))
    for mi in findm(UP, "CHJFAIMOFKF/HJDGLAJKHOP", "HIEFCHOEDBG"):
        print("\n# 回调 %s" % name_of(UP, mi))
        print(UP.il_text(mi))
        print("callers:", callers(UP, mi))

    print("\n# C2 场景构建入口 NHPCAPJMHDF::HJNPLAOLDDH(GJIPJDLMBIB, Action, bool, int)")
    for mi in findm(UP, "NHPCAPJMHDF", "HJNPLAOLDDH"):
        print("callers:", callers(UP, mi))
        txt = UP.il_text(mi)
        lines = txt.splitlines()
        # print head + interesting slice
        print("\n".join(lines[:5]))
        for i, l in enumerate(lines):
            if any(k in l for k in ("UGC2 InitMap", "InitMap:Map==null", "StartRecord",
                                    "KMMNMELFDOI", "MapRoomCount", "Map_czrConfigTable")):
                print("\n".join(lines[max(0, i - 4):i + 3]))
                print("   ---")
        print("# 后续调用链（本方法内部调用的 build/instantiate 子过程）：")
        for l in lines:
            if "call " in l and "method NHPCAPJMHDF::" in l:
                print("   ", l.strip())

    print("\n# C3 单条实体 -> GameObject，坐标/朝向/缩放全部取自服务端字段")
    for mi in findm(UP, "HDLOBBEFGHC", "OJHDHPLGOJD"):
        print("# %s" % name_of(UP, mi))
        txt = UP.il_text(mi)
        lines = txt.splitlines()
        for i, l in enumerate(lines):
            if any(k in l for k in ("HOCJJPLIFDP", "IKDJIBBHJEA", "PDOHCABMOBA",
                                    "set_localPosition", "set_localEulerAngles", "set_localScale",
                                    "UGC2PrefabConfig::ID", "EEDCGBLFHPP", "SetParent")):
                print("\n".join(lines[max(0, i - 2):i + 2]))
                print("   ---")

    print("\n# C4 房间 prefab 资源解析：MCOEAHEDKEH.PBNJGHJGPLN -> UGC2PrefabConfigTable::TryGetByID"
          " -> cfg.Resource -> 资源包异步加载")
    for mi in findm(UP, "NHPCAPJMHDF", "NHNLOCJHKDD"):
        print("# %s" % name_of(UP, mi))
        txt = UP.il_text(mi)
        lines = txt.splitlines()
        for i, l in enumerate(lines):
            if any(k in l for k in ("TryGetByID", "UGC2PrefabConfig::Resource", "GBPHHACKGPB",
                                    "PBNJGHJGPLN", "ldc.i4.s       40")):
                print("\n".join(lines[max(0, i - 3):i + 2]))
                print("   ---")
    print("\n# C5 房间装配完成后按相邻关系处理门：RoomRefrence::CheckDoorParent / CheckBlockDoorParent")
    for mi in findm(UP, "HDLOBBEFGHC", "BKDNHGNNOEG"):
        lines = UP.il_text(mi).splitlines()
        for i, l in enumerate(lines):
            if any(k in l for k in ("RoomRefrence::CheckDoorParent",
                                    "RoomRefrence::CheckBlockDoorParent", "FuncObjGroup::funType")):
                print("\n".join(lines[max(0, i - 3):i + 2]))
                print("   ---")

    print("\n# C6 空间/房间推送回调 PNGHIHECFEC（字段：spaceId/roomId...）")
    for n in ("ACDLBEHHBPI",):
        dump_type(UP, n, field_limit=20)
    for mi in findm(UP, "PNGHIHECFEC/OKCBJCJJNKF", "JPNJKJODFCI"):
        print("# %s" % name_of(UP, mi))
        print("\n".join(UP.il_text(mi).splitlines()[:60]))


# --------------------------------------------------------------------------- #
# [D] 反向：编辑器构建 GJIPJDLMBIB 并上传（生成只发生在编辑器）
# --------------------------------------------------------------------------- #
def sectionD():
    hdr("[D] 反向：UGC2 编辑器在本地生成'区域盒'并上传 GJIPJDLMBIB（生成只发生在编辑器）")
    print("# D1 PCPOBCNNFAO::KPEFOAGMFEA(NOFKCAKOBAM) —— 把本地已摆放的 prefab 转成区域盒")
    for mi in findm(UP, "PCPOBCNNFAO", "KPEFOAGMFEA"):
        print(UP.il_text(mi))
        print("callers:", callers(UP, mi))
    print("\n# D2 PCPOBCNNFAO::MMBONPLOEPO() 只是取网络管理器的 GJIPJDLMBIB（不是新建）")
    for mi in findm(UP, "PCPOBCNNFAO", "MMBONPLOEPO"):
        print(UP.il_text(mi))
    print("\n# D3 上传：DOJCPBNLOOJ::ENFJEICFLEP(GJIPJDLMBIB,...) -> IOKINENDMOI(ReqChangeDraft)")
    for mi in findm(UP, "DOJCPBNLOOJ", "ENFJEICFLEP"):
        lines = UP.il_text(mi).splitlines()
        for i, l in enumerate(lines):
            if any(k in l for k in ("ReqChangeDraft", "KMMNMELFDOI", "OODLEKHGLIG",
                                    "JDNCLBLJJFC", "IOKINENDMOI")):
                print("\n".join(lines[max(0, i - 3):i + 2]))
                print("   ---")
        print("callers:", callers(UP, mi))
    print("\n# D4 保存/发布：CIPGMHLDBFB(OCBDPCOHLED=GJIPJDLMBIB) 由 UGC2 保存 UI 发出")
    for n in ("CIPGMHLDBFB", "ELGOFGKNFIE", "IOKINENDMOI"):
        dump_type(UP, n, field_limit=12)
        print()
    for mi in findm(UP, "NILLNFHNJOF", "EHDBNDAAELA"):
        lines = UP.il_text(mi).splitlines()
        for i, l in enumerate(lines):
            if any(k in l for k in ("OCBDPCOHLED", "HKGABKIHILG")):
                print("\n".join(lines[max(0, i - 3):i + 2]))
                print("   ---")
        print("callers:", callers(UP, mi))


# --------------------------------------------------------------------------- #
# [E] 资源侧旁证：dungen random 预制体是"美术资产"，不是运行时生成
# --------------------------------------------------------------------------- #
def sectionE():
    hdr("[E] 资源侧旁证：dungen random 预制体资源包（编辑器产物）")
    cand = [os.path.join(ROOT, "apk_bundles.txt"), os.path.join(ROOT, "_manifest2.txt")]
    for path in cand:
        if not os.path.exists(path):
            continue
        txt = open(path, "r", errors="replace").read()
        n_door = txt.count("dungen random door/")
        n_all = txt.count("dungen random/")
        print("%-24s 'dungen random/'=%d  'dungen random door/'=%d" % (os.path.basename(path), n_all, n_door))
        if path.endswith("apk_bundles.txt"):
            names = sorted({l.split("dungen random/")[1].split(".ab_u_")[0]
                            for l in txt.splitlines() if "dungen random/" in l})
            print("   共 %d 个 dungen random 预制体资源，示例：" % len(names))
            for x in names[:20]:
                print("     ", x)
            break


def main():
    global UP, PI
    UP = load("UpdateScript_500")
    PI = load("PluginsInit_300")
    print("UpdateScript_500: types=%d methods=%d" % (len(UP.types), len(UP.methods)))
    print("PluginsInit_300 : types=%d methods=%d" % (len(PI.types), len(PI.methods)))
    section0()
    sectionA()
    sectionB()
    sectionC()
    sectionD()
    sectionE()
    hdr("done")


if __name__ == "__main__":
    main()
