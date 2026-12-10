#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Parse a decrypted Il2Cpp v31 global-metadata.dat: header, images, assemblies,
type definitions.  Prints the AOT image list and keyword-matching type names."""
import json
import re
import struct
import sys

SEC_NAMES = [
    'stringLiteral', 'stringLiteralData', 'string', 'events', 'properties',
    'methods', 'parameterDefaultValues', 'fieldDefaultValues',
    'fieldAndParameterDefaultValueData', 'fieldMarshaledSizes', 'parameters',
    'fields', 'genericParameters', 'genericParameterConstraints',
    'genericContainers', 'nestedTypes', 'interfaces', 'vtableMethods',
    'interfaceOffsets', 'typeDefinitions', 'images', 'assemblies', 'fieldRefs',
    'referencedAssemblies', 'attributeData', 'attributeDataRange',
    'unresolvedVirtualCallParameterTypes',
    'unresolvedVirtualCallParameterRanges', 'windowsRuntimeTypeNames',
    'windowsRuntimeStrings', 'exportedTypeDefinitions']


class Meta:
    def __init__(self, path):
        self.d = open(path, 'rb').read()
        self.words = list(struct.unpack_from('<64I', self.d, 0))
        assert self.words[0] == 0xFAB11BAF, hex(self.words[0])
        self.version = self.words[1]
        self.sec = {n: (self.words[2 + 2 * i], self.words[3 + 2 * i])
                    for i, n in enumerate(SEC_NAMES)}
        self.soff = self.sec['string'][0]
        self.ssize = self.sec['string'][1]
        self._parse_images()
        self._parse_assemblies()
        self._parse_typedefs()

    # --- strings -----------------------------------------------------
    def string(self, idx):
        o = self.soff + idx
        if idx >= self.ssize or o >= len(self.d):
            return None
        e = self.d.find(b'\0', o, min(o + 400, self.soff + self.ssize))
        if e < 0:
            return None
        try:
            return self.d[o:e].decode('utf-8')
        except UnicodeDecodeError:
            return self.d[o:e].decode('latin1')

    # --- images ------------------------------------------------------
    def _parse_images(self):
        off, size = self.sec['images']
        self.images = []
        for i in range(size // 40):
            v = struct.unpack_from('<10I', self.d, off + i * 40)
            self.images.append(dict(
                index=i, name=self.string(v[0]), assemblyIndex=v[1],
                typeStart=v[2], typeCount=v[3], exportedTypeStart=v[4],
                exportedTypeCount=v[5], entryPointIndex=v[6], token=v[7],
                customAttributeStart=v[8], customAttributeCount=v[9]))

    # --- assemblies --------------------------------------------------
    def _parse_assemblies(self):
        off, size = self.sec['assemblies']
        self.assemblies = []
        for i in range(size // 64):
            v = struct.unpack_from('<14I', self.d, off + i * 64)
            self.assemblies.append(dict(
                index=i, imageIndex=v[0], token=v[1],
                referencedAssemblyStart=v[2], referencedAssemblyCount=v[3],
                name=self.string(v[4]), major=v[10], minor=v[11],
                build=v[12], revision=v[13]))

    # --- type definitions (v31: 88 bytes) -----------------------------
    def _parse_typedefs(self):
        off, size = self.sec['typeDefinitions']
        assert size % 88 == 0, size
        self.type_defs = []
        for i in range(size // 88):
            b = off + i * 88
            name_idx, ns_idx = struct.unpack_from('<II', self.d, b)
            flags = struct.unpack_from('<I', self.d, b + 28)[0]
            token = struct.unpack_from('<I', self.d, b + 84)[0]
            self.type_defs.append(dict(
                index=i, nameIndex=name_idx, namespaceIndex=ns_idx,
                name=self.string(name_idx), namespace=self.string(ns_idx),
                flags=flags, token=token))

    def image_of_type(self, type_index):
        for im in self.images:
            if im['typeStart'] <= type_index < im['typeStart'] + im['typeCount']:
                return im
        return None


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else 'work/il2cpp/global-metadata.dec.dat'
    out = sys.argv[2] if len(sys.argv) > 2 else 'work/il2cpp/meta_parsed.json'
    m = Meta(path)
    print(f'magic=0xFAB11BAF version={m.version} '
          f'images={len(m.images)} assemblies={len(m.assemblies)} '
          f'typedefs={len(m.type_defs)}')
    print('\n== AOT images (metadata) ==')
    for im in m.images:
        print(f"{im['index']:2d}  {im['name']:52s} "
              f"types={im['typeCount']:5d}")
    kw = re.compile(r'climb|dungeon|dungen|room|map', re.I)
    print('\n== type names matching Climb/Dungeon/Room/Map ==')
    hits = []
    for td in m.type_defs:
        full = (td['namespace'] + '.' if td['namespace'] else '') + td['name']
        if kw.search(td['name']) or kw.search(td['namespace']):
            im = m.image_of_type(td['index'])
            hits.append(dict(index=td['index'], full=full,
                             name=td['name'], namespace=td['namespace'],
                             image=im['name'] if im else None))
            print(f"{td['index']:5d}  {full:70s} [{im['name'] if im else '?'}]")
    json.dump(dict(version=m.version, images=m.images,
                   assemblies=m.assemblies, keyword_types=hits,
                   typeDefsCount=len(m.type_defs)),
              open(out, 'w'), indent=1, ensure_ascii=False)
    print(f'\nwritten {out}')


if __name__ == '__main__':
    main()
