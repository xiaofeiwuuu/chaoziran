# IL2CPP global-metadata.dat 解密与 AOT 分析报告

游戏：《超自然行动组》 `com.pi.czrxdfirst`（Unity 2022.3.46f1 + IL2CPP + HybridCLR，构建变体 `_acesafe`）
分析对象：`game-data/files/il2cpp/Metadata/global-metadata.dat`（15,972,376 字节，与 base.apk 内副本一致）
二进制：`apk_extract/lib/arm64-v8a/libil2cpp.so`（100,293,672 字节）

> **重要更正**：此前“只有前 256 字节被 XOR、正文全明文”的结论不完整。实测加密面覆盖约 **25.03%** 的文件
> （首 4 KiB 页 + 每 64 KiB 周期内的 16 KiB 条带）。只解 256 字节虽然能还原出合法的 header，
> 但会留下 3,981,312 字节（约 24.9% 的文件）仍是密文，导致约 1/4 的字符串/类型名变成乱码。
> 完整的可复现算法见第 1 节与 `decrypt_meta.py`。

---

## 0. 结论速览

| 项目 | 结果 |
|---|---|
| 文件级加密 | **字节级 XOR 0x66**（等价于 32 位字 XOR `0x66666666`），但不是整文件，而是“首 4 KiB 页 + 每 64 KiB 周期内 16 KiB 条带” |
| header 前 8 字节 | XOR 之后被保护器改写为 marker `0x12724394 / 0xEC9E4B18`；解密时强制恢复 `0xFAB11BAF / 31` |
| 未知区域 | `[0x1000, 0x5000)` 16 KiB 强加密块（熵 7.99，非 XOR66），只覆盖 `stringLiteral` 表 #480–#2527，**不影响类型/程序集解析** |
| 版本/结构 | metadata version = **31**；`Il2CppTypeDefinition` = **88 B**（不是 92）、`Il2CppImageDefinition` = 40 B、`Il2CppAssemblyDefinition` = 64 B、`Il2CppMethodDefinition` = 36 B |
| 解析结果 | 96 images、96 assemblies、14,968 typeDefinitions；方法/字段/属性/事件/类型/镜像/程序集名称 **全部 100% 可读** |
| 游戏逻辑位置 | **不在 AOT**。AOT `Assembly-CSharp.dll` 只有 7 个类型（`AOTGenericReferences` 等），AOT 中 `Climb/Dungeon/DunGen/Room` 类型名 0 命中；游戏逻辑在 HybridCLR 热更 DLL（`UpdateScript_500.dll` 等） |
| 关键产物 | `work/il2cpp/global-metadata.dec.dat`、`decrypt_meta.py`、`parse_meta.py`、`aot_assemblies.txt`、`meta_parsed.json` |

---

## 1. 加密算法（文件级，已完全验证）

源码见 `work/il2cpp/decrypt_meta.py`，核心：

```python
XOR_BYTE = 0x66
PAGE     = 0x1000     # 4 KiB
PERIOD   = 0x10000    # 64 KiB
STRIPE   = (0x1000, 0x5000)   # 每个周期内 [0x1000, 0x5000) 共 16 KiB

# 1) 首 4 KiB 页
[0x0000, 0x1000)                      ^= 0x66     # 对每个字节
# 2) 每 64 KiB 周期的 16 KiB 条带（k = 1..243；k=0 的条带是下面说的强加密块，跳过）
[k*0x10000 + 0x1000, k*0x10000 + 0x5000)  ^= 0x66
# 3) 恢复被保护器改写的 header 前两个 32 位字
word[0] = 0xFAB11BAF   # sanity
word[1] = 31           # Il2Cpp metadata version
```

- 共 **244 段**（1 页 + 243 条带），XOR 覆盖 **3,985,408 字节**（占文件 24.95%）。
- `[0x1000,0x5000)` 是第 1 个条带的位置，但它被换成了强加密数据（见 1.3），脚本按原样保留。
- 第 2 个字之后的 header 字段（offset/size 对）都能由条带 XOR 正确还原。

### 1.1 证据 A：0x66 条带的统计指纹
对原始文件的每个 4 KiB 块统计“各 mod-4 位置的主导字节”：

