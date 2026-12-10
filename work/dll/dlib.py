#!/usr/bin/env python
"""
dlib.py -- lightweight .NET assembly analysis library on top of a build_cache.py pickle.

Provides:
  * rva->file-offset mapping
  * metadata name resolution (types/methods/fields/memberrefs)
  * IL method-body disassembly (dncil) with human-readable operands
  * reverse-reference search: find every IL instruction that references a given
    string / method / field token (fast: byte-scan .text, then attribute offset to
    the owning method body via an interval index; only candidate methods are
    disassembled).

Designed for the HybridCLR hot-update assembly UpdateScript_500.dll.
"""
import bisect
import os
import pickle
import struct

from dncil.cil.body import CilMethodBody
from dncil.cil.body.reader import CilMethodBodyReaderBase


# --------------------------------------------------------------------------- #
#  coded index tables
# --------------------------------------------------------------------------- #
TDOR = ("TypeDef", "TypeRef", "TypeSpec")                       # 2 bits
RS = ("Module", "ModuleRef", "AssemblyRef", "TypeRef")          # 2 bits
MRP = ("TypeDef", "TypeRef", "ModuleRef", "MethodDef", "TypeSpec")  # 3 bits


def parse_coded(raw, tag_bits, table_names):
    if raw in (None, 0):
        return None
    tag = raw & ((1 << tag_bits) - 1)
    idx = raw >> tag_bits
    if tag >= len(table_names) or idx == 0:
        return None
    return table_names[tag], idx


def blob_at(heap, off):
    if off is None or off >= len(heap):
        return b""
    b0 = heap[off]
    if b0 & 0x80 == 0:
        n, start = b0, off + 1
    elif b0 & 0xC0 == 0x80:
        n, start = ((b0 & 0x3F) << 8) | heap[off + 1], off + 2
    else:
        n = ((b0 & 0x1F) << 24) | (heap[off + 1] << 16) | (heap[off + 2] << 8) | heap[off + 3]
        start = off + 4
    return heap[start:start + n]


def us_at(heap, off):
    """decode a #US (user string) heap entry at byte offset off"""
    if off is None or off >= len(heap):
        return None
    b0 = heap[off]
    if b0 & 0x80 == 0:
        n, start = b0, off + 1
    elif b0 & 0xC0 == 0x80:
        n, start = ((b0 & 0x3F) << 8) | heap[off + 1], off + 2
    else:
        n = ((b0 & 0x1F) << 24) | (heap[off + 1] << 16) | (heap[off + 2] << 8) | heap[off + 3]
        start = off + 4
    raw = heap[start:start + n]
    if n % 2 == 1:
        raw = raw[:-1]          # drop terminal flag byte
    return raw.decode("utf-16-le", "replace")


PRIMITIVES = {
    0x01: "void", 0x02: "bool", 0x03: "char", 0x04: "sbyte", 0x05: "byte",
    0x06: "short", 0x07: "ushort", 0x08: "int", 0x09: "uint", 0x0A: "long",
    0x0B: "ulong", 0x0C: "float", 0x0D: "double", 0x0E: "string",
    0x0F: "ptr", 0x10: "byref", 0x11: "valuetype", 0x12: "class", 0x13: "var",
    0x14: "array", 0x15: "genericinst", 0x16: "typedbyref", 0x18: "native int",
    0x19: "native uint", 0x1B: "fnptr", 0x1C: "object", 0x1D: "szarray",
    0x1E: "mvar", 0x1F: "cmod_req", 0x20: "cmod_opt", 0x45: "pinned",
}


class _SigReader:
    def __init__(self, data):
        self.d = data
        self.i = 0

    def u8(self):
        v = self.d[self.i]
        self.i += 1
        return v

    def peek(self):
        return self.d[self.i] if self.i < len(self.d) else 0

    def compressed(self):
        b0 = self.u8()
        if b0 & 0x80 == 0:
            return b0
        if b0 & 0xC0 == 0x80:
            return ((b0 & 0x3F) << 8) | self.u8()
        return ((b0 & 0x1F) << 24) | (self.u8() << 16) | (self.u8() << 8) | self.u8()


