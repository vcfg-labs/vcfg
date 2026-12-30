#!/usr/bin/env python3
"""X3 RESERVE: DirectMemory for the 2nd and 3rd generated frame, set aside before a title claims the whole pool.

Runs mlr_take and mlr_free on a small model of the pool: when it is taken, how much and where, that it is given back once and
whole, and that whoever is first (the game's allocation or mids_live.h) gets it, never both. With x3_least.h in it and its flag file away (test_x3_least.py has the rest).
"""
import json, re, subprocess, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLANG = str(Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"]) / "clang.exe")
rd = lambda n: (ROOT / "classic/source" / n).read_text(encoding="utf-8").replace("\r\n", "\n")
MAIN, HOOKS, ML, XL, BUSY = rd("main.c"), rd("debug_hooks.h"), rd("mids_live.h"), rd("x3_least.h"), rd("busy_memo.h")


def fn(s, head):
    at = s.index("\n" + head) + 1
    return s[at:s.index("\n}\n", at) + 3]


C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#define SS_RESERVE 0x800000u
#define STAGE(...) ((void)0)
typedef int32_t s32x;
static struct { int fg_mult, target_hz, framegen, render_mode; } g_cfg;
static size_t flexmem, shaved, upsb;
static int32_t sceKernelAvailableFlexibleMemorySize(size_t *n) { *n = flexmem; return 0; }
static size_t total_shaved_bytes(void) { return shaved; }
static size_t shave_tails_unmapped(void) { return 0; }
static size_t mlr_ups_bytes(void) { return upsb; }
#define LOG_DIR "/d"
static char g_title_id[16] = "CUSA00001", file[96]; static int have, wrote;
static int mlr_read(const char *p, char *t, size_t n) { if (strcmp(p, "/d/flex120-CUSA00001")) abort(); if (have) snprintf(t, n, "%s", file); return have; }
static int sceKernelOpen(const char *p, int f, int m) { (void)f; (void)m; if (strcmp(p, "/d/flex120-CUSA00001")) abort(); return 3; }
static long sceKernelWrite(int fd, const void *b, size_t n) { (void)fd; memcpy(file, b, n); file[n] = 0; have = 1; wrote++; return (long)n; }
static int sceKernelClose(int fd) { return fd; }
static void known(int mb) { have = mb >= 0; if (have) snprintf(file, sizeof(file), "%d MB\n", mb); }
static int g_ss_held; static long g_pre_mem_phys; static int flag, own, refuse, nomap;
static int mlr_on(void) { return flag; }
static void own_alloc_inc(void) { own++; } static void own_alloc_dec(void) { own--; }
static struct { long phys; size_t sz; void *va; int maps; } B; static int allocs, frees;
static size_t dm_avail(size_t a) { (void)a; return 0; }
static int sceKernelAllocateDirectMemory(long s, long e, size_t n, size_t al, int t, long *p) { if (refuse || own != 1 || t != 3 || al != 0x200000 || e - s < (long)n) return -1; *p = e - (long)n; B.phys = *p; B.sz = n; allocs++; return 0; }
static int sceKernelMapDirectMemory(void **a, size_t n, int pr, int f, long p, size_t al) { (void)pr; (void)f; (void)al; if (nomap || p != B.phys || n != B.sz) return -1; *a = B.va = malloc(n); memset(*a, 7, n); B.maps = 1; return 0; }
static int sceKernelMunmap(void *a, size_t n) { if (a != B.va || n != B.sz || !B.maps || own != 1) abort(); free(a); B.maps = 0; return 0; }
static int sceKernelReleaseDirectMemory(long p, size_t n) { if (p != B.phys || n != B.sz || B.maps) abort(); frees++; return 0; }
static void *g_mlr_va; static long g_mlr_phys; static volatile size_t g_mlr_sz;
#define VCFG_TRACE_VERSION "9.9"
#define INJECT_AFTER_FLIPS 120
static uint32_t g_flips, g_vo_submit_flips; static volatile int g_menu_open, g_xl_refused;
static char g_game_ver[8] = "01.00"; static int g_xl_trial, g_rm_blamed; static void rm_blame(void) { abort(); } static void lg(const char *f, ...) { (void)f; }
#define RM_TRYING 0
#define UA_TRYING 0
#define CR_TRYING 0
static int safe_marker(int op) { (void)op; abort(); return 0; } static int sceKernelFsync(int fd) { (void)fd; return 0; }
typedef struct { void *unk01, *unk02; int isFlexibleMemory; } OrbisKernelVirtualQueryInfo; static int sceKernelVirtualQuery(const void *a, int f, void *v, size_t n) { (void)a; (void)f; (void)v; (void)n; return -1; }
""" + BUSY[BUSY.index("/* mark core"):BUSY.index("/* end mark core */")] + "\n" + fn(HOOKS, "static int __attribute__((unused)) mlr_free(const char *why)") + "#define MLR_FLEX_LEFT 0x2800000u\n" + re.search(r"static void mlr_path[^\n]*\n", MAIN)[0] + fn(MAIN, "static int mlr_count(int more, size_t flex, int scaled)") + fn(MAIN, "static int mlr_write(const char *p, const char *t, int sync)") + XL + "static size_t xl_pool_bytes(void) { return 0; }\n" + fn(MAIN, "static void mlr_note(void)") + fn(MAIN, "static void mlr_take(void)\n{") + r"""
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)
static void set(int m, int hz, int fg, int held, int fl) { g_cfg.fg_mult = m; g_cfg.target_hz = hz; g_cfg.framegen = fg; g_ss_held = held; flag = fl; g_pre_mem_phys = 0x127800000L; allocs = frees = refuse = nomap = 0; }
int main(void)
{
    known(400);
    for (int m = 2; m <= 5; m++) for (int hz = 60; hz <= 120; hz += 20) for (int k = 0; k < 8; k++) {
        set(m, hz, k & 1, k >> 1 & 1, k >> 2); mlr_take();
        const size_t want = k == 7 && hz == 120 ? m == 3 ? 0x800000u : m == 4 ? 0x1000000u : 0u : 0u;
        CHECK(g_mlr_sz == want && allocs == (want != 0) && !own, "x%d %d Hz, case %d: 0x%zx, not 0x%zx", m, hz, k, (size_t)g_mlr_sz, want);
        if (want) {
            int clean = 1; for (size_t i = 0; i < want; i += 4093) clean &= !((char *)g_mlr_va)[i];
            CHECK(clean && g_mlr_phys + (long)want == g_pre_mem_phys, "black, right below the reserve of 8 MB");
            CHECK(mlr_free("t") == 1 && frees == 1 && !g_mlr_sz && !own, "given back"); CHECK(!mlr_free("t") && frees == 1, "once");
        }
    }
    /* the game keeps what it needs to load a save. 74 MB: CUSA18723 on a base PS4, three kinds of start (console 2026-12-24) */
    { static const struct { int mb, scaled, x, want; } r[] = { { 74, 0, 4, 2 }, { 74, 0, 3, 1 }, { 74, 1, 4, 0 }, { 74, 1, 3, 0 }, { 80, 1, 3, 1 }, { 79, 1, 3, 0 }, { 88, 1, 4, 2 }, { 87, 1, 4, 1 }, { 64, 0, 4, 2 }, { 63, 0, 4, 1 },
                                                               { 56, 0, 4, 1 }, { 55, 0, 4, 0 }, { 0, 0, 4, 0 }, { -1, 0, 4, 0 }, { 400, 1, 4, 2 } };
      for (unsigned i = 0; i < sizeof(r) / sizeof(r[0]); i++) { set(r[i].x, 120, 1, 1, 1); g_cfg.render_mode = r[i].scaled ? 2 : 0; known(r[i].mb); mlr_take();
        CHECK(g_mlr_sz == (size_t)r[i].want * 0x800000u, "%d MB, scale %d, x%d: %zu MB", r[i].mb, r[i].scaled, r[i].x, (size_t)g_mlr_sz >> 20); mlr_free("t"); }
      g_cfg.render_mode = 0; }
    /* what frame 120 writes down: the same number whatever of ours is there, once */
    { static const struct { int free, shaved, ups; } r[] = { { 60, 14, 0 }, { 52, 22, 0 }, { 28, 22, 24 }, { 36, 14, 24 }, { 68, 6, 0 } };
      have = wrote = 0; g_ss_held = 1;
      for (unsigned i = 0; i < sizeof(r) / sizeof(r[0]); i++) { flexmem = (size_t)r[i].free << 20; shaved = (size_t)r[i].shaved << 20; upsb = (size_t)r[i].ups << 20; mlr_note(); CHECK(wrote == 1 && !strcmp(file, "74 MB\n"), "case %u: %s", i, file); }
      flexmem = 10u << 20; mlr_note(); CHECK(wrote == 2, "another number"); g_ss_held = 0; flexmem = 0; mlr_note(); CHECK(wrote == 2, "a title without the display reserve"); }
    known(400);
    set(4, 120, 1, 1, 1); refuse = 1; mlr_take(); CHECK(!g_mlr_sz && !frees && !own, "no memory: as without it");
    set(4, 120, 1, 1, 1); nomap = 1; mlr_take(); CHECK(!g_mlr_sz && frees == 1 && !own, "not mapped: given back");
    set(4, 120, 1, 1, 1); mlr_take(); const size_t sz = __atomic_exchange_n(&g_mlr_sz, 0u, __ATOMIC_ACQ_REL); CHECK(sz == 0x1000000u && !mlr_free("t") && !frees, "mids_live.h was first");
    printf("%d wrong\n", bad);
    return bad != 0;
}
"""
with tempfile.TemporaryDirectory() as d:
    f, exe = Path(d, "t.c"), Path(d, "t.exe")
    f.write_text(C, encoding="utf-8")
    subprocess.run([CLANG, "-O1", "-w", str(f), "-o", str(exe)], check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
print(r.stdout, end="")
assert r.returncode == 0
hook = HOOKS[HOOKS.index("int32_t sceKernelAllocateDirectMemory_hook(long s, long e"):]
i = hook.index('mlr_free("the game needs it")')
assert hook.index("r = shave_game_alloc(") < i < hook.index("// Step 5: Memory valve fallback"), "first the arena is cut, then ours goes, before the display reserve"
assert ": 0x800000u) + g_mlr_sz;" in fn(HOOKS, "static int32_t shave_game_alloc("), "the arena may be cut by that much more"
step = ML[ML.index("if (g_mlr_sz && g_ext_one"):]
assert step.index("__atomic_exchange_n(&g_mlr_sz, 0u") < step.index("ML_TAKEN") < step.index("size_t avail = dm_avail("), "taken in one step, before the pool is asked"
assert re.search(r"\|\| t\[0\] != '0'", fn(MAIN, "static int mlr_on(void)\n{")), "the file with 0 switches it off"
assert "#define MLR_FLEX_LEFT 0x2800000u\n" in MAIN
print("PASS test_x3_reserve")
