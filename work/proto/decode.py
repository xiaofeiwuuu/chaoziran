#!/usr/bin/env python
"""
decode.py -- decode the game's protobuf-like wire payloads using schema.json
(produced by work/proto/extract_schema.py from the hybrid-CLR Unmarshal IL).

Wire format recap (see schema.json / REPORT.md):
    tag = (field_number << 3) | wire
    wire 0 -> plain varint            (uint/int/ulong/long/bool/enum)
    wire 2 -> length-delimited        (nested message / UTF-8 string / packed scalars / map block)
    wire 5 -> zigzag varint           (sint32, and float = round(v*100) zigzag)
    repeated scalars are packed by the writer (wire 2 + length + raw varints);
    the reader also accepts the unpacked form (one tag per element, wire 0, or wire 5 for floats).

Usage
-----
  # one payload (binary file), known root type
  .venv/bin/python work/proto/decode.py --type GJIPJDLMBIB payload.bin

  # payload given as hex text (spaces / 0x / newlines all fine)
  .venv/bin/python work/proto/decode.py --type PICEAFBKICC --hex "0a 06 08 01 12 00"

  # pcap / pcapng capture: try to decode every UDP payload with the given root type
  .venv/bin/python work/proto/decode.py --type GJIPJDLMBIB capture.pcap [--port 4000]

  # list the types present in the schema
  .venv/bin/python work/proto/decode.py --list-types

  # acceptance test: build sample payloads, encode them like the game does,
  # decode them back and compare
  .venv/bin/python work/proto/decode.py --self-test

Design: schema.json maps
    types[<Type>].fields[<FieldName>] = {tag, wire, type, repeated, scale?, key_type?, value_type?}
The decoder is schema-driven; unknown tags are preserved as raw hex ("#unknown_<tag>").
"""
import json
import os
import struct
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
SCHEMA_PATH = os.path.join(ROOT, "work", "proto", "schema.json")


# --------------------------------------------------------------------------- #
# primitive helpers
# --------------------------------------------------------------------------- #
def read_varint(buf, pos, end):
    val = 0
    shift = 0
    while True:
        if pos >= end:
            raise ValueError("varint truncated at %d" % pos)
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7
        if shift > 70:
            raise ValueError("varint too long")


def zigzag32(v):
    return (v >> 1) ^ -(v & 1)


def zigzag64(v):
    return (v >> 1) ^ -(v & 1)


def signed32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def signed64(v):
    v &= 0xFFFFFFFFFFFFFFFF
    return v - (1 << 64) if v & 0x8000000000000000 else v


class Msg(dict):
    """decoded message; keeps its schema type name for pretty printing"""
    msg_type = "?"


ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def maybe_zstd(payload):
    """big packets are zstd-compressed at the transport layer (per native-side RE)"""
    if payload[:4] != ZSTD_MAGIC:
        return payload, False
    try:
        import zstandard  # type: ignore
        return zstandard.ZstdDecompressor().decompress(payload), True
    except Exception:
        pass
    try:
        from compression import zstd as _zstd  # type: ignore  (python >= 3.14)
        return _zstd.decompress(payload), True
    except Exception as e:  # noqa: BLE001
        print("!! zstd payload detected but no decompressor: %s" % e, file=sys.stderr)
        return payload, False


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class Schema:
    def __init__(self, path=SCHEMA_PATH):
        with open(path) as f:
            self.raw = json.load(f)
        self.types = self.raw["types"]
        self._index = {}
        for t, spec in self.types.items():
            idx = {}
            for name, f in spec["fields"].items():
                idx[f["tag"]] = dict(f, name=name)
            self._index[t] = idx

    def type_of(self, t):
        return t in self.types

    def fields(self, t):
        return self._index.get(t, {})

    def names(self):
        return sorted(self.types)


