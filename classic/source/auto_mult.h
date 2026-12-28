// Multiplier "Auto" (pure: no console API). Compiled into main.c and, unchanged, into the host tests (tools/tests/cadence_rig.py,
// test_auto_mult.py).
//
// The smallest multiplier that fills the display: x2 while the game makes half the output rate, else x3 while it makes a third, else x4.
//  * To a larger one by what is seen: the time per real frame, half a second at a time. Two looks over the pair's length and it goes, straight
//    to the first multiplier the frame time leaves room for (more generated frames cost more canvas time, AM_COST). A game that a cheaper
//    tier of the canvas would bring back gets that first (ask, AM_ASK looks at most): x2 with it is more real frames than x3.
//  * To a smaller one by what is measured while the pairs hold the game: the time its frame needs without our waits, less the canvas time of the
//    generated frames that would go. Six looks with room for it, then it is tried. The measure can be wrong (a limiter in the game that the
//    pairs hide, GPU work that began before the flip), so the try is watched, and one that does not last a minute makes the next pause
//    longer: 1, 2, 4, 8 minutes. 8 at once when the game made no more frames than before in the first 5 s: it has a limiter there.
//    The miss is remembered: a scene that is lighter by at least as much ends the pause after a minute.
// For x3 / x4 picked by hand it only watches: "room" is the smaller multiplier the game has room for, for the menu.
#pragma once
#include <stdint.h>

#define AM_LOOK_US   500000u    // one look
#define AM_CALM      6u         // looks with room before a smaller multiplier
#define AM_ASK       10u        // looks for the budget governor to try its cheaper tier (it takes 2 s to act and 2 s to judge)
#define AM_FIRST_US  10000000u  // pause before a smaller multiplier after a change
#define AM_TRY_US    60000000u  // a smaller multiplier that lasted this long was right; also the shortest pause after one that did not
static const uint8_t AM_COST[5] = { 0, 0, 16, 21, 26 };   // canvas time of a pair with 1 / 2 / 3 generated frames, relative (console: 6.9 .. 11.1 ms)
typedef struct {
    uint32_t mult;                                      // what it wants: 2..4, 0 = not started
    uint32_t n, sum_us, own_sum, gpu_sum, wait_sum, cost_sum;   // the look that runs
    uint32_t per_us;                                    // time per frame in the look before
    uint32_t late, calm, room;   // looks in a row over the pair's length / with room; that multiplier once there were AM_CALM, else 0
    uint32_t ask;                // looks in a row a late game was left to the governor's cheaper tier; 0: not asked for
    uint32_t fails;              // smaller multipliers in a row that did not last
    uint32_t est_us, lim_us;     // time per frame expected when the last one was tried; at most this ends the pause early
    uint32_t from_us;            // the pair's length before that try
    uint32_t alone_us;           // the time per frame the game would need without generated frames, smoothed (full_rate.h goes by it, nothing here does)
    uint64_t t, up_t;            // the last change; the last change to a smaller one, 0 = it has lasted
} AutoMult;
typedef struct {
    uint64_t now_us;
    uint32_t dt_us;              // this real frame: since the one before
    uint32_t own_us, gpu_us;     // the game's own time from its release to the next frame; from the submit to the finished pair
    uint32_t wait_us;            // of gpu_us: the canvas waited for a buffer on screen, which it does only while the pairs hold the game
    uint32_t canvas_us, vb_us;   // canvas time of a pair now; the refresh
    uint32_t run, max;           // the multiplier of the pairs on screen (fewer buffers: less than mult); the largest at this output rate
    uint32_t least;              // the player's lock: no smaller one than this
    uint32_t tier_us;            // of canvas_us: what the governor's next tier would save, 0: it has none to try
} AutoIn;

static inline void am_look_again(AutoMult *a) { a->n = a->sum_us = a->own_sum = a->gpu_sum = a->wait_sum = a->cost_sum = 0u; }
static inline void am_go(AutoMult *a, uint32_t mult, uint64_t now) { a->mult = mult; a->late = a->calm = a->room = a->ask = 0u; a->t = now; am_look_again(a); }
static inline uint32_t am_pause_us(const AutoMult *a) { return a->fails ? AM_TRY_US << (a->fails - 1u) : AM_FIRST_US; }

