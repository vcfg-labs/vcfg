// DM_LESS: tell the title that the machine has less DirectMemory than it has, and keep the difference for our pictures.
// VideoOut takes a picture only out of the title's own DirectMemory, and many titles leave none: they ask
// sceKernelGetDirectMemorySize how much there is and share all of it out before the first frame. So the answer is R smaller
// from plugin_load on and [top - R, top) is ours before the title asks for anything. A title whose shares follow the number
// makes them that much smaller itself: nothing of it is cut, moved or backed by slower memory.
// The way back: a request that fails although it would fit without our block gets the block back and is asked again with the
// true end inside the same call, and every later request with the smaller end gets the true one. The title never sees a
// refusal that is ours.
// What this cannot heal: a title that knows the sizes there are and stops on another one. One of the first three titles tried did
// (console, 2026-12-24: its own assertion, 55 ms after the start, before any request). So this is a probe for a title somebody
// watches, not a setting. And: blocks the title put at the smaller end stand between our block and the rest, so that a size that
// did not follow fits neither way; then the memory valve has its turn, as in every reserved start (scanout_share).
// Off unless /data/bb_probe/dm_less says how much ("8", "16", "24", "32" MB; "0" = off). A canvas start only. A start that
// does not reach frame 120 keeps it off for the title until the next plugin version (dm_less-<title>.try).
// Included by main.c after debug_hooks.h, whose hooks ask dml_end, dml_refused and dml_note.
#pragma once
/* dml core (pure: tools/tests/test_dm_less.py) */
#define DML_2M 0x200000L
// R in bytes from the text of the flag file: whole MB, on the 2 MB grid; 0 = off (no number, too much, not a multiple of 2).
static size_t dml_amount(const char *t)
{
    unsigned long mb = 0;
    int n = 0;
    while (t && (*t == ' ' || *t == '\t')) t++;
    for (; t && *t >= '0' && *t <= '9' && n < 4; t++, n++) mb = mb * 10ul + (unsigned long)(*t - '0');
    return n && mb <= 64ul && !(mb & 1ul) ? (size_t)mb << 20 : 0u;
}
// The block at the top of the memory: [*lo, *hi). What the title is told is *lo. 1 = there is room for it.
static int dml_block(size_t real, size_t r, long *lo, long *hi)
{
    *hi = (long)real & ~(DML_2M - 1L);
    *lo = *hi - (long)r;
    return r && *lo > (long)r;
}
// The end of a range as the title means it: the smaller end (or the last byte of it) stands for the true one.
static long dml_true_end(long e, long told, size_t real) { return e == told || e == told - 1L ? e + ((long)real - told) : e; }
// 1 = the request would fit were our block [lo, hi) free: gap = free bytes that end where our block begins.
static int dml_ours(long s, long e, size_t len, size_t align, long lo, long hi, long gap)
{
    long al = align > 0x4000u ? (long)align : 0x4000L;
    long a = lo - gap > s ? lo - gap : s, b = e < hi ? e : hi;
    a = (a + al - 1L) / al * al;
    return len > 0u && b > lo && b > a && (size_t)(b - a) >= len;
}
/* end dml core */

#define DML_LIST 40   // requests of 1 MB and more in the line of frame 120
static struct {
    int on, back, by_valve, told_120;   // 1 = the title is told less; the block went back; not by us but by the memory valve; the lines of frame 120 are out
    size_t real, r;
    long lo, hi;
    volatile uint32_t asked, allocs, at_told, at_true, refused, own, stuck;
    uint64_t t_ask, t_back;
    void *who;
    uint32_t n;
    struct { size_t len; long e; int8_t type, ok; } l[DML_LIST];
} g_dml;
static Detour Detour_dml_size;

static size_t dml_size_hook(void)
{
    uintptr_t c = (uintptr_t)__builtin_return_address(0);
    if (!g_dml.on || g_dml.back || (c >= g_self_mod_s && c < g_self_mod_e)) return g_dml.real;   // our own calls: the truth
    if (__atomic_fetch_add(&g_dml.asked, 1u, __ATOMIC_ACQ_REL) == 0u) {
        g_dml.t_ask = sceKernelGetProcessTime();
        g_dml.who = (void *)c;
        STAGE("DM_LESS: the title asks for the size (caller=%p) and is told 0x%lx", (void *)c, g_dml.lo);   // a title that stops here says so
    }
    return (size_t)g_dml.lo;
}

static long dml_end(long e) { return g_dml.on && g_dml.back ? dml_true_end(e, g_dml.lo, g_dml.real) : e; }

static void dml_note(long e, size_t len, int type, int32_t r)
{
    if (!g_dml.on || g_gpu_state != 0) return;
    __atomic_add_fetch(&g_dml.allocs, 1u, __ATOMIC_RELAXED);
    if (e == g_dml.lo || e == g_dml.lo - 1L) __atomic_add_fetch(&g_dml.at_told, 1u, __ATOMIC_RELAXED);
    else if (e >= (long)g_dml.real - 1L) __atomic_add_fetch(&g_dml.at_true, 1u, __ATOMIC_RELAXED);
    if (r != 0) __atomic_add_fetch(&g_dml.refused, 1u, __ATOMIC_RELAXED);
    if (len < 0x100000u) return;
    uint32_t i = __atomic_fetch_add(&g_dml.n, 1u, __ATOMIC_ACQ_REL);
    if (i >= DML_LIST) return;
    g_dml.l[i].len = len;
    g_dml.l[i].e = e;
    g_dml.l[i].type = (int8_t)type;
    g_dml.l[i].ok = r == 0;
}

