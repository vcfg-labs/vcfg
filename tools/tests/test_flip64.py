#!/usr/bin/env python3
"""FLIP64 (issue #11): a flip of 24 to 192 command buffers gets generated frames when flip64 is on.

Compiles the real pieces of main.c on the PC with AddressSanitizer: the pool, the limit, the gate of flip_inner_ex and
its list builder. Every count from 0 to 198 goes through, with the flag on and off, with our buffer in place of the last
entry and behind it, and with the pool empty; four threads then share the pool.
Source checks: the slot is given back on every way out, and the code that puts buffers between the game's own keeps
GV_MAXE as its limit.
"""
from __future__ import annotations

import pathlib
import re
import subprocess
import tempfile
import unittest

import host_cc

SRC = pathlib.Path(__file__).resolve().parents[2] / "classic" / "source"


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8").replace("\r\n", "\n")


M = read("main.c")
GNM = M[M.index("static int32_t flip_inner_ex(int has_wl"):M.index("int32_t sceGnmSubmitAndFlipCommandBuffers_hook(")]


def between(s: str, a: str, b: str) -> str:
    i = s.index(a)
    return s[i:s.index(b, i)]


HARNESS = r"""
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "fg_state.h"
#define INJECT_AFTER_FLIPS 120
@MAXE@
@SCRATCH@
@POOL@
static int g_inject_on = 8;
static uint32_t g_flips = 500, g_pitch = 1920;
static uint64_t g_buf[16] = { 1, 1, 1 };
static uint16_t g_buf_pitch[16];
static uint32_t g_prev_idx, g_prev2_idx;
@IDX@
static __thread uint32_t t_why;
static void lg(const char *f, ...) { (void)f; }
static void fgs_note(uint32_t w) { t_why = w; }
static void fgs_pass(uint32_t w, int v, const char *s) { (void)v; (void)s; t_why = w; }
#define CHECK(c) do { if (!(c)) { printf("line %d count %u: %s\n", __LINE__, count, #c); exit(1); } } while (0)

/* returns the entries handed to the driver, 0 = the game's own list went out */
static uint32_t flip(uint32_t count, int whole, int hold)
{
    const uint32_t index = 1, tail_dw = 64, n = 100;
    const int osd_only = 0;
    static uint32_t ours[1];
    void *mine = ours;
    void **dcb = calloc(count + 1u, sizeof(*dcb)), **ccb = calloc(count + 1u, sizeof(*ccb));
    uint32_t *dcbSz = calloc(count + 1u, 4), *ccbSz = calloc(count + 1u, 4), ret = 0;
    for (uint32_t i = 0; i < count; i++) { dcb[i] = (void *)(uintptr_t)(0x1000u + i); dcbSz[i] = 1024u + i * 4u; ccb[i] = (void *)(uintptr_t)(0x9000u + i); ccbSz[i] = i; }
    if (count && whole) dcbSz[count - 1u] = tail_dw * 4u;
    t_why = FGW_NONE;
    {
    @BIG@
    const uint32_t own_n = count;
@NOTE@
@GATE@
        const uint32_t last = count - 1u;
@LISTS@
        if (hold) sched_yield();
        for (uint32_t i = 0; i + 1u < count; i++) CHECK(d2[i] == dcb[i] && s2[i] == dcbSz[i] && c2[i] == ccb[i] && cs2[i] == ccbSz[i]);
        CHECK(d2[ncount - 1u] == mine && s2[ncount - 1u] == n * 4u && !c2[ncount - 1u]);
        CHECK(ncount == count + (whole ? 0u : 1u));
        if (!whole) CHECK(d2[last] == dcb[last] && s2[last] == dcbSz[last] - tail_dw * 4u);
        CHECK((count >= GV_MAXE) == (big >= 0));
        if (fss >= 0) __atomic_store_n(&s_flip_scr[fss].busy, 0, __ATOMIC_RELEASE);
        ret = ncount;
    }
    }
    free(dcb); free(ccb); free(dcbSz); free(ccbSz);
    return ret;
}
static void *worker(void *a)
{
    for (uint32_t i = 0; i < 20000; i++) {
        uint32_t count = 1u + (i * 7u + (uint32_t)(uintptr_t)a) % 192u;
        CHECK(flip(count, (int)(i & 1u), 1));
    }
    return NULL;
}
static void counters(void)
{
    uint32_t count = 0;
    char b[384];
    const uint64_t s = 1000000ull;
    memset(&g_flst, 0, sizeof(g_flst));
    CHECK(!flst_line(1, 192, b, sizeof(b)));
    const uint32_t c[] = {1, 23, 24, 64, 65, 192, 193, 5};
    for (uint32_t i = 0; i < 8; i++) { count = c[i]; flst_note(count, 192); if (count <= 192) flst_sent(count, 0, count != 64); }
    count = 80; flst_sent(count, (int32_t)0x80290012, 1);
    CHECK(g_flst.last == 5 && g_flst.max == 193 && g_flst.mid == 2 && g_flst.mid_gen == 1 && g_flst.high == 3 && g_flst.high_gen == 2 && g_flst.over == 1 && g_flst.refused == 1);
    flst_check(10); flst_check(40);
    CHECK(!flst_line(5 * s, 192, b, sizeof(b)) && !flst_line(14 * s, 192, b, sizeof(b)) && flst_line(15 * s, 192, b, sizeof(b)));
    CHECK(!strcmp(b, "flip64: most 193 command buffers in one flip, last 5 | 24-64: 2 flips, 1 generated | 65+: 3 flips, 2 generated | "
                     "over the limit of 192: 1 | refused 1 (0x80290012) | memory check avg 25 us, max 40 us"));
    CHECK(!flst_line(1000 * s, 192, b, sizeof(b)));            /* nothing new: no line */
    flst_note(30, 23);
    CHECK(g_flst.over == 2 && flst_line(1000 * s, 23, b, sizeof(b)));
    flst_note(30, 23);
    CHECK(!flst_line(1089 * s, 23, b, sizeof(b)) && flst_line(1090 * s, 23, b, sizeof(b)));
    memset((void *)&g_flst, 0xFF, sizeof(g_flst)); g_flst.mid = 0xFFFFFFF0u; g_flst.chk_n = 1;
    CHECK(flst_line(9000 * s, 192, b, sizeof(b)) && strlen(b) < 318 && strstr(b, "(0xffffffff)") && strstr(b, "max 4294967295 us"));   /* buffer of io_thread: 320 */
    memset(&g_flst, 0, sizeof(g_flst));
}
int main(void)
{
    uint32_t count = 0;
    counters();
    for (g_flip64_on = 0; g_flip64_on < 2; g_flip64_on++)
        for (count = 0; count <= 198; count++)
            for (int whole = 0; whole < 2; whole++) {
                const uint32_t max = g_flip64_on ? 192u : 23u, out = flip(count, whole, 0);
                CHECK(out == (count && count <= max ? count + (whole ? 0u : 1u) : 0u));
                CHECK(t_why == (!count ? FGW_BAD_DCB : count > max ? FGW_TOO_MANY_DCB : FGW_NONE));
                for (int i = 0; i < 4; i++) CHECK(!g_flip_big[i].busy);
            }
    /* both limits, both ends of the list: 175 of 199 counts are large, 134 above 64 */
    CHECK(g_flst.max == 198 && g_flst.mid == 4u * 41u && g_flst.high == 4u * 134u && g_flst.over == 2u * 175u + 2u * 6u);
    g_flip64_on = 1;
    for (int i = 0; i < 4; i++) CHECK(flip_big_acq() == i);
    count = 48; CHECK(flip(count, 0, 0) == 0 && t_why == FGW_NO_SCRATCH);
    count = 23; CHECK(flip(count, 0, 0) == 24);                /* the usual lists do not need the pool */
    for (int i = 0; i < 4; i++) CHECK(g_flip_big[i].busy == 1); /* a flip without a slot gives none back */
    for (int i = 0; i < 4; i++) flip_big_rel(&i);
    pthread_t th[4];
    for (uintptr_t i = 0; i < 4; i++) pthread_create(&th[i], NULL, worker, (void *)(i * 13u));
    for (int i = 0; i < 4; i++) pthread_join(th[i], NULL);
    for (int i = 0; i < 4; i++) CHECK(!g_flip_big[i].busy);
    puts("ok");
    return 0;
}
"""


