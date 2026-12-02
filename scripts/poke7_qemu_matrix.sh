#!/bin/bash
set -u
W=/root/fw/poke7_out/analysis
K="$W/vmlinux"

try() {
  local tag="$1"; shift
  echo "===== $tag ====="
  timeout 25 qemu-system-aarch64 "$@" \
    -kernel "$K" \
    -append "console=ttyAMA0 earlycon=pl011,0x9000000 loglevel=9 nokaslr" \
    -nographic -no-reboot > "/tmp/m_$tag.txt" 2>&1
  local n=$(wc -l < "/tmp/m_$tag.txt")
  echo "  行数=$n"
  head -6 "/tmp/m_$tag.txt"
  echo
}

echo "### A: 不带 ramdisk，看内核能否自身起步"
try A_noinitrd -machine virt -cpu cortex-a57 -smp 2 -m 2048

echo "### B: cortex-a53 + gicv2"
try B_a53 -machine virt,gic-version=2 -cpu cortex-a53 -smp 1 -m 1024

echo "### C: cpu max"
try C_max -machine virt -cpu max -smp 2 -m 2048

echo "### D: 高内存偏移模式"
try D_highmemoff -machine virt,highmem=off -cpu cortex-a57 -smp 2 -m 1024

echo "### 汇总：哪些配置有输出"
for t in A_noinitrd B_a53 C_max D_highmemoff; do
  n=$(wc -l < "/tmp/m_$t.txt" 2>/dev/null || echo 0)
  echo "  $t -> $n 行"
done