| 区间 | mod0 | mod1 | mod2 | mod3 | 判定 |
|---|---|---|---|---|---|
| `0x1000–0x1FFF` | 随机 | 随机 | 随机 | 随机 | 强加密块（见 1.3） |
| `0x5000–0x10FFF` | 小值 | **0x00** (50%) | **0x00** (50%) | **0x00** (100%) | 明文 |
| `0x11000–0x14FFF` | 小值 | **0x66** (50%) | **0x66** (50%) | **0x66** (100%) | XOR 0x66 |
| `0x15000–0x20FFF` | 小值 | 0x00 | 0x00 | 0x00 | 明文 |
| …（每 0x10000 重复） | | | | | |

原因：metadata 表项是 32 位小端整数，最高字节（`offset%4==3`）几乎总是 `0x00`；XOR 0x66 后变 `0x66`。
该“每 64 KiB 出现一次 16 KiB 的 0x66 条带”的规律从 `0x11000` 一直重复到文件尾 `0xf35000`，共 243 段。

### 1.2 证据 B：条带解密后表项立即合法
以 `stringLiteral` 表（文件 offset 0x100 起，条目 = `{uint32 length; uint32 dataIndex;}`，dataIndex 必须 < 0x74AA4）为例：

```
0x11000 raw words : 0x6666665c 0x66627406 0x66666661 0x666274fc
0x11000 XOR 0x66  : 0x0000003a 0x00041260 0x00000007 0x0004129a
                    (length=58, dataIndex=266848) (length=7, dataIndex=266906)   ← 合法
```

### 1.3 特例：16 KiB 强加密块 `[0x1000, 0x5000)`
- 熵 = **7.99**（其余文件主体 ~5.9），无重复 16 字节块（非 ECB），**不是** XOR 0x66（XOR 后表项仍非法）。
- 全文件高熵（>7.5）块扫描只有 4 处：本块 `[0x1000,0x5000)` 以及 `[0x864000,0x865000)`、
  `[0x890000,0x892000)`、`[0x8b8000,0x8b9000)`（后三者位于 `fieldAndParameterDefaultValueData`，
  是默认值二进制数据，天然高熵）。
- 它覆盖 `stringLiteral` 表 **#480–#2527（2048 条）**，因此解密产物中这 2048 条 literal 表项仍是乱码；
  其指向的 literal 数据在 `stringLiteralData` 段内、仍由条带 XOR 正常还原。
- 未解出该块的算法（见第 7 节“未完成项”）。它不影响 `typeDefinitions / images / assemblies / methods` 等结构表。

### 1.4 证据 C：header 与段链
解密后 header（32 位小端）：

```
word0 = 0xFAB11BAF   word1 = 31
stringLiteral             off=0x00000100 size=0x000226a0
stringLiteralData         off=0x000227a0 size=0x00074aa4
string                    off=0x00097244 size=0x0022fa4c
typeDefinitions           off=0x00c6d4f4 size=0x00141940
images                    off=0x00daee34 size=0x00000f00
assemblies                off=0x00dafd34 size=0x00001800
…
exportedTypeDefinitions   off=0x00f38748 size=0x000030d0
```

- 31 个 section 依次首尾相接（仅 `fieldAndParameterDefaultValueData` 前有 4 字节对齐 padding），
  末端 = `0x00f3b818` = **15,972,376 = 文件大小**。
- 字符串段开头（解密后）：`mscorlib\0\0\x10...mscorlib.dll\0<Module>\0EmbeddedAttribute\0Microsoft.CodeAnalysis...`，正常。

---

## 2. 为什么必须是“条带”而不是“只解 256 字节”

`string` 段（0x97244，2,292,300 字节）的 4 KiB 块可打印率统计：

```
block 0x00097244  raw=1.000 xor66=0.522   → 明文
block 0x000a1244  raw=0.223 xor66=1.000   → 被 XOR
block 0x000b1244  raw=0.442 xor66=1.000   → 被 XOR
block 0x000c1244  raw=0.230 xor66=1.000   → 被 XOR
…
```

直接用原始文件读类型名会得到控制字符；`XOR 0x66` 之后变回可读标识符。实例（类型 #118 的 nameIndex = 106073，
绝对位置 `0x97244+106073 = 0xB109D`）：

```
raw  : 2b 09 02 13 0a 13 15 34 0f 08 01 66 24 07 14 14 03 12 12 34 …   ← 乱码
dec  : 4d 6f 64 75 6c 75 73 52 69 6e 67 00 42 61 72 72 65 74 74 52 …   ← "ModulusRing"
       ("ModulusRing" / "BarrettReduction" / "Difference", Mono.Security)
```

若只 XOR 前 256 字节（work/lead 的旧产物），`0x1000–0x10000` 之外的所有 243 个条带共 3,981,312 字节
仍是密文 → 约 24.9% 的数据/名称错误。

