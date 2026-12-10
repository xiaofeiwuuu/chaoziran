"""玩家实际换层的位置（地面真值）：整份 pcap 一口气回放，记录每次 y 跨层时离开楼面 / 到达楼面的 xz。
输出 /tmp/trans.json：{spaceId: {'floors': [...], 'kind40': [...], 'tr': [[from,to,x0,z0,x1,z1,t0,t1], ...], 'pts': n}}"""
import sys, os, json, threading, collections, datetime
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'live'))
import live_map_v2 as M
M.build_base = lambda *a, **k: b''
M.HUB.publish = lambda *a, **k: None
out = collections.OrderedDict(); cur = [None]
_set = M.set_layout
def set_layout(msg):
    _set(msg)
    sp = (msg.get('NCJFJOMJNMB') or [None])[0]
    k40 = []
    for e in msg['KMMNMELFDOI']:
        if (e.get('EHDOEHGAENH') or [0])[0] != 40: continue
        pid = (e.get('PBNJGHJGPLN') or [0])[0]; x, y, z = M.LP._v3(e.get('HOCJJPLIFDP'))
        if M.LP.is_placeholder(x, z): continue
        k40.append([pid, M.DB.name.get(pid, ''), round(x, 2), round(y, 2), round(z, 2), M.LP._v3(e.get('IKDJIBBHJEA'))[1], pid in M.ROOM_PREFABS, (e.get('GBKPIAPPCME') or [None])[0]])
    cur[0] = out[str(sp)] = {'floors': M.GAME.floors, 'k40': k40, 'pts': []}
M.set_layout = set_layout
_own = M._own_pos
def own(g, x, y, z, ts, now_ms):
    _own(g, x, y, z, ts, now_ms)
    if cur[0] is not None: cur[0]['pts'].append([round(x, 2), round(y, 2), round(z, 2), round(ts, 2)])
M._own_pos = own
for ts, link, pkt in M.pcap_records(sys.argv[1], False, threading.Event()):
    r = M.parse_ip(link, pkt)
    if not r: continue
    proto, key, seq, pay = r
    if proto == 'tcp': M.TCPW.feed(key, seq, pay); continue
    body = M.udp_payload(key, pay)
    if body: M.apply_852(body, ts, key)
json.dump(out, open('/tmp/trans.json', 'w'))
for sp, o in out.items(): print(sp, 'pts', len(o['pts']), 'floors', o['floors'] and [(f['label'], f['y']) for f in o['floors']])
