# so 样本与密钥：如何从自己设备获取

> 本仓库**不随附**厂商二进制与密钥表（`samples/so/`、`samples/keys/` 在 `.gitignore` 里）。
> 但提取算法已全部文档化（[FIRMWARE.md](../docs/FIRMWARE.md)），照下面两步就能在你的
> **自己设备**上取到素材、复现整条链路。

---

## ① 取 `libota_jni.so`

```bash
adb shell cp /system/lib64/libota_jni.so /sdcard/
adb pull /sdcard/libota_jni.so
```

裸 `adb pull` 出 0 字节时用上面的 cp 中转。

拿到后先认代际（尺寸定代，[FIRMWARE.md §2.2](../docs/FIRMWARE.md)）：

```
11,704 B → 旧代（.rodata @0xa50，44 字符 base64 + DES）
28,672 B → 新代（.rodata 起始 16B = XOR 常量，32 字符 hex 直出）
```

## ② 拿对应机型的 key / iv

```bash
python3 scripts/misc/boox_unpack.py --so libota_jni.so --model <你的机型> --key-only
```

输出形如：

```
[★] key = DFA1B679E1089011FEB9C8455AD7E1D5
[★] iv  = 83BF5F0F69A76D42D742E044EA1BDACF
```

## ③ 解固件

```bash
python3 scripts/misc/boox_unpack.py \
    --so libota_jni.so --upx <你的update.upx> \
    --model <你的机型> --out-dir out

# 判据：头 4 字节必须是 PK\x03\x04
head -c 4 out/<机型>.upx.zip | xxd
```

## ④ 校验闭环

从解出的 `system.img` 里再抓一份 so、再提一次 key——**两次结果必须一致**
（Poke6 实测闭环一致性 True）。

---

## 社区密钥表

社区流传的机型密钥表（114 个机型，含 Poke2/3/4/5/6、NoteX3 系列、Go 系列等）**
不在本仓库内**。如果你拿到它，用它解对应机型固件即可；但注意：

- Poke7 **不在**那张表里（原因见 [FIRMWARE.md §五](../docs/FIRMWARE.md)）；
- 表里的 key 对应**官方发版时的取值**，机型固件更新后未必不变（本项目 5 机型
  交叉验证时均一致，但无长期保证）。

## 本项目已实测的 5 组 key/iv

这几组是本项目**用自己设备/固件提取并交叉验证过**的，作为算法可复现性的证据
保留在 [FIRMWARE.md §2.6](../docs/FIRMWARE.md)：

| 机型 | so 尺寸 | KEY | IV |
|---|---|---|---|
| Poke6 | 11,704 | `DFA1B679E1089011FEB9C8455AD7E1D5` | `83BF5F0F69A76D42D742E044EA1BDACF` |
| Poke4 | 11,704 | `E155E2D73EFC3EB70745B434BE203EFD` | `C3AC2D3955E32709F10511C3B662B27F` |
| NoteX3Plus | 11,704 | `412572573850DE0F92DBD802E809DFE9` | `D6F1B31B7188E7CA8D04585E2A4124F2` |
| Go7 | 28,672 | `DFEA378BF727024CD7121DCD5856228C` | `1B534CD3E821247C8BD39D4AF0301DAA` |
| P6ProC | 28,672 | `CD7893884E1EB46E5C55D7715CFF1202` | `5AF483ACDAC901789ADE6EB3AF739F9B` |

---

## 版权

`libota_jni.so` 是文石（ONYX）的版权二进制。本仓库只收录**算法与脚本**，
不收录厂商二进制与成表密钥——想研究，请从自己设备上取证。