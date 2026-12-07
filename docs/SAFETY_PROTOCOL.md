# BOOX Poke7 —— 刷写安全性验证方案（SAFETY_PROTOCOL）

> 生成：2026-12-07，safety 子代理，**全程只读**（未刷写、未 adb reboot、未碰设备）
> 适用对象：把 `boot_a` 换成 Magisk 版（EDL 唯一写入通道）的这一次操作
> 所有命令都是**方案**，执行与否由主智能体决定；本文件本身不含任何写操作。

---

## 0. 结论速览（先看这 8 条）

| # | 问题 | 结论 |
|---|---|---|
| 1 | 能不能通过 EDL 写 `misc` 把活动槽从 `_a` 切到 `_b`？ | **不能（判定为不可行）**。misc 里既没有 AOSP `BLOC`，也没有 QTI 版 `bootloader_control`（magic `0x42414342`）；唯一随槽位变化的字节是 `misc+0x8006`（`0x01`→`0x00`），**无法证明 ABL 读它**，可能是"上次启动槽"的镜像而非选择器。见 §7。 |
| 2 | ABL 是否会读 misc 的 `bootloader_control`？ | **无法取证**。`abl.img` 是 ELF32/ARM，代码段熵 7.669 bit/B，243 段可打印串全是乱码（`slot`/`misc`/`recovery`/`fastboot` 命中数 = 0）→ 加密/压缩；`xbl.img` 可读但 `slot` 命中 0 → 槽位逻辑不在 XBL。见 §7.3。 |
| 3 | `boot_b` 能不能当"自动回退槽"？ | **不能**。misc 无重试计数结构 → A/B 的 `tries_remaining`/`successful_boot` 机制没在用；且 `boot_b`（md5 `c085b4f6…`）是 **4.2.3 旧内核**，而 super/system 已是 v1105 → 版本不匹配，即使能切也不保证能起。见 §7.4。 |
| 4 | 有没有零写入 / 可撤销的试跑路径？ | **没有**。`fastboot boot` 实测 `Booting FAILED (remote: 'unknown command')`；fastboot 只有 `getvar`/`devices`/`reboot` 可用；EDL firehose 只有 program/read/patch/erase…，**没有"内存启动"**。唯一零写入验证是 QEMU + 静态校验（已做）。见 §8。 |
| 5 | 最该在刷前做的一件事是什么？ | **验证"不靠 adb 也能进 EDL(9008)"**。目前唯一已验证的 EDL 入口是 `adb reboot edl`；一旦 boot_a 写坏、adb 没了，就只能靠**未验证**的按键组合或拆机短接。这是本次操作唯一的"命门"。见 §2 闸门 G0。 |
| 6 | 刷哪个镜像？ | **刷 `analysis/boot_magisk_v1105_keepverity.img`（md5 `cb7785fe…`）**，不要刷 `analysis/boot_magisk_v1105.img`（md5 `5285ff72…`）。后者 `KEEPVERITY=false/KEEPFORCEENCRYPT=false`，会去掉 fstab 里的 `avb=` 与 `/data` 的 `fileencryption=aes-256-xts…` → **/data 可能无法解密**。见 §3。 |
| 7 | 救援通道有哪些？ | ① EDL 写回 `parts/boot.img`（最可靠，前提能进 9008）；② 按键/短接进 EDL（组合键未验证，必须刷前实测）；③ recovery + `adb sideload` 官方 OTA（recovery 是完整 AOSP recovery，含 `update_engine_sideload`/`minadbd`/`libfusesideload`；`update.upx.zip` 是标准 A/B OTA 包）。见 §9。 |
| 8 | 本次刷写的最大风险点？ | ① 镜像选错（关 verity/去 fileencryption）；② 刷坏后进不了 EDL；③ 无 A/B 自动回退；④ 新 `vbmeta_a` 对被改 boot 的容忍度未验证（11-27 实证的是旧 `vbmeta_b`）。见 §6。 |

---

## 1. 证据出处一览（可直接复核）

