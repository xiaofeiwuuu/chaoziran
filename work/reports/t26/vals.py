import sys, pickle
sys.path.insert(0, 'work/live'); sys.argv = sys.argv[:1]
import live_map_v2 as V
flows = V.NC.UdpFlows(); stop = type('S', (), {'is_set': lambda s: False})()
res = {}   # key -> rid -> [lid, val, t0]
for rec in V.pcap_records('/tmp/live_chonggu.pcap', False, stop):
    if rec is None: continue
    r = V.parse_ip(rec[1], rec[2])
    if not r or r[0] == 'tcp': continue
    body = flows.payload(r[1], r[3])
    if not body or body[:4] != b'\x00\x03\x03\x54': continue
    try: msg = V.dec.decode('JNEHOJNBJPA', body[4:])
    except Exception: continue
    d = res.setdefault(r[1], {})
    for r_ in msg.get(V.F_RECS, []):
        if V.first(r_, V.F_KIND) not in (1, 2): continue
        rid = V.first(r_, V.F_RID); m = d.get(rid)
        if m is None: m = d[rid] = [V.first(r_, V.F_LID), None, rec[0]]
        for a in r_.get(V.F_ATTRS, []):
            if V.first(a, V.F_AID) == 41 and m[1] is None:
                v = V._vals(a); m[1] = v[0] if v else None
pickle.dump(res, open('/tmp/t26/vals.pkl', 'wb')); print('ok', len(res))
