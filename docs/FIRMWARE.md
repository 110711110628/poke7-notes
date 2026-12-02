# 固件获取 · 密钥载体 · 解密方法 · 加密算法

> 这是整个项目的技术核心，四件事：**从哪拿固件、密钥藏在哪、怎么解、算法是什么**。
> 全部结论都有 5 机型交叉验证或字节级实证，证据等级随文标注。

---

## 一、OTA 固件获取

### 1.1 两条直链

BOOX 的 OTA 包直接挂在 CDN 上，**不需要登录**：

```
国行   http://firmware.boox.com/{build_id}/update.upx
国际   http://firmware-us.boox.com/{build_id}/update.upx
```

`build_id` 是 32 位十六进制（每次发版不同）。已实测：

| 机型 | 版本 | build_id | 大小 |
|---|---|---|---|
| **Poke7** | 4.2.3 | `bbb6ea682693de9aad32b5519bb6071d` | 1,732,481,944 B |
| Poke6 | 3.5.4 | `c063d8e924c94e582d80ebec3d365482` | — |
| Go6 2 | 4.2.2 | `d306538e678f9c59793cfd00f57ee891` | — |
| Go7 | 4.3.1 | `cb58861389cf681445f280c11696e531` | — |

### 1.2 build_id 从哪来

匿名可查的固件元数据接口：

```
http://data.boox.com/api/firmware/update?where={JSON}
```

返回体里有 CDN 路径（含 build_id）、版本号、机型列表。国际站：
`en-data.onyx-international.cn` / `firmware-us.boox.com`。

> 实测结论：**这个接口不返回密钥**（27 字段并集确认）。仅用于找固件。
> 管理端接口 `/api/firmware/updateWithKey`、`/api/firmware/decrypt`、`/api/firmware/getKey`
> 疑似返回 key，但需要 JWT / 员工账号——**此路未走通，也没必要**（key 就在 so 里）。

### 1.3 下载

```bash
# 1.6 GB，8 线程，约 20 秒（家宽）
aria2c -x8 -s8 -k1M --file-allocation=none \
  "http://firmware.boox.com/bbb6ea682693de9aad32b5519bb6071d/update.upx" \
  -o Poke7_4.2.3.upx

# 校验：拿到的是密文，头 16 字节应等于基准值
xxd -l 16 Poke7_4.2.3.upx
# 期望：1f75f637e19b974f7752c321f9905e0a（Poke7 4.2.3 基准）
```

不是 `PK\x03\x04` 就对了——**它是加密的**，下面解。

---

## 二、密钥载体：`libota_jni.so`

### 2.1 它在哪

```
设备上   /system/lib64/libota_jni.so
APK 里   OnyxOtaService.apk 的 lib/arm64-v8a/ 下
```

从设备取（裸 af adb pull 出 0 字节，先 cp 到 /sdcard）：

```bash
adb shell cp /system/lib64/libota_jni.so /sdcard/
adb pull /sdcard/libota_jni.so
```

### 2.2 两种代际（尺寸定代）

| 代际 | 文件大小 | .rodata 位置 | 载荷形态 |
|---|---|---|---|
| **旧代** | 11,704 B | `@0xa50` | 44 字符 base64（段序被打乱） |
| **新代** | 28,672 B | `@0x1eb0` 附近 | 32 字符 hex（直出） |

已知归属：Poke6 / Poke4 / NoteX3Plus = 旧代；Go7 / P6ProC = 新代。

### 2.3 混淆方式（全系一致的常量）

```
XOR key = 69 2b 9b d3 b4 d2 a5 5a        ← 8 字节，循环使用
```

so 的 `.rodata` **起始 16 字节就是这串常量**（BOOX 自研混淆的标记）。

### 2.4 新代提取（直出）

```
.rodata 结构：
  [0x00..0x10)  XOR 常量 16 字节
  [0x10..0x31)  33 字节混淆数据 → 逐字节 XOR(常量循环) → 32 字符 ASCII hex = KEY
                第 33 字节 XOR 0x69 = 哨兵
  [0x31..0x52)  再来 33 字节，同样算法 → IV
```

Go7 实测（双样本）：

```
key @0x1f32 → DFEA378BF727024CD7121DCD5856228C
iv  @0x1f53 → 1B534CD3E821247C8BD39D4AF0301DAA
```

