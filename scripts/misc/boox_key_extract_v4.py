#!/usr/bin/env python3
"""
BOOX upx key 提取器 v4 —— 2026-11-26（Go7 新代 + Poke6/Poke4 旧代 双验证）

【旧代算法（Android 10 及以下 / Poke4-Poke6 等）】
  1. so 的 .rodata 起始 16B = XOR key (692b9bd3b4d2a55a 全系通用)
  2. 紧随的 45B = 混淆数据 → XOR 循环 → 44 字符 base64（DES 加密串的重排）
  3. 重排还原：存储序 = s4+s2+s1+s3 → 正确序 = s1+s2+s3+s4
  4. DES-CFB 解密(tmpKey=MD5(model×2)[:8], iv=ff*8, seg=64) → 32hex key + "\n"
  5. 下一段 45B 同法 → IV

【新代算法（Android 11+ / Go7 等）】
  .rodata 起始 16B = XOR key，其后 33B 混淆数据 → XOR → 32hex key（直接）
  下一段 33B → IV

用法:
  ./boox_key_extract.py <so> <model> [upx]
"""
import sys, struct, re, hashlib
from base64 import b64decode

XOR_KEY = bytes.fromhex("692b9bd3b4d2a55a")
SENTINEL = 0x69
HEX32 = re.compile(r"^[0-9A-Fa-f]{32}$")
B64_44 = re.compile(r"^[A-Za-z0-9+/]{44}$")


def sections(data):
    ei = data[4]
    if ei == 2:
        shoff = struct.unpack_from("<Q", data, 0x28)[0]
        shent = struct.unpack_from("<H", data, 0x3A)[0]
        shnum = struct.unpack_from("<H", data, 0x3C)[0]
        shstrndx = struct.unpack_from("<H", data, 0x3E)[0]
    else:
        shoff = struct.unpack_from("<I", data, 0x28)[0]
        shent = struct.unpack_from("<H", data, 0x2E)[0]
        shnum = struct.unpack_from("<H", data, 0x30)[0]
        shstrndx = struct.unpack_from("<H", data, 0x32)[0]
    sh_off = shoff + shstrndx * shent
    fmt = "<Q" if ei == 2 else "<I"
    st_off = struct.unpack_from(fmt, data, sh_off + 0x18)[0]
    st_size = struct.unpack_from(fmt, data, sh_off + 0x20)[0]
    shstr = data[st_off:st_off + st_size]

    def nm(i):
        e = shstr.find(b"\x00", i)
        return shstr[i:e].decode(errors="replace")

    out = []
    for i in range(shnum):
        off = shoff + i * shent
        nidx, typ = struct.unpack_from("<II", data, off)
        if ei == 2:
            addr, soff, size = struct.unpack_from("<QQQ", data, off + 0x10)
        else:
            addr, soff, size = struct.unpack_from("<III", data, off + 0x0C)
        out.append((nm(nidx), typ, addr, soff, size))
    return out


def xor44(raw):
    """45 字节 → 44 字符明文（前 32 循环 XOR，第 33~44 继续循环 XOR）"""
    return bytes(c ^ XOR_KEY[j % 8] for j, c in enumerate(raw[:44]))


def xor32(raw):
    """33 字节 → 32 字符明文（前 32 循环 XOR）"""
    return bytes(c ^ XOR_KEY[j % 8] for j, c in enumerate(raw[:32]))


def des_dec(b64str, model):
    from Crypto.Cipher import DES
    from Crypto.Hash import MD5
    tmp = MD5.new((model * 2).encode()).digest()[:8]
    pad = "=" * ((4 - len(b64str) % 4) % 4)
    raw = b64decode(b64str + pad)
    c = DES.new(tmp, DES.MODE_CFB, iv=b"\xff" * 8, segment_size=64)
    pt = c.decrypt(raw)
    try:
        txt = pt.decode("ascii")
    except UnicodeDecodeError:
        return None
    return txt[:32] if HEX32.match(txt[:32]) else None


def reorder_to_correct(b64_44):
    """存储序 s4+s2+s1+s3 → 正确序 s1+s2+s3+s4"""
    s = [b64_44[i:i + 11] for i in range(0, 44, 11)]
    # 存储: [s4, s2, s1, s3]
    return s[2] + s[1] + s[3] + s[0]


def analyze(so_path, model):
    data = open(so_path, "rb").read()
    secs = sections(data)
    ro = next((s for s in secs if s[0] == ".rodata" and s[4] > 32), None)
    if not ro:
        print("[!] 无 .rodata"); return []
    addr, off, size = ro[2], ro[3], ro[4]
    ro_data = data[off:off + size]
    print(f"[+] so {len(data)}B, .rodata @0x{addr:x} size={size}")

    keys = []
    # 旧代：44 base64
    b64s = []
    for i in range(len(ro_data) - 44):
        dec = xor44(ro_data[i:i + 45])
        try:
            t = dec.decode("ascii")
        except UnicodeDecodeError:
            continue
        if B64_44.match(t[:44]):
            b64s.append((addr + i, t[:44]))
    for a, b in b64s:
        print(f"    [B64] @0x{a:x}: {b}")
        # 两种解读：直接 DES / 先重排再 DES
        for label, s in (("直接", b), ("重排", reorder_to_correct(b))):
            h = des_dec(s, model)
            if h:
                print(f"         → DES({label}, model={model}) = {h}")
                keys.append(h)
                break
    # 新代：32 hex
    for i in range(len(ro_data) - 32):
        dec = xor32(ro_data[i:i + 33])
        try:
            t = dec.decode("ascii")
        except UnicodeDecodeError:
            continue
        if HEX32.match(t[:32]):
            print(f"    [HEX] @0x{addr+i:x}: {t[:32]}")
            keys.append(t[:32])
    print(f"[+] 候选 key {len(keys)}: {keys}")
    return keys


def verify(key_hex, iv_hex, upx_path):
    from Crypto.Cipher import AES
    kb = bytes.fromhex(key_hex)
    ivb = bytes.fromhex(iv_hex) if iv_hex else b"\x00" * 16
    ct = open(upx_path, "rb").read(16)
    pt = AES.new(kb, AES.MODE_CFB, iv=ivb, segment_size=128).decrypt(ct)
    ok = pt[:4] == b"PK\x03\x04"
    print(f"[{'★★★ 解密成功' if ok else '× 失败'}] {pt.hex()}")
    return ok


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(1)
    model = sys.argv[2]
    upx = sys.argv[3] if len(sys.argv) > 3 else None
    keys = analyze(sys.argv[1], model)
    if upx and len(keys) >= 2:
        print(f"\n[试] key={keys[0]} iv={keys[1]}")
        verify(keys[0], keys[1], upx)
    elif upx and len(keys) == 1:
        print(f"\n[试] key={keys[0]} (IV 缺省)")
        verify(keys[0], None, upx)
