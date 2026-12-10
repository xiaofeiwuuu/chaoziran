# IL2CPP global-metadata 加密范围判定 + 可解析管线（metadata-pipeline / task-3）

日期：2026-12-09 · 目标文件：`game-data/files/il2cpp/Metadata/global-metadata.dat`
（15,972,376 字节 = 0xF3B818）· libil2cpp.so 路径含 `acesafe` + APK 内 `libFairGuard.so`

---

## 0. 结论（TL;DR）

| 问题 | 结论 |
|---|---|
| 是否只有头部被改？ | **不是。是"分段加密"**：文件按 **4 KiB 页**被挑着用 `XOR 0x66666666` 加密，共 **1100 / 3900 页 = 4,505,600 B = 28.21%**；另有 **6 页（24,576 B）强加密**（熵 7.93–7.99，XOR 不可恢复） |
| 正文是否明文？ | **大部分是明文但混着 XOR 页**。如果只解头部，`typeDefinitions` 会有 **50.0%（7482/14968）** 的类型名读不出来；这对 Il2CppDumper 是致命的 |
| magic 还原方法 | 头部 64 个 32 位词 **逐词 XOR `0x66666666`**（LE）；其中 magic/version 两个词被保护器**额外覆写**（XOR 后仍不是 0xFAB11BAF/31），必须显式改写为 `0xFAB11BAF` / `31` |
| 版本 | 31（lead 从 .so 得到；header/struct 尺寸与 v29+（Il2CppDumper v31 布局）一致） |
| 类型数 | **14,968**（`work/dumper/types.txt`，全部名字有效；`sum(images.typeCount)=14968`） |
| AOT 程序集 | **96 个 image / 96 个 assembly**，含 `Assembly-CSharp.dll`（但只有 7 个编译器生成类型） |
| DunGen/Climb/CZR/Room 类型 | AOT 里 **0 个**（`Map` 有 171 个命中，全是框架类型如 `ProbabilisticMap`、`ObjectMap`）。游戏逻辑确实在 HybridCLR 热更 DLL 里（task-2 线）——AOT 这条路查不到地图/房间类 |

**给 lead 的重要修正**：`work/lead/global-metadata.dec.dat` 只修了头部 256 B，**不是可直接解析的 metadata**；缺少"XOR 页回写"这一步时 50% 类型名是乱码。本目录已产出完整修复版
`work/dumper/global-metadata.repaired.dat`（可直接喂 Il2CppDumper），以及纯 Python 解析管线。

---

## 1. 头部/magic 的独立验证

### 1.1 原始数据

```
offset 0x00: 94 43 72 12 | 18 4b 9e ec | 66 67 66 66 | c6 40 64 66 | c6 41 64 66 | ...
             magic=0x12724394            version=0xEC9E4B18
```

### 1.2 XOR 试验结果

| 尝试 | 结果 |
|---|---|
| 单字节 XOR（256 个 key）能否得到 magic=0xFAB11BAF | **全部失败**（无解） |
| 统一 32 位常量（由 magic 反推 = `0xE8C3583B`） | 可让 magic 成立，但 version 变成 0x045D1323，header 其它字段全乱 → **不是整头统一 XOR** |
| 逐 32 位词 `^ 0x66666666`（word 2..63） | **成立**：word2→0x00000100(stringLiteralOffset)，word3→0x000226A0(size)，word4→0x000227A0(=0x100+0x226A0)…31 个 (offset,size) 对首尾相接 |
| 由 magic 反推需要的常量 vs 由 version 反推 | 0xE8C3583B vs 0xEC9E4B07(若=31) → 不同 ⇒ magic/version 被保护器**单独覆写**（它就是 0x12724394 / 0xEC9E4B18），必须显式 patch |
| XOR 后的 version 词 | 0x8AF82D7E —— 非法版本号，进一步证明被覆写 |

**头部还原算法（已实现于 `metaparse.py:recover_header`）**
1. 前 256 B 按 `<64I` 取出，逐词 `^ 0x66666666`；
2. `words[0]=0xFAB11BAF`，`words[1]=31`；
3. 写回。

### 1.3 section 链验证（决定性证据）

XOR 还原后的 31 组 (offset,size)：

