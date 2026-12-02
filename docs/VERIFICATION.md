# 验证改动的方法

> 改内核、改 boot，最怕"刷完看起来正常，其实埋了雷"。
> 这套项目的做法是：**三级验证 + 明确判据 + 证据分级**。
> 任何一处改动，在刷真机之前必须先把前两级全过一遍。

---

## 0. 为什么分级

改动的代价不对称：

```
改错一行  → 刷砖 → 没 adb → 只能拆机短接
改对一行  → 省下的只是几分钟
```

所以验证顺序是**从便宜到贵**：

| 级别 | 环境 | 耗时 | 能发现什么 | 发现不了什么 |
|---|---|---|---|---|
| ① 静态 | 离线，纯文件 | 秒级 | 布局解析错、字节越界、表失序、打包错位 | 运行时行为 |
| ② 模拟 | QEMU | 分钟级 | 引导路径崩溃、段偏移错、数据引用错 | 硬件相关、真机时序 |
| ③ 真机 | 设备 | 分钟级 | 一切 | 没刷过的路径 |

**关键纪律：没做完 ① 和 ②，不许上 ③。**

---

## 1. 静态验证（离线）

### 1.1 工具自检

```bash
python3 tools/ksympatch.py selftest
# 期望：selftest PASSED
```

自检用合成迷你内核跑完整流程（解析 → 选供体 → 联合排序断言 → 打补丁 →
diff 限制 → 重解析 → 目标值核对 → boot 重打包回读）。
**工具本身没验过，就别信它验别人。**

### 1.2 布局体检

```bash
python3 tools/ksympatch.py analyze \
    --elf analysis/vmlinux.elf \
    --tsv analysis/VMLINUX_KSYMTAB_CRC.tsv
```

期望输出三个数字对得上：

```
__ksymtab       条目数 6544
__ksymtab_gpl   条目数 5069
kcrctab 总条数  11613  == TSV 行数
```

三条表都必须**严格 strcmp 有序**、无重复名、所有名字可解为合法 ASCII。
这一步不过，后面全白搭。

### 1.3 打补丁的字节上限

补丁前先算清楚改多少字节，改完逐字节核对：

```
5 × 4 B（value_offset） + 5 × (len(目标)+1) B（名字前缀）
= 20 + 109 = 129 B 上限
实际本项目：11 个区间 / 96 字节 / 32,888,576 B Image = 0.0003%
```

判据：**改动必须 100% 落在计划的补丁点内**。第一个 ksymtab 之前的地址
（= 全部代码段 / .rodata）**零字节变化**。

### 1.4 独立复核（verify）

```bash
python3 tools/ksympatch.py verify \
    --orig-elf analysis/vmlinux.elf \
    --patched-image OUT/Image_patched \
    --plan plan.json \
    --report OUT/verify_report.txt
```

六条判据缺一不可：

| # | 判据 | 不通过的后果 |
|---|---|---|
| 1 | 变更字节全部落在计划点内 | 改坏了别的东西 |
| 2 | 11,613 条全解析、三表仍有序、无重名 | `find_symbol` 的 bsearch 崩 |
| 3 | 除 5 个劫持项外 11,608 条 (名→值→CRC) 不变 | 波及无关符号 |
| 4 | 5 个目标解析值 == 目标地址 | 劫持没生效 |
| 5 | kcrctab 逐字节不变 | MODVERSIONS 校验失败 |
| 6 | boot 重打包回读：header/偏移/页对齐/gzip 全对 | 刷进去引导不了 |

### 1.5 boot 结构校验

`scripts/verify_boot.sh` 直接解析 boot header v2：

```
magic / hdr_ver / page_size / hdr_size
kernel : size / addr     ← 前 4 字节必须是 1f 8b 08 00（gzip）
ramdisk: size / addr
second / dtb
```

逐项核对：

```bash
# kernel 解压结果 == 补丁 Image
gzip -dc <(dd if=OUT/boot_ksympatch_magisk.img bs=4096 skip=1 count=<ksz_pages>) \
  | cmp - OUT/Image_full_patched

# ramdisk 必须与原 Magisk 版一致（否则丢 root）
# second / dtb 必须与原厂一致
# 文件尺寸必须与原厂分区镜像一致（100,663,296 B）
# AVB footer 必须在（文件末尾 256 字节里找 'AVBf'）
```

本项目实测：

```
✅ 文件尺寸 == 原厂分区镜像
✅ kernel 解压 == 补丁 Image
✅ 补丁 Image 与原厂仅 96 字节差
✅ ramdisk == Magisk 版（root 保留）
✅ page_size == 4096
✅ AVB footer 存在
✅ kernel gzip 魔数
```

---

## 2. 模拟验证（QEMU）

静态校验只能证明"文件是自洽的"，不能证明"内核能跑"。
把补丁后的 Image 丢进 QEMU 跑一遍，收集执行轨迹：

```bash
# 加载补丁 Image，跑固定步数，导出基本块轨迹
python3 scripts/poke7_emu2.py --image OUT/Image_full_patched --out trace_patched.txt
python3 scripts/poke7_emu2.py --image analysis/vmlinux      --out trace_orig.txt

# 逐块比对
diff <(sort trace_orig.txt) <(sort trace_patched.txt)
```

本项目的结果：

```
✅ 443 万基本块逐块一致
✅ 静态证明：引导路径 0 处引用被改动的 96 字节区域
```

QEMU 跑通 ≠ 真机能开机（硬件、时序、签名都测不到），但它能把
"段偏移写错 → 取指就崩" 这类问题挡在刷机之前。

---

## 3. 真机验证

### 3.1 刷前：先确认能回滚

