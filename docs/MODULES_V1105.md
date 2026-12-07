# Poke7 新固件（v1105）全量内核模块提取报告

> 生成：2026-12-07 17:10 (CST)　执行者：modules 子代理（只读提取，未改动 parts/*.img，未写设备，未刷机）
> 新固件：`/root/fw/poke7_1105/parts/`（12 分区，payload 解出于 17:02，`.parts_done` md5 复验一致）
> 旧版参考：`/root/fw/poke7_out/parts/`（4.2.3-rel_1010）与 `/root/fw/vendor_ko/`（28 个 vendor 模块）

## 1. 结论速览

| 项 | 结果 |
|---|---|
| 模块总数 | **28 个 .ko**（无 .ko.xz / .ko.gz） |
| 模块总大小 | **17,015,112 B（16.23 MiB）**，其中 qca_cld3_wlan.ko 独占 12,213,936 B（71.8%） |
| 目录分布 | **全部在 vendor 分区 `/lib/modules/`**（设备上为 `/vendor/lib/modules/`，平铺一层，无版本子目录）；system / system_ext / product 均为 0 |
| vermagic | 28 个模块**完全一致**：`4.19.157-perf-g0d37222054c2 SMP preempt mod_unload modversions aarch64`，基础版本 4.19.157 ✅ |
| 新旧差异 | **新增 0 / 缺失 0**（28 个模块名逐一比对，两边完全一致）；模块内代码段（.text/.rodata/__versions）逐字节相同，仅 ELF build-id（20 B）与 vermagic hash（11 B）共约 30 B 不同 → 新版是同一批模块按新内核 build 重新打标，不是重写 |
| 打包 | `/root/fw/poke7_1105/poke7_v1105_modules.tar.gz`（3,973,148 B），sha256 `8f29a06627a5fc07987b238baa543d20daf8d470b804df84ef09b2b0b28b5115` |

## 2. 提取方法与只读保证

- 方法：`mount -o loop,ro,noload`（不回放日志、只读）逐个挂载 ext4 分区 → `find` 扫描 `*.ko / *.ko.xz / *.ko.gz` → `cp -p` 保留相对路径到 `modules/<分区>/<原路径>`。非 ext4 分区（abl/boot/dtbo/modem/recovery/vbmeta*/xbl）不走文件系统，boot/recovery 的 ramdisk cpio 另用 magiskboot（在 /tmp 副本上）列出检查，**均无 .ko**。
- 全覆盖交叉验证：system / system_ext / product 三个 2~2.3GB 镜像二进制 `grep -a 'vermagic=4\.19'` 计数全为 0 → 除 vendor 外确无其他模块。
- 只读证据：提取完成后复验 md5，`vendor.img 26ec64d4… / system.img 25d084ea… / system_ext.img 0c32afcd… / product.img 6534d16d… / boot.img 720a69ad…` 与 payload 解出时的 `analysis/parts_manifest.tsv` 完全一致（镜像零改动）。
- 完整日志：`/root/fw/poke7_1105/watcher.log`、`/root/fw/poke7_1105/extract_modules.log`、`/root/fw/poke7_1105/mount_report.txt`。

## 3. 模块清单（vendor/lib/modules，28 个）

