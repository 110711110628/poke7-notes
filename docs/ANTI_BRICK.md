# 防砖：刷入前的模拟器验证与回滚保障

> 改 boot、改内核，最坏的结果是**变砖**。本项目踩过两次坑（工具 bug、机制无效），
> 所以形成了一条铁律：**刷进去之前，必须先证明它在模拟器里能跑起来。**

---

## 0. 三道闸门

```
闸门 ①  静态校验    离线、秒级   文件自洽（字节 diff / 表有序 / 打包回读）
闸门 ②  模拟器验证  QEMU、分钟级  内核能启动、能解包 ramdisk、执行轨迹一致
闸门 ③  真机验证    设备、分钟级  实际功能

★ ① 不过 → 别想 ②
★ ② 不过 → 绝对不许 ③
```

理由很直接：**真机变砖的代价不是"再刷一次"，而是"没有 adb 就只能拆机短接"。**

---

## 1. 闸门 ①：静态校验（详见 [VERIFICATION.md](VERIFICATION.md)）

| 校验 | 工具 | 判据 |
|---|---|---|
| 工具自检 | `ksympatch.py selftest` | selftest PASSED |
| 布局体检 | `ksympatch.py analyze` | 6544 / 5069 / 11613，三表有序 |
| 补丁范围 | `patch` + diff_report | 改动字节 100% 在计划点内，代码段零变化 |
| 全表重解析 | `ksympatch.py verify` | 六条判据全过 |
| 打包回读 | `repack-verify` / `verify_boot.sh` | header/页对齐/gzip/ramdisk/AVB 全对 |

---

## 2. 闸门 ②：QEMU 模拟器验证（防砖的关键一步）

### 2.1 最小可跑内核

```bash
qemu-system-aarch64 \
  -machine virt -cpu cortex-a57 -smp 2 -m 2048 \
  -kernel vmlinux \
  -append "console=ttyAMA0 earlycon=pl011,0x9000000 loglevel=9 nokaslr" \
  -nographic -no-reboot
```

关键参数：

| 参数 | 作用 |
|---|---|
| `-nographic` | 串口输出到 stdout，能看内核日志 |
| **`-no-reboot`** | **内核 panic 就停，不无限重启**——这是"模拟器验证"的核心 |
| `nokaslr` | 关掉 KASLR，轨迹可复现（对比补丁前后时必须一致） |
| `earlycon=pl011,0x9000000` | 早期串口，早期日志才看得见 |

### 2.2 参数矩阵：不同机型/内存布局都要试

设备内核对 QEMU 的机器类型敏感，只试一种参数可能误判。`scripts/emu/poke7_qemu_matrix.sh`
就是干这个的：

```
A: 不带 ramdisk，看内核能否自身起步
B: cortex-a53 + gicv2
C: cpu max
D: highmem=off
```

矩阵里**任意一组能起来**，就说明内核本身没被改坏。

### 2.3 ramdisk 可解包性验证

内核起来了不代表能解包 ramdisk。单独验一次：

```bash
# 对照组 = 原厂 ramdisk，实验组 = 补丁 ramdisk
gzip -dc rd_orig.gz | head -c 6 | xxd        # 期望 CPIO magic 070701
gzip -dc rd_orig.gz | tail -c 512 | grep -ac 'TRAILER!!!'   # 期望 1

# 两组都丢进 QEMU 跑，看内核能不能解包并挂载
```

### 2.4 执行轨迹比对（最强的一档）

```bash
python3 scripts/emu/poke7_emu2.py --image Image_full_patched --out trace_patched.txt
python3 scripts/emu/poke7_emu2.py --image vmlinux         --out trace_orig.txt
diff <(sort trace_orig.txt) <(sort trace_patched.txt)
```

判据：**逐块一致**。本项目实测 443 万基本块全一致。

再加一条静态证明：**引导路径 0 处引用被改动的字节区域**（96 字节全在
`__ksymtab` / `__ksymtab_strings`，而 boot 引导路径根本不读这两张表）。

### 2.5 这一步实际挡住了什么

本项目里，QEMU 与结构校验各挡下过一次问题：

```
① 工具 bug：patch 输出的 Image 丢了 LOAD 段之间的 1,911,552 B 空隙
   → 结构校验（尺寸对不上）发现
② 工具 bug：repack 生成的 boot.img 内核数据不是 gzip
   → 工具自带校验 + QEMU 起不来，共同暴露
```

两个都是"刷进去就砖"的级别。

---

## 3. A/B 槽位策略：给自己留一条命

Poke7 是 A/B 双槽（`boot_a` / `boot_b`），这是最有效的防砖手段。

```bash
# 看当前槽
adb shell getprop ro.boot.slot_suffix        # _a 或 _b
adb shell bootctl get-current-slot
adb shell bootctl get-active-boot-slot

# 看分区表与 misc（ABL 把槽位记录在 misc 分区）
adb shell ls /dev/block/by-name/
adb shell ls -l /dev/block/by-name/misc
```

### 推荐刷法

```
① 永远先刷【非活动槽】boot_b
② 切到 boot_b：fastboot --set-active boot_b   （或 bootctl set-active-slot 0）
③ 重启验证
④ 确认 OK 后再刷 boot_a —— 或者干脆不刷，保留一个"原厂可引导"的槽
```

