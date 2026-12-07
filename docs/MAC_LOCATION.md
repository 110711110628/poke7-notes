# Poke7 WiFi MAC 定位与修改方案（新固件 4.2.3-rel_1105）

> 生成时间：2026-12-07 17:2x（服务器 lihoulin-server）
> 固件：`/root/fw/poke7_1105/parts/`（12 分区，`.parts_done` 2026-12-07T17:02:37，md5 见该文件）
> 性质：**只读分析**。未写设备、未 EDL、未改 `parts/*.img`。
> 结论一句话：**MAC 不在任何固件分区里**。固件里只有「默认占位值」和一个指向 persist 的符号链接；
> 真正持久化在 **onyxconfig 的 `/mac_address`**（ONYX 身份）+ **persist 根目录的 `/wlan_mac.bin`**（QCOM 驱动用），
> 且驱动会把首字节的本地管理位 `0x02` 清掉（`d6→d4`），所以**必须再加运行期 Magisk 模块兜底**。

---

## 0. 三段式方案总览（结论先行）

| 层 | 位置 | 作用 | 是否 OTA 覆盖 | 写入手段 |
|---|---|---|---|---|
| **A 持久层（身份）** | onyxconfig 分区 `/mac_address`（17 B ASCII） | ONYX 系统身份：设置→关于、生产测试记录、云端/OTA 绑定 | **不会**（payload 无该分区） | EDL 读写 onyxconfig；或 Magisk root 下直接写 `/onyxconfig/mac_address`（fstab 里 rw） |
| **B 驱动层（QCOM）** | persist 分区**根目录** `/wlan_mac.bin` | qca_cld3_wlan.ko 初始化时读它当 wlan0 MAC | **不会**（payload 无该分区） | EDL 读写 persist；或 root 下写 `/mnt/vendor/persist/wlan_mac.bin`（fstab 里 rw），重启 WiFi/重启生效 |
| **C 运行期层（必需）** | `/data/adb/modules/macfix_poke7/`（Magisk 模块） | ①关 WifiConfigStore 随机化 ②开机把 wlan0 MAC 强写回 `d6:…` | 刷机后需重装 | Magisk 模块安装（已有脚本 `/root/fixmod/macfix_postfs.sh`、`macfix_service.sh`） |

**是否必须动 EDL**：不是必须，但是最稳的路径。
- 无 root / 刷完新固件还没 root 时：**A、B 只能 EDL**（`edl r/w onyxconfig`、`edl r/w persist`）。
- 已有 Magisk root 时：A、B 都能**在线写**（两分区 fstab 都是 rw：`/onyxconfig ext4 defaults`、`/mnt/vendor/persist ext4 noatime,nosuid,nodev,barrier=1`），可完全避开 EDL 断线风险。
- **无论哪种，都不需要改 `parts/*.img`，也不需要动 vendor/system**（vendor 是 AVB 校验分区，改了必炸 verity + 下次 OTA 被覆盖）。

---

## 1. 目标 MAC：候选值与出处

