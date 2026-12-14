#!/usr/bin/env python
"""原生置顶小窗：自己的窗口、自己画地图，不经过浏览器。固定在所有窗口最上层，以自己为中心跟着走。

    python work\\live\\miniwin.py                         默认 420x420，右上角
    python work\\live\\miniwin.py --size 520x520 --pos 20,20 --alpha 85 --range 45
    python work\\live\\miniwin.py --shot out.png          不开窗口，只把当前画面存成图片（自测用）
    python work\\live\\miniwin.py --selftest 4            开 4 秒窗口后自己关，打印窗口位置 / 是否在最上层 / 画了几帧
操作：滚轮 = 缩放；右键 = 跟随自己 / 看整层 切换；拖窗口边 = 改大小。
数据来自本机地图服务的 /state（每秒 5 次）。只是一个普通的置顶窗口：不注入游戏、不画进游戏画面、不做鼠标穿透。
游戏要用「无边框窗口 / 窗口化」，独占全屏下任何窗口都盖不上去。
"""
import argparse, io, json, os, sys, threading, time, urllib.request
from PIL import Image, ImageDraw, ImageFont

BG = (34, 38, 47)
C_ME, C_MATE, C_CHEST, C_EXIT, C_TRAIL = (80, 255, 140), (77, 184, 255), (255, 207, 64), (64, 224, 230), (80, 255, 140)

def font(size):
    """带中文的系统字体（Windows 微软雅黑 / Mac 苹方）；都没有就用内置字体（中文会显示成方块）。"""
    for p in (r'C:\Windows\Fonts\msyh.ttc', r'C:\Windows\Fonts\msyhbd.ttc', r'C:\Windows\Fonts\simhei.ttf',
              '/System/Library/Fonts/PingFang.ttc', '/System/Library/Fonts/STHeiti Medium.ttc', '/System/Library/Fonts/Hiragino Sans GB.ttc'):
        try: return ImageFont.truetype(p, size)
        except OSError: pass
    return ImageFont.load_default()

class Feed:
    """后台线程：轮询 /state，按需下载底图（按地址缓存）。"""
    def __init__(self, url):
        self.url = url.rstrip('/'); self.st = None; self.err = '正在连接地图服务…'; self.imgs = {}; self.stop = False
    def get(self, path, timeout=3):
        with urllib.request.urlopen(self.url + path, timeout=timeout) as r: return r.read()
    def once(self):
        try: self.st = json.loads(self.get('/state')); self.err = None
        except Exception as e: self.err = '连不上地图服务（%s）' % type(e).__name__; return
        v = view_of(self.st)
        if v and v[0] and v[0] not in self.imgs:
            try: self.imgs[v[0]] = Image.open(io.BytesIO(self.get(v[0], 20))).convert('RGB')
            except Exception: self.imgs[v[0]] = None                # 这层没有底图：只画标记
            for k in list(self.imgs)[:-8]: del self.imgs[k]         # 最多留 8 张（一张几 MB）
    def run(self):
        while not self.stop: self.once(); time.sleep(0.2)

def view_of(st):
    """当前该看哪一层 -> (底图地址或 None, 底图覆盖的世界范围 [x0, x1, z0, z1], 楼层下标或 None, 楼层名, 这层内容的范围)；没有布局 -> None。
    多层图的底图默认铺满共用画幅 [X0, X1, Z0, Z1]；只有带 ib 的层（虫谷 / 天宫这类）底图只盖 ib 那一块。bb 只是这层内容的包围盒，不是底图范围。"""
    L = st.get('layout') if st else None
    if not L: return None
    whole = [L['X0'], L['X1'], L['Z0'], L['Z1']]; pos = st.get('pos'); fls = L.get('floors')
    if not fls: return L.get('base'), whole, None, '', whole
    f = pos.get('f') if pos else None
    if f is None or not (0 <= f < len(fls)): f = next((x['i'] for x in fls if x.get('base')), 0)
    fl = fls[f]; label = fl.get('label', '')
    if fl.get('base'): ext = fl.get('ib') or whole; return fl['base'], ext, f, label, fl.get('bb') or ext
    out = fl.get('out')                                             # 地面层：外景小地图
    if out and out.get('layers'): return out['layers'][0]['url'], out['bb'], f, label, out.get('fit') or out['bb']
    return None, whole, f, label, fl.get('bb') or whole

