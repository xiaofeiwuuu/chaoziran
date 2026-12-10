#!/usr/bin/env python
"""
decode_match.py -- decode the real match capture (work/capture/match_frames/*.bin)
with the schema extracted from Unmarshal IL.

Frame layout (deduced from the transport impl `BDBKBDADEBP(byte[],int)` which reads
the first 4 bytes as `(channel << 16) | cmd`, both big-endian ushorts):

    00 03 03 54 | <protobuf message>
    ^chan ^cmd   ^ body
    chan=3, cmd=0x0354=852 = JJHDEAHPLBN::UGCScene

    cmd 852 -> JNEHOJNBJPA (场景实体 targetModify 批次)
    cmd 858 -> UGC2VoiceRecording (语音资源列表, 不在 schema)

Usage:
    .venv/bin/python work/proto/decode_match.py \
        [--frames work/capture/match_frames] [--out work/proto/match_decode.txt] [--quiet]
"""
import glob
import json
import os
import struct
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "work", "proto"))
from decode import Schema, Decoder, Msg  # noqa: E402

FRAMES = os.path.join(ROOT, "work", "capture", "match_frames")
OUT = os.path.join(ROOT, "work", "proto", "match_decode.txt")

CMD_TO_TYPE = {
    852: "JNEHOJNBJPA",        # UGCScene
}
ZIP_MAGIC = b"PK\x03\x04"


def enum_name(schema, enum_type, value):
    if not enum_type:
        return str(value)
    e = schema.raw.get("enums", {}).get(enum_type, {})
    return e.get(str(value), "%s(%s)" % (enum_type, value))


def field_meta(schema, tname, fname):
    f = schema.types.get(tname, {}).get("fields", {}).get(fname)
    return f or {}


def conv_attr_values(schema, key, scale, values):
    """Location-independent float conversion used by the game code:
       HDLOBBEFGHC::DPEHLJNLJOO shows  Vector3(long[2]/scale, long[3]/scale, long[4]/scale)
       DOOCDNGIFJB::BICLJPNJFDP shows  value * 1.0f / scale for every element."""
    if not values:
        return []
    div = float(scale) if scale else 1.0
    return [v / div for v in values]


class FrameReport:
    def __init__(self, schema, path):
        self.schema = schema
        self.path = path
        self.data = open(path, "rb").read()
        self.channel = struct.unpack(">H", self.data[0:2])[0] if len(self.data) >= 4 else None
        self.cmd = struct.unpack(">H", self.data[2:4])[0] if len(self.data) >= 4 else None
        self.body = self.data[4:]
        self.root = CMD_TO_TYPE.get(self.cmd)
        self.msg = None
        self.error = None
        if self.root:
            try:
                self.msg = Decoder(schema).decode(self.root, self.body)
            except Exception as e:  # noqa: BLE001
                self.error = str(e)

    def lines(self):
        out = []
        name = os.path.basename(self.path)
        out.append("=" * 100)
        out.append("FRAME %-22s %d bytes  channel=%s cmd=%s(%s)"
                   % (name, len(self.data), self.channel, self.cmd, self.cmd_name()))
        if self.error:
            out.append("  !! decode failed: %s" % self.error)
            return out
        if self.msg is None:
            out.append("  (no schema for this cmd; first 48 bytes: %s)"
                       % self.data[:48].hex())
            return out
        t = self.root
        if t == "JNEHOJNBJPA":
            out.extend(self._lines_jne())
        else:
            out.append("  root=%s keys=%s" % (t, list(self.msg.keys())))
        return out

    def cmd_name(self):
        names = {852: "UGCScene", 858: "UGC2VoiceRecording", 850: "SceneSync",
                 111: "SpaceSceneSync", 120: "ClimbingSceneSync"}
        return names.get(self.cmd, "?")

    # ------------------------------------------------------------------ #
    def _lines_jne(self):
        s, m = self.schema, self.msg
        out = []
        tick = m.get("GKIPPBNACMN", [0])[0]
        out.append("  JNEHOJNBJPA (MsgUGCScene)  tick/ver=%s  OLNGDFBPGGO=%s"
                   % (tick, m.get("OLNGDFBPGGO", [None])[0]))
        records = m.get("IPHHIBLGEOL", [])
        removed = m.get("KGHDONLJCDP", [])
        out.append("  records=%d  removed_ids=%s" % (len(records), removed[:20]))
        kinds = {}
        attr_hist = {}
        for r in records:
            meta3 = field_meta(s, "LNBBKEHAEEE", "HNBAFLEAHAE")
            kind = enum_name(s, meta3.get("enum"), r.get("HNBAFLEAHAE", [None])[0])
            kinds[kind] = kinds.get(kind, 0) + 1
            for a in r.get("CEHIKADCFOG", []):
                k = enum_name(s, field_meta(s, "JJHEEKENPFD", "HHNFGDKELPA").get("enum"),
                              a.get("HHNFGDKELPA", [None])[0])
                attr_hist[k] = attr_hist.get(k, 0) + 1
        out.append("  entity_kinds=%s" % dict(sorted(kinds.items())))
        out.append("  attr_keys=%s" % dict(sorted(attr_hist.items())))
        out.append("")
        for idx, r in enumerate(records):
            out.extend(self._record_lines(idx, r))
        return out

    def _record_lines(self, idx, r):
        s = self.schema
        out = []
        runtime_id = r.get("MGANIJPOKGJ", [None])[0]
        layout_id = r.get("GBKPIAPPCME", [None])[0]
        kind = enum_name(s, field_meta(s, "LNBBKEHAEEE", "HNBAFLEAHAE").get("enum"),
                         r.get("HNBAFLEAHAE", [None])[0])
        tag2 = ""
        if layout_id is not None:
            tag2 = (" layoutEntityId=%s" % layout_id) if kind in ("Item", "MoveItem") \
                   else (" uid=%s" % layout_id)
        out.append("  [%02d] runtimeId=%s%s kind=%s" % (idx, runtime_id, tag2, kind))
        for a in r.get("CEHIKADCFOG", []):
            key = enum_name(s, field_meta(s, "JJHEEKENPFD", "HHNFGDKELPA").get("enum"),
                            a.get("HHNFGDKELPA", [None])[0])
            scale = a.get("LDIPJIKLJFH", [0])[0]
            values = []
            for v in a.get("JHBODKBIJPF", []):
                if isinstance(v, list):
                    values.extend(v)
                else:
                    values.append(v)
            # decoder returns packed repeated as one list item per tag
            conv = conv_attr_values(s, key, scale, values)
            b = a.get("MAFBGJDPKPH", [None])[0]
            extra = ""
            if b is not None:
                extra = " bytes=%s%s" % (b[:60], "..." if len(b) > 60 else "")
            vtxt = values[:12]
            out.append("       attr %-14s scale=%-6s raw=%s%s"
                       % (key, scale, vtxt, (" -> " + str([round(x, 3) for x in conv[:12]]))
                          if values and scale else ""))
            if extra:
                out.append("            %s" % extra)
        return out