| # | MAC | 出处（文件:行） | 判定 |
|---|-----|----------------|------|
| **1** | **`d6:4a:eb:ca:2a:0b`** | `poke7_mac_patch.sh:6`（`NEW` 默认值）<br>`poke7_mac_persist.sh:6`（`NEW` 默认值）<br>`poke7_mac_verify.sh:30`（"目标: d6:4a:eb:ca:2a:0b"）<br>`poke7_health.sh:14`（"已改成 d6:4a:eb:ca:2a:0b"）<br>`poke7_mac_detail.sh:43,45`（"目标 MAC 校验(文档值)"）<br>`mac_diag.sh:20`、`mac_runtime_test.sh:8`、`wifi_dhcp_fix.sh:18`（`ip link set wlan0 address d6:…`）<br>`fixmod/macfix_postfs.sh:9`、`fixmod/macfix_service.sh:10`（`TARGET_MAC=d6:…`）<br>`emu/macfix_pfd2.sh`、`emu/macfix_svc.sh`（同上）<br>`poke7_tweak_x/service.sh:11`（`TARGET_MAC="d6:…"`）<br>`/root/poke7_x2/mac_address`（文件内容 = `d6:4a:eb:ca:2a:0b`，17 B 无换行）<br>`/root/poke7_backup/onyxconfig_new.img`、`onyxconfig_patched.img` 的 `/mac_address` | ★ **最可能的目标值**。所有 11-27 之后的最新脚本、运行期模块、已做好的镜像都指向它 |
| 2 | `00:0a:7f:3e:0c:3c` | 出厂 MAC：`poke7_backup/onyxconfig.img` 的 `/mac_address`、`/test_result_info` JSON 的 `"mac"`；`find_factory_mac.sh:3`；`poke7_mac_patch.sh:5`（`OLD`）；`poke7_mac_detail.sh:24,40`；`poke7_mac_read.sh:16` | 原值/回滚值，**不是目标** |
| 3 | `c6:4a:eb:ca:2a:0b` | `bind_device.py:27`、`ota_key.py:24,39`、`shopify_reg.py:61,62`（都是 ONYX 账号/OTA/设备注册接口测试里的 `deviceMAC`/`mac`） | **候选 #2，需确认**：如果"服务器上的目标 MAC"指 ONYX 云端设备档案里登记的值，脚本里用的是 `c6:…`（与 `d6:…` 只差首字节一位）。建议向用户/云端记录确认到底哪个；本地所有实现意图都是 `d6:…` |
| 4 | `d4:4a:eb:ca:2a:0b` | `/root/poke7_hwinfo.txt`（2026-11-27 22:35:30 采集）里 wlan0 的实际地址 | **不是目标**，而是 `d6` 被驱动清掉 `bit0x02` 后的结果（见 §3.3）。这也反证了 C 层必需 |
| — | `22:22:9C:E9:1B:69` | `bt_opp.sh:3`、`bt_pair.sh:3` 等 | 蓝牙 MAC，与 WiFi 无关 |
| — | `c2:58:7a:fb:8f:1f` / `00:08:22:38:23:fc` | `g12_mac_check.sh:21,22` | 另一台旧机（G12）的值，无关 |

**建议目标（默认）**：`d6:4a:eb:ca:2a:0b`
- 格式合法：首字节 `0xD6 = 1101 0110` → 单播位 bit0=0 ✔，本地管理位 bit1=1 ✔（正是"本地管理地址"）。
- 若用户要的是"与服务器登记值完全一致"，请先确认是 `d6` 还是 `c6`（见候选 3）。

---

## 2. 固件侧定位（`/root/fw/poke7_1105/parts/`，静态分析）

新固件版本：`ro.vendor.build.onyxid = 2026-11-05_15-43_4.2.3-rel_1105_8f1f4bdd9a`，incremental 1726（旧固件为 4.2.3-rel_1010，incremental 1721）。
`parts/` 共 12 个分区：abl / boot / dtbo / modem / product / recovery / system / system_ext / vbmeta / vbmeta_system / vendor / xbl。
**其中没有 persist、没有 onyxconfig**（OTA payload 里也没有，见 §4）。

### 2.1 MAC 相关文件清单（都在 vendor.img 里）

