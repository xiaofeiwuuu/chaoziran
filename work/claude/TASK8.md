# 任务：补画「木栈楼梯」+ 排查网页加载慢

## 背景
- 古蜀遗迹多层已经能画（`work/live/floors.py`、`basemap.py`、`live_map_v2.py`、`live_map_v2.html`），用户在用 8878
- 用户反馈两件事：
  1. **网页地图上缺“木栈楼梯”**（游戏里能看到楼梯/栈道的小图标）
  2. **网页地图加载慢**
- 对照图：游戏内截图 `logs/ingame_gushu_2.jpg`（2844x1260，带迷雾）；网页现状截图 `logs/web_gushu_now.png`
- 当前对局：spaceId **20879**（5 层：地面 / B1 1 间 / B2 26 间 / B3 10 间 / B4 4 间），数据在 `/tmp/live.pcap`（**已 236MB，还在增长**）

## 任务 A：补画楼梯
配置表里楼梯相关的 prefab（`UGC2PrefabConfig` 字段 1=id、2=名字、27=小地图贴图名）：
```
10075  二层楼梯                 ui_img_Room_PassageF1
800110 UN_ManorStairTile_MD    ui_img_Room_ManorStairTile1
800134 UN_ManorStairTile02_MD  ui_img_Room_ManorStairTile1
801010 UN_ManorStairTileNew    ui_img_Room_ManorStairTile1
802003 TS_CaveForkStairTile_Map ui_img_Room_TS_CaveForkStairTile01F
810173 YN_CaveForkStairTile_Map ui_img_Room_YN_CaveForkStairTile01
810195 YN_LongStairMapPre_Map  （无贴图）
600121 楼梯                     （无贴图）
```
要求：
1. 在布局包里检查这些 prefab 是否出现（当前局 20879 / 上一局 20773 都看），拿到它们的坐标/y/朝向/`EHDOEHGAENH` 类型
2. 按 `ui_img_Room_*` 贴图把它们画到对应楼层（贴图可能不存在于 `maps/room_tiles/`，需要从 bundle 导，方法见 `work/claude_map2` / `work/claude_props`）
3. 和游戏截图逐处对照：楼梯图标位置、朝向、大小是否一致；对不上就调整
4. 注意：这些 prefab 可能被现有的“8000xx 房间”判定误当成房间（尺寸/轴心不对）或直接跳过，检查 `floors.py`/`basemap.py` 的分类逻辑

## 任务 B：排查并优化“网页加载慢”
先量化，再优化，别瞎改：
1. 测：服务端从启动到能服务（`/tmp/live.pcap` 236MB，启动时要扫全文件？）耗时多少
2. 测：浏览器打开页面到地图出现，各阶段耗时（HTML / base.jpg 大小与解码 / SSE hello 116KB / 8000 点轨迹 / 迷雾计算）
3. 常见嫌疑点（自己验证）：
   - 启动时全量扫描 236MB pcap → 应改为“只扫尾部 + 复用最近布局缓存”，或把布局缓存到磁盘按 spaceId 命中
   - `hello` 里 3000 个轨迹点 → 可精简/LOD
   - base.jpg 每层 300~520KB，切层时才加载（确认是否预加载了所有层）
   - 迷雾逐帧重算整张大图 → 应按需/离屏/降采样
4. 给出优化前后对比数据（启动耗时、首屏耗时、切层耗时），并保证功能不变

## 验证
- 测试端口 **8879**（用户 8878 别动）
- 回放：`--replay /tmp/live.pcap --from 17:00:00 --pace 2 --loop`
- 截图：楼梯补画前后对照（同视野 vs 游戏截图）、迷雾/切层正常
- 文档追加 `work/live/README_v2.md`

## 约束
- 不改 `logs/*.jpg`、`/tmp/live.pcap`、`game-data/`
- 不破坏现有功能（多层、自动跟随、迷雾、物品筛选分档、宝箱已开、蜀道回归）
- 中文简短汇报：楼梯找到几处、画法、加载慢的真实原因与优化前后数字
