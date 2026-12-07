# BOOX Poke7 v1105 Magisk boot 镜像 —— 独立第三方审计报告

- 审计时间：2026-12-07 17:30–17:5x (+08:00)
- 审计人：独立审计子代理（**未参考 v1/qemu/payload 的结论先入为主，全部从镜像字节从头验**；完成后才回看他人报告做交叉核对）
- 执行机：lihoulin-server（家服务器，Linux 6.8），全部操作经 Windows 本机 `ssh -o BatchMode=yes home`
- **红线遵守**：只读。未刷机、未接触设备、未修改任何 img。所有中间产物在 `/root/audit_boot/`（副本 + 解包目录），原镜像 mtime/md5 未变。

## 0. 待审对象与身份确认

| 角色 | 路径 | 期望 md5 | 实测 md5 | 大小 | 判定 |
|---|---|---|---|---|---|
| 新原厂（基准/回滚） | `parts/boot.img` | 720a69ad4d605b269cc535b8fb307da5 | 720a69ad4d605b269cc535b8fb307da5 | 100,663,296 | ✅ |
| **待刷（kv）** | `analysis/boot_magisk_v1105_keepverity.img` | cb7785febabe10bb4136440af0d79f1a | cb7785febabe10bb4136440af0d79f1a | 100,663,296 | ✅ |
| 反例 v1（不采用） | `analysis/boot_magisk_v1105.img` | — | 5285ff722b09d0abff44bba0cd397e29 | 100,663,296 | 仅作对照 |
| 历史实机验证成功 | `/root/fw/poke7_out/analysis/boot_magisk.img` | c085b4f6… | c085b4f6098f937f4c4a8bdf8f158950 | 100,663,296 | 仅比"手法" |
| 旧固件原厂（对照） | `/root/fw/poke7_out/parts/boot.img` | — | 4134f9a4ae406185d2a819afbff77db1 | 100,663,296 | 对照 |

命令：
```bash
md5sum parts/boot.img analysis/boot_magisk_v1105_keepverity.img analysis/boot_magisk_v1105.img /root/fw/poke7_out/analysis/boot_magisk.img
```

---

## 1. boot header v2 完整性 — ✅

工具双通道回读（自写 python 解析器 + `magiskboot unpack` 输出）互相印证：

| 字段 | 偏移 | 原厂 | kv | 判定 |
|---|---|---|---|---|
| magic | 0 | `ANDROID!` | `ANDROID!` | ✅ |
| kernel_size | 8 | 15,663,353 | 15,592,312 | 允许不同（见 §2） |
| kernel_addr | 12 | 0x8000 | 0x8000 | ✅ |
| ramdisk_size | 16 | 1,149,637 | 1,194,944 | 允许不同（含 Magisk 内容） |
| ramdisk_addr | 20 | 0x01000000 | 0x01000000 | ✅ |
| second_size/addr | 24/28 | 0 / 0 | 0 / 0 | ✅ |
| tags_addr | 32 | 0x100 | 0x100 | ✅ |
| page_size | 36 | 4096 | 4096 | ✅ |
| header_version | 40 | 2 | 2 | ✅ |
| os_version | 44 | 0x16000182 | 0x16000182 | ✅（magiskboot 解码 11.0.0） |
| os_patch_level | — | 2024-02 | 2024-02 | ✅（编码在 os_version 低 11 位 = 0x182） |
| cmdline[512] | 64 | 见下 | 逐字节同 | ✅ |
| extra_cmdline[1024] | 608 | 全 0 | 全 0 | ✅ |
| recovery_dtbo_size/offset | 1632/1636 | 0 / 0 | 0 / 0 | ✅ |
| header_size | 1644 | 1660 | 1660 | ✅ |
| dtb_size | 1648 | 328,469 | 328,469 | ✅ |
| dtb_addr | 1652 | 0x01F00000 | 0x01F00000 | ✅ |

**页对齐与偏移自洽**（page=4096）：

