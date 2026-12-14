#!/usr/bin/env python
"""Windows 抓包：原始套接字（SIO_RCVALL）→ 经典 pcap（链路类型 101 = 裸 IP），给 live_map_v2.py --follow 读。

不装任何驱动（不需要 Npcap / Wireshark），只用 Windows 自带的能力；必须以管理员身份运行。
只是被动地读本机网卡上经过的 IPv4 包，不发包、不改包。只留 UDP / TCP。

    python work/live/wincap.py --list                      列出本机 IPv4 地址
    python work/live/wincap.py --out logs/pcap/x.pcap       自动挑“上网用的那块网卡”
    python work/live/wincap.py --out x.pcap --ip 192.168.1.23
停止：Ctrl+C，或者在输出文件旁边放一个 <输出文件>.stop（start_win.py 就是这么停它的）。

已知限制（Windows 原始套接字本身的）：只有 IPv4；开着加速器 / VPN 时游戏流量走虚拟网卡，要用 --ip 指到那块网卡的地址；
个别系统上本机发出的包抓不到（那样地图仍能画，只是认不出自己的 uid，要给 live_map_v2.py 传 --uid）。
"""
import argparse, os, socket, struct, sys, time


def local_ips():
    out = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in out and not ip.startswith('127.'): out.append(ip)
    except OSError: pass
    return out

def default_ip():
    """默认路由出口的本机地址。UDP connect 只是让系统选路，不会发出任何包"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try: s.connect(('223.5.5.5', 53)); return s.getsockname()[0]
    except OSError: return None
    finally: s.close()

def pcap_header():
    return struct.pack('<IHHiIII', 0xa1b2c3d4, 2, 4, 0, 0, 65535, 101)      # 101 = LINKTYPE_RAW

def pcap_record(ts, pkt):
    return struct.pack('<IIII', int(ts), int(ts % 1 * 1e6), len(pkt), len(pkt)) + pkt

def keep(pkt):
    """只留 IPv4 的 UDP / TCP"""
    return len(pkt) >= 20 and pkt[0] >> 4 == 4 and pkt[9] in (6, 17)

def open_sniffer(ip):
    s = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_IP)
    s.bind((ip, 0))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_HDRINCL, 1)
    try: s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 32 << 20)      # 对局里每秒几百个包，默认缓冲区会丢
    except OSError: pass
    s.ioctl(socket.SIO_RCVALL, socket.RCVALL_ON)
    s.settimeout(1.0)
    return s

def main():
    ap = argparse.ArgumentParser(description='wuuuyou Windows 原始套接字抓包 → 经典 pcap')
    ap.add_argument('--out'); ap.add_argument('--ip'); ap.add_argument('--list', action='store_true')
    a = ap.parse_args()
    if a.list:
        d = default_ip()
        for ip in local_ips() or ([d] if d else []): print(ip + ('   <- 默认上网出口' if ip == d else ''))
        return 0
    if os.name != 'nt': print('这个脚本只能在 Windows 上抓包（Mac 用 work/live/start.sh）'); return 2
    if not a.out: print('需要 --out'); return 2
    ip = a.ip or default_ip()
    if not ip: print('找不到本机地址，用 --ip 指定（--list 可以列出来）'); return 2
    try: s = open_sniffer(ip)
    except PermissionError: print('需要管理员权限：右键“以管理员身份运行”'); return 3
    except OSError as e: print('打不开抓包套接字（%s）：%r' % (ip, e)); return 3
    stop = a.out + '.stop'
    try: os.remove(stop)
    except OSError: pass
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    n = up = 0; me = socket.inet_aton(ip); last = time.time()
    print('wuuuyou 正在抓 %s 上的 UDP / TCP → %s\n关掉这个窗口或按 Ctrl+C 停止' % (ip, a.out), flush=True)
    with open(a.out, 'wb', buffering=0) as f:
        f.write(pcap_header())
        try:
            while not os.path.exists(stop):
                try: pkt = s.recvfrom(65535)[0]
                except socket.timeout: continue
                except OSError: continue                    # 个别超大包会报 WSAEMSGSIZE：跳过
                if not keep(pkt): continue
                f.write(pcap_record(time.time(), pkt)); n += 1
                if pkt[12:16] == me: up += 1
                if time.time() - last > 10:
                    last = time.time()
                    print('  已抓 %d 个包（其中本机发出的 %d 个%s）' % (n, up, '' if up or n < 500 else ' —— 发出的包抓不到：地图能用，但认不出自己，见文件头说明'), flush=True)
        except KeyboardInterrupt: pass
        finally:
            try: s.ioctl(socket.SIO_RCVALL, socket.RCVALL_OFF)
            except OSError: pass
            s.close()
    try: os.remove(stop)
    except OSError: pass
    print('已停止，共 %d 个包' % n)
    return 0

if __name__ == '__main__':
    sys.exit(main())
