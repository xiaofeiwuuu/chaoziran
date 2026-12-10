#!/usr/bin/env python
"""
extract_schema.py -- reverse-engineer the game's protobuf-like wire schema from
the Unmarshal IL of the HybridCLR hot-update assembly (UpdateScript_500.dll).

Wire format (derived from the generated reader OJMBCHDDDII and the writer
GKDEKMCHECF; both agree):

    tag  = (field_number << 3) | wire   -- standard protobuf varint tag
    wire 0 -> plain varint              (uint / ulong / int / long / bool / enum)
    wire 2 -> length-delimited          (nested message / UTF-8 string / map entry block)
    wire 5 -> ZIGZAG varint             (sint32, and float encoded as round(v*100) then zigzag)

    * varint reader        : OJMBCHDDDII::DGBMDMPILIN(byte[], byref int, byref T, int)
    * length + submessage  : T::FNMFCIKDGIO(byte[], int, int), end = pos + len
    * string               : length + System.Text.Encoding.GetString
    * zigzag32             : OJMBCHDDDII::KKDKCMNIICK(uint) -> int   ((v>>1) ^ -(v&1))
    * zigzag64             : OJMBCHDDDII::ELHACHJAJME(ulong) -> long
    * map entry            : inner tags 1 = key (varint or string), 2 = value (message);
                             Dictionary`2<K,V>::set_Item
    * unknown field        : OJMBCHDDDII::IELENGBLHHL(byte[], int, int)  (skip according to
                             *protobuf-standard* wire numbers: 0 varint,1 +8,2 len,3 group)

NOTE: the generic skip helper treats wire 5 as fixed32 (+4 bytes) while the message
readers treat wire 5 as a zigzag varint -- a codegen inconsistency. Since no Unmarshal
ever calls the fixed32 reader (ECBELOEMIHF), wire 5 in message bodies is always zigzag.

Usage:
    .venv/bin/python work/proto/extract_schema.py             # writes work/proto/schema.json
    .venv/bin/python work/proto/extract_schema.py --verbose   # + per-type field digest on stdout

Read-only reuse of work/dll/cache/*.pkl (built by work/dll/build_cache.py).
"""
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "work", "dll"))
from dlib import Assembly  # noqa: E402

CACHE = os.path.join(ROOT, "work", "dll", "cache", "UpdateScript_500.pkl")
RAW = os.path.join(ROOT, "apk_extract", "dlls", "UpdateScript_500.dll")
OUT = os.path.join(ROOT, "work", "proto", "schema.json")

ROOTS = [
    "GJIPJDLMBIB",   # 场景/空间数据包（38 字段）：spaceId / 区域列表 / 实体列表 ...
    "AJOKJHNCMBN",   # 区域：uint PBNJGHJGPLN + List<AMNONEIIFBN>
    "AMNONEIIFBN",   # 区域盒：3 × DJEMNPPNBAJ
    "ALGJAAOLALO",   # MapItem 单条：ConfigId/BuffId/Pos/EndTime/PosId
    "PICEAFBKICC",   # MapItem 推送包（List<ALGJAAOLALO>）
    "LIBGBDELKHA",   # MapItem 推送包（List<ALGJAAOLALO>）
    "DJEMNPPNBAJ",   # 3 分量坐标（zigzag/100）
    "MCOEAHEDKEH",   # 场景实体（GJIPJDLMBIB.KMMNMELFDOI 的元素）
    "JNEHOJNBJPA",   # 对局 UGCScene(852) 消息：场景实体 targetModify 批次
    "LNBBKEHAEEE",   # UGCScene 记录：单个实体的属性变更
    "JJHEEKENPFD",   # 单条属性：key + scale + long[] values
]

WIRE_NAMES = {0: "varint", 1: "fixed64", 2: "length", 5: "sint"}

VARINT_READER_RE = re.compile(
    r"OJMBCHDDDII::DGBMDMPILIN\(byte\[\], byref int, byref (\w+), int\)")
