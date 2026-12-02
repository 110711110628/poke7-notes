#!/usr/bin/env python3
"""
Precise emulation of the algorithm in libota_jni_Poke7_b.so, driven by the
disassembly.  No boox_unpack import.

Algorithm (as reconstructed from the AArch64 code):

nativeGetSecretKey / nativeGetIvParameter:
  - static buffer B at .bss+0x2e0 (key func) / .bss+0x320 (iv func), 0x40 bytes
  - if guard byte [0x3000+0x30d] (resp 0x34d) is 0 -> skip deobfuscation
  - else deobfuscate B in place:
        bytes B[0x00..0x0c] are XORed with single-byte constants:
            B[0] ^= 0x69 ; B[1] ^= 0x2b ; B[2] ^= 0x9b ; B[3] ^= 0xd2
            B[4] ^= 0xb4 ; B[5] ^= 0xd3 ; B[6] ^= 0xa5 ; B[7] ^= 0x5a
            B[8] ^= 0x69 ; B[9] ^= 0x2b ; B[10] ^= 0x9b ; B[11] ^= 0xd2
            B[12] ^= 0xb4
        and the 16-byte vectors:
            q1 = *(uint128*)&B[0]  ; q2 = *(uint128*)&B[16] ; q0 = *(uint128*)&0xa50
            v1 = q1 ^ q0 ; v0 = q2 ^ q0
            store v1 -> B[0..15], v0 -> B[16..31]
        (net effect: B[0..15] ^= mask, B[16..31] ^= mask, plus byte-wise tweak of
         B[0..12]; and the mask is the 16 bytes at 0xa50)
  - then it builds a std::string from B (the deobfuscated bytes) and calls
    reorganizeSecretKey / reorganizeIvParameter on it.

reorganizeSecretKey(s):
    n = len(s) / 4              (x21 = size >> 2)
    a = s.substr(0,      n)     (stack -0x20)
    b = s.substr(n,      n)     (sp+0x38)
    c = s.substr(2*n,    n)     (sp+0x20)
    d = s.substr(3*n,    n)     (sp+0x08)
    out = b + d + a + c          (append order per the disassembly)

reorganizeIvParameter(s):
    n = len(s) / 4
    a = s.substr(0,   n)
    b = s.substr(n,   n)
    c = s.substr(2*n, n)
    d = s.substr(3*n, n)
    out = a + b + c + d          (plain order!)

Wait -- need to verify the append order in each function from the disasm.

The result of these is then used as the "key"/"iv" source.  The known-answer
target from the task says:
    key = 15FE95CA2E2A6C8C90295BC30B79CDE2
    iv  = A1D1683C9E85296B4CE20B99732AC708
and mentions DES-CFB with key=MD5("Poke7Poke7")[:8].

This script will:
  1. emulate the deobfuscation on the .rodata bytes at 0xa60/0xa90 (the two
     32-byte blocks) plus reconstruct the 44-char base64 strings if they exist,
  2. search all plausible derivations for the expected key/iv.
"""
import struct, sys, hashlib, base64, itertools, re

SO = "/root/poke7_so/libota_jni_Poke7_b.so"
data = open(SO, "rb").read()

# --- section parse ---
e_shoff, = struct.unpack_from("<Q", data, 0x28)
e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 0x3a)
secs = []
for i in range(e_shnum):
    o = e_shoff + i*e_shentsize
    nm, ty, fl, ad, of, sz, lk, inf, al, es = struct.unpack_from("<IIQQQQIIQQ", data, o)
    secs.append(dict(nm=nm, ty=ty, addr=ad, off=of, size=sz, link=lk, info=inf, entsize=es))
shstr = secs[e_shstrndx]
st = data[shstr["off"]: shstr["off"]+shstr["size"]]
for s in secs:
    s["name"] = st[s["nm"]:st.index(b"\x00", s["nm"])].decode()
byname = {s["name"]: s for s in secs}

rod = byname[".rodata"]
rodata = data[rod["off"]: rod["off"]+rod["size"]]

