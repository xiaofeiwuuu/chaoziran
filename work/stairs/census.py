import sys, os, collections
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'live'))
import live_map_v2 as M
cfg = {}
for r in M.cfg_records('UGC2PrefabConfig'):
    i = (r.get(1) or [None])[0]
    if isinstance(i, int): cfg[i] = r
msg = M.LP.decode_bytes(open(sys.argv[1], 'rb').read())
print('top keys', {k: len(v) for k, v in msg.items()})
cnt = collections.Counter(); ys = collections.defaultdict(list)
for e in msg['KMMNMELFDOI']:
    pid = (e.get('PBNJGHJGPLN') or [0])[0]; kind = (e.get('EHDOEHGAENH') or [0])[0]
    x, y, z = M.LP._v3(e.get('HOCJJPLIFDP'))
    nm = (cfg.get(pid, {}).get(2) or [''])[0]; f27 = ' '.join(s for s in cfg.get(pid, {}).get(27, []) if isinstance(s, str))
    k = (kind, pid, nm, f27, M.LP.is_placeholder(x, z), pid in M.ROOM_PREFABS)
    cnt[k] += 1; ys[k].append(round(y, 1))
for k, n in sorted(cnt.items()):
    if k[4]: continue
    print(n, k[:4], 'ROOM' if k[5] else '', sorted(set(ys[k]))[:8])
