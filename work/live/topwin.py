#!/usr/bin/env python
"""Windows：把地图页开成一个独立小窗并固定在最上层（游戏要用「无边框窗口 / 窗口化全屏」，独占全屏盖不住）。

    python work\\live\\topwin.py                              默认 480x420，右上角，不透明度 90%
    python work\\live\\topwin.py --size 600x500 --pos 20,20   大小 / 位置（之后可以直接拖窗口边）
    python work\\live\\topwin.py --alpha 70                   不透明度 30-100
只是一个普通的置顶窗口：用系统里的 Edge / Chrome 以 --app 模式打开本机页面，再调 SetWindowPos 置顶。
不注入游戏进程、不画进游戏画面、不做鼠标穿透。关掉小窗 = 本脚本退出。
"""
import argparse, ctypes, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
HWND_TOPMOST, SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = -1, 0x1, 0x2, 0x10
GWL_EXSTYLE, WS_EX_LAYERED, WS_EX_TOPMOST, LWA_ALPHA = -20, 0x80000, 0x8, 0x2

def find_browser():
    """Edge 优先（Win10 / 11 自带），其次 Chrome。找不到返回 None。"""
    env = os.environ
    for base in (env.get('ProgramFiles(x86)'), env.get('ProgramFiles'), env.get('LOCALAPPDATA')):
        if not base: continue
        for rel in (r'Microsoft\Edge\Application\msedge.exe', r'Google\Chrome\Application\chrome.exe'):
            p = os.path.join(base, rel)
            if os.path.exists(p): return p
    return None

def _api():
    from ctypes import wintypes as W
    u = ctypes.windll.user32
    u.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT]
    u.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
    u.IsWindowVisible.argtypes = [W.HWND]; u.GetWindowTextLengthW.argtypes = [W.HWND]
    get = getattr(u, 'GetWindowLongPtrW', u.GetWindowLongW); put = getattr(u, 'SetWindowLongPtrW', u.SetWindowLongW)
    get.argtypes = [W.HWND, ctypes.c_int]; get.restype = ctypes.c_ssize_t
    put.argtypes = [W.HWND, ctypes.c_int, ctypes.c_ssize_t]; put.restype = ctypes.c_ssize_t
    u.SetLayeredWindowAttributes.argtypes = [W.HWND, W.DWORD, ctypes.c_ubyte, W.DWORD]
    return u, get, put, W

def windows_of(pid):
    """这个进程的可见、带标题的顶层窗口句柄。"""
    u, _, _, W = _api(); out = []
    @ctypes.WINFUNCTYPE(ctypes.c_bool, W.HWND, W.LPARAM)
    def cb(h, _l):
        p = W.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u.IsWindowVisible(h) and u.GetWindowTextLengthW(h) > 0: out.append(h)
        return True
    u.EnumWindows(cb, 0)
    return out

def pin(h, alpha=None):
    """置顶；alpha 给了就顺带设不透明度（0-255）。返回当前是否已在最上层。"""
    u, get, put, _ = _api()
    if alpha is not None and alpha < 255:
        put(h, GWL_EXSTYLE, get(h, GWL_EXSTYLE) | WS_EX_LAYERED)
        u.SetLayeredWindowAttributes(h, 0, alpha, LWA_ALPHA)
    u.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    return bool(get(h, GWL_EXSTYLE) & WS_EX_TOPMOST)

def run(url, size='480x420', pos=None, alpha=90):
    """开小窗并保持置顶，直到小窗被关。返回 0 = 正常关闭，2 = 没有可用浏览器，3 = 窗口没出现。"""
    exe = find_browser()
    if not exe: print('没找到 Edge / Chrome，开不了置顶小窗'); return 2
    w, h = (int(v) for v in size.lower().split('x'))
    if pos: x, y = (int(v) for v in pos.split(','))
    else: x, y = ctypes.windll.user32.GetSystemMetrics(0) - w - 16, 16              # 默认贴主屏右上角
    prof = os.path.join(ROOT, 'logs', 'live', 'topwin_profile')                      # 独立配置目录：保证是新进程，窗口才认得出是我们开的
    p = subprocess.Popen([exe, '--app=' + url, '--user-data-dir=' + prof, '--no-first-run', '--no-default-browser-check',
                          '--window-size=%d,%d' % (w, h), '--window-position=%d,%d' % (x, y)])
    a = max(30, min(100, alpha)) * 255 // 100
    hs = []
    for _ in range(60):
        hs = windows_of(p.pid)
        if hs or p.poll() is not None: break
        time.sleep(0.25)
    if not hs: print('小窗没出现（浏览器进程 %s）' % ('已退出' if p.poll() is not None else '还在，但没找到它的窗口')); return 3
    for hw in hs: pin(hw, a)
    print('置顶小窗已开：%dx%d @ %d,%d  不透明度 %d%%（关掉小窗即退出）' % (w, h, x, y, a * 100 // 255), flush=True)
    while p.poll() is None:
        time.sleep(1.0)
        for hw in windows_of(p.pid): pin(hw)                                         # 别的窗口抢了最上层就再顶回去；新弹出的窗口也顺带置顶
    return 0

def main():
    ap = argparse.ArgumentParser(description='地图置顶小窗（Windows）')
    ap.add_argument('--url', default='http://127.0.0.1:8878'); ap.add_argument('--size', default='480x420')
    ap.add_argument('--pos'); ap.add_argument('--alpha', type=int, default=90)
    a = ap.parse_args()
    if os.name != 'nt': print('只在 Windows 上能用'); return 2
    return run(a.url, a.size, a.pos, a.alpha)

if __name__ == '__main__':
    sys.exit(main())
