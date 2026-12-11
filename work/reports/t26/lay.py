import sys, os, pickle
sys.path.insert(0, 'work/live'); sys.argv = sys.argv[:1]
import live_map_v2 as V
os.makedirs('/tmp/t26/layouts', exist_ok=True)
res = {}
def on_layout(msg, raw):
    sp = V.first(msg, V.F_SPACE); open('/tmp/t26/layouts/%s.bin' % sp, 'wb').write(raw)
    res[sp] = {V.ent_id(e): (V.ent_pid(e), V.ent_pos(e), V.LP._v3(e.get(V.F_EROT)), V.first(e, 'BFNAMEHDAAO')) for e in V.ents_of(msg)}
tw = V.TcpWatch(on_layout=on_layout)
stop = type('S', (), {'is_set': lambda s: False})()
for rec in V.pcap_records('/tmp/live_chonggu.pcap', False, stop):
    if rec is None: continue
    r = V.parse_ip(rec[1], rec[2])
    if r and r[0] == 'tcp': tw.feed(r[1], r[2], r[3])
pickle.dump(res, open('/tmp/t26/rot.pkl', 'wb')); print(len(res))
