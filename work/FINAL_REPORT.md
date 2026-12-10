# 《超自然行动组》蜀道入口 地图逆向 —— 最终报告

## 一、结论

1. **IL2CPP 元数据已解密**（并交叉验证）
   - 保护：条带式 XOR 0x66 —— 首 4 KiB 页 + 每 64 KiB 周期内 16 KiB 条带（`[k*0x10000+0x1000, k*0x10000+0x5000)`）
   - header word0/1 被覆写，解密后需恢复 `0xFAB11BAF / 31`
   - 结果：14,968 个类型 / 96 个 assembly 全部可读
   - 产物：`work/il2cpp/global-metadata.dec.dat`、`work/il2cpp/decrypt_meta.py`
   - 结论：AOT 里没有游戏逻辑（Assembly-CSharp 仅 7 个类型），逻辑在 HybridCLR 热更 DLL

2. **地图数据来源：服务端下发**（代码级坐实）
   - 客户端 `GJIPJDLMBIB` 从网络 Unmarshal，随后 `set_localPosition/localEulerAngles/localScale` 逐条实例化
   - TanGen 只是编辑器工具（`DunGenObjectInfo` 在运行期 0 调用方）
   - `fixRandomIndex` 与地图无关，是穿衣语音的 GM 参数
   - 网络：自定义可靠 UDP（`libjelib`），**无 TLS/无加密**，payload = protobuf，大包 zstd
   - 布局包：独立 RPC 连接里下发的 **ZIP 压缩 `GJIPJDLMBIB`**（`PK\x03\x04` → `info.bin`）

3. **可离线还原布局**（已实现）
   - 从抓包解出：24 区域 / 33 房间格 / 1102 实体 / 28 条门洞连接
   - 房间类型由 `UGC2PrefabConfig` 反查：DG_MainRoom / DG_Nuclear / DG_PassageA-D / DG_PlatformRoom / DG_Stash / DG_StoreroomB / DG_StartNode
   - 尺寸：1 格 = 12.35 m；用 `ui_img_Room_*` 贴图按坐标+朝向合成地图
   - 产物：`maps/shudao_full_map.png`、`maps/shudao_tiles_layout.png`、`maps/shudao_layout_server.json`

4. **宝箱点位**
   - 宝箱实体（精绝宝椁/古蜀金椁/精绝金椁）在布局里坐标是占位 `(100,100,100)`
   - 真实点位走 `MapItem` 推送（`ALGJAAOLALO{ConfigId, Pos, PosId}`），两次抓包都没抓到该时刻
   - 已观察到的样本：run1 地图界面截图 → 2 个宝箱（`maps/shudao_run1_clean.png`）

## 二、关键产物索引

| 产物 | 说明 |
|---|---|
| `work/il2cpp/` | 元数据解密、AOT 清单、类型表 |
| `work/native/` | native 层扫描（无地图生成器）、libjelib 协议/帧格式、无加密证据 |
| `work/dll/` | 热更 DLL 分析（协议 cmd、场景装配链路） |
| `work/scene/` | 服务端下发布局 → 客户端实例化的调用链证据 |
| `work/proto/` | protobuf schema（82 类型/551 字段）、decode.py、cmd 852 解码 |
| `work/capture/` | 抓包工具（capture.sh/decode_udp.py）、布局 info.bin、渲染脚本 |
| `maps/` | 最终地图、房间图鉴、run1 截图 |

## 三、复现流程

```bash
# 1) 解密元数据
.venv/bin/python work/il2cpp/decrypt_meta.py

# 2) 抓包（Mac 热点 + tcpdump）
./work/capture/capture.sh

# 3) 从 pcap 找布局 ZIP → info.bin
.venv/bin/python work/proto/scan_cmds.py logs/udp.pcap

# 4) 解码布局 + 渲染
.venv/bin/python work/proto/decode.py --type GJIPJDLMBIB work/capture/info.bin --json > work/capture/layout.json
#   渲染脚本见 work/capture/render_net_map.py（及本报告使用的贴图合成版）

# 5) 对局实体同步解码
.venv/bin/python work/proto/decode_match.py --frames work/capture/match_frames2
```

## 四、未完成 / 已知限制

- **宝箱精确点位**：需在“进图瞬间”抓包（布局 ZIP 后紧跟着 `MapItem` 推送），目前未捕获到
- 布局里 y 坐标恒为 -200（基础高度偏移），不影响平面图
- 强加密的 6 个元数据页（16 KiB stringLiteral 表 + 2 页）未解出，不影响类型解析
- 单局布局是服务端随机挑选的模板之一；要枚举全部模板需要多次抓包
