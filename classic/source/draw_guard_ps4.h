// draw_guard_ps4.h - DRAW GUARD on the console (dev builds, included by main.c). The walk itself: draw_guard.c.
//
// Flag LOG_DIR/draw_guard, read at the first submit of a launch. Not there: nothing is walked. There: every graphics command
// buffer of the game is walked in the submit hook, before gv_rewrite and the driver, and a draw that runs past a bound target
// becomes a NOP. The word "report" in the file: such draws are only written down.
// A game that adds calls to a list after its submit (seen in CUSA08519) draws things the guard has never seen, and leaves
// state behind that it does not know: found by counting the calls again at the flip, from then on it only reports.
#pragma once
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
#include "draw_guard.h"
#define DGP_RNG 24u
#define DGP_TOP 64u
static dg_t g_dg;
static volatile int g_dg_on = -1;      // -1 = the flag has not been looked for
static volatile uint32_t g_dg_lock;
static struct { uintptr_t s, e; int32_t prot; } g_dg_rng[DGP_RNG];   // what the kernel said about an address, for one frame
static uint32_t g_dg_rng_n;
static struct { uint64_t a; uint32_t ndw, calls; } g_dg_top[DGP_TOP];
static uint32_t g_dg_top_n, g_dg_late, g_dg_fault, g_dg_us, g_dg_us_max;
static uint64_t g_dg_us_sum;

static const uint32_t *dgp_map(uint64_t a, uint32_t ndw, int *wr, void *user)
{
    uintptr_t cur = (uintptr_t)a, end = cur + (uintptr_t)ndw * 4u;
    (void)user;
    *wr = 1;
    if (!cur || end <= cur) return NULL;
    while (cur < end) {
        uint32_t i = 0;
        while (i < g_dg_rng_n && !(cur >= g_dg_rng[i].s && cur < g_dg_rng[i].e)) i++;
        if (i == g_dg_rng_n) {
            OrbisKernelVirtualQueryInfo vq;
            memset(&vq, 0, sizeof(vq));
            if (sceKernelVirtualQuery((const void *)cur, 0, &vq, sizeof(vq)) != 0 || (uintptr_t)vq.unk01 > cur || (uintptr_t)vq.unk02 <= cur) return NULL;
            if (g_dg_rng_n >= DGP_RNG) g_dg_rng_n = 0;
            i = g_dg_rng_n++;
            g_dg_rng[i].s = (uintptr_t)vq.unk01; g_dg_rng[i].e = (uintptr_t)vq.unk02;
            g_dg_rng[i].prot = vq.isCommitted ? (int32_t)vq.unk04 : 0;
        }
        if (!(g_dg_rng[i].prot & 0x01 /*PROT_CPU_READ*/)) return NULL;
        if (!(g_dg_rng[i].prot & 0x02 /*PROT_CPU_WRITE*/)) *wr = 0;
        cur = g_dg_rng[i].e;
    }
    return (const uint32_t *)(uintptr_t)a;
}
static void dgp_take(void)
{
    for (uint32_t n = 0; __atomic_exchange_n(&g_dg_lock, 1u, __ATOMIC_ACQUIRE); n++)
        if (n > 200u) sceKernelUsleep(20);
}
static void dgp_drop(void) { __atomic_store_n(&g_dg_lock, 0u, __ATOMIC_RELEASE); }
static void dgp_start(void)   // under the lock
{
    char b[16] = { 0 };
    int fd = sceKernelOpen(LOG_DIR "/draw_guard", 0, 0);
    if (fd < 0) { g_dg_on = 0; return; }
    sceKernelRead(fd, b, sizeof(b) - 1);
    sceKernelClose(fd);
    g_dg.map = dgp_map;
    g_dg.act = strncmp(b, "report", 6) != 0;
    dg_init(&g_dg);
    STAGE("DGUARD on: %s", g_dg.act ? "a draw past the end of a target becomes a NOP" : "report only");
    g_dg_on = 1;
}
// late calls: every frame at first, then one frame in 64
static int dgp_look(void) { return g_dg.frame < 64u || !(g_dg.frame & 63u); }