### 2.5 旧代提取（还要两步解包）

```
.rodata @0xa50 → 44 字符 base64（段序被打乱）
        ↓ 段序重排（key 段 perm(2,1,3,0) / IV 段 perm(3,0,1,2)）
        ↓ DES-CFB 解密
            算法  DES-CFB, segment_size = 64
            密钥  MD5(model × 2)[:8]      ← 机型名重复两次取 MD5 前 8 字节
            IV    ff ff ff ff ff ff ff ff
        ↓
     32 字符 hex = KEY / IV
```

5 机型验证矩阵：

| 机型 | so 尺寸 | 提取 key | 提取 IV |
|---|---|---|---|
| Poke6 | 11,704 | `DFA1B679…E1D5` ✓ | `83BF5F0F…DACF` ✓ |
| Poke4 | 11,704 | `E155E2D7…3EFD` ✓ | `C3AC2D39…B27F` ✓ |
| NoteX3Plus | 11,704 | `41257257…DFE9` ✓ | `D6F1B31B…24F2` ✓ |
| Go7 | 28,672 | `DFEA378B…228C` ✓ | `1B534CD3…0DAA` ✓ |
| P6ProC | 28,672 | `CD789388…1202` ✓ | `5AF483AC…39F9` ✓ |

全部与社区密钥表 `BooxKeys.csv` 对得上。

### 2.6 完整密钥（已验证的 4 个样本）

| 机型 | so 尺寸 | 代际 | KEY | IV |
|---|---|---|---|---|
| Poke6 | 11,704 | 旧代 | `DFA1B679E1089011FEB9C8455AD7E1D5` | `83BF5F0F69A76D42D742E044EA1BDACF` |
| Poke4 | 11,704 | 旧代 | `E155E2D73EFC3EB70745B434BE203EFD` | `C3AC2D3955E32709F10511C3B662B27F` |
| NoteX3Plus | 11,704 | 旧代 | `412572573850DE0F92DBD802E809DFE9` | `D6F1B31B7188E7CA8D04585E2A4124F2` |
| Go7 | 28,672 | 新代 | `DFEA378BF727024CD7121DCD5856228C` | `1B534CD3E821247C8BD39D4AF0301DAA` |
| P6ProC | 28,672 | 新代 | `CD7893884E1EB46E5C55D7715CFF1202` | `5AF483ACDAC901789ADE6EB3AF739F9B` |

**怎么拿到 so 与密钥**：本仓库**不随附**厂商二进制与成表密钥，
但提取算法已完整文档化——从自己设备取一份 so 就能复现，见
[`samples/README.md`](../samples/README.md) 的四步流程：

```bash
adb shell cp /system/lib64/libota_jni.so /sdcard/ && adb pull /sdcard/libota_jni.so
python3 scripts/misc/boox_unpack.py --so libota_jni.so --model <机型> --key-only
```

社区密钥表（114 机型）同理由使用者自行取得，本仓库不收录。

### 2.6 so 里的导出函数

```
nativeGetSecretKey(env, thiz) -> jstring      // 返回 key_hex
nativeGetIvParameter(env, thiz) -> jstring    // 返回 iv_hex
```

连个 **Poke6.so / Poke7.so 的代码段相同**（只有 .rodata 的 66 字节不同）——
所以**拿到 Poke7.so 后提取流程与 Poke6 完全一样**，工具已自动处理两种代际。

---

## 三、加密算法

### 3.1 一句话

```
update.upx = AES-128-CFB(key, iv, segment_size=128) 覆盖整个文件
```

### 3.2 参数细节

```
算法         AES-128-CFB
段大小       128 位（16 字节），即整块 CFB
key          32 个 hex 字符 → bytes.fromhex() → 16 字节（直接用，无 KDF）
iv           32 个 hex 字符 → bytes.fromhex() → 16 字节（与 key 独立随机）
自定义头     无（解出来第一字节就是 50 4b 03 04）
完整性校验   无（无 HMAC / MAC）
密钥封装     无（无 ECDH / HKDF / AES-KW）
```

### 3.3 明文长什么样

标准的 Android OTA ZIP：

```
PK\x03\x04 ...
  META-INF/com/android/metadata
  payload.bin                 (1,774,178,851 B)
  payload_properties.txt
  META-INF/com/android/otacert
```

