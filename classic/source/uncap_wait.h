// UNCAP "vblank" and "sleep" (DEV BUILDS ONLY): the levers for a game that waits for its frame time itself. Included by
// uncap.h, called from the hooks of waitmap.h, so they need both flags: LOG_DIR/waitmap (an empty file) and LOG_DIR/uncap
// with the word. Both learn first: only a wait that comes back in the same way frame after frame is touched.
#pragma once
#define UC_LEARN 60u   // real frames
// VBLANK, a game that counts refreshes. Between two of its flips the game makes the same number N >= 2 of waits for a refresh, frame after frame. After
// UC_LEARN such frames the second to the Nth are let through at once. The first is a real wait and takes one real
// event, so the game never runs faster than the display. A game that counts by something else than its own waits (the
// counter in the event, sceVideoOutGetVblankStatus) asks again after the Nth: then the lever lets go, for good the third time.
// Only the thread that flips; it alone touches this state.
typedef struct { uint64_t obj; uint32_t frame, seen, n, same, strikes; } UcVbl;
static void uc_vbl_roll(UcVbl *s, uint64_t obj, uint32_t frame)   // a wait in another frame, or on another object
{
    if (obj == s->obj && frame == s->frame) return;
    int next = obj == s->obj && frame == s->frame + 1u;
    s->same = next && s->seen == s->n ? s->same + 1u : 0u;
    s->n = next ? s->seen : 0u;
    s->obj = obj; s->frame = frame; s->seen = 0;
}
static int uc_vbl_sure(const UcVbl *s) { return s->strikes < 3u && s->same >= UC_LEARN && s->n >= 2u && s->n <= 8u; }
static int uc_vbl_pass(UcVbl *s, uint64_t obj, uint32_t frame)   // before the call: 1 = not the first wait of the frame, let it through
{
    if (obj != s->obj || frame != s->frame || !uc_vbl_sure(s) || s->seen >= s->n) return 0;
    s->seen++;
    return 1;
}
static void uc_vbl_real(UcVbl *s, uint64_t obj, uint32_t frame)   // after a real wait that brought a refresh
{
    uc_vbl_roll(s, obj, frame);
    if (uc_vbl_sure(s) && s->seen >= s->n) { s->strikes++; s->same = 0; }
    s->seen++;
}
// SLEEP, a game with a limiter by the clock: once a frame it sleeps for the rest of its 33.3 ms. A sleep of UC_SLP_MIN or
// more that the same place of the main or the flip thread has made in UC_LEARN frames in a row is cut to UC_SLP_CUT (not
// to nothing: other threads may live from that moment). A game that goes by the time that has passed starts its next
// frame at once. One that adds 33.3 ms to a deadline every frame runs ahead of it and asks for longer and longer sleeps:
// those are cut too, the log line shows them (last ask), and after the first cut that thread never sleeps longer than it
// did before; else the game would stand still for all the time it has saved up.
#define UC_SLP_MIN 2000u
#define UC_SLP_CUT 100u
typedef struct { uintptr_t ra; uint32_t frame, same, longest, ask, cuts; } UcSlp;   // one thread's; it alone writes it
static uint32_t uc_slp(UcSlp *s, uintptr_t ra, uint32_t us, uint32_t frame, int on)   // the time to sleep instead of us
{
    if (us < UC_SLP_MIN || (!on && !s->cuts)) return us;
    int alive = frame - s->frame <= 2u;   // the main thread sees the flip thread's count, now and then two at once
    if (ra == s->ra) {
        if (!alive && s->same < UC_LEARN) s->same = 0;
        else if (frame != s->frame) s->same++;
        s->frame = frame;
    } else if (!s->ra || !alive) { s->ra = ra; s->same = 0; s->frame = frame; }   // else: another place while the first is in use
    if (ra == s->ra && s->same >= UC_LEARN) {
        s->ask = us;
        if (on) { s->cuts++; return UC_SLP_CUT; }
    }
    if (s->cuts) return us > s->longest ? s->longest : us;
    if (us > s->longest) s->longest = us;
    return us;
}

