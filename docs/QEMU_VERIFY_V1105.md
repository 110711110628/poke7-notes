# BOOX Poke7 v1105 boot 镜像 QEMU / 静态验证报告（防砖第二道闸门）

- 验证时间：2026-12-07 17:00–17:15（家服务器 lihoulin-server）
- 验证人：qemu 子代理（只读 + 模拟器，**未刷机、未写分区、未 adb reboot**）
- 输入镜像：
  - 新原厂：`/root/fw/poke7_1105/parts/boot.img`
    size = **100,663,296 B (96 MiB)**，md5 = **720a69ad4d605b269cc535b8fb307da5**
  - Magisk 补丁：`/root/fw/poke7_1105/analysis/boot_magisk_v1105.img`
    size = **100,663,296 B**，md5 = **5285ff722b09d0abff44bba0cd397e29**
- 环境：QEMU **8.2.2**、magiskboot = Magisk v31.1 host `libmagiskboot.so`（x86-64 静态，原生可跑，md5 ae12221f7451f9d45bc945a1e2f80893）、python3 3.12.3、cpio/gzip/xxd 均可用
- 工作目录：`/root/fw/poke7_1105/emu_work/`（脚本与全部日志留存）

---

## 0. 结论摘要（分级）

| 闸门 | 结论 | 依据 |
|---|---|---|
| **① 静态校验** | ✅ **通过** | kernel 逐字节一致；ramdisk 可解包且结构完整；`.backup` 可还原；boot header 页对齐/偏移/AVB 全对 |
| **② QEMU 验证** | ⚠️ **部分通过（设备内核不适用，替代判据通过）** | 设备内核（bengal 4.19）在 QEMU virt 上无串口输出（旧版已知可引导内核同样如此，基线已证明是 QEMU 限制）；改用本项目既定口径「通用 arm64 内核 + 目标 ramdisk」预检，**magiskinit 执行链与 11-27 真机验证版逐行一致** |
| **③ 能否上真机** | ✅ **建议可刷（仅 boot_a，走 EDL，回滚镜像在手）** | 满足 ANTI_BRICK §7 与镜像相关的全部条目；不能证明的部分见 §5 |

> **一句话**：新原厂内核与原厂完全一致、Magisk 只动了 ramdisk；Magisk ramdisk 的 magiskinit/magisk/init-ld 与 11-27 EDL 刷入并实机验证成功的旧版**逐字节相同**；QEMU 里 magiskinit 正常跑到 First Stage Init，之后的 panic 是 virt 环境缺 selinuxfs/bootconfig 的**预期现象**，不是镜像缺陷。

---

## 1. 判据 A：内核未被改坏 —— ✅ 通过

两版分别 `magiskboot unpack`（解压模式 + `-n` 原始模式）后取 kernel / ramdisk / dtb：

| 项 | 新原厂 | Magisk 补丁版 | 判定 |
|---|---|---|---|
| 解压后 kernel size | 35,979,776 B | 35,979,776 B | 一致 |
| kernel md5 | **cbc135c4524be607be195f9b35048220** | **cbc135c4524be607be195f9b35048220** | ✅ **逐字节一致（cmp 无差异、无首个差异偏移）** |
| kernel 类型 | ARM64 Image, 4K pages (`MZ 0091 …`) | 同 | ✅ |
| dtb（328,469 B） | — | — | ✅ 逐字节一致 |
| raw kernel gzip 魔数 | `1f8b 0800` | `1f8b 0800` | ✅ `KERNEL_FMT [gzip]` |

说明：header 里 `KERNEL_SZ` 15,663,353 → 15,592,312 不同，是 magiskboot repack 时 **gzip 重压缩**所致；**解压后的 Image 逐字节一致**，即 Magisk 只改 ramdisk，内核内容零变化（与 ANTI_BRICK §6 坑 2 的「内核不是 gzip」相反，本次 gzip 魔数与解压比对均通过）。

---

## 2. 判据 B：ramdisk 可解包、结构完整 —— ✅ 通过

### 2.1 `magiskboot cpio test` 返回值

该版 magiskboot 的 `test` **不打印 stock/magisk 文本**，仅返回码；含义由二进制内字符串确认：`0:stock  1:Magisk  2:unsupported`。

| 对象 | rc | 结论 |
|---|---|---|
| 新原厂 ramdisk | **0** | **stock** ✅ |
| 新 Magisk ramdisk | **1** | **Magisk** ✅ |
| 11-27 真机验证过的旧 Magisk boot | **1** | Magisk（对照组一致）✅ |