| 路径（镜像内） | 类型/大小 | 镜像内偏移 | 内容 | 是否实际生效值 |
|---|---|---|---|---|
| `/etc/wifi/WCNSS_qcom_cfg.ini` | 普通文件 12130 B | 文本 `Intf0MacAddress=` @ `0x37431de` | `Intf0MacAddress=000AF58989FF`<br>`Intf1MacAddress=000AF58989FE`<br>`Intf2MacAddress=000AF58989FD`<br>`Intf3MacAddress=000AF58989FC` | ❌ **模板/占位默认值**（注释原文 "This will be used until NV items are in place"）。新旧固件该文件 **md5 完全相同**：`9c018069fe96b5bfab15f353dc1b0f91` |
| `/firmware/wlan/qca_cld/WCNSS_qcom_cfg.ini` | **符号链接** inode 977，size 35 | — | `Fast link dest: "/vendor/etc/wifi/WCNSS_qcom_cfg.ini"` | 只是跳转 |
| **`/firmware/wlan/qca_cld/wlan_mac.bin`** | **符号链接** inode 978，size 32 | — | **`Fast link dest: "/mnt/vendor/persist/wlan_mac.bin"`** | ✅ **实际值的入口**：固件里根本没有真文件，指向 persist 根目录 |
| `/lib/modules/qca_cld3_wlan.ko` | 普通文件 12,213,936 B | 关键串：`wlan/qca_cld/wlan_mac.bin` @ `0xdebf4de`；`/mnt/vendor/persist/wlan_mac.bin` @ `0x8017128`；`/persist/wlan_mac.bin` @ `0x768289`；`using MAC address from wlan_mac.bin`；`wlan_mac.bin size %zu` @ `0x436552` | 驱动：icnss 请求固件 `wlan/qca_cld/wlan_mac.bin` → 经符号链接读 persist | 加载器 |
| `/etc/wifi/WCNSS_qcom_cfg.ini` 之外：`system.img`/`system_ext.img`/`product.img` | — | `system.img` `mac_address` 串 @0x105e8afb、0x12d9f209；`system_ext.img` `wifi_mac_address` @0xdfd4661 等 | 全是 Android framework 的属性/键名字符串 | ❌ 与取值无关 |

**结论**：
1. `wlan_mac.bin` 在固件里**只有一个指向 persist 的符号链接**，没有内嵌模板 → 改固件镜像毫无意义。
2. `WCNSS_qcom_cfg.ini` 里的 `000AF58989FF` 是 Qualcomm 出厂占位符，**不是本机实际 MAC**，改它既不会生效（有 wlan_mac.bin 时优先用它），也会破坏 vendor 的 AVB 校验。
3. `vbmeta.img` 里包含 `vendor`/`system`/`boot` 描述符，**不含 persist/onyxconfig** → 这两个分区不受 AVB 校验，可安全修改。

### 2.2 历史设备日志对加载链的证明（旧固件，`/root/boot_kernel_old.log`）

```
4086  11-28 19:48:17.407  E cnss_utils: WLAN MAC address is not set, type 0
4087  11-28 19:48:17.407  W icnss ...: Falling back to syfs fallback for: wlan/qca_cld/wlan_mac.bin
4088  11-28 19:48:17.412  I ueventd : firmware: loading 'wlan/qca_cld/wlan_mac.bin' ...
4090  11-28 19:48:17.413  I wlan: [455:I:HDD] hdd_initialize_mac_address: 12215: using MAC address from wlan_mac.bin
```
→ 驱动确实走 `wlan_mac.bin` 这条链；`hw_mac is zero` 说明它不读 onyxconfig、也没有可用的 NV 值。

---

## 3. 运行时/持久化侧定位（依据旧备份与历史日志，未接触设备）

### 3.1 A 层：onyxconfig `/mac_address`（ONYX 身份，唯一真正持久的记录）

`/root/poke7_backup/onyxconfig.img`（25,165,824 B，ext4，block 4096）：

| 项 | 值 |
|---|---|
| 文件 | `/mac_address`，inode **15**，Mode 0600，uid/gid **1000:1000**，Size **17** |
| 内容 | `00:0a:7f:3e:0c:3c`（ASCII，**17 字节，无换行**，`cat -A` 显示末尾无 `$`） |
| 数据块 | EXTENTS `(0):5122` → 镜像内绝对偏移 **0x1402000 = 20,979,712** |
| 旁证 | `/test_result_info`（785 B JSON）含 `"mac":"00:0a:7f:3e:0c:3c","model":"Poke7"`；`/mmkv/onyx_config`（1 MB）**不含** MAC |
| 陈旧副本 | 同一串 MAC 在镜像里另有 4 处残留（0xA00000、0xE040D5 附近、0x1203000、0x1204000 区块，属日志/旧数据块）；**生效的只有 block 5122** |
| 历史成品 | `onyxconfig_new.img` / `onyxconfig_patched.img` 的 `/mac_address` = `d6:4a:eb:ca:2a:0b`（17 B 无换行）；`onyxconfig_latest.img` → `patched` 实测**只差 11 字节**，全部落在 20,979,713–20,979,729；`e2fsck -fn` 干净（`Filesystem state: clean`） |
| **注意** | `onyxconfig.img`（22:00 备份）与 `onyxconfig_latest.img`（20:03 重读）之间差 **928,541 字节**——设备运行中改过别的配置。**回滚/对比一律以"改前现读的那一份"为基准，不要拿旧备份直接当回滚点** |