static volatile int g_uc_vbl_on, g_uc_slp_on;   // uncap.h: the flag, read again every second
static UcSlp g_uc_slp[2];               // the flip thread's, the main thread's when that is another one
static int g_uc_main;                   // the main thread: uc_boot runs on it
static UcVbl g_uc_vbl;                  // the flip thread's
static OrbisKernelEvent g_uc_vbl_ev;    // the event of its last real wait
static uint32_t g_uc_vbl_frame;
static volatile int g_uc_vbl_tid;
static volatile uint32_t g_uc_vbl_let;  // waits let through
static void uc_vbl_flip(void)   // the game's thread, at the flip of a real frame (wm_flip)
{
    __atomic_add_fetch(&g_uc_vbl_frame, 1u, __ATOMIC_RELAXED);
    __atomic_store_n(&g_uc_vbl_tid, scePthreadGetthreadid(), __ATOMIC_RELAXED);
}
static int uc_vbl_mine(void) { return g_uc_vbl_on && scePthreadGetthreadid() == __atomic_load_n(&g_uc_vbl_tid, __ATOMIC_RELAXED); }
// waitmap.h, a call of the game: before it, 1 = answered here (ev, out: sceKernelWaitEqueue only); and after a real one.
// obj = the queue or the display handle waited on.
static int uc_vbl_skip(uint64_t obj, OrbisKernelEvent *ev, int32_t *out)
{
    if (!uc_vbl_mine() || !uc_vbl_pass(&g_uc_vbl, obj, g_uc_vbl_frame)) return 0;
    if (ev) *ev = g_uc_vbl_ev;
    if (out) *out = 1;
    __atomic_add_fetch(&g_uc_vbl_let, 1u, __ATOMIC_RELAXED);
    return 1;
}
static void uc_vbl_note(uint64_t obj, const OrbisKernelEvent *ev)
{
    if (!uc_vbl_mine()) return;
    if (ev) g_uc_vbl_ev = *ev;
    uc_vbl_real(&g_uc_vbl, obj, g_uc_vbl_frame);
}
static uint32_t uc_sleep_us(const void *ra, uint32_t us)   // waitmap.h, a sleep of the game: how long it may be
{
    int me = scePthreadGetthreadid(), flip = __atomic_load_n(&g_uc_vbl_tid, __ATOMIC_RELAXED);
    if (!flip || (me != flip && me != g_uc_main)) return us;
    return uc_slp(&g_uc_slp[me != flip], (uintptr_t)ra, us, __atomic_load_n(&g_uc_vbl_frame, __ATOMIC_RELAXED), g_uc_slp_on);
}
static void uc_wait_say(uint64_t now)   // io thread
{
    static uint64_t next;
    static uint32_t told[2];
    if ((!g_uc_vbl_on && !g_uc_slp_on) || now < next) return;
    next = now + 5000000ull;
    for (int i = 0; g_uc_slp_on && i < 2; i++) {
        const UcSlp *s = &g_uc_slp[i];
        uint32_t c = s->cuts;
        if (s->ra) lg("UNCAP: sleep: %s thread: one place for %u frames, longest %.1f ms | cut %u in 5 s, last ask %.1f ms\n", i ? "main" : "flip",
                      s->same, (double)s->longest / 1000.0, c - told[i], (double)s->ask / 1000.0);
        told[i] = c;
    }
    if (g_uc_vbl_on) lg("UNCAP: vblank: %u waits a frame, the same for %u frames, %u let through in 5 s, let go %u times%s\n", g_uc_vbl.n, g_uc_vbl.same,
       __atomic_exchange_n(&g_uc_vbl_let, 0u, __ATOMIC_RELAXED), g_uc_vbl.strikes, g_uc_vbl.strikes >= 3u ? ": off, the game counts in another way" : "");
}
