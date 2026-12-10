# 任务：云南虫谷落地（渲染修复 + 校准入库 + 外景）+ 提取器健壮性

## 现状
- 用户刚打了一局**云南虫谷**，已抓到并提取：`work/layouts/90032.bin`（spaceId 90032，32 房间，3 层：B1:10 B2:22 B3:4，16 个宝箱模板、12 个机关、28 个罐子）
- 轨迹校准：`calib.py work/layouts/90032.bin /tmp/live_chonggu.pcap` 结果 **100.0%**（3647 个贴近楼面的点），按房型全部 100%（BaGuaRoom/InterfaceRoom/ARoom/AuguryRoom/LRoom/CaveForkStairTile01/02/CaveXRoom/Startroom 等）
- 但渲染有问题：
  1. **底图巨大**：每层 base 17MB，房间只占左上/右下角一小块 → 楼层包围盒（bb）把远处实体也算进去了
  2. **每层 base 图尺寸过大**，浏览器会很卡
- 缺失：`YN_LongStairMapPre_Map (810195)` 配置没填小地图贴图（没画，只有警告）
- 提取器两个 bug：
  - `cv2.imdecode` 在超大图上报 `CV_IO_MAX_IMAGE_PIXELS`（应该改用 PIL 解码）
  - 退出时 `_enter_buffered_busy` abort（daemon 线程 + stdout flush）

## 要做
### A. 虫谷渲染修复（优先）
1. **楼层包围盒只按房间实体算**（+ 小边距），不要用道具/锚点/远处实体；重建后 base 图应显著变小（目标每层 <2MB、长边 <4000px）
2. 重新出图，确认 B1/B2/B3 的房间铺满画面、可读
3. **YN 家族几何入库**：把这次校准结果落到 `work/roomdb/geom/YN.json`（占地/轴心/每米像素/跨层顺序），以后新虫谷局直接生效
4. **YN_LongStairMapPre_Map(810195)**：查它的资源名/贴图（bundle 里找 `YN_LongStairMapPre`），有就导出补画；没有就用显眼占位块 + 警告
5. **云南外景**：像昆仑那样找 `ui_img_YN_Outside_*` 之类的外景贴图，挂到外景锚点（8101xx/900xxx 里找），地面层显示；没有就不做，说明原因

### B. 提取器健壮性
- `extract_layouts.py`：图片解码改 PIL（或设置 OpenCV 像素上限），避免大图崩溃
- 退出前 join/停止 daemon 线程，避免 `_enter_buffered_busy` abort（可改用 `os._exit(0)` 或显式 stop 事件）

### C. 验证
- 8879 回放 `/tmp/live_chonggu.pcap`：截图 B1/B2/B3 + 全层总览 + 迷雾，确认房间铺满、不卡
- 回归：蜀道 21540、古蜀 20773、精绝 40248、昆仑 62134 底图 md5 不变
- 文档追加 `work/live/README_v2.md`

## 约束
- 不占 8878；不改 `/tmp/live_chonggu.pcap`、`logs/*.jpg`、`game-data/`
- 中文简短汇报：bb 修复前后 base 尺寸、YN 入库、810195 处理、外景结果、提取器修复、回归
