"""Live map overlay: own position + chests/traps, auto-reloading the layout each match.

Live:   sudo tcpdump -i <iface> -U -w /tmp/live.pcap 'udp or tcp port 8082 or tcp'
        .venv/bin/python work/live/live_map.py --follow /tmp/live.pcap
        open http://127.0.0.1:8877

Replay: .venv/bin/python work/live/live_map.py --replay logs/udp.pcap
"""
import sys, os, io, time, json, struct, threading, argparse, datetime, hashlib, zipfile
ROOT = '/Users/xiaofeiwu/Documents/my-test/game'
for p in (ROOT + '/work/proto', ROOT + '/work/claude_map2', ROOT + '/work/live'):
    sys.path.insert(0, p)
import numpy as np, cv2, zstandard as zstd
from PIL import Image, ImageDraw, ImageFont
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from decode import Schema, Decoder
from core import CELLS, G, tile, tile_to_world
import layout_parse as LP

S = 248 / G
X0, X1, Z0, Z1 = -78.0, 72.0, -50.0, 130.0
W, H = int((X1 - X0) * S), int((Z1 - Z0) * S)
T = np.array([[S, 0, -X0 * S], [0, -S, Z1 * S], [0, 0, 1.]])
def to_px(x, z): return (x - X0) * S, (Z1 - z) * S

def fit_bounds():
    """Canvas = dungeon extent + margin (keeps the viewport filled)."""
    global X0, X1, Z0, Z1, W, H, T
    xs, zs = [], []
    for r in LAYOUT['rooms']:
        cw, ch = CELLS[r['name']]
        w, d = cw * G, ch * G
        xs += [r['x'], r['x'] + w, r['x'] - w]
        zs += [r['z'], r['z'] + d, r['z'] - d]
    if not xs: return
    X0, X1 = min(xs) - 14, max(xs) + 14
    Z0, Z1 = min(zs) - 14, max(zs) + 34      # extra headroom for spawn/vehicle area
    W, H = int((X1 - X0) * S), int((Z1 - Z0) * S)
    T = np.array([[S, 0, -X0 * S], [0, -S, Z1 * S], [0, 0, 1.]])

schema = Schema(); dec = Decoder(schema); zdec = zstd.ZstdDecompressor()
FONT = '/System/Library/Fonts/STHeiti Medium.ttc'
def font(n): return ImageFont.truetype(FONT, n)

LOCK = threading.Lock()
LAYOUT = {'rooms': [], 'marks': {'chest': [], 'trap': [], 'entrance': [], 'mound': [], 'dragon': [], 'shop': []}}
BASE = None
STATE = {'x': None, 'z': None, 'trail': [], 'ts': 0.0, 'opened': set(), 'last_pkt': 0.0}
SEEN_ZIP = set()

# ---------------- base map ----------------
def build_base():
    global BASE
    fit_bounds()
    img = Image.new('RGB', (W, H), (14, 16, 20))
    for r in LAYOUT['rooms']:
        off = (5.97, 3.12) if r['name'] == 'StoreroomB' else (0.0, 0.0)
        M = T @ tile_to_world(r, 0, *off)
        im = Image.open(ROOT + '/maps/room_tiles/ui_img_Room_%s.png' % r['name']).convert('RGBA')
        # warp the ORIGINAL art: tile_to_world already contains the art->world scale
        src = cv2.cvtColor(np.array(im), cv2.COLOR_RGBA2BGRA)
        out = cv2.warpAffine(src, M[:2], (W, H), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0, 0))
        ov = Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGRA2RGBA))
        img.paste(ov, (0, 0), ov)
    BASE = img
    return img

def ensure_base():
    global BASE
    if BASE is None: build_base()
    return BASE

def set_layout(lay):
    global BASE
    with LOCK:
        LAYOUT.update(lay); BASE = None; STATE['trail'] = []; STATE['opened'] = set()
    m = lay['marks']
    print('[layout] rooms=%d chest=%d trap=%d entrance=%d mound=%d spaceId=%s' % (
        len(lay['rooms']), len(m['chest']), len(m['trap']), len(m['entrance']), len(m['mound']), lay.get('spaceId')), flush=True)

