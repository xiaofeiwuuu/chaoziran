#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Disassemble libjelib.so functions with PLT-veneer/GOT import annotation."""
import json
import struct
import sys
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
from elftools.elf.elffile import ELFFile

SO = 'apk_extract/libs_tmp/lib/arm64-v8a/libjelib.so'

f = open(SO, 'rb')
data = f.read()
e = ELFFile(open(SO, 'rb'))
dynsym = e.get_section_by_name('.dynsym')

# reloc: GOT slot VA -> symbol name
got2name = {}
for secname in ('.rela.plt', '.rela.dyn'):
    sec = e.get_section_by_name(secname)
    if not sec:
        continue
    for r in sec.iter_relocations():
        off = r['r_offset']
        symidx = r['r_info_sym']
        try:
            nm = dynsym.get_symbol(symidx).name
        except Exception:
            continue
        if nm:
            got2name[off] = nm

# veneers: map stub VA -> imported symbol name
md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
md.detail = True
veneers = {}
import re
# scan for pattern: adrp x16 ...; ldr x17,[x16,#off]; ...; br x17
for va in range(0, min(len(data), 0x20000), 4):
    pass
# simpler: build from known thunk range by regex over disasm is slow; use word patterns
words = struct.unpack_from('<%dI' % (len(data) // 4), data, 0)
for i in range(len(words) - 3):
    w = words[i]
    if (w & 0x9F000000) != 0x90000000:  # ADRP
        continue
    rd = w & 0x1F
    if rd not in (16,):
        continue
    immlo = (w >> 29) & 3
    immhi = (w >> 5) & 0x7FFFF
    imm = (immhi << 2 | immlo)
    if imm & (1 << 20):
        imm -= 1 << 21
    page = (i * 4 & ~0xFFF) + (imm << 12)
    w2 = words[i + 1]
    if (w2 & 0xFFC00000) != 0xF9400000:  # LDR x, [xN, #imm12*8]
        continue
    rn = (w2 >> 5) & 0x1F
    if rn != 16:
        continue
    imm12 = (w2 >> 10) & 0xFFF
    slot = page + imm12 * 8
    nxt = words[i + 3] if i + 3 < len(words) else 0
    if (nxt & 0xFFFFFC1F) == 0xD61F0000:  # br x17
        name = got2name.get(slot)
        if name:
            veneers[i * 4] = name


def symva(name):
    for s in dynsym.iter_symbols():
        if s.name == name:
            return s['st_value'], s['st_size']
    return None, None


def disasm(va, size, maxn=200, label=''):
    print('=' * 110)
    print(f'{label}  VA=0x{va:x} size={size}')
    n = 0
    for ins in md.disasm(data[va:va + size], va):
        ann = ''
        if ins.mnemonic in ('bl', 'b') and ins.op_str.startswith('#'):
            try:
                tgt = int(ins.op_str[1:], 0)
                if tgt in veneers:
                    ann = '   ; ' + veneers[tgt]
            except ValueError:
                pass
        print(f'  0x{ins.address:06x}  {ins.mnemonic:8s} {ins.op_str:60s}{ann}')
        n += 1
        if n >= maxn:
            break


if __name__ == '__main__':
    what = sys.argv[1]
    maxn = int(sys.argv[2]) if len(sys.argv) > 2 else 200
    va, size = symva(what)
    if va is None:
        print('symbol not found:', what)
        sys.exit(1)
    disasm(va, size, maxn, what)
