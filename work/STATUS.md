> **注意（2026-12-10）**：这是中途的进度快照，“还差一次对局抓包”早已完成。现状见 `work/FINAL_REPORT.md` 与 `work/live/README_v2.md`。

# 进度与结论（截至本轮）

## 已完成

1. **IL2CPP 元数据解密**（已交叉验证）
   - 条带式 XOR 0x66：首 4KiB 页 + 每 64KiB 周期内 16KiB 条带；header word0/1 恢复为 FAB11BAF/31
   - 产物：`work/il2cpp/global-metadata.dec.dat`（14,968 类型 / 96 images 全可读）
   - AOT 结论：游戏逻辑不在 AOT，全在 HybridCLR 热更 DLL

2. **地图数据来源（代码级坐实）**
   - 服务端下发 `GJIPJDLMBIB`（区域列表 tag33、实体列表 tag15）+ `MapItem` 推送（宝箱/道具坐标）
   - 客户端只做 `set_localPosition/localEulerAngles/localScale` 实例化；DunGen 仅编辑器工具
   - `fixRandomIndex` 与地图无关（穿衣语音 GM 参数）

3. **协议与线格式**
   - 自定义可靠 UDP（`libjelib`），**无 TLS/无加密**，payload = protobuf，大包 zstd
   - schema 反推完成：79 类型 / 539 字段，关键 tag 全部钉死（见 `work/proto/schema.json`）
   - 解码器 `work/proto/decode.py`（自测 8/8）、出图器 `work/capture/render_net_map.py`

4. **实机抓包（两次）**
   - 第一份 16MB/222s：只有大厅、语音、QUIC；`139.196.234.11:6182` 上解出 190 个 zstd 帧，全是语音/列表消息（`Dialogue-1.ogg`、`file.preternatural.cn/voice/...`），**没有** `GJIPJDLMBIB`
   - 语音大流量走 `112.19.163.184:2977`（高熵，非游戏协议）
   - 结论：抓包窗口内**没有进入对局**，或进图发生在抓包开始之前

## 还差什么

**一次覆盖“匹配→进图→在地图里”的抓包**。要求：
1. 先跑 `./work/capture/capture.sh`（会提示 Mac 密码），确认显示 `热点接口: bridge102`
2. **再**在手机上点开始匹配
3. 进图后待 1-2 分钟
4. 回大厅后再 `Ctrl-C`

抓到后：`scene_tag_hits > 0` 即可确认；随后用 `work/proto/decode.py --type GJIPJDLMBIB` + `render_net_map.py` 直接出服务端视角的地图与宝箱。

## 备选（不依赖网络）

截图管线已验证：进图后打开一次地图，`logs/shots/` 会自动截到，我用 340 张房间切片做模板匹配拼图 + 标宝箱（run1 已出图）。
