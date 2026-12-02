#!/bin/bash
set -u
cd /root/poke7_link/tools
OUT=/root/poke7_link/tools/OUT
SRC=/root/poke7_link/tools/ksymboot2/new-boot-magisk-kernel.img

echo "############ ① 归档最终产物 ############"
cp -f "$SRC" "$OUT/boot_ksympatch_magisk.img"
md5sum "$OUT/boot_ksympatch_magisk.img"
ls -la "$OUT"/*.img "$OUT"/Image_full_patched "$OUT"/Module.symvers.add 2>/dev/null

echo
echo "############ ② 最终一致性总检 ############"
python3 - <<'PY'
import struct, gzip, hashlib
img='/root/poke7_link/tools/OUT/boot_ksympatch_magisk.img'
ref='/root/fw/poke7_out/analysis/boot_magisk.img'
orig='/root/fw/poke7_out/parts/boot.img'
obase='/root/fw/poke7_out/analysis/vmlinux'
full='/root/poke7_link/tools/OUT/Image_full_patched'

b=open(img,'rb').read(); r=open(ref,'rb').read(); o=open(orig,'rb').read()
base=open(obase,'rb').read(); pat=open(full,'rb').read()

(ksz,kaddr,rsz,raddr,ssz,saddr,taddr,page)=struct.unpack_from('<8I',b,8)
(rk,_,rr,_,_,_,_,rp)=struct.unpack_from('<8I',r,8)
(ok,_,orr,_,_,_,_,op)=struct.unpack_from('<8I',o,8)

d=gzip.decompress(b[page:page+ksz])
checks=[]
checks.append(("文件尺寸 == 原厂分区镜像", len(b)==len(o), f"{len(b):,} vs {len(o):,}"))
checks.append(("kernel 解压 == 补丁 Image", d==pat, f"{len(d):,}"))
checks.append(("补丁 Image 与原厂仅 96 字节差", sum(1 for i in range(len(d)) if d[i]!=base[i])==96, ""))
ro=page+((ksz+page-1)//page)*page
rroff=rp+((rk+rp-1)//rp)*rp
checks.append(("ramdisk == Magisk 版（root 保留）", b[ro:ro+rsz]==r[rroff:rroff+rr], f"{rsz:,} B"))
checks.append(("page_size == 4096", page==4096, str(page)))
checks.append(("AVB footer 存在", b'AVBf' in b[-256:], f"@0x{b.rfind(b'AVBf'):x}" if b'AVBf' in b[-256:] else ""))
checks.append(("kernel gzip 魔数", b[page:page+2]==b'\x1f\x8b', b[page:page+4].hex()))

print()
allok=True
for name,ok,extra in checks:
    print(f"  {'✅' if ok else '❌'} {name:34s} {extra}")
    allok = allok and ok
print()
print(f"  {'★ 全部通过，镜像可用于 EDL 刷入' if allok else '★ 有项目未通过'}")

# 补丁点列表
base_img=bytearray(base)
diffs=[i for i in range(len(d)) if d[i]!=base[i]]
print(f"\n  补丁字节所在区间（image 内偏移）:")
rs=[]; s=diffs[0]; p=diffs[0]
for x in diffs[1:]:
    if x-p>4: rs.append((s,p)); s=x
    p=x
rs.append((s,p))
for a,bb in rs:
    print(f"    Image[0x{a:x}..0x{bb:x})  {bb-a+1} B")
print(f"\n  注：补丁全在 LOAD0（0..0x{0x1cbbb58:x}），与文件偏移 1:1 对应")
PY

echo
echo "############ ③ 写最终报告 ############"
cat > /root/poke7_link/docs/KSYM_PATCH_RESULT.md <<'EOF'
# 内核 ksymtab 补丁 —— 实测结果（2026-11-28）

## 结论

**补丁成功，boot 镜像已产出并通过全部结构校验。**

## 一、布局真相（推翻早期三个矛盾）

`struct kernel_symbol` = **8 字节** `{s32 value_offset; s32 name_offset;}`，prel32 相对寻址，**无 namespace 字段**。

- 证据：反汇编 `find_symbol_in_section` @0xffffff8008192550 → `bsearch(..., size=8, cmp_name)`
- `cmp_name` @0xffffff80081946a8：`ldrsw x8,[x1,#4]! ; add x1,x8,x1` → name = entry+4+@entry+4
- 逐字节验证：printk 条目 @0x9be8d98 → value=0xffffff800814e928 == `<printk>` ✓

早期三个"矛盾"的解释：
| 现象 | 真因 |
|---|---|
| 12B 解析 50% 失败、全在奇数下标 | `12 ≡ 4 (mod 8)`，只有偶数槽落在真条目边界 |
| 24B 解析 100% 但条数=1/3 | `24 = 3×8`，每 3 条只覆盖 1 条 |
| printk 条目偏移"超界" | 算术笔误：`0x8EF8 = 36,600 = 4,575 × 8`，本就在表内 |

条数闭环：`__ksymtab` 6544 + `__ksymtab_gpl` 5069 = **11,613** == kcrctab 条数 == TSV 行数。

## 二、补丁方案

策略 A（表内追加）不可行：两表均整除无余、表间零间隙、strings 紧排 —— **无安全空间**。
策略 B（劫持既有导出）实施：

| 目标符号 | 供体 | 表 | CRC（继承供体）|
|---|---|---|---|
| onyx_epdc_dispfb_sync_to_extbuf | onyx_epdc_pm_event_call_notifier | ksymtab | 0xcb7b784b |
| onyx_epdc_extbuf_convert_gray | onyx_epdc_pm_event_register_notifier | ksymtab | 0xb31fe0ac |
| onyx_epdc_get_extbuf | onyx_epdc_pm_event_unregister_notifier | ksymtab | 0xccc276da |
| p_onyx_par | override_creds | ksymtab | 0xcdc892f7 |
| mdp_fb_primary | mdiobus_write_nested | ksymtab | 0x08363c60 |

**关键：目标顺序必须让链式改名逐级生效**（工具按顺序累积 working 状态）：
1. dispfb → 供体 call_notifier（"d" 落在 "onyx_epdc_b..." 与 "onyx_epdc_pm..." 之间）
2. extbuf → 供体 register_notifier（前驱已变为 "d"，"e" 仍合法）
3. get_extbuf → 供体 unregister_notifier（前驱已变为 "e"，"g" 合法）
顺序颠倒则第 2、3 步的括号校验失败（这是本次实际踩到的坑）。

厂商 .ko 导入扫描：28 个 .ko / 762 个导入名，**5 个供体均无模块导入**（imported_by = []）。

## 三、字节级影响

```
变更 11 个区间 / 96 字节 / 32,888,576 B Image  (0.0003%)
全部位于 __ksymtab 与 __ksymtab_strings（LOAD0 数据区）
LOAD1（0x1cbbb58..0x1e8e658 空隙 + 之后）零改动
kcrctab / kcrctab_gpl 逐字节不变
```

## 四、验证结果

| 项 | 结果 |
|---|---|
| analyze：11,613 条全解析 + TSV 交叉校验 | ✅ 零差异 |
| patch：11 区间 / 96 字节 | ✅ |
| verify：全表重解析、表仍有序、无重复名 | ✅ |
| verify：除 5 个劫持项外 11,608 条 (名→值→CRC) 不变 | ✅ |
| verify：5 个目标解析值 == 目标地址 | ✅ |
| 代码段（LOAD0 非数据区）逐字节不变 | ✅ |
| boot 重打包：100,663,296 B 与原厂同尺寸 | ✅ |
| kernel 解压 == Image_full_patched | ✅ |
| ramdisk == Magisk 版（root 保留） | ✅ |
| AVB footer 保留 | ✅ |

## 五、产物

```
/root/poke7_link/tools/OUT/
  boot_ksympatch_magisk.img   100,663,296 B  ★ 可 EDL 刷入（含 root）
  Image_full_patched           34,800,128 B  完整补丁 Image
  vmlinux_patched.elf          40,239,850 B  ELF 视图
  Module.symvers.add           5 行          模块编译用
  diff_report.txt / verify_report.txt
```

## 六、工具踩到的两个 bug（已绕过，待修）

1. **`patch` 输出的 Image 丢掉了 LOAD 段之间的 1,911,552 B 空隙**（32,888,576 vs 真实 34,800,128）。
   修复：以原厂完整 Image 为底，把 96 个补丁字节按同偏移套回。
2. **`repack` 生成的 boot.img 内核数据不是 gzip**（工具自带校验也报错）。
   绕过：改用 `magiskboot unpack/repack`，并**以 `boot_magisk.img` 为底**（否则会丢 root）。

## 七、风险与回滚

- 补丁为**纯数据**，boot 路径不读 ksymtab/kstrtab/kcrctab → **理论上不影响引导**
- 但这是**未经真机验证的内核**：刷入前必须确认能 EDL 回滚
- 回滚镜像：`/root/fw/poke7_out/analysis/boot_magisk.img`（已验证可引导，md5 c085b4f...）
- 若刷入后无法引导：无 adb → 无法 `adb reboot edl` → 需拆机短接（**唯一真风险**）

## 八、未验证

- [ ] 真机引导（设备当前离线）
- [ ] insmod 我们编译的模块能否正常解析这 5 个符号
- [ ] MODVERSIONS CRC 实际比对（`Module.symvers.add` 已给出，但需模块实际编译一次）
EOF
echo "  已写 docs/KSYM_PATCH_RESULT.md ($(wc -l < /root/poke7_link/docs/KSYM_PATCH_RESULT.md) 行)"
