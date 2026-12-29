// FROM60 (flag file LOG_DIR/from60, off without it), 60 Hz output: a game that frame 120 took for a native 60, by its menu or its logo, and that plays
// at 35 to 51 fps. The rate class had a hole there: over 48 a game of 60, under 40 a game of 30, between them nothing, so no late start and no way
// back from native 60 (fg60) for as long as it played like that. Players' records of 2.38, base console, 1080p: 5.5 hours between 35 and 48 fps in
// starts refused as native 60 or left by fg60, some of them there for most of their time (CUSA34386, CUSA16746, CUSA33387, CUSA00265).
//
// What it gets is what Force FG gives at 60 Hz (free60.h): its own frames, and a generated one in every gap. A true 60 is left alone (f60_rest), and
// f60_rest is the only one that asks. That takes a base PS4, SubmitAndFlip and a second buffer of 8 MB, which mids_live.h takes while the game runs, and
// only for a game that has been seen under the line. A game is under a line when it has been so for the 8 s of the late start: the
// smoothed rate under it and no window of half a second over it.
//
// The line is 52 (FR60_FILL_X10), not the 57 of Force FG: nobody has asked for generated frames here, so they have to pay. The canvas and the beat cost a game
// some of its own frames, and from 53 on more than the pictures it gains, whatever holds it (cadence rig, own frames lost / pictures gained):
//   alone          57        55        53        52        50        48        44
//   by its GPU     11.9/2.9  10.1/4.9  8.1/6.9   7.0/7.9   6.4/9.9   6.5/11.9  6.8/15.9
//   by its CPU     6.3/2.9   9.0/4.9   10.9/6.9  12.0/7.9  10.1/9.9  12.9/11.9 14.1/15.9
// A game with two buffers can lose more than that (51 alone: 34.7 + 5.8). So the first seconds are compared with the look before them (fr60_pays), and one
// that loses more than it gains is left alone from 45 on.
//
// Generation waits for that buffer (fr60_wait). In 9 of 26 late starts of players there was no memory for it. Then only pairs are left:
//  - 45 is the line for them, by the same count: at 45 alone 30 + 30 cost 15 of the game's own frames and show 15 more, at 47 it is 17 for 13.
//  - They hold a game at 30, and nothing tells that it could make 60 again: a heavy scene of 8 s kept a true 60 at 30 + 30 to the end of the start.
//    So the pairs of a start that was a native 60 once pause for a second, as cls60.h does it for the classic engine: after 4 s, a minute later, then
//    after twice the time each, 8 minutes at most, 2 for a game that has shown more than 33 fps, no limiter. One that makes 53 is let go by the rules
//    there are.
// The same line holds where the free way can run and does not pay: also for an engine that averages its clock, and after tries in vain (free60_rest).
#ifndef FROM60_H
#define FROM60_H
#include <stdint.h>

#define FR60_LINE_X10 450u     // for pairs
#define FR60_FILL_X10 520u     // for the free way
#define FR60_FREE_X10 330u
#define FR60_KEEP_X10 530u     // main.c FG60_KEEP_X10: at this rate fg60 calls it a 60
#define FR60_WAIT_WINS 10      // windows of 0.5 s: the setting stands 0.7 s, memory is taken, registered between two flips

// One rate window of 0.5 s: the row of windows under the line, 0 when this one breaks it (60, a loading that stands or spins).
static inline int fr60_win(int wins, uint32_t smooth10, uint32_t raw10, uint32_t line10)
{
    const uint32_t top = line10 < FR60_KEEP_X10 ? FR60_KEEP_X10 : line10 + 5u;
    return smooth10 >= 120u && smooth10 < line10 && raw10 >= 120u && raw10 < top ? wins + 1 : 0;
}
// Set up, and not a frame generated yet: the free way (it can run), pairs, or the game goes on as a native 60. left: windows to wait
enum { FR60_WAIT, FR60_FREE, FR60_PAIRS, FR60_ALONE };
static inline int fr60_wait(int *left, int can, int refused, uint32_t smooth10)
{
    if (!can && !refused && --*left > 0) return FR60_WAIT;
    *left = 0;
    return can ? FR60_FREE : smooth10 < FR60_LINE_X10 ? FR60_PAIRS : FR60_ALONE;
}
// The free way against the game alone, windows of 0.5 s, all fps x 10: -1 does not pay, 1 pays, 0 not known yet. The first two seconds are not counted.
typedef struct { uint32_t n, real, gens; } Fr60Pay;
static inline int fr60_pays(Fr60Pay *p, uint32_t own10, uint32_t raw10, uint32_t gens)
{
    if (++p->n <= 4u) { p->real = 0u; p->gens = gens; return 0; }
    p->real += raw10;
    if (p->n < 12u) return 0;
    const uint32_t real10 = p->real / 8u, shown10 = real10 + (gens - p->gens) * 10u / 4u;
    p->n = 4u; p->real = 0u; p->gens = gens;
    return own10 > real10 && shown10 + real10 + 5u < 2u * own10 ? -1 : 1;   // lost: own - real, gained: shown - own
}
// Is it a 60 again? The rule there is waits for 52.5 fps with a canvas in every frame, and a 60 near its GPU limit does not get there: 16 ms of its own and 1.3 ms of the
// canvas are no refresh any more, so behind a heavy scene it stood at 51 + 9 to the end of the start (cadence rig; with two buffers at 41 + 9, from 14.5 ms on). The governor does
// not tell: it looks at the game without FG once, in the scene that began it. More than 46 with FG is what games of 54 and more make, and gaps that stay open are the sign
// with two buffers: then a look, 10 s behind the start of generation at the earliest, behind twice the time after each that changed nothing, 4 minutes at most, and at once when the
// game has become a quarter faster since.
#define FR60_NEAR_X10 465u
#define FR60_OPEN_X10 565u
#define FR60_LOOK_WINS 20u
typedef struct { uint32_t wait, gens, real, all, low; } Fr60Again;   // low: the slowest since the last look
static inline int fr60_again(Fr60Again *a, int on, int anew, uint32_t ran, uint32_t raw10, uint32_t gens)   // once a window; ran: windows since generation began; anew: it is left alone, or cannot run
{
    const uint32_t made10 = (gens - a->gens) * 20u;
    a->gens = gens;
    if (anew || !a->wait) { a->wait = FR60_LOOK_WINS; a->low = 0u; }
    if (!on) { a->real = a->all = 0u; return 0; }
    a->real = a->real ? (a->real * 7u + raw10) / 8u : raw10;
    a->all = a->all ? (a->all * 7u + raw10 + made10) / 8u : raw10 + made10;
    if (!a->low || a->real < a->low) a->low = a->real;
    if (ran < FR60_LOOK_WINS || (a->real < FR60_NEAR_X10 && a->all >= FR60_OPEN_X10) || (ran < a->wait && a->real * 4u < a->low * 5u)) return 0;
    a->wait = a->wait < 240u ? a->wait * 2u : 480u;
    a->low = a->real;
    return 1;
}
#endif
