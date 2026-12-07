# BOOX Poke7 解锁与改造笔记

> 一台文石 BOOX Poke7（高通 bengal / SM6115，Android 11，内核 4.19.157-perf）的逆向记录：
> 固件解密、EDL 刷机、Magisk root、内核符号表数据补丁，以及**每一处改动怎么验证**。

本仓库是**过程记录 + 可复现脚本**，不是成品工具。所有结论都标注了证据等级：
`【反汇编实证】`（从 vmlinux 反汇编直接证实）、`【数据验证】`（与二进制/设备数据交叉验证）、
`【推测】`（合理但未验证）。未验证的事会明确写"未验证"。

---

## 目录

| 文档 | 内容 |
|---|---|
| [docs/FIRMWARE.md](docs/FIRMWARE.md) | **★ 固件获取 · 密钥载体 · 解密方法 · 加密算法** |
| [docs/FLASHING.md](docs/FLASHING.md) | **刷机方法**：EDL、备份、boot 刷入、Magisk、内核补丁、回滚 |
| [docs/VERIFICATION.md](docs/VERIFICATION.md) | **验证改动方法**：静态 / 模拟 / 真机三级验证与具体检查项 |
| [docs/BOOX_UNLOCK_PLAN.md](docs/BOOX_UNLOCK_PLAN.md) | 固件解密方案（AES-128-CFB，密钥提取的两代算法） |
| [docs/BOOX_CIPHER_SPEC.md](docs/BOOX_CIPHER_SPEC.md) | 加密规格细节 |
| [docs/KERNEL_KSYMTAB_PATCH.md](docs/KERNEL_KSYMTAB_PATCH.md) | ksymtab 布局实证与补丁工具设计 |
| [docs/KSYM_PATCH_RESULT.md](docs/KSYM_PATCH_RESULT.md) | ksymtab 补丁的实测结果与两个工具 bug |
| [docs/EDL_RUNBOOK.md](docs/EDL_RUNBOOK.md) | EDL 工作区 runbook（改 MAC、分区备份/还原） |
| [docs/BOOX_KERNEL_COMMON.md](docs/BOOX_KERNEL_COMMON.md) | 文石内核通用性验证 + EPD 内核接口 |
| [docs/EAC_CAPTURE_FINDINGS.md](docs/EAC_CAPTURE_FINDINGS.md) | 截帧路径排查：哪些路走不通、为什么 |
| [docs/CAPTURE_REDESIGN_FBDEV.md](docs/CAPTURE_REDESIGN_FBDEV.md) | 截帧方案重设计（fbdev 路线） |
| [docs/POKE6_HW.md](docs/POKE6_HW.md) | Poke6 设备树逆向（面板 / 第二路 DSI） |
| [docs/POKE6_DISPLAY_INTERCEPT.md](docs/POKE6_DISPLAY_INTERCEPT.md) | Poke6 显示拦截路径 |
| [docs/DSM2_API.md](docs/DSM2_API.md) | 大神码 2.0 官方 API 全景 |
| [samples/README.md](samples/README.md) | **如何从自己设备取 so + 提 key/iv + 解固件**（不随附厂商二进制） |
| [scripts/README.md](scripts/README.md) | 脚本索引与用途 |
| [docs/STATUS_2026-11-28_0930.md](docs/STATUS_2026-11-28_0930.md) | 某一时刻的状态快照（历史记录） |
| [docs/FLASH_2026-12-07_V1105.md](docs/FLASH_2026-12-07_V1105.md) | **★ 4.2.3-rel_1105：OTA 解密 → Magisk 重打 → EDL 刷 boot_a → root/MAC 恢复全记录** |
| [docs/SAFETY_PROTOCOL.md](docs/SAFETY_PROTOCOL.md) | 刷机安全协议：槽位取证、试跑路径、救援盘点、写前写后校验 |
| [docs/AUDIT_BOOT_V1105.md](docs/AUDIT_BOOT_V1105.md) | v1105 Magisk 镜像独立审计（7 项） |
| [docs/QEMU_VERIFY_V1105.md](docs/QEMU_VERIFY_V1105.md) | v1105 QEMU 模拟验证与判据修正 |
| [docs/MAC_LOCATION.md](docs/MAC_LOCATION.md) | WiFi MAC 存储点定位（persist 根 / onyxconfig / 驱动清位） |
| [docs/MODULES_V1105.md](docs/MODULES_V1105.md) | v1105 全量内核模块清单（28 个）与新旧 diff |

---

## 设备事实

```
机型      BOOX Poke7（ONYX）
SoC       高通 bengal / SM6115（QCM2290 同族）
系统      Android 11 (SDK 30)
内核      4.19.157-perf-g1ce30cdbf96e-dirty #74 SMP PREEMPT
          编译者 onyx@onyxUbuntu，clang 10.0.7 (Android NDK)
面板      1448×1072，8bpp，EPDC 在 DSI-2
分区      A/B（boot_a / boot_b），动态分区 system/system_ext/vendor/product
```

---

## 三条主线

### 1. 固件解密（拿内核与分区镜像）

- **从哪拿**：CDN 直链 `http://firmware.boox.com/{build_id}/update.upx`，build_id 来自
  匿名接口 `data.boox.com/api/firmware/update`
- **算法**：`AES-128-CFB(key, iv, segment_size=128)` 覆盖整个文件，无自定义头、无 MAC
- **密钥在哪**：`/system/lib64/libota_jni.so` 的 `.rodata`，用固定常量
  `692b9bd3b4d2a55a` 循环 XOR 混淆（两代布局不同：11704 B 旧代 / 28672 B 新代）

