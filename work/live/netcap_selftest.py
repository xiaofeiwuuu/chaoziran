#!/usr/bin/env python3
"""netcap.py 自测（不需要抓包文件，构造字节流）：
  .venv/bin/python work/live/netcap_selftest.py
覆盖以前会出错的几种情况：分片乱序 / 续片先到 / 丢片后不污染下一条消息 / TCP 流表挤满时正在收的布局 ZIP 不丢 / UDP 流表 LRU。"""
import sys, os, io, zipfile, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import netcap as NC
import zstandard as zstd

ok = 0; bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1; print('  通过  ' + name)
    else: bad += 1; print('  失败  ' + name)

def frame(seq, payload, more=False, cont=False, z=False):
    """构造一个下行数据帧：首片 10 字节头，续片 8 字节头"""
    t = 4 | (0x40 if more else 0) | (0x20 if cont else 0) | (0x80 if z else 0)
    head = bytes([0, t, seq & 0xff, seq >> 8 & 0xff])
    return head + (b'\0' * 4 if cont else b'\0' * 6) + payload

MSG = b'\x00\x03\x03\x54' + bytes(range(256)) * 20            # 5124 字节的“消息体”
A, B, C = MSG[:2000], MSG[2000:4000], MSG[4000:]

print('JeUdp 分片重组')
d = NC.Down()
check('不分片的普通帧', d.feed(frame(1, b'hello')) == b'hello')
check('重传的帧被去重', d.feed(frame(1, b'hello')) is None)
d = NC.Down()
r = [d.feed(frame(10, A, more=True)), d.feed(frame(11, B, more=True, cont=True)), d.feed(frame(12, C, cont=True))]
check('三片按序', r[:2] == [None, None] and r[2] == MSG)
d = NC.Down()
r = [d.feed(frame(10, A, more=True)), d.feed(frame(12, C, cont=True)), d.feed(frame(11, B, more=True, cont=True))]
check('续片乱序（3 先于 2）', r[:2] == [None, None] and r[2] == MSG)
d = NC.Down()
r = [d.feed(frame(11, B, more=True, cont=True)), d.feed(frame(12, C, cont=True)), d.feed(frame(10, A, more=True))]
check('续片先于首片到', r[:2] == [None, None] and r[2] == MSG)
d = NC.Down()
r = [d.feed(frame(65535, A, more=True)), d.feed(frame(0, B, more=True, cont=True)), d.feed(frame(1, C, cont=True))]
check('seq 回绕（65535 -> 0）', r[2] == MSG)
d = NC.Down(); n0 = NC.NET['frag_lost']
d.feed(frame(10, A, more=True))                               # 这条消息的后两片丢了
r1 = d.feed(frame(13, b'single'))                             # 中间夹一个普通帧
r2 = [d.feed(frame(20, A, more=True)), d.feed(frame(21, B, more=True, cont=True)), d.feed(frame(22, C, cont=True))]
check('丢片后的普通帧不受影响', r1 == b'single')
check('丢片后下一条分片消息完整（旧链作废并计数）', r2[2] == MSG and NC.NET['frag_lost'] == n0 + 1)
d = NC.Down()
zb = zstd.ZstdCompressor().compress(MSG); h = len(zb) // 2
r = [d.feed(frame(5, zb[:h], more=True, z=True)), d.feed(frame(6, zb[h:], cont=True))]
check('zstd 分片', r[1] == MSG)
d = NC.Down(); n0 = NC.NET['zstd_fail']
check('坏的 zstd 帧丢弃并计数', d.feed(frame(7, b'\x28\xb5\x2f\xfdgarbage', z=True)) is None and NC.NET['zstd_fail'] == n0 + 1)

print('UDP 流表')
u = NC.UdpFlows()
live = ('game',)
check('像下行帧的包才建流', u.payload(('x',), frame(1, b'\xff\xff\xff\xff')) is None and len(u) == 0)
u.payload(live, frame(1, b'\x00\x03\x03\x54aa'))
for i in range(500):                                          # 别的流不断冒出来，对局流一直有包
    u.payload(('other', i), frame(1, b'\x00\x03\x00\x02'))
    u.payload(live, frame(2 + i, b'\x00\x03\x03\x54aa'))
check('流表不超过上限', len(u) <= u.MAX_FLOWS)
check('一直在用的对局流没被挤掉（去重表还在）', u.payload(live, frame(2, b'\x00\x03\x03\x54aa')) is None)

print('TCP 布局 ZIP')
buf = io.BytesIO()
with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z: z.writestr('info.bin', b'LAYOUT' * 5000)
blob = b'\x11\x22junk' + buf.getvalue() + b'tail'
got = []
def decode(data): return {'KMMNMELFDOI': [1], 'raw': data}
tw = NC.TcpWatch(lambda msg, raw: got.append(raw), decode)
key = ('layout',); seq = 1000; cut = len(blob) // 3
tw.feed(key, seq, blob[:cut])                                 # 布局 ZIP 收到一半 …
for i in range(2000):                                         # … 这时冒出 2000 条别的连接（进图时的 CDN 下载）
    tw.feed(('cdn', i), 1, b'GET /bundle HTTP/1.1\r\n\r\n' + b'x' * 100)
check('流表不超过上限', len(tw.flows) <= tw.MAX_FLOWS)
check('收到一半的布局流还在', key in tw.flows)
tw.feed(key, seq + cut, blob[cut:])
check('布局 ZIP 最终完整拿到', got == [b'LAYOUT' * 5000])
check('没有淘汰过正在收 ZIP 的流', NC.NET['tcp_evict_busy'] == 0)
got.clear(); tw = NC.TcpWatch(lambda msg, raw: got.append(raw), decode)
p1, p2, p3 = blob[:500], blob[500:1500], blob[1500:]
tw.feed(key, 0, p1); tw.feed(key, 1500, p3); tw.feed(key, 500, p2)
check('TCP 段乱序', got == [b'LAYOUT' * 5000])
tw.feed(('again',), 0, blob)
check('同一份布局不重复上报', len(got) == 1)

print('\n自测 %s  (%d/%d)' % ('通过' if not bad else '失败', ok, ok + bad))
sys.exit(1 if bad else 0)
