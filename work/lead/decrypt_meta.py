#!/usr/bin/env python3
"""Decrypt the AceSafe/FairGuard-protected IL2CPP global-metadata.dat (header XOR 0x66666666)."""
import struct, sys

SRC = sys.argv[1] if len(sys.argv) > 1 else "game-data/files/il2cpp/Metadata/global-metadata.dat"
DST = sys.argv[2] if len(sys.argv) > 2 else "work/lead/global-metadata.dec.dat"
KEY = 0x66666666

d = bytearray(open(SRC, "rb").read())
words = list(struct.unpack("<64I", bytes(d[:256])))
dec = [w ^ KEY for w in words]
dec[0] = 0xFAB11BAF
dec[1] = 31
d[:256] = struct.pack("<64I", *dec)
open(DST, "wb").write(d)
print("written", DST, len(d), "bytes; magic", hex(dec[0]), "version", dec[1])