```
stringLiteral                        off=0x00000100 size=0x000226A0
stringLiteralData                    off=0x000227A0 size=0x00074AA4   (链连续)
string                               off=0x00097244 size=0x0022FA4C
events                               off=0x002C6C90 size=0x00002400
properties                           off=0x002C9090 size=0x00081E20
methods                              off=0x0034AEB0 size=0x00483504
parameterDefaultValues               off=0x007CE3B4 size=0x00007CF8
fieldDefaultValues                   off=0x007D60AC size=0x00044FE8
fieldAndParameterDefaultValueData    off=0x0081B098 size=0x000A93CC   (+4 对齐缝)
fieldMarshaledSizes                  off=0x008C4464 size=0x0000B370
parameters                           off=0x008CF7D4 size=0x001D2BB4
fields                               off=0x00AA2388 size=0x000C3EDC
genericParameters                    off=0x00B66264 size=0x00019120
genericParameterConstraints          off=0x00B7F384 size=0x00003D58
genericContainers                    off=0x00B830DC size=0x0000F770
nestedTypes                          off=0x00B9284C size=0x0000486C
interfaces                           off=0x00B970B8 size=0x00005064
vtableMethods                        off=0x00B9C11C size=0x000B1FA8
interfaceOffsets                     off=0x00C4E0C4 size=0x0001F430
typeDefinitions                      off=0x00C6D4F4 size=0x00141940
images                               off=0x00DAEE34 size=0x00000F00
assemblies                           off=0x00DAFD34 size=0x00001800
metadataUsageLists                   off=0x00DB1534 size=0x00002698
metadataUsagePairs                   off=0x00DB3BCC size=0x000007D4
fieldRefs                            off=0x00DB43A0 size=0x0011D7E8
referencedAssemblies                 off=0x00ED1B88 size=0x000538A0
attributeData                        off=0x00F25428 size=0x0000BC38
attributeDataRange                   off=0x00F31060 size=0x000076E8
unresolvedVirtualCallParameterTypes  off=0x00F38748 size=0 (空)
unresolvedVirtualCallParameterRanges off=0x00F38748 size=0 (空)
windowsRuntimeTypeNames              off=0x00F38748 size=0x000030D0
chain end = 15,972,376 == 文件大小 ✔
```

完整表格在 `work/dumper/sections.txt`，原始证据在 `work/dumper/entropy_evidence.txt`。

---

## 2. 加密范围判定（任务核心）

### 2.1 熵：正文远不是 8.0，但也不是"纯明文"

```
header 0x000-0x0FF (256 B)   H=5.253
body   0x100-0xFFF (3840 B)  H=3.440
file   0x000-0xFFFF (64 KiB) H=5.789
whole file                   H=5.919
per-1MiB 块：H 在 4.70 ~ 6.21 之间（见 entropy_evidence.txt 表）
tail 最后 4 KiB               H=4.153
整文件字节直方图：0x00=22.84%  0x66=7.83%  0xFF=6.48%  可打印=40.47%
```

⇒ 正文**不是**整体强加密（否则 H≈7.99）。但 `0x66` 占 7.83% 明显异常（正常 metadata 的 `0x66` 只有 1–2%）——这是"明文 NUL 被 XOR 成 0x66"留下的指纹。

### 2.2 4 KiB 页级分类（判定算法）

对每页：解码 `x = raw ^ 0x66`，比较 raw/解码后的 NUL 数、可打印率、UTF-8 合法性：

- raw 有 NUL 且解码后没有 ⇒ 明文（metadata 二进制表大量 NUL 填充）；
- raw 几乎无 NUL 但解码后有 NUL ⇒ 曾 XOR；
- 解码后可打印率 >85% 而 raw 不是 ⇒ XOR 过的 ASCII 文本；
- 解码后是合法 UTF-8 而 raw 不是 ⇒ XOR（用于 CJK 文本页）。

结果（全文件 3900 页）：

| 类别 | 页数 | 字节 | 占比 |
|---|---|---|---|
| 明文 PLN | 2794 | 11,444,224 | 71.65% |
| XOR 0x66666666 | **1100** | **4,505,600** | **28.21%** |
| 强加密 RND（H>7.85） | 6 | 24,576 | 0.15% |

