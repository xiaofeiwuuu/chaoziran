# 任务：支持第二关「古蜀遗迹」的多层地图（蜀道入口已完成，别弄坏）

## 现状
- 蜀道入口已能正确还原（`work/live/live_map_v2.py` + `basemap.py` + `live_map_v2.html`，跑在 8878 给用户用）
- 用户刚进了第二关「古蜀遗迹」，这关**有多层**，现在网页画不出来（房间数 0）

## 数据结构（我已经解出来，先自己复核）
- 最新布局包已从抓包提取：`work/capture/layout_20773.bin`（protobuf 原始 GJIPJDLMBIB，可用 `work/live/layout_parse.py` 的 `decode_bytes` 解）
- spaceId = **20773**，areas（`POBAKKDMNIK`）= **44** 个房间
- **没有 `CPHMHCPHKIN`（门连接表）** —— 所以蜀道那套“靠门列表找房间”的逻辑在这里得到 0 间房，必须换判定方式：
  - 房间实体 = `EHDOEHGAENH == 40` 且 prefab 在 8000xx 家族（我已验证 44 个，与 areas 数量一致）
- 44 个房间的 prefab 分布（名字来自 UGC2PrefabConfig）：
  ```
  800009 DG_PassageD  ×9     800010 DG_PassageE ×7     800011 DG_PassageF ×4
  800006 DG_PassageA  ×4     800007 DG_PassageB  ×4     800012 DG_plateCRoom ×4
  800008 DG_PassageC  ×4     800015 DG_Stash     ×2     800016 DG_StoreroomB ×2
  800004 DG_MainRoom  ×1     800005 DG_Nuclear   ×1     800002 DG_HoleRoom   ×1
  800001 DG_ComputerRoom ×1
  ```
- **多层信息在 y 坐标**：
  - 房间实体按 y 分两簇：**y≈-100（38 间）**、**y≈-108（6 间：Stash×2、plateCRoom×2、PassageB、PassageE）**
  - 全部实体 y 分布：100(865)、-100(326)、0(170)、-108(95)…；道具/陷阱等也在各自层
  - 本局玩家（uid 27042035）的 y 实测簇：**2（60 次）**、**-100（36 次）**、偶尔 9/21/23、-108、-200
- 贴图：`maps/room_tiles/ui_img_Room_<Name>.png` 已有 PassageE / PassageF1 / HoleRoom / HoleRoom1 / HoleRoom2 / ComputerRoom 等（缺的自己从 bundle 导，方法见 `work/claude_map2` 与 `work/claude_props`）
- 抓包：`/tmp/live.pcap`（15:47:28 有这关的布局包；文件还在增长，用户可能还在玩）

## 需求
1. **自动识别关卡类型**：
   - 有 `CPHMHCPHKIN` 门列表 → 按蜀道那套（现有逻辑，别改坏）
   - 没有 → 按 `EHDOEHGAENH==40` + 8000xx prefab 判房间
2. **多层渲染**：
   - 按房间 y 分组成楼层（先按实际数据聚类，不要硬编码层数）；每层单独生成底图
   - 前端楼层切换：楼层标签（如 “地面 / 地下1层 / 地下2层” 或 “1F / B1 / B2”，按 y 从高到低命名），点一下切到那层
   - **自动跟随玩家所在层**：根据玩家当前 y 自动切到对应楼层（可在 HUD 显示“当前层”），手动切换后短暂优先手动（比如 10 秒或直到下次换层）
   - 道具/宝箱/陷阱/土堆按各自 y 归到对应层，只在该层显示
3. **新房间类型要能画**（PassageE / PassageF / plateCRoom / HoleRoom / ComputerRoom 等）：
   - 占地格数未知：优先从贴图尺寸推（248px = 1 格），或用 prefab 的 BoxCollider（`work/claude_props/render_prop.py` 里有读 prefab 的代码可借）
   - 用层内房间之间的相邻关系（位置+朝向）验证是否拼得上；拼不上就调整轴心/旋转，像之前修蜀道那样
   - 门洞封堵规则同样适用（`EHDOEHGAENH==100` 的实体，`basemap.py` 已实现，确认新层也能用）
4. **蜀道入口回归**：用 15:32 那个布局（spaceId 21525）回放，确认和现在完全一样（房间 25、底图不变）
5. **测试与交付**：
   - 测试端口 8879（用户在 8878）
   - 回放 `--replay /tmp/live.pcap --from 15:47:00 --pace 1 --loop`
   - 截图：每层底图各一张 + 页面切层效果 + 自动跟随（放在 `logs/`）
   - 文档：`work/live/README_v2.md` 追加“古蜀遗迹多层”章节（楼层判定、房间判定、已知限制）

## 约束
- 不要破坏现有功能（SSE、物品筛选/分档、宝箱已开、缩放拖拽、底图缓存）
- 不改 `logs/`、`game-data/`、`/tmp/live.pcap`
- 若某层数据不足以判断（比如地面层没有房间实体），如实说明并给出你能确认的部分
- 中文简短汇报：楼层怎么判的、每层几间房、哪些房间类型补齐了、还差什么