---

## 3. 验证结果（全部通过）

解密文件：`work/il2cpp/global-metadata.dec.dat`

| 校验项 | 结果 |
|---|---|
| magic / version | `0xFAB11BAF` / `31` |
| section 链 | 连续（仅 1 处 4B 对齐 padding），末端 == 文件大小 15,972,376 |
| typeDefinitions | 14,968 条 × 88 B = 1,317,184 B（`size%88==0`），名称 **14968/14968** 可打印 |
| methods | 131,449 条 × 36 B，名称 **131449/131449** 可打印 |
| fields | 66,877 条 × 12 B，名称 **66877/66877** 可打印 |
| properties | 26,600 条 × 20 B，名称 26600/26600 可打印 |
| events / images / assemblies | 384 / 96 / 96 条，名称全部可打印 |
| genericParameters | 6,418 条 × 16 B，名称全部可打印 |
| images 类型区间 | 96 个 image 的 typeStart/typeCount 首尾相接，总和 == 14,968 == typeDefinitions 条数 |
| parameters | 159,311 条，159,191 条可读（120 条为正常“空参数名/空串”，非解密问题） |
| stringLiteral | 17,620 条中 15,572 条 length/dataIndex 合法，坏条目恰好全部落在 `[0x1000,0x5000)` 强加密块（#480–#2527 = 2048 条） |

v31 结构尺寸（用于定长数组解析，也解释了“92 字节漂移”的原因）：

```
Il2CppGlobalMetadataHeader   = 256 B  (2 + 31*2 个 uint32)
Il2CppTypeDefinition         =  88 B  (16×u32 + 8×u16 + bitfield + token)
                                     // v31 没有 customAttributeIndex/byrefTypeIndex/rgctx 字段，
                                     // 所以不是 92B；用 92B 解析会从第 5 条开始错位
Il2CppImageDefinition        =  40 B  → 0xf00/40 = 96
Il2CppAssemblyDefinition     =  64 B  → 0x1800/64 = 96
Il2CppMethodDefinition       =  36 B  → 0x483504/36 = 131,449（v31 新增 returnParameterToken）
Il2CppPropertyDefinition     =  20 B  → 0x81e20/20 = 26,600
Il2CppEventDefinition        =  24 B  → 0x2400/24 = 384
Il2CppParameterDefinition    =  12 B  → 0x1d2bb4/12 = 159,311
Il2CppFieldDefinition        =  12 B  → 0xc3edc/12 = 66,877
Il2CppGenericParameter       =  16 B  → 0x19120/16 = 6,418
```

（各 size 均整除，可作为 v31 结构正确性的独立证据。）

---

## 4. AOT 程序集清单（metadata images，96 个）

完整清单见 `work/il2cpp/aot_assemblies.txt`；摘要：

- **框架/托管库**：mscorlib、System、System.Core、System.Xml、System.Net.Http、System.Configuration、
  Mono.Security、System.Numerics、System.Runtime.Serialization、System.IO.Compression …
- **Unity 引擎模块**：UnityEngine.CoreModule、UIElementsModule、UI、TextMeshPro、Unity.Mathematics、
  Unity.Collections、Unity.Burst、Unity.Timeline、Unity.AI.Navigation、URP 相关（
  `Unity.RenderPipelines.Universal.Runtime_30.dll`、`…Core.Runtime_10.dll`）、各类 `UnityEngine.*Module` …
- **第三方插件**：Sentry.*（sentry-unity 5.1.1）、DOTween/DOTweenPro、zxing.unity、Cinemachine、
  MagicaCloth2 相关（在 ScritpsStart）、AkSoundEngine P/Invoke …
- **HybridCLR**：`HybridCLR.Runtime.dll`（22 个类型）→ 确认使用 HybridCLR 热更框架。
- **游戏自己的 AOT 程序集（都很小，仅桥接/插件）**：
  - `Assembly-CSharp.dll` —— **7 个类型**：`<Module>`、**`AOTGenericReferences`**、`MonoScriptData`、
    `UnitySourceGeneratedAssemblyMonoScriptTypes_v1`、`__StaticArrayInitTypeSize=26/57`、`<PrivateImplementationDetails>`
  - `Assembly-CSharp-firstpass.dll` —— 20 个类型：`Decal`、`ShellController`、`Tester`、`SubMeshAdaptor`、
    `Beebyte.Obfuscator.*` 特性等（标准首过/插件程序集，无业务类型）
  - `ScritpsStart.dll` —— 413 个类型：启动器 `ScriptsStart`、Ace SDK（`AceSdkClientPacket`、
    `InitAceClient5Routine`…）、Wwise P/Invoke、MagicaCloth2、IngameDebugConsole、PuzzleBox 等第三方插件
  - `Debuger.dll`（2）、`OverdrawForURP_40.dll`（8）、`__Generated`（5，IL2CPP 内部）
  - **`UpdateScript_500.dll` / `PluginsInit_300.dll` / `PluginsDunGen_100.dll` / `GAMI.Runtime_400.dll` /
    `ScriptCommonUtils_200.dll` / `IL2CppScripts_0.dll` 等“游戏逻辑程序集”均不在 AOT images 中**。

