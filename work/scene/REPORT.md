# 场景几何 / 房间装配链路（SceneMapGroupData / DunGenObjectInfo / GJIPJDLMBIB）

分析对象：`apk_extract/dlls/` 下 **全部 18 个** HybridCLR 热更程序集（重点 `UpdateScript_500.dll`
30 MB / 19,473 类型 / 164,392 方法、`PluginsInit_300.dll` 1,188 类型），以及 IL2CPP AOT 侧
`work/il2cpp`（`global-metadata.dec.dat`，14,968 类型）与资源清单 `apk_bundles.txt`。

工具：`dnfile` + `dncil`（`.venv`），复用上一个 agent 的 `work/dll/{dlib.py,cache/*.pkl}`
（**只读**），本目录脚本不修改 `work/dll/`。

复现：

```bash
.venv/bin/python work/scene/verify_scene_chain.py > work/scene/evidence.txt
```

---

## 0. 直接回答（结论先行）

| 问题 | 结论 |
|---|---|
| **1. `DunGenObjectInfo::ToMapItemInfo` / `DunGenMapItemInfoList` 的调用方？数据是"发出去"还是"收进来"？** | **在全部 18 个热更程序集里都没有任何调用方**；`DunGenMapItemInfoList` 连构造点都只有它自己的 `.ctor`。`UpdateScript_500` 对这些类型 **TypeRef 0 命中、MemberRef 0 命中、#US 字符串 0 命中**。所以它既不是"发出去"也不是"收进来"的入口 —— 它是 **DunGen 关卡编辑期遗留的数据转换代码**（`ToMapItemInfo` 把场景里已存在的 `DunGenObjectInfo`  MonoBehaviour 的 transform 拍平成网络友好的 `{PrefabID,pos,scale,rot}`），运行时无消费者。 |
| **2. `SceneMapGroupData.AddToSceneGroup / IsCanAdd` 调用链？场景 prefab 按什么坐标放进去？** | 这两个方法在 18 个程序集里 **同样 0 调用方**。从 IL 看 `SceneMapGroupData` **不是摆 prefab 的类，而是"静态场景物件的 bounds 空间分组 + 视锥/距离显隐裁剪"**：`IsCanAdd` 只比较已有 `Renderer.bounds` 与 `cellMaxSize`，`AddToSceneGroup` 只把**已存在的** GameObject 记进 `SceneGrouper/SceneCell`（`SetShow` → `Renderer.enabled` / `SetActive`），全类 **没有任何 Instantiate/AddComponent/AssetBundle 调用**，也**从不设置任何坐标**。真正决定"房间/物件摆哪"的坐标来自**服务端场景数据**（见 Q4）。 |
| **3. 房间/区域 id（`PBNJGHJGPLN` 之类 uint）→ prefab 资源 的映射在哪查？** | **`DataConfig.UGC2PrefabConfig`**（表名即 `UGC2PrefabConfig`，`_resName="UGC2PrefabConfig"`）：`ID(uint)` → `Resource(string)` / `ResourceLow(string)` / `OutRes(string)`；查表 API `DataConfig.UGC2PrefabConfigTable::TryGetByID(uint, out cfg)`。映射关系在 IL 里直接可见：`MCOEAHEDKEH::PBNJGHJGPLN`（实体配置 id）→ `UGC2PrefabConfigTable::TryGetByID` → `cfg.Resource` → `ENGCAGBLDCB::GBPHHACKGPB(资源路径,…)` 异步加载资源包。区域盒列表 `AJOKJHNCMBN::PBNJGHJGPLN` 是**同一张表的 ID**，但它是编辑器从 prefab 的 `BoxCollider` 反推出来的"区域边界"元数据（`PCPOBCNNFAO::KPEFOAGMFEA` 里 `UGC2PrefabConfig::ID → stfld AJOKJHNCMBN::PBNJGHJGPLN`），不是摆位输入。 |
| **4. 客户端是"纯实例化服务端布局"还是"本地生成布局"？** | **运行时＝纯实例化服务端布局**（房间/物件/区域盒全部来自服务端下发的 `GJIPJDLMBIB`，客户端只做 id→资源解析 + `Instantiate` + 按服务端 `pos/rot/scale` 摆放 + 门洞拼接）。**本地"生成"只发生在 UGC2 地图编辑器里**：玩家/策划在编辑器场景里手动摆放 prefab → 编辑器把布局拍平成 `GJIPJDLMBIB`（实体列表 + 从 BoxCollider 反推的区域盒）→ 通过 `ReqChangeDraft` / 保存 UI 上传给服务端；进入对局时服务端再把同一结构推回来，客户端实例化。**DunGen 的运行时生成器（DungeonGenerator/DungeonFlow/TileSet）根本不在安装包里**（18 个 DLL + AOT metadata 全 0 命中），只有 91 个 `dungen random/*` 美术预制体资源包 —— 即 DunGen 是**编辑器期工具**，成品是 prefab 资产。 |