XOR 页共 **237 段**连续区间（长度分布 1,3,4,5,11,46,118 页…），全部 4 KiB 对齐。
完整页号列表：`work/dumper/repair_log.txt`。

### 2.3 强加密的 6 页（XOR 无法恢复）

| 页号 | 偏移 | 熵 | 所属 section |
|---|---|---|---|
| 1,2,3,4 | 0x1000–0x4FFF（16 KiB 连续） | 7.955–7.958 | stringLiteral（条目 480–2527 的 len/dataIdx 全毁） |
| 2148 | 0x864000 | 7.929 | fieldAndParameterDefaultValueData |
| 2192 | 0x890000 | 7.992 | fieldAndParameterDefaultValueData |

最后 2 页是字段默认值 blob，不影响类型/方法名；16 KiB 那块的原始内容不可恢复（估计保护器对其做了额外一层 AES/XOR-变体），但只损失 2048 条 string literal（UI 文本），**不影响类型清单**。

### 2.4 XOR 页在 section 上的分布（摘录，完整见 entropy_evidence.txt §4）

| section | 页数 | XOR 页 | 说明 |
|---|---|---|---|
| stringLiteral | 34 | 6 (+4 RND) | 表被部分加密 |
| stringLiteralData | 117 | **116** | 几乎所有用户字符串字面量都被 XOR |
| string | 559 | 140 | 类型/方法名字串段 |
| methods | 1156 | 288 | |
| properties | 129 | 32 | |
| fieldDefaultValues | 69 | 16 | |
| fieldAndParameterDefaultValueData | 169 | 78 (+2 RND) | |
| parameters | 467 | 118 | |
| fields | 196 | 50 | |
| **typeDefinitions** | 321 | **80** | ← 不修这 80 页，50% 类型名是乱码 |
| assemblies | 2 | 1 | |
| fieldRefs | 285 | 69 | |
| attributeDataRange | 7 | 7 | |

⇒ 结论：保护器是**按页挑内容加密**（游戏相关数据页），并非"只加密头部"。

---

## 3. 解析管线（`work/dumper/metaparse.py`，纯 Python，无第三方依赖）

```bash
# 直接吃加密原文件，全自动：头部 XOR 还原 + 页级 XOR 修复 + 解析 + 导出
.venv/bin/python work/dumper/metaparse.py \
    game-data/files/il2cpp/Metadata/global-metadata.dat \
    --outdir work/dumper --save-repaired
```

流程：
1. `recover_header()`：magic 不对 ⇒ 按 `<64I` 逐词 `^0x66666666`，patch magic/version；
2. `parse_sections()`：读 31 组 (offset,size)，校验链连续性 + 末端==文件长度；
3. `build_xor_map()`：4 KiB 页分类 + `stringLiteralData` 段 UTF-8 兜底，逐页 `^0x66` 回写；
4. 解析 `string` / `typeDefinitions` / `images` / `assemblies`；
5. 校验 + 导出 `types.txt` / `images.txt` / `sections.txt` / `repair_log.txt` / `meta_stats.json`。

### 3.1 v31 结构布局（实测确定，Il2CppDumper v29+/v31 口径）

**Il2CppTypeDefinition = 88 B（0x58）** —— lead 之前按 92 B 解析必然漂移（0x141940 / 88 = 14968 整数，/92 除不尽）：

| 偏移 | 字段 | 偏移 | 字段 |
|---|---|---|---|
| 0x00 | nameIndex i32 | 0x04 | namespaceIndex i32 |
| 0x08 | byvalTypeIndex i32 | 0x0c | declaringTypeIndex i32 (-1) |
| 0x10 | parentIndex i32 (-1) | 0x14 | elementTypeIndex i32 |
| 0x18 | genericContainerIndex i32 (-1) | 0x1c | flags u32 |
| 0x20 | fieldStart i32 | 0x24 | methodStart i32 |
| 0x28 | eventStart i32 | 0x2c | propertyStart i32 |
| 0x30 | nestedTypesStart i32 | 0x34 | interfacesStart i32 |
| 0x38 | vtableStart i32 | 0x3c | interfaceOffsetsStart i32 |
| 0x40 u16 | method_count | 0x42 u16 | property_count |
| 0x44 u16 | field_count | 0x46 u16 | event_count |
| 0x48 u16 | nested_type_count | 0x4a u16 | vtable_count |
| 0x4c u16 | interfaces_count | 0x4e u16 | interface_offsets_count |
| 0x50 u32 | bitfield | 0x54 u32 | token (0x02000001…) |