| 事实 | 出处（文件 / 偏移 / 字符串） |
|---|---|
| misc 全盘仅 3 处非零 | `/root/fw/poke7_1105/backup/misc.img`（md5 `04b365cc…`）扫描：非零字节 24 个，区域 `0x000000-0x000012`（19B ASCII `bootonce-bootloader`）、`0x008000-0x008004`（`02 b0 0a 74 56`）+ `0x8006` |
| misc 无 BLOC / 无 QTI magic | 全盘 `find(b"BLOC")` = -1；`find(bytes 42 43 41 42)` = -1；`0x800` 起 64B 全 0 |
| 11-27 → 12-07 misc 只差 20 字节 | `diff /root/poke7_backup/misc.img(旧) vs backup/misc.img(新)`：仅 `0x00-0x12`（新增 `bootonce-bootloader`）与 `0x8006`（`0x01`→`0x00`） |
| ABL 加密/不可取证 | `parts/abl.img`：ELF32 ARM，`e_entry=0x9fa00000`，`PH[2] off=0x3000 filesz=0x22000`，熵 **7.669**；可打印串 243 段，`slot/misc/recovery/fastboot/BLOC/getvar/oem/unlock` 命中全 0 |
| XBL 不管槽位 | `parts/xbl.img`：ELF64，10434 段可打印串，`slot` 命中 **0** |
| 厂商 HAL 用的是 **QTI 自定义** boot_control（不是 BLOC） | `/root/fw/poke7_1105/parts/vendor.img` 内 `lib64/libboot_control_qti.so`（117,272 B）反汇编：`LoadBootloaderControl` = `lseek(fd, 0x800)` + `ReadFully(fd, buf, 0x20)`；`UpdateAndSaveBootloaderControl` = `BootloaderControlLECRC()` 结果 `str w0,[x20,#28]` + `lseek 0x800` + `WriteFully(…, 0x20)`；`InitDefaultBootloaderControl` 写 magic `mov w9,#0x4342; movk w9,#0x4241,lsl#16` = **0x42414342**（磁盘字节 `42 43 41 42`）、`version=1 @+8`、`nb_slot` = `bfxil w8,w20,#0,#3`（偏移 9 的低 3 位）、`slot_info[i]` = 2 字节半字 @ `+12/+14/+16/+18`、默认 `0x77`（非当前槽）/ `0xF7`（当前槽，多 bit7） |
| CRC 算法 | 同上 `BootloaderControlLECRC`：表常量 `0xEDB88320 / 0x3B6E20C8 / 0x76DC4190 / 0x4DB26158` → **标准 zlib CRC-32**；长度 `cmp x9,#0x1c` = **前 28 字节**；返回值 `mvn`（取反） |
| 当前槽来自属性 | `BootControl::Init` 读 19 字节属性名（rodata 拼出 `…ffix`）= **`ro.boot.slot_suffix`**，再 `strcmp` 四个后缀表 → 存 `BootControl+36` |
| OTA 之后 misc 仍无 boot_control | 见上（12-07 新 misc 仍全 0 @0x800） |
| `fastboot boot` 不可用 | `/root/fbboot.log` 20:55:54：`Sending 'boot.img' (98304 KB) OKAY` → `Booting FAILED (remote: 'unknown command')` |
| fastboot 可用命令 | `getvar`（`max-download-size: 394029056`、`current-slot: b`）、`devices`、`reboot`（`/root/slot_verify.log`：`fastboot reboot` 成功）；`flash`/`boot`/`--set-active` = `unknown command` |
| EDL 写入实测 | `/root/edl_flash.log` 21:41：`Writing to physical partition 0, sector 1246208, sectors 196608`（= `boot_b`，偏移 `0x26080000`），27MB/s，96MB≈4s；`edl reset` 后 25s adb 恢复 |
| firehose 支持函数 | `/root/poke7_partitions.txt`：`program/read/nop/patch/configure/setbootablestoragedrive/erase/power/firmwarewrite/getstorageinfo/benchmark/emmc/ufs/fixgpt/getsha256digest`（**无内存启动**） |
| recovery 是完整 AOSP recovery | `parts/recovery.img` ramdisk（8,360,083 B gzip → 20,600,320 B cpio `070701`）：`system/bin/recovery`、`system/bin/update_engine_sideload`、`libfusesideload.so`、`minadbd`、`librecovery_ui(_ext).so`、`install/{adb_install,fuse_install,install,package,verifier,wipe_data}.cpp`、`bootable/recovery/fastboot/fastboot.cpp` |
| OTA 包可作 sideload 源 | `/root/fw/poke7_1105/update.upx.zip`：`META-INF/com/android/metadata`(486B)、`payload.bin`(1,732,329,438B)、`payload_properties.txt`(156B)、`META-INF/com/android/otacert`(1464B) |
| XBL 层 forced EDL / 电源键证据 | `xbl.img` 字符串：`enter forced EDL`、`boot_dload_check`、`boot_dload_handle_forced_dload_timeout`、`boot_error_handler: Ramdump allowed. Trying to enter DLOAD`、`EMERGENCY_DLOAD_TIMEOUT_COOKIE_SET`、`KPDPWR_AND_RESIN`、`KPDPWR_ANDOR_RESIN`、`Invalid pwrkey press. Shutting down!`、`not power_key_press, blue led on!`（**没有找到具体组合键表**） |
| 镜像自检结论 | `logs/09_selfcheck.log`（首版脚本路径 bug → `HAS_MISSING`，已被 `logs/11_selfcheck2.log` 的 `ALL_PASS` 覆盖）；`logs/13_selfcheck_kv.log` → `SELFCHECK_KV: ALL_PASS`；`QEMU_VERIFY.md` 闸门② = "设备内核不适用，替代判据通过" |
| keepverity 版与原厂 fstab 逐字节一致 | `logs/13_selfcheck_kv.log` §4：`fstab.default md5 2c06b1b6…`、`fstab.emmc md5 aa2fc365…` 均 OK，且仍带 `avb=vbmeta_system` / `fileencryption=aes-256-xts:aes-256-cts:v2+emmc_optimized+wrappedkey_v0` |

