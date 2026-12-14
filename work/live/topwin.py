#!/usr/bin/env python
"""Windows：把地图页开成一个独立小窗并固定在最上层（游戏要用「无边框窗口 / 窗口化全屏」，独占全屏盖不住）。

    python work\\live\\topwin.py                              默认 480x420，右上角，不透明
    python work\\live\\topwin.py --size 600x500 --pos 20,20   大小 / 位置（之后可以直接拖窗口边）
    python work\\live\\topwin.py --alpha 70                   不透明度 30-100（半透明在部分显卡上会让小窗变空白，所以默认不开）
只是一个普通的置顶窗口：用系统里的 Edge / Chrome 以 --app 模式打开本机页面，再调 SetWindowPos 置顶。
不注入游戏进程、不画进游戏画面、不做鼠标穿透。关掉小窗 = 本脚本退出。
"""
import argparse, ctypes, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
HWND_TOPMOST, SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = -1, 0x1, 0x2, 0x10
GWL_EXSTYLE, WS_EX_LAYERED, WS_EX_TOPMOST, LWA_ALPHA = -20, 0x80000, 0x8, 0x2

def default_is_chrome():
    """系统默认浏览器是不是 Chrome（读注册表里 http 的关联）。读不到当作不是。"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice') as k:
            return winreg.QueryValueEx(k, 'ProgId')[0].lower().startswith('chrome')
    except Exception: return False

def find_browser():
    """优先用系统默认的那个浏览器（它刚才能正常显示地图），否则 Edge，再否则 Chrome。找不到返回 None。"""
    env = os.environ; found = {}
    for base in (env.get('ProgramFiles(x86)'), env.get('ProgramFiles'), env.get('LOCALAPPDATA')):
        if not base: continue
        for name, rel in (('edge', r'Microsoft\Edge\Application\msedge.exe'), ('chrome', r'Google\Chrome\Application\chrome.exe')):
            p = os.path.join(base, rel)
            if os.path.exists(p): found.setdefault(name, p)
    order = ('chrome', 'edge') if default_is_chrome() else ('edge', 'chrome')
    for n in order:
        if n in found: return found[n]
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

def chrome_windows():
    """当前所有可见的 Chromium 系顶层窗口（Edge / Chrome 的窗口类名都以 Chrome_WidgetWin 开头）-> {句柄: 标题}。
    不按进程号找：Edge 启动后常把窗口交给另一个进程，按启动的那个进程号会一个都找不到（2026-12-14 实测踩到）。"""
    u, _, _, W = _api(); out = {}
    u.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]; u.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
    @ctypes.WINFUNCTYPE(ctypes.c_bool, W.HWND, W.LPARAM)
    def cb(h, _l):
        if not u.IsWindowVisible(h): return True
        c = ctypes.create_unicode_buffer(64); u.GetClassNameW(h, c, 64)
        if c.value.startswith('Chrome_WidgetWin'):
            t = ctypes.create_unicode_buffer(256); u.GetWindowTextW(h, t, 256); out[h] = t.value
        return True
    u.EnumWindows(cb, 0)
    return out

LOG = None
def say(msg):
    """同时打到窗口和 logs/live/topwin.log（出问题时把这个文件发回来）。"""
    print(msg, flush=True)
    if LOG: LOG.write(time.strftime('%H:%M:%S ') + msg + '\n'); LOG.flush()

def pin(h, alpha=None):
    """置顶；alpha 给了就顺带设不透明度（0-255）。返回当前是否已在最上层。"""
    u, get, put, _ = _api()
    if alpha is not None and alpha < 255:
        put(h, GWL_EXSTYLE, get(h, GWL_EXSTYLE) | WS_EX_LAYERED)
        u.SetLayeredWindowAttributes(h, 0, alpha, LWA_ALPHA)
    u.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    return bool(get(h, GWL_EXSTYLE) & WS_EX_TOPMOST)

def run(url, size='480x420', pos=None, alpha=100):
    """开小窗并保持置顶，直到小窗被关。没有浏览器 / 窗口没认出来时自己退回默认浏览器。返回 0 正常，2 / 3 = 已退回。"""
    global LOG
    import webbrowser
    os.makedirs(os.path.join(ROOT, 'logs', 'live'), exist_ok=True)
    LOG = open(os.path.join(ROOT, 'logs', 'live', 'topwin.log'), 'w', encoding='utf-8')
    exe = find_browser()
    if not exe: say('没找到 Edge / Chrome，改用默认浏览器打开'); webbrowser.open(url); return 2
    w, h = (int(v) for v in size.lower().split('x'))
    if pos: x, y = (int(v) for v in pos.split(','))
    else: x, y = ctypes.windll.user32.GetSystemMetrics(0) - w - 16, 16              # 默认贴主屏右上角
    before = set(chrome_windows())
    # 不带 --user-data-dir：用平时的浏览器配置，和"普通网页能显示地图"的环境完全一样（独立配置目录下实测小窗是空的，2026-12-14）
    p = subprocess.Popen([exe, '--app=' + url, '--window-size=%d,%d' % (w, h), '--window-position=%d,%d' % (x, y)])
    say('浏览器 %s  进程 %d  启动前已有 %d 个同类窗口' % (exe, p.pid, len(before)))
    a = max(30, min(100, alpha)) * 255 // 100
    mine = {}
    for _ in range(80):                                                              # 最多等 20 秒：启动之后新冒出来的同类窗口 = 我们的小窗
        mine = {hw: t for hw, t in chrome_windows().items() if hw not in before}
        if mine: break
        time.sleep(0.25)
    if not mine: say('20 秒内没认出小窗（浏览器进程%s），改用默认浏览器打开' % ('已退出' if p.poll() is not None else '还在')); webbrowser.open(url); return 3
    u = _api()[0]; u.IsWindow.argtypes = [ctypes.c_void_p]
    for hw, t in mine.items(): say('小窗 句柄 %#x 标题 %r 置顶%s' % (hw, t, '成功' if pin(hw, a) else '失败（系统没接受）'))
    say('置顶小窗已开：%dx%d @ %d,%d  不透明度 %d%%（关掉小窗即退出）' % (w, h, x, y, a * 100 // 255))
    ok = None
    while True:
        time.sleep(1.0)
        mine = {hw: t for hw, t in mine.items() if u.IsWindow(hw)}
        if not mine: break
        now = all([pin(hw) for hw in mine])                                          # 别的窗口抢了最上层就再顶回去
        if now != ok: ok = now; say('置顶状态：%s' % ('在最上层' if now else '顶不上去'))
    say('小窗已关')
    return 0

def main():
    ap = argparse.ArgumentParser(description='地图置顶小窗（Windows）')
    ap.add_argument('--url', default='http://127.0.0.1:8878'); ap.add_argument('--size', default='480x420')
    ap.add_argument('--pos'); ap.add_argument('--alpha', type=int, default=100)
    a = ap.parse_args()
    if os.name != 'nt': print('只在 Windows 上能用'); return 2
    return run(a.url, a.size, a.pos, a.alpha)

if __name__ == '__main__':
    sys.exit(main())
