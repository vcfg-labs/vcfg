// Resync decision of pace_vblank_ex (no console API); compiled into main.c and, unchanged, into the host tests.
#pragma once
#include <stdint.h>

// The shown-frame counter is ahead of the pacer's target (excess = counter - (frames - step), off = current offset).
// With present copy (step 2) the first pair and the first pairs after a stall that drained the flip queue see the
// counter ahead because every earlier real frame is already on screen. That is a gap, not a drift. Adopting it made
// the extra +1 permanent (the game was released one real frame late for good: 20 fps instead of 30).
// Neither the size (it comes on top of a drift absorbed before) nor the pending-flip count (when FG starts or is
// switched back on, the game's own flips are still queued) tells them apart. Only repetition does: a drift is there
// again on every call.
// Returns 0 = skip it (the game returns without waiting, the offset stays), 1 = adopt the new offset.
#define PACE_GAP_MAX 3u
static inline int pace_resync_adopt(int64_t step, uint32_t *gap_run)
{
    if (step == 2 && *gap_run < PACE_GAP_MAX) {
        (*gap_run)++;
        return 0;
    }
    *gap_run = 0;
    return 1;
}

// Slow frames in a row (a level appears) repeat like a drift, and their +1 is adopted. The screen tells: a wait that is
// right ends when the frame before the previous one comes up. The previous one there already, wait after wait = one real
// frame too late (CUSA16579 on a PS4 Pro: 20 fps for minutes, 27 ms of every frame in the pacer).
// With two slots the frame two before it has the same buffer: then two pairs more are queued.
// Returns 1 = take one off the offset.
#define PACE_OVER_RUN     3u
#define PACE_OVER_PENDING 2u    // at most the pair just handed over is still queued
static inline int pace_offset_too_high(int64_t off, int waited, int prev_on_screen, uint32_t *over_run)
{
    if (off <= 0 || !waited || !prev_on_screen) { *over_run = 0; return 0; }
    if (++*over_run < PACE_OVER_RUN) return 0;
    *over_run = 0;
    return 1;
}

// The opposite error at a 60 Hz output: the offset is below zero, so the game is released one real frame early and one
// more real frame waits in the flip queue (PS4 Pro, CUSA03173: 61 ms from the flip call to the screen instead of 32).
// One hitch was enough (a 41 ms frame and a late one after it): the short hold of the pre-submit path ran out just
// before the refresh and its shortfall became the offset, with nothing to take it back. When the queue still holds one
// full pair at every call for a while, the game keeps up and can give that frame back. More than one pair at every call
// is a game that fills the queue by itself (three buffers, faster than its pairs): there a rise costs a generated frame.
// More than one pair now and then is only a call a little before the refresh (PS4 Pro, CUSA11560: 1 to 6 of 60 calls,
// and the offset stayed for minutes): it takes back a few calls of the wait, not all of it.
// A game that cannot hold the normal offset falls below zero again soon: each relapse doubles the wait before the next
// try, and an offset that holds as long as the last wait forgets the relapses.
// Returns 1 = raise the offset by one.
#define PACE_DEEP_RUN     60u     // calls, one per real frame: 2 s at 30 fps
#define PACE_DEEP_RUN_MAX 1920u   // 64 s
#define PACE_DEEP_OVER    4u      // more than one pair at every fifth call or oftener: no rise
typedef struct { uint32_t run, need, held; } PaceDeep;
static inline int pace_offset_too_low(int64_t off, uint32_t pending, PaceDeep *d)
{
    if (d->need < PACE_DEEP_RUN) d->need = PACE_DEEP_RUN;
    if (off >= 0) {
        d->run = 0;
        if (d->held < d->need && ++d->held == d->need) d->need = PACE_DEEP_RUN;
        return 0;
    }
    d->held = 0;
    if (pending < 2u) { d->run = 0; return 0; }
    if (pending > 2u) { d->run -= d->run < PACE_DEEP_OVER ? d->run : PACE_DEEP_OVER; return 0; }
    if (++d->run < d->need) return 0;
    d->run = 0;
    if (d->need < PACE_DEEP_RUN_MAX) d->need *= 2u;
    return 1;
}

