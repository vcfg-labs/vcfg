#!/usr/bin/env python3
"""X3 LEAST (x3_least.h): x3 / x4 by the least FlexibleMemory a game leaves in a start, instead of the number at frame 120.

The real mlr_note, mlr_take and xl_* on a model of whole starts: a title that has so much free and takes a piece for its save, by itself or when the
player loads one, our tail of the arena and the pictures of the upscaler beside it. A piece that is refused: the game says so and goes on, or the
program ends, or it crashes. Start after start on one note, with all kinds of players.
What has to hold: a save that loads with the plugin of today loads in every start, whatever was done before; a note that is wrong all the same ends by
itself after one start, and the display reserve is not blamed for it; a title that has paid gets x3 / x4. Then the dry run, and the pieces: what a step
is, the text of the note, the own pool. Broken copies fail."""
import re
import subprocess
import sys
from pathlib import Path

import host_cc

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "x3_least"
rd = lambda n: (SRC / n).read_text(encoding="utf-8").replace("\r\n", "\n")
MAIN, HOOKS, XL, SF, FAST, WANTED = rd("main.c"), rd("debug_hooks.h"), rd("x3_least.h"), rd("sysflex.h"), rd("sf_fast.h"), rd("start_wanted.h")
BUSY = rd("busy_memo.h")
LAUNCHER = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")


def fn(s: str, head: str) -> str:
    at = s.index("\n" + head) + 1
    return s[at:s.index("\n}\n", at) + 3]


