#!/usr/bin/env python3
"""The Pro picture watchdog reads only what is still there (main.c prodiag_wd_look, prodiag_wd_keep, prodiag_wd_poll).

Two players' consoles (2.38-beta2, PS4 Pro) crashed inside the plugin at the same address: the game had gone from 3840x2160 buffers to
1920x1080 ones, ours had shrunk with them (0x2000000 -> 0x1200000), and the watchdog still looked for 16 points of a 4K picture. The
11th of them (0x129cb28) was behind the end.

Runs the lines both flip hooks have in front of the watchdog, the watchdog itself and what it is fed with, for that log and for the
other ways a buffer goes. The reads are caught: each one has to lie in memory that is ours at that moment.
"""
import re
import sys

import test_cvosd as C

M = C.MAIN_C
fn = C.extract_func


def hook_lines(f: str, count: str) -> str:
    """Every line of the hook that touches the watchdog before the frame is decided."""
    h = fn(M, f)
    ls = [l.strip() for l in h[:h.index("int can_fg8 =")].splitlines() if "prodiag_wd_" in l]
    assert ls and f"prodiag_wd_look({count});" in ls[-1], ls
    return "\n    ".join(ls)


GNM, VO = hook_lines("static int32_t flip_inner_ex(", "g_flips"), hook_lines("int32_t sceVideoOutSubmitFlip_hook(", "vf")
KEEP = [fn(M, s) for s in ("static int wd_mid_here(", "static void prodiag_wd_keep(void)", "static void prodiag_wd_look(uint32_t cur_flip)")]
DROP = re.search(r"^static inline void pro_wd_pend_drop\(uint32_t slot\) \{[^\n]*\n", M, re.M)[0]
# the size a picture is sent with, as both hooks write it
BYTES = "wd_bytes = g_mid1080 ? g_ext_one : (size_t)px * 4u;"
assert M.count(BYTES) == 2 and M.count("uint32_t px = g_pitch * ((g_bh + 15u) & ~15u);") >= 2

