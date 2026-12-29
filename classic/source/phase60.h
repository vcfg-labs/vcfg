// PHASE60: a 60 Hz output, pairs of two refreshes, and a game that is held because it is faster than they are: when its next frame starts (pure: no
// console API, no stdio). Compiled into main.c and, unchanged, into the host tests (tools/tests/cadence_rig.py, test_phase60.py).
#pragma once
#include <stdint.h>
#include "pace_resync.h"

// Such a game waits 33.4 ms less its own time in every frame, and where it waits was drawn by lot at each start: before the submit, where the finished
// frame gets old, or behind it, where the next one only starts later. The refresh its submit just missed or just caught came on top (logs of CUSA05571,
// 16 starts: 48 to 66 ms from the hand-over to the screen in the same scene). Here all of it is behind the submit, and a frame starts as late as it safely
// can: `lead` before the refresh of its generated frame.
//  - What a frame needs is measured in one piece, from its start to the finished canvas, and the latch of VideoOut: the game's own time, its work on the
//    GPU and the canvas. The two waits that are there only because it was early do not count: for the canvas before it (phase60_room), and of its canvas for
//    the generated buffer, which is on the screen until a refresh before its own. Started later by d a frame is done later by d at most, so the need of the
//    slowest one and a little more is a safe lead.
//  - The slowest of the last PACE_SPARE_RUN pairs (30 s) counts, and nothing gets shorter before so many have been seen: with fewer a long frame now and
//    then is forgotten before the next one comes (pace_resync.h PaceSpare, 150 made-up games of 10 minutes).
//  - It is never longer than 2.75 refreshes: the way of before gave 3 at the most, and a rough game would be later on the screen for a few late pairs less.
//    A frame that needs more than that is late either way and says nothing; where more than one in ten does, the scene is heavy, and the head start goes up
//    to what SUBMIT FIRST gives, 4.
//  - A pair that is late, and would have been in time without our hold, is a loss of ours. The head start covers it at once, and what counts is twice as long from
//    there on, up to PACE_SPARE_RUN_MAX pairs. So many without one, and without one that only the long memory has caught, and it is 30 s again.
//  - It gets shorter by a quarter of a refresh in a second: a frame of the game takes 0.14 ms longer then, which nobody sees. The pairs stay on their
//    refreshes all the while.
//  - The screen has the last word: a pair it has shown in time was done in time, whoever saw it late (the monitor thread wakes up to 16 ms late in some games).
// Where it steps aside, and the game has the way of before:
//  - Every frame waits for the canvas before it here, so every frame pays for one. With 33 to 37 ms on the GPU that is 20 + 20, where the way of before
//    leaves every second canvas out and the game keeps its 30. More than one pair in 20 that has waited for a canvas and takes three refreshes: aside for 30 s,
//    twice as long each time.
//  - The frames of a game may start by something else than our release: a main loop with a limiter of its own that hands them to a thread for the submits,
//    and that thread is the one we hold. A later release makes nothing younger there, the frames only wait longer (p60_no_use).
// Such a thread has another trouble with a hold: what has gathered in front of it in a stall never gets through at the pace of the display. 30 to 50 ms more
// until a frame is seen, and the state in which such a game dies of a hold (pace_policy.h OWN PACE). So behind a stall the next frames go out as they come,
// alone, or the queue of the display would hold them. Were two and more ready at once, and the ones behind them come at 30 with nothing left in that queue,
// then this is such a game: aside to the end of the start (p60_let). Was it one alone, but in less than a millisecond, hardly a frame's work, it may be a menu
// too: aside for 30 s, twice as long each time, and looked at again behind it. Without a stall they gather too, when that limiter is a little faster than the display (1/30 s against 33.37 ms):
// the time from our release to the hand-over falls to next to nothing over a minute. Where it has done that the first frames are let go once more, two
// minutes after the last time, then four, eight and sixteen.
#define P60_LATCH  1550u        // us, main.c PLL_LATCH_US: a flip has to be ready so long before its refresh
#define P60_PARTS  8u           // the slowest frame of each eighth of the pairs that count
#define P60_STOP   3u           // refreshes: no wait of ours is longer
#define P60_TOP4   11u          // the longest head start, in quarters of a refresh
#define P60_MOST   4u           // ... and in a heavy scene, refreshes: that of SUBMIT FIRST. A frame that needs more cannot make 30, nothing holds it
#define P60_TENTH  10u          // one frame in ten ...
#define P60_HEAVY  30u          // ... and three times that: a heavy scene
#define P60_LONG   20u          // one pair in 20 of three refreshes ...
#define P60_ASIDE  120u         // ... and six times that: aside
#define P60_ASIDE_US 30000000ull
#define P60_LET    11u          // frames that are not held behind a stall: what a game queues, the time its flips take, and ...
#define P60_NOWORK 1000u        // us
#define P60_BEAT   3u           // ... so many at 30 show its limiter
#define P60_FAST   5u           // so many that were ready at once: more than a game queues, nothing of its own holds this one
#define P60_THIN   2000u        // us
#define P60_AGAIN  3600u        // frames, 2 minutes: 34 us in each of them are more than two frames that wait. Sooner it would find one, and that proves nothing
#define P60_BLIND  4u           // so many behind them say nothing about the need: the flips of those are still in the queue
typedef struct {
    int64_t lead;                   // us; 0: not started
    int64_t most[P60_PARTS];        // the longest need of each eighth
    uint32_t n, part, seen, run;    // pairs in the running eighth, which one; pairs seen, up to a run; how many count
    uint32_t fails, calm;           // our losses; pairs since the last one
    uint32_t over; int heavy;       // frames that need more than P60_TOP4: up by P60_TENTH for each, down by one for each other
    uint32_t behind;                // so many frames to come wait for such a one: their need is its own
    int64_t extra;                  // us more, for pairs that were done in time by our measure and came late all the same
    // the frame under way
    uint64_t rel, rel_was;          // the start of the next frame; of this one
    uint64_t sub, shown;            // its submit, 0: no pair or known already; the refresh its real frame is due on
    int64_t room;                   // from its start to the refresh of its generated frame
    uint32_t held, held_was, frame; // how long we held the next one before its start; this one
    int in_time;                    // the pair before was done in time
    uint64_t done, due;             // its canvas, as the thread that flips has seen it, 0: not yet; when the frame under way was to start
    // aside
    uint64_t aside;                 // until then the way of before has the game, ~0: to the end of the start
    uint32_t slow, tries;           // up by P60_LONG for each pair of three refreshes, down by one for each other; how often it was aside
    uint32_t let, quick, beat, blind;   // so many frames to come are not held; those that were ready at once; those at 30 behind them; so many are not measured
    uint64_t handed;                // the hand-over of the frame before
    int nowork, maybe, ask;         // one of the first came in less than P60_NOWORK; that has put it aside once, the next look comes after 30 s; a stall or a loading screen: that is to be done as soon as it is over
    int32_t own, own_top; uint32_t since, looks;   // release -> hand-over, smoothed; its longest since the last look with p60_let; frames since then; such looks without a stall
    int32_t mark_own; int64_t mark; uint32_t idle;   // p60_no_use: that time and the head start at the last step; steps in a row
} Phase60;
static inline int64_t p60_top(const Phase60 *p, uint32_t vb_us) { return p->heavy ? (int64_t)P60_MOST * vb_us : (int64_t)P60_TOP4 * vb_us / 4; }
static inline int64_t p60_want(const Phase60 *p, uint32_t vb_us)   // an eighth of a refresh is what PaceSpare leaves as well
{
    int64_t m = 0;
    for (uint32_t i = 0; i < P60_PARTS; i++) if (p->most[i] > m) m = p->most[i];
    const int64_t max = p60_top(p, vb_us);
    m += vb_us / 8u + p->extra;
    return m < max ? m : max;
}
static inline int64_t p60_lately(const Phase60 *p)              // the longest need of the last PACE_SPARE_RUN pairs, however many count
{
    int64_t m = 0;
    for (uint32_t i = 0; i <= P60_PARTS * PACE_SPARE_RUN / p->run && i < P60_PARTS; i++) {
        const int64_t x = p->most[(p->part + P60_PARTS - i) % P60_PARTS];
        if (x > m) m = x;
    }
    return m;
}
static inline void p60_fail(Phase60 *p)
{
    p->fails++; p->calm = 0u;
    if (p->run < PACE_SPARE_RUN_MAX) p->run *= 2u;
}
// The pair under way is done, waits_us: the two waits of it. Returns 1 when it is late because of us.
static inline int p60_note(Phase60 *p, uint64_t done_us, uint32_t waits_us, uint32_t vb_us)
{
    const int64_t all = (int64_t)(done_us + P60_LATCH - p->rel_was), over = all - p->room, need = all > (int64_t)waits_us ? all - waits_us : 0;
    const int old = need <= (int64_t)(P60_TOP4 * vb_us / 4u);   // no more than the way of before had for it
    p->sub = 0u;
    p->in_time = over <= 0;
    if (!p->run) p->run = PACE_SPARE_RUN;
    if (!old) p->over = p->over + P60_TENTH < 2u * P60_HEAVY ? p->over + P60_TENTH : 2u * P60_HEAVY;
    else if (p->over) p->over--;
    p->heavy = p->over >= P60_HEAVY || (p->heavy && p->over);
    if (!old) p->behind = 2u;
    if (!p->heavy && (!old || p->behind)) { p->behind -= old; return 0; }
    if (p->run > PACE_SPARE_RUN && need > p60_lately(p) + (int64_t)(vb_us / 8u)) p->calm = 0u;
    if (++p->n > p->run / P60_PARTS) { p->n = 1u; p->part = (p->part + 1u) % P60_PARTS; p->most[p->part] = 0; }
    if (need > p->most[p->part]) p->most[p->part] = need;
    p->seen += p->seen < PACE_SPARE_RUN;
    if (old && over > 0 && over <= (int64_t)p->held_was) { p60_fail(p); return 1; }
    if (++p->calm >= PACE_SPARE_RUN_MAX) { p->calm = p->tries = 0u; p->run = PACE_SPARE_RUN; p->extra = 0; }
    return 0;
}
// Its canvas has been seen done, or not yet at `now`, in the wait behind it: is it late, the head start covers that at once. The next hook has the whole measure.
static inline void p60_early_look(Phase60 *p, uint64_t now_us, uint32_t vb_us)
{
    const int64_t all = (int64_t)(now_us + P60_LATCH - p->rel_was), max = p60_top(p, vb_us);
    if (all <= p->room || all > max) return;
    if (all + (int64_t)(vb_us / 8u) > p->lead) p->lead = all + vb_us / 8u < max ? all + vb_us / 8u : max;
}
// A pair that was done in time, and its real frame came a refresh late: the measure is too short.
static inline void p60_slipped(Phase60 *p, uint32_t vb_us)
{
    p->extra = p->extra + vb_us / 16u < vb_us / 4u ? p->extra + vb_us / 16u : vb_us / 4u;
    p60_fail(p);
}
static inline void p60_aside(Phase60 *p, uint64_t now_us)
{
    p->aside = now_us + (P60_ASIDE_US << p->tries);
    if (p->tries < 3u) p->tries++;
}
// The real frame of a pair has come a refresh late behind a wait for a canvas, or not. Returns 1 when that is too often: aside from now_us on.
static inline int p60_long(Phase60 *p, int late, uint64_t now_us)
{
    p->slow = late ? p->slow + P60_LONG : p->slow - (p->slow != 0u);
    if (p->slow < P60_ASIDE) return 0;
    p->slow = 0u;
    p60_aside(p, now_us);
    return 1;
}
// Once a frame: own_us from our release to its hand-over, empty: the real frame before it is on the screen or next. p->let is set where the next one is
// not to be held. Returns 2: a game that limits itself, and its frames have been waiting for the thread that flips, 1: it may be one.
static inline int p60_let(Phase60 *p, int stall, int load, uint64_t handed_us, uint32_t own_us, int empty, uint32_t vb_us)
{
    const uint64_t dt = handed_us - p->handed;
    int queue = 0;
    p->handed = handed_us;
    p->ask |= stall || load;
    if (p->let) {
        p->let--;
        if (own_us < vb_us) { p->beat = 0u; p->nowork |= own_us < P60_NOWORK; if (++p->quick >= P60_FAST) p->let = 0u; }
        else if (!p->quick) p->let = 0u;                       // the first one was not ready: nothing has waited
        else {
            p->beat = empty && dt + vb_us / 4u > 2u * vb_us && dt < 2u * vb_us + vb_us / 4u ? p->beat + 1u : 0u;
            if (p->beat >= P60_BEAT) { p->let = 0u; queue = p->quick >= 2u ? 2 : p->nowork; p->maybe |= queue; }
        }
    }
    if (++p->since >= (p->maybe ? PACE_SPARE_RUN : P60_AGAIN << p->looks) && p->own < (int32_t)P60_THIN && p->own_top - p->own > (int32_t)(vb_us / 4u)) { p->ask = 1; p->looks += p->looks < 3u; }
    if (load) p->let = 0u;
    else if (p->ask) { p->ask = 0; p->let = P60_LET; p->quick = p->beat = p->since = 0u; p->own_top = p->nowork = 0; }
    if (p->let) p->blind = P60_BLIND + 1u;
    else if (p->blind) p->blind--;
    return queue;
}
// While the head start comes down: does the time from our release to the hand-over fall with it? Then the frame starts by something else than our release (the
// limiter of a main loop, the display) and has only waited less for this thread. In any other game the two have nothing to do with each other, but a scene that
// gets lighter takes both down, so it has to be seen in three steps of a quarter of a refresh, one behind the other: half of the way each time.
// Not over two refreshes: a game of two buffers waits for one of them to leave the screen, and there our release only begins to count.
static inline int p60_no_use(Phase60 *p, uint32_t own_us, uint32_t vb_us)
{
    p->own = p->own ? p->own + ((int32_t)own_us - p->own) / 16 : (int32_t)own_us;
    if (p->own > p->own_top) p->own_top = p->own;
    if (!p->mark || p->lead > p->mark || p->lead > 2 * (int64_t)vb_us) { p->mark = p->lead; p->mark_own = p->own; p->idle = 0u; return 0; }
    if (p->mark - p->lead < (int64_t)(vb_us / 4u)) return 0;
    p->idle = 2 * (int64_t)(p->mark_own - p->own) >= p->mark - p->lead ? p->idle + 1u : 0u;
    p->mark = p->lead; p->mark_own = p->own;
    return p->idle >= 3u;
}
// The measure begins again, as at the start. What was learnt about the game itself stays (aside, how long is remembered).
static inline void p60_forget(Phase60 *p)
{
    p->lead = p->mark = 0; p->n = p->part = p->seen = p->over = p->behind = p->slow = p->let = 0u; p->heavy = p->own = p->own_top = 0; p->shown = 0ull;
    for (uint32_t i = 0; i < P60_PARTS; i++) p->most[i] = 0;
}
// Once a frame: the head start goes to what is wanted, up at once, down slowly.
static inline void p60_step(Phase60 *p, uint64_t dt_us, uint32_t vb_us)
{
    const int64_t want = p60_want(p, vb_us);
    if (!p->lead) return;
    if (want > p->lead) p->lead = want;
    else if (p->seen >= PACE_SPARE_RUN) {
        const int64_t down = (int64_t)vb_us * (int64_t)(dt_us < PACE_FIRST_GAP ? dt_us : 0u) / 4000000;
        p->lead -= p->lead - want < down ? p->lead - want : down;
    }
}
