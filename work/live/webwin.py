#!/usr/bin/env python
"""置顶小窗（和浏览器页面一模一样的画面）：自己建一个原生窗口，里面嵌系统自带的网页控件显示地图页的精简版（?mini=1&single=1：只看自己所在的那一层，镜头跟着自己）。

    python work\\live\\webwin.py                              默认 460x420，右上角
    python work\\live\\webwin.py --size 600x500 --pos 20,20
    python work\\live\\webwin.py --alpha 70                    半透明（20-99）：整个小窗按 70% 不透明度显示，能透过它看到后面
    python work\\live\\webwin.py --clear                       镂空：没有房间的地方全透明（只在 Mac 上有效，Windows 上不做）
    python work\\live\\webwin.py --selftest 6                 开 6 秒后自己关，打印页面有没有加载出来
需要 pywebview（pip install pywebview；Windows 上用系统自带的 WebView2）。装不上时启动器会退回 miniwin.py（自己画的简版）。
窗口是本程序自己建的，置顶是建窗口时的属性，不去找别的程序的窗口。不注入游戏、不画进游戏画面、不做鼠标穿透。
"""
import argparse, os, sys, time

def main():
    ap = argparse.ArgumentParser(description='置顶小窗（内嵌地图页）')
    ap.add_argument('--url', default='http://127.0.0.1:8878'); ap.add_argument('--size', default='460x420'); ap.add_argument('--pos')
    ap.add_argument('--selftest', type=float, default=0); ap.add_argument('--alpha', type=int, default=100); ap.add_argument('--clear', action='store_true')
    a = ap.parse_args()
    try: import webview
    except ImportError as e: print('没装 pywebview（%s）' % e); return 2
    w, h = (int(v) for v in a.size.lower().split('x'))
    if a.pos: x, y = (int(v) for v in a.pos.split(','))
    else:
        try: x, y = webview.screens[0].width - w - 16, 16              # 默认贴主屏右上角
        except Exception: x = y = None
    glass = 20 <= a.alpha < 100; win_os = os.name == 'nt'; q = ''
    # 半透明的两条路：
    #   Windows：pywebview 的 transparent 在 Windows 上不透（实测 2026-12-14：小窗整片变白），所以不用它，
    #            改成窗口建好后设窗体自己的 Opacity（整个窗口统一半透明，鼠标照常点在小窗上）。镂空（--clear）在 Windows 上不做，见 README。
    #   其他系统：窗口背景透明 + 页面 ?glass= / ?clear=
    if win_os and a.clear: print('镂空（--clear）在 Windows 上不可用，改为普通显示' + ('（--alpha 仍然生效）' if glass else ''), flush=True)
    if not win_os: q = ('&glass=%d' % a.alpha if glass else '') + ('&clear=1' if a.clear else '')
    win = webview.create_window('wuuuyou', a.url.rstrip('/') + '/?mini=1&single=1' + q, width=w, height=h, x=x, y=y,
                                on_top=True, resizable=True, min_size=(220, 180), background_color='#2b303b', transparent=bool(q))
    def opacity():                                                      # 只在 Windows 上用：窗体显示出来之后，在界面线程里设 Opacity
        try:
            from System import Action
            form = win.native; v = a.alpha / 100.0
            form.Invoke(Action(lambda: setattr(form, 'Opacity', v)))
            print('半透明：不透明度 %d%%' % a.alpha, flush=True)
        except Exception as e: print('半透明没设上（小窗照常不透明）：%r' % e, flush=True)
    if win_os and glass: win.events.shown += opacity
    def selftest():
        time.sleep(a.selftest)
        try: r = win.evaluate_js("JSON.stringify([document.title, document.documentElement.className, !!document.getElementById('cv'), innerWidth, innerHeight, document.getElementById('conn').style.display])")
        except Exception as e: r = '取不到页面状态 %r' % e
        print('自测 置顶 %s  页面 %s' % (win.on_top, r), flush=True); win.destroy()
    try: webview.start(selftest if a.selftest else None)
    except Exception as e: print('小窗开不起来：%r' % e); return 3
    return 0

if __name__ == '__main__':
    sys.exit(main())