# --------------------------------------------------------------------------- #
# decoder
# --------------------------------------------------------------------------- #
class Decoder:
    def __init__(self, schema):
        self.s = schema

    # -- value conversion --------------------------------------------------- #
    def scalar(self, f, raw, wire):
        typ = f.get("type")
        if typ == "bool":
            return raw != 0
        if typ == "float" or typ == "double":
            if wire == 5:                      # zigzag compressed float
                scale = f.get("scale", 100.0)
                return zigzag32(raw) / scale if typ == "float" else zigzag64(raw) / scale
            if typ == "double":
                return float(raw)
            return float(raw)                  # plain (uint->float path, unused in practice)
        if typ == "sint32":
            return zigzag32(raw) if wire == 5 else signed32(raw)
        if typ == "sint64":
            return zigzag64(raw) if wire == 5 else signed64(raw)
        if typ == "enum":
            return raw
        if typ == "int":
            return signed32(raw)
        if typ == "long":
            return signed64(raw)
        if typ == "ushort":
            return raw & 0xFFFF
        if typ == "uint":
            return raw & 0xFFFFFFFF
        return raw                              # ulong / fallback

    def packed_values(self, f, buf, pos, end):
        out = []
        while pos < end:
            raw, pos = read_varint(buf, pos, end)
            out.append(self.scalar(f, raw, 5 if f.get("type") in ("float", "sint32", "sint64") else 0))
        return out

    def map_block(self, f, buf, pos, end):
        key_t = f.get("key_type", "uint")
        val_t = f.get("value_type")
        kf = {"type": key_t if key_t in ("uint", "ulong", "int", "long", "string", "bool") else "uint",
              "wire": 0}
        key = None
        value = None
        while pos < end:
            tag, pos = read_varint(buf, pos, end)
            fn, wire = tag >> 3, tag & 7
            if fn == 1:
                if key_t == "string":
                    ln, pos = read_varint(buf, pos, end)
                    key = buf[pos:pos + ln].decode("utf-8", "replace")
                    pos += ln
                else:
                    raw, pos = read_varint(buf, pos, end)
                    key = self.scalar(kf, raw, wire)
            elif fn == 2 and val_t and self.s.type_of(val_t):
                ln, pos = read_varint(buf, pos, end)
                value = self.message(val_t, buf, pos, pos + ln)
                pos += ln
            else:
                pos = self.skip(buf, pos, wire, end)
        return {"key": key, "value": value}

    def skip(self, buf, pos, wire, end):
        if wire == 0:
            _v, pos = read_varint(buf, pos, end)
            return pos
        if wire == 1:
            return min(pos + 8, end)
        if wire == 2:
            ln, pos = read_varint(buf, pos, end)
            return min(pos + ln, end)
        if wire == 5:
            # the game's generic skip treats wire 5 as fixed32, but message bodies use
            # it for a zigzag varint: try varint first, fall back to +4.
            try:
                _v, p2 = read_varint(buf, pos, end)
                return p2
            except ValueError:
                return min(pos + 4, end)
        return end

    # -- message ------------------------------------------------------------ #
    def message(self, tname, buf, pos, end):
        fields = self.s.fields(tname)
        out = Msg()
        out.msg_type = tname
        while pos < end:
            tag, pos = read_varint(buf, pos, end)
            fn, wire = tag >> 3, tag & 7
            f = fields.get(fn)
            if f is None:
                start = pos
                pos = self.skip(buf, pos, wire, end)
                out.setdefault("#unknown_tag_%d" % fn, []).append(
                    {"wire": wire, "raw": bytes(buf[start:pos]).hex()})
                continue
            name = f["name"]
            if wire == 0 or wire == 5:
                raw, pos = read_varint(buf, pos, end)
                val = self.scalar(f, raw, wire)
            elif wire == 2:
                ln, pos = read_varint(buf, pos, end)
                sub_end = pos + ln
                if sub_end > end:
                    out.setdefault(name, []).append("--truncated--")
                    break
                typ = f.get("type")
                if typ == "string":
                    val = buf[pos:sub_end].decode("utf-8", "replace")
                elif typ == "bytes":
                    val = buf[pos:sub_end].hex()
                elif typ == "map":
                    val = self.map_block(f, buf, pos, sub_end)
                elif typ and self.s.type_of(typ):
                    val = self.message(typ, buf, pos, sub_end)
                elif f.get("repeated") and typ not in ("string", None):
                    val = self.packed_values(f, buf, pos, sub_end)
                else:
                    val = {"#bytes": bytes(buf[pos:sub_end]).hex()}
                pos = sub_end
            else:
                start = pos
                pos = self.skip(buf, pos, wire, end)
                out.setdefault(name, []).append(
                    {"wire": wire, "raw": bytes(buf[start:pos]).hex()})
                continue
            out.setdefault(name, []).append(val)
        return out

    def decode(self, tname, buf, start=0, end=None):
        if end is None:
            end = len(buf)
        if not self.s.type_of(tname):
            raise SystemExit("type %r not in schema (try --list-types)" % tname)
        return self.message(tname, buf, start, end)


