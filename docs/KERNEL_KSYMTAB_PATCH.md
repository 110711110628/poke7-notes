# Poke7 内核 ksymtab 数据补丁 —— 布局结论 · 补丁工具 · 验证方案

> 机型：BOOX Poke7（高通 bengal/SM6115，Android 11，4.19.157-perf）
> 目标：让 5 个厂商未导出符号能被正常编译的内核模块 `extern` 链接调用（摆脱 KASLR 硬编码偏移）
> 手段：**纯数据段补丁**（ksymtab / __ksymtab_strings，零指令改动）
> 工具：`tools/ksympatch.py`（纯 stdlib，可离线运行，含 `selftest`）
> 产物命名：`vmlinux_patched.elf` / `Image_patched` / `boot_ksympatch.img`（原始文件一律不动）
>
> 证据分级：【反汇编实证】= 从 vmlinux 反汇编直接证实；【数据验证】= 与二进制数据/TSV 交叉验证；【推测】= 合理但未验证。

---

## 1. ksymtab 真实布局（第一步结论）

### 1.1 结论表

| 项目 | 结论 | 依据 |
|---|---|---|
| `struct kernel_symbol` 大小 | **8 字节** = `{ s32 value_offset; s32 name_offset; }` | 【反汇编实证】+【数据验证】 |
| value 字段 | 位于 entry+0；`value = entry_addr + (s32)@entry` | 【反汇编实证】cmp 用 `find_symbol`/`printk` 双样本逐字节验证 |
| name 字段 | 位于 entry+4；`name_addr = entry_addr + 4 + (s32)@entry+4` | 【反汇编实证】`cmp_name` 首两条指令 `ldrsw x8,[x1,#4]! ; add x1,x8,x1` |
| CRC 表 | **独立平行数组**，raw u32（非 prel32），`crc = kcrctab + 4*idx`，`idx = (entry - table_start)/8` | 【反汇编实证】`find_symbol_in_section` 中 `lsr #3` + `uxtw #2` |
| 遍历方式 | `bsearch(key=name, base=table, n=(stop-start)>>3, size=8, cmp_name)` | 【反汇编实证】 |
| 排序要求 | **每张表按符号名 strcmp 严格升序**（bsearch 的硬前提） | 【反汇编实证】+【数据验证】（printk/printk_emit/... 及 TSV 全表有序） |
| `__ksymtab` 条数 | `0xCC80 / 8 = 6544` | 【数据验证】 |
| `__ksymtab_gpl` 条数 | `0x9E68 / 8 = 5069` | 【数据验证】 |
| kcrctab 条数 | 6544 + 5069 = **11,613** == `VMLINUX_KSYMTAB_CRC.tsv` 行数 | 【数据验证】 |
| 布局来源 | 相对寻址 ksymtab（上游 5.4 的 `CONFIG_HAVE_ARCH_PREL32_RELOCATIONS` 方案，**无 namespace 字段的 8 字节阶段**），被 Qualcomm 回移植到其 4.19 BSP | 【推测】（上游出处推测；本内核内的语义已按上一行直接实证，不依赖该推测） |

`__ksymtab_strings`：独立 packed 区（`aligned(1)`，字符串首尾相接），位于 kcrctab_gpl(_future) 之后（本内核 `__kstrtab_printk` = `0xffffff8009c0493a`）。

### 1.2 反汇编证据（vmlinux.asm，objdump 全量转储）

`find_symbol_in_section`（`0xffffff8008192550`）核心行：

```
ldp  x1, x8, [x0]        ; x1=syms->start, x8=syms->stop
mov  w3, #0x8            ; bsearch 元素大小 = 8
sub  x8, x8, x1
asr  x2, x8, #3          ; 元素个数 = (stop-start)/8
bl   bsearch             ; bsearch(name, start, n, 8, cmp_name)
...
sub  x9, x22, x23        ; x22=命中entry, x23=start
lsr  x9, x9, #3          ; idx = (entry-start)/8
add  x10, x8, w9, uxtw #2 ; crc_addr = crcs + idx*4        ← kcrctab 平行数组
add  x8, x23, w9, uxtw #3 ; entry_ptr = start + idx*8      ← 步长 8 再证
```

