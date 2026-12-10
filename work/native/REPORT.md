# Native 层分析报告：地图生成 + 网络协议/加密

任务：task-4（分析对象：`apk_extract/libs_tmp/lib/arm64-v8a/` 下 47 个 arm64 `.so`；辅助：`apk_extract/dlls/` 热更 DLL、已解密的 `work/il2cpp/global-metadata.dec.dat`）
产物脚本/证据：`work/native/scan_libs.py`、`scan_dlls.py`、`parse_dll_meta.py`、`jelib_disasm.py`、`scan_jelib_crypto.py`、`native_scan.{json,txt}`、`dll_scan.json`、`dll_source_paths.txt`、`evidence_jelib_disasm.txt`、`jelib_syms.json`

---

## 0. 结论速览

| 问题 | 结论 | 关键依据 |
|---|---|---|
| native 是否参与“运行时生成地牢/房间/地形几何” | **否**。47 个 native 库中没有 dungeon/room/terrain 生成器代码或符号；唯一 `PluginsDunGen` 命中是 libil2cpp 里的 **HybridCLR AOT 泛型表字符串**（程序集名引用），不是代码 | §A1–A5 |
| native 与地图相关的实际能力 | 只有通用引擎能力：Recast/Detour **NavMesh 构建/查询**（librecast + AOT `libRecastBuild/libNavMesh*` P/Invoke）、AssetBundle/文件读取（libGNativekit/libunity）、音频/物理 SDK。地图几何本身是 **托管层从 AssetBundle 实例化**（+ 数据配置） | §A2–A5 |
| 对局流量传输层 | **自定义可靠 UDP**，实现在 `libjelib.so`（`JeUdpClient`/`JeUdpSocket`：seq/ack/重传/RTO/TTL/冗余），非 TCP/WebSocket，**无 TLS**（47 个库均无 SSL/mbedTLS/OpenSSL 依赖） | §B1 |
| 协议载荷编码 | **标准 protobuf**（native `cmdmsg::*` 为 protobuf C++ 生成类，`decodeVarUint64`=tag、`decodeVarInt64`、`skipDefaultField`；35 个消息类含 Req/RetSceneLogin、Req/RetSceneSync、RetSceneSync_MsgFrame 等），大包可 **zstd 压缩**（帧 flag bit7） | §B2、B3 |
| 自定义加密 | **未发现**：libjelib 无 crypto 符号/字符串/TLS 依赖；send 路径直接 `memcpy` 载荷；recv 路径仅“去 10 字节头 → 可选 zstd 解压 → 入队”；`.text` 258,713 条指令中 0 个字节 XOR 循环、无 AES/TEA/RC4 常量；帧里只有一个**加法校验和** | §B4 |
| 抓一次对局流量能否解出 protobuf 明文 | **能，且不需要密钥**。按 UDP 帧头重组 → 校验 checksum → 按 flag 做 zstd 解压 → protobuf 解码即可。唯一缺的是 **protobuf schema（字段号/类型）**，可从 native `cmdmsg::*::Unmarshal/MarshalTo` 反汇编或托管侧 `cmdmsg\|Xxx` 注册表恢复 | §B6 |
| 登录/大厅侧 | 登录是**明文 HTTP**（`http://login.preternatural.cn/login`、`http://alpha-login.chaoziran.com/login` 等，无 https 强依赖），token 在请求中可见；大厅/逻辑另有托管 KCP/TCP 通道（C# `NetKCP/NetTCPSO/NetUdpSO`），同样是 protobuf，无 TLS | §B5 |

---

## A. 任务 A：native 侧是否生成地图几何

### A1. 47 个 native 库的全量关键字扫描（含符号表与字符串）

脚本 `work/native/scan_libs.py` 对 47 个 `.so` 做大小写不敏感原始子串统计 + 字符串/符号扫描，结果（`native_scan.json`）：

```
dungeon 在 47 个库里命中 0 次；dungen 仅 libil2cpp.so 命中 1 次（= "PluginsDunGen_100"）
roomgenerator / room_generator / maplayout / map_layout / scenemapgroup：全库 0 次
terrain / tilemap / navmesh / assetbundle / instantiate 的命中只出现在：
  libil2cpp.so / libunity.so（UnityEngine.* API 的 icall 错误串，如 UnityEngine.Terrain::set_treeDistance）
  libAMapSDK_MAP_v9_8_2.so（高德地图 SDK 的 TerrainTileOverlay）
  librecast.so（dtNavMesh*/rc* 导航网格库）
```