```
能进 EDL？（adb reboot edl → lsusb 出现 05c6:9008）
回滚镜像在手？（boot_magisk.img 已验证可引导）
刷砖预案？（没有 adb 时只能拆机短接，接受吗）
```

三条有一条不满足就别刷。

### 3.2 刷后：立刻验的四件事

```bash
# ① 能不能起来
adb devices -l
adb shell getprop sys.boot_completed        # 期望 1

# ② 起的是不是预期的槽
adb shell getprop ro.boot.slot_suffix       # 期望 _b（或你刷的槽）

# ③ root 通道
adb shell id                                # Magisk 版：uid=0 或可 su
adb shell 'ls /data/data >/dev/null 2>&1 && echo OK'

# ④ Magisk 真的在跑吗（别只看 App）
adb shell 'grep magisk /proc/mounts'
# 期望出现覆盖挂载：
#   magisk /product/bin tmpfs
#   magisk /debug_ramdisk tmpfs
```

**实测记录**：Magisk 版 boot 刷入后 adb 约 25 秒恢复，`/proc/mounts` 有 magisk
覆盖挂载 → 这条路径已验证。而 force_debuggable 版刷入后 `adb root` 仍被拒
（`adbd cannot run as root in production builds`）→ **该路径无效，已记录**。

### 3.3 内核模块验证（只有刷了 ksymtab 补丁才需要）

```bash
# ① 模块能不能加载
adb shell su -c 'insmod bl_core.ko' ; adb shell dmesg | tail -20

# ② 5 个符号能不能解析（关键判据）
adb shell su -c 'cat /proc/kallsyms | grep -E "onyx_epdc_get_extbuf|mdp_fb_primary"'
# 期望：符号存在且地址非 0

# ③ MODVERSIONS CRC 对不对
adb shell su -c 'dmesg | grep -i "disagrees about version"'
# 期望：无输出
```

### 3.4 功能验证：显示/截帧路径矩阵

改动涉及 EPDC 相关符号时，按这张矩阵逐条验证（本项目已实测的结论）：

| 路径 | 结果 | 原因 |
|---|---|---|
| `/dev/ebc` mmap | ❌ 不是显示缓冲 | 全 0xff，改屏后 0 变化；是提交用的写缓冲 |
| `ebc_ioctl` 取帧 | ❌ 拿不到整帧 | 分发表 0x7002..0x7029，COPY_TO_USER 只有 30B/4B 结构体 |
| DRM 用户态 | ❌ 无活动 fb | `fbs=0`，GETCRTC=ENOENT，planes 未绑定 crtc |
| debugfs / /dev/mem / /proc/kcore | ❌ 全部未编译 | `CONFIG_DEBUG_FS/DEVMEM/PROC_KCORE` not set |
| kexec | ❌ | `CONFIG_KEXEC not set` |
| fbdev | ❌ | `register_framebuffer` 调用数 = 0 |
| `screencap` | ⚠️ 1.5 fps | 太慢，不适合视频 |
| EAC `beforeDrawBitmap` | ✅ 62.5 fps | 但只截本进程 drawBitmap |
| 内核读 `dispfb`/`extbuf` | ⏳ 唯一剩余路径 | 需要模块，模块需要内核头文件 |

**注意**：这张表里 8 条是"负结果"。负结果同样要记录——它能防止下一个人
再把同样的路走一遍。

### 3.5 设备侧探测脚本

刷完新内核，跑一遍探测拿到基线参数：

```bash
adb push scripts/probe_poke7.sh /data/local/tmp/
adb shell su -c 'sh /data/local/tmp/probe_poke7.sh' > probe_poke7.out
```

13 项：kallsyms 可读性、EPDC 节点、EPDC suspend 通道、显示 DRM、大神码 API、
虚拟显示能力、WiFi STA+AP 并发、蓝牙、音频路由、4G 上网、模块加载、前光、GPU。

其中三项是**决定性数据**：

```
① kallsyms 可读性   → 内核截流方案可行性
② EPDC suspend 通道 → 接管模式的开关
③ 模块能否加载      → 整个模块方案的前提
```

---

## 4. 回滚验证

改之前先证明"能回滚"，而不是出事后再想：

```bash
# ① 镜像级：把补丁字节按 diff_report.txt 写回，sha256 应与原文件一致
# ② 分区级：edl w boot_b boot_magisk.img → 能正常开机
# ③ 整库级：edl wl backup/ → 全分区还原
```

---

## 5. 记录规范

每条结论标注证据等级，避免"猜测当事实"：

| 等级 | 含义 | 写法 |
|---|---|---|
| 【反汇编实证】 | 从 vmlinux 反汇编直接证实 | 给出指令和地址 |
| 【数据验证】 | 与二进制/设备数据交叉验证 | 给出对得上的数字 |
| 【推测】 | 合理但未验证 | 明确写"待验证" |

**负结果也要写**：走到死胡同的路径写清楚"试过、为什么不行"，
比成功路径更省后来人的时间（见 §3.4 的 8 条 ❌）。

---

## 6. 检查清单（刷机前逐项打勾）

```
[ ] ksympatch.py selftest PASSED
[ ] analyze：6544 / 5069 / 11613 全对，三表有序
[ ] patch：改动字节全部在计划点内，代码段零变化
[ ] verify 六条判据全过
[ ] repack-verify：header / 页对齐 / gzip / ramdisk / AVB 全对
[ ] QEMU 轨迹逐块一致
[ ] 全盘备份完成，persist.img 在手
[ ] 回滚镜像 boot_magisk.img 在手且验证过可引导
[ ] 确认还能进 EDL
[ ] 刷入后：adb 恢复 / slot 正确 / root 可用 / Magisk 挂载在
```