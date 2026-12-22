// The slot planner of the 120 Hz grid (pure: no console API, no stdio). Compiled into main.c and, unchanged, into the
// host tests (tools/tests/cadence_rig.py, test_slot_plan.py).
#pragma once
#include <stdint.h>

// One decision per real frame, before its canvas is built: how many refreshes its pair spans on screen, and how many of
// them get a generated frame. All times are in refreshes, Q8 (256 = one refresh), counted from the hand-over of the frame.
//  1. When the real frame is due. A pair of m generated frames finished `ready` after the hand-over is just in time when
//     its real frame comes ready + m + 1/2 (+- 1/2, the grid) after it. m is what the game's pace leaves room for: its
//     average interval - 1 (every refresh a new picture), at most m_max (buffers, flip queue, the governor's tier). So
//     lat = ready + min(avg - 1, m_max) + 1/2: the same for every frame of a steady game, moved slowly (SP_SLEW) when
//     the pace changes. Frames handed over T apart are then shown T apart, up to the grid; nothing is accumulated.
//  2. Which pair. The vblank of the previous real frame is known (real_q8, from VideoOut's own queue). With k generated
//     frames the first one can be shown p refreshes after it (p from the finish time of such a pair) and the real one
//     lands on refresh p + k. The k that lands closest to the due time wins; on a tie the one with more frames.
//     Their phases are p / n, (p + 1) / n, ... (pace_policy.h slot_phase_q16).
//  3. Hysteresis. The span of the steady game (cls, moved only when the average leaves 1/2 + SP_HYST around it) counts
//     as SP_HYST closer, as long as it loses no generated frame. A game at 4.0 +- 0.7 refreshes keeps 4; one at 4.4 gets
//     4 and 5 in turn, and the band only moves its rounding point.
// The game is never held for the sake of a pattern; `drain` asks for a small hold only when even the shortest pair ends
// later than due (the queue runs deeper than needed).
#define SP_HYST   64      // 1/4 refresh
#define SP_EDGE   16      // 1/16 refresh: a pair closer than this to a vblank counts as missing it
#define SP_SLEW   32      // 1/8 refresh per pair
#define SP_CENTRE 32      // bias_q8 follows 1/32 of the rounding error per pair
#define SP_FIFO   6u      // flips VideoOut takes at once
#define SP_N_MAX  12
#define SP_M_MAX  3u
typedef struct {
    int32_t lat_q8;                  // hand-over -> real frame on screen, 0 = start
    int32_t cls;                     // the span of the steady game, refreshes
    int32_t bias_q8;                 // the steady game's own place on the refresh grid (+- 1/2)
    uint32_t n, m, p;                // the plan: span, generated frames, refresh of the first one
    uint32_t drain;                  // 1: the next hold of the game may be a little longer
} SlotPlan;
typedef struct {
    int32_t real_q8;                 // vblank of the previous real frame, from now
    int32_t ready_q8[SP_M_MAX + 1];  // the pair finished on the GPU, from now, with 1..3 generated frames
    int32_t avg_q8;                  // average game interval
    uint32_t m_max;                  // most generated frames allowed now (>= 1)
} SlotIn;
static inline void slot_plan_step(SlotPlan *s, const SlotIn *in)
{
    const int32_t band = 128 + SP_HYST;
    int32_t m_max = in->m_max < 1u ? 1 : (in->m_max > SP_M_MAX ? (int32_t)SP_M_MAX : (int32_t)in->m_max);
    int32_t avg = in->avg_q8 < 512 ? 512 : (in->avg_q8 > SP_N_MAX * 256 ? SP_N_MAX * 256 : in->avg_q8);
    if (!s->cls || avg - s->cls * 256 > band || avg - s->cls * 256 < -band) s->cls = (avg + 128) >> 8;
    int32_t m0 = s->cls - 1 < m_max ? s->cls - 1 : m_max;
    int32_t lat = in->ready_q8[m0] + (avg - 256 < m_max * 256 ? avg - 256 : m_max * 256) + 128;
    if (s->lat_q8) {
        if (lat > s->lat_q8 + SP_SLEW) lat = s->lat_q8 + SP_SLEW;
        if (lat < s->lat_q8 - SP_SLEW) lat = s->lat_q8 - SP_SLEW;
    }
    s->lat_q8 = lat;
    int32_t span = lat + s->bias_q8 - in->real_q8, m = 1, n = 2, best = 0;
    for (int32_t k = 1; k <= m_max; k++) {
        int32_t lead = in->real_q8 + 256 - in->ready_q8[k] - SP_EDGE;   // spare time before the next refresh after the real one
        int32_t nk = (lead >= 0 ? 1 : 1 + ((255 - lead) >> 8)) + k, e = nk * 256 - span;
        if (e < 0) e = -e;
        if (nk == s->cls && (k == nk - 1 || k == m_max)) e -= SP_HYST;
        if (k == 1 || e <= best) { best = e; m = k; n = nk; }
    }
    s->bias_q8 += (n * 256 - span) / SP_CENTRE;
    if (s->bias_q8 > 128) s->bias_q8 = 128;
    if (s->bias_q8 < -128) s->bias_q8 = -128;
    s->drain = m == 1 && n * 256 - span > band;
    s->n = (uint32_t)n; s->m = (uint32_t)m; s->p = (uint32_t)(n - m);
}

// A pair of m + 1 flips needs as many free places in VideoOut's queue. When the game hands its frame over earlier than that,
// the hook can wait for them, but only a game with a limiter of its own makes up for the wait. So it is tried: the game's
// time per pair without waiting, then with it; when it grew by more than 1/128 (0.25 fps of 30) there is no waiting for
// longer and longer. The time without waiting is measured again every SP_ROOM_AGAIN pairs: waiting hides a faster game.
#define SP_ROOM_SETTLE 6u
#define SP_ROOM_LEN    16u
#define SP_ROOM_AGAIN  1024u
typedef struct {
    uint64_t from_us;                // hand-over that began the measured row of pairs
    uint32_t n, lack, len;           // pairs in this row, those without room, its length after settling
    uint32_t base_us, good, back;    // time per pair without waiting; pairs waited for since; the last pause
    int on;                          // 1: wait for room
} SpRoom;
static inline int sp_room_step(SpRoom *r, uint64_t now_us, int lack)
{
    if (!r->len || (r->from_us && now_us - r->from_us > 60000000ull)) { r->n = r->lack = 0u; r->on = 0; r->len = r->back = 2u * SP_ROOM_LEN; }
    if (r->n <= SP_ROOM_SETTLE) r->from_us = now_us;
    r->lack += lack != 0;
    if (r->n++ < SP_ROOM_SETTLE + r->len) return r->on;
    uint32_t per = (uint32_t)((now_us - r->from_us) / r->len);
    if (!r->on) {
        r->base_us = per; r->good = 0u; r->len = SP_ROOM_LEN;
        r->on = r->lack * 4u >= r->n;                                   // else there is room anyway
    } else if (per > r->base_us + r->base_us / 128u) {
        r->on = 0; r->back = r->back < 512u ? r->back * 2u : 1024u; r->len = r->back;
    } else if ((r->good += r->len) >= SP_ROOM_AGAIN) { r->on = 0; r->back = 2u * SP_ROOM_LEN; r->len = SP_ROOM_LEN; }
    r->n = r->lack = 0u;
    return r->on;
}