- `dungeon`/`Dungeon`/`DungeonGenerator`/`RoomGenerator`/`Tile`/`Doorway` 在任何 native 库里都**没有**实现或符号。
- `dungen`（大小写不敏感）唯一命中 = `libil2cpp.so:0xfa3c56` 的字符串 `PluginsDunGen_100`，其上下文是 HybridCLR/AOT 泛型实例化表（§A3）。

### A2. 指定 5 个库的符号/字符串核对

| 库 | 规模/符号 | 与地图生成相关的符号/字符串 | 结论 |
|---|---|---|---|
| `libShanYCore.so` | 9,920 B，20 个 dynsym（`JNI_OnLoad`、`ptrace`、`__android_log_print`…） | 0；内容只有 JNI 注册 + 反调试（ptrace），另有一个 XOR 混淆的日志字符串 | 无关 |
| `libGNativekit.so` | 1,246,864 B，359 dynsym（`Android`/`AAsset_*`/文件 IO/JNI） | 0；符号里没有 terrain/room/dungeon；它是巨人 SDK 的 native 桥（`GNativeHelper.java`） | 无关 |
| `libjelib.so` | 1,071,320 B，2,705 dynsym | 0 个地图/生成符号；它是**协议库**（§B）：`cmdmsg::*`、`JeUdpClient`、ZSTD，见 B1–B4 | 无关（网络） |
| `libEncryptor.so` | 75,744 B，18 dynsym（`JNI_OnLoad`/`malloc`/`memcpy`/`rand`/`srand`/`time`） | 0；仅内存加密/JNI 辅助，无地图、无协议符号 | 无关 |
| `libsecsdk.so` | 349,040 B，353 dynsym | 0；只有 `mmap/uncompress` 等安全 SDK 符号，无地图 | 无关 |

补充：`libFairGuard.so`、`libtersafe2.so`、`libtprt.so`（反作弊/加固）、`libAMapSDK`（地图 SDK）、`libAkSoundEngine`（Wwise 音频）、`libgvoice-sdk` 等均与地牢生成无关；唯一“地图/导航”技术库是 `librecast.so`（见 A4）。

### A3. libil2cpp.so：没有游戏侧 native 导出，地图相关字符串全是 UnityEngine API 名

- `libil2cpp.so` 的 `.dynsym` 共 2,714 项，但**有名字的只有 324 个且全部是 UNDEFINED（libc/libm 等导入）**；已定义符号名全部被抹空（`nm -D` 显示 2390 个空名条目）→ 不存在“游戏自定义 native 导出函数”。
- `libil2cpp.so` 中出现的 `terrain/tilemap/navmesh/assetbundle/instantiate` 字符串全部是 IL2CPP 生成的 **UnityEngine API 名字/icall 错误信息**，例如：
  - `UnityEngine.Terrain::set_treeDistance(System.Single)`（0xf7c1cb 附近）
  - `UnityEngine.Tilemaps.Tilemap::AddTileFlags_Injected(...)`（0xf7c300 附近）
  - `SceneMapGroupData` 在 libil2cpp 中命中 **0 次**。
