# 抓包方案（无 root、无代理、无需证书）

## 为什么可以明文抓

native 侧分析结论（详见 `work/native/REPORT.md`）：

- 对局流量走 `libjelib.so` 的 **自定义可靠 UDP**（`JeUdpClient`：seq/ack/重传/RTO/冗余），**不是 TCP/WebSocket/TLS**；
- 全链路**没有任何加密**：无 AES/XXEA/RC4/XOR，47 个 so 里没有 SSL/mbedtls/OpenSSL 依赖；
- payload 就是 **protobuf**（cmdmsg），大包可选 **zstd** 压缩（帧 flag bit7）；
- 帧格式：`byte0` 加法校验和、`byte1` 包类型/flags（低 4 位类型、bit4=ACK、bit7=zstd）、`u16 seq`、`u32 时间`、`u16 ackSeq`，inbound payload 从 0x0a 起、outbound 从 0x12 起（静态推断，解码器会自动找最佳偏移）。

⇒ 只要能看到 UDP 包，就能直接解出 protobuf 明文，**不需要密钥、不需要装证书、不需要 root 手机**。

## 一次性设置（约 5 分钟）

1. **Mac 开热点**：系统设置 → 通用 → 共享 → 互联网共享
   - 共享来源选 `AX88179A`（en5，当前默认出口）
   - 共享到 `Wi-Fi`，设置一个密码，打开共享
2. **手机连这个热点**（Wi-Fi 选 Mac 的热点名）
3. 终端里运行（会提示输入 Mac 密码）：
   ```bash
   cd /Users/xiaofeiwu/Documents/my-test/game
   ./work/capture/capture.sh
   ```
4. 手机进一局蜀道入口，正常玩（进图、走一圈、开宝箱）
5. 回到终端按 `Ctrl-C` 结束

## 解码

```bash
.venv/bin/python work/capture/decode_udp.py logs/udp.pcap work/capture/decoded.txt
```

会输出：UDP 流列表 + 每个包的帧头 + protobuf 字段（自动尝试 0x00–0x1f 各偏移，选最像 protobuf 的那个）。

## 已经准备好的工具

- `work/capture/capture.sh` —— 抓包
- `work/capture/decode_udp.py` —— pcap → UDP 流 → 去帧头 → protobuf 字段（含 zstd 支持待接入）
- 自测：`test.pcap` / `test_decoded.txt`（合成包，验证解析链路 OK）
