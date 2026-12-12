#!/usr/bin/env python
"""
cfgschema.py -- 配置表（cfg/config__<Name>.bin）的字段号 -> 字段名。

DataConfig.<Name> 这些类的类型名 / 字段名没有被混淆；字段号在 Unmarshal 的 switch 里：
    ldloc.2; ldc.i4.1; sub; switch(IL_a, IL_b, ...)     第 i 个跳转目标 = 字段号 i+1
目标处第一条 stfld / ldfld / ldflda 引用的字段就是这个字段号对应的字段（指向公共“跳过”分支的目标没有字段引用 = 这个号没用）。
字段号稀疏的类用的是 ldloc.2; ldc.i4 N; beq/bne 链，同样处理。

用法（项目根）：
  .venv/bin/python work/dll/cfgschema.py GunItemConfig [MeleeAttackInfoConfig ...]   # 打印
  .venv/bin/python work/dll/cfgschema.py --dump GunItemConfig                         # 按字段名打印整张表
结果缓存在 work/dll/cache/cfg_schema.json（按类名），其它脚本用 schema(name) / named_records(name)。
"""
import json, os, re, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(HERE + '/../..')
sys.path.insert(0, HERE); sys.path.insert(0, ROOT + '/work/live')
CACHE = HERE + '/cache/cfg_schema.json'
_A = None; _S = None


def _asm():
    global _A
    if _A is None:
        from dlib import Assembly
        _A = Assembly(HERE + '/cache/UpdateScript_500.pkl', ROOT + '/apk_extract/dlls/UpdateScript_500.dll')
    return _A


def _extract(name):
    a = _asm(); full = 'DataConfig.' + name
    tids = [i for i in range(1, len(a.types) + 1) if a.typedef_name(i) == full]
    if not tids: return None
    tid = tids[0]; t = a.types[tid - 1]
    fs = t['field_start'] or 1; fe = a.types[tid]['field_start'] if tid < len(a.types) else len(a.fields) + 1
    ms = t['method_start'] or 1; me = a.types[tid]['method_start'] if tid < len(a.types) else len(a.methods) + 1
    ftype = {a.fields[i - 1]['name']: a.field_sig_str(i) for i in range(fs, fe)}
    mi = next((m for m in range(ms, me) if a.methods[m - 1]['name'] == 'Unmarshal'), None)
    if mi is None: return None
    lines = []
    for ln in a.il_text(mi).splitlines():
        m = re.match(r'IL_([0-9a-f]{4}): (\S+)\s*(.*)', ln)
        if m: lines.append((int(m.group(1), 16), m.group(2), m.group(3)))
    offs = [o for o, _, _ in lines]
    def first_field(off):
        """从 off 起、到下一个无条件 ret/br 之前，第一条引用本类字段的指令"""
        for o, op, arg in lines:
            if o < off: continue
            m = re.search(r'field ' + re.escape(full) + r'::(\w+)', arg)
            if m: return m.group(1)
            if o > off and op in ('br', 'br.s') : return None
        return None
    out = {}
    for k, (o, op, arg) in enumerate(lines):
        if op == 'switch':
            tg = [int(x, 16) for x in re.findall(r'IL_([0-9a-f]{4})', arg)]
            base = 1
            if k >= 2 and lines[k - 1][1] == 'sub' and lines[k - 2][1].startswith('ldc.i4'):
                base = _ldc(lines[k - 2])
            cnt = {}
            for x in tg: cnt[x] = cnt.get(x, 0) + 1
            for i, x in enumerate(tg):
                if cnt[x] > 1 and len(tg) > 2: continue          # 多个号指向同一处 = 跳过分支
                f = first_field(x)
                if f: out[i + base] = f
        elif op in ('beq', 'beq.s') and k >= 2 and lines[k - 2][1] == 'ldloc.2' and lines[k - 1][1].startswith('ldc.i4'):
            f = first_field(int(re.search(r'(\d+)', arg).group(1)) if not arg.startswith('IL_') else int(arg[3:], 16))
            if f: out[_ldc(lines[k - 1])] = f
        elif op in ('bne.un', 'bne.un.s') and k >= 2 and lines[k - 2][1] == 'ldloc.2' and lines[k - 1][1].startswith('ldc.i4'):
            f = first_field(lines[k + 1][0]) if k + 1 < len(lines) else None
            if f: out[_ldc(lines[k - 1])] = f
    return {str(n): [f, ftype.get(f, '?')] for n, f in sorted(out.items())}


def _ldc(line):
    op, arg = line[1], line[2]
    m = re.match(r'ldc\.i4\.(\d|m1)$', op)
    if m: return -1 if m.group(1) == 'm1' else int(m.group(1))
    return int(arg.strip().split()[0], 0)


def schema(name):
    """{字段号(int): (字段名, 类型串)}；类不存在 -> {}"""
    global _S
    if _S is None:
        try: _S = json.load(open(CACHE))
        except Exception: _S = {}
    if name not in _S:
        _S[name] = _extract(name) or {}
        try: json.dump(_S, open(CACHE, 'w'), ensure_ascii=False, indent=0)
        except OSError: pass
    return {int(k): tuple(v) for k, v in _S[name].items()}


def _val(v, typ):
    if isinstance(v, bytes):
        if 'float' in typ and len(v) % 4 == 0 and v: return [round(x, 4) for x in struct.unpack('<%df' % (len(v) // 4), v)] if len(v) > 4 else round(struct.unpack('<f', v)[0], 4)
        if 'double' in typ and len(v) == 8: return round(struct.unpack('<d', v)[0], 4)
        if 'List' in typ and ('uint' in typ or 'int' in typ):      # packed varint
            out = []; i = 0
            while i < len(v):
                x = 0; s = 0
                while True:
                    b = v[i]; i += 1; x |= (b & 0x7f) << s; s += 7
                    if not b & 0x80: break
                out.append(x)
            return out
    if isinstance(v, str) and 'List' in typ and ('uint' in typ or 'int' in typ or 'float' in typ): return _val(v.encode('utf-8', 'surrogateescape'), typ)
    return v


def named_records(name):
    """配置表逐条 -> {字段名: 值}（没解出名字的字段保留成 'f<号>'）"""
    from cfgdb import cfg_records
    sc = schema(name)
    for r in cfg_records(name):
        d = {}
        for k, vs in r.items():
            fn, typ = sc.get(k, ('f%d' % k, ''))
            vals = [_val(v, typ) for v in vs]
            d[fn] = vals[0] if len(vals) == 1 else vals
        yield d


if __name__ == '__main__':
    args = sys.argv[1:]; dump = '--dump' in args; args = [a for a in args if not a.startswith('--')]
    for n in args:
        sc = schema(n)
        print('== %s  %d 个字段' % (n, len(sc)))
        if dump:
            for r in named_records(n): print('  ', json.dumps(r, ensure_ascii=False, default=repr))
        else:
            for k, (f, t) in sorted(sc.items()): print('  %3d %-28s %s' % (k, f, t))