`cmp_name`（`0xffffff80081946a8`）：

```
ldrsw x8, [x1, #4]!      ; x1 += 4（指向 entry+4），x8 = 有符号 32 位 name_offset
add   x1, x8, x1         ; name = (entry+4) + name_offset
bl    __pi_strcmp
```

### 1.3 逐字节样本验证【数据验证】

| 条目 | 字段字节 | 解析结果 | 对照（objdump 标签） |
|---|---|---|---|
| `__ksymtab_printk` @`0xffffff8009be8d98` | `90 5b 56 fe` | value = `0xffffff800814e928` | `<printk>`（find_symbol_in_section 里 `bl` 目标，完全一致） |
| 同上 | `9e bb 01 00` | name = `0xffffff8009c0493a` | `<__kstrtab_printk>`（完全一致） |
| `__ksymtab_find_symbol` @`0xffffff8009befc70`（GPL 表） | `48 28 5a fe` | value = `0xffffff80081924b8` | `<find_symbol>`（完全一致） |
| 同上 | `04 69 01 00` | name = `0xffffff8009c06578` | `<__kstrtab_find_symbol>`（完全一致） |

相邻 `__ksymtab_*` 符号间距均为 8（printk → printk_emit → printk_timed_ratelimit → probe_irq_mask），且名称严格 strcmp 有序 —— 与 bsearch 互证。

### 1.4 之前三个"矛盾"的解释

1. **12B 解析只有 50% 成功、失败全在奇数下标**：真实步长 8，用 12 解析时 `12j ≡ 0 (mod 8)` 仅当 j 为偶数 → 恰好一半解析落在真条目上（读到真 value/name 字段）→ 偶数下标"成功"，奇数下标必然失败。这正是 8B 步长的指纹。
2. **24B 解析 100% 成功但只有 2181/1690 条**：24 = 3×8 → 每次解析都落在真条目上（所以名字 100% 合法），但只覆盖每第 3 个条目；6544/3 → 2181、5069/3 → 1690，与观察完全一致。
3. **`__ksymtab_printk` 偏移"99,576 超出表长"**：算术笔误。实际偏移 `0x9be8d98 - 0x9bdfea0 = 0x8EF8 = 36,600 = 4575×8`，恰好是 `__ksymtab` 内第 4575 条，无任何矛盾。

### 1.5 MODVERSIONS

kcrctab 存在且 11,613 条 == TSV == 设备侧模块 `__versions` 抓取值 → `CONFIG_MODVERSIONS=y`，CRC 为 genksyms 生成的**类型签名 CRC 原值**（非重定位）【数据验证】。详见 §4.3。

---

## 2. 补丁策略决策

### 2.1 策略 A（表内追加新条目）——不可行，如实结论

- `__ksymtab` = 52,352 B = 6544 × **8 整除无余**；`__ksymtab_gpl` = 40,552 B = 5069 × 8 整除无余；
- `__stop___ksymtab == __start___ksymtab_gpl`、`__stop___kcrctab == __start___kcrctab_gpl`（nm 与 each_symbol_section 静态 symsearch 数组一致）→ **表间无对齐空洞**；
- `__ksymtab_strings` 为 `aligned(1)` 紧密排布 → 无空洞；
- arm64 Image 是单块 ELF Image，插入字节会让其后所有绝对地址数据错位 → **不可插入**。
- 结论：**表内没有任何安全空间**，追加方案（策略 A）在本内核上不存在。

### 2.2 策略 B（劫持既有导出）——唯一可行，已实现

对每个目标 T 选一个"供体"D，改三样东西：

1. D 条目的 `value_offset`（4 字节）→ `T_addr - entry_addr`（s32 足够，最大差 ~40 MB）；
2. D 条目的 `name_offset` **不动**；把 D 的字符串**原位覆写**为 `T + NUL`（要求 `len(D) ≥ len(T)`，NUL 落在 D 自己的字节内，剩余尾部字节成为无人引用的残渣，无害）；
3. kcrctab **一个字节都不改** → T 继承 D 的 CRC。

代价：符号 D 从导出集中消失。约束与选型见 §3。

### 2.3 三条硬约束（工具全部强制校验）

