#!/bin/bash
# 一键启动实时地图（Mac）：找热点接口 → 起抓包 → 起地图服务 → 打开浏览器。再点一次 = 问“打开页面 / 停止”。
#   work/live/start.sh            启动（已在运行则弹出 打开 / 停止）
#   work/live/start.sh --stop     停止抓包和服务
#   work/live/start.sh --restart  只重启地图服务（更新代码后用；抓包不动，不要密码）
#   work/live/start.sh --status   只打印状态，不弹窗、不启动
#   work/live/start.sh --install  生成可双击的 “实时地图.app”（放在项目根，可拖进程序坞）
# 抓包直接写进 logs/pcap/<日期_时刻>.pcap（历史对局自动留档；tcpdump -Z 降权，文件归自己，停止不需要密码）。
# 管理员密码只在第一次启动时输一次：那一次会装一条免密规则（/etc/sudoers.d/livemap-tcpdump），只放行
# /usr/local/sbin/livemap-tcpdump 这一个 root 所有的小脚本（参数写死：只能往本项目 logs/pcap/ 里抓 udp/tcp，抓包进程降权成自己）。
#   work/live/start.sh --forget   撤销免密规则（要输一次密码）
PORT=8878
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PY="$ROOT/.venv/bin/python"
LOGD="$ROOT/logs/live"; mkdir -p "$LOGD" "$ROOT/logs/pcap"
RUN="$LOGD/start.run"            # 记着这次启动的 pcap 路径
URL="http://127.0.0.1:$PORT"
WRAP=/usr/local/sbin/livemap-tcpdump
RULE=/etc/sudoers.d/livemap-tcpdump
PCAPD="$ROOT/logs/pcap"
wrap_ok() { [ "$(sudo -n "$WRAP" --check 2>/dev/null)" = "$PCAPD" ]; }      # 免密规则在、而且指向的就是现在这个项目目录
wrap_files() {                   # 在临时目录里备好两个文件，交给 root 去装
  T="$(mktemp -d)"; ME="$(id -un)"
  cat > "$T/wrap" <<EOF_W
#!/bin/sh
# 实时地图的抓包入口（由 work/live/start.sh 安装）。sudoers 只免密放行这个文件；参数只有 接口名 + 文件名，其余写死。
[ "\$1" = --check ] && { echo "$PCAPD"; exit 0; }
case "\$1" in ''|*[!a-z0-9]*) echo "接口名不对" >&2; exit 2 ;; esac
case "\$2" in ''|.*|*[!A-Za-z0-9_.-]*) echo "文件名不对" >&2; exit 2 ;; esac
exec /usr/sbin/tcpdump -i "\$1" -U -Z $ME -w "$PCAPD/\$2" 'udp or tcp'
EOF_W
  echo "$ME ALL=(root) NOPASSWD: $WRAP" > "$T/rule"
  echo "$T"
}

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
  # 抓包进程是降权成自己的（-Z），自己就能杀。TERM 经常不生效（tcpdump 等下一个包才检查退出标志；12-11 那个进程挨了十几次 TERM 都没退，
  # 于是每次停止都落到下面“要管理员密码”的分支）：TERM 等 2 秒 → 还在就 KILL（-U 逐包落盘，硬杀不丢已写的包）
  for p in $(pgrep -x tcpdump); do kill "$p" 2>/dev/null; done
  for _ in 1 2 3 4; do [ -z "$(cap_pid)" ] && break; sleep 0.5; done
  for p in $(pgrep -x tcpdump); do kill -9 "$p" 2>/dev/null; done
  [ -n "$(cap_pid)" ] && sleep 0.5
  if [ -n "$(cap_pid)" ]; then   # 用 sudo 手动起的抓包（root 进程）自己杀不掉
    [ -n "$NO_GUI" ] && say "抓包进程属于 root，停不掉：sudo pkill tcpdump" || \
      osascript -e 'do shell script "pkill -x tcpdump" with administrator privileges' >/dev/null 2>&1
  fi
  rm -f "$RUN"; say "已停止"
}

