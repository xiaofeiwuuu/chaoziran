# 任务：用游戏里的真实道具图片，重做一张「蜀道入口」地图

## 现状（你之前已经做过一轮，成果在 work/claude_map2/）
- `work/claude_map2/core.py`：坐标语义（房间角点轴心 + yaw、贴图、StoreroomB 偏移），已验证过
- `work/claude_map2/render.py`：已产出 `maps/claude_map.png`（截图 IoU 0.95，配准可信）
- `work/claude_map2/render_icons.py`：我后来加的一版，用 UI 图标当标记，产出 `maps/shudao_map_icons.png`
- 道具原始图标已从 bundles 导出到 `maps/prop_icons/`（Texture2D 直接导出），如：
  `ui_icon_minimap2_baoxiang.png`（宝箱）、`icon_dicihui.png`（地刺）、`icon_longzhu_store.png`（龙珠）、
  `ui_icon_minimap2_rukou.png`（入口）、`icon_guaiwuchushengdian.png`（出生点）、`u_icon_shoudian.png`（手电）

## 需求
用户想要“游戏里那个东西真实长什么样”的图片，然后拼到地图上。UI 图标太小/太抽象，请尽量换成**道具 3D 模型的俯视渲染图**（从 AssetBundle 里的 prefab 用正交俯视投影渲染成带透明底的小图），拼到地图对应坐标上。

## 道具 prefab 对照（来自 UGC2PrefabConfig，资源名）
| prefab id | 中文名 | 资源名(asset bundle 名) |
|---|---|---|
| 10145 | 古蜀宝椁（宝箱）| DG_Treasurechests01_MD |
| 10170 | 陷阱地刺 | DG_FloorThorns01_MD |
| 10171 | 平面地刺 | DG_FloorThorns01Colider |
| 100025 | 龙珠 | DG_Luminous_MD |
| 10018 | 遗迹入口 | LC_OutsideDoor |
| 10017 | 出生点 | Ugc_PlaceOfBirth_MD |
| 800141 | 可疑土堆（可挖）| DG_Mound_MD |
| 10166 | 杂物罐 | DG_Stonepots04_MD |
| 10092 | 通风口 | DG_Pipeopening01_MD |
| 10086 | 废品随机器 | DG_Trashcan01_MD |
| 10175 | 商店 | DG_VendingMachine01A_MD |
| 10001 | 手电 | U_Item_Flashlight_1 |

- 资产索引：`asset_index.json`（键=AssetBundle 资源名，值=bundle 路径）
- 房间贴图渲染的现成代码：`work/claude_rooms/`（之前用于渲染 dg_ 房间）可参考
- 环境：`/Users/xiaofeiwu/Documents/my-test/game/.venv/bin/python`（UnityPy、numpy、opencv、Pillow 都有）

## 具体要求
1. 为每类道具渲染一张**俯视小图**（透明背景，可识别出是棺材/地刺/龙珠…），存 `maps/prop_render/<名字>.png`；同一 prefab 只渲染一次复用。
2. 用这些图作为标记，重做地图 → `maps/shudao_loot_map.png`：
   - 底图沿用 `render.py` 的房间渲染（已验证过，不要改动坐标语义）
   - 标记按 `KMMNMELFDOI` 里实体的世界坐标放置（注意 (100,100) 是对象池占位，跳过）
   - 图例写中文名 + 数量
3. 再做一张 `maps/prop_render_sheet.png`：把渲染出来的道具图放大排成一张总览（带中文名）。
4. 写 `maps/shudao_loot_map.md`：说明每个道具图是怎么来的（哪个 bundle / 是否成功渲染）、哪些 prefab 没渲染出来、哪些实体是占位坐标。

## 注意
- 不要改 `logs/shots/`、`game-data/` 原始数据
- 如果某个 prefab 渲染失败（mesh 缺失/材质丢失），退回用 `maps/prop_icons/` 里对应图标，并在文档里注明
- 最终用中文简短汇报：产出了哪些文件、哪些道具是“真渲染”、哪些是“退回图标”