1. **排序保持**【反汇编实证前提】：find_symbol 对核心符号表用 bsearch，表必须严格 strcmp 有序。因此 D 必须满足 `prev(D) < T < next(D)`（按改名后的联合序列全局校验）。这是选择供体的决定性约束——目标名字母必须落在供体邻居的空隙里。
2. **长度可行**：`len(T)+1 ≤ len(D)+1`，即 `len(D) ≥ len(T)`。
3. **无人受害**：D 不得被任何将来的 insmod 模块导入。工具用 `--ko-dir` 扫描厂商 .ko 的 `__versions` 段（64 B/条：u64 crc + char name[56]）自动排除。

注意：内核**内部**对 D 的直调是编译期 BL 直连地址，与符号表无关，完全不受改名影响；受影响的只有"按名字解析"的模块装载路径。

---

## 3. 默认供体方案（推荐默认 = 字母空隙劫持）

利用 CRC 全表（`VMLINUX_KSYMTAB_CRC.tsv`，11,613 名）推得五个目标的字母空隙，默认供体全部落在"目标名字恰好插进供体当前字母位置"的槽位上，改名后**天然保序**：

| # | 目标（长度） | 默认供体（长度） | 字母位置论证 | CRC 继承 |
|---|---|---|---|---|
| 1 | `onyx_epdc_dispfb_sync_to_extbuf` (31) | `onyx_epdc_pm_event_call_notifier` (32) | `onyx_batt_cap_check` < T1 < `pm_event_register...`（"d"<"p"） | `c…`（工具从 kcrctab 读取） |
| 2 | `onyx_epdc_extbuf_convert_gray` (29) | `onyx_epdc_pm_event_register_notifier` (36) | T2 顺序在 T1 与 unregister 之间（"d"<"e"<"p"） | 同上 |
| 3 | `onyx_epdc_get_extbuf` (20) | `onyx_epdc_pm_event_unregister_notifier` (38) | `pm_event_unregister...` < T3 < `onyx_get_pcbVersion`（"epdc_g"<"get"） | 同上 |
| 4 | `p_onyx_par` (10) | `override_creds` (14) | `overflowuid` < T4 < `page_cache_async_readahead`（"o"<"p_"<"pa"）——**唯一**合法槽位 | 同上 |
| 5 | `mdp_fb_primary` (14) | `mdiobus_write_nested` (20) | `mdiobus_write` < T5 < `media_create_intf_link`（"mdi"<"mdp"<"me"） | 同上 |

选型理由：
- #1–#3 是**同子系统 onyx_epdc 邻居**：三条 pm_event notifier 是 BOOX 电源事件注册 API，就算有模块导入，也几乎只有厂商自己的 EPDC/TP 模块用（服务器端 `--ko-dir /root/fw/vendor_ko` 扫描可一锤定音）；三条目标在字母序里恰好按槽位顺序排列，三连改名后联合有序（工具在 plan 阶段做全局联合排序断言）。
- #4 `override_creds` 是 `p_onyx_par` **唯一**能落的位置（必须是最后一个 "o*" 条目）；内核内部用户（overlayfs 等）是直调不受影响，但要确认没有厂商模块导入它。
- #5 `mdiobus_write_nested` 属于 MDIO/PHY 总线层，本机（e-ink 平板）大概率无用户；字母位置 `mdiobus_write` 和 `media_*` 之间正好卡住 `mdp_fb_primary`。

**每次实际打补丁前必须跑 `plan`**：工具会重新校验三条硬约束并给出每个目标的全部候选（`all_candidates`）。若默认供体被导入扫描排除，按候选列表替换 `--donors` JSON 即可。

风险点（【推测】待服务器端确认）：#1–#3 若被厂商 .ko 导入而那些模块以后又要 insmod，会 "Unknown symbol" 失败；#4 若被导入同理。缓解：`plan --ko-dir` 输出 `imported_by` 字段，或者退而使用 GPL 表中对应字母槽的供体（模块加 `MODULE_LICENSE("GPL")` 即可，我们自己写模块，无兼容问题）。

---

## 4. 补丁内容与字节级影响

### 4.1 变更范围（上限）