---

## 2. 刷前必须做的事（闸门）

### G0 —— 零写入预检（**最重要，不通过就不要刷**）

```bash
# ① 确认当前槽位与固件（只读，普通 adb shell 即可）
adb shell 'getprop ro.boot.slot_suffix; getprop ro.build.fingerprint; getprop ro.build.date'
adb shell 'cat /proc/cmdline' | tr ' ' '\n' | grep -E 'androidboot\.(slot|vbmeta\.device|verifiedbootstate|device_state|veritymode)'
#   判据：slot_suffix=_a；androidboot.vbmeta.device=PARTUUID=12bb11d1-93c0-da49-8b46-eab1e5de2b73（= vbmeta_a）；
#        device_state=unlocked（与 11-28 dmesg 一致）；fingerprint 为 v1105

# ② 【命门】验证「不靠 adb 也能进 EDL」
#    步骤：正常关机 → 拔线 → 按住候选组合键 → 插 USB → 观察 9008
lsusb | grep 05c6:9008        # 出现即成功
#    候选组合（均未验证，需逐个实测，按成功即停）：
#      A. Power + Vol+ 长按 8~10s 后插线
#      B. Power + Vol- 长按 8~10s 后插线
#      C. Vol+ 与 Vol- 同时按住再插线
#    成功后退回：edl reset（或 Temblast 的 /z），确认 adb 恢复
#    ★ 若三种都不行：本次不要刷（或先拆机确认 9008 短接点并准备好短接工具）
```

> 依据：`/root/poke7_read_misc.sh` / `flash_boot_a.sh` 里 EDL 一律靠 `adb reboot edl`；`xbl.img` 虽有 `enter forced EDL`，但**没有组合键字符串证据**。刷坏 boot_a 后 adb 必然消失，这条不验证就等于"赌拆机"。

### G1 —— 备份（必须，且必须记 md5）

```bash
# 服务器侧（bkerler edl，一次会话可连读；loader 自动匹配 sdm662 factory，勿换 loader）
EDL="/root/poke7/venv/bin/python /root/poke7/edl/edl.py"
BK=/root/fw/poke7_1105/backup_$(date +%Y%m%d_%H%M); mkdir -p "$BK"
adb reboot edl; for i in $(seq 1 60); do lsusb | grep -q 05c6:9008 && break; sleep 1; done

# 必备份（本次要写的 + 回退要用的 + 槽位/状态相关）
for p in boot_a boot_b vbmeta_a vbmeta_b dtbo_a dtbo_b recovery_a recovery_b \
         misc devinfo frp metadata uefivarstore ; do
  $EDL r "$p" "$BK/$p.img" || echo "[!] $p 读取失败"
done
# 已有 12-07 新份可复用（md5 已记录）：misc/persist/onyxconfig
#   /root/fw/poke7_1105/backup/{misc,persist,onyxconfig}.img
$EDL reset
md5sum "$BK"/*.img | tee "$BK/MD5SUMS.txt"
```

Windows 侧（Temblast，已实测读回与原厂 md5 完全一致）：

```
edl.exe /l=<sdm662 factory loader> /p=boot_a /r boot_a_20261207.img /z
edl.exe /l=<sdm662 factory loader> /p=boot_b /r boot_b_20261207.img /z
...（其余分区同理；/z 结尾自动重启回 Android，约 21s adb 回归）
```

**判据**：每个文件大小 = 分区长度（`boot_a/boot_b` = 100,663,296 B = `0x6000000`），`boot_a` 的 md5 应为 `720a69ad4d605b269cc535b8fb307da5`（= `parts/boot.img`）、`boot_b` 应为 `c085b4f6098f937f4c4a8bdf8f158950`（= `/root/fw/poke7_out/analysis/boot_magisk.img`）。

