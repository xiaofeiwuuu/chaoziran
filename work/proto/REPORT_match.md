# 对局抓包解码：cmd 852 / UGCScene（场景实体属性同步）

样本：`work/capture/match_frames/f00..f11_*.bin`（zstd 解压后的 transport payload，12 帧）。
工具/Schema：`work/proto/{decode.py,schema.json,decode_match.py,scan_cmds.py}`，
IL 证据：`work/proto/evidence_match.txt`。

---

## 0. 结论速览

| 问题 | 结论 |
|---|---|
| 这是什么消息？ | 12 帧里 **11 帧是 `JJHDEAHPLBN::UGCScene` = cmd 852**（channel 3），消息类 = **`JNEHOJNBJPA`**（场景实体 targetModify 批次）；剩下 1 帧是 `UGC2VoiceRecording` = cmd 858（语音 URL 列表）。 |
| 前 4 字节 `00 03 03 54` 是什么？ | **`ushort BE channel=3` + `ushort BE cmd=0x0354=852`**（不是 cmd 字段）。证据：transport 收到包先读这 4 字节做 `(channel<<16)|cmd` 并特判 `channel==3 && cmd==852`（`LDDLCDLHKGN::BDBKBDADEBP`，见 evidence [A][B]）。`0x20 <tick>` 才是 protobuf 的第一个字段。 |
| **68 条记录是什么？** | f02 帧里 68 条 = **68 个实体的属性变更记录**（`LNBBKEHAEEE`）：`{62×MoveItem, 3×Actor, 3×GameState}`，每条含 1..N 个属性（`JJHEEKENPFD`）。**不是布局**，是运行期"实体属性/状态同步"（移动道具的位置/朝向/缩放/价值、Buff、技能、队伍状态…）。 |
| attrs 里 1/2/3 的语义？ | `JJHEEKENPFD`：**tag1 = 属性 id（枚举 `LOCNFMJMODF`：Position=1, Rotation=2, Scale=3, HP=31, GameStatus=13, … UGC2PrefabId=307）**；**tag2 = 定点 scale（除数）**；**tag3 = `long[]` 原始定点值**；tag4 = `byte[]`（子消息，如背包）。 |
| 有没有坐标？ | **有，且是精确世界坐标**：`Position`(1) 属性 = `long[] / scale`，scale=1000 → **米**。证据：`HDLOBBEFGHC::DPEHLJNLJOO` 里 `long[2]/1000f, long[3]/1000f, long[4]/1000f → Vector3`（evidence [F]）；12 帧共 **64 条 Position**，范围 x∈[-31.32, 50.17]、y∈[-200.01, 6.50]、z∈[-73.18, 95.18] 米。另：`Scale` 属性 `/100`（1.0 正常），`Rotation` 是四元数 `/10000`（w=1.0）。 |
| 那布局包在哪？ | 这批**不含**布局：0 条 `UGC2PrefabId(307)`（spawn 用）、无区域列表。布局是 `GJIPJDLMBIB`（tag15 实体列表 / tag33 区域盒），客户端经**独立 RPC 连接**（`LBNMINFDGJJ`，RPC module=**22**, cmd=**16**）请求，响应 `NBIGNJPAHJL{field1=byte[]}` 是 **ZIP 压缩的 GJIPJDLMBIB**（`ZipHelper::UnZipBytes` = `System.IO.Compression.ZipArchive`）→ 解压后 `GJIPJDLMBIB::Unmarshal`。见 §5。 |

---

## 1. 帧头与 cmd（证据链）

transport 接收函数（每个 netType 实现各有一份）：

```
# LDDLCDLHKGN::BDBKBDADEBP(byte[], int) -> void
IL_000c: ldarg.1 ; ldc.i4.0 ; ldelem.u1 ; ldc.i4.8 ; shl     ; ldarg.1; ldc.i4.1; ldelem.u1; add   → h0
IL_0016: ldarg.1 ; ldc.i4.2 ; ldelem.u1 ; ldc.i4.8 ; shl     ; ldarg.1; ldc.i4.3; ldelem.u1; add   → h1
IL_0020: ldloc.0 ; ldc.i4.s 16 ; shl ; ldloc.1 ; or          ; (channel<<16)|cmd
IL_0030: ldloc.0 ; ldc.i4.3 ; ceq ... ldloc.1 ; ldc.i4 852   ; 特判 channel==3 && cmd==852
```

