#!/bin/bash
# 用 QEMU + Poke7 内核验证 ramdisk(cpio) 能否被内核正常解包
set -u
LOG=/root/qemu_rd_test.log
exec > >(tee -a "$LOG") 2>&1
W=/root/fw/poke7_out/analysis

echo "=============================================="
echo "[$(date +%T)] QEMU 验证 ramdisk 可解包性"
echo "=============================================="

echo "[$(date +%T)] ① 安装 qemu-system-aarch64"
if ! command -v qemu-system-aarch64 >/dev/null 2>&1; then
  apt-get install -y qemu-system-arm >/dev/null 2>&1
fi
if command -v qemu-system-aarch64 >/dev/null 2>&1; then
  echo "  OK: $(qemu-system-aarch64 --version | head -1)"
else
  echo "  [!] 安装失败，无法继续"
  exit 1
fi

echo
echo "[$(date +%T)] ② 准备对照组(原厂 ramdisk)与实验组(补丁 ramdisk)"
cp "$W/boot/ramdisk.bin" /tmp/rd_orig.gz
cp "$W/rd/new_ramdisk.gz" /tmp/rd_new.gz
ls -la /tmp/rd_orig.gz /tmp/rd_new.gz
echo "  --- cpio 格式检查 ---"
for f in /tmp/rd_orig.gz /tmp/rd_new.gz; do
  echo "  $f:"
  gzip -dc "$f" | head -c 6 | xxd | head -1
  echo "    trailer: $(gzip -dc "$f" | tail -c 512 | grep -ac 'TRAILER!!!' || echo ?)"
done

run_boot() {
  local rd="$1" tag="$2"
  echo
  echo "[$(date +%T)] ③ 启动 QEMU (ramdisk=$tag)"
  timeout 60 qemu-system-aarch64 \
    -machine virt -cpu cortex-a57 -smp 2 -m 2048 \
    -kernel "$W/vmlinux" \
    -initrd "$rd" \
    -append "console=ttyAMA0 rdinit=/init loglevel=8" \
    -nographic -no-reboot 2>&1 | head -120 > "/tmp/qemu_$tag.txt"
  echo "  --- $tag 输出关键行 ---"
  grep -iE 'initramfs|Unpacking|Failed|Kernel panic|Booting Linux|No working init|populate' "/tmp/qemu_$tag.txt" | head -15
  echo "  --- 输出总行数: $(wc -l < /tmp/qemu_$tag.txt) ---"
}

run_boot /tmp/rd_orig.gz orig
run_boot /tmp/rd_new.gz  new

echo
echo "[$(date +%T)] === 对比结论 ==="
echo "--- 原厂 ---"
grep -iE 'initramfs|Unpacking|panic|No working init' /tmp/qemu_orig.txt 2>/dev/null | head -8
echo "--- 补丁 ---"
grep -iE 'initramfs|Unpacking|panic|No working init' /tmp/qemu_new.txt 2>/dev/null | head -8
echo "[$(date +%T)] 结束"