> 补充：`/root/poke7_x/mac_address`（设备 dump）内容正是 17 B 的 `00:0a:7f:3e:0c:3c`，与镜像一致。

### 3.2 B 层：persist `/wlan_mac.bin`（QCOM 驱动实际加载值）

`/root/poke7_backup/persist.img`（33,554,432 B）：

* **出厂状态里没有该文件**：`debugfs -R "ls -l /"` 无 `wlan`；`debugfs -R "ls -l /wlan"` = File not found。
  → 说明出厂时 wlan0 的 MAC 并非来自 persist（出厂的 `00:0a:7f:3e:0c:3c` 记录在 onyxconfig，属于 ONYX 身份层）。
* 历史人工创建版：`persist_work.img` = 原镜像 + `/wlan`(inode 126) + `/wlan/qca_cld/wlan_mac.bin`(inode **149**, Size **12**, block 4608, 内容 `d64a ebca 2a0b d64a ebca 2a0b`)。
  ⚠️ **这个子目录不是驱动读的路径**：固件里 `/vendor/firmware/wlan/qca_cld/wlan_mac.bin` 符号链接指向的是 **persist 根** `/mnt/vendor/persist/wlan_mac.bin`，所以写 `persist:/wlan/qca_cld/wlan_mac.bin` 大概率**不参与加载**（可作冗余副本，别当主路径）。
* **实测被加载的格式（文本）**：`/root/poke7_mac_write.sh:10-17` 通过 adb root 直接写 persist 根的文本文件：
  ```
  Intf0MacAddress=D64AEBCA2A0B
  Intf1MacAddress=D64AEBCA2A0C
  Intf2MacAddress=D64AEBCA2A0D
  Intf3MacAddress=D64AEBCA2A0E
  END
  ```
  （120 字节，UTF-8/ASCII）。11-28 19:48 的内核日志证明该链路的文件被成功加载（见 §2.2）。
* **文件大小有上限检查**：驱动里有 `wlan_mac.bin size %zu` 的报错串，说明有 size 校验；沿用上面 120 B 的历史格式最安全。

### 3.3 关键坑：驱动会清掉 `bit0x02`（D6 → D4），这是实证

`/root/poke7_hwinfo.txt`（采集于 **2026-11-27 22:35:30**，比 `poke7_mac_write.sh` 写入时间 22:33 晚 2 分钟，对应"写入后重启"的 boot）：

```
wlan0 -> ../../devices/platform/soc/c800000.qcom,icnss/net/wlan0
d4:4a:eb:ca:2a:0b                       ← 实际 wlan0 地址
DRIVER=icnss  OF_NAME=qcom,icnss
```

写入的是 `D6:4A:EB:CA:2A:0B`，驱动呈现的是 `D4:…`（`0xD6 & ~0x02 = 0xD4`）。
这与 `fixmod/macfix_postfs.sh` 注释完全一致："驱动在接口初始化时会把 bit0x02 清掉（D6 变 D4），所以必须在 Wi-Fi 关联前强行写回"。
**→ 只做 A+B 不做 C，最终 wlan0 一定是 `d4:4a:eb:ca:2a:0b`，不是目标值。**

---

## 4. 是否必须动 EDL、OTA 会不会覆盖

