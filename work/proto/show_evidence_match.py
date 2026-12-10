#!/usr/bin/env python
"""
show_evidence_match.py -- print the IL snippets cited by work/proto/REPORT_match.md

    .venv/bin/python work/proto/show_evidence_match.py > work/proto/evidence_match.txt

Read-only reuse of work/dll/cache/*.pkl.
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "work", "dll"))
from dlib import Assembly  # noqa: E402

UP = Assembly(os.path.join(ROOT, "work/dll/cache/UpdateScript_500.pkl"),
              os.path.join(ROOT, "apk_extract/dlls/UpdateScript_500.dll"))
ZIP = Assembly(os.path.join(ROOT, "work/dll/cache/PluginsZip_100.pkl"),
               os.path.join(ROOT, "apk_extract/dlls/PluginsZip_100.dll"))


def hdr(t):
    print("\n" + "=" * 100)
    print(t)
    print("=" * 100)


def tidx(a, n):
    for i in range(1, len(a.types) + 1):
        if a.typedef_name(i, full=False) == n:
            return i
    return None


def methods_of(a, ti):
    ms = a.types[ti - 1]["method_start"]
    me = a.types[ti]["method_start"] if ti < len(a.types) else len(a.methods) + 1
    return range(ms, me)


def find(a, tname, mname, args=None):
    ti = tidx(a, tname)
    out = []
    for mi in methods_of(a, ti):
        if a.methods[mi - 1]["name"] != mname:
            continue
        if args is not None:
            try:
                ret, ar, g, cc = a.method_sig_parts(a.methods[mi - 1]["sig_off"])
            except Exception:
                continue
            if ar != args:
                continue
        out.append(mi)
    return out


def show(a, tname, mname, args=None, limit=None, lines=None):
    for mi in find(a, tname, mname, args):
        print("# %s::%s" % (a.typedef_name(a.method_type[mi]),
                            a.method_name(mi, with_type=False, with_sig=True)))
        txt = a.il_text(mi).splitlines()
        if lines:
            txt = [txt[i] for i in lines if i < len(txt)]
        if limit:
            txt = txt[:limit]
        print("\n".join(txt))
        print()


def show_fields(a, tname):
    ti = tidx(a, tname)
    print("TYPE %s (TypeDef %s)" % (tname, ti))
    fs = a.types[ti - 1]["field_start"]
    fe = a.types[ti]["field_start"] if ti < len(a.types) else len(a.fields) + 1
    for f in range(fs, fe):
        print("   F %-7d %-24s %s" % (f, a.fields[f - 1]["name"], a.field_sig_str(f)))


hdr("[A] transport frame: first 4 bytes = ushort BE channel | ushort BE cmd")
for t in ("LDDLCDLHKGN", "ANINJLKEGBI", "JNDMOBJABEI"):
    show(UP, t, "BDBKBDADEBP", limit=40)

hdr("[B] cmd enum: 852 = UGCScene (JJHDEAHPLBN)")
ti = tidx(UP, "JJHDEAHPLBN")
print("enum members:", [(k, v) for k, v in UP.enum_members(ti)
                        if v in (111, 120, 850, 851, 852, 853, 858)])
print("\n# 852 is compared right after (channel==3):")
show(UP, "LDDLCDLHKGN", "BDBKBDADEBP", limit=30)

hdr("[C] message classes of cmd 852")
for t in ("JNEHOJNBJPA", "LNBBKEHAEEE", "JJHEEKENPFD"):
    show_fields(UP, t)
    print()
show(UP, "JNEHOJNBJPA", "FNMFCIKDGIO", args=["byte[]", "int", "int"], limit=60)
show(UP, "LNBBKEHAEEE", "FNMFCIKDGIO", args=["byte[]", "int", "int"], limit=40)

hdr("[D] enums: entity kind (JGFHGHBCKEM) and attribute id (LOCNFMJMODF)")
for e in ("JGFHGHBCKEM", "LOCNFMJMODF"):
    ti = tidx(UP, e)
    ms = UP.enum_members(ti)
    print("%s (%d members, first 40):" % (e, len(ms)))
    print("   ", ms[:40])
    print("   ... Position/Rotation/Scale/UGC2PrefabId:",
          [(k, v) for k, v in ms if k in ("Position", "Rotation", "Scale", "UGC2PrefabId",
                                          "ObjValue", "HP", "GameStatus")])
    print()

hdr("[E] handler: NHPCAPJMHDF::DIGHDLJKJOB(LNBBKEHAEEE) dispatches by entity kind")
show(UP, "HDIHAJCKBAJ", "GDNKAJHELHF", limit=40)
show(UP, "NHPCAPJMHDF", "DIGHDLJKJOB", limit=110)

hdr("[F] coordinate conversion: Position attr long[] / scale (1000) -> Vector3 meters")
show(UP, "HDLOBBEFGHC", "DPEHLJNLJOO", limit=40)
print("# debug-string formatter: value * 1.0f / JJHEEKENPFD.LDIPJIKLJFH (scale)")
show(UP, "DOOCDNGIFJB", "BICLJPNJFDP", limit=45)

hdr("[G] id semantics: tag1 = runtime entity id, tag2 = layout entity id (MCOEAHEDKEH)")
show(UP, "HDLOBBEFGHC", "MNEMELODPHL", limit=20)
show(UP, "HDLOBBEFGHC", "IMPMAOGFOLI", limit=20)
print("# NHPCAPJMHDF.EDDFBKJFHHE(uint) -> MCOEAHEDKEH (dictionary keyed by MCOEAHEDKEH.GBKPIAPPCME)")
show(UP, "NHPCAPJMHDF", "EDDFBKJFHHE", limit=20)

hdr("[H] where the layout really comes from: RPC(module=22,cmd=16) + ZIP(GJIPJDLMBIB)")
show(UP, "DOJCPBNLOOJ", "KANFPEHMGMJ", limit=60)
show(UP, "INFBPBDBHMH", "DCJBLIPCIIL", limit=20)
show(UP, "DOJCPBNLOOJ/FDFDEDJFHJN", "ONLKFBGJAJD", limit=80)
show(UP, "FBJOEFHOEAH", "JILKKNDIDFB", limit=25)
print("# ZipHelper::UnZipBytes(byte[]) uses System.IO.Compression.ZipArchive (ZIP, PK\\x03\\x04)")
for mi in find(ZIP, "ZipHelper", "UnZipBytes", ["byte[]"]):
    print("# ZipHelper::UnZipBytes(byte[])")
    print("\n".join(ZIP.il_text(mi).splitlines()[:24]))
