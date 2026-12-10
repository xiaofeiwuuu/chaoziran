# 从 Unmarshal IL 反推的线格式 schema（场景包 / MapItem）

分析对象：`apk_extract/dlls/UpdateScript_500.dll`（HybridCLR 热更程序集，19,473 类型）。
工具：`dnfile` + `dncil`（`.venv`），只读复用 `work/dll/{dlib.py, cache/*.pkl}`。
产物：

| 文件 | 说明 |
|---|---|
| `work/proto/schema.json` | **79 个类型 / 539 个字段** 的 tag→字段名/类型/wire 映射（由 IL 自动提取，0 条校验冲突） |
| `work/proto/extract_schema.py` | 提取器（可复现：`.venv/bin/python work/proto/extract_schema.py`） |
| `work/proto/decode.py` | 按 schema 解码原始 payload / pcap（含 `--self-test`，8/8 通过） |
| `work/proto/show_evidence.py` → `evidence.txt` | 本报告引用的全部 IL 片段 |
| `work/proto/make_test_pcap.py`、`work/proto/samples/` | 用样本构造的 pcap 与 payload，供解码器联调 |

> 后续：`work/proto/REPORT_match.md` 用本 schema 解码了真实对局抓包（cmd 852 / MsgUGCScene），
> 并新增了 `JNEHOJNBJPA / LNBBKEHAEEE / JJHEEKENPFD` 三个类型与两个属性/实体类型枚举。

---

## 0. 结论速览

这套序列化 **不是标准 protobuf，而是"protobuf 风格 tag + 自定义 wire 语义"** 的生成式编解码
（`Unmarshal=…FNMFCIKDGIO(byte[],int,int)` / `MarshalTo=…GKDEKMCHECF(byte[],int)`）。

```
tag  = (field_number << 3) | wire        -- 标准 protobuf varint tag（>255 时按标准 varint 多字节）
wire 0 -> 普通 varint                     uint / ulong / int / long / bool / enum
wire 2 -> length-delimited               嵌套消息 / UTF-8 字符串 / packed 重复标量 / Dictionary 块
wire 5 -> zigzag varint                  sint32，以及 float（= round(v*100) 后 zigzag）
```

> **wire 5 不是 protobuf 的 fixed32**。消息体里 wire 5 一律是 zigzag varint（写侧 `Math.Round(v*100)`
> → `IMKEMDGBMDA` zigzag 编码；读侧 `KKDKCMNIICK` zigzag 解码 → `/100.0f`）。只有"跳过未知字段"的
> 通用 helper 仍按 protobuf 标准把 wire 5 当 fixed32（+4 字节）——这是这套代码生成器的内部不一致，
> 详见 §4.5。

### 三个关键字段的 tag（本次任务重点）

| 消息 | 字段 | tag | wire | 类型 |
|---|---|---|---|---|
| **GJIPJDLMBIB**（场景/空间包，38 字段） | `KMMNMELFDOI` 实体列表 | **15** | 2 | repeated `MCOEAHEDKEH` |
| **GJIPJDLMBIB** | `POBAKKDMNIK` 区域列表 | **33** | 2 | repeated `AJOKJHNCMBN` |
| **GJIPJDLMBIB** | `NCJFJOMJNMB` spaceId | 1 | 0 | ulong |
| **ALGJAAOLALO**（MapItem 单条） | `HOCJJPLIFDP`**Pos** | **3** | 2 | `DJEMNPPNBAJ` |
| AJOKJHNCMBN（区域） | `PBNJGHJGPLN` 区域 id | 1 | 0 | uint |
| AJOKJHNCMBN | `CNGBNLHJIGP` 区域盒列表 | 2 | 2 | repeated `AMNONEIIFBN` |
| AMNONEIIFBN（区域盒） | 位置/尺寸/朝向 | 1 / 2 / 3 | 2 | `DJEMNPPNBAJ` ×3 |
| DJEMNPPNBAJ（三分量） | x / y / z | 1 / 2 / 3 | **5** | float（zigzag varint，值 = round(v×100)） |
| PICEAFBKICC / LIBGBDELKHA（MapItem 推送） | 道具列表 | 1 | 2 | repeated `ALGJAAOLALO` |
| MCOEAHEDKEH（场景实体） | pos / rot / scale | **4 / 7 / 8** | 2 | `DJEMNPPNBAJ`；**tag 5 是空洞** |

