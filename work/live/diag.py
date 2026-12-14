#!/usr/bin/env python
"""一键体检：地图不出来时跑它，把结果文件发回来就能判断卡在哪一步。只读本机已有的抓包和日志，不抓包、不联网。

    python work\\live\\diag.py                 看 logs/pcap 里最新的那个抓包
    python work\\live\\diag.py --pcap x.pcap   指定抓包
结果同时打在窗口里和 logs/live/diag.txt。
"""
import argparse, collections, glob, os, platform, socket, struct, sys, threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
import netcap as NC

UID_MAGIC, PARTY_MAGIC = b'\x00\x03\x08\x06\x08', b'\x30\x00\x04\x00\x4f'      # 与 live_map_v2.py 里的同名常量一致

def ip(b): return socket.inet_ntoa(bytes(b))

def scan(path):
    """过一遍抓包，返回统计字典。"""
    st = collections.Counter(); ends = collections.Counter(); addr = collections.Counter(); cmds = collections.Counter()
    link = None; t0 = t1 = None
    for rec in NC.pcap_records(path, False, threading.Event()):
        if rec is None: continue
        ts, link, pkt = rec
        t0 = ts if t0 is None else t0; t1 = ts; st['包'] += 1
        if link in (12, 101) and pkt and pkt[0] >> 4 == 6: st['IPv6（不解析）'] += 1
        r = NC.parse_ip(link, pkt)
        if not r: st['认不出的包'] += 1; continue
        kind, (src, sp, dst, dp), _seq, pay = r
        st[kind] += 1; addr[bytes(src)] += 1; addr[bytes(dst)] += 1
        if kind == 'tcp':
            if b'PK\x03\x04' in pay: st['TCP 里的 ZIP 头（布局包的开头）'] += 1
            if len(pay) < 300 and PARTY_MAGIC in pay: st['队伍名单推送'] += 1
            continue
        ends[(bytes(src), sp, bytes(dst), dp)] += 1
        if pay[10:12] == b'\x00\x03' and len(pay) >= 14:
            st['像游戏下行帧的 UDP'] += 1; cmds[struct.unpack('>H', pay[12:14])[0]] += 1
        if pay[14:16] == b'\x00\x03' and len(pay) >= 18: st['像游戏上行帧的 UDP'] += 1
        if pay[14:19] == UID_MAGIC: st['上行里的自己 uid 包'] += 1
    return dict(st=st, ends=ends, addr=addr, cmds=cmds, link=link, dur=(t1 - t0) if t0 is not None else 0)

def tail(path, n):
    try:
        with open(path, encoding='utf-8', errors='replace') as f: return f.read().splitlines()[-n:]
    except OSError: return ['（没有这个文件）']

def verdict(r):
    """按统计给出最可能卡住的那一步（判断，不是定论）。"""
    s = r['st']
    if not s['包']: return '抓包文件是空的：抓包没起来（没点管理员确认？）或抓的网卡上没有流量。'
    if s['IPv6（不解析）'] > s['udp'] + s['tcp']: return '流量大多是 IPv6：这个工具只认 IPv4，需要在网卡属性里关掉 IPv6 再试。'
    if not s['udp']: return '一个 UDP 包都没有：系统防火墙拦了入站抓包，或抓错了网卡。'
    if not s['像游戏下行帧的 UDP'] and not s['像游戏上行帧的 UDP']:
        return '有流量，但没有一个包像这个游戏的格式：抓错了网卡（开了加速器 / VPN），或者电脑版的协议和手机版不一样。'
    if not s['像游戏下行帧的 UDP']: return '只看到自己发出的包，没有收到的包：防火墙拦了入站抓包。'
    if not r['cmds'].get(852): return '有游戏流量，但没有对局同步（cmd 852）：抓包期间还没进对局。'
    if not s['TCP 里的 ZIP 头（布局包的开头）']: return '有对局数据，但没抓到地图布局：工具是在进局之后才启动的，或布局走了别的通道。先启动工具，再进一局新的。'
    return '抓包里布局和对局数据都有：问题在地图服务或页面，看下面的 server.log。'

def main():
    ap = argparse.ArgumentParser(description='实时地图体检'); ap.add_argument('--pcap'); a = ap.parse_args()
    out = []; say = out.append
    say('系统 %s %s  Python %s' % (platform.system(), platform.release(), platform.python_version()))
    try: say('本机地址 %s' % ' '.join(sorted({i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})))
    except OSError as e: say('本机地址 查不到 %r' % e)
    pc = a.pcap or max(glob.glob(os.path.join(ROOT, 'logs', 'pcap', '*.pcap')), key=os.path.getmtime, default=None)
    if not pc: say('logs/pcap 里没有抓包文件：抓包从来没写出过东西')
    else:
        say('抓包 %s  %.1f MB' % (os.path.basename(pc), os.path.getsize(pc) / 1e6))
        r = scan(pc); s = r['st']
        say('链路类型 %s  时长 %.0f 秒' % (r['link'], r['dur']))
        for k in ('包', 'udp', 'tcp', 'IPv6（不解析）', '认不出的包', '像游戏下行帧的 UDP', '像游戏上行帧的 UDP', '上行里的自己 uid 包', 'TCP 里的 ZIP 头（布局包的开头）', '队伍名单推送'):
            say('  %-22s %d' % (k, s[k]))
        say('  下行 cmd 计数（前 8）: %s' % ' '.join('%d×%d' % (c, n) for c, n in r['cmds'].most_common(8)))
        say('  出现最多的地址: %s' % '  '.join('%s×%d' % (ip(b), n) for b, n in r['addr'].most_common(4)))
        say('  UDP 流（前 6）:')
        for (src, sp, dst, dp), n in r['ends'].most_common(6): say('    %s:%d -> %s:%d  %d 个' % (ip(src), sp, ip(dst), dp, n))
        say('判断: ' + verdict(r))
    for name, n in (('server.log', 25), ('topwin.log', 15)):
        say('---- %s 最后 %d 行' % (name, n)); out.extend(tail(os.path.join(ROOT, 'logs', 'live', name), n))
    text = '\n'.join(out)
    os.makedirs(os.path.join(ROOT, 'logs', 'live'), exist_ok=True)
    dst = os.path.join(ROOT, 'logs', 'live', 'diag.txt')
    with open(dst, 'w', encoding='utf-8') as f: f.write(text + '\n')
    try: print(text)
    except UnicodeEncodeError: print(text.encode('ascii', 'replace').decode())
    print('\n已写到 ' + dst)

if __name__ == '__main__':
    sys.exit(main())