即 payload = **[BE u16 channel][BE u16 cmd][protobuf]**。样本：
`00 03 | 03 54 | 20 d3 04 32 ...` → channel=3, cmd=852 (`JJHDEAHPLBN::UGCScene`)，body 第一个字段 tag=4(0x20) 是 tick。

cmd 枚举（`JJHDEAHPLBN`）：`UGCScene=852`、`UGCMove=851`、`UGCHold=853`、`UGCUI=854`、`UGC2VoiceRecording=858`、
`SceneSync=850`、`SpaceSceneSync=111`、`ClimbingSceneSync=120`。

---

## 2. 消息类（cmd 852）

schema 已扩展（`work/proto/schema.json`：82 types / 551 fields / 32 enums，0 校验冲突）：

```csharp
class JNEHOJNBJPA {                 // MsgUGCScene, 6 声明字段（2 个是派生 count，无 tag）
    uint  GKIPPBNACMN;              // tag 4  —— tick / 版本号（服务端帧号）
    uint  OLNGDFBPGGO;              // tag 5  —— 未用/保留（样本里恒缺省）
    LNBBKEHAEEE[] IPHHIBLGEOL;      // tag 6  —— 实体属性变更记录列表  ★
    uint[] KGHDONLJCDP;             // tag 7  —— 被移除(despawn)的实体 id 列表（packed uint）
    // JALDBFGJODE / MGANMHPIBBP = 上面两个数组的 Count（Unmarshal 时派生，无 tag）
}
class LNBBKEHAEEE {                 // 一条记录 = 一个实体
    uint  MGANIJPOKGJ;              // tag 1  —— 运行期实体实例 id（1005xx）
    ulong GBKPIAPPCME;              // tag 2  —— Item/MoveItem: 布局实体 id（来自 GJIPJDLMBIB.KMMNMELFDOI）；Actor: uid
    JGFHGHBCKEM HNBAFLEAHAE;        // tag 3  —— 实体种类枚举
    JJHEEKENPFD[] CEHIKADCFOG;      // tag 4  —— 属性变更列表
    uint  PPBLNEKMIEB;              // tag 5  —— 保留/未用
}
class JJHEEKENPFD {                 // 一条属性
    LOCNFMJMODF HHNFGDKELPA;        // tag 1  —— 属性 id（枚举，Position=1 ...）
    uint  LDIPJIKLJFH;              // tag 2  —— 定点 scale（除数，通常 100 / 1000 / 10000）
    long[] JHBODKBIJPF;             // tag 3  —— 原始定点值（packed varint int64，符号为二补码）
    byte[] MAFBGJDPKPH;             // tag 4  —— 二进制子消息（如背包/商店），仅 Unmarshal 有
    // LIDKKOAFBMM(uint) = JHBODKBIJPF.Length 派生，无 tag
}
```

两个枚举成员名在元数据里**未混淆**（直接给出语义）：

* `JGFHGHBCKEM`（实体种类，17 项）：`Item=1, MoveItem=2, Buff=3, Actor=4, Team=5, Group=6, Layer=7, Effect=8, BatchProcess=9, LocalKV=10, GameKV=11, GlobalKV=12, GameState=13, NPC=14, Skill=15, UI=16`
* `LOCNFMJMODF`（属性 id，~470 项）：`Position=1, Rotation=2, Scale=3, CanMove=4, Exp=5, LifeState=6, Speed=7, UI=8, …, GameStatus=13, …, HP=31, …, Owner=14, BuffState=15, Move=16, …, ObjValue=41, …, RoomGroup=130, …, UGC2PrefabId=307`

处理器 `HDIHAJCKBAJ::GDNKAJHELHF(JNEHOJNBJPA,int)`（注册到 `SceneRecordManager::OnUGCScene`）：

```
NHPCAPJMHDF.Instance.GKIPPBNACMN = msg.GKIPPBNACMN;           // tick
for (i in 0..msg.IPHHIBLGEOL.Length)  NHPCAPJMHDF.DIGHDLJKJOB(msg.IPHHIBLGEOL[i]);   // 逐实体应用
for (i in 0..msg.KGHDONLJCDP.Length)  NHPCAPJMHDF.KMPCMKDCMJE(msg.KGHDONLJCDP[i]);   // 移除实体
```

`DIGHDLJKJOB(LNBBKEHAEEE)` 按 `kind` 的 switch 分发：`Item/MoveItem` 同一分支
（查 `FOOEAJILDEE` 字典，没有就用属性 307 的 PrefabId spawn，否则用 tag2 的布局实体 id 反查
`MCOEAHEDKEH` 拿 config id），`Actor/Team/Buff/Skill/GameState/...` 各走各自分支 → 最终落到
`DOOCDNGIFJB::HOGGLGFAFHI(record,bool)` 应用属性。

