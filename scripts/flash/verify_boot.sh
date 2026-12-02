#!/bin/bash
set -u
python3 - <<'PY'
import struct, gzip, hashlib

def parse(path, label):
    b=open(path,'rb').read()
    magic=b[:8]; kver=struct.unpack_from('<I',b,8)[0]
    ksz,kaddr,rsz,raddr,ssz,saddr,tsz,taddr=struct.unpack_from('<8I',b,12)
    page=struct.unpack_from('<I',b,36)[0]
    hs=struct.unpack_from('<I',b,40)[0]
    print(f"\n=== {label} ===  file={len(b):,}")
    print(f"  magic={magic}  hdr_ver={kver}  page={page}  hdr_size={hs}")
    print(f"  kernel : size={ksz:,} addr=0x{kaddr:x}")
    print(f"  ramdisk: size={rsz:,} addr=0x{raddr:x}")
    print(f"  second : size={ssz:,} addr=0x{saddr:x}")
    print(f"  dtb    : size={tsz:,} addr=0x{taddr:x}")
    koff=page
    k=b[koff:koff+ksz]
    print(f"  kernel@0x{koff:x} 前4字节 = {k[:4].hex()}  {'✅gzip' if k[:4]==b'\\x1f\\x8b\\x08\\x00' else '❌非gzip'}")
    roff=page+((ksz+page-1)//page)*page
    print(f"  推算 ramdisk@0x{roff:x} (header 说?) ", end='')
    print("(header 无显式偏移，v2 按页对齐推算)")
    return b, dict(ksz=ksz,rsz=rsz,ssz=ssz,tsz=tsz,page=page,koff=koff,roff=roff)

orig, oi = parse('/root/fw/poke7_out/parts/boot.img','原厂 boot.img')
new,  ni = parse('/root/poke7_link/tools/OUT/boot_ksympatch.img','补丁 boot.img')

print("\n=== 内核一致性 ===")
ko=gzip.decompress(orig[oi['koff']:oi['koff']+oi['ksz']])
print(f"  原厂 kernel gunzip = {len(ko):,}")
kn=gzip.decompress(new[ni['koff']:ni['koff']+ni['ksz']])
print(f"  补丁 kernel gunzip = {len(kn):,}")
full=open('/root/poke7_link/tools/OUT/Image_full_patched','rb').read()
print(f"  与 Image_full_patched 一致: {kn == full}")
origimg=open('/root/fw/poke7_out/analysis/vmlinux','rb').read()
print(f"  与原厂 Image 一致(应仅 96 字节差): 差异 {sum(1 for i in range(len(kn)) if kn[i]!=origimg[i])} 字节")

print("\n=== ramdisk / second / dtb 是否原样保留 ===")
def seg(d, off, sz):
    return d[off:off+sz]
ro=seg(orig, oi['roff'], oi['rsz']); rn=seg(new, ni['roff'], ni['rsz'])
print(f"  ramdisk 一致: {ro == rn}  (原 {len(ro):,} / 新 {len(rn):,})")
so=oi['roff']+((oi['rsz']+oi['page']-1)//oi['page'])*oi['page']
sn=ni['roff']+((ni['rsz']+ni['page']-1)//ni['page'])*ni['page']
if oi['ssz'] or ni['ssz']:
    print(f"  second  一致: {seg(orig,so,oi['ssz']) == seg(new,sn,ni['ssz'])}")
do=so+((oi['ssz']+oi['page']-1)//oi['page'])*oi['page']
dn=sn+((ni['ssz']+ni['page']-1)//ni['page'])*ni['page']
print(f"  dtb     一致: {seg(orig,do,oi['tsz']) == seg(new,dn,ni['tsz'])}  (原 {oi['tsz']:,} / 新 {ni['tsz']:,})")
PY
