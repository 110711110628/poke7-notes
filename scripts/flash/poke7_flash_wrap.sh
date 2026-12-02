#!/bin/bash
# 刷 initwrap 版 boot 并验证 root 命令通道
set -u
LOG=/root/flash_wrap.log
exec > >(tee -a "$LOG") 2>&1
IMG=/root/fw/poke7_out/analysis/boot_wrap.img

echo "=============================================="
echo "[$(date +%T)] 刷 initwrap 版 boot_b"
echo "=============================================="
echo "[$(date +%T)] 镜像: $(ls -la "$IMG" | awk '{print $5}') B  md5=$(md5sum "$IMG" | cut -d' ' -f1)"
[ -s "$IMG" ] || { echo "[!] 镜像不存在"; exit 1; }

echo
echo "[$(date +%T)] 进 EDL"
adb reboot edl
for i in $(seq 1 60); do lsusb | grep -q '05c6:9008' && break; sleep 1; done
lsusb | grep -q 05c6 || { echo "[!] 未进 EDL，未写入"; exit 1; }
sleep 2

echo
echo "[$(date +%T)] 写入"
timeout 300 edl w boot_b "$IMG" 2>&1 | grep -E 'Writing to|Wrote|100.0%' | tail -3

echo
echo "[$(date +%T)] 复位"
for n in 1 2 3 4 5 6; do lsusb | grep -q '05c6:9008' || break; timeout 60 edl reset 2>&1 | tail -1; sleep 4; done

echo
echo "[$(date +%T)] 等开机（最多 6 分钟）"
for i in $(seq 1 72); do adb devices 2>/dev/null | grep -q 'device$' && { echo "[+] 起来了（${i}×5s）"; break; }; sleep 5; done
adb devices 2>&1 | tail -2

echo
echo "[$(date +%T)] 验证 root 通道"
sleep 20
echo "--- proof.txt ---"
adb shell 'cat /data/media/0/Download/proof.txt 2>&1' 2>&1
echo "--- ROOT_READY.log ---"
adb shell 'cat /data/media/0/Download/ROOT_READY.log 2>&1' 2>&1
echo "--- initwrap.log ---"
adb shell 'cat /data/local/tmp/initwrap.log 2>&1' 2>&1 | head -15

echo
echo "[$(date +%T)] 结束"
