# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 这是什么

Unity 手游《超自然行动组》（`com.pi.czrxdfirst`，IL2CPP + HybridCLR 热更）的逆向分析工作区：解密元数据 → 反推协议 schema → 抓包解码 → 把服务端下发的地图布局和对局实体同步画成浏览器里的实时地图。

没有构建系统、没有 lint、没有 git。全是独立 Python 脚本（Python 3.14 venv）+ 一个单文件 HTML 前端 + 少量 Node 22 `.mjs`（CDP 截图）。文档、注释、日志都是中文。

## 路径约定（最容易踩的坑）

- **项目根是上一级目录**（`../`，即 `game/`），不是本目录。所有命令都从根目录执行：`.venv/bin/python work/<dir>/<script>.py`。
- 脚本通过 `ROOT = <脚本>/../..` 找根，再读 `ROOT/cfg/`（游戏配置表）、`ROOT/maps/room_tiles/`（小地图贴图）、`ROOT/logs/`（截图、pcap）、`ROOT/game-data/`（APK 与 AssetBundle）。
- 模块之间靠 `sys.path.insert` 互相引用（`work/proto`、`work/claude_map2`、`work/live`），不是包。少数老脚本（`live/layout_parse.py`、`live/replay_map.py`）写死了绝对路径 `/Users/xiaofeiwu/Documents/my-test/game/work/...`。
- 默认抓包文件是 `/tmp/live.pcap`，多处脚本和文档都按这个路径写。

## 常用命令（在项目根执行）

```bash
# 实时地图：先抓包（只支持经典 pcap，不支持 pcapng），再跟读
sudo tcpdump -i <热点接口> -U -w /tmp/live.pcap 'udp or tcp'
.venv/bin/python work/live/live_map_v2.py --follow /tmp/live.pcap --uid 27042035
open http://127.0.0.1:8878

# 回放（开发与验证主要靠这个；--pace 0 一口气放完，--from/--until HH:MM:SS，--loop）
.venv/bin/python work/live/live_map_v2.py --replay /tmp/live.pcap --uid 27042035 --port 8879 --pace 0
# 没抓到布局包时手动指定： --layout work/layouts/<spaceId>.bin

# protobuf 解码器自测
.venv/bin/python work/proto/decode.py --self-test
# 解一个布局包
.venv/bin/python work/proto/decode.py --type GJIPJDLMBIB work/capture/info.bin --json

# 渲染回归：改 basemap/floors/roomdb/live_map_v2 前后各跑一次，比底图 md5 和布局 JSON
.venv/bin/python work/roomdb/regress.py /tmp/reg_before.json
.venv/bin/python work/roomdb/regress.py /tmp/reg_after.json --diff /tmp/reg_before.json

# 新地图核对：玩家轨迹落在地面贴图上的比例
.venv/bin/python work/roomdb/calib.py work/layouts/<spaceId>.bin <同一局 pcap>
# 从 pcap 批量提取每局布局 → work/layouts/<spaceId>.bin/.json/_preview.png
.venv/bin/python work/live/extract_layouts.py --pcap <pcap>
# 房间表覆盖率 / 导出缺的贴图（--fetch 会联网从游戏 CDN 下 bundle）
.venv/bin/python work/live/roomdb.py [--export|--fetch|--json]
# 与游戏内截图做几何对比（IoU）
.venv/bin/python work/basefix/compare.py [--fit]
.venv/bin/python work/basefix/compare_gushu.py [--fit]
```

前端截图验证：`--headless --screenshot` 在页面加载完就截，等不到 SSE 数据；`--virtual-time-budget` 会被 SSE 长连接挂住。要用 CDP 脚本（`work/stairs/cdp.mjs`、`work/live/t18/*.mjs`，Node 22 自带 WebSocket 连 `--remote-debugging-port`）。

## 架构

### 数据链路

```
tcpdump pcap ──► live_map_v2.py ──SSE(JSON)──► live_map_v2.html（canvas）
   TCP: 布局 ZIP(info.bin = GJIPJDLMBIB)  → 房间/楼层/标记 → 底图 JPEG（缓存）
   UDP: JeUdp 帧 → cmd 852 实体属性同步   → 自己坐标 / 物品 / 宝箱状态
```

