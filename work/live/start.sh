#!/bin/bash
# 一键启动实时地图（Mac）：找热点接口 → 起抓包 → 起地图服务 → 打开浏览器。再点一次 = 问“打开页面 / 停止”。
#   work/live/start.sh            启动（已在运行则弹出 打开 / 停止）
#   work/live/start.sh --stop     停止抓包和服务
#   work/live/start.sh --status   只打印状态，不弹窗、不启动
#   work/live/start.sh --install  生成可双击的 “实时地图.app”（放在项目根，可拖进程序坞）
# 抓包直接写进 logs/pcap/<日期_时刻>.pcap（历史对局自动留档；tcpdump -Z 降权，文件归自己，停止不需要密码）。
# 启动抓包那一下需要管理员密码（系统弹窗）。
UID_GAME=27042035
PORT=8878
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PY="$ROOT/.venv/bin/python"
LOGD="$ROOT/logs/live"; mkdir -p "$LOGD" "$ROOT/logs/pcap"
RUN="$LOGD/start.run"            # 记着这次启动的 pcap 路径
URL="http://127.0.0.1:$PORT"

say()  { echo "$*"; }
dlg()  { [ -n "$NO_GUI" ] && { echo "[提示] $1"; return; }; osascript -e "display dialog \"$1\" with title \"实时地图\" buttons {\"好\"} default button 1" >/dev/null 2>&1; }
srv_pid() { pgrep -f "live_map_v2.py --follow .* --port $PORT" | head -1; }
cap_pid() { pgrep -x tcpdump | head -1; }
cap_file() { ps -axo command | grep '[t]cpdump ' | grep -v '^sudo' | sed -n 's/.* -w \([^ ]*\).*/\1/p' | head -1; }
iface() {                        # 热点接口：成员是 apN 的那个 bridge（互联网共享），且 active
  for i in $(ifconfig -l | tr ' ' '\n' | grep '^bridge'); do
    c="$(ifconfig "$i" 2>/dev/null)"
    echo "$c" | grep -q 'member: ap' && echo "$c" | grep -q 'status: active' && { echo "$i"; return; }
  done
}

stop() {
  p=$(srv_pid); [ -n "$p" ] && kill "$p" 2>/dev/null
  for p in $(pgrep -x tcpdump); do kill "$p" 2>/dev/null; done
  sleep 1
  if [ -n "$(cap_pid)" ]; then   # 用 sudo 手动起的抓包（root 进程）自己杀不掉
    [ -n "$NO_GUI" ] && say "抓包进程属于 root，停不掉：sudo pkill tcpdump" || \
      osascript -e 'do shell script "pkill -x tcpdump" with administrator privileges' >/dev/null 2>&1
  fi
  rm -f "$RUN"; say "已停止"
}

case "$1" in
  --stop) stop; exit 0 ;;
  --status)
    say "热点接口: $(iface || true)"; say "抓包: pid=$(cap_pid) 文件=$(cap_file)"; say "服务: pid=$(srv_pid) $URL"; exit 0 ;;
  --install)
    APP="$ROOT/实时地图.app"; rm -rf "$APP"
    osacompile -o "$APP" -e "do shell script \"'$ROOT/work/live/start.sh' >> '$LOGD/start.log' 2>&1 &\"" && say "已生成 ${APP} （双击启动；可拖到程序坞）"
    exit 0 ;;
esac

# ---- 已经在跑：打开页面 / 停止
if [ -n "$(srv_pid)" ]; then
  if [ -n "$NO_GUI" ]; then say "已在运行 $URL"; exit 0; fi
  r=$(osascript -e 'button returned of (display dialog "实时地图正在运行。" with title "实时地图" buttons {"停止", "打开页面"} default button 2)' 2>/dev/null)
  [ "$r" = "停止" ] && stop || open "$URL"
  exit 0
fi

# ---- 抓包：已有 tcpdump 在写文件就直接跟它；否则新起一个
PCAP="$(cap_file)"
if [ -z "$PCAP" ]; then
  IF="$(iface)"
  if [ -z "$IF" ]; then dlg "没找到热点接口。先在 系统设置 → 通用 → 共享 里打开“互联网共享”，手机连上这台 Mac 的热点，再点一次。"; exit 2; fi
  PCAP="$ROOT/logs/pcap/$(date +%Y-%m-%d_%H%M).pcap"
  CMD="/usr/sbin/tcpdump -i $IF -U -Z $(id -un) -w '$PCAP' 'udp or tcp' > '$LOGD/tcpdump.log' 2>&1 &"
  if [ -n "$NO_GUI" ]; then say "需要管理员权限起抓包：sudo sh -c \"$CMD\""; exit 3; fi
  osascript -e "do shell script \"$CMD\" with prompt \"实时地图需要管理员权限来抓取手机热点（$IF）的流量。\" with administrator privileges" >/dev/null 2>&1 \
    || { dlg "没有拿到管理员权限，抓包没起来。"; exit 3; }
  for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$PCAP" ] && break; sleep 0.5; done
  [ -e "$PCAP" ] || { dlg "抓包没起来，看 $LOGD/tcpdump.log"; exit 3; }
fi
echo "$PCAP" > "$RUN"

# ---- 地图服务
cd "$ROOT" || exit 1
nohup "$PY" work/live/live_map_v2.py --follow "$PCAP" --uid $UID_GAME --port $PORT > "$LOGD/server.log" 2>&1 &
for _ in $(seq 1 60); do curl -s -o /dev/null "$URL/state" && break; sleep 0.5; done
if curl -s -o /dev/null "$URL/state"; then say "已启动 $URL  抓包 $PCAP"; [ -n "$NO_GUI" ] || open "$URL"
else dlg "地图服务没起来，看 $LOGD/server.log"; exit 4; fi