# --------------------------------------------------------------------------- #
# writer-side encoder (mirrors the game's MarshalTo; used by --self-test and to
# build sample payloads).  Zero/empty fields are skipped like the game does.
# --------------------------------------------------------------------------- #
def enc_varint(v):
    v &= 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def enc_zigzag32(v):
    v = int(v)
    return (v << 1) ^ (v >> 31) & 0xFFFFFFFF if v < 0 else (v << 1)


def zigzag_encode32(v):
    v = int(round(v))
    return ((v << 1) ^ (v >> 31)) & 0xFFFFFFFF


def zigzag_encode64(v):
    v = int(v)
    return ((v << 1) ^ (v >> 63)) & 0xFFFFFFFFFFFFFFFF


def encode_message(schema, tname, values):
    """values: {field_name: value or [values]}; returns bytes (writer style)"""
    spec = schema.types[tname]["fields"]
    out = bytearray()
    for name, f in spec.items():
        if name not in values:
            continue
        val = values[name]
        tag = (f["tag"] << 3) | f["wire"]
        typ = f.get("type")
        if f.get("repeated"):
            items = val if isinstance(val, list) else [val]
            if typ == "map":
                for it in items:
                    body = bytearray()
                    kt = f.get("key_type", "uint")
                    if kt == "string":
                        kb = it["key"].encode()
                        body += enc_varint((1 << 3) | 2) + enc_varint(len(kb)) + kb
                    else:
                        body += enc_varint((1 << 3) | 0) + enc_varint(int(it["key"]))
                    vb = encode_message(schema, f["value_type"], it["value"])
                    body += enc_varint((2 << 3) | 2) + enc_varint(len(vb)) + vb
                    out += enc_varint(tag) + enc_varint(len(body)) + bytes(body)
            elif typ and schema.type_of(typ):
                for it in items:
                    body = encode_message(schema, typ, it)
                    out += enc_varint(tag) + enc_varint(len(body)) + body
            else:
                # packed scalars: length-delimited block of raw varints
                body = bytearray()
                for it in items:
                    if typ == "float":
                        body += enc_varint(zigzag_encode32(float(it) * 100))
                    elif typ == "sint32":
                        body += enc_varint(zigzag_encode32(it))
                    elif typ == "sint64":
                        body += enc_varint(zigzag_encode64(it))
                    else:
                        body += enc_varint(int(it))
                out += enc_varint(tag) + enc_varint(len(body)) + bytes(body)
            continue
        if val is None:
            continue
        # the game's writer skips zero/empty scalars (brfalse / ble guards)
        if not isinstance(val, (list, dict)) and not f.get("repeated"):
            if val in (0, 0.0, False, ""):
                continue
        if typ == "string":
            b = val.encode()
            out += enc_varint(tag) + enc_varint(len(b)) + b
        elif typ and schema.type_of(typ):
            body = encode_message(schema, typ, val)
            out += enc_varint(tag) + enc_varint(len(body)) + body
        elif typ == "float":
            z = int(round(float(val) * 100))
            out += enc_varint(tag) + enc_varint(zigzag_encode32(z))
        elif typ == "sint32":
            out += enc_varint(tag) + enc_varint(zigzag_encode32(val))
        elif typ == "sint64":
            out += enc_varint(tag) + enc_varint(zigzag_encode64(val))
        elif typ == "bool":
            out += enc_varint(tag) + enc_varint(1 if val else 0)
        elif typ in ("int",):
            out += enc_varint(tag) + enc_varint(int(val) & 0xFFFFFFFFFFFFFFFF)
        elif typ in ("long",):
            out += enc_varint(tag) + enc_varint(int(val) & 0xFFFFFFFFFFFFFFFF)
        else:
            out += enc_varint(tag) + enc_varint(int(val))
    return bytes(out)


