"""抓包层：pcap 增量读取、IP/TCP/UDP 解析、TCP 流重组找布局 ZIP、JeUdp 下行帧重组。
这里不碰对局状态（Game）——只把字节变成“一份布局”/“一条 cmd 852 消息体”，由调用方决定怎么用。
live_map_v2.py 把这里的名字原样再导出（V.pcap_records / V.parse_ip / V.TcpWatch / V.Down），老脚本不用改。

统计：NET（丢弃 / 淘汰计数）。实时地图把它带进 stat 事件，页面上能看到“解不了的帧”在不在涨。"""
import os, io, time, struct, zipfile, hashlib, collections
import zstandard as zstd

zdec = zstd.ZstdDecompressor()
NET = collections.Counter()           # frag_lost 分片链断了（丢片）/ frag_orphan 续片先到 / zstd_fail 解压失败 /
                                      # tcp_evict 淘汰的 TCP 流 / tcp_evict_busy 其中正在收 ZIP 的 / udp_evict 淘汰的 UDP 流

# ---------------------------------------------------------------- pcap 读取（增量 tail）
def pcap_records(path, follow, stop, start=0):
    """增量读取：只读新追加的字节（v1 每 0.3s 把整个文件重读一遍）。
    yield (时间戳, 链路类型, 包字节)；follow 模式第一次读到文件末尾时 yield 一次 None（启动追赶结束的哨兵）。
    start > 24：读完文件头后直接跳到这个字节偏移（必须是记录边界，history.py 的对局目录给的）"""
    while not os.path.exists(path):
        if stop.is_set(): return
        time.sleep(0.2)
    f = open(path, 'rb'); buf = bytearray(); endian = None; nano = False; link = 1; idle = 0.0; caught = False
    try: ino = os.stat(path).st_ino
    except OSError: ino = None
    while not stop.is_set():
        # 抓包文件被重建（新开一局重启 tcpdump）时必须立刻从头读，
        # 否则会从旧偏移继续读，把新文件开头的布局包漏掉（用上一局的布局画图）。
        try:
            st = os.stat(path)
            if st.st_ino != ino or st.st_size < f.tell():
                f.close(); f = open(path, 'rb'); buf = bytearray(); endian = None; ino = st.st_ino
                print('[pcap] 文件被重写，从头读取', flush=True)
        except OSError:
            pass
        chunk = f.read(1 << 20)
        if chunk:
            buf += chunk; idle = 0.0
        else:
            if not follow: return
            if not caught: caught = True; yield None     # 哨兵：已读到文件末尾（启动追赶结束），只给一次
            time.sleep(0.01); idle += 0.01
            if idle > 1.0:                           # 文件被截断/重新开始抓
                idle = 0.0
                try:
                    if os.path.getsize(path) < f.tell():
                        f.close(); f = open(path, 'rb'); buf = bytearray(); endian = None
                        print('[pcap] 文件被重写，从头读取', flush=True)
                except OSError: pass
            continue
        off = 0
        if endian is None:
            if len(buf) < 24: continue
            magic = bytes(buf[:4])
            if magic in (b'\xd4\xc3\xb2\xa1', b'\x4d\x3c\xb2\xa1'): endian = '<'
            elif magic in (b'\xa1\xb2\xc3\xd4', b'\xa1\xb2\x3c\x4d'): endian = '>'
            else: raise SystemExit('不是 pcap 文件（pcapng 请用 tcpdump -w 或 editcap -F pcap 转换）: %r' % magic)
            nano = magic in (b'\x4d\x3c\xb2\xa1', b'\xa1\xb2\x3c\x4d')
            link = struct.unpack(endian + 'I', buf[20:24])[0]; off = 24
            if start > 24: f.seek(start); buf = bytearray(); start = 0; continue
        n = len(buf)
        while off + 16 <= n:
            ts, tu, incl, _ = struct.unpack_from(endian + 'IIII', buf, off)
            if off + 16 + incl > n: break
            pkt = bytes(buf[off + 16: off + 16 + incl]); off += 16 + incl
            yield ts + tu / (1e9 if nano else 1e6), link, pkt
        del buf[:off]

def parse_ip(link, pkt):
    """-> ('udp'|'tcp', (src, sport, dst, dport), tcp seq, 载荷) 或 None（只认 IPv4）"""
    if link == 1:
        if len(pkt) < 14: return None
        eth = struct.unpack('>H', pkt[12:14])[0]; o = 14
        if eth == 0x8100: o += 4; eth = struct.unpack('>H', pkt[o-2:o])[0]
        if eth != 0x0800: return None
    elif link == 0: o = 4
    elif link in (12, 101): o = 0
    elif link == 113: o = 16
    else: return None
    if len(pkt) < o + 20 or pkt[o] >> 4 != 4: return None
    ihl = (pkt[o] & 0xf) * 4; proto = pkt[o + 9]; t = o + ihl
    src, dst = pkt[o+12:o+16], pkt[o+16:o+20]
    if proto == 17:
        if len(pkt) < t + 8: return None
        sp, dp = struct.unpack('>HH', pkt[t:t+4])
        return 'udp', (src, sp, dst, dp), 0, pkt[t+8:]
    if proto == 6:
        if len(pkt) < t + 20: return None
        sp, dp, seq = struct.unpack('>HHI', pkt[t:t+8])
        return 'tcp', (src, sp, dst, dp), seq, pkt[t + (pkt[t+12] >> 4) * 4:]
    return None