* **新固件 OTA payload 的分区清单**（`06_parts.log` 的 manifest 段，也是 `.parts_done` 的 12 项）：
  `abl, boot, dtbo, modem, product, recovery, system, system_ext, vbmeta, vbmeta_system, vendor, xbl`
  → **没有 persist、没有 onyxconfig、没有 misc/userdata**。对 `payload.bin` 头部二进制搜索 `persist`/`onyxconfig` 也是 `not in payload`。
  **所以 A、B 两层改完后，正常 OTA 不会覆盖 MAC。**
* **EDL 不是必须**（前提是设备已有 root）：
  - `/onyxconfig`：fstab.default:54 `/dev/block/bootdevice/by-name/onyxconfig /onyxconfig ext4 defaults wait,check` → boot 后 **rw 挂载**，`su` 下可直接改 `/onyxconfig/mac_address`。
  - `/mnt/vendor/persist`：fstab.default:46 `…/by-name/persist /mnt/vendor/persist ext4 noatime,nosuid,nodev,barrier=1 wait` → **rw 挂载**，`su` 下可直接建 `/mnt/vendor/persist/wlan_mac.bin`。
  - 所以 **root 方案 = 零 EDL 风险**；EDL 方案适合"刷完新固件还没 root"或"要离线校验镜像"的场景。
* **唯一必须动 EDL 的情形**：设备没有 root、又要把 A/B 写进去。
* ⚠️ **刷机脚本检查项**：如果用 EDL 整包刷新固件，先确认 rawprogram XML **没有** `persist`/`onyxconfig` 条目；若整包脚本包含这两个分区，会把 MAC 一并覆盖。

---

## 5. 三层修改方案（只准备，未执行）

### A 持久层 — onyxconfig `/mac_address`

**目标字节**：`d6:4a:eb:ca:2a:0b` = `64 36 3a 34 61 3a 65 62 3a 63 61 3a 32 61 3a 30 62`（ASCII，17 B，**不加换行**）。

**A-1 EDL 路线（推荐给无 root 场景）**
```bash
# 0) 先读当前镜像做基准（必须现读，别用旧备份）
edl r onyxconfig /root/poke7_backup/onyxconfig_cur.img
ls -l /root/poke7_backup/onyxconfig_cur.img          # 期望 25165824 B
# 1) 复制成工作副本（原件不动）
cp /root/poke7_backup/onyxconfig_cur.img /root/poke7_backup/onyxconfig_mac.img
# 2) 改（二选一）
#    2a) loop 挂载（会走 ext4 journal，最干净）
mkdir -p /mnt/oc && mount -o loop,rw /root/poke7_backup/onyxconfig_mac.img /mnt/oc
printf '%s' 'd6:4a:eb:ca:2a:0b' > /mnt/oc/mac_address   # printf 不要 echo，避免换行
sync; cat /mnt/oc/mac_address; echo; ls -l /mnt/oc/mac_address
umount /mnt/oc
#    2b) debugfs（无 loop 权限时；会重建 inode，需改回权限/属主）
#        debugfs -w -R "rm /mac_address"      onyxconfig_mac.img
#        debugfs -w -R "write /tmp/mac17 /mac_address" onyxconfig_mac.img
#        debugfs -w -R "sif /mac_address mode 0100600" onyxconfig_mac.img
#        debugfs -w -R "sif /mac_address uid 1000"  onyxconfig_mac.img
#        debugfs -w -R "sif /mac_address gid 1000"  onyxconfig_mac.img
# 3) 校验（三条全过才准写）
e2fsck -fn /root/poke7_backup/onyxconfig_mac.img            # 必须 clean，0 error
cmp -l /root/poke7_backup/onyxconfig_cur.img /root/poke7_backup/onyxconfig_mac.img | wc -l
#   期望 11 字节差异，且偏移全部落在 20979713..20979729
debugfs -R "cat /mac_address" /root/poke7_backup/onyxconfig_mac.img   # = d6:4a:eb:ca:2a:0b
debugfs -R "stat /mac_address" /root/poke7_backup/onyxconfig_mac.img | grep -E 'Inode|Size|User'
#   期望 Size: 17、User: 1000、Group: 1000
# 4) 才写设备
edl w onyxconfig /root/poke7_backup/onyxconfig_mac.img
edl reset
```
**A-2 root 在线路线（有 Magisk 时最省事，零 EDL）**
```bash
adb shell su -c 'cat /onyxconfig/mac_address'               # 读现值
adb shell su -c 'cat /onyxconfig/mac_address > /data/local/tmp/mac_address.bak'
adb shell su -c "printf '%s' 'd6:4a:eb:ca:2a:0b' > /onyxconfig/mac_address"
adb shell su -c 'cat /onyxconfig/mac_address; echo; sync'   # 验证 17B、无换行
```
> 注意：`printf` 不要写成 `echo`；不能加 `\n`；改完建议重启一次让 ONYX 服务重读。

