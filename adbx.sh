#!/bin/bash
# adbx.sh - run adb command with reconnect retries
export PATH=$PATH:${ANDROID_PLATFORM_TOOLS:-$HOME/Library/Android/sdk/platform-tools}
tries=${ADBX_TRIES:-30}
for i in $(seq 1 "$tries"); do
  if adb shell echo ok >/dev/null 2>&1; then
    adb "$@"
    rc=$?
    [ $rc -eq 0 ] && exit 0
  fi
  sleep 3
done
echo "adbx: gave up after $tries tries" >&2
exit 1
