#!/usr/bin/env python
"""
analyze_map_data.py -- reproduce every piece of evidence used in REPORT.md.

Prereq:
    .venv/bin/python work/dll/build_cache.py apk_extract/dlls/UpdateScript_500.dll work/dll/cache/UpdateScript_500.pkl

Run:
    .venv/bin/python work/dll/analyze_map_data.py > work/dll/evidence.txt

Sections:
  [A] fixRandomIndex: who prints it, where the value comes from
  [B] SetGameMapData / mapData: setting side & call chain
  [C] protocol layer: cmd enum values, client send table, wire-message classes
  [D] map-item / scene-data payloads pushed from the server
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dlib import Assembly, parse_coded, TDOR

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CACHE = os.path.join(ROOT, "work/dll/cache/UpdateScript_500.pkl")
RAW = os.path.join(ROOT, "apk_extract/dlls/UpdateScript_500.dll")

a = Assembly(CACHE, RAW)
a.build_us_index()
a.build_body_index()

CODEC = {"FNMFCIKDGIO", "HDHCHLPBICC", "GKDEKMCHECF", "GBFMGNHMGFK"}  # Unmarshal/Size/MarshalTo/Clear
SCENE_CMD_ENUM = "JJHDEAHPLBN"


def hdr(t):
    print("\n" + "=" * 100)
    print(t)
    print("=" * 100)


def tidx_of(name):
    for i, t in enumerate(a.types, start=1):
        if t["name"] == name or a.typedef_name(i) == name:
            return i
    return None


def type_fields(ti):
    fs = a.types[ti - 1]["field_start"]
    fe = a.types[ti]["field_start"] if ti < len(a.types) else len(a.fields) + 1
    return [(fi, a.fields[fi - 1]["name"], a.field_sig_str(fi)) for fi in range(fs, fe)]


def dump(f, ti):
    t = a.types[ti - 1]
    print("TypeDef %d %s  extends=%s" % (ti, a.typedef_name(ti),
          a.typedeforref_str(t["extends_raw"]) if t["extends_raw"] else None))
    for fi, fn, ft in type_fields(ti):
        f.write("   F %-6d %-26s %s\n" % (fi, fn, ft))


# --------------------------------------------------------------------------- #
# [A] fixRandomIndex
# --------------------------------------------------------------------------- #
hdr("[A] fixRandomIndex")
refs = a.find_string_refs(["fixRandomIndex"])
for r in refs:
    print("string %r  used by method %s" % (r["string"], a.method_name(r["method_idx"], with_sig=True)))
print(a.il_text(refs[0]["method_idx"]))
a = a if False else a  # noqa

# where does CHJFAIMOFKF.OEEPMBKNLBJ come from?
oee = [i for i, f in enumerate(a.fields, start=1) if f["name"] == "OEEPMBKNLBJ"][0]
print("\nfield OEEPMBKNLBJ: idx=%d decl=%s sig=%s" % (oee, a.typedef_name(a.field_type[oee]), a.field_sig_str(oee)))
for mi, ops in a.find_field_accessors(oee):
    print("   %-6d %-24s %s in %s" % (mi, a.methods[mi - 1]["name"], ops, a.typedef_name(a.method_type[mi])))
    if "stfld" in ops:
        insns, _ = a.disasm(mi)
        tok = 0x04000000 | oee
        for k, ins in enumerate(insns):
            o = ins.operand
            if o is not None and hasattr(o, "value") and o.value == tok:
                print("      context:")
                for j in range(max(0, k - 6), min(len(insns), k + 3)):
                    print("        IL_%04x: %-14s %s" % (insns[j].offset, insns[j].opcode.name,
                                                         a.operand_str(insns[j])))
                break

# --------------------------------------------------------------------------- #
# [B] SetGameMapData / mapData
# --------------------------------------------------------------------------- #
hdr("[B] SetGameMapData / mapData")
for r in a.find_string_refs(["SetGameMapData"]):
    print("string %r -> %s" % (r["string"], a.method_name(r["method_idx"], with_sig=True)))
    print(a.il_text(r["method_idx"]))
for r in a.find_string_refs(["pType:", "curCreationId"]):
    print("string %r -> %s" % (r["string"], a.method_name(r["method_idx"], with_sig=True)))
print("\nfields literally named mapData:")
for i, f in enumerate(a.fields, start=1):
    if f["name"] == "mapData":
        print("   F %-6d %-20s %-20s in %s" % (i, f["name"], a.field_sig_str(i), a.typedef_name(a.field_type[i])))

# space/scene data setter
hdr("[B2] space data GJIPJDLMBIB setter / callers")
fnd = [i for i, m in enumerate(a.methods, start=1)
       if m["name"] == "FNDFEPMLBPI" and a.typedef_name(a.method_type[i]) == "CHJFAIMOFKF"][0]
print(a.il_text(fnd))
for c in a.find_callers_any(fnd):
    print("   caller M %-6d %-60s in %s" % (c, a.method_name(c, with_sig=False), a.typedef_name(a.method_type[c])))
gj = tidx_of("GJIPJDLMBIB")
print("\nGJIPJDLMBIB (space/scene data received from server, %d fields):" % len(type_fields(gj)))
for fi, fn, ft in type_fields(gj):
    print("   F %-6d %-26s %s" % (fi, fn, ft))

# --------------------------------------------------------------------------- #
# [C] protocol layer
# --------------------------------------------------------------------------- #
hdr("[C] protocol cmd enum %s and client->server send table" % SCENE_CMD_ENUM)
ce = tidx_of(SCENE_CMD_ENUM)
members = dict(a.enum_members(ce))
for k in ("Scene", "RefreshScene", "UpdateSceneObjs", "SpaceSceneSync", "ClimbingSceneSync",
          "ClimbingUI", "ClimbingMove", "ClimbingBuy", "ClimbingPhysics", "ClimbingNotice",
          "ClimbingNewbieGuide", "GetEndlessMapInfo", "SceneSync", "SpaceMapFeature"):
    print("   %-22s = %s" % (k, members.get(k)))

# find send callers of LMEPAJFFGAD::IJPDFOFBAJG(OPFMNFJIBBN, JJHDEAHPLBN, AFEELLJCBIH)
send = [i for i, m in enumerate(a.methods, start=1)
        if m["name"] == "IJPDFOFBAJG" and a.typedef_name(a.method_type[i]) == "LMEPAJFFGAD"][0]
send_tok = 0x06000000 | send
rev = {}
for n, v in members.items():
    if v is not None:
        rev.setdefault(v, n)
sites = []
for c in a.find_callers(send):
    insns, _ = a.disasm(c)
    for k, ins in enumerate(insns):
        o = ins.operand
        if o is not None and hasattr(o, "value") and o.value == send_tok:
            ints = []
            for t in range(k - 1, max(-1, k - 9), -1):
                nm = insns[t].opcode.name
                if nm.startswith("ldc.i4"):
                    v = insns[t].operand
                    if v is None:
                        suf = nm.split(".")[-1]
                        v = -1 if suf == "m1" else (int(suf) if suf.isdigit() else None)
                    if v is not None:
                        ints.append(v)
            ints.reverse()
            sites.append((c, ints[0] if len(ints) >= 2 else None, ints[1] if len(ints) >= 2 else None))
print("\nclient->server send sites: %d  (channel, cmd)" % len(sites))
from collections import Counter
for v, n in sorted(Counter(cmd for _, _, cmd in sites).items(), key=lambda x: (x[0] is None, x[0])):
    print("   cmd %-5s %-30s %d" % (v, rev.get(v, "?"), n))
print("\nsend sites for cmd 3/120/111/850/841:")
for c, ch, cmd in sites:
    if cmd in (3, 120, 111, 850, 841):
        print("   ch=%-3s cmd=%-5s %-22s %s::%s" % (ch, cmd, rev.get(cmd, "?"),
                                                   a.typedef_name(a.method_type[c]), a.methods[c - 1]["name"]))

# wire message classes
bytype = {}
for i, m in enumerate(a.methods, start=1):
    if (m["name"] or "") in CODEC:
        bytype.setdefault(a.method_type[i], set()).add(m["name"])
msg_types = sorted([t for t, s in bytype.items() if s == CODEC])
print("\nwire-message classes (MarshalTo/Unmarshal/Size/Clear all present): %d" % len(msg_types))
json.dump(msg_types, open(os.path.join(ROOT, "work/dll/cache/msgtypes.json"), "w"))

# --------------------------------------------------------------------------- #
# [D] map item / scene object payloads pushed by the server
# --------------------------------------------------------------------------- #
hdr("[D] server-pushed map item / scene payloads")
# MapItem push
for needle in ("[MapItem] 收到地图道具推送", "[MapItem] 新建实体", "[ClimbingMap]"):
    for r in a.find_string_refs([needle]):
        mi = r["method_idx"]
        print("\nstring %r -> %s" % (needle, a.method_name(mi, with_sig=True)))
        print("\n".join(a.il_text(mi).splitlines()[:60]))

# handlers for map item messages
for msg in ("PICEAFBKICC", "LIBGBDELKHA"):
    print("\nhandlers taking %s:" % msg)
    for i, m in enumerate(a.methods, start=1):
        try:
            ret, args, g, cc = a.method_sig_parts(m["sig_off"])
        except Exception:
            continue
        if ret == "void" and len(args) == 2 and args[0] == msg:
            print("   M %-6d %-20s in %s" % (i, m["name"], a.typedef_name(a.method_type[i])))
for msg in ("PICEAFBKICC", "LIBGBDELKHA", "ALGJAAOLALO", "AJOKJHNCMBN", "AMNONEIIFBN"):
    ti = tidx_of(msg)
    if ti:
        print("\nwire class %s:" % msg)
        for fi, fn, ft in type_fields(ti):
            print("   F %-6d %-26s %s" % (fi, fn, ft))

hdr("done")
