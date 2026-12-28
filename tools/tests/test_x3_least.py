#!/usr/bin/env python3
"""X3 LEAST (x3_least.h): the least FlexibleMemory a game leaves in a start, trusted once the game was played, instead of the number at frame 120.

The real mlr_note, mlr_take and xl_* on a model of whole starts: a title that has so much free, a library that takes 29 MB in one piece to load a save
(or is refused, and then nobody plays), our tail of the arena and the pictures of the upscaler beside it. Start after start on one note.
What has to hold: a save that loads with x2 loads in every start, whatever was done before; a note that is wrong ends by itself; and a title
that has paid gets x3 / x4. Then the pieces: what a step is, what counts as a look, the text of the note, the own pool. Broken copies fail."""
import re
import subprocess
import sys
from pathlib import Path

import host_cc

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "x3_least"
rd = lambda n: (SRC / n).read_text(encoding="utf-8").replace("\r\n", "\n")
MAIN, XL, SF, FAST, WANTED = rd("main.c"), rd("x3_least.h"), rd("sysflex.h"), rd("sf_fast.h"), rd("start_wanted.h")
BUSY = rd("busy_memo.h")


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
static char g_said[4000];
#define STAGE(...) do { size_t k = strlen(g_said); if (k < 3600) { snprintf(g_said + k, 399, __VA_ARGS__); strcat(g_said, "\n"); } } while (0)
static struct { int fg_mult, target_hz, framegen, render_mode; } g_cfg;
static uint32_t g_flips, g_vo_submit_flips; static volatile int g_menu_open;
static char g_title_id[16] = "CUSA00001", g_file[128], g_flag[8]; static int g_have, g_writes;
/* the model: what the title has free without us, and what is ours */
static size_t m_title, m_shaved, m_ups, m_pool; static int m_ask;
static int32_t sceKernelAvailableFlexibleMemorySize(size_t *n) { size_t o = m_shaved + m_ups + m_pool; *n = m_title > o ? m_title - o : 0; return 0; }
static size_t total_shaved_bytes(void) { return m_shaved; }
static size_t mlr_ups_bytes(void) { return m_ups; }
static size_t xl_pool_bytes(void);
static int mlr_read(const char *p, char *t, size_t n)
{
    if (!strcmp(p, "/d/x3_least")) { snprintf(t, n, "%s", g_flag); return g_flag[0] != 0; }
    if (strcmp(p, "/d/flex120-CUSA00001")) abort();
    if (g_have) snprintf(t, n, "%s", g_file);
    return g_have;
}
static int sceKernelOpen(const char *p, int f, int m) { (void)f; (void)m; if (strcmp(p, "/d/flex120-CUSA00001")) abort(); return 3; }
static long sceKernelWrite(int fd, const void *b, size_t n) { (void)fd; if (n >= sizeof(g_file)) abort(); memcpy(g_file, b, n); g_file[n] = 0; g_have = 1; g_writes++; return (long)n; }
static int sceKernelClose(int fd) { return fd; }
static int g_ss_held; static long g_pre_mem_phys = 0x127800000L;
static int mlr_on(void) { return 1; }
static void own_alloc_inc(void) { } static void own_alloc_dec(void) { }
static size_t dm_avail(size_t a) { (void)a; return 0; }
static int sceKernelAllocateDirectMemory(long s, long e, size_t n, size_t al, int t, long *p) { (void)s; (void)al; (void)t; *p = e - (long)n; return 0; }
static char g_block[1 << 24];
static int sceKernelMapDirectMemory(void **a, size_t n, int pr, int f, long p, size_t al) { (void)n; (void)pr; (void)f; (void)p; (void)al; *a = g_block; return 0; }
static int sceKernelReleaseDirectMemory(long p, size_t n) { (void)p; (void)n; return 0; }
static void *g_mlr_va; static long g_mlr_phys; static volatile size_t g_mlr_sz; static volatile int g_xl_refused;
"""

TEST = r"""
static size_t xl_pool_bytes(void) { return m_pool; }
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf(" | note '%s'\n", g_have ? g_file : "none"); } } while (0)
typedef struct {
    int free_mb;            /* free without us at the first flip */
    int lib_mb, lib_s;      /* the library: so much, so many seconds behind the first flip; -1: only when the player loads a save */
    int late_mb, late_s;    /* the game takes that much more, slowly, from then on */
    int own_mb;             /* and so much of its own at once, 2 s behind the first flip: it looks like a library */
    int batch;              /* it asks for that memory in a BatchMap */
} Title;
typedef struct { int x, hz, scaled, menu_s, play_s, load, stays; } Player;   /* seconds in menus, then in the game with a stick out half of the time; load: he loads a save in between; stays: he plays on when it does not load */
typedef struct { int got, refused, left, tail; } Start;                /* pictures from the reserve; the library was refused; really free at the least, MB */
static void fresh(void)     /* a new process: every static back */
{
    memset(&g_xl_note, 0, sizeof(g_xl_note)); memset(&g_xl_disk, 0, sizeof(g_xl_disk)); memset(&g_xl_w, 0, sizeof(g_xl_w));
    g_xl_refused = g_xl_on = g_xl_trial = g_xl_pool = g_xl_io = g_xl_stick = 0; g_mlr_sz = 0; g_flips = 0; g_said[0] = 0;
    m_shaved = m_ups = m_pool = 0; m_ask = 0; XL_STATICS
}
static uint64_t T;
static Start run(const Title *t, const Player *p)
{
    Start r = { 0, 0, 1 << 20, 0 };
    fresh();
    g_cfg.fg_mult = p->x; g_cfg.target_hz = p->hz; g_cfg.framegen = 1; g_cfg.render_mode = p->scaled ? 2 : 0; g_ss_held = 1;
    xl_boot(); mlr_take();
    r.got = (int)(g_mlr_sz / SS_RESERVE);
    m_title = MB(t->free_mb); m_shaved = MB(8) + g_mlr_sz;
    if (p->scaled) m_ups = MB(24);
    int asked = 0, own = 0, late = 0, playing = 1;
    const int all = p->menu_s + p->play_s;
    for (int ms = 0; ms < all * 1000 && playing; ms += 20) {
        T += 20000;
        const int s = ms / 1000, in_game = s >= p->menu_s;
        size_t f; sceKernelAvailableFlexibleMemorySize(&f);
        if ((int)(f >> 20) < r.left) r.left = (int)(f >> 20);
        if (!asked && t->lib_mb && (t->lib_s >= 0 ? s >= t->lib_s : p->load && in_game)) {
            asked = 1;
            if (f >= MB(t->lib_mb)) m_title -= MB(t->lib_mb); else { r.refused = 1; g_xl_refused = t->batch; }
        }
        if (!own && t->own_mb && s >= 2) { own = 1; m_title -= MB(t->own_mb); }
        if (r.refused && in_game && !p->stays) playing = 0;                           /* the save does not load: he goes away */
        if (t->late_mb && s >= t->late_s && late < t->late_mb && ms % 1000 == 0) { late++; m_title -= MB(1); }
        if (g_flips < 120) { if (ms % 40 == 0) { g_flips++; if (!g_xl_io) xl_tick(T); if (g_flips == 120) mlr_note(); } continue; }
        if (in_game && playing && s % 2 == 0) xl_pad(1, 0, 0x80, 0x00, 0x80, 0x80);
        xl_io(T);
    }
    T += 60000000ull;
    return r;
}
static void note(const char *s) { g_have = s != 0; if (s) snprintf(g_file, sizeof(g_file), "%s", s); }
#define V " v=9.9-beta1\n"
/* the rule, by hand: 8 of the display reserve, 24 of the upscaler, 8 for a picture, 16 stay; what the old one gives stays given while 8 are left */
static int fits(int least, int asked, int scaled, int left) { int n = asked; while (n > 0 && least < 8 + (scaled ? 24 : 0) + 8 * n + left) n--; return n; }
static int rule(int least, int asked, int scaled) { return fits(least, asked, scaled, 16); }
int main(void)
{
    strcpy(g_flag, "1");
    /* CUSA18723: 74 MB, the library 3 s or 20 s behind the first flip (before and behind frame 120). x2 and an hour of play, then x4 */
    static const Title A = { 74, 29, 3, 0, 0 }, A2 = { 74, 29, 20, 0, 0 }, A3 = { 74, 29, -1, 0, 0 };
    const Title *a[3] = { &A, &A2, &A3 };
    for (int i = 0; i < 3; i++) for (int sc = 0; sc < 2; sc++) {
        note(0);
        Player p = { 2, 120, sc, 40, 400, 1 };
        Start s = run(a[i], &p);
        CHECK(!s.got && !s.refused, "title %d: x2", i);
        CHECK(strstr(g_file, "45 MB least, step" V), "title %d scaled %d: learned", i, sc);
        for (int x = 3; x <= 4; x++) for (int k = 0; k < 3; k++) {
            p.x = x; s = run(a[i], &p);
            CHECK(s.got == rule(45, x - 2, sc) && !s.refused && s.left >= 13 - 8 * !sc, "title %d x%d scaled %d, start %d: %d pictures, refused %d, %d left", i, x, sc, k, s.got, s.refused, s.left);
            CHECK(strstr(g_file, "45 MB least, step" V), "title %d: and the note is closed again", i);
        }
    }
    CHECK(rule(45, 2, 0) == 2 && rule(45, 1, 1) == 0 && rule(66, 2, 1) == 2 && rule(66, 2, 0) == 2 && rule(57, 2, 1) == 1, "the rule by hand");
    /* the hole: starts of ten minutes in the menu, with nothing loaded, in any order with others: nothing is learned from them, no save is ever refused */
    for (int sc = 0; sc < 2; sc++) for (int seed = 0; seed < 40; seed++) {
        unsigned q = (unsigned)seed * 2654435761u + 7u; int four = 0;
        note(0);
        for (int k = 0; k < 14; k++) {
            q = q * 1103515245u + 12345u; const unsigned z = q >> 16;
            Player p = { 2 + (int)(z % 3u), z & 8u ? 120 : 100, sc, z & 16u ? 600 : 30, z & 32u ? 300 : 0, 1 };
            Start s = run(&A3, &p);
            CHECK(!s.refused, "seed %d start %d x%d: a save did not load (%d pictures)", seed, k, p.x, s.got);
            four += s.got;
        }
        if (seed == 0 && !sc) CHECK(four > 0, "it does take something");
    }
    { Player m = { 4, 120, 0, 600, 0, 0 }, g = { 4, 120, 0, 30, 300, 1 };
      note(0); Start s = run(&A3, &m); CHECK(!strstr(g_file, "least"), "ten minutes in the menu: nothing is learned"); (void)s;
      s = run(&A3, &g); CHECK(!s.refused, "and the save loads"); }
    /* a player who begins a new game and does not save: the library was never asked and the number is too high. Also with a title that takes 26 MB of its own at once, which looks like
       a library. Whatever he does then, in any order: two starts pay at the most, and never again */
    static const Title N[2] = { { 74, 29, -1, 0, 0, 0 }, { 100, 29, -1, 0, 0, 26 } };
    int paid = 0;
    for (int i = 0; i < 2; i++) for (int seed = 0; seed < 60; seed++) {
        unsigned q = (unsigned)seed * 2654435761u + 99u; int refused = 0;
        note(0);
        for (int k = 0; k < 14; k++) {
            q = q * 1103515245u + 12345u; const unsigned z = q >> 16;
            Player p = { 2 + (int)(z % 3u), 120, (z >> 4) & 1, 30, z & 32u ? 300 : 3, (z >> 6) & 1 };
            refused += run(&N[i], &p).refused;
        }
        paid += refused;
        CHECK(refused <= 2, "title %d seed %d: %d starts without the save", i, seed, refused);
    }
    CHECK(paid, "the case does come");
    /* a note that is wrong, wherever it comes from (a title that has grown): one start pays when the step is missing, the next one goes by the old rule, the save loads, the number is right from then on */
    { const Title B = { 90, 29, -1, 0, 0 };      /* 61 in truth */
      Player p = { 4, 120, 1, 30, 300, 1 };
      note("72 MB\n90 MB least, step" V); Start s = run(&B, &p); CHECK(s.got == 2, "x4 on its word: %d", s.got);
      note("50 MB\n74 MB least, step" V); s = run(&A3, &p); CHECK(s.got == 2 && s.refused, "x4 + the upscaler: 18 MB are left, the library is refused (%d, %d)", s.got, s.refused);
      CHECK(strstr(g_file, "least, step, open 2" V), "it is believed no longer");
      s = run(&A3, &p); CHECK(s.got <= 1 && !s.refused, "the next start: the old rule, the save loads (%d, %d)", s.got, s.refused);
      CHECK(strstr(g_file, "45 MB least, step" V), "and the number is right");
      for (int k = 0; k < 3; k++) { s = run(&A3, &p); CHECK(!s.got && !s.refused, "from then on: %d %d", s.got, s.refused); } }
    /* a title that asks in a BatchMap: the refusal is seen, and a player who goes on without his save teaches nothing */
    { const Title B = { 74, 29, -1, 0, 0, 0, 1 }; Player p = { 4, 120, 1, 30, 300, 1, 1 };
      note("50 MB\n74 MB least, play" V); Start s = run(&B, &p); CHECK(s.refused && strstr(g_file, "play, open 2" V), "refused in a hook");
      s = run(&B, &p); CHECK(!s.refused && strstr(g_file, "45 MB least, step" V), "the next start is right"); }
    /* a title without such a step, 66 MB (CUSA00341): learned by the play; x3 with the upscaler, 26 MB stay */
    { const Title C = { 66, 0, 0, 0, 0 };
      Player p = { 3, 120, 1, 60, 300, 1 };
      note(0); Start s = run(&C, &p); CHECK(!s.got && strstr(g_file, "66 MB least, play" V), "first start");
      s = run(&C, &p); CHECK(s.got == 1 && s.left == 26 && strstr(g_file, "least, play" V), "x3: %d, %d MB left", s.got, s.left);
      p.x = 4; s = run(&C, &p); CHECK(s.got == 2 && s.left == 18, "x4: %d, %d MB left", s.got, s.left);
      Player look = { 4, 120, 1, 40, 0, 0 };     /* only a look at the menu: once is nothing, twice in a row is one start by the old rule */
      s = run(&C, &look); CHECK(s.got == 2 && strstr(g_file, "play, open 1" V), "a start without play");
      s = run(&C, &p); CHECK(s.got == 2 && strstr(g_file, "66 MB least, play" V), "still believed, and played");
      s = run(&C, &look); s = run(&C, &look); CHECK(s.got == 2 && strstr(g_file, "play, open 2" V), "two in a row");
      s = run(&C, &look); CHECK(!s.got && strstr(g_file, "play, open 2" V), "not believed, and a look teaches nothing");
      s = run(&C, &p); CHECK(!s.got && strstr(g_file, "66 MB least, play" V), "the old rule, and learned again: %d", s.got);
      s = run(&C, &p); CHECK(s.got == 2, "back"); }
    /* only 100 MB beside a tight start: less than 32 MB were free and no step was seen. Something may have been refused: nothing is learned */
    { const Title D = { 60, 0, 0, 0, 0 };
      Player p = { 2, 120, 1, 60, 600, 1 };
      note(0); run(&D, &p); CHECK(!strstr(g_file, "least"), "28 MB free, no step"); }
    /* a title that goes on taking memory: lower at once, also behind the two minutes, and fewer pictures than by the old rule */
    { const Title E = { 110, 0, 0, 60, 500 };
      Player p = { 4, 120, 0, 60, 700, 1 };
      note(0); Start s = run(&E, &p); CHECK(s.got == 0 && strstr(g_file, "50 MB least"), "first");
      s = run(&E, &p); CHECK(s.got == 2, "%d", s.got);
      p.scaled = 1; s = run(&E, &p); CHECK(s.got == 1 && s.left == 10 && !strstr(g_file, "open"), "the old rule would take 2 and run out: %d, %d MB left", s.got, s.left); }
    /* CUSA18723 where frame 120 comes before the library: x3 with the upscaler has 11 MB left and works today. It stays, and is no trial */
    { const Title G = { 84, 33, 20, 0, 0 }; Player p = { 3, 120, 1, 40, 300, 1 };
      note(0); run(&G, &p); CHECK(!strncmp(g_file, "84 MB\n51 MB least, step", 23), "learned");
      for (int k = 0; k < 2; k++) { Start s = run(&G, &p); CHECK(s.got == 1 && !s.refused && s.left == 11 && !strstr(g_file, "open"), "x3: %d, %d MB left", s.got, s.left); } }
    /* off: byte for byte the old note; a second line of an earlier start goes */
    { Player p = { 4, 120, 0, 30, 300, 1 }; g_flag[0] = 0;
      note(0); Start s = run(&A, &p); CHECK(!s.got && !strcmp(g_file, "45 MB\n") && !strstr(g_said, "LEAST"), "off: %s", g_said);
      note("45 MB\n45 MB least, step" V); s = run(&A, &p); CHECK(!s.got && !strcmp(g_file, "45 MB\n"), "off, with a note");
      p.hz = 100; note("400 MB\n"); s = run(&A, &p); CHECK(!s.got, "off: none at 100 Hz");
      strcpy(g_flag, "0"); note(0); s = run(&A, &p); CHECK(!strcmp(g_file, "45 MB\n"), "\"0\" is off");
      strcpy(g_flag, "1"); note("400 MB\n"); s = run(&A, &p); CHECK(s.got == 1, "on: one at 100 Hz, for x4 too: %d", s.got); }
    /* the pieces: a step */
    { static const struct { int from, to, gap_ms, step; const char *say; } k[] = {
        { 74, 45, 100, 1, "in one piece" }, { 74, 50, 100, 1, "24" }, { 74, 51, 100, 0, "23" }, { 74, 45, 9000, 1, "a loading of 9 s" }, { 74, 45, 12000, 0, "nobody looked for 12 s" } };
      for (unsigned i = 0; i < sizeof(k) / sizeof(k[0]); i++) {
        XlWatch w = { 0 }; uint64_t t = 1000000;
        for (int j = 0; j < 30; j++) xl_look(&w, t += 100000, MB(k[i].from), 0);
        t += (uint64_t)k[i].gap_ms * 1000u - 100000u;
        for (int j = 0; j < 30; j++) xl_look(&w, t += 100000, MB(k[i].to), 0);
        CHECK(w.step == k[i].step && w.least >> 10 == (unsigned)k[i].to, "step %s: %d, least %u", k[i].say, w.step, w.least >> 10);
      }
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
    { static const char *const bad_t[] = { "", "74", "74 MB", "74 MB\n", "74 MB\n45 MB least, step", "74 MB\n45 MB least, st v=9.9-beta1\n", "74 MB\n45 MB least, step v=9.9\n", "74 MB\n45 MB least, step v=9.9-beta12\n", "74 MB\nMB v=9.9-beta1\n" };
      XlNote n; char t[96];
      for (unsigned i = 0; i < sizeof(bad_t) / sizeof(bad_t[0]); i++) { xl_parse(bad_t[i], &n, VCFG_TRACE_VERSION); CHECK(!n.how && !n.open && n.at120 == (i ? 74u : 0u), "'%s'", bad_t[i]); }
      for (int i = 0; i < 6; i++) { const XlNote a = { 74, 45, i & 1 ? 's' : 'p', i / 2 }; xl_format(t, sizeof(t), &a, VCFG_TRACE_VERSION); xl_parse(t, &n, VCFG_TRACE_VERSION); CHECK(n.at120 == 74 && n.least == 45 && n.how == a.how && n.open == a.open && atoi(t) == 74, "'%s'", t); }
      const XlNote big = { 4000000000u, 4000000000u, 's', 2 }; CHECK(xl_format(t, sizeof(t), &big, "2.38-beta2-something") < (int)sizeof(t), "room"); }
    for (unsigned l = 0; l < 120; l++) for (int k = 0; k < 8; k++) { const XlNote n = { 0, l, 's', 0 }; const int asked = 1 + (k & 1), sc = k >> 1 & 1;
        for (int old = 0; old <= asked; old++) { const int s = fits((int)l, asked, sc, 16), m = fits((int)l, asked, sc, 8), want = s > old ? s : m < old ? m : old;
            CHECK(xl_count(&n, asked, old, sc) == want, "least %u, x%d, scaled %d, old %d: %d", l, asked + 2, sc, old, xl_count(&n, asked, old, sc)); } }
    /* an own pool: 32 MB of the title's. What it will still take, and 24 */
    { fresh(); g_xl_on = 1; m_shaved = MB(6);
      g_xl_note = (XlNote){ 66, 66, 'p', 0 }; CHECK(xl_pool_spare(MB(60)) == MB(24) && g_xl_pool, "60 free, nothing to come: 24 stay");
      g_xl_note.least = 60; CHECK(xl_pool_spare(MB(60)) == MB(30), "6 to come");
      g_xl_note.least = 30; CHECK(xl_pool_spare(MB(60)) == MB(52), "36 to come: it would go under 16 with the old 48"); g_xl_note.least = 37; CHECK(xl_pool_spare(MB(60)) == MB(48), "29 to come: 19 stay by the old rule, as today");
      g_xl_note.open = 1; CHECK(xl_pool_spare(MB(60)), "open once"); g_xl_note.open = 2; CHECK(!xl_pool_spare(MB(60)), "twice"); g_xl_note.open = 0; g_xl_note.how = 0; CHECK(!xl_pool_spare(MB(60)), "not known");
      g_xl_on = 0; g_xl_pool = 0; g_xl_note.how = 's'; CHECK(!xl_pool_spare(MB(60)) && !g_xl_pool, "off"); }
    { MpIn in; memset(&in, 0, sizeof(in)); in.need = MB(32); in.own_on = 1; in.avail.flex = (int64_t)MB(60);
      CHECK(mp_place(&in).where == MP_REFUSE, "60 MB, the old rule"); in.own_spare = MB(24); CHECK(mp_place(&in).where == MP_OWN, "with the note"); in.own_spare = MB(30); CHECK(mp_place(&in).where == MP_REFUSE, "6 more to come"); }
    /* the player restarts the game from the menu: a start on trial says nothing */
    { fresh(); g_xl_on = g_xl_trial = 1; g_flips = 200; m_title = MB(60); g_ss_held = 1; g_xl_note = (XlNote){ 74, 45, 'p', 0 }; g_xl_disk = g_xl_note;
      for (int i = 0; i < 9; i++) xl_io(T += 100000); CHECK(!strcmp(g_file, "74 MB\n45 MB least, play, open 1" V), "on trial");
      xl_wanted(1); CHECK(!strcmp(g_file, "74 MB\n45 MB least, play" V), "taken back"); for (int i = 0; i < 300; i++) xl_io(T += 100000); CHECK(!strcmp(g_file, "74 MB\n45 MB least, play" V), "and nothing more");
      xl_wanted(0); for (int i = 0; i < 300; i++) xl_io(T += 100000); CHECK(!strcmp(g_file, "74 MB\n45 MB least, play, open 1" V), "the system refused"); }
    /* the stick: not with the menu open, not while the system has the pad, not from a pad that is gone, not for a drift */
    { fresh(); g_xl_on = 1; xl_pad(1, 0, 0x60, 0x90, 0x80, 0x80); CHECK(!g_xl_stick, "drift"); xl_pad(0, 0, 0, 0, 0, 0); CHECK(!g_xl_stick, "gone"); xl_pad(1, 0x80000000u, 0, 0x80, 0x80, 0x80); CHECK(!g_xl_stick, "the system has it");
      g_menu_open = 1; xl_pad(1, 0, 0, 0x80, 0x80, 0x80); CHECK(!g_xl_stick, "our menu"); g_menu_open = 0;
      for (int i = 0; i < 4; i++) { g_xl_stick = 0; xl_pad(1, 0, i == 0 ? 0 : 0x80, i == 1 ? 0xFF : 0x80, i == 2 ? 0x10 : 0x80, i == 3 ? 0xF0 : 0x80); CHECK(g_xl_stick, "axis %d", i); } }
    printf("%d wrong\n", bad);
    return bad != 0;
}
"""


def program(xl: str) -> str:
    # function statics that a new process starts with at 0: made file statics so that the model can start again
    for k in ("static uint64_t next, wrote;", "static int said;"):
        assert xl.count(k) == 1, k
        xl = xl.replace(k, "")
    names = "static uint64_t next, wrote; static int said;\n"
    core = SF[SF.index("enum { MP_DM = 1"):SF.index("static inline const char *mp_name")]
    return (PRE + "#include \"mem_fit.h\"\n" + core + BUSY[BUSY.index("/* mark core"):BUSY.index("/* end mark core */")] + "\n"
            + re.search(r"#define MLR_FLEX_LEFT [^\n]*\n", MAIN)[0] + re.search(r"static void mlr_path[^\n]*\n", MAIN)[0]
            + fn(MAIN, "static int mlr_count(int more, size_t flex, int scaled)") + fn(MAIN, "static int mlr_write(const char *p, const char *t)\n{")
            + names + xl + fn(MAIN, "static void mlr_note(void)") + fn(MAIN, "static void mlr_take(void)\n{")
            + TEST.replace("XL_STATICS", "next = wrote = 0; said = g_xl_was = g_xl_over = 0;"))


def run(name: str, xl: str) -> tuple[int, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / f"{name}.c", OUT / f"{name}.exe"
    c.write_text(program(xl), encoding="utf-8", newline="\n")
    subprocess.run(host_cc.cmd("-O1", "-w", "-I", str(SRC), str(c), "-o", str(exe)), check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=300)
    return r.returncode, r.stdout


BROKEN = (   # what must not go unnoticed
    ("trusted without play", "|| w->held < XL_PLAY ", ""),
    ("trusted though something may have been refused", " || (w->tight && !w->step)) return;", ") return;"),
    ("no trial", "if (n > old) g_xl_trial = 1;", ""),
    ("an open note is believed", "return n->how && n->open < XL_OPEN;", "return n->how;"),
    ("one step missing is let go", "(n->how == 's' && !w->step) || was ? XL_OPEN : 1", "was ? XL_OPEN : 1"),
    ("closed without play", "w->held >= XL_AGAIN ? 0", "w->from ? 0"),
    ("a refusal that was seen is let go", "n->open = w->refused ? XL_OPEN : w->held", "n->open = w->held"),
    ("never two in a row", " || was ? XL_OPEN : 1;", " ? XL_OPEN : 1;"),
    ("never lower", "if (n->how && mb < n->least) n->least = mb;", ""),
    ("one look is enough", "v = w->title > kb ? w->title : kb;", "v = kb;"),
    ("a step over any time", "const int late = now - w->t > XL_GAP_US,", "const int late = 0,"),
    ("the note of another version", "if (!t || !mark_holds(t, ver)) return;", "if (!t) return;"),
    ("less than 16 underflows", "((size_t)n->least + (MLR_FLEX_LEFT >> 20) - left) << 20", "((size_t)(n->least - left) << 20) + MLR_FLEX_LEFT"),
    ("what works today is taken back", "old < most ? old : most;", "sure;"),
    ("the old rule may run out", "old < most ? old : most;", "old;"),
    ("nothing stays", "#define XL_LEFT 16u", "#define XL_LEFT 0u"),
    ("the pool forgets what is to come", "more = mb > n->least ? mb - n->least : 0u;", "more = 0u;"),
    ("the restart leaves it open", "    g_xl_note.open = g_xl_was;\n", ""),
    ("the restart is written over", "g_xl_over = on;", "g_xl_over = 0;"),
    ("the upscaler is not taken out", "total_shaved_bytes() + mlr_ups_bytes() + xl_pool_bytes(); }", "total_shaved_bytes() + xl_pool_bytes(); }"),
    ("only the reserve writes", "if (!g_ss_held && !g_xl_trial && !g_xl_pool && !xl_wanted_mult()) return;", "if (!g_xl_pool) return;"),
)


def main() -> int:
    rc, out = run("ok", XL)
    print(out.strip()[-3000:])
    if rc:
        return 1
    for i, (name, a, b) in enumerate(BROKEN):
        assert XL.count(a) == 1, (name, XL.count(a))
        rc, _ = run("broken%d" % (i % 2), XL.replace(a, b))
        assert rc == 1, f"not caught: {name} ({rc})"
    print(len(BROKEN), "broken copies")
    # the wiring
    load = MAIN[MAIN.index("plugin_load(s32 argc"):]
    assert load.index("dml_start(") < load.index("xl_boot();") < load.index("if (want) mlr_take();"), "the note is read before the reserve is taken"
    io = fn(MAIN, "static void *io_thread(void *arg)\n{")
    assert io.count("xl_io(sceKernelGetProcessTime());") == 1
    assert MAIN.count("if (g_xl_on && !g_xl_io) xl_tick(t_hook_in);") == 2, "both flip hooks, only until the io thread looks"
    assert "xl_pad(st.connected, st.buttons, st.lx, st.ly, st.rx, st.ry);" in fn(MAIN, "static void *pad_poll_thread(void *arg)\n{"), "our own thread, never one of the game"
    step2 = fn(MAIN, "static int mem_pool_step2(void)\n{")
    assert step2.index("in.own_spare = xl_pool_spare(") < step2.index("mp_place(&in)") < step2.index("if (g_sfp.own) xl_pool_taken(&in);")
    assert "    sff_keep = in->own_spare;" in fn(MAIN, "static void xl_pool_taken(const MpIn *in)"), "both places that ask for the room"
    assert "sff_keep : SFF_KEEP_PIECE" in FAST and "xl_wanted(on);" in WANTED
    hooks = rd("debug_hooks.h")
    batch = fn(hooks, "static int32_t handle_game_batch_map(")
    assert batch.index("if (!own_alloc_now()) {\n        int has_flex_op") < batch.index("if (has_flex_op && r != 0) g_xl_refused = 1;"), "the game's, not ours"
    print("PASS test_x3_least")
    return 0


if __name__ == "__main__":
    sys.exit(main())
