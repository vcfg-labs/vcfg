// FLIP ARGS: a game that numbers its flips from 1 << 32 (pure: no console API, no stdio). Compiled into main.c and, unchanged, into
// the host test (tools/tests/test_flip_args.py).
#pragma once
#include <stdint.h>

// Some games keep a thread that waits for the display and goes through the numbers of their flips (the flipArg of the submit) one by
// one. Our generated flip carries the number of the real one behind it. In 65 logged starts of such games with generation on that
// thread never asked for the display again after the first pair: it took about 200 MB a second until the memory was gone, and none lived
// for 15 s. The same games run for hours without generation. So they get no generated flips.
//
// The numbers tell them apart. Of 360 games whose flip argument is in the logs, 40 begin with exactly 1 << 32 and add 1 with every flip.
// The others begin with -1, 0, 1 or an id, or carry a clock below the frame number: (1 << 32) + a time, then (2 << 32) + another time.
// Those run well with generation, so the upper half alone says nothing: the first one has to be 1 << 32 and the next one that + 1.
//
// FA_FIRST is enough to hold generation back, from that flip on and in whatever state it is (a pair must not go out while we count);
// FA_SURE flips in a row make it final. A number that does not fit before that ends it at once.
#define FA_FIRST (1ll << 32)
#define FA_SURE  16u
#define FA_AGAIN 8u             // one number more often than that is no count, it is a constant
#define FA_TAG   "FLIP COUNT"   // g_inert_reason "INERT: SAFE FLIP COUNT", the log, LADDER step 5 (flip_count)

typedef struct {
    uint32_t run;      // flips in a row that fit; 0 = not such a game
    uint32_t again;    // the last one so many times more
    int64_t last;      // its number
} FlipArgs;

static inline int fa_on(const FlipArgs *f) { return __atomic_load_n(&f->run, __ATOMIC_ACQUIRE) != 0u; }
static inline int fa_sure(const FlipArgs *f) { return __atomic_load_n(&f->run, __ATOMIC_ACQUIRE) >= FA_SURE; }

// Every flip the game asks for, before anything of ours is decided for it. Returns 1 once: this flip has made it final.
static inline int fa_note(FlipArgs *f, int64_t arg)
{
    if (fa_sure(f)) return 0;                                  // final: a game that starts its count again is still the same game
    uint32_t n = 0u;
    if (arg != f->last) {
        n = arg == FA_FIRST ? 1u : f->run && arg == f->last + 1 ? f->run + 1u : 0u;
        f->again = 0u;
    } else if (f->run && ++f->again <= FA_AGAIN) return 0;     // the same flip once more: VideoOut had no place for it
    f->last = arg;
    __atomic_store_n(&f->run, n, __ATOMIC_RELEASE);
    return n == FA_SURE;
}
