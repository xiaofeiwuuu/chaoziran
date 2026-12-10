#!/bin/bash
# pull_game.sh - pull the whole 超自然行动组 (com.pi.czrxdfirst) external data dir with retries
set -u
export PATH=$PATH:/Users/xiaofeiwu/Library/Android/sdk/platform-tools
DEV=/sdcard/Android/data/com.pi.czrxdfirst/files
BASE=/Users/xiaofeiwu/Documents/my-test/game/game-data/files
LOG=/Users/xiaofeiwu/Documents/my-test/game/pull.log
mkdir -p "$BASE"

log(){ echo "[$(date +%H:%M:%S)] $*" >> "$LOG"; }

adbs(){  # adb shell with retry
  local i
  for i in $(seq 1 40); do
    if adb shell "$@" 2>/dev/null; then return 0; fi
    sleep 3
  done
  return 1
}

pull(){ # pull <remote> <localdir>
  local i
  for i in $(seq 1 40); do
    if adb pull -a "$1" "$2" 2>>"$LOG"; then return 0; fi
    log "retry $i: $1"
    sleep 4
  done
  log "FAILED: $1"
  return 1
}

log "=== start ==="
# manifest of every file with size (relative path)
adbs "cd $DEV && find . -type f -printf '%s %P\n'" > /Users/xiaofeiwu/Documents/my-test/game/manifest_files.txt
log "manifest lines: $(wc -l < /Users/xiaofeiwu/Documents/my-test/game/manifest_files.txt)"

# small top-level files + small dirs
for f in APK_Version Unity_Version; do pull "$DEV/$f" "$BASE/"; done
for d in DecodedBanks Download Movies MsgCatch Record fastbot tencent bundles_temp; do
  log "dir $d"
  pull "$DEV/$d" "$BASE/"
done

# bundles: bank first, then each data entry one by one
log "bank"
pull "$DEV/bundles/bank" "$BASE/bundles/"
pull "$DEV/bundles/assetsversion.json" "$BASE/bundles/"

adbs "ls $DEV/bundles/data" > /Users/xiaofeiwu/Documents/my-test/game/data_entries.txt
log "data entries: $(wc -l < /Users/xiaofeiwu/Documents/my-test/game/data_entries.txt)"
while read -r e; do
  [ -z "$e" ] && continue
  log "data/$e"
  pull "$DEV/bundles/data/$e" "$BASE/bundles/data/"
done < /Users/xiaofeiwu/Documents/my-test/game/data_entries.txt

# root-level leftovers of files/ (e.g. Download children already covered)
log "=== pull done ==="

# il2cpp
pull "$DEV/il2cpp" "$BASE/"
log "=== all done ==="
