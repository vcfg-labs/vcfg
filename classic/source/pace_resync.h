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
