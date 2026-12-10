#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Extract type/method/field metadata from UpdateScript_500.dll (managed hot-update assembly)."""
import json
import re
import sys
import dnfile

DLL = 'apk_extract/dlls/UpdateScript_500.dll'
OUT = 'work/native/update_script_meta.json'

KEY = re.compile(r'net|kcp|kcp|udp|tcp|socket|msg|message|protobuf|proto|native|scene|sync|rpc|encrypt|crypt|compress|serial|marshal|conn', re.I)


def main():
    data = open(DLL, 'rb').read()
    pe = dnfile.dnPE(data=data, fast_load=False)
    mt = pe.net.mdtables
    print('TypeDef', len(list(mt.TypeDef)), 'MethodDef', len(list(mt.MethodDef)),
          'Field', len(list(mt.Field)), 'ModuleRef', len(list(mt.ModuleRef)) if mt.ModuleRef else 0,
          'ImplMap', len(list(mt.ImplMap)) if mt.ImplMap else 0)
    # assembly refs
    refs = []
    for a in mt.AssemblyRef:
        refs.append(f'{str(a.Name)} {a.MajorVersion}.{a.MinorVersion}.{a.BuildNumber}.{a.RevisionNumber}')
    # typedefs with methods/fields
    types = []
    for td in mt.TypeDef:
        ns = str(td.TypeNamespace or '')
        nm = str(td.TypeName or '')
        full = (ns + '.' if ns else '') + nm
        if not KEY.search(full) and not re.match(r'^[A-Z]{6,12}$', nm):
            continue
        methods = []
        try:
            for m in td.MethodList:
                methods.append(str(getattr(m.row, 'Name', '')))
        except Exception:
            pass
        fields = []
        try:
            for f in td.FieldList:
                fields.append(str(getattr(f.row, 'Name', '')))
        except Exception:
            pass
        types.append(dict(full=full, namespace=ns, name=nm,
                          flags=str(getattr(td, 'Flags', '')),
                          methods=methods[:80], fields=fields[:80],
                          method_count=len(methods), field_count=len(fields)))
    # interesting method names across all methods
    all_method_names = set()
    for m in mt.MethodDef:
        n = str(getattr(m, 'Name', ''))
        if n and (n.startswith('libUdp') or 'cmdmsg' in n or n in ('Unmarshal', 'MarshalTo')):
            all_method_names.add(n)
    # #US strings with cmdmsg| patterns
    us = pe.net.user_strings
    us_cmd = []
    try:
        for usr in us.get_strings():
            s = usr.value if hasattr(usr, 'value') else str(usr)
            if isinstance(s, str) and 'cmdmsg|' in s:
                us_cmd.append(s)
    except Exception as e:
        print('user_strings err', e)
    out = dict(assembly_refs=refs, types=types,
               libudp_methods=sorted(all_method_names),
               us_cmdmsg_count=len(us_cmd), us_cmdmsg_sample=us_cmd[:40])
    json.dump(out, open(OUT, 'w'), indent=1, ensure_ascii=False)
    print('types matched:', len(types), '| us cmdmsg strings:', len(us_cmd))
    print('written', OUT)
    print('assembly refs:', refs)


if __name__ == '__main__':
    main()
