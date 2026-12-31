// FLIP ONCE: a game that goes through the numbers of its flips (flip_args.h) hears of each of them once, generated frames or not.
//
// Why: our generated flip has the number of the real one behind it, so the game's queue gets that number twice (x3 / x4: three and four
// times), and the thread that walks from the number after the last one to the one of the event never arrives (GUESS, from the logs: no
// such title's code has been read; the switch is there to find out). Here the FIRST event of a number is the game's, and the repeats
// are kept back.
//
// Why the first and not the last: what a flip event tells a game is that the picture before it has left the screen, so its buffer is
// free. That is so when our generated picture comes on, one refresh before the game's own; the new buffer waits in the queue then and
// is not free under either reading. And nothing is missing when the pair gets no second flip (a full queue, the memory valve): the
// number has been heard. Keeping back the first one would hold the game's thread a refresh longer in every frame (a game with two
// buffers then runs at 24 instead of 30, two_buffer_test.h), and a dropped second flip would leave it waiting.
//
// GetFlipStatus tells the same story: from the first event of a number on that flip is the one on the screen, its buffer is the
// current one, its time is that of the first picture, count goes up by one per number, and what is pending is what the game has asked
// for since. Numbers from before the first pair are answered with the truth.
//
// Only for games that fa_on knows, and only when the switch LOG_DIR/flip_once is "1" and the game's own wait was found (flip_events.h).
// Pure: no console API, no stdio. Compiled into main.c and, unchanged, into tools/tests/test_flip_once.py.
#pragma once
#include <stdint.h>
#include "flip_args.h"

#define FO_RING   32u          // flips that are remembered, by number; more than any queue of the display holds
#define FO_QUEUES 8
#define FO_FILTER (-13)        // events of the video output
#define FO_FLIP   6u           // ... of a flip

typedef struct { volatile int64_t arg; volatile int32_t idx; volatile uint64_t time_us, tsc; } FoFlip;   // time_us 0 = not seen on the screen yet
typedef struct { volatile uint64_t key; volatile int64_t last; } FoQueue;                                  // key: 1 << 32 | queue; the number it heard last
typedef struct {
    FoFlip f[FO_RING];
    volatile int64_t sent;     // the number of the game's last flip, 0 = none
    volatile int64_t pair;     // the first number that went out with a generated flip, 0 = none yet
    volatile int64_t base;     // the display's count - number, as long as every flip was the game's
    volatile int base_ok;
    FoQueue q[FO_QUEUES];
} FlipOnce;

// The game's flip, before it goes to the display.
static inline void fo_sent(FlipOnce *o, int64_t arg, int32_t idx)
{
    FoFlip *e = &o->f[(uint64_t)arg % FO_RING];
    const int64_t was = __atomic_load_n(&o->sent, __ATOMIC_ACQUIRE);
    if (arg < was && __atomic_load_n(&o->base_ok, __ATOMIC_ACQUIRE))   // the numbers begin again: the count goes on
        __atomic_store_n(&o->base, o->base + was + 1 - arg, __ATOMIC_RELEASE);
    if (e->arg != arg || arg != was) {
        __atomic_store_n(&e->arg, 0, __ATOMIC_RELEASE);
        e->idx = idx;
        e->time_us = e->tsc = 0ull;
        __atomic_store_n(&e->arg, arg, __ATOMIC_RELEASE);
    }
    __atomic_store_n(&o->sent, arg, __ATOMIC_RELEASE);
}
static inline void fo_pair(FlipOnce *o, int64_t arg)   // this one gets a generated flip in front
{
    if (!__atomic_load_n(&o->pair, __ATOMIC_ACQUIRE)) __atomic_store_n(&o->pair, arg, __ATOMIC_RELEASE);
}

static inline uint64_t fo_first(volatile uint64_t *at, uint64_t v)   // the first value that was put there
{
    uint64_t none = 0ull;
    return !v || __atomic_compare_exchange_n(at, &none, v, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE) ? v : none;
}
// GetFlipStatus, as the display answered it. 1 = something was changed.
static inline int fo_status(FlipOnce *o, int64_t arg, uint64_t *count, uint64_t *time_us, uint64_t *tsc, int32_t *gcq, int32_t *pending, int32_t *buf)
{
    const int64_t pair = __atomic_load_n(&o->pair, __ATOMIC_ACQUIRE), sent = __atomic_load_n(&o->sent, __ATOMIC_ACQUIRE);
    if (arg < FA_FIRST || !sent) return 0;                       // nothing of the game's was shown yet, or a blank picture
    if (!pair || arg < pair || !__atomic_load_n(&o->base_ok, __ATOMIC_ACQUIRE)) {
        __atomic_store_n(&o->base, (int64_t)*count - arg, __ATOMIC_RELEASE);
        __atomic_store_n(&o->base_ok, 1, __ATOMIC_RELEASE);
        if (!pair) return 0;
    } else *count = (uint64_t)(__atomic_load_n(&o->base, __ATOMIC_ACQUIRE) + (arg > sent ? sent : arg));   // arg > sent: a picture from before the numbers began again
    const int64_t p = sent > arg ? sent - arg : 0;               // the generated ones in the queue are not the game's
    *pending = (int32_t)(p > 16 ? 16 : p);
    if (*gcq > *pending) *gcq = *pending;
    FoFlip *e = &o->f[(uint64_t)arg % FO_RING];
    if (__atomic_load_n(&e->arg, __ATOMIC_ACQUIRE) != arg) return 1;
    *buf = e->idx;
    *time_us = fo_first(&e->time_us, *time_us);
    *tsc = fo_first(&e->tsc, *tsc);
    return 1;
}

static inline volatile int64_t *fo_queue(FlipOnce *o, uint64_t eq)   // the upper half of a queue is not always clean (avtrace_voev.h)
{
    const uint64_t key = 1ull << 32 | (uint32_t)eq;
    for (int i = 0; i < FO_QUEUES - 1; i++) {
        uint64_t is = __atomic_load_n(&o->q[i].key, __ATOMIC_ACQUIRE);
        if (!is && __atomic_compare_exchange_n(&o->q[i].key, &is, key, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) is = key;
        if (is == key) return &o->q[i].last;
    }
    return &o->q[FO_QUEUES - 1].last;                            // more queues than any game has: the last place is for all of them
}
// A flip event (data = time : 12 | how many since the last one : 4 | number : 48). 1 = the game gets it, with the number of ITS flips in
// the four bits; 0 = it has heard of this one.
static inline int fo_event(volatile int64_t *last, int64_t *data)
{
    const int64_t arg = *data >> 16;
    if (arg < FA_FIRST) return 1;                                // a blank picture, or a flip from before the count
    int64_t was = __atomic_load_n(last, __ATOMIC_ACQUIRE), n;
    do {
        if (arg == was) return 0;
        n = was >= FA_FIRST && arg > was ? arg - was : 1;
    } while (!__atomic_compare_exchange_n(last, &was, arg, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE));
    if (n > 15) n = 15;
    *data = (int64_t)(((uint64_t)*data & ~0xF000ull) | (uint64_t)n << 12);
    return 1;
}
