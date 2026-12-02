#!/bin/bash
# Poke7 完整硬件信息采集（需要 root）
set -u
OUT=/root/poke7_hwinfo.txt
: > "$OUT"

S() { adb shell "su -c '$1'" 2>&1; }
sec() { echo "" >> "$OUT"; echo "============================================================" >> "$OUT"; echo "## $1" >> "$OUT"; echo "============================================================" >> "$OUT"; }

{
echo "# BOOX Poke7 硬件信息采集"
echo "# 时间: $(date)"
} >> "$OUT"

sec "1. SoC / 平台"
S 'cat /sys/devices/soc0/family; cat /sys/devices/soc0/machine; cat /sys/devices/soc0/soc_id; cat /sys/devices/soc0/platform_version; cat /sys/devices/soc0/platform_subtype; cat /sys/devices/soc0/build_id; cat /sys/devices/soc0/image_crm_version 2>/dev/null' >> "$OUT"
S 'cat /proc/cpuinfo | head -30' >> "$OUT"
S 'cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_available_frequencies 2>/dev/null' >> "$OUT"

sec "2. 内存 / 存储"
S 'cat /proc/meminfo | head -8' >> "$OUT"
S 'cat /proc/partitions' >> "$OUT"
S 'ls -la /dev/block/by-name/ 2>&1' >> "$OUT"

sec "3. DRM / 显示通路"
S 'ls -la /sys/class/drm/ 2>&1' >> "$OUT"
S 'for f in /sys/class/drm/*/status /sys/class/drm/*/modes /sys/class/drm/*/enabled; do echo "--- $f"; cat $f 2>/dev/null | head -5; done' >> "$OUT"
S 'ls -la /dev/dri/ 2>&1' >> "$OUT"
S 'cat /sys/class/graphics/fb0/virtual_size 2>&1; ls /sys/class/graphics/ 2>&1' >> "$OUT"

sec "4. EPDC / 电子墨水面板"
S 'ls -la /sys/class/ 2>&1 | grep -iE "epdc|onyx|eink"' >> "$OUT"
S 'find /sys -maxdepth 3 -iname "*epdc*" 2>/dev/null | head -40' >> "$OUT"
S 'cat /sys/class/graphics/*/name 2>/dev/null' >> "$OUT"

sec "5. 内核日志：显示子系统"
S 'dmesg 2>/dev/null | grep -iE "epdc|dsi|mdss|sde_|panel|drm" | head -60' >> "$OUT"

sec "6. 触摸 / 输入设备"
S 'cat /proc/bus/input/devices' >> "$OUT"

sec "7. 已加载内核模块"
S 'cat /proc/modules' >> "$OUT"

sec "8. WiFi / 蓝牙"
S 'ls -la /sys/class/net/ 2>&1' >> "$OUT"
S 'cat /sys/class/net/wlan0/address 2>/dev/null; cat /sys/class/net/wlan0/device/uevent 2>/dev/null' >> "$OUT"
S 'ls /vendor/firmware/ 2>&1 | head -20' >> "$OUT"

sec "9. 电源 / PMIC / 温度"
S 'ls /sys/class/power_supply/ 2>&1' >> "$OUT"
S 'cat /sys/class/thermal/thermal_zone*/type 2>/dev/null | head -10' >> "$OUT"

sec "10. 传感器"
S 'ls /sys/class/sensors/ 2>&1' >> "$OUT"

sec "11. 关键内核符号（用于抓帧）"
S 'grep -E " (registered_fb|num_registered_fb|drm_atomic_commit|drm_crtc_commit|onyx_epdc.*|fb_notifier_call_chain|fb_register_client)$" /proc/kallsyms' >> "$OUT"

sec "12. 设备树中的显示节点"
S 'cat /proc/device-tree/model 2>/dev/null; echo' >> "$OUT"
S 'ls /proc/device-tree/ 2>/dev/null | head -20' >> "$OUT"

echo "采集完成: $OUT"
wc -l "$OUT"
