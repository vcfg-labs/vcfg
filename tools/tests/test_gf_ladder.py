#!/usr/bin/env python3
"""gf_ladder: a request the whole memory valve could not serve gets the least of our blocks that makes it fit, or nothing is given
back. The choice on its own, then the real hook in the memory valve harness."""
from __future__ import annotations

import memopt_harness as mh

TESTS = r"""
#define MB(n) ((long)(n) << 20)
static void core_tests(void)
{
    const long al = 0x200000;
    GflSpan blk[3] = { { MB(100), MB(110) }, { MB(110), MB(130) }, { MB(200), MB(232) } };
    GflSpan fr[4] = { { MB(96), MB(100) }, { MB(190), MB(200) } };
    const int all = GFL_PBUF | GFL_WORK | GFL_RESERVE;
    ASSERT(gfl_pick(fr, 2, blk, all, 0, MB(512), MB(10), al) == -1);
    ASSERT(gfl_pick(fr, 2, blk, all, 0, MB(512), MB(14), al) == GFL_PBUF);
    ASSERT(gfl_pick(fr, 2, blk, all, 0, MB(512), MB(20), al) == GFL_WORK);
    ASSERT(gfl_pick(fr, 2, blk, all, 0, MB(512), MB(34), al) == (GFL_PBUF | GFL_WORK));
    ASSERT(gfl_pick(fr, 2, blk, all, 0, MB(512), MB(42), al) == GFL_RESERVE);
    ASSERT(gfl_pick(fr, 2, blk, all, 0, MB(512), MB(43), al) == 0);          // the sum is enough, but it is in two pieces
    ASSERT(gfl_pick(fr, 2, blk, GFL_PBUF | GFL_RESERVE, 0, MB(512), MB(20), al) == GFL_RESERVE);   // only what is held
    ASSERT(gfl_pick(fr, 2, blk, 0, 0, MB(512), MB(20), al) == 0);
    ASSERT(gfl_pick(fr, 2, blk, all, 0, MB(180), MB(42), al) == 0);           // the reserve is outside of the range
    ASSERT(gfl_pick(fr, 2, blk, all, MB(210), MB(232), MB(22), al) == GFL_RESERVE);
    ASSERT(gfl_pick(fr, 2, blk, all, MB(210), MB(232), MB(24), al) == 0);
    GflSpan odd[1] = { { MB(96) + 0x4000, MB(100) } };                        // the alignment eats the start
    ASSERT(gfl_pick(odd, 1, blk, all, 0, MB(180), MB(14), 0x4000) == GFL_WORK);
    ASSERT(gfl_pick(odd, 1, blk, GFL_PBUF, 0, MB(180), MB(13), 0x4000) == GFL_PBUF);
    ASSERT(gfl_pick(odd, 1, blk, GFL_PBUF, 0, MB(180), MB(13), al) == 0);
    GflSpan three[3] = { { MB(10), MB(20) }, { MB(20), MB(40) }, { MB(40), MB(72) } };
    ASSERT(gfl_pick(fr, 0, three, all, 0, MB(512), MB(62), al) == all);
    ASSERT(gfl_pick(fr, 0, three, all, 0, MB(512), MB(52), al) == (GFL_RESERVE | GFL_WORK));
    ASSERT(gfl_rung(GFL_PBUF) == 2 && gfl_rung(GFL_PBUF | GFL_WORK) == 2 && gfl_rung(GFL_RESERVE) == 1 &&
           gfl_rung(GFL_RESERVE | GFL_WORK) == 3);
}

// A running game, everything but our reserve of 8 MB (and 1 MB beside it) taken; the flex pool is empty, so nothing can be shaved.
static void running(int on, int registered)
{
    sim_reset((size_t)MB(1024));
    reset_shave_state();
    for (int i = 0; i < 10; i++) g_title_id[i] = "CUSA99999"[i];
    g_pre_floor = 0x800000u;
    g_sim_on[MEM_GF_LADDER] = on; g_gfl_on = on; g_ef_on = 0; g_ef_pending = 0;
    g_sim_armed[0] = g_sim_armed[1] = 0;
    g_gfl_flip = 0; g_vo_submit_flips = 0;
    g_gf_rung = -1;
    setup_early_buffers_top_first();
    release_early_gpu();
    release_early_work();
    shrink_early_mem_to(0x800000u);
    long fill = 0;
    own_alloc_inc();
    for (int i = 0; i < 2; i++) {   // below and above the reserve
        const long s = i ? g_pre_mem_phys + (long)g_pre_size : 0, e = i ? MB(1024) : g_pre_mem_phys - MB(1);
        if (e > s) ASSERT(raw_sceKernelAllocateDirectMemory(s, e, (size_t)(e - s), 0x4000u, 0, &fill) == 0);
    }
    own_alloc_dec();
    g_mbuf_state = registered;
    g_flips = 536;
    g_sim_flex_avail = 0;
    g_shave_n = 1;                  // more was shaved than the reserve holds: step 5 passes over it
    g_shaves[0].phys = MB(4);
    g_shaves[0].orig_len = (size_t)MB(16);
    g_shaves[0].real_len = 0x4000u;
    ASSERT(total_shaved_bytes() >= g_pre_size);
}
static int32_t game(long len)
{
    long phys = 0;
    return sceKernelAllocateDirectMemory(0, MB(1024), (size_t)len, 0x4000u, 0, &phys);
}
static void hook_tests(void)
{
    const int32_t enomem = (int32_t)0x80020023u;
    running(0, 0);                                      // off: refused, the reserve stays (step 6 starts at 16 MB)
    ASSERT(game(MB(9)) == enomem && g_pre_mem != NULL && g_gf_rung == -1);

    running(1, 0);                                      // on: the game gets it, the reserve is gone
    ASSERT(game(MB(9)) == 0 && g_pre_mem == NULL && g_gf_rung == 1 && g_sim_armed[MEM_GF_LADDER] && !g_gfl_busy);
    g_flips = 536 + 600; gfl_io();                      // the blame ends 600 flips after the block went
    ASSERT(g_sim_armed[MEM_GF_LADDER]);
    g_flips++; gfl_io();
    ASSERT(!g_sim_armed[MEM_GF_LADDER] && !g_gfl_busy && !g_gfl_flip);

    running(1, 0);                                      // the set-up holds the address of the reserve: it stays
    ASSERT(gfl_setup_enter() && game(MB(9)) == enomem && g_pre_mem != NULL);
    gfl_setup_leave();
    g_gfl_busy = 1;                                     // the ladder is at work: the set-up waits
    ASSERT(!gfl_setup_enter() && !g_gfl_setup);
    g_gfl_busy = 0;
    ASSERT(game(MB(9)) == 0 && g_pre_mem == NULL);

    running(1, 0);                                      // it would not help: nothing is given back
    ASSERT(game(MB(12)) == enomem && g_pre_mem != NULL && g_pre_size == 0x800000u && g_gf_rung == -1 && !g_gfl_busy);
    ASSERT(!g_sim_armed[MEM_GF_LADDER]);

    running(1, 1);                                      // on the screen, and not in a group of ours: never released
    ASSERT(game(MB(9)) == enomem && g_pre_mem != NULL && g_mbuf_state == 1 && g_gf_rung == -1);

    running(1, 0);                                      // CUSA06782 keeps its own rules
    for (int i = 0; i < 10; i++) g_title_id[i] = "CUSA06782"[i];
    ASSERT(!gfl_free_for(0, MB(1024), (size_t)MB(9), 0x4000u, 0) && g_pre_mem != NULL);
    for (int i = 0; i < 10; i++) g_title_id[i] = "CUSA99999"[i];
    ASSERT(!gfl_free_for(0, MB(1024), (size_t)MB(9), 0x4000u, 1) && g_pre_mem != NULL);   // a giant odd bundle is a probe
    g_gfl_busy = 1;                                     // another thread is in it
    ASSERT(!gfl_free_for(0, MB(1024), (size_t)MB(9), 0x4000u, 0) && g_pre_mem != NULL);
    g_gfl_busy = 0;

    running(1, 0);                                      // the history alone is enough: the display reserve stays
    long keep = g_pre_mem_phys;
    own_alloc_inc();
    ASSERT(sceKernelReleaseDirectMemory(0, (size_t)MB(20)) == 0);
    g_pbuf = alloc_dm_range(MB(2), MB(18), (size_t)MB(16), 0x200000u, 3, &g_pbuf_phys);
    own_alloc_dec();
    g_pbuf_sz = (size_t)MB(16);
    ASSERT(g_pbuf != NULL && g_pbuf_phys == MB(2));
    ASSERT(gfl_free_for(0, MB(1024), (size_t)MB(18), 0x4000u, 0) == 1);
    ASSERT(g_pbuf == NULL && g_pre_mem != NULL && g_pre_mem_phys == keep && g_gf_rung == 2);
    ASSERT(game(MB(18)) == 0);
}
int main(void)
{
    legacy_main();
    core_tests();
    hook_tests();
    return 0;
}
"""


def wiring() -> None:
    main_c = (mh.SRC / "main.c").read_text(encoding="utf-8")
    hooks = (mh.SRC / "debug_hooks.h").read_text(encoding="utf-8")
    assert main_c.count("g_gfl_on = mem_on(MEM_GF_LADDER)") == 1
    assert main_c.count("gfl_io();") == 1 and main_c.count("gfl_setup_enter()") == main_c.count("safe_try_activate(handle);") == 2
    body = hooks[hooks.index("int32_t sceKernelAllocateDirectMemory_hook("):]
    step6, step7 = body.index("// Step 6:"), body.index("GFL_FREE_FOR(")
    assert step6 < step7 < body.index("EF_VALVE_RAN(ef_had")
    assert "!is_desc_probe && GFL_FREE_FOR(" in body


if __name__ == "__main__":
    wiring()
    mh.run("test_gf_ladder", TESTS)
    print("PASS: gf_ladder (choice, release at runtime, nothing given in vain, off = legacy corpus)")
