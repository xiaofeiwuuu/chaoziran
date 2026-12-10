#!/usr/bin/env python
"""
make_test_pcap.py -- build a classic pcap with fake UDP packets carrying the
sample payloads from work/proto/samples/, so decode.py's pcap path can be tested.

    .venv/bin/python work/proto/decode.py --self-test                       # writes samples
    .venv/bin/python work/proto/make_test_pcap.py                           # -> work/proto/samples/test.pcap
    .venv/bin/python work/proto/decode.py --type GJIPJDLMBIB work/proto/samples/test.pcap
"""
import os
import struct
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
SAMPLES = os.path.join(ROOT, "work", "proto", "samples")
OUT = os.path.join(SAMPLES, "test.pcap")

FRAME_NO = 0


def ip_checksum(hdr):
    s = 0
    for i in range(0, len(hdr), 2):
        s += (hdr[i] << 8) | (hdr[i + 1] if i + 1 < len(hdr) else 0)
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return (~s) & 0xFFFF


def udp_packet(payload, sport=40001, dport=40002, src="10.0.0.1", dst="10.0.0.2"):
    udp = struct.pack(">HHHH", sport, dport, 8 + len(payload), 0) + payload
    ihl = 20
    total = ihl + len(udp)
    iph = struct.pack(">BBHHHBBH4s4s", 0x45, 0, total, 0, 0, 64, 17, 0,
                      bytes(int(x) for x in src.split(".")),
                      bytes(int(x) for x in dst.split(".")))
    iph = iph[:10] + struct.pack(">H", ip_checksum(iph)) + iph[12:]
    eth = b"\x02\x00\x00\x00\x00\x02" + b"\x02\x00\x00\x00\x00\x01" + b"\x08\x00"
    return eth + iph + udp


def main():
    payloads = []
    for name in ("GJIPJDLMBIB", "PICEAFBKICC", "LIBGBDELKHA", "ALGJAAOLALO"):
        p = os.path.join(SAMPLES, name + ".bin")
        if not os.path.exists(p):
            print("missing sample %s (run decode.py --self-test first)" % p)
            return 2
        payloads.append((name, open(p, "rb").read()))
    with open(OUT, "wb") as f:
        # global header: magic, ver, tz, sigfigs, snaplen, linktype=1 (Ethernet)
        f.write(struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1))
        for i, (name, payload) in enumerate(payloads):
            frame = udp_packet(payload, sport=40001 + i, dport=40002 + i)
            f.write(struct.pack("<IIII", 1700000000 + i, 0, len(frame), len(frame)))
            f.write(frame)
    print("wrote %s (%d packets)" % (OUT, len(payloads)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
