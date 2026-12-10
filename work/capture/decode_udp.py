#!/usr/bin/env python3
"""Parse a pcap captured from the Mac hotspot, extract game UDP payloads,
strip the JeUdp frame header, zstd-decompress if flagged, and dump protobuf fields."""
import struct, sys, json, os, collections

def read_pcap(path):
    d = open(path, "rb").read()
    magic = d[:4]
    if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
        endian = "<"
    elif magic in (b"\xa1\xb2\xc3\xd4", b"\xa1\xb2\x3c\x4d"):
        endian = ">"
    else:
        raise SystemExit("not a pcap: %r" % magic)
    off = 24
    while off + 16 <= len(d):
        ts, tu, incl, orig = struct.unpack(endian + "IIII", d[off:off+16])
        off += 16
        pkt = d[off:off+incl]
        off += incl
        yield ts + tu / 1e6, pkt

def parse_udp(pkt):
    # Ethernet
    if len(pkt) < 14: return None
    eth = struct.unpack(">H", pkt[12:14])[0]
    o = 14
    if eth == 0x8100:
        o += 4; eth = struct.unpack(">H", pkt[o-2:o])[0]
    if eth != 0x0800: return None
    if len(pkt) < o + 20: return None
    ihl = (pkt[o] & 0x0f) * 4
    proto = pkt[o+9]
    if proto != 17: return None
    src = ".".join(str(b) for b in pkt[o+12:o+16])
    dst = ".".join(str(b) for b in pkt[o+16:o+20])
    u = o + ihl
    if len(pkt) < u + 8: return None
    sport, dport, ulen, csum = struct.unpack(">HHHH", pkt[u:u+8])
    payload = pkt[u+8:u+ulen]
    return src, sport, dst, dport, payload

def rv(b, i):
    r = 0; s = 0
    while True:
        if i >= len(b): raise ValueError
        x = b[i]; i += 1
        r |= (x & 0x7F) << s; s += 7
        if not x & 0x80: return r, i
        if s > 70: raise ValueError

def try_proto(b):
    """tolerant protobuf scan; returns (nfields, decoded list) or None"""
    i = 0; out = []
    try:
        while i < len(b):
            key, i = rv(b, i)
            f, w = key >> 3, key & 7
            if f == 0 or f > 2000: return None
            if w == 0:
                v, i = rv(b, i); out.append((f, "varint", v))
            elif w == 1:
                v = b[i:i+8]; i += 8
                if len(v) != 8: return None
                out.append((f, "64", v.hex()))
            elif w == 2:
                ln, i = rv(b, i)
                if i + ln > len(b): return None
                seg = b[i:i+ln]; i += ln
                txt = None
                try:
                    t = seg.decode("utf-8")
                    if t.isprintable() and t: txt = t
                except Exception:
                    pass
                out.append((f, "bytes", txt if txt else "<%dB>" % ln))
            elif w == 5:
                v = b[i:i+4]; i += 4
                if len(v) != 4: return None
                out.append((f, "32", struct.unpack("<f", v)[0]))
            else:
                return None
        return out if out else None
    except Exception:
        return None

def best_payload(b):
    best = None
    for off in range(0, min(0x20, len(b))):
        r = try_proto(b[off:])
        if r and (best is None or len(r) > len(best[1])):
            best = (off, r)
    return best

def main():
    path = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else "work/capture/decoded.txt"
    pkts = []
    for ts, p in read_pcap(path):
        r = parse_udp(p)
        if not r: continue
        src, sp, dst, dp, payload = r
        pkts.append((ts, src, sp, dst, dp, payload))
    print("udp packets:", len(pkts))
    by_flow = collections.Counter((src, sp, dst, dp) for _, src, sp, dst, dp, _ in pkts)
    for k, v in by_flow.most_common(10):
        print("  flow %s:%d -> %s:%d  %d pkts" % (k[0], k[1], k[2], k[3], v))
    with open(out, "w") as f:
        for ts, src, sp, dst, dp, payload in pkts:
            head = payload[:8].hex()
            bp = best_payload(payload)
            if bp:
                off, fields = bp
                f.write("%.3f %s:%d>%s:%d len=%d hdr=%s proto@%d fields=%d\n" % (ts, src, sp, dst, dp, len(payload), head, off, len(fields)))
                for fl in fields[:40]:
                    f.write("    %s\n" % (fl,))
            else:
                f.write("%.3f %s:%d>%s:%d len=%d hdr=%s raw=%s\n" % (ts, src, sp, dst, dp, len(payload), head, payload[:64].hex()))
    print("written", out)

if __name__ == "__main__":
    main()