NESTED_RE = re.compile(r"^([\w\.]+)::FNMFCIKDGIO\(byte\[\], int, int\)(?: -> \w+)?$")
LIST_ADD_RE = re.compile(r"List`1<(.+)>::Add\b")
DICT_SET_RE = re.compile(r"Dictionary`2<([^,]+), (.+)>::set_Item")
ZIGZAG32 = "OJMBCHDDDII::KKDKCMNIICK"
ZIGZAG64 = "OJMBCHDDDII::ELHACHJAJME"
ZIGZAG64_32 = "OJMBCHDDDII::EDCFAKLDKCL"
UINT_TO_FLOAT = "OJMBCHDDDII::FAFMPIHHOEK"
ULONG_TO_DOUBLE = "OJMBCHDDDII::BNKILKEHNEE"


def norm_type(t):
    if not t:
        return t
    t = t.strip()
    if t == "System.Byte[]":
        return "byte[]"
    m = re.match(r"System\.Collections\.Generic\.List`1<(.+)>$", t)
    if m:
        return "List<%s>" % norm_type(m.group(1))
    m = re.match(r"System\.Collections\.Generic\.Dictionary`2<(.+), (.+)>$", t)
    if m:
        return "Map<%s,%s>" % (norm_type(m.group(1)), norm_type(m.group(2)))
    return t


