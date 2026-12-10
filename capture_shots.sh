#!/bin/bash
export PATH=$PATH:/Users/xiaofeiwu/Library/Android/sdk/platform-tools
OUT=/Users/xiaofeiwu/Documents/my-test/game/logs/shots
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