print("rodata len", len(rodata), "addr 0x%x" % rod["addr"])
MASK16 = data[0xa50:0xa60]
print("MASK16 @0xa50 =", MASK16.hex())

# ------------------
# 1. Emulate the in-place deobfuscation of a 32-byte buffer.
# ------------------
# From disassembly of nativeGetSecretKey (buffer base = 0x3000+0x2e0):
#   ldp q1, q2, [x8]      -> q1 = B[0:16], q2 = B[16:32]
#   ldr q0, [0xa50]       -> q0 = MASK16
#   eor v1.16b, v1.16b, v0.16b   -> q1 ^= q0
#   eor v0.16b, v2.16b, v0.16b   -> q2 ^= q0
#   stp q1, q0, [x8]      -> store q1 -> B[0:16], q0(=q2^q0) -> B[16:32]
# Plus scalar eors on B[0..12] applied BEFORE the vector store (so they get
# overwritten by the vector store for B[0..15]... careful).
#
# Order in code (0x14d0-0x15a4):
#   scalar eors read B[0x20..0x2c] (= B[0..12]) and compute w0..w16
#   eor v1.16b, v1.16b, v0.16b     (q1 = B[0:16] ^ MASK16)
#   eor v0.16b, v2.16b, v0.16b     (q0 = B[16:32] ^ MASK16)
#   then strb w16..w3 to B[0x20..0x2c]  (B[0..12])   <- scalar writes happen AFTER
#   then stp q1, q0, [x8]  (B[0:16] = q1, B[16:32] = q0)
#
# NOTE: the strb of B[0..12] happen BEFORE `stp q1,q0` in program order?
# Actually looking at the listing:
#   00155c:  eor v1.16b, v1.16b, v0.16b
#   001560:  eor v0.16b, v2.16b, v0.16b
#   001564:  eor w1, w1, w4
#   001568:  eor w3, w3, w4
#   00156c:  strb w16, [x8, #0x20]
#   ...   (strb w17,w0,w2,w1,w13 -> offsets 0x21,0x22,0x23,0x24,0x25)
#   001584:  stp q1, q0, [x8]
#   001588:  strb w14, [x8, #0x26]
#   ...
#   0015a4:  strb wzr, [x8, #0x2d]
#
# So: strb for B[0x20..0x25] (=B[0..5]) happen BEFORE the stp q1,q0 which
# overwrites B[0..15].  Therefore the scalar results for offsets 0x20..0x25 are
# LOST (overwritten by q1).  The scalar results for offsets 0x26..0x2d
# (B[6..13]) happen AFTER the stp, so they survive.
#
# Hmm, that means only B[6..12] get the extra scalar XOR, and B[0..5] get it
# but then get clobbered by q1^mask.  Unless... the stp stores q1 (B[0..15]^mask)
# over the scalar-written B[0..5].  So final:
#    B[0..5]  = (orig_B[0..5] ^ MASK16[0..5])
#    B[6..12] = (orig_B[6..12] ^ MASK16[6..12]) ^ scalar_key
#    B[13..15]= (orig_B[13..15] ^ MASK16[13..15])
#    B[16..31]= orig_B[16..31] ^ MASK16[0..15]
#
# Wait, that's only if the store is really overwriting.  But note the scalar
# keys are derived from the ORIGINAL bytes (loaded before any store), so they
# are: w16 = B[0] ^ 0x69, w17 = B[1] ^ 0x2b, w0 = B[2] ^ 0x9b,
#      w2 = B[3] ^ 0xd2, w1 = B[4] ^ 0xb4, w13 = B[5] ^ 0xd3,
#      w14 = B[6] ^ 0xa5, w15 = B[7] ^ 0x5a, w9 = B[8] ^ 0x69,
#      w10 = B[9] ^ 0x2b, w11 = B[10] ^ 0x9b, w12 = B[11] ^ 0xd2,
#      w3 = B[12] ^ 0xb4
#
# Let me verify this hypothesis by checking whether the result is printable
# base64.  If the hypothesis is right, the deobfuscated 32 bytes should be
# printable ASCII forming base64 of the known 44-char strings.

