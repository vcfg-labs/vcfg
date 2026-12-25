// FREE60: a 60 Hz output and a game that makes 31 .. 59 frames of its own (pure: no console API, no stdio). Compiled into main.c
// and, unchanged, into the host tests (tools/tests/cadence_rig.py, test_free60.py).
#pragma once
#include <stdint.h>

// Every real frame is shown, and a generated one fills the refresh between two real ones that are two refreshes apart. A game of
// 45 fps would so be shown 1, 1, 2 refreshes apart while its frames show moments 22 ms apart: a third too fast and too slow in turn.
// So the game's frames start on the display's beat, less than a refresh later than they could: then they show moments one or two
// refreshes apart, every real frame is due exactly on a refresh and the generated one lies in the middle of a gap of two.
//  - Frame n shows the time frame n - lag began. A game with a render thread is one frame behind (lag 1). It is measured: on the
//    beat the intervals are 1 : 2, and the picture changes by as much as its own interval is long (f60_motion).
//  - A frame is due `lat` after its time. lat is what the slowest frames of the last seconds needed (f60_need), so nothing is accumulated.
//  - The free way runs only while it brings more than today's 30 + 30 (f60_regime): a game with a 30 fps limiter of its own never
//    enters it, one that cannot make 31.5 fps goes back.
#define F60_RING    16u
#define F60_SPARE   2000        // us the slowest frame is finished before its refresh
#define F60_SPAN    64u         // frames; the slowest of the last one to two spans counts
#define F60_GAP     250000u     // us between two frames: the game has stood still, or was away; f60_need takes a shorter hitch
#define F60_MOVES   .02f        // change of the picture (canvas_live.h, luminance distance) that says the camera moves
enum { F60_OFF = 0, F60_BEAT = 1, F60_LOOSE = 2 };   // the switch: 2 = the start of the game's frames is never moved
typedef struct {
    uint64_t start[F60_RING];        // when frame n of the game began (n mod 16), us; 0 = not known
    int64_t lat;                     // a frame's time -> its refresh, us; 0 = start
    int64_t most[2];                 // the longest any frame needed, this span and the one before
    uint32_t span, m;                // frames in this span; generated frames in front of the last one
    uint32_t over;                   // so many frames to come measure from before a hitch: no latency covers it, so they count for nothing
    uint32_t lag, known;             // see above; known: 1 measured, 2 the engine averages its clock: no beat helps
    float xy[3], yy[3], xx, last_m;  // the measurement for lag 0, 1, 2
    uint32_t last_seq;
    int on;                          // the free way runs
    uint32_t own_us, per_us, row;    // the game's own time per frame while it is held; its time per frame on the free way
    uint32_t good, back;             // frames that were faster than the pairs of today since it was entered; tries in vain in a row
    uint64_t next_us, seen_us;       // not entered before; the last frame
} Free60;
typedef struct {
    uint64_t now, real, done;        // now; the refresh that shows the frame before, and when the GPU was through with it (0 = not known)
    uint32_t vb_us, ready[2];        // submit -> finished for a frame without / with a generated one
} F60In;

