// gvlook.h - one look at the sizes of a frame, for render_mode.h (part of gv.c).
//
// The scanner of gv.c looks for the game's vectors. With vectors from the cache it stops as soon as the canvas has confirmed
// them, before it has walked one frame of the scene (three starts of two games, 2026-12-23: the last scan was a menu of 16
// draws). Whoever has to know at what size the scene is drawn asks for a frame here instead. Its command buffers are noted
// down as they are submitted and walked once, at the first submit after the flip: the bound targets only (PM4_SIZES), no
// descriptor tables. The search may be locked, paused or never have been started: nothing of it is read or written, and no
// lock is taken. gv_main_target and the two next to it then answer from that frame.
//
// And for upscale.h, which writes into the game's own buffers: does the game read its last picture again? The search for vectors
// answers that as well, but only while it scans: not without frame generation or game vectors, not once it is locked. So six
// frames of the scene are looked at here in any case, in the first three minutes: what the passes over the whole screen and the
// compute shaders read (own[], pm4scan.c on_draw).
#pragma once
#define GV_LOOK_N  1024u          // lists of a frame; the rest is left out
#define GV_LOOK_US 12000u         // the walk stops there. Half a frame says nothing about the scene: the next look gets twice the time
enum { LOOK_IDLE, LOOK_ASKED, LOOK_OPEN, LOOK_SHUT, LOOK_WALK, LOOK_DONE };
static struct {
    volatile int st;              // IDLE -io-> ASKED -flip-> OPEN (noting down) -flip-> SHUT -submit-> WALK, DONE -io-> IDLE
    volatile uint32_t n;
    const uint32_t *volatile p[GV_LOOK_N];
    uint32_t bytes[GV_LOOK_N];
    volatile uint32_t busy;      // threads that are writing their lists down
    uint32_t lost, cut;
    mcache_t mc, fresh;           // what the kernel said about an address: for one walk, for one question
    pm4_frame_t f;
} g_look;

