#!/system/bin/sh
# BOOX 双机链路 —— 彩屏探测脚本（Android 8 兼容，root 可选）
# 用法：adb push probe_screen.sh /data/local/tmp/ && adb shell sh /data/local/tmp/probe_screen.sh > probe_screen.out
# ★ 输出全部参数，用于确定传输方案形态

echo "=== 0. 基本信息 ==="
for p in ro.build.version.release ro.build.version.sdk ro.product.model \
         ro.product.manufacturer ro.product.device ro.board.platform ro.hardware \
         ro.product.cpu.abi ro.sf.lcd_density ro.build.date; do
  printf "%-28s = %s\n" "$p" "$(getprop $p)"
done

echo
echo "=== 1. root 状态 ==="
id 2>/dev/null | head -1
su -c id 2>/dev/null && echo "  ROOT_AVAILABLE=yes" || echo "  ROOT_AVAILABLE=no"

echo
echo "=== 2. SoC 与硬解（★ 决定 H.264 模式是否可行）==="
dumpsys media.player 2>/dev/null | grep -oE 'Decoder "[a-zA-Z0-9._]+"' | sort -u | head -20
echo "  --- 视频硬解统计:"
dumpsys media.player 2>/dev/null | grep -A3 -E "media type 'video/(avc|hevc)'" | head -12
echo "  --- 硬编:"
dumpsys media.player 2>/dev/null | grep -oE 'Encoder "[a-zA-Z0-9._]+"' | sort -u | head -10

echo
echo "=== 3. 显示（fbdev / DRM）==="
ls -la /dev/fb* /dev/graphics/* 2>/dev/null
for f in /sys/class/graphics/fb0/name /sys/class/graphics/fb0/virtual_size \
         /sys/class/graphics/fb0/modes /sys/class/graphics/fb0/bits_per_pixel \
         /sys/class/graphics/fb0/stride; do
  [ -f "$f" ] && printf "%-52s = %s\n" "$f" "$(cat $f)"
done
echo "  --- DRM:"
ls /sys/class/drm/ 2>/dev/null | head -6
echo "  --- dumpsys display:"
dumpsys display 2>/dev/null | grep -oE 'uniqueId="[^"]*"|[0-9]+ x [0-9]+, modeId [0-9]+|fps=[0-9.]+' | head -8

echo
echo "=== 4. 触摸（★ 多指能力）==="
cat /proc/bus/input/devices 2>/dev/null | grep -B1 -A3 -iE "touch|tpd|gt9|ft5|synaptics" | head -20
echo "  --- 各 event 的 ABS_MT 能力（★ max slot = 多指数）:"
for ev in /dev/input/event*; do
  caps=$(getevent -pl "$ev" 2>/dev/null | grep -E "ABS_MT_SLOT|ABS_MT_POSITION_X|ABS_MT_TRACKING_ID" | head -3)
  [ -n "$caps" ] && { echo "  [$ev]"; echo "$caps" | sed 's/^/    /'; }
done 2>/dev/null

echo
echo "=== 5. WiFi（★ 决定 60fps 是否可行）==="
dumpsys wifi 2>/dev/null | grep -oE 'f=[0-9]{4} sc=[0-9]+ link=[0-9]+' | tail -4
echo "  --- 支持的频段与模式:"
cmd wifi force-low-latency-mode disabled 2>/dev/null | head -1
dumpsys wifi 2>/dev/null | grep -iE "5G|dual band|frequency" | head -6
echo "  ★ 请记录 link=xxx（链路速率）—— 这决定裸传上限"

echo
echo "=== 6. 蓝牙（BLE + A2DP）==="
settings get global bluetooth_on
dumpsys bluetooth_manager 2>/dev/null | grep -iE "state|enabled" | head -4
echo "  --- BLE GATT 支持:"
dumpsys bluetooth_manager 2>/dev/null | grep -ic gatt
echo "  --- A2DP:"
dumpsys bluetooth_manager 2>/dev/null | grep -ic a2dp

echo
echo "=== 7. 可安装性（决定 native 程序还是 APK）==="
ls -la /data/local/tmp 2>/dev/null | head -3
pm list packages 2>/dev/null | grep -icE "youku|browser"
getprop ro.build.type
getprop ro.secure
getprop ro.debuggable

echo
echo "=== 8. 存储 ==="
df -h /data /sdcard 2>/dev/null | head -6

echo
echo "=== 9. 电池（常亮显示的续航依据）==="
dumpsys battery 2>/dev/null | grep -E "level|status|technology" | head -4

echo
echo
echo "=== 9.5 4G 蜂窝（决定 5GHz 能否独占给像素链路）==="
pm has-feature android.hardware.telephony 2>/dev/null
dumpsys telephony.registry 2>/dev/null | grep -oE "mVoiceRegState=[0-9]+|mDataConnectionState=-?[0-9]+" | head -3
getprop gsm.version.baseband
getprop gsm.sim.state
echo "  --- modem 分区:"
ls /dev/block/by-name/ 2>/dev/null | grep -iE "modem|md1|nvdata" | head -4
echo "  --- 数据开关:"
settings get global mobile_data 2>/dev/null
echo "  有 telephony+modem 且插卡 则可 4G 上网 5GHz 独占给像素链路"
echo "=== 10. 内核版本 ==="
uname -a 2>/dev/null || cat /proc/version 2>/dev/null | head -2