| 段 | kv 偏移 | 页号 | 尾余量 / 填充 |
|---|---|---|---|
| header | 0 | 0 | [1664,4096) 全 0 ✅ |
| kernel | 4096 | 1 | 压缩段 15,592,312 → 尾 pad [15,596,408,15,597,568) 全 0 ✅ |
| ramdisk | 15,597,568 | 3808 | 1,194,944 → 尾 pad [16,792,512,16,793,600) 全 0 ✅ |
| dtb | 16,793,600 | 4100 | 328,469 → 尾 pad [17,122,069,17,125,376) 全 0 ✅ |
| vbmeta | 17,125,376 | 4181 | 896 B，`AVB0` 魔数 ✅ |

**header 逐字节 diff（原厂 vs kv）只有 3 处改动**，全部是"必然要改"的字段：
```
ranges = [8-10]      # kernel_size 低字节
ranges = [16-18]     # ramdisk_size 低字节
ranges = [576-595]   # id[0..19] = mkbootimg 的 20 字节 SHA1 校验和
共 26 字节不同；其余 4070 字节（含 os_version / cmdline / dtb / header_size）完全一致
```
证据：
```bash
python3 /root/audit_boot/audit_hdr.py parts/boot.img analysis/boot_magisk_v1105_keepverity.img
cd /root/audit_boot/u_kv && ../magiskboot unpack ../scratch/kv.img
# HEADER_VER [2] KERNEL_SZ [15592312] RAMDISK_SZ [1194944] DTB_SZ [328469]
# OS_VERSION [11.0.0] OS_PATCH_LEVEL [2024-02] PAGESIZE [4096] KERNEL_FMT [gzip] RAMDISK_FMT [gzip] VBMETA
```

**结论**：header v2 结构完整、字段自洽，与 unpack/repack 回读一致。✅

---

## 2. 内核零改动 — ✅

两条独立路径都证明内核明文逐字节不变：

```bash
# 路径 A：magiskboot unpack 出的 kernel（magiskboot 已解压）
md5sum u_orig/kernel u_kv/kernel
# cbc135c4524be607be195f9b35048220  u_orig/kernel
# cbc135c4524be607be195f9b35048220  u_kv/kernel
cmp u_orig/kernel u_kv/kernel && echo IDENTICAL     # → CMP_KERNEL: IDENTICAL

# 路径 B：手工按 header 切 kernel 段，独立 gzip 解压
gzip -t /tmp/ksec_kv.gz                             # OK，魔数 1f8b0800 ✅
gzip -dc /tmp/ksec_kv.gz | md5sum
# cbc135c4524be607be195f9b35048220   （== 原厂解压明文）
file u_kv/kernel
# Linux kernel ARM64 boot executable Image, little-endian, 4K pages
```

| 项 | 原厂 | kv | 判定 |
|---|---|---|---|
| gzip 魔数 | `1f8b0800` | `1f8b0800` | ✅ |
| KERNEL_SZ（压缩） | 15,663,353 | 15,592,312 | 允许不同 |
| 解压后大小 | 35,979,776 | 35,979,776 | ✅ |
| **解压后 md5** | **cbc135c4524be607be195f9b35048220** | **cbc135c4524be607be195f9b35048220** | ✅ cmp 零差异 |
| dtb（328,469 B） | bae6e4d4a52ed19f379704fd3e930ff3 | bae6e4d4a52ed19f379704fd3e930ff3 | ✅ |
| dtb FDT 魔数 | `d00dfeed` | `d00dfeed` | ✅ |

KERNEL_SZ 不同的原因已定位：`magiskboot repack` 会用自身 gzip 参数重压缩内核，压缩体积变小 71,041 B，**明文完全不受影响**（重打包往返实验也复现了同一数值）。✅

---

## 3. ramdisk 审计 — ✅

```bash
cd u_kv && cpio -itv --quiet < ramdisk.cpio > ../list_kv.txt     # 23 条目，stderr 0 字节
gzip -t /tmp/kv_ramdisk.gz                                       # OK，魔数 1f8b0800
gzip -dc /tmp/kv_ramdisk.gz | md5sum                             # 36cd54cc7fdf81d7b55b700d1e19a34d (1,697,696 B)
head -c6 /tmp/kv_ramdisk.cpio                                    # 070701 ✅
```