- `PluginsDunGen_100` 字符串（0xfa3c56）的邻居是 HybridCLR/AOT 泛型表：
  `Could not run the type initializer for origin DHE type ...`、`ScritpsStart:MagicaCloth2.VirtualMeshTransform`、
  `Sentry:Sentry.Internal.DiscardReason`、`System.ArraySegment`1<...>` …
  → 它只是 **AOT 泛型实例化/程序集名字符串**，用于 HybridCLR 的 AOT 泛型校验，不是生成器代码。

### A4. librecast.so：只有 Recast/Detour 导航网格（bake/query），不是地牢生成

`librecast.so` 的 dynsym 2,466 项中：
- `rc*`（Recast 构建，51 个）：`rcAllocHeightfield`、`rcMedianFilterWalkableArea`、`rcClearUnwalkableTriangles`、`rcAllocContourSet` …
- `dt*`（Detour 查询，20 个）：`dtNavMeshQuery::getEdgeMidPoint`、`dtNavMesh::calcTileLoc`、`dtNavMeshQuery::findLocalNeighbourhood`、`dtNavMeshQuery::findPath` …

这是 Unity `UnityEngine.AI.Navigation` / NavMeshSurface 使用的标准 Recast/Detour 库；AOT 也通过
`ScritpsStart.ExternDllManager` 暴露 `libRecastBuild/libNavMeshInit/libNavMeshTileGet/libNavMeshFindPath`
（`ScritpsStart.dll` 类型 8850 的 method #83838–83842，见 §B1 的 AOT 方法证据）。
**它生成/查询的是“可走网格”，不是房间/地牢布局**；且布局数据仍由托管层/资源提供。

### A5. 地图几何来源：AssetBundle 实例化 + 数据配置（native 不参与布局生成）

1. `ScritpsStart.dll`（AOT 413 类型）里有资源加载/热更入口：`StartLoadAB`、`LoadAB`、`LoadDll`、`ReadFromFile`、
   `GetAssetsVersionURL`、`DownLoadAssetBundleComplete` 等（方法 #83954–83970）→ 地图资源通过 AssetBundle 加载。
2. 热更 DLL `UpdateScript_500.dll` 的调试源码路径显示场景装配在托管层：
   `Assets\Script\Config\Map.pb.cs`、`RandomMap.pb.cs`、`MapMatch.pb.cs`、`Map_sub.pb.cs`、
   `Assets\Script\Modules\...\Scene\...`（见 `work/native/dll_source_paths.txt`）。
   （`RandomMap` 是配置 proto/数据表，托管层按表选地图，而不是 native 运行期生成布局。）
3. `PluginsDunGen_100.dll`（APK 内 3,937 B，解出 5,120 B）内容只有：
   ```
   type: DunGen.GlobalProp
       fields: PropGroupID / MainPathWeight / BranchPathWeight / DepthWeightScale
       method: .ctor
   ```
   即 **DunGen 资产（Unity 商店的地牢编辑器插件）的配置标记类**；没有 `DungeonGenerator`/`Tile`/`Doorway`/生成逻辑。
   与 lead 的结论一致（AOT 中 DunGen/Dungeon 全 0；PluginsInit 只有 DunGenObjectInfo 等数据类）。
4. 结论：**地图 = 服务端/配置给出的地图标识/数据 → 客户端从 AssetBundle 加载并实例化 prefab**；
   native 只提供通用引擎/导航/音频/网络能力，不生成地牢布局。

**A 小结**：native **不生成**地图几何（证据 A1–A5，共 5 条独立证据）。

---

## B. 任务 B：网络协议层与流量可解性

### B1. 传输层定位：native `libjelib.so` 的自定义可靠 UDP（无 TLS）

**B1-1（符号/依赖）**：`libjelib.so` 的 dynsym 2,705 项里：
```
JeUdpClient: Connect/Close/Terminate/Send/AsyncSend/RecvLoop/msgParse/udpParse/
             SendInitFlag/SendCookieFlag/SendPingFlag/SendSwitchFlag/SendCloseFlag/
             SendAckMsg/HandleAckMsg/Redundancy/TimeAction/TTL/Status/GetMsg
JeUdpSocket: bind/send/sendto/recv/recvfrom/getsockaddr/updaterto
JeMsgQueue : PushMsg/ChkTmpBufList/Clear
```
`DT_NEEDED = liblog.so, libz.so, libdl.so, libc.so, libm.so`；undefined imports 里只有
`socket/bind/sendto/recvfrom/getaddrinfo`（共 130 个导入）→ **裸 UDP**，没有 SSL/TLS 相关依赖。

**B1-2（对 47 个库的 TLS 检查）**：扫描全部 47 个 `.so` 的 `DT_NEEDED` 与 `SHN_UNDEF` 导入，
**没有任何库** 引用 `SSL_*/TLS_*/mbedtls_*/EVP_*/X509` 或 `libssl/libcrypto`；
APK 内也无 `wss://` 字符串（只有明文 `http://` 的登录/上传地址）。
→ 客户端与游戏服务器的 UDP 对局通道 **没有 TLS**。