// The game's own part, or its GPU work without the canvas and its waits, whichever is longer. Under x2 a game that makes 120 alone shows 5.8 to 7.8 ms there
// (console). One that waits for its GPU work before the next frame shows more than it needs, above all at x3 / x4: it is taken for slower than it is.
static inline void am_alone(AutoMult *a, const AutoIn *in)
{
    const uint32_t less = in->canvas_us + in->wait_us, gpu = in->gpu_us > less ? in->gpu_us - less : 0u, us = in->own_us > gpu ? in->own_us : gpu;
    a->alone_us = a->alone_us ? (a->alone_us * 15u + us + 8u) / 16u : us;
}
// One real frame with a pair. picked: only watch. Returns 1 when a->mult changed.
static inline int auto_mult_step(AutoMult *a, const AutoIn *in, int picked)
{
    uint32_t run = in->run < 2u ? 2u : in->run > 4u ? 4u : in->run, max = in->max < 2u ? 2u : in->max > 4u ? 4u : in->max;
    if (in->dt_us <= 100000u) am_alone(a, in);
    if (!a->mult || picked) a->mult = run;
    if (a->mult > max) a->mult = max;                                    // the output went from 120 to 100 Hz
    if (!picked && a->mult < in->least && a->mult < max) { am_go(a, in->least < max ? in->least : max, in->now_us); return 1; }   // known, not found out
    if (a->ask && !in->tier_us) { a->ask = a->late = 0u; am_look_again(a); }   // it runs now: judged by its own frames
    if (in->dt_us > 100000u || in->now_us - a->t < AM_LOOK_US / 2u) { am_look_again(a); return 0; }   // a hitch; pairs of the length before are still shown
    a->n++; a->sum_us += in->dt_us; a->own_sum += in->own_us; a->gpu_sum += in->gpu_us; a->wait_sum += in->wait_us; a->cost_sum += in->canvas_us;
    if (a->sum_us < AM_LOOK_US) return 0;
    uint32_t per = a->sum_us / a->n, own = a->own_sum / a->n, gpu = a->gpu_sum / a->n, pair = run * in->vb_us, before = a->per_us;
    int32_t one = (int32_t)(a->cost_sum / a->n / AM_COST[run]), k;       // canvas time of one unit of AM_COST
    uint64_t since = in->now_us - a->t;
    int32_t wait = (int32_t)(a->wait_sum / a->n);
    a->per_us = per;
    am_look_again(a);
    if (a->up_t && in->now_us - a->up_t >= AM_TRY_US) { a->up_t = 0ull; a->fails = 0u; }
    // too slow for this multiplier?
    a->late = per > pair + pair / 16u ? a->late + 1u : 0u;
    if (!a->late) a->ask = 0u;
    if (a->late >= (a->up_t && since < 10u * AM_LOOK_US ? 1u : 2u) && run < max && a->mult <= run && !picked) {
        uint32_t base = a->late > 1u && before < per ? before : per;     // a short load is not the scene
        int full = gpu * 8u >= base * 7u;                                // the frame waits for the GPU: its time moves with the canvas
        if (full && in->tier_us && base <= pair + pair / 48u + in->tier_us && a->ask < AM_ASK) { a->ask++; return 0; }
        for (k = (int32_t)run + 1; k < (int32_t)max; k++)
            if ((int32_t)base + (full ? one * (AM_COST[k] - AM_COST[run]) : 0) <= k * (int32_t)(in->vb_us + in->vb_us / 48u)) break;
        if (a->up_t) {
            a->lim_us = a->est_us + pair > per + pair / 48u ? a->est_us + pair - per - pair / 48u : 0u;
            if (per + per / 32u >= a->from_us && since < 10u * AM_LOOK_US) a->fails = 4u;   // later: the pairs did run, a load or a scene
            else if (a->fails < 4u) a->fails++;
            a->up_t = 0ull;
        }
        am_go(a, (uint32_t)k, in->now_us);
        return 1;
    }
    // room for a smaller one? With fewer buffers than it wants, that is one it no longer wants (k == run: the pairs on screen do)
    int32_t est = 0, end = (int32_t)run + (a->mult > run && !a->late);
    int full = gpu * 8u >= own * 7u;
    for (k = in->least < 2u ? 2 : (int32_t)in->least; k < end; k++) {
        int32_t less = one * (AM_COST[run] - AM_COST[k]) + wait, o = (int32_t)own - (full ? less : 0);
        est = (int32_t)gpu - less;
        if (o > est) est = o;
        if (est <= k * (int32_t)(in->vb_us - in->vb_us / 48u) || k == (int32_t)run) break;
    }
    if (k >= end) { if (a->calm) a->calm--; if (!a->calm) a->room = 0u; return 0; }
    if (a->calm < AM_CALM) a->calm++;
    if (a->calm < AM_CALM) return 0;
    a->room = (uint32_t)k;
    if (picked) return 0;
    if (since < am_pause_us(a) && !(a->fails && since >= AM_TRY_US && est <= (int32_t)a->lim_us)) return 0;
    a->est_us = est > 0 ? (uint32_t)est : 0u;
    a->from_us = pair;
    am_go(a, (uint32_t)k, in->now_us);
    if (k < (int32_t)run) a->up_t = in->now_us;                          // k == run: nothing changes on screen, no try
    return 1;
}
