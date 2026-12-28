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
//   anything else  the game was closed, or the console rested. It says nothing, however often it happens.
// Where one of the two is not known (the console did not tell) it is as before: the second time in a row counts.
#pragma once
#include <stdio.h>
#include <string.h>

// "armed: <front> run <8 hex digits> missed <0 or 1>, <why>". The places are fixed: the front is written over in the file, and no sscanf
// runs in plugin_load. The launcher reads "armed:" as "tried again by itself" and any other text as a pause.
#define SM_FRONT_AT 7
#define SM_RUN_AT 13
#define SM_MISSED_AT 29
enum { SM_NOT_KNOWN = '0', SM_IN_FRONT = '1', SM_LEFT = '2' };      // the front: the game, or the PS menu over it
enum { SM_VERDICT, SM_CLOSED, SM_OPEN, SM_STOOD };                  // sm_judge: a text that counts; says nothing; cannot be told; the console stood still

static inline int sm_text(char *b, size_t cap, unsigned run, int missed, const char *why)
{
    return snprintf(b, cap, "armed: %c run %08x missed %d, %s\n", SM_NOT_KNOWN, run, missed ? 1 : 0, why);
}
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
    if (b[SM_FRONT_AT] == SM_LEFT || (was && was == run)) return SM_CLOSED;
    return was && run && b[SM_FRONT_AT] == SM_IN_FRONT ? SM_STOOD : SM_OPEN;
}
// A verdict of a version before that had nothing to stand on: two closed starts ("armed again:"), one that was not even counted ("armed"), or a
// loading screen that stayed dark for 600 frames
static inline int sm_no_proof(const char *b) { return !strncmp(b, "armed", 5) || !strncmp(b, "black_allzero", 13); }
