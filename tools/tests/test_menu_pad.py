#!/usr/bin/env python3
"""pad_keep.h: what is pressed in the menu is not for the game, and without a menu on the screen the pad is the game's.

The console of test_menu_close_save.py with the real menu (pad_menu_real on its own thread) and the real pad_keep on the reads of a
game, millisecond by millisecond: fingers that press and let go at random, a game that reads one state or a bundle of them at its own
pace, a second player whose pad is never touched, frames that carry the menu or do not, a menu's thread that stands still, a pad that is
switched off, the question about a new output rate. And a game that reads the pad on two threads at once.
Every press has an owner when it is made. The menu's never reaches the game, not even while it is still held after the menu has
closed; the game's reaches it at its next read. Then the note that leaves the hook out of a game after two starts that ended too early,
and the places in main.c. Broken copies fail.
"""
import concurrent.futures
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
CS = (HERE / "test_menu_close_save.py").read_text(encoding="utf-8")
exec(compile(CS[:CS.index("\nM = [")].replace("__file__", repr(str(HERE / "test_menu_close_save.py"))).replace('"menu_close_save"\n', '"menu_pad"\n'), "test_menu_close_save.py", "exec"))
SRC = ROOT / "classic" / "source"
KEEP = (SRC / "pad_keep.h").read_text(encoding="utf-8")


def part(a: str, b: str) -> str:
    return KEEP[KEEP.index(a):KEEP.index(b)]


