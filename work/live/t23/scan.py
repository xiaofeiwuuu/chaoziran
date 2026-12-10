"""TASK23 离线扫描：抓包里的傩面(100254) / 面具台 / 棺材 / 门 相关属性。只读。"""
import sys, os, threading, collections, json, pickle
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + '/..')
import live_map_v2 as V
LP = V.LP
path = sys.argv[1] if len(sys.argv) > 1 else '/tmp/live_chonggu.pcap'
EN = json.load(open(V.ROOT + '/work/proto/schema.json'))['enums']['LOCNFMJMODF']
lays = []
tw = V.TcpWatch(on_layout=lambda m, raw: lays.append((m, raw)))
stop = threading.Event()
ent = {}; epos = {}
recs = collections.OrderedDict()   # rid -> {kind,lid,attrs:{k:[(ts,vals)]}}
other = collections.Counter(); nuo_raw = []
NEEDLE = bytes([0x9e, 0x8f, 0x06])  # varint 100254
def varint(n):
    o = bytearray()
    while True:
        b = n & 0x7f; n >>= 7
        o.append(b | (0x80 if n else 0))
        if not n: return bytes(o)
NEEDLE = varint(100254); N2 = varint(9003506)
flows = {}
n852 = 0; t_first = t_last = None; sess = collections.Counter()
for rec in V.pcap_records(path, False, stop):
    ts, link, pkt = rec
    r = V.parse_ip(link, pkt)
    if not r: continue
    proto, key, seq, pay = r
    if proto == 'tcp':
        n0 = len(lays); tw.feed(key, seq, pay)
        if len(lays) != n0:
            m = lays[-1][0]; ent = {}; epos = {}
            for e in m.get('KMMNMELFDOI', []):
                eid = (e.get('GBKPIAPPCME') or [None])[0]; pid = (e.get('PBNJGHJGPLN') or [0])[0]
                ent[eid] = pid; epos[eid] = (pid,) + tuple(LP._v3(e.get('HOCJJPLIFDP')))
            print('LAYOUT @%.0f space=%s ents=%d' % (ts, (m.get('NCJFJOMJNMB') or [None])[0], len(ent)))
        continue
    # 自己做下行重组，保留所有 cmd
    if len(pay) < 12: continue
    t = pay[1]
    if t & 0x0f != 4 or t & 0x10: continue
    d = flows.get(key)
    if d is None:
        head = pay[10:14]
        if not (head[:2] == b'\x00\x03' or head == b'\x28\xb5\x2f\xfd'): continue
        d = flows[key] = V.Down()
    body = d.feed(pay)
    if not body: continue
    cmd = body[:4].hex()
    if body[:4] != b'\x00\x03\x03\x54':
        other[cmd] += 1
        if NEEDLE in body or N2 in body: nuo_raw.append((ts, cmd, len(body), body[:64].hex()))
        continue
    n852 += 1; sess[key] += 1
    t_first = t_first or ts; t_last = ts
    if N2 in body: nuo_raw.append((ts, '852:9003506', len(body), ''))
    try: msg = V.dec.decode('JNEHOJNBJPA', body[4:])
    except Exception as e: continue
    for r_ in msg.get('IPHHIBLGEOL', []):
        rid = (r_.get('MGANIJPOKGJ') or [None])[0]; lid = (r_.get('GBKPIAPPCME') or [None])[0]; kind = (r_.get('HNBAFLEAHAE') or [None])[0]
        o = recs.get((key, rid))
        if o is None: o = recs[(key, rid)] = {'kind': kind, 'lid': lid, 'a': {}, 't0': ts, 'raw': None}
        if lid: o['lid'] = lid
        if kind is not None: o['kind'] = kind
        extra = {k: v for k, v in r_.items() if k not in ('MGANIJPOKGJ', 'GBKPIAPPCME', 'HNBAFLEAHAE', 'CEHIKADCFOG')}
        if extra and o['raw'] is None: o['raw'] = extra
        for a in r_.get('CEHIKADCFOG', []):
            k = (a.get('HHNFGDKELPA') or [None])[0]
            L = o['a'].setdefault(k, [])
            if len(L) < 40 or k not in (1, 2, 16): L.append((ts, V._vals(a), {kk: vv for kk, vv in a.items() if kk not in ('HHNFGDKELPA', 'JHBODKBIJPF')}))
    for v in msg.get('KGHDONLJCDP', []):
        for rid in (v if isinstance(v, list) else [v]):
            o = recs.get((key, rid))
            if o: o['gone'] = ts
print('852 msgs', n852, 't', t_first, t_last, 'sessions', dict(sess))
print('other cmds', other.most_common(30))
print('raw hits', nuo_raw[:20], len(nuo_raw))
pickle.dump({'recs': recs, 'ent': ent, 'epos': epos, 'EN': EN, 'lays': [l[1] for l in lays]}, open('/tmp/t23_scan.pkl', 'wb'))