> 红线：**不要**读/写 `modemst1 modemst2 fsc fsg`（IMEI/校准），**不要**动 `userdata`。

### G2 —— 镜像与回滚镜像

```bash
cd /root/fw/poke7_1105
md5sum analysis/boot_magisk_v1105_keepverity.img   # 期望 cb7785febabe10bb4136440af0d79f1a
md5sum analysis/boot_magisk_v1105.img             # 期望 5285ff722b09d0abff44bba0cd397e29（不建议刷）
md5sum parts/boot.img                              # 期望 720a69ad4d605b269cc535b8fb307da5（唯一回滚镜像）
stat -c '%n %s' analysis/boot_magisk_v1105_keepverity.img parts/boot.img   # 都必须是 100663296
```

### G3 —— 回滚镜像必须"已知可引导"

`parts/boot.img`（720a69ad…）= **当前设备 `boot_a` 的逐字节内容**（12-07 EDL 读回一致），且正在运行 → 这是最强形式的"已知可引导"。回滚命令见 §5。

---

## 3. 写入判据（写的时候盯这 5 条）

| # | 判据 | 期望值 |
|---|---|---|
| 1 | 目标分区名 | `boot_a`（不是 `boot`、不是 `boot_b`；EDL 按 GPT 名解析） |
| 2 | 写入日志起始行 | `Writing to physical partition 0, sector 1049600, sectors 196608`（`boot_a` 偏移 `0x20080000` ÷ 512 = 1,049,600；`boot_b` 是 1,246,208，两者必须分清） |
| 3 | 进度与收尾 | 进度到 `100.0% Write (Sector 0x30000 of 0x30000)`，随后 `Wrote <img> to sector 1049600.` |
| 4 | 速率/耗时 | ~27 MB/s，96MB 约 4 秒；超过 30 秒或出现断线 → **不要重试**，先 `edl reset` 再读回判断 |
| 5 | 写入期间 | 不碰线、不省供电、不并行跑别的 EDL 作业（同一时间只允许一个会话） |

**要改的一处脚本**：`/root/fw/poke7_1105/flash_boot_a.sh` 里
`IMG=.../analysis/boot_magisk_v1105.img` 与 `MAGISK_MD5=5285ff72…`
→ 改为 `IMG=.../analysis/boot_magisk_v1105_keepverity.img`、`MAGISK_MD5=cb7785febabe10bb4136440af0d79f1a`（原因见 §6 R1）。

---

## 4. 写后验证四步（缺一不算成功）

```bash
# ① 读回逐字节比对（EDL 读的是原始扇区，AVB footer 就在分区内，无"读回差异"问题）
EDL="/root/poke7/venv/bin/python /root/poke7/edl/edl.py"
$EDL r boot_a /tmp/boot_a_readback.img
md5sum /tmp/boot_a_readback.img analysis/boot_magisk_v1105_keepverity.img
cmp /tmp/boot_a_readback.img analysis/boot_magisk_v1105_keepverity.img && echo "READBACK IDENTICAL"
#   判据：md5 完全相同 / cmp 无输出（退出码 0）。
#   注意：镜像必须与分区等长（96MB）才能整盘比；若只写前缀，只比前缀 + 尾部 AVB 区（0x5ffffc0 附近）。

# ② 复位回系统
$EDL reset            # 或 Temblast: /z
for i in $(seq 1 72); do adb devices | grep -q 'device$' && break; sleep 5; done   # 实测约 25s

# ③ 系统层
adb shell 'getprop sys.boot_completed; getprop ro.boot.slot_suffix; getprop ro.build.fingerprint'
adb shell 'cat /proc/cmdline' | tr ' ' '\n' | grep -E 'vbmeta\.device|verifiedbootstate'
#   判据：boot_completed=1、slot_suffix=_a、vbmeta.device 仍是 vbmeta_a 的 PARTUUID

# ④ Magisk 层 + 数据层
adb shell 'grep -c magisk /proc/mounts'          # 期望 >0（普通 shell 可读）
adb shell 'su -c id'                             # 需在 Magisk App 授权后
adb shell 'dmesg | grep -i magiskinit | head -5' # 期望 First Stage Init + post-fs-data/service/boot-complete status 0
#   ★ 数据层（keepverity 版必查）：能进桌面、原有应用/文件都在 → 证明 /data 仍按 FBE 正常解密
```

---