> 注意：`PBNJGHJGPLN` 在 `ALGJAAOLALO`（MapItem ConfigId）、`AJOKJHNCMBN`（区域 id）、
> `MCOEAHEDKEH`（实体配置 id）里都出现，**同名不同义**（混淆器复用短名），必须按"所在消息类型 + tag"解释。

---

## 1. 反推方法（可复现）

### 1.1 Unmarshal 骨架

每个 wire 类都有一组生成的 4 方法：`FNMFCIKDGIO(byte[],int,int)`=Unmarshal、
`GKDEKMCHECF(byte[],int)`=MarshalTo、`HDHCHLPBICC()=Size`、`GBFMGNHMGFK()=Clear`。

Unmarshal 的固定骨架（`evidence.txt [A]`）：

```
IL_0016: ldarg.1                              ; buf
IL_0017: ldarga.s      argument(0x0002)       ; ref pos
IL_0019: ldloca.s      local(0x0001)          ; ref ulong tag
IL_001b: ldarg.3                              ; limit
IL_001c: call   OJMBCHDDDII::DGBMDMPILIN(byte[], byref int, byref ulong, int)   ; 读 tag
IL_0026: ldloc.1 ; ldc.i4.3 ; shr.un ; conv.i4 ; stloc.2      ; fieldnum = tag >> 3
IL_002b: ldloc.1 ; ldc.i4.7 ; conv.i8 ; and ; conv.i4 ; stloc.3 ; wire = tag & 7
IL_0031: ldloc.3 ; ldc.i4.4 ; bne.un.s …      ; wire==4 (end group) -> 错误
IL_003e: ldloc.2 ; ldc.i4.1 ; sub ; switch(...)                ; switch(fieldnum-1)
```

* `switch` 的 **target 列表下标 i 对应 fieldnum = i+1**；若某个 target 等于 "default/跳过" 分支
  （紧跟 switch 之后那条 `br` 的落点），说明这个 field number 是**空洞**（客户端不处理，跳过）。
  例：`MCOEAHEDKEH` 的 switch 有 22 个 target，但第 5 个 == default（`br 1457`），而该类只声明
  21 个字段 ⇒ **tag 5 是空洞**（`evidence.txt [F]`）。
* 少量消息字段数 ≤2 时 Roslyn 不生成 switch，而是链式比较
  （`ldloc.2; ldc.i4.1; beq case1; ldloc.2; ldc.i4.2; beq case2; br default`；
   单字段时用 `ldloc.2; ldc.i4.1; bne.un default` + fall-through）。提取器两种都支持。

每个 case 内部结构固定为「wire 校验 → 写字段 → 读值」（`evidence.txt [A]`）：

```
IL_004b: ldloc.3 ; brfalse.s ok        ; 要求 wire==0（uint 标量）
IL_0051: ldarg.0 ; ldc.i4.0 ; stfld AJOKJHNCMBN::PBNJGHJGPLN
IL_005c: ldflda AJOKJHNCMBN::PBNJGHJGPLN
IL_0062: call   OJMBCHDDDII::DGBMDMPILIN(byte[], byref int, byref uint, int)
```

### 1.2 双路交叉校验（0 冲突）

除 Unmarshal 外，再从 **MarshalTo** 里解出它写入的 tag 常量（`ldc.i4 <byte>; stelem.i1`；
tag>255 时按标准 varint 拆成多次 `stelem.i1`，例如 field33 的 tag=266 写成 `0x8A`、`0x02` 两个字节，
见 `evidence.txt [C]`）。两种方法得到的 `{(tag,wire)}` 集合**逐类型完全一致**（唯一例外是
Dictionary 字段的内层 entry tag 1/2，已按规则豁免），因此 tag 映射不是猜的：

```
extract_schema.py -> nested_types=79 nested_fields=539 enums=30 issues=0
```

---

## 2. 逐字段 tag 表（本任务指定的类型）

> 完整表见 `schema.json`（按类型 → 字段名 → {tag, wire, type, repeated}）。以下 8 个类型是人工核对过的重点。

### 2.1 GJIPJDLMBIB（场景/空间数据包，38 字段，switch 38 分支、无空洞）

