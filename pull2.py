#!/usr/bin/env python3
"""Pull com.pi.czrxdfirst external data to local mirror, chunked + resilient."""
import os, subprocess, sys, time, collections

import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)))).replace('\\', '/')
ADB = (_os.environ.get('ADB') or _sh.which('adb') or _os.path.expanduser('~/Library/Android/sdk/platform-tools/adb'))
DEV = "/sdcard/Android/data/com.pi.czrxdfirst/files"
ROOT = _ROOT + "/game-data/files"
MAN = _ROOT + "/manifest_files.txt"
CHUNK = 120 * 1024 * 1024
LOG = open(_ROOT + "/pull2.log", "a", buffering=1)


def log(*a):
    msg = "[%s] %s" % (time.strftime("%H:%M:%S"), " ".join(str(x) for x in a))
    print(msg, flush=True)
    LOG.write(msg + "\n")


def adb_ok():
    try:
        return subprocess.run([ADB, "shell", "echo", "ok"], capture_output=True, timeout=20).returncode == 0
    except Exception:
        return False


def wait_dev(tries=60):
    for i in range(tries):
        if adb_ok():
            return True
        time.sleep(2)
    return False


def pull(srcs, dst, tries=40):
    """srcs: list of remote paths, dst: local dir"""
    os.makedirs(dst, exist_ok=True)
    for t in range(1, tries + 1):
        if not wait_dev(20):
            continue
        r = subprocess.run([ADB, "pull", "-a"] + srcs + [dst], capture_output=True, text=True)
        if r.returncode == 0:
            return True
        log("  retry %d (rc=%d): %s" % (t, r.returncode, (r.stderr or "").strip()[:160]))
        time.sleep(2)
    return False


def size_of(rel):
    p = os.path.join(ROOT, rel)
    try:
        return os.path.getsize(p)
    except OSError:
        return -1


def main():
    rows = []
    with open(MAN, "r", errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.strip():
                continue
            s, _, p = line.partition(" ")
            p = p.strip()
            if not p:
                continue
            rows.append((int(s), p))

    todo = [(s, p) for s, p in rows if size_of(p) != s]
    log("manifest %d files, need %d" % (len(rows), len(todo)))
    bydir = collections.defaultdict(list)
    for s, p in todo:
        bydir[os.path.dirname(p)].append((s, p))
    order = sorted(bydir.items(), key=lambda kv: -sum(x[0] for x in kv[1]))

    for d, files in order:
        total = sum(x[0] for x in files)
        dst = os.path.join(ROOT, d)
        if total <= CHUNK * 1.5 and d != "bundles":
            log("dir %s (%.1f MB, %d files)" % (d, total / 1e6, len(files)))
            ok = pull([DEV + "/" + d], dst)
            if not ok:
                log("  DIR FAILED, will do files")
            else:
                continue
        # chunked file pull
        chunk, acc = [], 0
        def flush(chunk):
            if not chunk:
                return
            ok = pull([DEV + "/" + p for s, p in chunk], dst)
            log("  chunk %.0f MB %d files -> %s" % (sum(x[0] for x in chunk) / 1e6, len(chunk), "ok" if ok else "FAIL"))
        for s, p in files:
            if acc + s > CHUNK:
                flush(chunk)
                chunk, acc = [], 0
            chunk.append((s, p))
            acc += s
        flush(chunk)

    # reconcile
    log("reconcile pass")
    missing = [(s, p) for s, p in rows if size_of(p) != s]
    log("still missing/mismatch: %d" % len(missing))
    for s, p in missing:
        dst = os.path.join(ROOT, os.path.dirname(p))
        ok = pull([DEV + "/" + p], dst, tries=10)
        log("  fix %s (%d) %s" % (p, s, "ok" if ok else "FAIL"))
    missing = [(s, p) for s, p in rows if size_of(p) != s]
    log("FINAL missing: %d" % len(missing))
    for s, p in missing[:50]:
        log("  MISS %s expected %d got %d" % (p, s, size_of(p)))


if __name__ == "__main__":
    main()
