# 任务：还原《超自然行动组》蜀道入口这一局的地图（以截图为准）

## 背景
- Unity 手游，服务端下发地图布局（protobuf 消息 GJIPJDLMBIB），我们已经解出并存在工作区。
- 关键文件：
  - `work/capture/layout.json` —— GJIPJDLMBIB 解码结果。**注意文件开头有一行 `===== ... =====` 的 dump 分隔头**，JSON 从第一个 `{` 开始，别直接 json.load。
  - `work/capture/rooms_fitted.json` —— 我之前对房间矩形/朝向的拟合结果（**很可能是错的**，仅供参考，不要当基准）。
  - `logs/shots/shot_213232.png` —— 这一局的游戏内地图截图（2844x1260），**这是 ground truth**。
  - `work/proto/schema.json` —— protobuf schema（82 类型），字段名是游戏内部名。
  - `work/capture/info.bin` —— 布局原始 protobuf（98,875 字节）。
- 玩家：小马1145 / 读枝 / 敛忤 / 晏老大的小弟（截图中 ①-④）。layout.json 的 field5 里也是这四个人，所以**数据确实属于这一局**。
- 坐标：Unity 约定，x 向右、z 向上（俯视），y 恒约 -200（基准高度，可忽略）。格子间距约 12.35 m。
- 房间 prefab 的 BoxCollider 例：`dg_passagea` size=(12.36, 8.39, 12.51) center=(6.10, 6.17) → 说明**轴心在角点**而不是中心。

## 我之前的失败
- 我把房间坐标当中心放 → 图散开、连不上
- 改成角点锚点 + `yaw+90 => +x→-z` 的映射后，28 条门连接里 25 条贴合，但整体形状仍与截图对不上
- 结论：坐标/旋转语义我还没搞对，不要再依赖我的拟合结果

## 你的任务
1. 读 `layout.json`，自己判断房间实体的坐标与旋转真实语义（哪些字段是位置/朝向/尺寸）。
2. 把截图当 ground truth：从截图里提取房间/走廊的像素布局，与房间数据配准。截图里有 4 个绿色玩家标记（①②③④）可以作为对应点。
3. 产出一张**与截图对得上**的地图 PNG，存到 `maps/claude_map.png`，并写一份简短说明（坐标怎么解释、如何验证、残差多大）。
4. 如果数据与截图确实矛盾（例如房间数量/相对位置根本对不上），请明确指出矛盾在哪，不要硬凑。

## 允许做的事
- 可以跑 Python：`/Users/xiaofeiwu/Documents/my-test/game/.venv/bin/python`（已装 numpy、opencv-python-headless、Pillow、UnityPy、zstandard）
- 可以读/写工作区文件、跑 bash、grep/glob
- 不要修改 `logs/shots/` 和 `game-data/` 里的原始数据