typedef struct { uint32_t count; void **dcb; uint32_t *sz; } dgp_arg_t;
static void dgp_walk_fn(void *p)
{
    dgp_arg_t *a = (dgp_arg_t *)p;
    for (uint32_t i = 0; i < a->count; i++) {
        uint64_t d = (uint64_t)(uintptr_t)a->dcb[i];
        uint32_t n = a->sz[i] / 4u;
        dg_walk(&g_dg, d, n);
        if (dgp_look() && g_dg_top_n < DGP_TOP && d && n) {
            g_dg_top[g_dg_top_n].a = d; g_dg_top[g_dg_top_n].ndw = n;
            g_dg_top[g_dg_top_n].calls = dg_calls(&g_dg, d, n);
            g_dg_top_n++;
        }
    }
}
static void dgp_submit(uint32_t count, void *dcb[], uint32_t *sz)
{
    if (!g_dg_on || !dcb || !sz) return;
    dgp_take();
    if (g_dg_on < 0) dgp_start();
    if (g_dg_on > 0) {
        dgp_arg_t a = { count, dcb, sz };
        uint64_t t = sceKernelGetProcessTime();
        if (!vcfg_probe_call(dgp_walk_fn, &a)) { g_dg_fault++; dg_forget(&g_dg); }
        g_dg_us += (uint32_t)(sceKernelGetProcessTime() - t);
    }
    dgp_drop();
}
static void dgp_late_fn(void *p)
{
    uint32_t *late = (uint32_t *)p;
    for (uint32_t i = 0; i < g_dg_top_n; i++) *late += dg_calls(&g_dg, g_dg_top[i].a, g_dg_top[i].ndw) > g_dg_top[i].calls;
}
static void dgp_flip(void)
{
    if (g_dg_on <= 0) return;
    dgp_take();
    uint32_t late = 0;
    if (g_dg_top_n && vcfg_probe_call(dgp_late_fn, &late) && late) { g_dg_late += late; g_dg.act = 0; }
    g_dg_top_n = 0;
    g_dg_rng_n = 0;
    g_dg_us_sum += g_dg_us;
    if (g_dg_us > g_dg_us_max) g_dg_us_max = g_dg_us;
    g_dg_us = 0;
    dg_flip(&g_dg);
    dgp_drop();
}
static void dgp_io(uint64_t now)   // IO thread: the records, each once, and a line every 10 s
{
    static uint32_t said, late, f0, d0, j0, u0;
    static uint64_t t0, us0;
    if (g_dg_on <= 0) return;
    for (uint32_t n = __atomic_load_n(&g_dg.n_ev, __ATOMIC_ACQUIRE); said < n; said++) {
        const dg_ev_t *e = &g_dg.ev[said];
        char t[16];
        if (e->slot == 8u) snprintf(t, sizeof(t), "depth");
        else snprintf(t, sizeof(t), "colour %u", e->slot);
        STAGE("DGUARD #%u %s at 0x%llx holds %ux%u, the draw covers %ux%u (other target %ux%u): frame %u draw %u op %02x info %08x ps 0x%llx list 0x%llx marker '%s': %s",
              said + 1u, t, (unsigned long long)e->base, e->pitch, e->rows, e->w, e->h, e->other_w, e->other_h, e->frame, e->draw, e->op, e->info,
              (unsigned long long)e->ps << 8, (unsigned long long)e->head, e->mark, e->cut > 0 ? "NOP" : e->cut < 0 ? "NOT CUT, memory is read-only" : "only reported");
    }
    if (g_dg_late && !late) {
        late = 1;
        STAGE("DGUARD: the game adds calls to a list after its submit (frame %u): the guard does not see them, REPORT ONLY from here", g_dg.frame);
    }
    if (now - t0 < 10000000ull) return;
    t0 = now;
    uint32_t f = g_dg.frame - f0;
    if (!f) return;
    lg("DGUARD %u frames, a frame: %u draws, %u judged, %u unknown, %llu us (max %u) | all: past the end %u, NOP %u, records %u, lists not read %u, "
       "not a packet %u, state from memory %u, unknown draw packets %u, dispatches %u, late %u, faults %u\n",
       f, (g_dg.draws - d0) / f, (g_dg.judged - j0) / f, (g_dg.unknown - u0) / f, (unsigned long long)((g_dg_us_sum - us0) / f), g_dg_us_max,
       g_dg.over, g_dg.cut, g_dg.n_ev, g_dg.unread, g_dg.bad, g_dg.loads, g_dg.odd_draws, g_dg.dispatches, g_dg_late, g_dg_fault);
    f0 = g_dg.frame; d0 = g_dg.draws; j0 = g_dg.judged; u0 = g_dg.unknown; us0 = g_dg_us_sum; g_dg_us_max = 0;
}
#define DG_SUBMIT(count, dcb, sz) dgp_submit(count, dcb, sz)
#define DG_FLIP() dgp_flip()
#else
#define DG_SUBMIT(count, dcb, sz) ((void)0)
#define DG_FLIP() ((void)0)
#endif