- **线格式**：自定义可靠 UDP（libjelib），无加密，载荷 = `[BE u16 channel][BE u16 cmd][protobuf]`，大包 zstd + 分片。帧头与 flags 位见 `live/README_v2.md` 的“JeUdp 下行帧格式”。cmd 852 绝大多数是**未压缩小帧**，只搜 zstd 魔数会漏掉 99% 的位置包（v1 的 bug）。
- **schema**：`proto/schema.json` 由热更 DLL 反推，类型名/字段名是混淆名（`GJIPJDLMBIB` = 布局，`JNEHOJNBJPA` = 852 帧，`EHDOEHGAENH` = 实体类型字段：40 房间 / 100 门位封堵）。属性 id 常量在 `live_map_v2.py` 顶部（`A_POS=1` int64/1000=米，`A_OBJVALUE=41` 原始整数不除 scale…）。
- **配置表**：`cfg/config__<Name>.bin` = `[3 字节大端长度][protobuf]` 重复，用 `live_map_v2.cfg_records()` 读。`UGC2PrefabConfig` 是一切的根：f2 名称、f12 类型、f27 小地图贴图名。

### `live/` 模块分工（`live_map_v2.py` 是唯一入口，其余被它 import）

| 模块 | 职责 |
|---|---|
| `live_map_v2.py` | pcap 增量读取、TCP 重组找布局 ZIP、JeUdp 解帧去重、`apply_852` 更新 `Game` 状态、`Hub` SSE 推送、HTTP 服务 |
| `roomdb.py` | 自动房间表：全部从 `UGC2PrefabConfig` + 贴图尺寸推 prefab → 贴图/占地格数/家族格距。**不要再加手写 prefab 表** |
| `basemap.py` | 底图合成：房间贴图 warp + 门洞封堵规则。改渲染规则必须改 `RENDER_VER`（多层另有 `FLOOR_VER`），否则 `live/cache/` 旧底图不失效 |
| `floors.py` | 多层关卡：按 y 聚类分层、跨层房间（f27 多张贴图，**第 1 张 = 最低层**）拆层 |
| `fog.py` | 迷雾掩膜（0.5m 网格，连通域揭示），服务端维护，SSE 发增量矩形 |
| `stairs.py` | 楼梯配对 + 各层连通分区（前端选路用）；`MOUTH` 是用真实轨迹标定的 |
| `layout_parse.py` | 布局 protobuf → 房间 + 标记（宝箱/陷阱/入口/土堆） |

两条布局路径，由 `needs_floors(msg)` 自动选：有门连接表 `CPHMHCPHKIN` 且单标高 → `set_layout`（蜀道式单层）；否则 → `set_layout_floors`（多层，布局 JSON 带 `floors`，标记带楼层下标 `f`）。**改多层逻辑不能动单层路径的输出**——用 `regress.py` 证明底图 md5 不变。

几何语义：房间轴心在**角点**不是中心；x 向右、z 向上（俯视），底图 `S = 248/12.35` px/m；1 格 = 12.35m 只对 DG 家族成立，其他家族（UN/QS/YN/LY/TS）的单位像素与格距由 `roomdb` 推，校准结果落在 `roomdb/geom/<家族>.json`。

前端 `live_map_v2.html` 每次请求都从磁盘重读，**改完刷新即可，不用重启服务**；`LIVE_MAP_HTML` 环境变量可指向另一份前端。`?demo=1`、`?floor=B3`、`?flt=` 等 URL 参数用于自测。

### 其余目录

- 前期逆向证据链（各有 `REPORT.md` + `evidence.txt`，结论汇总在 `FINAL_REPORT.md`）：`il2cpp/`、`dumper/`（元数据解密）、`native/`（libjelib 协议）、`dll/`（热更 DLL，`dlib.py` + `cache/*.pkl`）、`scene/`（布局实例化调用链）、`proto/`（schema 与解码器）、`capture/`（抓包脚本与样本）。
- `claude_map2/core.py`：早期渲染核心，`CELLS` / `tile_to_world` 仍被 `live/` import（`basemap` 用 `RD.adopt` 原地更新 `core.CELLS`）。`claude_map/`、`claude_props/`、`map_parse/` 是更早的一次性产物。
- `claude/TASK*.md` + `out*.log`：历次任务书与输出，是需求历史的唯一记录；`live/t17|t18|t23|t24/`、`*.bak` 是对应任务的一次性补丁/截图脚本，不是活代码。
- `layouts/`：已提取的各地图布局样本（回归与新地图核对的输入）。

## 工作约定（来自现有文档的做法）

- `live/README_v2.md`（1100+ 行）是按日期追加的设计/验证日志，也是字段语义、阈值来历的权威来源。改行为后在末尾追加一节：根因、改动、验证数字、已知限制。
- 结论要有证据：标定值写明怎么量的（IoU、轨迹命中率、md5），推测的要标“推测”，做不到的如实写。
- 规则按配置表数据驱动，不写死某一局的 prefab id / 层数。
- 按既有要求只解析 `--uid` 对应的自己；其他玩家的坐标不解析。