置信度：Q2/Q3/Q4 = 高（调用链 + IL 完整）；Q1 = 高（"可读程序集内无调用方"是硬结论），但其
"原本打算给谁用"只能推断（编辑器工具程序集未随包发布 / AOT 反射），这一层是 **中**。

---

## 1. 搜索范围与关键词（可复现）

| 项目 | 范围 |
|---|---|
| 程序集 | `apk_extract/dlls/` 全部 18 个（与 `_manifest2.txt` 中 `bundles/data/code/*.dll.ab` 一一对应：清单里 19 行，`il2cppscripts_0.dll` 出现两次（有/无 hash 后缀），去重后 **18 个 DLL**） |
| 表 | TypeDef / TypeRef / TypeSpec / MemberRef / MethodSpec / Field / MethodDef / Constant / `#US` 字符串堆 |
| 关键词 | `DunGen`, `DunGenObjectInfo`, `DunGenMapItemInfo(List)`, `DunGenObjType`, `DungeonGenerator`, `DungeonFlow`, `TileSet`, `RuntimeDungeon`, `ToMapItemInfo`, `SceneMapGroupData`, `SceneGrouper`, `SceneCell`, `RandomMapObject`, `RoomRefrence`, `ShowRandomNode`, `NodeRefrence`, `SceneObjectLoader(Collect)`, `SceneAreaItem(Manager)` |
| AOT | `work/il2cpp/global-metadata.dec.dat`（14,968 TypeDefinition，96 image）—— 上个 agent 已证 AOT 无游戏逻辑，本报告只引用其结论 |
| 资源 | `apk_bundles.txt`（全量 bundle 清单） |

`evidence.txt §[0]` 的扫描表（节选）：

```
assembly                                   types    methods  #US-str    keyword hits
PluginsDunGen_100                          7        3        0
PluginsInit_300                            1188     7541     1          TypeDef=DunGenMapItemInfo,DunGenMapItemInfoList,DunGenObjType,
                                                                         DunGenObjectInfo,RandomMapObject,RoomRefrence,SceneCell,
                                                                         SceneGrouper,SceneMapGroupData | #US=RoomRefrence
UpdateScript_500                           19473    164392   1          TypeDef=RandomMapObjectNumRulesConfig,
                                                                         RandomMapObjectNumRulesConfigTable | TypeRef=RoomRefrence
DunGen 运行时生成器类型（DungeonGenerator/DungeonFlow/TileSet/RuntimeDungeon/Tile）命中数 = 0
```

注：`UpdateScript_500` 里出现的 `RandomMapObjectNumRulesConfig{ID,RulesId,prefabId,MinNum,MaxNum}`
只是**同名配置表**，`#US` 命中项就是它的 `_resName="RandomMapObjectNumRulesConfig"`，
它和 PluginsInit 的 `RandomMapObject` 组件**没有引用关系**；而且这张表的
`GetByID/TryGetByID/GetAll` 在热更 DLL 里 **调用方 = []**（纯数据表，疑似服务端/编辑器使用）。

---

## 2. Q1 —— DunGenObjectInfo / DunGenMapItemInfo(List)：没有消费者

### 2.1 类型与唯一方法（PluginsInit_300）

```csharp
class DunGenObjectInfo : MonoBehaviour {          // 挂在 prefab 上的"作者标记"
    uint PrefabID; DunGenObjType dunGenObjType;   // RoomLight/Point/AINodeRoot/ExitDoorRoom
    bool isAttach, isTwoWay; float Size;
    GameObject attachmentsPoint;
    List<GameObject> linkPoints, moundPoints;
    DunGenMapItemInfo ToMapItemInfo();            // 唯一方法
}
class DunGenMapItemInfo { uint PrefabID; Vector3 pos, scale, rot; }       // 纯数据
class DunGenMapItemInfoList { List<DunGenMapItemInfo> dunGenMapItemInfoList; }
class RandomMapObject : MonoBehaviour { List<DunGenObjectInfo> spawnablePrefabs;
                                        bool randomizePosition; float spawnRange; }  // 只有 .ctor()
```

### 2.2 `ToMapItemInfo` 的 IL（把场景 transform 拍平成网络数据）