class Extractor:
    def __init__(self, asm):
        self.a = asm
        self.by_name = {}
        for i in range(1, len(asm.types) + 1):
            self.by_name.setdefault(asm.typedef_name(i, full=False), i)
        self._enum = {}
        self._unmarshal = {}
        self._marshal = {}
        self.warnings = []

    # ------------------------------------------------------------------ #
    def tidx(self, name):
        return self.by_name.get(name)

    def is_enum(self, name):
        if name in self._enum:
            return self._enum[name]
        ti = self.tidx(name)
        ok = False
        if ti:
            ext = self.a.types[ti - 1]["extends_raw"]
            ok = bool(ext) and self.a.typedeforref_str(ext) == "System.Enum"
        self._enum[name] = ok
        return ok

    def methods_of(self, ti):
        ms = self.a.types[ti - 1]["method_start"]
        me = self.a.types[ti]["method_start"] if ti < len(self.a.types) else len(self.a.methods) + 1
        return range(ms, me)

    def sig(self, mi):
        try:
            return self.a.method_sig_parts(self.a.methods[mi - 1]["sig_off"])
        except Exception:
            return (None, [], None, None)

    def codec_method(self, tname, args, ret="int"):
        ti = self.tidx(tname)
        if ti is None:
            return None
        for mi in self.methods_of(ti):
            r, a, g, cc = self.sig(mi)
            if r == ret and a == args:
                return mi
        return None

    def unmarshal_of(self, tname):
        if tname not in self._unmarshal:
            self._unmarshal[tname] = self.codec_method(tname, ["byte[]", "int", "int"])
        return self._unmarshal[tname]

    def marshal_of(self, tname):
        if tname not in self._marshal:
            self._marshal[tname] = self.codec_method(tname, ["byte[]", "int"])
        return self._marshal[tname]

    def fields_of(self, ti):
        fs = self.a.types[ti - 1]["field_start"]
        fe = self.a.types[ti]["field_start"] if ti < len(self.a.types) else len(self.a.fields) + 1
        return list(range(fs, fe))

    # ------------------------------------------------------------------ #
    @staticmethod
    def call_name(a, ins):
        v = getattr(ins.operand, "value", None)
        if v is None:
            return None
        table, rid = v >> 24, v & 0xFFFFFF
        if table == 0x06:
            return a.method_name(rid, with_sig=True)
        if table == 0x0A:
            return a.memberref_name(rid)
        if table == 0x2B:
            return a.methodspec_name(rid)
        return None

    @staticmethod
    def ldc_value(ins):
        nm = ins.opcode.name
        if nm == "ldc.i4.m1":
            return -1
        if nm in ("ldc.i4", "ldc.i4.s"):
            return ins.operand if isinstance(ins.operand, int) else None
        if nm.startswith("ldc.i4."):
            suf = nm.split(".")[-1]
            return int(suf) if suf.isdigit() else None
        return None

    @staticmethod
    def local_index(ins):
        nm = ins.opcode.name
        if nm.startswith("ldloc.") or nm.startswith("stloc."):
            suf = nm.split(".")[-1]
            if suf.isdigit():
                return int(suf)
        if nm in ("ldloc", "ldloc.s", "stloc", "stloc.s"):
            o = ins.operand
            if hasattr(o, "index"):
                return o.index
            if isinstance(o, int):
                return o
        return None

    # ------------------------------------------------------------------ #
    def split_cases(self, mi):
        """-> (missing_tags:set, [(tag, [insns of case])])

        Two generated dispatch shapes are handled:
          * switch(fieldnum-1)  -> jump table, targets may be in any order and holes
                                   (hole == target equal to the default branch)
          * chained comparisons ldloc.<fieldnum>; ldc.i4.<tag>; beq <case>
                                   or bne.un <default> (single case, body falls through)
        Case bodies are laid out contiguously in file order, so a case spans
        [target, next target / default branch).
        """
        insns, _ = self.a.disasm(mi)
        by_off = {ins.offset: i for i, ins in enumerate(insns)}

        # identify the local that holds (tag >> 3) and the one holding (tag & 7)
        fieldnum_local = wire_local = None
        for k, ins in enumerate(insns):
            if fieldnum_local is None and ins.opcode.name == "shr.un" and k + 2 < len(insns):
                if insns[k + 1].opcode.name == "conv.i4" and insns[k + 2].opcode.name.startswith("stloc"):
                    fieldnum_local = self.local_index(insns[k + 2])
            if wire_local is None and ins.opcode.name == "and" and k + 2 < len(insns):
                if insns[k + 1].opcode.name == "conv.i4" and insns[k + 2].opcode.name.startswith("stloc"):
                    wire_local = self.local_index(insns[k + 2])

        raw_cases, default = [], None
        for i, ins in enumerate(insns):
            if ins.opcode.name == "switch" and isinstance(ins.operand, list):
                # the generated switch value is (fieldnum - base); Roslyn emits
                # `ldloc.<fieldnum>; ldc.i4 <base>; sub; switch(...)`, and base is
                # the smallest field number (usually 1, but e.g. 4 for JNEHOJNBJPA)
                base = 1
                for back in range(1, 7):
                    if i - back < 0:
                        break
                    if insns[i - back].opcode.name == "sub":
                        cand = self.ldc_value(insns[i - back - 1])
                        if cand is not None:
                            base = cand
                        break
                raw_cases = [(base + k, off) for k, off in enumerate(ins.operand)]
                nxt = insns[i + 1] if i + 1 < len(insns) else None
                if nxt is not None and nxt.opcode.name in ("br", "br.s"):
                    default = nxt.operand
                break

        if not raw_cases:
            cand = []
            for i in range(len(insns) - 2):
                a, b, c = insns[i], insns[i + 1], insns[i + 2]
                if not a.opcode.name.startswith("ldloc"):
                    continue
                if fieldnum_local is not None and self.local_index(a) != fieldnum_local:
                    continue
                if not b.opcode.name.startswith("ldc.i4") or not c.opcode.name.startswith(("beq", "bne.un")):
                    continue
                n = self.ldc_value(b)
                if n is None or n <= 0:
                    continue
                if c.opcode.name.startswith("beq") and isinstance(c.operand, int):
                    cand.append((n, c.operand, a.offset))
                elif c.opcode.name.startswith("bne.un") and i + 3 < len(insns):
                    cand.append((n, insns[i + 3].offset, a.offset))
            if cand:
                first_body = min(off for _, off, _ in cand)
                raw_cases = [(n, off) for n, off, at in cand if at < first_body]
                # default branch: the `br` right after the comparison chain
                for i, ins in enumerate(insns):
                    if ins.opcode.name in ("br", "br.s") and isinstance(ins.operand, int) \
                            and ins.offset > max(at for _, _, at in cand if at < first_body) \
                            and ins.offset < first_body:
                        default = ins.operand
                        break

        missing, cases = set(), []
        if raw_cases and len(raw_cases) > 1:
            for tag, off in raw_cases:
                if default is not None and off == default:
                    missing.add(tag)
                else:
                    cases.append([tag, off])
        elif raw_cases:
            tag, off = raw_cases[0]
            if default is not None and off == default:
                missing.add(tag)
            else:
                cases.append([tag, off])

        starts = sorted({off for _, off in cases})
        last_end = None
        if default is not None and (not starts or default > starts[-1]):
            last_end = default
        slices = []
        for tag, off in cases:
            nxt = next((x for x in starts if x > off), None)
            end = nxt if nxt is not None else (last_end if last_end is not None else None)
            idx = by_off.get(off)
            if idx is None:
                self.warnings.append("case tag %s target 0x%x not found" % (tag, off))
                continue
            body = []
            for j in range(idx, len(insns)):
                ins = insns[j]
                if end is not None and ins.offset >= end:
                    break
                body.append(ins)
            slices.append((tag, body))
        return missing, slices

    # ------------------------------------------------------------------ #
    def detect_wire(self, body):
        head = body[:7]
        for k, ins in enumerate(head):
            if ins.opcode.name.startswith("ldloc") and k + 1 < len(head):
                nxt = head[k + 1]
                if nxt.opcode.name.startswith(("brfalse", "brtrue")):
                    return 0
                if nxt.opcode.name.startswith("ldc.i4") and k + 2 < len(head):
                    b2 = head[k + 2].opcode.name
                    if b2.startswith("beq") or b2.startswith("bne"):
                        return self.ldc_value(nxt)
        return None

    def classify(self, body, decl_type):
        calls = [self.call_name(self.a, ins) for ins in body
                 if ins.opcode.name in ("call", "callvirt", "newobj")]
        calls = [c for c in calls if c]
        joined = "\n".join(calls)
        has_cgt = any(ins.opcode.name == "cgt.un" for ins in body)
        wire = self.detect_wire(body)
        dtype = norm_type(decl_type)
        res = {"wire": wire}

        # declared container shape
        repeated = False
        elem = dtype
        is_bytes = dtype == "byte[]"
        if dtype == "byte[]":
            res.update(kind="bytes", type="bytes", repeated=False, wire=2)
            return res
        if dtype.endswith("[]"):
            repeated = True
            elem = dtype[:-2]
        elif dtype.startswith("List<") and dtype.endswith(">"):
            repeated = True
            elem = dtype[5:-1]
        is_map = dtype.startswith("Map<")

        if is_map:
            inner = dtype[4:-1]
            # split on the top-level comma
            depth = 0
            for i, ch in enumerate(inner):
                if ch == "<":
                    depth += 1
                elif ch == ">":
                    depth -= 1
                elif ch == "," and depth == 0:
                    res.update(kind="map", wire=2,
                               key_type=norm_type(inner[:i]), value_type=norm_type(inner[i + 1:]))
                    return res
            res.update(kind="map", wire=2, key_type="uint", value_type="unknown")
            return res

        if any("System.Text.Encoding::GetString" in c for c in calls):
            res.update(kind="string", type="string", repeated=repeated, wire=2)
            return res

        nested = [c for c in calls if NESTED_RE.match(c)]
        if nested:
            t = NESTED_RE.match(nested[0]).group(1).split(".")[-1]
            if self.tidx(elem) or elem == t:
                t = elem if self.tidx(elem) else t
            res.update(kind="message", type=t, repeated=repeated, wire=2)
            return res

        # zigzag / float converters
        if any(UINT_TO_FLOAT in c for c in calls):
            res.update(kind="scalar", type="float", repeated=repeated, wire=0)
            return res
        if any(ULONG_TO_DOUBLE in c for c in calls):
            res.update(kind="scalar", type="double", repeated=repeated, wire=0)
            return res
        if any(ZIGZAG32 in c for c in calls):
            is_float = any(i.opcode.name == "conv.r4" for i in body) and \
                       any("div" in i.opcode.name for i in body)
            scale = None
            for k, i in enumerate(body):
                if i.opcode.name == "conv.r4" and k + 2 < len(body) \
                        and body[k + 1].opcode.name == "ldc.r4" \
                        and "div" in body[k + 2].opcode.name:
                    scale = body[k + 1].operand
            if is_float and scale is None:
                scale = 100.0
            typ = "float" if is_float else "sint32"
            if repeated:
                res.update(kind="scalar", type=typ, repeated=True, wire=2,
                           unpacked_ok=True, unpacked_wire=5)
            else:
                res.update(kind="scalar", type=typ, repeated=False, wire=5)
            if is_float:
                res["scale"] = float(scale) if scale is not None else 100.0
            return res
        if any(ZIGZAG64_32 in c for c in calls):
            res.update(kind="scalar", type="sint32", repeated=repeated, wire=5)
            return res
        if any(ZIGZAG64 in c for c in calls):
            res.update(kind="scalar", type="sint64", repeated=repeated, wire=5)
            return res

        readers = [VARINT_READER_RE.search(c) for c in calls]
        readers = [m.group(1) for m in readers if m]
        if readers:
            rt = readers[0]
            if repeated:
                res.update(kind="scalar",
                           type="bool" if (has_cgt and elem == "bool") else rt,
                           repeated=True, wire=2, unpacked_ok=True, unpacked_wire=0)
            elif has_cgt and elem in ("bool",):
                res.update(kind="scalar", type="bool", repeated=False, wire=0)
            elif self.tidx(elem) and self.is_enum(elem):
                res.update(kind="scalar", type="enum", enum=elem, repeated=repeated, wire=0)
            else:
                res.update(kind="scalar", type=elem if elem in
                           ("uint", "ulong", "int", "long", "ushort", "bool") else rt,
                           repeated=repeated, wire=0)
            return res
        res.update(kind="unknown", type="unknown")
        return res

    @staticmethod
    def pick_field(body, field_sig):
        """choose which declared field a case body writes.

        Generated array code first touches a derived 'count' field
        (`ldfld count`) and only later the real array field, so plain
        'first field ref' is wrong.  Prefer the field whose declared type
        matches the value being read.
        """
        refs = []
        for ins in body:
            if ins.opcode.name in ("stfld", "ldfld", "ldflda"):
                v = getattr(ins.operand, "value", None)
                if v is not None and (v >> 24) == 0x04:
                    refs.append(v & 0xFFFFFF)
        if not refs:
            return None
        seen = []
        for r in refs:
            if r not in seen:
                seen.append(r)

        calls = [Extractor.call_name_extractor(ins) for ins in body]
        nested = [c for c in calls if c and "::FNMFCIKDGIO(byte[], int, int)" in c]
        newarr = [ins for ins in body if ins.opcode.name == "newarr"]
        newarr_t = None
        if newarr:
            v = getattr(newarr[0].operand, "value", None)
            if v is not None:
                newarr_t = newarr[0]  # resolved below via a.typespec/typeref
        has_string = any(c and "Encoding::GetString" in c for c in calls)
        has_cgt = any(ins.opcode.name == "cgt.un" for ins in body)
        has_stelem4 = any(ins.opcode.name == "stelem.i4" for ins in body)

        def score(r):
            sig = field_sig(r)
            sc = 0
            if nested:
                t = nested[0].split("::")[0].split(".")[-1]
                if sig in ("System.Collections.Generic.List`1<%s>" % t, t + "[]"):
                    sc += 100
            if has_string and sig == "string":
                sc += 90
            if has_cgt and sig == "bool":
                sc += 90
            if has_stelem4 and sig in ("uint[]", "System.Collections.Generic.List`1<uint>"):
                sc += 60
            if body_has_ldflda(body, r):
                sc += 40
            return sc

        scored = [(score(r), i, r) for i, r in enumerate(seen)]
        scored.sort(key=lambda x: (-x[0], x[1]))
        return scored[0][2]

    def _pick_field(self, body, first, field_sig, body_has_ldflda, calls_of):
        seen = []
        for ins in body:
            if ins.opcode.name in ("stfld", "ldfld", "ldflda"):
                v = getattr(ins.operand, "value", None)
                if v is not None and (v >> 24) == 0x04:
                    r = v & 0xFFFFFF
                    if r not in seen:
                        seen.append(r)
        if not seen:
            return first
        calls = [c for c in calls_of(body) if c]
        nested = [c for c in calls if "::FNMFCIKDGIO(byte[], int, int)" in c]
        newarr_t = None
        for ins in body:
            if ins.opcode.name == "newarr":
                v = getattr(ins.operand, "value", None)
                if v is not None:
                    try:
                        newarr_t = self.a.typedeforref_str(v)
                    except Exception:
                        newarr_t = None
                break
        has_string = any("System.Text.Encoding::GetString" in c for c in calls)
        has_cgt = any(ins.opcode.name == "cgt.un" for ins in body)
        has_stelem4 = any(ins.opcode.name == "stelem.i4" for ins in body)

        def score(r):
            sig = field_sig(r)
            sc = 0
            if newarr_t:
                if sig in ("%s[]" % newarr_t, "System.Collections.Generic.List`1<%s>" % newarr_t):
                    sc += 200
            if nested:
                t = nested[0].split("::")[0].split(".")[-1]
                if sig in ("%s[]" % t, "System.Collections.Generic.List`1<%s>" % t):
                    sc += 150
            if has_string and sig == "string":
                sc += 120
            if has_cgt and sig == "bool":
                sc += 120
            if has_stelem4 and sig in ("uint[]", "System.Collections.Generic.List`1<uint>"):
                    sc += 80
            if body_has_ldflda(body, r):
                sc += 40
            return sc

        scored = [(score(r), i, r) for i, r in enumerate(seen)]
        scored.sort(key=lambda x: (-x[0], x[1]))
        best = scored[0]
        return best[2] if best[0] > 0 else first

    # ------------------------------------------------------------------ #
    def extract_message(self, tname):
        mi = self.unmarshal_of(tname)
        if mi is None:
            return None
        ti = self.tidx(tname)
        declared = self.fields_of(ti)
        missing, cases = self.split_cases(mi)
        if not cases and not missing:
            self.warnings.append("%s: no dispatch found" % tname)
            return None
        msg = {"il_method": self.a.method_name(mi, with_sig=True),
               "declared_fields": len(declared),
               "missing_tags": sorted(missing),
               "fields": {}, "warnings": []}
        def field_sig(r):
            return norm_type(self.a.field_sig_str(r))

        def body_has_ldflda(b, r):
            for ins in b:
                if ins.opcode.name == "ldflda":
                    v = getattr(ins.operand, "value", None)
                    if v is not None and (v & 0xFFFFFF) == r:
                        return True
            return False

        for tag, body in cases:
            field_row = None
            for ins in body:
                if ins.opcode.name in ("stfld", "ldfld"):
                    v = getattr(ins.operand, "value", None)
                    if v is not None and (v >> 24) == 0x04:
                        field_row = v & 0xFFFFFF
                        break
            if field_row is not None:
                # prefer the typed array/string/bool field over the derived count field
                field_row = self._pick_field(body, field_row, field_sig, body_has_ldflda,
                                             lambda b: [self.call_name(self.a, i) for i in b])
            if field_row is None:
                msg["warnings"].append("tag %d: no field write found" % tag)
                continue
            fname = self.a.fields[field_row - 1]["name"]
            fsig = self.a.field_sig_str(field_row)
            info = self.classify(body, fsig)
            entry = {"name": fname, "tag": tag,
                     "wire": info.get("wire"),
                     "wire_name": WIRE_NAMES.get(info.get("wire"), "?"),
                     "decl_type": norm_type(fsig)}
            kind = info.get("kind")
            if kind == "message":
                entry.update(type=info["type"], repeated=bool(info.get("repeated")))
            elif kind == "map":
                entry.update(type="map", key_type=info["key_type"],
                             value_type=info["value_type"], repeated=True)
            elif kind == "string":
                entry.update(type="string", repeated=bool(info.get("repeated")))
            elif kind == "bytes":
                entry.update(type="bytes", repeated=False)
            elif kind == "scalar":
                entry.update(type=info["type"], repeated=bool(info.get("repeated")))
                if "enum" in info:
                    entry["enum"] = info["enum"]
                if info.get("scale"):
                    entry["scale"] = info["scale"]
            else:
                entry.update(type="unknown")
            msg["fields"][str(tag)] = entry
        return msg

    # ------------------------------------------------------------------ #
    def marshal_tags(self, tname):
        """decode the tag varint constants emitted by MarshalTo -> {(field,wire): tag}

        Tag bytes are written one at a time as
            ldarg.1; ldarg.2; ldc.i4 <byte>; stelem.i1; ldarg.2; ldc.i4.1; add; starg.s
        (multi-byte tag = several such stores back to back).  Value bytes of bool fields
        also use stelem.i1 but do *not* carry the inline pos increment, which is how we
        tell them apart.
        """
        mi = self.marshal_of(tname)
        if mi is None:
            return {}
        insns, _ = self.a.disasm(mi)
        stores = []
        for k, ins in enumerate(insns):
            if not ins.opcode.name.startswith("ldc.i4") or k + 6 >= len(insns):
                continue
            v = self.ldc_value(ins)
            if v is None:
                continue
            prev = [i.opcode.name for i in insns[max(0, k - 2):k]]
            if prev != ["ldarg.1", "ldarg.2"]:
                continue
            if insns[k + 1].opcode.name != "stelem.i1":
                continue
            tail = [insns[k + j].opcode.name for j in range(2, 6)]
            if tail != ["ldarg.2", "ldc.i4.1", "add", "starg.s"]:
                continue
            stores.append((k, v))
        groups, cur = [], []
        for k, v in stores:
            if cur and k - cur[-1][0] <= 9:
                cur.append((k, v))
            else:
                if cur:
                    groups.append(cur)
                cur = [(k, v)]
        if cur:
            groups.append(cur)
        out = {}
        for g in groups:
            tag = decode_varint([v for _, v in g])
            if tag and tag > 0:
                out[(tag >> 3, tag & 7)] = tag
        return out

    # ------------------------------------------------------------------ #
    def build(self):
        queue, done = list(ROOTS), {}
        while queue:
            t = queue.pop(0)
            if t in done:
                continue
            if self.tidx(t) is None:
                done[t] = None
                continue
            if self.is_enum(t):
                done[t] = {"enum": True}
                continue
            msg = self.extract_message(t)
            done[t] = msg
            if not msg:
                continue
            for f in msg["fields"].values():
                for dep in (f.get("type"), f.get("value_type")):
                    if dep and dep not in done and self.tidx(dep) and not self.is_enum(dep):
                        queue.append(dep)
        return done

    def validate(self, types):
        issues = []
        for t, msg in types.items():
            if not msg or msg.get("enum"):
                continue
            ti = self.tidx(t)
            fields = self.fields_of(ti)
            decl_index = {self.a.fields[f - 1]["name"]: i + 1
                          for i, f in enumerate(fields)}
            # note: protobuf field numbers are *not* guaranteed to follow declaration order
            for tag, f in msg["fields"].items():
                if decl_index.get(f["name"]) is None:
                    issues.append("%s tag %s: field %s not declared" % (t, tag, f["name"]))
                w = f.get("wire")
                kind = f.get("type")
                if w is None:
                    issues.append("%s tag %s (%s): no wire detected" % (t, tag, f["name"]))
                elif kind in ("map",) and w != 2:
                    issues.append("%s tag %s map with wire %s" % (t, tag, w))
                elif f.get("type") == "string" and w != 2:
                    issues.append("%s tag %s string with wire %s" % (t, tag, w))
                elif f.get("type") not in ("string", "map", "unknown") and \
                        self.tidx(f.get("type")) and f.get("repeated") is not None and w != 2:
                    issues.append("%s tag %s message with wire %s" % (t, tag, w))
                elif f.get("type") in ("float", "double") and not f.get("repeated") and w not in (0, 5):
                    issues.append("%s tag %s float with wire %s" % (t, tag, w))
                elif f.get("type") in ("float", "sint32", "sint64") and f.get("repeated") and w != 2:
                    issues.append("%s tag %s packed scalar with wire %s" % (t, tag, w))
            # MarshalTo cross-check
            mtag = self.marshal_tags(t)
            if mtag:
                cur = {(int(tag), f["wire"]) for tag, f in msg["fields"].items()}
                has_map = any(f.get("type") == "map" for f in msg["fields"].values())
                got = set(mtag)
                allowed_extra = {(1, 0), (1, 2), (2, 0), (2, 2)} if has_map else set()
                extra = got - cur - allowed_extra
                if extra:
                    issues.append("%s: MarshalTo writes tags the reader cannot read: %s"
                                  % (t, sorted(extra)))
                missing_in_marshal = cur - got - allowed_extra
                if missing_in_marshal:
                    self.warnings.append("%s: Unmarshal-only tags (server->client only): %s"
                                         % (t, sorted(missing_in_marshal)))
        return issues


