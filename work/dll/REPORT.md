# 热更 DLL 分析报告：蜀道入口 / Climbing 模式的地图数据来源

分析对象：`apk_extract/dlls/` 下 19 个 HybridCLR 可读程序集（重点 `UpdateScript_500.dll`，30 MB / 19,473 类型 / 164,392 方法）。
工具：`dnfile` + `dncil`（均已安装于 `.venv`）。全部证据可由 `work/dll/analyze_map_data.py` 复现，原始输出见 `work/dll/evidence.txt`。

> 一句话结论：
> **客户端没有"用种子本地生成房间布局"的代码；房间/区域的静态几何由客户端按 mapId 加载固定资源（ClimbingMapConfig/building + 手工房间），而"这一局里道具/宝箱/实体摆在哪"由服务端下发（客户端只做 Unmarshal + 实例化）。**
> `fixRandomIndex` 与地图无关，它是"穿衣说话(ClothSpeak)"的 GM 调试参数。

---

## 0. 工具链与可复现性

| 文件 | 作用 |
|---|---|
| `work/dll/build_cache.py` | 用 dnfile **一次性**解析 DLL（30 MB 约 35–40 s），导出 `#US/#Strings/#Blob` 原始堆 + TypeDef/Field/MethodDef/MemberRef/TypeRef/MethodSpec/Param/FieldRva/**Constant** 表到 pickle 缓存 |
| `work/dll/dlib.py` | 轻量分析库：RVA↔文件偏移、名字解析（含嵌套类型/签名）、`#US` 字符串索引、**IL 反汇编（dncil，含异常处理段）**、按 4 字节 token 在 `.text` 全量扫描并定位所属方法体（先字节扫描、再只反汇编候选方法，秒级） |
| `work/dll/dump_type.py` | 任意类型/方法转储 |
| `work/dll/analyze_map_data.py` | 本报告全部证据的一键复现脚本 → `work/dll/evidence.txt` |
| `work/dll/cache/*.pkl` | 19 个 DLL 的元数据缓存（UpdateScript 约 30 MB） |

复现：
```bash
.venv/bin/python work/dll/build_cache.py apk_extract/dlls/UpdateScript_500.dll work/dll/cache/UpdateScript_500.pkl
.venv/bin/python work/dll/analyze_map_data.py > work/dll/evidence.txt
```

反混淆提示（重要）：该 DLL 的类型/方法名被混淆，但
1. `DataConfig.*`、`Climb.Gameplay.*`、`Douyin.Game.*` 等**未混淆**；
2. **枚举成员名、协议 cmd 名全部保留**（native 互通需要），例如 `JJHDEAHPLBN` 的 `ClimbingSceneSync=120`；
3. `UpdateScript_500.dll` 内嵌了 Unity 生成的 `UnitySourceGeneratedAssemblyMonoScriptTypes_v1`（`TypesData` 447,781 B，`TotalTypes=15504`，`FilePathsData` 623,286 B，`TotalFiles=8042`），里面是**混淆前的原始类型名**（`cmdmsg|MsgMapInfo`、`cmdmsg|MsgClimbingSceneData`、`Je.Base.Net|MsgGCClimbingSceneEvent` …）。它按"源文件"分组，与 TypeDef 顺序**无相关性**（Spearman≈0.007），因此不能直接 name→TypeDef 反查；但它证明了消息类原始名，也给出了全部原始文件名路径（如 `Assets\Script\Modules\StoryGame\...`）。

---

## A. `fixRandomIndex` 的来源 —— 与地图无关，是 GM 调试参数

### A1. 打印该字符串的唯一方法

`ldstr "[ClothSpeakMod] TryPlay skinid:{0} type:{1} targetId:{2} seed:{3} fixRandomIndex:{4}"`
→ 类型 `LCIFIKCHDFL`（穿衣/皮肤说话），方法 `HKAOCDFKBDE(OADDHEBMOFI, uint, uint) -> bool`：

```
# LCIFIKCHDFL::HKAOCDFKBDE(OADDHEBMOFI, uint, uint) -> bool
IL_0042: call    method LMPDAHGJAJH::HMDNEDCANLI() -> CHJFAIMOFKF      // GameManager.Instance
IL_0047: brtrue.s 76
IL_0049: ldc.i4.m1                                                      // fixRandomIndex 默认 -1
IL_004a: br.s    86
IL_004c: call    method LMPDAHGJAJH::HMDNEDCANLI() -> CHJFAIMOFKF
IL_0051: ldfld   field  CHJFAIMOFKF::OEEPMBKNLBJ                        // <== fixRandomIndex 字段
IL_0056: stloc.0
IL_0057: ...
IL_0067: ldstr   "[ClothSpeakMod] TryPlay skinid:{0} ... fixRandomIndex:{4}"
...
IL_00b8: call    method LCIFIKCHDFL::LBLABMBPHHH(uint) -> uint           // 用 seed 算一个候选下标
IL_00bd: ldloc.0                                                        // fixRandomIndex
IL_00be: call    method DataConfig.ClothSpeakModConfigTable::GetByParm(uint,uint,uint,uint,int) -> DataConfig.ClothSpeakModConfig
```

即：`ClothSpeakModConfigTable.GetByParm(skinId, type, targetId, seedHash, fixRandomIndex)` —— `fixRandomIndex` 只是"固定随机档位"的**查询参数**，`-1` 表示不固定。

### A2. 该字段的所有写入点（`find_field_accessors(147331)`）

| 位置 | 操作 | 语义 |
|---|---|---|
| `CHJFAIMOFKF::.ctor` | `stfld` `ldc.i4.m1` | 初始化为 **-1**（不固定） |
| `FpsTool::OnGUI` | `stfld` `int.Parse(FpsTool::IOEDIMDGDNE)` + `ldstr "设置成功"` | **调试/GM 面板**里手工输入数字覆盖 |
| `LCIFIKCHDFL::HKAOCDFKBDE`、`DOOCDNGIFJB::OFCOKBIAJLI`、`IKAKNLCEFEI::POGONEIBLBN/AFJCJDLLCJF` | `ldfld` | 只读消费 |

`FpsTool::OnGUI` 片段：
```
IL_1c2d: call     UnityEngine.GUILayout::Button(...)
IL_1c32: brfalse.s
IL_1c34: call     LMPDAHGJAJH::HMDNEDCANLI() -> CHJFAIMOFKF
IL_1c3a: ldfld    FpsTool::IOEDIMDGDNE            // 输入框文本
IL_1c3f: call     System.Int32::Parse(string)
IL_1c44: stfld    CHJFAIMOFKF::OEEPMBKNLBJ        // <== 写入 fixRandomIndex
IL_1c49: ldstr    "设置成功"
```
**结论**：`fixRandomIndex` 来自本地 GM 调试字段（默认 -1，仅 `FpsTool` 调试 UI 可写），不是网络消息、不是 `Random.Range`、也不是配置表。**Confidence: 高**。
（`MapFixRandConfig` 是另一件事：表里每行只有一个 `Id` 字段、111 条；在本 DLL 里 `GetById/GetAll/LoadAt` 除自身内部调用外**没有任何 IL 调用方**，说明它不是客户端"种子→布局"表。Confidence: 中，可能有反射/外部调用。）

---

## B. `SetGameMapData` / `mapData` 的设置方 —— 走网络"切空间"流程

### B1. 字符串 `"SetGameMapData 重新请求地图数据 old{0}->new{1}"`

唯一方法：`CHJFAIMOFKF::NAMNFODOAHI(LOJMDJODNMI spaceLabel, bool needTip, System.Action callBack)`（`CHJFAIMOFKF` = 游戏主管理器，继承 `LMEPAJFFGAD` 网络模块基类）。
它不是"设置地图数据"，而是**场景/空间切换检测**：当 `GameManager.LCCIEGLJANB()`（当前 `GJIPJDLMBIB` 空间数据）的 `NCJFJOMJNMB`（space id）与传入 `spaceLabel.NCJFJOMJNMB` 不同时，打印该日志并**重新向服务端请求地图数据**：

```
IL_007f: ldstr "SetGameMapData 重新请求地图数据 old{0}->new{1}"
IL_00b6: call  Log::Error(object[])
IL_00bb: call  LMPDAHGJAJH::ABGMLLEIAMB() -> DOJCPBNLOOJ          // 网络连接管理器
IL_00c0: ldloc.0; ldfld LOJMDJODNMI::NCJFJOMJNMB                     // new spaceId
IL_00cb: ldsfld LMPDAHGJAJH::GIPPJOCMPNO
IL_00d0: callvirt KOEDNNEGGDD::GPHHEBNGAJK() -> ulong
IL_00d7: ldftn  CHJFAIMOFKF/HJDGLAJKHOP::HIEFCHOEDBG(OGICIEPDONM)  // 回调
IL_00ed: ... LOJMDJODNMI::ACOLFNGKECM
IL_00f8: callvirt DOJCPBNLOOJ::KANFPEHMGMJ(ulong, ulong, bool, Action<OGICIEPDONM>, bool, uint, uint)
```

回调落地：
```
# CHJFAIMOFKF/HJDGLAJKHOP::HIEFCHOEDBG(OGICIEPDONM) -> void
IL_0042: ldarg.1
IL_0048: call   CHJFAIMOFKF::FNDFEPMLBPI(GJIPJDLMBIB) -> void        // <== 把服务端空间数据写入 GameManager
IL_0053: call   CHJFAIMOFKF::LCCIEGLJANB() -> GJIPJDLMBIB
IL_0063: stfld  field GJIPJDLMBIB::ACOLFNGKECM                        // 记录 new spaceLabel 的 ACOLFNGKECM

# CHJFAIMOFKF::FNDFEPMLBPI(GJIPJDLMBIB) -> void
IL_0003: stfld  field CHJFAIMOFKF::MMMPJIPMOGG                         // 保存整包"空间/场景数据"
IL_0017: ldfld  field GJIPJDLMBIB::NCJFJOMJNMB
IL_001c: stfld  field CHJFAIMOFKF::IAPBLKNLPMG                        // 当前 spaceId
```
`GJIPJDLMBIB` 是有 **38 个字段**、包含 20+ 个 `List<...>` 的"空间/场景数据包"（`NCJFJOMJNMB`=spaceId、`ACOLFNGKECM`、`KMMNMELFDOI List<MCOEAHEDKEH>`、`POBAKKDMNIK List<AJOKJHNCMBN>`…），且它自己带 `FNMFCIKDGIO(byte[],int,int)/GKDEKMCHECF(byte[],int)/HDHCHLPBICC()/GBFMGNHMGFK()` = **Unmarshal/MarshalTo/Size/Clear**，即从服务端字节流反序列化得到。
⇒ "地图/场景数据"是**服务端下发的对象**，客户端只是接收并保存。

### B2. `mapData` 字面字段与日志
- 唯一名为 `mapData` 的字段：`CustomRoomSetMapUI/MCEMNGHOECF/DIMBCPKIFBP::mapData`（`uint`，自定义房间设置 UI 的闭包捕获变量），与关卡布局无关。
- 带 `pType:{0} | mapData:{1} | curCreationId:{2} | matchCreationId:{3}` 的字符串是
  `"无尽模式清理 pType:{0} | mapData:{1} | curCreationId:{2} | matchCreationId:{3}"`
  → `CHJFAIMOFKF::LHFDMEEBHPD(GDDNLFNOBBP, int)`（**无尽模式**清理日志）。这里的 `mapData` 是个 int 序号/索引，不是布局 blob。

**结论**：不存在"客户端构造 mapData"的路径；蜀道入口这类场景的 map/scene 数据（含区域、实体列表）来自服务端，客户端收到后 `FNDFEPMLBPI` 落地。**Confidence: 高**（调用链完整）。

---

## C. `MsgClimbingSceneData` / `MsgMapInfo` 的字段定义

### C1. 这 19 个可读 DLL 里**没有**以这些名字定义的类型
对 19 个 DLL 的 TypeDef/TypeRef/字段/方法做了全量名字搜索：`MsgMapInfo`、`MsgClimbingSceneData`、`MsgCookSceneData`、`MsgRoomInfo`、`cmdmsg` 均**不存在于元数据**（也没有 `Google.Protobuf`/`FileDescriptor`，说明不是 protobuf-C# 生成）。
它们只作为**原始类型名**存在于 `UpdateScript_500.dll` 内嵌的 Unity MonoScript `TypesData` 里：
```
cmdmsg|MsgBPBaseInfo ... cmdmsg|MsgClimbingSceneEvent ... cmdmsg|MsgClimbingSceneData
cmdmsg|MsgCookSceneData ... cmdmsg|MsgMapInfo ... cmdmsg|MsgRoomInfo ... cmdmsg|MsgUGCMapData
Je.Base.Net|MsgGCClimbingSceneEvent
```
即：C# 类型名被混淆了，但**线上协议名保留了原始名**（用于注册/日志）。真实的消息类就在 `UpdateScript_500.dll` 里，只是类型名/字段名被混淆；它们统一带 4 个生成方法：
`FNMFCIKDGIO(byte[],int,int)->int`（Unmarshal）、`GKDEKMCHECF(byte[],int)->int`（MarshalTo）、`HDHCHLPBICC()->int`（Size）、`GBFMGNHMGFK()`（Clear）。
**这样的 wire 消息类共 4040 个**（`cache/msgtypes.json`）。

### C2. 协议命令枚举 = 未混淆的"金矿"
`JJHDEAHPLBN`（364 个成员，真实名）是场景/对局主协议 cmd 枚举，值来自 Constant 表（`enum_members()` 可读）：

| cmd 名 | 值 | 方向（在 152 个客户端发送点中） |
|---|---|---|
| `Scene` | 3 | 客户端→服务端（17 处）|
| `RefreshScene` | 17 | 仅接收（无发送点）|
| `UpdateSceneObjs` | 19 | 仅接收 |
| `SpaceSceneSync` | 111 | **仅接收（push）** |
| **`ClimbingSceneSync`** | **120** | **仅接收（push），无任何客户端发送点** |
| `ClimbingUI/Move/Buy/Physics/Notice/NewbieGuide` | 121/122/123/125/126/127 | 客户端→服务端 |
| `GetEndlessMapInfo` | 841 | 客户端→服务端（`CHJFAIMOFKF::NPEOCAPGABA`）|
| `SceneSync` | 850 | 仅接收 |
| `SpaceMapFeature` | 233 | 仅接收 |

发送统一走 `LMEPAJFFGAD::IJPDFOFBAJG(OPFMNFJIBBN channel, JJHDEAHPLBN cmd, AFEELLJCBIH msg)`：
```
# LMEPAJFFGAD::IJPDFOFBAJG(OPFMNFJIBBN, JJHDEAHPLBN, AFEELLJCBIH)
IL_000e: ldsfld  PNNJAPCNNCK::ACICIJLMKJB            // 连接对象 OENAAKLFAOD
IL_0013: ldarg.1; ldc.i4.s 16; shl; ldarg.2; or       // (channel<<16)|cmd  → ushort 包号
IL_0019: ldarg.3; ldc.i4.1
IL_001b: callvirt OENAAKLFAOD::KAGMAOKLBJG(uint, AFEELLJCBIH, int)
```
典型发送点（`MNFPFDPPBNK::JLHPMONEKNE`，cmd=250）：
```
IL_007a: ldc.i4.3
IL_007b: ldc.i4 250
IL_0080: ldloc.1                                      // 该 cmd 的消息对象
IL_0081: call   LMEPAJFFGAD::IJPDFOFBAJG(...)
```

### C3. 已定位的 climbing/场景相关 wire 数据类（字段为混淆名，但类型结构完整）

**a) 地图道具推送（宝箱/道具点位）** —— 服务端 push：
```csharp
// PICEAFBKICC  (handler: AFEJNDEGDOK::MLONNHCCCEN(PICEAFBKICC, int))
class PICEAFBKICC        { List<ALGJAAOLALO> LMONBGJIJIG; }      // 地图道具列表
// LIBGBDELKHA        (handler: AFEJNDEGDOK::JKGJDPILFDN(LIBGBDELKHA, int))
class LIBGBDELKHA        { List<ALGJAAOLALO> FDKIKALHDON; }
// ALGJAAOLALO        —— 单条"地图道具"，带 Marshal/Unmarshal
class ALGJAAOLALO {
    uint  PBNJGHJGPLN;    // ConfigId（道具配置 id）
    uint  CKCNKBEDOCP;    // BuffId
    DJEMNPPNBAJ HOCJJPLIFDP;  // Pos（自定义 3 分量可序列化坐标，转 UnityEngine.Vector3）
    long  HNKJELOAOII;    // EndTime
    uint  EBHOJNIAOOE;    // PosId（点位 id）
}
```

**b) 场景区域（房间/区域盒）**，属于服务端下发的场景数据包 `GJIPJDLMBIB`：
```csharp
class GJIPJDLMBIB {                 // 场景/空间数据包（38 字段，Unmarshal 自服务端字节）
    ulong NCJFJOMJNMB;              // spaceId
    uint  ACOLFNGKECM;
    List<MCOEAHEDKEH> KMMNMELFDOI;  // 实体组
    ...
    List<AJOKJHNCMBN> POBAKKDMNIK;  // ★ 区域/房间列表
}
class AJOKJHNCMBN { uint PBNJGHJGPLN; List<AMNONEIIFBN> CNGBNLHJIGP; }   // 一个区域(id + 若干区域盒)
class AMNONEIIFBN { DJEMNPPNBAJ HOCJJPLIFDP, PDOHCABMOBA, CHFJOPHBKOF; } // 三个位置(中心/尺寸/朝向)
```

**c) 疑似"房间树"数据包**（目前只在本 DLL 中未见调用方，可能是 AOT 才用）：
```csharp
class MMEHIFLKMFL { uint ACOLFNGKECM; List<BMHKHOOKCBH> KMMNMELFDOI; List<PBHBKGHHODD> EPAIIHBFEHF; }
class BMHKHOOKCBH {                       // 递归：房间/节点树
    uint DPGCKKEIHOK, ENLEJACEBBK;
    DJEMNPPNBAJ HOCJJPLIFDP, IKDJIBBHJEA, PDOHCABMOBA, IFMCENBLEFJ;
    List<BMHKHOOKCBH> MLBLLGGDAPF;        // ★ 子节点
}
```

> **关于 `MsgClimbingSceneData` 的字段名**：在可读 DLL 里无法把原始名映射到混淆 TypeDef（MonoScript 表与 TypeDef 顺序无关，见 §0）。**建议由 il2cpp 侧（`work/il2cpp`，`global-metadata.dat` 保留原始类型名与字段名）直接搜索 `MsgClimbingSceneData`/`MsgMapInfo` 并导出字段，再用本报告的字段结构（位置用 `DJEMNPPNBAJ`、列表类型）做交叉确认** —— 这是目前唯一能给出"字段名→类型"的可靠途径。

---

## D. 结论：蜀道入口的房间布局 & 宝箱点位到底谁定？

### D1. 结论
1. **宝箱/道具点位：服务端下发。** 客户端只做反序列化 + 按 ConfigId 实例化。
2. **房间/区域的静态几何：客户端资源包里的固定地图**（按 `mapId`/`ClimbingMapConfig.building` 加载，手工制作），不是"客户端用随机种子拼房间"。热更 DLL 里**完全没有** DunGen 的类型引用（0 个 `DunGen*` TypeRef），DunGen 运行时在 AOT/native 侧。
3. **客户端没有任何"布局种子 → 房间布局"的本地生成/校验代码**：`ClimbingSceneSync(120)`、`SpaceSceneSync(111)`、`SceneSync(850)` 都只有接收方向；`MapFixRandConfig`（111 条 Id）在本 DLL 无调用方；`fixRandomIndex` 只服务服装语音。

### D2. 代码级证据（≥3 条）

**证据 1 —— 宝箱/道具点位来自"服务端推送"，日志明写"收到地图道具推送"**
```
# AFEJNDEGDOK::NDADMFGBGDM(System.Collections.Generic.List`1<ALGJAAOLALO>) -> void
IL_002f: ldstr  "[MapItem] 收到地图道具推送 count={0} terrain={1} now={2}"
...
IL_00c7: ldfld  field ALGJAAOLALO::PBNJGHJGPLN                 // ConfigId
IL_00d5: ldfld  field ALGJAAOLALO::CKCNKBEDOCP                 // BuffId
IL_00e3: ldfld  field ALGJAAOLALO::EBHOJNIAOOE                 // PosId
IL_00f1: ldfld  field ALGJAAOLALO::HNKJELOAOII                 // EndTime
IL_010e: ldfld  field ALGJAAOLALO::HOCJJPLIFDP                 // Pos
IL_0113: call   method EJHEIENMLJF::OODLEKHGLIG(DJEMNPPNBAJ) -> UnityEngine.Vector3   // 服务端坐标→Unity
IL_0176: ldloca; ldloc.2; ldfld ALGJAAOLALO::PBNJGHJGPLN; stfld LEDKNGAHAHF::PBNJGHJGPLN
IL_0192: ldloc.2; ldfld ALGJAAOLALO::HOCJJPLIFDP; call EJHEIENMLJF::OODLEKHGLIG; stfld LEDKNGAHAHF::HOCJJPLIFDP
IL_01b1: callvirt List`1<LEDKNGAHAHF>::Add
IL_01cd: call   Singleton`1<HPHGJGEIGOC>::get_Instance()
IL_01dd: call   method HPHGJGEIGOC::ELIANDKDOIL(List`1<LEDKNGAHAHF>) -> void   // 交给 MapItemManager 生成
```
其消息入口（网络回调）：
```
# AFEJNDEGDOK::JKGJDPILFDN(LIBGBDELKHA msg, int errCode)
IL_0002: brfalse.s 17                       // errCode != 0 → 弹提示
IL_0017: ldfld  field LIBGBDELKHA::FDKIKALHDON   // List<ALGJAAOLALO>
IL_001c: call   AFEJNDEGDOK::NDADMFGBGDM(...)
# AFEJNDEGDOK::MLONNHCCCEN(PICEAFBKICC msg, int errCode) 同理 → AFEJNDEGDOK::BALNJBANFEM(List<ALGJAAOLALO>)
```
生成侧：`HPHGJGEIGOC::ELIANDKDOIL` 按 `ConfigId/EndTime` 过滤后 `[MapItem] 新建实体 {0} configId={1} posId={2} pos={3}` / `[MapItem] 复用实体 ...`。

**证据 2 —— 场景数据对象由服务端字节流 Unmarshal，并由"切空间"响应落地**
```
# CHJFAIMOFKF::NAMNFODOAHI(...)   → 空间变化 → 重新请求地图数据
IL_007f: ldstr "SetGameMapData 重新请求地图数据 old{0}->new{1}"
IL_00f8: callvirt DOJCPBNLOOJ::KANFPEHMGMJ(ulong, ulong, bool, Action<OGICIEPDONM>, bool, uint, uint)
# 回调
IL_0048: call   CHJFAIMOFKF::FNDFEPMLBPI(GJIPJDLMBIB) -> void
# 落地
IL_0003: stfld  field CHJFAIMOFKF::MMMPJIPMOGG     // 整包场景数据来自网络
IL_0008: ldfld  field GJIPJDLMBIB::NCJFJOMJNMB; stfld CHJFAIMOFKF::IAPBLKNLPMG   // 当前 spaceId
```
而 `GJIPJDLMBIB` 自带 `Unmarshal/MarshalTo/Size/Clear`（`FNMFCIKDGIO/GKDEKMCHECF/HDHCHLPBICC/GBFMGNHMGFK`），字段 `POBAKKDMNIK List<AJOKJHNCMBN>` 就是"区域(房间)列表"。

**证据 3 —— `ClimbingSceneSync`(120) 只有接收方向，客户端从不发送**
对 `LMEPAJFFGAD::IJPDFOFBAJG` 的全部 152 个调用点做了"channel+cmd 常量"提取：
```
cmd 3    Scene              17 处   （客户端→服务端）
cmd 7    ...
cmd 120  ClimbingSceneSync   0 处   ← 不存在发送点
cmd 111  SpaceSceneSync      0 处
cmd 850  SceneSync           0 处
cmd 121  ClimbingUI          3 处
```
⇒ 爬山模式的场景数据是**服务端 push**，客户端被动接收。

**证据 4 —— 客户端内不存在 DunGen/随机房间生成调用点**
19 个 DLL 的 TypeRef/TypeDef 全量搜索：`DunGen`/`Dungeon` 只出现在 `PluginsInit_300.dll`（`DunGenObjType/DunGenObjectInfo/DunGenMapItemInfo/DunGenMapItemInfoList` 与 `DunGen.GlobalProp`），`UpdateScript_500.dll` 对 DunGen **0 引用**；`UpdateScript_500.dll` 里也没有任何 `Tile/Room/DungeonFlow/Seed→布局` 的生成函数（`MapFixRandConfig` 仅 Id 表、无调用方）。
`PluginsDunGen_100.dll`（5 KB）只有 1 个真实类型 `DunGen.GlobalProp{PropGroupID, MainPathWeight, BranchPathWeight, DepthWeightScale}`，DunGen 运行时本体是 AOT/native。

**证据 5 —— 爬山地图是"配置 + 固定尺寸/手工资源"**
```
DataConfig.ClimbingMapConfig:
    id, name, building(string), length, width, maxHeight, Version,
    defaultpic, MiniMap(List<string> 小地图切片名), MinQuaLevel, MapDesc,
    Garbage(List<uint>), SelectMapIcon, TeamMapIcon
```
`id` 被 `CzrSelectMapUI`（选图界面）/`CzrMapItem::SetInfo` 使用；`ClimbingMapConfigTable` 的 `_resName="ClimbingMapConfig"`。
`building` 字段在热更 DLL 内**没有业务读取点**（只有配置自身 Size/Unmarshal/ctor），推断由 AOT 场景加载器按 `building` 加载固定建筑/场景 —— 即地图几何是**按 id 选定的固定资源**，不是随机拼装。
同时 `[ClimbingMap] 同一区域已有地图，后一份覆盖 space={0} old={1} new={2}`（`OKBEFKOHAKF::JKPGJEGLPCC(CJEMALICIKE space, JCKKBLBJFCA map)`，`CJEMALICIKE{Unspecified,Interior,Exterior}`）说明客户端按"内/外区域"缓存地图渲染对象，`JCKKBLBJFCA` 里挂 `SceneAreaItemManager / NodeRefrence / PeakUpMaskController` 等场景物件控制器。

### D3. 简化流程
```
玩家选图                        服务器
  │  [MainScreenSystem]CreateTeam pType/mapId
  ├──────────────────────────────►  匹配/建房（服务端决定创建哪个 mapId 的场景实例）
  │
  │  cmd=3 Scene（客户端发 17 处之一）  客户端告知"已进入场景"
  ├──────────────────────────────►
  │
  │  ◄──── cmd=120 ClimbingSceneSync / 111 SpaceSceneSync / 17 RefreshScene / 19 UpdateSceneObjs
  │         （服务端 push 场景数据 GJIPJDLMBIB：spaceId、区域列表 POBAKKDMNIK→AMNONEIIFBN、
  │           实体列表、以及地图道具 push PICEAFBKICC/LIBGBDELKHA：List<ALGJAAOLALO>）
  ▼
CHJFAIMOFKF/HJDGLAJKHOP::HIEFCHOEDBG(OGICIEPDONM)
  → CHJFAIMOFKF::FNDFEPMLBPI(GJIPJDLMBIB)     保存整包场景数据
  → AFEJNDEGDOK::NDADMFGBGDM(List<ALGJAAOLALO>) / BALNJBANFEM(...)   道具点位
      → HPHGJGEIGOC::ELIANDKDOIL(List<LEDKNGAHAHF>)  按 ConfigId+Pos 实例化 / 复用实体
  → 客户端按 mapId/ClimbingMapConfig.building 加载**固定**场景资源；按 MiniMap 切片拼小地图
```

---

## 剩余不确定点（建议交给 il2cpp/native 侧）
1. **`MsgClimbingSceneData`/`MsgMapInfo` 的精确字段表**：需在 `global-metadata.dat`（原始名保留）里搜这两个类型名导出字段，再与 §C3 的混淆类型做签名匹配。这是把"混淆 wire 类 ↔ 原始消息名"钉死的唯一可靠办法。
2. **DunGen 房间图（DungeonFlow/TileSet）到底谁生成**：热更 DLL 无 DunGen 调用点；`PluginsInit_300.dll` 存在 `DunGenObjectInfo::ToMapItemInfo() -> DunGenMapItemInfo{PrefabID,pos,scale,rot}` 与 `DunGenMapItemInfoList`（疑似"把运行时生成的 dungeon 物件转成网络记录"），但这两个方法在可读 DLL 中**没有 IL 调用方**（大概由 AOT 调用）。若 AOT 侧确认是"客户端 DunGen 生成→上报"，则**几何是客户端生成、内容由服务端/种子校验**；若确认是"服务端下发物件列表→客户端摆"，则与 §D1 一致。建议 hook `DungeonGenerator.Generate()` 或在 il2cpp 里找 `DungeGenObjectInfo::ToMapItemInfo` 的调用者。
3. `MapFixRandConfig`（111 条 Id）的真实用途未定：本 DLL 内无调用方，可能被反射/配置加载器/服务端校验使用。
4. `ClimbingMapConfig.building` 的读取方（AOT 场景加载器）待确认。

---

## 附：证据文件索引
- 原始输出：`work/dll/evidence.txt`（[A] fixRandomIndex / [B] SetGameMapData / [C] 协议层 / [D] 服务端推送负载）
- 复现脚本：`work/dll/analyze_map_data.py`
- 消息类清单：`work/dll/cache/msgtypes.json`（4040 个 wire 类 TypeDef idx）
- 元数据缓存：`work/dll/cache/*.pkl`
- MonoScript 原始类型名表：`work/dll/cache/type_names.json`（15,504 条 "namespace|Class"，含 `cmdmsg|MsgMapInfo` 等）
