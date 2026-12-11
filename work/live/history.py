#!/usr/bin/env python3
"""历史对局：给抓包文件建“对局目录”（每局 = 一份布局包），页面上点一局就另起一个只回放那一局的服务。
  目录项 {'t': 布局包到达的抓包时刻, 'space': spaceId, 'map': 地图名, 'off': 回放这局该从文件的哪个字节开始读, 'end': 这局结束时刻}
  off 取布局包之前 LEAD 秒的记录边界：回放时 --seek 到这里，前面几局的包不用再读（1GB 的文件从十几秒降到一两秒）。
目录缓存在 work/live/cache/hist_<文件名>.json；文件变大（还在抓）时只从最后一局的 off 接着扫。"""
import os, json, struct, collections, time
import netcap as NC

LEAD = 120.0          # off 比布局包早多少秒（布局 ZIP 的 TCP 流要从头读到）
MARK_EVERY = 5.0      # 每隔这么多秒（抓包时间）记一个“时刻 -> 字节偏移”

def records(path, start=0):
    """静态读一个 pcap：yield (时间戳, 链路类型, 包字节, 这条记录在文件里的偏移)。start = 从哪个记录边界开始"""
    with open(path, 'rb') as f:
        head = f.read(24)
        if len(head) < 24: return
        magic = head[:4]
        if magic in (b'\xd4\xc3\xb2\xa1', b'\x4d\x3c\xb2\xa1'): endian = '<'
        elif magic in (b'\xa1\xb2\xc3\xd4', b'\xa1\xb2\x3c\x4d'): endian = '>'
        else: return
        nano = magic in (b'\x4d\x3c\xb2\xa1', b'\xa1\xb2\x3c\x4d'); link = struct.unpack(endian + 'I', head[20:24])[0]
        pos = max(24, start); f.seek(pos); buf = b''
        while True:
            chunk = f.read(4 << 20)
            if not chunk: return
            buf += chunk; off = 0; n = len(buf)
            while off + 16 <= n:
                ts, tu, incl, _ = struct.unpack_from(endian + 'IIII', buf, off)
                if off + 16 + incl > n: break
                yield ts + tu / (1e9 if nano else 1e6), link, buf[off + 16: off + 16 + incl], pos + off
                off += 16 + incl
            buf = buf[off:]; pos += off

def scan(path, decode, meta, start=0, progress=None):
    """扫一遍（只重组 TCP 找布局 ZIP）-> (games, 最后一个包的时刻)。meta(msg) -> {'space', 'map'}"""
    games = []; cur = [0.0, 0]; marks = collections.deque(); last = 0.0
    def on_layout(msg, raw):
        m = meta(msg); t = cur[0]
        if games and games[-1]['space'] == m['space']: return          # 同一局的布局重发（断线重连）
        off = start or 24
        for mt, mo in marks:
            if mt <= t - LEAD: off = mo
            else: break
        games.append({'t': t, 'space': m['space'], 'map': m['map'], 'off': off})
    tw = NC.TcpWatch(on_layout, decode); n = 0
    for ts, link, pkt, off in records(path, start):
        last = ts; n += 1
        if not marks or ts - marks[-1][0] >= MARK_EVERY: marks.append((ts, off))
        if progress and n % 200000 == 0: progress(off)
        r = NC.parse_ip(link, pkt)
        if not r or r[0] != 'tcp': continue
        cur[0] = ts; cur[1] = off
        tw.feed(r[1], r[2], r[3])
    return games, last

def index(path, decode, meta, cache_dir, progress=None):
    """带缓存的对局目录 -> {'size', 'games', 'last'}。文件没变直接用缓存；变大了只补扫最后一局之后的部分"""
    st = os.stat(path); cf = '%s/hist_%s.json' % (cache_dir, os.path.basename(path).replace('/', '_'))
    old = None
    try:
        old = json.load(open(cf))
        if old.get('path') != os.path.abspath(path) or old.get('ino') != st.st_ino or old['size'] > st.st_size: old = None
    except Exception: old = None
    if old and old['size'] == st.st_size: return old
    if old and old['games']:
        keep = old['games'][:-1]; games, last = scan(path, decode, meta, old['games'][-1]['off'], progress)
        if not games: keep = old['games']                               # 接着扫却没再见到那份布局（不该发生）：保留旧目录
        games = keep + games; last = last or old.get('last', 0)
    else:
        games, last = scan(path, decode, meta, 0, progress)
    for a, b in zip(games, games[1:]): a['end'] = b['t']
    if games: games[-1].pop('end', None)
    d = {'path': os.path.abspath(path), 'ino': st.st_ino, 'size': st.st_size, 'games': games, 'last': last}
    try:
        os.makedirs(cache_dir, exist_ok=True)
        with open(cf, 'w') as f: json.dump(d, f, ensure_ascii=False)
    except OSError: pass
    return d
