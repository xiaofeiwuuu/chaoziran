#!/bin/bash
export PATH=$PATH:${ANDROID_PLATFORM_TOOLS:-$HOME/Library/Android/sdk/platform-tools}
ROOT="$(cd "$(dirname "$0")" && pwd)"
OUT=$ROOT/logs/shots
mkdir -p "$OUT"
while true; do
  TS=$(date +%H%M%S)
  TMP="$OUT/.tmp.png"
  if adb shell echo ok >/dev/null 2>&1; then
    if adb exec-out screencap -p > "$TMP" 2>/dev/null && [ -s "$TMP" ]; then
      mv "$TMP" "$OUT/shot_$TS.png"
    else
      rm -f "$TMP"
    fi
  fi
  sleep 3
done