```
# DunGenObjectInfo::ToMapItemInfo() -> DunGenMapItemInfo
IL_000c: newobj         method DunGenMapItemInfo::.ctor() -> void
IL_0013: ldfld          field DunGenObjectInfo::PrefabID
IL_0018: stfld          field DunGenMapItemInfo::PrefabID
IL_001f: call  Component::get_gameObject ; callvirt GameObject::get_transform
IL_0029: callvirt       UnityEngine.Transform::get_position() -> UnityEngine.Vector3
IL_002e: stfld          field DunGenMapItemInfo::pos
IL_003f: callvirt       UnityEngine.Transform::get_localScale() -> UnityEngine.Vector3
IL_0044: stfld          field DunGenMapItemInfo::scale
IL_0055: callvirt       UnityEngine.Transform::get_eulerAngles() -> UnityEngine.Vector3
IL_005a: stfld          field DunGenMapItemInfo::rot
IL_005f: ret
```

语义上它是"**本地→网络**"方向的序列化辅助（读本机 transform，写网络结构），但：

### 2.3 调用方检索结果（三种方法都查了）

* MethodDef token 扫描 + MethodSpec（泛型实例化）扫描：`find_callers_any` → **`[]`**
* `DunGenMapItemInfoList::.ctor` 调用方 → **`[]`**；`dunGenMapItemInfoList` 字段只有 `stfld`（在它自己的 ctor 里）
* 跨程序集：`UpdateScript_500` 对 `DunGenObjectInfo/DunGenMapItemInfo(List)/DunGenObjType/
  SceneMapGroupData/SceneGrouper/SceneCell/RandomMapObject` 的 **TypeRef 命中 = {}，MemberRef 命中 = []，
  #US 字符串命中 = []**
* 其余 16 个程序集：0 命中（见 §1 表）
* AOT：`Dungeon/DunGen/Room` 类型名 0 命中（`work/il2cpp/REPORT.md §5`）
* 整个安装包没有 DunGen 运行时生成器类型（`DungeonGenerator/DungeonFlow/TileSet/RuntimeDungeon` = 0）

⇒ **结论（Q1）**：这份数据在当前版本的运行时**既不发也不收**；`ToMapItemInfo` 是 DunGen 关卡
编辑工具链遗留的"把编辑器里摆放的 DunGen 物件拍平成 MapItem 列表"的代码，随包发布但**无消费者**
（编辑器工具程序集未随包发布；也不排除曾用反射/XLua 调用，但 AOT 侧已排除 DunGen 类型）。
资源侧的旁证：`apk_bundles.txt` 里有 **91 个 `assets/android/data/scene/inside/dungen random/*`
预制体**（75 个是 `dungen random door/dg_*` 门），说明 DunGen 用于**编辑器期拼房间**，产物是
prefab 资源，而不是运行时按种子生成。

---

## 3. Q2 —— `SceneMapGroupData` 是"裁剪分组器"，不是"装配器"

### 3.1 全类 IL 读完：只有 bounds 分组 + 显隐

```csharp
class SceneMapGroupData : MonoBehaviour {
    List<GameObject> prefabs;      // 只被 .ctor 写（stfld），无业务读取点
    List<SceneGrouper> groups;
    bool groupEffect; int cellX, cellY, cellZ, cellMaxSize;
    void   OnCheckBounds(Bounds playerBounds, Bounds actorBounds);  // 对每个 group 调 OnPlayerActorBounds
    void   SetAllGroupShow(bool show);                              // 对每个 group 调 SetShow
    bool   IsCanAdd(GameObject go);                                 // 看 go 的 Renderer.bounds 是否 <= cellMaxSize
    void   AddToSceneGroup(GameObject go);                          // 找第一个 IsCanAdd 的 group → AddGameObject
}
```

关键 IL（`IsCanAdd`：只比较尺寸，不设置任何坐标）：

```
# SceneMapGroupData::IsCanAdd(GameObject) -> bool
IL_000d: callvirt  GameObject::GetComponent() -> Renderer
IL_001d: callvirt  UnityEngine.Renderer::get_enabled() -> bool
IL_0025: callvirt  UnityEngine.Renderer::get_bounds() -> UnityEngine.Bounds
IL_0032: ldfld     UnityEngine.Vector3::x
IL_0038: ldfld     field SceneMapGroupData::cellMaxSize
IL_003e: bge.un.s  → 尺寸超限则跳过本 group
# ……同法比较 size.z；再退化到 ParticleSystemRenderer / Animation / Animator 是否存在
```

`AddToSceneGroup` 只是把**场景里已存在**的 GameObject 塞进第一个符合条件的 `SceneGrouper`：

```
# SceneMapGroupData::AddToSceneGroup(GameObject) -> void
IL_0011: ldfld          field SceneMapGroupData::groups
IL_001c: stloc.1
IL_001f: callvirt       method SceneGrouper::IsCanAdd(UnityEngine.GameObject) -> bool
IL_0028: callvirt       method SceneGrouper::AddGameObject(UnityEngine.GameObject) -> void
```

