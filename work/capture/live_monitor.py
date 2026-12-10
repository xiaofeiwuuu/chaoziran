#!/usr/bin/env python3
"""Watch a growing pcap and report when game scene/protobuf messages appear."""
import sys, time, os, zstandard as zstd
sys.path.insert(0, "work/capture")
from decode_udp import read_pcap, parse_udp

PATH = sys.argv[1] if len(sys.argv) > 1 else "logs/udp.pcap"
d = zstd.ZstdDecompressor()
seen = 0
best = (0, None)

def frames(pkts, start):
    for i in range(start, len(pkts)):
        ts, pay = pkts[i]
        if pay[10:14] == b"\x28\xb5\x2f\xfd":
            try: raw = d.decompress(pay[10:], max_output_size=16_000_000)
            except Exception: continue
            yield i, raw

print("monitoring", PATH)
while True:
    try:
        pkts = [(ts, r[4]) for ts, p in read_pcap(PATH) if (r := parse_udp(p))]
    except Exception:
        pkts = []
    n = 0; hits = 0
    for i, raw in frames(pkts, 0):
        n += 1
        if len(raw) > best[0]:
            best = (len(raw), raw[:32].hex(" "))
        if b"\x8a\x02" in raw:
            hits += 1
    print("%s  pkts=%d  zstd_frames=%d  scene_tag_hits=%d  largest=%dB" % (time.strftime("%H:%M:%S"), len(pkts), n, hits, best[0]), flush=True)
    time.sleep(5)
