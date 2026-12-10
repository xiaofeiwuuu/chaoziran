#!/usr/bin/env python
"""
dump_type.py -- dump a type (fields+methods), or disassemble one method, from a cached assembly.

Usage:
  .venv/bin/python work/dll/dump_type.py <cache.pkl> <raw.dll> type <TypeName> [--full]
  .venv/bin/python work/dll/dump_type.py <cache.pkl> <raw.dll> method <TypeName::MethodName>
  .venv/bin/python work/dll/dump_type.py <cache.pkl> <raw.dll> search <substr>
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dlib import Assembly


def type_range(a, tidx):
    t = a.types[tidx - 1]
    fs = t["field_start"] or 1
    ms = t["method_start"] or 1
    fe = a.types[tidx]["field_start"] if tidx < len(a.types) else len(a.fields) + 1
    me = a.types[tidx]["method_start"] if tidx < len(a.types) else len(a.methods) + 1
    return fs, fe, ms, me


def dump_type(a, name):
    found = [i for i, t in enumerate(a.types, start=1) if t["name"] == name
             or a.typedef_name(i) == name]
    if not found:
        found = [i for i, t in enumerate(a.types, start=1) if name in (t["name"] or "")]
    for i in found:
        t = a.types[i - 1]
        ext = a.typedeforref_str(t["extends_raw"]) if t["extends_raw"] else None
        print("=" * 100)
        print("TypeDef %d  %s   extends=%s  flags=%#x" % (i, a.typedef_name(i), ext, t["flags"]))
        fs, fe, ms, me = type_range(a, i)
        print("--- fields (%d) ---" % (fe - fs))
        for fi in range(fs, fe):
            print("  F %-6d %-30s %s" % (fi, a.fields[fi - 1]["name"], a.field_sig_str(fi)))
        print("--- methods (%d) ---" % (me - ms))
        for m in range(ms, me):
            print("  M %-6d %s" % (m, a.method_name(m, with_type=False, with_sig=True)))
    return found


def dump_method(a, spec):
    if "::" in spec:
        tn, mn = spec.split("::", 1)
        cands = [i for i in range(1, len(a.methods) + 1)
                 if a.methods[i - 1]["name"] == mn and a.typedef_name(a.method_type[i]) == tn]
    else:
        cands = [i for i in range(1, len(a.methods) + 1) if a.methods[i - 1]["name"] == spec]
    if not cands:
        print("method not found:", spec)
        return
    for mi in cands:
        print("#" * 100)
        print(a.il_text(mi))


def search(a, sub):
    for i, t in enumerate(a.types, start=1):
        full = a.typedef_name(i)
        if sub.lower() in full.lower():
            print("TD %-6d %s" % (i, full))


if __name__ == "__main__":
    cache, raw, mode = sys.argv[1], sys.argv[2], sys.argv[3]
    a = Assembly(cache, raw)
    if mode == "type":
        dump_type(a, sys.argv[4])
    elif mode == "method":
        dump_method(a, sys.argv[4])
    elif mode == "search":
        search(a, sys.argv[4])
