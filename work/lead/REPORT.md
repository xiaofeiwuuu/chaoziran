# IL2CPP metadata 解密 —— 最终结论（已交叉验证）

## 正确算法

保护方案（AceSafe / FairGuard）对 `global-metadata.dat` 做的是**页级分段 XOR**，不是"只加密头部"：

1. **XOR 0x66 的作用域**（逐字节 `^ 0x66`，等价于按 32 位字 `^ 0x66666666`）：
   - 第 0 页 `[0x0000, 0x1000)`
   - 之后每个 64 KiB 周期内的 **16 KiB 条带** `[k*0x10000 + 0x1000, k*0x10000 + 0x5000)`，k = 0,1,2,…
   - 共约 244 段 / 976 页 / 25% 的文件
2. **特例**：`[0x1000, 0x5000)` 这 16 KiB 是**强加密块**（熵 7.99），不是 XOR66，算法未知；它覆盖 stringLiteral 表的一部分（#480..#2527），不影响 typeDefinitions/images 解析。
3. **magic / version**：保护器把 header 前 8 字节覆写成 `0x12724394 / 0xEC9E4B18`；解密后必须手工 patch 回 `0xFAB11BAF` / `31`。
4. header 其余 248 字节按 `<64I` 逐词 `^ 0x66666666`。

## 验证

- header section 链首尾相接，末端 = **15,972,376** = 文件大小 ✅
- **14,968 个 typeDefinitions**，v31 结构：TypeDefinition=88 B、Image=40 B、Assembly=64 B、Method=36 B、Field=12 B、Parameter=12 B、Property=20 B、Event=24 B
- 类型名 nameIndex 非法数 **0**，非 ASCII 名 **0**；stringLiteralData 可读率 **97.8%**
- 96 个 AOT image / 96 assembly

## 交叉验证过程（两个 agent 独立实现，结论一致处）

| 说法 | 结论 |
|---|---|
| 只改 header（我最初的判断） | ❌ 错误，会留下 ~4 MB 密文，string literal 区约 1/4 乱码 |
| 页级 XOR，1100 页（metadata-pipeline） | 方向正确，但页集合有 131 页偏差，导致 stringLiteralData 部分仍是密文 |
| 64 KiB 周期内 16 KiB 条带 + 首 4 KiB 页（il2cpp-decrypt） | ✅ 正确：131 个分歧页中 128 页可读性明显更高，stringLiteralData 97.8% 可读 |

## 产物

- **可用解密文件**：`work/il2cpp/global-metadata.dec.dat`（14,968 类型全可读）
- 复现脚本：`work/il2cpp/decrypt_meta.py`、`work/il2cpp/parse_meta.py`
- 页级证据与报告：`work/il2cpp/REPORT.md`、`work/dumper/entropy_evidence.txt`、`work/dumper/repair_log.txt`
- 类型清单：`work/dumper/types.txt`（14,968 行）、`work/dumper/images.txt`（96 个程序集）

## 对地图逆向的结论

AOT 里 **没有游戏逻辑**：
- `Assembly-CSharp.dll` 只有 7 个编译生成类型（`AOTGenericReferences` 等），`Assembly-CSharp-firstpass.dll` 20 个；
- `DunGen` / `Dungeon` / `Climb` / `CZR` / `Room` 游戏类型 **0 命中**（`agentClimb` 是 NavMeshBuildSettings 的标准字段）；
- 96 个 image 全是框架/插件 + `HybridCLR.Runtime.dll`。

→ **地图、房间、宝箱逻辑全部在 HybridCLR 热更 DLL 里**（`assets/android/data/code/updatescript_500.dll` 等），元数据解密这条路到此为止，继续查必须走热更 DLL 反编译。