（相比经典 v24 的 100 B 版，这个版本去掉了 byrefTypeIndex / rgctxStartIndex / rgctxCount，正好 16 int + 8 u16 + bitfield + token = 88。）

**Il2CppImageDefinition = 40 B（0x28）**：nameIndex@0x00, assemblyIndex@0x04, typeStart@0x08, typeCount@0x0c, exportedTypeStart@0x10, exportedTypeCount@0x14, entryPointIndex@0x18, token@0x1c, customAttributeStart@0x20, customAttributeCount@0x24。
（0xf00 / 40 = **96** 个 image；若按 32 B 会得到 120 个假 image —— lead 的"第 5 条开始乱"是 XOR 页 + 尺寸问题的叠加。）

**Il2CppAssemblyDefinition = 64 B（0x40）**：0x1800 / 64 = **96** 个 assembly，与 image 数一致。

其他由 section 尺寸整除关系反推：method 36 B（131,449 条）、field 12 B（66,877）、parameter 12 B（159,311）、property 20 B（26,600）、event 24 B（384）、interfaceOffset 8 B（16,006）。

### 3.2 交叉验证（证明修复正确）

| 校验项 | 结果 |
|---|---|
| section 链末端 == 文件大小 | ✅ 15,972,376 == 15,972,376（仅 fieldAndParameterDefaultValueData 前有已知 4 B 对齐缝） |
| typeDefinitions 数量×尺寸 | 1,317,184 / 88 = 14,968 ✅ 整除 |
| 全部 14,968 个 type 的 nameIndex/namespaceIndex | ✅ 0 个非法 |
| 8 个 u16 计数字段总和 vs 各 section 尺寸 | ✅ 全部精确相等：131449/26600/66877/384/4635/182250/5145/16006 |
| 8 个 Start 字段与对应 count 的**区间铺满**测试 | ✅ 全部 8 对（field/method/event/property/nested/interfaces/vtable/interfaceOffsets）都**完美铺满** [0,total) 无重叠无空洞（注意：count==0 的类型其 Start 仍可能是合法非负值，不能按 -1 判断；vtable 铺满至 182250 精确收尾） |
| methods 131,449 条 nameIndex | ✅ 0 非法 |
| fields 66,877 / properties 26,600 / events 384 条 nameIndex | ✅ 0 非法 |
| parameters 159,311 条 nameIndex | ✅ 120 条为空串（合法无名参数），其余全可读 |
| images | ✅ 96 个，typeStart 单调、sum(typeCount)==14968，95 个名字是 `*.dll`（第 96 个是 IL2CPP 伪 image `__Generated`） |
| 独立交叉验证 | 用 `work/lead/global-metadata.dec.dat` 跑同一管线 → 输出 types.txt **逐字节相同**；反之，"不修页"时 7482/14968 类型名非法 |

---

## 4. 解析结果

- `work/dumper/types.txt`：**14,968 行** `Namespace.TypeName`（`<Module>` 等无命名空间类型直接写 TypeName）；360 个命名空间、4,817 个无命名空间类型。
- 前几条：`<Module>`、`Microsoft.CodeAnalysis.EmbeddedAttribute`、`System.Runtime.CompilerServices.IsUnmanagedAttribute`、`Error`、`ErrorInfo` …
- `work/dumper/images.txt`：96 个 AOT image 全表（含 typeStart/typeCount）。
- section 表：`work/dumper/sections.txt`。

### 4.1 AOT image 里的关键条目

```
 0 mscorlib.dll                                   typeStart=0     typeCount=2944
 1 System.dll                                     typeStart=2944  1898
 7 ScritpsStart.dll                               typeStart=8821   413
58 Assembly-CSharp-firstpass.dll                  typeStart=14672   20
88 Assembly-CSharp.dll                            typeStart=14937    7
60 HybridCLR.Runtime.dll                          typeStart=14723   22
95 __Generated                                    typeStart=14963    5   (IL2CPP 内部类型)
```

