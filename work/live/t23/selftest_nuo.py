"""傩面计数自测（合成数据）：这份抓包里没有傩面实体，所以用伪造的 852 消息走一遍 apply_852 的真实代码路径。
不起 HTTP、不写缓存。  .venv/bin/python work/live/t23/selftest_nuo.py"""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + '/..')
import live_map_v2 as V
real = V.CACHE; V.CACHE = tempfile.mkdtemp(prefix='t23self_')
raw = open(real + '/layout_90032.bin', 'rb').read(); V.set_layout(V.LP.decode_bytes(raw), None, 'file')
g = V.GAME; UID = V.UID
tpl_nuo = next(i for i in g.tpl if g.ent.get(i) in V.NUO_PID)
tpl_box = next(i for i in g.tpl if V.DB.name.get(g.ent.get(i)) == '虫谷宝椁')
mask = V._mask_site(g)
A = lambda k, vals, sc=None, **kw: dict({'HHNFGDKELPA': [k], 'JHBODKBIJPF': list(vals)}, **({'LDIPJIKLJFH': [sc]} if sc else {}), **kw)
R = lambda rid, kind, lid, *attrs: {'MGANIJPOKGJ': [rid], 'GBKPIAPPCME': [lid] if lid else [], 'HNBAFLEAHAE': [kind], 'CEHIKADCFOG': list(attrs)}
queue = []; V.dec.decode = lambda name, body: queue.pop(0)
ts = [1000.0]
def send(*recs, gone=()):
    queue.append({'IPHHIBLGEOL': list(recs), 'KGHDONLJCDP': list(gone)}); ts[0] += 1; V.apply_852(b'\x00\x03\x03\x54', ts[0], 'k')
def bag(*rids):      # ActorBag：repeated 2 { 2: rid }
    def vi(n):
        o = b''
        while True:
            b = n & 0x7f; n >>= 7; o += bytes([b | (0x80 if n else 0)])
            if not n: return o
    return {'MAFBGJDPKPH': [b''.join(b'\x12' + bytes([len(b'\x10' + vi(r))]) + b'\x10' + vi(r) for r in rids).hex()]}
def chk(tag, **want):
    s = V.nuo_snapshot(g); bad = {k: (s[k], v) for k, v in want.items() if s[k] != v}
    print(('OK  ' if not bad else 'FAIL') + ' %-34s have=%d/%d placed=%d mine=%d held=%d ground=%d src=%s %s' % (tag, s['have'], s['need'], s['placed'], s['mine'], s['held'], s['ground'], s['src'], bad or ''))
    return not bad
ok = True
send(R(500, 4, UID, A(1, [20000, -200000, -60000], 1000)))
ok &= chk('开局：只有模板实体', have=0, src='tpl', ground=0)
send(R(900, 2, tpl_box, A(1, [10000000, 0, 0], 1000)))
send(R(900, 2, None, A(23, [2018, -20000, -6078, 0], 100)))
send(R(900, 2, None, A(73, [500, 4, 100, 5, 0, 5000, 0], 100)))
print('     开棺 ->', sorted(g.opened), 'open_log', [o[0] for o in g.open_log])
send(R(901, 2, tpl_nuo, A(1, [21000, -200000, -61000], 1000), A(41, [3000])))
s = V.nuo_snapshot(g); print('     傩面#1 来源:', s['items'][0].get('from'), s['items'][0].get('fromN')); ok &= s['items'][0].get('from') == 100535
ok &= chk('棺材里掉出 1 个（地上）', have=0, ground=1, src='seen')
send(R(901, 2, None, A(34, [500, 1], 100)))
ok &= chk('我捡起来', have=1, mine=1, ground=0)
send(R(902, 2, tpl_nuo, A(1, [50000, -200000, -10000], 1000)), R(903, 2, tpl_nuo, A(1, [52000, -200000, -10000], 1000)))
ok &= chk('又出现 2 个（来源不明，地上）', have=1, ground=2)
send(R(600, 4, 12345, A(164, [], **bag(902))))
ok &= chk('队友背包里有 #2（ActorBag）', have=2, held=1, ground=1)
send(R(500, 4, UID, A(164, [], **bag(901, 903))))
ok &= chk('我背包里有 #1 #3 → 集满', have=3, mine=2, held=1, ground=0)
send(R(500, 4, UID, A(1, [int(mask['x'] * 1000) + 1500, -186200, int(mask['z'] * 1000)], 1000)))
send(gone=[901])
ok &= chk('我在面具台旁，#1 消失 → 记为已放', have=3, placed=1, mine=1, held=1)
print('ALL OK' if ok else 'SOME FAILED'); sys.exit(0 if ok else 1)