# ---------------- packet parsing ----------------
def eth_udp(pkt):
    if len(pkt) < 14: return None
    eth = struct.unpack('>H', pkt[12:14])[0]; o = 14
    if eth == 0x8100: o += 4; eth = struct.unpack('>H', pkt[o-2:o])[0]
    if eth != 0x0800: return None
    ihl = (pkt[o] & 0xf) * 4; proto = pkt[o+9]
    t = o + ihl
    if proto == 17:
        if len(pkt) < t + 8: return None
        sp, dp, ln = struct.unpack('>HHH', pkt[t:t+6])
        return ('udp', sp, dp, pkt[t+8:])
    if proto == 6:
        if len(pkt) < t + 20: return None
        sp, dp, seq = struct.unpack('>HHI', pkt[t:t+8])
        doff = (pkt[t+12] >> 4) * 4
        return ('tcp', sp, dp, seq, pkt[t+doff:])
    return None

CHEST_IDS = set()
def _chest_ids():
    if not CHEST_IDS:
        for c in LAYOUT['marks'].get('chest', []):
            if len(c) >= 4: CHEST_IDS.add(c[3])
    return CHEST_IDS

def mark_chest_state(pay):
    ids = _chest_ids()
    if not ids: return
    i = pay.find(b'\x28\xb5\x2f\xfd')
    if i < 0: return
    try: raw = zdec.decompress(pay[i:], max_output_size=32_000_000)
    except Exception: return
    if raw[:4] != b'\x00\x03\x03\x54': return
    try: msg = dec.decode('JNEHOJNBJPA', raw[4:])
    except Exception: return
    for r in msg.get('IPHHIBLGEOL', []):
        lid = (r.get('GBKPIAPPCME') or [None])[0]
        if lid not in ids: continue
        for a in r.get('CEHIKADCFOG', []):
            if (a.get('HHNFGDKELPA') or [None])[0] in (73, 47, 177):
                print('[chest] state msg id=%s (未自动判定开启)' % lid, flush=True)

def decode_own(pay):
    i = pay.find(b'\x28\xb5\x2f\xfd')
    if i < 0: return []
    try: raw = zdec.decompress(pay[i:], max_output_size=32_000_000)
    except Exception: return []
    if raw[:4] != b'\x00\x03\x03\x54': return []
    try: msg = dec.decode('JNEHOJNBJPA', raw[4:])
    except Exception: return []
    out = []
    for r in msg.get('IPHHIBLGEOL', []):
        lid = (r.get('GBKPIAPPCME') or [None])[0]
        for a in r.get('CEHIKADCFOG', []):
            if (a.get('HHNFGDKELPA') or [None])[0] != 1: continue
            sc = (a.get('LDIPJIKLJFH') or [0])[0]
            vals = []
            for v in (a.get('JHBODKBIJPF') or []): vals.extend(v if isinstance(v, list) else [v])
            if sc and len(vals) >= 3:
                out.append((lid, vals[0]/sc, vals[1]/sc, vals[2]/sc))
    return out

class TcpWatch:
    """Reassemble TCP flows; look for a ZIP carrying the server layout."""
    def __init__(self): self.flows = {}
    def feed(self, sp, dp, seq, pay):
        if not pay: return
        f = self.flows.setdefault((sp, dp), {'next': seq, 'segs': {}, 'buf': bytearray()})
        if seq == f['next']:
            f['buf'] += pay; f['next'] += len(pay)
            while f['next'] in f['segs']:
                seg = f['segs'].pop(f['next']); f['buf'] += seg; f['next'] += len(seg)
        elif seq > f['next']:
            f['segs'][seq] = pay
        self.try_zip(f['buf'])
    def try_zip(self, buf):
        off = buf.find(b'PK\x03\x04')
        if off < 0: return
        eocd = buf.find(b'PK\x05\x06', off)
        if eocd < 0 or len(buf) < eocd + 22: return
        clen = struct.unpack('<H', buf[eocd+20:eocd+22])[0]
        blob = bytes(buf[off:eocd+22+clen])
        h = hashlib.md5(blob).hexdigest()
        if h in SEEN_ZIP: return
        SEEN_ZIP.add(h)
        try:
            z = zipfile.ZipFile(io.BytesIO(blob))
            name = z.namelist()[0]
            data = z.read(name)
        except Exception:
            return
        try: msg = LP.decode_bytes(data)
        except Exception:
            return
        lay = LP.extract(msg)
        if lay['rooms']: set_layout(lay)