### 2.2 解包与格式校验

| 检查 | 原厂 | 补丁版 |
|---|---|---|
| gzip 完整性 `gzip -t` | OK | OK |
| 解压后 cpio 魔数 | `303730373031` = **070701** ✅ | `303730373031` ✅ |
| 尾部 `TRAILER!!!` | 1 ✅ | 1 ✅ |
| 系统 `cpio -it` 交叉验证 | rc=0，15 条目，0 错误 | rc=0，**25 条目，0 错误** |
| ramdisk.cpio 解压后大小 | 2,388,480 B | 1,701,264 B（变小是因为原厂 `init` 1.52 MB 被换成 184 KB magiskinit，原件压进 `.backup/init.xz`） |

### 2.3 补丁版 ramdisk 关键内容（全部到位）

```
init                          184,376 B  aarch64 静态 ELF（magiskinit）
overlay.d/sbin/magisk.xz      146,424 B  XZ → 解压 384,440 B aarch64 ELF（magisk 主程序）
overlay.d/sbin/init-ld.xz                 init-ld
.backup/init.xz               500,100 B  → 解压 md5 == 原厂 init md5 (323d9e4f…) ✅ 可还原
.backup/fstab.default.xz / fstab.emmc.xz  → 解压 md5 == 原厂对应 fstab ✅ 可还原
.backup/.magisk                           KEEPVERITY=false / KEEPFORCEENCRYPT=false / RECOVERYMODE=false / VENDORBOOT=false
.backup/.rmlist                           overlay.d 等 4 条
```

### 2.4 与 11-27「EDL 刷入 + 真机验证成功」镜像的结构对照（最强证据）

| 文件 | 旧版 | 新版 | 判定 |
|---|---|---|---|
| `init`（magiskinit） | 03d856d6… | 03d856d6… | ✅ **相同** |
| `overlay.d/sbin/magisk.xz` | 1ae23f95… | 1ae23f95… | ✅ **相同** |
| `overlay.d/sbin/init-ld.xz` | ae51d625… | ae51d625… | ✅ **相同** |
| `.backup/init.xz` | a81ebcb0… | a81ebcb0… | ✅ **相同** |
| `.backup/.rmlist` | 9517ce1e… | 9517ce1e… | ✅ **相同** |
| 新增 `.backup/fstab.*.xz` | 无 | 有 | 见下 |

**唯一差异 = fstab 处理**。新版按官方 `boot_patch.sh` 同序执行了 `magiskboot cpio … patch`（旧版 07 脚本没跑；旧版 config 为 KEEPVERITY/KEEPFORCEENCRYPT=true，新版为 false）。实测 diff 即官方行为：移除各分区的 `avb` / `avb=vbmeta_system` / `avb_keys=` 与 `/data` 的 `fileencryption=…` 标志（关闭 dm-verity 与强制加密），原文件完整备份在 `.backup/*.xz`，可 100% 还原。

> ⚠ 需向刷机决策人明示：这一条是与 11-27 已验证镜像的**行为差异**（官方标准行为，不是错），意味着新镜像会额外关闭 verity/forceencrypt。若希望与旧版严格一致，可去掉 `patch` 重新打一次（会失去关 verity 的效果）。**本报告不把它判为红**。

---

## 3. 判据 C：QEMU —— 设备内核「不适用」，替代判据通过

### 3.1 按题面矩阵直接跑设备内核：**QEMU virt 跑不起来（环境限制，非镜像缺陷）**

用**解压后的新原厂 kernel**（ARM64 Image）跑矩阵，每组 `timeout 60`：

| 组 | 参数 | rc | 串口行数 | 结果 |
|---|---|---|---|---|
| N1 | virt / cortex-a57 / smp2 / 2048 | 124 | 1（仅 timeout 消息） | 零串口输出 |
| N2 | virt,gic-version=2 / cortex-a53 / smp1 / 1024 | 124 | 1 | 零串口输出 |
| N3 | virt / cpu max / smp2 / 2048 | 124 | 1 | 零串口输出 |
| N4 | N1 + `-dtb bengal 设备树` | 124 | 1 | 零串口输出 |
| （旧版已知可引导 kernel 的 A–E 五组） | 同上矩阵 | 124 | 1 | **同样零串口输出** |

