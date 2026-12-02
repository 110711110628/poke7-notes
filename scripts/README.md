# 脚本索引

> 全部脚本来自作者的实际操作环境（家服务器），**写死了绝对路径**。
> 换环境时请把 `/root/poke7/`、`/root/poke7_link/`、`/root/fw/poke7_out/`
> 三处替换成自己的路径。

---

## `ksympatch.py` + `poke7_ksym_targets.tsv`

内核符号表补丁工具（纯 stdlib，可离线跑）。子命令：

| 子命令 | 作用 |
|---|---|
| `selftest` | 用合成迷你内核跑完整流程，验证工具本身 |
| `analyze` | 布局体检：条数 / 有序性 / TSV 交叉校验 |
| `plan` | 选供体、校验三条硬约束、扫 `.ko` 导入表、出 `plan.json` |
| `patch` | 按 `plan.json` 打补丁，产出 Image / diff_report / Module.symvers.add |
| `verify` | 独立复核（六条判据），产出 verify_report.txt |
| `repack` | 把补丁 Image 重新压进 boot.img |
| `repack-verify` | 回读校验重打包结果 |

`poke7_ksym_targets.tsv`：5 个目标符号（名字、地址、所在表）。

```bash
python3 ksympatch.py selftest
python3 ksympatch.py analyze --elf analysis/vmlinux.elf --tsv analysis/VMLINUX_KSYMTAB_CRC.tsv
python3 ksympatch.py plan   --elf analysis/vmlinux.elf --targets poke7_ksym_targets.tsv \
                            --ko-dir /path/to/vendor_ko --tsv analysis/VMLINUX_KSYMTAB_CRC.tsv \
                            --out plan.json
python3 ksympatch.py patch  --elf analysis/vmlinux.elf --plan plan.json --out-dir OUT
python3 ksympatch.py verify --orig-elf analysis/vmlinux.elf --patched-image OUT/Image_patched \
                            --plan plan.json --report OUT/verify_report.txt
```

---

## `flash/` —— 刷机与刷后验证

| 脚本 | 用途 |
|---|---|
| `poke7_flash.sh` | fastboot 刷 `boot_b`，前置校验镜像大小/md5，刷后等 adb、验 `ro.debuggable`、试 `adb root` |
| `poke7_flash_wrap.sh` | EDL 刷 initwrap 版 boot，刷后读 `proof.txt` / `ROOT_READY.log` 验证 root 通道 |
| `verify_boot.sh` | 解析 boot header v2（kernel/ramdisk/second/dtb 的 size+addr、页对齐、gzip 魔数），比对两份 boot |
| `poke7_verify_boot.sh` | 刷后一次性核对：尺寸、kernel 解压、96 字节差、ramdisk 一致、AVB footer |
| `reboot_verify.sh` | 重启后复查关键属性 |

---

## `magisk/` —— root 打包

| 脚本 | 用途 |
|---|---|
| `poke7_magisk_build.sh` | 从 Magisk APK 取 `magiskboot` 等库 → unpack 原厂 boot → 压 magisk/init-ld → 写 config → repack |

---

## `emu/` —— QEMU 模拟验证

| 脚本 | 用途 |
|---|---|
| `poke7_emu.py` / `poke7_emu2.py` | 把内核 Image 加载进 QEMU，跑固定步数，导出基本块轨迹 |
| `poke7_emu_run.sh` | 跑一次模拟并比对轨迹 |

判据：补丁版与原版的执行轨迹**逐块一致**（本项目 443 万块全一致）。

---

## `probe/` —— 设备侧探测

| 脚本 | 用途 |
|---|---|
| `probe_poke7.sh` | 13 项：kallsyms 可读性、EPDC 节点 / suspend 通道、显示 DRM、大神码 API、虚拟显示、WiFi STA+AP 并发、蓝牙、音频路由、4G、模块加载、前光、GPU |
| `probe_screen.sh` | 10 项：基本信息、root、SoC 硬解、fbdev/DRM、触摸多指、WiFi 链路速率、蓝牙、可安装性、存储、电池、内核版本 |

用法：

```bash
adb push probe_poke7.sh /data/local/tmp/
adb shell su -c 'sh /data/local/tmp/probe_poke7.sh' > probe_poke7.out
```

---

## `misc/` —— 辅助

| 脚本 | 用途 |
|---|---|
| `finalize_ksym.sh` | 归档最终产物 + 总检（尺寸/kernel 解压/96 字节差/ramdisk/AVB）+ 写报告 |
| `ksym_patch_run.sh` | 一键跑 patch → verify → diff_report → repack → repack-verify |
| `boox_unpack.py` | **★ 固件一键砸开**：so → key/iv → 解 upx → ZIP（自动识别两代 so） |
| `DeBooxUpx.py` | 单文件版解密器（给定 key/iv 直接解 upx） |
| `boox_key_extract_v4.py` | 密钥提取的第四版实现（两代算法 + 5 机型交叉验证） |
| `poke7_decrypt.sh` | 固件解密流程 |
| `poke7_keybrute.py` | 跨机型 so 组合穷举（用于排除"跨机型 key 复用"） |
| `poke7_hwinfo.sh` | 采集硬件信息 |

---

## 注意

- 脚本里大量 `adb shell su -c`，要求设备已有 root（Magisk）。
- 刷机脚本会**真的写分区**。跑之前把里面的 `IMG=` 路径改成你要刷的镜像，
  并确认 `boot_b` 是当前活动槽（`getprop ro.boot.slot_suffix`）。
- 这些是**过程脚本**，不是产品级工具：没有参数校验、没有 dry-run、没有幂等保护。