// FULL RATE (FPS lock 120, output at 100 / 120 Hz, frame generation on): does this game need generated frames at all?
//
// A game that makes the display's rate by itself would give away half of its own frames for generated ones. And the pairs hold a game, so what
// it can do alone is not seen under them. The only sure answer is the game alone: a look at it, 1.5 s without generated frames.
//   the first look      when generation is ready, or the value is chosen
//   it makes the rate   the game is left alone, until it stays under FULL_OUT for 3 s: then the pairs come, as ever
//   it does not         pairs, as ever
//   the next look       when the time the game needs per frame without our work (auto_mult.h alone_us) has fitted into one refresh for 2 s, and not
//                       before a pause is over: 4 s behind the first look, or behind a minute and more alone. A look for nothing, or a short
//                       stretch alone: 30 s, then 1, 2, 4, 8 minutes. 8 at once when the game made no more than half the display's
//                       rate alone: it has a limit of its own, and no measure under the pairs shows that
// So a menu at 120 and play at 45 cost one change each way, and a game with a limit at 60 a look of 1.5 s in 8 minutes.
#pragma once
#include <stdint.h>
#include "pace_policy.h"
#define FULL_LOW    6u          // windows of half a second
#define FULL_LOOK   3u          // the first one began with pairs, the next two are the measure
#define FULL_ROOM   4u
#define FULL_STAY   120u        // a stretch alone that lasted so long was right: a minute. With 10 s a scene around the two lines went to and fro for ever
#define FULL_SOON   8u
#define FULL_WAIT   60u
#define FULL_MOST   960u
typedef struct {
    int run, alone, look;       // it is asked; the game gets no generated frames now; that is a look, its answer is still open
    int known;                  // this look was asked for by the measure, it is not the first one
    uint32_t n, low;            // windows alone; in a row under FULL_OUT
    uint32_t room;              // windows with pairs in a row in which the game had room for a refresh
    uint32_t pause, wait;       // windows before the next look: how many, what is left of them
    uint32_t own10;             // what the game made alone, fps x 10
} FullRate;
typedef struct {
    int can, skip;              // the rule holds in this state; this window says nothing: a loading screen
    uint32_t hz, fps10;         // the output rate; the game's frames in this window
    uint32_t alone_us;          // time per frame it needs without generated frames, 0 = not measured
} FullIn;
// Once in half a second. 1: no generated frames.
static inline int full_rate_step(FullRate *f, const FullIn *in)
{
    if (!in->can) { *f = (FullRate){ 0 }; return 0; }
    if (!f->run) { f->run = f->alone = f->look = 1; return 1; }
    if (in->skip) return f->alone;
    if (!f->alone) {
        if (full_enough(in->fps10, in->hz)) { f->alone = f->known = 1; f->look = 0; f->n = f->low = 0u; return 1; }   // no pair leaves room for that: it runs alone already
        f->room = in->alone_us && (uint64_t)in->alone_us * in->hz * 16u <= 17000000u ? f->room + 1u : 0u;   // a refresh and a sixteenth
        if (f->wait) f->wait--;
        if (f->wait || f->room < FULL_ROOM) return 0;
        f->alone = f->look = f->known = 1; f->n = f->low = 0u;
        return 1;
    }
    if (in->fps10 > in->hz * 12u) return 1;                              // more than the display shows: a loading that spins
    f->n++;
    if (f->look) {
        if (f->n > 1u) f->own10 = f->n == 2u ? in->fps10 : (f->own10 + in->fps10) / 2u;
        if (f->n < FULL_LOOK) return 1;
        if (full_enough(f->own10, in->hz)) { f->look = 0; f->n = 0u; return 1; }
        if (!f->known) f->pause = FULL_SOON;                            // the first look says what the game shows now, nothing about what comes
        else if (f->own10 * 16u <= in->hz * 85u) f->pause = FULL_MOST;  // half the rate and a sixteenth
        else f->pause = f->pause < FULL_WAIT ? FULL_WAIT : f->pause * 2u < FULL_MOST ? f->pause * 2u : FULL_MOST;
    } else {
        f->own10 = in->fps10;
        f->low = full_no_more(in->fps10, in->hz) ? f->low + 1u : 0u;
        if (f->low < FULL_LOW) return 1;
        if (f->n >= FULL_STAY) f->pause = FULL_SOON;
        else f->pause = f->pause < FULL_WAIT ? FULL_WAIT : f->pause * 2u < FULL_MOST ? f->pause * 2u : FULL_MOST;
    }
    f->alone = f->look = 0; f->room = 0u; f->wait = f->pause;
    return 0;
}