CORE = part("#define PAD_ALIVE_US", "/* end pad keep core */")
NOTE = part("/* pad note core", "/* end pad note core */")
STUBS += r"""
#define PAD_L2 0x0100u
#define PAD_R2 0x0200u
static volatile uint64_t g_pad_game_t, g_pad_read_first, g_pad_read_t;
static volatile int32_t g_pad_menu_h = 100;
static int g_padhook_s = 1, g_padhook_r = 1;
#define REM_REC(h, p, n) ((void)0)
#define REM_PLAY(h, p, n) ((void)0)
#define REM_AUTO(p, n) ((void)0)
"""
PROGRAM = PROGRAM[:PROGRAM.index("static int part_a(void)")] + r"""
#define N 14
static const uint32_t B[N] = { PAD_CROSS, PAD_CIRCLE, PAD_UP, PAD_DOWN, PAD_LEFT, PAD_RIGHT, PAD_SQUARE, PAD_TRIANGLE, PAD_L3, PAD_R3, PAD_L2, PAD_R2, 0x400u, PAD_OPTIONS };
enum { GAME, MENU, EITHER };
static uint32_t g_rnd = 1;
static uint32_t rnd(uint32_t n) { g_rnd ^= g_rnd << 13; g_rnd ^= g_rnd >> 17; g_rnd ^= g_rnd << 5; return g_rnd % n; }
typedef struct { uint32_t down, up; uint8_t own[N]; } Hand;   /* up: a read of the game has seen it let go */
typedef struct { PadDataRaw d; Hand h; } Sample;
static Hand g_hand[2];                     /* what the fingers do, and whom each press is for */
static Sample g_hist[2][64]; static int g_nhist[2];   /* the library's buffer: a state every 4 ms, for the game and for the menu */
static PadDataRaw g_newest;
static int g_plugged = 1;                  /* the first pad: 0 switched off, 2 there and does not say so */
static int g_t, g_next_poll, g_next_game[2], g_pace[2], g_many, g_frame, g_carry, g_dead, g_seen_since[2], g_menu_was, g_closed_unread[2];
static int g_leaks, g_kept, g_made, g_reads, g_press, g_of_menu; static char g_first[200];
static int visible(void) { return g_menu_open && g_menu_seen; }
static void finger(int who, int b, int on)
{
    Hand *h = &g_hand[who];
    if (!on) { h->down &= ~B[b]; h->up &= ~B[b]; return; }
    if (h->down & B[b] || (!who && !g_plugged)) return;
    h->down |= B[b];
    const int ask = g_hz_confirm_until > g_now, xo = B[b] == PAD_CROSS || B[b] == PAD_CIRCLE;
    h->own[b] = who ? GAME : g_dead ? EITHER : visible() ? MENU : !(h->up & B[b]) && h->own[b] != GAME ? EITHER : g_menu_open || g_closed_unread[who] || g_menu_was ? EITHER : ask && xo ? MENU
              : xo && g_pad_answer_until > g_now ? EITHER : GAME;
    g_press++; g_of_menu += h->own[b] == MENU;
}
static void told(int who, int b, const char *what)
{
    snprintf(g_first, sizeof(g_first), "%s: %d ms, pad %d, button %x, menu %d/%d, held %x, down %x, question %d, answered %d", what, g_t, who, B[b], g_menu_open, g_menu_seen, (unsigned)(g_pad_word & PK_BTN), (unsigned)(g_pad_word >> 24 & PK_BTN), g_hz_confirm_until > g_now, g_pad_answer_until > g_now);
}
static void game_read(int who)
{
    PadDataRaw p[64];
    const int n = g_many ? g_nhist[who] : 1, first = g_many ? 0 : g_nhist[who] - 1;
    if (!g_nhist[who]) return;
    for (int i = 0; i < n; i++) p[i] = g_hist[who][first + i].d;
    pad_game_read(100 + who, p, n);
    g_reads++;
    if (who) for (int i = 0; i < n; i++) if (memcmp(&p[i], &g_hist[who][first + i].d, sizeof(p[i]))) { if (!g_kept++) told(who, 0, "the second player's pad"); }
    for (int i = 0; i < n; i++) {
        const Hand *h = &g_hist[who][first + i].h;
        if (p[i].buttons & ~h->down) g_made++;
        for (int b = 0; b < N; b++) if (h->down & B[b]) {
            const int got = (p[i].buttons & B[b]) != 0;
            /* the owner now, too: a menu that came on the screen takes over what is down */
            if ((h->own[b] == MENU || (g_hand[who].own[b] == MENU && !g_many)) && got) { if (!g_leaks++) told(who, b, "seen"); }
            if (h->own[b] == GAME && !got && !g_seen_since[who] && !g_dead) { if (!g_kept++) told(who, b, "kept"); }
        }
        if (!who && !g_dead && visible() && (p[i].lx != 0x80 || p[i].l2 || p[i].r2)) g_leaks++;
    }
    g_hand[who].up |= ~g_hist[who][g_nhist[who] - 1].h.down;
    g_nhist[who] = 0; g_seen_since[who] = !who && visible(); g_closed_unread[who] = 0;
}
static void ms(void)
{
    g_t++; g_now += 1000ull;
    if (g_t % 4 == 0) for (int w = 0; w < 2; w++) {
        if (g_nhist[w] == 64) { memmove(g_hist[w], g_hist[w] + 1, sizeof(g_hist[w][0]) * 63); g_nhist[w] = 63; }
        Sample *s = &g_hist[w][g_nhist[w]++];
        memset(s, 0, sizeof(*s));
        s->h = g_hand[w]; s->d.buttons = g_hand[w].down; s->d.lx = (uint8_t)(0x80 + g_t % 40); s->d.ly = s->d.rx = s->d.ry = 0x80;
        s->d.l2 = g_hand[w].down & PAD_L2 ? 255 : 0; s->d.r2 = g_hand[w].down & PAD_R2 ? 200 : 0; s->d.timestamp = g_now;
        s->d.connected = w || g_plugged == 1; if (!w && !g_plugged) s->d.buttons = s->d.l2 = s->d.r2 = 0;
        if (!w) { g_newest = s->d; g_newest.lx = 0x80; }
    }
    if (g_t % g_frame == 0) { g_flips++; if (g_menu_open && g_carry) { g_menu_drawn = g_flips; g_menu_seen = 1; } }
    if (g_t % 5 == 0) { hz_flush_confirm_save_io(); hz_io_tick(g_now); menu_save_io(g_now); }
    if (!g_dead && g_t >= g_next_poll) {
        g_pad_menu_t = g_now; pad_menu_real(&g_newest);
        g_next_poll = g_t + 16 + (int)rnd(4);
    }
    if (visible()) { g_seen_since[0] = 1; for (int b = 0; b < N && !g_dead; b++) g_hand[0].own[b] = MENU; }
    if (g_menu_was && !g_menu_open) g_closed_unread[0] = 1;
    g_menu_was = g_menu_open;
    for (int w = 0; w < 2; w++) if (g_t >= g_next_game[w]) { game_read(w); g_next_game[w] = g_t + g_pace[w]; }
}
static void run_ms(int n) { while (n-- > 0) ms(); }
static void let_go(void) { for (int w = 0; w < 2; w++) g_hand[w].down = 0; }
static void combo(int n) { let_go(); run_ms(80); finger(0, 8, 1); finger(0, 9, 1); run_ms(n); }
static void play(int n)                    /* fingers at random for n ms */
{
    while (n > 0) {
        const int k = 5 + (int)rnd(90), w = rnd(5) == 0;
        int b = (int)rnd(N);
        finger(w, b, !(g_hand[w].down & B[b]));
        if (g_hand[0].down & PAD_L3 && g_hand[0].down & PAD_R3) finger(0, 8, 0);          /* the menu is opened on purpose only */
        run_ms(k); n -= k;
    }
}
#define OK() do { if (g_leaks || g_kept || g_made) { printf("FAIL %s (seed %u): %d pressed in the menu and seen by the game, %d kept from it, %d never pressed; %s\n", g_part, seed, g_leaks, g_kept, g_made, g_first); return 1; } } while (0)
static int random_play(uint32_t seed)
{
    g_rnd = seed * 2654435761u | 1u;
    start(PROFILE); g_pad_word = 0; g_plugged = 1; memset(g_hand, 0, sizeof(g_hand));
    g_leaks = g_kept = g_made = 0; g_nhist[0] = g_nhist[1] = 0; g_t = g_next_poll = g_next_game[0] = g_next_game[1] = 0; g_dead = 0; g_carry = 1; g_menu_was = 0;
    g_closed_unread[0] = g_seen_since[0] = 1; g_closed_unread[1] = g_seen_since[1] = 0;
    g_frame = seed % 3 == 0 ? 33 : seed % 3 == 1 ? 16 : 8; g_pace[0] = 4 + (int)rnd(40); g_pace[1] = 4 + (int)rnd(40); g_many = seed % 4 == 3;
    run_ms(200);
    g_part = "the game alone"; play(3000); OK();
    for (int i = 0; i < 4; i++) {
        g_part = "the menu"; combo(3300); CHECK(g_menu_open && g_menu_seen); OK();
        play(300 + (int)rnd(4000)); OK();                                /* works the menu, closes it at some point or not */
        g_part = "closed"; let_go(); run_ms(60);
        for (int k = 0; g_menu_open && k < 4; k++) { finger(0, 1, 1); run_ms(40 + (int)rnd(900)); OK(); if (rnd(2)) { finger(0, 0, 1); finger(0, 10, 1); run_ms(100); } finger(0, 1, 0); run_ms(60); }
        CHECK(!g_menu_open); play(1500); OK();
        g_part = "the question"; let_go(); run_ms(400);
        if (!g_hz_confirm_until) { g_out_hz = 120; g_cfg.target_hz = 120; g_hz_confirm_until = g_now + 15000000ull; }
        for (int k = 0; k < 40 && g_hz_confirm_until; k++) play(200);
        play(1000); OK(); let_go(); run_ms(16000); CHECK(!g_hz_confirm_until); OK();
    }
    g_part = "the game does not read meanwhile"; let_go(); run_ms(100); g_next_game[0] = g_t + 1000000; combo(3300); CHECK(g_menu_open); let_go(); run_ms(60); finger(0, 1, 1); finger(0, 6, 1); run_ms(60);
    CHECK(!g_menu_open); g_hand[0].own[1] = g_hand[0].own[6] = MENU; g_nhist[0] = 1; g_hist[0][0].h = g_hand[0]; g_hist[0][0].d = g_newest; g_next_game[0] = g_t + 1; run_ms(400); OK(); let_go(); run_ms(100); play(500); OK();
    g_part = "the pad is switched off"; combo(3300); CHECK(g_menu_open); let_go(); run_ms(200); OK(); g_plugged = 0; run_ms(60); CHECK(!g_menu_open); play(500); OK(); g_plugged = 1; run_ms(100); play(500); OK();
    let_go(); run_ms(60); g_plugged = 0; run_ms(60); g_newest.connected = 0; g_plugged = 2; combo(3300); CHECK(g_menu_open); run_ms(300); CHECK(g_menu_open); finger(0, 1, 1); run_ms(60); finger(0, 1, 0); run_ms(60); CHECK(!g_menu_open); OK(); g_plugged = 1;     /* one that never says it is there works all the same */
    g_part = "a frame without the menu"; combo(3300); CHECK(g_menu_open); let_go(); g_carry = 0; run_ms(62 * g_frame + 60); CHECK(!g_menu_open);
    run_ms(60); play(1000); OK();
    g_carry = 0; combo(3300 + 62 * g_frame); CHECK(!g_menu_open); { int seen = 0; for (int k = 0; k < 40; k++) { PadDataRaw q; memset(&q, 0, sizeof(q)); q.buttons = PAD_L3 | PAD_R3; pad_game_read(100, &q, 1); seen += q.buttons == (PAD_L3 | PAD_R3); } CHECK(seen == 40); }
    let_go(); run_ms(100); play(1000); OK(); g_carry = 1;                  /* never shown: nothing is ever taken from the game */
    return 0;
}
static uint32_t one(int32_t h, uint32_t b) { PadDataRaw q; memset(&q, 0, sizeof(q)); q.buttons = b; q.lx = 7; q.l2 = b & PAD_L2 ? 255 : 0; pad_game_read(h, &q, 1); return q.buttons | (q.lx == 0x80 ? 0x01000000u : 0u) | (q.l2 ? 0x02000000u : 0u); }
#define HID 0x01000000u
/* a game with two threads that read the pad, while the menu closes and circle is still down */
#ifdef _WIN32
__declspec(dllimport) void *__stdcall CreateThread(void *, size_t, unsigned long(__stdcall *)(void *), void *, unsigned long, unsigned long *);
__declspec(dllimport) unsigned long __stdcall WaitForSingleObject(void *, unsigned long);
#else
#include <pthread.h>
#define __stdcall
static void *thread_run(void *a) { void **q = (void **)a; ((unsigned long (*)(void *))q[0])(q[1]); return 0; }
static void *CreateThread(void *sec, size_t stack, unsigned long (*fn)(void *), void *arg, unsigned long fl, unsigned long *id)
{
    static void *a[8][2]; static int n; void **q = a[n++ % 8]; pthread_t t;
    (void)sec; (void)stack; (void)fl; (void)id; q[0] = (void *)fn; q[1] = arg;
    return pthread_create(&t, 0, thread_run, q) ? 0 : (void *)t;
}
static unsigned long WaitForSingleObject(void *t, unsigned long ms) { (void)ms; return (unsigned long)pthread_join((pthread_t)t, 0); }
#endif
static volatile uint32_t g_down; static volatile int g_step, g_leak2, g_lost2; static volatile int g_did[2];
static unsigned long __stdcall reader(void *arg)
{
    const int me = (int)(intptr_t)arg; int step = 0, n = 0;
    while (step >= 0) {
        const int s = __atomic_load_n(&g_step, __ATOMIC_ACQUIRE);
        if (s != step) { step = s; n = 0; if (s < 0) break; }
        PadDataRaw q; memset(&q, 0, sizeof(q)); q.buttons = __atomic_load_n(&g_down, __ATOMIC_ACQUIRE);
        pad_keep(&q, 1, 1000);
        if (step < 1000000000 && __atomic_load_n(&g_step, __ATOMIC_ACQUIRE) == step) {   /* not while it changes */
            if ((step % 4 == 1 || step % 4 == 2) && q.buttons) g_leak2++;            /* the menu; it has closed and circle is still down */
            if (step % 4 == 0 && step && n > 4 && q.buttons != PAD_CIRCLE) g_lost2++;  /* pressed anew: the game's */
        }
        if (++n == 6) __atomic_store_n(&g_did[me], step, __ATOMIC_RELEASE);
    }
    return 0;
}
static int two_threads(int rounds)
{
    void *t[2]; g_pad_word = 0; g_pad_menu_t = 1000; g_hz_confirm_until = g_pad_answer_until = 0; g_menu_open = 0; g_menu_seen = 1; g_step = 0; g_down = 0;
    for (int i = 0; i < 2; i++) t[i] = CreateThread(0, 0, reader, (void *)(intptr_t)i, 0, 0);
    for (int s = 1; s <= 4 * rounds; s++) {
        if (s % 4 != 2) { __atomic_store_n(&g_step, 1000000000 + s, __ATOMIC_RELEASE); while (__atomic_load_n(&g_did[0], __ATOMIC_ACQUIRE) != 1000000000 + s || __atomic_load_n(&g_did[1], __ATOMIC_ACQUIRE) != 1000000000 + s) ; }
        if (s % 4 == 1) { g_menu_open = 1; g_down = PAD_CIRCLE; } else if (s % 4 == 2) g_menu_open = 0; else g_down = s % 4 == 3 ? 0 : PAD_CIRCLE;
        if (s % 4 == 1) { g_menu_shows++; PadDataRaw q; memset(&q, 0, sizeof(q)); pad_keep(&q, 1, 1000); }
        __atomic_store_n(&g_step, s, __ATOMIC_RELEASE);
        while (__atomic_load_n(&g_did[0], __ATOMIC_ACQUIRE) != s || __atomic_load_n(&g_did[1], __ATOMIC_ACQUIRE) != s) ;
    }
    __atomic_store_n(&g_step, -1, __ATOMIC_RELEASE);
    for (int i = 0; i < 2; i++) WaitForSingleObject(t[i], 0xFFFFFFFFul);
    if (g_leak2 || g_lost2) { printf("FAIL two threads: %d reads saw the menu's circle, %d lost the game's\n", g_leak2, g_lost2); return 1; }
    return 0;
}
static int by_hand(void)
{
    g_pad_menu_h = 1;
    g_part = "a thread that stands still"; start(PROFILE); g_pad_word = 0;
    CHECK(one(1, PAD_CROSS) == PAD_CROSS); g_menu_open = g_menu_seen = 1; g_menu_shows++; g_pad_menu_t = g_now;
    CHECK(one(1, PAD_CROSS) == HID); g_pad_menu_t = g_now + 7; CHECK(one(1, PAD_CROSS) == HID && one(1, PAD_CROSS) == HID); g_now += 900000ull; CHECK(one(1, 0) == HID); g_now += 200000ull;
    CHECK(one(1, PAD_CROSS) == HID && one(1, PAD_CROSS) == 0 && one(1, 0) == 0 && one(1, PAD_CROSS) == PAD_CROSS);   /* one read, then what was down until it is let go */
    g_pad_menu_t = g_now; CHECK(one(1, PAD_CROSS) == HID); g_menu_open = 0;
    g_part = "one by one"; CHECK(one(1, PAD_CIRCLE | PAD_UP | PAD_L2) == HID && one(1, PAD_CIRCLE | PAD_UP | PAD_L2 | PAD_SQUARE) == PAD_SQUARE);
    CHECK(one(1, PAD_CIRCLE | PAD_L2) == 0 && one(1, PAD_CIRCLE | PAD_UP | PAD_L2) == PAD_UP && one(1, PAD_UP) == PAD_UP && one(1, PAD_CIRCLE | PAD_L2) == (PAD_CIRCLE | PAD_L2 | 0x02000000u));
    g_part = "between two reads of the game"; one(1, 0); g_menu_shows++; CHECK(one(1, PAD_CIRCLE) == HID && one(1, PAD_CIRCLE) == 0 && one(1, 0) == 0 && one(1, PAD_CIRCLE) == PAD_CIRCLE);
    g_part = "the question"; one(1, 0); CHECK(one(1, PAD_CROSS) == PAD_CROSS); g_hz_confirm_until = g_now + 15000000ull; CHECK(one(1, PAD_CROSS) == PAD_CROSS && one(1, PAD_CROSS | PAD_UP) == (PAD_CROSS | PAD_UP));   /* held since before it: the game's */
    CHECK(one(1, 0) == 0 && one(1, PAD_CROSS) == 0 && one(1, PAD_CROSS | PAD_SQUARE) == PAD_SQUARE); g_hz_confirm_until = 0; g_pad_answer_until = g_now + 300000ull;
    CHECK(one(1, PAD_CROSS) == 0 && one(1, 0) == 0 && one(1, PAD_CIRCLE) == 0); g_now += 400000ull; CHECK(one(1, PAD_CIRCLE) == 0 && one(1, 0) == 0 && one(1, PAD_CIRCLE) == PAD_CIRCLE);
    g_part = "other pads"; g_menu_open = 1; g_pad_menu_t = g_now; for (int h = 2; h < 30; h++) CHECK(one(h, PAD_CROSS) == PAD_CROSS); CHECK(one(1, PAD_CROSS) == HID); g_menu_open = 0;
    for (int h = 2; h < 30; h++) CHECK(one(h, PAD_CROSS) == PAD_CROSS); CHECK(one(1, PAD_CROSS) == HID && one(1, 0) == 0 && one(1, PAD_CROSS) == PAD_CROSS);     /* nor do their reads end what is kept of this one */
    g_part = "the line in the menu"; g_pad_game_t = 0; one(2, 0); CHECK(!g_pad_game_t); g_padhook_r = 0; g_menu_open = 1; CHECK(one(1, PAD_CROSS) == PAD_CROSS && !g_pad_game_t); g_padhook_r = 1; one(1, 0); CHECK(g_pad_game_t); g_menu_open = 0; one(1, 0);
    g_now += 1000000ull; one(2, 0); CHECK(g_pad_game_t); one(1, 0); g_now += 1500000ull; one(2, 0); CHECK(g_pad_game_t); g_now += 1000000ull; one(2, 0); CHECK(!g_pad_game_t); one(1, 0); CHECK(g_pad_game_t);     /* the game has opened the pad anew */
    g_part = "the system's own mark"; g_pad_menu_t = g_now; g_menu_open = 1; CHECK(one(1, 0x80000000u) == (0x80000000u | HID)); g_menu_open = 0; one(1, 0x80000000u); CHECK(one(1, 0x80000000u) == 0x80000000u);

    g_part = "the note"; g_now = 5000000ull; g_menu_seen = 0; put_file("pad_hook", 0); put_file("pad-TITLE00001.txt", 0);
    char t[64];
#define TEXT(x) (mem_read_text(LOG_DIR "/pad-TITLE00001.txt", t, sizeof(t)) && !strcmp(t, x))
#define PLAYS(s) (g_pad_read_first = 0, g_pad_read_t = 0, padhook_holds(), g_pad_read_first = 1000000ull, g_pad_read_t = 1000000ull + (s) * 1000000ull, padhook_holds())
    CHECK(padhook_may() && g_pad_tries == 1 && TEXT("pad hook: tries 1 none 0 \n")); PLAYS(4ull);          /* ends too early */
    CHECK(padhook_may() && g_pad_tries == 2 && TEXT("pad hook: tries 2 none 0 \n"));
    CHECK(!padhook_may() && TEXT("pad hook: tries 3 none 1 \n") && !padhook_may() && TEXT("pad hook: tries 3 none 1 \n"));      /* what the app looks for: " none 1 " */
    put_file("pad-TITLE00001.txt", 0); CHECK(padhook_may()); PLAYS(4ull); CHECK(padhook_may()); PLAYS(6ull); CHECK(g_pad_tries == -1 && TEXT("pad hook: tries -1 none 0 \n"));
    g_part = "the game never read its pad"; put_file("pad-TITLE00001.txt", 0);      /* console 2026-12-24: 2.5 minutes on a dark screen, the hook had not run once */
    for (int i = 0; i < 5; i++) { const uint64_t was = g_now; CHECK(padhook_may() && g_pad_tries == 1); g_pad_read_first = g_pad_read_t = 0; g_now = 59000000ull; padhook_holds(); CHECK(g_pad_tries == 1 && TEXT("pad hook: tries 1 none 0 \n"));
        g_now = 61000000ull; padhook_holds(); CHECK(g_pad_tries == -1 && TEXT("pad hook: tries 0 none 0 \n")); g_now = was; }
    put_file("pad-TITLE00001.txt", "pad hook: tries -1 none 0 \n");
    for (int i = 0; i < 9; i++) CHECK(padhook_may() && g_pad_tries == -1 && TEXT("pad hook: tries -1 none 0 \n"));               /* it has held once */
    put_file("pad_hook", "0"); CHECK(!padhook_may()); put_file("pad_hook", "off\n"); CHECK(!padhook_may()); put_file("pad_hook", ""); CHECK(padhook_may()); put_file("pad_hook", 0);
    put_file("pad-TITLE00001.txt", ""); CHECK(padhook_may() && g_pad_tries == 1); put_file("pad-TITLE00001.txt", "garbage tries x"); CHECK(padhook_may() && g_pad_tries == 1);
    snprintf(g_title_id, sizeof(g_title_id), "NO/WAY"); g_pad_tries = -1; CHECK(!padhook_may()); snprintf(g_title_id, sizeof(g_title_id), "TITLE00001");       /* no note, no hook */
    return 0;
}
int main(void)
{
    for (uint32_t s = 1; s <= 60; s++) if (random_play(s)) return 1;
    if (g_press < 20000 || g_of_menu < 1500 || g_of_menu > g_press / 2) { printf("%d presses, %d of the menu\n", g_press, g_of_menu); return 1; }
    return by_hand() || two_threads(20000);
}
"""
FNS = FNS + ("static int flag_fd_text(", "static int mem_read_text(", "@KEEP@", "@READ@", "@NOTE@")
_fn = extract_function
WHOLE = {"@KEEP@": CORE, "@READ@": _fn(KEEP, "static void pad_game_read("), "@NOTE@": NOTE}
extract_function = lambda src, sig: WHOLE[sig] if sig in WHOLE else _fn(src, sig)   # noqa: E731