**B1-3（托管侧调用链）**：AOT 程序集 `ScritpsStart.dll` 的类型 `ExternDllManager`
（`work/il2cpp/global-metadata.dec.dat` type #8850）直接声明了 P/Invoke：
```
method #83838 libRecastBuild      method #83839 libNavMeshInit
method #83840 libNavMeshRelease   method #83841 libNavMeshTileGet
method #83842 libNavMeshFindPath  method #83843 libUdpConnect
method #83844 libUdpClose         method #83845 libUdpSend
method #83846 libUdpRecv          method #83847 libUdpStatus
method #83848 libUdpTTL           method #83849 libSetKV
```
libil2cpp.so 的 P/Invoke 字符串区（0xffc206 附近）同时出现 `libUdpConnect`、`libUdpTTL`、`jelib`，
与 `GiantSDK_native*`、`CSharp_Ak*`、`AVPMC_*` 等 AOT P/Invoke 名相邻 → 证实
`ExternDllManager` 是 native `jelib` 的 P/Invoke 门面。
`UpdateScript_500.dll` 的 #Strings 里也引用 `ExternDllManager`（1 次）、`libUdpSend/Recv/Connect/Close/Status/TTL` 各 1 次
（`apk_extract/dlls/UpdateScript_500.dll`，偏移 0x1a21c47、0x1950632 附近），并有日志字符串：
`================ ConnectSceneOk To SendNet ReqSceneLogin ==============`、
`============== RetSceneLogin IsIsland={0} | curGamePlayType:{1}`、
`SceneRecordManager-CheckStorage-Exception: NativeMsgManager or MsgSender is null`
→ 对局/scene 同步协议是 **C#（NativeMsgManager/MsgSender）→ AOT P/Invoke → libjelib native UDP**。

**B1-4（下发/接收函数）**：`libUdpSend` 是对 `JeUdpClient::Send` 的薄封装（反汇编见
`evidence_jelib_disasm.txt` / `jelib_syms.json`）：
```
libUdpSend  (VA 0x68dfc): cbz x0; b 0x49870  ; -> JeUdpClient::Send(outstream&,uint16,uint16,uchar*,uint,uchar)
libUdpRecv  (VA 0x68e0c): cbz x0; b 0x487a0  ; -> JeUdpClient::GetMsg(uchar*,uint*)
libUdpConnect(VA 0x68d64): operator new(0x188) -> JeUdpClient::JeUdpClient() -> JeUdpClient::Connect(host,port)
```
即 `libUdpConnect(host, port)` + `libUdpSend(...)` + `libUdpRecv(...)` 构成客户端协议接口。

### B2. 线格式（wire format，来自反汇编）

以下地址均为 `libjelib.so` 内 VA（`PT_LOAD 0` 的 vaddr==file offset）。

**B2-1 客户端→服务器数据帧（`JeUdpClient::AsyncSend` @0x5a854）**，按写入顺序：

| 偏移 | 大小 | 内容（反汇编证据） |
|---|---|---|
| 0 | u8 | 校验和：`(byte1+byte2+byte3+帧总长) & 0xFF`（0x5abc0–0x5abbc） |
| 1 | u8 | 类型/标志：**4 或 5**（0x5a92c/0x5a9a0）；标志位含义见 B2-2 |
| 2 | u32 | `this+0x90`（0x5a9cc：`ldr w9,[x19,#0x90]`）——服务端时间/同步值 |
| 6 | u16 | 发送序号 seq（atomic 计数器 `this+0x94`，0x5a8f4–0x5a904） |
| 8 | u32 | 客户端时间戳：`std::chrono::steady_clock::now()`（0x5a8bc `bl steady_clock::now`）× 常数 /1000，0x5aa20–0x5aa50；除法魔数 `0x20C49BA5E353F7CF`（/1000） |
| 12 | u16 | `this+0x98` 的 atomic 计数器+1（0x5aa54–0x5aa90） |
| 14 | u16 | 参数 w25 的高字节+低字节（**大端**写入，0x5aab8–0x5aae4）——推断为 module/消息类别 |
| 16 | u16 | 参数 w24 的高字节+低字节（**大端**写入，0x5ab0c–0x5ab38）——推断为 cmd |
| 18 | N | payload（`memcpy(buf+x22, arg, len)`，0x5ab40–0x5ab74）；可选 zstd（flag bit7） |

随后：`JeUdpSocket::send(...)` 原始发出（0x5abd4 `bl JeUdpSocket::send`），若可靠标志 w21≠0 则把该帧存入
重传表（`this+0x108` 的红黑树，key=seq，0x5abdc–0x5ac54）→ 支持 ACK/重传。