完整条目（23 条）：`.backup/`、`.backup/.magisk`、`.backup/.rmlist`、`.backup/init.xz`、`avb/`×3 pubkey、`debug_ramdisk/`、`dev/`、`fstab.default`、`fstab.emmc`、`init`、`mnt/`、`overlay.d/`、`overlay.d/sbin/`、`overlay.d/sbin/init-ld.xz`、`overlay.d/sbin/magisk.xz`、`proc/`、`sys/`、`system/`、`system/bin/`、`system/bin/e2fsck`。

### 3.1 init 必须是 magiskinit ✅
| 项 | 值 | 判定 |
|---|---|---|
| 大小 | **184,376**（任务要求 184,376） | ✅ |
| md5 | **03d856d6bad84d3ef61ed8a9ae1fe970**（任务给的历史成功值） | ✅ |
| 与 Magisk-v31.1.apk `lib/arm64-v8a/libmagiskinit.so` | 同 md5 **逐字节同一文件** | ✅ |
| 与历史成功镜像 `init` | 同 md5 | ✅ |
| 类型 | ELF 64-bit ARM aarch64, statically linked, stripped | ✅ |

### 3.2 overlay.d/sbin 两个 xz ✅
| 文件 | 大小 | `xz -t` | 解压后 md5 | 与 APK | 与历史成功镜像 |
|---|---|---|---|---|---|
| `overlay.d/sbin/magisk.xz` | 146,424 | ✅ 通过 | 3cc535dcd2d49465ec02c7c6426d6292 | ✅ == `libmagisk.so`（ELF aarch64） | ✅ 逐字节同 |
| `overlay.d/sbin/init-ld.xz` | 1,536 | ✅ 通过 | 3cfcc7632e3fefd1112d7d8bd8f2e904 | ✅ == `libinit-ld.so` | ✅ 逐字节同 |

→ Magisk 三个二进制（magiskinit / magisk / init-ld）**全部是 Magisk v31.1 官方 APK 原件**，无第三方替换。

### 3.3 `.backup/` 结构 ✅
```
.backup/                 d---------  （000，防误读，与历史镜像一致）
.backup/.magisk          ----------  74 B
.backup/.rmlist          ----------  76 B
.backup/init.xz          -rwxr-x---  500,100 B
```
- `.backup/.magisk` 内容：
  ```
  KEEPVERITY=true
  KEEPFORCEENCRYPT=true
  RECOVERYMODE=false
  VENDORBOOT=false
  ```
  → 与历史成功镜像的 `.magisk` **逐字节相同** ✅；且与 kv 名称/意图一致。
- `.backup/.rmlist` 内容：`overlay.d`、`overlay.d/sbin`、`overlay.d/sbin/init-ld.xz`、`overlay.d/sbin/magisk.xz`（4 条，与历史逐字节同）✅
- **`.backup/init.xz` 解压后 == 原厂 init**：
  ```
  .backup/init.xz  500,100 B --xz--> 1,524,336 B  md5 323d9e4f52abbaa0cc96e454e8b5ea13
  parts/boot.img 内 init                   1,524,336 B  md5 323d9e4f52abbaa0cc96e454e8b5ea13
  → cmp: BACKUP_INIT == NEW_STOCK_INIT  (可 100% 还原)
  ```
- **`.backup/` 中确认没有 `fstab.*.xz`** ✅ —— 这正是 KEEPVERITY=true 生效的直接证据（反例 v1 里就有 `fstab.default.xz`/`fstab.emmc.xz`，见 §6）。

### 3.4 其余条目 vs 新原厂逐文件 cmp ✅
`avb/{q,r,s}-gsi.avbpubkey`、`fstab.default`、`fstab.emmc`、`system/bin/e2fsck` **全部 SAME**；目录结构一致；**唯一 DIFFER 的是 `init`（1,524,336 → 184,376 B，Magisk 主动替换）**，且原 init 已安全存入 `.backup/init.xz`。

**结论**：ramdisk 结构完整、可 unpack/可还原，Magisk 组件合法。✅

---

## 4. fstab 一致性（本次最关键） — ✅

```bash
cmp x_orig/fstab.default x_kv/fstab.default && echo identical   # 无输出 = 逐字节一致
cmp x_orig/fstab.emmc    x_kv/fstab.emmc    && echo identical   # 无输出 = 逐字节一致
```

