# Poke7 改永久 WiFi MAC — Runbook

> 前提：/root/poke7/edl 已装好（venv: /root/poke7/venv）
> 用法别名: alias edl="/root/poke7/venv/bin/python /root/poke7/edl/edl.py"

## 0. 确认 SoC（决定用哪把 firehose）
adb shell getprop ro.soc.model; adb shell getprop ro.board.platform
候选 loader：
- SM6115/SD662(Bengal)  → edl/Loaders/qualcomm/factory/sdm662/
- QCS2290(Agatti)       → edl/Loaders/qualcomm/model_generic/qcm2290/
- QCM6125               → edl/Loaders/qualcomm/model_generic/QCM6125/
- SM7225(SD750G)        → palma2pro.bin（Kisuke 发布，P6 Pro 验证）
- 备用                  → https://www.temblast.com/download/poke6.bin

## 1. 进 EDL
adb reboot edl
lsusb | grep -i 18d1        # 9008 模式
edl printgpt                 # 自动匹配 loader
# 失败则手动： edl --loader=<上面候选> printgpt

## 2. 全盘备份（改机前必做！）
mkdir -p /root/poke7/backup
edl rl /root/poke7/backup/ --skip=userdata   # 约9GB/15分钟

## 3. 导出并改 persist
edl r persist /root/poke7/persist.img
mkdir /mnt/pe && mount -o loop /root/poke7/persist.img /mnt/pe
cat /mnt/pe/wlan_mac.bin     # 若在子目录先 find
# 格式示例: Intf0MacAddress=XXXXXXXXXXXX (12位hex) 末行 END
# 改成目标 MAC（保持首字节偶数、建议本地管理位=2/6/A/E）
vi /mnt/pe/wlan_mac.bin
umount /mnt/pe
# 无 loop 权限时用 debugfs:
#   debugfs -R "dump /wlan_mac.bin /tmp/wm.bin" persist.img
#   编辑 /tmp/wm.bin 后:
#   debugfs -w -R "rm /wlan_mac.bin" persist.img
#   debugfs -w -R "write /tmp/wm.bin /wlan_mac.bin" persist.img

## 4. 写回并重启
edl w persist /root/poke7/persist.img
edl reset
# 验证: 设置→关于→WLAN MAC

## 5. 未生效 → QCN 路线（MAC 在 modem NV 里）
edl qcn /root/poke7/qcn.bin read
# hex 搜原 MAC（12字节反序/正序各试），改后:
edl qcn /root/poke7/qcn_new.bin write

## 6. 异常还原
edl w persist /root/poke7/backup/persist.img   # 单分区还原
# 整库: edl wl /root/poke7/backup/

## 红线
- 只碰 persist（和必要时 qcn）；别动 modemst1/2、fsc、fsg
- EDL 过程断线=高危；插稳、别省供电
- /data 不受影响，不清数据

## 工具箱清单（2026-11-24 更新）
- Python 版 edl（主工具）: /root/poke7/edl + venv，全局命令 `edl` 已可用
- edl.exe                : /root/poke7/tools/edl.exe   (Windows 备用，服务器上不用)
- poke6.bin              : /root/poke7/tools/poke6.bin (Go6/Savi6 平台 loader)
- palma2pro.bin          : /root/poke7/tools/palma2pro.bin (SM7225 平台 loader，源自 bkerler/Loaders lenovo_motorola)
- 手动喂 loader 示例: edl --loader=/root/poke7/tools/palma2pro.bin printgpt

## 平台实证（2026-11-24，来自 Poke5 OrangeFox 树 iurd/OrangeFox_device_onyx_Poke5）
- Poke5 = TARGET_BOARD_PLATFORM: bengal / BOARD_NAME: qcs2290
- => Poke7 首选 loader 改为 model_generic/qcm2290（已就位），sdm662 为次选
- 文石 6 寸线分区表（Poke5 fstab 实录，Poke7 大概率同构）:
  /persist  ext4  by-name/persist      ← wlan_mac.bin 第一嫌疑
  /onyxconfig ext4 by-name/onyxconfig  ← 文石私有配置分区，MAC/序列号第二嫌疑！
  动态分区 system/system_ext/vendor/product + A/B slots (boot/recovery/vbmeta/dtbo)
- printgpt 之后先 ls 两个分区，两边都找 wlan_mac.bin / mac 相关文件
