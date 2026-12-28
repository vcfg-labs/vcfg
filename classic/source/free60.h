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
//  - The free way runs only while it brings more than today's 30 + 30 (f60_regime): a game that cannot make 31.5 fps goes back.
//  - When it starts is a measure first (f60_own): what a frame of the game takes, less the waits that are there only because of the
//    pairs. It can be wrong both ways: a game may wait for a buffer of its own on the display, where nobody sees it, and the hold of
//    the pairs may hide a limiter of 30 fps. So every start is a try. It is judged when the queue the pairs have left is used up, and
//    one that brought no frames makes the next one rare (f60_left).
#define F60_RING    16u
#define F60_SPARE   2000        // us the slowest frame is finished before its refresh
#define F60_SPAN    64u         // frames; the slowest of the last one to two spans counts
#define F60_GAP     250000u     // us between two frames: the game has stood still, or was away; f60_need takes a shorter hitch
#define F60_MOVES   .02f        // change of the picture (canvas_live.h, luminance distance) that says the camera moves
#define F60_PIPE    5           // frames a game has under way at most: so long a queue is felt after it is gone
#define F60_ROOM    24u         // frames in a row with room under the pairs, then it is tried
#define F60_BLIND   120u        // the same when its own time is not known, or it is lighter than all scenes that were tried in vain: 4 s, no cut or hitch lasts so long
#define F60_DEEP    3u          // flips waiting at the hand-over: where the pacer holds the game it leaves 2 (console logs, 85 % of the time), with 3 the display holds it
#define F60_VAIN    3u          // tries in a row that brought no frames: a limiter, or a game that cannot. No more of them by time
#define F60_PROOF   120u        // frames faster than the pairs: the game has shown that it can
#define F60_MINUTE  60000000ull // us; as for multiplier Auto: what lasted so long was right
enum { F60_OFF = 0, F60_BEAT = 1, F60_LOOSE = 2 };   // the switch: 2 = the start of the game's frames is never moved
enum { F60_GO = 0, F60_SOON, F60_SLOW, F60_HIDDEN, F60_PAUSE, F60_NEVER };   // why the pairs run (f60_said)
typedef struct {
    uint64_t start[F60_RING];        // when frame n of the game began (n mod 16), us; 0 = not known
    uint64_t hand[F60_RING], shown[F60_RING], done;   // when it was handed over; the refresh that shows it; when the GPU was through with the frame before last
    uint32_t stood[F60_RING];        // how long its GPU work waited until its buffer had left the screen, us
    int64_t lat, low;                // a frame's time -> its refresh, us; 0 = start; the shortest one seen while the queue runs out
    int64_t most[2];                 // the longest any frame needed, this span and the one before
    uint32_t span, m;                // frames in this span; generated frames in front of the last one
    uint32_t over;                   // so many frames to come measure from before a hitch: no latency covers it, so they count for nothing
    uint32_t lag, known;             // see above; known: 1 measured, 2 the engine averages its clock: no beat helps
    float xy[3], yy[3], xx, last_m;  // the measurement for lag 0, 1, 2
    uint32_t last_seq;
    int on, fresh, drain, fits;      // the free way runs; lat is still what the pairs left; and is given back now; as far as a generated frame still fits
    uint32_t own_us, per_us, row;    // the game's time per frame without what the plugin held it; from frame to frame; frames in a row that ask for the other way
    uint32_t good, back;             // frames that were faster than the pairs of today since it was entered; averaged clocks found in a row
    uint64_t next_us, seen_us;       // not entered before; the last frame
    uint32_t gpu_us, wait_us, est_us;   // f60_own: from the submit to the finished pair, the canvas's wait in it, and what comes of it
    uint32_t slow, hid, light;       // frames in a row without room; held by the display; lighter than the scene of the last try in vain
    uint32_t from_us, tried_us, busy_us, free_us;   // own_us, est_us and gpu_us when it was entered; own_us when it was left
    int blind;                       // it was entered without knowing the game's time
    int asks;                        // Force FG: the tries never end (f60_pause)
    uint32_t brief, vain;            // stays in a row under a minute; tries in a row that brought nothing
    uint32_t lim_us, lim_gpu;        // a scene of at most this est_us or gpu_us is lighter than all of theirs
    uint32_t blinds;                 // vain for the blind ones
    uint64_t on_us, off_us, blind_us, load_us;   // entered; left; no blind try before; no loading asks again before
    uint32_t seen;                   // the game's time per frame, just seen without anything of ours (f60_rest); 0: not
    int why;                         // F60_GO ..
} Free60;
typedef struct {                     // one real frame
    uint32_t dt_us, held_us;         // since the one before; how long the plugin held the game in it
    uint32_t gpu_us, wait_us;        // the pairs of today: from the submit to the finished canvas (0: not known); of it the canvas waited for a buffer on screen
    uint32_t queued, vb_us;          // flips waiting at the hand-over; the refresh
    int inside;                      // the hook waits for the finished canvas itself (VideoOut's own flips)
    int asks;                        // Force FG brought it here, not the file
} F60Own;
typedef struct {
    uint64_t now, real, done;        // now; the refresh that shows the frame before, and when the GPU was through with it (0 = not known)
    uint32_t vb_us, ready[2];        // submit -> finished for a frame without / with a generated one
    uint64_t handed;                 // this frame, before any wait of ours
    uint32_t bufs;                   // the game's buffers
    int alone;                       // for some frames nothing went out with a canvas of ours: the governor's window
} F60In;

