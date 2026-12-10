> **注意（2026-12-10）**：本报告“地图由 DunGen + 种子在客户端生成”的结论已被推翻。DunGen 只是编辑器工具，布局由服务端下发（`work/FINAL_REPORT.md`）。地图 ID 表、宝箱配置表等事实部分仍然有效。

# 蜀道入口（及五大 PvE 图）地图 / 宝箱 逆向报告

## 一、地图 ID 表（来自 `config.ab` → `Map_czrConfig`）

| 中文名 | 难度 | 地图 ID | 资源代号 | 入口图标 |
|---|---|---|---|---|
| 古蜀遗迹 | 普通 | 10001 | 4013019 | ui_gushuyiji_1 |
| **蜀道入口** | 普通 | **10002** | **4013018** | **ui_shudao** |
| 古蜀遗迹 | 四队对抗 | 10006 | — | ui_gushuyiji_4 |
| 古蜀遗迹 | 困难 / 极限 / 双队 | 10008 / 10009 / 10010 | — | ui_gushuyiji_2/3 |
| 秦陵龙宫 | 多队/极限/噩梦/炼狱 | 10011 / 10013.. | — | ui_img_tishi_qllg |
| 云南虫谷 | 多队对抗 | 10012 | — | ui_img_tishi_yncg |
| 蜀道入口 | 普通（另 3 个变体） | 30001 / 30002 / 30003 | — | ui_img_tishi_zhaopian2 |
| 精绝古城 | 普通 / 困难 / 极限 | 40001 / 40002 / 40003 | — | ui_jingjue_1/2/3 |
| 昆仑秘境 | 普通 / 困难 / 极限 / 噩梦 | 50001.. | — | ui_kunlun1/2/3 |
| 梨园 | 普通 / 极限 / 炼狱 | 60001.. | — | ui_liyuan_1/2/3 |

另外：
- `AreaConfig`：每张图一个区域号（蜀道入口 = `71130003`），带若干 float 坐标（这是地图入口/出生区域在大世界中的位置，不是关卡布局）。
- `MapPosConfig`：159 条记录，给每张图配了摄像机/边界范围（`f1=mapId, f2=min(2f), f3/f4=size, f5=max(2f), f6/f7=…`），也不是房间坐标。

## 二、关键发现：地图是 DunGen 程序化生成的

证据链：

1. `bundles/data/code/pluginsdungen_100.dll` —— 游戏内置了 **DunGen**（Unity 程序化地牢生成插件）的运行时。
2. 363 个房间/物件 prefab 上挂着 `DunGenObjectInfo` 组件，分布：
   - `scene/inside/dungen random/*` 107
   - `scene/inside/tianchisnow_inside/*` 65
   - `scene/inside/desert_inside/*` 57
   - `scene/yunnan/items/*` 33
   - `scene/inside/qingshihuang/*` 6
3. 房间 prefab 上还有 `Doorway` / `DoorwaySocket` / `RoomRefrence` 组件（DunGen 的门洞连接点）。

结论：
- **关卡不是一张烘焙好的大地图**，而是运行时用「房间模块 + 门洞连接 + 随机种子」拼出来的。
- 你感觉“就那么几张固定图”，是因为 **房间库（Tile Set）和生成规则是固定的**，种子空间也有限，所以组合会反复出现同样的几种。
- 每张图的房间库是独立的：
  - 云南虫谷 → `scene/yunnan/yn_*`（32 个房间）
  - 昆仑秘境 → `scene/inside/tianchisnow_inside/ts_*`（29 个房间，矿洞/雪原/铜树/水下）
  - 精绝古城 → `scene/inside/desert_inside|desert_insidenew/un_*`
  - 古蜀遗迹 → `scene/inside/qingshihuang/qs_*`（青铜面具/编钟/铜炉）
  - 通用地宫（蜀道入口最可能用这套）→ `scene/inside/dungen random/dg_*`（门/墙/地砖模块）

## 三、宝箱

- 宝箱模型 prefab：`DG_Treasurechests01_MD` / `DG_Treasurechests02_MD`（`scene/inside/items/`、`npc/u_npc_ts_treasurechests01_md` 等），开箱特效 `FX_TreasureChestsopen_gold/purple`。
- 宝箱奖励表：`ChestConfig`（id → `180004:1000` 权重串 + `22415|39166` 奖励组）。
- 掉落/杂物规则：`MapGarbageConfig`、`MapSubGarbageConfig`、`DroptypeConfig`、`MapResCreationConfig`。
- 但客户端里**没有**“某张图某个宝箱坐标”的静态表：
  - 房间 prefab 里没有名为 chest/box 的摆放锚点；
  - 宝箱是 DunGen 的 `DunGenObjectInfo` 按规则（每 tile 随机/主路径/固定数量）在生成时摆进房间的；
  - 掉落内容由服务端随机。

所以更准确的说法是：**宝箱的“模型、房间级摆放规则、奖励表”是固定的；具体这一局里每个箱子落在房间的哪个点，取决于当次生成种子。**

## 四、现在能直接做出来的东西

1. 每个房间的 3D 俯视图：`maps/levels/`（已渲染 80 张，Yunnan/雪原/沙漠/地宫等）。
2. 每个房间的小地图切片：`maps/room_tiles/`（340 张，YN/TS/QS/LY/PVP…）。
3. 每张图的房间清单（`scene_names.txt` / `asset_index.json`）。

## 五、要拿到“这一局完整的图 + 宝箱点”，还需要一步

需要拿到 **DungeonFlow（房间连接图）+ 种子**：

- DungeonFlow 是 ScriptableObject，目前在已下载资源 + APK 里都没找到（可能随分包/服务端下发）。
- 种子在开局时由服务端给，客户端拿到后生成。

可行路线（按成本从低到高）：

1. **运行时抓布局**：手机连 adb，进一局蜀道入口，用 `logcat` 抓 DunGen/客户端日志里的 seed 与房间列表；或直接抓内存里生成后的房间 transform。
2. **Frida hook**：hook `DunGen.DungeonGenerator.Generate()`，直接 dump 生成后的 tile/room 列表和每个 `DunGenObjectInfo` 实例的位置 → 一次就能拿到“完整地图 + 宝箱点”，而且可以反复抓不同种子，归纳出固定模板。
3. **解 DLL**：`pluginsdungen_100.dll` 若是 Mono 程序集可以直接反编译看生成算法（IL2CPP 下则只是元数据）。

## 六、相关脚本

| 脚本 | 作用 |
|---|---|
| `scan_dungen.py` | 扫描所有 bundle，找 DunGen / Dungeon 脚本 |
| `cfgparse.py` | 解析游戏配置容器（`[00 00][len][protobuf]`） |
| `pbdump.py` | 通用 protobuf 线格式打印 |
| `index_names.py` | 建立「AssetBundle 内部路径 → 文件」索引 |
| `scan_chests.py` | 扫描宝箱/生成点相关 GameObject |
| `export_mapart.py` / `export_roommaps.py` | 导出地图美术 / 小地图切片 |