前 20 个 typeDefinitions（验收要求）：

```
0 <Module>                                    1 Microsoft.CodeAnalysis.EmbeddedAttribute
2 System.Runtime.CompilerServices.IsUnmanagedAttribute  3 Error
4 ErrorInfo                                   5 NodeType
6 DirectoryEntry                              7 FileStatus
8 FileTypes                                   9 FileStatusFlags
10 UserFlags                                  11 Permissions
12 UTimBuf                                    13 TimeValPair
14 Sys                                        15 Libraries
16 ResultCode                                 17 TimeZoneDisplayNameType
18 Globalization                              19 RegistryOptions
```

（均为 mscorlib/Mono.Posix 等框架类型，符合“AOT 无游戏逻辑”的判断。）

---

## 5. 关键字类型名清单（Climb / Dungeon / DunGen / Room / Map）

对 AOT metadata 的 14,968 个类型（名字＋命名空间，忽略大小写）全量正则匹配：

| 关键字 | AOT 命中数 | 说明 |
|---|---|---|
| `Climb` | **0** | 0 个类型名；字符串段里只有 `UnityEngine.AI.NavMeshBuildSettings.m_AgentClimb`（标准 Unity 字段） |
| `Dungeon` | **0** | 无 |
| `DunGen` | **0** | 无（原始文件里也搜不到该字面量） |
| `Room` | **0** | 0 个类型名（字符串段命中均为 Wwise `AkRoomParams` / `AkSpatialAudio*` 等 AOT P/Invoke） |
| `Map` | 153 | 全部是框架/Unity/插件类型：如 `Unity.Collections.NativeHashMap*`、`UnityEngine.Tilemaps.Tilemap*`、`System.Reflection.Internal.MemoryMappedFile*`、`MagicaCloth2.GridMap\`1` 等，**无游戏业务 Map 类型** |

结论：**AOT metadata 中不存在游戏自身玩法逻辑的类型**（DunGen/Climb/Dungeon/Room 全部为 0）。

---

## 6. 游戏逻辑在 HybridCLR 热更 DLL（而非 AOT）

### 6.1 APK 内的热更 DLL（不在 AOT metadata 中的程序集）

`base.apk` 的 `assets/android/data/code/` 下是“程序集资产”，与 `apk_extract/dlls/` 解出的 MZ 文件对应：

```
assets/android/data/code/updatescript_500.dll.ab_u_b9cbba…      14,044,568 B  → UpdateScript_500.dll (30,062,592 B 解出)
assets/android/data/code/pluginsinit_300.dll.ab_u_1cdd5a…        1,045,590 B  → PluginsInit_300.dll
assets/android/data/code/gami.runtime_400.dll.ab_u_e4a42d…         133,420 B  → GAMI.Runtime_400.dll
assets/android/data/code/pluginsdungen_100.dll.ab_u_fcf3a0…          3,937 B  → PluginsDunGen_100.dll
assets/android/data/code/scriptcommonutils_200.dll.ab_u_1da8fe…    101,048 B  → ScriptCommonUtils_200.dll
assets/android/data/code/pluginsbase_100.dll.ab_u_ae8a7c…           58,549 B  → PluginsBase_100.dll
assets/android/data/code/il2cppscripts_0.dll.ab_u_8a379b…          114,713 B  → IL2CppScripts_0.dll
assets/android/data/code/ak.wwise.unity.api_100.dll.ab_u_06b1a2…   126,009 B  → AK.Wwise.Unity.API_100.dll
…（共 18 个 .dll.ab 资产）
```

这些程序集名 **全部不出现在 AOT metadata images（96 个）里**，由 HybridCLR 在运行时加载
（`HybridCLR.Runtime.dll` 在 AOT images 里，是加载器）。