### 4.2 关键词统计（AOT 全类型名，含命名空间匹配）

| 关键字 | 命中 | 说明 |
|---|---|---|
| DunGen / Dungeon | **0** | |
| Climb | **0** | |
| CZR | **0** | |
| Room | **0** | |
| Map | 171（全名精确 153） | 全是框架类型：`ProbabilisticMap`、`System.Threading.IAsyncLocalValueMap`、`ObjectMap`、`BinaryCrossAppDomainMap`… |
| Seed | 3 | `Seed`/`Seed4`/`UseEditMode`（编辑器/杂项） |

### 4.3 `Assembly-CSharp.dll` 的 7 个类型（AOT）

```
<Module>
AOTGenericReferences
MonoScriptData
UnitySourceGeneratedAssemblyMonoScriptTypes_v1
__StaticArrayInitTypeSize=26
__StaticArrayInitTypeSize=57
<PrivateImplementationDetails>
```

⇒ AOT 侧 `Assembly-CSharp.dll` 只留了编译生成物；地图/房间/攀登逻辑在 **HybridCLR 热更程序集**（`apk_extract/dlls/UpdateScript_*.dll`，task-2 线）里，AOT 类型清单查不到 `DunGen/Climb/CZR/Room`。这一点对"用 IL2CPP dump 找地图逻辑"的路线是一个明确的负面结论。

`ScritpsStart.dll`（413 类型）里是 AOT 原生的游戏基础设施类：`AceSdkClient`、`LogInRoutine`、`AudioSamplesInteropDelegate`…；`Assembly-CSharp-firstpass.dll` 有 `Decal`、`ShellController`、`Tester`、`Beebyte.Obfuscator.*` 等。

---

## 5. 产物清单（都在 `work/dumper/`）

| 文件 | 说明 |
|---|---|
| `REPORT.md` | 本报告 |
| `metaparse.py` | 一体化管线（头部还原+XOR 页修复+解析+导出），仅标准库 |
| `entropy_analysis.py` | 本报告 §1/§2 证据生成脚本 |
| `entropy_evidence.txt` | 上述脚本输出（熵表、XOR 试验、页分类、section 分布） |
| `global-metadata.repaired.dat` | **完整修复后的 metadata（15,972,376 B，magic=FAB11BAF/31）**，可直接喂 Il2CppDumper |
| `types.txt` | 14,968 个类型名 |
| `images.txt` | 96 个 AOT 程序集 |
| `sections.txt` | v31 header section 表（带链校验标记） |
| `repair_log.txt` | 1100 个 XOR 页号列表 + 6 个强加密页 |
| `meta_stats.json` | 机器可读汇总（header/repair/counts/validation/keywords） |
| `verify_lead/` | 用 lead 的 dec.dat 跑同一管线的对照输出（types.txt 与主结果一致） |

## 6. 复现

```bash
.venv/bin/python work/dumper/entropy_analysis.py      # §1/§2 证据
.venv/bin/python work/dumper/metaparse.py \
    game-data/files/il2cpp/Metadata/global-metadata.dat \
    --outdir work/dumper --save-repaired             # 全量解析
```

## 7. 遗留 / 注意

1. `0x1000–0x4FFF`（16 KiB，stringLiteral 条目 480–2527）与 `0x864000`、`0x890000` 两页是强加密，XOR 无法恢复；如需这 2048 条 UI 字面量需要去 .so 找那层的密钥（对本任务无影响）。
2. `work/lead/global-metadata.dec.dat` 的头部修复是对的（XOR 0x66666666 + patch magic/version），但**缺页级修复**，不要直接拿去 Dump；用 `global-metadata.repaired.dat`。
3. `Il2CppDumper`/dotnet 在本机不可用（`which dotnet` 无结果），本报告的类型清单由自研解析器直接产出，未做 dump.cs；如需要 dump.cs 可装 dotnet 后用 `global-metadata.repaired.dat` + `libil2cpp.so` 跑 Il2CppDumper。
