#!/usr/bin/env python3
"""sysflex probe (beta21 item 1a, classic/source/sysflex_probe.h): host tests of the probe core with fake system calls.

The core between "/* sysflex core */" and "/* end sysflex core */" is compiled with the host cc. SfOps point at fakes:
the "system pool" hands out host memory, the fake GPU executes the phc.ll semantics (sum, threads, first dwords per
16 KB page, then SF_NEW ^ dword index over the block) on the buffers the probe gave to ops->dcb.

Cases: PASS (direct 0x33 and via mprotect), FAIL(api), FAIL(map), FAIL(noprot), GPU timeout with leak (nothing freed,
item stays armed), late label (freed after the label), nosubmit, mismatch, budget drop (trial and ladder), game noise
(one retry), size ladder (96/64/24/none), placement (near GPU mapping = FAIL; a VA ending in ...8000 is fine), cached
PASS/FAIL (no stage runs), RUNNING -> FAIL(crash) (no stage runs), no second run, marker write refused (nothing runs),
free only after the label plus 4 flips, RUNNING written before the first map. Plus source checks of the PS4 glue.
"""
import pathlib
import re
import subprocess
import sys
import tempfile

import host_cc  # noqa: E402  (tools/tests)

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
SF_H = (SRC / "sysflex_probe.h").read_text(encoding="utf-8")
MAIN_C = (SRC / "main.c").read_text(encoding="utf-8")


def between(src, a, b):
    s = src.find(a)
    assert s >= 0, f"marker not found: {a}"
    e = src.find(b, s)
    assert e > s, f"marker not found: {b}"
    return src[s:e]


CORE = between(SF_H, "/* sysflex core */", "/* end sysflex core */")

