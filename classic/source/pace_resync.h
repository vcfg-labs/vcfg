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

// With present copy (2-buffer games, step 2) the game is released two real frames behind, so that its CPU work overlaps the GPU of the frame
// before: 26 + 26 ms need that. A game that needs far less has one real frame too many in the flip queue then, two refreshes of latency
// (CUSA08519 at 60 Hz: 78 to 83 ms, its frame is done 5 ms after the release, 3 flips are queued at every call). Measured, not listed:
// work = release -> hand-over -> the GPU is done with the pair. Released one real frame later the next pair is due 3 refreshes after the
// release. For a while under 1.5 refreshes: hold one more. Over 2.5 once: back at once, still in time, and twice as long until the next try.
// An offset below zero, left by a slow scene, is one more of them (the host model stayed at 133 ms): they go one at a time, down to one behind.
// Three pairs in a row that were not held at all (a slow scene): back as well, without a longer wait.
// The state lives here: a caller that gives no label (every other pacing, the host models) changes nothing.
#define PACE_SPARE_RUN     90u     // pairs, 3 s at 30 fps
#define PACE_SPARE_RUN_MAX 2880u   // 96 s
typedef struct {
    volatile uint32_t *lbl;        // the label of the pair just handed over, 0: none given
    uint32_t seq, cpu_us;          // its value when the GPU is done; release -> hand-over of this pair
    uint32_t done_us;              // hand-over -> done, 0: not seen yet
    uint32_t run_back;             // the pair before this one gave a frame back
    uint32_t on, run, need, free_run, fails;   // on: real frames taken out of the queue
} PaceSpare;
static PaceSpare g_spare;
static inline void pace_spare_look(PaceSpare *s, uint64_t since_us)   // in the wait: is the pair done?
{
    if (s->lbl && !s->done_us && *s->lbl == s->seq) s->done_us = since_us < 1u ? 1u : (uint32_t)since_us;
}
static inline uint32_t pace_spare_max(int64_t off) { return off > 0 ? 0u : off < -2 ? 3u : (uint32_t)(1 - off); }
// After the wait. max: as many can go with this offset, 0: this pacing takes none. waited: the game was held. Returns 1 when `on` has changed.
static inline int pace_spare_step(PaceSpare *s, uint32_t max, int waited, uint32_t vb_us)
{
    uint32_t was = s->on, work = s->done_us ? s->cpu_us + s->done_us : 0xffffffffu;
    if (s->need < PACE_SPARE_RUN) s->need = PACE_SPARE_RUN;
    s->lbl = 0; s->done_us = 0u;
    if (s->on > max) { s->on = max; s->run = 0u; }
    if (!max) { s->free_run = 0u; return s->on != was; }
    s->free_run = waited ? 0u : s->free_run + 1u;
    if (s->on && waited && work > 2u * vb_us + vb_us / 2u) {
        if (s->need < PACE_SPARE_RUN_MAX && !s->run_back) s->need *= 2u;   // once for a scene, not for every frame it gives back
        s->fails += !s->run_back; s->run_back = 1u;
        s->on--; s->run = 0u;
        return 1;
    }
    s->run_back = 0u;
    if (s->free_run >= 3u) s->on = s->run = s->free_run = 0u;
    else if (s->on < max) {
        if (!waited || work > vb_us + vb_us / 2u) s->run = 0u;
        else if (++s->run >= s->need) { s->on++; s->run = 0u; }
    }
    else if (s->run < s->need && ++s->run == s->need) s->need = PACE_SPARE_RUN;   // it held as long as the wait was: forgotten
    return s->on != was;
}
