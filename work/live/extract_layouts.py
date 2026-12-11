#!/usr/bin/env python3
"""布局提取器：从任意 pcap（或已有的 .bin）里把每一局的布局包（GJIPJDLMBIB）解出来存盘，并用数据驱动渲染器出预览图。

  .venv/bin/python work/live/extract_layouts.py --pcap <任意 pcap> [--pcap 另一个 …] [--out work/layouts]
  .venv/bin/python work/live/extract_layouts.py --bin work/capture/info.bin          # 已有的原始布局包也可以

每份布局输出：
  <out>/<spaceId>.bin           原始 protobuf（可直接喂 live_map_v2.py --layout）
  <out>/<spaceId>.json          摘要：抓包时间、房间数、楼层、房型分布、猜测地图名、警告（缺贴图 / 占地靠推测 …）
  <out>/<spaceId>_preview.png   预览（多层 = 各层并排）
"""
import sys, os, io, json, time, argparse, datetime, collections

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
_argv = sys.argv[1:]; sys.argv = sys.argv[:1]
import numpy as np, cv2
from PIL import Image, ImageDraw, ImageFont
import live_map_v2 as V

MARK_COL = {'chest': (255, 200, 40), 'trap': (255, 80, 80), 'entrance': (80, 255, 120), 'mound': (200, 150, 90),
            'dragon': (255, 90, 255), 'shop': (90, 200, 255), 'jar': (170, 170, 190), 'mech': (255, 60, 160), 'gate': (60, 255, 230)}
MARK_CN = {'chest': '宝箱', 'trap': '陷阱', 'entrance': '入口', 'mound': '土堆', 'dragon': '龙', 'shop': '商店', 'jar': '罐子', 'mech': '连弩/机关', 'gate': '出入口'}


def _font(sz):
    for p in ('/System/Library/Fonts/PingFang.ttc', '/System/Library/Fonts/STHeiti Medium.ttc', '/System/Library/Fonts/Hiragino Sans GB.ttc'):
        if os.path.exists(p):
            try: return ImageFont.truetype(p, sz)
            except Exception: pass
    return ImageFont.load_default()


def scan_pcap(path):
    """-> [(抓包时间戳, 原始 protobuf, 解出的 msg)]，按出现顺序"""
    got = []; cur = {'ts': 0.0}
    tw = V.TcpWatch(on_layout=lambda msg, raw: got.append((cur['ts'], raw, msg)))
    stop = type('S', (), {'is_set': lambda s: False})()
    for rec in V.pcap_records(path, False, stop):
        if rec is None: continue
        cur['ts'] = rec[0]
        r = V.parse_ip(rec[1], rec[2])
        if r and r[0] == 'tcp': tw.feed(r[1], r[2], r[3])
    return got


def render(msg, raw):
    """走与实时地图完全相同的 set_layout（数据驱动渲染器）。-> (layout JSON, {楼层下标或 '-': BGR 图})"""
    with V.LOCK: V.GAME.layout = None; V.GAME.base = None; V.GAME.bases = {}
    V.set_layout(msg, None, 'file')                    # raw 不传：提取器不往实时地图的缓存目录里写布局
    lay = V.GAME.layout
    if lay is None: return None, {}
    t = time.time()
    while time.time() - t < 180:
        with V.LOCK:
            fl = V.GAME.layout.get('floors')
            done = all(f['base'] for f in fl if f['rooms']) if fl else V.GAME.base is not None
        if done: break
        time.sleep(0.05)
    def dec(b):
        # 用 PIL 解码：cv2.imdecode 对超大图（> CV_IO_MAX_IMAGE_PIXELS = 2^30 像素）直接抛异常，云南虫谷修画幅之前每层 3 万像素见方就踩到了
        Image.MAX_IMAGE_PIXELS = None
        return cv2.cvtColor(np.asarray(Image.open(io.BytesIO(b)).convert('RGB')), cv2.COLOR_RGB2BGR)
    with V.LOCK:
        lay = json.loads(json.dumps(V.GAME.layout))
        ims = {k: dec(v) for k, v in V.GAME.bases.items()} if lay.get('floors') else ({'-': dec(V.GAME.base[1])} if V.GAME.base else {})
    return lay, ims


