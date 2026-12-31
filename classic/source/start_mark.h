// start_mark.h - a start that ended before it was proven: what the mark it left on the disk says about it. Part of main.c, used by the
// two PS4 Pro guards there (pro_try-, pro_cls-<TITLE>.strike); pure, tools/tests/test_start_mark.py.
//
// A guard is written before a step that can go wrong and taken away when it has gone well. What was left of one used to read as "that
// start died", and after two of them generation stayed off for the version. In the players' reports more of these starts were closed
// than crashed: in the logos, or in a menu where nothing is generated. Nothing of ours runs when a game is closed, so the start itself
// cannot say so. The next one can tell:
//   a crash        the crash handler has put its own words in the place of the mark: that counts at once.
//   a stand-still  the console itself was started again since (run: which run of the console the mark is from, main.c g_hz_kern) and the
//                  game was in front to the last: that counts at once. A player who closes a game, or turns the console off in order, goes
//                  through the PS menu first, and the io thread puts that into the mark (front).
//   a closed game  the PS menu was open, and the picture had moved until then: that says nothing, however often it happens.
// All else cannot be told, and the second time in a row counts: a game whose picture stood still before it was closed, one that ended in front
// although the console went on (the system ends a game without a word to us), a console that does not answer one of the two questions.
#pragma once
#include <stdio.h>
#include <string.h>

// "armed: <front> run <8 hex digits> missed <0 or 1>, <why>". The places are fixed: the front is written over in the file, and no sscanf
// runs in plugin_load. The launcher reads "armed:" as "tried again by itself" and any other text as a pause.
#define SM_FRONT_AT 7
#define SM_RUN_AT 13
#define SM_MISSED_AT 29
enum { SM_NOT_KNOWN = '0', SM_IN_FRONT = '1', SM_LEFT = '2', SM_STILL = '3' };   // the front: the game, the PS menu over it, a picture that stands still
enum { SM_VERDICT, SM_CLOSED, SM_OPEN, SM_STOOD };                  // sm_judge: a text that counts; says nothing; cannot be told; the console stood still

static inline int sm_text(char *b, size_t cap, unsigned run, int missed, const char *why)
{
    return snprintf(b, cap, "armed: %c run %08x missed %d, %s\n", SM_NOT_KNOWN, run, missed ? 1 : 0, why);
}
// Two numbers of one run of the console? They are the upper halves of addresses in the kernel's memory, and that memory crosses the border between two
// of them: on one console the same place gave two values that lay 2 apart, in turn, in three of its runs. Another run lies anywhere in 32768 values:
// of 17 runs the nearest two were 44 apart, the nearest two in a row 653. So one other run in a thousand is taken for the same, and that errs on the mild side.
static inline int sm_same_run(unsigned a, unsigned b) { return a && b && (a > b ? a - b : b - a) < 16u; }
// b: the file. run: this run of the console, 0 = not known. *missed: the start before that one had already left a mark that nobody can explain
static inline int sm_judge(const char *b, unsigned run, int *missed)
{
    unsigned was = 0;
    *missed = 0;
    if (strncmp(b, "armed:", 6) != 0) return SM_VERDICT;
    if (strlen(b) <= SM_MISSED_AT || strncmp(b + SM_FRONT_AT + 1, " run ", 5) != 0) return SM_OPEN;   // written by a version before
    for (int i = SM_RUN_AT; i < SM_RUN_AT + 8; i++) {
        const char c = b[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return SM_OPEN;
        was = was << 4 | (unsigned)(c <= '9' ? c - '0' : c - 'a' + 10);
    }
    *missed = b[SM_MISSED_AT] == '1';
    const char f = b[SM_FRONT_AT];
    if (f == SM_LEFT) return SM_CLOSED;
    if (f == SM_STILL || !was || !run) return SM_OPEN;
    if (sm_same_run(was, run)) return f == SM_IN_FRONT ? SM_OPEN : SM_CLOSED;
    return f == SM_IN_FRONT ? SM_STOOD : SM_OPEN;
}
// What the io thread writes as the front, four times a second. A game that we have brought to a stand-still is closed in the PS menu like any other one: so a
// picture that stands still is noted before that, and as long as no flip comes. Loading screens stand still too. In 706 starts of players 88 of them took
// 4 to 16 s (one 34 s), with nothing left in the flip queue every time; of ten that never ended four had flips in it. Hence the two times.
// A start in which nothing has been generated for a minute does not end because of us: not known, instead of in front.
#define SM_STILL_US 5000000ull       // with flips in the queue that do not come
#define SM_LOAD_US 20000000ull       // with an empty one
#define SM_IDLE_US 60000000ull
#define SM_STEP_US 1000000ull        // one look counts for no more: the console may have rested in between
typedef struct { uint64_t t, still, idle, made; uint32_t flips; int stood; } SmLook;
static inline char sm_look(SmLook *s, uint64_t now, uint32_t flips, uint64_t made, int queued, char front)
{
    const uint64_t d = !s->t ? 0 : now - s->t < SM_STEP_US ? now - s->t : SM_STEP_US;
    s->t = now;
    if (flips != s->flips) { s->flips = flips; s->still = 0; s->stood = 0; s->idle += d; }
    else if (front != SM_LEFT || s->still >= SM_STEP_US) s->still += d;   // a game may rest behind the PS menu: only one that stood before it was opened
    if (made != s->made) { s->made = made; s->idle = 0; }
    if (s->still >= (queued ? SM_STILL_US : SM_LOAD_US)) s->stood = 1;
    if (s->idle >= SM_IDLE_US) return front == SM_LEFT ? SM_LEFT : SM_NOT_KNOWN;
    return s->stood ? SM_STILL : front;
}
// A verdict of a version before that had nothing to stand on: two closed starts ("armed again:"), one that was not even counted ("armed"), or a
// loading screen that stayed dark for 600 frames
static inline int sm_no_proof(const char *b) { return !strncmp(b, "armed", 5) || !strncmp(b, "black_allzero", 13); }