**基线对照证明这是 QEMU 限制而非镜像问题**：
- 用 `/root/fw/poke7_out/analysis/vmlinux`（旧固件内核，**真机验证过可引导**）跑 A–E 五组，全部只有 1 行 `terminating on signal 15 (timeout)`，零串口输出；
- 2026-11-27 本机 `poke7_qemu_rd.sh` 的历史日志同样：原厂/补丁 ramdisk 各「输出总行数: 1」，从没在 QEMU 里跑起来过；
- `-d in_asm` PC 轨迹显示新内核**确实在 CPU 上执行**（PC 落在 `0xffffff8008xxxxxx` 内核高虚拟地址，MMU 已开），但**从不向 ttyAMA0 输出**——bengal 4.19 + QCOM 早期初始化与 `virt` 机器不匹配，卡在控制台初始化之前。

**结论（如实记录）**：QEMU virt **不适用于验证 Poke7 设备内核本身**，此判据不能作为「内核能启动」的证据，也不能因它失败判红。

### 3.2 本项目既定替代口径：通用 arm64 内核 + 目标 ramdisk → ✅ 通过

复刻 11-27 `poke7_magisk_flash.sh` 的预检方式：`/root/arm64k/linux`（Debian 6.12.117 arm64）+ 目标 ramdisk 作 `-initrd`，`-machine virt -cpu cortex-a57 -smp 1 -m 1024`，`timeout 45`：

| 组 | 关键执行链 | 判定 |
|---|---|---|
| 新原厂 ramdisk | 1.54s `Run /init as init process` → selinuxfs 缺失 → panic | 原厂 init 在 virt 同样不可能跑完（预期），无 magiskinit 行 = 正确 |
| **新 Magisk ramdisk（v1105）** | `Run /init` → `magiskinit: open '/proc/bootconfig'` 失败 → **`magiskinit: First Stage Init`** → selinuxfs 缺失 → panic | ✅ **magiskinit 被正确加载并执行到 First Stage Init** |
| 11-27 真机验证的旧 Magisk ramdisk（对照） | **完全相同** | ✅ |

去掉时间戳后，新旧 Magisk ramdisk 的 7 行关键序列**逐行一致**（`cmp_seq.py` 输出 `✅ YES`）：

```
Run /init as init process
magiskinit: open '/proc/bootconfig': : No such file or directory
magiskinit: First Stage Init
init: mount("selinuxfs", "/sys/fs/selinux", "selinuxfs", 0, NULL) failed Invalid argument
init: Init encountered errors starting first stage, aborting
Kernel panic - not syncing: Attempted to kill init! exitcode=0x00007f00
---[ end Kernel panic - not syncing: Attempted to kill init! exitcode=0x00007f00 ]---
```

**该 panic 是 QEMU 环境缺少 selinuxfs / `/proc/bootconfig` 的预期失败**（11-27 同款镜像随后 EDL 刷入真机完全正常：magiskinit First Stage → magisk `--post-fs-data` / `--service` / `--boot-complete` 全部 status 0）。**不得据此判镜像不安全。**

### 3.3 「轨迹比对」判据：脚本不可用（如实记录）

`README.md`/`ANTI_BRICK.md` 称 `scripts/emu/poke7_emu.py|emu2.py` 是「内核 Image 加载进 QEMU 跑固定步数、导出基本块轨迹」。**实物不符**：两个脚本都是 `libota_jni_Poke7_b.so` 的 **OTA 密钥/IV 推导复现**，均无 argparse、不支持 `--image/--out`，无法做内核轨迹比对。本报告改用等价更强的证明：

1. **kernel 逐字节一致** ⇒ 同一内核的执行轨迹按构造必然一致（Magisk 不改代码段）；
2. **ramdisk 预检执行序列与已验证镜像逐行一致**（§3.2）。

---

## 4. boot header 回读（替代「QEMU 能起」的静态证据）—— ✅ 通过

`offset_check.py` 解析 boot header v2 并回读：