CODE = r"""
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "prodiag.h"
#define SLOT0   0x1000u
#define SLOT_SZ 0x1000u
#define W8_MISC 0x100u
#define W8_L3A  0x1000u
#define W8_L3B  0x9000u
#define VN_PRO  99u
#define VN_INERT_OTHER 98u
static int g_is_neo = 1, g_pro_cls = 1, g_fg_off, g_inject_on = 8, g_nbuf = 4, g_mbase = 2;
static volatile int g_pro_try_active = 1, g_pro_try_strike_armed = 1, g_pro_try_tripped, g_mbuf_state = 1, g_mem_hibernating;
static const char *volatile g_pro_strike_kind = "pro_cls";
static char g_title_id[16] = "CUSA00001", g_inert_reason[64];
static uint32_t g_t_dfmt = 10u, g_pitch, g_bw, g_bh, g_flips;
static int g_mid1080;
static size_t g_ext_one;
static uint64_t g_buf[16];
static ProWdState g_pro_wd;
static uint64_t g_pro_wd_last_mid_va, g_pro_wd_last_t, g_pro_wd_pend_mid_va, g_pro_wd_pend_t;
static uint32_t g_pro_wd_last_slot, g_pro_wd_last_seq, g_pro_wd_pend_slot, g_pro_wd_pend_seq, g_pro_wd_pend_fresh;
static size_t g_pro_wd_last_bytes, g_pro_wd_pend_bytes;
static uint64_t g_now_us = 1000000u;
static uint64_t sceKernelGetProcessTime(void) { return g_now_us; }
static uint8_t fake_gpu[SLOT0 + 4u * SLOT_SZ], fake_work[0x11000];
static uint8_t *g_gpu = fake_gpu, *g_work = fake_work;
static int g_trips, g_clears;
static void pro_try_strike_clear(void) { g_clears++; }
static int pro_try_strike_write(const char *w) { (void)w; g_trips++; return 1; }
static void STAGE(const char *f, ...) { (void)f; }
static void lg(const char *f, ...) { (void)f; }
static void vn_event_full(unsigned k, uint32_t a, uint32_t b, const char *s) { (void)k; (void)a; (void)b; (void)s; }
static void vn_event_s(unsigned k, const char *s) { (void)k; (void)s; }

/* our display memory now: the reads of the watchdog have to stay in it */
static uint64_t mem_va;
static size_t mem_sz;
static int g_reads, g_outside, g_lit = 16;
static uint32_t look(const volatile uint32_t *base, size_t bytes, uint32_t n)
{
    const size_t words = bytes >> 2, step = words / (n + 1u);
    for (uint32_t i = 1u; i <= n; i++) {
        const uint64_t at = (uint64_t)(uintptr_t)base + i * step * 4u;
        g_reads++;
        if (at < mem_va || at + 4u > mem_va + mem_sz) {
            if (!g_outside++) printf("     read %u at 0x%llx, ours is 0x%llx + 0x%zx\n", i, (unsigned long long)at, (unsigned long long)mem_va, mem_sz);
        }
    }
    return g_lit ? n : 0u;
}
#define pro_wd_sample_mid(b, n, f) look(b, n, PRO_WD_SAMPLES)
#define pro_wd_confirm_mid(b, n, f) look(b, n, PRO_WD_CONFIRM_SAMPLES)
@PARTS@

static int hook;
static void before_the_frame(void)
{
    const uint32_t vf = g_flips;
    (void)vf;
    if (hook == 0) {
    @GNM@
    } else {
    @VO@
    }
}
/* the game registers its two buffers; ours are behind them, in mem */
static void regs(uint32_t w, uint32_t h, size_t one, size_t mem)
{
    g_bw = w; g_bh = h; g_pitch = w; g_ext_one = one; mem_sz = mem; mem_va = 0x881200000ull;
    g_buf[2] = mem_va; g_buf[3] = mem / one > 1u ? mem_va + one : 0u;
    g_nbuf = g_buf[3] ? 4 : 3;
}
/* one frame: what the watchdog does first, then a generated picture or none; the GPU is through with it at once */
static void frame(int generate)
{
    g_flips++; g_now_us += 33366u;
    before_the_frame();
    if (!generate) return;
    const uint32_t slot = g_flips & 3u, px = g_pitch * ((g_bh + 15u) & ~15u);
    size_t @BYTES@
    prodiag_wd_pair(1, g_buf[2], slot, g_flips, wd_bytes);
    *(uint32_t *)(fake_gpu + SLOT0 + slot * SLOT_SZ + 0x900u) = g_flips;
}
static void start(void)
{
    memset(&g_pro_wd, 0, sizeof(g_pro_wd)); memset(fake_gpu, 0, sizeof(fake_gpu));
    memset(fake_work + W8_L3A, 40, 240u * 135u); memset(fake_work + W8_L3B, 40, 240u * 135u);
    *(uint32_t *)(fake_work + W8_MISC + 8u) = *(uint32_t *)(fake_work + W8_MISC + 12u) = 2000000u;      /* a lit game */
    g_pro_wd_last_seq = g_pro_wd_pend_seq = 0u; g_pro_wd_last_mid_va = 0u;
    g_pro_try_active = g_pro_try_strike_armed = 1; g_pro_try_tripped = 0; g_mbuf_state = 1; g_mem_hibernating = 0; g_mid1080 = 0; g_lit = 16; g_fg_off = 0; g_inject_on = 8;
    g_flips = 6100u; g_reads = g_outside = g_trips = g_clears = 0;
}
#define CK(c) do { if (!(c)) { printf("FAIL %s, hook %d: %s (reads %d, outside %d)\n", what, hook, #c, g_reads, g_outside); bad = 1; } } while (0)
int main(void)
{
    int bad = 0;
    for (hook = 0; hook < 2; hook++) {
        const char *what = "the log: 4K, a pause, 1080p, 180 flips later";
        start(); regs(3840u, 2160u, 0x2000000u, 0x2000000u);
        for (int i = 0; i < 40; i++) frame(1);
        CK(g_reads >= 39 * 16 && !g_outside);
        regs(1920u, 1080u, 0x900000u, 0x1200000u);
        for (int i = 0; i < 180; i++) frame(0);
        CK(!g_outside);
        int r = g_reads;
        for (int i = 0; i < 40; i++) frame(1);
        CK(!g_outside && g_reads >= r + 39 * 16);           /* and it watches the new ones */

        what = "the same address and room for both, another size";
        start(); regs(3840u, 2160u, 0x2000000u, 0x2000000u); frame(1);
        regs(1920u, 1080u, 0x900000u, 0x2000000u); r = g_reads; frame(0);
        CK(g_reads == r);                                   /* it is not that picture any more */

        what = "the memory went back to the game";
        start(); regs(1920u, 1080u, 0x900000u, 0x1200000u); frame(1);
        g_mbuf_state = -1; mem_sz = 0u; for (int i = 0; i < 9; i++) frame(0);
        CK(g_reads == 0);

        what = "the picture is unmapped for the title, everything else as it was";
        start(); regs(1920u, 1080u, 0x900000u, 0x1200000u); frame(1);
        taken = 1; mem_sz = 0u; for (int i = 0; i < 9; i++) frame(0);
        CK(g_reads == 0 && !g_pro_wd_last_seq && !g_pro_wd_pend_seq);
        taken = 0; mem_sz = 0x1200000u; seen = 0; for (int i = 0; i < 40; i++) frame(1);
        CK(g_reads >= 39 * 16 && !g_outside && seen == 40);

        what = "it is on its way back";
        start(); regs(1920u, 1080u, 0x900000u, 0x1200000u); frame(1);
        g_mem_hibernating = 1; mem_sz = 0u; frame(0);
        CK(g_reads == 0);

        what = "our buffers are somewhere else";
        start(); regs(1920u, 1080u, 0x900000u, 0x1200000u); frame(1);
        g_buf[2] = 0x890000000ull; g_buf[3] = 0x890900000ull; mem_va = g_buf[2]; frame(0);
        CK(g_reads == 0);

        what = "a 1920x1080 picture of ours in a 4K game";
        start(); regs(3840u, 2160u, 0x900000u, 0x1200000u); g_mid1080 = 1;
        for (int i = 0; i < 40; i++) frame(1);
        CK(!g_outside && g_reads >= 39 * 16);

        /* what the watchdog is there for stays: black pictures of a lit game switch generation off, good ones take the strike away */
        what = "black pictures";
        start(); regs(1920u, 1080u, 0x900000u, 0x1200000u); g_lit = 0;
        for (int i = 0; i < 200 && !g_trips; i++) frame(1);
        CK(g_trips == 1 && g_fg_off == 1);
        what = "good pictures";
        start(); regs(1920u, 1080u, 0x900000u, 0x1200000u);
        for (int i = 0; i < 400; i++) frame(1);
        CK(g_clears == 1 && !g_trips);
        what = "a pause and the same buffers";
        start(); regs(1920u, 1080u, 0x900000u, 0x1200000u); frame(1); r = g_reads;
        for (int i = 0; i < 20; i++) frame(0);
        CK(g_reads == r + 16);                              /* the last one before the pause is still looked at, once */
    }
    printf(bad ? "FAILED\n" : "OK\n");
    return bad;
}
"""


def main() -> int:
    parts = "static int taken, seen;\nstatic int spare_enter(void) { return !taken; }\nstatic void spare_seen(void) { seen++; }\n" + DROP + fn(M, "static void prodiag_wd_poll(uint32_t cur_flip)") + "\n" + fn(M, "static void prodiag_wd_note_submit(") + "\n" + fn(M, "static void prodiag_wd_pair(int sent") + "\n" + "\n".join(KEEP)
    code = CODE.replace("@PARTS@", parts).replace("@GNM@", GNM).replace("@VO@", VO).replace("@BYTES@", BYTES)
    try:
        out = C.run_c("wd_buffer", code)
    except AssertionError as e:
        print(e)
        print("test_wd_buffer: FAIL")
        return 1
    print(out.strip())
    print("test_wd_buffer: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