def decode_varint(byte_seq):
    val, shift, cont = 0, 0, True
    for i, b in enumerate(byte_seq):
        val |= (b & 0x7F) << shift
        shift += 7
        cont = bool(b & 0x80)
        if not cont:
            break
    if cont:
        return None
    return val


def main():
    verbose = "--verbose" in sys.argv
    a = Assembly(CACHE, RAW)
    ex = Extractor(a)
    types = ex.build()
    issues = ex.validate(types)
    known = {t: v for t, v in types.items() if v and not v.get("enum")}
    enum_names = sorted({f["enum"] for v in known.values()
                         for f in v["fields"].values() if f.get("enum")})
    enums = {}          # enum type -> {int value: member name}
    for e in enum_names:
        ti = ex.tidx(e)
        if ti is None:
            continue
        try:
            members = a.enum_members(ti)
        except Exception:
            members = []
        if members:
            enums[e] = {str(v): k for k, v in members}
    schema = {
        "format": "protobuf-like; tag=(field<<3)|wire",
        "source": "UpdateScript_500.dll Unmarshal IL (FNMFCIKDGIO) + MarshalTo cross-check (GKDEKMCHECF)",
        "wire_conventions": {
            "0": "plain varint: uint/ulong/int/long/bool/enum (OJMBCHDDDII::DGBMDMPILIN)",
            "2": "length-delimited: nested message / UTF-8 string / dictionary entry block",
            "5": "zigzag varint: sint32, and float = round(v*100) zigzag (KKDKCMNIICK / 100.0)",
            "1": "fixed64 - no reader in any Unmarshal -> unused in message bodies",
            "3/4": "group start/end - only in the generic unknown-field skip helper",
        },
        "quirks": [
            "repeated scalar fields are packed by the writer (one tag + length + raw varints); the reader also accepts the unpacked form (one tag per element)",
            "float ('compressed float') = round(v*100) encoded as zigzag varint under wire 5",
            "generic unknown-field skip (IELENGBLHHL) treats wire 5 as fixed32(+4) although "
            "message bodies use wire 5 as a zigzag varint - codegen inconsistency, only "
            "relevant when skipping unknown wire-5 fields",
            "field numbers can have holes (e.g. MCOEAHEDKEH tag 5 is skipped) - a hole is a "
            "switch target equal to the default/skip branch",
        ],
        "roots": ROOTS,
        "stats": {
            "nested_types": len(known),
            "nested_fields": sum(len(v["fields"]) for v in known.values()),
            "enums": enum_names,
            "validation_issues": issues,
        },
        "enums": enums,
        "types": {},
    }
    for t in sorted(known):
        msg = known[t]
        fields = {}
        for tag, f in sorted(msg["fields"].items(), key=lambda kv: int(kv[0])):
            fields[f["name"]] = dict({k: v for k, v in f.items() if k != "name"})
        schema["types"][t] = {
            "il_unmarshal": msg["il_method"],
            "declared_fields": msg["declared_fields"],
            "missing_tags": msg["missing_tags"],
            "fields": fields,
            "warnings": msg["warnings"],
        }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(schema, fh, indent=1, ensure_ascii=False)
    print("wrote %s" % OUT)
    print("nested_types=%d nested_fields=%d enums=%d issues=%d"
          % (len(known), schema["stats"]["nested_fields"], len(enums), len(issues)))
    if issues:
        print("\nVALIDATION ISSUES:")
        for x in issues[:80]:
            print("  -", x)
    if verbose:
        for t in sorted(known):
            msg = known[t]
            print("\n## %s  declared=%d missing_tags=%s"
                  % (t, msg["declared_fields"], msg["missing_tags"]))
            for tag, f in sorted(msg["fields"].items(), key=lambda kv: int(kv[0])):
                print("   %-3s %-28s wire=%-6s %-22s %s"
                      % (tag, f["name"], f.get("wire"), f.get("type") or "",
                         "repeated" if f.get("repeated") else ""))
            for w in msg["warnings"]:
                print("   !!", w)


if __name__ == "__main__":
    main()
