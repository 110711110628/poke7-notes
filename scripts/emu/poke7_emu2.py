#!/usr/bin/env python3
"""
Faithful re-implementation of libota_jni_Poke7_b.so's key/IV derivation,
reconstructed purely from the AArch64 disassembly.  No boox_unpack import.

CONTROL FLOW of nativeGetSecretKey (vaddr 0x13f4, 508 bytes):

  0x13f4  prologue; x19 = env (JNIEnv*)
  0x1418  x8 = &guard_key (0x3000+0x2b8)
  0x1420  ldarb w8,[x8]        ; load guard flag
  0x1424  tbz  w8,#0, 0x14a4   ; if guard == 0 -> slow path (init)
          --- fast path (guard already initialized) ---
  0x1428  x0 = &result_string (0x3000+0x2a0)
  0x1430  x8 = &tmp (sp+0x10)   ; local std::string
  0x143c  x21 = sp+0x10
  0x1440  bl  0x1bf0 = reorganizeSecretKey(std::string const&)
  0x1444  ldr x8,[x19]          ; env->functions
  0x1454  ldr x8,[x8,#0x538]    ; env->functions->NewStringUTF
  0x1464  blr x8                ; return env->NewStringUTF(result)
  ...
          --- slow path ---
  0x14a4  x0 = &guard_key
  0x14ac  bl  0x1c00 = __cxa_guard_acquire
  0x14b0  cbz w0, 0x1428        ; another thread got there first -> fast path
  0x14b8  bl  0x15f0 = init_key()      <-- static init of the key blob
  0x14bc  x8 = 0x3000
  0x14c0  ldrb w8,[x8,#0x30d]   ; x8 = 0x3000 -> [0x330d] = flag
  0x14c4  cbz w8, 0x15a8        ; flag == 0 -> skip deobfuscation
  0x14c8  x8 = 0x3000+0x2e0    ; the 45-byte key buffer
  ...     deobfuscate in place ...
  0x15a8  x20 = &result_string (0x3000+0x2a0)
  0x15b4  x1  = &key buffer    (0x3000+0x2e0)
  0x15bc  bl  0x16a4 = string_ctor(&result_string, &key_buffer)
  0x15c0  adrp x0,#0x2000 ; ldr x0,[x0,#0x208]   ; x0 = *(0x2008)
  0x15c8  adrp x2,#0x2000 ; add x2,x2,#0
  0x15d0  mov x1,x20
  0x15d4  bl  0x1c10 = __cxa_atexit(void(*)(void*), void*, void*)
  0x15d8  x0 = &guard_key ; bl 0x1c20 = __cxa_guard_release
  0x15e8  b   0x1428           ; -> fast path (reorganize + NewStringUTF)

  Hmm wait: __cxa_atexit(x0=*(0x2008), x1=result_string_ptr, x2=0).
  *(0x2008) == 0x1010 == the small trampoline `b #0x100c; ret` -> i.e. a
  no-op destructor.  So __cxa_atexit registers a no-op.  Fine.

  IMPORTANT: the deobfuscation (0x14c8..0x15a4) modifies the key buffer AFTER
  init_key() filled it, and the string at 0x3000+0x2a0 is then built from the
  DEOBFUSCATED buffer.  Then the fast path calls reorganizeSecretKey on that
  string.

  Note: the flag byte at 0x330d is set by... we need to see.  It is checked
  with cbz -> skip.  So if the flag is 0 the buffer is used as-is (still the
  obfuscated .rodata content).  Since init_key() just copies the raw bytes and
  sets [buf+0x2d]=1 (via 0x19ec), and the flag at 0x330d is a separate byte
  in .bss (0x330d is inside the key buffer region 0x32e0..0x330d? 0x32e0+0x2d =
  0x330d -- EXACTLY the flag byte!).

  YES: buffer = 0x32e0, length 45 -> last byte at 0x32e0+0x2c = 0x330c, and
  0x2d -> 0x330d.  And 0x19ec does `strb w8, [x0,#0x2d]` with w8=1 AFTER
  copying bytes 0..0x2c.  So the flag byte IS buffer[0x2d] = 1.

  So: init_key() copies 45 bytes (0..0x2c) and sets byte[0x2d] = 1.
  Then the JNI function sees byte[0x2d] != 0 -> performs the deobfuscation.

  The deobfuscation writes:
    strb w16,[x8,#0x20] .. strb w13,[x8,#0x25]   (bytes 0..5)  -- BEFORE stp
    stp  q1, q0, [x8]                             (bytes 0..31) -- OVERWRITES 0..5
    strb w14,[x8,#0x26] .. strb w3,[x8,#0x2c]     (bytes 6..12) -- AFTER stp
    strb wzr,[x8,#0x2d]                           (byte 13 = 0)

  => final buffer content:
       buf[0..5]   = orig[0..5]   ^ M[0..5]
       buf[6..12]  = orig[6..12]  ^ M[6..12] ^ scalar[6..12]
       buf[13]     = 0
       buf[14..31] = orig[14..31] ^ M[14..31]
       buf[32..44] = orig[32..44]   (untouched)
  where M = 16 bytes at 0xa50 and scalar[i] = orig[i] ^ KEYCONST[i].

  Hmm, but that leaves buf[14..44] = orig ^ M for 14..31 and raw for 32..44,
  which gave non-printable output earlier.  That contradicts the expectation
  that the result is a 44-char base64 string.

  Let me re-read the vector store: `stp q1, q0, [x8]`.
  q1 = B[0..15] ^ M ; q0 = B[16..31] ^ M.
  stp stores q1 at [x8+0] and q0 at [x8+16].  So B[0..15] = orig^M, B[16..31] = orig^M.

  BUT WAIT. The scalar strb at 0x20..0x25 happen BEFORE the stp in the listing,
  but they store into the SAME memory the stp then overwrites.  Unless... the
  compiler reordered.  Actually the compiler CANNOT reorder stores to the same
  memory.  The listing order is the actual execution order.  So yes, bytes
  0..5 scalar results ARE clobbered.

  Hmm, but that yields garbage.  So maybe I have the byte->offset mapping wrong.
  x8 = 0x3000+0x2e0.  [x8, #0x20] = 0x3000+0x300 = 0x3300 = buffer + 0x20.  Yes.

  Let me just brute-force: find which combination of (mask application range,
  scalar application range) yields a printable 44-char base64 string for the
  key blob.  That will tell me the real semantics.

  Actually — hold on. Let me reconsider `ldp q1, q2, [x8]`.  This loads q1 from
  [x8+0] and q2 from [x8+16].  Then:
      eor v1.16b, v1.16b, v0.16b    -> q1 = q1 ^ q0(M)
      eor v0.16b, v2.16b, v0.16b    -> q0 = q2 ^ q0(M)
      stp q1, q0, [x8]              -> [x8+0]=q1, [x8+16]=q0
  Yes as I said.

  And q0 (M) was loaded by `ldr q0, [x9, #0xa50]` with x9 = 0 (adrp x9,#0).
  Note: adrp x9, #0 at 0x14e8 gives x9 = 0 (page-aligned 0), then ldr q0,[x9,#0xa50]
  -> absolute address 0xa50.  Correct.

  OK so let's brute force.  Also possible: the scalar constants are NOT
  orig^K but are the *final* desired bytes, i.e. the code sets buf[i] = orig[i]^K
  where K makes it printable.  Since orig bytes are the raw .rodata bytes, and
  buf[0..5] gets clobbered anyway, only buf[6..12] get the scalar treatment.

  Let me brute force over: for each of the 45 output positions, decide
  "mask applied" / "scalar applied" / "raw", and find the assignment that
  yields printable ASCII for all 45 bytes (or 44 + NUL).

  Better: do it per byte.  For each output byte i, we know:
    - candidate A: orig[i] ^ M[i%16]
    - candidate B: orig[i] ^ M[i%16] ^ scalarK[i]   (for i in 0..12)
    - candidate C: orig[i] ^ scalarK[i]
    - candidate D: orig[i]
  Find which combination makes ALL bytes printable base64.
"""
import struct, itertools, hashlib, base64

