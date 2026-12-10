#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Decrypt the AceSafe/FairGuard-protected IL2CPP global-metadata.dat of
《超自然行动组》 (com.pi.czrxdfirst, Unity 2022.3.46f1 / IL2CPP metadata v31).

Protection scheme (recovered empirically, see REPORT.md):

  1. Byte-wise XOR with 0x66 (== 32-bit word XOR 0x66666666) over a stripe map:
       - file page 0                 : [0x0000, 0x1000)
       - stripes, one per 64 KiB      : [k*0x10000+0x1000, k*0x10000+0x5000)
     The 16 KiB block [0x1000, 0x5000) (the k=0 stripe) is NOT the same
     transform: it is a high-entropy (7.99) block encrypted with an unknown
     stronger cipher; it only covers stringLiteral table entries #480..#991.
  2. The first two words of the header were replaced by the protector with
     its own marker (0x12724394 / 0xEC9E4B18) after the XOR.  Restore them:
       word0 = 0xFAB11BAF   (metadata sanity)
       word1 = 31           (Il2Cpp metadata version)

Everything else in the file (all section tables + string data) is recovered
by the stripe XOR; the resulting file parses as a normal Il2Cpp v31 metadata.

Usage:
    decrypt_meta.py [SRC] [DST]
"""
import struct
import sys

SRC_DEFAULT = "game-data/files/il2cpp/Metadata/global-metadata.dat"
DST_DEFAULT = "work/il2cpp/global-metadata.dec.dat"

XOR_BYTE = 0x66
PAGE = 0x1000          # 4 KiB
PERIOD = 0x10000       # 64 KiB
STRIPE_OFF = 0x1000    # stripe start inside a period
STRIPE_LEN = 0x4000    # 16 KiB
STRONG_BLOCK = (0x1000, 0x5000)   # unknown stronger cipher, leave untouched
MAGIC = 0xFAB11BAF
VERSION = 31


def stripe_ranges(size):
    """Return [(start, end), ...] byte ranges that are XOR-0x66 encrypted."""
    ranges = [(0, min(PAGE, size))]          # page 0 (header)
    k = 0
    while True:
        start = k * PERIOD + STRIPE_OFF
        if start >= size:
            break
        end = min(k * PERIOD + STRIPE_OFF + STRIPE_LEN, size)
        # the k=0 stripe is the strong-cipher block -> handled separately
        if not (start == STRONG_BLOCK[0] and end <= STRONG_BLOCK[1]):
            ranges.append((start, end))
        k += 1
    return ranges


def decrypt(data):
    out = bytearray(data)
    ranges = stripe_ranges(len(out))
    for start, end in ranges:
        for i in range(start, end):
            out[i] ^= XOR_BYTE
    # restore the two header words overwritten by the protector
    struct.pack_into("<II", out, 0, MAGIC, VERSION)
    return bytes(out), ranges


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else SRC_DEFAULT
    dst = sys.argv[2] if len(sys.argv) > 2 else DST_DEFAULT
    raw = open(src, "rb").read()
    dec, ranges = decrypt(raw)
    open(dst, "wb").write(dec)
    print(f"src            : {src} ({len(raw)} bytes)")
    print(f"xor ranges     : {len(ranges)} "
          f"({sum(e - s for s, e in ranges)} bytes)")
    print(f"strong block   : 0x{STRONG_BLOCK[0]:x}-0x{STRONG_BLOCK[1]:x} "
          f"left encrypted (unknown cipher)")
    print(f"written        : {dst} ({len(dec)} bytes)")
    print(f"magic/version  : 0x{MAGIC:08X} / {VERSION}")


if __name__ == "__main__":
    main()
