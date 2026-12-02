#!/bin/bash
set -u
cd /root/poke7_link/tools
ELF=/root/fw/poke7_out/analysis/vmlinux.elf
OUT=/root/poke7_link/tools/OUT
mkdir -p "$OUT"

echo "############ 0) plan.json 里的导入检查结果 ############"
python3 - <<'PY'
import json
d=json.load(open('/root/poke7_link/tools/plan.json'))
print("  plan keys:", list(d.keys()))
for k in d:
    v=d[k]
    if isinstance(v,list) and v and isinstance(v[0],dict):
        for a in v:
            print("   ", {kk:a.get(kk) for kk in a if kk in ('target','donor','table','imported_by','imported','delta','d')})
PY

echo
echo "############ 1) patch 打补丁 ############"
timeout 900 python3 ksympatch.py patch --elf "$ELF" --plan plan.json --out-dir "$OUT" 2>&1 | tail -30

echo
echo "############ 2) verify 独立复核 ############"
timeout 900 python3 ksympatch.py verify --orig-elf "$ELF" \
  --patched-image "$OUT/Image_patched" --plan plan.json \
  --report "$OUT/verify_report.txt" 2>&1 | tail -30

echo
echo "############ 3) diff_report 全文 ############"
cat "$OUT/diff_report.txt" 2>/dev/null | head -50

echo
echo "############ 4) repack 重打包 boot ############"
timeout 900 python3 ksympatch.py repack --boot /root/fw/poke7_out/parts/boot.img \
  --image "$OUT/Image_patched" --out "$OUT/boot_ksympatch.img" 2>&1 | tail -20

echo
echo "############ 5) repack-verify ############"
timeout 600 python3 ksympatch.py repack-verify --boot "$OUT/boot_ksympatch.img" \
  --image "$OUT/Image_patched" --orig-boot /root/fw/poke7_out/parts/boot.img 2>&1 | tail -20

echo
echo "############ 6) 产物 ############"
ls -la "$OUT" 2>/dev/null
echo "--- Module.symvers.add ---"
cat "$OUT/Module.symvers.add" 2>/dev/null
