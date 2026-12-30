// vout_ahead_ps4.h: vout_ahead.h on the console. Included by main.c behind vout_letgo's part, in front of the VideoOut flip hook.
//
// The hook of a list (ahead_list) runs sceVideoOutSubmitFlip_hook for the flip that will follow, on a stack of ours (own_stack.h). It is the same
// code with the same state as ever, on the same thread, only earlier; nothing of it exists twice. It stops
//   - behind the sending of our pass (ahead_wait), or where it would call VideoOut's flip (ahead_raw), whichever comes first,
// and the list goes to the driver. The game's own flip then takes it up again there (ahead_flip), with the buffer, mode and argument it really has.
// So no flip of ours or of the game goes out before the game has called for it. If its buffer is not the expected one the pass is dropped: the
// game's frame alone, and no more passes ahead in this start.
//
// Between the two halves nothing is held: not the submit section (the memory valve waits for that), no lock. So what was begun can simply be forgotten: if the
// flip that comes is not the one it was begun for (another handle, other buffers, SubmitAndFlip, a second later), the second half never runs, the few things
// the first one has changed are put back (ahead_undo), and the game's flip has a hook of its own. Only the thread that began it ever runs on that stack; a flip of another
// one goes to VideoOut as it is.
//
// Switched off (main.c, plugin_load) g_va.on is 0 and nothing here does anything.
#pragma once

int32_t sceVideoOutSubmitFlip_hook(int32_t handle, int32_t index, uint32_t mode, int64_t arg);

static struct {
    uint8_t *stack;                         // top of the stack for the first half, NULL: none yet; and why there is none
    int no_stack, slot;                     // slot: which of own_stack.h's
    uintptr_t sp_hook, sp_game;             // where each side waits
    volatile int pending;                   // 1: the first half runs, 2: it waits for the flip
    volatile int owner, strange;            // its thread; another one has flipped meanwhile
    int dropped;                            // what it has sent is for another buffer
    int passed;                             // our pass was sent in the first half
    struct { void *work; int mbase, ngame; uint64_t buf, mid; uint32_t dfmt, sfmt; } at;   // what it was made with
    struct { uint32_t prev, prev2, ring; uint64_t last, enter; } was;   // as the first half found it
    struct { int32_t handle, index; uint32_t mode; int64_t arg; } f, last;   // the flip under way; the last one of the game
    int64_t step;                           // what the game adds to the argument each time
    int32_t rc;
    uint32_t pauses, in_time;               // rows of late passes in front of the list, and pairs in time since
    uint32_t was_pauses;                    // of vout_letgo.h, before passes went ahead
    int proof;                              // a row of late passes the GPU had not begun: they lay behind something that did not end
    const char *why;                        // the last reason not to send one ahead
    uint32_t kinds[VA_KINDS];               // since the last line
    uint32_t sent, shown, late, empty, drops;
    uint32_t all_shown, all_late, cancels;
    uint64_t front_us, wait_us, said_at;
    uint32_t front_most, wait_most;
    uint64_t gap_us; uint32_t gap_n;
} g_ah;