M = [   # (name, where, old, new)
    ("what is still down when it closes", "@KEEP@", "shows | (turn ? b << 24 | b :", "shows | (turn ? b << 24 :"),
    ("the first read after it", "@KEEP@", "menu || (was & PK_MENU) || ", "menu || "),
    ("closed between two reads", "@KEEP@", " || ((was & PK_READ) && ((was ^ shows) & PK_SHOWS))", ""),
    ("before it is on the screen", "@KEEP@", "g_menu_open && g_menu_seen && ", "g_menu_open && "),
    ("a thread that stands still", "@KEEP@", " && (int64_t)(now - __atomic_load_n(&g_pad_menu_t, __ATOMIC_ACQUIRE)) < (int64_t)PAD_ALIVE_US", ""),
    ("a clock read twice", "@KEEP@", "(int64_t)(now - __atomic_load_n(&g_pad_menu_t, __ATOMIC_ACQUIRE)) < (int64_t)PAD_ALIVE_US", "now - __atomic_load_n(&g_pad_menu_t, __ATOMIC_ACQUIRE) < PAD_ALIVE_US"),
    ("hidden for good", "@KEEP@", "held = (held | (b & ~down & ask)) & b;", "held = held | (b & ~down & ask);"),
    ("the question", "@KEEP@", "PAD_CROSS | PAD_CIRCLE : 0u;", "0u : 0u;"),
    ("the answer a moment ago", "@KEEP@", " || g_pad_answer_until > now", ""),
    ("held since before the question", "@KEEP@", "(b & ~down & ask)", "(b & ask)"),
    ("the triggers", "@KEEP@", "        if (held & PAD_L2) p[i].l2 = 0;\n", ""),
    ("the sticks", "@KEEP@", "p[i].lx = p[i].ly = p[i].rx = p[i].ry = 0x80;", ""),
    ("the system's mark", "@KEEP@", "p[i].buttons &= 0x80000000u;", "p[i].buttons = 0;"),
    ("in two pieces", "@KEEP@", "        if (!__atomic_compare_exchange_n(&g_pad_word, &was, is, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) continue;\n", "        g_pad_word = is & ~PK_BTN; g_pad_word = is;\n"),
    ("every player's pad", "@READ@", " && handle == g_pad_menu_h", ""),
    ("gone over to another handle", "@READ@", "now > g_pad_game_t) g_pad_game_t = 0;", "0) ;"),
    ("with half a hook", "@READ@", "g_padhook_s && g_padhook_r && ", ""),
    ("again and again", "@NOTE@", "if (tries < PAD_TRIES && pad_note(tries + 1))", "if (pad_note(tries))"),
    ("without a note", "@NOTE@", "tries < PAD_TRIES && pad_note(tries + 1)", "tries < PAD_TRIES && (pad_note(tries + 1), 1)"),
    ("held at once", "@NOTE@", "last - g_pad_read_first < PAD_HOLDS_US", "0"),
    ("a start without a read counts", "@NOTE@", "        pad_note(g_pad_tries - 1);\n", ""),
    ("no way to leave it out", "@NOTE@", "(t[0] == '0' || !strncmp(t, \"off\", 3))", "0"),
    ("no frame carries it", "main", "(int32_t)(flips - (g_menu_seen ? g_menu_drawn : open_at)) > 60", "!g_menu_seen && (int32_t)(flips - open_at) > 60"),
    ("a pad that is switched off", "main", "        else if (there) {   // switched off", "        else if (0) {   // switched off"),
    ("nobody counts", "main", "            __atomic_add_fetch(&g_menu_shows, 1u, __ATOMIC_ACQ_REL);\n", ""),
]