---

## 3. 这 68 条记录到底是什么（f02 拆解）

f02（tick=695）= 68 条记录：**62 MoveItem + 3 Actor + 3 GameState**，
属性直方图：`Position×16, Rotation×15, Scale×15, ObjValue×15, Move×1, Speed×1, LeftTime×1,
GameStatus×1, Grounded×2, SurvivalInfo×1`。

即：**一批"可移动道具"（moveItem）的初始/变更状态**——每条记录给某个道具设置
旋转（四元数）、缩放（1,1,1）、价值（ObjValue: 150/30/3/20/24/12/6…）、以及后续的
**世界坐标 Position**；另外夹带 3 条玩家角色（Actor）和 3 条 GameState 状态。

典型记录（`match_decode.txt` f02）：

```
[00] runtimeId=100526 layoutEntityId=25149 kind=MoveItem
     attr Rotation  scale=10000 raw=[0, 0, 0, 10000]     -> [0.0, 0.0, 0.0, 1.0]
     attr Scale     scale=100   raw=[100, 100, 100]      -> [1.0, 1.0, 1.0]
     attr ObjValue  scale=100   raw=[15000]              -> [150.0]
...
[45] runtimeId=100526 layoutEntityId=25149 kind=MoveItem
     attr Position  scale=1000  raw=[36707, -199932, -66424] -> [36.707, -199.932, -66.424]
```

**这是状态同步，不是布局**，三点证据：

1. 全部 12 帧共 276 条记录中，`UGC2PrefabId(307)` 属性出现 **0 次**——spawn/创建 prefab 走
   `DIGHDLJKJOB` 的 307 分支，这批没有任何 spawn 记录；实体都"已经存在"（客户端先由
   `GJIPJDLMBIB` 的实体列表创建）。
2. MoveItem 记录的 tag2 `GBKPIAPPCME` 值（25136..25163 等）**是布局实体 id**：
   `HDLOBBEFGHC::IMPMAOGFOLI(uint layoutId, uint runtimeId)` 用
   `NHPCAPJMHDF::EDDFBKJFHHE(layoutId) -> MCOEAHEDKEH` 反查布局实体，`MCOEAHEDKEH.GBKPIAPPCME`
   就是 `GJIPJDLMBIB.KMMNMELFDOI` 里的 id。→ **说明布局包在这批之前已经收到**。
3. f04/f05 帧携带 `removed_ids`（100501-100504、100541-100543）——实体删除列表，纯运行时生命周期。

12 帧逐帧概览：

| 帧 | cmd | tick(=GKIPPBNACMN) | 记录 | 实体种类 | 主要属性 | removed |
|---|---|---|---|---|---|---|
| f00 | 852 | 595 | 21 | Actor 18, Team 3 | ActorBag, Cabinet, JetpackStat, NightVisionBag, Shop, Dash, UI, RecoveryPercent | — |
| f01 | 858 | — | — | (语音资源列表) | — | — |
| **f02** | 852 | 695 | **68** | **MoveItem 62**, Actor 3, GameState 3 | Position16 Rotation15 Scale15 ObjValue15 … | — |
| f03 | 852 | 696 | 30 | MoveItem 26, Actor 3, GameState 1 | Position14 Grounded13 … | — |
| f04 | 852 | 776 | 27 | Buff 11, Skill 12, Actor 3, GameState 1 | BuffState, SkillBase/CoolTime/CooldownCoe, FruityRoboTransform | 100501-100504 |
| f05 | 852 | 802 | 26 | Buff 10, Skill 12, Actor 3, GameState 1 | 同上 | 100541-100543 |
| f06 | 852 | 1095 | 22 | Actor 11, MoveItem 9, GameState 2 | Position6, TeleporterBtnCD/State, HydraulicSwitch | — |
| f07-f11 | 852 | 1121/1124/1125/1126/1127 | 17/16/16/16/17 | Actor 8-9, MoveItem 7, GameState 1 | Position5-6, Move, Power, Rotation, Speed | — |

坐标统计（64 条 Position，全部 scale=1000，单位米）：
`x∈[-31.32, 50.17]  y∈[-200.01, 6.50]  z∈[-73.18, 95.18]`。
y 集中在 **-199.9**（9 条）与 2.3 附近 —— 前者像是某层地板高度（地图有 -200m 下层），后者是
出生层；总之是**可信的连续世界坐标**（不是 100/1000 混用导致的乱值）。

