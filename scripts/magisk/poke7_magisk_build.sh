#!/bin/bash
# 用官方 Magisk v31.1 流程给 Poke7 boot.img 打补丁（传统手艺）
set -u
LOG=/root/poke7_magisk.log
exec > >(tee -a "$LOG") 2>&1
M=/root/magisk_poke7
APK=/root/s8/magisk_dl/Magisk-v31.1.apk
SRC=/root/fw/poke7_out/parts/boot.img

echo "=============================================="
echo "[$(date +%T)] Poke7 Magisk v31.1 打补丁"
echo "=============================================="

echo "[$(date +%T)] ① 清理并解包 APK 工具"
rm -rf "$M"; mkdir -p "$M"/{arm64,host,work}
unzip -o -j -q "$APK" 'lib/arm64-v8a/*' -d "$M/arm64" 2>/dev/null
unzip -o -j -q "$APK" 'lib/x86_64/*' -d "$M/host" 2>/dev/null
ls -la "$M/arm64" "$M/host"

cd "$M/work"
cp -f "$M/host/libmagiskboot.so"  ./magiskboot
cp -f "$M/arm64/libmagiskinit.so" ./magiskinit
cp -f "$M/arm64/libmagisk.so"     ./magisk
cp -f "$M/arm64/libinit-ld.so"    ./init-ld
cp -f "$M/arm64/libmagiskpolicy.so" ./magiskpolicy
chmod 755 magiskboot magiskinit magisk init-ld magiskpolicy

echo
echo "[$(date +%T)] ② 校验工具可执行"
./magiskboot --help 2>&1 | head -5 || { echo "[!] magiskboot 无法运行"; exit 1; }
file magiskboot magiskinit magisk init-ld 2>/dev/null | cut -d, -f1-2

echo
echo "[$(date +%T)] ③ unpack 原厂 boot.img"
cp -f "$SRC" ./boot.img
./magiskboot unpack boot.img 2>&1 | tail -10
echo "  --- 产物 ---"
ls -la kernel ramdisk.cpio dtb *.img 2>/dev/null

echo
echo "[$(date +%T)] ④ 检查 ramdisk 状态"
./magiskboot cpio ramdisk.cpio test 2>&1
echo "  test 退出码=$? (0=stock)"

echo
echo "[$(date +%T)] ⑤ 压缩 magisk / init-ld"
./magiskboot compress=xz magisk magisk.xz 2>&1 | tail -2
./magiskboot compress=xz init-ld init-ld.xz 2>&1 | tail -2
ls -la magisk.xz init-ld.xz 2>/dev/null

echo
echo "[$(date +%T)] ⑥ 写 config"
cat > config <<EOF
KEEPVERITY=false
KEEPFORCEENCRYPT=false
RECOVERYMODE=false
VENDORBOOT=false
EOF
cat config

echo
echo "[$(date +%T)] ⑦ 打补丁 ramdisk"
./magiskboot cpio ramdisk.cpio \
  "add 0750 init magiskinit" \
  "mkdir 0750 overlay.d" \
  "mkdir 0750 overlay.d/sbin" \
  "add 0644 overlay.d/sbin/magisk.xz magisk.xz" \
  "add 0644 overlay.d/sbin/init-ld.xz init-ld.xz" \
  "patch" \
  "backup ramdisk.cpio.orig" \
  "mkdir 000 .backup" \
  "add 000 .backup/.magisk config" 2>&1 | tail -15
echo "  补丁退出码=$?"

echo
echo "[$(date +%T)] ⑧ 查看补丁后的 ramdisk 内容"
./magiskboot cpio ramdisk.cpio "ls" 2>/dev/null | head -30

echo
echo "[$(date +%T)] ⑨ repack"
./magiskboot repack boot.img 2>&1 | tail -10
ls -la new-boot.img 2>/dev/null

echo
echo "[$(date +%T)] ⑩ 结果"
if [ -f new-boot.img ]; then
  md5sum new-boot.img "$SRC"
  echo "  大小: $(stat -c%s new-boot.img)  原厂: $(stat -c%s "$SRC")"
  cp -f new-boot.img /root/fw/poke7_out/analysis/boot_magisk.img
  echo "  已复制到 /root/fw/poke7_out/analysis/boot_magisk.img"
else
  echo "  [!] repack 失败"
fi
echo "[$(date +%T)] 结束"
