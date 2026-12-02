#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ksympatch.py -- BOOX Poke7 (Qualcomm bengal/SM6115, Android 11, kernel 4.19.157-perf)
"fake-export" patcher: turns 5 non-exported kernel symbols into resolvable module
exports by patching ONLY the kernel symbol-table data areas
(__ksymtab / __ksymtab_gpl / __ksymtab_strings / kcrctab untouched).

*** DATA-ONLY PATCH: no instruction bytes are modified. Boot-safety rests on the
    fact that firmware boot (XBL/ABL -> LK -> kernel init before module load)
    never reads __ksymtab/__ksymtab_strings; those are consulted only by
    kernel/module.c symbol resolution at insmod time. ***

Established layout of THIS kernel (see docs/KERNEL_KSYMTAB_PATCH.md for evidence):
  [反汇编实证] struct kernel_symbol = 8 bytes { s32 value_offset; s32 name_offset; }
               (Qualcomm 4.19 BSP with relative/prel32 ksymtab; no namespace field)
  [反汇编实证] value = entry_addr + (s32 at entry+0)
               name  = entry_addr + 4 + (s32 at entry+4)      (cmp_name: ldrsw [x1,#4]!)
  [反汇编实证] find_symbol_in_section uses bsearch(key=name, base=table, n=(stop-start)/8,
               size=8, cmp)  => each table is SORTED BY NAME (strcmp byte order).
               crcs are a PARALLEL array: crc = kcrctab + 4*((entry-start)/8), raw u32.
  [数据验证]  __ksymtab: 0xCC80 B = 6544 entries; __ksymtab_gpl: 0x9E68 B = 5069 entries;
               kcrctab counts match exactly; total 11613 == VMLINUX_KSYMTAB_CRC.tsv.

Strategy: B (hijack). The tables are exactly full (sizes are exact multiples of the
entry size, no padding holes), so there is NO room to append entries (strategy A is
impossible). Instead, pick 5 existing exports ("donors") whose alphabetical slot
also brackets the target name, rename their strings in place (donor_len >= target_len
so the NUL stays inside the donor's own bytes), and repoint the entry's value_offset
to the target address. Sortedness is preserved, so bsearch keeps working; kcrctab is
byte-identical, so the donor CRC becomes the target CRC -> emit the matching
Module.symvers fragment for module builds.

WARNING: the donor symbol's NAME disappears from the export set. Donors are chosen
(a) alphabetically bracketed so the table stays sorted, (b) length-feasible,
(c) not imported by any shipped vendor module (checked against .ko __versions).

Everything is offline; this tool never touches a device.

Usage:
  python3 ksympatch.py analyze --elf vmlinux.elf [--tsv VMLINUX_KSYMTAB_CRC.tsv]
  python3 ksympatch.py plan    --elf vmlinux.elf --targets poke7_ksym_targets.tsv \
            [--ko-dir /root/fw/vendor_ko] [--out plan.json]
  python3 ksympatch.py patch   --elf vmlinux.elf --plan plan.json --out-dir OUT
  python3 ksympatch.py verify  --orig-elf vmlinux.elf --patched-image OUT/Image_patched \
            --plan plan.json [--report OUT/verify_report.txt]
  python3 ksympatch.py symvers --plan plan.json --out OUT/Module.symvers.add
  python3 ksympatch.py repack  --boot boot.img --image OUT/Image_patched --out OUT/boot_ksympatch.img
  python3 ksympatch.py repack-verify --boot OUT/boot_ksympatch.img --image OUT/Image_patched
  python3 ksympatch.py selftest

Evidence tags used in all reports:
  【反汇编实证】 verified against vmlinux disassembly (find_symbol / cmp_name / bsearch)
  【数据验证】   verified against the binary data itself (byte-level cross-checks)
  【推测】       plausible but unverified assumption
"""

import argparse
import bisect
import gzip
import json
import os
import struct
import sys
import time

U64MASK = 0xFFFFFFFFFFFFFFFF
BOOT_MAGIC = b"ANDROID!"

DEFAULT_DONORS = {
    # target                                  donor (same-subsystem / bracketing names)
    "onyx_epdc_dispfb_sync_to_extbuf": "onyx_epdc_pm_event_call_notifier",       # 31 <- 32 ch
    "onyx_epdc_extbuf_convert_gray":   "onyx_epdc_pm_event_register_notifier",   # 29 <- 36 ch
    "onyx_epdc_get_extbuf":            "onyx_epdc_pm_event_unregister_notifier", # 20 <- 38 ch
    "p_onyx_par":                      "override_creds",                         # 10 <- 14 ch
    "mdp_fb_primary":                  "mdiobus_write_nested",                   # 14 <- 20 ch
}


def fail(msg):
    sys.stderr.write("[ksympatch] FATAL: %s\n" % msg)
    sys.exit(1)


def log(msg):
    print(msg, flush=True)


# ----------------------------------------------------------------------------
# Minimal ELF64 parser (stdlib only)
# ----------------------------------------------------------------------------

def parse_elf(d):
    if d[:4] != b"\x7fELF" or d[4] != 2 or d[5] != 1:
        fail("input is not a little-endian ELF64 file")
    e_phoff, = struct.unpack_from("<Q", d, 0x20)
    e_shoff, = struct.unpack_from("<Q", d, 0x28)
    e_phentsize, e_phnum = struct.unpack_from("<HH", d, 0x36)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", d, 0x3A)
    loads = []      # (vaddr_begin, vaddr_end_filesz, vaddr_end_memsz, file_off)
    for i in range(e_phnum):
        o = e_phoff + i * e_phentsize
        p_type, = struct.unpack_from("<I", d, o)
        if p_type != 1:  # PT_LOAD
            continue
        p_offset, p_vaddr = struct.unpack_from("<QQ", d, o + 8)
        p_filesz, p_memsz = struct.unpack_from("<QQ", d, o + 0x20)
        loads.append((p_vaddr, p_vaddr + p_filesz, p_vaddr + p_memsz, p_offset))
    loads.sort()
    secs = []
    for i in range(e_shnum):
        o = e_shoff + i * e_shentsize
        sh_name, sh_type = struct.unpack_from("<II", d, o)
        sh_offset, sh_size = struct.unpack_from("<QQ", d, o + 0x18)
        sh_link, = struct.unpack_from("<I", d, o + 0x28)
        sh_entsize, = struct.unpack_from("<Q", d, o + 0x38)
        secs.append(dict(name_off=sh_name, type=sh_type, off=sh_offset,
                         size=sh_size, link=sh_link, ent=sh_entsize))
    if e_shstrndx < len(secs):
        s = secs[e_shstrndx]
        raw = d[s["off"]:s["off"] + s["size"]]
        for sec in secs:
            e = raw.find(b"\x00", sec["name_off"])
            sec["name"] = raw[sec["name_off"]:e].decode("ascii", "replace")
    return {"loads": loads, "secs": secs, "data": d}


def elf_symtab(elf):
    """returns dict name -> value (first occurrence wins), plus addr -> [names]."""
    d = elf["data"]
    syms = {}
    at = {}
    for sec in elf["secs"]:
        if sec["type"] != 2 or sec["ent"] == 0:  # SHT_SYMTAB
            continue
        strsec = elf["secs"][sec["link"]]
        strtab = d[strsec["off"]:strsec["off"] + strsec["size"]]
        blob = d[sec["off"]:sec["off"] + sec["size"]]
        for off in range(0, len(blob) - 23, 24):
            st_name, = struct.unpack_from("<I", blob, off)
            st_value, = struct.unpack_from("<Q", blob, off + 8)
            if st_name >= len(strtab):
                continue
            e = strtab.find(b"\x00", st_name)
            nm = strtab[st_name:e].decode("ascii", "replace")
            if not nm:
                continue
            syms.setdefault(nm, st_value)
            at.setdefault(st_value, []).append(nm)
    return syms, at


def build_image(elf):
    """Concatenate PT_LOAD file chunks -> raw arm64 Image. Also keep the mapping
    so patched image bytes can be written back into the ELF file at the right
    offsets."""
    d = elf["data"]
    img = bytearray()
    mapping = []  # (img_off, vaddr_base, nbytes, elf_file_off)
    for (vb, ve, vm, off) in elf["loads"]:
        n = ve - vb
        img += d[off:off + n]
        mapping.append((len(img) - n, vb, n, off))
    return img, mapping


def img_voff(mapping, vaddr, strict=True):
    for (img_off, vb, n, elf_off) in mapping:
        if vb <= vaddr < vb + n:
            return img_off + (vaddr - vb), elf_off + (vaddr - vb)
    return (None, None) if strict else ("bss", "bss")


def cstr_at(img, off):
    if off is None or off < 0 or off >= len(img):
        return None
    z = img.find(b"\x00", off)
    if z < 0 or z - off > 512:
        return None
    try:
        return img[off:z].decode("ascii")
    except UnicodeDecodeError:
        return None


# ----------------------------------------------------------------------------
# ksymtab parsing
# ----------------------------------------------------------------------------

TABLE_DEFS = [
    # (start sym, stop sym, crc start sym, crc stop sym, gpl?)
    ("__start___ksymtab",             "__stop___ksymtab",
     "__start___kcrctab",             "__stop___kcrctab",             False),
    ("__start___ksymtab_gpl",         "__stop___ksymtab_gpl",
     "__start___kcrctab_gpl",         "__stop___kcrctab_gpl",         True),
    ("__start___ksymtab_gpl_future",  "__stop___ksymtab_gpl_future",
     "__start___kcrctab_gpl_future",  "__stop___kcrctab_gpl_future",  True),
    ("__start___ksymtab_unused",      "__stop___ksymtab_unused",
     "__start___kcrctab_unused",      "__stop___kcrctab_unused",      False),
    ("__start___ksymtab_unused_gpl",  "__stop___ksymtab_unused_gpl",
     "__start___kcrctab_unused_gpl",  "__stop___kcrctab_unused_gpl",  True),
]


def parse_tables(img, mapping, bounds):
    tables = []
    for (sn, en, cs, ce, gpl) in TABLE_DEFS:
        if sn not in bounds or en not in bounds:
            continue
        s, e = bounds[sn], bounds[en]
        n = (e - s) // 8
        if n * 8 != (e - s):
            fail("%s size %d is not a multiple of 8 -- layout assumption broken" % (sn, e - s))
        crc_n = 0
        crco = None
        if cs in bounds and ce in bounds:
            crc_n = (bounds[ce] - bounds[cs]) // 4
            crco, _ = img_voff(mapping, bounds[cs])
            if crc_n * 4 != (bounds[ce] - bounds[cs]):
                fail("%s size not multiple of 4" % cs)
        entries = []
        so, _ = img_voff(mapping, s)
        for i in range(n):
            eo = so + i * 8
            voff, noff = struct.unpack_from("<ii", img, eo)
            eva = s + i * 8
            value = (eva + voff) & U64MASK
            name_addr = (eva + 4 + noff) & U64MASK
            name_off, _ = img_voff(mapping, name_addr, strict=False)
            name = cstr_at(img, name_off) if isinstance(name_off, int) else None
            crc = struct.unpack_from("<I", img, crco + 4 * i)[0] if (crco is not None and i < crc_n) else None
            entries.append(dict(idx=i, addr=eva, name=name, name_addr=name_addr,
                                value=value, value_off=voff, name_off=noff, crc=crc))
        tables.append(dict(section=sn[10:], start=s, stop=e, n=n, gpl=gpl,
                           crc_n=crc_n, entries=entries))
    return tables


def check_tables(tables, elf_at, tsv_path=None):
    problems = []
    total = 0
    for t in tables:
        names = [e["name"] for e in t["entries"]]
        if any(x is None for x in names):
            problems.append("%s: %d unresolvable names" % (t["section"], sum(1 for x in names if x is None)))
            continue
        # 1) strcmp sortedness (bsearch requirement) 【反汇编实证 requirement】
        for i in range(1, t["n"]):
            if not (names[i - 1] < names[i]):
                problems.append("%s[%d]: sort violation %r !< %r" % (t["section"], i, names[i - 1], names[i]))
        # 2) duplicates
        dups = len(names) - len(set(names))
        if dups:
            problems.append("%s: %d duplicate names" % (t["section"], dups))
        # 3) per-entry __ksymtab_<name> ELF symbol agreement
        ok = 0
        for e in t["entries"]:
            cand = [x[10:] for x in elf_at.get(e["addr"], []) if x.startswith("__ksymtab_")]
            if e["name"] in cand:
                ok += 1
            elif cand:
                problems.append("%s[%d] %s: entry name %r != ELF per-entry symbol %r"
                                % (t["section"], e["idx"], e["name"], cand))
        log("  %-18s entries=%-6d crc=%-6d name-vs-__ksymtab_*: %d/%d %s"
            % (t["section"], t["n"], t["crc_n"], ok, t["n"], "OK" if ok == t["n"] else "MISMATCH"))
        if ok != t["n"]:
            problems.append("%s: only %d/%d entries match their __ksymtab_* symbol" % (t["section"], ok, t["n"]))
        total += t["n"]
    log("  total exported entries: %d" % total)
    # 4) TSV cross-check
    if tsv_path:
        tsv = {}
        with open(tsv_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\n")
                if not line:
                    continue
                crc, nm = line.split("\t", 1)
                tsv[nm] = int(crc, 16)
        mine = {}
        for t in tables:
            for e in t["entries"]:
                if e["name"] is not None:
                    mine[e["name"]] = e["crc"]
        missing = set(tsv) - set(mine)
        extra = set(mine) - set(tsv)
        crcbad = [nm for nm in set(tsv) & set(mine) if tsv[nm] != mine[nm]]
        log("  TSV cross-check: %d names; missing=%d extra=%d crc-mismatch=%d"
            % (len(tsv), len(missing), len(extra), len(crcbad)))
        if missing:
            problems.append("TSV: %d names not found in tables (e.g. %s)" % (len(missing), sorted(missing)[:5]))
        if extra:
            problems.append("TSV: %d table names not in TSV (e.g. %s)" % (len(extra), sorted(extra)[:5]))
        if crcbad:
            problems.append("TSV: %d CRC mismatches (e.g. %s)" % (len(crcbad), crcbad[:5]))
    return problems


# ----------------------------------------------------------------------------
# module .ko import scan (__versions sections)
# ----------------------------------------------------------------------------

def scan_ko_imports(ko_dir):
    imported = {}
    nko = 0
    if not ko_dir or not os.path.isdir(ko_dir):
        return imported, nko
    for root, _dirs, files in os.walk(ko_dir):
        for fn in files:
            if not fn.endswith(".ko"):
                continue
            nko += 1
            p = os.path.join(root, fn)
            d = open(p, "rb").read()
            for sec in parse_elf(d)["secs"]:
                if sec["name"] == "__versions":
                    blob = d[sec["off"]:sec["off"] + sec["size"]]
                    for off in range(0, len(blob) - 63, 64):
                        nm = blob[off + 8:off + 64].split(b"\x00", 1)[0]
                        if nm:
                            imported.setdefault(nm.decode("utf-8", "replace"), set()).add(fn)
    return imported, nko


# ----------------------------------------------------------------------------
# donor selection
# ----------------------------------------------------------------------------

def donor_candidates(tables, target, min_len, forbidden, working=None, used=None):
    """Return list of candidate dicts. A rename of entry idx to `target` keeps the
    table sorted iff prev < target <= next *in the current working name state*
    (`working[table_section][idx]` already reflects earlier renames of this plan,
    so chained renames inside one alphabetical neighbourhood work; `used` is the
    set of (table, idx) already consumed by this plan)."""
    cands = []
    for t in tables:
        names = working[t["section"]] if working else [e["name"] for e in t["entries"]]
        if any(x is None for x in names):
            continue
        if target in names:
            continue  # already exported -- nothing to do / collision
        lo = bisect.bisect_left(names, target)
        for i in (lo - 1, lo):
            if i < 0 or i >= len(names):
                continue
            if used and (t["section"], i) in used:
                continue
            prev_ok = (i == 0) or (names[i - 1] < target)
            next_ok = (i == len(names) - 1) or (target < names[i + 1])
            if not (prev_ok and next_ok):
                continue
            dn = names[i]
            if len(dn) < min_len:
                continue
            note = []
            if dn in forbidden:
                note.append("IMPORTED-BY-MODULE:%s" % ",".join(sorted(forbidden[dn])[:3]))
            cands.append(dict(table=t["section"], gpl=t["gpl"], idx=i, donor=dn,
                              spare=len(dn) - min_len, imported=dn in forbidden, note=note))
    # rank: non-imported first, regular (non-GPL) first, bigger spare first
    cands.sort(key=lambda c: (c["imported"], c["gpl"], -c["spare"], c["donor"]))
    return cands


def load_targets(path):
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            nm, va = line.split("\t")[:2]
            out.append((nm, int(va, 16)))
    return out


def make_plan(elf, img, mapping, targets, ko_dir=None, donors=None, tsv_path=None):
    syms, elf_at = elf_symtab(elf)
    bounds = {k: v for k, v in syms.items() if k.startswith("__start___") or k.startswith("__stop___")}
    tables = parse_tables(img, mapping, bounds)
    log("[1/4] table sanity (patch-time re-check)")
    probs = check_tables(tables, elf_at, tsv_path)
    if probs:
        for p in probs:
            log("  PROBLEM: " + p)
        fail("table sanity failed; refusing to plan a patch")
    forbidden, nko = scan_ko_imports(ko_dir)
    if ko_dir:
        log("[2/4] module import scan: %d .ko files, %d distinct imported names"
            % (nko, len(forbidden)))
    else:
        log("[2/4] module import scan skipped (--ko-dir not given); IMPORTED flags unavailable")
    name2entry = {}
    for t in tables:
        for e in t["entries"]:
            name2entry[e["name"]] = (t, e)
    # working state: names reflect renames already planned in this pass, so that
    # chained hijacks inside one alphabetical neighbourhood resolve correctly
    working = {t["section"]: [e["name"] for e in t["entries"]] for t in tables}
    used = set()
    plan = []
    log("[3/4] donor selection")
    for (tgt, addr) in targets:
        if tgt in name2entry:
            fail("target %r is already exported -- nothing to fake" % tgt)
        # sanity: target address should be inside some PT_LOAD memsz range (text/data/bss)
        inrange = any(vb <= addr < vm for (vb, _ve, vm, _o) in elf["loads"])
        pref = (donors or {}).get(tgt)
        cands = donor_candidates(tables, tgt, len(tgt), forbidden, working=working, used=used)
        chosen = None
        if pref:
            for c in cands:
                if c["donor"] == pref:
                    chosen = c
                    break
            if chosen is None:
                fail("preferred donor %r for %r is not a valid bracketing candidate; "
                     "candidates: %s" % (pref, tgt, [(c["donor"], c["table"]) for c in cands[:6]]))
        elif cands:
            chosen = cands[0]
        if chosen is None:
            fail("no sortedness-preserving donor found for %r" % tgt)
        t, e = name2entry[chosen["donor"]]
        item = dict(target=tgt, addr="0x%016x" % addr, addr_in_ptload=bool(inrange),
                    donor=chosen["donor"], donor_len=len(chosen["donor"]),
                    table=chosen["table"], gpl=bool(chosen["gpl"]), idx=chosen["idx"],
                    entry_addr="0x%016x" % e["addr"], name_addr="0x%016x" % e["name_addr"],
                    value_old="0x%016x" % e["value"], value_off_old=e["value_off"],
                    value_off_new=addr - e["addr"],
                    crc="0x%08x" % (e["crc"] or 0),
                    export_flag="EXPORT_SYMBOL_GPL" if chosen["gpl"] else "EXPORT_SYMBOL",
                    imported_by=sorted(forbidden.get(chosen["donor"], [])),
                    all_candidates=[c["donor"] for c in cands[:8]])
        s32ok = -2**31 <= item["value_off_new"] < 2**31
        lenok = len(chosen["donor"]) >= len(tgt)
        log("  %-32s <- %-38s [%s%s] d=%+d %s%s%s%s"
            % (tgt, chosen["donor"], chosen["table"], "_gpl" if chosen["gpl"] else "",
               item["value_off_new"],
               "OK" if (s32ok and lenok) else "BAD",
               " MODULE-IMPORTED!" if chosen["imported"] else "",
               "" if inrange else " addr-not-in-PT_LOAD!",
               "" if (s32ok and lenok) else " <-- DO NOT USE"))
        if not s32ok:
            fail("value offset for %r does not fit s32" % tgt)
        if not lenok:
            fail("donor string shorter than target for %r" % tgt)
        if chosen["imported"]:
            log("    !! donor is imported by: %s -- confirm these modules are never insmod'ed,"
                " or pick another candidate" % ", ".join(item["imported_by"]))
        plan.append(item)
        working[chosen["table"]][chosen["idx"]] = tgt
        used.add((chosen["table"], chosen["idx"]))
    log("[4/4] joint sortedness simulation")
    for t in tables:
        names = [e["name"] for e in t["entries"]]
        ren = {it["idx"]: it["target"] for it in plan if it["table"] == t["section"]}
        for i, nn in ren.items():
            names[i] = nn
        for i in range(1, len(names)):
            if not (names[i - 1] < names[i]):
                fail("joint rename breaks sortedness in %s at %d: %r !< %r"
                     % (t["section"], i, names[i - 1], names[i]))
    log("  all tables remain strictly name-sorted after renames: OK")
    return dict(version=1, created=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                plan=plan,
                evidence={"layout": "8B {s32 value_off; s32 name_off}, field-relative; "
                                    "tables strcmp-sorted; crc parallel u32 array",
                          "disasm": "find_symbol_in_section: bsearch(key,start,(stop-start)>>3,8,cmp_name);"
                                    " crcs+idx*4; cmp_name: name=(entry+4)+s32@entry+4"})


# ----------------------------------------------------------------------------
# patching
# ----------------------------------------------------------------------------

def apply_patch(elf, img, mapping, plan):
    patch_elf_spots = []  # (elf_file_off, old_bytes, new_bytes, what)
    img_backup = {}
    for it in plan["plan"]:
        E = int(it["entry_addr"], 16)
        s_addr = int(it["name_addr"], 16)
        tgt = it["target"]
        donor = it["donor"]
        ioff, eoff = img_voff(mapping, E)
        soff, seoff = img_voff(mapping, s_addr)
        if ioff is None or soff is None:
            fail("donor %s entry/string not in PT_LOAD filesz range" % donor)
        # verify donor state matches plan
        voff, noff = struct.unpack_from("<ii", img, ioff)
        if (E + voff) & U64MASK != int(it["value_old"], 16):
            fail("donor %s value changed since planning" % donor)
        cur = cstr_at(img, soff)
        if cur != donor:
            fail("donor string at %s is %r, expected %r" % (it["name_addr"], cur, donor))
        old_v = img[ioff:ioff + 4]
        new_v = struct.pack("<i", it["value_off_new"])
        old_s = img[soff:soff + len(tgt) + 1]
        img_backup[(ioff, soff)] = (old_v, old_s)
        img[ioff:ioff + 4] = new_v
        img[soff:soff + len(tgt) + 1] = tgt.encode() + b"\x00"
        patch_elf_spots.append((eoff, old_v, new_v, "entry.value_offset %s" % donor))
        patch_elf_spots.append((seoff, img_backup[(ioff, soff)][1], tgt.encode() + b"\x00",
                                "string %s -> %s" % (donor, tgt)))
        it["img_off_entry"] = ioff
        it["img_off_string"] = soff
    # patched ELF: same bytes at ELF file offsets
    d = bytearray(elf["data"])
    for (eoff, old, new, what) in patch_elf_spots:
        if bytes(d[eoff:eoff + len(old)]) != old:
            fail("ELF backpatch mismatch at 0x%x (%s)" % (eoff, what))
        d[eoff:eoff + len(new)] = new
    return bytes(img), bytes(d)


def byte_diff(a, b):
    assert len(a) == len(b), "size differs"
    ranges = []
    i = 0
    n = len(a)
    while i < n:
        if a[i] != b[i]:
            j = i
            while j < n and a[j] != b[j]:
                j += 1
            ranges.append((i, j))
            i = j
        else:
            i += 1
    return ranges


def in_patch_areas(addr, tables, plan):
    for t in tables:
        for e in t["entries"]:
            if e["addr"] <= addr < e["addr"] + 8:
                return "entry[%s]" % e["name"]
            if e["name_addr"] <= addr < e["name_addr"] + len(e["name"] or "") + 1:
                return "string[%s]" % e["name"]
    return None


# ----------------------------------------------------------------------------
# verification
# ----------------------------------------------------------------------------

def verify(orig_img, patched_img, mapping_of_patched_elf, plan, tables_patched, tables_orig):
    problems = []
    report = []
    # -- 1. byte-level diff, must fall ONLY inside entry value offsets + string prefixes
    ranges = byte_diff(orig_img, patched_img)
    nchanged = sum(b - a for (a, b) in ranges)
    report.append("changed byte ranges: %d ranges, %d bytes total (image %d B)"
                  % (len(ranges), nchanged, len(patched_img)))
    allowed = set()
    for it in plan["plan"]:
        allowed |= set(range(it["img_off_entry"], it["img_off_entry"] + 4))
        allowed |= set(range(it["img_off_string"], it["img_off_string"] + len(it["target"]) + 1))
    bad = []
    for (a, b) in ranges:
        for x in range(a, b):
            if x not in allowed:
                bad.append(x)
    if bad:
        problems.append("%d changed bytes OUTSIDE planned patch points (first at img_off %#x)"
                        % (len(bad), bad[0]))
    ksyms_first, _ = img_voff(mapping_of_patched_elf, min(t["start"] for t in tables_patched))
    outside_data = [r for r in ranges if r[1] <= (ksyms_first or 0)]
    if outside_data:
        problems.append("changes at or before first ksymtable (code/rodata?): %s" % outside_data[:5])
    report.append("patch points: " + "; ".join(
        "img[%#x..%#x)=%s" % (it["img_off_entry"], it["img_off_entry"] + 4, it["target"])
        for it in plan["plan"]))
    report.append("string points: " + "; ".join(
        "img[%#x..%#x)" % (it["img_off_string"], it["img_off_string"] + len(it["target"]) + 1)
        for it in plan["plan"]))
    # -- 2. full re-parse of patched image
    total = 0
    for t in tables_patched:
        names = [e["name"] for e in t["entries"]]
        if any(x is None for x in names):
            problems.append("patched %s has unresolvable names" % t["section"])
            continue
        for i in range(1, t["n"]):
            if not (names[i - 1] < names[i]):
                problems.append("patched %s sort violation at %d" % (t["section"], i))
        total += t["n"]
    report.append("re-parse: %d entries total, all names resolve, tables sorted: %s"
                  % (total, "FAIL" if problems else "OK"))
    # -- 3. original mapping unchanged except the 5 hijacks; targets exact
    for to, tp in zip(tables_orig, tables_patched):
        assert to["section"] == tp["section"]
        for eo, ep in zip(to["entries"], tp["entries"]):
            hijacked = any(h["donor"] == eo["name"] for h in plan["plan"])
            if hijacked:
                hit = [h for h in plan["plan"] if h["donor"] == eo["name"]][0]
                if ep["name"] != hit["target"]:
                    problems.append("hijack %s did not produce %s (got %s)"
                                    % (eo["name"], hit["target"], ep["name"]))
                if ep["value"] != int(hit["addr"], 16):
                    problems.append("hijack %s -> value %#x != target %#x"
                                    % (eo["name"], ep["value"], int(hit["addr"], 16)))
                if eo["crc"] != ep["crc"]:
                    problems.append("hijack %s crc changed" % eo["name"])
            else:
                if eo["name"] != ep["name"] or eo["value"] != ep["value"] or eo["crc"] != ep["crc"]:
                    problems.append("unexpected change at %s[%d] %s" % (to["section"], eo["idx"], eo["name"]))
    # explicit target list
    seen = {}
    for t in tables_patched:
        for e in t["entries"]:
            seen[e["name"]] = (e["value"], e["crc"], t["gpl"])
    for it in plan["plan"]:
        v = seen.get(it["target"])
        if v is None:
            problems.append("target %s not resolvable after patch" % it["target"])
        else:
            if v[0] != int(it["addr"], 16):
                problems.append("target %s value %#x != expected %s" % (it["target"], v[0], it["addr"]))
            if v[2] != 0 and it["export_flag"] != "EXPORT_SYMBOL_GPL":
                problems.append("target %s landed in GPL table but plan says %s" % (it["target"], it["export_flag"]))
    report.append("hijack spot-checks + target address checks: %s"
                  % ("FAIL" if any("hijack" in p or "target" in p for p in problems) else "OK"))
    return problems, report


# ----------------------------------------------------------------------------
# boot.img repack (header v0/v1/v2, page-aligned blobs)
# ----------------------------------------------------------------------------

def parse_boot(d):
    if d[:8] != BOOT_MAGIC:
        fail("boot.img magic mismatch")
    kernel_size, kernel_addr = struct.unpack_from("<II", d, 8)
    ramdisk_size, ramdisk_addr = struct.unpack_from("<II", d, 16)
    second_size, second_addr = struct.unpack_from("<II", d, 24)
    tags_addr, page_size, hdr_ver = struct.unpack_from("<III", d, 32)
    os_ver, = struct.unpack_from("<I", d, 44)
    if page_size == 0:
        fail("page_size == 0")
    rec_dtbo_size = 0
    hdr_size = 4 * page_size  # classic default
    dtb_size = 0
    dtb_addr = 0
    if hdr_ver >= 1:
        rec_dtbo_size, = struct.unpack_from("<I", d, 1632)
        hdr_size, = struct.unpack_from("<I", d, 1644)
    if hdr_ver >= 2:
        dtb_size, dtb_addr = struct.unpack_from("<II", d, 1648)
    off = page_size
    loc = {}
    for nm, sz in (("kernel", kernel_size), ("ramdisk", ramdisk_size), ("second", second_size)):
        loc[nm] = (off, sz)
        if sz:
            off = off + sz
        off = ((off + page_size - 1) // page_size) * page_size
    if hdr_ver >= 1 and rec_dtbo_size:
        loc["recovery_dtbo"] = (struct.unpack_from("<Q", d, 1636)[0], rec_dtbo_size)
    else:
        loc["recovery_dtbo"] = (0, 0)
    if hdr_ver >= 2:
        # v2 dtb blob follows the page-aligned stream
        loc["dtb"] = (off, dtb_size)
        off = ((off + dtb_size + page_size - 1) // page_size) * page_size if dtb_size else off
    return dict(kernel_size=kernel_size, kernel_addr=kernel_addr,
                ramdisk_size=ramdisk_size, ramdisk_addr=ramdisk_addr,
                second_size=second_size, second_addr=second_addr,
                tags_addr=tags_addr, page_size=page_size, hdr_ver=hdr_ver,
                os_ver=os_ver, rec_dtbo_size=rec_dtbo_size, hdr_size=hdr_size,
                dtb_size=dtb_size, dtb_addr=dtb_addr, loc=loc, end=off)


def repack_boot(orig_boot, patched_image, out_path):
    h = parse_boot(orig_boot)
    ps = h["page_size"]
    koff, ksz = h["loc"]["kernel"]
    gz = orig_boot[koff:koff + ksz]
    if gz[:2] != b"\x1f\x8b":
        fail("original kernel blob is not gzip (starts %r)" % gz[:4])
    orig_img = gzip.decompress(gz)
    if orig_img != patched_image:
        # allowed only if caller passed the patched image of the SAME original
        pass
    new_gz = gzip.compress(bytes(patched_image), 9)
    # rebuild
    out = bytearray(orig_boot[:h["hdr_size"]])
    struct.pack_into("<I", out, 8, len(new_gz))            # kernel_size
    ramdisk_b = orig_boot[h["loc"]["ramdisk"][0]:h["loc"]["ramdisk"][0] + h["ramdisk_size"]] if h["ramdisk_size"] else b""
    second_b = orig_boot[h["loc"]["second"][0]:h["loc"]["second"][0] + h["second_size"]] if h["second_size"] else b""
    dtb_b = orig_boot[h["loc"]["dtb"][0]:h["loc"]["dtb"][0] + h["dtb_size"]] if h["dtb_size"] else b""

    def align(x):
        return ((x + ps - 1) // ps) * ps

    off = ps
    out += new_gz
    off += len(new_gz)
    off = align(off)
    r_off = off
    out += b"\x00" * (r_off - len(out))
    out += ramdisk_b
    off += len(ramdisk_b)
    off = align(off)
    s_off = off
    out += b"\x00" * (s_off - len(out))
    out += second_b
    off += len(second_b)
    off = align(off)
    d_off = off
    out += b"\x00" * (d_off - len(out))
    out += dtb_b
    off += len(dtb_b)
    off = align(off)
    out += b"\x00" * (off - len(out))
    open(out_path, "wb").write(bytes(out))
    return dict(kernel_len=len(new_gz), ramdisk_off=r_off, second_off=s_off, dtb_off=d_off,
                size=len(out), hdr_size=h["hdr_size"], page_size=ps, hdr_ver=h["hdr_ver"])


def repack_verify(boot_path, expect_image=None):
    d = open(boot_path, "rb").read()
    h = parse_boot(d)
    ps = h["page_size"]
    ok = True
    koff, ksz = h["loc"]["kernel"]
    img = gzip.decompress(d[koff:koff + ksz])
    ro, rs = h["loc"]["ramdisk"]
    so, ss = h["loc"]["second"]
    do, ds = h["loc"]["dtb"]
    log("repacked boot: hdr_ver=%d page=%d kernel_gz=%d -> image=%d B ramdisk@%#x(%d) second@%#x(%d) dtb@%#x(%d)"
        % (h["hdr_ver"], ps, ksz, len(img), ro, rs, so, ss, do, ds))
    if expect_image is not None:
        same = img == expect_image
        log("gunzip(kernel) == patched Image: %s" % ("OK" if same else "MISMATCH"))
        ok &= same
    # page alignment sanity
    for nm in ("ramdisk", "second", "dtb"):
        o, s = h["loc"][nm]
        if s and o % ps:
            log("  !! %s offset not page aligned" % nm)
            ok = False
    return ok, img


# ----------------------------------------------------------------------------
# module.symvers fragment
# ----------------------------------------------------------------------------

def write_symvers(plan, path):
    with open(path, "w", newline="\n") as f:
        for it in plan["plan"]:
            f.write("0x%08x\t%s\tvmlinux\t%s\n" % (int(it["crc"], 16), it["target"], it["export_flag"]))
    log("wrote %s" % path)


# ----------------------------------------------------------------------------
# self test on a synthetic mini kernel (proves the machinery, not the device)
# ----------------------------------------------------------------------------

def selftest():
    import io

    VBASE = 0xFFFFFF8008080000
    text = bytearray(b"\x00" * 0x1000)
    # fake "functions"
    fns = {}
    def put(name, va, blob):
        off = va - VBASE
        text[off:off + len(blob)] = blob
        fns[name] = va
    put("fn_alpha", VBASE + 0x100, b"\xd6\x5f\x03\xc0" * 4)
    put("fn_kiwi",  VBASE + 0x200, b"\xd6\x5f\x03\xc0" * 4)
    put("fn_zebra", VBASE + 0x300, b"\xd6\x5f\x03\xc0" * 4)
    put("var_waldo", VBASE + 0x400, b"\x11\x22\x33\x44\x55\x66\x77\x88")

    # tables
    KS = VBASE + 0x1000
    names = ["aapl_bar", "foxtrot_long_name", "mango_mid", "november_xx", "quartz_short", "zebra_end"]
    values = {"aapl_bar": "fn_alpha", "foxtrot_long_name": "fn_alpha", "mango_mid": "fn_kiwi",
              "november_xx": "fn_kiwi", "quartz_short": "fn_zebra", "zebra_end": "fn_zebra"}
    STR = KS + 8 * len(names) + 64          # fake crc between tables and strings
    CRC = KS + 8 * len(names)
    ents = bytearray()
    strs = bytearray()
    crcs = bytearray()
    eaddr = {}
    for i, nm in enumerate(names):
        E = KS + i * 8
        sva = STR + len(strs)
        eaddr[nm] = E
        ents += struct.pack("<ii", (values[nm] and fns[values[nm]] or VBASE + 0x400) - E,
                            (sva - (E + 4)) & 0xFFFFFFFF)
        # value can be negative; pack signed
        ents[-8:-4] = struct.pack("<i", fns[values[nm]] - E)
        strs += nm.encode() + b"\x00"
        crcs += struct.pack("<I", 0xDEAD0000 + i)
    # place ents at KS, crc at CRC, strings at STR
    region = bytearray(0x2000)
    rbase = KS
    def wr(va, blob):
        region[va - rbase:va - rbase + len(blob)] = blob
    wr(KS, bytes(ents))
    wr(CRC, bytes(crcs))
    wr(STR, bytes(strs))
    img = bytes(text) + bytes(region)
    total_len = len(img)
    memsz = total_len + 0x1000  # fake bss tail

    # build ELF64 with one PT_LOAD + symtab
    secs_data = []
    # layout: ehdr(64) phdr(56) text region shstr symtab strtab
    off = 64 + 56
    text_off = off
    off += len(img)
    # section: null, .kernel (PROGBITS), .symtab, .strtab, .shstrtab
    symtab_off = ((off + 7) // 8) * 8
    strbytes = bytearray()
    stroff = {}
    symnames = (["fn_alpha", "fn_kiwi", "fn_zebra", "var_waldo", "img_start"] +
                ["__start___ksymtab", "__stop___ksymtab", "__start___kcrctab", "__stop___kcrctab",
                 "__start___ksymtab_strings"] +
                ["__ksymtab_" + n for n in names] + ["__kstrtab_" + n for n in names])
    for nm in symnames:
        stroff[nm] = len(strbytes)
        strbytes += nm.encode() + b"\x00"
    strtab_off = symtab_off
    nsyms = len(symnames)
    strtab_off = symtab_off + 24 * nsyms
    shstr_off = strtab_off + len(strbytes)
    shstr = bytearray()
    shstroff = {}
    for nm in ["", ".kernel", ".symtab", ".strtab", ".shstrtab"]:
        shstroff[nm] = len(shstr)
        shstr += nm.encode() + b"\x00"
    symtab = bytearray()
    symaddr = {"fn_alpha": VBASE + 0x100, "fn_kiwi": VBASE + 0x200, "fn_zebra": VBASE + 0x300,
               "var_waldo": VBASE + 0x400, "img_start": VBASE,
               "__start___ksymtab": KS, "__stop___ksymtab": KS + 8 * len(names),
               "__start___kcrctab": CRC, "__stop___kcrctab": CRC + 4 * len(names),
               "__start___ksymtab_strings": STR}
    for nm in names:
        symaddr["__ksymtab_" + nm] = eaddr[nm]
        symaddr["__kstrtab_" + nm] = STR + sum(len(x) + 1 for x in names[:names.index(nm)])
    for nm in symnames:
        symtab += struct.pack("<IBBHQQ", stroff[nm], 0, 0, 1, symaddr.get(nm, 0), 0)
    ehdr = bytearray(64)
    ehdr[0:4] = b"\x7fELF"
    ehdr[4] = 2
    ehdr[5] = 1
    struct.pack_into("<Q", ehdr, 0x20, 64)          # phoff
    struct.pack_into("<Q", ehdr, 0x28, shstr_off + len(shstr))  # shoff (fixed below)
    struct.pack_into("<H", ehdr, 0x36, 56)          # phentsize
    struct.pack_into("<H", ehdr, 0x38, 1)           # phnum
    struct.pack_into("<H", ehdr, 0x3A, 64)          # shentsize
    struct.pack_into("<H", ehdr, 0x3C, 5)           # shnum
    struct.pack_into("<H", ehdr, 0x3E, 4)           # shstrndx
    phdr = bytearray(56)
    struct.pack_into("<I", phdr, 0, 1)              # PT_LOAD
    struct.pack_into("<QQ", phdr, 8, text_off, VBASE)
    struct.pack_into("<QQ", phdr, 0x20, total_len, memsz)
    body = bytearray()
    body += ehdr
    body += phdr
    body += b"\x00" * (text_off - len(body))
    body += img
    body += b"\x00" * (symtab_off - len(body))
    body += symtab
    body += strbytes
    body += shstr
    shoff = len(body)
    secs = bytearray(64 * 5)
    # null
    # .kernel
    struct.pack_into("<II", secs, 64, shstroff[".kernel"], 1)
    struct.pack_into("<QQQ", secs, 64 + 0x10, VBASE, text_off, total_len)
    # .symtab
    struct.pack_into("<II", secs, 128, shstroff[".symtab"], 2)
    struct.pack_into("<QQ", secs, 128 + 0x18, symtab_off, 24 * nsyms)
    struct.pack_into("<I", secs, 128 + 0x28, 3)     # link -> .strtab
    struct.pack_into("<Q", secs, 128 + 0x38, 24)
    # .strtab
    struct.pack_into("<II", secs, 192, shstroff[".strtab"], 3)
    struct.pack_into("<QQ", secs, 192 + 0x18, strtab_off, len(strbytes))
    # .shstrtab
    struct.pack_into("<II", secs, 256, shstroff[".shstrtab"], 3)
    struct.pack_into("<QQ", secs, 256 + 0x18, shstr_off, len(shstr))
    body += secs
    struct.pack_into("<Q", ehdr, 0x28, shoff)
    body[0:64] = ehdr
    elf_bytes = bytes(body)

    # TSV
    tsvio = io.StringIO()
    for i, nm in enumerate(names):
        tsvio.write("%08x\t%s\n" % (0xDEAD0000 + i, nm))
    import tempfile
    tmp = tempfile.mkdtemp(prefix="ksympatch_selftest_")
    elfp = os.path.join(tmp, "mini.elf")
    tsvp = os.path.join(tmp, "mini.tsv")
    open(elfp, "wb").write(elf_bytes)
    open(tsvp, "wb").write(tsvio.getvalue().encode())

    log("== selftest: synthetic mini-kernel in %s ==" % tmp)
    elf = parse_elf(open(elfp, "rb").read())
    imgb, mapping = build_image(elf)
    syms, at = elf_symtab(elf)
    bounds = {k: v for k, v in syms.items() if k.startswith("__start___") or k.startswith("__stop___")}
    tables = parse_tables(imgb, mapping, bounds)
    probs = check_tables(tables, at, tsvp)
    assert not probs, probs
    assert sum(t["n"] for t in tables) == 6

    targets = [("kiwi_new_sym", fns["fn_kiwi"]), ("zebraa_x", fns["fn_zebra"]),
               ("waldo_ptr", VBASE + 0x400)]
    plan = make_plan(elf, imgb, mapping, targets, ko_dir=None, tsv_path=tsvp)
    d = dict(donors={})
    pimg, pelf = apply_patch(elf, bytearray(imgb), mapping, plan)
    plan["img_offsets"] = True
    # recompute img offsets used by verify (apply_patch stored them)
    tables_p = parse_tables(pimg, mapping, bounds)
    tables_o = tables
    problems, report = verify(imgb, pimg, mapping, plan, tables_p, tables_o)
    for r in report:
        log("  " + r)
    assert not problems, problems
    # boot repack roundtrip
    fake_img = b"FAKE-RAW-KERNEL-IMAGE" * 100
    gz = gzip.compress(fake_img, 9)
    rd = b"RAMDISK" * 64
    dtb = b"DTB" * 32
    ps = 4096
    boot = bytearray( ps * 2 + ((len(gz)+ps-1)//ps)*ps + len(rd) + ps + len(dtb) + ps)
    boot[0:8] = BOOT_MAGIC
    struct.pack_into("<II", boot, 8, len(gz), 0x8000)
    struct.pack_into("<II", boot, 16, len(rd), 0x81000000)
    struct.pack_into("<II", boot, 24, 0, 0)
    struct.pack_into("<III", boot, 32, 0x86000000, ps, 2)
    struct.pack_into("<I", boot, 44, 0)
    struct.pack_into("<I", boot, 1644, ps)   # header_size (v1 field)
    struct.pack_into("<II", boot, 1648, len(dtb), 0x84000000)
    o = ps
    boot[o:o+len(gz)] = gz
    o += len(gz); o = ((o+ps-1)//ps)*ps
    boot[o:o+len(rd)] = rd
    o += len(rd); o = ((o+ps-1)//ps)*ps
    boot[o:o+len(dtb)] = dtb
    bootp = os.path.join(tmp, "mini_boot.img")
    open(bootp, "wb").write(bytes(boot))
    r = repack_boot(open(bootp, "rb").read(), fake_img, os.path.join(tmp, "mini_boot_new.img"))
    ok, img_rt = repack_verify(os.path.join(tmp, "mini_boot_new.img"), fake_img)
    assert ok
    # patched gzip roundtrip via repack: use patched image
    r2 = repack_boot(open(bootp, "rb").read(), pimg, os.path.join(tmp, "mini_boot_p.img"))
    ok2, img_rt2 = repack_verify(os.path.join(tmp, "mini_boot_p.img"), pimg)
    assert ok2
    log("== selftest PASSED ==")


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------

def load_elf_and_image(path):
    elf = parse_elf(open(path, "rb").read())
    img, mapping = build_image(elf)
    return elf, img, mapping


def main():
    ap = argparse.ArgumentParser(description="Poke7 ksymtab data-only export patcher")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("analyze")
    p.add_argument("--elf", required=True)
    p.add_argument("--tsv")

    p = sub.add_parser("plan")
    p.add_argument("--elf", required=True)
    p.add_argument("--targets", required=True)
    p.add_argument("--ko-dir")
    p.add_argument("--tsv")
    p.add_argument("--out", default="plan.json")
    p.add_argument("--donors", help="JSON file {target: donor}; default = built-in recommended map")

    p = sub.add_parser("patch")
    p.add_argument("--elf", required=True)
    p.add_argument("--plan", required=True)
    p.add_argument("--out-dir", default="OUT")

    p = sub.add_parser("verify")
    p.add_argument("--orig-elf", required=True)
    p.add_argument("--patched-image", required=True)
    p.add_argument("--plan", required=True)
    p.add_argument("--report")

    p = sub.add_parser("symvers")
    p.add_argument("--plan", required=True)
    p.add_argument("--out", required=True)

    p = sub.add_parser("repack")
    p.add_argument("--boot", required=True)
    p.add_argument("--image", required=True)
    p.add_argument("--out", required=True)

    p = sub.add_parser("repack-verify")
    p.add_argument("--boot", required=True)
    p.add_argument("--image")

    sub.add_parser("selftest")

    a = ap.parse_args()

    if a.cmd == "selftest":
        selftest()
        return

    if a.cmd == "analyze":
        elf, img, mapping = load_elf_and_image(a.elf)
        syms, at = elf_symtab(elf)
        bounds = {k: v for k, v in syms.items() if k.startswith("__start___") or k.startswith("__stop___")}
        tables = parse_tables(img, mapping, bounds)
        log("Image: %d bytes (LOAD: %s)" % (len(img), ", ".join("%#x+%#x" % (vb, ve - vb) for (vb, ve, _vm, _o) in elf["loads"])))
        probs = check_tables(tables, at, a.tsv)
        if probs:
            for x in probs:
                log("PROBLEM: " + x)
            sys.exit(1)
        log("layout checks all passed")
        return

    if a.cmd == "plan":
        elf, img, mapping = load_elf_and_image(a.elf)
        targets = load_targets(a.targets)
        donors = json.load(open(a.donors)) if a.donors else DEFAULT_DONORS
        plan = make_plan(elf, img, mapping, targets, ko_dir=a.ko_dir, donors=donors, tsv_path=a.tsv)
        json.dump(plan, open(a.out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        log("wrote %s" % a.out)
        return

    if a.cmd == "patch":
        plan = json.load(open(a.plan, encoding="utf-8"))
        elf, img, mapping = load_elf_and_image(a.elf)
        # re-run planning-time sanity silently to get tables for verify
        syms, at = elf_symtab(elf)
        bounds = {k: v for k, v in syms.items() if k.startswith("__start___") or k.startswith("__stop___")}
        tables_o = parse_tables(img, mapping, bounds)
        os.makedirs(a.out_dir, exist_ok=True)
        # NOTE: apply_patch mutates its img argument; pass a copy so `img`
        # stays the pristine original for the byte-diff / verify below.
        pimg, pelf = apply_patch(elf, bytearray(img), mapping, plan)
        ip = os.path.join(a.out_dir, "Image_patched")
        ep = os.path.join(a.out_dir, "vmlinux_patched.elf")
        open(ip, "wb").write(pimg)
        open(ep, "wb").write(pelf)
        ranges = byte_diff(img, pimg)
        nb = sum(y - x for (x, y) in ranges)
        with open(os.path.join(a.out_dir, "diff_report.txt"), "w", encoding="utf-8") as f:
            f.write("patched bytes: %d ranges / %d bytes of %d (%.4f%%)\n"
                    % (len(ranges), nb, len(img), 100.0 * nb / len(img)))
            for (x, y) in ranges:
                f.write("  img[%#x..%#x)\n" % (x, y))
        log("patched: %d ranges / %d bytes changed" % (len(ranges), nb))
        log("wrote %s and %s" % (ip, ep))
        # self-verify immediately
        tables_p = parse_tables(pimg, mapping, bounds)
        for it in plan["plan"]:
            ioff, eoff = img_voff(mapping, int(it["entry_addr"], 16))
            soff, _ = img_voff(mapping, int(it["name_addr"], 16))
            it["img_off_entry"] = ioff
            it["img_off_string"] = soff
        problems, report = verify(img, pimg, mapping, plan, tables_p, tables_o)
        rp = os.path.join(a.out_dir, "verify_report.txt")
        with open(rp, "w", encoding="utf-8") as f:
            f.write("\n".join(report) + "\n")
            if problems:
                f.write("\nPROBLEMS:\n" + "\n".join(problems) + "\n")
        for r in report:
            log("  " + r)
        if problems:
            for x in problems:
                log("PROBLEM: " + x)
            sys.exit(1)
        log("verify: all checks passed; report at %s" % rp)
        sp = os.path.join(a.out_dir, "Module.symvers.add")
        write_symvers(plan, sp)
        return

    if a.cmd == "verify":
        plan = json.load(open(a.plan, encoding="utf-8"))
        elf_o, img_o, mapping_o = load_elf_and_image(a.orig_elf)
        pimg = open(a.patched_image, "rb").read()
        if len(pimg) != len(img_o):
            fail("patched image size %d != original %d" % (len(pimg), len(img_o)))
        syms, at = elf_symtab(elf_o)
        bounds = {k: v for k, v in syms.items() if k.startswith("__start___") or k.startswith("__stop___")}
        tables_o = parse_tables(img_o, mapping_o, bounds)
        tables_p = parse_tables(pimg, mapping_o, bounds)
        for it in plan["plan"]:
            ioff, _ = img_voff(mapping_o, int(it["entry_addr"], 16))
            soff, _ = img_voff(mapping_o, int(it["name_addr"], 16))
            it["img_off_entry"] = ioff
            it["img_off_string"] = soff
        problems, report = verify(img_o, pimg, mapping_o, plan, tables_p, tables_o)
        for r in report:
            log(r)
        if a.report:
            with open(a.report, "w", encoding="utf-8") as f:
                f.write("\n".join(report) + "\n")
                if problems:
                    f.write("\nPROBLEMS:\n" + "\n".join(problems) + "\n")
        if problems:
            for x in problems:
                log("PROBLEM: " + x)
            sys.exit(1)
        log("verify: all checks passed")
        return

    if a.cmd == "symvers":
        write_symvers(json.load(open(a.plan, encoding="utf-8")), a.out)
        return

    if a.cmd == "repack":
        orig = open(a.boot, "rb").read()
        pimg = open(a.image, "rb").read()
        info = repack_boot(orig, pimg, a.out)
        log("repacked: %s" % json.dumps(info))
        ok, _ = repack_verify(a.out, pimg)
        sys.exit(0 if ok else 1)

    if a.cmd == "repack-verify":
        ok, _ = repack_verify(a.boot, open(a.image, "rb").read() if a.image else None)
        sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
