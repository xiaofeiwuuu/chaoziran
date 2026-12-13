#!/usr/bin/env python3
"""Stream logcat to file with reconnect + keyword extraction."""
import subprocess, time, os, re, sys

import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)))).replace('\\', '/')
ADB = (_os.environ.get('ADB') or _sh.which('adb') or _os.path.expanduser('~/Library/Android/sdk/platform-tools/adb'))
OUT = _ROOT + "/logs/logcat.txt"
INT = _ROOT + "/logs/interesting.txt"
KW = re.compile(r"(seed|dunge|dungen|room|map|chest|box|蜀道|ShuDao|Generate|layout|tile)", re.I)

def log(msg):
    with open(OUT, "a") as f:
        f.write(msg + "\n")

while True:
    try:
        if subprocess.run([ADB, "shell", "echo", "ok"], capture_output=True, timeout=15).returncode != 0:
            time.sleep(2); continue
        log("=== connect %s ===" % time.strftime("%F %T"))
        t = time.strftime("%m-%d %H:%M:%S.000")
        p = subprocess.Popen([ADB, "logcat", "-v", "threadtime", "-T", t],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=1, text=True, errors="replace")
        with open(OUT, "a") as fo, open(INT, "a") as fi:
            for line in p.stdout:
                fo.write(line)
                if KW.search(line):
                    fi.write(line)
            fo.flush(); fi.flush()
        p.wait()
        log("=== disconnect %s ===" % time.strftime("%F %T"))
    except Exception as e:
        log("=== error %s ===" % e)
    time.sleep(2)
