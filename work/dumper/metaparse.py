#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
metaparse.py -- minimal IL2CPP global-metadata.dat (metadata version 31) parser
with FairGuard/AceSafe partial-XOR repair.

Background (verified empirically, see REPORT.md):
  * The protected file keeps the real header in place, but:
      - words 0..63 of the header are XOR-ed with the 32-bit constant 0x66666666
        (every 4-byte word, little endian);
      - word 0 (magic) and word 1 (version) were additionally overwritten by the
        protector (they do not XOR back to FAB11BAF / 31, so we patch them).
  * The body is NOT fully plaintext: the protector XORs *selected 4 KiB pages*
    with the same 0x66666666 constant.  We detect those pages structurally and
    undo them.
  * A few pages are strongly encrypted (SHA/AES-like, entropy ~7.96); they are
    not recoverable by XOR and are reported, not repaired.

Usage:
    python3 metaparse.py <global-metadata.dat> [--outdir work/dumper]
    python3 metaparse.py work/lead/global-metadata.dec.dat --outdir work/dumper

Outputs (in --outdir):
    types.txt        namespace.typeName, one per line (all typeDefinitions)
    images.txt       AOT assembly image names + type ranges
    sections.txt     parsed header section table
    repair_log.txt   XOR page map statistics
    meta_stats.json  machine readable summary