| 项 | 新原厂 | 补丁版 | 判定 |
|---|---|---|---|
| magic / hdr_ver / hdr_size | ANDROID! / 2 / 1660 | 同 | ✅ |
| page_size | 4096 | 4096 | ✅ |
| kernel 载荷 @页1 | `1f8b0800` gzip ✅ | `1f8b0800` ✅ | ✅ |
| ramdisk 载荷（页对齐） | 页 3826，`1f8b0800` ✅ | 页 3808，`1f8b0800` ✅ | ✅ |
| dtb @页对齐 | 页 4107，`d00dfeed` ✅ | 页 4101，`d00dfeed` ✅ | ✅ |
| second_sz / tags_addr / os_version | 0 / 0x100 / 0x16000182 | 同 | ✅ 一致 |
| kernel_addr / ramdisk_addr | 0x8000 / 0x1000000 | 同 | ✅ 一致 |
| AVB footer | 存在（`AVBf`）✅ | 存在 ✅ | ✅ |
| 文件尺寸 | 100,663,296 = 96 MiB | 100,663,296 | ✅ 与原厂分区镜像一致 |
| 组件越界/重叠 | 无，dtb 尾 padding 3,307 B | 无 | ✅ |

---

## 5. 结论与刷机决策建议

### 5.1 分级结论

- **闸门①（静态）：✅ 过。** kernel 逐字节一致 + ramdisk 结构完整可还原 + header 页对齐/AVB/尺寸全对。
- **闸门②（QEMU）：⚠️ 设备内核不适用（已用两条独立基线与 PC 轨迹证明是 QEMU 限制）；替代判据（通用内核 + ramdisk）✅ 过**——magiskinit 执行链与 11-27 实机验证版逐行一致。
- **能否上真机：建议可以**（仅 `boot_a`、EDL 写入、原厂 `boot.img` 作回滚），前提是 §5.3 的刷前/刷后动作照做。

### 5.2 QEMU 能证明 / 不能证明的边界（诚实声明）

| 能证明 | 不能证明 |
|---|---|
| 内核内容零改动（逐字节） | 设备内核在真机上的启动（QEMU virt 不匹配 bengal） |
| ramdisk 是合法 cpio、可解包、可还原 | init 之后的行为（selinuxfs/bootconfig 在 virt 缺失） |
| magiskinit 会被加载并执行到 First Stage Init | AVB/签名链（QEMU 不验）、真实 fstab 挂载、硬件时序 |
| header 页对齐/偏移/AVB footer/尺寸正确 | 温度、供电、真机 Magisk 挂载（需真机验收） |

### 5.3 刷前/刷后要点（与镜像相关，供决策人核对）

- **写入通道**：本机 fastboot 只读（flash/boot/set-active 均 `unknown command`），**EDL 是唯一写入通道**；loader 须匹配 SM6115/SD662(Bengal)。
- **目标槽**：设备当前活动槽 `_a` ⇒ 刷 **boot_a**。
- **回滚镜像**：`/root/fw/poke7_1105/parts/boot.img`（md5 720a69ad…，本报告已验证其内核/ramdisk/header 全部合法）。
- **与 11-27 已验证镜像的唯一行为差异**：新镜像跑了官方 `patch`，会关闭 dm-verity 与 `/data` 的 forceencrypt 标志（原文件在 `.backup`，可还原）。若不希望改变该行为，去掉 `patch` 重打即可。
- **刷后验收（真机）**：① `sys.boot_completed=1`；② `ro.boot.slot_suffix=_a`；③ 内核日志有 `magiskinit: First Stage Init` 且 `--post-fs-data/--service/--boot-complete` status 0；④ `grep magisk /proc/mounts` 有覆盖挂载、`su` 可用。
- **红线遵守**：本次全程只读文件 + 跑模拟器，未刷机、未写设备分区、未执行 adb reboot。

---

## 6. 复现命令（全部脚本在 `/root/fw/poke7_1105/emu_work/`）

```bash
bash emu_work/setup_env.sh        # magiskboot 部署 + 工具版本
bash emu_work/unpack_verify.sh    # 判据 A + B（unpack / kernel cmp / cpio）
bash emu_work/deep_ramdisk.sh     # ramdisk 深度解析 + 旧版对照
bash emu_work/compare_old.sh      # 与 11-27 实机验证版逐文件对照
bash emu_work/qemu_matrix.sh /root/fw/poke7_out/analysis/vmlinux   # 基线矩阵（已知可引导内核）
bash emu_work/qemu_matrix_new.sh  # 新原厂内核矩阵 + bengal dtb + PC 轨迹
bash emu_work/rd_precheck.sh      # 通用内核 + ramdisk 预检（三组）
python3 emu_work/offset_check.py  # boot header 页对齐/偏移/AVB 回读
python3 emu_work/cmp_seq.py       # 新旧 magiskinit 执行序列逐行比对
```

日志：`emu_work/qemu_logs*/`、`emu_work/precheck/*.log`、`emu_work/deep/`、`emu_work/cmp/`。