| # | 模块 | 大小 (B) | vermagic | 与旧版 |
|---|---|---|---|---|
| 1 | audio_adsp_loader.ko | 16,264 | g0d37222054c2 | 同名同大小，仅打标差异 |
| 2 | audio_apr.ko | 50,248 | g0d37222054c2 | 同上 |
| 3 | audio_bolero_cdc.ko | 85,256 | g0d37222054c2 | 同上 |
| 4 | audio_machine_bengal.ko | 139,880 | g0d37222054c2 | 同上 |
| 5 | audio_mbhc.ko | 61,608 | g0d37222054c2 | 同上 |
| 6 | audio_native.ko | 244,512 | g0d37222054c2 | 同上 |
| 7 | audio_pinctrl_lpi.ko | 31,008 | g0d37222054c2 | 同上 |
| 8 | audio_platform.ko | 1,906,152 | g0d37222054c2 | 同上 |
| 9 | audio_pm2250_spmi.ko | 9,672 | g0d37222054c2 | 同上 |
| 10 | audio_q6.ko | 1,010,944 | g0d37222054c2 | 同上 |
| 11 | audio_q6_notifier.ko | 22,416 | g0d37222054c2 | 同上 |
| 12 | audio_q6_pdr.ko | 10,120 | g0d37222054c2 | 同上 |
| 13 | audio_rouleur.ko | 115,984 | g0d37222054c2 | 同上 |
| 14 | audio_rouleur_slave.ko | 8,200 | g0d37222054c2 | 同上 |
| 15 | audio_rx_macro.ko | 162,216 | g0d37222054c2 | 同上 |
| 16 | audio_snd_event.ko | 14,368 | g0d37222054c2 | 同上 |
| 17 | audio_stub.ko | 7,488 | g0d37222054c2 | 同上 |
| 18 | audio_swr_ctrl.ko | 89,008 | g0d37222054c2 | 同上 |
| 19 | audio_swr.ko | 36,536 | g0d37222054c2 | 同上 |
| 20 | audio_tx_macro.ko | 189,168 | g0d37222054c2 | 同上 |
| 21 | audio_usf.ko | 84,472 | g0d37222054c2 | 同上 |
| 22 | audio_va_macro.ko | 166,984 | g0d37222054c2 | 同上 |
| 23 | audio_wcd937x.ko | 137,640 | g0d37222054c2 | 同上 |
| 24 | audio_wcd937x_slave.ko | 8,112 | g0d37222054c2 | 同上 |
| 25 | audio_wcd9xxx.ko | 81,704 | g0d37222054c2 | 同上 |
| 26 | audio_wcd_core.ko | 44,552 | g0d37222054c2 | 同上 |
| 27 | audio_wsa881x_analog.ko | 66,664 | g0d37222054c2 | 同上 |
| 28 | qca_cld3_wlan.ko | 12,213,936 | g0d37222054c2 | 同上（内核名 `wlan`，BSD/GPL） |

全部为 aarch64 ELF，编译器 `Snapdragon LLVM ARM Compiler 10.0.7 for Android NDK`（新旧相同）。逐文件 md5 见 `module_list.tsv` / `vermagic_all.tsv`。

## 4. vermagic 与内核版本结论

| 项 | 新版 v1105 | 旧版 4.2.3-rel_1010 |
|---|---|---|
| 内核 banner（boot.img 内 Image） | `Linux version 4.19.157-perf-g9b433a7ae7be-dirty (onyx@onyxUbuntu) (clang 10.0.7 …) #184 SMP PREEMPT Wed Nov 4 15:23:25 CST 2026` | `4.19.157-perf-g1ce30cdbf96e-dirty … #74 SMP PREEMPT Fri Jul 31 16:16:36 CST 2026` |
| 模块 vermagic | `4.19.157-perf-g0d37222054c2 SMP preempt mod_unload modversions aarch64`（28/28 一致） | `4.19.157-perf-g05c668b72918 SMP preempt mod_unload modversions aarch64`（28/28 一致） |
| 基础内核版本 | **4.19.157 一致** ✅ | 4.19.157 |

要点：

1. **新内核确实是新一次构建**：banner 从 `g1ce30cdbf96e #74`（2026-07-31）变为 `g9b433a7ae7be #184`（2026-11-04），Image sha256 也不同 → 旧 `poke7_out/analysis/vmlinux.elf + VMLINUX_KSYMTAB_CRC.tsv` 对 v1105 已过期，ksymtab 补丁线需对新 boot.img 重新 analyze/plan。
2. **模块 vermagic hash ≠ 内核 banner hash，新旧两代都是这个模式**（旧：g05c668b72918 vs g1ce30cdbf96e；新：g0d37222054c2 vs g9b433a7ae7be）。即 onyx 的模块构建标签（BSP 基线）与 boot 内核 banner（onyx 自己的 git 构建）本就分属不同 hash，这是厂商打包惯例，不是 v1105 新引入的问题；随机自编译模块若要 insmod 进 v1105，vermagic 应写成模块那串（含 `modversions`），或依赖 `MODULE_INIT_IGNORE_VERMAGIC` 路径。
3. `__versions` 符号 CRC 段（modversions ABI）**新旧逐字节一致**（audio_apr 抽样验证，readelf dump md5 相同）→ 旧版算出的「模块导入 762 个符号、5 个供体无人导入」等引用关系结论大概率可直接沿用；ksymtab 侧真正要重做的是内核 Image 本身。

