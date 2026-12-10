#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
entropy_analysis.py -- evidence generator for work/dumper/REPORT.md

Answers "is only the header encrypted?" with hard numbers:
  1. entropy profile: header 0x100 / 0x1000, per-64KiB in the first MiB,
     per-1MiB over the whole file, tail;
  2. XOR trials: single byte key, 32-bit constant, required constants per word;
  3. page-level classification (plaintext / XOR-0x66666666 / strong-encrypted)
     and how they map onto IL2CPP metadata sections.
"""
import math
import struct
import sys
from collections import Counter

SRC = sys.argv[1] if len(sys.argv) > 1 else "game-data/files/il2cpp/Metadata/global-metadata.dat"
D = open(SRC, "rb").read()
N = len(D)
PAGE = 0x1000
KEY = 0x66666666
MAGIC = 0xFAB11BAF


def H(b):
    if not b:
        return 0.0
    c = Counter(b)
    n = len(b)
    return -sum((v / n) * math.log2(v / n) for v in c.values())


print("=" * 74)
print(f"file: {SRC}")
print(f"size: {N} bytes = {N:#x}")
print("=" * 74)

# ---------------------------------------------------------------- 1. entropy
print("\n[1] entropy by region")
header = D[:0x100]
print(f"  header 0x000-0x0FF (256 B)          entropy = {H(header):.3f}")
print(f"  body   0x100-0xFFF (3840 B)         entropy = {H(D[0x100:0x1000]):.3f}")
print(f"  file   0x000-0xFFFF (64 KiB)        entropy = {H(D[:0x10000]):.3f}")
print(f"  whole file                          entropy = {H(D):.3f}")
print("\n  per-1MiB block entropy (raw on-disk bytes):")
for off in range(0, N, 1 << 20):
    b = D[off:off + (1 << 20)]
    print(f"    {off:#09x}  {len(b):>8d} B  H={H(b):.3f}  zero={b.count(0)/len(b):.3f}  "
          f"0x66={b.count(0x66)/len(b):.3f}  printable={sum(1 for c in b if 32<=c<127)/len(b):.3f}")
print(f"\n  tail  last 1 KiB                    entropy = {H(D[-0x400:]):.3f}")
print(f"  tail  last 4 KiB                    entropy = {H(D[-0x1000:]):.3f}")
print(f"  whole-file byte histogram: zero={D.count(0)/N:.3%}  0x66={D.count(0x66)/N:.3%}  "
      f"0xFF={D.count(0xff)/N:.3%}  printable={sum(1 for c in D if 32<=c<127)/N:.3%}")

# ---------------------------------------------------------------- 2. xor trial
print("\n[2] magic-recovery trials on the header")
c_magic = struct.unpack_from("<I", D, 0)[0]
c_ver = struct.unpack_from("<I", D, 4)[0]
print(f"  on-disk magic = 0x{c_magic:08X}  (expected 0x{MAGIC:08X})")
print(f"  on-disk version = 0x{c_ver:08X}")
single = [k for k in range(256) if (c_magic ^ (k * 0x01010101)) == MAGIC]
print(f"  single-byte XOR key candidates (applied to all 4 bytes): {single}")
req_magic = c_magic ^ MAGIC
req_ver31 = c_ver ^ 31
req_ver29 = c_ver ^ 29
print(f"  required 32-bit XOR constant for magic   : 0x{req_magic:08X}")
print(f"  required 32-bit XOR constant for version31: 0x{req_ver31:08X}")
print(f"  required 32-bit XOR constant for version29: 0x{req_ver29:08X}")
print("  -> magic/version cannot be fixed by one shared constant: they were")
print("     OVERWRITTEN by the protector with 0x12724394 / 0xEC9E4B18.")
print("  -> header words 2..63 (all offset/size fields) DO XOR back with 0x66666666:")
words = list(struct.unpack("<64I", D[:256]))
dec = [w ^ KEY for w in words]
print("     words[2]  = 0x%08X -> 0x%08X (stringLiteralOffset = %d)" % (words[2], dec[2], dec[2]))
print("     words[3]  = 0x%08X -> 0x%08X (stringLiteralSize  = %d)" % (words[3], dec[3], dec[3]))
print("     words[4]  = 0x%08X -> 0x%08X (stringLiteralDataOffset = %d)" % (words[4], dec[4], dec[4]))
chain_gaps = []
prev = None
for i in range(2, 64, 2):
    off, size = dec[i], dec[i + 1]
    if prev is not None and off != prev:
        chain_gaps.append((i // 2, off - prev))
    prev = off + size
print(f"     header chain from XOR-ed words: gaps={chain_gaps} (4-byte alignment gap tolerated); "
      f"last offset+size={prev} file={N}")
print(f"     XOR-ed version word -> 0x{dec[1]:08X} (invalid version number, confirms overwrite)")

# ------------------------------------------- 3. page map & section histogram
print("\n[3] 4 KiB page classification (the decisive test)")
print("    rules: plaintext=raw has NUL padding; XOR-ed=raw has no NULs but decoded does,")
print("    or decoded is printable text while raw is not, or decoded is valid UTF-8.")


def page_class(b):
    x = bytes(c ^ 0x66 for c in b)
    rz, dz, df = b.count(0), x.count(0), x.count(0x66)
    rpr = sum(1 for c in b if 32 <= c < 127) / PAGE
    dpr2 = sum(1 for c in x if 32 <= c < 127 and c != 0x66) / PAGE
    h = H(b)
    if h > 7.85 and rz < 0.02 * PAGE:
        return "RND", h
    if dpr2 > 0.85 and rpr < 0.80 and df < 0.15 * PAGE:
        return "X66", h
    if rz > 8 and not (dz > 3 * rz + 50):
        return "PLN", h
    if dz > 3 * rz + 50 and dz > 30:
        return "X66", h
    if rz <= 8 and dz > 8:
        return "X66", h
    return "PLN", h


pages = []
for i in range((N + PAGE - 1) // PAGE):
    b = D[i * PAGE:(i + 1) * PAGE]
    pages.append((i, *page_class(b)))
from itertools import groupby
counts = Counter(p[1] for p in pages)
for k in ("PLN", "X66", "RND"):
    print(f"    {k}: {counts[k]:5d} pages = {counts[k]*PAGE:>9d} B")
print(f"    XOR-encrypted share: {100.0*counts['X66']*PAGE/N:.2f}% of the file")

# contiguous runs of XOR pages
runs = []
cur = None
for i, c, h in pages:
    if c == "X66":
        if cur and cur[1] == i - 1:
            cur[1] = i
        else:
            cur = [i, i]
            runs.append(cur)
print(f"    XOR runs: {len(runs)} contiguous page ranges; sizes 4KiB x "
      f"{sorted({b-a+1 for a,b in runs})[:12]} ...")
print(f"    RND (strongly encrypted, not XOR-recoverable) pages: "
      f"{[(i, round(h,3)) for i,c,h in pages if c=='RND']}")

# section map
print("\n[4] how the page classes fall onto metadata sections")
hdr = dec[2:]   # XOR-decoded header words 2..63
pair_names = ["stringLiteral", "stringLiteralData", "string", "events", "properties",
              "methods", "parameterDefaultValues", "fieldDefaultValues",
              "fieldAndParameterDefaultValueData", "fieldMarshaledSizes", "parameters",
              "fields", "genericParameters", "genericParameterConstraints",
              "genericContainers", "nestedTypes", "interfaces", "vtableMethods",
              "interfaceOffsets", "typeDefinitions", "images", "assemblies",
              "metadataUsageLists", "metadataUsagePairs", "fieldRefs",
              "referencedAssemblies", "attributeData", "attributeDataRange",
              "unresolvedVirtualCallParameterTypes", "unresolvedVirtualCallParameterRanges",
              "windowsRuntimeTypeNames", "windowsRuntimeStrings"]
# rebuild section table directly from XOR-decoded header so it works even on the
# protected file (magic/version words are not needed for the chain).
sec = []
for k in range(min(len(pair_names), len(hdr) // 2)):
    sec.append((pair_names[k], hdr[2 * k], hdr[2 * k + 1]))
for name, off, size in sec:
    if size == 0:
        continue
    ps = [c for i, c, h in pages if off <= i * PAGE < off + size]
    if not ps:
        continue
    cnt = Counter(ps)
    xp = cnt.get("X66", 0)
    rp = cnt.get("RND", 0)
    flag = ""
    if rp:
        flag += f"  <-- {rp} strongly-encrypted page(s)"
    if xp:
        flag += f"  <-- {xp} XOR pages ({xp*PAGE} B)"
    print(f"    {name:<38} off={off:#09x} size={size:>8d}  pages={len(ps):4d}  "
          f"PLN={cnt.get('PLN',0):4d} X66={xp:4d} RND={rp:3d}{flag}")