def mutant(m: tuple) -> tuple[str, int, str]:
    name, where, a, b = m
    text = MAIN if where == "main" else WHOLE[where]
    assert text.count(a) == 1, (name, text.count(a))
    p = program(MAIN.replace(a, b) if where == "main" else MAIN, "@DIR@")
    if where != "main":
        assert p.count(a) == 1, name
        p = p.replace(a, b)
    return (name, *run_text("m_" + re.sub(r"\W", "_", name), p))


def run_text(name: str, text: str) -> tuple[int, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / f"{name}.c", OUT / f"{name}.exe"
    with tempfile.TemporaryDirectory() as td:
        c.write_text(text.replace("@DIR@", td.replace("\\", "/")), encoding="utf-8")
        r = subprocess.run([str(LLVM / "clang.exe"), "-O1", "-w", "-I", str(SRC), str(c), "-o", str(exe)], capture_output=True, text=True)
        if r.returncode:
            return 99, r.stderr[-3000:]
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=600)
        return r.returncode, r.stdout + r.stderr


fail = False
rc, out = run_text("pad", program(MAIN, "@DIR@"))
if rc:
    print(out)
    fail = True
elif len(sys.argv) == 1:
    with concurrent.futures.ThreadPoolExecutor(2) as ex:
        for name, rc, out in ex.map(mutant, M):
            if rc != 1:
                print(f"FAIL: the broken copy \"{name}\" gives {rc}\n{out[-600:]}")
                fail = True
    print(f"{len(M)} broken copies")

