#!/usr/bin/env python
"""
build_cache.py -- parse a .NET assembly (dnfile) ONCE and dump a compact pickle cache
                   containing raw metadata heaps + table rows + PE section map.

Why: dnfile takes ~35-40s to fully parse the 30MB UpdateScript_500.dll. Analysis
scripts then reload a small pickle in <1s and do byte-level IL token scans.

Usage:
    .venv/bin/python work/dll/build_cache.py apk_extract/dlls/UpdateScript_500.dll work/dll/cache/UpdateScript_500.pkl
"""
import os
import pickle
import struct
import sys
import time


def parse_coded(raw, tag_bits, table_names, row_counts):
    """decode a coded index raw int -> (table_name, 1-based row index) or None"""
    if raw == 0:
        return None
    tag = raw & ((1 << tag_bits) - 1)
    idx = raw >> tag_bits
    if tag >= len(table_names) or idx == 0:
        return None
    return table_names[tag], idx


def blob_at(heap, off):
    """read a compressed-length blob from the raw #Blob heap bytes"""
    if off is None or off >= len(heap):
        return b""
    b0 = heap[off]
    if b0 & 0x80 == 0:
        length, start = b0, off + 1
    elif b0 & 0xC0 == 0x80:
        length, start = ((b0 & 0x3F) << 8) | heap[off + 1], off + 2
    else:
        length = ((b0 & 0x1F) << 24) | (heap[off + 1] << 16) | (heap[off + 2] << 8) | heap[off + 3]
        start = off + 4
    return heap[start:start + length]