**B2-2 服务器→客户端解析（`JeUdpClient::udpParse` @0x5b9e8）**：
- 0x5ba0c–0x5ba18：`type = byte[1] & 0xF; type-1 <= 8`，跳表分发到 9 种包类型（表在 0xd5000+0xe50）；
- 0x5bab4–0x5baf4：`byte[1]` 标志位：**bit4=带 ACK 信息**（调用 `HandleAckMsg(u16@2, u32@6)`）、
  **bit5=ACK 字段在高位**（用 u32@4）、bit6/bit7 其它标志；
- 普通数据包（type 5/6）：`ackSeq = u16@2`（0x5bb30）、`payload = buf+0xa`、`len-0xa`（0x5bb60/0x5bb64）；
  **bit7=zstd 压缩**：`ldrsb w8,[buf,#1]; tbnz bit31 → Zstd::Decompress(&vec, buf+0xa, len-0xa)`（0x5bb58/0x5bd28、
  0x5bd8c），解压后再 `JeMsgQueue::PushMsg(vec, size)`；未压缩则直接 `PushMsg(buf+0xa, len-0xa)`。
- 控制包类型：type1 = 18 字节 init/cookie 响应（含 12 字节 cookie，0x5ba40–0x5ba7c）；type2 = 设置状态并更新 RTO；
  type4 = ACK；type7 = ping；（细节见证据文件）。

**B2-3 ACK 帧（`JeUdpClient::SendAckMsg` @0x5b280）**：
```
byte0 = 校验和(byte1..3+len)
byte1 = 0x14        ; 0x5b2f8: mov w9,#0x14 ; type=4 + bit4(ACK)
u32   = this+0x90   ; 0x5b324
u16   = 起始 ackSeq ; 0x5b350 (w22)
u32   = w24         ; 0x5b380
u16[] = 连续已收 seq 列表（0x5b38c–0x5b404 循环，逐个 append u16）
```
→ 与 `udpParse` 的 bit4 处理、`HandleAckMsg(u16,u32)` 对应，构成“连续序号 ACK + 重传”的可靠 UDP。

**B2-4 握手（`SendInitFlag` @0x5af24 / `SendCookieFlag` @0x5b034）**：
- init：构造 8 字节包（byte1=0x01，u32=seq，byte6=0x53('S')，byte0=校验和），发给所有已知 socket 地址；
- cookie：构造 18 字节包（byte1=0x82，u32@2=seq，**12 字节 cookie 拷贝到 @6..@17**，byte0=校验和）；
- 服务端在 type1/type2 分支中读取 12 字节 cookie 与 u32 时间/seq，写入会话状态（`this+0x29..0x31`、`+0x88`、`+0x90`）。
- 该 cookie 只是**会话令牌**（用于 NAT 会话/防伪），不是加密密钥。

### B3. 载荷编码：标准 protobuf（+ 可选 zstd），无自定义封装

**B3-1** `cmdmsg::RetLeftTime::Unmarshal`（@0x4e00c，364 B）反汇编：
```
bl decodeVarUint64(buf,&pos,&tag)     ; 0x4e060  读 protobuf tag varint
w8 = tag & 7                          ; wire_type
if (wire_type == 4) error             ; 0x4e06c  END_GROUP -> 非法
field = tag >> 3                      ; 0x4e078
if (field == 1 && wire_type == 0)     ; 0x4e07c–0x4e088
    bl decodeVarInt64(buf,&pos,this+8); 0x4e0a0  字段1 = varint int64
else
    bl skipDefaultField(buf+pos, len-pos) ; 0x4e0cc 未知字段按 wire type 跳过
```
→ 标准的 **protobuf tag/wire-type/field-number** 解析（`decodeVarUint64`/`decodeVarInt64`/`skipDefaultField`/`encodeVarint`
均为库内符号）。35 个 `cmdmsg` 消息类（`ReqSceneLogin/RetSceneLogin/ReqSceneSync/RetSceneSync/RetSceneSync_MsgFrame/
MsgPlayer/RetFramePlayer/RetTeamRank/RetAddBalls/...`）全部是 protobuf 生成类，带 `Size/MarshalTo/Unmarshal`。

**B3-2** 压缩：`msgParse`（@0x5b5a4）先取 `byte[1]` 的符号位：
```
ldrsb w8,[msg,#1]
if (w8 >= 0)  PushMsg(msg+0xa, len-0xa)          ; 未压缩
else          Zstd::Decompress(vec, msg+0xa, len-0xa); PushMsg(vec)   ; bit7 -> zstd
```
`Zstd::Decompress`（@0x5919c）签名 = `(vector<u8>& out, const char* data, size_t len)`；
libjelib 只导入 **ZSTD_decompress\***（解压侧），以及 xxhash（ZSTD 内部）——与“客户端只解压服务端压缩包”一致。