static inline int ahead_here(void)          // is this the first half's stack?
{
    return g_ah.stack && (uintptr_t)g_ah.stack - (uintptr_t)__builtin_frame_address(0) < OS_SLOT;
}
static void VA_ABI ahead_run(void)
{
    for (;;) {
        g_ah.rc = sceVideoOutSubmitFlip_hook(g_ah.f.handle, g_ah.f.index, g_ah.f.mode, g_ah.f.arg);
        g_ah.pending = 0;
        va_switch(&g_ah.sp_hook, g_ah.sp_game);
    }
}
static void ahead_go_there(void)            // to the hook's stack and back
{
    os_caller(g_ah.slot, (uintptr_t)__builtin_frame_address(0));
    va_switch(&g_ah.sp_game, g_ah.sp_hook);
    os_caller(g_ah.slot, 0);
    g_ahead_front = 0;
    if (g_ah.pending) g_ah.pending = 2;
    else { g_ahead_ended = 0; g_ahead_gap = 0ull; }
}
// The first half is through: back to the game until its flip comes. The scanner's frame ends here, in front of the next list, as in every other game.
static __attribute__((noinline)) void ahead_leave(void)
{
    gv_frame_end();
    g_ahead_ended = 1;
    const uint64_t t0 = sceKernelGetProcessTimeCounter(), us = sceKernelGetProcessTime(), in = g_hook_enter_t;
    g_hook_enter_t = 0;
    va_switch(&g_ah.sp_hook, g_ah.sp_game);
    g_hook_enter_t = in;
    g_ahead_gap = sceKernelGetProcessTime() - us;
    __atomic_fetch_add(&g_raw_acc_t, sceKernelGetProcessTimeCounter() - t0, __ATOMIC_RELAXED);   // the time in between is not ours
}
static void ahead_unshown(void)             // nobody will see our pass, or it was made of another picture: the next one begins anew, and this one proves nothing
{
    canvas_invalidate();
    if (g_ah.passed) canvas_unshown();
}
static void ahead_is(int32_t index)         // the buffer that is really shown now, not the expected one
{
    g_prev_idx = (uint32_t)index;
    if (g_flip_ring_cnt) g_flip_ring_hist[(g_flip_ring_cnt - 1u) & 7u] = (uint32_t)index;
}
// Behind the sending of our pass, inside the submit section. 1: none of ours may be shown, only the buffer of the game's flip.
static int ahead_wait(int32_t *index, uint32_t *mode, int64_t *arg)
{
    if (!g_ahead_front || !ahead_here()) return 0;
    g_ah.passed = 1;
    fg_submit_leave();                      // the flip may never come, and the memory valve waits for this
    ahead_leave();
    __atomic_add_fetch(&g_fg_submitting, 1, __ATOMIC_SEQ_CST);   // as flip_place: up before the look at the gate
    *index = g_ah.f.index; *mode = g_ah.f.mode; *arg = g_ah.f.arg;
    if (!g_ah.dropped && spare_enter() && !__atomic_load_n(&g_mem_hibernating, __ATOMIC_SEQ_CST)) return 0;
    ahead_is(*index);
    ahead_unshown();
    return 1;
}
// In front of VideoOut's flip, when nothing of ours was sent.
static void ahead_raw(int32_t *index, uint32_t *mode, int64_t *arg)
{
    if (!ahead_here()) return;
    ahead_leave();
    *index = g_ah.f.index; *mode = g_ah.f.mode; *arg = g_ah.f.arg;
    if (g_ah.dropped) { ahead_is(*index); ahead_unshown(); }
}
static void ahead_rest(void)                // no passes ahead for now: what they need goes back
{
    cv_gov_step_ahead = 0;
    gv_look_pair(NULL, 0u, 0u);
    if (g_ah.stack && !g_ah.pending) { os_give(g_ah.slot); g_ah.stack = NULL; }
}
// No flip will come for what was begun. By the thread that began it; another one leaves word.
static void ahead_undo(void)
{
    if (!g_ah.pending || ahead_here()) return;
    if (scePthreadGetthreadid() != g_ah.owner) { g_ah.strange = 1; return; }
    if (g_ah.pending != 2) return;
    g_ah.sp_hook = va_begin(g_ah.stack, ahead_run);
    g_ah.pending = g_ah.strange = g_ahead_ended = 0;
    g_prev_idx = g_ah.was.prev; g_prev2_idx = g_ah.was.prev2; g_flip_ring_cnt = g_ah.was.ring;
    g_last = g_ah.was.last; g_vo_last_submit_enter_t = g_ah.was.enter;   // the hook of the flip measures the whole frame. g_vo_submit_flips stays: the pass on the GPU has that number and place
    ahead_unshown();
    g_ah.cancels++;
    if (g_va.st == VA_ENDED) ahead_rest();
}
// The game flips with SubmitAndFlip now, maybe for good (films and menus by VideoOut, the play this way). VideoOut again: from the shadow on
static void ahead_gnm(void)
{
    if (!g_va.on || g_va.st == VA_ENDED || (g_va.st == VA_SHADOW && !g_ah.stack && !g_va.last)) return;
    ahead_undo();
    g_va.st = VA_SHADOW;
    g_va.row = g_va.lists = 0u; g_va.last = g_va.before = 0; g_va.guess = -1;
    ahead_rest();
}