| tag | wire | 字段 | 类型 | | tag | wire | 字段 | 类型 |
|---|---|---|---|---|---|---|---|---|
| 1 | 0 | NCJFJOMJNMB | ulong（spaceId/creationId） | | 20 | 2 | FDKLCMOMGNC | repeated FBOCJDGGIGD |
| 2 | 0 | ACOLFNGKECM | uint（mapId） | | 21 | 2 | HMHFOINOEJE | repeated KHONNNPPOOC |
| 3 | 0 | LIDNMDMLHBL | uint | | 22 | 2 | EPAIIHBFEHF | repeated PMFPLDFHBDE |
| 4 | 0 | KNHIEEHINAN | uint | | 23 | 2 | ECCNGCNHLLM | repeated KKEMGGGPDLE |
| 5 | 0 | AFCKELJAAPI | uint | | 24 | 2 | NIGLPBMAGHN | repeated FGMJNHNHDDD |
| 6 | 0 | AOKCCILCDEE | bool | | 25 | 2 | IGCLGMOKPBL | repeated DCINLPCHLHF |
| 7 | 0 | HEHEJJJEKNA | ulong | | 26 | 2 | AFFCCDFDCEO | GGBGHKFCDBK |
| 8 | 0 | BJKIOEJICJK | uint | | 27 | 2 | AJCNICCDOOL | Map<string,HHLDKNCDDCA> |
| 9 | 0 | KEGLHFLBJIO | uint | | 28 | 0 | KGDODOKIPCP | bool |
| 10 | 0 | BLNHPKNOEHF | uint | | 29 | 0 | IMBGKLAEOCN | uint |
| 11 | 2 | BNPBLJFBDDC | repeated GLLGNAKGMAH | | 30 | 0 | OCNCKKIPFML | long |
| 12 | 2 | NNKEMELLJFA | repeated NAOOKBDGKIH | | 31 | 2 | CHHOGPCPBAO | repeated ELDLCPAKHCN |
| 13 | 2 | DOKGBJCOHJM | repeated DPGCNKJJJMO | | 32 | 2 | CBFOCMDKKIC | repeated **GJIPJDLMBIB（嵌套）** |
| 14 | 2 | OPMHLLBJABN | repeated CDHOAEPOBDE | | **33** | **2** | **POBAKKDMNIK** | **repeated AJOKJHNCMBN（区域列表）** |
| **15** | **2** | **KMMNMELFDOI** | **repeated MCOEAHEDKEH（实体列表）** | | 34 | 0 | ABLPBIIFOFG | uint |
| 16 | 2 | JPKNEFNHCFD | repeated MJGJAJPAJNH | | 35 | 2 | LNLLLHEJIFJ | repeated PGILPCNPCIB |
| 17 | 2 | EMCPPJOHCEN | repeated OPHPMBLMLIB | | 36 | 2 | CKKOOKAOBII | Map<uint,MFCGGGHPCHK> |
| 18 | 2 | INKBDACLBED | repeated LINMBDGDLBP | | 37 | 2 | IJIPANPKGJG | repeated DLGDDEHBHIM |
| 19 | 2 | CNGBNLHJIGP | repeated LBICJFMLGKJ | | 38 | 2 | CPHMHCPHKIN | repeated FEOCJKHDGEA |

写侧 tag 字节证据（`evidence.txt [C]`）：`KMMNMELFDOI` → `ldc.i4.s 122`（= (15<<3)|2）；
`POBAKKDMNIK` → `ldc.i4 138` + `ldc.i4 2`（= varint 0x8A 0x02 = 266 = (33<<3)|2）。

### 2.2 AJOKJHNCMBN（区域）

| tag | wire | 字段 | 类型 |
|---|---|---|---|
| 1 | 0 | PBNJGHJGPLN | uint（区域 id = `UGC2PrefabConfig.ID`，见 `work/scene/REPORT.md`） |
| 2 | 2 | CNGBNLHJIGP | repeated AMNONEIIFBN（区域盒） |

### 2.3 AMNONEIIFBN（区域盒）