| 文件 | 原厂 md5 | kv md5 | 判定 |
|---|---|---|---|
| `fstab.default`（5,304 B） | 2c06b1b67a5a2e372be11f1c499c5393 | 2c06b1b67a5a2e372be11f1c499c5393 | ✅ 逐字节一致 |
| `fstab.emmc`（5,297 B） | aa2fc3652694b10c669e96067f2e37b5 | aa2fc3652694b10c669e96067f2e37b5 | ✅ 逐字节一致 |

**verity / forceencrypt 标志确实保留**（未被关掉）：
```
fstab.default:38  system   ... wait,slotselect,avb=vbmeta_system,logical,first_stage_mount,avb_keys=/avb/q-gsi.avbpubkey:/avb/r-gsi.avbpubkey:/avb/s-gsi.avbpubkey
fstab.default:39  system_ext ... avb=vbmeta_system
fstab.default:41  product  ... avb=vbmeta_system
fstab.default:43  vendor   ... avb
fstab.default:45  /data ... fileencryption=aes-256-xts:aes-256-cts:v2+inlinecrypt_optimized+wrappedkey_v0,
                           metadata_encryption=aes-256-xts:wrappedkey_v0,keydirectory=/metadata/vold/metadata_encryption
（fstab.emmc 同构，userdata 为 emmc_optimized 变体）
```
- `avb=` 出现 4 处（含 3 处 `avb=vbmeta_system`）+ `avb_keys=` 三把 GSI 公钥 → dm-verity/AVB 挂载标志未移除 ✅
- `fileencryption=aes-256-xts:…wrappedkey_v0` 与 `metadata_encryption=` 完整保留 → 强制加密未关 ✅
- 交叉证据：`.backup/.magisk` 里 `KEEPVERITY=true` / `KEEPFORCEENCRYPT=true`，且 `.backup/` 无任何 fstab 备份 → **KEEPVERITY 确实生效**（不是"报 true 但偷偷改了 fstab"）✅

对比反例 v1（证明这条检查不是空转）：v1 的 `fstab.default`/`fstab.emmc` 与原厂 **DIFFERS**，`grep -c 'avb='` = **0**，`.backup/` 多了 `fstab.default.xz`/`fstab.emmc.xz`，`.magisk` 为 `KEEPVERITY=false / KEEPFORCEENCRYPT=false`。→ 检查逻辑有效，kv 与之截然不同。

---

## 5. 重打包一致性 & AVB footer — ✅（附一条说明性 ⚠️）

### 5.1 确定性重打包（最强证据）
把 kv 的 unpack 产物重新 `magiskboot repack`：

```bash
cd rt1 && ../magiskboot repack ../scratch/kv.img /root/audit_boot/repack1.img
cmp -l repack1.img scratch/kv.img | wc -l     # → 0
md5sum repack1.img scratch/kv.img
# cb7785febabe10bb4136440af0d79f1a  repack1.img
# cb7785febabe10bb4136440af0d79f1a  scratch/kv.img
```
→ **repack 产物与待刷镜像逐字节完全相同（0 字节差异）**。说明 kv 就是一次标准 magiskboot repack 的确定性输出，**没有手改字节**，且重打包可 100% 复现。

二次往返（repack1 再 unpack）：
```
ROUNDTRIP ramdisk.cpio IDENTICAL
ROUNDTRIP kernel plaintext IDENTICAL
ROUNDTRIP dtb IDENTICAL
```
header 回读字段（KERNEL_SZ/RAMDISK_SZ/DTB_SZ/OS_VERSION/PAGESIZE/CHECKSUM）与首轮完全一致 ✅