// vout_letgo.h pauses. Had the GPU begun the last pass by then? slot: its place
static void ahead_paused(uint32_t slot)
{
    if (g_va.on && !g_vl.slow && !ahead_begun(slot)) g_ah.proof = 1;
    if (g_va.on && g_va.st == VA_GO) { g_ah.pauses++; g_ah.in_time = 0u; }
}
static void ahead_end(const char *why)
{
    if (g_va.st == VA_GO || g_ah.pauses) g_vl.pauses = g_ah.was_pauses > g_vl.pauses ? g_ah.was_pauses : g_vl.pauses;   // vout_letgo.h goes on where it was
    g_va.st = VA_ENDED;
    ahead_rest();
    lg("VOUT AHEAD: given up for this start: %s. %u pairs were shown, %u came too late; pauses as without the file from here on\n", why, g_ah.all_shown, g_ah.all_late);
}
static uint8_t *ahead_stack(void)
{
    if (!g_ah.stack && !g_ah.no_stack) {
        if ((g_ah.stack = os_keep(&g_ah.slot)) != NULL) g_ah.sp_hook = va_begin(g_ah.stack, ahead_run);
        else g_ah.no_stack = 1;
    }
    return g_ah.stack;
}
// Goes the pass of the flip that comes now ahead? NULL: yes
static const char *ahead_why_not(uint64_t now)
{
    if (g_va.st == VA_ENDED) return "given up";
    const char *why = ahead_not(now);
    if (why) return why;
    const uint32_t looks = gv_look_pair_got();
    if (g_va.st == VA_GO && (looks & 0xFFu) >= 2u) {   // seen from here the list before is the last one: it has to draw what our pass is made of
        ahead_end("the list in front of our pass draws another picture");
        return "given up";
    }
    if (g_va.st == VA_SHADOW) {
        if (looks >> 8 & 0xFFu) return "the list in front of the flip draws the picture this flip shows";
        if ((looks & 0xFFu) < 3u) return "fewer than three looks that saw the list draw another picture";
        if (!g_ah.proof) return "no row of passes that were late and not begun";
        if (vl_ended(&g_vl) || g_vl.slow) return "the driver holds our lists back";
        if (g_va.row < va_need(&g_va)) return "not enough right ones in a row";
        if (g_va.only_look) return "the file says shadow only";
        if (!ahead_stack()) return "no memory for its stack";
        g_va.st = VA_GO;
        cv_gov_step_ahead = 1;                 // with two buffers a missed refresh costs the game a whole one: the governor may go all the way down
        lg("VOUT AHEAD: GO: %u right in a row, the list draws another buffer than the flip shows (%u looks). Passes go in front of the game's list from now on\n", g_va.row, looks & 0xFFu);
        if (g_vl.pauses > g_ah.was_pauses) g_ah.was_pauses = g_vl.pauses;
        vl_forget(&g_vl);
        vl_hold(0);
    }
    return vl_paused(&g_vl) && (vl_ended(&g_vl) || now < g_vl.until) ? "a pause of vout_letgo.h" : NULL;
}
// The game sends a list, and the driver has not seen it.
static void ahead_list(void)
{
    if (!g_va.on || ahead_here()) return;
    const uint64_t now = sceKernelGetProcessTime();
    const int tid = scePthreadGetthreadid();
    if (g_ah.strange && tid == g_ah.owner) ahead_undo();
    if (!va_list_in(&g_va, now, tid, g_ngame) || g_ah.pending) return;
    if ((g_ah.why = ahead_why_not(now)) != NULL) return;
    g_ah.f = g_ah.last;
    g_ah.f.index = g_va.guess;
    g_ah.f.arg += g_ah.step;
    g_ah.dropped = g_ah.passed = 0;
    g_ah.owner = tid;
    g_ah.was.prev = g_prev_idx; g_ah.was.prev2 = g_prev2_idx; g_ah.was.ring = g_flip_ring_cnt; g_ah.was.last = g_last; g_ah.was.enter = g_vo_last_submit_enter_t;
    g_ah.at.work = g_work; g_ah.at.mbase = g_mbase; g_ah.at.ngame = g_ngame; g_ah.at.buf = g_buf[g_ah.f.index]; g_ah.at.mid = g_buf[g_mbase]; g_ah.at.dfmt = g_t_dfmt; g_ah.at.sfmt = g_cv_scanout_fmt;
    g_ah.pending = g_ahead_front = 1;
    ahead_go_there();
    const uint32_t us = (uint32_t)(sceKernelGetProcessTime() - now);
    g_ah.sent++;
    g_ah.front_us += us;
    if (us > g_ah.front_most) g_ah.front_most = us;
}
static void ahead_say(uint64_t now)
{
    if (now - g_ah.said_at < 10000000ull) return;
    const int first = !g_ah.said_at;
    g_ah.said_at = now;
    if (first) return;
    const uint32_t looks = gv_look_pair_got(), *k = g_ah.kinds, n = g_ah.sent ? g_ah.sent : 1u;
    lgd("VOUT AHEAD: %s | list and flip on %s (list %d, flip %d) | said before the flip: %u right, %u another buffer, %u far behind its list, %u without a list, %u more lists, %u two threads, %u nothing said | "
        "list %.2f ms before its flip | looks: the list draws %u another buffer, %u the shown one%s, %u unclear%s%s\n",
        g_va.st == VA_GO ? "ON" : g_va.st == VA_ENDED ? "given up" : "shadow", k[VA_THREADS] ? "TWO threads" : "one thread", k[VA_THREADS] && g_va.other_tid ? g_va.other_tid : g_va.list_tid, g_va.flip_tid,
        k[VA_RIGHT], k[VA_WRONG], k[VA_FAR], k[VA_NO_LIST], k[VA_MORE_LISTS], k[VA_THREADS], k[VA_NO_GUESS], (double)g_ah.gap_us / 1000.0 / (g_ah.gap_n ? g_ah.gap_n : 1u),
        looks & 0xFFu, looks >> 8 & 0xFFu, g_va.st == VA_GO ? " (as it should: it is the list before now)" : "", looks >> 16 & 0xFFu, g_ah.why ? " | not ahead: " : "", g_ah.why ? g_ah.why : "");
    if (g_ah.sent)
        lgd("VOUT AHEAD: %u flips begun at the list: %u pairs shown, %u too late, %u without a pair, %u dropped, %u never flipped in all | the list held for %.1f ms (most %.1f), the flip for %.1f ms (most %.1f)\n", g_ah.sent, g_ah.shown,
            g_ah.late, g_ah.empty, g_ah.drops, g_ah.cancels, (double)g_ah.front_us / 1000.0 / n, g_ah.front_most / 1000.0, (double)g_ah.wait_us / 1000.0 / n, g_ah.wait_most / 1000.0);
    memset(g_ah.kinds, 0, sizeof(g_ah.kinds));
    g_ah.sent = g_ah.shown = g_ah.late = g_ah.empty = g_ah.drops = g_ah.front_most = g_ah.wait_most = g_ah.gap_n = 0u;
    g_ah.front_us = g_ah.wait_us = g_ah.gap_us = 0ull;
}
// What the lists draw, every second in the shadow, every five while passes go ahead
static void ahead_look(uint64_t now)
{
    if (g_va.st == VA_ENDED) return;        // ahead_rest
    // in a pause of vout_letgo.h the hook runs at the flip again, and a look would see the next list
    gv_look_pair(g_ngame == 2 && !ahead_not(now) && !(g_va.st == VA_GO && vl_paused(&g_vl)) ? g_buf : NULL, 2u, g_va.st == VA_GO ? 5000000u : 1000000u);
}
// The game's own flip. 1: its first half had run at the list, and now the rest has; rc is VideoOut's answer. 0: the hook goes on as ever.
static int ahead_flip(int32_t handle, int32_t index, uint32_t mode, int64_t arg, int32_t *rc)
{
    if (!g_va.on || ahead_here()) return 0;
    const uint64_t now = sceKernelGetProcessTime();
    if (g_ah.pending) {
        if (scePthreadGetthreadid() != g_ah.owner) {   // the hook is under way on the other thread: not a second time beside it
            g_ah.strange = 1;
            *rc = vo_submit_flip_raw(handle, index, mode, arg);
            return 1;
        }
        if (g_ah.strange) ahead_end("another thread flips as well");
        const int same = g_ah.at.work == (void *)g_work && g_ah.at.mbase == g_mbase && g_ah.at.ngame == g_ngame && g_ah.at.buf == g_buf[g_ah.f.index] && g_ah.at.mid == g_buf[g_mbase] &&
                         g_ah.at.dfmt == g_t_dfmt && g_ah.at.sfmt == g_cv_scanout_fmt && mbufs_ready((uint32_t)handle);
        if (g_ah.strange || !same || handle != g_ah.f.handle || now - g_va.list_at > 1000000ull) ahead_undo();   // the flip has a hook of its own, below
    }
    if (g_va.st == VA_ENDED && !g_ah.pending) {
        ahead_say(now);
        return 0;
    }
    const int was_go = g_va.st == VA_GO;
    const uint64_t list_at = g_va.lists ? g_va.list_at : 0ull;
    const int kind = va_flip_in(&g_va, now, scePthreadGetthreadid(), index);
    int show = va_judge(&g_va, kind, g_ah.pending);
    if (list_at) { g_ah.gap_us += now - list_at; g_ah.gap_n++; }
    g_ah.kinds[kind]++;
    if (!g_ah.pending) {
        if (was_go && g_va.st != VA_GO) lg("VOUT AHEAD: back to shadow, a flip %s (nothing had been sent)\n", va_kind(kind));
        g_ah.step = arg - g_ah.last.arg;
        g_ah.last.handle = handle; g_ah.last.index = index; g_ah.last.mode = mode; g_ah.last.arg = arg;
        ahead_look(now);
        ahead_say(now);
        return 0;
    }
    g_ah.step = arg - g_ah.last.arg;
    g_ah.f.handle = handle; g_ah.f.index = index; g_ah.f.mode = mode; g_ah.f.arg = arg;
    g_ah.last = g_ah.f;
    g_ah.dropped = !show;
    const uint32_t sent = g_vl_log.sent, late = g_vl_log.late;
    ahead_go_there();
    *rc = g_ah.rc;
    const uint32_t us = (uint32_t)(sceKernelGetProcessTime() - now);
    g_ah.wait_us += us;
    if (us > g_ah.wait_most) g_ah.wait_most = us;
    if (!show) {
        g_ah.drops++;
        if (g_va.st == VA_ENDED) ahead_end(va_kind(kind));
        else lg("VOUT AHEAD: a pass dropped, the flip came %s: shadow again until %u are right in a row\n", va_kind(kind), va_need(&g_va));
    } else if (g_vl_log.sent == sent) g_ah.empty++;
    else if (g_vl_log.late != late) { g_ah.late++; g_ah.all_late++; }
    else { g_ah.shown++; g_ah.all_shown++; if (++g_ah.in_time >= 300u) g_ah.pauses = 0u; }
    if (g_va.st == VA_GO && g_ah.pauses >= 3u) ahead_end("in front of the list they were late as well, three rows of them");
    ahead_look(now);
    ahead_say(now);
    return 1;
}