而 `SceneGrouper::AddGameObject` 只做：`new SceneCell()` → `cell.go = go` → `bounds.Encapsulate(renderer.bounds)`
→ 记下 `mr/psr/ps/anoin/anor` 组件；`SceneCell::SetShow` 最后落到
`Renderer::set_enabled(bool)` / `GameObject::SetActive(bool)` / `Behaviour::set_enabled(bool)`：

```
# SceneCell::SetShow(bool, bool) -> void
IL_0035: callvirt  UnityEngine.Renderer::set_enabled(bool) -> void
IL_005e: callvirt  UnityEngine.GameObject::SetActive(bool) -> void
IL_00a1: callvirt  UnityEngine.Behaviour::set_enabled(bool) -> void      ← Animation/Animator
```

### 3.2 调用方：0

`OnCheckBounds / SetAllGroupShow / IsCanAdd / AddToSceneGroup` 在 PluginsInit 内
`find_callers_any` 全部 `[]`；`UpdateScript_500` 不引用 `SceneMapGroupData`
（TypeRef/MemberRef/#US 全 0）。字段访问点也全是类内自读自写（`prefabs` 只有 ctor `stfld`）。

⇒ `SceneMapGroupData` 是一个**挂在场景上的序列化组件**，运行时由 Unity 生命周期/编辑器工具或
AOT 反射驱动（可读程序集里查不到调用方），职责是**按玩家 Bounds 开关静态场景物件的可见性**
（`cellX/Y/Z`、`cellMaxSize` 是分组网格参数）。**它不创建、不移动、不加载任何 prefab**，
所以"场景 prefab 按什么坐标放进去"这个问题在这条链上**没有答案**——它假设物件已经在场景里了。

### 3.3 真正的"装配"链路（Q2/Q4 的正面回答）

```
服务端下发（"请求地图数据"的响应 / 空间切换后重新拉取）
  └─ 响应体 OGICIEPDONM.OAHJMENDNEH : GJIPJDLMBIB        （38 字段的"场景/地图数据包"，自带 Unmarshal）
       │  CHJFAIMOFKF/HJDGLAJKHOP::HIEFCHOEDBG(OGICIEPDONM)   ← 网络回调
       └─ CHJFAIMOFKF::FNDFEPMLBPI(GJIPJDLMBIB)               ← 存进 GameManager（上一份报告 §B 已证）
             │
             ▼
  NHPCAPJMHDF::HJNPLAOLDDH(GJIPJDLMBIB map, Action cb, bool, int mapInitReason)   ← 场景构建入口
       ├─ Log "InitMap:Map==null  mapInitReason:{0}" / Log "UGC2 InitMap->CreationId:{0} MapId:{1}"
       ├─ SceneRecordManager::StartRecord(GJIPJDLMBIB, …)          ← 记录本局地图数据（回放/录制）
       ├─ 把 GJIPJDLMBIB 的各 List 灌进 Dictionary<uint,…>（实体/装饰/区域…，按 EHDOEHGAENH 类型分流）
       ├─ DataConfig.Map_czrConfigTable::GetById(HDIHAJCKBAJ::DJNFJIHODBG())  ← 取该地图的静态配置
       ├─ NHPCAPJMHDF::NHNLOCJHKDD()                               ← 预加载房间 prefab 资源
       └─ 逐个创建：HDLOBBEFGHC::OJHDHPLGOJD(id, …, MCOEAHEDKEH, UGC2PrefabConfig)
             ├─ UGC2PrefabConfig::ID → UGC2ItemConfigTable::GetByID   （玩法属性）
             ├─ FBJOEFHOEAH::EEDCGBLFHPP(cfg) → 资源路径字符串（按画质在 Resource/ResourceLow/OutRes 中选）
             ├─ GameObject 实例 SetParent(NHPCAPJMHDF::FPJCALOFOPB())   ← 挂到地图根节点
             ├─ transform.localPosition    = EJHEIENMLJF::OODLEKHGLIG( entity.HOCJJPLIFDP )  ★服务端坐标
             ├─ transform.localEulerAngles = EJHEIENMLJF::OODLEKHGLIG( entity.IKDJIBBHJEA )  ★服务端朝向
             ├─ transform.localScale       = EJHEIENMLJF::OODLEKHGLIG( entity.PDOHCABMOBA )  ★服务端缩放
             └─ HDLOBBEFGHC::BKDNHGNNOEG(go, …)  → RoomRefrence::CheckDoorParent/CheckBlockDoorParent
                                                    （相邻房间门洞对接/封门）
```

