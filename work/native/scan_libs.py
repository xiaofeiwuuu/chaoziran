#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Scan all shipped arm64 .so files for map-generation and network/crypto evidence.

Writes:
  work/native/native_scan.json   - per-lib keyword hits (offsets + context string)
  work/native/native_scan.txt    - human-readable summary
"""
import json
import os
import re
import struct
import sys

LIBDIR = 'apk_extract/libs_tmp/lib/arm64-v8a'
OUT_DIR = 'work/native'

# keyword groups (case-insensitive)
GROUPS = {
    'mapgen': [
        r'dungeon', r'dungen', r'terrain', r'procedural', r'generate', r'generator',
        r'randommap', r'random_map', r'room', r'tilemap', r'doorway', r'wavefunction',
        r'levelgen', r'level_gen', r'maplayout', r'map_layout', r'seed',
        r'navmesh', r'pathfind', r'astar', r'assetbundle', r'instantiate',
    ],
    'network': [
        r'socket', r'\bsend\b', r'\brecv\b', r'\bconnect\b', r'getaddrinfo',
        r'websocket', r'ws://', r'wss://', r'\bkcp\b', r'\bquic\b', r'\btcp\b',
        r'\budp\b', r'protobuf', r'messagepack', r'flatbuffer', r'\bhttp',
    ],
    'crypto': [
        r'\baes\b', r'xxtea', r'\brc4\b', r'\btls\b', r'\bssl\b', r'mbedtls',
        r'openssl', r'boringssl', r'\bcrypto', r'encrypt', r'decrypt',
        r'handshake', r'\bxor\b', r'sm4', r'sm2', r'chacha', r'poly1305',
        r'rijndael', r'\bnonce\b', r'\bhmac\b',
    ],
}
COMPILED = {g: [re.compile(p, re.I) for p in pats] for g, pats in GROUPS.items()}


def strings_with_offsets(data, minlen=4):
    """yield (offset, bytes) for printable-ascii runs"""
    for m in re.finditer(rb'[\x20-\x7e]{%d,}' % minlen, data):
        yield m.start(), m.group()


def elf_info(data):
    info = {'valid_elf': data[:4] == b'\x7fELF'}
    if not info['valid_elf']:
        return info
    try:
        machine = struct.unpack_from('<H', data, 18)[0]
        info['machine'] = machine
    except Exception:
        pass
    return info


def dynsym_names(data):
    """minimal ELF64 dynsym/dynstr reader -> list of symbol names (defined+undefined)"""
    try:
        e_shoff = struct.unpack_from('<Q', data, 0x28)[0]
        e_shentsize = struct.unpack_from('<H', data, 0x3A)[0]
        e_shnum = struct.unpack_from('<H', data, 0x3C)[0]
        e_shstrndx = struct.unpack_from('<H', data, 0x3E)[0]
        secs = []
        for i in range(e_shnum):
            off = e_shoff + i * e_shentsize
            name, typ, flags, addr, offset, size, link, info_, align, entsize = \
                struct.unpack_from('<IIQQQQIIQQ', data, off)
            secs.append(dict(name=name, typ=typ, addr=addr, offset=offset,
                             size=size, link=link, entsize=entsize))
        if e_shstrndx >= len(secs):
            return []
        shstr = secs[e_shstrndx]
        names = []
        for s in secs:
            if s['typ'] != 11:  # SHT_DYNSYM
                continue
            strtab = secs[s['link']] if s['link'] < len(secs) else None
            if not strtab:
                continue
            for j in range(0, s['size'] // 24):
                o = s['offset'] + j * 24
                st_name = struct.unpack_from('<I', data, o)[0]
                if st_name == 0:
                    continue
                so = strtab['offset'] + st_name
                e = data.find(b'\0', so, so + 400)
                if e < 0:
                    continue
                names.append(data[so:e].decode('latin1'))
        return names
    except Exception:
        return []


def main():
    libs = sorted(f for f in os.listdir(LIBDIR) if f.endswith('.so'))
    result = {}
    lines = []
    for fn in libs:
        path = os.path.join(LIBDIR, fn)
        data = open(path, 'rb').read()
        info = elf_info(data)
        hits = {}
        for group, rxlist in COMPILED.items():
            ghits = []
            seen = set()
            for off, s in strings_with_offsets(data):
                sl = s.decode('latin1')
                for rx in rxlist:
                    if rx.search(sl):
                        key = sl[:160]
                        if key in seen:
                            break
                        seen.add(key)
                        ghits.append({'off': off, 'str': key, 'pat': rx.pattern})
                        break
            hits[group] = ghits
        syms = dynsym_names(data)
        sym_hits = {}
        for group, rxlist in COMPILED.items():
            sh = [n for n in syms if any(rx.search(n) for rx in rxlist)]
            if sh:
                sym_hits[group] = sh[:200]
        result[fn] = dict(size=len(data), elf=info, sym_count=len(syms),
                          str_hits=hits, sym_hits=sym_hits)
        lines.append(f"=== {fn}  size={len(data)}  dynsym={len(syms)}")
        for g in GROUPS:
            hs = hits[g]
            lines.append(f"   strings[{g:8s}] = {len(hs)}")
            for h in hs[:12]:
                lines.append(f"      0x{h['off']:08x}  {h['str'][:130]}")
            if len(hs) > 12:
                lines.append(f"      ... (+{len(hs)-12} more)")
            if g in sym_hits:
                lines.append(f"   symbols[{g:8s}] = {len(sym_hits[g])}: {sym_hits[g][:20]}")
    json.dump(result, open(os.path.join(OUT_DIR, 'native_scan.json'), 'w'), indent=1)
    open(os.path.join(OUT_DIR, 'native_scan.txt'), 'w').write('\n'.join(lines) + '\n')
    print('libs scanned:', len(libs))
    print('written work/native/native_scan.json / native_scan.txt')


if __name__ == '__main__':
    main()