### 5.2 AVB footer（大端解码，逐字段自洽）
| 字段 | 原厂 | kv | 判定 |
|---|---|---|---|
| footer 位置 | 100,663,232（= 文件尾 −64） | 同 | ✅ |
| magic | `AVBf` | `AVBf` | ✅ |
| version | 1.0 | 1.0 | ✅ |
| original_image_size | 17,154,048 | 17,125,376 | 各自自洽 |
| vbmeta_offset | 17,154,048 | 17,125,376 | == 页对齐的 dtb 结尾 ✅ |
| vbmeta_size | 896 | 896 | ✅ |
| reserved[28] | 全 0 | 全 0 | ✅ |
| vbmeta 处魔数 | `AVB0` | `AVB0` | ✅ |
| 末尾 padding（vbmeta 之后到 footer 前，83,536,960 B） | 全 0 | 全 0 | ✅ |

```
footer vbmeta_offset == aligned dtb end : True
pad after vbmeta [17126272,100663232) zero = True (83,536,960 bytes)
```

### 5.3 ⚠️ 说明：镜像内嵌 vbmeta 的 hash 已是"过期"值（**与原厂/历史镜像行为一致，非本次新增缺陷**）
解出内嵌 vbmeta（896 B）解析其 Hash descriptor：
- 原厂 `parts/boot.img`：`partition=boot, image_size=17154048, alg=sha256`，**stored digest == 对自身内容重算的 digest（MATCH=True）** → 原厂镜像是完好的、自洽的 AVB 签名件。
- kv：vbmeta 内容与**原厂 vbmeta 逐字节相同**（md5 01bd38b95b8783ed5b12585325ed2c03），所以其 digest 仍是原厂内容的 hash → **对改过的 kv 内容 MATCH=False**。
- 历史实机验证成功的 hist：同样是 `stored digest` 来自旧原厂（其内嵌 vbmeta md5 11307d18… == 旧固件 `parts/vbmeta.img` 里 boot descriptor 的 digest），对改过的 hist 内容也是 MATCH=False。

主 `vbmeta.img` 侧同样如此，且固件策略**新旧完全一致**（不是本次固件变严）：
| 项 | 新固件 v1105 | 旧固件 poke7_out |
|---|---|---|
| vbmeta.img md5 | 4c8a156337c3da49c8c12b54518159e4 | 1f1c4c712db912d804adf5bb3c4d6176 |
| flags | **0**（bit0 disable_verity=0, bit1 disable_verification=0） | **0** |
| boot hash descriptor | `image_size=17154048, sha256` | `image_size=17129472, sha256` |
| digest 对应原厂 boot | ✅ MATCH=True（原厂 boot 完全符合 vbmeta 期望） | ✅ MATCH=True |

结论：**任何 Magisk 补丁都必然打破 boot 的 AVB hash**（这是 Magisk 的固有代价，不是本镜像的缺陷）；而 11-27 用同样手法刷入并实机 Magisk 生效，已实证本机**不强制 boot AVB**（解锁状态下跳过）。故此项**不构成新增风险**，但必须如实记录：**镜像内嵌 vbmeta 不可用于"验签通过"的声称**。

---

## 6. 与历史成功镜像的"补丁手法"差异 — ✅ 只有预期差异

> 前提确认：**新旧固件的原厂 ramdisk 本来就是同一份**，所以"kv ramdisk 与 hist ramdisk 逐字节相同"是必然结果，不是抄错固件：
> ```
> 旧原厂 ramdisk 明文 md5 = 2aaa50b2a47d120c5a7f39a03c634340
> 新原厂 ramdisk 明文 md5 = 2aaa50b2a47d120c5a7f39a03c634340   ← 完全相同
> 旧原厂 kernel 明文 md5  = 67996401e60e3b2b5a6a074f4884484f
> 新原厂 kernel 明文 md5  = cbc135c4524be607be195f9b35048220   ← 固件版本升级（预期不同）
> ```

逐文件对比 kv vs hist（全部解包后 cmp）：

| 文件 | kv | hist | 判定 |
|---|---|---|---|
| `ramdisk.cpio` 整体 | 36cd54cc… | 36cd54cc… | ✅ **逐字节相同** |
| `init`（magiskinit） | 03d856d6… | 03d856d6… | ✅ 同 |
| `overlay.d/sbin/magisk.xz` | 146,424 B | 146,424 B | ✅ 同 |
| `overlay.d/sbin/init-ld.xz` | 1,536 B | 1,536 B | ✅ 同 |
| `.backup/init.xz` | 500,100 B | 500,100 B | ✅ 同 |
| `.backup/.magisk`（true/true） | 74 B | 74 B | ✅ 同 |
| `.backup/.rmlist` | 76 B | 76 B | ✅ 同 |
| `fstab.default`/`fstab.emmc` | 未改 | 未改 | ✅ 同 |
| `avb/*.avbpubkey`、`system/bin/e2fsck` | SAME | SAME | ✅ |