// Free bytes that end where our block begins: from the end of the last allocation below it. 0 when the walk fails.
static long dml_gap(void)
{
    uint64_t pos = 0, end = 0;
    for (int n = 0; n < 8192; n++) {
        MpDmq q;
        memset(&q, 0, sizeof(q));
        if (sceKernelDirectMemoryQuery((off_t)pos, 1, &q, sizeof(q)) != 0) return 0;
        if (q.end <= pos || q.start >= q.end) return 0;
        if (q.start >= (uint64_t)g_dml.lo) return g_dml.lo - (long)end;   // our own block
        if (q.end > (uint64_t)g_dml.lo) return 0;                         // the title's block right below it, seen as one with ours
        end = pos = q.end;
    }
    return 0;
}

// A request of the title failed. 1 = our block went back: ask again with *e. *own = 1: it lacks more than we hold, so it would
// fail without us as well: the title gets its refusal and the memory valve stays out of it (it would give the block away for nothing).
static int dml_refused(long s, long *e, size_t len, size_t align, int *own)
{
    if (!g_dml.on || g_dml.back) return 0;
    // the canvas runs in it, or the valve has cut, moved or freed it: the valve goes on, and what it frees lies behind the told end
    if (g_gpu_state != 0 || g_mbuf_state > 0 || !g_pre_mem || g_pre_mem_phys != g_dml.lo || g_pre_size != g_dml.r) {
        g_dml.back = g_dml.by_valve = 1;
        g_dml.t_back = sceKernelGetProcessTime();
        long was = *e;
        *e = dml_true_end(was, g_dml.lo, g_dml.real);
        return *e != was;
    }
    long end = dml_true_end(*e, g_dml.lo, g_dml.real), gap = dml_gap();
    if (!dml_ours(s, end, len, align, g_dml.lo, g_dml.hi, gap)) {
        size_t most = dm_avail_range(s, *e, align, NULL);
        *own = most + g_dml.r < len;
        uint32_t k = __atomic_add_fetch(*own ? &g_dml.own : &g_dml.stuck, 1u, __ATOMIC_RELAXED);
        if (k <= 8u)
            STAGE("DM_LESS: len=0x%zx align=0x%zx range=0x%lx..0x%lx: largest free 0x%zx, below our block 0x%lx: %s", len, align, s,
                  *e, most, gap, *own ? "the title's own refusal" : "short by less than ours, which does not mend it: the memory valve");
        return 0;
    }
    g_dml.back = 1;
    g_dml.t_back = sceKernelGetProcessTime();
    own_alloc_inc();
    release_early_mem();
    own_alloc_dec();
    STAGE("DM_LESS: len=0x%zx align=0x%zx range=0x%lx..0x%lx needs our block (free below it 0x%lx): 0x%zx given back, asked "
          "again up to 0x%lx; from now on the title gets the true size", len, align, s, *e, gap, g_dml.r, end);
    *e = end;
    return 1;
}

static void dml_mark_path(char *p, size_t n) { snprintf(p, n, LOG_DIR "/dm_less-%s.try", g_title_id); }