class Flip64(unittest.TestCase):
    def test_every_count(self) -> None:
        gate = between(GNM, "    if ((g_inject_on || osd_only) && g_flips >= INJECT_AFTER_FLIPS && count > flip_dcb_max())", "        int dcb_valid = 1;\n")
        src = (HARNESS.replace("@MAXE@", re.search(r"^#define GV_MAXE .*$", read("gv.h"), re.M)[0])
               .replace("@SCRATCH@", between(M, "typedef struct {\n    volatile int busy;", "static gv_sub_scratch_t g_sub_scr"))
               .replace("@POOL@", between(M, "#define FLIP_MAXE", "static volatile int g_out_hz"))
               .replace("@BIG@", re.search(r"^ *__attribute__\(\(cleanup\(flip_big_rel\)\)\) int big = -1;", GNM, re.M)[0])
               .replace("@IDX@", between(M, "static int flip_idx_ok(uint32_t i)\n", "static void *g_pre_mem = NULL;"))
               .replace("@NOTE@", re.search(r"^ *flst_note\(.*$", GNM, re.M)[0])
               .replace("@GATE@", gate)
               .replace("@LISTS@", between(GNM, "                static gv_sub_scratch_t s_flip_scr[4];", "                if (n * 4u >")
                        + between(GNM, "                for (uint32_t i = 0; i < count; i++) { d2[i] = dcb[i];", "                if (g_flips >= INJECT_AFTER_FLIPS && g_flips <")))
        with tempfile.TemporaryDirectory() as d:
            c, exe = pathlib.Path(d) / "t.c", pathlib.Path(d) / "t"
            c.write_text(src, encoding="utf-8")
            r = subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-g", "-Wall", "-Werror", "-Wno-unused", "-fsanitize=address,undefined", "-fno-sanitize-recover",
                                "-I", str(SRC), str(c), "-o", str(exe), "-pthread", posix=True, cc=host_cc.find("cc", "gcc", "clang")), capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
            self.assertEqual((r.returncode, r.stdout), (0, "ok\n"), r.stdout + r.stderr[:2000])

    def test_counters_are_wired(self) -> None:
        # every flip is noted before any other way out of the hook than the repeated flip; a generated one counts on the driver's answer
        self.assertEqual(GNM[:GNM.index("    flst_note(own_n,")].count("return"), 1)
        sent = GNM.index("flst_sent(own_n, rc, second_flip);")
        self.assertIn("int32_t rc = gnm_submit_and_flip_raw(has_wl, workload, ncount, d2,", GNM[sent - 300:sent])
        self.assertLess(sent, GNM.index("if (rc != 0) second_flip = third_flip"))
        self.assertRegex(between(GNM, "const uint64_t t_chk = big >= 0", "gpu_init_step("), r"dcb_mem_ok[\s\S]*if \(big >= 0\) flst_check\(")
        self.assertIn("flst_line(sceKernelGetProcessTime(), flip_dcb_max(), fl, sizeof(fl))", M)

    def test_limits_next_to_it(self) -> None:
        gv, ups = read("gv.c"), read("upscale.h")
        self.assertEqual(int(re.search(r"#define PM4_MAX_ENTRY\s+(\d+)", read("pm4scan.h"))[1]), 64)      # wrote[] of gv_rewrite
        self.assertIn("if (count > PM4_MAX_ENTRY) return gv_big_call(", gv)
        self.assertNotIn("FLIP_MAXE", gv + ups)
        self.assertRegex(ups, r"\*?count <= GV_MAXE - 2u")
        # nothing between the acquired slot and the lists copies the game's list into an array of GV_MAXE
        self.assertEqual(len(re.findall(r"\[GV_MAXE\]", GNM)), 4)      # ld2, ls2, lc2, lcs2: count <= GV_MAXE - 1 only
        self.assertIn("(count <= (GV_MAXE - 1u) || big >= 0)", GNM)

    def test_flag(self) -> None:
        self.assertIn('g_flip64_on = beta_flag_fd(sceKernelOpen(LOG_DIR "/flip64", 0, 0), "flip64", 1);', M)
        load = M[M.index("    beta_exp_heal("):]
        self.assertIn("g_flip64_on = beta_flag_fd(", load)      # read after BETAHEAL has decided


if __name__ == "__main__":
    unittest.main()
