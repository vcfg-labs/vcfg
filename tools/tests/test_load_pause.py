#!/usr/bin/env python3
"""load_pause (classic/source/load_pause.h): the canvas work pool goes to the game during a loading screen and comes back after it.
The real header runs here with stand-ins for the memory valve and its recovery: one pause per real load, none before the steady
mark or twice in 30 s, no recovery while it holds, the resume with a margin or after a limit, nothing at all without the flag."""
import json
import pathlib
import subprocess
import sys

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "load_pause"


def read(n):
    return (SRC / n).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


HDR, MAIN, HOOKS, FIT = read("load_pause.h"), read("main.c"), read("debug_hooks.h"), read("mem_fit.h")
T = r"""
#include <stdio.h>
#include <stdarg.h>
#include <string.h>
#include <stdint.h>
#include <stddef.h>
#define MB ((size_t)1u << 20)
#define VCFG_NP_STATE_DEFINED
enum { MEM_LOAD_PAUSE = 7 };
static int flag_on, armed, loading, g_inject_on, g_mbuf_state, g_np_mem, g_np_work, busy, asks;
static volatile int g_mem_hibernating;
static volatile uint32_t g_hibernated_at_flip;
static uint32_t g_flips, g_vo_submit_flips;
static uint8_t *g_work, pool[1];
static void *g_pre_work, *g_pre_mem, *g_pbuf;
static long g_pre_work_phys;
static size_t g_pre_work_sz, g_hibernated_work_sz, dm, hole;
static volatile uint32_t g_lp_pauses;
static int apart, struck;   // apart: the hole of the pool does not join the free block
static char lines[8192];
static int mem_on(int i) { return i == MEM_LOAD_PAUSE && flag_on; }
static void mem_arm(int i) { armed |= 1 << i; }
static void mem_disarm(int i) { armed &= ~(1 << i); }
static int gv_loading_now(void) { asks++; return loading; }
static size_t dm_avail_range(long s, long e, size_t a, long *o) { (void)a; (void)o; asks++; return s == 0x1000000 && e == s + (long)g_hibernated_work_sz ? hole : 0; }
static void mem_strike_kept(int i) { struck |= 1 << i; }
static size_t dm_avail(size_t a) { (void)a; asks++; return dm; }
static size_t sceKernelGetDirectMemorySize(void) { return 5000u * MB; }
static void STAGE(const char *f, ...) { va_list a; va_start(a, f); size_t n = strlen(lines);
    if (n > sizeof(lines) - 400) { va_end(a); return; }
    vsnprintf(lines + n, 390, f, a); strcat(lines, "\n"); va_end(a); }
static int hibernate_work_dm(long s, long e, size_t al)
{
    (void)s; (void)e; (void)al;
    g_mem_hibernating = 1; g_hibernated_at_flip = g_flips; g_hibernated_work_sz = g_pre_work_sz;
    if (busy) return 0;
    g_pre_work = NULL; g_work = NULL; if (apart) hole = g_pre_work_sz; else dm += g_pre_work_sz;
    return 1;
}
#include "HDR"
static int fails;
#define CHECK(c) do { if (!(c)) { printf("line %d: %s\n%s", __LINE__, #c, lines); fails++; } } while (0)
static uint64_t now;
static int recovered_at;
// one flip: the IO thread twice, then the flip thread's recovery (main.c: 180 flips from the stamp)
static void flips(int n)
{
    while (n--) {
        g_flips++;
        for (int i = 0; i < 2; i++) { now += 8000; lp_io_tick(now); }
        if (g_mem_hibernating && g_flips >= g_hibernated_at_flip + 180u && (g_pre_work || hole >= g_hibernated_work_sz || dm >= g_hibernated_work_sz)) {
            if (!g_pre_work) { g_pre_work = pool; if (hole >= g_hibernated_work_sz) hole = 0; else dm -= g_hibernated_work_sz; }
            g_work = pool; g_mem_hibernating = 0; recovered_at = (int)g_flips;
        }
    }
}
static int count(const char *s) { int n = 0; for (const char *p = lines; (p = strstr(p, s)); p++) n++; return n; }
static void start(uint32_t f)
{
    memset(&g_ldp, 0, sizeof(g_ldp)); lines[0] = 0; now = 1000000; recovered_at = 0; asks = 0;
    flag_on = 1; armed = loading = busy = 0; g_inject_on = 8; g_mbuf_state = 1; g_np_mem = g_np_work = 0; g_mem_hibernating = 0;
    g_hibernated_at_flip = 0; g_flips = f; g_work = pool; g_pre_work = pool; g_pre_mem = pool; g_pbuf = NULL;
    g_pre_work_phys = 0x1000000; g_pre_work_sz = 60 * MB; dm = 20 * MB; hole = 0; apart = struck = 0; g_lp_pauses = 0;
}
int main(void)
{
    // a level load: paused after 60 flips, held through all of it, back 120 flips after it
    start(2000); loading = 1; flips(59); CHECK(!g_mem_hibernating); flips(3);
    CHECK(g_mem_hibernating && !g_work && armed == 1 << MEM_LOAD_PAUSE && dm == 80 * MB && count("FG paused, freed") == 1);
    flips(1000); CHECK(g_mem_hibernating && !recovered_at);
    loading = 0; flips(118); CHECK(g_mem_hibernating && count("loading ended") == 1);
    flips(20); CHECK(!g_mem_hibernating && g_work && count("resume at flip") == 1 && armed);
    flips(700); CHECK(!armed && count("load_pause:") == 3);
    // the game took part of it: the resume waits for the margin, and no longer than 600 flips
    start(2000); loading = 1; flips(70); dm = 65 * MB; loading = 0; flips(400); CHECK(g_mem_hibernating);
    dm = 80 * MB; flips(20); CHECK(!g_mem_hibernating);
    start(2000); loading = 1; flips(70); dm = 65 * MB; loading = 0; flips(590); CHECK(g_mem_hibernating); flips(20);
    CHECK(!g_mem_hibernating && count("without the margin") == 1);
    // the game kept all of it: said once
    start(2000); loading = 1; flips(70); dm = 0; loading = 0; flips(1400);
    CHECK(g_mem_hibernating && !armed && count("the game kept it") == 1 && struck == 1 << MEM_LOAD_PAUSE);
    // CUSA02010: 24 MB of pool between two blocks of ours, 46 MB free before and after. No wait of 600 flips
    start(2000); apart = 1; g_pre_work_sz = 24 * MB; dm = 46 * MB; loading = 1; flips(70); CHECK(g_mem_hibernating && dm == 46 * MB && g_lp_pauses == 1);
    loading = 0; flips(140); CHECK(!g_mem_hibernating && dm == 46 * MB && !count("without the margin")); flips(700); CHECK(!armed && !struck);
    // the same, and the game has the hole, or the rest: it waits
    for (int i = 0; i < 2; i++) {
        start(2000); apart = 1; g_pre_work_sz = 24 * MB; dm = 46 * MB; loading = 1; flips(70); if (i) dm = 20 * MB; else hole = 0;
        loading = 0; flips(400); CHECK(g_mem_hibernating); flips(220); CHECK(!g_mem_hibernating && count("without the margin") == 1);
    }
    // a second stage of the same load keeps the pause
    start(2000); loading = 1; flips(70); loading = 0; flips(60); loading = 1; flips(500); CHECK(g_mem_hibernating);
    loading = 0; flips(140); CHECK(!g_mem_hibernating && count("FG paused") == 1);
    // short dark scenes, the start of the game, 30 s between two
    start(2000); for (int i = 0; i < 20; i++) { loading = 1; flips(50); loading = 0; flips(5); } CHECK(!lines[0]);
    start(200); loading = 1; flips(500); CHECK(!g_mem_hibernating); flips(30); CHECK(g_mem_hibernating);
    start(2000); loading = 1; flips(70); loading = 0; flips(800); loading = 1; flips(70); CHECK(!g_mem_hibernating && count("FG paused") == 1);
    flips(1000); CHECK(count("FG paused") == 2);
    // what is refused is refused once per load, and touches nothing
    struct { const char *why; } r[] = {{"FG does not run"}, {"has paused FG already"}, {"outlive"}, {"not DirectMemory"}, {"present-copy"}, {"too small"}, {"enough DirectMemory"}};
    for (int i = 0; i < 7; i++) {
        start(2000);
        if (i == 0) g_inject_on = 0;
        if (i == 1) { g_mem_hibernating = 1; g_hibernated_at_flip = 100000; }
        if (i == 2) g_pre_mem = NULL;
        if (i == 3) g_np_work = 1;
        if (i == 4) g_pbuf = pool;
        if (i == 5) g_pre_work_sz = 2 * MB;
        if (i == 6) dm = 64 * MB;
        loading = 1; flips(300);
        CHECK(count(r[i].why) == 1 && count("load_pause:") == 1 && g_pre_work && !armed);
    }
    start(2000); g_pre_mem = NULL; g_np_mem = 1; loading = 1; flips(70); CHECK(g_mem_hibernating);   // the scanout is in the netpool
    // a busy GPU: nothing released, the usual recovery brings FG back, no crash is blamed on it
    start(2000); busy = 1; loading = 1; flips(70); CHECK(g_pre_work && !armed && count("busy") == 1);
    flips(300); CHECK(!g_mem_hibernating);
    // the IO thread hangs: FG comes back by itself
    start(2000); loading = 1; flips(70); flag_on = 0; flips(200); CHECK(!g_mem_hibernating);
    // without the flag nothing is even asked
    start(2000); flag_on = 0; loading = 1; flips(300); CHECK(!asks && !lines[0] && !g_mem_hibernating);
    CHECK(lp_room(60 * MB + 1, 100 * MB) == 94 * MB && lp_room(60 * MB, 3 * MB) == 63 * MB);
    return fails != 0;
}
"""


