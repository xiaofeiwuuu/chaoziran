> **注意（2026-12-10）**：本文是第一阶段（静态资源提取）的记录。其中“地图是客户端程序化拼接 / 需要种子”的判断已被推翻——布局由服务端下发，见 `work/FINAL_REPORT.md`。当前工作入口见 `CLAUDE.md`。

# 超自然行动组（com.pi.czrxdfirst）资源搬迁 + 地图提取

## 一、结论先说

1. **游戏本体和全部资源已经从手机拷到电脑**，位于 `game-data/`：
   - `game-data/apk/base.apk`：802.6 MB，MD5 `ffc5ea9a9ae809be4166f7699cc4bb27`（与手机端 md5sum 一致）
   - `game-data/files/`：手机 `/sdcard/Android/data/com.pi.czrxdfirst/files/` 的完整镜像，**6.0 GB / 15,884 个文件**，已按设备清单逐文件核对字节数，0 缺失、0 大小不符
   - `game-data/apk_assets/`：APK 内置的 1,938 个基础 AssetBundle（545 MB），补上了下载目录里没有的房间/道具资源
   - `game-data/manifest_files.txt`：设备端文件清单（字节数 + 路径），用于校验
2. **地图能拿到，而且拿到的就是游戏里真正在用的那套**：
   - `maps/room_tiles/`：**340 张**游戏内小地图房间切片（`ui_img_Room_*`），是游戏运行时拼小地图用的原始美术图
   - `maps/catalog_*.png`：按主题拼好的图鉴（YN 云南 / LY 梨园 / QS / TS / PVP / WJMS …）
   - `maps/levels/`：直接从 AssetBundle 里还原的 **80 张** 3D 房间俯视图（Transform 世界坐标 + Mesh 包围盒渲染），索引见 `maps/levels/index.json`

## 二、手机与游戏信息

| 项 | 值 |
|---|---|
| 设备 | HUAWEI HBN-AL80，Android 12，arm64-v8a |
| 包名 | `com.pi.czrxdfirst` |
| 版本 | 1.35.20.001（versionCode 135200001） |
| 引擎 | Unity **2022.3.46f1**（AssetBundle 为 `UnityFS`，未加密，直接可解） |
| 资源清单 | `assetsversion.json`：resid 901，资源版本 1111，热更总大小 18.1 GB（本地只缓存了当前用到的 5.4 GB） |
| 音频 | Wwise（`.bnk/.pck/.wem`） |
| 脚本 | IL2CPP（`il2cpp/Metadata/global-metadata.dat` + `codeaot.ab`） |

## 三、目录说明

```
game/
├── game-data/
│   ├── apk/base.apk                     # 游戏本体
│   ├── files/                           # 手机端 files 目录完整镜像
│   │   ├── bundles/                     # Unity AssetBundle（模型/贴图/场景/UI/音频）
│   │   │   ├── data/                    # 大写：场景 scene/、贴图 icon/、UI uiprefab*、配置 config.ab
│   │   │   ├── bank/                    # Wwise 音频 bank
│   │   │   └── assetsversion.json
│   │   ├── il2cpp/                      # global-metadata.dat（可配合 Il2CppDumper）
│   │   └── ...
│   └── manifest_files.txt               # 设备文件清单（大小 + 路径）
├── maps/
│   ├── room_tiles/                      # 340 张小地图房间切片 PNG
│   ├── room_tiles_index.json            # 切片索引（名称/主题/尺寸）
│   ├── catalog_*.png                    # 按主题生成的图鉴
│   ├── levels/                          # 80 张 3D 房间俯视渲染图 + index.json
│   └── preview_renders.png              # 效果预览
└── *.py / *.sh                          # 本次使用的脚本（可复现）
```

## 四、地图是怎么拿到的

### 1. 房间小地图切片（主要成果）

游戏的小地图不是一张大图，而是按“房间模块”实时拼接的。每个房间的平面图以贴图形式存在
`bundles/data/icon/icon_minimap*.ab` 里，命名规则 `ui_img_Room_<主题>_<房间名>`。

提取方式（`export_roommaps.py`）：用 UnityPy 解析 AssetBundle → 取 `Texture2D` → 导出 PNG（带 alpha）。

主题分布：

| 前缀 | 数量 | 说明 |
|---|---|---|
| YN | 55 | 云南（戏台、祭祀房、树屋、水牢、环形长梯…） |
| LY | 76 | 梨园 |
| QS | 58 | 陶俑/编钟/铜炉主题（秦皇陵风格） |
| TS | 64 | 矿井/溶洞/雪原主题 |
| PVP | 7 | 对抗图 |
| WJMS | 16 | 拼图/匹配玩法用图 |
| 其它 | 64 | 通用房间（走廊/库房/密室等）+ UI 图标 |

### 2. 3D 房间俯视图（补充）

`render_scene.py` + `batch_render.py` 从 `bundles/data/scene/**/**_map.ab` 里还原：

- 逐个 `Transform` 递归算世界矩阵（位置/旋转/缩放）
- 用 `MeshFilter → Mesh.m_LocalAABB` 把包围盒变换到世界空间
- 俯视投影 XZ，按高度着色画成平面图

室内房间（如云南戏台）效果较好，能看出墙体、地面、舞台结构；室外大场景会偏稀疏。
部分 mesh 在外部 CAB 中，已通过 `cab_index.json`（内部 CAB 名 → 文件路径索引）自动解析。

### 3. 为什么没有“整张大地图”

主玩法地图是**程序化拼接**的：从房间库里按规则抽房间、按格点摆放，再加随机种子。
游戏内小地图就是玩家探索到哪个房间就点亮哪张切片。因此：

- 能 100% 拿到的是**房间库全集**（本次已全部导出）
- 单张“完整关卡图”在客户端资源里不存在；要拼出完整布局，需要运行时抓取房间摆放数据（内存/协议），不是静态资源能给的

配置文件里确实有 `MapPosConfig`、`MapRandomConfig`、`MinimapConfig` 等（`config.ab` 内，
自定义二进制序列化），但它们是抽取规则/参数，不含固定整图。

## 五、怎么复现 / 怎么继续挖

```bash
# 依赖
python3 -m venv .venv && .venv/bin/pip install UnityPy pillow

# 1. 连手机后拉取（需要 USB 调试）
python3 pull2.py          # 按清单分块拉取，断线自动重试
python3 fill_missing.py   # 按清单补齐

# 2. 导出小地图切片
.venv/bin/python export_roommaps.py
.venv/bin/python catalog.py

# 3. 渲染 3D 房间俯视图
.venv/bin/python index_cabs.py     # 建 CAB 索引（约 10 秒）
.venv/bin/python batch_render.py
```

后续可以做的：
- 用 Il2CppDumper + `il2cpp/Metadata/global-metadata.dat` 还原 `Assembly-CSharp`，找房间摆放逻辑
- 用 AssetStudio / UnityPy 继续导出模型、贴图、动画（资源都是明文 UnityFS，无加密）
- 把 `config.ab` 里的 `MapPosConfig` 等二进制配置解出来，就能验证“房间格子坐标”规则

## 六、校验

- 资源：`manifest_files.txt` 中 15,419 个文件逐个比对字节数 → **0 个不一致**
- APK：手机 `md5sum` 与本地 `md5` 一致 → `ffc5ea9a9ae809be4166f7699cc4bb27`
