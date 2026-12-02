# BOOX 固件砸开方案（Poke6 已验证 → Poke7 待复用）

## 一、★ Poke6 完整闭环（已实测通过）

```
so → 提取 key/IV → 解 update.upx → ZIP → payload.bin → system.img → so → 再提取 key
★ 闭环一致性: True（两次提取完全相同）
★ 解密 1.77GB 成功，ZIP 条目：
    META-INF/com/android/metadata
    payload.bin (1774178851B)
    payload_properties.txt
    META-INF/com/android/otacert
```

## 二、★ 加密算法（BOOX vs Xteink 对照）

| 维度 | **BOOX（我们砸的）** | Xteink X4 Pro（用户砸的） |
|---|---|---|
| 容器 | 标准 ZIP | XTAP（自研段表） |
| 加密 | **AES-128-CFB，segment_size=128，整文件覆盖** | AES-128-CTR |
| 完整性 | 无 | HMAC-SHA256 |
| 密钥封装 | 无（直接内嵌） | P-256 ECDH + HKDF-SHA256 + AES-KW |
| 密钥位置 | so 的 .rodata（XOR 混淆） | 固件 DROM 标量 d |
| 层级 | **2 层** | 4 层 |
| 自定义头 | **无**（解出来直接是 PK\x03\x04） | 有（manifest 段） |

**★ 结论：BOOX 比 Xteink 简单一个数量级；用户的砸开经验完全适用于 BOOX，且 BOOX 缺的是"密钥在加密包内"这一环。**

## 三、★ 密钥提取算法（两代自动识别）

```
通用 XOR key: 692b9bd3b4d2a55a（全系一致，BOOX 自研混淆常量）
so 的 .rodata 起始 16B = 该常量

【新代】so = 28672B（Go7 / P6ProC / NoteX3Plus…）
  .rodata @0x1eb0，XOR 后直接是 32 字符 hex
  → key（0x1f32） + IV（0x1f53）

【旧代】so = 11704B（Poke4 / Poke6…）
  .rodata @0xa50，XOR 后是 44 字符 base64（段序被打乱）
  → DES-CFB(MD5(model×2)[:8], iv=ff*8, segment_size=64) → 32hex
  重排还原：key 段 perm(2,1,3,0) / IV 段 perm(3,0,1,2)
```

**验证矩阵（5 机型）**：
| 机型 | so | 提取 key | 提取 IV |
|---|---|---|---|
| Poke6 | 11704 旧代 | DFA1B679…E1D5 ✓ | 83BF5F0F…DACF ✓ |
| Poke4 | 11704 旧代 | E155E2D7…3EFD ✓ | C3AC2D39…B27F ✓ |
| Go7 | 28672 新代 | DFEA378B…228C ✓ | 1B534CD3…0DAA ✓ |
| P6ProC | 28672 新代 | CD789388…1202 ✓ | 5AF483AC…39F9B ✓ |
| NoteX3Plus | 11704 旧代 | 41257257…DFE9 ✓ | D6F1B31B…24F2 ✓ |

## 四、★ 工具

```bash
# A) 已有 so → 提 key → 解固件
python3 /root/fw/boox_unpack.py --so libota_jni.so --upx Poke7_4.2.3.upx \
        --model Poke7 --out-dir /root/fw/poke7_out

# B) 只提 key
python3 /root/fw/boox_unpack.py --so libota_jni.so --model Poke7 --key-only

# C) 已有解密 ZIP → 自动解 payload → 提 so → 提 key
python3 /root/fw/boox_unpack.py --zip update.zip --model Poke7
```

依赖：pycryptodome（Cipher.DES / Cipher.AES）、可选 payload_dumper.py

## 五、Poke7 执行计划（到手即跑）

```bash
# 1. 取 so（root 不需要，只需 adb 读权限；若 0 字节则先 cp 到 /sdcard）
adb pull /system/lib64/libota_jni.so        # 期望 ~11.7KB 或 28.7KB
# 若 pull 出 0 字节：
adb shell cp /system/lib64/libota_jni.so /sdcard/ && adb pull /sdcard/libota_jni.so

# 2. 提 key + 解固件（一条命令）
python3 /root/fw/boox_unpack.py --so libota_jni.so --upx Poke7_4.2.3.upx \
        --model Poke7 --out-dir /root/fw/poke7_out

# 3. 验证（解密成功判据）
head -c 4 poke7_out/Poke7_4.2.3.upx.zip | xxd   # 必须是 504b0304

# 4. 之后：payload_dumper → 全分区明文 → EPD/驱动/波形研究
```

**★ Poke7 upx 基准**：1,732,481,944 B，首16密文 `1f75f637e19b974f7752c321f9905e0a`

## 六、★ 尚未解决的唯一一环（必须诚实标注）

```
Poke6: so(明文) → key → 解 upx → so        ✓ 自洽
Poke7: upx(密文) → key → so                  ✗
       Poke7 key ← Poke7 so ← Poke7 upx      ← 循环

已排除：
  ✗ 服务端不存 key（27 字段并集确认）
  ✗ CDN/OSS 无明文变体、无 so、无 key 文件
  ✗ 跨机型 so 复用（12.6 万组合 0 命中）
  ✗ 兄弟机型共用 key（P6ProC 的 key 解不开 P6Pro/Poke7）
  ✗ 社区渠道（CSV 114 机型无 Poke7；fork/PR/issue 全无）
  ✗ 内核/设备树里没有 key（内核加固，字符串全加密）

★ 唯一出路：真机的 /system/lib64/libota_jni.so
★ 但工具已就绪：拿到 so → 30 秒出 key → 1.7GB 明文
```

## 七、与 Xteink 项目的对照结论

```
Xteink: 密钥在固件 DROM（明文区）→ 离线可得 → 你砸开了
BOOX:   密钥在 so 的 .rodata → so 在加密 upx 内 → 循环

★ 差异只在"密钥载体是否在加密区"，不在算法复杂度
★ 若 BOOX 曾提供明文版 so/OTA 包（社区版、工厂固件），那条路依然通
★ 另一个未验证的假设：BOOX 可能有"跨机型共享"的 OTA 服务端密钥（已用 Poke7Pro 排除）
```