static inline uint64_t f60_start(const Free60 *f, uint32_t n) { return f->start[n % F60_RING]; }
static inline void f60_fresh(Free60 *f) { f->lat = 0; for (int i = 0; i < 2; i++) f->most[i] = 0; f->span = 0u; }
// Another setting: what was found out counts no more, and the free way may be tried at once.
static inline void f60_again(Free60 *f)
{
    for (int h = 0; h < 3; h++) f->xy[h] = f->yy[h] = 0.f;
    f->xx = 0.f;
    f->known = f->back = 0u; f->next_us = 0;
    f60_fresh(f);
}
// The first refresh at or after t.
static inline uint64_t f60_refresh(uint64_t vblank, uint32_t vb_us, uint64_t t)
{
    if (t <= vblank) return vblank - (vblank - t) / vb_us * vb_us;
    return vblank + (t - vblank + vb_us - 1u) / vb_us * vb_us;
}
// The frame n - 1 took until `done`: what it needed from its time to its refresh. A gap of two wants its generated frame a refresh earlier.
// One very slow frame (a load) counts for half a refresh only, a scene that has become slower gets there in a few frames.
static inline void f60_need(Free60 *f, uint32_t n, uint64_t done, uint32_t vb_us)
{
    if (f->over) { f->over--; return; }
    uint64_t c = f60_start(f, n - 1u - f->lag), p = f60_start(f, n - 2u - f->lag);
    if (!f->lat || !done || !c || !p || done < c || c < p) return;
    int64_t need = (int64_t)(done - c) + F60_SPARE + (f->m || c - p > vb_us + vb_us / 4u ? vb_us : 0u);
    if (need > f->lat + vb_us / 2u) need = f->lat + vb_us / 2u;
    if (++f->span > F60_SPAN) { f->span = 1u; f->most[1] = f->most[0]; f->most[0] = 0; }
    if (need > f->most[0]) f->most[0] = need;
    int64_t most = f->most[0] > f->most[1] ? f->most[0] : f->most[1], up = vb_us / 8u, down = vb_us / 128u;
    if (f->most[1] || most > f->lat) f->lat += most > f->lat + up ? up : most < f->lat - down ? -down : most - f->lat;
}
// Frame n was handed over: 1 = a generated frame goes in front of it, 0 = it comes right after the one before.
static inline uint32_t f60_plan(Free60 *f, uint32_t n, const F60In *in)
{
    f60_need(f, n, in->done, in->vb_us);
    uint64_t c = f60_start(f, n - f->lag);
    int64_t vb = in->vb_us, e0, e1;
    if (!c || !in->real || c > in->now || (int64_t)(in->real - in->now) > 8 * vb || (int64_t)(in->now - in->real) > (int64_t)F60_GAP) {
        f60_fresh(f);                                                // no time to go by
        return f->m = 1u;
    }
    uint64_t next = in->real + in->vb_us, at = in->now - in->vb_us / 4u;   // ready is an average: a refresh is given up only when it is missed by more
    uint64_t r0 = f60_refresh(in->real, in->vb_us, at + in->ready[0]), r1 = f60_refresh(in->real, in->vb_us, at + in->ready[1]);
    e0 = (int64_t)((r0 > next ? r0 : next) - c);                    // on screen, from the frame's time on: alone
    e1 = (int64_t)((r1 > next ? r1 : next) - c) + vb;               // and behind a generated one
    if (!f->lat && f->over) return f->m = 1u;
    if (!f->lat) f->lat = e1;
    int64_t d0 = e0 - f->lat, d1 = e1 - f->lat;
    return f->m = (d1 < 0 ? -d1 : d1) <= (d0 < 0 ? -d0 : d0);
}
// The next frame of the game could start at now: the time from now on that makes it due on a refresh.
static inline uint64_t f60_beat(const Free60 *f, uint64_t now, uint64_t vblank, uint32_t vb_us)
{
    if (!f->lat || !vblank) return now;
    uint64_t t = f60_refresh(vblank - (uint64_t)f->lat, vb_us, now - vb_us / 16u);
    return t > now ? t : now;
}
// The picture of frame n differs from the one before by m.
static inline int f60_motion(Free60 *f, uint32_t n, float m)
{
    float l = f->last_m;
    int follows = n == f->last_seq + 1u && m > F60_MOVES && l > F60_MOVES;
    f->last_m = m; f->last_seq = n;
    if (!follows) return 0;
    float x = (m - l) / (m + l), best = -1.f;
    uint32_t b = f->lag;
    for (uint32_t h = 0; h < 3u; h++) {
        uint64_t s0 = f60_start(f, n - h), s1 = f60_start(f, n - h - 1u), s2 = f60_start(f, n - h - 2u);
        if (!s0 || !s1 || !s2 || s0 <= s1 || s1 <= s2) return 0;
        float a = (float)(s0 - s1), c = (float)(s1 - s2), y = (a - c) / (a + c);
        f->xy[h] += x * y - f->xy[h] / 256.f; f->yy[h] += y * y - f->yy[h] / 256.f;
    }
    f->xx += x * x - f->xx / 256.f;
    for (uint32_t h = 0; h < 3u; h++) {
        if (f->yy[h] < 2.f) return 0;                                  // about 20 changes between one and two refreshes
        float s = f->xy[h] / f->yy[h];
        if (s > best) { best = s; b = h; }
    }
    uint32_t was_lag = f->lag, was = f->known;
    if (best < .2f) { if (f->yy[0] > 6.f && f->xx < f->yy[0]) f->known = 2u; }   // an even change over uneven intervals
    else if (f->xy[b] * f->xy[b] < 2.f * f->xx) return 0;              // by chance: cuts and flashes, a film
    else if (b == f->lag || best > f->xy[f->lag] / f->yy[f->lag] + .3f) { f->lag = b; f->known = 1u; }
    if (f->lag != was_lag) f60_fresh(f);
    return f->lag != was_lag || f->known != was;                         // something to say in the log
}
// Once per real frame: dt since the frame before, held: how long the plugin held the game in it. Returns 1 while the game runs free.
static inline int f60_regime(Free60 *f, uint64_t now, uint32_t dt_us, uint32_t held_us, uint32_t vb_us)
{
    uint64_t gap = now - f->seen_us;
    f->seen_us = now;
    if (gap > F60_GAP) {   // a pause, a loading, the menu of the console: as the first start. By the time it runs again every start[] is a new one
        f->on = 0; f->own_us = f->row = 0u;
        if (f->known != 2u || f->back < 2u) f->next_us = 0;            // a clock that was found averaged twice is the engine's own
        return 0;
    }
    if (gap > 4u * vb_us) f->over = f->lag + 2u;
    if (!f->on) {
        uint32_t own = dt_us > held_us ? dt_us - held_us : 0u;
        f->own_us = f->own_us ? (f->own_us * 7u + own) / 8u : own;
        f->row = f->own_us + vb_us / 8u < 2u * vb_us ? f->row + 1u : 0u;    // 2 ms of room under the pairs of today
        if (f->row < 24u || now < f->next_us) return 0;
        if (f->known == 2u) { uint32_t b = f->back; f60_again(f); f->back = b; }   // measured again
        f->on = 1; f->per_us = f->row = f->good = 0u;
        f60_fresh(f);
        return 1;
    }
    f->per_us = f->per_us ? (f->per_us * 15u + dt_us) / 16u : dt_us;
    f->row = f->per_us > 2u * vb_us - vb_us / 10u || f->known == 2u ? f->row + 1u : 0u;   // under 31.5 fps: nothing won
    f->good += !f->row && f->good < 2u * 60u;
    if (f->row < 60u) return 1;
    if (f->known == 2u) f->next_us = now + (30000000ull << (f->back < 4u ? ++f->back : 4u));   // 1 .. 8 minutes
    else if (f->good == 2u * 60u) { f->back = 0u; f->next_us = 0; }     // it had worked: another scene now, a film, a loading
    else f->next_us = now + (10000000ull << (f->back = f->back ? 2u : 1u));   // tried in vain: 20 s, 40 s
    f->on = 0; f->own_us = f->row = 0u;
    return 0;
}