---

## 4. attrs 语义与坐标证据

1. **属性 id 用枚举，未混淆**：`LOCNFMJMODF.Position=1 / Rotation=2 / Scale=3`。
2. **定点换算**（同一套"int64 + scale"编码，与场景 transform 的 wire5 float×100 是两种不同编码）：
   - `HDLOBBEFGHC::DPEHLJNLJOO(JJHEEKENPFD)`：
     `Vector3(long[2]/1000f, long[3]/1000f, long[4]/1000f)`，前两个 long 作为 uint 参数使用
     → 位置（米），scale 字段=1000；
   - `DOOCDNGIFJB::BICLJPNJFDP(LNBBKEHAEEE)`（调试字符串）对每个属性打印
     `value * 1.0f / LDIPJIKLJFH` → **tag2 就是"除数/精度"**（Position 1000、Scale 100、
     Rotation 10000 四元数）；
   - `Scale` 样本 `[100,100,100]/100 = (1,1,1)`；`Rotation` `[0,0,0,10000]/10000 = (0,0,0,1)`。
3. 坐标样例（f02）：
   `(36.707,-199.932,-66.424) (41.101,-199.886,-73.180) (-29.716,2.332,94.624)
   (50.169,-199.870,11.469) (-1.952,-199.976,-18.100) ...`（共 64 条，见 `match_decode.txt` AGGREGATE 段）

> 注意两种坐标编码并存：
> * **场景物件摆放**（`MCOEAHEDKEH.HOCJJPLIFDP` / `ALGJAAOLALO.Pos`）→ `DJEMNPPNBAJ`：3×float，wire5 zigzag，`round(v*100)`；
> * **属性同步 Position**（本条消息）→ `JJHEEKENPFD.JHBODKBIJPF`：3×int64，普通 varint，`/scale`（1000）。
> 解码时两者不要混用。

---

## 5. 布局包在哪？（不在 852 里）

这批 852 是**属性/状态同步**，布局（地图几何 + 房间区域 + 实体列表）走另一条路径：

```csharp
// 1) 进图前请求地图数据（独立 RPC 连接 LBNMINFDGJJ，不是游戏 channel）
INFBPBDBHMH::DCJBLIPCIIL(JKMEFIGOPCK req, Action<NBIGNJPAHJL,int> cb):
    ldsfld PNNJAPCNNCK::AIIOBICPPJO          // LBNMINFDGJJ = RPC transport
    ldc.i4.s 22 ; ldc.i4.s 16                // (module=22, cmd=16)
    CPPHJGNCIMI(module, cmd, req, cb)        // 日志格式 "[RPC] message too large ... module={0} cmd={1}"

// 2) 响应 → 解 ZIP → GJIPJDLMBIB
DOJCPBNLOOJ/FDFDEDJFHJN::ONLKFBGJAJD(NBIGNJPAHJL resp, int err):
    new GJIPJDLMBIB()
    bytes = ZipHelper::UnZipBytes(resp.OAHJMENDNEH)          // NBIGNJPAHJL 字段1 = byte[]
    FBJOEFHOEAH::JILKKNDIDFB(GJIPJDLMBIB, bytes)             // 内部 obj.Unmarshal(bytes,0,len)
```

关键点：

1. **RPC 连接是独立的**：`LBNMINFDGJJ::KGIFGGCBENK(string addr, …)` 会把 `addr` 按
   `'/'`、`':'` 拆成 **ip:port** —— 说明 RPC 服务器地址/端口来自登录/房间配置，**不一定是 6350**；
   对局内 852 走的是另一条 transport（`PNNJAPCNNCK::ACICIJLMKJB`，`OENAAKLFAOD` 系）。
   （DLL 里没有硬编码 6182/6350，端口来自配置，所以要从抓包里找这个独立连接的 5 元组。）
2. **布局 payload 是 ZIP**：`ZipHelper::UnZipBytes(byte[])` 使用
   `System.IO.Compression.ZipArchive`（ZIP，magic `PK\x03\x04`，内部 Deflate），
   不是 zstd/gzip；解压出来的字节才是 `GJIPJDLMBIB`（tag1=spaceId ulong, tag15=实体列表
   `MCOEAHEDKEH`, tag33=区域盒 `AJOKJHNCMBN`）。
3. 备选 cmd（若 UGC 模式之外的场景）：`SceneSync(850)` / `SpaceSceneSync(111)` /
   `ClimbingSceneSync(120)` 也是"场景数据"候选，同样可能是 GJIPJDLMBIB 直传（无 ZIP）。