def build(path, out_path):
    import dnfile

    t0 = time.time()
    pe = dnfile.dnPE(path)
    print("[+] dnfile load: %.1fs" % (time.time() - t0), flush=True)

    secs = []
    for s in pe.sections:
        name = s.Name.rstrip(b"\x00").decode("ascii", "replace") if isinstance(s.Name, bytes) else str(s.Name)
        secs.append((name, s.VirtualAddress, s.Misc_VirtualSize, s.PointerToRawData, s.SizeOfRawData))
    print("[+] sections:", [(n, hex(va)) for n, va, vs, rp, rs in secs], flush=True)

    # --- raw heaps -------------------------------------------------------
    heaps = {}
    for key, attr in (("us", "user_strings"), ("strings", "strings"), ("blob", "blobs")):
        h = getattr(pe.net, attr, None)
        if h is None:
            print("[-] heap %s missing (attr %s)" % (key, attr), flush=True)
            heaps[key] = {"data": b"", "rva": 0, "file_offset": 0}
            continue
        heaps[key] = {
            "data": h.get_data_at_offset(0, h.sizeof()),
            "rva": h.rva,
            "file_offset": h.get_file_offset(),
        }
        print("[+] heap %s: %d bytes @ rva %#x / off %#x"
              % (key, h.sizeof(), h.rva, h.get_file_offset()), flush=True)

    md = pe.net.mdtables

    def T(n):
        return getattr(md, n, None)
    rowcnt = {}
    for nm in ("TypeDef", "TypeRef", "TypeSpec", "Field", "MethodDef", "MemberRef",
               "AssemblyRef", "MethodSpec", "ModuleRef", "Param", "NestedClass",
               "FieldRva", "Constant", "InterfaceImpl", "Property"):
        t = T(nm)
        rowcnt[nm] = len(t) if t is not None else 0
    print("[+] row counts:", rowcnt, flush=True)

    TDOR = ("TypeDef", "TypeRef", "TypeSpec")            # TypeDefOrRef : 2 bits
    MRP = ("TypeDef", "TypeRef", "ModuleRef", "MethodDef", "TypeSpec")  # MemberRefParent : 3 bits
    RS = ("Module", "ModuleRef", "AssemblyRef", "TypeRef")              # ResolutionScope : 2 bits

    # --- TypeDef ---------------------------------------------------------
    types = []
    for i, r in enumerate(T("TypeDef") or []):
        st = r.struct
        ext = getattr(st, "Extends_CodedIndex", None)
        ext_d = parse_coded(ext, 2, TDOR, rowcnt) if ext is not None else None
        types.append({
            "idx": i + 1,
            "name": str(r.TypeName),
            "ns": str(r.TypeNamespace),
            "flags": int(getattr(st, "Flags", 0) or 0),
            "extends_raw": ext,
            "extends": ext_d,
            "field_start": getattr(st, "FieldList_Index", None),
            "method_start": getattr(st, "MethodList_Index", None),
        })
        if (i + 1) % 5000 == 0:
            print("    ..typedef %d" % (i + 1), flush=True)

    # --- Field -----------------------------------------------------------
    fields = []
    for i, r in enumerate(T("Field") or []):
        st = r.struct
        fields.append({
            "idx": i + 1,
            "name": str(r.Name),
            "sig_off": getattr(st, "Signature_BlobIndex", None),
            "flags": int(getattr(st, "Flags", 0) or 0),
        })

    # --- MethodDef -------------------------------------------------------
    methods = []
    for i, r in enumerate(T("MethodDef") or []):
        st = r.struct
        methods.append({
            "idx": i + 1,
            "rva": r.Rva,
            "name": str(r.Name),
            "sig_off": getattr(st, "Signature_BlobIndex", None),
            "flags": int(getattr(st, "Flags", 0) or 0),
            "impl": int(getattr(st, "ImplFlags", 0) or 0),
            "param_start": getattr(st, "ParamList_Index", None),
        })
        if (i + 1) % 20000 == 0:
            print("    ..method %d" % (i + 1), flush=True)

    # --- TypeRef / MemberRef / AssemblyRef / MethodSpec ------------------
    typerefs = []
    for i, r in enumerate(T("TypeRef") or [] or []):
        st = r.struct
        rs = getattr(st, "ResolutionScope_CodedIndex", None)
        d = parse_coded(rs, 2, RS, rowcnt) if rs is not None else None
        typerefs.append({"idx": i + 1, "name": str(r.TypeName), "ns": str(r.TypeNamespace),
                         "scope_raw": rs, "scope": d})

    memberrefs = []
    for i, r in enumerate(T("MemberRef") or [] or []):
        st = r.struct
        cls = getattr(st, "Class_CodedIndex", None)
        memberrefs.append({"idx": i + 1, "name": str(r.Name),
                           "class_raw": cls,
                           "class": parse_coded(cls, 3, MRP, rowcnt) if cls is not None else None,
                           "sig_off": getattr(st, "Signature_BlobIndex", None)})

    asmrefs = []
    for i, r in enumerate(T("AssemblyRef") or [] or []):
        asmrefs.append({"idx": i + 1, "name": str(r.Name), "major": getattr(r.struct, "MajorVersion", 0)})

    methodspec = []
    for i, r in enumerate(T("MethodSpec") or [] or []):
        st = r.struct
        methodspec.append({"idx": i + 1,
                           "method_raw": getattr(st, "Method_CodedIndex", None),
                           "inst_off": getattr(st, "Instantiation_BlobIndex", None)})

    typespec = []
    for i, r in enumerate(T("TypeSpec") or [] or []):
        typespec.append({"idx": i + 1, "sig_off": getattr(r.struct, "Signature_BlobIndex", None)})

    params = []
    for i, r in enumerate(T("Param") or [] or []):
        st = r.struct
        seq = getattr(st, "Sequence", None)
        params.append({"idx": i + 1, "name": str(r.Name), "seq": seq,
                       "flags": int(getattr(st, "Flags", 0) or 0)})

    fieldrva = []
    frt = T("FieldRva")
    for i, r in enumerate(frt or []):
        st = r.struct
        fieldrva.append({"idx": i + 1, "rva": int(getattr(st, "Rva", 0) or 0),
                         "field": int(getattr(st, "Field_Index", 0) or 0)})

    constants = []
    ct = T("Constant")
    for i, r in enumerate(ct or []):
        st = r.struct
        constants.append({"idx": i + 1,
                          "type": int(getattr(st, "Type", 0) or 0),
                          "parent_raw": int(getattr(st, "Parent_CodedIndex", 0) or 0),
                          "value_off": int(getattr(st, "Value_BlobIndex", 0) or 0)})
    print("[+] Constant rows:", len(constants), flush=True)

    nested = []
    for i, r in enumerate(T("NestedClass") or [] or []):
        st = r.struct
        nested.append({"nested": getattr(st, "NestedClass_Index", None),
                       "enclosing": getattr(st, "EnclosingClass_Index", None)})

    cache = {
        "path": os.path.abspath(path),
        "sections": secs,
        "heaps": heaps,
        "rowcnt": rowcnt,
        "types": types,
        "fields": fields,
        "methods": methods,
        "typerefs": typerefs,
        "memberrefs": memberrefs,
        "asmrefs": asmrefs,
        "methodspec": methodspec,
        "typespec": typespec,
        "params": params,
        "nested": nested,
        "fieldrva": fieldrva,
        "constants": constants,
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as f:
        pickle.dump(cache, f, protocol=4)
    print("[+] wrote %s (%.1f MB) in %.1fs total"
          % (out_path, os.path.getsize(out_path) / 1e6, time.time() - t0), flush=True)


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "work/dll/cache/asm.pkl")