TCPW = TcpWatch()

# ---------------- feed ----------------
class Tail:
    def __init__(self, path, replay=False, pace=0.0):
        self.path = path; self.replay = replay; self.pace = pace; self.seen = 0
    def records(self):
        while True:
            try: data = open(self.path, 'rb').read()
            except Exception: time.sleep(0.2); continue
            endian = '<' if data[:4] in (b'\xd4\xc3\xb2\xa1', b'\x4d\x3c\xb2\xa1') else '>'
            off = 24; i = 0
            while off + 16 <= len(data):
                ts, tu, incl, orig = struct.unpack(endian + 'IIII', data[off:off+16]); off += 16
                pkt = data[off:off+incl]
                if len(pkt) < incl: break
                off += incl; i += 1
                if i <= self.seen: continue
                self.seen = i
                STATE['last_pkt'] = ts + tu / 1e6
                if self.pace: time.sleep(self.pace)
                yield ts + tu / 1e6, pkt
            if self.replay: return
            time.sleep(0.3)

def feed(path, replay, uid, pace, from_ts=None, from_hms=None):
    t0 = None; wall0 = None; day = None
    for ts, pkt in Tail(path, replay, 0.0).records():
        if day is None:
            day = datetime.date.fromtimestamp(ts)
            if from_hms:
                hh, mm, ss = [int(x) for x in from_hms.split(':')]
                from_ts = datetime.datetime.combine(day, datetime.time(hh, mm, ss)).timestamp()
        if from_ts and ts < from_ts: continue
        if pace and replay:
            if t0 is None: t0, wall0 = ts, time.time()
            delay = (ts - t0) / pace - (time.time() - wall0)
            if delay > 0: time.sleep(min(delay, 2.0))
        r = eth_udp(pkt)
        if not r: continue
        if r[0] == 'tcp':
            TCPW.feed(r[1], r[2], r[3], r[4]); continue
        _, sp, dp, pay = r
        mark_chest_state(pay)
        ms = decode_own(pay)
        if not ms: continue
        mine = [m for m in ms if m[0] == uid] or ([] if uid else [m for m in ms])
        if not mine: continue
        _, x, y, z = mine[-1]
        if STATE['x'] is not None:
            dx, dz = x - STATE['x'], z - STATE['z']
            if dx*dx + dz*dz > 40*40: STATE['trail'] = []   # teleport / respawn
        STATE['x'], STATE['z'], STATE['ts'] = x, z, ts
        STATE['trail'].append((x, z))
        if len(STATE['trail']) > 800: STATE['trail'] = STATE['trail'][-800:]

# ---------------- prop images ----------------
import math
META = {}
_meta_path = ROOT + '/maps/prop_render/meta.json'
if os.path.exists(_meta_path):
    META = json.load(open(_meta_path))
_IMG = {}
def _prop_img(pid):
    if pid in _IMG: return _IMG[pid]
    m = META.get(str(pid))
    if not m or not m.get('ok'): return None
    f = ROOT + '/maps/prop_render/%s.png' % m['file']
    if not os.path.exists(f): return None
    _IMG[pid] = (Image.open(f).convert('RGBA'), m['ppm'], tuple(m['pivot']))
    return _IMG[pid]

TYPE_PID = {'chest': 10145, 'trap': 10170, 'mound': 800141, 'dragon': 100025, 'shop': 10175, 'jar': 10166}
EXTRA_SCALE = {'dragon': 3.0, 'jar': 1.5, 'shop': 1.2, 'chest': 1.25, 'trap': 1.15, 'mound': 1.1}

