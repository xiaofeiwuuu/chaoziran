#!/usr/bin/env python
"""
show_evidence.py -- print the IL snippets that work/proto/REPORT.md cites.

    .venv/bin/python work/proto/show_evidence.py > work/proto/evidence.txt

Read-only reuse of work/dll/cache/UpdateScript_500.pkl.
"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "work", "dll"))
from dlib import Assembly  # noqa: E402

CACHE = os.path.join(ROOT, "work", "dll", "cache", "UpdateScript_500.pkl")
RAW = os.path.join(ROOT, "apk_extract", "dlls", "UpdateScript_500.dll")

a = Assembly(CACHE, RAW)


def tidx(n):
    for i in range(1, len(a.types) + 1):
        if a.typedef_name(i, full=False) == n:
            return i
    return None


def methods_of(ti):
    ms = a.types[ti - 1]["method_start"]
    me = a.types[ti]["method_start"] if ti < len(a.types) else len(a.methods) + 1
    return range(ms, me)


def codec(tname, args):
    ti = tidx(tname)
    for mi in methods_of(ti):
        try:
            ret, ar, g, cc = a.method_sig_parts(a.methods[mi - 1]["sig_off"])
        except Exception:
            continue
        if ret == "int" and ar == args:
            return mi
    return None


def hdr(t):
    print("\n" + "=" * 100)
    print(t)
    print("=" * 100)


def show(tname, args, keep=None, limit=None):
    mi = codec(tname, args)
    print("# %s" % a.method_name(mi, with_sig=True))
    lines = a.il_text(mi).splitlines()
    if keep is None:
        sel = lines
    else:
        sel = []
        for i, l in enumerate(lines):
            if any(k in l for k in keep):
                sel.extend(lines[max(0, i - 2):i + 3])
                sel.append("   ---")
    if limit:
        sel = sel[:limit]
    print("\n".join(sel))


def switch_info(tname):
    mi = codec(tname, ["byte[]", "int", "int"])
    insns, _ = a.disasm(mi)
    for k, ins in enumerate(insns):
        if ins.opcode.name == "switch":
            print("switch at IL_%04x  case_count=%d" % (ins.offset, len(ins.operand)))
            print("targets:", ["IL_%04x" % t for t in ins.operand])
            nxt = insns[k + 1]
            print("default (instr after switch): %s %s" % (nxt.opcode.name, a.operand_str(nxt)))
            return
    print("(no switch; chained comparisons)")


hdr("[A] Unmarshal 骨架：tag 读取 -> fieldnum=tag>>3 / wire=tag&7 -> switch(fieldnum-1)")
show("AJOKJHNCMBN", ["byte[]", "int", "int"], keep=None, limit=48)
switch_info("AJOKJHNCMBN")
print("\n# AJOKJHNCMBN 每个 case：wire 检查 + 写字段 + 读值（tag1=uint / tag2=repeated message）")
show("AJOKJHNCMBN", ["byte[]", "int", "int"],
     keep=["AJOKJHNCMBN::PBNJGHJGPLN", "AJOKJHNCMBN::CNGBNLHJIGP",
           "DGBMDMPILIN(byte[], byref int, byref uint, int)",
           "AMNONEIIFBN::FNMFCIKDGIO", "List`1<AMNONEIIFBN>::Add"], limit=40)

hdr("[B] wire 5 = zigzag varint（float = round(v*100)）")
print("## 读：KKDKCMNIICK(uint)->int 是 zigzag 解码，/100.0f 得到 float；wire 检查常量 = 5")
show("DJEMNPPNBAJ", ["byte[]", "int", "int"],
     keep=["ldc.i4.5", "KKDKCMNIICK", "ldc.r4", "stfld"], limit=40)
print("\n## 写：Math.Round(v*100) -> IMKEMDGBMDA(int)（zigzag 编码）-> CMDJMOGBOEL(varint)；tag 字节 13/21/29")
show("DJEMNPPNBAJ", ["byte[]", "int"],
     keep=["stelem.i1", "ldc.i4.s       13", "ldc.i4.s       21", "ldc.i4.s       29",
           "IMKEMDGBMDA", "Math::Round", "ldc.r4         100.0"], limit=60)
print("\n## zigzag 编解码 helper 本体")
for helper, args in (("KKDKCMNIICK", ["uint"]), ("IMKEMDGBMDA", ["int"])):
    ti = tidx("OJMBCHDDDII")
    for mi in methods_of(ti):
        if a.methods[mi - 1]["name"] == helper:
            print(a.il_text(mi))
print("## varint 读器 DGBMDMPILIN(byte[], byref int, byref uint, int)")
ti = tidx("OJMBCHDDDII")
for mi in methods_of(ti):
    if a.methods[mi - 1]["name"] == "DGBMDMPILIN":
        try:
            ret, ar, g, cc = a.method_sig_parts(a.methods[mi - 1]["sig_off"])
        except Exception:
            continue
        if ar == ["byte[]", "byref int", "byref uint", "int"]:
            print("\n".join(a.il_text(mi).splitlines()[:26]))

hdr("[C] 关键字段 tag：GJIPJDLMBIB 的 switch 表 + tag33(POBAKKDMNIK)/tag15(KMMNMELFDOI) 的 case")
switch_info("GJIPJDLMBIB")
show("GJIPJDLMBIB", ["byte[]", "int", "int"],
     keep=["GJIPJDLMBIB::KMMNMELFDOI", "GJIPJDLMBIB::POBAKKDMNIK",
           "MCOEAHEDKEH::FNMFCIKDGIO", "AJOKJHNCMBN::FNMFCIKDGIO"], limit=44)
print("\n## 写侧：tag 常量 = 单字节 stelem.i1；tag>255 时按标准 varint 拆成多字节")
mi = codec("GJIPJDLMBIB", ["byte[]", "int"])
insns, _ = a.disasm(mi)
idx_by_field = {}
for k, ins in enumerate(insns):
    if ins.opcode.name == "ldfld":
        v = getattr(ins.operand, "value", None)
        if v and (v >> 24) == 0x04:
            idx_by_field.setdefault(a.fields[(v & 0xFFFFFF) - 1]["name"], k)
for fname, tag in (("KMMNMELFDOI", 122), ("POBAKKDMNIK", 266)):
    k = idx_by_field[fname]
    print("\n# %s (tag=%d = (%d<<3)|2)" % (fname, tag, tag >> 3))
    # first tag-byte store after the field reference
    j = k
    while j < len(insns):
        ins = insns[j]
        if ins.opcode.name.startswith("ldc.i4") and a:
            v = None
            nm = ins.opcode.name
            if nm == "ldc.i4":
                v = ins.operand
            elif nm == "ldc.i4.s":
                v = ins.operand
            elif nm.startswith("ldc.i4.") and nm.split(".")[-1].isdigit():
                v = int(nm.split(".")[-1])
            if v is not None and j + 1 < len(insns) and insns[j + 1].opcode.name == "stelem.i1":
                for ins2 in insns[j:j + (16 if tag > 255 else 9)]:
                    print("IL_%04x %-12s %s" % (ins2.offset, ins2.opcode.name, a.operand_str(ins2)))
                break
        j += 1
print("\n## tag>255 的 varint 编码示例：field33 的 tag = 266 = 0x10A -> 字节 0x8A 0x02")
print("## （0x8A=138 低 7 位=10，0x02<<7=256，10+256=266=(33<<3)|2）")

hdr("[D] 重复标量 = packed（wire 2 + length + 连续 varint）；读侧同时兼容 unpacked")
print("## 写侧（MCOEAHEDKEH.JBOPGPJDPCN : List<uint>，tag 90 = (11<<3)|2）")
show("MCOEAHEDKEH", ["byte[]", "int"],
     keep=["MCOEAHEDKEH::JBOPGPJDPCN", "ldc.i4.s       90", "BlockCopy",
           "newarr         typeref System.Byte", "CMDJMOGBOEL"], limit=60)
print("\n## 读侧：wire==0 单值分支 / wire!=0 -> packed 分支（brtrue 跳到 packed 循环）")
show("MCOEAHEDKEH", ["byte[]", "int", "int"],
     keep=["MCOEAHEDKEH::JBOPGPJDPCN", "List`1<uint>::Add", "brtrue"], limit=36)

hdr("[E] Dictionary 字段：外层 wire 2 块，内层 tag1=key / tag2=value，最后 set_Item")
show("GJIPJDLMBIB", ["byte[]", "int", "int"],
     keep=["CKKOOKAOBII", "MFCGGGHPCHK::FNMFCIKDGIO", "Dictionary`2<uint, MFCGGGHPCHK>::set_Item",
           "ldc.i4.1", "ldc.i4.2"], limit=46)
print("\n## 写侧 key 标量 / value 子消息")
show("GJIPJDLMBIB", ["byte[]", "int"],
     keep=["CKKOOKAOBII", "MFCGGGHPCHK::HDHCHLPBICC", "MFCGGGHPCHK::GKDEKMCHECF"], limit=24)

hdr("[F] 字段号空洞：MCOEAHEDKEH tag5 = 默认/跳过分支（switch target == default）")
switch_info("MCOEAHEDKEH")
print("\n（上表第 5 项即 tag5，其 target 与 default 相同 -> 该字段号未被 Unmarshal 处理，"
      "与 MCOEAHEDKEH 声明 21 个字段 + 空洞 tag5 一致）")

hdr("[G] 未知字段跳过 helper（注意 wire5 被当作 fixed32，与消息体语义不一致）")
ti = tidx("OJMBCHDDDII")
for mi in methods_of(ti):
    if a.methods[mi - 1]["name"] == "IELENGBLHHL":
        print(a.il_text(mi))
        break