# --------------------------------------------------------------------------- #
# pretty printer
# --------------------------------------------------------------------------- #
def fmt_scalar(v):
    if isinstance(v, float):
        return ("%.3f" % v).rstrip("0").rstrip(".") if v != int(v) else "%.1f" % v
    return str(v)


def print_tree(tname, msg, indent=0, max_items=12, label=None):
    pad = "  " * indent
    mt = getattr(msg, "msg_type", tname if isinstance(tname, str) else "?")
    if label is not None:
        shown = "%s: %s" % (label, mt)
    else:
        shown = mt
    print("%s%s {" % (pad, shown))
    for name, vals in msg.items():
        if name.startswith("#unknown"):
            for v in vals:
                print("%s  %-28s wire=%s raw=%s" % (pad, name, v["wire"], v["raw"][:60]))
            continue
        for v in vals:
            if isinstance(v, dict) and ("key" in v or "#bytes" in v or "wire" in v):
                if "key" in v:
                    print("%s  %-28s map key=%s" % (pad, name, fmt_scalar(v["key"])))
                    if isinstance(v["value"], dict):
                        print_tree(tname, v["value"], indent + 2, max_items, label="(value)")
                else:
                    print("%s  %-28s %s" % (pad, name, v))
            elif isinstance(v, dict):
                print_tree(tname, v, indent + 1, max_items, label=name)
            elif isinstance(v, list):
                print("%s  %-28s [%d] = [" % (pad, name, len(v)))
                for it in v[:max_items]:
                    if isinstance(it, dict):
                        print_tree(tname, it, indent + 2, max_items, label="(item)")
                    else:
                        print("%s    %s" % (pad, fmt_scalar(it)))
                if len(v) > max_items:
                    print("%s    ... +%d more" % (pad, len(v) - max_items))
                print("%s  ]" % pad)
            else:
                print("%s  %-28s %s" % (pad, name, fmt_scalar(v)))
    print("%s}" % pad)


# --------------------------------------------------------------------------- #
# pcap handling
# --------------------------------------------------------------------------- #
def iter_pcap_udp(path, want_port=None):
    data = open(path, "rb").read()
    if len(data) < 24:
        raise SystemExit("not a pcap file (too short)")
    magic = struct.unpack("<I", data[:4])[0]
    if magic in (0xA1B2C3D4, 0xA1B23C4D):
        endian, nano = "<", magic == 0xA1B23C4D
    elif magic in (0xD4C3B2A1, 0x4D3CB2A1):
        endian, nano = ">", magic == 0x4D3CB2A1
    else:
        raise SystemExit("unsupported capture format (magic=0x%08x); pcap classic only" % magic)
    header = struct.unpack(endian + "IHHIIII", data[:24])
    linktype = header[6]
    pos = 24
    n = 0
    while pos + 16 <= len(data):
        ts_sec, ts_usec, incl_len, orig_len = struct.unpack(endian + "IIII", data[pos:pos + 16])
        pos += 16
        pkt = data[pos:pos + incl_len]
        pos += incl_len
        n += 1
        ip = None
        if linktype == 1 and len(pkt) >= 14:            # Ethernet
            ethertype = struct.unpack(">H", pkt[12:14])[0]
            if ethertype == 0x0800:
                ip = pkt[14:]
            elif ethertype == 0x8100 and len(pkt) >= 18:  # VLAN
                ip = pkt[18:]
        elif linktype == 101:                            # raw IP
            ip = pkt
        if ip is None or len(ip) < 20:
            continue
        vihl = ip[0]
        if (vihl >> 4) != 4:
            continue
        ihl = (vihl & 0xF) * 4
        if ip[9] != 17:                                  # UDP
            continue
        udp = ip[ihl:]
        if len(udp) < 8:
            continue
        sport, dport, ulen = struct.unpack(">HHH", udp[:6])
        payload = udp[8:8 + max(0, ulen - 8)]
        if want_port is not None and want_port not in (sport, dport):
            continue
        yield {"no": n, "ts": ts_sec, "sport": sport, "dport": dport, "payload": payload}