static inline uint64_t f60_start(const Free60 *f, uint32_t n) { return f->start[n % F60_RING]; }
static inline void f60_fresh(Free60 *f) { f->lat = f->low = 0; for (int i = 0; i < 2; i++) f->most[i] = 0; f->span = 0u; }
// ... and from below: the queue runs out first. The pairs leave up to 5 flips in it, a loading or the governor's window an old latency, and a game with two or
// three buffers goes on at the rate those allow (console, 2026-12-28: 14 s until a menu of 60 fps got there, and never with two buffers).
static inline void f60_empty(Free60 *f) { f60_fresh(f); f->drain = 1; f->fits = 0; }
// Another setting: what the tries have found out counts no more, and the free way may be tried at once. Another switch: neither does the clock.
static inline void f60_forget(Free60 *f) { f->brief = f->vain = f->blinds = f->lim_us = f->lim_gpu = 0u; f->next_us = f->blind_us = f->load_us = 0; }
static inline void f60_again(Free60 *f)
{
    for (int h = 0; h < 3; h++) f->xy[h] = f->yy[h] = 0.f;
    f->xx = 0.f;
    f->known = f->back = 0u;
    f60_forget(f);
    f60_fresh(f);
}
// The first refresh at or after t.
static inline uint64_t f60_refresh(uint64_t vblank, uint32_t vb_us, uint64_t t)
{
    if (t <= vblank) return vblank - (vblank - t) / vb_us * vb_us;
    return vblank + (t - vblank + vb_us - 1u) / vb_us * vb_us;
}
// What the queue costs is no need of the frame, or the latency keeps itself up: a buffer comes back when its picture has left the screen, so
// the game can make no more than (its buffers + the frames it has under way) in lat + a refresh. Console, 2026-12-28: a game of two buffers and
// 2 ms of GPU work made 43 of its 60 for as long as FG was on, with a latency of 85 ms that nothing but this asked for.
static inline uint32_t f60_ours(const Free60 *f, uint32_t k)   // so much later did frame k begin because the GPU stood in one of the two before it
{
    uint32_t a = f->stood[(k - 1u) % F60_RING], b = f->stood[(k - 2u) % F60_RING];
    return a > b ? a : b;
}
static inline void f60_stood(Free60 *f, uint32_t n, const F60In *in)
{
    uint64_t free = f->shown[(n - 1u - in->bufs) % F60_RING], from = f->hand[(n - 1u) % F60_RING];
    if (f->done > from) from = f->done;
    free = free && in->bufs + 1u < F60_RING ? free + in->vb_us : 0u;
    if (free > in->done) free = in->done;
    f->stood[(n - 1u) % F60_RING] = free > from && free - from < 4u * in->vb_us ? (uint32_t)(free - from) : 0u;
    f->done = in->done;
    f->hand[n % F60_RING] = in->handed; f->shown[(n - 1u) % F60_RING] = in->real;
}
// The frame n - 1 took until `done`: what it needed from its time to its refresh. A gap of two wants its generated frame a refresh earlier.
// One very slow frame (a load) counts for half a refresh only, a scene that has become slower gets there in a few frames. The way back is slow, it moves
// every start; more than a third of a refresh too much is a queue and goes eight times as fast. From below (f60_empty) the first span is a short one, and up
// goes in large steps: what is missing there is seen at once, as a picture shown twice.
static inline void f60_need(Free60 *f, uint32_t n, uint64_t done, uint32_t vb_us)
{
    if (f->over) { f->over--; return; }
    uint64_t c = f60_start(f, n - 1u - f->lag), p = f60_start(f, n - 2u - f->lag);
    if (!f->lat || !done || !c || !p || done < c || c < p) return;
    uint32_t stood = f->stood[(n - 1u) % F60_RING];
    int64_t need = (int64_t)(done - c) - stood + F60_SPARE + (f->m || c - p > f60_ours(f, n - 1u - f->lag) + vb_us + vb_us / 4u ? vb_us : 0u);
    if (need > f->lat + vb_us / 2u) need = f->lat + vb_us / 2u;
    if (++f->span > (f->most[1] || f->fresh ? F60_SPAN : F60_SPAN / 4u)) { f->span = 1u; f->most[1] = f->most[0]; f->most[0] = 0; }
    if (need > f->most[0]) f->most[0] = need;
    int64_t most = f->most[0] > f->most[1] ? f->most[0] : f->most[1], up = vb_us / (f->most[1] || f->fresh ? 8u : 2u), down = vb_us / (most < f->lat - vb_us / 3u ? 16u : 128u);
    if (f->most[1] || most > f->lat) f->lat += most > f->lat + up ? up : most < f->lat - down ? -down : most - f->lat;
}
// Frame n was handed over: 1 = a generated frame goes in front of it, 0 = it comes right after the one before.
static inline uint32_t f60_plan(Free60 *f, uint32_t n, const F60In *in)
{
    f60_stood(f, n, in);
    if (in->alone) f60_empty(f);
    else f60_need(f, n, in->done, in->vb_us);
    uint64_t c = f60_start(f, n - f->lag);
    int64_t vb = in->vb_us, e0, e1;
    if (!c || !in->real || c > in->now || (int64_t)(in->real - in->now) > 8 * vb || (int64_t)(in->now - in->real) > (int64_t)F60_GAP) {
        f60_empty(f);                                                // no time to go by
        return f->m = 0u;
    }
    uint64_t next = in->real + in->vb_us, at = in->now - in->vb_us / 4u;   // ready is an average: a refresh is given up only when it is missed by more
    uint64_t r0 = f60_refresh(in->real, in->vb_us, at + in->ready[0]), r1 = f60_refresh(in->real, in->vb_us, at + in->ready[1]);
    e0 = (int64_t)((r0 > next ? r0 : next) - c);                    // on screen, from the frame's time on: alone
    e1 = (int64_t)((r1 > next ? r1 : next) - c) + vb;               // and behind a generated one
    if (!f->lat && f->over) return f->m = 1u;
    // A try with a game that may have a limiter of 30: it stops where a generated frame is just ready in time. Below that the first one is a refresh late, and a
    // picture stands for three
    if (!f->lat && f->drain && f->fits && r1 == next) { f->lat = e1; f->drain = 0; f->per_us = f->own_us = 0u; }
    if (!f->lat && f->drain) {                                      // the queue runs out first: no generated frame, until a frame comes no sooner than the ones before
        if (!f->low || e0 < f->low - vb / 8) { f->low = e0; f->drain = 1; return f->m = 0u; }
        if (++f->drain < F60_PIPE) return f->m = 0u;
        f->lat = f->low; f->drain = 0; f->per_us = f->own_us = 0u;  // the rate until here was that of the queue
    }
    if (!f->lat) f->lat = e1;
    // Two buffers: every flip that waits holds the next frame, and a gap made by our queue is closed, not filled. With three there is a frame to spare, and
    // it would only cost evenness (rig, a swing of 45 to 65 fps: 1.6 frames a second more, and an error of 3.0 ms from picture to picture instead of 0.8)
    uint64_t p = f60_start(f, n - f->lag - 1u), wide = in->vb_us + in->vb_us / 4u;
    if (in->bufs < 3u && p && c - p > wide && c - p <= wide + f60_ours(f, n - f->lag) && e0 < f->lat - vb / 2) {
        f->lat -= vb;
        for (int i = 0; i < 2; i++) if (f->most[i] > f->lat) f->most[i] = f->lat;
    }
    int64_t d0 = e0 - f->lat, d1 = e1 - f->lat;
    return f->m = (d1 < 0 ? -d1 : d1) <= (d0 < 0 ? -d0 : d0);
}
// The next frame of the game could start at now: the time from now on that makes it due on a refresh.
static inline uint64_t f60_beat(const Free60 *f, uint64_t now, uint64_t vblank, uint32_t vb_us)
{
    if (!f->lat || !vblank) return now;
    // A game that needs about a refresh to hand its frame over is a little late now and then. It starts at once then: to wait would cost it a whole
    // refresh, and a true 60 its rate. The others lose nothing by the tight beat, and are more even with it
    uint32_t late = f->own_us > vb_us - vb_us / 8u && f->own_us < vb_us + vb_us / 4u ? vb_us / 4u : vb_us / 16u;
    uint64_t t = f60_refresh(vblank - (uint64_t)f->lat, vb_us, now - late);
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
    if (best < .3f) { if (f->yy[0] > 6.f && f->xx < f->yy[0]) f->known = 2u; }   // an even change over uneven intervals
    else if (f->xy[b] * f->xy[b] < 2.f * f->xx) return 0;              // by chance: cuts and flashes, a film
    else if (b == f->lag || best > f->xy[f->lag] / f->yy[f->lag] + .3f) { f->lag = b; f->known = 1u; }
    if (f->lag != was_lag) f60_fresh(f);
    return f->lag != was_lag || f->known != was;                         // something to say in the log
}
// What a frame of the game takes without the pairs, as multiplier Auto measures it (auto_mult.h): the longer one of its way from the release to the
// next frame, less the canvas's wait for a buffer when it waits for the GPU, and of the GPU's part.
static inline void f60_own(Free60 *f, const F60Own *in)
{
    uint32_t own = in->dt_us > in->held_us ? in->dt_us - in->held_us : 0u;
    f->own_us = f->own_us ? (f->own_us * 7u + own) / 8u : own;
    f->per_us = f->per_us ? (f->per_us * 15u + in->dt_us) / 16u : in->dt_us;
    f->wait_us = (f->wait_us * 7u + in->wait_us) / 8u;
    if (in->gpu_us) f->gpu_us = f->gpu_us ? (f->gpu_us * 31u + in->gpu_us) / 32u : in->gpu_us;   // slow: near the limit it swings between 10 and 30 ms
    uint32_t gpu = f->gpu_us > f->wait_us ? f->gpu_us - f->wait_us : 0u;
    int full = f->gpu_us && (in->inside || f->gpu_us * 8u >= f->own_us * 7u);   // the frame waits for the GPU: the canvas's wait is in its time too
    f->est_us = full && f->own_us > f->wait_us ? f->own_us - f->wait_us : f->own_us;
    if (gpu > f->est_us) f->est_us = gpu;
}
// The free way ends. When may it be tried again?
//  * It had worked: at once after a minute or more. After less (a scene at the limit) in 20 s, 40 s .. 160 s, or as soon as the measure sees a slow
//    scene, a film or a loading: then it is right about the next one too.
//  * It brought no frames: in 20 s, then in 2 minutes, then no more by time. Only when the scene has become lighter, by what was missing
//    and an eighth, which is how much the measure swings; and behind a loading, once in 8 minutes.
// Force FG: the pairs hold a game that could make 60 by now, a film or a menu at 30 is over, and nothing tells so from under them. So it is tried again in
// 20 s, 40 s and then every minute. That costs a game with a limiter of 30 one picture shown twice (rig, 0 to 8 a try); one that is seen to be slow is not tried.
static inline uint64_t f60_pause(const Free60 *f, uint64_t now, uint32_t vain)
{
    if (f->asks) return now + F60_MINUTE / 3u * (vain < 3u ? vain : 3u);
    return vain >= F60_VAIN ? ~0ull : now + (vain == 1u ? F60_MINUTE / 3u : 2u * F60_MINUTE);
}
// The game stood still, or a scene is over that was seen to be slow: what was found out is about what was before. At once, but once in a minute: a limiter of
// 33.33 ms drifts in and out of sight all the time
static inline void f60_news(Free60 *f, uint64_t now)
{
    if (now < f->load_us) return;
    f->load_us = now + F60_MINUTE;
    f->next_us = f->blind_us = 0;
}
// The engine averages its clock: the free way is no answer there, a scene of 60 still is one. Only the game alone can say so (f60_rest), and a look is a
// second without generated frames: every 2 minutes, at once when the scene has become an eighth lighter than what the pairs measured in their first 4 s
// (what was measured before them does not compare), never while a frame is seen to take 25 ms.
static inline int f60_averaged(const Free60 *f) { return f->asks && f->known == 2u && f->back >= 2u; }
static inline int f60_look_due(Free60 *f, uint64_t now, uint32_t vb_us)
{
    if (!f60_averaged(f) || f->on || !f->per_us || (f->gpu_us && f->est_us >= vb_us + vb_us / 2u)) return 0;
    if (now < f->next_us && f->light < F60_BLIND) return 0;
    f->row = f->light = 0u;
    return 1;
}
static inline void f60_left(Free60 *f, uint64_t now, uint32_t vb_us)
{
    uint32_t want = 2u * vb_us - vb_us / 8u, miss = f->per_us > want ? f->per_us - want : 0u;
    uint64_t stay = now - f->on_us;
    f->on = f->fresh = f->drain = 0; f->free_us = f->own_us; f->own_us = f->gpu_us = f->row = f->slow = f->hid = f->light = 0u;
    f->off_us = now; f->why = F60_PAUSE;
    if (f->known == 2u) f->next_us = ++f->back < 2u ? now + F60_MINUTE : f->asks ? now + 2u * F60_MINUTE : ~0ull;   // found twice: it is the engine's own, and going to and fro is what is seen
    else if (f->good == F60_PROOF) {
        uint32_t brief = stay >= F60_MINUTE ? 0u : f->brief < 4u ? f->brief + 1u : 4u;
        f60_forget(f);
        f->brief = brief;
        f->next_us = f->brief && f->per_us < 2u * vb_us + vb_us / 8u ? now + (10000000ull << f->brief) : 0ull;   // slower than the pairs: seen here already
    } else if (f->blind) {
        f->blind_us = f60_pause(f, now, ++f->blinds);
        if (f->asks) f->next_us = f->blind_us;
    } else {
        f->next_us = f60_pause(f, now, ++f->vain);
        if (f->asks) f->blind_us = f->next_us;
        uint32_t t = f->tried_us - f->tried_us / 8u, g = f->busy_us - f->busy_us / 8u;
        t = t > miss ? t - miss : 0u; g = g > miss ? g - miss : 0u;
        f->lim_us = f->vain > 1u && f->lim_us < t ? f->lim_us : t;      // lighter than every scene that was tried
        f->lim_gpu = f->vain > 1u && f->lim_gpu < g ? f->lim_gpu : g;
    }
}
static inline void f60_enter(Free60 *f, uint64_t now, int blind)
{
    if (f->known == 2u) { uint32_t b = f->back; f60_again(f); f->back = b; }   // measured again
    f->on = f->fresh = 1; f->blind = blind; f->on_us = now; f->why = F60_GO;
    f->from_us = f->own_us; f->tried_us = f->est_us; f->busy_us = f->gpu_us;
    f->own_us = f->per_us = f->row = f->good = 0u;
    f60_empty(f);
}
// Once per real frame. Returns 1 while the game runs free.
static inline int f60_regime(Free60 *f, uint64_t now, const F60Own *in)
{
    const uint32_t vb_us = in->vb_us, pair = 2u * vb_us;
    uint64_t gap = now - f->seen_us;
    f->seen_us = now; f->asks = in->asks;
    if (gap > F60_GAP) {   // a pause, a loading, the menu of the console: as the first start. By the time it runs again every start[] is a new one
        if (f->on) f->free_us = f->own_us;
        f->on = f->fresh = f->drain = 0; f->own_us = f->per_us = f->row = f->slow = f->hid = f->light = 0u; f->why = F60_SOON;
        if (f->seen) {                                                 // Force FG has just seen its own rate: no need to find out
            uint32_t own = f->seen;
            f->seen = 0u;
            if (f60_averaged(f)) {
                f->next_us = now + 2u * F60_MINUTE;
                return 0;
            }
            if (f->known == 2u && now < f->next_us) return 0;
            f->own_us = f->est_us = own; f->gpu_us = 0u;
            if (own + vb_us / 8u < pair) { f60_enter(f, now, 0); f->fresh = 0; return 1; }
            f->vain += !f->vain; f->off_us = now;                      // 30 or less: as after a try
            f->next_us = f->blind_us = f60_pause(f, now, 1u);
            return 0;
        }
        const int never = f->vain >= F60_VAIN || f->blinds >= F60_VAIN, again = now >= f->load_us;
        if (f->asks) { f60_news(f, now); return 0; }
        if (never && again) f->load_us = now + 8u * F60_MINUTE;        // so many tries in vain: a loading asks again, but once in 8 minutes
        if (f->known == 2u ? f->back < 2u : f->vain < F60_VAIN || again) f->next_us = 0;   // a clock that was found averaged twice is the engine's own
        if (f->blinds < F60_VAIN || again) f->blind_us = 0;
        return 0;
    }
    if (gap > 4u * vb_us) f->over = f->lag + 2u;
    if (!f->on) {
        f60_own(f, in);
        if (f60_averaged(f)) {                                         // f60_look_due
            if (f->row < F60_BLIND && ++f->row == F60_BLIND) f->lim_us = f->est_us - f->est_us / 8u;
            f->light = f->row == F60_BLIND && f->est_us <= f->lim_us ? f->light + 1u : 0u;
            f->why = F60_PAUSE;
            return 0;
        }
        int room = f->est_us + vb_us / 8u < pair, blind;               // 2 ms of room under the pairs of today
        f->row = room ? f->row + 1u : 0u;
        f->slow = room ? 0u : f->slow + 1u;
        f->hid = !room && in->queued >= F60_DEEP && f->per_us < pair + vb_us / 32u ? f->hid + 1u : 0u;   // it keeps the rate of the pairs, and is ahead of them
        f->light = room && f->vain && (f->est_us <= f->lim_us || f->gpu_us <= f->lim_gpu) ? f->light + 1u : 0u;
        if (f->slow == F60_ROOM && f->known != 2u && !f->vain) f->next_us = 0;   // the measure sees this scene: what it says about the next one counts
        else if (f->slow == F60_ROOM && f->asks && f->known != 2u) f60_news(f, now);
        blind = f->hid >= F60_BLIND && f->known != 2u && (!f->vain || f->asks);
        if (f->row < F60_ROOM && !blind) { f->why = room ? F60_SOON : f->hid ? F60_HIDDEN : F60_SLOW; return 0; }
        if (now < (blind ? f->blind_us : f->next_us) && (blind || f->light < F60_BLIND || now - f->off_us < F60_MINUTE / 3u)) {
            f->why = (blind ? f->blinds : f->vain) >= F60_VAIN && !f->asks ? F60_NEVER : F60_PAUSE;
            return 0;
        }
        f60_enter(f, now, blind);
        f60_fresh(f); f->drain = 0;                                    // the queue of the pairs stays until it is known to matter, below
        return 1;
    }
    uint32_t own = in->dt_us > in->held_us ? in->dt_us - in->held_us : 0u, fast = pair - vb_us / 10u;   // 31.5 fps: under it nothing is won
    if (own > pair) own = pair;                                        // one hitch is no rate
    f->own_us = f->own_us ? (f->own_us * 7u + own) / 8u : own;
    f->per_us = f->per_us ? (f->per_us * 15u + in->dt_us) / 16u : in->dt_us;
    int waits = f->blind || f->own_us > f->from_us + vb_us / 8u;       // longer than under the pairs: that is no work of its own, the queue holds it
    f->good += f->per_us <= fast && f->good < F60_PROOF;
    if (f->fresh && (waits || f->per_us <= fast || f->from_us <= vb_us + vb_us / 8u)) { f->fresh = 0; f->row = 0u; f60_empty(f); f->fits = waits; }
    // A game that has shown its speed stays down to 30.4 fps: its pictures are at least as even as in the pairs there, and going to and fro is what is seen.
    // Not lower: at 30 a film or a menu with a limiter begins, and that fits the pairs better than the beat
    f->row = f->per_us > (f->good == F60_PROOF ? pair - vb_us / 32u : fast) || f->known == 2u ? f->row + 1u : 0u;
    if (f->drain && f->known != 2u && now - f->on_us < 10000000ull) f->row = 0u;   // judged when that queue is gone
    if (f->row < 60u) return 1;
    f60_left(f, now, vb_us);
    return 0;
}
// Force FG: does this game need generated frames at all? Once in half a second. The only sure answer is the game alone, so the first seconds are a look at it,
// and a game that makes 60 is left alone: no pass of ours, no buffer of ours in its queue. Generation starts when it stays under 57 for 3 s, or for a third
// of the time. A game that swings to and fro keeps it: the free way takes nothing from it at 60, and generation that comes and goes is what is seen.
typedef struct {
    int run, rest, look;             // it is asked; the game is left alone now; that is a look: 1 the first one, 2 one from under the pairs
    uint32_t n, low, up, ran;        // windows alone; those under 57 count two, the others take one back; in a row at 60 with FG; of generation since it began
    uint32_t need, calm, own10;      // so many under 57 bring generation back; so many at 60 end it; what the game made alone, fps x 10
    uint32_t line;                   // it is left alone from here on, fps x 10
} F60Rest;
typedef struct {
    int can, skip;                   // the free way can run; this window says nothing: a loading
    uint32_t fps10, alone10;         // the game's frames in this window; in a window without FG the governor has just made, 0: none
    int due;                         // a look is due (f60_look_due)
    uint32_t line10;                 // FROM60: the rate at which it is left alone, 0: 57.5
} F60RestIn;
#define F60_FULL    575u             // fps x 10 that count as 60
#define F60_LESS    570u
static inline int f60_rest(F60Rest *r, const F60RestIn *in)
{
    if (!in->can) { *r = (F60Rest){ 0 }; return 0; }
    if (!r->run) { r->run = r->rest = r->look = 1; r->need = 6u; r->calm = 4u; r->n = 0u; return 1; }
    const uint32_t line = r->line = in->line10 ? in->line10 : F60_FULL;
    int full = in->fps10 >= line && in->fps10 <= 750u;                 // over 75: a loading that spins
    if (r->rest) {
        if (in->skip || in->fps10 > 750u) return 1;
        if (++r->n < 2u && !(r->look == 2 && in->fps10 <= 320u)) return 1;   // half of that window was with FG. 30 in it: nothing held the game, that is all it makes
        r->low = in->fps10 < line - (F60_FULL - F60_LESS) ? r->low + 2u : r->low ? r->low - 1u : 0u;
        r->own10 = r->n <= 2u ? in->fps10 : (r->own10 + in->fps10) / 2u;
        if (r->look == 1 && r->n < 3u) return 1;
        if (r->look && r->own10 >= line) { r->look = 0; return 1; }
        if (!r->look && r->low < 2u * r->need) return 1;
        if (!r->look) r->calm = r->n >= 120u ? 4u : r->calm < 60u ? r->calm * 2u : 120u;   // 2 s. Rest that did not last a minute: twice as long, a minute at most
        r->rest = r->look = 0; r->ran = r->up = 0u;
        return 0;
    }
    r->ran++;
    r->up = full ? r->up + 1u : 0u;
    // FG costs it its 60: not again for 3 s, twice as long when generation did not last ten seconds, 24 s at most
    if (in->alone10 >= line) r->need = r->ran >= 20u ? 6u : r->need < 48u ? r->need * 2u : 48u;
    else if (r->up >= r->calm) r->need = 6u;
    else if (in->due) r->look = 2;
    else return 0;
    r->rest = 1; r->n = r->low = 0u;
    return 1;
}
// The verdict for the log.
static inline const char *f60_said(const Free60 *f)
{
    static const char *const say[] = { "free", "soon free", "as slow as its pairs", "held by the display, its own time is not known",
                                       "a pause after the last try", "no more tries, the last ones brought no frames" };
    return say[f->why];
}
