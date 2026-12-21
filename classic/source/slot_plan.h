// Which refresh every flip of a pair is shown on, and what follows from it (pure: no console API, no stdio).
// Compiled into main.c and canvas_live.h and, unchanged, into the host tests (tools/tests/cadence_rig.py).
#pragma once
#include <stdint.h>

// Phase of generated frame k (from 0) of a pair, Q16, from the refreshes it will be shown on: the first one comes on
// screen p refreshes after the previous real frame, the next ones every `step` refreshes, the new real frame `step`
// after the last of the n. One rule for every generator (canvas x3 / x4, the 2.36 tier, the classic warp); each one
// adds only the limits its own shader has. 30 fps x3 at 120 Hz: p 2 -> 1/2, 3/4 (a table indexed by the multiplier
// said 1/3, 2/3 there, right only at 40 fps).
static inline uint32_t slot_phase_q16(uint32_t p, uint32_t k, uint32_t n, uint32_t step)
{
    uint32_t vb_p_to_c = p + n * step;
    return vb_p_to_c ? (((p + k * step) << 16) + (vb_p_to_c >> 1)) / vb_p_to_c : 32768u;
}
