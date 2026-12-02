#!/usr/bin/env python3
"""
BOOX 固件一键砸开工具（BOOX_LINK / boox_unpack.py）

用法:
  # A) 已有 so（从设备 pull 来的）→ 提取 key → 解固件
  ./boox_unpack.py --so libota_jni.so --upx Poke7_4.2.3.upx --model Poke7 [--out-dir .]

  # B) 已有解密的 update.zip → 提取分区 → 找 so → 提取 key
  ./boox_unpack.py --zip update.zip --model Poke7

  # C) 只提取 key（打印 key/IV）
  ./boox_unpack.py --so libota_jni.so --model Poke7 --key-only

流程（已在 Poke6/Poke4/NoteX3Plus/P6ProC/Go7 五个样本验证）:
  1. so 的 .rodata 起始 16B = XOR key（692b9bd3b4d2a55a，全系通用）
  2. 紧随的混淆数据 XOR 循环解出明文：
     - 新代(28672B so)：32 字符 hex = upx key；下一段 = IV
     - 旧代(11704B so)：44 字符 base64（乱序）→ DES-CFB(MD5(model×2)[:8], ff*8, seg=64) → 32hex key
       key 段重排还原 s4s2s1s3 / IV 段 perm(3,0,1,2)
  3. update.upx = AES-128-CFB(key, iv, segment_size=128) 整体加密 → 解出标准 ZIP
"""
import argparse, base64, hashlib, itertools, os, re, struct, sys, zipfile, subprocess

XOR_KEY = bytes.fromhex("692b9bd3b4d2a55a")
HEX32 = re.compile(r"^[0-9A-Fa-f]{32}$")