HARNESS = r"""
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
""" + CORE + r"""
/* ---- fakes ---- */
#define MB 0x100000ull
static const char *M;                 /* mode */
static int mode(const char *m) { return strstr(M, m) != NULL; }
static uint64_t g_now = 1000000, g_pool = 200 * MB, g_used = 0, g_hint = 0;
static uint32_t g_flipc = 1000;
static int64_t g_flex = 300 * MB, g_dm = 500 * MB;
static int g_maps = 0, g_unmaps = 0, g_resolves = 0, g_own_alloc = 0, g_own_freed = 0, g_stage = 0, g_max_stage = 0;
static int g_marker_before_map = -1, g_gpu_runs = 0, g_label_late = 0, g_noise_left = 0;
static uint32_t g_flips_at_label = 0, g_flips_at_free = 0;
static char g_ok[128] = "", g_tf[256] = "";
static int g_has_ok = 0;
typedef struct { void *va, *raw; uint64_t len; int prot; int charged; } Blk;
static Blk g_b[16];
static uint64_t g_over, g_over_n;   /* "overmap": the game maps 2 MiB of its own over the block of the size try */
static int g_over_hit, g_over_parts;
static uint64_t c_code, c_pool, c_out, c_lbl; static uint32_t c_pool_sz, c_out_sz, c_seq;

static int f_resolve(int *rc) { g_resolves++; *rc = mode("api_missing") ? (int)0x80020002 : 0; return !mode("api_missing"); }
static int f_map(void **va, uint64_t len, int prot, uint64_t hint)
{
    g_hint = hint;
    if (mode("map_fail")) return (int)0x8002000c;
    if (prot == 0x33 && (mode("noprot") || mode("viaprot"))) return (int)0x80020016;
    if (g_used + len > g_pool) return (int)0x8002000c;
    if (g_marker_before_map < 0) g_marker_before_map = g_has_ok && strncmp(g_ok, "RUNNING", 7) == 0;
    for (int i = 0; i < 16; i++) if (!g_b[i].va) {
        size_t al = 0x10000;
        uint8_t *raw = malloc(len + 2 * al);
        uint8_t *p = (uint8_t *)(((uintptr_t)raw + al - 1) & ~(uintptr_t)(al - 1)) + 0x8000;   /* VA ends in ...8000 */
        g_b[i].va = p; g_b[i].raw = raw; g_b[i].len = len; g_b[i].prot = prot;
        g_b[i].charged = (mode("charge_trial") && len == SF_TRIAL) || (mode("charge_big") && len > 40 * MB);
        if (g_b[i].charged) g_flex -= (int64_t)len;
        if (mode("noise") && g_noise_left > 0) { g_noise_left--; g_flex -= 2 * MB; }
        g_used += len; g_maps++; *va = p;
        if (mode("overmap") && len > 40 * MB && !g_over) { g_over = (uint64_t)(uintptr_t)p + 8 * MB; g_over_n = 2 * MB; }
        return 0;
    }
    return -1;
}
static int f_mprotect(void *va, uint64_t len, int prot)
{
    (void)len;
    if (mode("noprot")) return (int)0x80020016;
    for (int i = 0; i < 16; i++) if (g_b[i].va == va) { g_b[i].prot = prot; return 0; }
    return -1;
}
static int f_unmap(void *va, uint64_t len)
{
    const uint64_t a = (uint64_t)(uintptr_t)va;
    if (g_over && a < g_over + g_over_n && a + len > g_over) { g_over_hit = 1; printf("ERR the game's piece is unmapped\n"); return -1; }
    for (int i = 0; g_over && i < 16; i++) if (g_b[i].va && a >= (uint64_t)(uintptr_t)g_b[i].va && a + len <= (uint64_t)(uintptr_t)g_b[i].va + g_b[i].len && len < g_b[i].len) {
        if (++g_over_parts == 2) { g_used -= g_b[i].len; free(g_b[i].raw); g_b[i].va = NULL; }
        return 0;
    }
    for (int i = 0; i < 16; i++) if (g_b[i].va == va) {
        if (g_b[i].len != len) printf("ERR unmap len\n");
        if (g_b[i].charged) g_flex += (int64_t)len;
        if (len == SF_TRIAL) g_flips_at_free = g_flipc;
        free(g_b[i].raw); g_b[i].va = NULL; g_used -= len; g_unmaps++; return 0;
    }
    printf("ERR unmap unknown\n");
    return -1;
}
static int64_t f_flex(void) { return mode("noflex") ? -1 : g_flex; }
static int64_t f_dm(void) { return g_dm; }
/* fake address space: game GPU mappings low, the pool blocks wherever the host heap put them */
static int f_vq(uint64_t va, int next, SfVq *q)
{
    static uint64_t game[4][3] = { { 0x400000, 0x800000, 0x05 }, { 0x200000000ull, 0x240000000ull, 0x33 },
                                   { 0x900000000ull, 0x900400000ull, 0x03 }, { 0x400000, 0x800000, 0x05 } };
    if (mode("hightop")) { game[3][0] = 0xE800000000ull; game[3][1] = 0xE840000000ull; game[3][2] = 0x33; }        /* no room above it */
    if (mode("busy")) { game[2][0] = 0x3100000000ull; game[2][1] = 0x3100004000ull; }                              /* and something near the next place */
    uint64_t best_lo = ~0ull, best_hi = 0; int best_prot = 0; const char *nm = "";
    for (int i = 0; i < 4; i++) {
        uint64_t lo = game[i][0], hi = game[i][1];
        if ((next ? hi > va : (lo <= va && va < hi)) && lo < best_lo) { best_lo = lo; best_hi = hi; best_prot = (int)game[i][2]; nm = "game"; }
    }
    for (int i = 0; i < 16; i++) if (g_b[i].va) {
        uint64_t lo = (uint64_t)(uintptr_t)g_b[i].va, hi = lo + g_b[i].len;
        if (g_over && lo < g_over && hi > g_over) {   /* three pieces: ours, the game's, ours */
            const uint64_t e = g_over + g_over_n;
            if (va < g_over) hi = g_over; else if (va < e) { if (g_over < best_lo) { best_lo = g_over; best_hi = e; best_prot = 0x33; nm = "game"; } continue; } else lo = e;
        }
        if ((next ? hi > va : (lo <= va && va < hi)) && lo < best_lo) { best_lo = lo; best_hi = hi; best_prot = g_b[i].prot; nm = SF_NAME; }
        if (mode("near") && g_b[i].len == SF_TRIAL) {   /* another GPU mapping 1 MiB above the block */
            uint64_t nlo = hi + MB, nhi = nlo + MB;
            if ((next ? nhi > va : (nlo <= va && va < nhi)) && nlo < best_lo) { best_lo = nlo; best_hi = nhi; best_prot = 0x32; nm = "other"; }
        }
    }
    if (best_lo == ~0ull) return (int)0x80020016;
    if (!next && !(best_lo <= va)) return (int)0x80020016;
    q->lo = best_lo; q->hi = best_hi; q->prot = best_prot; q->flex = 1; snprintf(q->name, sizeof(q->name), "%s", nm);
    return 0;
}
static uint8_t *g_own_raw;
static int f_own_alloc(uint64_t len, void **va)
{
    if (mode("no_own")) { *va = NULL; return (int)0x8002000c; }
    g_own_raw = malloc(len + 256);
    *va = (void *)(((uintptr_t)g_own_raw + 255) & ~(uintptr_t)255);
    g_own_alloc++;
    return 0;
}
static int f_own_free(void *va, uint64_t len) { (void)va; (void)len; free(g_own_raw); g_own_freed++; return 0; }
static void f_load_code(uint32_t *d) { for (int i = 0; i < 128; i++) d[i] = 0xC0DE0000u + (uint32_t)i; }
static uint32_t f_dcb(uint32_t *p, uint64_t code, uint64_t pool, uint32_t pool_sz, uint64_t out, uint32_t out_sz,
                      uint64_t lbl, uint32_t seq)
{
    c_code = code; c_pool = pool; c_pool_sz = pool_sz; c_out = out; c_out_sz = out_sz; c_lbl = lbl; c_seq = seq;
    p[0] = 0xC0001000u;
    return 64;
}
static void gpu_exec(void)
{
    uint32_t *pool = (uint32_t *)(uintptr_t)c_pool, *out = (uint32_t *)(uintptr_t)c_out;
    uint32_t pages = c_pool_sz / SF_PAGE;
    for (uint32_t g = 0; g < pages; g++) {
        for (uint32_t t = 0; t < 64; t++) {
            uint32_t s = 0, base = g * 4096u + t;
            for (uint32_t k = 0; k < 64; k++) s += pool[base + k * 64u];
            out[0] += s; out[1] += 1;
            if (t < 2) out[16 + 2 * g + t] = pool[base];
        }
    }
    for (uint32_t i = 0; i < c_pool_sz / 4u; i++) pool[i] = SF_NEW ^ i;
    if (mode("mismatch")) pool[sf_sample(77, c_pool_sz / 4u)] ^= 1u;
}
static int f_gpu_run(uint32_t *dcb, uint32_t ndw, volatile uint32_t *label, uint32_t seq, uint32_t ms, uint32_t *gus)
{
    (void)dcb; (void)ndw; (void)ms;
    g_gpu_runs++;
    if (c_pool_sz != SF_TRIAL || c_out_sz != 64u + (SF_TRIAL / SF_PAGE) * 8u || (uint64_t)(uintptr_t)label != c_lbl || seq != c_seq)
        printf("ERR dcb args\n");
    if (mode("nosubmit")) return 2;
    gpu_exec();
    if (mode("timeout")) { g_now += ms * 1000ull; return 1; }
    if (mode("late")) { g_label_late = 1; g_now += ms * 1000ull; return 1; }
    *label = seq;
    g_flips_at_label = g_flipc;
    *gus = 812;
    g_now += 812;
    return 0;
}
static void f_flush(const volatile void *va, uint64_t len) { (void)va; (void)len; }
static uint64_t f_now(void) { return g_now += 10; }
static void f_nap(uint32_t us)
{
    g_now += us;
    if (!mode("noframes") && (g_now / 16000) % 2 == 0) g_flipc++;
    if (g_label_late && c_lbl) { *(volatile uint32_t *)(uintptr_t)c_lbl = c_seq; g_flips_at_label = g_flipc; g_label_late = 0; }
}
static uint32_t f_flips(void) { return g_flipc; }
static int f_read(const char *path, char *buf, int n)
{
    if (strstr(path, "sysflex.ok") && g_has_ok) { snprintf(buf, (size_t)n, "%s", g_ok); return (int)strlen(buf); }
    return -1;
}
static int f_write(const char *path, const char *text)
{
    if (strstr(path, "sysflex.ok")) {
        if (mode("nowrite")) return -1;
        snprintf(g_ok, sizeof(g_ok), "%s", text); g_has_ok = 1;
    } else snprintf(g_tf, sizeof(g_tf), "%s", text);
    return 0;
}
static void f_log(const char *l) { printf("LOG %s\n", l); }
static void f_stage(int s) { g_stage = s; if (s > g_max_stage) g_max_stage = s; }
static const SfOps O = { f_resolve, f_map, f_mprotect, f_unmap, f_flex, f_dm, f_vq, f_own_alloc, f_own_free, f_load_code,
                         f_dcb, f_gpu_run, f_flush, f_now, f_nap, f_flips, f_read, f_write, f_log, f_stage };

int main(int argc, char **argv)
{
    M = argv[1];
    if (argc > 2) g_pool = strtoull(argv[2], NULL, 10) * MB;
    if (argc > 3) { snprintf(g_ok, sizeof(g_ok), "%s", argv[3]); g_has_ok = 1; }
    if (mode("noise")) g_noise_left = 1;
    SfResult r;
    sf_run(&O, "CUSA00512", 150, "/data/bb_probe/sysflex.ok", "/data/bb_probe/sysflex-CUSA00512.txt", &r);
    int left = 0;
    for (int i = 0; i < 16; i++) if (g_b[i].va) left++;
    printf("RES line=%s\n", r.line);
    printf("RES ok=%s", g_ok[0] ? g_ok : "-\n");
    printf("RES tf=%s", g_tf[0] ? g_tf : "-\n");
    printf("RES over_parts=%d maps=%d unmaps=%d left=%d resolves=%d own=%d own_freed=%d stage=%d max_stage=%d leaked=%d gpu_runs=%d "
           "marker_first=%d hint=0x%llx flips_label=%u flips_free=%u flex=%lld best=%llu cached=%d\n",
           g_over_parts, g_maps, g_unmaps, left, g_resolves, g_own_alloc, g_own_freed, g_stage, g_max_stage, r.leaked, g_gpu_runs,
           g_marker_before_map, (unsigned long long)g_hint, g_flips_at_label, g_flips_at_free, (long long)g_flex,
           (unsigned long long)r.best_mb, r.cached);
    /* a second boot reads the stored result */
    if (g_has_ok && !mode("nowrite")) {
        int m0 = g_maps, g0 = g_gpu_runs;
        SfResult r2;
        sf_run(&O, "CUSA00512", 150, "/data/bb_probe/sysflex.ok", "/data/bb_probe/sysflex-CUSA00512.txt", &r2);
        printf("RES second_cached=%d second_maps=%d second_gpu=%d\n", r2.cached, g_maps - m0, g_gpu_runs - g0);
    }
    return 0;
}
"""

FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)
        print("FAIL:", msg)


def build(tmp):
    c = pathlib.Path(tmp) / "sf.c"
    c.write_text(HARNESS, encoding="utf-8")
    exe = pathlib.Path(tmp) / "sf"
    subprocess.run(host_cc.cmd("-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-parameter",
                               "-Wno-unused-but-set-global",   # clang 23: the stubs keep what the probe stored
                               str(c), "-o", str(exe)), check=True)
    return exe


def run(exe, mode, pool_mb=200, ok=None):
    args = [str(exe), mode, str(pool_mb)] + ([ok] if ok is not None else [])
    out = subprocess.run(args, check=True, capture_output=True, text=True).stdout
    res = {}
    for ln in out.splitlines():
        if ln.startswith("RES "):
            body = ln[4:]
            if body.startswith(("line=", "ok=", "tf=")):
                k, v = body.split("=", 1)
                res[k] = v
            else:
                for kv in body.split():
                    k, v = kv.split("=", 1)
                    res[k] = v
    res["log"] = [ln[4:] for ln in out.splitlines() if ln.startswith("LOG ")]
    res["err"] = [ln for ln in out.splitlines() if ln.startswith("ERR")]
    return res


def logs(r, prefix):
    return [ln for ln in r["log"] if ln.startswith(prefix)]


