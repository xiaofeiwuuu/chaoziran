import sys, os, glob, collections
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'live'))
import live_map_v2 as M
cfg = {}
for r in M.cfg_records('UGC2PrefabConfig'):
    i = (r.get(1) or [None])[0]
    if isinstance(i, int): cfg[i] = r
def desc(pid):
    r = cfg.get(pid, {})
    return '%s f12=%s f27=%s' % ((r.get(2) or ['?'])[0], r.get(12), r.get(27))
KEY = ('stair', 'Stair', '楼梯', '栈', '梯')
for p in sorted(glob.glob('/tmp/layouts/*.bin')):
    msg = M.LP.decode_bytes(open(p, 'rb').read())
    print('=====', os.path.basename(p))
    cnt = collections.Counter()
    for e in msg['KMMNMELFDOI']:
        pid = (e.get('PBNJGHJGPLN') or [0])[0]; kind = (e.get('EHDOEHGAENH') or [0])[0]
        x, y, z = M.LP._v3(e.get('HOCJJPLIFDP')); yaw = M.LP._v3(e.get('IKDJIBBHJEA'))
        nm = (cfg.get(pid, {}).get(2) or [''])[0]; f27 = ' '.join(s for s in cfg.get(pid, {}).get(27, []) if isinstance(s, str))
        cnt[(pid, kind, nm, f27, M.LP.is_placeholder(x, z))] += 1
        if any(k in nm or k in f27 for k in KEY) or pid in (10075, 600121):
            print('  STAIR pid=%d kind=%s %s | %s  pos=(%.2f,%.2f,%.2f) rot=(%.1f,%.1f,%.1f) id=%s' % (pid, kind, nm, f27, x, y, z, *yaw, (e.get('GBKPIAPPCME') or [None])[0]))
    if '-v' in sys.argv:
        for k, n in sorted(cnt.items(), key=lambda kv: (kv[0][1], kv[0][0])): print('   ', n, k)