def die(msg):
    print("[!] " + msg, file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------- ELF
def elf_sections(data):
    if data[:4] != b"\x7fELF":
        return []
    ei = data[4]
    if ei == 2:
        shoff = struct.unpack_from("<Q", data, 0x28)[0]
        shent = struct.unpack_from("<H", data, 0x3A)[0]
        shnum = struct.unpack_from("<H", data, 0x3C)[0]
        shstrndx = struct.unpack_from("<H", data, 0x3E)[0]
        fmt = "<Q"
    else:
        shoff = struct.unpack_from("<I", data, 0x28)[0]
        shent = struct.unpack_from("<H", data, 0x2E)[0]
        shnum = struct.unpack_from("<H", data, 0x30)[0]
        shstrndx = struct.unpack_from("<H", data, 0x32)[0]
        fmt = "<I"
    sh_off = shoff + shstrndx * shent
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


# ---------------------------------------------------------------- 提取 key
def des_dec(b64str, model):
    from Crypto.Cipher import DES
    from Crypto.Hash import MD5
    tmp = MD5.new((model * 2).encode()).digest()[:8]
    pad = "=" * ((4 - len(b64str) % 4) % 4)
    raw = base64.b64decode(b64str + pad)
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


def extract_keys(so_path, model):
    """返回 (key_hex, iv_hex)"""
    data = open(so_path, "rb").read()
    secs = elf_sections(data)
    ro = next((s for s in secs if s[0] == ".rodata" and s[4] > 32), None)
    if not ro:
        die("so 里没有 .rodata")
    addr, off, size = ro[2], ro[3], ro[4]
    rodata = data[off:off + size]
    print(f"[+] so {len(data)}B, .rodata @0x{addr:x} size={size}")

    # ① 新代：XOR 直出 32 hex
    hexes = []
    for i in range(len(rodata) - 32):
        dec = bytes(c ^ XOR_KEY[j % 8] for j, c in enumerate(rodata[i:i + 32]))
        try:
            t = dec.decode("ascii")
        except UnicodeDecodeError:
            continue
        if HEX32.match(t):
            hexes.append((addr + i, t))

    # ② 旧代：XOR 出 44 字符 base64 → DES
    b64s = []
    for i in range(len(rodata) - 44):
        dec = bytes(c ^ XOR_KEY[j % 8] for j, c in enumerate(rodata[i:i + 44]))
        try:
            t = dec.decode("ascii")
        except UnicodeDecodeError:
            continue
        if all(ch.isalnum() or ch in "+/" for ch in t):
            b64s.append((addr + i, t))

    found = []
    for a, t in hexes:
        print(f"[+] 新代 hex @0x{a:x}: {t}")
        found.append(t)
    for a, t in b64s:
        print(f"[+] 旧代 b64 @0x{a:x}: {t}")
        for label, s in permutations(t):
            h = des_dec(s, model)
            if h:
                print(f"    → DES({label}) = {h}")
                found.append(h)

    # 去重保序
    uniq = []
    for h in found:
        if h not in uniq:
            uniq.append(h)
    if len(uniq) >= 2:
        return uniq[0], uniq[1]
    if len(uniq) == 1:
        return uniq[0], None
    return None, None


# ---------------------------------------------------------------- 解密 upx
def decrypt_upx(upx_path, key_hex, iv_hex, out_path):
    from Crypto.Cipher import AES
    kb = bytes.fromhex(key_hex)
    ivb = bytes.fromhex(iv_hex) if iv_hex else b"\x00" * 16
    c = AES.new(kb, AES.MODE_CFB, iv=ivb, segment_size=128)
    with open(upx_path, "rb") as fin, open(out_path, "wb") as fout:
        while True:
            chunk = fin.read(1 << 20)
            if not chunk:
                break
            fout.write(c.decrypt(chunk))
    # 校验
    with open(out_path, "rb") as f:
        head = f.read(4)
    if head != b"PK\x03\x04":
        die(f"解密结果不是 ZIP（头 {head.hex()}）——key/iv 不对")
    print(f"[+] 解密成功 → {out_path}")


def main():
    ap = argparse.ArgumentParser(description="BOOX 固件一键砸开")
    ap.add_argument("--so", help="libota_jni.so 路径")
    ap.add_argument("--upx", help="加密的 update.upx")
    ap.add_argument("--zip", help="已解密的 update.zip")
    ap.add_argument("--model", required=True, help="机型名，如 Poke7")
    ap.add_argument("--out-dir", default=".")
    ap.add_argument("--key-only", action="store_true")
    args = ap.parse_args()

    so = args.so
    # 若给了 zip，先解出 system.img 和 so
    if args.zip and not so:
        z = zipfile.ZipFile(args.zip)
        print("[+] zip 条目:", z.namelist())
        payload = next((n for n in z.namelist() if "payload" in n.lower()), None)
        if not payload:
            die("zip 里没有 payload.bin")
        outdir = os.path.join(args.out_dir, "parts")
        os.makedirs(outdir, exist_ok=True)
        pl = os.path.join(outdir, "payload.bin")
        if not os.path.exists(pl):
            print("[+] 提取 payload.bin ...")
            with open(pl, "wb") as f:
                f.write(z.read(payload))
        pd = os.path.join(outdir, "dump")
        if not os.path.exists(os.path.join(pd, "system.img")):
            print("[+] payload_dumper ...")
            subprocess.run(["python3", "payload_dumper.py", pl, "--out", pd],
                           check=False, timeout=3600)
        sysimg = os.path.join(pd, "system.img")
        if os.path.exists(sysimg):
            so = os.path.join(pd, "libota_jni.so")
            subprocess.run(["bash", "-c",
                            f"debugfs -R 'dump /system/lib64/libota_jni.so {so}' {sysimg} 2>/dev/null"],
                           check=False, timeout=600)
            print(f"[+] so → {so} ({os.path.getsize(so) if os.path.exists(so) else '缺'}B)")

    if not so:
        die("需要 --so 或 --zip")
    if not os.path.exists(so):
        die(f"找不到 {so}")

    key_hex, iv_hex = extract_keys(so, args.model)
    if not key_hex:
        die("未能从 so 提取 key（机型名可能不对）")
    print(f"\n[★] key = {key_hex}")
    print(f"[★] IV  = {iv_hex}")

    if args.key_only:
        return
    if not args.upx:
        return

    os.makedirs(args.out_dir, exist_ok=True)
    out_zip = os.path.join(args.out_dir, os.path.basename(args.upx) + ".zip")
    decrypt_upx(args.upx, key_hex, iv_hex, out_zip)
    z = zipfile.ZipFile(out_zip)
    print("[+] zip 条目:", z.namelist())


if __name__ == "__main__":
    main()
