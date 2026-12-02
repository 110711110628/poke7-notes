#!/bin/bash
cd /root/fw
KEY="DFEA378BF727024CD7121DCD5856228C"
IV="1B534CD3E821247C8BD39D4AF0301DAA"
mkdir -p /root/fw/try
echo "=== 用 Go7 的 key 试解 Poke7_4.2.3.upx ==="
python3 - "$KEY" "$IV" <<'PYEOF'
import sys
from Crypto.Cipher import AES
key, iv = sys.argv[1], sys.argv[2]
for upx in ("Poke7_4.2.3.upx", "Go7_4.3.1.upx", "Poke6_3.5.4.upx", "Go6_2_4.2.2.upx"):
    try:
        kb = bytes.fromhex(key); ivb = bytes.fromhex(iv)
        c = AES.new(kb, AES.MODE_CFB, iv=ivb, segment_size=128)
        with open(upx, "rb") as fin:
            head = c.decrypt(fin.read(64))
        ok = head[:4] == b"PK\x03\x04"
        print(f"  {upx:24s} -> head={head[:4].hex()} {'★ ZIP 命中!' if ok else '不匹配'}")
    except Exception as e:
        print(f"  {upx}: {e}")
PYEOF

echo
echo "=== 用 Poke6 的 key 试解 Poke7_4.2.3.upx ==="
python3 - "DFA1B679E1089011FEB9C8455AD7E1D5" "83BF5F0F69A76D42D742E044EA1BDACF" <<'PYEOF'
import sys
from Crypto.Cipher import AES
key, iv = sys.argv[1], sys.argv[2]
for upx in ("Poke7_4.2.3.upx", "Go7_4.3.1.upx"):
    try:
        kb = bytes.fromhex(key); ivb = bytes.fromhex(iv)
        c = AES.new(kb, AES.MODE_CFB, iv=ivb, segment_size=128)
        with open(upx, "rb") as fin:
            head = c.decrypt(fin.read(64))
        ok = head[:4] == b"PK\x03\x04"
        print(f"  {upx:24s} -> head={head[:4].hex()} {'★ ZIP 命中!' if ok else '不匹配'}")
    except Exception as e:
        print(f"  {upx}: {e}")
PYEOF

echo
echo "=== Go7 的 IV 顺序也试一下(IV/key 互换) ==="
python3 - <<'PYEOF'
from Crypto.Cipher import AES
for upx in ("Poke7_4.2.3.upx", "Go7_4.3.1.upx"):
    for kn, ivn in (("DFEA378BF727024CD7121DCD5856228C","1B534CD3E821247C8BD39D4AF0301DAA"),
                    ("1B534CD3E821247C8BD39D4AF0301DAA","DFEA378BF727024CD7121DCD5856228C")):
        try:
            c = AES.new(bytes.fromhex(kn), AES.MODE_CFB, iv=bytes.fromhex(ivn), segment_size=128)
            with open(upx,"rb") as f: head=c.decrypt(f.read(64))
            if head[:4]==b"PK\x03\x04":
                print(f"  ★ {upx} key={kn[:8]}.. iv={ivn[:8]}.. → ZIP 命中!")
        except Exception as e:
            pass
print("  (互换组合测完)")
PYEOF