### 6.2 交叉验证：热更 DLL 内确实包含游戏逻辑
对 `apk_extract/dlls/*.dll` 做标识符扫描：

```
UpdateScript_500.dll      : RoomDropdownItemNode.cs / Climbing.pb.cs / Room.pb_Ext.cs / EditorItemEntity_Room.cs …
PluginsInit_300.dll       : get_ClimbingMiasma / SetRoomId / RoomPosDic / m_DungeonShadowsBufferId / CheckNextRoomOK …
ScriptCommonUtils_200.dll: defaultClimbMapId / RoomPartyPageUI / LiveRoomHallUI / ShowRoomFastChatUI …
GAMI.Runtime_400.dll      : PlayClimbRopeUpDownSound / AkRoomAwareObject …
PluginsDunGen_100.dll     : DunGen / PluginsDunGen_100.pdb
```

因此“游戏自己的逻辑到底在 AOT 还是热更 DLL”的答案是：**在 HybridCLR 热更 DLL**。
AOT 只保留了框架 + 插件 + HybridCLR 桥接（`Assembly-CSharp.dll` 的 `AOTGenericReferences` 就是
HybridCLR 用于登记 AOT 泛型实例的典型标志）。

---

## 7. libil2cpp.so / libFairGuard.so 的算法证据（如实记录）

### 7.1 已找到的强力证据：metadata 加载被 ACE/tprt shell 以 inline hook 接管

`libil2cpp.so` 的 `.dynstr`（VA == 文件偏移的只读段，`.dynstr` addr=off=0xf57050）里有一组保护器注入的符号名：

```
file 0xf7274c  g_tprt_pfn_array
file 0xf72780  stub_decrypt_elf
file 0xf7279b  stub_read / stub_write / stub_close / stub_mmap / stub_munmap / stub_dlsym
file 0xf727d2  stub_fopen / stub_fread / stub_fwrite / stub_fclose
file 0xf72899  ELF_HOOK_BRIDGE_MetadataCache_Register
file 0xf7297c  ELF_HOOK_BRIDGE_LoadMetadataFile        ← metadata 文件加载被 hook
file 0xf7299d  ELF_HOOK_LoadMetadataFile
file 0xf72a04  g_tprt_ori_array
file 0xf72bcf  ELF_HOOK_BRIDGE_unity_fileaccessor_read ← Unity 文件读取被 hook（可按块解密）
file 0xf72bf7  ELF_HOOK_unity_fileaccessor_read
file 0xf72cda  libunpacker_16k_align.so                 ← ELF/数据解包运行时
file 0xf72cfc  libtprt.so                               ← 腾讯 ACE tprt 保护运行时
```

`libunity.so`（从 base.apk 解出，25,216,504 B）的 `.dynstr` 中有完全相同的注入符号
（`ELF_HOOK_BRIDGE_MetadataCache_Register` @0x378f、`ELF_HOOK_BRIDGE_LoadMetadataFile` @0x3872、
`ELF_HOOK_BRIDGE_unity_fileaccessor_read` @0x3ac5、`stub_decrypt_elf` @0x3676、`libtprt.so` @0x3bf2）。
上述 `stub_*` / `ELF_HOOK_*` / `g_tprt_*` 是 **ACE “tprt” shell** 的典型符号：它在加载时解密自身代码、
对目标函数打 inline hook（`LoadMetadataFile`、`unity_fileaccessor_read`），metadata 的解密即发生在这两个 hook 里。
这也解释了为什么“正文看起来是明文”：hook 只按条带解密，磁盘上仍有 25% 是密文。

### 7.2 为什么没能把 `0x66666666` 的字面量贴出来
对 **APK 内全部 47 个 arm64 .so** 做了穷举搜索，均未找到保护算法的明文常量：

- 文件字节 `94 43 72 12`（0x12724394 LE）、`AF 1B B1 FA`（0xFAB11BAF LE）、`66 66 66 66` 作为算法常量：**0 命中**；
- ARM64 `MOVZ+MOVK` 组合常量 `0x66666666`（`movz w,#0x6666; movk w,#0x6666,lsl#16` 及其 X 变体）：**0 命中**；
- `MOVZ W/X, #0x66` 全 libil2cpp 仅 2 处（0x2ac7f4c、0x4a0a3e8），反汇编均为无关代码
  （前者是 0..0x83 的查表返回值，后者是几何/浮点判定里的 `0x66=102` 常量）；