- 5 × 4 B（entry.value_offset）= 20 B
- 5 × (len(T)+1) 字符串前缀 = (32+30+21+11+15) = 109 B
- **合计 ≤ 129 B / 34,800,128 B ≈ 0.00037%**，全部位于 `__ksymtab` 与 `__ksymtab_strings`（LOAD1 数据区）；LOAD0（.text 等）逐字节不变。kcrctab/kcrctab_gpl 逐字节不变。

### 4.2 Module.symvers 片段

`Module.symvers.add`（5 行，`crc<TAB>name<TAB>vmlinux<TAB>flag`）：
- crc = 供体原 CRC（kcrctab 原值，未改）；
- flag = 供体所在表（`__ksymtab` → `EXPORT_SYMBOL`，`__ksymtab_gpl` → `EXPORT_SYMBOL_GPL`）。
- 原理：MODVERSIONS 只比较"模块 __versions 里记录的 crc == 内核 kcrctab 里该名字的 crc"。两侧都来自供体 CRC（模块侧由 modpost 从本片段写入），必然相等【数据验证】。类型签名 CRC 语义失真（模块的 extern 声明不匹配供体签名也不会被拦截）——这是我们主动接受的。

### 4.3 佐证（CRC 平行数组语义）

`final_vmlinux_crc.py` 用"地址序 ksymtab 条目 × kcrctab u32 数组"配对得到的 (name→crc) 与厂商 .ko `__versions` 抓取值一致（`MODULE_SYMVERS_merged.tsv` 前几行 vmlinux 条目与 TSV 完全相同，如 `FsCreateDir = 0x97d6d3ec`）【数据验证】。

---

## 5. 离线验证器（verify 模式）——通过标准

对补丁后的 Image 全部满足：

1. **字节级 diff**：与原始 Image 对比，变更字节 100% 落在计划的 10 个补丁点内（5×4B + 5×字符串前缀）；第一个 ksymtab 之前的地址（= 全部代码段/rodata）零字节变化；
2. **全表重解析**：11,613 条全部解出合法 ASCII 名；三张表（ksymtab/gpl/gpl_future）严格 strcmp 有序；无重复名；
3. **原映射不变**：除 5 个被劫持条目（名字+值改变）外，其余 11,608 条的 (名字→值→CRC) 与原表完全一致；
4. **新符号精确**：5 个目标解析值 == 目标地址（逐个比对）；
5. **kcrctab 不变**：CRC 数组逐字节与原表一致；
6. **boot 重打包自验证**：重解析新 boot.img 的 header/偏移，gunzip(kernel) == Image_patched，ramdisk/second/dtb 字节与原 boot 一致，页对齐正确。

`selftest`（合成迷你内核，无真机依赖）已在本机全流程通过：解析→供体选择→联合排序断言→打补丁→diff 限制→重解析→目标值核对→boot 重打包回读（gzip 变大后 ramdisk 正确后移、header v2 字段正确）。真机文件的同等验证在服务器跑 §6 命令后由 `verify_report.txt` 给出。

---

## 6. 服务器端操作手册（设备离线，纯离线）

```bash
cd /root/poke7_link/tools

# 0) 自检（应打印 selftest PASSED）
python3 ksympatch.py selftest

# 1) 布局体检（应输出 6544/5069/11613 且全部 OK）
python3 ksympatch.py analyze \
    --elf /root/fw/poke7_out/analysis/vmlinux.elf \
    --tsv /root/fw/poke7_out/analysis/VMLINUX_KSYMTAB_CRC.tsv

# 2) 选供体出计划（含 .ko 导入扫描；若默认供体被判 IMPORTED 会显式告警）
python3 ksympatch.py plan \
    --elf /root/fw/poke7_out/analysis/vmlinux.elf \
    --targets poke7_ksym_targets.tsv \
    --ko-dir /root/fw/vendor_ko \
    --tsv  /root/fw/poke7_out/analysis/VMLINUX_KSYMTAB_CRC.tsv \
    --out  plan.json

# 3) 打补丁（产出 OUT/Image_patched、OUT/vmlinux_patched.elf、diff_report、verify_report、Module.symvers.add）
python3 ksympatch.py patch \
    --elf /root/fw/poke7_out/analysis/vmlinux.elf --plan plan.json --out-dir OUT

# 4) 独立复核（可重复跑）
python3 ksympatch.py verify --orig-elf /root/fw/poke7_out/analysis/vmlinux.elf \
    --patched-image OUT/Image_patched --plan plan.json --report OUT/verify_report.txt

# 5) 重打包 boot（header v2 / page 4096 全程从原 header 解析继承）
python3 ksympatch.py repack --boot /root/fw/poke7_out/parts/boot.img \
    --image OUT/Image_patched --out OUT/boot_ksympatch.img

# 6) 给模块编译用
cp OUT/Module.symvers.add <module_build_dir>/Module.symvers   # 或与现有合并
```