def main(argv):
    frames_dir = FRAMES
    out_path = OUT
    quiet = "--quiet" in argv
    i = 1
    while i < len(argv):
        if argv[i] == "--frames":
            frames_dir = argv[i + 1]; i += 2
        elif argv[i] == "--out":
            out_path = argv[i + 1]; i += 2
        else:
            i += 1
    schema = Schema()
    paths = sorted(glob.glob(os.path.join(frames_dir, "*.bin")))
    if not paths:
        print("no frames in %s" % frames_dir, file=sys.stderr)
        return 2
    all_lines = []
    all_lines.append("对局抓包解码（cmd 852 = UGCScene / 场景实体属性同步）")
    all_lines.append("frames: %s" % ", ".join(os.path.basename(p) for p in paths))
    all_lines.append("schema: work/proto/schema.json (types=%d, fields=%d, enums=%d)"
                     % (len(schema.types), sum(len(t["fields"]) for t in schema.types.values()),
                        len(schema.raw.get("enums", {}))))
    all_lines.append("")
    reports = []
    for p in paths:
        rep = FrameReport(schema, p)
        reports.append(rep)
        all_lines.extend(rep.lines())

    # ---- aggregate: positions over all frames ----
    all_lines.append("")
    all_lines.append("=" * 100)
    all_lines.append("AGGREGATE")
    all_lines.append("=" * 100)
    positions = []
    spawn_attrs = 0
    runtime_ids = set()
    layout_ids = set()
    total_records = 0
    for rep in reports:
        if not rep.msg or rep.root != "JNEHOJNBJPA":
            continue
        for r in rep.msg.get("IPHHIBLGEOL", []):
            total_records += 1
            rid = r.get("MGANIJPOKGJ", [None])[0]
            lid = r.get("GBKPIAPPCME", [None])[0]
            if rid is not None:
                runtime_ids.add(rid)
            if lid is not None:
                layout_ids.add(lid)
            for a in r.get("CEHIKADCFOG", []):
                k = a.get("HHNFGDKELPA", [None])[0]
                if k == 307:
                    spawn_attrs += 1
                if k == 1:  # Position
                    scale = a.get("LDIPJIKLJFH", [0])[0] or 1000
                    vals = []
                    for v in a.get("JHBODKBIJPF", []):
                        vals.extend(v if isinstance(v, list) else [v])
                    if len(vals) >= 3:
                        positions.append(tuple(round(v / float(scale), 3) for v in vals[:3]))
    all_lines.append("frames=%d  records=%d  runtime_ids=%d  layout_entity_ids=%d"
                     % (len(reports), total_records, len(runtime_ids), len(layout_ids)))
    all_lines.append("UGC2PrefabId(307) attrs found = %d "
                     "(0 -> 这批不是 spawn/布局, 只是状态同步；"
                     "布局来自 GJIPJDLMBIB 经 RPC/zip 的另一条连接)" % spawn_attrs)
    all_lines.append("Position attrs = %d" % len(positions))
    if positions:
        xs = [p[0] for p in positions]; ys = [p[1] for p in positions]; zs = [p[2] for p in positions]
        all_lines.append("  x range [%.2f, %.2f]  y range [%.2f, %.2f]  z range [%.2f, %.2f]"
                         % (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)))
        all_lines.append("  first 12 positions (meters, long[]/scale):")
        for p in positions[:12]:
            all_lines.append("    %s" % (p,))
    text = "\n".join(all_lines)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w") as f:
        f.write(text + "\n")
    if not quiet:
        print(text[:6000])
        print("\n... (full output: %s)" % out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