class Assembly:
    def __init__(self, cache_path, raw_path=None):
        with open(cache_path, "rb") as f:
            c = pickle.load(f)
        self.c = c
        self.path = c["path"]
        self.raw_path = raw_path or self.path
        with open(self.raw_path, "rb") as f:
            self.data = f.read()
        self.sections = c["sections"]
        self.us = c["heaps"]["us"]["data"]
        self.blob = c["heaps"]["blob"]["data"]
        self.strs = c["heaps"]["strings"]["data"]

        self.types = c["types"]
        self.fields = c["fields"]
        self.methods = c["methods"]
        self.typerefs = c["typerefs"]
        self.memberrefs = c["memberrefs"]
        self.methodspec = c["methodspec"]
        self.typespec = c["typespec"]
        self.asmrefs = c["asmrefs"]
        self.params = c["params"]
        self.rowcnt = c["rowcnt"]

        # field/method index -> declaring TypeDef row (1-based)
        self.field_type = [0] * (len(self.fields) + 2)
        self.method_type = [0] * (len(self.methods) + 2)
        for ti, t in enumerate(self.types, start=1):
            fs = t["field_start"] or 1
            ms = t["method_start"] or 1
            fe = self.types[ti]["field_start"] if ti < len(self.types) else len(self.fields) + 1
            me = self.types[ti]["method_start"] if ti < len(self.types) else len(self.methods) + 1
            for fi in range(fs, fe):
                if fi < len(self.field_type):
                    self.field_type[fi] = ti
            for mi in range(ms, me):
                if mi < len(self.method_type):
                    self.method_type[mi] = ti

        self._nested_to_enclosing = {}
        for n in c["nested"]:
            if n["nested"] and n["enclosing"]:
                self._nested_to_enclosing[n["nested"]] = n["enclosing"]

        self.us_index = None          # lazy
        self._body_index = None       # lazy

    # ------------------------------------------------------------------ #
    # PE / RVA helpers
    # ------------------------------------------------------------------ #
    def rva2off(self, rva):
        for name, va, vsize, rawptr, rawsize in self.sections:
            if va <= rva < va + max(vsize, rawsize):
                return rawptr + (rva - va)
        return None

    def off2rva(self, off):
        for name, va, vsize, rawptr, rawsize in self.sections:
            if rawptr <= off < rawptr + rawsize:
                return va + (off - rawptr)
        return None

    def section_of_off(self, off):
        for name, va, vsize, rawptr, rawsize in self.sections:
            if rawptr <= off < rawptr + rawsize:
                return name
        return None

    # ------------------------------------------------------------------ #
    # names
    # ------------------------------------------------------------------ #
    def typedef_name(self, idx, full=True, nested=True):
        if not idx or idx > len(self.types):
            return "<bad-typedef %s>" % idx
        t = self.types[idx - 1]
        name = t["name"] or ""
        ns = t["ns"] or ""
        if nested and idx in self._nested_to_enclosing:
            outer = self.typedef_name(self._nested_to_enclosing[idx], full=False, nested=True)
            return outer + "/" + name if not full else (ns + "." if ns else "") + outer + "/" + name
        if full:
            return (ns + "." + name) if ns else name
        return name

    def typeref_name(self, idx, full=True):
        if not idx or idx > len(self.typerefs):
            return "<bad-typeref %s>" % idx
        r = self.typerefs[idx - 1]
        if full:
            return (r["ns"] + "." + r["name"]) if r["ns"] else r["name"]
        return r["name"]

    def typespec_str(self, idx):
        if not idx or idx > len(self.typespec):
            return "<bad-typespec>"
        sig = blob_at(self.blob, self.typespec[idx - 1]["sig_off"])
        r = _SigReader(sig)
        return self.parse_type(r)

    def typedeforref_str(self, raw):
        d = parse_coded(raw, 2, TDOR)
        if not d:
            return "?"
        tb, idx = d
        if tb == "TypeDef":
            return self.typedef_name(idx)
        if tb == "TypeRef":
            return self.typeref_name(idx)
        return self.typespec_str(idx)

    def memberref_parent_str(self, raw):
        d = parse_coded(raw, 3, MRP)
        if not d:
            return "?"
        tb, idx = d
        if tb == "TypeDef":
            return self.typedef_name(idx)
        if tb == "TypeRef":
            return self.typeref_name(idx)
        if tb == "TypeSpec":
            return self.typespec_str(idx)
        if tb == "MethodDef":
            return self.method_name(idx, with_type=True)
        return "%s:%d" % (tb, idx)

    # --- signatures ----------------------------------------------------- #
    def parse_type(self, r):
        et = r.u8()
        if et in PRIMITIVES and et not in (0x11, 0x12, 0x13, 0x1E, 0x1D, 0x0F, 0x10, 0x15, 0x45):
            if et in (0x0F, 0x10):          # ptr / byref prefix
                return PRIMITIVES[et] + " " + self.parse_type(r)
            return PRIMITIVES[et]
        if et in (0x11, 0x12):              # valuetype/class TypeDefOrRef
            raw = r.compressed()
            return self.typedeforref_str(raw)
        if et == 0x1D:                      # szarray
            return self.parse_type(r) + "[]"
        if et == 0x14:                      # array
            t = self.parse_type(r)
            rank = r.compressed()
            numsizes = r.compressed()
            for _ in range(numsizes):
                r.compressed()
            numlo = r.compressed()
            for _ in range(numlo):
                r.compressed()
            return t + "[" + "," * max(0, rank - 1) + "]"
        if et == 0x15:                      # genericinst
            r.u8()                          # class/valuetype
            raw = r.compressed()
            base = self.typedeforref_str(raw)
            n = r.compressed()
            args = [self.parse_type(r) for _ in range(n)]
            return base + "<" + ", ".join(args) + ">"
        if et in (0x13, 0x1E):              # var / mvar
            return ("!" if et == 0x13 else "!!") + str(r.compressed())
        if et == 0x1C:
            return "object"
        if et == 0x0E:
            return "string"
        if et in (0x0F, 0x10):
            return PRIMITIVES[et] + " " + self.parse_type(r)
        if et == 0x45:                      # pinned
            return self.parse_type(r) + " pinned"
        if et in (0x1F, 0x20):              # cmod_req / cmod_opt
            r.compressed()
            return self.parse_type(r)
        if et == 0x16:
            return "typedbyref"
        if et == 0x18:
            return "native int"
        if et == 0x19:
            return "native uint"
        return "<et:%#x>" % et

    def field_sig_str(self, field_idx):
        f = self.fields[field_idx - 1]
        sig = blob_at(self.blob, f["sig_off"])
        r = _SigReader(sig)
        r.u8()                              # FIELD
        return self.parse_type(r)

    def method_sig_parts(self, sig_off):
        sig = blob_at(self.blob, sig_off)
        r = _SigReader(sig)
        cc = r.u8()
        generic = r.compressed() if (cc & 0x10) else 0
        nparams = r.compressed()
        ret = self.parse_type(r)
        args = [self.parse_type(r) for _ in range(nparams)]
        return ret, args, generic, cc

    def method_name(self, idx, with_type=True, with_sig=False):
        if not idx or idx > len(self.methods):
            return "<bad-method %s>" % idx
        m = self.methods[idx - 1]
        tn = self.typedef_name(self.method_type[idx]) if with_type else ""
        out = (tn + "::" if tn else "") + (m["name"] or "")
        if with_sig:
            ret, args, g, cc = self.method_sig_parts(m["sig_off"])
            out += "(%s) -> %s" % (", ".join(args), ret)
        return out

    def memberref_name(self, idx, with_sig=True):
        if not idx or idx > len(self.memberrefs):
            return "<bad-memberref %s>" % idx
        r = self.memberrefs[idx - 1]
        parent = self.memberref_parent_str(r["class_raw"])
        out = parent + "::" + (r["name"] or "")
        if with_sig:
            try:
                ret, args, g, cc = self.method_sig_parts(r["sig_off"])
                out += "(%s) -> %s" % (", ".join(args), ret)
            except Exception:
                pass
        return out

    def methodspec_name(self, idx):
        if not idx or idx > len(self.methodspec):
            return "<bad-methodspec>"
        ms = self.methodspec[idx - 1]
        raw = ms["method_raw"]
        d = parse_coded(raw, 1, ("MethodDef", "MemberRef"))
        base = "?"
        if d:
            tb, i = d
            base = self.method_name(i, with_sig=True) if tb == "MethodDef" else self.memberref_name(i)
        return base + "<>"

    # ------------------------------------------------------------------ #
    # enum values (Constant table)
    # ------------------------------------------------------------------ #
    def _build_const_index(self):
        self._const_by_parent = {}
        for c in self.c.get("constants", []):
            d = parse_coded(c["parent_raw"], 2, ("Field", "Param", "Property"))
            if not d:
                continue
            tb, idx = d
            self._const_by_parent[(tb, idx)] = c

    def const_int(self, table, row):
        if not hasattr(self, "_const_by_parent"):
            self._build_const_index()
        c = self._const_by_parent.get((table, row))
        if not c:
            return None
        raw = blob_at(self.blob, c["value_off"])
        et = c["type"]
        if et in (0x08,) and len(raw) >= 4:
            return struct.unpack("<i", raw[:4])[0]
        if et in (0x09,) and len(raw) >= 4:
            return struct.unpack("<I", raw[:4])[0]
        if et == 0x06 and len(raw) >= 2:
            return struct.unpack("<h", raw[:2])[0]
        if et == 0x07 and len(raw) >= 2:
            return struct.unpack("<H", raw[:2])[0]
        if et == 0x05 and len(raw) >= 1:
            return raw[0]
        if et == 0x04 and len(raw) >= 1:
            return struct.unpack("<b", raw[:1])[0]
        if len(raw) == 4:
            return struct.unpack("<i", raw)[0]
        return None

    def enum_members(self, tidx):
        """return [(name, value)] for an enum TypeDef"""
        t = self.types[tidx - 1]
        fs = t["field_start"] or 1
        fe = self.types[tidx]["field_start"] if tidx < len(self.types) else len(self.fields) + 1
        out = []
        for fi in range(fs, fe):
            nm = self.fields[fi - 1]["name"]
            if nm == "value__":
                continue
            out.append((nm, self.const_int("Field", fi)))
        return out

    # ------------------------------------------------------------------ #
    # #US string index
    # ------------------------------------------------------------------ #
    def build_us_index(self):
        idx = []
        off = 1
        heap = self.us
        n = len(heap)
        while off < n:
            try:
                b0 = heap[off]
                if b0 & 0x80 == 0:
                    ln, start = b0, off + 1
                elif b0 & 0xC0 == 0x80:
                    ln, start = ((b0 & 0x3F) << 8) | heap[off + 1], off + 2
                else:
                    ln = ((b0 & 0x1F) << 24) | (heap[off + 1] << 16) | (heap[off + 2] << 8) | heap[off + 3]
                    start = off + 4
                if start + ln > n:
                    break
                raw = heap[start:start + ln]
                if ln % 2 == 1:
                    raw = raw[:-1]
                idx.append((off, raw.decode("utf-16-le", "replace")))
                off = start + ln
            except Exception:
                off += 1
        self.us_index = idx
        return idx

    def find_us_offsets(self, substr, exact=False):
        if self.us_index is None:
            self.build_us_index()
        out = []
        for off, s in self.us_index:
            if (s == substr) if exact else (substr in s):
                out.append((off, s))
        return out

    def us_token_strings(self, token):
        return us_at(self.us, token & 0xFFFFFF)

    # ------------------------------------------------------------------ #
    # method bodies
    # ------------------------------------------------------------------ #
    def body_range(self, method_idx):
        m = self.methods[method_idx - 1]
        rva = m["rva"]
        if not rva:
            return None
        off = self.rva2off(rva)
        if off is None:
            return None
        d = self.data
        h = d[off]
        if h & 3 == 2:                       # tiny
            code = h >> 2
            return off, off + 1 + code, 1
        if h & 3 == 3:                       # fat
            flags = struct.unpack_from("<H", d, off)[0]
            hsize = (flags >> 12) * 4
            code = struct.unpack_from("<I", d, off + 4)[0]
            end = off + hsize + code
            if flags & 0x08:                 # MoreSects: extra exception-handler section follows
                pos = (end + 3) & ~3
                try:
                    kind = d[pos]
                    if kind & 0x40:          # fat EH section
                        total = struct.unpack_from("<I", d, pos)[0] >> 8
                        end = pos + 4 + total
                    else:                    # tiny EH section
                        datasize = d[pos + 1]
                        end = pos + 4 + datasize
                except Exception:
                    pass
            return off, end, hsize
        return None

    def build_body_index(self):
        entries = []
        for mi, m in enumerate(self.methods, start=1):
            if not m["rva"]:
                continue
            br = self.body_range(mi)
            if br:
                entries.append((br[0], br[1], mi))
        entries.sort()
        self._body_index = entries
        return entries

    def method_at_off(self, off):
        if self._body_index is None:
            self.build_body_index()
        starts = [e[0] for e in self._body_index]
        i = bisect.bisect_right(starts, off) - 1
        if i < 0:
            return None
        s, e, mi = self._body_index[i]
        if s <= off < e:
            return mi
        return None

    def disasm(self, method_idx):
        """returns (instructions, info) with resolved operands"""
        m = self.methods[method_idx - 1]
        br = self.body_range(method_idx)
        if br is None:
            return [], {"error": "no-body"}
        start, end, hsize = br
        # NOTE: pass the whole body (header included); CilMethodBody parses the header itself
        body = CilMethodBody(_Reader(self.data[start:end]))
        return body.instructions, {"method": self.method_name(method_idx, with_sig=True),
                                   "local_sig": body.local_var_sig_tok,
                                   "max_stack": body.max_stack}

    def operand_str(self, insn):
        op = insn.opcode.name
        o = insn.operand
        from dncil.cil.body import Token
        from dncil.cil.body.reader import StringToken
        if o is None:
            return ""
        if isinstance(o, StringToken):
            return '"%s"' % (us_at(self.us, o.value & 0xFFFFFF) or "")
        if isinstance(o, Token):
            tok = o.value
            t = tok >> 24
            i = tok & 0xFFFFFF
            if t == 0x70:                     # user string
                return '"%s"' % (us_at(self.us, i) or "")
            if t == 0x06:
                return "method " + self.method_name(i, with_sig=True)
            if t == 0x04:
                ft = self.typedef_name(self.field_type[i]) if i < len(self.field_type) else "?"
                return "field %s::%s" % (ft, self.fields[i - 1]["name"])
            if t == 0x0A:
                return "memberref " + self.memberref_name(i)
            if t == 0x01:
                return "typeref " + self.typeref_name(i)
            if t == 0x02:
                return "type " + self.typedef_name(i)
            if t == 0x1B:
                return "typespec " + self.typespec_str(i)
            if t == 0x2B:
                return "methodspec " + self.methodspec_name(i)
            return "tok %#x" % tok
        if isinstance(o, float):
            return repr(o)
        if isinstance(o, list):
            return "switch(%s)" % ", ".join("IL_%04x" % x for x in o)
        return str(o)

    def il_text(self, method_idx):
        insns, info = self.disasm(method_idx)
        lines = ["# %s" % info.get("method", "?")]
        for ins in insns:
            lines.append("IL_%04x: %-14s %s" % (ins.offset, ins.opcode.name, self.operand_str(ins)))
        return "\n".join(lines)

    # ------------------------------------------------------------------ #
    # token reference scan
    # ------------------------------------------------------------------ #
    def _scan_token(self, token, section=".text", need_disasm_check=None):
        """find file offsets in .text containing little-endian 4-byte token"""
        pat = struct.pack("<I", token)
        hits = []
        sec = [s for s in self.sections if s[0] == section]
        if not sec:
            return hits
        _, va, vsize, rawptr, rawsize = sec[0]
        blob = self.data[rawptr:rawptr + rawsize]
        pos = 0
        while True:
            p = blob.find(pat, pos)
            if p < 0:
                break
            hits.append(rawptr + p)
            pos = p + 1
        return hits

    def find_string_refs(self, substrings, exact=False, limit=None):
        """map every IL reference to strings containing substring -> [(method_idx, insn)]"""
        wanted = {}
        for off, s in (self.us_index or self.build_us_index()):
            ok = any((s == w) if exact else (w in s) for w in substrings)
            if ok:
                wanted[0x70000000 | off] = s
        results = []
        for tok, s in wanted.items():
            for foff in self._scan_token(tok):
                mi = self.method_at_off(foff)
                if mi is None:
                    continue
                results.append((mi, foff, s))
        # dedupe + optionally verify by disassembly
        seen = set()
        out = []
        for mi, foff, s in results:
            key = (mi, foff)
            if key in seen:
                continue
            seen.add(key)
            out.append({"method_idx": mi, "file_off": foff, "string": s})
        if limit:
            out = out[:limit]
        return out

    def find_token_refs(self, token, kind="method"):
        out = []
        for foff in self._scan_token(token):
            mi = self.method_at_off(foff)
            if mi is None:
                continue
            out.append({"method_idx": mi, "file_off": foff})
        return out

    def find_callers(self, method_idx, max_hits=200):
        """find methods that reference the given MethodDef token; verified via disassembly"""
        token = 0x06000000 | method_idx
        out = []
        for foff in self._scan_token(token):
            mi = self.method_at_off(foff)
            if mi is None or mi == method_idx:
                continue
            out.append(mi)
        # verify + dedupe
        res = []
        seen = set()
        for mi in out:
            if mi in seen:
                continue
            seen.add(mi)
            try:
                insns, _ = self.disasm(mi)
            except Exception:
                continue
            ok = False
            for ins in insns:
                o = ins.operand
                if o is not None and hasattr(o, "value") and o.value == token:
                    ok = True
                    break
            if ok:
                res.append(mi)
            if len(res) >= max_hits:
                break
        return res

    def methodspec_tokens_for(self, method_idx):
        """tokens (0x2B......) of MethodSpec rows that instantiate the given MethodDef"""
        out = []
        for i, ms in enumerate(self.methodspec, start=1):
            d = parse_coded(ms["method_raw"], 1, ("MethodDef", "MemberRef"))
            if d and d[0] == "MethodDef" and d[1] == method_idx:
                out.append(0x2B000000 | i)
        return out

    def find_callers_any(self, method_idx, max_hits=400):
        """callers via MethodDef token OR any MethodSpec token bound to it"""
        tokens = [0x06000000 | method_idx] + self.methodspec_tokens_for(method_idx)
        res, seen = [], set()
        for token in tokens:
            hits = set()
            for foff in self._scan_token(token):
                mi = self.method_at_off(foff)
                if mi is not None and mi != method_idx:
                    hits.add(mi)
            for mi in hits:
                if mi in seen:
                    continue
                seen.add(mi)
                try:
                    insns, _ = self.disasm(mi)
                except Exception:
                    continue
                for ins in insns:
                    o = ins.operand
                    if o is not None and hasattr(o, "value") and o.value == token:
                        res.append(mi)
                        break
                if len(res) >= max_hits:
                    return res
        return res

    def find_field_accessors(self, field_idx, max_hits=200):
        token = 0x04000000 | field_idx
        hits = []
        for foff in self._scan_token(token):
            mi = self.method_at_off(foff)
            if mi is not None:
                hits.append(mi)
        res = []
        seen = set()
        for mi in hits:
            if mi in seen:
                continue
            seen.add(mi)
            try:
                insns, _ = self.disasm(mi)
            except Exception:
                continue
            uses = []
            for ins in insns:
                o = ins.operand
                if o is not None and hasattr(o, "value") and o.value == token:
                    uses.append(ins.opcode.name)
            if uses:
                res.append((mi, sorted(set(uses))))
            if len(res) >= max_hits:
                break
        return res

    def tokens_for_name(self, needle, kind="field", subtype="contains", limit=50):
        """find Field/Method/TypeDef/MemberRef tokens whose resolved name matches needle"""
        res = []
        if kind == "field":
            for i, f in enumerate(self.fields, start=1):
                nm = f["name"] or ""
                ok = (nm == needle) if subtype == "exact" else (needle in nm)
                if ok:
                    res.append((0x04000000 | i, "%s::%s" % (self.typedef_name(self.field_type[i]), nm)))
        elif kind == "method":
            for i, m in enumerate(self.methods, start=1):
                nm = m["name"] or ""
                ok = (nm == needle) if subtype == "exact" else (needle in nm)
                if ok:
                    res.append((0x06000000 | i, self.method_name(i, with_sig=True)))
        elif kind == "typedef":
            for i, t in enumerate(self.types, start=1):
                nm = t["name"] or ""
                ok = (nm == needle) if subtype == "exact" else (needle in nm)
                if ok:
                    res.append((0x02000000 | i, self.typedef_name(i)))
        elif kind == "memberref":
            for i, m in enumerate(self.memberrefs, start=1):
                nm = m["name"] or ""
                ok = (nm == needle) if subtype == "exact" else (needle in nm)
                if ok:
                    res.append((0x0A000000 | i, self.memberref_name(i)))
        return res[:limit]


class _Reader(CilMethodBodyReaderBase):
    """CilMethodBodyReaderBase over a plain byte buffer"""

    def __init__(self, data):
        self.data = data
        self.off = 0

    def read(self, n):
        b = self.data[self.off:self.off + n]
        self.off += n
        return b

    def tell(self):
        return self.off

    def seek(self, rva):
        self.off = rva
        return rva


if __name__ == "__main__":
    import sys
    a = Assembly(sys.argv[1])
    print("assembly:", a.path)
    print("types:", len(a.types), "methods:", len(a.methods), "fields:", len(a.fields))
    if len(sys.argv) > 2:
        print(a.il_text(int(sys.argv[2])))