def main():
    with tempfile.TemporaryDirectory() as tmp:
        exe = build(tmp)

        r = run(exe, "pass")
        check(r["line"] == "PASS api=1 prot=1 place=1 budget=1 cpu=1 gpu=0 best=96M", f"pass line: {r['line']}")
        check(r["ok"] == "PASS api=1 prot=1 place=1 budget=1 cpu=1 gpu=0 best=96M", f"pass ok file: {r['ok']}")
        check(r["tf"] == "SYSFLEX result: PASS api=1 prot=1 place=1 budget=1 cpu=1 gpu=0 best=96M", f"title file: {r['tf']}")
        check(r["left"] == "0" and r["own"] == "1" and r["own_freed"] == "1", f"pass frees all: {r}")
        check(r["stage"] == "0" and r["max_stage"] == "8", f"pass stages: {r['stage']} {r['max_stage']}")
        check(r["marker_first"] == "1", "RUNNING written before the first map")
        check(int(r["hint"], 16) == 0x240000000 + 0x1000000000, f"hint 64 GiB above the highest game GPU mapping: {r['hint']}")
        check(int(r["flips_free"]) - int(r["flips_label"]) >= 4, f"freed after label + 4 flips: {r}")
        for p in ("SYSFLEX probe start: title=CUSA00512 flips=150 flex=", "SYSFLEX api: map=found (rc=0)",
                  "SYSFLEX trial: 4096K prot=0x33 via=direct va=0x", "SYSFLEX gpu: PASS match=4096/4096 gpu_us=812",
                  "SYSFLEX size: best=96M kept_for_system=16M", "SYSFLEX result: PASS"):
            check(len(logs(r, p)) == 1, f"log line once: {p}")
        trial = logs(r, "SYSFLEX trial: 4096K")[0]
        check(re.search(r"flex (\d+)K -> \1K dm (\d+)K -> \2K", trial) is not None, f"trial flex/dm equal: {trial}")
        check("align64k=0" in logs(r, "SYSFLEX place:")[0] and "-> OK" in logs(r, "SYSFLEX place:")[0],
              "a VA ending in ...8000 passes (alignment logged only)")
        check(r["second_cached"] == "1" and r["second_maps"] == "0" and r["second_gpu"] == "0", "no second run")
        check(not r["err"], f"fake errors: {r['err']}")

        for m, want in (("hightop", 0x3000000000), ("hightop,busy", 0x6000000000)):
            r = run(exe, m)
            check(int(r["hint"], 16) == want and r["line"].startswith("PASS"), f"{m}: {r['hint']} {r['line']}")

        # RE Engine, 4 reports: the game puts its next piece over our block. Only what is still ours goes away
        r = run(exe, "overmap")
        check(not r["err"] and r["over_parts"] == "2" and r["left"] == "0", f"overmap: {r['err']} {r['over_parts']} {r['left']}")
        check(len(logs(r, "SYSFLEX: somebody has mapped over the block of the size try")) == 1, "overmap is logged")

        r = run(exe, "viaprot")
        check(r["line"].startswith("PASS api=1 prot=2 "), f"mprotect path: {r['line']}")
        check("via=mprotect" in logs(r, "SYSFLEX trial: 4096K")[0], "via=mprotect logged")

        r = run(exe, "api_missing")
        check(r["line"] == "FAIL(api) api=0 prot=0 place=0 budget=0 cpu=0 gpu=-1 best=0M", f"api: {r['line']}")
        check(r["maps"] == "0" and r["max_stage"] == "0", "api: nothing mapped, never armed")
        check(logs(r, "SYSFLEX api: map=missing (rc=-2147352574)"), "api missing logged")
        check(r["second_cached"] == "1" and r["second_maps"] == "0", "FAIL(api) never retried")

        r = run(exe, "map_fail")
        check(r["line"].startswith("FAIL(map) ") and r["left"] == "0" and r["stage"] == "0", f"map: {r['line']}")

        r = run(exe, "noprot")
        check(r["line"].startswith("FAIL(noprot) api=1 prot=0 ") and r["left"] == "0", f"noprot: {r['line']}")
        check(r["maps"] == "1" and r["unmaps"] == "1", "noprot: the 0x03 map is unmapped")
        check(r["second_cached"] == "1" and r["second_maps"] == "0", "FAIL(noprot) never retried")

        r = run(exe, "timeout")
        check(r["line"] == "FAIL(timeout) api=1 prot=1 place=1 budget=1 cpu=1 gpu=1 best=0M", f"timeout: {r['line']}")
        check(r["leaked"] == "1" and r["left"] == "1" and r["own_freed"] == "0", "timeout: block and own block kept")
        check(r["stage"] == "-1", "timeout: leaked state -1 (disarmed, crash line sf_probe=-1)")
        check(logs(r, "SYSFLEX leak: gpu still busy"), "leak line")
        check(r["maps"] == "1", "timeout: no size ladder")
        check(r["second_cached"] == "1" and r["second_maps"] == "0", "FAIL(timeout) never retried")

        r = run(exe, "late")
        check(r["line"].startswith("FAIL(timeout) ") and r["leaked"] == "0" and r["left"] == "0", f"late: {r}")
        check(r["own_freed"] == "1" and r["stage"] == "0", "late label: freed, disarmed")
        check(int(r["flips_free"]) - int(r["flips_label"]) >= 4, f"late label: freed after label + 4 flips: {r}")

        r = run(exe, "nosubmit")
        check(r["line"].startswith("FAIL(nosubmit) ") and "gpu=2" in r["line"] and r["left"] == "0", f"nosubmit: {r}")
        check(r["own_freed"] == "1", "nosubmit: own block freed")

        r = run(exe, "mismatch")
        check(r["line"].startswith("FAIL(mismatch) ") and "gpu=3" in r["line"] and r["left"] == "0", f"mismatch: {r}")
        check(logs(r, "SYSFLEX gpu: FAIL(mismatch) match=4095/4096"), "mismatch count")

        r = run(exe, "noframes")
        check(r["line"].startswith("FAIL(frames) ") and r["leaked"] == "1" and r["left"] == "1", f"noframes: {r}")

        r = run(exe, "charge_trial")
        check(r["line"].startswith("FAIL(budget) ") and "budget=0" in r["line"] and r["left"] == "0", f"budget: {r}")
        check(r["flex"] == str(300 * 1024 * 1024), "budget: flex restored")

        r = run(exe, "noise")
        check(r["line"].startswith("PASS "), f"game noise retried once: {r['line']}")
        check(logs(r, "SYSFLEX trial: flex") and "the game changed it" in logs(r, "SYSFLEX trial: flex")[0], "noise log")

        r = run(exe, "charge_big")
        check(r["line"].startswith("FAIL(budget) ") and r["left"] == "0", f"ladder budget: {r['line']}")

        for pool, best in ((200, "96"), (80, "64"), (40, "24")):
            r = run(exe, "pass", pool)
            check(r["line"] == f"PASS api=1 prot=1 place=1 budget=1 cpu=1 gpu=0 best={best}M", f"pool {pool}: {r['line']}")
        r = run(exe, "pass", 30)
        check(r["line"] == "FAIL(size) api=1 prot=1 place=1 budget=1 cpu=1 gpu=0 best=0M", f"pool 30: {r['line']}")

        r = run(exe, "near")
        check(r["line"].startswith("FAIL(place) ") and "place=0" in r["line"] and r["left"] == "0", f"near: {r}")
        check(r["gpu_runs"] == "0", "place: no GPU job")

        r = run(exe, "no_own")
        check(r["line"].startswith("FAIL(own) ") and r["left"] == "0", f"own: {r['line']}")

        r = run(exe, "pass", 200, "PASS api=1 prot=1 place=1 budget=1 cpu=1 gpu=0 best=64M\n")
        check(r["cached"] == "1" and r["maps"] == "0" and r["resolves"] == "0", "cached PASS: nothing runs")
        check(logs(r, "SYSFLEX cached: PASS api=1"), "cached log")

        r = run(exe, "pass", 200, "FAIL(timeout) api=1 prot=1 place=1 budget=1 cpu=1 gpu=1 best=0M\n")
        check(r["cached"] == "1" and r["maps"] == "0", "cached FAIL: never retried")

        r = run(exe, "pass", 200, "RUNNING\n")
        check(r["maps"] == "0" and r["resolves"] == "0", "RUNNING: nothing runs")
        check(r["ok"].startswith("FAIL(crash)"), f"RUNNING -> FAIL(crash): {r['ok']}")
        check(logs(r, "SYSFLEX result: FAIL(crash)"), "crash result logged")

        for txt, what in (("", "empty"), ("garbage\n", "garbage")):
            r = run(exe, "pass", 200, txt)
            check(r["maps"] == "0" and r["resolves"] == "0", f"{what} sysflex.ok: nothing runs")
            check(r["ok"].startswith("FAIL(crash)") and r["line"].startswith("FAIL(crash)"), f"{what} sysflex.ok -> FAIL(crash): {r['ok']}")

        r = run(exe, "noflex")
        check(r["maps"] == "0" and r["ok"] == "-" and r["max_stage"] == "0", f"no budget reading: no marker, nothing mapped: {r}")

        r = run(exe, "nowrite")
        check(r["maps"] == "0" and r["max_stage"] == "0", "marker refused: nothing mapped, never armed")
        check(logs(r, "SYSFLEX stop: cannot write"), "marker refusal logged")

    # PS4 glue, source checks
    io = between(MAIN_C, "PH_CALL(ph_io_tick());", "\n#ifdef VCFG_NETPOOL")
    check("SF_CALL(sf_io_tick());" in io, "io thread ticks the probe next to PH_CALL")
    check(MAIN_C.count('#include "sysflex_probe.h"') == 1, "main.c includes sysflex_probe.h once")
    inc = MAIN_C.index('#include "sysflex_probe.h"')
    check(MAIN_C.index("static int mem_on(int item)") < inc, "included after mem_on")
    check(MAIN_C.index('#include "debug_hooks.h"') < inc, "included after debug_hooks.h (physhm glue)")
    tick = between(SF_H, "static void sf_io_tick(void)", "\n}\n")
    check("mem_on(MEM_SYSFLEX_PROBE)" in tick and "f < SF_FRAME" in tick and "g_sf_done = 1;" in tick, "tick gate")
    check(tick.index("g_sf_done = 1;") < tick.index("sf_run("), "once per boot")
    glue = SF_H[SF_H.index("/* end sysflex core */"):]
    check("sceKernelMapNamedSystemFlexibleMemory(" not in glue, "the map export is resolved with dlsym, not imported")
    check('"sceKernelMapNamedSystemFlexibleMemory"' in glue, "dlsym name")
    check("o->stage(r->leaked ? -1 : 0)" in SF_H, "leak: stage -1 (crash line sf_probe=-1), item disarmed")
    check("mem_arm(MEM_SYSFLEX_PROBE)" in glue and "mem_disarm(MEM_SYSFLEX_PROBE)" in glue, "armed for the crash MEM: line")
    check("mo.quiet" in glue and "if (!mo.quiet) return 2;" in glue, "submit only at a quiet moment after a flip")
    check("vout_submit_dcb(" in glue and "sceGnm" not in glue, "the only submit path is vout_submit_dcb")
    check("MAP_FIXED" not in SF_H and "0x10 /*" not in SF_H, "no fixed maps")
    beta = between(MAIN_C, "static const char *const k_beta_on[]", "};")
    check('"sysflex_probe"' in beta, "sysflex_probe is a beta default")

    if FAILS:
        print(f"test_sysflex_probe: {len(FAILS)} failure(s)")
        sys.exit(1)
    print("test_sysflex_probe: all checks passed")


if __name__ == "__main__":
    main()