# --------------------------------------------------------------------------- #
# self test
# --------------------------------------------------------------------------- #
def self_test(schema):
    dec = Decoder(schema)
    samples = {}

    pos = {"KJJAIIOLENN": 1.23, "OAODCIEKHAH": -4.5, "CFHCKMCEDLN": 0.0}
    box = {"HOCJJPLIFDP": pos, "PDOHCABMOBA": {"KJJAIIOLENN": 2.0, "OAODCIEKHAH": 2.0, "CFHCKMCEDLN": 2.0},
           "CHFJOPHBKOF": {"KJJAIIOLENN": 0.0, "OAODCIEKHAH": 90.0, "CFHCKMCEDLN": 0.0}}
    region = {"PBNJGHJGPLN": 1001, "CNGBNLHJIGP": [box]}
    entity = {"GBKPIAPPCME": 7, "PBNJGHJGPLN": 1001,
              "HOCJJPLIFDP": pos,
              "IKDJIBBHJEA": {"KJJAIIOLENN": 0.0, "OAODCIEKHAH": 45.0, "CFHCKMCEDLN": 0.0},
              "PDOHCABMOBA": {"KJJAIIOLENN": 1.0, "OAODCIEKHAH": 1.0, "CFHCKMCEDLN": 1.0},
              "EHDOEHGAENH": 40, "EEEPOMNPBPJ": "room_A"}
    gj = {"NCJFJOMJNMB": 1234567890123, "ACOLFNGKECM": 1201,
          "POBAKKDMNIK": [region], "KMMNMELFDOI": [entity]}
    item = {"PBNJGHJGPLN": 5001, "CKCNKBEDOCP": 2, "HOCJJPLIFDP": pos,
            "HNKJELOAOII": 1700000000000, "EBHOJNIAOOE": 88}
    samples["GJIPJDLMBIB"] = gj
    samples["AJOKJHNCMBN"] = region
    samples["AMNONEIIFBN"] = box
    samples["MCOEAHEDKEH"] = entity
    samples["ALGJAAOLALO"] = item
    samples["PICEAFBKICC"] = {"LMONBGJIJIG": [item]}
    samples["LIBGBDELKHA"] = {"FDKIKALHDON": [item]}
    samples["DJEMNPPNBAJ"] = pos

    outdir = os.path.join(os.path.dirname(SCHEMA_PATH), "samples")
    os.makedirs(outdir, exist_ok=True)
    fails = 0
    for t, values in samples.items():
        payload = encode_message(schema, t, values)
        with open(os.path.join(outdir, t + ".bin"), "wb") as f:
            f.write(payload)
        decoded = dec.decode(t, payload)
        print("\n== %s  (%d bytes)  hex=%s" % (t, len(payload), payload.hex()))
        print_tree(t, decoded)
        # ---- assertions ----
        def get(name):
            return decoded.get(name)
        if t == "DJEMNPPNBAJ":
            ok = abs(get("KJJAIIOLENN")[0] - 1.23) < 1e-6 and abs(get("OAODCIEKHAH")[0] + 4.5) < 1e-6
            # zero field is skipped by the writer
            ok = ok and "CFHCKMCEDLN" not in decoded
            if not ok:
                fails += 1
                print("!! DJEMNPPNBAJ mismatch")
        elif t == "AJOKJHNCMBN":
            ok = get("PBNJGHJGPLN")[0] == 1001
            ok = ok and get("CNGBNLHJIGP")[0]["HOCJJPLIFDP"][0]["KJJAIIOLENN"][0] == 1.23
            if not ok:
                fails += 1
                print("!! AJOKJHNCMBN mismatch")
        elif t == "MCOEAHEDKEH":
            ok = get("GBKPIAPPCME")[0] == 7 and get("PBNJGHJGPLN")[0] == 1001
            ok = ok and get("EEEPOMNPBPJ")[0] == "room_A"
            ok = ok and get("EHDOEHGAENH")[0] == 40
            ok = ok and abs(get("HOCJJPLIFDP")[0]["OAODCIEKHAH"][0] + 4.5) < 1e-6
            if not ok:
                fails += 1
                print("!! MCOEAHEDKEH mismatch")
        elif t == "GJIPJDLMBIB":
            ok = get("NCJFJOMJNMB")[0] == 1234567890123
            ok = ok and get("ACOLFNGKECM")[0] == 1201
            ok = ok and get("POBAKKDMNIK")[0]["PBNJGHJGPLN"][0] == 1001
            ok = ok and get("KMMNMELFDOI")[0]["EEEPOMNPBPJ"][0] == "room_A"
            ok = ok and get("KMMNMELFDOI")[0]["G"] if False else ok
            if not ok:
                fails += 1
                print("!! GJIPJDLMBIB mismatch")
        elif t == "ALGJAAOLALO":
            ok = get("PBNJGHJGPLN")[0] == 5001 and get("HNKJELOAOII")[0] == 1700000000000
            ok = ok and get("EBHOJNIAOOE")[0] == 88
            if not ok:
                fails += 1
                print("!! ALGJAAOLALO mismatch")
        elif t in ("PICEAFBKICC", "LIBGBDELKHA"):
            fld = "LMONBGJIJIG" if t == "PICEAFBKICC" else "FDKIKALHDON"
            ok = get(fld)[0]["PBNJGHJGPLN"][0] == 5001
            if not ok:
                fails += 1
                print("!! %s mismatch" % t)
    print("\n%s  (%d/%d samples passed)" % ("SELF-TEST PASS" if fails == 0 else "SELF-TEST FAILED: %d" % fails,
                                            len(samples) - fails, len(samples)))
    print("sample payloads written to %s" % outdir)
    return 0 if fails == 0 else 1


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #
def hex_to_bytes(s):
    s = s.strip()
    s = s.replace("\n", " ").replace("\t", " ")
    if s.lower().startswith("0x"):
        s = s[2:]
    parts = s.replace(",", " ").split()
    if len(parts) == 1 and len(parts[0]) > 2:
        # one long hex string
        h = parts[0]
        if h.lower().startswith("0x"):
            h = h[2:]
        return bytes.fromhex(h)
    return bytes(int(p, 16) if p.lower().startswith("0x") is False else int(p, 16) for p in parts)