`MCOEAHEDKEH`（`GJIPJDLMBIB.KMMNMELFDOI: List<MCOEAHEDKEH>` 的元素）就是"服务端下发的一条场景物件"：

```csharp
class MCOEAHEDKEH {
    uint GBKPIAPPCME;        // 实体实例 id
    uint PBNJGHJGPLN;        // ★ 配置 id → UGC2PrefabConfig.ID
    uint CNHPDAFPOMN;
    DJEMNPPNBAJ HOCJJPLIFDP; // ★ 位置（自定义可序列化三分量，OODLEKHGLIG 转 Vector3）
    DJEMNPPNBAJ IKDJIBBHJEA; // ★ 朝向
    DJEMNPPNBAJ PDOHCABMOBA; // ★ 缩放
    PNHFNKOIKKG EHDOEHGAENH; // 类型（40=房间、39/52/153…=其它类别）
    string EEEPOMNPBPJ;      // 名字/标签
    ...
}
```

而区域盒 `AJOKJHNCMBN{uint PBNJGHJGPLN; List<AMNONEIIFBN> CNGBNLHJIGP}` 的
`AMNONEIIFBN{DJEMNPPNBAJ HOCJJPLIFDP, PDOHCABMOBA, CHFJOPHBKOF}` 是
**由编辑器从 prefab 的 `BoxCollider` 反推出来的**（见 §4.1），运行时只被当作"区域范围元数据"读入
字典，不参与摆位。

---

## 4. Q3 —— 区域/房间 id → prefab 资源的映射表

### 4.1 映射关系是 `DataConfig.UGC2PrefabConfig`

```csharp
class DataConfig.UGC2PrefabConfig {              // _resName = "UGC2PrefabConfig"
    uint   ID;             // ★ 主键，被服务端/编辑器当作"prefabId / 区域 id"使用
    string Resource;       // ★ 资源路径（原始/高清）
    string ResourceLow;    // ★ 低画质资源路径
    string OutRes;
    string Name; string Icon;
    uint RoomType, Type, ObjType, ModuleId, NpcId, LimitNum, Cost, CollisionCost;
    List<string> Components; List<uint> EditItemIds, EditTools, TransLimit, MoveList;
    List<string> MapIcon, IconMark, MiniMapIconBg;
    ...
}
// 查表：DataConfig.UGC2PrefabConfigTable::TryGetByID(uint, out UGC2PrefabConfig)
//       DataConfig.UGC2PrefabConfigTable::GetByID(uint) -> UGC2PrefabConfig
```

证据 A：ID 就是区域/物件 id —— 编辑器在生成区域盒时把 `UGC2PrefabConfig::ID` 写进
`AJOKJHNCMBN::PBNJGHJGPLN`：

