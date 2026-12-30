// LIGHT PASS (flag LOG_DIR/light_pass "1"): pairs are lost because the GPU is late: the generated frame is made cheaper until there is room again.
//
// A frame of the game that finds our canvas still on the GPU has no generated picture, and the pair behind it is a copy, its A is missing: one late canvas
// costs two pictures. Where the game leaves less than the net takes (5.4 ms, 1080p on the base PS4) every third frame is such a skip, and one pair of three
// has a picture of its own (console 2026-12-30 CUSA10249, 30 fps in fast camera swings: 12 of 30 a second, "gpu_busy_skips 45 of 90"). The passes behind
// the game's vectors without the net (tier 1: the gather, 2.5 ms) hand on what the net needs for its next frame, vectors and depth, so one frame can
// have it and the next not, without a cold pair in between.
// The budget governor does not see this: the game holds its rate, which is what it judges, and in windows of 100 frames and more; a swing is over by then.
//
// Down: three late canvases in 32, a sixth of the pairs, which is a quarter of a second when every third frame is one. Up: tried after a second, not
// while a pair was lost in that second. A try with two of them goes back at once and the next comes after twice the time, 8.5 s at most. The first try in a
// scene with room again stays.
// In a game with two display buffers (canvas_live.h STEP) nothing is skipped: a late canvas costs the game's own next frame a refresh, 30 -> 20 fps. Such
// frames count there too, but they can be the game's own: when the light passes do not halve them, the net is back, and they are not asked about for a while.
// A canvas that has waited for its buffer to leave the screen was late for that, not for its passes (a queue one refresh too long): no reason.
// No libc and no main.c state here: tools/tests/cadence_rig.py runs the same code.
#pragma once
#include <stdint.h>
#define LT_LOST  3u              // so many events in the last 32 canvases
#define LT_HOLD  32u             // frames without the net before it is tried again
#define LT_MOST  256u            // ... at most
#define LT_TRY   32u             // the net has come back: LT_FAIL in so many frames are enough
#define LT_FAIL  2u
#define LT_CALM  300u            // the net has run for so long: the next scene starts with the short pause
#define LT_REST  300u            // late frames that were not ours are not asked about for so long, twice as long each time
#define LT_REST_MOST 2400u
#define LT_WAIT_US 500u          // a canvas that has waited so long for its buffer
enum { LT_IN_TIME = 0, LT_SKIP = 1, LT_LATE = 2 };   // a frame with a canvas: all right; behind one or more without; it came a refresh late itself
typedef struct {
    uint32_t light;              // 1: no net now
    uint32_t skipped;            // a frame of the game had no canvas, the last one was not through: known when that one is
    uint32_t hist, n;            // the last 32 frames, bit 0 the newest: a pair lost; frames since the last change
    uint32_t hold;               // the pause before the next try, 0: LT_HOLD
    uint32_t trying;             // this turn of the net is a try
    uint32_t rest, rest_n;       // LT_LATE is not looked at for so many frames; the last such time
    uint32_t by_late, before;    // LT_LATE sent it down; so many of 32 frames were late then
    uint32_t frames, lights, downs, fails;   // for the log: since the last line
} LightPass;

static inline uint32_t lt_bits(uint32_t v) { uint32_t n = 0u; for (; v; v &= v - 1u) n++; return n; }
static inline void lt_turn(LightPass *s, uint32_t light) { s->light = light; s->hist = s->n = 0u; }
// Another game, other passes, a stop: from the beginning. What the log counts stays
static inline void lt_reset(LightPass *s) { s->light = s->skipped = s->hist = s->n = s->hold = s->trying = s->rest = s->rest_n = s->by_late = 0u; }
// Once for every canvas, before its passes are chosen. late: the frame came a refresh late; wait_us: how long the canvas before has waited for its buffer.
// 1: the state has changed, s->light is for this canvas
static inline int lt_frame(LightPass *s, int late, uint32_t wait_us)
{
    uint32_t what = s->skipped && wait_us < LT_WAIT_US ? LT_SKIP : late ? LT_LATE : LT_IN_TIME;
    s->skipped = 0u;
    const int resting = s->rest != 0u;
    if (resting) s->rest--;
    if (what == LT_LATE && (resting || (s->light && !s->by_late))) what = LT_IN_TIME;   // skips sent it down: whose the late frames are, the next try tells
    s->hist = s->hist << 1 | (what != LT_IN_TIME);
    if (s->n < 0xffffffffu) s->n++;
    s->frames++; s->lights += s->light;
    const uint32_t lost = lt_bits(s->hist);
    if (!s->light) {
        if (s->trying && s->n > LT_TRY) s->trying = 0u;
        if (s->n >= LT_CALM) s->hold = 0u;
        if (s->n >= s->rest_n + LT_CALM) s->rest_n = 0u;
        if (lost < (s->trying ? LT_FAIL : LT_LOST)) return 0;
        if (s->trying) {
            s->fails++;
            s->hold = s->hold * 2u > LT_MOST ? LT_MOST : s->hold * 2u;
        } else if (!s->hold) s->hold = LT_HOLD;
        s->trying = 0u;
        s->by_late = what == LT_LATE;
        s->before = lost * 32u / (s->n < 32u ? s->n : 32u);
        s->downs++;
        lt_turn(s, 1u);
        return 1;
    }
    if (s->by_late && s->n == LT_HOLD && lost * 2u > s->before) {   // the light passes have not halved it: not our work
        s->rest_n = !s->rest_n ? LT_REST : s->rest_n * 2u > LT_REST_MOST ? LT_REST_MOST : s->rest_n * 2u;
        s->rest = s->rest_n;
        s->hold = 0u;
        lt_turn(s, 0u);
        return 1;
    }
    if (s->n < s->hold || lost) return 0;
    lt_turn(s, 0u);
    s->trying = 1u;
    return 1;
}