def main(argv):
    schema = Schema()
    args = argv[1:]
    if "--self-test" in args:
        return self_test(schema)
    if "--list-types" in args:
        for t in schema.names():
            print("%-22s %d fields" % (t, len(schema.types[t]["fields"])))
        return 0
    want_json = "--json" in args
    args = [a for a in args if a != "--json"]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    tname = None
    port = None
    hexstr = None
    skip = 0
    show_header = False
    files = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--type":
            tname = args[i + 1]
            i += 2
        elif a == "--port":
            port = int(args[i + 1])
            i += 2
        elif a == "--hex":
            hexstr = args[i + 1]
            i += 2
        elif a == "--skip":
            skip = int(args[i + 1])
            i += 2
        elif a == "--show-header":
            show_header = True
            i += 1
        else:
            files.append(a)
            i += 1
    if tname is None:
        print("error: --type <TypeName> is required", file=sys.stderr)
        return 2
    dec = Decoder(schema)
    payloads = []
    if hexstr is not None:
        payloads.append(("hex", hex_to_bytes(hexstr)))
    for path in files:
        data = open(path, "rb").read()
        if path.endswith((".pcap", ".pcapng")) or data[:4] in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4"):
            for u in iter_pcap_udp(path, port):
                payloads.append(("pkt#%d %d->%d" % (u["no"], u["sport"], u["dport"]), u["payload"]))
        else:
            payloads.append((path, data))
    if not payloads:
        print("nothing to decode", file=sys.stderr)
        return 2
    for label, payload in payloads:
        payload = bytes(payload)
        if show_header and len(payload) >= 4:
            hdr = int.from_bytes(payload[:4], "little")
            print("\n[header] %s  raw=%s  u32le=0x%08x  (channel=0x%04x cmd=%d)"
                  % (payload[:4].hex(), payload[:4].hex(), hdr, hdr >> 16, hdr & 0xFFFF))
        if skip:
            payload = payload[skip:]
        payload, was_zstd = maybe_zstd(payload)
        print("\n===== %s  (%d bytes%s) =====" % (label, len(payload), ", zstd" if was_zstd else ""))
        if not payload:
            print("!! empty payload")
            continue
        try:
            msg = dec.decode(tname, payload)
        except Exception as e:  # noqa: BLE001
            print("!! decode failed: %s" % e)
            print("   hex: %s" % bytes(payload).hex())
            continue
        if want_json:
            print(json.dumps(msg, indent=1, default=str))
        else:
            print_tree(tname, msg)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
