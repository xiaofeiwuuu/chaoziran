"""把一个 OBJ + 漫反射贴图渲成透明底图标（numpy 软光栅，3/4 俯视 + 简单漫反射）。用法：render_obj.py m.obj tex.png out.png [yaw] [pitch]"""
import sys, math, numpy as np
from PIL import Image
obj, texp, outp = sys.argv[1:4]; yaw = float(sys.argv[4]) if len(sys.argv) > 4 else 35; pitch = float(sys.argv[5]) if len(sys.argv) > 5 else 35
V, VT, F = [], [], []
for l in open(obj):
    p = l.split()
    if not p: continue
    if p[0] == 'v': V.append([float(x) for x in p[1:4]])
    elif p[0] == 'vt': VT.append([float(x) for x in p[1:3]])
    elif p[0] == 'f':
        idx = [[int(a) - 1 if a else -1 for a in (q.split('/') + ['', ''])[:2]] for q in p[1:]]
        for i in range(1, len(idx) - 1): F.append([idx[0], idx[i], idx[i + 1]])
V = np.array(V); VT = np.array(VT) if VT else np.zeros((1, 2)); F = np.array(F)
print('verts', len(V), 'faces', len(F), 'bbox', V.min(0).round(2), V.max(0).round(2))
V = V - (V.min(0) + V.max(0)) / 2
ya, pa = math.radians(yaw), math.radians(pitch)
Ry = np.array([[math.cos(ya), 0, math.sin(ya)], [0, 1, 0], [-math.sin(ya), 0, math.cos(ya)]])
Rx = np.array([[1, 0, 0], [0, math.cos(pa), -math.sin(pa)], [0, math.sin(pa), math.cos(pa)]])
P = V @ Ry.T @ Rx.T
N = 512; sc = N * 0.44 / np.abs(P[:, :2]).max()
X = P[:, 0] * sc + N / 2; Y = N / 2 - P[:, 1] * sc; Z = P[:, 2]
tex = np.asarray(Image.open(texp).convert('RGB')).astype(float); th, tw = tex.shape[:2]
img = np.zeros((N, N, 4)); zb = np.full((N, N), -1e9); L = np.array([0.35, 0.8, 0.5]); L /= np.linalg.norm(L)
for f in F:
    vi = f[:, 0]; a, b, c = P[vi]
    n = np.cross(b - a, c - a); nl = np.linalg.norm(n)
    if nl < 1e-12: continue
    n /= nl
    sh = 0.45 + 0.55 * abs(n @ L)                       # 双面
    xs, ys = X[vi], Y[vi]
    x0, x1 = max(int(xs.min()), 0), min(int(xs.max()) + 1, N - 1); y0, y1 = max(int(ys.min()), 0), min(int(ys.max()) + 1, N - 1)
    if x1 < x0 or y1 < y0: continue
    gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
    d = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
    if abs(d) < 1e-9: continue
    w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / d
    w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / d
    w2 = 1 - w0 - w1; m = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
    z = w0 * Z[vi[0]] + w1 * Z[vi[1]] + w2 * Z[vi[2]]
    sub = zb[y0:y1 + 1, x0:x1 + 1]; m &= z > sub
    if not m.any(): continue
    uv = VT[f[:, 1]]; u = (w0 * uv[0, 0] + w1 * uv[1, 0] + w2 * uv[2, 0]) % 1; v = (w0 * uv[0, 1] + w1 * uv[1, 1] + w2 * uv[2, 1]) % 1
    col = tex[((1 - v) * (th - 1)).astype(int), (u * (tw - 1)).astype(int)] * sh
    sub[m] = z[m]; s2 = img[y0:y1 + 1, x0:x1 + 1]; s2[m, :3] = col[m]; s2[m, 3] = 255
im = Image.fromarray(np.clip(img, 0, 255).astype('uint8'), 'RGBA')
bb = im.getbbox(); im = im.crop(bb); s = max(im.size); sq = Image.new('RGBA', (s, s)); sq.paste(im, ((s - im.width) // 2, (s - im.height) // 2))
sq.resize((128, 128), Image.LANCZOS).save(outp); print('saved', outp)
