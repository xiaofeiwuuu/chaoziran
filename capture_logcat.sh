#!/bin/bash
# capture_logcat.sh - keep a logcat stream alive across USB drops
export PATH=$PATH:${ANDROID_PLATFORM_TOOLS:-$HOME/Library/Android/sdk/platform-tools}
ROOT="$(cd "$(dirname "$0")" && pwd)"
OUT="${1:-$ROOT/logs/logcat.txt}"
mkdir -p "$(dirname "$OUT")"
while true; do
  if adb shell echo ok >/dev/null 2>&1; then
    T=$(date '+%m-%d %H:%M:%S.000')
    echo "=== [capture] connect $(date '+%F %T') ===" >> "$OUT"
    adb logcat -v threadtime -T "$T" 2>>"$OUT"
    echo "=== [capture] disconnect $(date '+%F %T') ===" >> "$OUT"
  fi
  sleep 2
done