def paste_prop(img, x, z, yaw, kind):
    pid = TYPE_PID.get(kind)
    got = _prop_img(pid) if pid else None
    if not got:
        return False
    src, ppm, piv = got
    k = (S / ppm) * EXTRA_SCALE.get(kind, 1.0)
    w, h = max(1, int(src.width * k)), max(1, int(src.height * k))
    im = src.resize((w, h), Image.LANCZOS)
    p = (piv[0] * k, piv[1] * k)
    ang = -float(yaw or 0.0)
    if abs(ang) > 0.5:
        rot = im.rotate(ang, expand=True, resample=Image.BICUBIC)
        th = math.radians(ang)
        dx, dy = p[0] - w / 2, p[1] - h / 2
        nx = dx * math.cos(th) + dy * math.sin(th) + rot.width / 2
        ny = -dx * math.sin(th) + dy * math.cos(th) + rot.height / 2
        im, p = rot, (nx, ny)
    px, py = to_px(x, z)
    img.alpha_composite(im, (int(px - p[0]), int(py - p[1])))
    return True

# ---------------- render ----------------
def render():
    img = ensure_base().copy(); dr = ImageDraw.Draw(img, 'RGBA')
    mk = LAYOUT['marks']
    img = img.convert('RGBA')
    dr = ImageDraw.Draw(img, 'RGBA')
    for kind in ('mound', 'jar', 'trap', 'dragon', 'shop'):
        for rec in mk.get(kind, []):
            x, z, yaw = rec[:3]
            if not paste_prop(img, x, z, yaw, kind):
                px, py = to_px(x, z)
                col = {'chest': (232, 188, 62), 'trap': (215, 50, 50), 'mound': (150, 110, 60),
                       'dragon': (240, 205, 60), 'shop': (235, 140, 60), 'jar': (170, 170, 170)}[kind]
                dr.ellipse([px-12, py-12, px+12, py+12], fill=col + (235,))
    for rec in mk.get('entrance', []):
        x, z, yaw = rec
        px, py = to_px(x, z)
        ic = ROOT + '/maps/prop_icons/ui_icon_minimap2_rukou.png'
        if os.path.exists(ic):
            im = Image.open(ic).convert('RGBA'); im.thumbnail((46, 46))
            img.alpha_composite(im, (int(px - im.width/2), int(py - im.height/2)))
        else:
            dr.rectangle([px-12, py-12, px+12, py+12], fill=(80, 190, 225, 225))
    for rec in mk.get('chest', []):
        x, z, yaw = rec[:3]
        cid = rec[3] if len(rec) > 3 else None
        if cid is not None and cid in STATE['opened']:
            px, py = to_px(x, z)
            ic = ROOT + '/maps/prop_icons/ui_icon_minimap2_baoxiang_opened.png'
            if os.path.exists(ic):
                im2 = Image.open(ic).convert('RGBA'); im2.thumbnail((54, 54))
                img.alpha_composite(im2, (int(px - im2.width/2), int(py - im2.height/2)))
            dr.text((px, py + 30), '已开', font=font(20), fill=(190, 190, 190, 255), anchor='ma')
            continue
        if not paste_prop(img, x, z, yaw, 'chest'):
            px, py = to_px(x, z)
            dr.rectangle([px-16, py-12, px+16, py+12], fill=(232, 188, 62, 255), outline=(40, 30, 0, 255), width=2)
    tr = STATE['trail']
    for i in range(1, len(tr)):
        dr.line([to_px(*tr[i-1]), to_px(*tr[i])], fill=(80, 220, 160, 110), width=5)
    if STATE['x'] is not None:
        px, py = to_px(STATE['x'], STATE['z'])
        dr.ellipse([px-12, py-12, px+12, py+12], fill=(90, 235, 150, 255), outline=(0, 60, 30, 255), width=3)
        dr.line([px-22, py, px+22, py], fill=(90, 235, 150, 130), width=1)
        dr.line([px, py-22, px, py+22], fill=(90, 235, 150, 130), width=1)
    t = datetime.datetime.fromtimestamp(STATE['ts']).strftime('%H:%M:%S') if STATE['ts'] else '--:--:--'
    pos = '(%6.1f, %6.1f)' % (STATE['x'], STATE['z']) if STATE['x'] is not None else '(等待数据…)'
    dr.rectangle([0, 0, W, 56], fill=(0, 0, 0, 170))
    dr.text((18, 10), '蜀道入口  %s   我 %s   房间%d 椁%d 陷阱%d' % (t, pos, len(LAYOUT['rooms']), len(mk['chest']), len(mk['trap'])), font=font(28), fill=(240, 240, 240))
    dr.text((18, H-46), '标记=游戏内道具模型  绿点=我   1格 12.35m   布局自动换', font=font(20), fill=(205, 205, 205))
    return img