### 3.4 为什么不能"从密文推 key"

穷尽过的路径（详见 [BOOX_CIPHER_SPEC.md](BOOX_CIPHER_SPEC.md)）：

| 思路 | 结果 |
|---|---|
| key = H(model) 各种盐/算法/大小写 | 5 机型交叉，0 命中 |
| key = HMAC(常量, model) | 0 命中 |
| IV = H(key) | 0 命中 |
| key 直接当 ASCII32 用 | 失败 |
| key = MD5/SHA1/SHA256(ASCII32) | 失败 |
| **唯一正确形态** | **hex → 16 字节直接用** |

CFB 模式下已知明文能算出 keystream，但 AES 是 PRP，无法反推 key。
所以：**key 只能从载体（so）里拿**。

---

## 四、解密方法（完整命令）

### 4.1 一条命令

```bash
python3 scripts/misc/boox_unpack.py \
    --so   libota_jni.so \
    --upx  Poke7_4.2.3.upx \
    --model Poke7 \
    --out-dir poke7_out
```

它做三件事：

```
① 解析 so 的 ELF 节表，定位 .rodata
② 按两代算法提取 (key, iv)     ← 会自动试新代 hex / 旧代 base64+DES
③ AES-128-CFB 流式解密 upx
```

### 4.2 分步等价命令

```bash
# 只要 key/iv，不解密
python3 scripts/misc/boox_unpack.py --so libota_jni.so --model Poke7 --key-only

# 只有已解密的 ZIP，从里面捞 so 再提 key（事后验证用）
python3 scripts/misc/boox_unpack.py --zip update.zip --model Poke7
```

### 4.3 解完怎么验

```bash
# 判据 1：头 4 字节必须是 ZIP 魔数
head -c 4 poke7_out/Poke7_4.2.3.upx.zip | xxd
# 期望：504b0304

# 判据 2：ZIP 完整
unzip -l poke7_out/Poke7_4.2.3.upx.zip

# 判据 3：闭环自检 —— 从解出来的 system.img 再捞 so、再提 key，两次结果必须一致
#   （Poke6 实测：闭环一致性 True）
```

### 4.4 解出来的 payload → 全分区

```bash
payload_dumper --out parts payload.bin
# 得到 boot.img / system.img / vendor.img / product.img / dtbo.img ...
```

---

## 五、Poke7 卡在哪（必须诚实标注）

```
Poke6: so(明文) → key → 解 upx → 解出 so      ✓ 自洽闭环
Poke7: upx(密文) → 需要 so → 而 so 在 upx 里    ✗ 循环
       Poke7 key ← Poke7 so ← Poke7 upx
```

已排除的全部离线路径：

```
✗ 服务端不存 key（匿名接口 27 字段并集确认）
✗ CDN/OSS 无明文变体、无 so、无 key 文件（含 S3 NoSuchKey 探测）
✗ 跨机型 so 复用（12.6 万组合穷举，0 命中）
✗ 兄弟机型共用 key（P6ProC 的 key 解不开 Poke7）
✗ 社区渠道（公开 CSV 114 机型无 Poke7；fork/PR/issue 全无）
✗ 内核 / 设备树里没有 key（内核加固，字符串全加密）
```

**唯一出路：真机上的 `/system/lib64/libota_jni.so`。**
工具链已 100% 就绪——拿到 so 后 30 秒出 key、解出 1.73 GB 明文。

---

## 六、方法论文档（可复用到别的机型）

```
砸开固件加密 = ① 定位密钥载体
               ② 从载体提取密钥
               ③ 确认算法与参数
               ④ 验证（闭环：从解出的固件里再抓载体，两次结果必须一致）
```

对照另一个项目（Xteink X4 Pro）：

| 维度 | BOOX | Xteink |
|---|---|---|
| 加密 | AES-128-CFB（单层） | AES-128-CTR + HMAC + ECDH 包装 DEK |
| 密钥载体 | so 的 .rodata（XOR 混淆） | 固件 DROM 标量（明文区） |
| 载体是否明文可得 | **否**（在加密包内 → 循环） | 是 → 可离线解 |
| 层数 | 2 层 | 4 层 |

**差异不在算法复杂度，而在"密钥载体是否落在加密区内"** —— 这是判断一个固件能否离线砸开的第一原则。