# main.c: in every build, at the start, on the menu's own thread, and gone with the plugin
pub = re.sub(r"#if (?:defined\(VCFG_DEV_REMOTE\) && )?VCFG_DEV_REMOTE\n.*?\n#(?:endif|else)", "", MAIN, flags=re.S)
poll = _fn(MAIN, "static void *pad_poll_thread(void *arg)")
load = pub[pub.index("plugin_load(s32 argc"):]
body = _fn(KEEP, "static void pad_game_read(")
for ok, what in (
    ('#include "pad_keep.h"' in pub and load.index("    padhook_install();") > load.index("HOOK32(sceVideoOutSubmitFlip);") and "    padhook_remove();" in pub, "in the public build, next to the other hooks"),
    (load.index("    padhook_install();") < load.index("plugin_unload("), "at the start of the game"),
    (poll.index("&g_pad_menu_tid, scePthreadGetthreadid()") < poll.index("for (;;)") and poll.index("g_pad_menu_t, sceKernelGetProcessTime()") < poll.index("pad_menu_real(&st);"), "the menu's thread says who it is and that it is there"),
    ("g_menu_open = 0;   // nobody can work it" in poll and "padhook_holds();" in poll, "a pad that cannot be read closes the menu"),
    (body.index("REM_REC(") < body.index("pad_keep(") < body.index("REM_PLAY(") < body.index("REM_AUTO("), "recorded before, replayed after"),
    (KEEP.count("pad_menu_real(") == 0 and MAIN.count("pad_menu_real(") == 2, "no menu on the game's thread"),
    ("if (!g_pad_game_t) vov_cpy(m.note, OPT_NOTE_PAD, sizeof(m.note));" in _fn(MAIN, "static void osd_build_slot("), "the menu says when the game sees its buttons"),
    # the note went out of RETRY's list of marks (review 16): deleted when it says "none 1" or after a crash, as test_launcher_dev_verdict runs it
    ('LOG_DIR "/pad-%s.txt", g_title_id);' in MAIN and 'k_note[] = { "rmode-%s.txt", "uncap-%s.txt", "pad-%s.txt",' in (ROOT / "launcher/src/main.c").read_text(encoding="utf-8", errors="replace"), "a new version and RETRY try again"),
    (not re.search(r"CUSA\d", KEEP), "no title in the code"),
):
    if not ok:
        print("FAIL:", what)
        fail = True
print("test_menu_pad:", "FAIL" if fail else "PASS")
sys.exit(1 if fail else 0)