PRE = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#define SS_RESERVE 0x800000u
#define MB(n) ((size_t)(n) << 20)
#define LOG_DIR "/d"
#define VCFG_TRACE_VERSION "9.9-beta1"
#define INJECT_AFTER_FLIPS 120
#define VCFG_NETPOOL 1
static char g_said[8000];
#define STAGE(...) do { size_t k = strlen(g_said); if (k < 7500) { snprintf(g_said + k, 399, __VA_ARGS__); strcat(g_said, "\n"); } } while (0)
static int g_lg; static void lg(const char *f, ...) { (void)f; g_lg++; }
static struct { int fg_mult, target_hz, framegen, render_mode; } g_cfg;
static uint32_t g_flips, g_vo_submit_flips; static volatile int g_menu_open;
static char g_title_id[16] = "CUSA00001", g_game_ver[8] = "01.24", g_file[256], g_flag[8], g_pool_flag[8]; static int g_have, g_writes, g_syncs, m_ro;
/* the model: what the title has free without us, and what is ours */
static size_t m_title, m_shaved, m_ups, m_pool, m_save; static int m_marker, m_guard, m_blamed, m_nodm;
static int32_t sceKernelAvailableFlexibleMemorySize(size_t *n) { size_t o = m_shaved + m_ups + m_pool; *n = m_title > o ? m_title - o : 0; return 0; }
typedef struct { void *unk01, *unk02; int isFlexibleMemory; } OrbisKernelVirtualQueryInfo;
static int sceKernelVirtualQuery(const void *a, int f, OrbisKernelVirtualQueryInfo *v, size_t n)
{ (void)f; (void)n; if ((uintptr_t)a != 0x880000000ull || !m_save) return -1; v->unk01 = (void *)a; v->unk02 = (char *)a + m_save; v->isFlexibleMemory = 1; return 0; }
static size_t m_due; static size_t shave_tails_unmapped(void) { return m_due; }
static size_t total_shaved_bytes(void) { return m_shaved; }
static size_t mlr_ups_bytes(void) { return m_ups; }
static size_t xl_pool_bytes(void);
static int mlr_read(const char *p, char *t, size_t n)
{
    if (!strcmp(p, "/d/x3_least")) { snprintf(t, n, "%s", g_flag); return g_flag[0] != 0; }
    if (!strcmp(p, "/d/own_pool_least")) { snprintf(t, n, "%s", g_pool_flag); return g_pool_flag[0] != 0; }
    if (strcmp(p, "/d/flex120-CUSA00001")) abort();
    if (g_have) snprintf(t, n, "%s", g_file);
    return g_have;
}
static int sceKernelOpen(const char *p, int f, int m) { (void)f; (void)m; if (strcmp(p, "/d/flex120-CUSA00001")) abort(); return m_ro ? -1 : 3; }
static long sceKernelWrite(int fd, const void *b, size_t n) { (void)fd; if (n >= sizeof(g_file)) abort(); memcpy(g_file, b, n); g_file[n] = 0; g_have = 1; g_writes++; return (long)n; }
static int sceKernelFsync(int fd) { g_syncs++; return fd ? 0 : -1; }
static int sceKernelClose(int fd) { return fd; }
static int g_rm_blamed, g_rm_trying, g_xl_trial;
#define RM_TRYING g_rm_trying
#define UA_TRYING 0
#define CR_TRYING 0
static int safe_marker(int op) { if (op) abort(); return m_marker; }
static void rm_blame(void) { g_rm_blamed = 1; m_blamed++; m_marker = 0; }
static int g_ss_held; static long g_pre_mem_phys = 0x127800000L;
static int mlr_on(void) { return 1; }
static void own_alloc_inc(void) { } static void own_alloc_dec(void) { }
static size_t dm_avail(size_t a) { (void)a; return 0; }
static size_t m_taken_note;                          /* what the note on the disk said when the memory was taken */
static int sceKernelAllocateDirectMemory(long s, long e, size_t n, size_t al, int t, long *p) { (void)s; (void)al; (void)t; *p = e - (long)n; m_taken_note = g_have && strstr(g_file, ", taken") && g_syncs; return m_nodm; }
static char g_block[1 << 24];
static int sceKernelMapDirectMemory(void **a, size_t n, int pr, int f, long p, size_t al) { (void)n; (void)pr; (void)f; (void)p; (void)al; *a = g_block; return 0; }
static int sceKernelReleaseDirectMemory(long p, size_t n) { (void)p; (void)n; return 0; }
static void *g_mlr_va; static long g_mlr_phys; static volatile size_t g_mlr_sz; static volatile int g_xl_refused;
"""

TEST = r"""
static size_t xl_pool_bytes(void) { return m_pool; }
static int m_lost; static int xl_pool_lost(void) { return m_lost; }
static int bad;
#define CHECK(c, ...) do { if (!(c)) { if (bad++ < 25) { printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf(" | note '%s'\n", g_have ? g_file : "none"); } } } while (0)
enum { SAYS, ENDS, CRASHES };                       /* what a refused piece does to the game */
typedef struct {
    int free_mb;            /* free without us at the first flip */
    int save_mb, save_s;    /* the memory for the save: so much, so many seconds behind the first flip; -1: only when the player loads one */
    int late_mb, late_s;    /* the game takes that much more, slowly, from then on */
    int own_mb;             /* and so much of its own at once, 2 s behind the first flip */
    int batch, how;         /* it asks in a BatchMap; SAYS, ENDS, CRASHES */
    int level_mb, level_s;  /* a later level asks for that in one piece; refused, the game crashes */
} Title;
typedef struct { int x, hz, scaled, menu_s, play_s, load, stays; } Player;   /* seconds in menus, then in the game with a stick out half of the time; load: he loads a save in between; stays: he goes on when it does not load */
typedef struct { int got, refused, left, trial; } Start;               /* pictures from the reserve; a piece was refused; really free at the least, MB */
static void fresh(void)     /* a new process: every static back */
{
    memset(&g_xl_note, 0, sizeof(g_xl_note)); memset(&g_xl_disk, 0, sizeof(g_xl_disk)); memset(&g_xl_w, 0, sizeof(g_xl_w));
    g_xl = g_xl_blind = g_xl_pool = g_xl_watch = g_xl_other = g_xl_dry = g_xl_dry_how = g_xl_over = 0; g_rm_blamed = g_rm_trying = 0;
    g_xl_refused = g_xl_trial = g_xl_io = g_xl_stick = 0; g_mlr_sz = 0; g_flips = 0; g_said[0] = 0; g_syncs = 0;
    m_shaved = m_ups = m_pool = m_save = m_due = 0; m_lost = 0; g_xl_in = 0; XL_STATICS
}
static uint64_t T;
static Start run(const Title *t, const Player *p)
{
    Start r = { 0, 0, 1 << 20, 0 };
    fresh();
    g_cfg.fg_mult = p->x; g_cfg.target_hz = p->hz; g_cfg.framegen = 1; g_cfg.render_mode = p->scaled ? 2 : 0;
    xl_last_start();
    if (m_marker) { m_guard++; m_marker = 0; }                      /* the guards of today: the last start did not reach frame 120. The display reserve goes */
    m_marker = 1; g_ss_held = 1;
    m_taken_note = 0; mlr_take(); xl_ready();
    r.got = (int)(g_mlr_sz / SS_RESERVE); r.trial = g_xl_trial;
    if (r.trial) CHECK(m_taken_note, "the mark is on the disk before the memory is asked for");
    m_title = MB(t->free_mb); m_shaved = MB(8) + g_mlr_sz;
    if (p->scaled) m_ups = MB(24);
    int asked = 0, own = 0, late = 0, level = 0;
    const int all = p->menu_s + p->play_s;
    for (int ms = 0; ms < all * 1000; ms += 20) {
        T += 20000;
        const int s = ms / 1000, in_game = s >= p->menu_s;
        size_t f; sceKernelAvailableFlexibleMemorySize(&f);
        if ((int)(f >> 20) < r.left) r.left = (int)(f >> 20);
        if (!asked && t->save_mb && (t->save_s >= 0 ? s >= t->save_s : p->load && in_game)) {
            asked = 1;
            if (f >= MB(t->save_mb)) { m_title -= MB(t->save_mb); m_save = MB(t->save_mb); }
            else {
                r.refused = 1; g_xl_refused = t->batch;
                if (t->how == CRASHES) xl_crashed();
                if (t->how != SAYS) return T += 60000000ull, r;
            }
        }
        if (t->level_mb && !level && s >= t->level_s) { level = 1; if (f >= MB(t->level_mb)) m_title -= MB(t->level_mb); else { r.refused = 1; xl_crashed(); return T += 60000000ull, r; } }
        if (!own && t->own_mb && s >= 2) { own = 1; m_title -= MB(t->own_mb); }
        if (r.refused && in_game && !p->stays) break;                                /* the save does not load: he goes away */
        if (t->late_mb && s >= t->late_s && late < t->late_mb && ms % 1000 == 0) { late++; m_title -= MB(1); }
        if (g_flips < 120) { if (ms % 40 == 0) { g_flips++; if (g_xl_watch && !g_xl_io) xl_tick(T); if (g_flips == 120) { m_marker = 0; mlr_note(); } } continue; }
        if (in_game && s % 2 == 0) xl_pad(1, 0, 0x80, 0x00, 0x80, 0x80);
        xl_io(T);
    }
    T += 60000000ull;
    return r;
}
static void note(const char *s) { g_have = s != 0; if (s) snprintf(g_file, sizeof(g_file), "%s", s); m_marker = m_guard = m_blamed = 0; }
static int starts(const char *first, const Title *t, const Player *p, int np, int n, int *four)   /* how many of n starts were refused something */
{
    int b = 0; note(first);
    for (int i = 0; i < n; i++) { const Start s = run(t, &p[i % np]); b += s.refused; if (four) *four += s.got; }
    return b;
}
#define V " v=9.9-beta1\n"
#define G ", game 01.24"
/* the rule, by hand: 8 of the display reserve, 24 of the upscaler, 8 for a picture, 18 stay; what the old one gives stays given while 4 are left */
static int fits(int least, int asked, int scaled, int left) { int n = asked; while (n > 0 && least < 8 + (scaled ? 24 : 0) + 8 * n + left) n--; return n; }
static int rule(int least, int asked, int scaled) { return fits(least, asked, scaled, 18); }
int main(void)
{
    /* free, save, save_s, late, late_s, own, batch, how, level, level_s */
    static const Title A = { 74, 29, 3 }, A2 = { 74, 29, 20 }, ask = { 74, 29, -1 }, look = { 100, 29, -1, 0, 0, 25 };
    const Title *a[3] = { &A, &A2, &ask };
    strcpy(g_flag, "1");
    /* CUSA18723: 74 MB, the piece for the save 3 s or 20 s behind the first flip (before and behind frame 120). x2 and an hour of play, then x3 / x4 */
    for (int i = 0; i < 3; i++) for (int sc = 0; sc < 2; sc++) {
        note(0);
        Player p = { 2, 120, sc, 40, 400, 1 };
        Start s = run(a[i], &p);
        CHECK(!s.got && !s.refused, "title %d: x2", i);
        CHECK(strstr(g_file, "\n45 MB least, step" G V), "title %d scaled %d: learned", i, sc);
        for (int x = 3; x <= 4; x++) for (int k = 0; k < 3; k++) {
            p.x = x; s = run(a[i], &p);
            CHECK(s.got == rule(45, x - 2, sc) && !s.refused && s.left >= 13 - 8 * !sc, "title %d x%d scaled %d, start %d: %d pictures, refused %d, %d left", i, x, sc, k, s.got, s.refused, s.left);
            CHECK(strstr(g_file, "\n45 MB least, step" G V), "title %d: and the note is closed again", i);
        }
        CHECK(!m_guard && !m_blamed, "nobody is blamed");
    }
    CHECK(rule(45, 2, 0) == 2 && rule(42, 2, 0) == 2 && rule(41, 2, 0) == 1 && rule(45, 1, 1) == 0 && rule(66, 2, 1) == 2, "the rule by hand");
    /* a look at the menu behind the step is no failure, however often. One that was closed before it (it came at 20 s) is: the next start goes by the old rule */
    { note("45 MB\n45 MB least, step" G V); const Player l = { 4, 120, 0, 12, 0, 0 };
      Start o = run(&A2, &l); CHECK(o.got == 2 && strstr(g_file, ", taken" V), "closed before the piece came"); o = run(&A2, &l); CHECK(!o.trial && !m_blamed && strstr(g_file, ", failed 1" V), "the next one");
      note("45 MB\n45 MB least, step" G V); for (int k = 0; k < 6; k++) { const Start s = run(&A, &l); CHECK(s.got == 2 && !strstr(g_file, "taken"), "start %d: %d", k, s.got); } }
    /* ten minutes in the menu, the piece has gone: nothing is learned, the game itself has not taken its own yet */
    { const Player m = { 4, 120, 0, 600, 0, 0 }; note(0); run(&A, &m); CHECK(!strstr(g_file, "MB least"), "ten minutes in the menu"); }
    /* "play": whoever has not loaded a save yet. It is noted and gives nothing: no player ever pays, whatever he does, and whatever the refused piece does to the game */
    for (int how = 0; how < 3; how++) for (int i = 0; i < 2; i++) {
        Title t = i ? look : ask; t.how = how;
        Player B[10], C[2] = { { 4, 120, 1, 30, 300, 0 }, { 4, 120, 1, 30, 300, 1 } };
        for (int k = 0; k < 10; k++) B[k] = (Player){ 4, 120, 1, 30, k ? 40 : 300, k > 0, 1 };
        CHECK(!starts(0, &t, B, 10, 10, 0), "title %d: a new game, then his save every time, and he goes on when it fails", i);
        CHECK(!starts(0, &t, C, 2, 10, 0), "title %d: a new game, a save, a new game, a save", i);
        CHECK(!m_guard && !strstr(g_file, "failed"), "no failure");
        for (int seed = 0; seed < 60; seed++) {
            unsigned q = (unsigned)seed * 2654435761u + 99u; Player r[14];
            for (int k = 0; k < 14; k++) { q = q * 1103515245u + 12345u; const unsigned z = q >> 16; r[k] = (Player){ 2 + (int)(z % 3u), z & 8u ? 120 : 100, (z >> 4) & 1, z & 128u ? 200 : 10, z & 32u ? 300 : 3, (z >> 6) & 1, (z >> 8) & 1 }; }
            CHECK(!starts(0, &t, r, 14, 14, 0), "title %d seed %d: a save did not load", i, seed);
        }
    }
    { int four = 0; const Player p = { 4, 120, 0, 30, 300, 1 }; CHECK(!starts(0, &A, &p, 1, 14, &four) && four >= 24, "and x4 does come: %d pictures", four); }
    /* a note that is wrong all the same (from nowhere: the text is not the plugin's). One start pays. The next goes by the old rule, the save loads, the number is right from then on */
    { const Player p = { 4, 120, 1, 10, 300, 1, 0 }, stays = { 4, 120, 1, 10, 300, 1, 1 };
      for (int how = 0; how < 3; how++) for (int before = 0; before < 2; before++) for (int k = 0; k < 2; k++) {
        Title t = before ? A : A2; t.how = how;
        CHECK(starts("50 MB\n74 MB least, step" G V, &t, k ? &stays : &p, 1, 10, 0) == 1, "how %d, before frame 120 %d, he stays %d: one start", how, before, k);
        CHECK(!m_guard, "the display reserve is not blamed");
        CHECK(m_blamed == (how == CRASHES || (before && how != SAYS)), "a start that ended before frame 120, or crashed, is told to the others: %d", m_blamed);
        CHECK(strstr(g_file, how == CRASHES ? "45 MB least, step" G ", failed 2" V : "45 MB least, step" G ", failed 1, anew" V), "how %d", how);
      } }
    /* the same twice: over for this version, whatever is learned. Written by hand again: the number is right by itself behind the first one */
    { const Player p = { 4, 120, 1, 10, 300, 1, 0 };
      note("50 MB\n74 MB least, step" G ", failed 1, anew" V); Start s = run(&A2, &p); CHECK(s.got == 2 && s.refused && strstr(g_file, ", taken, failed 1, anew" V), "believed once more");
      s = run(&A2, &p); CHECK(!s.got && !s.refused && strstr(g_file, "step" G ", failed 2" V), "never again"); s = run(&A, &(Player){ 4, 120, 0, 10, 300, 1 }); CHECK(!s.trial && strstr(g_file, ", failed 2" V), "also with the right number");
      /* one that has failed, was learned anew and then went well is as good as new */
      note("45 MB\n45 MB least, step" G ", failed 1, anew" V); s = run(&A, &(Player){ 4, 120, 0, 10, 30, 1 }); CHECK(s.got == 2 && strstr(g_file, "45 MB least, step" G V), "well again"); }
    /* the piece comes, and a later level does not get its own: the crash ends it, once */
    { const Title L = { 95, 29, 3, 0, 0, 0, 0, 0, 20, 200 }; Player p[10]; for (int i = 0; i < 10; i++) p[i] = (Player){ 4, 120, 1, 0, i ? 300 : 190, 1 };
      CHECK(starts(0, &L, p, 10, 10, 0) == 1 && strstr(g_file, ", failed 2" V), "a crash in a later level: once"); }
    /* something else was on trial in that start and has the blame: it says nothing about the note; and the crash handler leaves it alone */
    { note("45 MB\n45 MB least, step" G ", taken" V); fresh(); g_rm_blamed = 1; m_marker = 1; xl_last_start(); CHECK(strstr(g_file, "step" G V) && !m_blamed, "excused");
      note("45 MB\n45 MB least, step" G V); fresh(); g_xl = 2; g_xl_trial = 1; g_rm_trying = 1; xl_crashed(); CHECK(!strstr(g_file, "failed"), "theirs"); g_rm_trying = 0; g_xl_trial = 0; xl_crashed(); CHECK(!strstr(g_file, "failed"), "an ordinary start"); }
    /* a note that cannot be written: nothing is taken. No memory in the system: the mark goes away again */
    { note("45 MB\n45 MB least, step" G V); const Player p = { 4, 120, 0, 10, 30, 1 }; m_ro = 1; Start s = run(&A, &p); m_ro = 0; CHECK(!s.got && !s.trial, "read only: %d", s.got);
      m_nodm = -1; s = run(&A2, &p); m_nodm = 0; CHECK(!s.got && !s.trial && !strstr(g_file, "taken"), "no memory in the system"); }
    /* a title that asks in a BatchMap: the refusal is seen, and that start teaches nothing */
    { Title B = A2; B.batch = 1; const Player p = { 4, 120, 1, 10, 300, 1, 1 };
      note("50 MB\n74 MB least, step" G V); Start s = run(&B, &p); CHECK(s.refused && strstr(g_file, "step" G ", taken" V), "refused in a hook");
      s = run(&B, &p); CHECK(!s.refused && strstr(g_file, "45 MB least, step" G ", failed 1, anew" V), "the next start is right"); }
    /* a title that takes 28 MB of its own at once: that is a step too, and the save was not loaded in that start. Where the refusal is seen it ends after one start */
    { const Title Z = { 100, 29, -1, 0, 0, 28, 1 }; Player p[10]; for (int k = 0; k < 10; k++) p[k] = (Player){ 4, 120, 1, 30, k ? 40 : 300, k > 0, 1 };
      p[2].play_s = 300; CHECK(starts(0, &Z, p, 10, 10, 0) == 1, "28 MB of its own"); }
    /* an update of the game: 155 MB before, 74 now. Neither the least nor the number of frame 120 is taken for the new one; and a mark of the old one still says how that start ended */
    { const Player p = { 4, 120, 1, 10, 300, 1, 1 };
      CHECK(!starts("155 MB\n155 MB least, step, game 01.00" V, &A, &p, 1, 6, 0) && strstr(g_file, "45 MB least, step" G V), "an update");
      note("155 MB\n155 MB least, play, game 01.00" V); Start s = run(&A, &p); CHECK(!s.got && !s.refused, "the number of frame 120: %d", s.got);
      note("155 MB\n155 MB least, step, game 01.00, taken" V); m_marker = 1; s = run(&A, &p); CHECK(m_blamed == 1 && !m_guard && !s.got, "and the mark"); }
    /* "blind": the step is never seen. The save loads, the note ends as a wrong one does, and the next start is by the old rule */
    { note("45 MB\n45 MB least, step" G V); strcpy(g_flag, "blind"); const Player p = { 4, 120, 0, 10, 60, 1 }; Start s = run(&A, &p); CHECK(s.got == 2 && !s.refused && strstr(g_file, "step" G ", taken" V), "blind");
      strcpy(g_flag, "1"); s = run(&A, &p); CHECK(!s.got && !s.refused && strstr(g_file, ", failed 1" V), "and the start behind it: %d", s.got); CHECK(!m_blamed, "it had reached frame 120"); }
    /* less than 32 MB free and no step: something may have been refused, nothing is learned. A title that goes on taking memory: lower at once, and fewer pictures than by the old rule */
    { const Title D = { 60 }, E = { 124, 29, 3, 45, 500 }; Player p = { 2, 120, 1, 60, 600, 1 };
      note(0); run(&D, &p); CHECK(!strstr(g_file, "MB least"), "28 MB free, no step");
      p.x = 4; p.scaled = 0; p.play_s = 700; note(0); Start s = run(&E, &p); CHECK(s.got == 0 && strstr(g_file, "\n50 MB least, step"), "first");
      note("124 MB\n50 MB least, step" G V); p.scaled = 1; s = run(&E, &p); CHECK(s.got == 1 && s.left == 10, "the old rule would take 2 and leave 2: %d, %d MB left", s.got, s.left); }
    /* CUSA18723 where frame 120 comes before the piece: x3 with the upscaler has 11, 9 or 5 MB left and works today. It stays, and is no trial */
    for (int f = 78; f <= 84; f += 2) { const Title H = { f, 33, 20 }; const Player p = { 3, 120, 1, 40, 300, 1 };
      note(0); run(&H, &p); const int old = f >= 80;
      for (int k = 0; k < 2; k++) { const Start s = run(&H, &p); CHECK(s.got == old && !s.refused && !s.trial, "%d MB, x3: %d, %d MB left", f, s.got, s.left); } }
    /* off: byte for byte the old note; a second line of an earlier start goes */
    { Player p = { 4, 120, 0, 30, 300, 1 }; strcpy(g_flag, "0");
      note(0); Start s = run(&A, &p); CHECK(!s.got && !strcmp(g_file, "45 MB\n") && !strstr(g_said, "LEAST"), "off: %s", g_said);
      note("45 MB\n45 MB least, step" G V); s = run(&A, &p); CHECK(!s.got && !strcmp(g_file, "45 MB\n"), "off, with a note");
      p.hz = 100; note("400 MB\n"); s = run(&A, &p); CHECK(!s.got, "off: none at 100 Hz"); }
    /* the dry run, no flag file: the same pictures as off in every start, no mark, and one word of what would have been */
    { g_flag[0] = 0; static const char *const first[] = { 0, "74 MB\n", "45 MB\n45 MB least, step" G V, "74 MB\n74 MB least, play" G V, "155 MB\n155 MB least, step, game 01.00" V, "45 MB\n45 MB least, step" G ", taken" V };
      for (unsigned i = 0; i < 6; i++) for (int k = 0; k < 24; k++) {
        const Player p = { 2 + k % 3, k & 8 ? 100 : 120, k & 1, 10, k & 4 ? 300 : 20, 1 };
        strcpy(g_flag, "0"); note(first[i]); const Start o = run(k & 16 ? &A : &A2, &p); const int was = atoi(g_file);
        g_flag[0] = 0; note(first[i]); const Start d = run(k & 16 ? &A : &A2, &p);
        CHECK(o.got == d.got && !d.trial && !strstr(g_file, "taken") && atoi(g_file) == was && was, "note %u, player %d: %d and %d", i, k, o.got, d.got);
      }
      const Player l = { 2, 60, 1, 10, 300, 1 }, n = { 2, 60, 1, 10, 300, 0 };
      note(0); run(&ask, &n); CHECK(strstr(g_file, "74 MB least, play" G V) && strstr(g_said, "dry run, the least is not known yet"), "%s", g_said);
      run(&ask, &l); CHECK(strstr(g_said, "dry run, x4 would take 2 buffer(s) instead of 0: 74 MB were the least of an earlier start (play), 26 would be left"), "%s", g_said);
      CHECK(strstr(g_said, "would have been refused, ") && strstr(g_said, "the game leaves 45 MB, x4 would have had 48 of them (by a least of \"play\", the step seen, 29 MB for the save)") && !strstr(g_said, "had room"), "%s", g_said);
      note("66 MB\n66 MB least, play" G V); static const Title U = { 66 }; run(&U, &n); char *w = strstr(g_said, "would have had room, 12"); CHECK(w && !strstr(w + 20, "had room") && !strstr(g_said, "refused") && strstr(w, "leaves 66 MB, x4 would have had 48 of them (by a least of \"play\", no step, 0 MB for the save)"), "%s", g_said);
      note("400 MB\n400 MB least, play" G V); run(&(Title){ 400 }, &l); CHECK(strstr(g_said, "dry run, no more than by the old rule") && !strstr(g_said, "would"), "%s", g_said);
      /* a title that holds no reserve is not looked at */
      note(0); fresh(); xl_last_start(); g_ss_held = 0; xl_ready(); g_flips = 500; m_title = MB(60); for (int i = 0; i < 900; i++) { xl_pad(1, 0, 0, 0, 0, 0); xl_io(T += 100000); } CHECK(!g_have && !g_xl_w.looks && !g_xl_stick, "no reserve: nothing"); }
    strcpy(g_flag, "1");
    /* the pieces: a step */
    { static const struct { int from, to, gap_ms, step; const char *say; } k[] = {
        { 74, 46, 100, 1, "in one piece" }, { 74, 48, 100, 1, "26" }, { 74, 49, 100, 0, "25" }, { 74, 45, 9000, 1, "a loading of 9 s" }, { 74, 45, 12000, 0, "nobody looked for 12 s" } };
      for (unsigned i = 0; i < sizeof(k) / sizeof(k[0]); i++) {
        XlWatch w = { 0 }; uint64_t t = 1000000;
        for (int j = 0; j < 30; j++) xl_look(&w, t += 100000, MB(k[i].from), 0);
        t += (uint64_t)k[i].gap_ms * 1000u - 100000u;
        for (int j = 0; j < 30; j++) xl_look(&w, t += 100000, MB(k[i].to), 0);
        CHECK(w.step == k[i].step && w.least >> 10 == (unsigned)k[i].to, "step %s: %d, least %u", k[i].say, w.step, w.least >> 10);
      }
      CHECK(28967040u > XL_STEP << 20 && (24u << 20) + 0x20000u < XL_STEP << 20, "the memory for the save of CUSA18723 is one, the pictures of the upscaler are none");
      XlWatch w = { 0 }; uint64_t t = 1000000;
      for (int j = 0; j < 400; j++) xl_look(&w, t += 100000, MB(100) - MB(j) / 10, 0);
      CHECK(!w.step && !w.tight, "one MB a second is no step");
      /* a picture of ours that is mapped and not in the books at one look, and the other way round */
      memset(&w, 0, sizeof(w)); for (int j = 0; j < 9; j++) xl_look(&w, t += 100000, MB(80), 0);
      xl_look(&w, t += 100000, MB(56), 0); for (int j = 0; j < 9; j++) xl_look(&w, t += 100000, MB(56), MB(24));
      CHECK(w.least == 80u << 10 && !w.step, "24 MB of ours: least %u, step %d", w.least >> 10, w.step);
      xl_look(&w, t += 100000, MB(56), 0); for (int j = 0; j < 9; j++) xl_look(&w, t += 100000, MB(80), 0);
      CHECK(w.least == 80u << 10 && !w.step, "and back: least %u, step %d", w.least >> 10, w.step); }
    /* the text */
    { static const char *const bad_t[] = { "", "74", "74 MB", "74 MB\n", "74 MB\n45 MB least, step, game 01.24", "74 MB\n45 MB least, st, game 01.24 v=9.9-beta1\n", "74 MB\n45 MB least, step, game 01.24 v=9.9\n", "74 MB\n45 MB least, step, game 01.24 v=9.9-beta12\n",
          "74 MB\n45 MB least, step v=9.9-beta1\n", "74 MB\n, game 01.24 v=9.9-beta1\n" };
      XlNote n; char t[XL_TEXT];
      for (unsigned i = 0; i < sizeof(bad_t) / sizeof(bad_t[0]); i++) { xl_parse(bad_t[i], &n, VCFG_TRACE_VERSION); CHECK(!n.how && !n.least && !n.taken && n.at120 == (i ? 74u : 0u), "'%s'", bad_t[i]); }
      for (int i = 0; i < 36; i++) { const XlNote b = { 74, i % 3 ? 45 : 0, "\0sp"[i % 3], i / 3 & 1, i / 6 % 3, i / 18 & 1, "01.24" }; xl_format(t, sizeof(t), &b, VCFG_TRACE_VERSION); xl_parse(t, &n, VCFG_TRACE_VERSION); CHECK(!memcmp(&n, &b, sizeof(n)) && atoi(t) == 74, "'%s'", t); }
      const XlNote big = { 4000000000u, 4000000000u, 's', 1, 2, 1, "01.2345" }; CHECK(xl_format(t, sizeof(t), &big, "2.38-beta2-something-longer") < (int)sizeof(t) - 20, "room: %s", t); }
    for (unsigned l = 0; l < 120; l++) for (int k = 0; k < 8; k++) { const XlNote n = { 0, l, 's' }, q = { 0, l, 'p' }; const int asked = 1 + (k & 1), sc = k >> 1 & 1;
        for (int old = 0; old <= asked; old++) { const int s = fits((int)l, asked, sc, 18), m = fits((int)l, asked, sc, 4), want = s > old ? s : m < old ? m : old;
            CHECK(xl_count(&n, asked, old, sc) == want && xl_count(&q, asked, old, sc) == old, "least %u, x%d, scaled %d, old %d: %d", l, asked + 2, sc, old, xl_count(&n, asked, old, sc)); } }
    /* an own pool: 32 MB of the title's. What it will still take, and 24. With its own flag file only, and by a trusted least only */
    { fresh(); g_xl = 2; m_shaved = MB(6);
      g_xl_note = (XlNote){ 66, 66, 's' }; CHECK(!xl_pool_spare(MB(60)), "without its flag file"); g_xl_pool = 1; CHECK(xl_pool_spare(MB(60)) == MB(24), "60 free, nothing to come: 24 stay");
      g_xl_note.least = 60; CHECK(xl_pool_spare(MB(60)) == MB(30), "6 to come");
      g_xl_note.least = 30; CHECK(xl_pool_spare(MB(60)) == MB(52), "36 to come: it would go under 16 with the old 48"); g_xl_note.least = 37; CHECK(xl_pool_spare(MB(60)) == MB(48), "29 to come: 19 stay by the old rule, as today");
      g_xl_note.how = 'p'; CHECK(!xl_pool_spare(MB(60)), "play"); g_xl_note.how = 's'; g_xl_note.failed = 1; CHECK(!xl_pool_spare(MB(60)), "failed"); g_xl_note.failed = 0;
      note(0); CHECK(xl_pool_mark() && g_xl_trial && strstr(g_file, ", taken"), "marked"); g_xl_trial = 0; g_xl_note.taken = 0; m_ro = 1; CHECK(!xl_pool_mark() && !g_xl_trial && !g_xl_note.taken, "not without the mark"); m_ro = 0;
      strcpy(g_pool_flag, "1"); fresh(); xl_last_start(); CHECK(g_xl_pool == 1, "the file"); g_pool_flag[0] = 0; fresh(); xl_last_start(); CHECK(!g_xl_pool, "no file"); }
    { MpIn in; memset(&in, 0, sizeof(in)); in.need = MB(32); in.own_on = 1; in.avail.flex = (int64_t)MB(60);
      CHECK(mp_place(&in).where == MP_REFUSE, "60 MB, the old rule"); in.own_spare = MB(24); CHECK(mp_place(&in).where == MP_OWN, "with the note"); in.own_spare = MB(30); CHECK(mp_place(&in).where == MP_REFUSE, "6 more to come"); }
    /* the stick: not with the menu open, not while the system has the pad, not from a pad that is gone, not for a drift */
    { fresh(); g_xl_watch = 1; xl_pad(1, 0, 0x60, 0x90, 0x80, 0x80); CHECK(!g_xl_stick, "drift"); xl_pad(0, 0, 0, 0, 0, 0); CHECK(!g_xl_stick, "gone"); xl_pad(1, 0x80000000u, 0, 0x80, 0x80, 0x80); CHECK(!g_xl_stick, "the system has it");
      g_menu_open = 1; xl_pad(1, 0, 0, 0x80, 0x80, 0x80); CHECK(!g_xl_stick, "our menu"); g_menu_open = 0;
      for (int i = 0; i < 4; i++) { g_xl_stick = 0; xl_pad(1, 0, i == 0 ? 0 : 0x80, i == 1 ? 0xFF : 0x80, i == 2 ? 0x10 : 0x80, i == 3 ? 0xF0 : 0x80); CHECK(g_xl_stick, "axis %d", i); } }
    {   /* a review of 29.12 */
        static const char good[] = "74 MB\n45 MB least, step" G V;
        note(good); fresh(); xl_last_start(); g_ss_held = 1;   /* a tail of the arena that the game has not mapped costs nothing yet: neither in the least nor a step when it goes */
        g_xl_watch = 1; m_shaved = MB(40); m_due = MB(40); m_title = MB(74 + 40); g_flips = 200;   // the model takes all that is shaved from the free amount
        for (int i = 0; i < 40; i++) xl_io(T += 100000);
        CHECK(g_xl_w.least >> 10 <= 74, "an unmapped tail is counted as free: %u", g_xl_w.least >> 10);
        m_due = 0; m_title -= MB(40); for (int i = 0; i < 5; i++) xl_io(T += 100000); CHECK(!g_xl_w.step, "the tail is a step");
        /* two threads: a time from before a wait is older than the last look */
        { const uint64_t t = g_xl_w.t, r = g_xl_w.ref_t; xl_tick(t - 40000); CHECK(g_xl_w.t == t && g_xl_w.ref_t == r, "an old time starts the watch again"); }
        /* a crash behind frame 120 in a trial: the word is on the disk, nobody writes behind it, and the beta defaults are not blamed */
        note("45 MB\n45 MB least, step" G V); fresh(); g_cfg.fg_mult = 4; g_cfg.target_hz = 120; g_cfg.framegen = 1; g_cfg.render_mode = 0; xl_last_start(); g_ss_held = 1; mlr_take(); xl_ready();
        CHECK(g_xl_trial && xl_trying(), "a trial"); g_flips = 500; xl_crashed();
        { XlNote n = g_xl_note; n.failed = 0; CHECK(!xl_put(&n, 0) && strstr(g_file, ", failed 2"), "written behind a crash"); }
        fresh(); m_marker = 0; m_blamed = 0; xl_last_start(); CHECK(m_blamed == 1, "the defaults are blamed for a crash of a trial");
        CHECK(strstr(g_file, ", failed 2") && !strstr(g_file, ", taken"), "over");
        /* what says that a start went wrong is synced */
        note("74 MB\n45 MB least, step" G ", taken, failed 1, anew" V); fresh(); xl_last_start(); g_ss_held = 1; xl_ready(); g_xl_note.at120 = 1; g_flips = 200; g_syncs = 0; m_title = MB(74); xl_io(T += 100000); CHECK(g_syncs, "not synced");
        /* a pool that could not be made */
        note("45 MB\n45 MB least, step" G V); fresh(); g_cfg.fg_mult = 4; g_cfg.target_hz = 120; g_cfg.framegen = 1; g_cfg.render_mode = 0; xl_last_start(); g_ss_held = 1; mlr_take(); xl_ready(); CHECK(g_xl_trial, "a trial"); g_flips = 200; m_lost = 1; xl_io(T += 200000); CHECK(!g_xl_trial && !strstr(g_file, ", taken"), "no pool, and the mark stays");
    }
    printf("%d wrong\n", bad);
    return bad != 0;
}
"""


def program(xl: str) -> str:
    # function statics that a new process starts with at 0: made file statics so that the model can start again
    for k, n in (("static uint64_t next, wrote;", 1), ("static int said;", 1), ("static int said;   // 1: there was room, 2: there was not", 0)):
        assert not n or xl.count(k) >= 1, k
    xl = xl.replace("static uint64_t next, wrote;", "").replace("static int said;   // 1", "// 1", 1).replace("static int said;", "")
    xl = xl.replace("!g_xl_dry || said > 1", "!g_xl_dry || told > 1").replace("(said || now - w->from", "(told || now - w->from").replace("    said = short_ ? 2 : 1;", "    told = short_ ? 2 : 1;")
    names = "static uint64_t next, wrote; static int said, told;\n"
    core = SF[SF.index("enum { MP_DM = 1"):SF.index("static inline const char *mp_name")]
    return (PRE + "#include \"mem_fit.h\"\n" + core + BUSY[BUSY.index("/* mark core"):BUSY.index("/* end mark core */")] + "\n"
            + re.search(r"#define MLR_FLEX_LEFT [^\n]*\n", MAIN)[0] + re.search(r"static void mlr_path[^\n]*\n", MAIN)[0]
            + fn(MAIN, "static int mlr_count(int more, size_t flex, int scaled)") + fn(MAIN, "static int mlr_write(const char *p, const char *t, int sync)")
            + names + xl + re.search(r"static int xl_trying\(void\) \{[^\n]*\n", MAIN)[0] + fn(MAIN, "static void mlr_note(void)") + fn(MAIN, "static void mlr_take(void)\n{")
            + TEST.replace("XL_STATICS", "next = wrote = 0; said = told = 0;"))


def run(name: str, xl: str) -> tuple[int, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / f"{name}.c", OUT / f"{name}.exe"
    c.write_text(program(xl), encoding="utf-8", newline="\n")
    subprocess.run(host_cc.cmd("-O1", "-w", "-I", str(SRC), str(c), "-o", str(exe)), check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=300)
    return r.returncode, r.stdout


BROKEN = (   # what must not go unnoticed
    ("play is trusted", "return n->how == 's' && !n->taken", "return n->how && !n->taken"),
    ("trusted without play", "|| w->held < XL_PLAY ||", "||"),
    ("trusted though something may have been refused", " || (w->tight && !w->step)) return;", ") return;"),
    ("closed without the step", "if (w->step) n->taken = n->failed = n->again = 0;", "n->taken = n->failed = n->again = 0;"),
    ("closed by the stick", "if (w->step) n->taken = n->failed = n->again = 0;", "if (w->step || w->held >= 150u) n->taken = n->failed = n->again = 0;"),
    ("never closed", "if (w->step) n->taken = n->failed = n->again = 0;", ""),
    ("the mark behind the memory", "        if (!xl_put(&g_xl_note, 1)) {\n            g_xl_note.taken = 0;", "        if (0) {\n            g_xl_note.taken = 0;"),
    ("the mark is not kept by the disk", "    if (!mlr_write(p, t, sync)) return 0;", "    if (!mlr_write(p, t, 0)) return 0;"),
    ("taken though the note cannot be written", "            return old;\n        }\n        g_xl_trial = 1;", "        }\n        g_xl_trial = 1;"),
    ("a failure is forgotten", "    if (n->failed < XL_LOST) n->failed++;\n", ""),
    ("believed again at once", "    n->again = 0;\n}", "    n->again = 1;\n}"),
    ("never believed again", "    if (w->step && n->failed && n->failed < XL_LOST) n->again = 1;\n", ""),
    ("a second failure is forgiven", "    if (w->step && n->failed && n->failed < XL_LOST) n->again = 1;\n", "    if (w->step && n->failed) n->again = 1;\n"),
    ("the others are not told", "        if ((early || crashed) && !excused) rm_blame();   // not the fault of the beta defaults either\n", ""),
    ("a crash behind frame 120 is the fault of the defaults", "if ((early || crashed) &&", "if (early &&"),
    ("a tail that is not mapped counts", "return all > due ? all - due : 0u;", "return all;"),
    ("written behind a crash", "if (!sync && g_xl_over) return 0;", ""),
    ("an older time", "now >= g_xl_w.t + XL_LOOK_US &&", "now - g_xl_w.t >= XL_LOOK_US &&"),
    ("a pool that was not made", "    if (xl_pool_lost()) xl_none();\n", ""),
    ("a failure is not synced", "xl_put(&n, n.taken || n.failed) &&", "xl_put(&n, 0) &&"),
    ("the others are told of every failure", "if ((early || crashed) && !excused) rm_blame();", "if (!excused) rm_blame();"),
    ("what has the blame already counts here too", "    if (excused) return;\n", ""),
    ("a crash is let go", "    g_xl_note.failed = XL_LOST;\n", ""),
    ("a crash of an ordinary start counts", "    if (!g_xl_trial || RM_TRYING", "    if (RM_TRYING"),
    ("the mark stays without the memory", "    g_xl_trial = 0;\n    g_xl_note.taken = 0;\n    xl_put(&g_xl_note, 1);\n}\nstatic void xl_ready", "}\nstatic void xl_ready"),
    ("the note of another version of the game", "if (g_xl_note.game[0] && strcmp(g_xl_note.game, g_game_ver)) {", "if (0) {"),
    ("frame 120 of another version of the game", "    if (g_xl_other) return 0;", "    if (0) return 0;"),
    ("a refusal that was seen is let go", "        if (trial) n->taken = 1;   // also when a step was seen before\n        return;\n", ""),
    ("never lower", "if (n->how && mb < n->least) n->least = mb;", ""),
    ("one look is enough", "v = w->title > kb ? w->title : kb;", "v = kb;"),
    ("a step over any time", "const int late = now - w->t > XL_GAP_US,", "const int late = 0,"),
    ("our own pictures are a step", "#define XL_STEP 26u", "#define XL_STEP 24u"),
    ("the memory for the save is no step", "#define XL_STEP 26u", "#define XL_STEP 28u"),
    ("the note of another plugin", "if (!t || !mark_holds(t, ver)) return;", "if (!t) return;"),
    ("less than 18 underflows", "((size_t)n->least + (MLR_FLEX_LEFT >> 20) - left) << 20", "((size_t)(n->least - left) << 20) + MLR_FLEX_LEFT"),
    ("what works today is taken back", "old < most ? old : most;", "sure;"),
    ("the old rule may run out", "old < most ? old : most;", "old;"),
    ("nothing stays", "#define XL_LEFT 18u", "#define XL_LEFT 0u"),
    ("the dry run takes", "    if (g_xl != 2) return old;", "    if (!g_xl) return old;"),
    ("the dry run is silent", "    xl_verdict(now);\n", ""),
    ("the dry run says it was fine", "const int short_ = mb < ours;", "const int short_ = 0;"),
    ("a title without the reserve is looked at", "g_xl_watch = g_ss_held || g_xl_pool;", "g_xl_watch = 1;"),
    ("the pool without its flag file", "    if (!g_xl_pool) return 0;\n", ""),
    ("the pool forgets what is to come", "more = mb > n->least ? mb - n->least : 0u;", "more = 0u;"),
    ("the upscaler is not taken out", "return xl_tails() + mlr_ups_bytes() + xl_pool_bytes(); }", "return xl_tails() + xl_pool_bytes(); }"),
)


def main() -> int:
    rc, out = run("ok", XL)
    print(out.strip()[-6000:])
    if rc:
        return 1
    for i, (name, a, b) in enumerate(BROKEN):
        assert XL.count(a) == 1, (name, XL.count(a))
        if run(f"broken{i}", XL.replace(a, b))[0] == 0:
            print("NOT caught:", name)
            return 1
    print(len(BROKEN), "broken copies")
    # where it is called: the last start is judged before the other self-healers and before today's guard of the display reserve, the memory taken behind it
    load = MAIN[MAIN.index("attr_public __attribute__((force_align_arg_pointer)) plugin_load("):]
    at = [load.index(k) for k in ("    cr_last_start();", "    xl_last_start();", "    beta_exp_heal();", "g_ss_prev_took = safe_marker(0) == 2;", "if (want) mlr_take();", "xl_ready();")]
    assert at == sorted(at), at
    assert MAIN.count("if (g_xl_watch && !g_xl_io) xl_tick(t_hook_in);") == 2 and MAIN.count("        xl_io(sceKernelGetProcessTime());") == 1
    pool = fn(MAIN, "static int mem_pool_step2(void)\n{")
    assert "if (o.where == MP_OWN && !xl_pool_taken(&in)) { in.own_spare = 0; o = mp_place(&in); }" in pool and "if (!in.physhm) in.own_spare = xl_pool_spare(" in pool
    assert re.search(r"if \(own_room\(in->avail\.flex, in->need\)\) return 1;[^\n]*\n    if \(!xl_pool_mark\(\)\) return 0;\n    sff_keep = ", MAIN) and "sff_keep = in->own_spare;" in MAIN and "SFF_PIECE ? sff_keep :" in FAST
    crash = HOOKS[HOOKS.index("static int g_crash_game_oom") if "static int g_crash_game_oom" in HOOKS else 0:]
    assert crash.index("    XL_CRASHED();") < crash.index("const int spare_hit = SPARE_CRASHED();") and "} else if (XL_TRYING) {" in crash
    assert "#define XL_CRASHED() xl_crashed()" in MAIN and MAIN.index("#define XL_CRASHED()") < MAIN.index('#include "debug_hooks.h"')
    assert '"flex120-%s"' in LAUNCHER[LAUNCHER.index("static void do_retry_game(App *a)"):][:1500]   # RETRY begins anew
    print("PASS test_x3_least")
    return 0


if __name__ == "__main__":
    sys.exit(main())