```
# PCPOBCNNFAO::KPEFOAGMFEA(NOFKCAKOBAM) -> void    （UGC2 编辑器：本地 prefab 实例 → 区域盒）
IL_006d: ldarg.1
IL_006e: callvirt  method NOFKCAKOBAM::JEHOGHIPBDH() -> DataConfig.UGC2PrefabConfig
IL_0073: ldfld     field DataConfig.UGC2PrefabConfig::ID
IL_0078: stfld     field AJOKJHNCMBN::PBNJGHJGPLN          ← 区域 id == prefab 配置 id
...
IL_00e7: ldloc.0 ; ldloc.s local(4) ; callvirt BoxCollider::get_center() ; set_localPosition
IL_00f4: ldloc.0 ; BoxCollider::get_size() ; set_localScale       ← 区域盒尺寸取自 prefab 的 BoxCollider
IL_0118: newobj    method AMNONEIIFBN::.ctor()
IL_0122: Transform::get_localPosition ; DPNGBIDBMHE::BJLMBCBDLJL(Vector3) -> DJEMNPPNBAJ
IL_012c: stfld     field AMNONEIIFBN::HOCJJPLIFDP          ← 位置/朝向/缩放 3 分量
IL_013e: stfld     field AMNONEIIFBN::CHFJOPHBKOF
IL_0150: stfld     field AMNONEIIFBN::PDOHCABMOBA
IL_017e: call PCPOBCNNFAO::MMBONPLOEPO() -> GJIPJDLMBIB
IL_0184: ldfld     field GJIPJDLMBIB::POBAKKDMNIK
IL_018a: callvirt  List`1<AJOKJHNCMBN>::Add                       ← 写回场景数据包的区域列表
```

证据 B：运行时按同一个 id 查表拿资源路径并加载：

```
# NHPCAPJMHDF::NHNLOCJHKDD() -> void          （map init 中预加载房间 prefab）
IL_004e: ldfld     field MCOEAHEDKEH::EHDOEHGAENH
IL_0053: ldc.i4.s  40                                ← 类型 40 = 房间
IL_005e: ldfld     field MCOEAHEDKEH::PBNJGHJGPLN     ← 房间 id（= UGC2PrefabConfig.ID）
IL_0069: call      method DataConfig.UGC2PrefabConfigTable::TryGetByID(uint, byref UGC2PrefabConfig) -> bool
IL_015d: ldfld     field DataConfig.UGC2PrefabConfig::Resource       ← ★ id → 资源路径
IL_018c: callvirt  method ENGCAGBLDCB::GBPHHACKGPB(string, int, int, System.Action) -> void   ← 资源包异步加载
```

证据 C：实例化时同样先查 `UGC2PrefabConfig`，再由 `FBJOEFHOEAH::EEDCGBLFHPP(cfg)` 解析资源路径：

```
# HDLOBBEFGHC::OJHDHPLGOJD(uint, uint, MCOEAHEDKEH, UGC2PrefabConfig) -> void
IL_0046: ldfld     field DataConfig.UGC2PrefabConfig::ID
IL_004b: call      method DataConfig.UGC2ItemConfigTable::GetByID(uint) -> DataConfig.UGC2ItemConfig
IL_005c: call      method FBJOEFHOEAH::EEDCGBLFHPP(DataConfig.UGC2PrefabConfig) -> string   ← 资源路径
```

旁注：
* **道具/宝箱点位** 的 `ALGJAAOLALO::PBNJGHJGPLN`（上一份报告叫它 ConfigId）走的是另一套
  `ConfigId → 道具表`（`LEDKNGAHAHF`/`HPHGJGEIGOC` 生成），与 `UGC2PrefabConfig` 无关；
  混淆器把同一个短名 `PBNJGHJGPLN` 复用在多个类型里，**不要按字面名跨类型推断语义**。
* **官方地图的静态配置**：`DataConfig.ClimbingMapConfig{id,name,building,length,width,maxHeight,
  AssetsParam,…}` 与 `DataConfig.Map_czrConfig{Id,MapName,…,CarDoorPrefabId,AssetsParam,…}`；
  `HJNPLAOLDDH` 里 `Map_czrConfigTable::GetById(HDIHAJCKBAJ::DJNFJIHODBG())` 取到的是
  **玩法/UI 参数**（`Map_czrConfig: MapName/Monster/Garbage/CarDoorPrefabId/AssetsParam/…`），
  渲染参数另由 `OKBEFKOHAKF::LMCIMMALACG(ClimbingMapRenderConfig)` 注入
  （`HeightMeters/FogDensityCurve/…`）；两者都**没有 prefab 列表**。
  `ClimbingMapConfig.building` 在热更 DLL 里**找不到业务读取点**（只有配置自身
  Size/Unmarshal/ctor）——这部分场景资源选择大概率在 AOT/资源加载器侧，见 §6 未决点。

---

## 5. Q4 —— 结论与代码级证据

**运行时：纯实例化服务端布局。视频/回放用的录制数据也是这份服务端布局。**
**编辑期：本地生成（玩家/策划摆 prefab → 拍平成 GJIPJDLMBIB → 上传）。DunGen 只用于美术制作 prefab。**

### 证据 1（方向）：场景数据包 `GJIPJDLMBIB` 是"网络收进来"的，且被原样录制

```
# CHJFAIMOFKF/HJDGLAJKHOP::HIEFCHOEDBG(OGICIEPDONM) -> void        ← 网络响应回调
IL_000d: ldfld   field OGICIEPDONM::OAHJMENDNEH                     ← 响应里的 GJIPJDLMBIB
IL_0048: call    method CHJFAIMOFKF::FNDFEPMLBPI(GJIPJDLMBIB) -> void  ← 写进 GameManager
# NHPCAPJMHDF::HJNPLAOLDDH(GJIPJDLMBIB, Action, bool, int)
IL_0093: call    method Je.Base.Net.SceneRecordManager::StartRecord(GJIPJDLMBIB, …)  ← 把整包序列化录制
IL_00d5: ldstr   "UGC2 InitMap->CreationId:{0} MapId:{1}"
IL_00db: ldfld   field GJIPJDLMBIB::NCJFJOMJNMB      ← creationId(spaceId)
IL_00e6: ldfld   field GJIPJDLMBIB::ACOLFNGKECM      ← mapId
```

`GJIPJDLMBIB` 自带 `FNMFCIKDGIO(Unmarshal)/GKDEKMCHECF(MarshalTo)/HDHCHLPBICC(Size)/GBFMGNHMGFK(Clear)`
——它就是线上协议体。客户端构建场景时读的全部字段都来自这个对象的 `List`/`Dictionary`。

### 证据 2（摆位）：位置/朝向/缩放逐条从服务端实体字段取值

```
# HDLOBBEFGHC::OJHDHPLGOJD(uint, uint, MCOEAHEDKEH entity, UGC2PrefabConfig cfg) -> void
IL_0244: ldfld     field MCOEAHEDKEH::HOCJJPLIFDP                 ← 服务端 pos (DJEMNPPNBAJ)
IL_0249: call      method EJHEIENMLJF::OODLEKHGLIG(DJEMNPPNBAJ) -> UnityEngine.Vector3
IL_024e: callvirt  memberref UnityEngine.Transform::set_localPosition(UnityEngine.Vector3)
IL_025a: ldfld     field MCOEAHEDKEH::IKDJIBBHJEA                 ← 服务端 rot
IL_0264: callvirt  memberref UnityEngine.Transform::set_localEulerAngles(UnityEngine.Vector3)
IL_0270: ldfld     field MCOEAHEDKEH::PDOHCABMOBA                 ← 服务端 scale
IL_027a: callvirt  memberref UnityEngine.Transform::set_localScale(UnityEngine.Vector3)
```

对比 `DunGenObjectInfo::ToMapItemInfo`（§2.2）——那是反方向：把本地 transform 读出来。运行时的
摆位是"从数据写到 transform"，不是"从 transform 读出来发出去"。

### 证据 3（资源）：id → 资源路径走配置表，不是本地随机

```
# NHPCAPJMHDF::NHNLOCJHKDD() -> void
IL_0053: ldc.i4.s   40                                             ← 只预加载"房间"类实体
IL_005e: ldfld     field MCOEAHEDKEH::PBNJGHJGPLN
IL_0069: call      method DataConfig.UGC2PrefabConfigTable::TryGetByID(uint, byref UGC2PrefabConfig) -> bool
IL_015d: ldfld     field DataConfig.UGC2PrefabConfig::Resource
IL_018c: callvirt  method ENGCAGBLDCB::GBPHHACKGPB(string, int, int, System.Action) -> void
```

### 证据 4（房间拼接）：实例化后按相邻关系处理门，不是"生成房间"

```
# HDLOBBEFGHC::BKDNHGNNOEG(GameObject, bool) -> void        ← 每个物件实例化完成后调用
IL_02ad: Transform::get_position()
IL_02b2: call      memberref RoomRefrence::CheckBlockDoorParent(Transform, Vector3) -> AudioObjectWiwserPlayer
IL_02e4: call      memberref RoomRefrence::CheckDoorParent(Transform, bool) -> AudioObjectWiwserPlayer
IL_0709: ldfld     memberref FuncObjGroup::funType                ← 按功能组类型（7=门？）批量开关
```

`RoomRefrence`（PluginsInit 里未混淆的组件，字段 `Door[]/BigDoor[]/Roof[]/DoorTFPosDic`）挂在
房间 prefab 上；运行时只是**把服务端摆好的相邻房间之间的门打开/封上**。

### 证据 5（"生成"只发生在编辑器）：区域盒由本地 BoxCollider 反推并上传

```
# PCPOBCNNFAO::KPEFOAGMFEA / JKFDPIFEHON —— UGC2 编辑器
IL_00e8: BoxCollider::get_center() / IL_00f5 BoxCollider::get_size()   ← 区域盒来自本地 prefab 碰撞盒
IL_0073: UGC2PrefabConfig::ID → AJOKJHNCMBN::PBNJGHJGPLN
IL_018a: List`1<AJOKJHNCMBN>::Add                                      ← 填进 GJIPJDLMBIB.POBAKKDMNIK
# 上传（草稿）：DOJCPBNLOOJ::ENFJEICFLEP(GJIPJDLMBIB,…)
IL_0036: ldstr   "[UGC2GateSystem] ReqChangeDraft"
IL_004a: newobj  method IOKINENDMOI::.ctor()      ; IOKINENDMOI.OAHJMENDNEH = GJIPJDLMBIB
IL_00df: call    method INFBPBDBHMH::JDNCLBLJJFC(IOKINENDMOI, Action<…,int>)   ← 发请求
# 保存/发布：CIPGMHLDBFB.OCBDPCOHLED = GJIPJDLMBIB → INFBPBDBHMH::HKGABKIHILG(...)
   （调用方 UGC2SaveGroupPopUI::CCPHPPMCEGG；ELGOFGKNFIE 同构，用于 module 发布）
```

