#!/usr/bin/env python3
"""early_first: the boot reserve goes to the size the title could keep before, and the valve stops at two buffers when that is
enough. The core on its own, then the real hooks in the memory valve harness."""
from __future__ import annotations

import memopt_harness as mh

TESTS = r"""
#define MB(n) ((size_t)(n) << 20)
static void core_tests(void)
{
    EfMemo m, k;
    char t[160];
    for (int c = 1; c <= 4; c++) {
        ef_memo_reset(&m);
        m.count = c; m.size = MB(8); m.healthy = c & 1; m.tried = c == 3;
        ASSERT(ef_format(t, sizeof(t), &m) < (int)sizeof(t));
        ASSERT(ef_parse(t, &k) && k.count == c && k.size == MB(8) && k.healthy == (c & 1) && k.tried == (c == 3));
    }
    const char *bad[] = { "", "count", "count = 2\n", "count = 0\nsize = 0x800000\nhealthy = 0\ntried = 0\n",
        "count = 5\nsize = 0x800000\nhealthy = 0\ntried = 0\n", "count = 1\nsize = 0x800001\nhealthy = 0\ntried = 0\n",
        "count = 1\nsize = 0x4000000\nhealthy = 0\ntried = 0\n", "count = 1\nsize = 0x800000\nhealthy = 0\ntri",
        "count = -1\nsize = 0x800000\nhealthy = 0\ntried = 0\n" };
    for (size_t i = 0; i < sizeof(bad) / sizeof(bad[0]); i++) {
        k.count = 1;
        ASSERT(!ef_parse(bad[i], &k) && k.count == EF_FULL);
    }
    ASSERT(ef_parse("count=1\r\nsize=8388608\r\nhealthy=9\r\ntried=1\r\n", &k) && k.size == MB(8) && k.healthy == EF_UP_AFTER);

    ef_memo_reset(&m);
    ASSERT(ef_first_size(MB(32), MB(8), &m) == MB(32));
    m.count = 2; m.size = MB(8);
    ASSERT(ef_first_size(MB(32), MB(8), &m) == MB(16));
    ASSERT(ef_first_size(MB(8), MB(8), &m) == MB(8));      // never larger than what is held
    m.count = 1;
    ASSERT(ef_first_size(MB(32), MB(10), &m) == MB(10));   // never under the floor of this start

    ASSERT(ef_valve_keep(MB(32), MB(8), MB(4), MB(20)) == MB(16));
    ASSERT(ef_valve_keep(MB(32), MB(8), MB(4), MB(21)) == MB(8));
    ASSERT(ef_valve_keep(MB(16), MB(8), MB(64), MB(1)) == MB(8));

    ef_memo_reset(&m);
    ASSERT(ef_learn_down(&m, MB(16), MB(8)) && m.count == 2 && m.size == MB(8));
    ASSERT(!ef_learn_down(&m, MB(16), MB(8)));
    ASSERT(ef_learn_down(&m, 0, MB(8)) && m.count == 1);   // never 0
    ASSERT(ef_learn_ok(&m) && ef_learn_ok(&m) && m.count == 1);
    ASSERT(ef_learn_ok(&m) && m.count == 2 && m.tried == 1);
    ASSERT(!ef_learn_ok(&m) && m.count == 2);              // one step up, once
    ASSERT(ef_learn_down(&m, MB(8), MB(8)) && m.count == 1 && !ef_learn_ok(&m));
}

static void start(size_t pool, int on, const char *file)
{
    sim_reset(pool);
    reset_shave_state();
    for (int i = 0; i < 10; i++) g_title_id[i] = "CUSA99999"[i];
    g_pre_floor = 0x800000u;
    strcpy(g_sim_file, file);
    g_sim_on[MEM_EARLY_FIRST] = on; g_sim_on[MEM_GF_LADDER] = 0; g_gfl_on = 0;
    g_sim_armed[0] = g_sim_armed[1] = 0;
    g_ef_on = 0; g_ef_pending = 0; g_ef_dirty = 0; g_ef_shrunk = 0;
    setup_early_buffers_top_first();
    ASSERT(g_pre_size == MB(32));
    ef_start();
}
static size_t ask(void)
{
    off_t at = 0; size_t sz = 0;
    ASSERT(sceKernelAvailableDirectMemorySize_hook(0, (off_t)g_sim_dm_total, 0x200000u, &at, &sz) == 0);
    return sz;
}
#define ONE "count = 1\nsize = 0x800000\nhealthy = 0\ntried = 0\n"
#define TWO "count = 2\nsize = 0x800000\nhealthy = 2\ntried = 0\n"
static void hook_tests(void)
{
    start(MB(1024), 0, ONE);                       // off: the file is not looked at
    const size_t today = ask();
    ASSERT(g_pre_size == MB(32) && !g_ef_on && !g_ef_pending);

    start(MB(1024), 1, "");                        // on, nothing learned: the same answer and the same reserve
    ASSERT(g_ef_pending == 1);
    ASSERT(ask() == today && g_pre_size == MB(32) && !g_ef_pending && !g_sim_armed[MEM_EARLY_FIRST]);

    start(MB(1024), 1, ONE);                       // learned: down before the first answer, later calls leave it
    ask();
    ASSERT(g_pre_size == MB(8) && g_sim_armed[MEM_EARLY_FIRST]);
    ASSERT(g_pre_mem != NULL && g_pre_mem_phys >= 0);
    ask();
    ASSERT(g_pre_size == MB(8));

    start(MB(1024), 1, TWO);                       // the plugin's own calls do not count as the game's
    own_alloc_inc(); ask(); own_alloc_dec();
    ASSERT(g_pre_size == MB(32) && g_ef_pending == 1);
    long phys = 0;
    ASSERT(sceKernelAllocateDirectMemory(0, (long)MB(1024), MB(4), 0x200000u, 0, &phys) == 0);
    ASSERT(g_pre_size == MB(16));

    start(MB(1024), 1, "count = 0\nsize = 0x800000\nhealthy = 0\ntried = 0\n");   // a broken file is no file
    ask();
    ASSERT(g_pre_size == MB(32));

    // the valve: the request fits with two buffers left (off: one stays)
    for (int on = 0; on < 2; on++) {
        start(MB(256), on, "");
        ask();
        release_early_gpu(); release_early_work();
        long fill = 0;
        own_alloc_inc();
        ASSERT(raw_sceKernelAllocateDirectMemory(0, g_pre_mem_phys - (long)MB(4), (size_t)g_pre_mem_phys - MB(4), 0x4000u, 0, &fill) == 0);
        own_alloc_dec();
        ASSERT(sceKernelAllocateDirectMemory(0, (long)MB(256), MB(12), 0x4000u, 0, &phys) == 0);
        ASSERT(g_pre_size == (on ? MB(16) : MB(8)));
        ASSERT(on ? g_ef_memo.count == 2 && g_ef_dirty : !g_ef_dirty);
    }
    // two buffers are not enough: one, as today, and the next start begins there
    start(MB(256), 1, "");
    ask();
    release_early_gpu(); release_early_work();
    long fill = 0;
    own_alloc_inc();
    ASSERT(raw_sceKernelAllocateDirectMemory(0, g_pre_mem_phys - (long)MB(4), (size_t)g_pre_mem_phys - MB(4), 0x4000u, 0, &fill) == 0);
    own_alloc_dec();
    ASSERT(sceKernelAllocateDirectMemory(0, (long)MB(256), MB(24), 0x4000u, 0, &phys) == 0);
    ASSERT(g_pre_size == MB(8) && g_ef_memo.count == 1 && g_ef_dirty);
    g_flips = 200;
    ef_io(5000000u);
    ASSERT(g_sim_writes == 1 && strcmp(g_sim_file, ONE) == 0);
    char learned[160];
    strcpy(learned, g_sim_file);
    g_flips = EF_HEALTHY_FLIPS;                    // the valve was at the reserve: not a good start
    ef_io(9000000u);
    ASSERT(g_sim_writes == 1 && !g_sim_armed[MEM_EARLY_FIRST]);
    start(MB(256), 1, learned);
    ask();
    ASSERT(g_pre_size == MB(8));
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
    assert main_c.count("if (start_ti == 0) ef_start();") == 1
    assert main_c.count("ef_io(") == 1
    avail = hooks[hooks.index("int32_t sceKernelAvailableDirectMemorySize_hook("):]
    assert avail.index("EF_GAME_DM(0u);") < avail.index("HOOK_CONTINUE(")
    alloc = hooks[hooks.index("int32_t sceKernelAllocateDirectMemory_hook("):]
    assert alloc.index("EF_GAME_DM(len);") < alloc.index("HOOK_CONTINUE(")


if __name__ == "__main__":
    wiring()
    mh.run("test_early_first", TESTS)
    print("PASS: early_first (core, first call, valve at two buffers, learned file, off = legacy corpus)")
