#!/bin/bash
# 抓手机全部流量（UDP+TCP），自动识别热点网桥
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="${1:-$ROOT/logs/udp.pcap}"
IFACE=$(ifconfig 2>/dev/null | awk '/^[a-z]/{iface=$1} /inet 192\.168\.2\.1 /{print iface}' | tr -d ':')
if [ -z "$IFACE" ]; then
  echo "!! 没找到热点网桥（inet 192.168.2.1）。请先打开 互联网共享，并确认手机已连上。"
  ifconfig | grep -E "^bridge|inet " | head -20
  exit 1
fi
echo "热点接口: $IFACE"
echo "抓包文件: $OUT"
echo "现在去手机上进一局，进图后再开始行动；打完/撤离回终端按 Ctrl-C"
sudo tcpdump -i "$IFACE" -n -s 0 -w "$OUT" 'not port 53 and not port 123'
echo "抓包结束，大小：$(ls -lh "$OUT" 2>/dev/null | awk '{print $5}')"