模块侧用法（正常编译，不再需要 KASLR 硬编码）：

```c
extern int  onyx_epdc_dispfb_sync_to_extbuf(...);
extern ...  onyx_epdc_get_extbuf(...);
extern ...  onyx_epdc_extbuf_convert_gray(...);
extern struct onyx_par *p_onyx_par;      /* 指针变量 */
extern struct ... mdp_fb_primary;        /* 结构体 */
```

产物清单（全部新文件， originals untouched）：
`OUT/Image_patched`、`OUT/vmlinux_patched.elf`、`OUT/boot_ksympatch.img`、`OUT/diff_report.txt`、`OUT/verify_report.txt`、`OUT/Module.symvers.add`、`plan.json`。

---

## 7. 回滚

- 设备上：`dd if=boot.img.orig of=/dev/block/by-name/boot`（原厂 boot 保留在 `/root/fw/poke7_out/parts/boot.img`；Magisk 版 `boot_patched.img` 也可作回滚参照）；
- 镜像级：`vmlinux_patched.elf` 只改了 §4.1 的 ≤129 字节，把对应偏移按 `diff_report.txt` 写回原值即完全还原（或直接用原文件）；
- 模块级：卸载我们的 .ko 后，5 个名字仅是"内核不再导出"，不参与启动。

## 8. 风险登记簿

| 风险 | 等级 | 缓解 |
|---|---|---|
| 布局结论错误 | 极低 | 三重独立验证（反汇编/逐字节样本/条数+TSV 交叉）；`analyze` 在打补丁前强制重跑 |
| 供体被厂商模块导入 | 中（未确认） | `plan --ko-dir` 导入扫描 + `imported_by` 告警 + 候选列表人工替换 |
| bootloader 校验 boot 尾部 hash | 低【推测】 | 高通 abl 常见配置只校验分区的 avb hash（我们绕开：本产物仅供测试分区，可回滚）；首次刷入建议先在可用 fastboot 的状态下进行 |
| gzip 尺寸变化使 ramdisk/dtb 后移 | 已处理 | repack 从 header 现算偏移并回填 kernel_size；repack-verify 回读校验 |
| 内核签名/DM-verity 拦截改动的 boot | 低 | 本补丁只动 boot 分区（boot 分区无 dm-verity）；Android Verified Boot 若被强制会拒绝——Magisk boot 已在设备上运行过，说明该链路可接受改动的 boot【推测，依据：设备现状】 |
| 5 个供体名字从此不可导出 | 确定 | 见 §3 逐项评估；目标符号地址全部来自 vmlinux 符号表，补丁只改"名字→地址"映射的入口 |

## 9. 与旧方案（KASLR 硬编码）的对比

旧方案：模块里 `kallsyms_lookup_name`/偏移硬编码 + 符号名字节验证。问题：KASLR slide 每次开机不同、4.19 无导出 `kallsyms_lookup_name`、偏移随内核版本失效。
新方案：链接期由 modpost/ld 直接按名字解析绝对地址（模块 `__versions` 只带 CRC 校验），内核侧 `find_symbol` 用 bsearch 按名字查表返回 entry+value_offset —— 与原生导出符号完全同一条路径。KASLR 对此透明（value_offset 是链接期相对量，内核重定位后仍正确）。

---

*本文件由 ksym-patch 子任务生成；工具 `tools/ksympatch.py`，目标表 `tools/poke7_ksym_targets.tsv`。反汇编证据位置：`/root/fw/poke7_out/analysis`（vmlinux.asm 转储 `find_symbol` @ line 287474、`cmp_name` @ line 289732、`__ksymtab_printk` @ line 5439737）。*