def render(st, imgs, w, h, rng=40.0, follow=True, err=None):
    """画一帧 -> PIL 图。rng = 跟随时窗口宽度的一半对应多少米。"""
    im = Image.new('RGB', (w, h), BG); d = ImageDraw.Draw(im); F = font(13); FS = font(11)
    v = view_of(st)
    if err or not v:
        msg = err or '等待进局…\n布局在进局那一刻下发：先开工具，再进一局新的'
        d.multiline_text((w / 2, h / 2), msg, fill=(230, 230, 230), font=F, anchor='mm', align='center', spacing=6); return im
    url, bb, f, label, fit = v; L = st['layout']; pos = st.get('pos')
    x0, x1, z0, z1 = bb
    on = pos and (f is None or pos.get('f') == f)                   # 自己在这一层上（单层图没有层的概念）
    if follow and on: cx, cz, half = pos['x'], pos['z'], rng
    else: cx, cz = (fit[0] + fit[1]) / 2, (fit[2] + fit[3]) / 2; half = max((fit[1] - fit[0]) / 2, (fit[3] - fit[2]) / 2 * w / h) * 1.06
    k = w / (2 * half)                                              # 屏幕像素 / 米；x 向右，z 向上
    S = lambda x, z: ((x - cx) * k + w / 2, (cz - z) * k + h / 2)
    base = imgs.get(url) if url else None
    if base:
        px, pz = base.width / (x1 - x0), base.height / (z1 - z0)
        box = ((cx - half - x0) * px, (z1 - (cz + half * h / w)) * pz, (cx + half - x0) * px, (z1 - (cz - half * h / w)) * pz)
        im.paste(base.transform((w, h), Image.EXTENT, box, Image.BILINEAR, fillcolor=BG))
    def dot(x, z, r, fill, outline=None, width=1):
        sx, sy = S(x, z)
        if -r <= sx <= w + r and -r <= sy <= h + r: d.ellipse((sx - r, sy - r, sx + r, sy + r), fill=fill, outline=outline, width=width); return sx, sy
    same = lambda o: f is None or o.get('f') == f
    ch = st.get('chest') or {}; gone = set(ch.get('opened', [])) | set(ch.get('hid', [])) | set(ch.get('none', []))
    for m in (L.get('marks') or {}).get('entrance', []):
        if same(m):
            p = dot(m['x'], m['z'], 6, None, C_EXIT, 2)
            if p: d.text((p[0], p[1] - 8), '出口', fill=C_EXIT, font=FS, anchor='mb')
    for m in (L.get('marks') or {}).get('chest', []):
        if same(m) and m['id'] not in gone:
            sx, sy = S(m['x'], m['z'])
            if 0 <= sx <= w and 0 <= sy <= h: d.rectangle((sx - 5, sy - 4, sx + 5, sy + 4), fill=C_CHEST, outline=(60, 40, 0))
    for it in st.get('items') or []:
        if it.get('st') == 0 and same(it):
            val = it.get('v') or 0
            dot(it['x'], it['z'], 3 if val < 3000 else 4, (255, 215, 80) if val >= 10000 else (200, 130, 255) if val >= 3000 else (215, 215, 215), (20, 20, 20))
    if on:
        tr = [S(p[0], p[1]) for p in (st.get('trail') or [])[-400:] if f is None or len(p) < 4 or p[3] == f]
        if len(tr) > 1: d.line(tr, fill=C_TRAIL, width=1)
    notes = []
    for m in st.get('mates') or []:
        if same(m):
            p = dot(m['x'], m['z'], 6, C_MATE, (255, 255, 255), 2)
            dist = ((m['x'] - pos['x']) ** 2 + (m['z'] - pos['z']) ** 2) ** 0.5 if on else None
            if p: d.text((p[0], p[1] - 9), '队友%d' % m['i'] + (' %dm' % dist if dist is not None else ''), fill=C_MATE, font=FS, anchor='mb', stroke_width=2, stroke_fill=(0, 0, 0))
            elif dist is not None: notes.append('队友%d %dm（画面外）' % (m['i'], dist))
        else:
            fl = (L.get('floors') or [])
            notes.append('队友%d 在 %s' % (m['i'], fl[m['f']]['label'] if isinstance(m.get('f'), int) and 0 <= m['f'] < len(fl) else '别的层'))
    if on: dot(pos['x'], pos['z'], 6, C_ME, (255, 255, 255), 2)
    head = ' · '.join(t for t in (L.get('map') or '', label, '' if on or not pos else '我不在这层') if t)
    stat = st.get('stat') or {}
    if (stat.get('pkt_age') or 0) > 8 and stat.get('mode') == 'follow': head += '  ⚠ %d 秒没有数据' % stat['pkt_age']
    if L.get('cached'): head += '（上一局的缓存）'
    for i, t in enumerate([head] + notes):
        if t: d.text((6, 4 + i * 17), t, fill=(255, 255, 255) if i == 0 else C_MATE, font=F, stroke_width=2, stroke_fill=(0, 0, 0))
    return im