// With present copy (2-buffer games) the game is released early, so that its CPU work overlaps the GPU of the frame before: 26 + 26 ms need that. The
// timer pacer (pace_pair_ex) keeps up to 4 flips queued at the release for it. A game that needs less has pictures waiting in the
// queue: CUSA08519 at 60 Hz, 78 to 83 ms from the hand-over to the screen. Measured, not listed: work = release -> hand-over -> the GPU is done with
// the pair (its label, seen in the wait, or at the next hand-over when the wait was over before), against the refresh the pair is due on, known at the release: the
// flips queued then, and the time to the next refresh. One step fewer in the queue moves that refresh one closer.
// A step is taken when every pair of PACE_SPARE_RUN would still have been done half a refresh before it. A pair done less than an eighth before it,
// or late, whether the game was held after it or not (after a long frame it is not): one step back, and twice as long until the next try. Three pairs
// in a row that were not held (a slow scene): all back, the same. Forgotten after PACE_SPARE_RUN_MAX pairs without one. So a game with a long frame
// now and then keeps its queue (review of 2026-12-25: 150 made-up cases of 10 minutes, late pairs 1606 with the rule as it was, 0 without).
// The state lives here: a caller that gives no label (every other pacing, the host models) changes nothing.
#ifndef PACE_SPARE_RUN
#define PACE_SPARE_RUN     900u    // pairs, 30 s at 30 fps: 7 late pairs in those cases, 77 with 10 s, 215 with 3 s; steady games keep the gain, 81 -> 58 ms
#endif
#ifndef PACE_SPARE_RUN_MAX
#define PACE_SPARE_RUN_MAX 7200u   // 4 min
#endif
typedef struct {
    volatile uint32_t *lbl;        // the label of the pair, 0: none given
    uint64_t t_us;                 // when it was handed over
    uint32_t seq, cpu_us;          // the label's value when the GPU is done; release -> hand-over
    uint32_t done_us, due_us;      // hand-over -> done, 0: not seen yet; release -> its refresh
} SparePair;
typedef struct {
    SparePair cur, old;            // the pair handed over last, and the one before it: judged after the wait
    uint64_t enter_us;             // the hook of the pair that comes now began, and release -> then
    uint32_t next_cpu, next_due;   // next_due: release -> the refresh the pair that comes next is due on
    uint32_t on;                   // steps taken out of the queue
    uint32_t run, need, free_run, fails, run_back;   // run_back: the pair before this one gave a step back
    uint32_t drained_us;           // what the queue was drained for the steps: no more than that is given back
    uint32_t work;                 // the last pair judged
    int32_t slack, slack_min;      // time it was done before its refresh, the least of the window
    uint32_t n;                    // pairs of the window (log)
} PaceSpare;
static PaceSpare g_spare;
static int g_pace_spare = 0;       // on, unless LOG_DIR/pace_spare_<TITLE> says 0 (main.c cc_read_cuts); 0: nothing of this runs
static inline void spare_pair_look(SparePair *p, uint64_t now_us)
{
    if (p->lbl && !p->done_us && *p->lbl == p->seq) p->done_us = now_us <= p->t_us ? 1u : (uint32_t)(now_us - p->t_us);
}
static inline int pace_spare_look(PaceSpare *s, uint64_t now_us)   // in the wait: are the pairs done? 1 = not all
{
    spare_pair_look(&s->old, now_us); spare_pair_look(&s->cur, now_us);
    return (s->old.lbl && !s->old.done_us) || (s->cur.lbl && !s->cur.done_us);
}
static inline void pace_spare_enter(PaceSpare *s, uint64_t now_us, uint32_t cpu_us)   // the game's next hand-over begins
{
    pace_spare_look(s, now_us);
    s->old = s->cur; s->cur.lbl = 0;
    s->next_cpu = cpu_us; s->enter_us = now_us;
}
static inline void pace_spare_pair(PaceSpare *s, volatile uint32_t *lbl, uint32_t seq, uint64_t now_us)   // this one has just been handed over
{
    // the hook may have waited for the GPU before it (sceVideoOutSubmitFlip): that time counts as well
    const uint32_t in_hook = now_us > s->enter_us ? (uint32_t)(now_us - s->enter_us) : 0u;
    s->cur = (SparePair){ lbl, now_us, seq, s->next_cpu + in_hook, 0u, s->next_due };
}
static inline void spare_fail(PaceSpare *s)   // once for a scene, not for every step it gives back
{
    if (s->run_back) return;
    if (s->need < PACE_SPARE_RUN_MAX) s->need *= 2u;
    s->fails++; s->run_back = 1u;
}
// After the wait, about the pair before. max: steps this pacing can take, 0: none. waited: the game was held. Returns 1 when `on` has changed.
static inline int pace_spare_step(PaceSpare *s, uint32_t max, int waited, uint32_t vb_us, uint64_t now_us)
{
    uint32_t was = s->on;
    int32_t vb = (int32_t)vb_us;
    if (s->need < PACE_SPARE_RUN) s->need = PACE_SPARE_RUN;
    if (s->on > max) { s->on = max; s->run = 0u; }
    if (!max || !s->old.lbl) { s->free_run = 0u; return s->on != was; }
    const int done = s->old.done_us != 0u;   // if not even now: it is done this late or later
    s->work = s->old.cpu_us + (done ? s->old.done_us : (uint32_t)(now_us - s->old.t_us));
    s->slack = (int32_t)s->old.due_us - (int32_t)s->work;
    s->old.lbl = 0;
    if (!s->n++ || s->slack < s->slack_min) s->slack_min = s->slack;
    s->free_run = waited ? 0u : s->free_run + 1u;
    if (s->on && s->slack < vb / 8) {
        spare_fail(s);
        s->on--; s->run = 0u;
        return 1;
    }
    if (s->on && s->free_run >= 3u) { spare_fail(s); s->on = s->run = s->free_run = 0u; return 1; }
    s->run_back = 0u;
    if (s->on < max) {
        if (!waited || !done || s->slack < vb + vb / 2) s->run = 0u;
        else if (++s->run >= s->need) { s->on++; s->run = 0u; }
    }
    else if (s->run < PACE_SPARE_RUN_MAX && ++s->run == PACE_SPARE_RUN_MAX) s->need = PACE_SPARE_RUN;
    return s->on != was;
}
// SUBMIT FIRST. A game that is faster than its pairs is held at 60 Hz until the last real frame is on the screen, and its next frame lies in the hook
// for so long, BEFORE the submit: the GPU has one of the pair's two refreshes for the game's work and the canvas. Players' logs (2026-12-28, 1588
// windows of 2 s with held games): 91 % at 30 fps with under 12 ms of that work, 74 % with 12 to 16, 6 % with 18 to 33, and 77 % of these at exactly 20.
// Behind the submit, and let go when the generated frame before is on the screen, the GPU has both refreshes: at 30 up to 33 ms (cadence rig).
// That costs a game with little work up to a refresh of latency, so the hold stays before the submit as long as it fits: until two pairs of
// PACE_FIRST_RUN, a second, either
//   were a refresh late although the game had its frame ready in time (our hold was all that was missing), or
//   had their canvas still on the GPU a quarter of a refresh before the refresh they are due on (12.5 ms behind the submit: where the logs begin to be late).
// One alone is a single long frame. From then on the submit comes first, to the end of the start: no going to and fro.
#define PACE_FIRST_RUN   32u      // pairs, as many as OwnPace looks at
#define PACE_HELD_US     1000u    // under it the game was not held
#define PACE_FIRST_GAP   100000u  // us: a stall, nothing is read from it
typedef struct {
    volatile uint32_t *lbl;       // the label of the pair handed over last until it was seen, 0: none
    uint32_t seq, held;           // the label's value when the GPU is done; how long that pair was held before its submit
    uint64_t sub_us, rel_us;      // its submit; the end of the last hold
    uint32_t work_us, last_us;    // submit -> done, no later than this; 0: not seen yet. last_us: of the pair before
    uint32_t tight;               // still on the GPU at the limit
    uint32_t calm, frame;         // pairs since the last one of the two kinds above; the frame the last hold was for
    int first;
    int ask;                      // the governor: the pairs lose more than the canvas can cost, and the game is held
} PaceFirst;
static PaceFirst g_pace_first;
static inline void pace_first_look(PaceFirst *p, uint64_t now_us, uint32_t vb_us)   // on the way into the hook, and in the wait
{
    if (!p->lbl) return;
    const uint32_t us = now_us > p->sub_us ? (uint32_t)(now_us - p->sub_us) : 1u;
    if (*p->lbl == p->seq) { p->work_us = us; p->lbl = 0; }
    else if (us >= vb_us - vb_us / 4u) p->tight = 1u;
}
static inline void pace_first_sent(PaceFirst *p, volatile uint32_t *lbl, uint32_t seq, uint64_t now_us, uint32_t held_us)   // a pair has just been handed over
{
    p->last_us = p->lbl ? (uint32_t)(now_us - p->sub_us) : p->work_us;   // still not done: at least so long
    p->lbl = lbl; p->seq = seq; p->sub_us = now_us; p->held = held_us; p->work_us = p->tight = 0u;
}
// The end of a hold. rel_us: now, held_us: how long it was, pre: it was before the submit. Returns 1 when it has just decided. A frame in between without
// a pair (its canvas found the one before still on the GPU), or one that nothing of ours could hold, does not come here: across it no pair is late.
static inline int pace_first_step(PaceFirst *p, uint32_t frame, uint64_t rel_us, uint32_t held_us, uint32_t vb_us, int pre)
{
    const uint64_t dt = p->rel_us ? rel_us - p->rel_us : 0u;
    const int next = frame == p->frame + 1u;
    p->rel_us = rel_us; p->frame = frame;
    if (p->first) return 0;
    if (p->ask) return p->first = 1;
    if (!dt || dt > PACE_FIRST_GAP) { p->calm = PACE_FIRST_RUN; return 0; }
    const int late = next && held_us > PACE_HELD_US && dt > 2u * vb_us + vb_us / 2u && dt - held_us <= 2u * vb_us;
    if (!late && !(pre && p->tight && p->held > PACE_HELD_US)) { p->calm += p->calm < PACE_FIRST_RUN; return 0; }
    if (p->calm < PACE_FIRST_RUN) return p->first = 1;
    p->calm = 0u;
    return 0;
}