## 5. 失败时的分级处置

| 级别 | 现象 | 处置命令 |
|---|---|---|
| **软砖** | 能进 EDL / 还能 adb | `adb reboot edl` → 等 9008 → 写回原厂：<br>`$EDL w boot_a /root/fw/poke7_1105/parts/boot.img` → `$EDL reset` |
| **半砖** | 开机但 adb 不通 / 卡动画 / 进 fastboot | fastboot 只有 `getvar`/`reboot` → **救不了**。按 G0 验证过的组合键进 EDL → 同上写回。<br>（`fastboot reboot`/`continue` 只能重启，不能写） |
| **硬砖** | 无 adb、无 fastboot、按键进不了 EDL | 拆机短接 9008（唯一无软件方案）→ 用 sdm662 factory loader → `$EDL w boot_a parts/boot.img` → `$EDL reset` |
| **数据异常** | 能开机但 /data 读不到 / 反复重启 | 说明 fstab/verity 被改（应刷 keepverity 版）→ EDL 写回原厂 boot_a；`/data` 不受 EDL 写 boot 影响，不需要清数据 |

**唯一回滚命令（记住这一条）**：

```bash
adb reboot edl    # 或按键/短接进 9008
/root/poke7/venv/bin/python /root/poke7/edl/edl.py w boot_a /root/fw/poke7_1105/parts/boot.img   # md5 720a69ad…
/root/poke7/venv/bin/python /root/poke7/edl/edl.py reset
```

---

## 6. 本次刷 `boot_a` 的最大风险点清单

| # | 风险 | 证据 / 说明 | 缓解 |
|---|---|---|---|
| R1 | **镜像选错会关 verity + 去掉 `/data` 的 `fileencryption=`** | `logs/11_selfcheck2.log`：`.backup/.magisk` = `KEEPVERITY=false KEEPFORCEENCRYPT=false`；`QEMU_VERIFY.md` §2.3 说明它移除了各分区 `avb=` 与 `/data` 的 `fileencryption=` | **改刷 keepverity 版**（`cb7785fe…`，`SELFCHECK_KV: ALL_PASS`，fstab 与原厂逐字节一致） |
| R2 | **刷坏后可能进不了 EDL** | 唯一已验证入口是 `adb reboot edl`；`xbl.img` 有 `enter forced EDL` 但无组合键证据 | 闸门 G0：刷前实测免 adb 进 EDL |
| R3 | **无 A/B 自动回退** | misc 无 BLOC / 无 QTI magic（12-07 新 misc 仍全 0 @0x800）→ 重试计数结构不存在 | 接受"只能靠 EDL 回滚"；回滚镜像 = 当前正在运行的 boot_a |
| R4 | **`boot_b` 不是干净回退槽** | `boot_b` = `c085b4f6…` = 11-27 旧 Magisk（4.2.3 内核），super 已是 v1105 | 不要指望切槽；`boot_b` 只当"离线已知良好镜像源" |
| R5 | **新 `vbmeta_a` 对被改 boot 的容忍度未验证** | 11-27 实证的是旧 `vbmeta_b` + Magisk boot_b；现在换成了 v1105 的 `vbmeta_a` | 若卡在验证阶段 → EDL 回滚（不会变硬砖，因为 EDL 是 ROM 级） |
| R6 | **loader 挑错** | `poke7_partitions.txt`：自动匹配 `Loaders/qualcomm/factory/sdm662/…FHPRG.bin` | 固定用同一 loader，不临时换 |
| R7 | **写入断线/掉电** | 96MB/4s，窗口很短 | 插稳、别省供电；断线后**先 reset 再读回判断**，不要盲目重写 |
| R8 | **误写分区** | `boot_a` sector 1,049,600 vs `boot_b` 1,246,208 | 盯写入日志起始行（§3 判据 2） |
| R9 | 数据风险 | 本次只写 `boot_a`，不动 `userdata/persist/onyxconfig` | 仍建议 G1 备份；keepverity 版不会动 fstab |

---

## 7. 槽位可行性专题（交付 1）

### 7.1 misc 的真实内容（12-07 新份，1,048,576 B）

```
0x000000  62 6f 6f 74 6f 6e 63 65 2d 62 6f 6f 74 6c 6f 61 64 65 72  "bootonce-bootloader"（19B，bootloader_message.command[32] 位置）
0x000013  全 0 …
0x000800  全 0（QTI boot_control 期望位置）… 全盘无 "BLOC"、无 42 43 41 42
0x008000  02 b0 0a 74 56 00 [01|00] 00     ← 唯一的"状态记录"
```