| tag | wire | 字段 | 类型 |
|---|---|---|---|
| 1 | 2 | HOCJJPLIFDP | DJEMNPPNBAJ（位置/中心） |
| 2 | 2 | PDOHCABMOBA | DJEMNPPNBAJ（尺寸/缩放） |
| 3 | 2 | CHFJOPHBKOF | DJEMNPPNBAJ（朝向/欧拉角） |

### 2.4 DJEMNPPNBAJ（三分量坐标；wire 5 压缩 float）

| tag | wire | 字段 | 编码 |
|---|---|---|---|
| 1 | 5 | KJJAIIOLENN | float = zigzag32/100 |
| 2 | 5 | OAODCIEKHAH | float = zigzag32/100 |
| 3 | 5 | CFHCKMCEDLN | float = zigzag32/100 |

读侧（`evidence.txt [B]`）：`wire==5` 校验 → 读 varint 到 local → `KKDKCMNIICK(uint)->int`
（`(v>>1)^-(v&1)`）→ `conv.r4` → `/100.0f` → `stfld`。写侧：`Math.Round(v*100)` →
`IMKEMDGBMDA(int)->uint`（zigzag 编码）→ `CMDJMOGBOEL` 写 varint → tag 字节 13/21/29。
（45 个 float 字段全部用 100.0 这个 scale，见 `schema.json` 里的 `"scale": 100.0`。）

### 2.5 ALGJAAOLALO（MapItem 单条）

| tag | wire | 字段 | 类型 |
|---|---|---|---|
| 1 | 0 | PBNJGHJGPLN | uint（ConfigId） |
| 2 | 0 | CKCNKBEDOCP | uint（BuffId） |
| **3** | **2** | **HOCJJPLIFDP** | **DJEMNPPNBAJ（Pos）** |
| 4 | 0 | HNKJELOAOII | long（EndTime，普通 varint 二补码，非 zigzag） |
| 5 | 0 | EBHOJNIAOOE | uint（PosId） |

### 2.6 PICEAFBKICC / LIBGBDELKHA（MapItem 推送包）

| 类型 | tag | wire | 字段 | 类型 |
|---|---|---|---|---|
| PICEAFBKICC | 1 | 2 | LMONBGJIJIG | repeated ALGJAAOLALO |
| LIBGBDELKHA | 1 | 2 | FDKIKALHDON | repeated ALGJAAOLALO |

### 2.7 MCOEAHEDKEH（场景实体，21 字段 + 空洞 tag5）

| tag | wire | 字段 | 类型 |
|---|---|---|---|
| 1 | 0 | GBKPIAPPCME | uint（实体实例 id） |
| 2 | 0 | PBNJGHJGPLN | uint（配置 id → `UGC2PrefabConfig.ID`） |
| 3 | 0 | CNHPDAFPOMN | uint |
| **4** | **2** | **HOCJJPLIFDP** | **DJEMNPPNBAJ（pos）** |
| **7** | **2** | **IKDJIBBHJEA** | **DJEMNPPNBAJ（rot）** |
| **8** | **2** | **PDOHCABMOBA** | **DJEMNPPNBAJ（scale）** |
| 9 | 2 | IJKPAONMKCK | FDBKEDHMFFA |
| 10 | 0 | BFNAMEHDAAO | uint |
| 11 | 2 | JBOPGPJDPCN | repeated uint（**packed**） |
| 12–15 | 0 | OKLOLOAHHJJ / CPKIDLODDCJ / APCNFIAPOMN / OCOMPENLLMN | uint / bool / bool / bool |
| 16 | 0 | EHDOEHGAENH | enum（实体类型：40=房间，见 `work/scene/REPORT.md §3.3`） |
| 17 | 0 | HDLKLNCJOGG | ulong |
| 18 | 0 | AHDNIMPAGBP | enum |
| 19 | 2 | EEEPOMNPBPJ | string |
| 20 | 2 | CLPFJBDCCMM | BIMFNAFFMPO |
| 21 | 2 | KLODOMMPEHJ | AJOHPLIJINK |
| 22 | 0 | PGKJJNPOFOC | uint |

**tag 5 是空洞**（历史字段被删，但字段号未复用）：`evidence.txt [F]` 的 switch target 表第 5 项
`IL_05b1` 与 default 分支相同（`br 1457` 之后）。

---

## 3. 特殊编码（细节都在 `evidence.txt`）