def run(name, hdr):
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "hdr.h").write_text(hdr, encoding="utf-8", newline="\n")
    (d / "t.c").write_text(T.replace('"HDR"', '"hdr.h"'), encoding="utf-8", newline="\n")
    exe = d / "t.exe"
    c = subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-o", str(exe), str(d / "t.c"), cc=host_cc.find(str(LLVM / "clang.exe"), "clang", "cc", "gcc")), capture_output=True, text=True)
    if c.returncode:
        return 2, c.stderr
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout


def main():
    fail = False
    rc, out = run("t", HDR)
    if rc:
        print(out)
        fail = True
    for name, a, b in (("gap", "if (s->pause_us && now_us", "if (0 && now_us"),
                       ("once", "        s->answered = 1;\n", ""),
                       ("early", "flips < LP_FIRST_FLIPS", "0"),
                       ("hold", "    case LP_DO_HOLD: lp_hold(flips); break;", "    case LP_DO_HOLD: break;"),
                       ("margin", "if (!lp_ready(dm2m, hole, sz, g_ldp_free_before))", "if (0)"),
                       ("hole", "(work_sz && hole >= work_sz", "(0 && hole >= work_sz"),
                       ("stage2", "if (loading) { s->st = LP_PAUSED; return LP_DO_HOLD; }", "")):
        assert HDR.count(a) == 1, name
        rc, out = run("m_" + name, HDR.replace(a, b))
        if rc != 1:
            print(f"FAIL: the copy without \"{name}\" gives {rc}\n{out}")
            fail = True
    recover = MAIN[MAIN.index("static int try_recover_hibernated_work_at("):]
    recover = recover[:recover.index("\n}\n")]
    for ok, what in (("cur_flips < hib_flip + 180u) return 0;" in recover and "&g_hibernated_at_flip" in recover, "the recovery waits from the stamp the hold moves"),
                     ("lp_io_tick(sceKernelGetProcessTime());" in MAIN[MAIN.index("static void *io_thread("):], "it runs on the IO thread"),
                     ("gv_set_load_gate(g_load_gate || mem_on(MEM_LOAD_PAUSE));" in MAIN, "the detector is armed"),
                     (MAIN.index("    mem_flags_read();") < MAIN.index("gv_set_load_gate(g_load_gate ||"), "the flag is read before it"),
                     ("static int hibernate_work_dm(long s, long e, size_t eff_align)" in HOOKS, "the valve's own release"),
                     ("#define MF_DM_MARGIN   ((size_t)32u << 20)" in FIT, "the same margin as mem_fit.h"),
                     ("#define INJECT_AFTER_FLIPS 120\n" in MAIN, "the first flips")):
        if not ok:
            print("FAIL: wiring:", what)
            fail = True
    print("test_load_pause:", "FAIL" if fail else "OK")
    return fail


if __name__ == "__main__":
    sys.exit(main())