完整细节（含 5 机型验证矩阵、新代直出与旧代 base64+DES 两条提取路径）：
**→ [docs/FIRMWARE.md](docs/FIRMWARE.md)**

- 方案与验证：见 [docs/BOOX_UNLOCK_PLAN.md](docs/BOOX_UNLOCK_PLAN.md)
- **Poke7 的循环依赖**：密钥在 so 里，so 又在加密的 upx 里。已排除服务端 / CDN /
  跨机型复用 / 兄弟机型 / 社区渠道 / 内核内嵌等全部离线路径，**唯一出路是真机上的 so**。
- 工具链是现成的：拿到 so 后一条命令出 key → 解出 1.73 GB 明文 → `payload_dumper` 出全分区。

### 2. 刷机（EDL / fastboot）

完整流程见 [docs/FLASHING.md](docs/FLASHING.md)。核心要点：

- **改机前必须全盘备份**（`edl rl`，约 9 GB / 15 分钟）
- 只碰 `persist`（必要时 `qcn`），不碰 `modemst1/2`、`fsc`、`fsg`
- boot 分区可以 `fastboot flash boot_b`，也可以 `edl w boot_b`
- 刷入前先确认能 EDL 回滚——刷砖后没有 adb，只能拆机短接

### 3. 内核符号表补丁（让未导出符号可被模块引用）

厂商内核里有 5 个对我们有用但**未导出**的符号（EPDC extbuf 三件套、`p_onyx_par`、
`mdp_fb_primary`）。不用 KASLR 硬编码偏移，而是**纯数据段补丁**：劫持 5 个既有导出条目，
改 `value_offset` + 原位覆写名字字符串，CRC 继承供体。

- 布局实证：`struct kernel_symbol` = 8 字节 `{s32 value_offset; s32 name_offset;}`
- 总量：11,613 条（6544 + 5069），**只改 96 字节**（占 Image 0.0003%）
- 约束：改名后表必须**仍按 strcmp 严格有序**（bsearch 的硬前提），且供体不能被任何
  厂商 `.ko` 导入
- 细节与验证标准：[docs/KERNEL_KSYMTAB_PATCH.md](docs/KERNEL_KSYMTAB_PATCH.md)
- 实测结果：[docs/KSYM_PATCH_RESULT.md](docs/KSYM_PATCH_RESULT.md)

---

## 快速上手（假设已有一份解密后的固件产物）

```bash
# 0) 自检工具本身
python3 tools/ksympatch.py selftest          # 应打印 selftest PASSED

# 1) 布局体检（应输出 6544 / 5069 / 11613 且全部 OK）
python3 tools/ksympatch.py analyze \
    --elf  analysis/vmlinux.elf \
    --tsv  analysis/VMLINUX_KSYMTAB_CRC.tsv

# 2) 选供体、出计划（会扫厂商 .ko 的 __versions 排除被导入的供体）
python3 tools/ksympatch.py plan \
    --elf   analysis/vmlinux.elf \
    --targets tools/poke7_ksym_targets.tsv \
    --ko-dir /path/to/vendor_ko \
    --tsv   analysis/VMLINUX_KSYMTAB_CRC.tsv \
    --out   plan.json

# 3) 打补丁
python3 tools/ksympatch.py patch \
    --elf analysis/vmlinux.elf --plan plan.json --out-dir OUT

# 4) 独立复核（可重复跑，出 verify_report.txt）
python3 tools/ksympatch.py verify \
    --orig-elf analysis/vmlinux.elf \
    --patched-image OUT/Image_patched \
    --plan plan.json --report OUT/verify_report.txt
```

刷机与回滚见 [docs/FLASHING.md](docs/FLASHING.md)。

---

## 路径约定

文档与脚本里的路径来自作者的环境（家服务器），做成了固定布局：

```
/root/poke7/                    EDL 工作区（edl.py + venv + Loaders）
/root/poke7_link/               本项目工作区
  docs/                         本文档集
  tools/ksympatch.py            符号表补丁工具
  tools/OUT/                    补丁产物
/root/fw/poke7_out/             解密后的固件产物
  parts/                        boot.img 等原厂分区
  analysis/                     vmlinux.elf、反汇编、符号表 TSV
```

换环境时把这三处根路径替换成自己的即可；脚本里都是绝对路径，需要改。

---

## 风险与红线

- **EDL 过程断线 = 高危**。插稳、别省供电。
- **只碰 boot / persist**。别动 `modemst1/2`、`fsc`、`fsg`（掉了就丢 IMEI/基带校准）。
- **内核补丁未经真机引导验证**（记录时设备离线）。刷之前必须确认能回滚。
- 补丁会让 5 个供体符号**不再是导出符号**。如果某个厂商 `.ko` 之后要 `insmod` 且导入了它，
  会 `Unknown symbol` 失败——所以 `plan` 阶段必须扫 `.ko` 的导入表。
- 本文档涉及的固件解密只用于**自己设备**的研究与恢复。

---

## 证据等级说明

所有结论尽量给出可复查的依据，而不是"我觉得"：

| 等级 | 含义 | 例子 |
|---|---|---|
| 【反汇编实证】 | 从 vmlinux 反汇编直接证实 | `cmp_name` 的 `ldrsw x8,[x1,#4]!` 证明 name 字段在 +4 |
| 【数据验证】 | 与二进制数据 / 设备侧数据交叉验证 | kcrctab 11,613 条 == TSV 行数 == 设备 `__versions` 抓取值 |
| 【推测】 | 合理但未验证 | 布局源自上游 5.4 的 PREL32 方案被回移植 |

写文档时保留这个分级，是为了让后面接手的人知道**哪条结论可以直接用、哪条还要验**。