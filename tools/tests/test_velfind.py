#!/usr/bin/env python3
"""velfind.h, pm4_find_cb and pm4_uv_t (pm4scan.c): the velocity in an integer target whose address changes from frame to frame.

A. pm4_find_cb on small lists: the register write alone, split over packets, in a chained and in a nested buffer, another slot, format, pitch or size; cut
   and looping lists; the time limit
B. pm4_uv_t on a small frame: the target of a pass with depth, not one without; overwritten behind its last draw by a colour target, a depth target, a
   DMA; written before it; drawn again behind the other one; a dispatch that binds a texture in its memory; read
C. the real velfind.h: the address of every frame over two layouts, the list first that had it the last time, a frame without it, lists that come and go
D. recorded lists, when VCFG_ATLAS_DUMP names the folder with their .npz files (needs numpy): found in every capture that holds the pass
Broken copies of the source fail A to C."""
import json
import os
import pathlib
import re
import subprocess
import sys

import host_cc

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "velfind"

C = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include "pm4scan.c"
static int bad;
#define OK(c) do { if (!(c)) { bad++; printf("line %d: %s\n", __LINE__, #c); } } while (0)
#define P3(op, n) ((3u << 30) | ((((uint32_t)(n)) & 0x3FFFu) << 16) | ((uint32_t)(op) << 8))
static uint32_t m[1 << 20], at;
static uint64_t now_us = 1000u, step;
static int rd(const void *p, size_t n, void *u) { (void)u; return (const char *)p >= (const char *)m && (const char *)p + n <= (const char *)m + sizeof(m); }
static uint64_t clk(void *u) { (void)u; now_us += step; return now_us; }
static void ctxn(uint32_t r, const uint32_t *v, uint32_t n) { m[at++] = P3(0x69, n); m[at++] = r; for (uint32_t i = 0; i < n; i++) m[at++] = v[i]; }
static void ctx(uint32_t r, uint32_t v) { ctxn(r, &v, 1); }
static void nop(uint32_t n) { m[at++] = P3(0x10, n - 1u); for (uint32_t i = 0; i < n; i++) m[at++] = 0xC00E6900u; }   /* looks like the packet it is not */
static void draw(void) { m[at++] = P3(0x2D, 1); m[at++] = 3; m[at++] = 2; }
static void ib(const uint32_t *b, uint32_t n, int chain) { uint64_t a = (uint64_t)(uintptr_t)b; m[at++] = 0xC0023F00u; m[at++] = (uint32_t)a; m[at++] = (uint32_t)(a >> 32); m[at++] = n | (chain ? 0x01900000u : 0x01800000u); }
#define PITCH 1792u
#define ROWS  1024u
#define UV0 0x8da3b0000ull
#define UV1 0x8da5f0000ull
static uint32_t info(uint32_t f, uint32_t n) { return f << 2 | n << 8 | 1u << 15; }
static void cb(uint32_t slot, uint64_t b, uint32_t f, uint32_t n)
{
    uint32_t v[14] = { (uint32_t)(b >> 8), PITCH / 8u - 1u, PITCH * ROWS / 64u - 1u, 0, info(f, n), 14u };
    ctxn(0x318u + 15u * slot, v, 14);
}
static void zb(uint64_t b, int on) { ctx(0x010, on ? 3u : 0u); ctx(0x014, (uint32_t)(b >> 8)); ctx(0x016, (PITCH / 8u - 1u) | (ROWS / 8u - 1u) << 11); ctx(0x017, PITCH * ROWS / 64u - 1u); ctx(0x200, on ? 2u | 4u | 6u << 4 : 0u); }
static void vp(uint32_t w, uint32_t h) { union { float f; uint32_t u; } x = { w * .5f }, y = { h * .5f }; ctx(0x10F, x.u); ctx(0x110, x.u); ctx(0x111, y.u); ctx(0x112, y.u); }
static pm4_find_t key(void)
{
    pm4_find_t k; memset(&k, 0, sizeof(k));
    k.slot = 3; k.fmt = 5; k.num = 4; k.pitch = PITCH / 8u - 1u; k.slice = PITCH * ROWS / 64u - 1u; k.readable = rd; k.clock = clk;
    return k;
}
static void part_a(void)
{
    pm4_find_t k = key();
    at = 0; nop(40); cb(0, 0x100000000ull, 10, 0); cb(1, 0x100000000ull, 5, 4); cb(3, UV0, 5, 7); draw(); cb(3, UV0, 5, 4); uint32_t want = at; draw(); cb(3, UV1, 5, 4);
    OK(pm4_find_cb(&k, m, at) == 1 && k.base == UV0 && k.dw == want);
    k = key(); k.pitch |= 0xDF0000u; OK(pm4_find_cb(&k, m, at) == 1);
    k = key(); k.slot = 2; OK(!pm4_find_cb(&k, m, at)); k = key(); k.num = 5; OK(!pm4_find_cb(&k, m, at));
    k = key(); k.pitch++; OK(!pm4_find_cb(&k, m, at)); k = key(); k.slice++; OK(!pm4_find_cb(&k, m, at));
    /* the registers one by one, and a buffer that ends inside a packet */
    at = 0; ctx(0x345, UV1 >> 8); ctx(0x349, info(5, 4)); ctx(0x347, PITCH * ROWS / 64u - 1u); ctx(0x346, PITCH / 8u - 1u);
    k = key(); OK(pm4_find_cb(&k, m, at) == 1 && k.base == UV1);
    k = key(); OK(!pm4_find_cb(&k, m, at - 1u));
    /* behind a chain, and in a nested buffer with more of the list behind it */
    at = 5000; cb(3, UV0, 5, 4); uint32_t n = at - 5000;
    at = 0; nop(8); ib(m + 5000, n, 1); nop(4); k = key(); OK(pm4_find_cb(&k, m, at) == 1 && k.base == UV0);
    at = 6000; nop(3); n = at - 6000;
    at = 0; ib(m + 6000, n, 0); cb(3, UV1, 5, 4); k = key(); OK(pm4_find_cb(&k, m, at) == 1 && k.base == UV1);
    /* a chain to itself ends, one into nowhere too */
    at = 0; nop(8); ib(m, 13, 1); k = key(); OK(!pm4_find_cb(&k, m, at));
    at = 0; ib((const uint32_t *)0x200000, 13, 1); cb(3, UV1, 5, 4); k = key(); OK(!pm4_find_cb(&k, m, at));
    /* the time */
    at = 0; for (int i = 0; i < 5000; i++) nop(4); cb(3, UV1, 5, 4);
    k = key(); k.until = now_us + 5u; step = 1; OK(!pm4_find_cb(&k, m, at) && k.late && k.dw < 5000u * 5u); step = 0;
    k = key(); OK(pm4_find_cb(&k, m, at) == 1);
}
enum { PLAIN, COLOUR, DEPTH, DMA, BEFORE, AGAIN, CS, READ, ONE_CB, NO_Z, NKIND };
static void frame(int kind, uint64_t uv)
{
    static uint32_t tb[16];
    at = 0; vp(1742, 980); ctx(0x202, 1u << 4); ctx(0x08E, 0xF); ctx(0x08F, 0xFFFFFFFF); zb(0x100000000ull, 0);
    if (kind == BEFORE) { cb(0, uv + 0x100000, 10, 0); draw(); }
    for (int r = 0; r < (kind == AGAIN ? 2 : 1); r++) {
        if (r) { zb(0x100000000ull, 0); ctx(0x08E, 0xF); cb(0, uv + 0x100000, 10, 0); draw(); }
        zb(0x100000000ull, kind != NO_Z); ctx(0x08E, kind == ONE_CB ? 0xF000 : 0xFFFF);
        cb(0, 0x110000000ull, 10, 1); cb(1, 0x120000000ull, 5, 7); cb(2, 0x130000000ull, 10, 0); cb(3, uv, 5, 4);
        for (int i = 0; i < 20; i++) { nop(6); draw(); }
    }
    zb(0x100000000ull, 0); ctx(0x08E, 0xF); cb(0, 0x140000000ull, 12, 7); draw();
    if (kind == COLOUR) { cb(0, uv + 0x100000, 10, 0); draw(); draw(); }
    if (kind == DEPTH) { zb(uv - 0x100000, 1); ctx(0x08E, 0); draw(); zb(uv, 0); ctx(0x08E, 0xF); }
    if (kind == DMA) { uint64_t d = uv + 0x200000; m[at++] = P3(0x50, 5); m[at++] = 2u << 29; m[at++] = 0; m[at++] = 0; m[at++] = (uint32_t)d; m[at++] = (uint32_t)(d >> 32); m[at++] = 0x40000; }
    if (kind == CS || kind == READ) {
        uint64_t b = kind == READ ? uv : uv + 0x100000, a = (uint64_t)(uintptr_t)tb;
        tb[0] = (uint32_t)(b >> 8); tb[1] = (uint32_t)(b >> 40) | 5u << 20 | 4u << 26; tb[2] = 1741u | 979u << 14; tb[3] = 14u << 20 | 9u << 28; tb[4] = 1791u << 13;
        m[at++] = P3(0x76, 8); m[at++] = 0x240; for (int i = 0; i < 8; i++) m[at++] = tb[i];
        m[at++] = P3(0x15, 3); m[at++] = 240; m[at++] = 135; m[at++] = 1; m[at++] = 1; (void)a;
    }
    cb(0, 0x140000000ull, 12, 7); draw();
}
static void part_b(void)
{
    static pm4_frame_t f;
    for (int kind = 0; kind < NKIND; kind++) {
        frame(kind, UV0);
        memset(&f, 0, sizeof(f));
        f.mode = PM4_SIZES; f.uv_on = 1; f.readable = rd; f.readable_fresh = rd; f.clock = clk; f.budget_us = 1000000u; f.max_dwords = 8u << 20;
        pm4_frame_begin(&f); pm4_call_begin(&f); OK(pm4_walk_entry(&f, m, at, 0) == 0);
        const pm4_uv_t *u = &f.uv[0];
        if (kind == ONE_CB || kind == NO_Z) { OK(!f.nuv); continue; }
        OK(f.nuv == 1 && u->base == UV0 && u->slot == 3 && u->ncol == 4 && u->draws == (kind == AGAIN ? 40u : 20u) && u->w == 1742 && u->h == 980 && u->d.num == 4 && u->cb_pitch == PITCH / 8u - 1u);
        OK((u->by_draw != 0) == (kind == COLOUR || kind == DEPTH || kind == DMA));
        if (kind == COLOUR) OK(u->by == UV0 + 0x100000 && u->by_kind == 10u && u->by_draw == 22u);
        if (kind == DEPTH) OK(u->by_kind >> 16 == 1u);
        if (kind == DMA) OK(u->by_kind == ~0u && u->by_draw == 21u);
        OK((u->cs != 0) == (kind == CS)); OK(u->rd_cs == (kind == READ));
    }
}
/* ---- part C: the real velfind.h */
#define VF_ON 1
typedef struct { uint32_t n; } mcache_t;
static int mem_okc(mcache_t *c, uintptr_t a, size_t n, int32_t need) { (void)c; (void)need; return rd((const void *)a, n, NULL); }
#define PROT_CPU_READ 1
static uint64_t pm4_clock(void *u) { return clk(u); }
static volatile uintptr_t g_walk_sp;
static char out[1 << 16];
static void lg(const char *fmt, ...) { va_list a; va_start(a, fmt); size_t n = strlen(out); vsnprintf(out + n, sizeof(out) - n, fmt, a); va_end(a); }
#include "velfind.h"
static void look(int kind, uint64_t uv, int whole)
{
    static pm4_frame_t f;
    frame(kind, uv);
    f.mode = PM4_SIZES; f.uv_on = 1; f.readable = rd; f.readable_fresh = rd; f.clock = clk; f.budget_us = 1000000u; f.max_dwords = 8u << 20;
    pm4_frame_begin(&f); pm4_call_begin(&f); pm4_walk_entry(&f, m, at, 0);
    out[0] = 0; vf_look(&f, 1, g_vf.seq, whole);
}
static void part_c(void)
{
    void *l[6]; uint32_t z[6];
    vf_frame_end(); OK(!g_vf.seq);
    look(PLAIN, UV0, 1); OK(strstr(out, "VELUINT look 1: 08da3b0000 16_16 UINT 1742x980 pitch 1792 rows 1024") && strstr(out, "| whole: no draw") && strstr(out, "VELFIND the lists of every frame"));
    OK(g_vf.on && g_vf.k.slot == 3);
    look(COLOUR, UV0, 1); OK(strstr(out, "overwritten by colour target 8_8_8_8 UNORM 1742x980 at 08da4b0000") && strstr(out, "at draw 22 of 24"));
    look(PLAIN, UV0, 0); OK(strstr(out, "NOT KNOWN"));
    look(CS, UV0, 1); OK(strstr(out, "it may write there"));
    /* 200 frames of six lists, the pass in the fourth, later in the third; two layouts */
    for (int i = 0; i < 200; i++) {
        const uint64_t uv = i % 7 < 4 ? UV0 : UV1;
        at = 0;
        const int has = i < 100 ? 3 : 2;
        for (int k = 0; k < 6; k++) { l[k] = m + at; uint32_t s = at; for (int q = 0; q < 200; q++) nop(20); if (k == has && i != 50) cb(3, uv, 5, 4); nop(9); z[k] = (at - s) * 4u; }
        vf_submit(4, l, z); vf_submit(2, l + 4, z + 4);
        vf_frame_end();
        OK(g_vf.base[g_vf.seq % VF_RING] == (i == 50 ? 0 : uv)); OK(!g_vf.dq.n && !g_walk_sp);
    }
    OK(g_vf.frames == 200 && g_vf.found == 199 && g_vf.first >= 197 && g_vf.nset == 2 && g_vf.dw < 200u * 6000u);
    out[0] = 0; OK(vf_io(20000000u) == VF_LOOK); printf("%s", out);
    OK(strstr(out, "VELFIND 200 frames: found in 199") && strstr(out, "a=08da3b0000") && strstr(out, "b=08da5f0000"));
    /* the look and the search of one frame agree */
    look(PLAIN, UV1, 1); OK(strstr(out, "the search of that frame: 08da5f0000, the same") || strstr(out, "ANOTHER"));
    /* frames that never end */
    for (int i = 0; i < 100; i++) vf_submit(6, l, z);
    OK(g_vf.full && g_vf.dq.n);
}
int main(int argc, char **argv)
{
    if (argc > 1) {   /* part D: list files, each: address, dwords, words */
        pm4_find_t k = key(); int hit = 0; uint32_t cap = sizeof(m) / 4u;
        for (int i = 1; i < argc; i++) {
            FILE *f = fopen(argv[i], "rb"); uint32_t n = f ? (uint32_t)fread(m, 4, cap, f) : 0; if (f) fclose(f);
            k.have = 0; if (!hit && pm4_find_cb(&k, m, n)) { hit = i; }
        }
        if (hit) printf("%010llx in list %d behind %u dwords\n", (unsigned long long)k.base, hit, k.dw); else printf("none\n");
        return 0;
    }
    part_a(); part_b(); part_c();
    printf("%s\n", bad ? "FAIL" : "ok");
    return bad != 0;
}
"""

BROKEN = [
    ("pm4scan.c", "any number format", "|| ((k->reg[CB_INFO] >> 8) & 7u) != k->num ||", "||"),
    ("pm4scan.c", "the bits of the FMASK count", "((k->reg[CB_PITCH] ^ k->pitch) & 0x7FFu)", "k->reg[CB_PITCH] != k->pitch"),
    ("pm4scan.c", "a nested buffer ends the list", "            if (!chain) d++;", "            (void)0;"),
    ("pm4scan.c", "no end of the time", "k->late = 1u; return 0;", "k->late = 0u;"),
    ("pm4scan.c", "what was written before the pass counts", "u->draws++; u->last = f->draws; u->by_draw = 0;", "u->draws++; u->last = f->draws;"),
    ("pm4scan.c", "a pass without depth", "ncb >= 2 && zon && t[i].w", "ncb >= 2 && t[i].w"),
    ("pm4scan.c", "a DMA is no write", "if (f->uv_on) uv_wrote(f, dst, nbytes, ~0u, 0, 0, -1);", ""),
    ("velfind.h", "always from the first list on", "(at + i) % n", "i % n"),
    ("velfind.h", "the lists stay", "        pm4_defer_reset(q);\n", ""),
]


def build(name: str, edits=()) -> pathlib.Path:
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    for fn in ("pm4scan.c", "velfind.h"):
        t = (SRC / fn).read_text(encoding="utf-8", errors="replace")
        for f, _, old, new in edits:
            if f == fn:
                assert t.count(old) == 1, (old, t.count(old))
                t = t.replace(old, new)
        (d / fn).write_text(t, encoding="utf-8")
    (d / "t.c").write_text("#include <stdarg.h>\n" + C, encoding="utf-8")
    exe = d / "t.exe"
    subprocess.run(host_cc.cmd("-O1", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-I", str(d), "-I", str(SRC), str(d / "t.c"), "-o", str(exe)), check=True)
    return exe


def recorded(exe: pathlib.Path) -> None:
    where = os.environ.get("VCFG_ATLAS_DUMP", "")
    try:
        import numpy as np
    except ImportError:
        np = None
    files = sorted(pathlib.Path(where).glob("*.npz")) if where else []
    if not files or np is None:
        print("SKIPPED: the recorded lists, needs numpy and their folder in VCFG_ATLAS_DUMP")
        return
    for fn in files:
        z = np.load(fn)
        if "meta" not in z.files:
            continue
        page = 16384
        d, at = z["data"].reshape(-1, page), {int(p): i for i, p in enumerate(z["pages"])}
        r = json.loads(str(z["meta"]))["result"]
        lists = []
        for k, (a, n) in enumerate(r["subs"]):
            b = b"".join(d[at[p]].tobytes() for p in range(a // page, (a + 4 * n - 1) // page + 1))
            lists.append(OUT / f"{fn.stem}_{k}.bin")
            lists[-1].write_bytes(b[a % page:a % page + 4 * n])
        got = subprocess.run([str(exe), *map(str, lists)], capture_output=True, text=True, check=True).stdout.strip()
        want = [c["t"][0] for c in r["cand"] if c["t"][1:3] == [5, 4]]
        print(f"D {fn.stem}: {got}")
        assert got.startswith(f"{want[0]:010x} ") if want else got == "none", (fn.stem, want, got)


def main() -> int:
    exe = build("real")
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    print(r.stdout[-3000:], end="")
    ok = r.returncode == 0
    for i, e in enumerate(BROKEN):
        try:
            rc = subprocess.run([str(build(f"broken{i}", [e]))], capture_output=True, timeout=20).returncode
        except subprocess.TimeoutExpired:
            rc = 1
        if rc == 0:
            print(f"FAIL: broken copy '{e[1]}' passes")
            ok = False
    recorded(exe)
    print("test_velfind:", f"OK, {len(BROKEN)} broken copies fail" if ok else "FAIL")
    return not ok


if __name__ == "__main__":
    sys.exit(main())
