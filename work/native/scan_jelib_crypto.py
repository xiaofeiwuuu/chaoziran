#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Scan libjelib.so (native game protocol lib) for any XOR/crypto transformation in the
send/recv data path. Evidence that the wire payload is *not* encrypted."""
import re
import struct
from collections import Counter
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
from elftools.elf.elffile import ELFFile

SO = 'apk_extract/libs_tmp/lib/arm64-v8a/libjelib.so'


def main():
    data = open(SO, 'rb').read()
    e = ELFFile(open(SO, 'rb'))
    # .text range from program headers (first executable PT_LOAD)
    text = None
    for p in e.iter_segments():
        if p['p_type'] == 'PT_LOAD' and p['p_flags'] & 1:
            text = (p['p_offset'], p['p_filesz'])
    print('text:', hex(text[0]), hex(text[1]))
    code = data[text[0]:text[0] + text[1]]
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = False
    eors = []
    loop_pattern = 0
    for ins in md.disasm(code, text[0]):
        if ins.mnemonic == 'eor':
            eors.append((ins.address, ins.op_str))
    print('total eor instructions in .text:', len(eors))
    imm_eors = [x for x in eors if '#' in x[1]]
    print('eor with immediate:', len(imm_eors))
    for a, o in imm_eors[:20]:
        print(f'   0x{a:06x} eor {o}')
    # byte-XOR loop heuristic: address window containing ldrb + eor + strb within 12 insns
    mnem = []
    for ins in md.disasm(code, text[0]):
        mnem.append((ins.address, ins.mnemonic))
    idx = {a: (i, m) for i, (a, m) in enumerate(mnem)}
    # simple scan: eor preceded by ldrb within 4 and followed by strb within 4
    hits = []
    for i, (a, m) in enumerate(mnem):
        if m != 'eor':
            continue
        prev = [x[1] for x in mnem[max(0, i - 4):i]]
        nxt = [x[1] for x in mnem[i + 1:i + 5]]
        if 'ldrb' in prev and 'strb' in nxt:
            hits.append(a)
    print('byte-load/store + eor (XOR transform) patterns:', len(hits), [hex(x) for x in hits[:10]])
    # known cipher constants
    for name, pat in [('TEA/XXTEA delta 0x9E3779B9', struct.pack('<I', 0x9E3779B9)),
                      ('AES sbox head', bytes.fromhex('637c777bf26b6fc5')),
                      ('RC4 "Key" 0x01020304', bytes.fromhex('04030201'))]:
        c = data.count(pat)
        print(f'constant {name}: {c} occurrence(s)')
    # any crypto/encrypt symbol names
    ds = e.get_section_by_name('.dynsym')
    names = [s.name for s in ds.iter_symbols() if s.name]
    rx = re.compile(r'(?<!Un)(?<!un)(?<!as)(?<!de)(?<!en)(?:crypt|encipher|aes|xxtea|rc4|tea)|(?:^|[^a-z])(?:md5|sha1|sha256|hmac|rsa|cipher)', re.I)
    sus = [n for n in names if re.search(r'encrypt|decrypt|cipher|aes_|xxtea|rc4|_tea|crypt', n, re.I)]
    print('crypto-looking exported symbols:', len(sus), sus[:20])
    # strings with crypto words
    for pat in [b'encrypt', b'decrypt', b'AES', b'XXTEA', b'RC4', b'key=', b'secret', b'hmac', b'nonce']:
        print('string', pat, 'count', data.count(pat))


if __name__ == '__main__':
    main()