Self-contained: only python stdlib.
"""
from __future__ import annotations
import argparse
import codecs
import json
import math
import os
import struct
import sys
from collections import Counter

PAGE = 0x1000
XOR_KEY = 0x66666666
KEY_BYTES = bytes((XOR_KEY >> (8 * i)) & 0xFF for i in range(4))
MAGIC = 0xFAB11BAF
SUPPORTED_VERSIONS = (24, 27, 29, 31)

# Il2CppGlobalMetadataHeader (v29/v31): magic, version, then 31 (offset,size) pairs.
SECTION_FIELDS = [
    ("stringLiteral", "stringLiteralData"),
    ("string",),
    ("events",),
    ("properties",),
    ("methods",),
    ("parameterDefaultValues",),
    ("fieldDefaultValues",),
    ("fieldAndParameterDefaultValueData",),
    ("fieldMarshaledSizes",),
    ("parameters",),
    ("fields",),
    ("genericParameters",),
    ("genericParameterConstraints",),
    ("genericContainers",),
    ("nestedTypes",),
    ("interfaces",),
    ("vtableMethods",),
    ("interfaceOffsets",),
    ("typeDefinitions",),
    ("images",),
    ("assemblies",),
    ("metadataUsageLists",),
    ("metadataUsagePairs",),
    ("fieldRefs",),
    ("referencedAssemblies",),
    ("attributeData",),
    ("attributeDataRange",),
    ("unresolvedVirtualCallParameterTypes",),
    ("unresolvedVirtualCallParameterRanges",),
    ("windowsRuntimeTypeNames",),
    ("windowsRuntimeStrings",),
]
# header is magic+version + 62 words = 0x100 bytes; stringLiteral starts right after it.

# ---------------------------------------------------------------------------
# struct sizes / layouts (empirically validated against the section-chain maths)
# ---------------------------------------------------------------------------
# Il2CppTypeDefinition (v29/v31 in Il2CppDumper terms): 0x58 = 88 bytes
#   +0x00 nameIndex i32        +0x04 namespaceIndex i32
#   +0x08 byvalTypeIndex i32   +0x0c declaringTypeIndex i32
#   +0x10 parentIndex i32      +0x14 elementTypeIndex i32
#   +0x18 genericContainerIndex i32
#   +0x1c flags u32
#   +0x20 fieldStart i32       +0x24 methodStart i32
#   +0x28 eventStart i32       +0x2c propertyStart i32
#   +0x30 nestedTypesStart i32 +0x34 interfacesStart i32
#   +0x38 vtableStart i32      +0x3c interfaceOffsetsStart i32
#   +0x40 u16 method_count         +0x42 u16 property_count
#   +0x44 u16 field_count          +0x46 u16 event_count
#   +0x48 u16 nested_type_count    +0x4a u16 vtable_count
#   +0x4c u16 interfaces_count     +0x4e u16 interface_offsets_count
#   +0x50 u32 bitfield             +0x54 u32 token
SIZEOF_TYPEDEF = 88
SIZEOF_IMAGE = 40        # Il2CppImageDefinition
SIZEOF_ASSEMBLY = 64     # Il2CppAssemblyDefinition
SIZEOF_METHOD = 36       # Il2CppMethodDefinition
SIZEOF_FIELD = 12        # Il2CppFieldDefinition
SIZEOF_PROPERTY = 20     # Il2CppPropertyDefinition
SIZEOF_EVENT = 24        # Il2CppEventDefinition
SIZEOF_PARAMETER = 12    # Il2CppParameterDefinition
SIZEOF_IFACEOFF = 8      # Il2CppInterfaceOffsetPair

TYPEDEF_FMT = struct.Struct("<16i8HII")
assert TYPEDEF_FMT.size == SIZEOF_TYPEDEF


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def entropy(buf: bytes) -> float:
    if not buf:
        return 0.0
    c = Counter(buf)
    n = len(buf)
    return -sum((v / n) * math.log2(v / n) for v in c.values())


def utf8_ok(buf: bytes) -> bool:
    """UTF-8 validity that tolerates truncated multi-byte sequences on both ends."""
    i = 0
    while i < min(3, len(buf)) and (buf[i] & 0xC0) == 0x80:
        i += 1
    dec = codecs.getincrementaldecoder("utf-8")()
    try:
        dec.decode(buf[i:], False)   # final=False -> incomplete tail tolerated
        return True
    except UnicodeDecodeError:
        return False


def xor66(buf: bytes) -> bytes:
    return bytes(b ^ 0x66 for b in buf)


# ---------------------------------------------------------------------------
# 1. header recovery
# ---------------------------------------------------------------------------
def recover_header(raw: bytes) -> tuple[bytes, dict]:
    """Return a copy of *raw* with magic/version restored if it was protected."""
    info = {"input_size": len(raw), "header_patched": False}
    magic, version = struct.unpack_from("<Ii", raw, 0)
    data = bytearray(raw)
    if magic == MAGIC:
        info["header_patched"] = True
        info["note"] = "input already decrypted (magic OK)"
        if version not in SUPPORTED_VERSIONS and not (1 <= version <= 100):
            info["version"] = version
        return bytes(data), info

    # protected: XOR the first 0x100 bytes (64 words) with 0x66666666
    words = list(struct.unpack_from("<64I", data, 0))
    words = [w ^ XOR_KEY for w in words]
    info["raw_magic"] = magic & 0xFFFFFFFF
    info["raw_version"] = version & 0xFFFFFFFF
    info["xor_magic_result"] = words[0]
    info["xor_version_result"] = words[1]
    # The protector overwrote magic/version: patch them.  Version 31 is proven by
    # the valid section chain (see REPORT.md).
    words[0] = MAGIC
    words[1] = 31
    data[:0x100] = struct.pack("<64I", *words)
    info["header_patched"] = True
    return bytes(data), info


# ---------------------------------------------------------------------------
# 2. section table / chain validation
# ---------------------------------------------------------------------------
def parse_sections(data: bytes) -> tuple[list[dict], dict]:
    magic, version = struct.unpack_from("<Ii", data, 0)
    fields = list(struct.unpack_from("<62I", data, 8))
    sections = []
    for k in range(0, len(fields), 2):
        off, size = fields[k], fields[k + 1]
        pair = k // 2
        name = ff_name(pair)
        sections.append({"idx": pair, "name": name, "offset": off, "size": size})
    chain_ok = True
    end = 0
    gaps = []
    for i, s in enumerate(sections):
        if i and s["offset"] != end:
            gap = s["offset"] - end
            if gap not in (0, 4):      # a single 4-byte alignment gap is known/tolerated
                chain_ok = False
            gaps.append({"section": s["name"], "gap": gap})
            s["chain_gap"] = gap
        end = s["offset"] + s["size"]
    info = {
        "magic": magic, "version": version, "section_count": len(sections),
        "chain_ok": chain_ok, "chain_end": end, "file_size": len(data),
        "chain_end_matches_file": end == len(data),
        "chain_gaps": gaps,
    }
    return sections, info


def ff_name(idx: int) -> str:
    """Name of header pair #idx (pair 0 is stringLiteral offset/size)."""
    counter = 0
    # pair sequence as declared in the header
    names = [
        "stringLiteral.offset", "stringLiteral.size",
        "stringLiteralData.offset", "stringLiteralData.size",
        "string.offset", "string.size",
        "events.offset", "events.size",
        "properties.offset", "properties.size",
        "methods.offset", "methods.size",
        "parameterDefaultValues.offset", "parameterDefaultValues.size",
        "fieldDefaultValues.offset", "fieldDefaultValues.size",
        "fieldAndParameterDefaultValueData.offset", "fieldAndParameterDefaultValueData.size",
        "fieldMarshaledSizes.offset", "fieldMarshaledSizes.size",
        "parameters.offset", "parameters.size",
        "fields.offset", "fields.size",
        "genericParameters.offset", "genericParameters.size",
        "genericParameterConstraints.offset", "genericParameterConstraints.size",
        "genericContainers.offset", "genericContainers.size",
        "nestedTypes.offset", "nestedTypes.size",
        "interfaces.offset", "interfaces.size",
        "vtableMethods.offset", "vtableMethods.size",
        "interfaceOffsets.offset", "interfaceOffsets.size",
        "typeDefinitions.offset", "typeDefinitions.size",
        "images.offset", "images.size",
        "assemblies.offset", "assemblies.size",
        "metadataUsageLists.offset", "metadataUsageLists.size",
        "metadataUsagePairs.offset", "metadataUsagePairs.size",
        "fieldRefs.offset", "fieldRefs.size",
        "referencedAssemblies.offset", "referencedAssemblies.size",
        "attributeData.offset", "attributeData.size",
        "attributeDataRange.offset", "attributeDataRange.size",
        "unresolvedVirtualCallParameterTypes.offset", "unresolvedVirtualCallParameterTypes.size",
        "unresolvedVirtualCallParameterRanges.offset", "unresolvedVirtualCallParameterRanges.size",
        "windowsRuntimeTypeNames.offset", "windowsRuntimeTypeNames.size",
        "windowsRuntimeStrings.offset", "windowsRuntimeStrings.size",
    ]
    i = 2 * idx
    return names[i] if i < len(names) else f"pair{idx}"