**差异清单（应全部是"固件版本不同"导致）**：

| 项 | kv（v1105） | hist（旧固件） | 归因 | 判定 |
|---|---|---|---|---|
| kernel 明文 | cbc135c4… | 67996401… | 固件版本不同 | ✅ 预期 |
| dtb | bae6e4d4… | 9efecde0… | 固件版本不同 | ✅ 预期 |
| 内嵌 vbmeta | 01bd38b9…（新原厂） | 11307d18…（旧原厂） | 随原厂件走 | ✅ 预期 |
| header kernel_size / ramdisk_size / id | 15,592,312 / 1,194,944 / 1ed5c23e… | 15,570,613 / 1,194,944 / 320c0e62… | 内核大小+校验和 | ✅ 预期 |
| header 其余字段（含 os_version/cmdline/页参数） | 完全一致 | 完全一致 | — | ✅ 同构 |
| **非预期差异** | **无** | | | ✅ |

**结论**：补丁手法与 11-27 实机验证成功的镜像**完全同构**——同一份 ramdisk 内容、同一套 Magisk v31.1 二进制、同样的 `KEEPVERITY/KEEPFORCEENCRYPT=true` 配置、同样"内嵌 vbmeta 原样沿用"的策略。**唯一的实质变化是内核/DTB 随固件升级**。未发现任何非预期差异。✅

---

## 7. 可回滚性 — ✅

`parts/boot.img` 经独立验证是**合法且完好的原厂 boot**（不只是"有个文件"）：

| 检查 | 结果 |
|---|---|
| md5 | 720a69ad4d605b269cc535b8fb307da5（与固件 manifest 一致）✅ |
| 大小 | 100,663,296 B = 96 MiB = boot 分区大小 ✅ |
| header v2 | magic/页/偏移/DTB 全自洽 ✅ |
| kernel | gzip `1f8b0800`，`gzip -t` OK，解压 35,979,776 B ✅ |
| ramdisk | gzip，解出 cpio `070701` 2,388,480 B，15 条目 ✅ |
| 内嵌 vbmeta | 自洽：hash digest MATCH=True ✅ |
| **与主 `vbmeta.img` 的 boot descriptor** | `sha256(salt + boot[0:17154048]) == 6bccdb9a…` **MATCH=True** ✅ |

最后一行是关键：**新固件的 `vbmeta.img` 里对 boot 分区的哈希，正好就是对 `parts/boot.img` 前 17,154,048 字节算出来的值**。这意味着：
- `parts/boot.img` 是**未经任何改动的原厂件**（否则不可能与 vbmeta 的期望值对上）；
- 用 EDL 把它写回 `boot_a`，是**字节级完全还原**，并且还原后连 AVB 一致性都一并恢复（内嵌 vbmeta + 主 vbmeta 的 boot hash 都重新成立）。

回滚操作（供主智能体执行，本审计未执行）：
```
EDL → 写 boot_a ← parts/boot.img (md5 720a69ad4d605b269cc535b8fb307da5, 100663296 B)
可选复核：EDL 读回 boot_a，md5 应 == 720a69ad4d605b269cc535b8fb307da5
```

⚠️ 提醒（非镜像问题）：由于 kv 的 kernel/DTB 来自**新固件 v1105**，若只刷 boot_a 而 system/vendor 等仍是旧固件，属于跨版本混刷；rollback 也一样是"回到旧 boot"。是否混刷属于刷机策略，不在本审计的镜像正确性范围内，但请主智能体确认固件版本配套。

---

## 8. 对 qemu / payload 两个 agent 结论的核对