### 下一步定位方法（已备好工具）

```bash
# 1) 抓全量（别只抓 6350）：运行时抓所有 UDP/TCP，进图前后各 30s
# 2) 扫 (channel,cmd) 分布 + 自动找布局包（支持 pcap / 原始 payload / match_frames 目录）
.venv/bin/python work/proto/scan_cmds.py <capture.pcap>
#    - 打印 (channel,cmd) 直方图（channel=3,cmd=852 = 已确认的属性同步）
#    - 自动扫描 payload 里的 ZIP magic → 解压 → 尝试 GJIPJDLMBIB，命中会输出
#      "*** LAYOUT CANDIDATE: {spaceId, entities, regions}"
#    - 若 pcap 还带 JeUdp 帧头（README 说的 0x0a 偏移），会尝试多偏移找 header
# 3) 若已拿到 ZIP/裸 GJIPJDLMBIB 字节：
.venv/bin/python work/proto/decode.py --type GJIPJDLMBIB payload.bin
#    期望看到 NCJFJOMJNMB(spaceId)、KMMNMELFDOI(实体列表,带 pos/rot/scale)、POBAKKDMNIK(区域盒)
```

> 如果扫描发现 cmd=16/module=22 的 RPC 帧（4 字节头 = module<<16|cmd 也不一定，RPC transport 的
> 帧格式与游戏 channel 不同），优先看它们：RPC 帧的 payload 里应有 `NBIGNJPAHJL{tagn1=byte[]}`，
> 再解 ZIP。也可以直接对整帧搜 `PK\x03\x04`。

---

## 6. schema / 解码产物

* `work/proto/schema.json`：新增 `JNEHOJNBJPA / LNBBKEHAEEE / JJHEEKENPFD` 及 2 个枚举
  （`JGFHGHBCKEM` 17 项、`LOCNFMJMODF` ~470 项），并把**枚举成员名**写进 `enums` 段
  （Unmarshal IL 反推，0 校验冲突：82 types / 551 fields / 32 enums）。
* `work/proto/decode_match.py`：解 12 帧 → **`work/proto/match_decode.txt`**（逐帧、逐记录、
  属性名/原始定点值/换算后浮点/二进制子消息十六进制 + AGGREGATE 坐标统计）。
* `work/proto/scan_cmds.py`：在任意 pcap/原始 payload 里找布局包（含 ZIP 处理）。
* `work/proto/evidence_match.txt`：本报告引用的 IL 片段（transport 帧头、cmd 852、消息类、
  枚举、handler、坐标换算、id 反查、RPC+ZIP 布局链路）。

复现：

```bash
.venv/bin/python work/proto/extract_schema.py            # 重新生成 schema.json
.venv/bin/python work/proto/decode_match.py             # -> match_decode.txt
.venv/bin/python work/proto/show_evidence_match.py > work/proto/evidence_match.txt
```

---

## 7. 不确定项

1. **RPC 端口未确认**：`LBNMINFDGJJ` 的 ip:port 来自运行时配置字符串，DLL 里无硬编码；
   本次提供的 12 帧全部来自游戏 channel（channel=3），没有 RPC 帧，所以布局包不在样本内。
   需要"抓全量 + 进图前开始抓"再跑 `scan_cmds.py`。6182 只是题面猜测，DLL 里查不到这个常量。
2. **f02 的 62 个 MoveItem 是否对应"可搬运道具"还是"掉落物"**：从枚举名 `MoveItem` 和属性
   （Position/Rotation/Scale/ObjValue/Move/Speed）看是"可移动道具"，具体业务名需结合 cfg 表
   （`UGC2PrefabConfig` 等 bin 是特殊容器，`cfgparse.py` 解析失败，未展开）。
3. `OLNGDFBPGGO`(tag5)、`LNBBKEHAEEE.PPBLNEKMIEB`(tag5) 在样本里恒缺省，语义未定（保留位）。
4. `JJHEEKENPFD.MAFBGJDPKPH`(tag4 byte[]) 是仅下行（MarshalTo 不写）的字段，内容为嵌套
   protobuf（如 ActorBag/Shop），本次只按 hex 展示，未展开其内部 schema。
5. 坐标 y≈-200 的 9 条 Position 可能是"下层地板/掉落点"，也可能是初始未落地；需要结合场景
   layout（GJIPJDLMBIB 实体位置）对比确认，本次没有布局包无法交叉验证。