- 全盘非零字节 **24 个**；`find(b"BLOC")` = -1；`find(bytes.fromhex("42434142"))` = -1。
- 与 11-27 旧份（`/root/poke7_backup/misc.img`）逐字节 diff：**只有 20 字节不同** —— `0x00-0x12`（新增命令串）与 **`0x8006`（`0x01` → `0x00`）**。
- `0x8000` 处的 u32[0] = `0x740AB002`；已试 6 种 CRC32 组合（tail/tail+pad/command 等）**均不匹配** → 不是 tail 的 zlib CRC32，可能是 magic/ID 或未知算法校验。

### 7.2 厂商 HAL 的 boot_control 结构（反汇编实证，**不是 AOSP BLOC**）

`vendor.img` 内 `lib64/libboot_control_qti.so`（stripped，但 `.dynsym` 保留了符号）：

| 字段 | 偏移 | 值 / 说明 |
|---|---|---|
| `slot_suffix[4]` | 0x00–0x03 | `strlcpy(ctrl, suffix, 4)`，如 `"_a\0\0"` |
| `magic` | 0x04–0x07 | **`0x42414342`**（磁盘字节 `42 43 41 42`，**不是** `BLOC`= `42 4C 4F 43`） |
| `version` | 0x08 | `1` |
| `nb_slot` | 0x09 bits 0–2 | `bfxil w8, w20, #0, #3`（3 位） |
| （bitfield 其余） | 0x09 bits 3–5 | init 时清 0；0x09 bits6-7 与 0x0A 保留 |
| `slot_info[i]` | 0x0C / 0x0E / 0x10 / 0x12 | 每个 **2 字节半字**；默认 `0x0077`（非当前槽）/ `0x00F7`（当前槽，bit7=1）；即 `priority` 低位 + `tries_remaining` + `successful_boot=bit7`（位宽从 init 写入值推断，优先级/tries 精确位宽未逐位验证） |
| `crc32_le` | 0x1C–0x1F | `BootloaderControlLECRC()` = **zlib CRC-32 覆盖前 28 字节**（表常量 `0xEDB88320…`，长度 `cmp x9,#0x1c`） |
| 读写位置 | `misc + 0x800`，长度 `0x20` | `LoadBootloaderControl`：`lseek(fd,0x800,SEEK_SET)` + `ReadFully(…,0x20)`；`UpdateAndSaveBootloaderControl`：`WriteFully(…,0x20)` |
| 校验失败 | → `InitDefaultBootloaderControl` | 默认所有存在的槽 `0x77`，当前槽（来自 **`ro.boot.slot_suffix`**）`0xF7` |
| 当前槽来源 | `BootControl::Init` | 读 19 字节属性名（= `ro.boot.slot_suffix`），与后缀表 `strcmp` |

**含义**：厂商 HAL 期望 misc@0x800 有一份 32 字节结构；这台设备的 misc 在该处**全 0**（magic 不符、CRC 不符）→ HAL 一直走"默认"分支，**从未成功写入过**。既然 OTA 把活动槽从 `_b` 换到了 `_a`，而 misc 里依然没有这份结构 → **活动槽的权威来源不在 misc**。

### 7.3 ABL 侧为什么取不到证据

- `parts/abl.img`：ELF32/ARM，`e_entry=0x9fa00000`，`PH[2]`（`off=0x3000, filesz=0x22000`）熵 **7.669 bit/B**；全文件可打印串 243 段，`slot`/`misc`/`recovery`/`fastboot`/`BLOC`/`getvar`/`oem`/`unlock`/`sign` 命中数 **全部为 0** → 内容加密或压缩，**无法 grep 任何字符串证据**（`abl.strings` 里那 4.6KB 全是乱码，就是这个原因）。
- `parts/xbl.img`：ELF64，可读（10434 串），`slot` 命中 **0** → 槽位逻辑不在 XBL/SBL1。
- 结论：**"ABL 是否读 misc 的 boot_control"在只读条件下无法证明**；而已有反证（misc 从未被写入该结构、槽位却变了）。

### 7.4 判定