**B3-3** payload 直通：`AsyncSend` 里 payload 是 `memcpy` 原样写入帧（0x5ab70），`udpParse` 里 payload 是原样
`PushMsg`（或 zstd 解压后）——中间没有任何加密/解密调用。

### B4. 加密检查：没有自定义加密

1. **符号扫描**（`work/native/scan_jelib_crypto.py`）：libjelib 2,705 个 dynsym 中 crypto 类符号 **0 个**；
   字符串 `encrypt/decrypt/AES/XXTEA/RC4/hmac/nonce/secret/key=` 全部 0 次。
2. **指令级扫描**：`.text`（0–0xfca64）共解码 **258,713** 条指令；`eor` 共 179 条，其中带立即数的 123 条全是
   位掩码（如 `eor w7,w11,#0x1fff0000`、`#0xfff8000`）；`ldrb+eor+strb` 形式的字节 XOR 循环 **0 个**；
   没有 TEA/XXTEA 的 `0x9E3779B9` 常量、没有 AES S-box（`63 7c 77 7b f2 6b 6f c5`）。
3. **依赖/导入**：libjelib 只 `DT_NEEDED libc/libm/liblog/libz/libdl`，未定义导入只有 `socket/bind/sendto/recvfrom/getaddrinfo`
   等 + libc + `operator new/delete`/STL；无 `SSL_*/EVP_*/mbedtls_*`。全 47 库 TLS 扫描为 0（§B1-2）。
4. **帧内唯一的校验手段**：byte0 的**加法校验和**（`Σ(byte1,byte2,byte3)+帧长`，见 B2-1/B2-3）——不是 MAC/加密。
5. **会话令牌**：握手 cookie 为 12 字节随机/服务端下发会话值，仅用于会话识别（B2-4），不参与载荷变换。

**B4 结论**：对局 UDP 载荷 = **明文 protobuf（可选 zstd）**，没有 AES/XXTEA/RC4/XOR 层，也没有 TLS。

### B5. 与托管层的分工（为什么抓包能直接解）

- 托管侧（`UpdateScript_500.dll`）源码路径显示完整的网络/协议栈：
  `Assets\Script\Base\Net\{BaseNet,NetKCP,NetTCPSO,NetUdpSO,NetTCPSO,RPCClient,HandleManager,GCMsg,BytesStream}.cs`、
  `Assets\Script\Base\Net\Kcp\{Kcp,UDPSession,ByteBuffer}.cs`、`Assets\Script\Base\Compress\ZlibCompress.cs`、
  `Assets\Script\Message\*.pb.cs`（login/gate/logic/scene/space/climbing/team/… protobuf 生成类）。
- 其中 **对局/场景同步** 的消息名与 native 一致：DLL 内日志 `ConnectSceneOk To SendNet ReqSceneLogin`、
  `RetSceneLogin IsIsland=...`、`NetMsgRecord-...` 以及 **4,056 个 `cmdmsg|Xxx` 消息注册串**
  （`cmdmsg|MsgBPBaseInfo`、`cmdmsg|RetSceneSync`…）→ 托管层通过 `NativeMsgManager/MsgSender` 调用 native 的
  `cmdmsg::*` 编解码与 `libUdp*` 传输。
- 托管侧还保留自己的 KCP/TCP/UDP 封装（`NetKCP/NetTCPSO/NetUdpSO`，日志 `[KCP]/[TCP]/[UDP] proto unmarshal error:`），
  用于登录/大厅/逻辑等通道；这些同样是 protobuf，且**没有 TLS**。
- 登录/上传走**明文 HTTP**：`http://login.preternatural.cn/login`、`http://upload.preternatural.cn/upload?...`、
  `http://alpha-login.chaoziran.com/login` 等（DLL UTF-16 字符串，偏移 0x1a67200 起）。

### B6. “抓一次对局流量，客户端侧能否解出 protobuf 明文？需要什么密钥？”

**能，且不需要密钥。** 客户端侧具备全部条件：