### B 驱动层 — persist **根** `/wlan_mac.bin`

**位置必须是 persist 根**（不是 `/wlan/qca_cld/`）：
`/vendor/firmware/wlan/qca_cld/wlan_mac.bin` → `/mnt/vendor/persist/wlan_mac.bin`。

**内容（沿用历史实测有效的文本格式，120 B）**：
```
Intf0MacAddress=D64AEBCA2A0B
Intf1MacAddress=D64AEBCA2A0C
Intf2MacAddress=D64AEBCA2A0D
Intf3MacAddress=D64AEBCA2A0E
END
```
字节细节：每行 `IntfNMacAddress=` + 12 位大写十六进制 + `\n`；末行 `END\n`；无 BOM、无 CRLF。

**B-1 root 在线路线（推荐）**
```bash
adb shell su -c 'cat /mnt/vendor/persist/wlan_mac.bin 2>/dev/null | xxd'   # 先看现值（可能已存在）
adb shell su -c 'ls -l /mnt/vendor/persist/'                              # 备份现场
adb shell su -c "printf 'Intf0MacAddress=D64AEBCA2A0B\nIntf1MacAddress=D64AEBCA2A0C\nIntf2MacAddress=D64AEBCA2A0D\nIntf3MacAddress=D64AEBCA2A0E\nEND\n' > /mnt/vendor/persist/wlan_mac.bin"
adb shell su -c 'ls -l /mnt/vendor/persist/wlan_mac.bin; cat /mnt/vendor/persist/wlan_mac.bin; sync'
# 生效：重启一次（或 svc wifi disable/enable + 至少一次驱动重载，重启最稳）
```
**B-2 EDL 路线**
```bash
edl r persist /root/poke7_backup/persist_cur.img
cp /root/poke7_backup/persist_cur.img /root/poke7_backup/persist_mac.img
# loop 挂载后写根文件（同 A 的 2a），或 debugfs：
#   debugfs -w -R "write /tmp/wlan_mac_text /wlan_mac.bin" persist_mac.img
#   debugfs -w -R "sif /wlan_mac.bin mode 0100644" persist_mac.img
e2fsck -fn /root/poke7_backup/persist_mac.img       # 必须 clean
cmp -l … | wc -l                                    # 差异应只有新增文件涉及的块
edl w persist /root/poke7_backup/persist_mac.img
```
> **强烈建议**：设备现在就在 Windows 本机且 adb 已授权 —— **第一步先只读 dump 当前 `/mnt/vendor/persist/wlan_mac.bin` 和 `/onyxconfig/mac_address`**（`adb shell su -c 'xxd ...'`）。
> 若当前文件已存在，它就是"已知可用格式"，照抄改值最保险；若不存在，按上面的文本格式写（这是历史唯一被日志+ hwinfo 双重印证的格式）。

### C 运行期层 — Magisk 模块（**必需**，否则 MAC 变 `d4:…`）

