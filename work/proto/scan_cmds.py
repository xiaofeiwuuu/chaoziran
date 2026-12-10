#!/usr/bin/env python
"""
scan_cmds.py -- find the *layout* packet among captured UDP traffic.

Background (from UpdateScript_500.dll IL):
  * every transport payload starts with  ushort BE channel | ushort BE cmd  (the transport's
    receive method `BDBKBDADEBP(byte[],int)` reads exactly those 4 bytes, e.g. it special-cases
    channel==3 && cmd==852);
  * cmd 852 = JJHDEAHPLBN::UGCScene -> JNEHOJNBJPA (entity attribute sync; NOT layout);
  * the layout (map geometry + entity list + region boxes) is `GJIPJDLMBIB`, which the client
    fetches through the *RPC* connection (`LBNMINFDGJJ`):
        INFBPBDBHMH::DCJBLIPCIIL(JKMEFIGOPCK, cb)  -> RPC(module=22, cmd=16)
        response NBIGNJPAHJL { field1 = byte[] }    -> ZipHelper::UnZipBytes(byte[])  (ZIP!)
        -> FBJOEFHOEAH::JILKKNDIDFB(GJIPJDLMBIB, unzipped bytes)
    So a layout packet either contains a ZIP archive (PK\\x03\\x04) or can be fed directly
    to GJIPJDLMBIB::Unmarshal (tag1 = spaceId ulong, tag15 = entity list, tag33 = regions).

Usage:
  .venv/bin/python work/proto/scan_cmds.py work/capture/xxx.pcap
  .venv/bin/python work/proto/scan_cmds.py work/capture/match_frames/        # raw .bin frames
  .venv/bin/python work/proto/scan_cmds.py payload.bin --offset 0

Output: (channel,cmd) histogram, per-cmd guesses, and any *layout candidate* it can decode
(zip unwrap then GJIPJDLMBIB; direct GJIPJDLMBIB; or GJIPJDLMBIB nested in a byte[] field).
"""
import glob
import io
import json
import os
import struct
import sys
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "work", "proto"))
sys.path.insert(0, os.path.join(ROOT, "work", "capture"))
from decode import Schema, Decoder, iter_pcap_udp, maybe_zstd  # noqa: E402

ZIP_MAGIC = b"PK\x03\x04"

# cmd enum values seen in the code / capture
CMD_NAMES = {
    3: "Scene", 17: "RefreshScene", 19: "UpdateSceneObjs",
    111: "SpaceSceneSync", 120: "ClimbingSceneSync",
    850: "SceneSync", 851: "UGCMove", 852: "UGCScene", 853: "UGCHold",
    854: "UGCUI", 855: "UGC2StageChange", 856: "UGC2End", 857: "UGC2SingleEnd",
    858: "UGC2VoiceRecording", 859: "UGC2RoomGM", 860: "UGC2AIChat",
}
CMD_TO_TYPE = {852: "JNEHOJNBJPA"}
LAYOUT_CMDS = {850, 111, 120, 3, 17, 19}


def try_gjip(schema, dec, data):
    """try to decode `data` as GJIPJDLMBIB (or a wrapper whose field points at it)"""
    try:
        msg = dec.decode("GJIPJDLMBIB", data)
    except Exception:
        return None
    n_ent = len(msg.get("KMMNMELFDOI", []))
    n_reg = len(msg.get("POBAKKDMNIK", []))
    space = msg.get("NCJFJOMJNMB", [None])[0]
    # tolerate-parse means it will "succeed" on anything -> require real evidence
    if not (n_ent or n_reg or space):
        return None
    return {"kind": "GJIPJDLMBIB", "spaceId": space,
            "entities": n_ent, "regions": n_reg, "size": len(data)}


def unzip_bytes(data):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        names = z.namelist()
        if not names:
            return None, None
        inner = z.read(names[0])
        return inner, names[0]
    except Exception:
        return None, None


