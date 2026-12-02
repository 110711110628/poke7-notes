#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
对 Poke6 的旧代 so 暴力试机型名 —— 找 Poke7 的 DES key
key = MD5(model*2)[:8], DES-CFB 解 44 字符 base64
"""
import base64
import hashlib
import itertools
import re
import sys

sys.path.insert(0, "/root/fw")
from boox_unpack import extract_keys, XOR_KEY, HEX32
from Crypto.Cipher import DES
from Crypto.Hash import MD5

SO = "/root/fw/libota_jni_Poke6.so"

# 候选机型名 —— Poke 系列各种写法
CANDIDATES = [
    # Poke7 变体
    "Poke7", "poke7", "POKE7", "Poke 7", "Poke7Pro", "Poke7_CN", "Poke7CN",
    "Poke7V20", "Poke7 V20", "BENGALIDP", "BENGAL-IDP", "BengalIDP",
    "IDPPoke7", "IDP_Poke7", "IDP-Poke7", "onyxPoke7", "OnyxPoke7",
    "Poke7_IDP", "Poke7IDP", "Poke7V2", "Poke7V3", "Poke7New",
    # Poke6 参照(已知能出的就是 Poke6 本身)
    "Poke6", "Poke6Pro", "Poke6_CN", "Poke6V20", "IDPPoke6",
    # Poke 全系
    "Poke4", "Poke5", "Poke8", "Poke9", "Poke10",
    # 通用 BOOX 型号写法
    "BOOXPoke7", "BOOX_Poke7", "onyx", "ONYX", "Onyx",
    # 设备树/机器名
    "BENGALIDPPoke6V20", "BENGAL IDP Poke6 V20", "BENGAL IDP Poke7",
    # 硬件代号
    "onyx_poke7", "onyx_poke7_v20", "poke7_v20",
]

print(f"[*] 候选机型名 {len(CANDIDATES)} 个\n")

# 先拿到 so 里的 base64 候选
data = open(SO, "rb").read()
import struct
secs = []
shoff = struct.unpack_from("<Q", data, 0x28)[0]
shent = struct.unpack_from("<H", data, 0x3A)[0]
shnum = struct.unpack_from("<H", data, 0x3C)[0]
shstrndx = struct.unpack_from("<H", data, 0x3E)[0]
soff = shoff + shstrndx * shent
st_off = struct.unpack_from("<Q", data, soff + 0x18)[0]
st_size = struct.unpack_from("<Q", data, soff + 0x20)[0]
shstr = data[st_off:st_off + st_size]
for i in range(shnum):
    off = shoff + i * shent
    nidx, typ = struct.unpack_from("<II", data, off)
    addr, soff2, size = struct.unpack_from("<QQQ", data, off + 0x10)
    e = shstr.find(b"\x00", nidx)
    nm = shstr[nidx:e].decode(errors="replace")
    secs.append((nm, typ, addr, soff2, size))
ro = next(s for s in secs if s[0] == ".rodata" and s[4] > 32)
rodata = data[ro[3]:ro[3] + ro[4]]

b64s = []
for i in range(len(rodata) - 44):
    dec = bytes(c ^ XOR_KEY[j % 8] for j, c in enumerate(rodata[i:i + 44]))
    try:
        t = dec.decode("ascii")
    except UnicodeDecodeError:
        continue
    if all(ch.isalnum() or ch in "+/" for ch in t):
        b64s.append((ro[2] + i, t))

print(f"[+] so 内 base64 候选: {len(b64s)} 个\n")


def des_dec(b64str, model):
    tmp = MD5.new((model * 2).encode()).digest()[:8]
    pad = "=" * ((4 - len(b64str) % 4) % 4)
    try:
        raw = base64.b64decode(b64str + pad)
    except Exception:
        return None
    c = DES.new(tmp, DES.MODE_CFB, iv=b"\xff" * 8, segment_size=64)
    pt = c.decrypt(raw)
    try:
        txt = pt.decode("ascii")
    except UnicodeDecodeError:
        return None
    return txt[:32] if HEX32.match(txt[:32]) else None


def permutations(b64_44):
    segs = [b64_44[i:i + 11] for i in range(0, 44, 11)]
    yield "直接", b64_44
    for perm in itertools.permutations(range(4)):
        yield f"perm{perm}", "".join(segs[i] for i in perm)


hits = []
for model in CANDIDATES:
    for addr, b in b64s:
        for label, s in permutations(b):
            h = des_dec(s, model)
            if h:
                hits.append((model, label, addr, h))
                print(f"  ★ model={model!r} {label} @0x{addr:x} → {h}")

if not hits:
    print("\n[!] 所有候选都失败")
    # 换思路: 枚举 MD5(model*2) 的可能明文 —— 不现实, 改为报告
    sys.exit(1)

print(f"\n[+] 共 {len(hits)} 个命中")
