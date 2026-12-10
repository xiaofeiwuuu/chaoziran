# 蜀道入口 · 道具分布图说明

产物：

- `maps/shudao_loot_map.png`：地图。底图沿用 `work/claude_map2/render.py` 的房间渲染（坐标语义未改），标记换成道具 3D 模型的渲染图。
- `maps/prop_render/<名字>.png`：正交俯视图（透明底）；`<名字>_iso.png`：斜视图；`meta.json`：每个道具的 bundle、部件、尺寸、像素/米、轴心像素、渲染日志。
- `maps/prop_render_sheet.png`：道具渲染总览（左俯视、右斜视，带中文名、prefab id、实测尺寸）。
- 脚本在 `work/claude_props/`：
  - `prefabcfg.py`：`UGC2PrefabConfig` 解析（记录前缀是 3 字节大端长度，`cfgparse.py` 的 `00 00 + varint` 假设对这张表不成立）
  - `render_prop.py`：软件光栅器（UnityPy 读 prefab 层级、网格、材质贴图，numpy 做 z-buffer）
  - `build_props.py`：批量渲染
  - `render_loot.py`：出地图
  - `sheet.py`：出总览
  - `scan_containers.py`：按容器名在哈希命名 bundle 里找资源

重跑：

```
.venv/bin/python work/claude_props/build_props.py
.venv/bin/python work/claude_props/render_loot.py
.venv/bin/python work/claude_props/sheet.py
```

## 每个道具图的来源

bundle 路径都在 `game-data/files/bundles/data/` 下。

| prefab | 中文名 | 资源名 | bundle | 结果 | 地图上的画法 |
|---|---|---|---|---|---|
| 10145 | 古蜀宝椁 | DG_Treasurechests01_MD | `scene/inside/items/dg_treasurechests01_md` | 模型渲染（10 个部件，全部有贴图，4.15×1.69×2.92 m） | 俯视，真实尺寸，按 yaw 旋转 |
| 10170 | 陷阱地刺 | DG_FloorThorns01_MD | `scene/inside/items/dg_floorthorns01_md` | 模型渲染（4 个蒙皮部件，4.75×4.80 m） | 俯视，真实尺寸，按 yaw 旋转 |
| 100025 | 龙珠 | DG_Luminous_MD | `scene/inside/items/dg_luminous_md` | 模型渲染（直径 0.61 m） | 俯视，放大 5× |
| 800141 | 可疑的土堆 | DG_Mound_MD | `scene/inside/desert_inside/desert_items/dg_mound_md` | 模型渲染（13 个部件，5.87×4.30 m） | 俯视，真实尺寸，按 yaw 旋转 |
| 10166 | 杂物罐 | DG_Stonepots04_MD | `scene/inside/items/dg_stonepots04_md` | 模型渲染（0.85×1.27×0.85 m） | 俯视，放大 2.6× |
| 10092 | 通风口 | DG_Pipeopening01_MD | `scene/inside/items/dg_pipeopening01_md` | 模型渲染（2.01×1.00×0.21 m，贴墙） | 斜视图，不旋转，非等比（俯视只是一条 0.2 m 的线） |
| 10090 | 正式普通门 | DG_Door02_MD | `scene/inside/items/dg_door02_md` | 模型渲染 | 只进总览；地图上仍是绿条 |
| 10091 | 门框 | DG_DoorFrame02_MD | `scene/inside/items/dg_doorframe02_md` | 模型渲染 | 只进总览 |
| 10018 | 遗迹入口（地面） | LC_OutsideDoor | `scene/outside/lc_outsidedoor` | 模型渲染（19×14×16 m 的入口建筑） | 只进总览（实体在地面层） |
| 10017 | 出生点 | Ugc_PlaceOfBirth_MD | `scene/snugcprefab/special/functional/ugc_placeofbirth_md` | 模型渲染（蓝球加锥体，是编辑器占位体） | 只进总览（实体在载具层） |
| 10175 | 商店 | DG_VendingMachine01A_MD | `scene/car/dg_vendingmachine01a_md` | 模型渲染，但 prefab 里只有一块 "item SHOP" 招牌面片 | 只进总览（实体在载具层） |
| 10177 | 维修台 | DG_Repair01B_MD | `scene/car/dg_repair01b_md` | 模型渲染 | 只进总览 |
| 10023 | 载具出生点 | DG_BrandNewCar | `scene/car/dg_brandnewcar` | 模型渲染（74 个部件） | 只进总览 |
| 10001 | 手电 | U_Item_Flashlight_1 | prefab bundle 不在本地；用 `s_d8/d8cd80bd…` 里的 `mod_item_flashlight_1.fbx` 网格 + `mat_item_flashlight_1` | 模型渲染，但是白模（贴图所在的 `cab-40afdb53…` 本地没有） | 只进总览（无有效坐标） |
| 10171 | 平面地刺 | DG_FloorThorns01Colider | `scene/inside/prop/dg_floorthorns01colider` | 失败，退回图标 `icon_dicihui.png`。prefab 的网格指向 `unity default resources`（Unity 内置几何体），bundle 里没有 | 图标 |
| 10100 | 遗迹入口（地下） | DG_Doorframe04_MD | `scene/inside/items/dg_doorframe04_md` | 失败，退回图标 `ui_icon_minimap2_rukou.png`。prefab 只有 1 个空 Transform，没有网格 | 图标 |
| 10086 | 废品随机器 | DG_Trashcan01_MD | 无 | 失败，退回图标 `u_icon_kele.png`。本地和清单 `manifest_files.txt` 里都没有这个 bundle，扫了 11898 个 bundle 的容器名也没找到 | 图标 |
| 10063 | 创生生成点（怪物生成点） | Ugc_PlaceOfBirth_MD | 同 10017 | 模型能渲染，但它是编辑器占位体，游戏里看不到，所以地图上用图标 `icon_guaiwuchushengdian.png` | 图标 |

