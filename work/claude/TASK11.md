# 任务：把地图渲染做成“数据驱动”，支持任意新地图（用户想要剩下几个地图）

## 目标
用户已有：蜀道入口（单层）、古蜀遗迹（多层）。他还想画剩下的：**精绝古城、昆仑秘境、云南虫谷**。
但这些布局包我们**还没抓到**（布局是服务器进图时下发的，每局不同；旧的大 pcap 被覆盖了，现在只剩：
`work/capture/info.bin`(21540 蜀道)、`work/capture/layout_20773.bin`(古蜀)，以及 `/tmp/live.pcap`(当前这局的少量数据，可能没有布局)。

所以本任务不是“变出地图”，而是**把工具泛化**，让以后抓到任意地图的一局布局，就能自动出图、不需要再改代码。

## 要做的事
### 1. 房间类型全自动（不再手工维护表）
- 从 `cfg/config__UGC2PrefabConfig.bin` 自动建立：prefab id → 名字、小地图贴图名（字段 27，如 `ui_img_Room_*`）、格数（贴图像素/248，四舍五入，非整数时记录）
- 当前代码里手写的房间表（`core.NAMES`/`CELLS`、`floors.py` 里的分类、`basemap.py` 的 OFF/ROT）改成优先用这张自动表，没有贴图的 prefab 打印警告（别再静默跳过）
- 贴图缺失时从 bundle 自动导出到 `maps/room_tiles/`（复用 `work/claude_map2`、`work/claude_props` 的导出代码）

### 2. 布局判定泛化
- 有 `CPHMHCPHKIN` 门列表 → 蜀道式（现有逻辑）
- 没有 → `EHDOEHGAENH==40` + 房间 prefab 家族（现有逻辑），但 prefab 家族也要从表里推（凡是带 `ui_img_Room_*` 贴图的都算房间）
- 楼层分组按 y 聚类（现有）；跨层房间配对（`stairs.py`）也走通用规则

### 3. 新增「布局提取器」CLI
`work/live/extract_layouts.py`：
```
.venv/bin/python work/live/extract_layouts.py --pcap <任意 pcap> [--out work/layouts]
```
- 扫所有 TCP 流里的 ZIP（复用现有拼接逻辑），解出每个 GJIPJDLMBIB
- 每个布局存 `work/layouts/<spaceId>.bin`（原始 protobuf）+ `<spaceId>.json`（摘要：时间、房间数、楼层、房型分布、猜测地图名）
- 顺便渲染一张预览图 `work/layouts/<spaceId>_preview.png`（用新的数据驱动渲染器）
- 打印一张表：时间 / spaceId / 房间数 / 楼层 / 预览图路径

### 4. 布局磁盘缓存（解决“重启丢图/换文件丢布局”）
- 服务端解出布局后自动存 `work/live/cache/layout_<spaceId>.json`（含 bbox/楼层/楼梯/封堵等前端要的字段）
- 启动时若抓包里暂时没有布局：优先用 `--layout`；否则用最近一次的缓存并**在页面上明确提示**“当前显示的是缓存布局（spaceId=…），可能不是你这一局”
- 页面在 layout 为空时显示醒目提示：“尚未收到布局包：请确保抓包在进图前启动”

### 5. 验证（回归）
用现有布局都跑一遍，确认没退化：
- `work/capture/info.bin`(21540)、`work/capture/layout_20773.bin`
- 从可用的 pcap 里能解出来的：`/tmp/live.pcap`、`logs/udp.pcap`、`work/capture/test.pcap`（有多少算多少）
- 与现有 `work/live/cache/base_*.jpg` 对比：蜀道 21525/21528、古蜀 20879 的底图应与现在一致（md5 或像素差）
- 截图放 `logs/`

## 约束
- 不要占用 8878（用户在跑）；测试用 8879
- 不改 `game-data/`、`logs/*.jpg`、`/tmp/live.pcap`
- 不破坏现有功能（多层、总览、楼梯、箭头、迷雾、筛选）
- 中文简短汇报：自动房间表覆盖多少个 prefab、提取器用法、缓存生效方式、回归结果、还差什么