restart_srv() {                  # 只重启地图服务（改了代码之后用）；抓包不动，所以不需要密码
  f="$(cap_file)"; [ -z "$f" ] && { say "抓包没在跑，直接启动：$0"; return 1; }
  p=$(srv_pid); [ -n "$p" ] && kill "$p" 2>/dev/null; sleep 1
  cd "$ROOT" || return 1
  nohup "$PY" work/live/live_map_v2.py --follow "$f" --port $PORT > "$LOGD/server.log" 2>&1 &
  for _ in $(seq 1 60); do curl -s -o /dev/null "$URL/state" && break; sleep 0.5; done
  curl -s -o /dev/null "$URL/state" && say "已重启服务 $URL（抓包没动：$f）" || { say "服务没起来，看 $LOGD/server.log"; return 1; }
}
case "$1" in
  --stop) stop; exit 0 ;;
  --restart) restart_srv; exit $? ;;
  --status)
    say "热点接口: $(iface || true)"; say "抓包: pid=$(cap_pid) 文件=$(cap_file)"; say "服务: pid=$(srv_pid) $URL"; exit 0 ;;
  --forget)
    osascript -e "do shell script \"rm -f $RULE $WRAP\" with prompt \"撤销实时地图的免密抓包规则。\" with administrator privileges" >/dev/null 2>&1 && say "已撤销" || say "没有撤销（没拿到管理员权限）"
    exit 0 ;;
  --install)
    APP="$ROOT/实时地图.app"; rm -rf "$APP"
    osacompile -o "$APP" -e "do shell script \"'$ROOT/work/live/start.sh' >> '$LOGD/start.log' 2>&1 &\"" && say "已生成 ${APP} （双击启动；可拖到程序坞）"
    exit 0 ;;
esac

# ---- 已经在跑：打开页面 / 停止
if [ -n "$(srv_pid)" ]; then
  if [ -n "$NO_GUI" ]; then say "已在运行 $URL"; exit 0; fi
  r=$(osascript -e 'button returned of (display dialog "实时地图正在运行。" with title "实时地图" buttons {"停止", "重启服务", "打开页面"} default button 3)' 2>/dev/null)
  case "$r" in 停止) stop ;; 重启服务) restart_srv && open "$URL" ;; *) open "$URL" ;; esac
  exit 0
fi

# ---- 抓包：已有 tcpdump 在写文件就直接跟它；否则新起一个
PCAP="$(cap_file)"
if [ -z "$PCAP" ]; then
  IF="$(iface)"
  if [ -z "$IF" ]; then dlg "没找到热点接口。先在 系统设置 → 通用 → 共享 里打开“互联网共享”，手机连上这台 Mac 的热点，再点一次。"; exit 2; fi
  PCAP="$ROOT/logs/pcap/$(date +%Y-%m-%d_%H%M).pcap"
  if wrap_ok; then               # 已经装过免密规则：不弹密码
    rm -f "$LOGD/tcpdump.log"      # 第一次启动时这个文件是 root 建的，自己写不进去（重定向失败 = 抓包根本没起）；目录是自己的，删得掉
    sudo -n "$WRAP" "$IF" "$(basename "$PCAP")" > "$LOGD/tcpdump.log" 2>&1 &
  else                           # 第一次（或项目搬了家）：输一次密码，装规则 + 起抓包
    CMD="/usr/sbin/tcpdump -i $IF -U -Z $(id -un) -w '$PCAP' 'udp or tcp' > '$LOGD/tcpdump.log' 2>&1 &"
    if [ -n "$NO_GUI" ]; then say "需要管理员权限起抓包：sudo sh -c \"$CMD\""; exit 3; fi
    T="$(wrap_files)"
    SETUP="mkdir -p /usr/local/sbin && install -o root -g wheel -m 755 '$T/wrap' $WRAP && /usr/sbin/visudo -cf '$T/rule' >/dev/null && install -o root -g wheel -m 440 '$T/rule' $RULE"
    osascript -e "do shell script \"($SETUP) ; $CMD\" with prompt \"实时地图需要管理员权限来抓取手机热点（$IF）的流量。只需要输这一次，以后启动不再询问。\" with administrator privileges" >/dev/null 2>&1 \
      || { rm -rf "$T"; dlg "没有拿到管理员权限，抓包没起来。"; exit 3; }
    rm -rf "$T"
  fi
  for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$PCAP" ] && break; sleep 0.5; done
  [ -e "$PCAP" ] || { dlg "抓包没起来，看 $LOGD/tcpdump.log"; exit 3; }
fi
echo "$PCAP" > "$RUN"

# ---- 地图服务
cd "$ROOT" || exit 1
nohup "$PY" work/live/live_map_v2.py --follow "$PCAP" --port $PORT > "$LOGD/server.log" 2>&1 &
for _ in $(seq 1 60); do curl -s -o /dev/null "$URL/state" && break; sleep 0.5; done
if curl -s -o /dev/null "$URL/state"; then say "已启动 $URL  抓包 $PCAP"; [ -n "$NO_GUI" ] || open "$URL"
else dlg "地图服务没起来，看 $LOGD/server.log"; exit 4; fi
