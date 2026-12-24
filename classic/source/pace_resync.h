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
