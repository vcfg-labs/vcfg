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
enum { TC_ONE = 0, TC_GO = 1, TC_LEAVE = 2, TC_KEEP = 3 };   // as without the flag; send it behind; leave this pair out; the same, but the next frame gets what it needs (canvas_live.h cv_keep_only)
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

// A HELD GAME (flag LOG_DIR/two_held). Its frames are let go one per pair, so a GPU that needs a little more than a pair for a frame and a canvas falls
// behind, and one at a time leaves out every third or fourth pair for it, and the frame behind that one is a copy (console 2026-12-30 CUSA10249: 14 of
// 60). With a second canvas behind the first all pairs are made, a refresh later; but nothing slows such a game down when the GPU is too full, only the
// refreshes its own frames miss. So it is reckoned how far the GPU is ahead of the display, in its own time: a canvas that has waited for its buffer
// began to write a refresh before its own; from there on a frame has a pair's time, and what it takes more is lost. Two frames on, the one that is
// to be sent would be late: its pair is left out, which gives back the time of a canvas, and the game loses no refresh of its own.
#define TC_AHEAD_US 2500u        // that much has to be left, a frame of a game is not like the one before
#define TC_BLIND     2u          // canvases sent behind one without knowing it
#define TC_BLIND_AGAIN 60u       // ... and so many frames later once more
#define TC_KEEP_MOST 6u          // pairs left out in a row that hand something on
#define TC_REST      120u        // so many times one at a time then
#define TC_WAITED_US 50u         // less is the time between two stamps, not a wait
typedef struct {
    int64_t ahead;               // us from the end of the last finished canvas to the refresh of its picture
    uint64_t end;                // when that was, the GPU's clock, us; 0: none yet
    uint32_t seq, known, work;   // its frame; ahead is measured; the longest a frame and its canvas took of late, us
    uint32_t own, blind, row;    // the last canvas with a picture, us; canvases sent while it was not known; pairs left out in a row
    uint32_t rest;               // one at a time for so many asks
    uint32_t alone, late;        // the last frame asked for; the last one that began a row
    uint32_t kept;               // for the log: pairs left out this way
} TwoHeld;
// A canvas is through. behind: it went behind another one, so the GPU was never idle. picture: it made one. own_us: what it took without the wait, tail_us: from
// the end of the wait on.
static inline void th_done(TwoHeld *h, uint32_t seq, uint64_t end_us, uint32_t wait_us, uint32_t own_us, uint32_t tail_us, int behind, int picture, uint32_t vb_us)
{
    const uint32_t n = seq - h->seq;
    const uint64_t took = end_us - h->end;
    const int row = h->end && end_us > h->end && n && n <= 4u && took < 200000u;
    if (picture) h->own = own_us;
    if (picture && wait_us >= TC_WAITED_US) { h->ahead = (int64_t)vb_us - tail_us; h->known = 1u; }
    else if (row && h->known) {
        h->ahead += (int64_t)(2u * n * vb_us) - (int64_t)took;
        while (h->ahead < 0) h->ahead += vb_us;                  // it came a refresh later, and so do all behind it
        if (h->ahead > (int64_t)(2u * vb_us)) h->ahead = 2u * vb_us;
    } else h->known = 0u;
    if (!h->known && picture && h->late == seq) { h->ahead = vb_us / 2u; h->known = 1u; }
    if (row && n == 1u && behind && picture) {
        const uint32_t w = took > wait_us ? (uint32_t)took - wait_us : 0u;
        h->work = w > h->work ? w : h->work - (h->work - w) / 8u;
    }
    h->end = end_us; h->seq = seq;
}
// Before a canvas, when the one before still waits: does the GPU get both done in time? kept: that one makes no picture, a quarter of the time is enough for it.
static inline int th_ask(TwoHeld *h, uint32_t seq, int kept, uint32_t vb_us)
{
    const uint32_t less_us = kept ? h->own / 4u * 3u : 0u;
    if (h->rest) { h->rest--; h->row = 0u; return TC_ONE; }
    h->row = kept ? h->row + 1u : 0u;
    if (h->alone != seq - 1u) h->late = seq - 1u;   // nothing was in front of that one, and it has missed its refresh by a little: about one more until the next
    h->alone = seq;
    if (h->known && h->work && seq - h->seq == 2u) {
        h->blind = 0u;
        if (h->ahead + (int64_t)(4u * vb_us) + less_us - 2 * (int64_t)h->work >= (int64_t)TC_AHEAD_US) return TC_GO;
    } else if (h->blind < TC_BLIND) {            // the first canvases of a row tell it; a GPU that never waits is too full to tell
        h->blind++;
        return TC_GO;
    } else if (++h->blind >= TC_BLIND_AGAIN) h->blind = 0u;
    if (h->row >= TC_KEEP_MOST) { h->rest = TC_REST; return TC_ONE; }   // it has no time for any: not for what they hand on either
    h->kept++;
    return TC_KEEP;
}
