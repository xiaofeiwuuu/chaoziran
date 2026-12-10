#!/usr/bin/env python3
"""Parse the game's config container format: [00 00][varint len][protobuf payload]*"""
import sys, json, struct

def rv(b, i):
    r = 0; s = 0
    while True:
        x = b[i]; i += 1
        r |= (x & 0x7F) << s
        s += 7
        if not x & 0x80:
            return r, i

def fields(b):
    """parse one protobuf message -> dict field -> list of values (varint/int, bytes, float)"""
    out = {}
    i = 0
    n = len(b)
    while i < n:
        key, i = rv(b, i)
        f, w = key >> 3, key & 7
        if w == 0:
            v, i = rv(b, i)
            out.setdefault(f, []).append(v)
        elif w == 5:
            if i + 4 > n: raise ValueError("trunc")
            out.setdefault(f, []).append(struct.unpack("<f", b[i:i+4])[0]); i += 4
        elif w == 1:
            if i + 8 > n: raise ValueError("trunc")
            out.setdefault(f, []).append(b[i:i+8]); i += 8
        elif w == 2:
            ln, i = rv(b, i)
            if i + ln > n: raise ValueError("trunc")
            out.setdefault(f, []).append(b[i:i+ln]); i += ln
        else:
            raise ValueError("wire %d" % w)
    return out

def records(path):
    b = open(path, "rb").read()
    i = 0
    recs = []
    while i < len(b):
        if b[i:i+2] != b"\x00\x00":
            # tolerate trailing junk
            break
        i += 2
        ln, i = rv(b, i)
        payload = b[i:i+ln]
        i += ln
        recs.append(fields(payload))
    return recs

def show(path, limit=20):
    recs = records(path)
    print(f"# {path}: {len(recs)} records")
    for r in recs[:limit]:
        print({k: [v.decode('utf-8', 'replace') if isinstance(v, bytes) and all(32 <= c < 127 for c in v[:20]) else v for v in vs] for k, vs in sorted(r.items())})

if __name__ == "__main__":
    show(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 20)
