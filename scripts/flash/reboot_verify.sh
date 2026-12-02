#!/bin/bash
set -u
UUID=b6f3e9a0-f7e2-4bd5-818d-9b852aba9483

echo "############ ① 重启前状态 ############"
adb shell "su -c 'sm list-volumes all 2>&1; ls -d /storage/$UUID 2>&1'" 2>&1
adb shell 'su -c "du -sh /storage/b6f3e9a0-f7e2-4bd5-818d-9b852aba9483/0/Android/data/com.kugou.android 2>/dev/null"' 2>&1
echo "  模块已装: $(adb shell 'su -c "ls /data/adb/modules/ 2>/dev/null"' 2>&1 | tr -d '\r')"

echo
echo "############ ② 清空日志并重启 ############"
adb shell 'su -c "rm -f /data/local/tmp/kugou_tfcard.log; echo cleared"' 2>&1
adb reboot 2>&1
echo "  已发送 reboot，等待设备回来..."
sleep 25
for i in $(seq 1 30); do
  d=$(adb devices 2>/dev/null | grep -c "device$")
  if [ "$d" -ge 1 ]; then
    bc=$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')
    echo "  t=$((25+i*5))s  adb=OK boot_completed=$bc"
    [ "$bc" = "1" ] && break
  else
    echo "  t=$((25+i*5))s  等待中..."
  fi
  sleep 5
done

echo
echo "############ ③ 重启后：模块日志 ############"
sleep 5
adb shell "su -c 'cat /data/local/tmp/kugou_tfcard.log 2>&1'" 2>&1

echo
echo "############ ④ 重启后：卷与路径 ############"
adb shell 'su -c "sm list-volumes all 2>&1"' 2>&1
adb shell "su -c 'ls -d /storage/$UUID 2>&1; du -sh /storage/$UUID/0/Android/data/com.kugou.android 2>&1'" 2>&1

echo
echo "############ ⑤ 重启后：酷狗配置 ############"
adb shell "su -c 'grep -o \"current_sdcard_root\\\">[^<]*\" /data/data/com.kugou.android/shared_prefs/kg_mulit_process_prefe.xml 2>&1'" 2>&1

echo
echo "############ ⑥ 重启后：空间 ############"
adb shell 'su -c "df -h /data /mnt/expand/b6f3e9a0-f7e2-4bd5-818d-9b852aba9483 2>&1"' 2>&1