// How long the pairs are, with what we do about it: for the log, and for what the next start may believe (main.c, WARM OFF). Every frame of the game comes
// here; one without a pair counts nothing, and the pair behind it counts from there.
#define PAIR_WATCH_N 64u          // pairs of a window, 2 s
typedef struct { uint64_t last_us, said_us; uint32_t n, dt, held, asked, work, works; } PairWatch;
typedef struct { uint32_t us, held_us, work_us; int late, say; } PairWindow;   // means; work 0: not known; late: 2.1 refreshes instead of 2, one pair in ten takes a refresh more
static inline int pair_watch_step(PairWatch *w, PairWindow *o, uint64_t now_us, int pair, uint32_t asked_us, uint32_t held_us, uint32_t work_us)
{
    const uint64_t dt = w->last_us ? now_us - w->last_us : 0u;
    w->last_us = now_us;
    if (!pair || !dt || dt > PACE_FIRST_GAP) return 0;
    w->dt += (uint32_t)dt; w->held += held_us; w->asked += asked_us;
    if (work_us) { w->work += work_us; w->works++; }
    if (++w->n < PAIR_WATCH_N) return 0;
    o->us = w->dt / w->n; o->held_us = w->held / w->n; o->work_us = w->works ? w->work / w->works : 0u;
    o->late = w->dt / 21u > w->asked / 20u;
    // worth a line: our hold was in it, or the work would have had the time
    o->say = o->late && (o->held_us > PACE_HELD_US || (o->work_us && o->work_us < w->asked / w->n)) && (!w->said_us || now_us - w->said_us >= 30000000u);
    if (o->say) w->said_us = now_us;
    w->n = w->dt = w->held = w->asked = w->work = w->works = 0u;
    return 1;
}

// A step was given back: how much earlier the next release comes.
static inline uint32_t pace_spare_give(PaceSpare *s, uint32_t steps, uint32_t vb_us)
{
    const uint32_t g = steps * vb_us < s->drained_us ? steps * vb_us : s->drained_us;
    s->drained_us = s->on ? s->drained_us - g : 0u;
    return g;
}
