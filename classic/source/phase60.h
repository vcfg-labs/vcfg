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
//  - It is never longer than the way of before was, 3 refreshes, or a rough game would be later on the screen for a few late pairs less. A frame that needs
//    more is late either way and says nothing; where more than one in ten does, the scene is heavy, and the head start goes up to what SUBMIT FIRST gives, 4.
//  - A pair that is late, and would have been in time without our hold, is a loss of ours. The head start covers it at once, and what counts is twice as long from
//    there on, up to PACE_SPARE_RUN_MAX pairs. So many without one, and without one that only the long memory has caught, and it is 30 s again.
//  - It gets shorter by a quarter of a refresh in a second: a frame of the game takes 0.14 ms longer then, which nobody sees. The pairs stay on their
//    refreshes all the while.
#define P60_LATCH  1550u        // us, main.c PLL_LATCH_US: a flip has to be ready so long before its refresh
#define P60_PARTS  8u           // the slowest frame of each eighth of the pairs that count
#define P60_OLD    3u           // refreshes from the start of a frame to its generated one with the hold before the submit
#define P60_MOST   4u           // ... and with SUBMIT FIRST. A frame that needs more cannot make 30, nothing holds it
#define P60_TENTH  10u          // one frame in ten ...
#define P60_HEAVY  30u          // ... and three times that: a heavy scene
typedef struct {
    int64_t lead;                   // us; 0: not started
    int64_t most[P60_PARTS];        // the longest need of each eighth
    uint32_t n, part, seen, run;    // pairs in the running eighth, which one; pairs seen, up to a run; how many count
    uint32_t fails, calm;           // our losses; pairs since the last one
    uint32_t over; int heavy;       // frames that need more than P60_OLD: up by P60_TENTH for each, down by one for each other
    uint32_t behind;                // so many frames to come wait for such a one: their need is its own
    int64_t extra;                  // us more, for pairs that were done in time by our measure and came late all the same
    // the frame under way
    uint64_t rel, rel_was;          // the start of the next frame; of this one
    uint64_t sub, shown;            // its submit, 0: no pair or known already; the refresh its real frame is due on
    int64_t room;                   // from its start to the refresh of its generated frame
    uint32_t held, held_was, frame; // how long we held the next one before its start; this one
    int in_time;                    // the pair before was done in time
} Phase60;
static inline int64_t p60_want(const Phase60 *p, uint32_t vb_us)   // an eighth of a refresh is what PaceSpare leaves as well
{
    int64_t m = 0;
    for (uint32_t i = 0; i < P60_PARTS; i++) if (p->most[i] > m) m = p->most[i];
    const int64_t max = (p->heavy ? P60_MOST : P60_OLD) * vb_us;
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
    const int old = need <= (int64_t)(P60_OLD * vb_us);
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
    if (++p->calm >= PACE_SPARE_RUN_MAX) { p->calm = 0u; p->run = PACE_SPARE_RUN; p->extra = 0; }
    return 0;
}
// Its canvas has been seen done, or not yet at `now`, in the wait behind it: is it late, the head start covers that at once. The next hook has the whole measure.
static inline void p60_early_look(Phase60 *p, uint64_t now_us, uint32_t vb_us)
{
    const int64_t all = (int64_t)(now_us + P60_LATCH - p->rel_was), max = (p->heavy ? P60_MOST : P60_OLD) * vb_us;
    if (all <= p->room || all > max) return;
    if (all + (int64_t)(vb_us / 8u) > p->lead) p->lead = all + vb_us / 8u < max ? all + vb_us / 8u : max;
}
// A pair that was done in time, and its real frame came a refresh late: the measure is too short.
static inline void p60_slipped(Phase60 *p, uint32_t vb_us)
{
    p->extra = p->extra + vb_us / 16u < vb_us / 4u ? p->extra + vb_us / 16u : vb_us / 4u;
    p60_fail(p);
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
