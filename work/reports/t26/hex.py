import sys, pickle
sys.path.insert(0, 'work/live'); sys.argv = sys.argv[:1]
import live_map_v2 as V
def rv(b, i):
    x = s = 0
    while True:
        c = b[i]; i += 1; x |= (c & 127) << s; s += 7
        if c < 128: return x, i
def walk(b):
    i = 0
    while i < len(b):
        t, i = rv(b, i); f, w = t >> 3, t & 7
        if w == 0: v, i = rv(b, i); yield f, w, v
        elif w == 2: n, i = rv(b, i); yield f, w, b[i:i + n]; i += n
        elif w == 5: yield f, w, b[i:i + 4]; i += 4
        elif w == 1: yield f, w, b[i:i + 8]; i += 8
        else: return
flows = V.NC.UdpFlows(); stop = type('S', (), {'is_set': lambda s: False})()
T = 1796925089 + 10; want = {101845}; done = set()
for rec in V.pcap_records('/tmp/live_chonggu.pcap', False, stop):
    if rec is None: break
    if rec[0] < T: continue
    r = V.parse_ip(rec[1], rec[2])
    if not r or r[0] == 'tcp': continue
    body = flows.payload(r[1], r[3])
    if not body or body[:4] != b'\x00\x03\x03\x54': continue
    msg = V.dec.decode('JNEHOJNBJPA', body[4:])
    rids = [V.first(x, V.F_RID) for x in msg.get(V.F_RECS, [])]
    if not (want - done) & set(rids): continue
    print('ts=%.3f UDP %s:%d -> 手机, 消息体 %d 字节, 头 %s, 记录数 %d' % (rec[0], '.'.join(map(str, r[1][0])), r[1][1], len(body), body[:4].hex(), len(rids)))
    for f, w, v in walk(body[4:]):
        if w != 2: continue
        try: sub = list(walk(v))
        except Exception: continue
        ints = [x[2] for x in sub if x[1] == 0]
        hit = [x for x in ints if x in want - done]
        if hit:
            print(' 顶层字段 #%d 记录 rid=%s (%d 字节): %s' % (f, hit[0], len(v), v.hex()))
            for f2, w2, v2 in sub: print('    #%d w%d %s' % (f2, w2, v2 if w2 == 0 else v2.hex() + '  => ' + str([(a, c if b == 0 else c.hex()) for a, b, c in walk(v2)])))
    break
