# 刷机方法

> 覆盖：EDL 备份与刷写、boot 分区刷入、Magisk 打包、内核补丁镜像的构造与刷入、回滚。
> 每步都给出**成功判据**，刷完能立刻知道有没有生效。

⚠️ 动手前先读 [§0 红线](#0-红线)。

---

## 0. 红线

```
① 只碰 boot / persist（必要时 qcn）
   绝对不碰：modemst1、modemst2、fsc、fsg —— 掉了就丢 IMEI / 基带校准，恢复极难
② EDL 过程断线 = 高危。插稳数据线、别省供电、别中途拔
③ /data 不受影响，正常流程不清数据
④ 改机前必须完成全盘备份，否则没有回头路
⑤ 刷入前必须确认「还能进 EDL」——刷砖后没有 adb 就只能拆机短接
```

---

## 1. 环境准备

```bash
# EDL 工具（Python 版）+ 虚拟环境
/root/poke7/venv/bin/python /root/poke7/edl/edl.py
alias edl="/root/poke7/venv/bin/python /root/poke7/edl/edl.py"

# fastboot / adb（标准 platform-tools）
fastboot --version && adb devices
```

### 选对 firehose loader

SoC 不同，loader 不同。**先确认 SoC**：

```bash
adb shell getprop ro.soc.model
adb shell getprop ro.board.platform
```

| SoC | loader 路径 |
|---|---|
| SM6115 / SD662 (Bengal) | `edl/Loaders/qualcomm/factory/sdm662/` |
| QCS2290 (Agatti) | `edl/Loaders/qualcomm/model_generic/qcm2290/` |
| QCM6125 | `edl/Loaders/qualcomm/model_generic/QCM6125/` |
| SM7225 (SD750G) | `tools/palma2pro.bin` |
| 通用备份 | `tools/poke6.bin` |

Poke5 实录：`TARGET_BOARD_PLATFORM=bengal` / `BOARD_NAME=qcs2290` → **Poke7 首选
`model_generic/qcm2290`，sdm662 次选**。

---

## 2. 进 EDL 与全盘备份

```bash
adb reboot edl
lsusb | grep -i 05c6            # 出现 05c6:9008 即 9008 模式

edl printgpt                   # 自动匹配 loader
# 匹配失败就手动指定：
edl --loader=/root/poke7/tools/palma2pro.bin printgpt
```

### 备份（改机前必做）

```bash
mkdir -p /root/poke7/backup
edl rl /root/poke7/backup/ --skip=userdata    # 约 9 GB / 15 分钟
```

备份目录里至少要有 `persist.img`（后续单分区还原要用）。

---

## 3. 分区级读改（示例：改永久 WiFi MAC）

```bash
edl r persist /root/poke7/persist.img

mkdir /mnt/pe && mount -o loop /root/poke7/persist.img /mnt/pe
cat /mnt/pe/wlan_mac.bin
# 格式：Intf0MacAddress=XXXXXXXXXXXX （12 位 hex），末行 END
vi /mnt/pe/wlan_mac.bin            # 改成目标 MAC
umount /mnt/pe
```

没有 loop 挂载权限时用 debugfs：

```bash
debugfs -R "dump /wlan_mac.bin /tmp/wm.bin" persist.img
vi /tmp/wm.bin
debugfs -w -R "rm /wlan_mac.bin"        persist.img
debugfs -w -R "write /tmp/wm.bin /wlan_mac.bin" persist.img
```

写回并重启：

```bash
edl w persist /root/poke7/persist.img
edl reset
# 验证：设置 → 关于 → WLAN MAC
```

MAC 不生效时走 QCN 路线（MAC 存在 modem NV 里）：

```bash
edl qcn /root/poke7/qcn.bin read
# 在 hex 里搜原 MAC（12 字节，正序/反序各试一次），改后：
edl qcn /root/poke7/qcn_new.bin write
```

---

## 4. 构造可刷入的 boot 镜像

### 4.1 拿到原厂 boot.img

从解密产物里取（见 [BOOX_UNLOCK_PLAN.md](BOOX_UNLOCK_PLAN.md)）：

```
/root/fw/poke7_out/parts/boot.img         ← 原厂
/root/fw/poke7_out/analysis/boot_magisk.img ← 已打过 Magisk 的版本
```

### 4.2 Magisk 打包（拿到 root）

Magisk v31.1 官方流程：

```bash
# 从 APK 里取出各平台库
unzip -o -j Magisk-v31.1.apk 'lib/arm64-v8a/*' -d $M/arm64
unzip -o -j Magisk-v31.1.apk 'lib/x86_64/*'  -d $M/host
cp $M/host/libmagiskboot.so  $M/work/magiskboot
cp $M/arm64/libmagiskinit.so $M/work/magiskinit
cp $M/arm64/libmagisk.so     $M/work/magisk
cp $M/arm64/libinit-ld.so    $M/work/init-ld
cp $M/arm64/libmagiskpolicy.so $M/work/magiskpolicy

cd $M/work
./magiskboot unpack boot.img            # → kernel / ramdisk.cpio / dtb / *.img
./magiskboot cpio ramdisk.cpio test     # 退出码 0 = stock

# 压 magisk / init-ld
./magiskboot compress=xz magisk  magisk.xz
./magiskboot compress=xz init-ld init-ld.xz

# config
cat > config <<EOF
KEEPVERITY=false
KEEPFORCEENCRYPT=false
RECOVERYMODE=false
VENDORBOOT=false
EOF

./magiskboot repack boot.img
```

### 4.3 加内核符号表补丁（可选，做模块才需要）

**关键：以已经打好 Magisk 的 boot 为底**，否则会丢 root。

```bash
# 1) 先在原厂 Image 上打符号表补丁
python3 tools/ksympatch.py patch --elf analysis/vmlinux.elf --plan plan.json --out-dir OUT
#   → OUT/Image_patched（注意：patch 直接输出的 Image 丢了 LOAD 段之间的 1.9 MB 空隙，
#     要用 OUT/Image_full_patched，它是以原厂完整 Image 为底把补丁字节套回去的版本）

# 2) 以 Magisk 版 boot 为底，替换 kernel
cp analysis/boot_magisk.img work/boot.img
cd work && ./magiskboot unpack boot.img
cp OUT/Image_full_patched kernel        # 替换内核
./magiskboot repack boot.img            # → boot_ksympatch_magisk.img
```

产物清单：

```
OUT/boot_ksympatch_magisk.img   100,663,296 B   ★ 可 EDL 刷入（含 root）
OUT/Image_full_patched           34,800,128 B   完整补丁 Image
OUT/vmlinux_patched.elf          40,239,850 B   ELF 视图
OUT/Module.symvers.add             5 行          模块编译用
OUT/diff_report.txt / verify_report.txt
```

### 4.4 追加 force_debuggable（尝试过，未成功）

在 ramdisk 树里加 `force_debuggable` 文件 + `ro.debuggable=1`：

```bash
echo 'ro.debuggable=1'  >> tree/prop.default
echo 'ro.force.debuggable=1' >> tree/prop.default
: > tree/force_debuggable && chmod 0644 tree/force_debuggable
```

实测：刷入后 `adb root` 仍返回 `adbd cannot run as root in production builds`
（`ro.debuggable=0` / `ro.secure=1` / `ro.adb.secure=1`）——**这条路没走通**，
root 请走 Magisk。记录在此以免重复尝试。

---

## 5. 刷入

### 5.1 fastboot（boot 分区，推荐）

```bash
adb reboot bootloader
lsusb | grep -q '18d1:d00d'      # 等 bootloader 模式
fastboot devices

fastboot flash boot_b OUT/boot_ksympatch_magisk.img   # 刷当前活动槽
fastboot reboot
```

脚本：`scripts/poke7_flash.sh`（含前置校验、槽位读取、刷后自动验证）。

### 5.2 EDL

```bash
adb reboot edl
lsusb | grep -q '05c6:9008'      # 等 9008
edl w boot_b OUT/boot_ksympatch_magisk.img
edl reset                          # 复位可能需要重试几次
```

脚本：`scripts/poke7_flash_wrap.sh`（initwrap 版本）、`scripts/poke7_edl_flash.sh`。

---

## 6. 刷后验证（立即做）

```bash
# ① adb 回来没有
adb devices -l

# ② 槽位与启动属性
adb shell 'getprop ro.boot.slot_suffix; getprop sys.boot_completed'

# ③ root 通道（Magisk 版才为是）
adb shell id
adb shell 'ls /data/data >/dev/null 2>&1 && echo "可读 /data/data" || echo "无权限"'

# ④ Magisk 是否真的在跑（看内核挂载痕迹）
adb shell 'grep magisk /proc/mounts'
# 期望看到 magisk 覆盖挂载，例如：
#   magisk /product/bin tmpfs
#   magisk /debug_ramdisk tmpfs
```

**实测记录**：Magisk 版 boot 刷入后设备正常引导、adb 约 25 秒恢复，
`/proc/mounts` 里能看到 `magisk` 覆盖挂载 → Magisk 路径**已验证可用**。
ksymtab 补丁版镜像在记录时**尚未刷入真机**（设备离线），见
[KSYM_PATCH_RESULT.md](KSYM_PATCH_RESULT.md) §8。

---

## 7. 回滚

```bash
# ① 分区级
edl w boot_b /root/fw/poke7_out/analysis/boot_magisk.img   # 已验证可引导
# ② 整库
edl wl /root/poke7/backup/
```

镜像级回滚：ksymtab 补丁只改 ≤96 字节，把这些偏移按 `diff_report.txt` 写回原值即完全还原。

---

## 8. 状态一览

| 镜像 | 大小 | 状态 |
|---|---|---|
| `parts/boot.img` | 原厂 | 基线，回滚用 |
| `analysis/boot_magisk.img` | 原厂尺寸 | ✅ 已验证可引导（设备当前跑的就是它） |
| `analysis/boot_patched.img` | 原厂尺寸 | ⚠️ force_debuggable 版，实测未取得 adb root |
| `OUT/boot_ksympatch_magisk.img` | 100,663,296 B | ⚠️ 结构校验全过，**真机引导未验证** |