现成脚本（服务器上，直接打成模块即可）：
* `/root/fixmod/macfix_postfs.sh`：post-fs-data 阶段 ①等 `/data/misc/apexdata/com.android.wifi/WifiConfigStore.xml` 出现并把 `MacRandomizationSetting` 置 0 ②等 `/sys/class/net/wlan0` 出现后 `ip link set wlan0 down/address d6:…/up`
* `/root/fixmod/macfix_service.sh`：boot_completed 后兜底，最多重试 3 次，改成功后重启 Wi-Fi 重新关联
* 同源版本：`/root/emu/macfix_pfd2.sh`、`/root/emu/macfix_svc.sh`；另有 `/root/poke7_tweak_x/service.sh`（tweak 模块 v5.2 内含 `mac_guard_loop`，每 2s 校验一次）
* 目标值全部是 `TARGET_MAC=d6:4a:eb:ca:2a:0b`

安装前提：**新固件必须先 root（Magisk boot，另一路在弄）**，然后把上述脚本做成 `post-fs-data.sh` / `service.sh` 的模块 zip：
```bash
adb push macfix_poke7.zip /sdcard/
adb shell su -c 'magisk --install-module /sdcard/macfix_poke7.zip'
adb reboot
# 验证 /data/local/tmp/macfix.log
```
若不想依赖模块：也可以选择**目标 MAC 首字节 bit1=0**（例如把目标定为 `d4:4a:eb:ca:2a:0b`），驱动就不会清位、A+B 即可稳定生效 —— 但这与"目标 `d6:…`"不符，需要用户确认取舍。

---

## 6. 风险评估与回滚

| 操作 | 风险 | 等级 | 回滚 |
|---|---|---|---|
| EDL 写 onyxconfig | 断线→分区写坏；镜像不对→ONYX 配置丢失 | 中 | `edl w onyxconfig <改前现读镜像>`；或 root 下写回 17 B `00:0a:7f:3e:0c:3c` |
| EDL 写 persist | 断线；覆盖 sensors/time/rfs 等设备数据 | 中 | `edl w persist <改前现读镜像>`；只想撤 MAC 就 `rm /mnt/vendor/persist/wlan_mac.bin`（root） |
| root 在线改 onyxconfig | 写坏文件（少字节/换行） | 低 | 事先 `cp` 备份到 `/data/local/tmp`，覆盖回写即可 |
| root 在线建 wlan_mac.bin | 格式/权限不对 → 驱动加载失败 | 低 | `rm` 掉文件即回到出厂行为（MAC 回落，不砖） |
| 改 vendor/system | AVB 校验失败→不启动；OTA 覆盖 | **高，禁止** | 需整分区刷回 |
| 刷 vbmeta 关 verity | 降低安全性，且新固件更新可能变砖 | **高，禁止** | 刷回原 vbmeta |

**通用红线**：不碰 `modemst1/modemst2/fsc/fsg`（IMEI/基带校准）；EDL 过程中线要插稳；每次 EDL 前 `lsusb | grep 05c6:9008` 确认 9008 模式；写前必做 `e2fsck -fn`。

**备份清单（改之前）**：
```bash
edl r onyxconfig /root/poke7_backup/onyxconfig_cur.img
edl r persist    /root/poke7_backup/persist_cur.img
md5sum /root/poke7_backup/onyxconfig_cur.img /root/poke7_backup/persist_cur.img
# 在线兜底
adb shell su -c 'cp /onyxconfig/mac_address /data/local/tmp/mac_address.bak; cat /data/local/tmp/mac_address.bak'
adb shell su -c 'cat /mnt/vendor/persist/wlan_mac.bin > /data/local/tmp/wlan_mac.bin.bak 2>/dev/null'
```

---

## 7. 改完的验收判据