MASK = MASK16[:8]  # 8-byte cycling mask per the task description

def emulate(bss32, scalar=True, order="stp_then_scalar"):
    b = bytearray(bss32)
    if not scalar:
        for i in range(32):
            b[i] ^= MASK16[i % 16]
        return bytes(b)
    # scalar values computed from ORIGINAL bytes
    keys = [0x69,0x2b,0x9b,0xd2,0xb4,0xd3,0xa5,0x5a,0x69,0x2b,0x9b,0xd2,0xb4]
    sc = [b[i] ^ keys[i] for i in range(13)]
    q1 = bytes(b[0:16][i] ^ MASK16[i] for i in range(16))
    q2 = bytes(b[16:32][i] ^ MASK16[i] for i in range(16))
    out = bytearray(32)
    out[0:16] = q1
    out[16:32] = q2
    # scalar writes to offsets 0x20..0x25 lost; 0x26..0x2c survive (B[6..12])
    for i in range(6, 13):
        out[i] = sc[i]
    out[13] = b[13] ^ MASK16[13]
    return bytes(out)

# candidate 32-byte blocks in .rodata
blocks = {}
for off in range(0, len(rodata)-31):
    b = rodata[off:off+32]
    r = emulate(b)
    if all(32 <= c < 127 for c in r):
        blocks[rod["addr"]+off] = (b, r)
        print("rodata+0x%x (abs 0x%x): deobf -> %r" % (off, rod["addr"]+off, r))
if not blocks:
    print("no printable 32-byte block found with scalar hypothesis; trying plain mask")
    for off in range(0, len(rodata)-31):
        b = rodata[off:off+32]
        r = bytes(x ^ MASK16[i % 16] for i, x in enumerate(b))
        if all(32 <= c < 127 for c in r):
            print("  abs 0x%x -> %r" % (rod["addr"]+off, r))
            blocks[rod["addr"]+off] = (b, r)

# ------------------
# 2. Print the whole .bss init? The .bss is NOBITS, so contents come from
#    .data.rel.ro/.data?  Actually the buffers at 0x32e0 / 0x3320 are in .bss
#    (0x32a0 + 0x18b8?).  .bss starts 0x32a0 size 0xb8 -> 0x32a0..0x3358.
#    0x32e0 is inside .bss.  Its initial value must be set at runtime by
#    __cxa_atexit-registered init (bl #0x15f0 / bl #0x1938).  Those are the
#    "init" functions we should disassemble!  They contain the literal source
#    of the two base64 strings.
# ------------------
print()
print("The two base64 blobs are built by the static init functions at 0x15f0")
print("(key) and 0x1938 (iv).  Disassembling them next.")

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)

def disasm(va, n=None):
    # .text 0x1000 off 0x1000, .plt 0x1b70 off 0x1b70
    off = va  # identity in this file
    code = data[off:off+ (n if n else 0x200)]
    out = []
    for ins in md.disasm(code, va):
        out.append("%06x:  %-10s %s" % (ins.address, ins.mnemonic, ins.op_str))
        if ins.mnemonic == "ret" and len(out) > 4:
            break
    return out

for nm, va in (("init_key_0x15f0", 0x15f0), ("init_iv_0x1938", 0x1938),
               ("helper_0x16a4", 0x16a4), ("helper_0x1c00", 0x1c00)):
    print()
    print("=" * 70)
    print("DISASM %s" % nm)
    print("=" * 70)
    for l in disasm(va):
        print("  " + l)

# also dump raw bytes of the init functions to look for immediate constants
for nm, va, ln in (("init_key_0x15f0", 0x15f0, 0x160), ("init_iv_0x1938", 0x1938, 0x160)):
    print()
    print("RAW bytes %s:" % nm)
    b = data[va:va+ln]
    for i in range(0, len(b), 16):
        print("  %06x: %s" % (va+i, " ".join("%02x" % c for c in b[i:i+16])))
