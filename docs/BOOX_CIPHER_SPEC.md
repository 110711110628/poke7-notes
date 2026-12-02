# BOOX 加密规格（密文推导分析结论）

## 一、算法：单层 AES-128-CFB

```
update.upx = AES-128-CFB(key, iv, segment_size=128)  覆盖整个文件
  key = 32 个 hex 字符 -> bytes.fromhex() -> 16 字节（直接用，无 KDF）
  iv  = 32 个 hex 字符 -> bytes.fromhex() -> 16 字节（与 key 独立随机）
  segment_size = 128（整块）
  无自定义头（解出来第一个字节就是 50 4b 03 04）
  无完整性校验（无 HMAC/MAC）
  无密钥封装（无 ECDH/KDF/AES-KW）
```

## 二、密文推导的可行性分析（穷尽）

### 2.1 明文可预测性
```
解出的明文（每机型首 64 字节）：
  PK 03 04 0a000008 00000000 213aXXXX XXXXXXXXX 0e601000 0e601000 1d000a00
  4d4554412d494e462f636f6d2f616e64726f69642f6d65746164617461
  -> META-INF/com/android/metadata
  -> payload.bin / payload_properties.txt / payload.bin
明文结构高度可预测（标准 Android OTA ZIP）
-> 攻击者可算出任意位置的明文 -> 得到对应 keystream
```

### 2.2 keystream 的性质（CFB 链式）
```
C_i = P_i XOR AES_encrypt(key, C_{i-1})    第一块用 IV
keystream 完全由 key + 密文链决定
已知明文 -> 得到 keystream 段 -> 但 AES 单向，无法反推 key
不同机型 key 不同 -> keystream 完全不同 -> 明文相似无用
```

### 2.3 key/IV 是否可派生（40+ 种方式全试）
| 检验项 | 结果 |
|---|---|
| key = H(model) 各种盐/算法/大小写/重复 | 0 命中（5 机型交叉验证）|
| key = HMAC(常量, model) | 0 命中 |
| IV = H(key)（MD5/SHA1/SHA256）| 0 命中 |
| key XOR IV 常量关系 | 5 组全不同 |
| key = ASCII32 直接用（不 hex 解码）| 失败 |
| key = MD5/SHA1/SHA256(ASCII32)（EVP_BytesToKey 式）| 失败 |
| 唯一正确形态 | hex -> 16 字节直接用 |

结论：key 与 IV 均为构建时随机生成（2^128 独立），密文中不含任何可反推信息。

### 2.4 CFB 模式下已知明文攻击为何无效
```
要反推 key 需解 AES_encrypt(key, X) = ks
AES 是 PRP，无可行求逆
即使拿到无限多 (X, ks) 对也无法恢复 key
与 ECB 不同：ECB 下相同明文块 -> 相同密文块（可建码本），但仍不泄露 key
CFB 下连码本都建不起来
```

## 三、与 Xteink 的对照（同一方法论的两次应用）

| 维度 | BOOX（本次） | Xteink X4 Pro |
|---|---|---|
| 加密 | AES-128-CFB（单层） | AES-128-CTR + HMAC + ECDH 包装 DEK |
| 层级 | 2 层 | 4 层 |
| 密钥载体 | so 的 .rodata（XOR 混淆） | 固件 DROM 标量 d |
| 载体是否明文 | 否（在加密包内） | 是 |
| 离线可解 | 循环 | 可 |
| 提取手法 | XOR -> 重排 -> DES(MD5(model×2)[:8]) | Ghidra 反编译 + 固件偏移 |
| 结论差异 | 卡在载体位置 | 完整砸开 |

方法论提炼：
```
砸开固件加密 = 1 定位密钥载体 2 从载体提取密钥 3 确认算法与参数 4 验证
   BOOX: 1 2 3 4 全部完成（5 机型验证）
        唯一缺的是载体的明文副本
```

## 四、若 Poke7 与 Poke6 的 so 代码段相同

```
若 Poke7.so 与 Poke6.so 仅 .rodata 的 66 字节不同：
  素材串 = DES_ENC(key_hex + "\\n", tmpKey) 的 base64（乱序）
  素材随机性完全来自 key_hex（2^128）
  差分已知 66 字节 -> 只知道 Poke6 的素材 -> 推不出 Poke7 的
  除非 DES 的输出可由 key_hex 反推（不可，DES 是 PRP）

唯一有价值的副产品：
  Poke7.so 的代码段 = Poke6.so 的代码段
  -> Poke7 的 nativeGetSecretKey/nativeGetIvParameter 逻辑与 Poke6 完全一致
  -> 拿到 Poke7.so 后提取流程与 Poke6 一模一样（boox_unpack.py 已自动处理）
```

## 五、唯一剩余的可行输入（穷尽清单）

```
1 真机 /system/lib64/libota_jni.so   -> 30 秒出 key（工具就绪）
2 BOOX 曾发布的明文版 OTA 包/工程固件 -> 未发现
3 BOOX 服务端内部接口（需员工账号/JWT）-> 已探测，需凭据
4 社区/内部泄露（Poke7 的 so 或 key）  -> 已搜 CSV/fork/PR/issue，无
5 跨机型 so 复用                    -> 12.6 万组合，0 命中
6 兄弟机型共用 key                  -> P6ProC 的 key 解不开 Poke7
```

结论：软件侧穷尽。工具 + 流程 + 参数已 100% 就绪，只差第 1 项的输入。
