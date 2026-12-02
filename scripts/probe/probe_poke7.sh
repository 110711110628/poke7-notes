#!/system/bin/sh
# BOOX 双机链路 —— Poke7 探测脚本（root 必须）
# 用法：adb push probe_poke7.sh /data/local/tmp/ && adb shell su -c "sh /data/local/tmp/probe_poke7.sh" > probe_poke7.out

echo "=== 0. 基本信息 ==="
for p in ro.build.version.release ro.build.version.sdk ro.product.model \
         ro.board.platform ro.hardware ro.build.date; do
  printf "%-28s = %s\n" "$p" "$(getprop $p)"
done
id

echo
echo "=== 1. ★ kallsyms 可读性（决定内核截流是否可行）==="
head -3 /proc/kallsyms 2>/dev/null
grep -c "epdc" /proc/kallsyms 2>/dev/null || echo "  (0 或不可读)"
cat /proc/sys/kernel/kptr_restrict 2>/dev/null

echo
echo "=== 2. ★ EPDC / EBC 节点 ==="
ls -la /dev/onyx* /dev/epdc* 2>/dev/null
ls /sys/class/graphics/ 2>/dev/null
ls /sys/devices/platform/*epd* 2>/dev/null | head -8
find /sys -maxdepth 4 -iname "*epdc*" -o -iname "*ebc*" 2>/dev/null | head -10

echo
echo "=== 3. ★ EPDC suspend/power 通道（接管模式关键）==="
find /sys -maxdepth 5 -iname "*power*" -path "*epd*" 2>/dev/null | head -6
find /sys -maxdepth 5 -iname "*suspend*" -path "*epd*" 2>/dev/null | head -6
cat /proc/cmdline

echo
echo "=== 4. 显示 / fbdev / DRM ==="
ls -la /dev/fb* /dev/graphics/* 2>/dev/null | head -5
for f in /sys/class/graphics/fb0/name /sys/class/graphics/fb0/virtual_size \
         /sys/class/graphics/fb0/bits_per_pixel /sys/class/graphics/fb0/stride; do
  [ -f "$f" ] && printf "%-52s = %s\n" "$f" "$(cat $f)"
done
ls /sys/class/drm/ 2>/dev/null | head -8
dumpsys display 2>/dev/null | grep -oE 'uniqueId="[^"]*"|[0-9]+ x [0-9]+' | head -6

echo
echo "=== 5. ★ 大神码 API（framework 版本与 OEC 服务）==="
dumpsys activity services 2>/dev/null | grep -iE "onyx|OEC" | head -8
service list 2>/dev/null | grep -iE "onyx|oec|epd" | head -6
pm path android 2>/dev/null | head -1

echo
echo "=== 6. ★ 虚拟显示能力 ==="
dumpsys display 2>/dev/null | grep -icE "virtual|overlay"
cmd display 2>/dev/null | head -8

echo
echo "=== 7. WiFi（★ STA 与 AP 并发能力）==="
ip addr show wlan0 2>/dev/null | grep inet
dumpsys wifi 2>/dev/null | grep -oE 'f=[0-9]{4} sc=[0-9]+ link=[0-9]+' | tail -3
echo "  --- AP 热点当前状态:"
cmd wifi start-softap 2>/dev/null | head -2
dumpsys wifi 2>/dev/null | grep -iE "softap|ap interface|hostapd" | head -5
echo "  --- 支持的频段:"
cmd wifi get-supporting-frequencies 2>/dev/null | head -6

echo
echo "=== 8. 蓝牙（BLE GATT + A2DP）==="
settings get global bluetooth_on
dumpsys bluetooth_manager 2>/dev/null | grep -iE "state|a2dp|gatt" | head -6

echo
echo "=== 9. 音频路由（A2DP 自动切换）==="
dumpsys audio 2>/dev/null | grep -iE "Devices:|STREAM_MUSIC|A2DP|Bluetooth" | head -10

echo
echo "=== 10. 4G/5G 上网能力（★ 决定 5GHz 能否独占）==="
dumpsys telephony.registry 2>/dev/null | grep -E "mDataConnectionState|mCallState" | head -4
getprop gsm.network.type
getprop ro.telephony.default_network

echo
echo "=== 11. 内核模块加载能力 ==="
grep -E "CONFIG_MODULE" /proc/config.gz 2>/dev/null | head -4
zcat /proc/config.gz 2>/dev/null | grep -E "CONFIG_MODULE_SIG|CONFIG_MODVERSIONS" | head -4
ls /sys/module 2>/dev/null | head -8

echo
echo "=== 12. 前光/背光（接管时熄墨水屏）==="
ls /sys/class/backlight/ 2>/dev/null
ls /sys/class/leds/ 2>/dev/null | head -6
dumpsys hardware 2>/dev/null | grep -iE "light|brightness" | head -4

echo
echo "=== 13. GPU（虚拟显示渲染负载）==="
dumpsys SurfaceFlinger 2>/dev/null | grep -oE "GLES: .*" | head -1
