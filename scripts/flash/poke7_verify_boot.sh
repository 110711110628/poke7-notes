#!/bin/bash
set -u
A=/root/fw/poke7_out/analysis
echo "=== ① 从新镜像重新解 ramdisk 并校验 ==="
python3 - <<'PY'
import struct, gzip
d = open('/root/fw/poke7_out/analysis/boot_patched.img','rb').read()
f = lambda o: struct.unpack_from('<I', d, o)[0]
ks, rs, pg = f(8), f(16), f(36)
align = lambda x: (x + pg - 1) // pg * pg
roff = pg + align(ks)
rd = d[roff:roff+rs]
raw = gzip.decompress(rd)
open('/root/fw/poke7_out/analysis/verify.cpio','wb').write(raw)
print(f"  ramdisk_size 字段 = {rs}  实际解出 {len(rd)} B -> cpio {len(raw)} B")
PY

echo "--- 新 ramdisk 条目 ---"
cpio -t < "$A/verify.cpio" 2>/dev/null | tr '\n' ' '
echo
echo "--- 关键条目检查 ---"
for k in force_debuggable '^init$' fstab.emmc e2fsck; do
  printf "  %-20s %s\n" "$k" "$(cpio -t < "$A/verify.cpio" 2>/dev/null | grep -cE "$k")"
done

echo
echo "=== ② 解出来看文件权限(init 必须可执行) ==="
rm -rf "$A/verify_tree"; mkdir -p "$A/verify_tree"
cd "$A/verify_tree" && cpio -idm --quiet < "$A/verify.cpio" 2>/dev/null
ls -la "$A/verify_tree" | head -15
echo "--- force_debuggable ---"
ls -la "$A/verify_tree/force_debuggable" 2>&1

echo
echo "=== ③ 头部字段一致性 ==="
python3 - <<'PY'
import struct
for name, p in (('原厂','/root/fw/poke7_out/parts/boot.img'),
                ('补丁','/root/fw/poke7_out/analysis/boot_patched.img')):
    d = open(p,'rb').read()
    f = lambda o: struct.unpack_from('<I', d, o)[0]
    print(f"  {name}: magic={d[:8]!r} kernel={f(8):,} ramdisk={f(16):,} "
          f"second={f(24):,} page={f(36)} hdrver={f(40)} size={len(d):,}")
PY

echo
echo "=== ④ 差异汇总(与原厂的字节差异范围) ==="
python3 - <<'PY'
a = open('/root/fw/poke7_out/parts/boot.img','rb').read()
b = open('/root/fw/poke7_out/analysis/boot_patched.img','rb').read()
assert len(a) == len(b)
diffs = [i for i in range(len(a)) if a[i] != b[i]]
if diffs:
    print(f"  差异字节数: {len(diffs)}")
    print(f"  差异范围: 0x{min(diffs):x} .. 0x{max(diffs):x}")
    # 按区域分类
    rd_start, rd_end = 0xeec000, 0xeec000+1150976
    in_rd = sum(1 for i in diffs if rd_start <= i < rd_end)
    in_hdr = sum(1 for i in diffs if i < 4096)
    print(f"    其中 ramdisk 区内: {in_rd}")
    print(f"    其中 header 区(id/size): {in_hdr}")
    print(f"    其它: {len(diffs)-in_rd-in_hdr}")
PY
