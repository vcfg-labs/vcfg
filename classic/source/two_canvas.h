// TWO CANVASES: may the canvas of this frame go behind one that still waits on the GPU?
// A game that is not held on its submit thread (submit_hold 1) keeps a frame or two in the GPU's queue. The canvas of the frame before is
// not slow then, it only stands behind the game's own work, and every frame that finds it unfinished went without a generated one. The ring
// runs in order, so a second canvas may be sent behind the first; never a third. Not for a game that is held (cv_two_free).
// The queue may be one refresh too long for nothing (a stall left it so): every canvas goes behind one and each of them makes the GPU wait for its
// buffer. One pair is left out, all pictures are a refresh younger from then on. When it comes back at once the next one takes longer.
// A full GPU (the canvases go behind each other, it hardly ever waits, the game's frames take longer than a pair is shown) is only counted. There
// was a pause for it, one canvas at a time for 8 s and longer, so that the budget governor saw skipped frames. 94 % of all skips lay in it (console
// 2026-12-28 CUSA04529); on the cadence rig it cost 10 to 13 real pictures a second for up to 3 frames of the game. The governor weighs the
// lateness of the game and lost pictures itself now (canvas_live.h PICTURES), and a step of the tier ended the pause: the new tier looked better than it
// was, to and fro every 40 s.
// No libc and no main.c state here: tools/tests/cadence_rig.py runs the same code.
#pragma once
#include <stdint.h>
#define TC_SPARE_US 1000u        // waits this long for its buffer, every time: the GPU has time to spare
#define TC_RUN 60u               // canvases in a row like that before one pair is left out, 2 s at 30 fps
#define TC_RUN_MAX 2048u
#define TC_WIN 48u               // canvases looked at for a full GPU
#define TC_FULL_US 1000u         // on average less than this, and frames longer than a pair by 1/64: full
enum { TC_ONE = 0, TC_GO = 1, TC_LEAVE = 2 };   // as without the flag; send it behind; leave this pair out
typedef struct {
    uint32_t run;                // canvases in a row that went behind one and made the GPU wait TC_SPARE_US or more
    uint32_t need, since;        // that many for a pair left out; canvases since the last such pair
    uint32_t n, behind, sum, dt; // the window for a full GPU: canvases, those behind one, the waits and the game's frame times, us
    uint32_t sent, left, full, lost;   // for the log: canvases sent behind one, pairs left out, windows with a full GPU, labels that never came
} TwoCanvas;

// Another load (the governor's tier): what was found before does not hold.
static inline void tc_again(TwoCanvas *d) { d->run = d->n = d->behind = d->sum = d->dt = 0u; }
// A canvas is through: did it go behind another one, how long did the GPU wait for its buffer, how long did the game's frame take.
static inline void tc_done(TwoCanvas *d, uint32_t behind, uint32_t wait_us, uint32_t dt_us)
{
    if (d->since < 0xffffffffu) d->since++;
    d->run = behind && wait_us >= TC_SPARE_US ? d->run + 1u : 0u;
    if (dt_us > 100000u) return;                       // a stall says nothing about the load
    d->n++; d->behind += behind != 0u; d->dt += dt_us;
    d->sum += wait_us < 100000u ? wait_us : 100000u;
}
// Before a canvas, when the one before still waits. pair_us: how long a pair is on the screen.
static inline int tc_ask(TwoCanvas *d, uint64_t now_us, uint32_t pair_us)
{
    (void)now_us;
    if (d->n >= TC_WIN) {
        d->full += d->behind * 3u >= d->n && d->sum < d->n * TC_FULL_US && d->dt > d->n * (pair_us + pair_us / 64u);
        d->n = d->behind = d->sum = d->dt = 0u;
    }
    uint32_t need = d->need ? d->need : TC_RUN;
    if (d->run >= need) {
        if (d->left) need = d->since < 2u * need ? need * 2u : need / 2u;
        d->need = need < TC_RUN ? TC_RUN : need > TC_RUN_MAX ? TC_RUN_MAX : need;
        d->run = d->since = 0u;
        d->left++;
        return TC_LEAVE;
    }
    d->sent++;
    return TC_GO;
}
