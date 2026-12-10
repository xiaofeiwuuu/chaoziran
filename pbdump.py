#!/usr/bin/env python3
"""Generic protobuf wire-format dumper (schema-less)."""
import sys, json

def rv(b, i):
    r = 0; s = 0
    while True:
        x = b[i]; i += 1
        r |= (x & 0x7F) << s
        s += 7
        if not x & 0x80:
            return r, i

def printable(b):
    try:
        s = b.decode("utf-8")
    except Exception:
        return None
    if not s:
        return None
    good = sum(1 for c in s if c.isprintable() or c in "\n\r\t")
    if good / len(s) > 0.95 and any(c.isalnum() or '\u4e00' <= c <= '\u9fff' for c in s):
        return s
    return None

def parse(b, depth=0, maxdepth=14, out=None):
    i = 0
    n = len(b)
    while i < n:
        try:
            key, i = rv(b, i)
        except Exception:
            return False
        f, w = key >> 3, key & 7
        if f == 0:
            return False
        if w == 0:
            v, i = rv(b, i)
            out.append("  " * depth + f"{f}: {v}")
        elif w == 1:
            if i + 8 > n: return False
            out.append("  " * depth + f"{f}: <64bit>"); i += 8
        elif w == 2:
            ln, i = rv(b, i)
            if i + ln > n: return False
            seg = b[i:i + ln]; i += ln
            s = printable(seg)
            if s is not None:
                out.append("  " * depth + f"{f}: {s!r}")
            else:
                if depth < maxdepth:
                    sub = []
                    if len(seg) > 0 and parse(seg, depth + 1, maxdepth, sub):
                        out.append("  " * depth + f"{f}: {{")
                        out.extend(sub)
                        out.append("  " * depth + "}")
                    else:
                        out.append("  " * depth + f"{f}: <{ln} bytes> {seg[:24].hex()}")
                else:
                    out.append("  " * depth + f"{f}: <{ln} bytes>")
        elif w == 5:
            if i + 4 > n: return False
            out.append("  " * depth + f"{f}: <32bit>"); i += 4
        else:
            return False
    return True

def dump(path, limit=400):
    b = open(path, "rb").read()
    out = []
    ok = parse(b, 0, 14, out)
    print(f"# {path}  {len(b)} bytes  proto_ok={ok}")
    for line in out[:limit]:
        print(line)

if __name__ == "__main__":
    dump(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 400)