### 证据 6（旁证）：DunGen 运行时不在包里，只有美术 prefab

* 18 个 DLL 中 `DungeonGenerator/DungeonFlow/TileSet/RuntimeDungeon` **0 命中**；
  AOT metadata 中 `DunGen/Dungeon/Room` **0 命中**。
* `apk_bundles.txt` 里 **91 个** `assets/android/data/scene/inside/dungen random/**` 预制体
  （其中 75 个 `dungen random door/dg_*`），是标准 DunGen 编辑器产物（`dg_` 前缀），
  随包以**资源**形式发布。
* `RandomMapObject`（PluginsInit，`spawnablePrefabs: List<DunGenObjectInfo>` + `randomizePosition/spawnRange`）
  只有 `.ctor`，**没有任何方法/调用方**；`RandomMapObjectNumRulesConfig{ID,RulesId,prefabId,MinNum,MaxNum}`
  在 UpdateScript 里是纯数据表（`GetByID/TryGetByID/GetAll` 调用方 = []）。
  ⇒ "随机物件数量规则"在客户端没有执行代码，随机结果以**最终点位**（`[MapItem] 收到地图道具推送` /
  `GJIPJDLMBIB` 实体列表）形式到达客户端。

---

## 6. 未找到 / 不确定点（如实记录）