| 问题 | 判定 |
|---|---|
| 通过 EDL 写 misc（BLOC 或 QTI 结构）能否切槽？ | **不可行（无证据支持 + 有反证）**。写进去最多让用户态 HAL 改口径；ABL 是否读它未知；且 ABL 侧无重试结构 → 写了也不会有"失败自动回退"。 |
| 只改 `misc+0x8006`（`0x00`→`0x01`）能否切到 `_b`？ | **不推荐 / 没把握**。它与槽位变化同步（唯一同步字节），但：① 无法证明 ABL 读它（可能是"上次启动槽"的回写镜像）；② `0x740AB002` 的语义未知，若 ABL 对该记录做校验而我们只改 1 字节，可能让它失效并走未知兜底分支；③ 一旦失败，回滚要靠 EDL 写回 `misc.img`（可行，但要能进 EDL）。 |
| 改 GPT 属性位（`boot_a` Type=Boot / `boot_b` Type=Inactive）能否切槽？ | **不推荐**。这是最可能的真实标记（11-27 printgpt 里所有 `_b` 分区 Active=True、`_a` 全 False，与当时槽 `_b` 一致），但改它必须重写 GPT（主表+备份表+CRC），而 bkerler/Temblast 的**按分区名写入依赖 GPT 解析** → 写坏连回滚通道都会失效。 |
| `boot_b` 在"刷坏 boot_a"时的价值？ | ① **不能自动回退**（见 R3/R4）；② 但它是**离线已知良好 boot 镜像源**（`c085b4f6…`，11-27 实机引导成功），必要时可 `edl r boot_b` 取回；③ 它是 4.2.3 内核 + 新 system，**不保证能起**。 |

**零风险可做的槽位取证（建议做）**：`edl printgpt`（只读）保存一份当前 GPT 文本，与 `/root/poke7_partitions.txt`（11-27）逐项对比 —— 就能确认"槽位标记在 GPT 哪个字段"，成本为零、风险为零。若要进一步，追加只读 `edl r devinfo` / `edl r metadata`（本次 G1 已包含）。

**若仍要实验 misc@0x8006（最低限度可回滚实验，明确标注：失败模式未知）**：

```bash
EDL="/root/poke7/venv/bin/python /root/poke7/edl/edl.py"
cp /root/fw/poke7_1105/backup/misc.img /root/fw/poke7_1105/backup/misc.orig.img   # 回滚源
python3 - <<'PY'
d=bytearray(open('/root/fw/poke7_1105/backup/misc.orig.img','rb').read())
assert d[0x8000:0x8008]==bytes.fromhex('02b00a7456000000'), d[0x8000:0x8008].hex()
d[0x8006]=0x01                      # 11-27（槽 _b）时的值
open('/root/fw/poke7_1105/backup/misc.slotb.img','wb').write(bytes(d))
print('wrote misc.slotb.img md5-able')
PY
adb reboot edl; 等 9008
$EDL w misc /root/fw/poke7_1105/backup/misc.slotb.img
$EDL reset
# 判据：adb shell cat /proc/cmdline | grep vbmeta.device → 若变成 vbmeta_b 的 PARTUUID = 切槽成功
# 回滚（任何结果都必须执行一次确认）：
adb reboot edl; $EDL w misc /root/fw/poke7_1105/backup/misc.orig.img; $EDL reset
```

---

## 8. 试跑路径专题（交付 4）：**没有零写入的"能不能启动"验证**

| 手段 | 结果 | 证据 |
|---|---|---|
| `fastboot boot <img>`（临时启动，零写入） | ❌ **不可用** | `/root/fbboot.log`：`Sending 'boot.img' (98304 KB) OKAY` → `Booting FAILED (remote: 'unknown command')` |
| `fastboot flash` / `--set-active` | ❌ | `/root/slot_verify.log`：`FAILED (remote: 'unknown command')` |
| `fastboot oem …` / `continue` | 未测；`getvar`/`devices`/`reboot` 可用 | `max-download-size: 394029056`、`current-slot: b` |
| EDL firehose `patch` / raw | 只能写字节（program/patch/erase），**没有"内存加载内核"** | `/root/poke7_partitions.txt` 支持函数列表 |
| 写非活动槽 `boot_b` 再不切槽 | **只能验证 EDL 写入链路 + 读回一致性**，验证不到镜像能否启动；且会覆盖 boot_b 里的已知良好镜像 | 必须先 `edl r boot_b` 备份，演练后 `edl w boot_b` 写回并读回校验 |
| QEMU / 静态校验 | ✅ 已做（`QEMU_VERIFY.md`：闸门①过、闸门②替代判据过） | 但设备内核在 virt 上无输出 → **不能证明"能启动"** |

**结论**：本次刷 `boot_a` 是一次性、不可逆的"启动判断"，唯一兜底是 **G0（免 adb 进 EDL）+ 回滚镜像在手**。

---

## 9. 救援路径盘点（交付 3）

### 9.1 recovery 是否存在且可用

