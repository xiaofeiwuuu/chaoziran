#!/usr/bin/env python3
"""Fix one-level-deep nesting created by adb pull destination handling."""
import os, shutil, sys

ROOT = "/Users/xiaofeiwu/Documents/my-test/game/game-data/files"


def fix():
    changed = 0
    for _ in range(10):
        found = 0
        for dp, dns, fns in os.walk(ROOT, topdown=False):
            if len(dns) != 1 or fns:
                continue
            child = os.path.join(dp, dns[0])
            if os.path.basename(child) != os.path.basename(dp):
                continue
            for name in os.listdir(child):
                src = os.path.join(child, name)
                dst = os.path.join(dp, name)
                if os.path.exists(dst):
                    if os.path.isdir(dst) and os.path.isdir(src):
                        for n2 in os.listdir(src):
                            s2, d2 = os.path.join(src, n2), os.path.join(dst, n2)
                            if not os.path.exists(d2):
                                shutil.move(s2, d2)
                    continue
                shutil.move(src, dst)
            try:
                os.rmdir(child)
            except OSError:
                pass
            found += 1
        changed += found
        if not found:
            break
    print("moves", changed)


if __name__ == "__main__":
    fix()
