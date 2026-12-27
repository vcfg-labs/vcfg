// early_first (LOG_DIR/early_first): the display reserve taken in plugin_load is sized for the title. Included by main.c after the
// memory item gate. The reserve is taken where it always was: no answer the game gets comes before its first DirectMemory call, so
// making it fit AT that call shows the game the same pool as taking it there would, without a moment in which it can be lost.
//  1. the first DirectMemory call of the game (a question or an allocation) brings the reserve down to what earlier starts of the
//     title could keep (reserve-<TITLE>.flag). The game then meets the larger pool at once and the valve has nothing to do.
//  2. an allocation that does not fit takes the reserve down to two buffers when that is enough, not to one at once (step 3).
// It never makes the reserve larger, and what the valve does after it is unchanged.

/* early_first core (tools/tests/test_early_first.py) */
#define EF_FULL 4            // buffers in the full reserve of 32 MB: no limit
#define EF_HEALTHY_FLIPS 720u // frame 120 + 600 without the valve on the reserve: the size was right
#define EF_UP_AFTER 3        // so many good starts in a row before one more buffer is tried, once
typedef struct { int count, healthy, tried; size_t size; } EfMemo;
static void ef_memo_reset(EfMemo *m) { m->count = EF_FULL; m->healthy = 0; m->tried = 0; m->size = 0; }
static long ef_num(const char *t, const char *key)   // "key = number" at the start of a line; -1 = not there
{
    const size_t n = strlen(key);
    for (const char *p = t; p && *p; p = strchr(p, '\n') ? strchr(p, '\n') + 1 : NULL) {
        if (strncmp(p, key, n) != 0) continue;
        const char *q = p + n;
        while (*q == ' ') q++;
        if (*q != '=') continue;
        do q++; while (*q == ' ');
        const int hex = q[0] == '0' && q[1] == 'x';
        long v = 0;
        int n_dig = 0;
        for (q += hex ? 2 : 0; n_dig < 8; q++, n_dig++) {
            const int d = *q >= '0' && *q <= '9' ? *q - '0' : hex && *q >= 'a' && *q <= 'f' ? *q - 'a' + 10 : -1;
            if (d < 0) break;
            v = v * (hex ? 16 : 10) + d;
        }
        return n_dig ? v : -1;
    }
    return -1;
}
static int ef_parse(const char *t, EfMemo *m)   // 0 = nothing usable (cut off, or edited by hand): as without the file
{
    ef_memo_reset(m);
    const long c = ef_num(t, "count"), s = ef_num(t, "size"), h = ef_num(t, "healthy"), u = ef_num(t, "tried");
    if (c < 1 || c > EF_FULL || s < 0x800000L || s > 0x2000000L || (s & 0x1FFFFFL) || h < 0 || u < 0) return 0;
    m->count = (int)c;
    m->size = (size_t)s;
    m->healthy = h > EF_UP_AFTER ? EF_UP_AFTER : (int)h;
    m->tried = u != 0;
    return 1;
}
static int ef_format(char *t, size_t n, const EfMemo *m)
{
    return snprintf(t, n, "count = %d\nsize = 0x%zx\nhealthy = %d\ntried = %d\n", m->count, m->size, m->healthy, m->tried);
}
// The size the held reserve goes down to at the first call; held = leave it.
static size_t ef_first_size(size_t held, size_t floor_sz, const EfMemo *m)
{
    if (m->count >= EF_FULL) return held;
    size_t want = m->size * (size_t)m->count;
    if (want < floor_sz) want = floor_sz;
    return want < held ? want : held;
}
// Step 3 of the valve: what to keep for a request of len with free_av in its range. Two buffers when that is enough.
static size_t ef_valve_keep(size_t held, size_t floor_sz, size_t free_av, size_t len)
{
    const size_t two = floor_sz * 2u;
    return held > two && free_av + (held - two) >= len ? two : floor_sz;
}
// The valve left `left` bytes of the reserve. 1 = the memo changed. One buffer is the least: none at all would cost a title its
// generated frames for good, and the valve can still give that one away.
static int ef_learn_down(EfMemo *m, size_t left, size_t floor_sz)
{
    const int c = left >= floor_sz * 2u ? 2 : 1;
    m->healthy = 0;
    if (c >= m->count) return 0;
    m->count = c;
    m->size = floor_sz;
    return 1;
}
static int ef_learn_ok(EfMemo *m)   // a start got through; 1 = the memo changed
{
    if (m->count >= EF_FULL || m->tried) return 0;
    if (++m->healthy < EF_UP_AFTER) return 1;
    m->count = m->count == 1 ? 2 : EF_FULL;
    m->healthy = 0;
    m->tried = 1;
    return 1;
}
/* end early_first core */

static EfMemo g_ef_memo;
static volatile int g_ef_on = 0;        // this start: flag on and the full reserve was taken in plugin_load
static volatile int g_ef_pending = 0;   // the game has not asked for DirectMemory yet
static volatile int g_ef_dirty = 0;     // the io thread writes the memo
static volatile int g_ef_shrunk = 0;    // the valve was at the reserve in this start