- 分区：`recovery_a` / `recovery_b` 各 `0x6000000`（96MB），存在（`poke7_partitions.txt`）。
- `parts/recovery.img` 的 ramdisk（gzip → cpio `070701`，20,600,320 B）里是**完整 AOSP recovery**：`system/bin/recovery`、`system/bin/update_engine_sideload`、`libfusesideload.so`、`librecovery_ui(_ext).so`、`librecovery_updater.so`、`minadbd`（adb sideload）、`install/{adb_install,fuse_install,install,package,verifier,wipe_data,wipe_device}.cpp`、`bootable/recovery/fastboot/fastboot.cpp`（recovery 内可进 fastboot）。
- 救援包：`/root/fw/poke7_1105/update.upx.zip` 是标准 A/B OTA 包（`META-INF/com/android/metadata` + `payload.bin` + `payload_properties.txt` + `otacert`）→ 理论上可 `adb sideload`。
- **未验证**：① 怎么进 recovery（按键组合无证据；`boot-recovery` 命令见 9.2）；② OTA 签名是否被设备 `update_engine` 接受；③ sideload 会重刷整个非活动槽并切槽（危险但能回到原厂）。

### 9.2 ABL 是否支持 misc 的 bootloader message

- misc 偏移 0 现在是 `bootonce-bootloader`（AOSP `bootloader_message.command[32]` 的位置）→ **用户态确实在写这个命令块**（多半是 init/OTA）。
- 但 11-27 那份 misc 是全 0，12-07 这份有值，且此后设备正常启动过 → **ABL 很可能没有消费/清除该命令块**（"bootonce-" 类命令按设计应被 bootloader 消费后清掉）。
- 结论：`boot-recovery` / `boot-fastboot` **能否被 ABL 识别 = 未验证**。若要试，最低成本是"在 Android 还活着时 `adb reboot recovery`"（走 `sys.powerctl`，不依赖 ABL 读 misc）——**这一条值得在刷前测一次**（零写入级别，只是重启进 recovery）。

### 9.3 按键组合证据

`xbl.img` 字符串里**有**电源键/EDL 机制：`KPDPWR_AND_RESIN`、`KPDPWR_ANDOR_RESIN`（PMIC 复位原因）、`Invalid pwrkey press. Shutting down!`、`not power_key_press, blue led on!`、`enter forced EDL`、`boot_dload_check`、`boot_dload_handle_forced_dload_timeout`、`boot_error_handler: Ramdump allowed. Trying to enter DLOAD`、`EMERGENCY_DLOAD_TIMEOUT_COOKIE_SET`。
**没有**找到具体组合键表（音量键/按键映射通常在设备树或 ABL 里）→ 必须靠 G0 实测。

### 9.4 变砖后最可能救回来的 3 条路径（按可靠性排序）

| # | 路径 | 前提 | 命令 |
|---|---|---|---|
| 1 | **EDL 写回原厂 boot_a** | 能进 9008（`adb reboot edl` / G0 实测过的按键 / 拆机短接） | `$EDL w boot_a /root/fw/poke7_1105/parts/boot.img` → `$EDL reset` |
| 2 | **按键或短接进 EDL** | G0 已实测通过的组合键；否则拆机短接 + 正确 loader（sdm662 factory） | 同上 |
| 3 | **recovery + `adb sideload update.upx.zip`** | 能进 recovery（`adb reboot recovery` 或按键）、OTA 签名被接受 | 进 recovery → "Apply update from ADB" → `adb sideload update.upx.zip` |

> 注：fastboot 全程只读（`getvar`/`devices`/`reboot`），**不能**作为救援通道。

---

## 10. 一页速查

```bash
# 命门：不靠 adb 进 EDL —— 刷前必测（见 §2 G0）
# 备份（见 §2 G1）  → 记录 md5 到 MD5SUMS.txt
# 镜像：analysis/boot_magisk_v1105_keepverity.img  md5 cb7785febabe10bb4136440af0d79f1a
# 回滚：parts/boot.img                                md5 720a69ad4d605b269cc535b8fb307da5
# 写入：$EDL w boot_a <img>     判据：sector 1049600 / sectors 196608 / 100% / "Wrote … to sector 1049600"
# 读回：$EDL r boot_a /tmp/rb.img && cmp /tmp/rb.img <img>     判据：md5 相同、cmp 退出码 0
# 复位：$EDL reset （或 Temblast /z）  → 约 25s adb 回归
# 验收：boot_completed=1 / slot_suffix=_a / vbmeta.device=vbmeta_a / magisk 挂载 / /data 可解密
# 回滚（唯一）：$EDL w boot_a parts/boot.img && $EDL reset
```