# ---------------------------------------------------------------- TCP：布局 ZIP
class TcpWatch:
    """重组 TCP 流，找携带布局的 ZIP（PK\\x03\\x04 … PK\\x05\\x06）。没出现 ZIP 头的流不留缓存（只留 3 字节尾巴）。

    流表满了按“最久没动的空闲流先走”淘汰（LRU）。以前是超过 256 条就整表清空：抓包过滤是 'udp or tcp'，
    进图瞬间游戏在并发下 CDN bundle（几十条流），正在重组的布局 ZIP 会被一起清掉 → 偶发“尚未收到布局包”。
    “忙”的流（已经见到 PK 头、正在攒 ZIP）只有在流表里全是忙流时才会被淘汰（计入 NET['tcp_evict_busy']）。"""
    MAX_FLOWS = 256
    def __init__(self, on_layout, decode):
        self.flows = collections.OrderedDict(); self.seen = set()
        self.on_layout = on_layout        # (msg, raw) -> None
        self.decode = decode              # info.bin 字节 -> 布局消息 dict
    @staticmethod
    def _busy(f): return len(f['buf']) > 3 or bool(f['segs'])
    def _evict(self):
        idle = [k for k, f in self.flows.items() if not self._busy(f)]
        for k in idle[:max(1, len(self.flows) - self.MAX_FLOWS * 3 // 4)]:
            del self.flows[k]; NET['tcp_evict'] += 1
        while len(self.flows) > self.MAX_FLOWS:      # 全是忙流（没见过）：只好丢最久没动的
            self.flows.popitem(last=False); NET['tcp_evict'] += 1; NET['tcp_evict_busy'] += 1
    def feed(self, key, seq, pay):
        if not pay: return
        f = self.flows.get(key)
        if f is None:
            if len(self.flows) >= self.MAX_FLOWS: self._evict()
            f = self.flows[key] = {'next': seq, 'segs': {}, 'buf': bytearray(), 'scan': 0}
        else:
            self.flows.move_to_end(key)
        if seq == f['next']:
            f['buf'] += pay; f['next'] = (f['next'] + len(pay)) & 0xffffffff
            while f['next'] in f['segs']:
                seg = f['segs'].pop(f['next']); f['buf'] += seg; f['next'] = (f['next'] + len(seg)) & 0xffffffff
        elif (seq - f['next']) & 0xffffffff < 0x40000000:
            f['segs'][seq] = pay
            if len(f['segs']) > 3000: del self.flows[key]; NET['tcp_gap'] += 1      # 抓包丢了一个段，这条流卡死：复位并记一笔（其间的布局 ZIP 会丢）
            return
        else:
            return                                   # 重传的旧段
        self.scan(f)
    def scan(self, f):
        buf = f['buf']
        while True:
            off = buf.find(b'PK\x03\x04')
            if off < 0:
                if len(buf) > 3: del buf[:-3]
                f['scan'] = 0; return
            if off > 0: del buf[:off]; f['scan'] = 0
            eocd = buf.find(b'PK\x05\x06', f['scan'])
            if eocd < 0 or len(buf) < eocd + 22:
                if eocd < 0: f['scan'] = max(0, len(buf) - 3)
                if len(buf) > 8_000_000: del buf[:4]; f['scan'] = 0   # 误命中的假 ZIP 头
                return
            clen = struct.unpack('<H', buf[eocd+20:eocd+22])[0]
            blob = bytes(buf[:eocd + 22 + clen])
            if self.try_zip(blob):
                del buf[:eocd + 22]; f['scan'] = 0
            else:
                f['scan'] = eocd + 4
    def try_zip(self, blob):
        try:
            z = zipfile.ZipFile(io.BytesIO(blob)); name = z.namelist()[0]; data = z.read(name)
        except Exception:                            # 不是完整的 ZIP（假 EOCD / 还没收全）：换下一个 EOCD 再试
            return False
        h = hashlib.md5(data).hexdigest()
        if h in self.seen: return True
        try: msg = self.decode(data)
        except Exception:                            # 是 ZIP 但里面不是布局（别的资源包）；名字就是 info.bin 却解不了 = 布局 schema 变了，要让页面看见
            NET['layout_fail' if os.path.basename(name) == 'info.bin' else 'zip_not_layout'] += 1; return True
        if msg.get('KMMNMELFDOI'):
            self.seen.add(h); self.on_layout(msg, data)
        elif os.path.basename(name) == 'info.bin': NET['layout_fail'] += 1
        return True

# ---------------------------------------------------------------- JeUdp 下行重组
def _seq_after(a, b):
    """u16 序号 a 是否在 b 之后（半圈以内）"""
    return 0 < ((a - b) & 0xffff) < 0x8000

class Down:
    """一条下行流。包: [0]=校验 [1]=类型/flags [2:4]=seq(LE) [4:6]=上一个 seq [6:10]=时间 [10:]=载荷
       flags: 低 4 位=4 数据；0x10=ACK；0x80=zstd；0x40=后面还有分片；0x20=续片(头 8 字节，否则 10 字节)

    分片按 seq 拼，不按到达顺序：一条消息的各片 seq 连续（首片 s，续片 s+1、s+2 …；两份存档抓包里 14 个续片全部如此）。
    以前是“续片来了就接到当前缓冲后面”：UDP 乱序 / 抓包丢一片时会把错位的数据拼进去，或把下一条消息的续片接到旧缓冲上。
    现在：续片先到 -> 按 seq 暂存，等首片；链中间缺片 -> 等它（可靠 UDP 会重传）；新的首片来了而旧链还没拼完 -> 旧链作废（计数）。"""
    ORPHAN_MAX = 64
    def __init__(self):
        self.seen = set(); self.order = collections.deque()
        self.frag = None                  # {'z': 是否 zstd, 'first': 首片 seq, 'parts': {seq: (字节, 后面还有吗)}}
        self.orphan = collections.OrderedDict()   # 首片还没到的续片：seq -> (字节, 后面还有吗)
    def feed(self, p):
        t = p[1]; seq = p[2] | p[3] << 8
        if seq in self.seen: return None          # 可靠 UDP 的重传
        self.seen.add(seq); self.order.append(seq)
        if len(self.order) > 8192: self.seen.discard(self.order.popleft())
        more = bool(t & 0x40)
        if t & 0x20:                              # 续片
            fr = self.frag
            if fr is not None and _seq_after(seq, fr['first']) and ((seq - fr['first']) & 0xffff) < 4096:
                fr['parts'][seq] = (p[8:], more)
            else:
                NET['frag_orphan'] += 1; self.orphan[seq] = (p[8:], more)
                while len(self.orphan) > self.ORPHAN_MAX: self.orphan.popitem(last=False); NET['frag_lost'] += 1
                return None
            return self._assemble()
        body = p[10:]; z = t & 0x80
        if not more:                              # 不分片的普通帧（绝大多数）
            return self._unz(z, body)
        if self.frag is not None: NET['frag_lost'] += 1      # 上一条分片消息没拼完就来了新的首片：丢了
        self.frag = {'z': z, 'first': seq, 'parts': {seq: (body, True)}}
        nxt = (seq + 1) & 0xffff                  # 先到的续片认领回来
        while nxt in self.orphan:
            part = self.orphan.pop(nxt); self.frag['parts'][nxt] = part
            if not part[1]: break
            nxt = (nxt + 1) & 0xffff
        return self._assemble()
    def _assemble(self):
        fr = self.frag; s = fr['first']; out = []
        while True:
            part = fr['parts'].get(s)
            if part is None: return None          # 还缺片
            out.append(part[0])
            if not part[1]: break
            s = (s + 1) & 0xffff
        self.frag = None
        return self._unz(fr['z'], b''.join(out))
    @staticmethod
    def _unz(z, body):
        if not z: return body
        try: return zdec.decompress(body, max_output_size=32_000_000)
        except zstd.ZstdError:
            NET['zstd_fail'] += 1; return None

class UdpFlows:
    """UDP 四元组 -> Down。不按端口过滤（对局服端口每局都变），只给“看起来像下行数据帧”的包建流。
    满了淘汰最久没动的一条（以前是超过 64 条整表清空，会把当前对局流的去重表和分片缓冲一起清掉）。"""
    MAX_FLOWS = 64
    def __init__(self): self.flows = collections.OrderedDict()
    def clear(self): self.flows.clear()
    def __len__(self): return len(self.flows)
    def payload(self, key, pay):
        """任意 UDP 包 -> 重组后的下行消息体（不是数据帧 / 还没拼完 -> None）"""
        if len(pay) < 12: return None
        t = pay[1]
        if t & 0x0f != 4 or t & 0x10: return None
        d = self.flows.get(key)
        if d is None:
            head = pay[10:14]                         # 只有看起来像下行数据帧的才建流：channel=3 明文头 / zstd 魔数
            if not (head[:2] == b'\x00\x03' or head == b'\x28\xb5\x2f\xfd'): return None
            while len(self.flows) >= self.MAX_FLOWS: self.flows.popitem(last=False); NET['udp_evict'] += 1
            d = self.flows[key] = Down()
        else:
            self.flows.move_to_end(key)
        return d.feed(pay)