static void ef_path(char *p, size_t n) { snprintf(p, n, LOG_DIR "/reserve-%s.flag", g_title_id); }
static void ef_start(void)   // plugin_load, after the boot reserve
{
    if (!mem_on(MEM_EARLY_FIRST)) return;
    if (!g_pre_mem || g_s14_on || g_ss_held || cusa04529_audio_fix()) {
        STAGE("early_first: not in this start (reserve 0x%zx, shave14 %d, scanout_share %d, audio_fix %d)", g_pre_size, g_s14_on,
              g_ss_held, cusa04529_audio_fix());
        return;
    }
    char p[96], t[160];
    ef_path(p, sizeof(p));
    const int known = mem_read_text(p, t, sizeof(t)) && ef_parse(t, &g_ef_memo);
    if (!known) ef_memo_reset(&g_ef_memo);
    g_ef_on = 1;
    __atomic_store_n(&g_ef_pending, 1, __ATOMIC_RELEASE);
    STAGE("early_first: reserve 0x%zx held, sized at the game's first DirectMemory call (%s: count %d x 0x%zx, healthy %d)", g_pre_size,
          known ? "learned" : "nothing learned", g_ef_memo.count, g_ef_memo.size, g_ef_memo.healthy);
}
// The hooks, before the game's call goes on. len 0 = the game only asks how much is free.
static void ef_game_dm(size_t len)
{
    if (!__atomic_load_n(&g_ef_pending, __ATOMIC_ACQUIRE) || own_alloc_now()) return;
    if (!__atomic_exchange_n(&g_ef_pending, 0, __ATOMIC_ACQ_REL)) return;
    if (g_flips != 0 || g_gpu_state != 0 || g_mbuf_state > 0 || !g_pre_mem) return;
    const size_t had = g_pre_size, want = ef_first_size(had, g_pre_floor, &g_ef_memo);
    if (want < had) {
        mem_arm(MEM_EARLY_FIRST);
        shrink_early_mem_to_ex(want, 0);
    }
    STAGE("early_first: reserve 0x%zx -> 0x%zx (%s) at the game's first %s len=0x%zx, phys=0x%lx", had, g_pre_size,
          want < had ? "learned" : "full", len ? "allocation" : "question", len, g_pre_mem_phys);
}
static size_t ef_keep(long s, long e, size_t len, size_t align)
{
    if (!g_ef_on || g_flips != 0 || g_gpu_state != 0) return g_pre_floor;
    const size_t keep = ef_valve_keep(g_pre_size, g_pre_floor, dm_avail_range(s, e, align, NULL), len);
    if (keep > g_pre_floor) {
        mem_arm(MEM_EARLY_FIRST);
        STAGE("early_first: two buffers (0x%zx of 0x%zx) stay, the rest is enough for the game's len=0x%zx", keep, g_pre_size, len);
    }
    return keep;
}
// The end of a refused allocation: had = the reserve before the valve ran, 0 when it was registered already.
static void ef_valve_ran(size_t had, size_t len)
{
    const size_t left = g_pre_mem ? g_pre_size : 0u;
    if (!g_ef_on || !had || left >= had || g_gpu_state != 0) return;
    const int was = g_ef_memo.count;
    g_ef_shrunk = 1;
    if (!ef_learn_down(&g_ef_memo, left, g_pre_floor)) return;
    STAGE("early_first: learned count %d -> %d for %s (the valve left 0x%zx of 0x%zx for len=0x%zx at flip %u)", was, g_ef_memo.count,
          g_title_id, left, had, len, g_flips);
    __atomic_store_n(&g_ef_dirty, 1, __ATOMIC_RELEASE);
}
static void ef_io(uint64_t now)   // io thread, from frame 120 on, once a second
{
    static uint64_t next;
    static int settled, failed;
    if (!g_ef_on || now < next) return;
    next = now + 1000000ull;
    if (!settled && g_flips + g_vo_submit_flips >= EF_HEALTHY_FLIPS) {
        settled = 1;
        mem_disarm(MEM_EARLY_FIRST);   // a crash from here on is not the size of the boot reserve
        if (!g_ef_shrunk && ef_learn_ok(&g_ef_memo)) {
            STAGE("early_first: good start %d for %s, next start count %d", g_ef_memo.healthy, g_title_id, g_ef_memo.count);
            __atomic_store_n(&g_ef_dirty, 1, __ATOMIC_RELEASE);
        }
    }
    if (failed || !__atomic_exchange_n(&g_ef_dirty, 0, __ATOMIC_ACQ_REL)) return;
    char p[96], t[160];
    ef_path(p, sizeof(p));
    const int n = ef_format(t, sizeof(t), &g_ef_memo);
    const int fd = sceKernelOpen(p, 0x601 /*O_WRONLY|O_CREAT|O_TRUNC*/, 0666);
    const long w = fd >= 0 ? (long)sceKernelWrite(fd, t, (size_t)n) : -1;
    if (fd >= 0) sceKernelClose(fd);
    if (w != n) {
        failed = 1;
        STAGE("early_first: %s not written (open 0x%08x, wrote %ld of %d), the size is learned again next time", p, (unsigned)fd, w, n);
    }
}