### payload agent（`REPORT_payload.md`）—— 基本可信，抽样全部复现
| 其声称 | 我的独立复核 | 判定 |
|---|---|---|
| `parts/boot.img` md5 720a69ad…，96 MiB | ✅ 一致 | 正确 |
| kernel gzip 15,663,353 → 明文 35,979,776（cbc135c4…） | ✅ 一致 | 正确 |
| ramdisk 1,149,637 → cpio 2,388,480 | ✅ 一致 | 正确 |
| dtb 328,469 B，`d00dfeed` | ✅ 一致 | 正确 |
| "repack 会重新 gzip 内核（15,663,353 → 15,592,312），明文不变" | ✅ 一致 | 正确 |
| v1 的 `.backup` 含 `{init,fstab.default,fstab.emmc}.xz` | ✅ 一致 | 正确 |
| kv：fstab 逐字节一致、无 fstab 备份、patch 标志 true/true | ✅ 一致（日志 + 镜像双向确认） | 正确 |
| 12 分区 manifest md5 | 抽验 boot/vbmeta，✅ 一致 | 正确 |

未发现该 agent 有错误结论。**唯一可改进**：其 §4 自检虽写了 "ALL_PASS"，但**没有校验镜像内嵌 vbmeta 的 hash**（这是"AVB 是否真的一致"的唯一硬指标）。我补做了，结论见 §5.3。

### qemu agent（`QEMU_VERIFY.md`）—— 数字可信、诚实声明到位，但有 3 处需修正/限定

1. **⚠️ 该报告审的对象是 v1（md5 5285ff72…），不是本次待刷的 kv（cb7785fe…）。**
   其 §2.2/§2.3/§2.4 的条目数（25 条）、`.backup` 含 fstab、`KEEPVERITY=false` 都只适用于 v1。kv 是 23 条、`.backup` 无 fstab、`KEEPVERITY=true`。**引用该报告时必须换成 kv 的数字，否则会得出"待刷镜像会关 verity"的错误印象。**

2. **⚠️ §2.4 表里 `magisk.xz`/`init-ld.xz`/`.backup/init.xz`/`.rmlist` 那组 md5（1ae23f95…/ae51d625…/a81ebcb0…/9517ce1e…）与我的数字不同——不是错误，是口径不同**：它们算的是 **.xz 容器**的 md5，我算的是**解压后载荷**的 md5（我另外用 `cmp` 直接比了 .xz 文件本身：kv 与 hist **逐字节相同**）。结论（与实机验证镜像一致）**是对的**，但引用时别混用两套 md5。

3. **❌ §5.3 建议"若不希望改变该行为，去掉 `patch` 重打即可"——这个修法不对。**
   正确修法是**保留 `patch` 但设 `KEEPVERITY=true / KEEPFORCEENCRYPT=true`**（payload agent 的 `12_magisk_keepverity.sh` 就是这么做的）。去掉 `patch` 会跳过 fstab 处理，但 `.backup/.magisk` 与 `backup` 步骤的组合会与官方 `boot_patch.sh` 流程不一致，风险更高。kv 的做法（保留 patch + flag=true）才是对的，而且我验证了它的产物 ramdisk 与 11-27 实机验证镜像**逐字节相同**。

4. **可补充（非错误）**：§4 的 "AVB footer 存在 ✅" 容易被读成"AVB 校验通过"。实际 footer/结构合法，但**内嵌 vbmeta 的 hash 对补丁后内容不成立**（原厂镜像成立）。它自己在 §5.2 "不能证明" 栏列了 AVB/签名链，算是诚实，但正文表述建议加一句限定。

---

## 9. 独立结论

### 逐项汇总

| # | 审计项 | 结论 |
|---|---|---|
| 1 | boot header v2 完整性 | ✅ |
| 2 | 内核零改动（解压后逐字节） | ✅ |
| 3 | ramdisk 审计（init/overlay.d/.backup） | ✅ |
| 4 | fstab 一致性 / verity 未关（最关键） | ✅ |
| 5 | 重打包一致性 / AVB footer | ✅（附 §5.3 vbmeta-hash 过期说明） |
| 6 | 与历史成功镜像手法对比 | ✅ 无非预期差异 |
| 7 | 可回滚性（原厂 boot 合法性） | ✅ |

### 结论：**可刷**