1. **重组**：对局是 UDP（`libUdpConnect(host,port)` 后 `libUdpSend/libUdpRecv`）。抓包后按 UDP 会话/端口过滤，
   按 B2 的帧头解析（`byte1 & 0xF` 类型、bit4=ACK、bit7=zstd、10 或 18 字节头）并对 seq 去重/重排。
2. **校验**：byte0 是加法校验和（占位/完整性用），可按 B2 公式复算；
3. **解压（可选）**：bit7 置位时对 payload 做 zstd 解压（标准 frame，直接 `zstd -d` 即可）；
4. **protobuf 解码**：payload 是标准 protobuf 二进制（tag=varint，wire type，field number），
   任意 protobuf 解码器（带 schema）可直接解出明文；
5. **无需密钥**：全链路无 AES/XXTEA/RC4/XOR/TLS（B4）；唯一“秘密”是登录 token，而登录走明文 HTTP（B5），
   抓包即可拿到；token 只用于登录鉴权，不参与对局帧加密。

**还缺什么**：protobuf 的 **schema（字段号→字段名/类型）**。两条恢复途径：
- 从 native `libjelib.so` 的 `cmdmsg::*::MarshalTo/Unmarshal` 反汇编恢复字段号/线型（本报告已给出
  `RetLeftTime::Unmarshal` 的样例：field 1 = varint int64；其余 35 个类结构相同，可批量反汇编）；
- 托管侧 `UpdateScript_500.dll` 的 `cmdmsg|Xxx` 注册表 + 混淆类（如 `GJIPJDLMBIB`）做交叉验证。

**结论**：对局流量在客户端侧**可解到 protobuf 明文，不需要任何密钥**；工程成本在于“UDP 重组 + 帧头/ACK 处理 +
protobuf schema 恢复”，而不是解密。

---

## C. 局限 / 未验证项（如实记录）

1. 没有真机/抓包环境，**未做动态抓包验证**；B2 的帧头字段语义（u32@2/@8、u16@12 的具体含义）来自静态反汇编推断，
   仅 byte0/byte1（校验和、类型/flags）与 payload 偏移（0xa / 0x12）是直接证据。
2. `cmdmsg` 消息的完整 protobuf schema 未逐类恢复（仅给出机制与一个样例类）。
3. 托管侧 KCP/TCP 通道的具体使用场景（大厅 vs 对局）未做运行时确认；本报告确认的是“场景同步类消息
   （Req/RetSceneLogin、Req/RetSceneSync）在 native `cmdmsg` 中实现，且由 C# 调用”。
4. `libEncryptor.so` 的用途未完全定位（JNI + rand/mem，无网络/地图符号；可能是资源/SDK 的加密辅助），
   与“对局 UDP 载荷无加密”的结论不冲突（libjelib 路径不依赖它）。

---

## D. 产物与复现

| 文件 | 说明 |
|---|---|
| `work/native/scan_libs.py` / `native_scan.{json,txt}` | 47 个 native 库的字符串/符号关键字扫描（dungeon/terrain/room/网络/加密） |
| `work/native/scan_dlls.py` / `dll_scan.json` | 18 个热更 DLL 的 socket/kcp/protobuf/crypto 关键字扫描 |
| `work/native/dll_source_paths.{txt,json}` | DLL 内泄露的 8,000+ 条 `.cs` 源文件路径（网络/协议/模块结构） |
| `work/native/parse_dll_meta.py` | UpdateScript 的程序集引用/类型/方法统计（用于确认 `cmdmsg|*` 注册表、`ExternDllManager` 引用） |
| `work/native/jelib_disasm.py` | libjelib 反汇编工具（自动解析 PLT veneer → 导入符号标注） |
| `work/native/evidence_jelib_disasm.txt` | 关键函数反汇编证据：`AsyncSend`/`udpParse`/`SendAckMsg`/`RetLeftTime::Unmarshal`/`msgParse`/握手帧 |
| `work/native/scan_jelib_crypto.py` | libjelib `.text` 全量 XOR/加密常量扫描（258,713 条指令） |
| `work/native/jelib_syms.json` | 关键函数 VA/大小 |

复现：
```bash
cd /Users/xiaofeiwu/Documents/my-test/game
.venv/bin/python work/native/scan_libs.py
.venv/bin/python work/native/scan_dlls.py
.venv/bin/python work/native/scan_jelib_crypto.py
.venv/bin/python work/native/jelib_disasm.py '_ZN11JeUdpClient9AsyncSendER9outstreamttPhjh' 150
```
