"""从 pcap 里把所有布局包导出成 /tmp/layouts/<spaceId>_<md5>.bin，并统计全量扫描耗时"""
import sys, os, time, hashlib, io, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'live'))
import live_map_v2 as M
out = []
def try_zip(blob):
    try:
        z = zipfile.ZipFile(io.BytesIO(blob)); data = z.read(z.namelist()[0])
    except Exception: return False
    try: msg = M.LP.decode_bytes(data)
    except Exception: return True
    if msg.get('KMMNMELFDOI'):
        out.append((cur[0], (msg.get('NCJFJOMJNMB') or [None])[0], data, len(msg['KMMNMELFDOI']), bool(msg.get('CPHMHCPHKIN'))))
    return True
M.TCPW.try_zip = try_zip
cur = [0]; t = time.time(); n = 0; ntcp = 0; tp = 0
import threading
for ts, link, pkt in M.pcap_records(sys.argv[1], False, threading.Event()):
    n += 1; cur[0] = ts
    r = M.parse_ip(link, pkt)
    if r and r[0] == 'tcp': ntcp += 1; M.TCPW.feed(r[1], r[2], r[3])
print('pkts %d tcp %d  %.2fs' % (n, ntcp, time.time() - t))
os.makedirs('/tmp/layouts', exist_ok=True)
import datetime
for ts, sp, data, ne, doors in out:
    h = hashlib.md5(data).hexdigest()[:8]
    p = '/tmp/layouts/%s_%s_%s.bin' % (datetime.datetime.fromtimestamp(ts).strftime('%H%M%S'), sp, h)
    open(p, 'wb').write(data); print(p, 'ents', ne, 'doors', doors, len(data))
