#!/usr/bin/env python3
"""List flows in a pcap with protocol and 'protobuf-likeness' score."""
import sys, struct, collections
sys.path.insert(0, "work/capture")
from decode_udp import read_pcap, try_proto

def parse(pkt):
    if len(pkt) < 14: return None
    eth = struct.unpack(">H", pkt[12:14])[0]; o = 14
    if eth == 0x8100: o += 4; eth = struct.unpack(">H", pkt[o-2:o])[0]
    if eth != 0x0800: return None
    ihl = (pkt[o] & 0xf) * 4; proto = pkt[o+9]
    src = ".".join(map(str, pkt[o+12:o+16])); dst = ".".join(map(str, pkt[o+16:o+20]))
    if proto == 17:
        u = o + ihl; sp, dp, ul, _ = struct.unpack(">HHHH", pkt[u:u+8])
        return "udp", src, sp, dst, dp, pkt[u+8:u+ul]
    if proto == 6:
        t = o + ihl; sp, dp = struct.unpack(">HH", pkt[t:t+4])
        off = (pkt[t+12] >> 4) * 4; payload = pkt[t+off:]
        return "tcp", src, sp, dst, dp, payload
    return None

def score(pay):
    for off in range(0, min(16, len(pay))):
        r = try_proto(pay[off:])
        if r and len(r) >= 2:
            txt = sum(1 for f in r if f[1] == "bytes" and isinstance(f[2], str) and len(f[2]) > 3)
            return len(r) + txt * 5
    return 0

def main():
    path = sys.argv[1]
    agg = collections.defaultdict(lambda: [0, 0, 0])
    for ts, p in read_pcap(path):
        r = parse(p)
        if not r: continue
        proto, src, sp, dst, dp, pay = r
        k = (proto, src, sp, dst, dp)
        agg[k][0] += 1; agg[k][1] += len(pay); agg[k][2] += score(pay)
    rows = sorted(agg.items(), key=lambda kv: -kv[1][1])
    print("%-4s %-40s %6s %10s %8s" % ("proto", "flow", "pkts", "bytes", "score"))
    for (proto, src, sp, dst, dp), (n, b, s) in rows[:25]:
        print("%-4s %-40s %6d %10d %8d" % (proto, "%s:%d -> %s:%d" % (src, sp, dst, dp), n, b, s // max(n, 1)))

if __name__ == "__main__":
    main()