def analyse_payload(schema, payload, label):
    dec = Decoder(schema)
    out = []
    raw, was_zstd = maybe_zstd(payload)
    if was_zstd:
        out.append("  %s: zstd payload -> %d bytes" % (label, len(raw)))
    # --- header guesses at several offsets (transport header before the 4-byte chan/cmd) ---
    best = None
    for off in range(0, min(17, max(1, len(raw) - 4))):
        if off + 4 > len(raw):
            break
        chan = struct.unpack(">H", raw[off:off + 2])[0]
        cmd = struct.unpack(">H", raw[off + 2:off + 4])[0]
        if cmd not in CMD_NAMES:
            continue
        body = raw[off + 4:]
        root = CMD_TO_TYPE.get(cmd)
        ok = None
        if root:
            try:
                m = dec.decode(root, body)
                ok = "%d records" % len(m.get("IPHHIBLGEOL", []))
            except Exception:
                ok = "decode failed"
        best = (off, chan, cmd, len(body), ok)
        break
    if best:
        off, chan, cmd, blen, ok = best
        out.append("  %s: header@%d channel=%d cmd=%d(%s) body=%d bytes %s"
                   % (label, off, chan, cmd, CMD_NAMES.get(cmd, "?"), blen, ok or ""))
    else:
        out.append("  %s: len=%d no known (channel,cmd) header; first8=%s"
                   % (label, len(raw), raw[:8].hex()))
        # still look for a zipped / direct layout payload
        hit = try_gjip(schema, dec, raw)
        if hit:
            out.append("  *** LAYOUT CANDIDATE (direct GJIPJDLMBIB): %s" % hit)
        pos = raw.find(ZIP_MAGIC)
        if pos >= 0:
            inner, name = unzip_bytes(raw[pos:])
            if inner:
                hit = try_gjip(schema, dec, inner)
                out.append("  ZIP@%d entry=%s inner=%d  %s"
                           % (pos, name, len(inner), ("*** LAYOUT: %s" % hit) if hit else ""))
        return out

    body = raw[best[0] + 4:]
    # --- layout candidates -------------------------------------------------
    # 1) direct GJIPJDLMBIB
    hit = try_gjip(schema, dec, body)
    if hit:
        out.append("  *** LAYOUT CANDIDATE (direct GJIPJDLMBIB): %s" % hit)
    # 2) ZIP anywhere (RPC response carries a zipped GJIPJDLMBIB in a byte[] field)
    pos = raw.find(ZIP_MAGIC)
    while pos >= 0:
        inner, name = unzip_bytes(raw[pos:])
        if inner:
            hit = try_gjip(schema, dec, inner)
            out.append("  ZIP@%d entry=%s inner=%d bytes  %s"
                       % (pos, name, len(inner), ("*** LAYOUT: %s" % hit) if hit else "(not GJIPJDLMBIB)"))
            break
        pos = raw.find(ZIP_MAGIC, pos + 1)
    return out


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 0
    schema = Schema()
    target = argv[1]
    hist = {}
    lines = []
    payloads = []          # (label, payload)
    if os.path.isdir(target):
        for p in sorted(glob.glob(os.path.join(target, "*.bin"))):
            d = open(p, "rb").read()
            chan = struct.unpack(">H", d[0:2])[0]
            cmd = struct.unpack(">H", d[2:4])[0]
            payloads.append((os.path.basename(p), d))
    elif target.endswith((".pcap", ".pcapng")):
        for u in iter_pcap_udp(target):
            payloads.append(("pkt#%d %d->%d" % (u["no"], u["sport"], u["dport"]), u["payload"]))
    else:
        payloads.append((os.path.basename(target), open(target, "rb").read()))

    for label, payload in payloads:
        d = payload
        raw, _ = maybe_zstd(d)
        if len(raw) >= 4:
            chan = struct.unpack(">H", raw[0:2])[0]
            cmd = struct.unpack(">H", raw[2:4])[0]
            hist[(chan, cmd)] = hist.get((chan, cmd), 0) + 1
        lines.extend(analyse_payload(schema, d, label))

    print("payloads=%d" % len(payloads))
    print("\n(channel,cmd) histogram:")
    for (chan, cmd), n in sorted(hist.items(), key=lambda kv: -kv[1]):
        print("   channel=%-5d cmd=%-5d %-22s x%d" % (chan, cmd, CMD_NAMES.get(cmd, "?"), n))
    print("\nanalysis:")
    for l in lines:
        print(l)
    if not hist:
        print("\n(no 4-byte channel/cmd header found -- check whether the capture still has the "
              "JeUdp frame header: byte0 checksum, byte1 flags, u16 seq, u32 time, u16 ackSeq, "
              "payload starts at 0x0a)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
