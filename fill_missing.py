#!/usr/bin/env python3
"""Fill in files missing/incomplete vs manifest, by pulling whole dirs into temp and placing them."""
import os, sys, shutil, subprocess, tempfile, time, collections

import os as _os, shutil as _sh
_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)))).replace('\\', '/')
ADB = (_os.environ.get('ADB') or _sh.which('adb') or _os.path.expanduser('~/Library/Android/sdk/platform-tools/adb'))
DEV = "/sdcard/Android/data/com.pi.czrxdfirst/files"
ROOT = _ROOT + "/game-data/files"
MAN = _ROOT + "/manifest_files.txt"
LOG = open(_ROOT + "/fill.log", "a", buffering=1)


def log(*a):
    m = "[%s] %s" % (time.strftime("%H:%M:%S"), " ".join(map(str, a)))
    print(m, flush=True)
    LOG.write(m + "\n")


def adb_ok():
    try:
        return subprocess.run([ADB, "shell", "echo", "ok"], capture_output=True, timeout=20).returncode == 0
    except Exception:
        return False


def wait_dev(t=60):
    for _ in range(t):
        if adb_ok():
            return True
        time.sleep(2)
    return False


def pull_dir(d, tries=25):
    for i in range(tries):
        if not wait_dev(20):
            continue
        tmp = tempfile.mkdtemp(prefix="fill_")
        r = subprocess.run([ADB, "pull", "-a", DEV + "/" + d, tmp + "/"], capture_output=True, text=True)
        if r.returncode == 0:
            # place files
            moved = 0
            for dp, _, fns in os.walk(tmp):
                for fn in fns:
                    dst = os.path.join(ROOT, d, fn)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    try:
                        shutil.move(os.path.join(dp, fn), dst)
                        moved += 1
                    except Exception as e:
                        log("  move fail", fn, e)
            shutil.rmtree(tmp, ignore_errors=True)
            return moved
        shutil.rmtree(tmp, ignore_errors=True)
        log("  retry %d %s: %s" % (i + 1, d, (r.stderr or "").strip()[:100]))
        time.sleep(3)
    return -1


def pull_files(d, names, tries=25):
    """pull specific files of dir d, in batches"""
    B = 250
    ok = 0
    for i in range(0, len(names), B):
        batch = names[i:i + B]
        srcs = [DEV + "/" + d + "/" + n for n in batch]
        done = False
        for t in range(tries):
            if not wait_dev(20):
                continue
            tmp = tempfile.mkdtemp(prefix="fill_")
            r = subprocess.run([ADB, "pull", "-a"] + srcs + [tmp + "/"], capture_output=True, text=True)
            if r.returncode == 0:
                for dp, _, fns in os.walk(tmp):
                    for fn in fns:
                        dst = os.path.join(ROOT, d, fn)
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        try:
                            shutil.move(os.path.join(dp, fn), dst)
                            ok += 1
                        except Exception as e:
                            log("  move fail", fn, e)
                shutil.rmtree(tmp, ignore_errors=True)
                done = True
                break
            shutil.rmtree(tmp, ignore_errors=True)
            log("  retry %d batch %d/%d: %s" % (t + 1, i // B + 1, (len(names) + B - 1) // B, (r.stderr or "").strip()[:80]))
            time.sleep(3)
        if not done:
            log("  BATCH FAILED", d, i)
    return ok


def main():
    man = {}
    for line in open(MAN, errors="replace"):
        line = line.rstrip("\n")
        if not line.strip():
            continue
        s, _, p = line.partition(" ")
        man[p.strip()] = int(s)
    bad = []
    for p, s in man.items():
        fp = os.path.join(ROOT, p)
        if not os.path.exists(fp) or os.path.getsize(fp) != s:
            bad.append(p)
    log("bad files:", len(bad))
    bydir = collections.defaultdict(list)
    for p in bad:
        bydir[os.path.dirname(p)].append(p)
    for d in sorted(bydir, key=lambda x: -len(bydir[x])):
        log("dir %s (%d)" % (d, len(bydir[d])))
        if len(bydir[d]) > 0 and (d == "bundles" or len(bydir[d]) > 60):
            n = pull_files(d, [os.path.basename(p) for p in bydir[d]])
        else:
            n = pull_dir(d)
        if n < 0:
            log("  DIR FAILED")
    # final check
    bad = [p for p, s in man.items() if (not os.path.exists(os.path.join(ROOT, p))) or os.path.getsize(os.path.join(ROOT, p)) != s]
    log("remaining bad:", len(bad))
    for p in bad[:40]:
        log("  ", p)


if __name__ == "__main__":
    main()
