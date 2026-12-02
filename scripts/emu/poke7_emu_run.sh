#!/bin/bash
set -u
echo "=== ① 修复软链：把真 so 放到 emurun 期望的位置 ==="
ls -la /root/fw/test_libota_jni.so 2>&1
cp -f /root/poke7_so/libota_jni_Poke7_b.so /root/fw/test_libota_jni.so
ls -la /root/fw/test_libota_jni.so
md5sum /root/fw/test_libota_jni.so /root/poke7_so/libota_jni_Poke7_b.so

echo
echo "=== ② 依赖检查 ==="
/root/emu_venv/bin/python -c "import unicorn, capstone; print('unicorn', unicorn.__version__); print('capstone', capstone.__version__)" 2>&1 | head -5
ls /root/emurun/ExAndroidNativeEmu/emu_cfg/default.json 2>&1

echo
echo "=== ③ 运行模拟器（真跑 .so）==="
cd /root/emurun
timeout 180 /root/emu_venv/bin/python ota_jni.py /root/fw/test_libota_jni.so 2>&1 | tail -40