# ---------------------------------------------------------------------------
# 3. XOR page map detection + repair
# ---------------------------------------------------------------------------
def page_is_xor(raw: bytes) -> bool:
    """True if this 4 KiB page looks like the XOR-0x66666666 encoded original."""
    if len(raw) < PAGE:
        raw = raw + bytes(PAGE - len(raw))
    x = xor66(raw)
    rz, dz, df = raw.count(0), x.count(0), x.count(0x66)
    rpr = sum(1 for b in raw if 32 <= b < 127) / PAGE
    dpr2 = sum(1 for b in x if 32 <= b < 127 and b != 0x66) / PAGE
    # (a) XOR-ed text: decoded is ~all printable, raw is not, decoded has few 'f'
    if dpr2 > 0.85 and rpr < 0.80 and df < 0.15 * PAGE:
        return True
    # (b) XOR-ed binary: raw has almost no NULs while decoded has many
    if rz > 8 and not (dz > 3 * rz + 50):
        return False
    if dz > 3 * rz + 50 and dz > 30:
        return True
    if rz <= 8 and dz > 8:
        return True
    # (c) fall back to UTF-8 check (text pages straddling multi-byte chars)
    if utf8_ok(x) and not utf8_ok(raw):
        return True
    return False


def build_xor_map(data: bytes, sections: list[dict],
                  already_fixed_prefix: int = 0x100) -> tuple[bytearray, dict]:
    """Detect and undo XOR-0x66666666 pages.

    already_fixed_prefix: bytes at the start of page 0 that the header-recovery
    step already repaired (the 0x100-byte v29/v31 header), must not be XOR-ed twice.
    """
    n = len(data)
    out = bytearray(data)
    xor_pages: list[int] = []
    for i in range((n + PAGE - 1) // PAGE):
        off = i * PAGE
        raw = bytes(data[off:off + PAGE])
        if page_is_xor(raw):
            xor_pages.append(i)
    # extra pass over the stringLiteralData section (UTF-8 text, no NUL terminators):
    # pages that are not valid UTF-8 but are valid after XOR are XOR-ed.
    sld = next((s for s in sections if s["name"] == "stringLiteralData.offset"), None)
    if sld:
        start, size = sld["offset"], sld["size"]
        for off in range(start, start + size, PAGE):
            raw = bytes(data[off:off + PAGE])
            if not utf8_ok(raw) and utf8_ok(xor66(raw)):
                i = off // PAGE
                if i not in xor_pages:
                    xor_pages.append(i)
    xor_pages.sort()
    for i in xor_pages:
        off = i * PAGE
        start = already_fixed_prefix if i == 0 else 0
        for j in range(start, min(PAGE, n - off)):
            out[off + j] ^= 0x66
    return out, {"xor_pages": xor_pages, "xor_page_count": len(xor_pages),
                 "xor_bytes": len(xor_pages) * PAGE}


def high_entropy_pages(data: bytes) -> list[dict]:
    n = len(data)
    out = []
    for i in range((n + PAGE - 1) // PAGE):
        off = i * PAGE
        b = data[off:off + PAGE]
        h = entropy(b)
        if h > 7.85:
            out.append({"page": i, "offset": off, "entropy": round(h, 3)})
    return out


# ---------------------------------------------------------------------------
# 4. metadata readers
# ---------------------------------------------------------------------------
class Metadata:
    def __init__(self, data: bytes, sections: list[dict]):
        self.data = data
        self.sec = {s["name"].split(".")[0]: s for s in sections if s["name"].endswith(".offset")}
        if "string" not in self.sec:
            raise ValueError("header section table unusable")

    def blob(self, name: str) -> bytes:
        s = self.sec[name]
        return self.data[s["offset"]:s["offset"] + s["size"]]

    @property
    def strings(self) -> bytes:
        return self.blob("string")

    def cstr(self, idx: int) -> bytes:
        s = self.strings
        if idx < 0 or idx >= len(s):
            return b""
        e = s.find(b"\0", idx)
        if e < 0:
            e = len(s)
        return s[idx:e]


def parse_type_definitions(md: Metadata):
    s = md.sec["typeDefinitions"]
    cnt = s["size"] // SIZEOF_TYPEDEF
    defs = []
    base = s["offset"]
    for i in range(cnt):
        (name_i, ns_i, byval, decl, parent, elem, generic_container, flags,
         field_start, method_start, event_start, property_start,
         nested_start, interfaces_start, vtable_start, ifaceoff_start,
         method_count, property_count, field_count, event_count,
         nested_count, vtable_count, interfaces_count, ifaceoff_count,
         bitfield, token) = TYPEDEF_FMT.unpack_from(md.data, base + i * SIZEOF_TYPEDEF)
        defs.append({
            "index": i, "nameIndex": name_i, "namespaceIndex": ns_i,
            "byvalTypeIndex": byval, "declaringTypeIndex": decl, "parentIndex": parent,
            "elementTypeIndex": elem, "genericContainerIndex": generic_container,
            "flags": flags, "fieldStart": field_start, "methodStart": method_start,
            "eventStart": event_start, "propertyStart": property_start,
            "nestedTypesStart": nested_start, "interfacesStart": interfaces_start,
            "vtableStart": vtable_start, "interfaceOffsetsStart": ifaceoff_start,
            "method_count": method_count, "property_count": property_count,
            "field_count": field_count, "event_count": event_count,
            "nested_type_count": nested_count, "vtable_count": vtable_count,
            "interfaces_count": interfaces_count,
            "interface_offsets_count": ifaceoff_count,
            "bitfield": bitfield, "token": token,
            "name": md.cstr(name_i).decode("utf-8", "replace"),
            "namespace": md.cstr(ns_i).decode("utf-8", "replace"),
        })
    return defs


def parse_images(md: Metadata):
    s = md.sec["images"]
    cnt = s["size"] // SIZEOF_IMAGE
    out = []
    base = s["offset"]
    for i in range(cnt):
        (name_i, asm_i, t_start, t_cnt, exp_start, exp_cnt, entry, token,
         ca_start, ca_cnt) = struct.unpack_from("<10i", md.data, base + i * SIZEOF_IMAGE)
        out.append({
            "index": i,
            "nameIndex": name_i, "assemblyIndex": asm_i,
            "typeStart": t_start, "typeCount": t_cnt,
            "exportedTypeStart": exp_start, "exportedTypeCount": exp_cnt,
            "entryPointIndex": entry, "token": token,
            "customAttributeStart": ca_start, "customAttributeCount": ca_cnt,
            "name": md.cstr(name_i).decode("utf-8", "replace"),
        })
    return out


def parse_assemblies(md: Metadata):
    s = md.sec["assemblies"]
    cnt = s["size"] // SIZEOF_ASSEMBLY
    out = []
    base = s["offset"]
    for i in range(cnt):
        image_i, token, ref_start, ref_cnt = struct.unpack_from("<iIii", md.data, base + i * SIZEOF_ASSEMBLY)
        out.append({"index": i, "imageIndex": image_i, "token": token,
                    "referencedAssemblyStart": ref_start,
                    "referencedAssemblyCount": ref_cnt})
    return out


# ---------------------------------------------------------------------------
# 5. main
# ---------------------------------------------------------------------------
def validate_name_indices(md: Metadata) -> dict:
    """Every record of the name-bearing sections must point at a real string."""
    checks = [
        ("methods", SIZEOF_METHOD, 0),
        ("fields", SIZEOF_FIELD, 0),
        ("parameters", SIZEOF_PARAMETER, 0),
        ("properties", SIZEOF_PROPERTY, 0),
        ("events", SIZEOF_EVENT, 0),
        ("typeDefinitions", SIZEOF_TYPEDEF, 0),
    ]
    strings = md.strings
    out = {}
    for name, rec, name_off in checks:
        sec = md.sec.get(name)
        if not sec:
            continue
        cnt = sec["size"] // rec
        bad = 0
        for i in range(cnt):
            idx = struct.unpack_from("<i", md.data, sec["offset"] + i * rec + name_off)[0]
            if idx <= 0 or idx >= len(strings) or (idx > 0 and strings[idx - 1] != 0):
                bad += 1
                continue
            e = strings.find(b"\0", idx)
            if e < 0 or not strings[idx:e]:
                bad += 1
                continue
            if not all(32 <= c < 127 for c in strings[idx:e]):
                bad += 1
        out[name] = {"records": cnt, "invalid_nameIndex": bad}
    return out


KEYWORDS = ["DunGen", "Climb", "CZR", "Map", "Room"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="minimal IL2CPP v31 metadata parser + FairGuard XOR repair")
    ap.add_argument("metadata", help="path to global-metadata.dat (protected or decrypted)")
    ap.add_argument("--outdir", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--no-repair", action="store_true", help="skip XOR page repair")
    ap.add_argument("--save-repaired", action="store_true",
                    help="write the repaired metadata to <outdir>/global-metadata.repaired.dat")
    args = ap.parse_args(argv)

    raw = open(args.metadata, "rb").read()
    os.makedirs(args.outdir, exist_ok=True)
    report = {"input": args.metadata}

    # 1) header
    data, hinfo = recover_header(raw)
    report["header"] = hinfo

    # 2) sections + chain
    sections, sinfo = parse_sections(data)
    report["sections"] = sinfo
    print(f"[header] magic=0x{sinfo['magic']:08X} version={sinfo['version']} "
          f"sections={sinfo['section_count']} chain_ok={sinfo['chain_ok']} "
          f"chain_end={sinfo['chain_end']} file={sinfo['file_size']}")

    # 3) XOR page repair
    hi = high_entropy_pages(data)
    report["high_entropy_pages"] = hi
    if args.no_repair:
        rep = {"xor_pages": [], "xor_page_count": 0, "xor_bytes": 0}
        data = bytearray(data)
    else:
        data, rep = build_xor_map(data, sections)
    report["repair"] = {"xor_page_count": rep["xor_page_count"],
                        "xor_bytes": rep["xor_bytes"],
                        "xor_page_indices": rep["xor_pages"]}
    print(f"[repair] xor pages={rep['xor_page_count']} ({rep['xor_bytes']} bytes, "
          f"{100.0*rep['xor_bytes']/len(data):.1f}% of file); "
          f"strong-encrypted pages={len(hi)}: {[p['page'] for p in hi]}")

    if args.save_repaired:
        rp = os.path.join(args.outdir, "global-metadata.repaired.dat")
        with open(rp, "wb") as f:
            f.write(bytes(data))
        print(f"[out] {rp} (repaired metadata, {len(data)} bytes)")

    # 4) parse structures
    md = Metadata(bytes(data), sections)
    defs = parse_type_definitions(md)
    images = parse_images(md)
    assemblies = parse_assemblies(md)
    report["counts"] = {
        "typeDefinitions": len(defs),
        "images": len(images),
        "assemblies": len(assemblies),
        "types_sum_image_typeCount": sum(im["typeCount"] for im in images),
    }
    print(f"[parse] typeDefinitions={len(defs)} images={len(images)} assemblies={len(assemblies)} "
          f"sum(image.typeCount)={report['counts']['types_sum_image_typeCount']}")

    # 5) validation
    bad_names = [d for d in defs if not d["name"] or not all(32 <= ord(c) < 127 for c in d["name"])]
    counts_sum = {k: sum(d[k] for d in defs) for k in
                  ("method_count", "property_count", "field_count", "event_count",
                   "nested_type_count", "vtable_count", "interfaces_count",
                   "interface_offsets_count")}
    expected = {
        "method_count": md.sec["methods"]["size"] // SIZEOF_METHOD,
        "property_count": md.sec["properties"]["size"] // SIZEOF_PROPERTY,
        "field_count": md.sec["fields"]["size"] // SIZEOF_FIELD,
        "event_count": md.sec["events"]["size"] // SIZEOF_EVENT,
        "nested_type_count": md.sec["nestedTypes"]["size"] // 4,
        "vtable_count": md.sec["vtableMethods"]["size"] // 4,
        "interfaces_count": md.sec["interfaces"]["size"] // 4,
        "interface_offsets_count": md.sec["interfaceOffsets"]["size"] // SIZEOF_IFACEOFF,
    }
    name_check = validate_name_indices(md)
    report["validation_name_indices"] = name_check
    report["validation"] = {
        "bad_type_names": len(bad_names),
        "count_sums": counts_sum,
        "count_sums_expected": expected,
        "count_sums_match": counts_sum == expected,
        "image_names_dll": sum(1 for im in images if im["name"].endswith(".dll")),
        "images_type_ranges_monotonic": all(
            a["typeStart"] <= b["typeStart"] for a, b in zip(images, images[1:])),
        "name_index_checks": name_check,
    }
    print(f"[validate] bad_type_names={len(bad_names)} "
          f"count_sums_match={report['validation']['count_sums_match']} "
          f"images_dll_names={report['validation']['image_names_dll']}/{len(images)}")
    for n, v in report["validation_name_indices"].items():
        print(f"[validate] {n}: {v['records']} records, invalid nameIndex={v['invalid_nameIndex']}")

    # 6) exports
    types_path = os.path.join(args.outdir, "types.txt")
    with open(types_path, "w", encoding="utf-8") as f:
        for d in defs:
            full = f"{d['namespace']}.{d['name']}" if d["namespace"] else d["name"]
            f.write(full + "\n")

    images_path = os.path.join(args.outdir, "images.txt")
    with open(images_path, "w", encoding="utf-8") as f:
        f.write("# index\ttypeStart\ttypeCount\tname\n")
        for im in images:
            f.write(f"{im['index']}\t{im['typeStart']}\t{im['typeCount']}\t{im['name']}\n")

    sections_path = os.path.join(args.outdir, "sections.txt")
    with open(sections_path, "w", encoding="utf-8") as f:
        prev_end = None
        for s in sections:
            gap = "" if prev_end is None else (" OK" if s["offset"] == prev_end else f" GAP({s['offset']-prev_end:+d})")
            f.write(f"{s['name']:<44} off=0x{s['offset']:08X} size=0x{s['size']:08X} ({s['size']}){gap}\n")
            prev_end = s["offset"] + s["size"]

    log_path = os.path.join(args.outdir, "repair_log.txt")
    with open(log_path, "w", encoding="utf-8") as f:
        f.write(f"input: {args.metadata} ({len(raw)} bytes)\n")
        f.write(f"magic=0x{sinfo['magic']:08X} version={sinfo['version']} "
                f"chain_ok={sinfo['chain_ok']} end={sinfo['chain_end']} "
                f"file={sinfo['file_size']}\n")
        f.write(f"XOR-0x66666666 pages: {rep['xor_page_count']} "
                f"({rep['xor_bytes']} bytes, {100.0*rep['xor_bytes']/len(data):.2f}%)\n")
        f.write(f"strong-encrypted pages: {[p['page'] for p in hi]}\n")
        xs = rep["xor_pages"]
        f.write("xor page indices:\n")
        for i in range(0, len(xs), 20):
            f.write("  " + ",".join(str(v) for v in xs[i:i + 20]) + "\n")

    # 7) keyword statistics on AOT type names
    kw = {}
    for k in KEYWORDS:
        hits = [f"{d['namespace']}.{d['name']}" if d["namespace"] else d["name"]
                for d in defs if k.lower() in (d["namespace"] + d["name"]).lower()]
        kw[k] = {"count": len(hits), "sample": hits[:15]}
    report["keywords"] = kw
    print("[keywords] " + ", ".join(f"{k}={v['count']}" for k, v in kw.items()))

    with open(os.path.join(args.outdir, "meta_stats.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    print(f"[out] {types_path} ({len(defs)} types)")
    print(f"[out] {images_path}")
    print(f"[out] {sections_path}")
    print(f"[out] {log_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
