// gvlook.h - one look at the sizes of a frame, for render_mode.h (part of gv.c).
//
// The scanner of gv.c looks for the game's vectors. With vectors from the cache it stops as soon as the canvas has confirmed
// them, before it has walked one frame of the scene (three starts of two games, 2026-12-23: the last scan was a menu of 16
// draws). Whoever has to know at what size the scene is drawn asks for a frame here instead. Its command buffers are noted
// down as they are submitted and walked once, right after the flip: the bound targets only (PM4_SIZES), no descriptor tables.
// The io thread walks, so the game never waits for it (2.6 to 12 ms on the console). The lists are the game's: it writes them
// anew two frames later at the earliest, so a walk that is not through by then has seen a mixture. The search may be locked, paused or never have been started: nothing of it is read or written, and no
// lock is taken. gv_main_target and the two next to it then answer from that frame.
//
// And for upscale.h, which writes into the game's own buffers: does the game read its last picture again? The search for vectors
// answers that as well, but only while it scans: not without frame generation or game vectors, not once it is locked. So six
// frames of the scene are looked at here in any case, 3, 6, 12, 24, 48 and 96 seconds apart: what the passes over the whole screen
// and the compute shaders bind (own[], pm4scan.c on_draw). A buffer of the game's that is bound and is not the one this frame is
// shown in holds an older picture. (The one it is shown in is what a compute shader writes, or a pass reads back.) But the game may
// write its next frame into the same lists and tables before its next flip: then the other buffer is that frame's own. So nothing
// counts when another buffer is drawn into as well, when the shown one is missing, or, in a game that draws into none, when only compute
// shaders bind the other one; and it takes two such frames one after the other, the second look 3 s behind the first. Known gaps, only while
// the search does not scan: a game that writes its frame and reads the last one with compute shaders alone, one whose next frame is always in
// the lists before its flip, and a read in a draw with depth or with more than two targets.
#pragma once
#define GV_LOOK_N  1024u          // lists of a frame; the rest is left out
#define GV_LOOK_US 12000u         // the walk stops there (io thread). Half a frame says nothing about the scene: the next look gets twice the time
enum { LOOK_IDLE, LOOK_ASKED, LOOK_OPEN, LOOK_SHUT, LOOK_WALK, LOOK_DONE };
static struct {
    volatile int st;              // IDLE -io-> ASKED -flip-> OPEN (noting down) -flip-> SHUT -io-> WALK, DONE, IDLE
    volatile uint32_t shown, age; // the buffer the frame is shown in; how many flips came after its own
    volatile uint32_t n;
    const uint32_t *volatile p[GV_LOOK_N];
    uint32_t bytes[GV_LOOK_N], uvseq;
    volatile uint32_t busy;      // threads that are writing their lists down
    int own;                     // this look counts for own[]: its time had come, it was not asked for by somebody else only
    uint32_t lost, cut, hits, more;   // hits: frames in a row that read an older picture; more: looks were added for that
    mcache_t mc, fresh;           // what the kernel said about an address: for one walk, for one question
    pm4_frame_t f;
} g_look;
static struct { uint64_t buf[4]; volatile uint32_t n, other, shown, none, every, skip; uint32_t now; } g_look_pair;   // now: this walk is for it; skip: the next one may be of a frame before
void gv_look_pair(const uint64_t *bufs, uint32_t n, uint32_t every)
{
    if (!bufs || n > 4u) { if (g_look_pair.n) __atomic_store_n(&g_look_pair.n, 0u, __ATOMIC_RELEASE); return; }
    int same = g_look_pair.n == n && g_look_pair.every == every;
    for (uint32_t i = 0; same && i < n; i++) same = g_look_pair.buf[i] == bufs[i];
    if (same) return;
    __atomic_store_n(&g_look_pair.n, 0u, __ATOMIC_RELEASE);
    for (uint32_t i = 0; i < n; i++) g_look_pair.buf[i] = bufs[i];
    g_look_pair.other = g_look_pair.shown = g_look_pair.none = 0u;
    g_look_pair.every = every; g_look_pair.skip = 1u;
    __atomic_store_n(&g_look_pair.n, n, __ATOMIC_RELEASE);
}
uint32_t gv_look_pair_got(void)
{
    const uint32_t o = g_look_pair.other, s = g_look_pair.shown, u = g_look_pair.none;
    return (o < 255u ? o : 255u) | (s < 255u ? s : 255u) << 8 | (u < 255u ? u : 255u) << 16;
}
static void look_pair_done(uint32_t drawn, uint32_t me)
{
    const int mine = (drawn & me) != 0u, other = (drawn & ~me) != 0u;
    if (g_look_pair.skip) { g_look_pair.skip = 0u; return; }
    if (mine == other) { g_look_pair.none++; return; }
    if (mine) { g_look_pair.shown++; g_look_pair.other = 0u; } else { g_look_pair.other++; g_look_pair.shown = 0u; }
    g_look_pair.none = 0u;
}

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
    f->nown = g_look.own && __atomic_load_n(&g_own_looks, __ATOMIC_ACQUIRE) ? __atomic_load_n(&g_nown, __ATOMIC_ACQUIRE) : 0u;
    for (uint32_t i = 0; i < f->nown; i++) f->own[i] = g_own[i];
    const uint32_t np = f->nown ? 0u : __atomic_load_n(&g_look_pair.n, __ATOMIC_ACQUIRE);
    for (uint32_t i = 0; i < np; i++) f->own[i] = g_look_pair.buf[i];
    if ((g_look_pair.now = np) != 0u) f->nown = np;
    f->uv_on = 1;                 // velfind.h
    f->pic_w = g_dw; f->pic_h = g_dh; f->ndisplay = (uint32_t)g_ndisp;   // scene_rect.h
    for (int i = 0; i < g_ndisp; i++) f->display[i] = g_disp[i];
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
    vf_submit(count, dcb, bytes); // velfind.h: also the calls gv_rewrite does not see
    if (__atomic_load_n(&g_look.st, __ATOMIC_ACQUIRE) == LOOK_OPEN && dcb && bytes) {
        __atomic_fetch_add(&g_look.busy, 1u, __ATOMIC_SEQ_CST);
        uint32_t at = __atomic_fetch_add(&g_look.n, count, __ATOMIC_ACQ_REL);
        for (uint32_t i = 0; i < count && at < GV_LOOK_N; i++, at++) {
            g_look.bytes[at] = bytes[i];
            __atomic_store_n(&g_look.p[at], (const uint32_t *)dcb[i], __ATOMIC_RELEASE);
        }
        __atomic_fetch_sub(&g_look.busy, 1u, __ATOMIC_SEQ_CST);
    }
}
// every flip of the game, of its buffer `shown`; one that comes with command buffers: after gv_look_submit
void gv_look_flip(uint32_t shown)
{
    int st = __atomic_load_n(&g_look.st, __ATOMIC_ACQUIRE);
    if (st == LOOK_ASKED) {
        if (__atomic_load_n(&g_look.busy, __ATOMIC_SEQ_CST)) return;   // the next flip
        g_look.n = 0;
        __atomic_store_n(&g_look.st, LOOK_OPEN, __ATOMIC_RELEASE);
    } else if (st == LOOK_OPEN && __atomic_load_n(&g_look.n, __ATOMIC_ACQUIRE)) {
        g_look.shown = shown; g_look.uvseq = __atomic_load_n(&g_vf.seq, __ATOMIC_ACQUIRE) + 1u;   // its end is counted behind this flip
        __atomic_store_n(&g_look.age, 0u, __ATOMIC_RELEASE);
        __atomic_store_n(&g_look.st, LOOK_SHUT, __ATOMIC_RELEASE);
    } else if (st == LOOK_SHUT || st == LOOK_WALK) __atomic_add_fetch(&g_look.age, 1u, __ATOMIC_ACQ_REL);
}
// io thread: walks a frame that is noted down, and asks for the next one `every` microseconds after the last. 0 = no more
void gv_look_io(uint64_t now, uint32_t every)
{
    static uint64_t asked, asked_own;
    static uint32_t looks;
    int st = LOOK_SHUT;
    if (__atomic_compare_exchange_n(&g_look.st, &st, LOOK_WALK, 0, __ATOMIC_SEQ_CST, __ATOMIC_ACQUIRE)) {
        // a thread of the game still at it, or this one came too late: another frame. It opens when that thread is through (gv_look_flip)
        const int whole = !__atomic_load_n(&g_look.busy, __ATOMIC_SEQ_CST) && !__atomic_load_n(&g_look.age, __ATOMIC_ACQUIRE);
        if (whole) look_walk();
        __atomic_store_n(&g_look.st, whole ? LOOK_DONE : LOOK_ASKED, __ATOMIC_RELEASE);
    }
    if (__atomic_load_n(&g_look.st, __ATOMIC_ACQUIRE) == LOOK_DONE) {
        const pm4_frame_t *f = &g_look.f;
        const uint32_t age = __atomic_load_n(&g_look.age, __ATOMIC_ACQUIRE);   // over 0: the end of the walk may have read the next frame but one
        const int full = !f->abort && !g_look.lost;   // half a frame, or one with a list gone, can say yes, not no
        sr_look(f, full && !age);
        vf_look(f, g_look.n, g_look.uvseq, full && !age);
        if (g_look_pair.now) {
            if (!age) look_pair_done(f->own_drawn ? f->own_drawn : f->own_cs, g_look.shown < f->nown ? 1u << g_look.shown : 0u);
        } else if (f->nown) {   // every look counts, a whole one of the scene as three, a menu or one that came too late as one: there is always an end
            const uint32_t me = g_look.shown < f->nown ? 1u << g_look.shown : 0u, left = g_own_looks, cost = age || f->draws < 64u ? 1u : 3u;
            const int read = !age && !(f->own_drawn & ~me) && ((f->own_drawn | f->own_cs) & me) && ((f->own_drawn ? f->own_seen : f->own_read) & ~me);
            uint32_t next = left > cost ? left - cost : 0u;
            if (left == GV_OWN_LOOKS) g_look.hits = g_look.more = 0u;   // a new set of buffers
            if (!age && (read || full)) g_look.hits = read ? g_look.hits + 1u : 0u;
            if (read && next < 6u && !g_look.more) { next = 6u; g_look.more = 1u; }   // seen near the end: some more, once
            if (g_look.hits >= 2u) __atomic_store_n(&g_own_read, 1u, __ATOMIC_RELEASE);
            __atomic_store_n(&g_own_looks, next, __ATOMIC_RELEASE);
            lg("LOOK own: the game's last picture is %s (%u draws, %u dispatches, %u tables, walk %u us%s%s)\n", read ? "read again" : "not read", f->draws, f->dispatches,
               f->tables_read, f->us, f->abort ? ", cut short" : "", age ? ", too late" : "");
        }
        if (full && age < 2u) main_target_note(f);   // for the sizes the next frame but one is as good
        else if (f->abort && !age && g_look.cut < 2u) g_look.cut++;
        if (++looks <= 40u)
            lg("LOOK %u: %u draws, %u targets, main %ux%u | %u lists (%u lost), %u dw, walk %u us, %u memory queries%s\n", looks, f->draws, f->nrt,
               g_main_w, g_main_h, g_look.n, g_look.lost, f->dwords, f->us, g_look.mc.n, f->abort ? ", cut short" : "");
        __atomic_store_n(&g_look.st, LOOK_IDLE, __ATOMIC_RELEASE);
    }
    const uint32_t left = g_nown && !g_own_read ? g_own_looks : 0u, own = !left ? 0u : g_look.hits ? 3000000u : 3000000u << (GV_OWN_LOOKS - left) / 3u;
    if (own && (!every || own < every)) every = own;
    if (__atomic_load_n(&g_look_pair.n, __ATOMIC_ACQUIRE) && (!every || every > g_look_pair.every)) every = g_look_pair.every;
    const uint32_t vf = vf_io(now), sr = sr_every();
    if (vf && (!every || vf < every)) every = vf;
    if (sr && (!every || sr < every)) every = sr;
    int idle = LOOK_IDLE;
    if (every && now - asked >= every && __atomic_compare_exchange_n(&g_look.st, &idle, LOOK_ASKED, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        asked = now;
        if ((g_look.own = own && now - asked_own >= own) != 0) asked_own = now;
    }
}