1. `adb shell su -c 'cat /onyxconfig/mac_address'` → `d6:4a:eb:ca:2a:0b`（**17 B 无换行**，`xxd` 看最后一字节是 `62` 不是 `0a`）
2. `adb shell su -c 'cat /mnt/vendor/persist/wlan_mac.bin'` → 5 行文本，`Intf0MacAddress=D64AEBCA2A0B`，末行 `END`
3. 重启后 `adb shell su -c 'cat /sys/class/net/wlan0/address'`
   - 只有 A+B：期望 `d4:4a:eb:ca:2a:0b`（驱动清位后，**仍是"旧值"级别的失败**）
   - A+B+C：期望 `d6:4a:eb:ca:2a:0b`
4. `adb shell 'dumpsys wifi | grep -oE "MAC: [0-9a-f:]{17}"'` 同上
5. `adb shell 'grep -a "using MAC address from wlan_mac.bin" /sdcard/.log/boot_kernel.log'`（或 `dmesg`）确认走了 persist 文件
6. 设置 → 关于 → WLAN MAC = `d6:4a:eb:ca:2a:0b`
7. 云端/OTA：`deviceMAC` 与目标一致（若服务器登记的是 `c6:…`，见 §1 候选 3，需先确认）

---

## 8. 本次分析的红线声明

* 全程**只读**：只用 `debugfs -R ls/stat/dump/cat`、`strings`、Python 逐块搜索、`cmp -l`、`e2fsck -fn`。
* **未写任何设备分区、未进 EDL、未 adb reboot、未改 `parts/*.img`**（`parts/` 12 个文件 md5 与 `.parts_done` 记录一致：boot `720a69ad…`、vendor `26ec64d4…`、system `25d084ea…`、system_ext `0c32afcd…`、product `6534d16d…`、dtbo `c4804418…`、vbmeta `4c8a1563…` 等）。
* 新增的唯一文件就是本报告 `/root/fw/poke7_1105/MAC_LOCATION.md`。

---

## 9. 附录：关键证据位置速查

| 证据 | 位置 |
|---|---|
| 固件版本/指纹 | `parts/vendor.img` → `/build.prop`：`ro.vendor.build.onyxid=2026-11-05_15-43_4.2.3-rel_1105_8f1f4bdd9a` |
| 模板 MAC 占位 | `parts/vendor.img` → `/etc/wifi/WCNSS_qcom_cfg.ini:18-21`，镜像偏移 `0x37431de` |
| 生效路径符号链接 | `parts/vendor.img` → `/firmware/wlan/qca_cld/wlan_mac.bin` inode 978 → `/mnt/vendor/persist/wlan_mac.bin` |
| 驱动加载/解析 | `parts/vendor.img` → `/lib/modules/qca_cld3_wlan.ko`：`wlan/qca_cld/wlan_mac.bin`、`/mnt/vendor/persist/wlan_mac.bin`、`using MAC address from wlan_mac.bin`、`wlan_mac.bin size %zu` |
| 加载成功的设备日志 | `/root/boot_kernel_old.log:4086-4090`（11-28 19:48:17） |
| 驱动清 bit0x02 的实证 | `/root/poke7_hwinfo.txt`（11-27 22:35:30）：wlan0 = `d4:4a:eb:ca:2a:0b` |
| onyxconfig /mac_address | `poke7_backup/onyxconfig.img` inode 15，block 5122，绝对偏移 `0x1402000`；`cat -A` 无换行 |
| 出厂 MAC 旁证 | `onyxconfig.img` → `/test_result_info` JSON `"mac":"00:0a:7f:3e:0c:3c"` |
| 历史持久化产物 | `poke7_backup/onyxconfig_new.img`、`onyxconfig_patched.img`（mac=d6，latest→patched 差 11 B）；`persist_work.img`（/wlan/qca_cld/wlan_mac.bin，12 B 二进制） |
| 运行期修 MAC 模块 | `/root/fixmod/macfix_postfs.sh`、`/root/fixmod/macfix_service.sh`、`/root/emu/macfix_pfd2.sh`、`/root/emu/macfix_svc.sh`、`/root/poke7_tweak_x/service.sh`（TARGET_MAC=d6:…） |
| 挂载参数 | `parts/vendor.img` → `/etc/fstab.default:46`（persist rw）、`:54`（onyxconfig rw） |