static int look_readable(const void *p, size_t n, void *u) { (void)u; return mem_okc(&g_look.mc, (uintptr_t)p, n, PROT_CPU_READ); }
static int look_fresh(const void *p, size_t n, void *u) { (void)u; g_look.fresh.n = 0; return mem_okc(&g_look.fresh, (uintptr_t)p, n, PROT_CPU_READ); }
static uintptr_t look_region_end(const void *p, void *u)   // as pm4_region_end
{
    (void)u;
    const uintptr_t a = (uintptr_t)p;
    for (uint32_t i = 0; i < g_look.mc.n && i < GV_MC_MAX; i++)
        if (a >= g_look.mc.e[i].s && a < g_look.mc.e[i].e) return (g_look.mc.e[i].prot & PROT_CPU_READ) ? g_look.mc.e[i].e : 0;
    return 0;
}
static void look_walk(void)
{
    pm4_frame_t *f = &g_look.f;
    uint32_t n = __atomic_load_n(&g_look.n, __ATOMIC_ACQUIRE);
    g_look.mc.n = g_look.lost = 0;
    f->readable = look_readable; f->readable_fresh = look_fresh; f->region_end = look_region_end; f->clock = pm4_clock;
    f->nown = __atomic_load_n(&g_own_looks, __ATOMIC_ACQUIRE) ? __atomic_load_n(&g_nown, __ATOMIC_ACQUIRE) : 0u;
    for (uint32_t i = 0; i < f->nown; i++) f->own[i] = g_own[i];
    f->mode = PM4_SIZES; f->budget_us = GV_LOOK_US << g_look.cut; f->budget_fine = 1; f->max_dwords = 8u << 20;
    pm4_frame_begin(f);           // the registers stay: a game may set some of them once
    pm4_call_begin(f);
    for (uint32_t i = 0; i < n && i < GV_LOOK_N && !f->abort; i++) {
        const uint32_t *p = __atomic_exchange_n(&g_look.p[i], NULL, __ATOMIC_ACQUIRE);
        if (p) pm4_walk_entry(f, p, g_look.bytes[i] / 4u, (int32_t)i);
        if (f->abort > PM4_ABORT_SIZE) { f->abort = 0; g_look.lost++; }   // that list is gone or no list, the others may be good
    }
}
// every submit of the game, before the driver has it
void gv_look_submit(uint32_t count, void *const *dcb, const uint32_t *bytes)
{
    int st = __atomic_load_n(&g_look.st, __ATOMIC_ACQUIRE);
    if (st == LOOK_SHUT && __atomic_compare_exchange_n(&g_look.st, &st, LOOK_WALK, 0, __ATOMIC_SEQ_CST, __ATOMIC_ACQUIRE)) {
        // a thread still at it: its frame is over, so another frame. It opens when that thread is through (gv_look_flip)
        const int whole = !__atomic_load_n(&g_look.busy, __ATOMIC_SEQ_CST);
        if (whole) look_walk();
        __atomic_store_n(&g_look.st, whole ? LOOK_DONE : LOOK_ASKED, __ATOMIC_RELEASE);
    } else if (st == LOOK_OPEN && dcb && bytes) {
        __atomic_fetch_add(&g_look.busy, 1u, __ATOMIC_SEQ_CST);
        uint32_t at = __atomic_fetch_add(&g_look.n, count, __ATOMIC_ACQ_REL);
        for (uint32_t i = 0; i < count && at < GV_LOOK_N; i++, at++) {
            g_look.bytes[at] = bytes[i];
            __atomic_store_n(&g_look.p[at], (const uint32_t *)dcb[i], __ATOMIC_RELEASE);
        }
        __atomic_fetch_sub(&g_look.busy, 1u, __ATOMIC_SEQ_CST);
    }
}
// every flip of the game; one that comes with command buffers: after gv_look_submit
void gv_look_flip(void)
{
    int st = __atomic_load_n(&g_look.st, __ATOMIC_ACQUIRE);
    if (st == LOOK_ASKED) {
        if (__atomic_load_n(&g_look.busy, __ATOMIC_SEQ_CST)) return;   // the next flip
        g_look.n = 0;
        __atomic_store_n(&g_look.st, LOOK_OPEN, __ATOMIC_RELEASE);
    } else if (st == LOOK_OPEN && __atomic_load_n(&g_look.n, __ATOMIC_ACQUIRE)) __atomic_store_n(&g_look.st, LOOK_SHUT, __ATOMIC_RELEASE);
}
// io thread: takes the frame that was walked, and asks for the next one `every` microseconds after the last. 0 = no more
void gv_look_io(uint64_t now, uint32_t every)
{
    static uint64_t asked;
    static uint32_t looks;
    if (__atomic_load_n(&g_look.st, __ATOMIC_ACQUIRE) == LOOK_DONE) {
        const pm4_frame_t *f = &g_look.f;
        if (f->nown && (f->own_read || f->draws >= 64u)) {   // half a frame can say yes, not no; it counts, or a slow game would be looked at for ever
            if (f->own_read) __atomic_store_n(&g_own_read, 1u, __ATOMIC_RELEASE);
            if (g_own_looks) __atomic_sub_fetch(&g_own_looks, 1u, __ATOMIC_ACQ_REL);
            lg("LOOK own: the game's last picture is %s (%u draws, %u dispatches, %u tables, walk %u us%s)\n", f->own_read ? "read again" : "not read", f->draws, f->dispatches,
               f->tables_read, f->us, f->abort ? ", cut short" : "");
        }
        if (!f->abort) main_target_note(f);
        else if (g_look.cut < 2u) g_look.cut++;
        if (++looks <= 40u)
            lg("LOOK %u: %u draws, %u targets, main %ux%u | %u lists (%u lost), %u dw, walk %u us, %u memory queries%s\n", looks, f->draws, f->nrt,
               g_main_w, g_main_h, g_look.n, g_look.lost, f->dwords, f->us, g_look.mc.n, f->abort ? ", cut short" : "");
        __atomic_store_n(&g_look.st, LOOK_IDLE, __ATOMIC_RELEASE);
    }
    const uint32_t left = g_nown && !g_own_read ? g_own_looks : 0u, own = left ? 3000000u << (GV_OWN_LOOKS - left) : 0u;
    if (own && (!every || own < every)) every = own;
    int idle = LOOK_IDLE;
    if (every && now - asked >= every && __atomic_compare_exchange_n(&g_look.st, &idle, LOOK_ASKED, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) asked = now;
}