## 实体筛选：哪些是占位坐标

`KMMNMELFDOI` 共 1316 个实体，其中：

- **865 个在 (100,100,100)**：对象池占位，跳过。
- **167 个在 (0,0,0)**：另一种占位，同样跳过。几乎全是怪物/NPC 模板（2xxxxx、7xxxxx），还有手电 10001 的一份。之前的 `shudao_map_icons.png` 没滤这一类，所以把手电画在了 Main 房间旁边，那个位置是假的。
- **地下层在 y≈−200**。地图只画 −235 ≤ y ≤ −190 的实体。光按 x/z 范围筛不够：商店 10175 在 (−29, −24.5, 89)，x/z 落在地图范围内，实际在载具上。

各道具的分布：

| prefab | 地下层（上图） | 其他层 | (100,100,100) | (0,0,0) |
|---|---|---|---|---|
| 10145 古蜀宝椁 | 2 | | 1 | |
| 100025 龙珠 | 1，在 (9.0, −197.9, 68.7)，Nuclear 房间 | | 1 | |
| 10100 遗迹入口 | 1，在 (0, −200.5, 5.9) | | | |
| 10170 陷阱地刺 | 4 | | | |
| 10171 平面地刺 | 4（每个紧挨一个 10170，相距约 1.2 m） | | | |
| 800141 可疑的土堆 | 10 | | | |
| 10166 杂物罐 | 13 | | | |
| 10092 通风口 | 7 | | | |
| 10086 废品随机器 | 7 | | 1 | |
| 10063 怪物生成点 | 7 | | 1 | |
| 10018 遗迹入口（地面门） | | 1，在 (−18.6, 1.6, 147.8)，地面 | | |
| 10017 出生点 | | 4，在 (−90, −31.6, 58.8…63.3)，载具内 | 1 | |
| 10175 商店 / 10177 维修台 | | 各 1，在载具上 | | |
| 10001 手电 | | | 1 | 1 |

任务表里写的"遗迹入口 = 10018"是地面那扇门；地下层的入口实体是 **10100**，地图上标的是它。出生点 10017、商店、手电在地下层都没有实体，所以图上没有。

## 需要知道的限制

- **朝向没有独立验证。** 道具的 yaw 用的是和房间相同的约定（Unity 俯视顺时针）。房间的约定对过截图，道具没有：截图里的图标看不出朝向。位置是可靠的，旋转角度是推定的。
- **光照是我自己加的**：贴图颜色 × 简单漫反射，不是游戏的 PBR shader。颜色和形状来自游戏资源，明暗不是。
- **蒙皮网格按绑定姿势画。** 宝椁和地刺是 SkinnedMeshRenderer，骨骼权重没解出来，退回用渲染器自身的变换。宝椁是合盖状态，看起来正常。地刺 prefab 里几个状态的网格都是激活的，所以斜视图里尖刺是伸出的；俯视图里只看得到底板。
- **土堆边缘有一圈红色细边**：贴图透明区的底色，裁剪阈值没完全切掉。缩到地图上基本看不出。
- **商店招牌在两个视图里都是反字**：面片是从背面看过去的。
- **有 1 个废品随机器在所有房间之外**，位于 (55.4, −200, 52.0)，地图最右侧。坐标是服务端给的，我照画了，没有查它为什么在墙外。
- **放大的标记不代表占地**：龙珠 5×、杂物罐 2.6×、通风口和所有图标都不是真实尺寸。宝椁、地刺、土堆是真实尺寸。