### 3.1 重复标量 = packed（写侧），读侧兼收 unpacked
写侧（`evidence.txt [D]`，`MCOEAHEDKEH.JBOPGPJDPCN: List<uint>`）：先把每个元素 varint 写进临时
缓冲区，再写 **tag=(11<<3)|2=90**、长度、`Buffer.BlockCopy` 原始字节。
读侧同时有两条路：`wire==0` → 读单个值并 `List::Add`；`wire!=0`（`brtrue` 跳转）→ 读长度后循环
读 varint。解码器两种都接受（schema 里 `wire=2, unpacked_ok=true`）。

### 3.2 Dictionary 字段 = 外层 wire 2 块 + 内层 tag1=key / tag2=value
`evidence.txt [E]`：`GJIPJDLMBIB.CKKOOKAOBII: Map<uint,MFCGGGHPCHK>` 读法：外层读长度 → 内层循环读
tag，`tag>>3==1` 读 uint key（无 wire 校验），`==2` 读长度 + 子消息，最后
`Dictionary`2<uint,MFCGGGHPCHK>::set_Item`。`AJCNICCDOOL: Map<string,HHLDKNCDDCA>` 的 key 是
length-delimited UTF-8 字符串。

### 3.3 字符串
`wire 2` + 长度 + `System.Text.Encoding::GetString(byte[],int,int)`（UTF-8）。

### 3.4 写侧跳过零值
`MarshalTo` 每个字段都先做非零检查（`ldfld; brfalse` / `get_Count; ble`），所以线上缺省字段 =
默认值。解码侧缺失字段即视为默认（`decode.py` 不补零值）。示例：`DJEMNPPNBAJ` 某个分量为 0 时
整个 tag 都不出现。

### 3.5 空洞字段
字段号不连续是合法的（`MCOEAHEDKEH` 的 tag5）。`decode.py` 对 schema 里没有的 tag 一律保留为
`#unknown_tag_<n>` + 原始 hex。

### 3.6 通用 skip helper 的 wire5 不一致
`OJMBCHDDDII::IELENGBLHHL`（跳过未知字段）按 protobuf 标准把 wire5 当 fixed32 跳 +4 字节
（`evidence.txt [G]`），而消息体里的 wire5 是 zigzag varint。**同一份代码生成器内部不一致**：
只有"客户端遇到未知 wire5 字段并尝试跳过"时才会踩到（版本漂移场景）。`decode.py` 对未知 wire5
先尝试 varint、失败再退 +4。

---

## 4. 覆盖率与校验

* schema.json：**79 个类型 / 539 个字段**（从 8 个 root 递归闭包：GJIPJDLMBIB 的 30+ 个 List 元素
  类型、嵌套消息、Map value 类型全部收入），**30 个 enum**（按 int 记录）。
* 每类型校验（`extract_schema.py`）：
  1. Unmarshal tag 集合 vs MarshalTo tag 集合一致（Dictionary 内层 tag 1/2 豁免）；
  2. 每条 case 都能解析到字段、wire、类型；
  3. 声明字段全部有 tag（空洞除外，记录在 `missing_tags`）。
  → **issues = 0**。
* 45 个 float 字段全部 `scale=100.0`（从 IL 的 `ldc.r4` 常量提取，非假设）。

### decode.py 验收

```
$ .venv/bin/python work/proto/decode.py --self-test
... SELF-TEST PASS  (8/8 samples passed)
```

self-test 用与游戏写侧一致的编码器构造 8 个样例（GJIPJDLMBIB / AJOKJHNCMBN / AMNONEIIFBN /
MCOEAHEDKEH / ALGJAAOLALO / PICEAFBKICC / LIBGBDELKHA / DJEMNPPNBAJ），编码 → 解码 → 逐字段
断言（含负数 float、零值被省略、嵌套 repeated、packed、字符串、enum）。样例写到
`work/proto/samples/*.bin`。

pcap 通路（`iter_pcap_udp`，支持 classic pcap / Ethernet / VLAN / raw-IP / UDP 过滤）：

```
$ .venv/bin/python work/proto/make_test_pcap.py
wrote work/proto/samples/test.pcap (4 packets)
$ .venv/bin/python work/proto/decode.py --type GJIPJDLMBIB work/proto/samples/test.pcap --port 40002
===== pkt#1 40001->40002  (86 bytes) =====
GJIPJDLMBIB {
  NCJFJOMJNMB                  1234567890123
  ACOLFNGKECM                  1201
  KMMNMELFDOI: MCOEAHEDKEH {
    GBKPIAPPCME                  7
    ...
```

