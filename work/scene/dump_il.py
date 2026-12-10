#!/usr/bin/env python
"""
dump_il.py -- print the IL of one method (or all methods of a type) from the
HybridCLR hot-update assemblies, resolving TypeDef entries by simple name.

Examples:
    .venv/bin/python work/scene/dump_il.py PluginsInit_300 DunGenObjectInfo ToMapItemInfo
    .venv/bin/python work/scene/dump_il.py PluginsInit_300 SceneMapGroupData
    .venv/bin/python work/scene/dump_il.py UpdateScript_500 HDLOBBEFGHC OJHDHPLGOJD
    .venv/bin/python work/scene/dump_il.py UpdateScript_500 NHPCAPJMHDF HJNPLAOLDDH --callers

Read-only: uses work/dll/cache/*.pkl produced by work/dll/build_cache.py.
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "work", "dll"))
from dlib import Assembly  # noqa: E402

CACHE = os.path.join(ROOT, "work", "dll", "cache")
DLL = os.path.join(ROOT, "apk_extract", "dlls")


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 1
    asm, tname = argv[1], argv[2]
    mname = argv[3] if len(argv) > 3 and not argv[3].startswith("--") else None
    want_callers = "--callers" in argv
    a = Assembly(os.path.join(CACHE, asm + ".pkl"), os.path.join(DLL, asm + ".dll"))
    ti = None
    for i in range(1, len(a.types) + 1):
        if a.typedef_name(i, full=False) == tname:
            ti = i
            break
    if ti is None:
        print("TypeDef %r not found in %s" % (tname, asm))
        return 2
    fs = a.types[ti - 1]["field_start"]
    fe = a.types[ti]["field_start"] if ti < len(a.types) else len(a.fields) + 1
    print("TYPE %s (row %d)" % (a.typedef_name(ti), ti))
    for fi in range(fs, fe):
        print("   F %-7d %-30s %s" % (fi, a.fields[fi - 1]["name"], a.field_sig_str(fi)))
    ms = a.types[ti - 1]["method_start"]
    me = a.types[ti]["method_start"] if ti < len(a.types) else len(a.methods) + 1
    for mi in range(ms, me):
        if mname and a.methods[mi - 1]["name"] != mname:
            continue
        print("\n# %s" % a.method_name(mi, with_sig=True))
        print(a.il_text(mi))
        if want_callers:
            cs = a.find_callers_any(mi)
            print("callers = %s" % ([a.method_name(c, with_sig=True) for c in cs] or "[]"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