理由（按证据强度排序）：
1. **内核零改动已被两条独立路径逐字节证明**：kv 的内核明文与 v1105 原厂内核 `cmp` 零差异，DTB 相同。刷它 ≠ 换内核，风险等同于刷原厂 boot 的内核部分。
2. **kv 与 11-27 EDL 实机验证成功的镜像在补丁手法上完全同构**：ramdisk.cpio 逐字节相同、magiskinit/magisk/init-ld 三个二进制与官方 APK v31.1 逐字节相同、`.backup` 三个文件逐字节相同、`.magisk` 配置 true/true 相同。唯一变化是随固件升级的内核/DTB。
3. **本次最关键的 KEEPVERITY 修法正确且可验证**：fstab.default/fstab.emmc 与原厂**逐字节一致**，`avb=`/`avb_keys=`/`fileencryption=`/`metadata_encryption=` 全部保留，`.backup/` 无 fstab 备份 —— 三条独立证据互相印证"KEEPVERITY 真的生效了"，而不是只写在 config 里。
4. **可 100% 确定性复现 + 可字节级回滚**：`magiskboot repack` 重跑产物与待刷镜像 **0 字节差异**；`parts/boot.img` 是 AVB 自洽的原厂件（连主 vbmeta 的 boot hash 都对得上），EDL 写回即字节级还原。
5. 退一步说，即使 boot 起不来也**不会变砖**：boot 分区 96 MiB 可写回原厂件，且本机已有 EDL 通道。

### 必须随结论一并告知的风险/边界（诚实声明）
1. **镜像内嵌 vbmeta 的 hash 已过期**（任何 Magisk 补丁必然如此）。这不是 kv 的缺陷：11-27 同手法镜像实测可启动，说明本机解锁状态下不强制 boot AVB；新固件 `vbmeta.img` 的策略（flags=0 + boot hash descriptor）与旧固件**完全一致**，未变严。但**不要用"AVB 验签通过"来声称安全性**。
2. **本审计只证到"镜像内容正确 + 与实机验证过的手法同构"**。新固件内核本身能否在本机启动，属于固件层面的问题（原厂内核原样未动，风险由固件决定，不由 Magisk 补丁引入）。真机最终验收（`sys.boot_completed=1`、`magiskinit: First Stage Init`、`su` 可用）仍需刷后确认。
3. **跨版本混刷提醒**：kv 的 kernel/DTB 来自 v1105。若只刷 boot_a 而其余分区仍是旧固件，请确认这是预期的升级路径。
4. qemu agent 报告是**针对 v1** 的，引用时务必换用 kv 的数字（详见 §8）。

---

## 10. 复现材料

所有脚本与中间产物（只读审计，未改原镜像）：
```
/root/audit_boot/
├── audit_hdr.py            # header v2 + AVB footer 解析
├── audit_unpack.sh         # 复制镜像到 scratch 并 unpack 四份
├── audit_cmp.sh            # kernel/dtb/cpio 对比 + cpio 列表 + footer hexdump
├── audit_ramdisk1.sh       # init/.backup/init.xz/fstab 逐字节校验
├── audit_ramdisk2.sh       # overlay.d/backup/tree diff/header diff/vbmeta 提取
├── audit_avb.sh            # APK 载荷比对 + vbmeta 解析(含修正)
├── audit_final.sh          # vbmeta hash、kernel gzip、repack 往返、padding
├── audit_final2.sh         # padding 完整版、v1 反例对照、kv-vs-hist、旧固件对照
├── audit_final3.sh         # 新旧原厂 ramdisk 同一性、ramdisk 段完整性
├── audit_vbmeta.sh         # vbmeta.img / vbmeta_system.img 策略解析
├── audit_vbcheck.sh        # 主 vbmeta 的 boot hash vs 原厂 boot
├── scratch/{orig,kv,v1,hist}.img   # 副本（原镜像未动）
├── u_{orig,kv,v1,hist}/            # magiskboot unpack 结果
├── x_{orig,kv,v1,hist}/            # cpio 解树
├── vbmeta_{orig,kv,v1,hist}.bin    # 提取出的内嵌 vbmeta
└── repack1.img                     # 确定性重打包产物（与 kv.img 0 字节差异）
```