这样即使 boot_b 砖了，boot_a 还在，机器仍能引导；反过来切回去就是回滚。

> 本项目现状：`boot_b` 已被换成 Magisk 版（**已验证可引导**），
> ksymtab 补丁版镜像**还没刷**——先留一个干净槽，正是这个策略。

---

## 4. 回滚通道：三级保障

| 级别 | 通道 | 前提 | 能救什么 |
|---|---|---|---|
| 一级 | `fastboot flash boot_b <原厂镜像>` | 机器还能进 fastboot | 刷坏 boot 分区 |
| 二级 | `edl w boot_b <原厂镜像>` | 机器还能进 EDL(9008) | fastboot 也进不去 |
| 三级 | 拆机短接进 EDL | 会拆机 + 有 loader | 连 EDL 都进不去 |

### 4.1 进 EDL 的方式

```bash
adb reboot edl            # 首选
lsusb | grep 05c6         # 期望 05c6:9008
```

进不去时的兜底：拆机短接进 9008（各机型点位不同，需查对应机型的 EDL SOP）。

### 4.2 loader 必须对

```bash
adb shell getprop ro.soc.model
adb shell getprop ro.board.platform
```

| SoC | loader |
|---|---|
| SM6115 / SD662 (Bengal) | `edl/Loaders/qualcomm/factory/sdm662/` |
| QCS2290 (Agatti) | `edl/Loaders/qualcomm/model_generic/qcm2290/` |
| QCM6125 | `edl/Loaders/qualcomm/model_generic/QCM6125/` |
| SM7225 (SD750G) | `tools/palma2pro.bin` |

**loader 挑错 = 写入失败或写坏分区**。这是刷砖的高频原因，比固件本身更容易出错。

### 4.3 回滚镜像必须提前验过

```bash
# 回滚镜像必须是"已知可引导"的那一份，不是"理论上应该能引导"的那一份
ls -l analysis/boot_magisk.img
md5sum analysis/boot_magisk.img      # 记录进笔记
# 并且：它已经被真机刷过、引导过
```

---

## 5. 变砖分级与处置

```
软砖（能进 EDL / fastboot）
    → 用一级/二级回滚，把 boot 分区写回已知可引导镜像
    → 写入后必须重新开机验证，不要假设写成功了就没事

半砖（能开机但 adb 不通 / 系统异常）
    → 先看串口/内核日志，别急着刷
    → adb shell getprop 确认属性；bootctl 看槽位
    → 多数情况是刷错了槽，切回另一个槽即可

硬砖（连 EDL 都进不去）
    → 拆机短接进 9008，用对应 loader 写回 boot
    → 这是唯一没有软件方案的情况，所以前面每一步都要保守
```

---

## 6. 本项目踩过的两个"差点砖"的坑

记录在这，避免重复：

### 坑 1：patch 输出的 Image 丢了 LOAD 段空隙

```
现象：patch 产出的 Image = 32,888,576 B，真实内核 Image = 34,800,128 B
      差 1,911,552 B —— LOAD 段之间的空隙被丢了
原因：工具按 ELF 段重排时跳过了段间 padding
修法：以【原厂完整 Image】为底，把补丁字节按同偏移套回去 → Image_full_patched
拦下它的检查：结构校验（尺寸/解压结果比对）
```

### 坑 2：repack 出来的 boot 里内核不是 gzip

```
现象：repack 生成的 boot.img，kernel 段不是 gzip 魔数，内核起不来
原因：工具的打包逻辑与 boot header v2 的页对齐不匹配
修法：改用官方 magiskboot unpack/repack，且【以 boot_magisk.img 为底】
      （以原厂 boot 为底会丢 Magisk root）
拦下它的检查：工具自带校验 + QEMU 起不来
```

### 附：force_debuggable 机制无效（不是 bug，是机制不成立）

```
做法：在 ramdisk 里加 force_debuggable 文件 + ro.debuggable=1
实测：刷入后 adb root 仍返回
      "adbd cannot run as root in production builds"
      （ro.debuggable=0 / ro.secure=1 / ro.adb.secure=1）
结论：root 请走 Magisk，这条路记下来别再试
```

---

## 7. 刷入前检查清单

```
硬件与通道
[ ] 确认能进 EDL（adb reboot edl → 05c6:9008）
[ ] loader 与 SoC 匹配
[ ] 数据线插稳、供电充足
[ ] 全盘备份完成（persist.img 在手）

内容
[ ] 闸门① 静态校验全过
[ ] 闸门② QEMU 能启动（矩阵里至少一组）+ 轨迹逐块一致 + ramdisk 可解包
[ ] 回滚镜像已验证可引导，且 md5 已记录
[ ] 目标槽位确认（刷非活动槽）

策略
[ ] 只改一个变量（一次只刷一个东西）
[ ] 明确本次刷完怎么验收、验收不过怎么退

刷后
[ ] 开机成功、adb 恢复
[ ] 槽位符合预期
[ ] root / Magisk 挂载在
[ ] 记录：镜像 md5、槽位、结果
```

---

## 8. 一句话总结

> **把"变砖"从一种可能，变成一种需要三层都点头才发生的极小概率事件。**
> 静态校验拦格式错，QEMU 拦内核坏，EDL 回滚通道兜住最后一步——
> 三者缺一，就不要按刷机键。