其他用法：

```
decode.py --type GJIPJDLMBIB payload.bin                  # 原始 UDP payload 文件
decode.py --type PICEAFBKICC --hex "0a 18 08 89 27 ..."   # hex 字符串
decode.py --list-types                                    # 列出 schema 里的类型
decode.py --type GJIPJDLMBIB payload.bin --json           # JSON 输出（接脚本）

# 真实抓包常用：先剥掉帧头、自动识别 zstd 大包
decode.py --type GJIPJDLMBIB frame.bin --skip 4 --show-header
#   [header] 78001000  u32le=0x00100078  (channel=0x0010 cmd=120)
#   ===== frame.bin  (86 bytes, zstd) =====
# 若 payload 头是 zstd magic 28 B5 2F FD，会自动解压（zstandard / stdlib compression.zstd）
```

> `--show-header` 的 channel/cmd 解释来自上个阶段对 `LMEPAJFFGAD::IJPDFOFBAJG(channel,cmd,msg)`
> 的分析（包号 = `(channel<<16)|cmd`），**帧头本身的字节序/长度前缀尚未用真实抓包验证**；
> 帧头格式确定后配合 `--skip N` 即可。

---

## 5. 不确定项 / 限制

1. **只覆盖 root 闭包**：79 个类型只包含从 8 个 root 递归可达的消息。其它消息（如 `MJGJAJPAJNH`、
   `LINMBDGDLBP` 内部字段的更深依赖已收，但其它无关消息没有）只需在
   `extract_schema.py` 的 `ROOTS` 里加名字重跑即可，无需人工对 IL。
2. **enum 只有数值**：`EHDOEHGAENH`(实体类型)/`AHDNIMPAGBP` 等 30 个 enum，schema 记
   `type=enum`，`decode.py` 打印整数值；枚举成员名在元数据里可用（`dlib.enum_members()`），
   没有导出到 schema.json（需要的话可用 `work/scene/verify_scene_chain.py` 的同款 API 补）。
3. **字段/类型名是混淆名**：`schema.json` 的 `type`/字段名来自 DLL 元数据，保持原样（便于与
   `work/scene`/`work/dll` 的结论对照）；语义名（spaceId/区域列表/实体列表/Pos 等）只在报告表格
   和字段注释里给出。
4. **wire 5 的 skip 歧义**（§3.6）：仅在"未知字段"上可能出现误跳，正常已知字段不受影响。
5. **类型版本漂移**：schema 对应本包（`_acesafe` 构建）；若服务端升级字段号，需重跑提取器对 diff。
6. **未验证真实抓包**：目前用"按写侧 IL 复刻的编码器"做的闭环（8/8 通过）与 4 包假 pcap
   （`samples/test.pcap`）验证；真实流量还需确认真实帧头/分包/重组的格式（`--skip N` 已支持）。
   拿到真实 pcap 后建议先跑 `decode.py --type GJIPJDLMBIB ... --show-header` 看整包是否解通，
   并统计 `#unknown_tag_*` 比例；若比例高，说明服务端版本字段号有变动，重跑 `extract_schema.py` 即可。
7. **zstd 大包**：`decode.py` 仅在 payload 以 zstd magic 开头时自动解压；如果传输层把
   "压缩标记"放在帧头而不是 payload 首字节，需要按真实帧格式调整（`--skip` 后再解压）。

---

## 6. 复现命令

```bash
# 1) 提取 schema（只读 work/dll/cache，写好 work/proto/schema.json）
.venv/bin/python work/proto/extract_schema.py --verbose

# 2) 生成 IL 证据（本报告引用的片段）
.venv/bin/python work/proto/show_evidence.py > work/proto/evidence.txt

# 3) 解码器自测（会写 work/proto/samples/*.bin）
.venv/bin/python work/proto/decode.py --self-test

# 4) pcap 联调
.venv/bin/python work/proto/make_test_pcap.py
.venv/bin/python work/proto/decode.py --type GJIPJDLMBIB work/proto/samples/test.pcap --port 40002
```