1. **`ToMapItemInfo` 的"原定调用方"未找到**：18 个可读 DLL 内 0 调用方、0 引用；AOT 无 DunGen 类型。
   搜索范围/关键词见 §1。可能是未随包发布的编辑器/工具程序集，或历史遗留死代码；本报告能下的
   硬结论只是"当前版本没有运行时消费者"。
2. **`SceneMapGroupData` 的调用方未找到**（4 个方法全部 0 调用方）。它是 MonoBehaviour，理论上可由
   Unity 生命周期（`Awake/Start/Update`）驱动 —— 但该类**连 `Awake/Update` 都没有定义**，只有 4 个
   公开方法 + ctor，所以更可能是"由别的程序集/反射/编辑器调用"。同理 `prefabs` 字段只写不读。
3. **官方关卡（非 UGC2）是否也走 `GJIPJDLMBIB`**：`HJNPLAOLDDH` 的日志写死 `"UGC2 InitMap"`，但它的
   `mapInitReason` 分支里 `1200 = UGC 模式`，1201/1202/1203/1205/1207/1209/1801 等也走同一函数，
   因此**除 UGC2 外其它模式也用同一个场景构建器**；不过不能 100% 排除存在另一条 AOT 侧的
   "固定 Unity 场景资产"加载路径（`ClimbingMapConfig.building` 的读取方没找到）。
4. **`ClimbingMapConfig.building` / `AssetsParam` 的读取方未找到**（只有配置自身
   `Size/Unmarshal/ctor`）；`cfg/config__ClimbingMapConfig.bin` 用 `cfgparse.py` 解析出 0 条记录
   （容器格式不是 `[00 00][varint len]` 那种，或已加密/压缩），未进一步破解。
5. **`AJOKJHNCMBN.PBNJGHJGPLN` 的语义**：本报告证明它由编辑器写入 `UGC2PrefabConfig.ID`；但运行时
   只把它原样收发（`POBAKKDMNIK` 的读写点只有编辑器写入 + 序列化器），**没有找到"用区域盒摆放
   prefab"的代码** —— 区域盒更像给服务端/寻路/小地图用的边界数据。
6. 混淆名复用警告：`PBNJGHJGPLN` 同时出现在 `ALGJAAOLALO`（地图道具 ConfigId）、`AJOKJHNCMBN`
   （区域 id）、`MCOEAHEDKEH`（实体配置 id）里，三者语义不同，**必须看字段所在类型和写入方**。

---

## 7. 附：证据索引

| 文件 | 说明 |
|---|---|
| `work/scene/verify_scene_chain.py` | 一键复现本报告全部证据（含 18 程序集扫描、IL、调用链），只读缓存 |
| `work/scene/evidence.txt` | 脚本输出（§[0] 扫描表 / §[A] DunGen / §[B] SceneMapGroupData / §[C] 服务端→实例化 / §[D] 编辑器→上传 / §[E] 资源旁证） |
| `work/dll/dlib.py`, `work/dll/cache/*.pkl` | 上一个 agent 的元数据缓存与反汇编库（只读复用；`UpdateScript_500.pkl` 30 MB） |
| `work/dll/REPORT.md` | 上一阶段结论（MapItem 推送、空间切换、协议 cmd 方向），本报告在其基础上补齐"装配" |
| `work/il2cpp/REPORT.md` | AOT metadata 证据：AOT 里没有游戏玩法类型（DunGen/Climb/Dungeon 0 命中） |
| `apk_bundles.txt` | 91 个 `dungen random/*` 预制体资源（DunGen 是编辑器工具的资源侧旁证） |