## 5. 新旧对照（diff）

- 文件名集合：`comm` 比对 `/root/fw/poke7_1105/diff_added.txt`（空）/ `diff_removed.txt`（空）→ **新增 0、缺失 0**。
- 大小：28 个文件逐个完全同大小，新旧合计都是 17,015,112 B。
- 内容：28 个 md5 全部不同，但差异量仅 **30~37 B**（audio_apr 精确 31 B），且：
  - `.text` / `.rodata` / `__versions` 段 dump 后 md5 **全部相同**（28/28 `TEXT_SAME`，见 `module_code_diff.tsv`）；
  - 差异字节落在两处：ELF `.note.gnu.build-id`（20 B，sha1 摘要）+ vermagic 中的 git hash 串（11 B，`g05c668b72918` → `g0d37222054c2`）。
  - 即：**代码零变化，只是按新内核 build 重新打标**。
- 加载元数据：vendor.img 内 `modules.load`（29 行，`qca_cld3_wlan.ko` 在末尾重复一次，新旧同款文件）、`modules.dep`、`modules.alias`、`modules.softdep` 新旧**完全相同**（diff 为空）。→ insmod 顺序、依赖、DT alias 全部不变。
- 对后续工作的含义：① 模块侧无需任何补丁/重编；② ksymtab 补丁如要在 v1105 上复用，风险点只剩新内核 Image 的符号表布局（模块导入集合不变，`--ko-dir` 扫描结果可直接用新模块目录复跑验证）。

## 6. 交付物

| 文件 | 说明 |
|---|---|
| `/root/fw/poke7_1105/poke7_v1105_modules.tar.gz` | 3,973,148 B，32 个条目（28 .ko + 4 目录），含 `modules/vendor/lib/modules/` 路径结构；sha256 `8f29a06627a5fc07987b238baa543d20daf8d470b804df84ef09b2b0b28b5115` |
| `/root/fw/poke7_1105/modules/vendor/lib/modules/*.ko` | 解包后的 28 个模块原件 |
| `/root/fw/poke7_1105/module_list.tsv` | 分区 / 相对路径 / 大小 清单（28 行） |
| `/root/fw/poke7_1105/vermagic_all.tsv` | 每个模块的 vermagic（28/28 相同） |
| `/root/fw/poke7_1105/module_code_diff.tsv` | 新旧逐文件：大小 / 差异字节数 / .text、.rodata 是否相同 |
| `/root/fw/poke7_1105/old_ko_list.tsv`、`diff_added.txt`、`diff_removed.txt` | 旧版清单与增删 diff |
| `/root/fw/poke7_1105/extract_modules.log`、`watcher.log`、`mount_report.txt` | 提取过程与挂载报告（只读证据） |
| 本机副本 | Windows 工作区 `poke7_1105_modules/`（tar 包 + MODULES.md + 各 TSV） |

## 7. 附注

- 本轮 payload 无 odm 分区（12 分区：abl/boot/dtbo/modem/product/recovery/system/system_ext/vbmeta/vbmeta_system/vendor/xbl），`/odm` 无从谈起；若设备实际有 odm_b 也未包含在本 OTA 内。
- 28 个模块中 27 个 audio（APR/Q6/bolero/wcd/rouleur/swr 全家桶）+ 1 个 WiFi（qca_cld3_wlan，QCACLD-3），与 MT6762/QCS2290 平台 BSP 的 vendor dlkm 布局一致。
- 提取时间线：`.parts_done` 17:02:37 → watcher 60s 轮询命中（17:02:54）→ 大小稳定确认 → 17:03:14 提取 → 17:03:16 完成并打 `.modules_done`。