- `0x66666666` 在 libil2cpp 里作为数据只出现在浮点/双精度常量中（如 `.rodata` 0xf74440 处的
  `0x4062566666666666` 等）；`libFairGuard.so`、`libEncryptor.so`、`libtersafe2.so`、`libsecsdk.so` 中均无该常量；
- 自定义 magic `0x12724394` 的 MOVZ/MOVK 组合在所有库中也是 0 命中。

原因：metadata 解密代码不在明文段，而在 tprt shell 的加密载荷里（`stub_decrypt_elf` / `libunpacker_16k_align.so`
启动时解密自身代码，且 hook 名只以字符串形式存在于 `.dynstr`，没有直接数据引用）。因此
**“0x66666666 常量/反汇编片段”这一项无法给出真实地址**；本报告给出的替代证据是
`sections/hook 符号 + 文件结构学复原 + 全表解析验证`（见第 1–3 节），后者已能 100% 复现正确结果。

### 7.3 其它相关线索（佐证“运行时接管”）
- `libbootstrap.so`（APK 内，940,328 B）导出 `Java_com_je_game_boot_Boostrap_init` /
  `Java_com_je_game_boot_Boostrap_setUseDataDir`，内含 **xhook PLT hook**、`ShadowZip`（影子 APK zip）、
  `patch_so`、`[bootstrap] Java init / data_file_path / can't access data dir` 等字符串，
  是游戏的补丁/热更加载器（Java 日志 `[JeBaseUnityPlayerActivity] StartUnity | Boostrap il2cppPath:` 对应它）。
- `classes2.dex` 中 `Lcom/je/game/JeGameUtility;->JeCheckIL2CPPIntact` 使用
  `"%s/Metadata/global-metadata.dat"` 路径（外置 `getExternalFilesDir("il2cpp")`），
  `Lcom/je/game/JePatchsHandler` 处理 `assets_bin_Data.zip / lib_arm64-v8a_libil2cpp.so.zip / patch.ver`，
  并在异常时删除外置 il2cpp 目录；即 **Java 侧只做补丁管理/完整性检查，不做 metadata 解密**。
- `libFairGuard.so` 存在且导出/字符串很少（`FairGuard`），未发现任何 metadata / global-metadata 相关字符串，
  也无 AES/MD5/SHA 常量；它更像是通用反作弊/风控 SDK，而非 metadata 解密器。

---

## 8. 未完成 / 局限（如实记录）

1. **`[0x1000,0x5000)` 16 KiB 强加密块**没有解出（熵 7.99，非 XOR66，无重复块，排除简单 ECB/XOR）。
   影响：`stringLiteral` 表 #480–#2527 共 2048 条 literal 表项仍是乱码；不影响类型/程序集/方法等表的解析。
   怀疑为 ACE tprt shell 的“关键数据强加密”，密钥/算法在加密 shell 载荷内，未在明文段出现
   （见 7.2 的穷举结果）。
2. 未能在 libil2cpp.so/libFairGuard.so 的明文代码里定位 XOR 循环（原因见 7.2），
   仅能给出 hook 符号级证据。若需要指令级反汇编，需要动态 dump 解密后的 shell 代码（如 Frida/内存 dump）。
3. `libFairGuard.so` 的定位只做了字符串/常量/符号层面的排除，未做深入逆向。

---

## 9. 产物与复现

| 文件 | 说明 |
|---|---|
| `work/il2cpp/global-metadata.dec.dat` | 解密后的 metadata（15,972,376 B；可直接喂 Il2CppDumper v31） |
| `work/il2cpp/decrypt_meta.py` | 文件级解密脚本（含条带算法、强加密块说明），`python3 decrypt_meta.py` 复现 |
| `work/il2cpp/parse_meta.py` | v31 parser：header/images/assemblies/typeDefinitions + 关键字过滤 |
| `work/il2cpp/meta_parsed.json` | 解析结果 JSON（96 images、96 assemblies、关键字类型） |
| `work/il2cpp/aot_assemblies.txt` | 96 个 AOT image 清单（名称 + typeStart/typeCount） |
| `work/il2cpp/keyword_types_aot.txt` | 关键字（Climb/Dungeon/DunGen/Room/Map）在 AOT 类型名中的全部命中明细 |

复现：

```bash
cd /Users/xiaofeiwu/Documents/my-test/game
.venv/bin/python work/il2cpp/decrypt_meta.py      # 生成 work/il2cpp/global-metadata.dec.dat
.venv/bin/python work/il2cpp/parse_meta.py        # 校验 + 输出 AOT 清单/关键字类型
```
