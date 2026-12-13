"""从 pcap 里解出布局包（TCP ZIP），存 raw + 汇总。用法: python dump_layout.py /tmp/live.pcap"""
import sys, json, collections
import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..')).replace('\\', '/')
sys.path.insert(0,_ROOT + '/work/live')
import live_map_v2 as V
got=[]
V.set_layout=lambda msg: got.append(msg)
import zipfile, io, hashlib
raws=[]
orig=V.TcpWatch.try_zip
def try_zip(self, blob):
    try:
        z=zipfile.ZipFile(io.BytesIO(blob)); data=z.read(z.namelist()[0]); raws.append(data)
    except Exception: pass
    return orig(self, blob)
V.TcpWatch.try_zip=try_zip
import threading
tw=V.TcpWatch()
for ts,link,pkt in V.pcap_records(sys.argv[1], False, threading.Event()):
    r=V.parse_ip(link,pkt)
    if r and r[0]=='tcp': tw.feed(r[1],r[2],r[3])
print('layouts',len(got),'zips',len(raws))
for i,msg in enumerate(got):
    E=msg['KMMNMELFDOI']
    print('entities',len(E),'doors',len(msg.get('CPHMHCPHKIN',[])))
    c=collections.Counter()
    for e in E:
        c[((e.get('EHDOEHGAENH') or [0])[0])]+=1
    print('EHDOEHGAENH hist',dict(c))
    b=collections.Counter(e['PBNJGHJGPLN'][0] for e in E if (e.get('EHDOEHGAENH') or [0])[0]==100)
    print('type100 prefabs',dict(b))
    b=collections.Counter(e['PBNJGHJGPLN'][0] for e in E if 810000<=e['PBNJGHJGPLN'][0]<820000)
    print('81xxxx prefabs',dict(b))
    b=collections.Counter(e['PBNJGHJGPLN'][0] for e in E if 800000<=e['PBNJGHJGPLN'][0]<810000)
    print('80xxxx prefabs',dict(b))
    json.dump(msg,open(_ROOT + '/work/basefix/layout_%d.json'%i,'w'))
# raw bytes of the matching zip
for d in raws:
    try:
        m=V.LP.decode_bytes(d)
        if m.get('KMMNMELFDOI'): open(_ROOT + '/work/basefix/layout.bin','wb').write(d); break
    except Exception: pass