# ---------------- http ----------------
class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    def handle_error(self, request, client_address):
        import sys as _sys
        exc = _sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith('/frame.png'):
            buf = io.BytesIO(); render().save(buf, 'PNG'); b = buf.getvalue()
            try:
                self.send_response(200); self.send_header('Content-Type', 'image/png'); self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True
        elif self.path.startswith('/toggle'):
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(self.path).query)
            try:
                cid = int(q.get('id', ['0'])[0])
            except Exception:
                cid = 0
            if cid in STATE['opened']: STATE['opened'].discard(cid)
            else: STATE['opened'].add(cid)
            print('[chest] toggled id=%s opened=%s' % (cid, cid in STATE['opened']), flush=True)
            b = b'ok'
            self.send_response(200); self.send_header('Content-Length', str(len(b)))
            self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(b)
        elif self.path.startswith('/state'):
            px = py = None
            if STATE['x'] is not None:
                px, py = to_px(STATE['x'], STATE['z'])
            chests = []
            for c in LAYOUT['marks'].get('chest', []):
                cx, cz = c[0], c[1]; cid = c[3] if len(c) > 3 else None
                cpx, cpy = to_px(cx, cz)
                chests.append({'id': cid, 'x': cx, 'z': cz, 'px': cpx, 'py': cpy,
                               'opened': cid in STATE['opened']})
            j = json.dumps({'ts': STATE['ts'], 'x': STATE['x'], 'z': STATE['z'],
                            'px': px, 'py': py, 'iw': W, 'ih': H, 'chests': chests,
                            'last_pkt_ago': (time.time() - STATE['last_pkt']) if STATE['last_pkt'] else -1,
                            'rooms': len(LAYOUT['rooms']), 'marks': {k: len(v) for k, v in LAYOUT['marks'].items()}}).encode()
            self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(j))); self.end_headers(); self.wfile.write(j)
        else:
            html = ("""<!doctype html><meta charset="utf-8"><title>ShuDao live</title>
<style>
html,body{margin:0;height:100%;overflow:hidden;background:#0b0d12;color:#ddd;font-family:sans-serif}
#wrap{position:fixed;inset:0;overflow:hidden;cursor:grab}
#wrap.drag{cursor:grabbing}
#m{position:absolute;transform-origin:0 0;user-select:none;-webkit-user-drag:none}
#hud{position:fixed;top:8px;left:12px;font-size:13px;line-height:1.5;text-shadow:0 1px 3px #000;
     background:rgba(0,0,0,.45);padding:6px 10px;border-radius:6px}
#btns{position:fixed;right:12px;bottom:12px;display:flex;gap:6px}
#btns button{width:44px;height:44px;font-size:20px;background:rgba(30,34,42,.9);color:#ddd;
     border:1px solid #3a4150;border-radius:8px;cursor:pointer}
#btns button:hover{background:#2a303c}
</style>
<div id="wrap"><img id="m" src="/frame.png"></div>
<div id="hud">loading…</div>
<div id="btns"><button id="zc">⌖</button><button id="zi">+</button><button id="zo">−</button><button id="zf">⤢</button></div>
<script>
let sc=1, tx=0, ty=0, fitMode=true;
const m=document.getElementById('m'), wrap=document.getElementById('wrap');
function apply(){m.style.transform=`translate(${tx}px,${ty}px) scale(${sc})`}
function fit(){if(!m.naturalWidth)return;const W=innerWidth,H=innerHeight;
  sc=Math.min(W/m.naturalWidth,H/m.naturalHeight);tx=(W-m.naturalWidth*sc)/2;ty=(H-m.naturalHeight*sc)/2;
  fitMode=true;apply()}
function zoomAt(f,cx,cy){const ns=Math.max(0.05,Math.min(8,sc*f));const k=ns/sc;
  tx=cx-(cx-tx)*k;ty=cy-(cy-ty)*k;sc=ns;fitMode=false;apply()}
m.onload=()=>{if(fitMode||!m._init){fit();m._init=true}};
addEventListener('resize',()=>{if(fitMode)fit()});
wrap.addEventListener('wheel',e=>{e.preventDefault();zoomAt(e.deltaY<0?1.12:1/1.12,e.clientX,e.clientY)},{passive:false});
let dx=0,dy=0,dragging=false;
wrap.addEventListener('mousedown',e=>{dragging=true;dx=e.clientX;dy=e.clientY;wrap.classList.add('drag')});
addEventListener('mousemove',e=>{if(!dragging)return;tx+=e.clientX-dx;ty+=e.clientY-dy;dx=e.clientX;dy=e.clientY;fitMode=false;apply()});
addEventListener('mouseup',()=>{dragging=false;wrap.classList.remove('drag')});
document.getElementById('zi').onclick=()=>zoomAt(1.25,innerWidth/2,innerHeight/2);
document.getElementById('zo').onclick=()=>zoomAt(1/1.25,innerWidth/2,innerHeight/2);
document.getElementById('zf').onclick=()=>{fitMode=true;fit()};
let LAST=null;
document.getElementById('zc').onclick=()=>{if(!LAST||LAST.px==null)return;
  tx=innerWidth/2-LAST.px*sc;ty=innerHeight/2-LAST.py*sc;fitMode=false;apply()};
wrap.addEventListener('click',async e=>{
  if(!LAST||!LAST.chests)return;
  const r=m.getBoundingClientRect();
  const ix=(e.clientX-r.left)/sc/ (r.width/m.naturalWidth||1), iy=(e.clientY-r.top)/sc/(r.height/m.naturalHeight||1);
  // convert screen -> image px
  const px=(e.clientX-tx)/sc, py=(e.clientY-ty)/sc;
  let best=null,bd=1e9;
  for(const c of LAST.chests){const d=Math.hypot(c.px-px,c.py-py); if(d<bd){bd=d;best=c}}
  if(best&&bd<60){await fetch('/toggle?id='+best.id);}
});
function tick(){{const im=new Image();
  im.onload=()=>{{m.src=im.src;setTimeout(tick,650)}};
  im.onerror=()=>setTimeout(tick,1500);
  im.src='/frame.png?t='+Date.now();}}
tick();
setInterval(async()=>{{try{{const r=await fetch('/state');const j=await r.json();LAST=j;
  const stale = j.last_pkt_ago<0 ? -1 : j.last_pkt_ago;
  const warn = (stale<0||stale>6) ? '<br><span style="color:#ff7a7a">⚠ 抓包没有新数据 '+(stale<0?'(0 包)':stale.toFixed(0)+'s')+'</span>' : '';
  document.getElementById('hud').innerHTML=warn+'<br>房间 '+j.rooms+'　宝箱 '+j.marks.chest+'　陷阱 '+j.marks.trap+
   '<br>我 ('+(j.x==null?'?':j.x.toFixed(1))+', '+(j.z==null?'?':j.z.toFixed(1))+')';
  }}catch(e){{}}}},1500);
</script>""").encode()
            self.send_response(200); self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(html))); self.end_headers(); self.wfile.write(html)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--follow'); ap.add_argument('--replay')
    ap.add_argument('--uid', type=int, default=27042035)
    ap.add_argument('--port', type=int, default=8877)
    ap.add_argument('--pace', type=float, default=0.0)
    ap.add_argument('--from', dest='from_', default=None, help='HH:MM:SS start of replay')
    ap.add_argument('--layout', default=ROOT + '/work/capture/info.bin', help='initial layout (info.bin)')
    a = ap.parse_args()
    src = a.follow or a.replay
    if not src: print('need --follow or --replay'); return 2
    if os.path.exists(a.layout):
        try: set_layout(LP.extract(LP.decode_bytes(open(a.layout, 'rb').read())))
        except Exception as e: print('initial layout failed:', e)
    threading.Thread(target=feed, args=(src, bool(a.replay), a.uid, a.pace, None, a.from_), daemon=True).start()
    print('open http://127.0.0.1:%d   (source=%s)' % (a.port, src), flush=True)
    QuietServer(('127.0.0.1', a.port), Handler).serve_forever()

if __name__ == '__main__':
    main()