def run_window(feed, size, pos, alpha, rng, selftest=0):
    import tkinter as tk
    from PIL import ImageTk
    w, h = (int(v) for v in size.lower().split('x'))
    root = tk.Tk(); root.title('wuuuyou'); root.configure(bg='#22262f')
    x, y = (int(v) for v in pos.split(',')) if pos else (root.winfo_screenwidth() - w - 16, 16)
    root.geometry('%dx%d+%d+%d' % (w, h, x, y)); root.minsize(200, 160)
    root.attributes('-topmost', True)
    if alpha < 100: root.attributes('-alpha', max(30, alpha) / 100)
    lab = tk.Label(root, bd=0, bg='#22262f'); lab.pack(fill='both', expand=True)
    s = {'rng': rng, 'follow': True, 'n': 0}
    def wheel(e):
        up = e.delta > 0 if e.delta else e.num == 4
        s['rng'] = max(12.0, min(300.0, s['rng'] * (0.85 if up else 1 / 0.85)))
    for ev in ('<MouseWheel>', '<Button-4>', '<Button-5>'): root.bind(ev, wheel)
    for ev in ('<Button-3>', '<Button-2>'): root.bind(ev, lambda e: s.update(follow=not s['follow']))
    def tick():
        W, H = max(lab.winfo_width(), 50), max(lab.winfo_height(), 50)
        try: img = ImageTk.PhotoImage(render(feed.st, feed.imgs, W, H, s['rng'], s['follow'], feed.err))
        except Exception as e: img = ImageTk.PhotoImage(render(None, {}, W, H, err='画图出错：%r' % e))
        lab.configure(image=img); lab.image = img
        s['n'] += 1
        if s['n'] % 10 == 0: root.attributes('-topmost', True)      # 每 2 秒重新顶一次：有的游戏窗口会把自己提上来
        root.after(200, tick)
    root.after(100, tick)
    if selftest:                                                    # 自测：开几秒窗口，报告窗口真的建出来了、在最上层、画了几帧，然后自己关
        def report(): print('自测 窗口 %s  最上层 %s  已画 %d 帧  有布局 %s  %s' % (root.winfo_geometry(), bool(root.attributes('-topmost')), s['n'], bool(feed.st and feed.st.get('layout')), feed.err or '服务正常'), flush=True); root.destroy()
        root.after(int(selftest * 1000), report)
    root.mainloop()

def main():
    ap = argparse.ArgumentParser(description='原生置顶小窗')
    ap.add_argument('--url', default='http://127.0.0.1:8878'); ap.add_argument('--size', default='420x420'); ap.add_argument('--pos')
    ap.add_argument('--alpha', type=int, default=100); ap.add_argument('--range', type=float, default=40.0); ap.add_argument('--shot'); ap.add_argument('--whole', action='store_true'); ap.add_argument('--selftest', type=float, default=0)
    a = ap.parse_args()
    feed = Feed(a.url)
    if a.shot:
        feed.once(); w, h = (int(v) for v in a.size.lower().split('x'))
        render(feed.st, feed.imgs, w, h, a.range, not a.whole, feed.err).save(a.shot); print('已存 ' + a.shot); return 0
    try: import tkinter; from PIL import ImageTk      # noqa: F401
    except ImportError as e: print('开不了原生小窗：这个 Python 没带窗口组件（%s）。重装 Python 时勾上 "tcl/tk and IDLE"' % e); return 2
    threading.Thread(target=feed.run, daemon=True).start()
    run_window(feed, a.size, a.pos, a.alpha, a.range, a.selftest)
    feed.stop = True
    return 0

if __name__ == '__main__':
    sys.exit(main())
