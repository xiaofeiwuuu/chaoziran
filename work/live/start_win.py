#!/usr/bin/env python
"""Windows 一键启动：抓包（wincap.py，单独弹一次管理员确认）→ 地图服务 → 打开浏览器。Mac 用 start.sh。

    python work\\live\\start_win.py                 启动；这个窗口按 Ctrl+C = 全部停止
    python work\\live\\start_win.py --ip 10.0.0.5   指定抓哪块网卡（开加速器 / VPN 时用；wincap.py --list 可列出）
    python work\\live\\start_win.py --uid 12345     自己的内部 uid（一般不用给，会自动认）
    python work\\live\\start_win.py --pcap x.pcap   不抓包，只跟读一个别的工具正在写的经典 pcap（比如 dumpcap -P）
    python work\\live\\start_win.py --size 600x500 --pos 20,20 --alpha 70    置顶小窗的大小 / 位置 / 不透明度（30-100）
    python work\\live\\start_win.py --clear         小窗镂空：没有房间的地方全透明，房间和图标照常显示
    python work\\live\\start_win.py --diag          体检：地图不出来时跑，结果在 logs\\live\\diag.txt
    python work\\live\\start_win.py --no-top        不开置顶小窗，用默认浏览器打开
默认开一个原生置顶小窗：装了 pywebview 用 webwin.py（窗口里嵌地图页的精简版，和浏览器里一样的画面），
没装用 miniwin.py（自己画的简版；滚轮缩放，右键切换 跟随 / 整层）。
完整地图仍在浏览器里：http://127.0.0.1:8878 。游戏要设成「无边框窗口 / 窗口化」，独占全屏下任何窗口都盖不上去。
地图服务用普通权限跑，只有抓包那个小脚本要管理员。
"""
import argparse, ctypes, datetime, os, subprocess, sys, time, urllib.request, webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
PORT = 8878
APP_NAME = 'wuuuyou'

def need(mods=('numpy', 'PIL', 'zstandard')):
    miss = []
    for m in mods:
        try: __import__(m)
        except ImportError: miss.append(m)
    return miss

def up(port):
    try: urllib.request.urlopen('http://127.0.0.1:%d/state' % port, timeout=0.5).read(); return True
    except Exception: return False

def main():
    ap = argparse.ArgumentParser(description='%s Windows 启动器' % APP_NAME)
    ap.add_argument('--ip'); ap.add_argument('--uid', type=int); ap.add_argument('--pcap'); ap.add_argument('--port', type=int, default=PORT)
    ap.add_argument('--no-top', action='store_true'); ap.add_argument('--size', default='420x420'); ap.add_argument('--pos'); ap.add_argument('--alpha', type=int, default=100); ap.add_argument('--clear', action='store_true')
    ap.add_argument('--diag', action='store_true')
    a = ap.parse_args()
    if a.diag: return subprocess.call([sys.executable, os.path.join(HERE, 'diag.py')] + (['--pcap', a.pcap] if a.pcap else []), cwd=ROOT, env=dict(os.environ, PYTHONUTF8='1'))      # 体检：地图不出来时用
    if os.name != 'nt': print('这是 Windows 的启动器；Mac 用 work/live/start.sh'); return 2
    miss = need()
    if miss:
        print('缺依赖：%s\n先执行： "%s" -m pip install -r "%s"' % (' '.join(miss), sys.executable, os.path.join(ROOT, 'requirements-live.txt'))); return 2
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')      # Windows 默认 GBK：读 UTF-8 的 JSON / HTML 和打印特殊符号都会出错
    logd = os.path.join(ROOT, 'logs', 'live'); pcapd = os.path.join(ROOT, 'logs', 'pcap')
    os.makedirs(logd, exist_ok=True); os.makedirs(pcapd, exist_ok=True)
    pcap = a.pcap or os.path.join(pcapd, datetime.datetime.now().strftime('%Y-%m-%d_%H%M') + '.pcap')
    if not a.pcap:
        args = '"%s" --out "%s"' % (os.path.join(HERE, 'wincap.py'), pcap) + (' --ip %s' % a.ip if a.ip else '')
        # 只把抓包提权（会弹一次 UAC），单独一个窗口；cmd /k 让它出错时窗口不要一闪而过
        r = ctypes.windll.shell32.ShellExecuteW(None, 'runas', 'cmd.exe', '/k set PYTHONUTF8=1&& "%s" %s' % (sys.executable, args), ROOT, 1)
        if r <= 32: print('没拿到管理员权限（UAC 被取消？），抓包没启动'); return 3
        for _ in range(40):
            if os.path.exists(pcap): break
            time.sleep(0.25)
        else: print('抓包文件没出现，看弹出的那个窗口里的报错'); return 3
    cmd = [sys.executable, os.path.join(HERE, 'live_map_v2.py'), '--follow', pcap, '--port', str(a.port)] + (['--uid', str(a.uid)] if a.uid else [])
    log = open(os.path.join(logd, 'server.log'), 'w', encoding='utf-8')
    srv = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    url = 'http://127.0.0.1:%d' % a.port
    for _ in range(120):
        if up(a.port) or srv.poll() is not None: break
        time.sleep(0.5)
    if srv.poll() is not None: print('地图服务没起来，看 %s' % log.name); return 3
    print('%s 已启动：%s\n抓包文件：%s\n服务日志：%s\n按 Ctrl+C 全部停止' % (APP_NAME, url, pcap, log.name))
    top = None
    if not a.no_top:                                                # 置顶小窗，单独一个进程：它被关掉不影响抓包和服务
        geo = ['--url', url, '--size', a.size] + (['--pos', a.pos] if a.pos else [])
        # 先试内嵌地图页的小窗（和浏览器里一样的画面，要 pywebview）；不行再试自己画的简版（只要 Python 自带的 tkinter）
        for name, extra in (('webwin.py', ['--alpha', str(a.alpha)] + (['--clear'] if a.clear else [])), ('miniwin.py', ['--alpha', str(a.alpha)])):
            top = subprocess.Popen([sys.executable, os.path.join(HERE, name)] + geo + extra, cwd=ROOT, env=env)
            time.sleep(3.0)
            if top.poll() is None: print('置顶小窗：%s' % name); break
            top = None
        if top is None: print('两种小窗都没开起来（上面有原因），改用浏览器打开')
        elif name == 'miniwin.py': print('现在是简版小窗。想要和浏览器里一样的画面：\n  "%s" -m pip install pywebview' % sys.executable)
    if top is None: webbrowser.open(url)
    try:
        while srv.poll() is None: time.sleep(1)
    except KeyboardInterrupt: pass
    finally:
        if not a.pcap: open(pcap + '.stop', 'w').close()          # 让提权的抓包脚本自己退出
        if srv.poll() is None: srv.terminate()
        if top and top.poll() is None: top.terminate()
    print('已停止')
    return 0

if __name__ == '__main__':
    sys.exit(main())