def preview(lay, ims, title, path, height=900):
    """各层按自己的包围盒裁出来并排；标记画成彩色圆点；顶上一行标题"""
    panels = []
    floors = [f for f in lay.get('floors') or [] if f['rooms'] and f['i'] in ims] or [None]
    for f in floors:
        im = ims[f['i'] if f else '-'].copy()
        # 这层底图覆盖的世界范围：有 ib 的层（云南虫谷 / 独立区域）是自己的包围盒、像素/米也可能被降过；别的层是整张共用画幅
        X0, X1, Z0, Z1 = f['ib'] if f and f.get('ib') else (lay['X0'], lay['X1'], lay['Z0'], lay['Z1'])
        S = im.shape[1] / (X1 - X0) if f and f.get('ib') else lay['S']
        def px(x, z): return (x - X0) * S, (Z1 - z) * S
        for kind, ms in lay['marks'].items():
            for m in ms:
                if f and m.get('f') != f['i']: continue
                x, y = px(m['x'], m['z']); c = MARK_COL.get(kind, (190, 150, 255))
                cv2.circle(im, (int(x), int(y)), 16, (0, 0, 0), -1); cv2.circle(im, (int(x), int(y)), 12, c[::-1], -1)
        for s in lay.get('stairs') or []:
            for e in s['ends']:
                if f and e['f'] == f['i']:
                    x, y = px(e['x'], e['z']); cv2.drawMarker(im, (int(x), int(y)), (255, 255, 255), cv2.MARKER_DIAMOND, 44, 6)
        if f and f.get('bb'): x0, x1, z0, z1 = f['bb']
        else:
            g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY); ys, xs = np.nonzero(g > 45)
            x0, x1, z0, z1 = (X0 + xs.min() / S - 3, X0 + xs.max() / S + 3, Z1 - ys.max() / S - 3, Z1 - ys.min() / S + 3) if len(xs) else (X0, X1, Z0, Z1)
        (a, b_), (c, d) = px(x0, z1), px(x1, z0)
        a, b_, c, d = max(0, int(a)), max(0, int(b_)), min(im.shape[1], int(c)), min(im.shape[0], int(d))
        crop = im[b_:d, a:c]
        if crop.size == 0: continue
        k = height / crop.shape[0]; k = min(k, 2200 / crop.shape[1])
        crop = cv2.resize(crop, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        panels.append((f['label'] + '  y=%.0f  %d 间' % (f['y'], f['rooms']) if f else '单层', crop))
    if not panels: return None
    H = max(p.shape[0] for _, p in panels) + 110; W = sum(p.shape[1] for _, p in panels) + 20 * (len(panels) + 1)
    W = max(W, 1100)
    out = Image.new('RGB', (W, H), (14, 16, 20)); d = ImageDraw.Draw(out); x = 20
    d.text((20, 10), title, font=_font(26), fill=(235, 235, 235))
    lx = 20
    for kind, ms in lay['marks'].items():
        if not ms: continue
        d.ellipse((lx, 50, lx + 14, 64), fill=MARK_COL.get(kind, (190, 150, 255))); t = '%s %d' % (MARK_CN.get(kind, kind), len(ms)); d.text((lx + 20, 46), t, font=_font(16), fill=(190, 190, 190)); lx += 40 + int(d.textlength(t, font=_font(16)))
    for w in (lay.get('warn') or [])[:1]: d.text((lx + 20, 46), '⚠ ' + w[:90], font=_font(16), fill=(240, 170, 60))
    for label, p in panels:
        out.paste(Image.fromarray(cv2.cvtColor(p, cv2.COLOR_BGR2RGB)), (x, 105))
        d.text((x + 4, 76), label, font=_font(20), fill=(120, 200, 255)); x += p.shape[1] + 20
    out.save(path); return path


def summary(msg, lay, ts, src):
    names = collections.Counter(); unknown = collections.Counter()
    for e in msg.get('KMMNMELFDOI', []):
        pid = (e.get('PBNJGHJGPLN') or [0])[0]
        if (e.get('EHDOEHGAENH') or [0])[0] != V.FL.K_ROOM or V.LP.is_placeholder(*V.LP._v3(e.get('HOCJJPLIFDP'))[::2]): continue
        (names if pid in V.ROOM_PREFABS else unknown)['%s(%s)' % (V.RD.PREFAB.get(pid, {}).get('name', '?'), pid)] += 1
    fl = lay.get('floors') if lay else None
    return {'spaceId': (msg.get('NCJFJOMJNMB') or [None])[0], 'time': datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S') if ts else None,
            'source': src, 'map': lay.get('map') if lay else None, 'family': lay.get('family') if lay else None,
            'style': ('多层（按 y 聚类）' if fl else '蜀道式（门连接表）') if lay else '未识别',
            'doors': len(msg.get('CPHMHCPHKIN', [])), 'rooms': lay.get('rooms') if lay else 0,
            'floors': [{'label': f['label'], 'y': f['y'], 'rooms': f['rooms']} for f in fl] if fl else None,
            'stairs': len(lay.get('stairs') or []) if lay else 0,
            'marks': {k: len(v) for k, v in lay['marks'].items()} if lay else {},
            'room_types': dict(names.most_common()), 'unknown_room_prefabs': dict(unknown),
            'warn': lay.get('warn') if lay else ['没认出房间'], 'entities': len(msg.get('KMMNMELFDOI', []))}


def main():
    ap = argparse.ArgumentParser(description='从 pcap 提取每一局的布局包 + 预览图')
    ap.add_argument('--pcap', action='append', default=[], help='pcap 文件（可多次）')
    ap.add_argument('--bin', action='append', default=[], help='已有的原始布局包（可多次）')
    ap.add_argument('--out', default=ROOT + '/work/layouts')
    ap.add_argument('--no-preview', action='store_true')
    a = ap.parse_args(_argv)
    if not a.pcap and not a.bin: ap.print_help(); return 2
    os.makedirs(a.out, exist_ok=True)
    V.USE_CACHE = False
    items = []
    for p in a.pcap:
        if not os.path.exists(p): print('不存在: %s' % p); continue
        try: got = scan_pcap(p)
        except SystemExit as e: print('%s: %s' % (p, e)); continue
        print('%s: %d 份布局' % (p, len(got)), flush=True)
        items += [(ts, raw, msg, p) for ts, raw, msg in got]
    for p in a.bin:
        raw = open(p, 'rb').read(); items.append((os.path.getmtime(p), raw, V.LP.decode_bytes(raw), p))
    rows = []
    for ts, raw, msg, src in items:
        space = (msg.get('NCJFJOMJNMB') or ['unknown'])[0]
        open('%s/%s.bin' % (a.out, space), 'wb').write(raw)
        lay, ims = (None, {}) if a.no_preview else render(msg, raw)
        if a.no_preview:
            V.set_layout(msg, None, 'file'); lay = V.GAME.layout
        sm = summary(msg, lay, ts, src); png = None
        if lay and ims:
            title = '%s  spaceId=%s  %s  房间 %d  %s' % (sm['map'], space, sm['time'] or '', sm['rooms'], sm['style'])
            png = preview(lay, ims, title, '%s/%s_preview.png' % (a.out, space))
        sm['preview'] = os.path.relpath(png, ROOT) if png else None
        json.dump(sm, open('%s/%s.json' % (a.out, space), 'w'), ensure_ascii=False, indent=1)
        rows.append(sm)
    print('\n%-19s  %-8s  %-10s  %4s  %-22s  %s' % ('时间', 'spaceId', '地图(猜)', '房间', '楼层', '预览图'))
    for r in rows:
        fl = ' '.join('%s:%d' % (f['label'], f['rooms']) for f in r['floors'] if f['rooms']) if r['floors'] else '单层'
        print('%-19s  %-8s  %-10s  %4s  %-22s  %s' % (r['time'], r['spaceId'], r['map'], r['rooms'], fl, r['preview']))
        for w in r['warn'] or []: print('%21s⚠ %s' % ('', w))
        if r['unknown_room_prefabs']: print('%21s⚠ 配置里没贴图的房间 prefab（没画）: %s' % ('', r['unknown_room_prefabs']))
    if not rows: print('（没有找到布局包：布局是进图时由服务器下发的，抓包要在进图前开始）')
    return 0


if __name__ == '__main__':
    rc = main()
    # 不走正常的解释器收尾：live_map_v2 起的 daemon 线程（出底图 / 打日志）可能正握着 stdout 的锁，
    # 解释器退出时会报 “Fatal Python error: _enter_buffered_busy … could not acquire lock” 然后 abort。自己冲一遍缓冲区再硬退。
    try: sys.stdout.flush(); sys.stderr.flush()
    except Exception: pass
    os._exit(rc or 0)
