#!/bin/bash
# 刷入 force_debuggable 补丁 boot（当前槽 B），然后验证 root
set -u
LOG=/root/flash_boot.log
exec > >(tee -a "$LOG") 2>&1
IMG=/root/fw/poke7_out/analysis/boot_patched.img
STOCK=/root/fw/poke7_out/parts/boot.img

echo "=============================================="
echo "[$(date +%T)] 刷入补丁 boot"
echo "=============================================="

echo "[$(date +%T)] ① 前置校验"
ls -la "$IMG" "$STOCK"
echo "  补丁 md5: $(md5sum "$IMG" | cut -d' ' -f1)"
echo "  原厂 md5: $(md5sum "$STOCK" | cut -d' ' -f1)"
[ -s "$IMG" ] || { echo "  [!] 镜像不存在"; exit 1; }
[ "$(stat -c%s "$IMG")" -eq 100663296 ] || { echo "  [!] 镜像大小异常"; exit 1; }

echo
echo "[$(date +%T)] ② 当前槽"
adb devices | tail -2
adb shell 'getprop ro.boot.slot_suffix' 2>&1

echo
echo "[$(date +%T)] ③ 进 bootloader"
adb reboot bootloader
for i in $(seq 1 30); do lsusb | grep -q '18d1:d00d' && break; sleep 1; done
sleep 2
timeout 5 fastboot devices

echo
echo "[$(date +%T)] ④ 刷 boot_b（当前活动槽）"
timeout 300 fastboot flash boot_b "$IMG" 2>&1 | tail -6

echo
echo "[$(date +%T)] ⑤ 重启"
timeout 10 fastboot reboot 2>&1 | tail -1

echo
echo "[$(date +%T)] ⑥ 等系统启动（最多 5 分钟）"
for i in $(seq 1 60); do
  if adb devices 2>/dev/null | grep -q 'device$'; then
    echo "[+] adb 已恢复（${i} 次探测）"
    break
  fi
  sleep 5
done
lsusb | grep -E '18d1|05c6'
adb devices -l 2>&1

echo
echo "[$(date +%T)] ⑦ 验证 root 相关属性"
adb shell 'getprop ro.debuggable; getprop ro.secure; getprop ro.adb.secure; getprop ro.boot.slot_suffix; getprop sys.boot_completed' 2>&1

echo
echo "[$(date +%T)] ⑧ 尝试 adb root"
adb root 2>&1
sleep 4
adb devices 2>&1 | tail -2
echo "  --- id ---"
adb shell id 2>&1
echo "  --- 能否 ls /data ---"
adb shell 'ls /data/data >/dev/null 2>&1 && echo "可以读 /data/data (root!)" || echo "仍无权限"' 2>&1

echo
echo "[$(date +%T)] 结束"