// plugin_load, before the title's first request.
static void dml_start(int canvas)
{
    static char t[64], p[96];
    int fd = sceKernelOpen(LOG_DIR "/dm_less", 0, 0);
    if (fd < 0) return;
    long n = (long)sceKernelRead(fd, t, sizeof(t) - 1u);
    sceKernelClose(fd);
    t[n > 0 ? n : 0] = 0;
    size_t r = dml_amount(t);
    if (!r) { STAGE("DM_LESS: off (the flag file holds no even number of MB up to 64)"); return; }
    if (!canvas) { STAGE("DM_LESS: not used: this start does not take the canvas"); return; }
    dml_mark_path(p, sizeof(p));
    fd = sceKernelOpen(p, 0, 0);
    if (fd >= 0) {
        n = (long)sceKernelRead(fd, t, sizeof(t) - 1u);
        sceKernelClose(fd);
        t[n > 0 ? n : 0] = 0;
        if (mark_holds(t, VCFG_TRACE_VERSION)) {
            STAGE("DM_LESS: off for %s: the last start with it did not reach frame %d (%s)", g_title_id, INJECT_AFTER_FLIPS, p);
            return;
        }
    }
    g_dml.real = sceKernelGetDirectMemorySize();
    if (g_pre_mem || g_self_mod_e <= g_self_mod_s || !dml_block(g_dml.real, r, &g_dml.lo, &g_dml.hi)) {
        STAGE("DM_LESS: off (%s)", g_pre_mem ? "the display reserve is already taken" : "no room, or our own module bounds are unknown");
        return;
    }
    long phys = 0;
    void *va = NULL;
    own_alloc_inc();
    int32_t rc = sceKernelAllocateDirectMemory(g_dml.lo, g_dml.hi, r, 0x200000, 3 /*WC_GARLIC*/, &phys);
    if (rc == 0) {
        rc = sceKernelMapDirectMemory(&va, r, 0x33, 0, phys, 0x200000);
        if (rc != 0 || !va) { sceKernelReleaseDirectMemory(phys, r); rc = rc ? rc : -1; }
    }
    own_alloc_dec();
    if (rc != 0) {
        STAGE("DM_LESS: off: the top 0x%zx of the memory is not free any more (0x%08x; free 64K 0x%zx 2M 0x%zx)", r,
              (unsigned)rc, dm_avail(0x10000u), dm_avail(0x200000u));
        return;
    }
    n = snprintf(t, sizeof(t), "%zu MB v=%s\n", r >> 20, VCFG_TRACE_VERSION);
    fd = sceKernelOpen(p, 0x601, 0666);
    if (fd >= 0) { sceKernelWrite(fd, t, (size_t)n); sceKernelClose(fd); }
    memset(va, 0, r);
    g_pre_mem = va;
    g_pre_mem_phys = phys;
    g_pre_size = r;
    g_ss_held = 1;
    g_dml.r = r;
    __atomic_store_n(&g_dml.on, 1, __ATOMIC_RELEASE);
    // Last: from here on the title hears the smaller number, and only when the block behind it is ours.
    void *stub = g_mp_dmsize_hooked ? NULL :
                 vcfg_hook_install(&Detour_dml_size, (uint64_t)(uintptr_t)&sceKernelGetDirectMemorySize, (void *)&dml_size_hook,
                                   "sceKernelGetDirectMemorySize");
    if (!stub) {
        g_dml.on = 0;
        own_alloc_inc();
        release_early_mem();
        own_alloc_dec();
        sceKernelUnlink(p);
        STAGE("DM_LESS: off: sceKernelGetDirectMemorySize cannot be hooked%s", g_mp_dmsize_hooked ? " (memprobe has it)" : "");
        return;
    }
    STAGE("DM_LESS: %s is told 0x%lx of 0x%zx; phys 0x%lx..0x%lx is ours (va %p); free now 64K 0x%zx 2M 0x%zx", g_title_id,
          g_dml.lo, g_dml.real, g_dml.lo, g_dml.hi, va, dm_avail(0x10000u), dm_avail(0x200000u));
}

// The boot file holds 600 lines, and a title with many small requests fills it before frame 120: the lines go to the log as well.
#define DML_SAY(...) do { STAGE(__VA_ARGS__); lg(__VA_ARGS__); lg("\n"); } while (0)
// Frame 120, before the canvas decides: what became of it.
static void dml_frame120(void)
{
    if (!g_dml.on || g_dml.told_120) return;
    g_dml.told_120 = 1;
    static char p[96], b[280];
    dml_mark_path(p, sizeof(p));
    sceKernelUnlink(p);
    int held = !g_dml.back && g_pre_mem && g_pre_mem_phys == g_dml.lo;
    size_t f = dm_avail(0x200000u), with = held ? (size_t)dml_gap() + g_dml.r : 0u;
    DML_SAY("DM_LESS frame %u: told 0x%lx of 0x%zx (%zu MB less), asked %u times (first at %llu ms, caller=%p); our block %s; free "
          "64K 0x%zx 2M 0x%zx, without our block 2M 0x%zx", g_flips, g_dml.lo, g_dml.real, g_dml.r >> 20, g_dml.asked,
          (unsigned long long)(g_dml.t_ask / 1000u), g_dml.who,
          held ? "is still ours" : g_dml.by_valve ? "went to the memory valve" : g_dml.back ? "was given back" : "is gone",
          dm_avail(0x10000u), f, with > f ? with : f);
    DML_SAY("DM_LESS frame %u: %u requests: %u up to the told end, %u up to the true end, %u refused; %u the title's own refusals, %u left "
          "to the memory valve", g_flips, g_dml.allocs, g_dml.at_told, g_dml.at_true, g_dml.refused, g_dml.own, g_dml.stuck);
    uint32_t n = g_dml.n < DML_LIST ? g_dml.n : DML_LIST;
    for (uint32_t i = 0; i < n; ) {
        size_t at = 0;
        for (uint32_t k = 0; k < 14u && i < n; k++, i++)
            at += (size_t)snprintf(b + at, sizeof(b) - at, " %zx/%d%s%s", g_dml.l[i].len, g_dml.l[i].type,
                                   g_dml.l[i].e == g_dml.lo || g_dml.l[i].e == g_dml.lo - 1L ? "" : "~", g_dml.l[i].ok ? "" : "!");
        DML_SAY("DM_LESS asked (len/type, ~ = another end, ! = refused):%s%s", b, i == n && g_dml.n > n ? " .." : "");
    }
}

static void dml_remove(void)
{
    if (g_dml.on) Detour_RestoreFunction(&Detour_dml_size);
    g_dml.on = 0;
}