data = open("/root/poke7_so/libota_jni_Poke7_b.so", "rb").read()

rodata = data[0xa50:0xa50+106]
M = data[0xa50:0xa60]
KEY_OFF, IV_OFF = 0x10, 0x3d
blob_key = rodata[KEY_OFF:KEY_OFF+45]
blob_iv  = rodata[IV_OFF:IV_OFF+45]

SCALAR = {0:0x69,1:0x2b,2:0x9b,3:0xd2,4:0xb4,5:0xd3,6:0xa5,7:0x5a,
          8:0x69,9:0x2b,10:0x9b,11:0xd2,12:0xb4}

B64CHARS = set(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=")

def printable(b):
    return all(c in B64CHARS for c in b)

print("="*78)
print("BRUTE FORCE: which byte-transform reproduces the 44-char base64 strings?")
print("="*78)
for tag, blob in (("KEY", blob_key), ("IV", blob_iv)):
    print()
    print("--- %s blob (45 bytes) ---" % tag)
    # per-byte options
    opts = []
    for i in range(45):
        o = blob[i]
        cands = {}
        if i < 16:
            cands["raw^M"] = o ^ M[i]
        else:
            cands["raw^M16"] = o ^ M[i % 16]
        cands["raw"] = o
        if i in SCALAR:
            cands["raw^M^K"] = (o ^ (M[i % 16] if i < 16 else M[i % 16])) ^ SCALAR[i]
            cands["raw^K"] = o ^ SCALAR[i]
        opts.append(cands)
    # find combination where all printable; use constraint propagation
    choices = []
    for i in range(45):
        good = [v for v in opts[i].values() if v in B64CHARS]
        choices.append(good)
        if not good:
            print("  byte %d: no printable option (0x%02x)" % (i, blob[i]))
    if all(choices):
        # print the union of plausible
        print("  all 45 bytes have printable options")
        # Show the "raw^M16" and "raw^M^K" strings
        for label, fn in (("raw^M", lambda i,o: o ^ M[i % 16]),
                          ("raw^M^K", lambda i,o: (o ^ M[i % 16]) ^ SCALAR.get(i,0)),
                          ("raw", lambda i,o: o)):
            s = bytes(fn(i, blob[i]) for i in range(45))
            ok = printable(s[:44])
            print("   %-8s -> %-46r printable44=%s" % (label, s, ok))
    # brute force small search: try all 2^n for first 14 bytes using 'raw^M' vs 'raw^M^K'
    print("  --- per-byte search restricted to {raw^M, raw^M^K} for i<13, {raw^M,raw} else ---")
    sol = None
    def bt(i, acc):
        global sol
        if sol: return
        if i == 45:
            if printable(bytes(acc)):
                sol = list(acc)
            return
        o = blob[i]
        cand = []
        cand.append(o ^ M[i % 16])
        if i in SCALAR:
            cand.append((o ^ M[i % 16]) ^ SCALAR[i])
        cand.append(o)
        for c in cand:
            if c in B64CHARS:
                acc.append(c)
                bt(i+1, acc)
                acc.pop()
                if sol: return
    bt(0, [])
    if sol:
        print("   FOUND printable 45B: %r" % bytes(sol))
        print("   first44: %r" % bytes(sol[:44]))
    else:
        print("   no printable solution found")

# ---------------- Now the real, instruction-faithful emulation ----------------
print()
print("="*78)
print("INSTRUCTION-FAITHFUL EMULATION")
print("="*78)

def deobf_faithful(blob45):
    b = bytearray(blob45)
    scal = {i: (b[i] ^ SCALAR[i]) for i in SCALAR}   # computed from ORIGINAL bytes
    q0 = M
    q1 = bytes(b[0+i] ^ q0[i] for i in range(16))
    q2 = bytes(b[16+i] ^ q0[i] for i in range(16))
    # scalar stores to 0x20..0x25 (buf[0..5]) then stp overwrites buf[0..15]
    for i in range(0, 6):
        b[i] = scal[i]
    for i in range(16):
        b[i] = q1[i]
    for i in range(16):
        b[16+i] = q2[i]
    # scalar stores to 0x26..0x2c (buf[6..12]) AFTER the stp -> they survive
    for i in range(6, 13):
        b[i] = scal[i]
    b[13] = 0     # strb wzr, [x8,#0x2d]
    return bytes(b)

for tag, blob in (("KEY", blob_key), ("IV", blob_iv)):
    r = deobf_faithful(blob)
    print("%s faithful deobf: %s" % (tag, r.hex()))
    print("   text: %r" % r)
    z = r.find(b"\x00")
    print("   c-string(%d): %r" % (z, r[:z]))
