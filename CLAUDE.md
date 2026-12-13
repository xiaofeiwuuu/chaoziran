# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 这是什么

Unity 手游《超自然行动组》（`com.pi.czrxdfirst`，Unity 2022.3.46f1，IL2CPP + HybridCLR 热更）的逆向分析工作区，分两个阶段，代码在两个位置：

| 阶段 | 位置 | 内容 | 状态 |
|---|---|---|---|
| 1. 静态资源提取 | 根目录 `*.py` / `*.sh` | adb 拉取手机数据 → UnityPy 解 AssetBundle → 导出小地图房间切片、配置表、3D 房间俯视图 | 一次性脚本，已跑完，产物在 `maps/`、`cfg/`、`*.json` |
| 2. 协议逆向 + 实时地图 | `work/` | 元数据解密 → 反推 protobuf schema → 抓包解码 → 浏览器实时地图 | 活代码，**细节见 `work/CLAUDE.md`** |

改 `work/` 下任何东西之前先读 `work/CLAUDE.md`（命令、数据链路、模块分工、回归方法都在那里，本文件不重复）。

没有构建系统、没有 lint、没有测试框架（`work/` 下有回归 / 自测脚本）。有 git：`game-data/`、`logs/`、`apk_extract/`、缓存和大索引文件在 `.gitignore` 里，不要 `git add -f` 它们。文档、注释、日志都是中文。

## 环境与命令

- Python 3.14 venv 在 `.venv/`（UnityPy、pillow、capstone、dnfile、androguard 等已装）。**所有命令都从本目录（项目根）执行**：`.venv/bin/python <脚本>`。
- adb：脚本按 `$ADB` 环境变量 → PATH 里的 `adb` → `~/Library/Android/sdk/platform-tools/adb` 的顺序找（shell 脚本用 `$ANDROID_PLATFORM_TOOLS`）。`./adbx.sh <adb 参数>` 是带断线重连的 adb 包装。
- 脚本都按自身位置推项目根（`_ROOT`，2026-12-13 起不再写死绝对路径），目录可以整体搬家；根目录脚本不能单独挪到别的子目录。

阶段 1 的复现顺序（各步产物已存在，一般不需要重跑）：

```bash
python3 pull2.py && python3 fill_missing.py      # 按 manifest_files.txt 分块拉取 + 补齐（需手机 USB 调试）
.venv/bin/python export_roommaps.py              # icon_minimap*.ab → maps/room_tiles/（ui_img_Room_<主题>_<房间>）
.venv/bin/python catalog.py                      # → maps/catalog_<主题>.png
.venv/bin/python index_cabs.py                   # → cab_index.json（内部 CAB 名 → bundle 路径，跨 bundle 依赖解析用）
.venv/bin/python batch_render.py                 # import render_scene；scene/**_map.ab → maps/levels/
.venv/bin/python index_names.py                  # → asset_index.json / scene_names.txt（容器内路径 → bundle）
```

`work/` 的入口（详见 `work/CLAUDE.md`）：

```bash
.venv/bin/python work/live/live_map_v2.py --replay /tmp/live.pcap --uid 27042035 --port 8879 --pace 0
.venv/bin/python work/proto/decode.py --self-test
.venv/bin/python work/roomdb/regress.py /tmp/reg_after.json --diff /tmp/reg_before.json          # 底图像素回归
.venv/bin/python work/roomdb/state_regress.py /tmp/st_after.json --diff /tmp/st_before.json     # 协议状态回归
.venv/bin/python work/live/netcap_selftest.py                                                   # 抓包层自测
```

## 根目录的数据是 `work/` 的输入

`work/` 里的脚本通过 `ROOT = <脚本>/../..` 回到这里读取：

- `cfg/config__<Name>.bin`（1100+ 张配置表，从 `config.ab` 拆出）：格式是 `[3 字节大端长度][protobuf]` 重复。根目录的 `cfgparse.py` + `pbdump.py` 是无 schema 的通用解析/打印；`work/live/cfgdb.py` 的 `cfg_records()` 是活代码用的读法，同文件的 `version_check()` 在启动时核对 cfg 快照是否过期（重新拆 `config.ab` 后要把新的 `assetsversion.json` 一起拷到根目录）。`UGC2PrefabConfig` 是 prefab → 名称/类型/小地图贴图的总表。
- `maps/room_tiles/` + `maps/room_tiles_index.json`、`maps/tex_index.json`：小地图房间切片，实时地图底图的贴图来源。
- `game-data/`（7.4 GB）：`apk/base.apk`、`files/`（手机 files 目录完整镜像，`bundles/data/` 下是明文 UnityFS）、`apk_assets/`（APK 内置 bundle）。`apk_extract/` 是解包出的 lib/dll。
- `logs/`（约 2.7 GB）：截图（`shots/`、各任务的验证截图）、logcat、`pcap/`（归档的对局抓包，状态回归的输入）。

## 容易误判的结论（旧文档有过时内容）

`README.md` 与 `REPORT_shudao.md` 是阶段 1 写的，其中"地图由客户端 DunGen + 种子程序化生成"的判断**已被推翻**。以 `work/FINAL_REPORT.md` 为准：

- 布局由**服务端下发**（TCP 里的 ZIP → `info.bin` = protobuf `GJIPJDLMBIB`），客户端只按坐标实例化；`DunGenObjectInfo` 在运行期没有调用方，DunGen 只是编辑器工具。
- 网络层是自定义可靠 UDP（libjelib），无加密，protobuf 载荷，大包 zstd。
- 游戏逻辑不在 AOT 里，全在 HybridCLR 热更 DLL；`global-metadata.dat` 有条带式 XOR 保护，解密产物在 `work/il2cpp/`。

`work/STATUS.md` 同样是中途快照（写着"还没抓到对局包"），也已过时。

## 操作注意

- 不要对 `game-data/`、`logs/`、`cfg/` 做全量 grep / 递归读取：体量大且多为二进制。根目录的 `manifest_files.txt`、`_manifest2.txt`、`asset_index.json`、`cab_index.json` 都是 MB 级文本，用 grep 定位、不要整读。
- 根目录的 `pull2.py`、`fill_missing.py` 是当时拉取数据的一次性脚本，只在游戏更新后需要重新拉取时才用。
- `capture.py` / `capture_logcat.sh` / `capture_shots.sh` 是死循环采集器（logcat、每 3 秒截屏到 `logs/shots/`），只在需要时后台起，用完要停。
- 既有约定：实时地图只解析自己和大厅队伍名单里的队友的坐标，名单外的玩家不解析。
