#!/usr/bin/env python3
"""gvlook.h with render_mode.h and the real pm4scan.c on the host: a start on trial always gets its verdict from the scene.

The case it was made for: the vectors come from the cache, the search for them ends in the menu, the last frame it scanned has
2 draws, and no frame of the scene is scanned after that. Without looks there is no verdict in ten minutes; with them it is there
seconds after the scene, whatever the search does. Then: menus alone decide nothing, "no effect" wants more frames than "works",
no look after the verdict or in a proven start, the depth tested draws (is the scene 960x540, or only a helper target of it), lists that are filled after their submit, lists that are gone, more lists than
fit, a frame cut short, PM4_SIZES against the full walk; a thread that is held up in the middle of its submit while the others
go on for some frames. Broken copies have to fail.
"""
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
# the files in memory, the game's image and its starts: those of test_render_mode.py, whose own checks run there
RM = (HERE / "test_render_mode.py").read_text(encoding="utf-8")
exec(compile(RM[:RM.index("\ndef run(name: str, rmode: str")].replace('"render_mode"\n', '"render_look"\n', 1), "test_render_mode.py", "exec"))
LOOK, SCAN = read("gvlook.h"), read("pm4scan.c")

a, b = PRE.index("#define PM4RT_TSONLY 0x1000u"), PRE.index("static int g_every = 1;")
c = PRE.index("static void classic_memo_path(")
PRE = PRE[:a] + "@TARGET@@LOOK@" + r"""
/* the game's frames as command buffers */
#define PKT3(op, n) ((3u << 30) | ((((uint32_t)(n)) & 0x3FFFu) << 16) | ((uint32_t)(op) << 8))
static uint32_t cmd[2][1 << 16], small[256], kept[1 << 16], ncmd, *cur;   /* two frames take turns, as in a game */
static void ctx(uint32_t off, uint32_t v) { cur[ncmd++] = PKT3(0x69, 1); cur[ncmd++] = off; cur[ncmd++] = v; }
static int g_feed;
static void draws(uint32_t n) { while (n--) { cur[ncmd++] = PKT3(0x2D, 1); cur[ncmd++] = 3; cur[ncmd++] = 2; } }
static void bind(uint64_t base, uint32_t w, uint32_t h)
{
    ctx(0x202, 1u << 4); ctx(0x08E, 0xFu); ctx(0x318, (uint32_t)(base >> 8)); ctx(0x319, w / 8u - 1u);
    ctx(0x31A, w * ((h + 7u) & ~7u) / 64u - 1u); ctx(0x31C, 10u << 2); ctx(0x31D, 14u);
}
/* a shadow map with the most draws, the scene's target, another one of the same frame */
static void picture(uint32_t *to, uint32_t w, uint32_t h, uint32_t ow, uint32_t oh, uint32_t n)
{
    const uint32_t shadow = n > 20 ? n * 2 / 3 : 0;
    cur = to; ncmd = 0;
    if (shadow) { bind(0x1500000000ull, 2048, 2048); draws(shadow); }
    bind(0x1520000000ull, w, h); draws(n - shadow - (ow ? 1 : 0));
    if (ow) { bind(0x1530000000ull, ow, oh); draws(1); }
    if (g_feed) {   /* the last pass: into the buffer the game shows, reading the scene and this buffer itself or, 2, the last picture, through a table */
        static uint32_t tab[2][128];   /* 128: what a walk reads of a table */
        uint32_t *t = tab[to == cmd[1]];
        const uint64_t a[2] = { 0x1520000000ull, g_feed == 2 ? 0x1600800000ull : 0x1600000000ull };
        for (int i = 0; i < 2; i++) { const uint32_t v[8] = { (uint32_t)(a[i] >> 8), 10u << 20, 1919u | 1079u << 14, 4u | 5u << 3 | 6u << 6 | 7u << 9 | 14u << 20 | 9u << 28, 1919u << 13 }; memcpy(t + 8 * i, v, 32); }
        if (g_feed >= 3) {   /* 3: a compute shader writes the buffer the game shows (a descriptor does not say so); 4: and reads the last one */
            const uint64_t own = 0x1600000000ull; const uint32_t k = g_feed == 4;
            t[0] = (uint32_t)(own >> 8); if (k) t[8] = (uint32_t)(0x1600800000ull >> 8);
            cur[ncmd++] = PKT3(0x76, 2) | 2u; cur[ncmd++] = 0x240; cur[ncmd++] = (uint32_t)(uintptr_t)t; cur[ncmd++] = (uint32_t)((uint64_t)(uintptr_t)t >> 32);
            cur[ncmd++] = PKT3(0x15, 3); cur[ncmd++] = 240; cur[ncmd++] = 135; cur[ncmd++] = 1; cur[ncmd++] = 1;
            if (g_feed < 5) return;
            /* 5: a pass reads the last one; 6: the frame is drawn, and behind it in the same list lies the next one: drawn into another buffer, which a pass then reads back */
            static uint32_t back[2][128]; uint32_t *b = back[to == cmd[1]];
            memcpy(b, t + 8, 32); b[0] = (uint32_t)(0x1600800000ull >> 8);
            if (g_feed == 6) { bind(0x1600000000ull, 1920, 1080); draws(1); bind(0x1600800000ull, 1920, 1080); draws(1); }
            bind(0x1540000000ull, 960, 540); cur[ncmd++] = PKT3(0x76, 2); cur[ncmd++] = 0x0C; cur[ncmd++] = (uint32_t)(uintptr_t)b; cur[ncmd++] = (uint32_t)((uint64_t)(uintptr_t)b >> 32); draws(1);
            return;
        }
        bind(0x1600000000ull, 1920, 1080);
        cur[ncmd++] = PKT3(0x76, 2); cur[ncmd++] = 0x0C; cur[ncmd++] = (uint32_t)(uintptr_t)t; cur[ncmd++] = (uint32_t)((uint64_t)(uintptr_t)t >> 32);
        draws(1);
    }
}
static int g_search, g_looks = 1, g_late, g_walks;   /* the search still scans; looks are served; lists are filled after the submit */
static void scan_frame(void)
{
    static pm4_frame_t full;
    if (!g_tw) return;
    uint32_t want = g_looks ? rm_looking() : 0u, bytes[2];
    gv_look_io(g_now, want);
    for (int i = 0; i < 4; i++) {                    /* four frames of this second: work, flip, work, flip */
        uint32_t *big = cmd[i & 1];
        void *l[2] = { big, small };
        picture(big, g_tw, g_th, g_scene_w, g_scene_h, g_td); bytes[0] = ncmd * 4u;
        picture(small, 2048, 2048, 0, 0, 1); bytes[1] = ncmd * 4u;
        if (g_late) { memcpy(kept, big, bytes[0]); for (uint32_t k = 0; k < bytes[0] / 4; k++) big[k] = 0x80000000u; }
        gv_look_submit(2, l, bytes);
        if (g_late) memcpy(big, kept, bytes[0]);
        gv_look_flip(0);
        const int st = g_look.st;                    /* the io thread, some milliseconds later: it walks, not the game */
        gv_look_io(g_now, want);
        g_walks += st == LOOK_SHUT;
        if (g_search) {
            full.mode = PM4_FULL; full.readable = look_readable; full.max_dwords = 1u << 24;
            pm4_frame_begin(&full); pm4_call_begin(&full); pm4_walk_entry(&full, big, bytes[0] / 4u, 0);
            main_target_note(&full); g_search = 0;    /* one frame, then the vectors are confirmed: LOCKED */
        }
    }
}
""" + PRE[c:]
PRE = PRE.replace("#define LOG_DIR", '#include "pm4scan.h"\n@SCAN@\n#define LOG_DIR', 1)
PRE = PRE.replace("@TARGET@", r"""#define PROT_CPU_READ 1
static int g_gone, g_cost;                /* this list is not there any more; microseconds a look at the clock takes */
static void (*g_race[2])(void);           /* what the other threads do while one is held up at this place of its submit */
static void race(int i) { void (*f)(void) = g_race[i]; g_race[i] = 0; if (f) f(); }
#define GV_MC_MAX 128u
typedef struct { struct { uintptr_t s, e; int32_t prot; } e[GV_MC_MAX]; uint32_t n; } mcache_t;
static uint64_t g_own[16]; static volatile uint32_t g_nown, g_own_read, g_own_looks;
#define GV_OWN_LOOKS 18u
/* velfind.h: not here */
static struct { uint32_t seq; } g_vf;
static void vf_look(const pm4_frame_t *f, uint32_t n, uint32_t seq, int whole) { (void)f; (void)n; (void)seq; (void)whole; }
static uint32_t vf_io(uint64_t now) { (void)now; return 0; }
static void vf_submit(uint32_t n, void *const *d, const uint32_t *z) { (void)n; (void)d; (void)z; }
static void sr_look(const pm4_frame_t *f, int whole) { (void)f; (void)whole; }
static uint32_t sr_every(void) { return 0; }
static int sr_size(uint32_t w, uint32_t h) { (void)w; (void)h; return 0; }
static uint64_t g_disp[8]; static int g_ndisp; static uint32_t g_dw = 1920u, g_dh = 1080u;
static int mem_okc(mcache_t *c, uintptr_t a, size_t n, int need);
static int g_go_on; static void gv_look_flip(uint32_t shown);   /* so many frames of the game go by during a walk */
static uint64_t pm4_clock(void *u) { (void)u; for (; g_go_on; g_go_on--) gv_look_flip(0); return g_now += (uint64_t)g_cost; }
static uint32_t rm_looking(void);
""" + target)
T = T[:T.index("/* the scan-out stays 1920x1080 and the scene alone gets the size")] + r"""
static uint32_t brief[2];                 /* a list of two dwords, and the most that was read of it */
static size_t g_brief;
static int mem_okc(mcache_t *c, uintptr_t a, size_t n, int need) { (void)need; c->n++; if (a == (uintptr_t)brief && n > g_brief) g_brief = n; return a >= 0x10000000u /* 0x200000: a list that is gone; a table holds other small numbers that look like addresses */ && !(g_gone && a >= (uintptr_t)cmd && a < (uintptr_t)cmd + sizeof(cmd)); }
static void frames(int s, uint32_t w, uint32_t h, uint32_t ow, uint32_t oh, uint32_t n) { g_tw = w; g_th = h; g_scene_w = ow; g_scene_h = oh; g_td = n; for (int i = 0; i < s; i++) sec(30); }
static void begin(int m)
{
    clean(); image(1, 0); game(99, 0, 0, 0); start(m); g_ups.own_w = 1920; g_ups.own_h = 1080;
    g_look.st = LOOK_IDLE; g_look.cut = 0; g_walks = 0; g_gone = g_late = g_cost = 0; g_looks = 1; g_search = 1;
}
/* seconds of the scene until the verdict, -1 = none */
static int until(int most, uint32_t w, uint32_t h, uint32_t ow, uint32_t oh, uint32_t n)
{
    for (int i = 1; i <= most; i++) { frames(1, w, h, ow, oh, n); if (g_rm.result >= 0) return i; }
    return -1;
}
static int until_works(int most, uint32_t w, uint32_t h)
{
    for (int i = 1; i <= most; i++) { frames(1, w, h, 1920, 1080, 900); if (g_rm.result == 1) return i; }
    return -1;
}
static void a_case(void)
{
    begin(3); g_looks = 0; frames(120, 1920, 1080, 0, 0, 2);
    CHECK(g_main_draws == 2 && g_main_scans == 1 && !g_search, "the search ended with a menu of 2 draws: %u, %u", g_main_draws, g_main_scans);
    CHECK(until(600, 1920, 1080, 0, 0, 900) == -1, "without looks: no verdict in ten minutes of the scene");
    for (int m = 1; m <= 3; m++) {
        begin(m); frames(120, 1920, 1080, 0, 0, 2); CHECK(g_rm.result < 0, "the menu decides nothing");
        int s = until(60, 1920, 1080, 0, 0, 900);
        CHECK(s > 0 && s <= 20 && !g_rm.result && now().ntried == 1, "mode %d, no effect after %d s", m, s);
        if (m == 3) printf("  no effect: %d s of the scene", s);
        int n = g_walks; frames(60, 1920, 1080, 0, 0, 900); CHECK(g_walks - n <= 3, "%d looks in the minute after that", g_walks - n);
        /* it was a busy menu: the scene still has its say */
        s = until_works(180, g_rm_w[m], g_rm_h[m]); CHECK(s > 0 && s <= 90 && now().pick >= 0 && !now().tried[0].why, "mode %d, works after all: %d s, %s", m, s, fs_get(REC));
        n = g_walks; frames(120, g_rm_w[m], g_rm_h[m], 1920, 1080, 900); CHECK(g_walks <= n + 1 && !rm_looking(), "%d looks after works", g_walks - n);
        begin(m); frames(120, 1920, 1080, 0, 0, 2);
        s = until(60, g_rm_w[m], g_rm_h[m], 1920, 1080, 900);
        CHECK(s > 0 && s <= 12 && g_rm.result == 1 && now().pick >= 0, "mode %d, works after %d s", m, s);
        if (m == 3) printf(", works: %d s\n", s);
    }
    /* no frame was ever scanned (frame generation off) */
    begin(3); g_search = 0; frames(40, 1920, 1080, 0, 0, 40); CHECK(g_rm.result < 0, "menu"); CHECK(until(30, 1280, 720, 1920, 1080, 900) > 0 && g_rm.result == 1, "no search at all");
}
static void b_rest(void)
{
    /* menus alone */
    begin(3); frames(600, 1920, 1080, 0, 0, 100); CHECK(g_rm.result < 0 && g_walks > 60 && g_walks <= 200, "ten minutes of menus: %d looks", g_walks);
    /* one frame the other way starts the count again; "no effect" needs more of them than "works" */
    begin(3); frames(60, 1920, 1080, 0, 0, 2); frames(8, 1920, 1080, 0, 0, 900); CHECK(g_rm.result < 0, "8 s do not say no effect");
    frames(4, 1280, 720, 1920, 1080, 900); CHECK(until(30, 1280, 720, 1920, 1080, 900) > 0 && g_rm.result == 1, "then it works");
    /* the verdict ends it, for this start and for the next ones when it is proven */
    int n = g_walks; frames(120, 1280, 720, 1920, 1080, 900); CHECK(g_walks <= n + 1 && !rm_looking(), "looks after the verdict: %d", g_walks - n);
    start(3); g_ups.own_w = 1920; g_ups.own_h = 1080; g_look.st = LOOK_IDLE; g_walks = 0; frames(120, 1280, 720, 1920, 1080, 900); CHECK(!g_walks && g_rm.k >= 0, "a proven start: %d looks", g_walks);
    start(0); g_walks = 0; frames(120, 1920, 1080, 0, 0, 900); CHECK(!g_walks, "Off: %d looks", g_walks);
    /* lists that get their draws after the submit, before the flip */
    begin(3); g_late = 1; frames(40, 1920, 1080, 0, 0, 2); CHECK(until(30, 1280, 720, 1920, 1080, 900) > 0 && g_rm.result == 1, "late lists: %d", g_rm.result);
    /* the scene's list is gone when it is looked at */
    begin(3); frames(60, 1920, 1080, 0, 0, 2); g_gone = 1; frames(60, 1920, 1080, 0, 0, 900); CHECK(g_rm.result < 0 && g_walks > 5, "gone lists say nothing"); g_gone = 0; CHECK(until(30, 1280, 720, 1920, 1080, 900) > 0, "and later ones do");
    /* cut short: not counted, the next one has more time; at 17 ms a frame the second one is whole, at 67 ms none is */
    begin(3); frames(40, 1920, 1080, 0, 0, 2); g_cost = 1200; int s = until(60, 1280, 720, 1920, 1080, 900); CHECK(s > 0 && g_look.cut == 1, "slow memory: %d s, cut %u", s, g_look.cut);
    begin(3); frames(40, 1920, 1080, 0, 0, 2); g_cost = 4500; CHECK(until(60, 1920, 1080, 0, 0, 900) == -1 && g_look.cut == 2 && g_look.f.us < 70000u, "half frames: %u us", g_look.f.us);
    /* more lists than fit, in one submit and in many; one of them gone; no lists */
    static void *many[3000]; static uint32_t sizes[3000];
    g_cost = 0; picture(cmd[0], 1280, 720, 0, 0, 1); for (int i = 0; i < 3000; i++) { many[i] = i == 7 ? (void *)0x200000 : cmd[0]; sizes[i] = ncmd * 4u; }
    g_look.st = LOOK_ASKED; gv_look_flip(0); gv_look_submit(3000, many, sizes); gv_look_submit(1, 0, 0); for (int i = 0; i < 2000; i++) gv_look_submit(1, many, sizes);
    gv_look_flip(0); CHECK(g_look.st == LOOK_SHUT, "state %d", g_look.st); g_main_draws = 0; gv_look_submit(1, many, sizes); gv_look_submit(0, 0, 0); CHECK(g_look.st == LOOK_SHUT && !g_main_draws, "the game's own thread does not walk");
    gv_look_io(1, 0); CHECK(g_look.st == LOOK_IDLE && g_look.f.draws == GV_LOOK_N - 1 && g_look.lost == 1 && !g_main_draws, "the io thread does: %u draws, %u lost", g_look.f.draws, g_look.lost);
    /* was taken with a list gone; that list may have been the scene's, so another frame answers (none of 567 looks on the console lost one) */
    many[7] = cmd[0]; g_look.st = LOOK_ASKED; gv_look_flip(0); gv_look_submit(20, many, sizes); gv_look_flip(0); gv_look_io(1, 0); CHECK(g_main_draws == 20 && !g_look.lost, "a frame with all its lists: %u", g_main_draws);
    /* the io thread comes after another flip: the game may be writing the lists anew. Another frame, no walk */
    g_look.st = LOOK_ASKED; gv_look_flip(0); gv_look_submit(1, many, sizes); gv_look_flip(0); gv_look_flip(0); g_main_draws = 0; gv_look_io(1, 0); CHECK(g_look.st == LOOK_ASKED && !g_main_draws, "too late: %d", g_look.st);
    /* the game goes on while it walks: one more frame does not change the sizes, two may have written over the lists */
    for (int k = 1; k < 3; k++) { g_look.st = LOOK_ASKED; gv_look_flip(0); gv_look_submit(1, many, sizes); gv_look_flip(0); g_main_draws = 0; g_go_on = k; gv_look_io(1, 0); CHECK(g_look.st == LOOK_IDLE && !g_go_on && (g_main_draws == 1) == (k == 1), "%d frames later: %u", k, g_main_draws); }
    /* a flip without work does not end the frame */
    g_look.st = LOOK_ASKED; gv_look_flip(0); gv_look_flip(0); gv_look_flip(0); CHECK(g_look.st == LOOK_OPEN, "empty flips: %d", g_look.st);
    /* the same sizes as the full walk */
    static pm4_frame_t f[2];
    for (int m = 1; m <= 3; m++) for (int o = 0; o < 2; o++) {
        uint32_t r[2][4];
        picture(cmd[0], g_rm_w[m], g_rm_h[m], o ? 1920 : 0, 1080, 500);
        for (int k = 0; k < 2; k++) {
            f[k].mode = k ? PM4_SIZES : PM4_FULL; f[k].readable = look_readable; f[k].max_dwords = 1u << 24;
            pm4_frame_begin(&f[k]); pm4_call_begin(&f[k]); pm4_walk_entry(&f[k], cmd[0], ncmd, 0); main_target_note(&f[k]);
            r[k][0] = g_main_w; r[k][1] = g_main_h; r[k][2] = g_main_draws; r[k][3] = g_main_nsizes;
        }
        CHECK(!memcmp(r[0], r[1], 16) && r[0][2] == 500 && r[0][0] == g_rm_w[m] && !g_main_zdraws, "mode %d: %ux%u %u %u / %ux%u %u %u", m, r[0][0], r[0][1], r[0][2], r[0][3], r[1][0], r[1][1], r[1][2], r[1][3]);
    }
}
/* a frame without a target of the screen's shape: it has its draws, and does not answer for the main target */
static void c_other(void)
{
    static pm4_frame_t f;
    uint32_t w, h;
    for (int i = 0; i < 2; i++) {
        if (i) picture(cmd[0], 2048, 2048, 0, 0, 16); else picture(cmd[0], 1920, 1080, 0, 0, 500);
        f.mode = PM4_SIZES; f.readable = look_readable; f.max_dwords = 1u << 24;
        pm4_frame_begin(&f); pm4_call_begin(&f); pm4_walk_entry(&f, cmd[0], ncmd, 0);
        const uint32_t was = gv_target_scans(); main_target_note(&f);
        CHECK(gv_frame_draws() == (i ? 16 : 500) && gv_main_target(&w, &h) == 500 && w == 1920 && gv_target_scans() - was == !i, "frame %d: %u draws, main %ux%u %u", i, gv_frame_draws(), w, h, gv_main_target(&w, &h));
    }
}
/* the depth tested draws are counted in both walks: a scene of 960x540 or 1920x1080, and a helper target of the other size with more draws */
static void depth(uint32_t w, uint32_t h, int on) { ctx(0x010, on ? 3u : 0u); ctx(0x012, on ? 0x1540000u : 0u); ctx(0x014, on ? 0x1540000u : 0u); ctx(0x016, (w / 8u - 1u) | (h + 7u) / 8u - 1u << 11); ctx(0x200, on ? 0x66u : 0u); }
static void c_depth(void)
{
    static pm4_frame_t f[2];
    for (int half = 0; half < 2; half++) {
        const uint32_t w = half ? 960 : 1920, h = half ? 540 : 1080, ow = 2880 - w, oh = 1620 - h; uint32_t r[2][4];
        cur = cmd[0]; ncmd = 0;
        bind(0x1500000000ull, 2048, 2048); depth(2048, 2048, 1); draws(500); bind(0x1520000000ull, w, h); depth(w, h, 1); draws(200);
        bind(0x1530000000ull, ow, oh); depth(ow, oh, 1); draws(30); depth(ow, oh, 0); draws(300);
        for (int k = 0; k < 2; k++) {
            f[k].mode = k ? PM4_SIZES : PM4_FULL; f[k].readable = look_readable; f[k].max_dwords = 1u << 24;
            pm4_frame_begin(&f[k]); pm4_call_begin(&f[k]); pm4_walk_entry(&f[k], cmd[0], ncmd, 0); main_target_note(&f[k]);
            r[k][3] = g_main_w; r[k][2] = gv_scene_target(&r[k][0], &r[k][1]);
        }
        CHECK(!memcmp(r[0], r[1], 16) && r[0][3] == ow && r[0][0] == w && r[0][1] / 8 == h / 8 && r[0][2] == 200, "scene %ux%u: %ux%u with %u depth tested draws, main %u / %ux%u %u %u", w, h, r[0][0], r[0][1], r[0][2], r[0][3], r[1][0], r[1][1], r[1][2], r[1][3]);
        CHECK(rm_scene_half(r[1][0], r[1][1], r[1][2]) == half, "the rule");
    }
}
/* a scene of 1920x1080 with helpers of half and quarter its size that take more depth tested draws: the scene is the size, not a helper
   (the counter said 540P -> 1080P and 270P -> 1080P of a game that draws its scene at 1080P) */
static void c_helpers(void)
{
    static pm4_frame_t f[2];
    for (int k = 0; k < 2; k++) {
        uint32_t w = 0, h = 0, z;
        cur = cmd[0]; ncmd = 0;
        bind(0x1500000000ull, 2048, 2048); depth(2048, 2048, 1); draws(900);
        bind(0x1520000000ull, 1920, 1080); depth(1920, 1080, 1); draws(300);
        bind(0x1530000000ull, 960, 540); depth(960, 540, 1); draws(k ? 400 : 500);
        bind(0x1540000000ull, 480, 270); depth(480, 270, 1); draws(k ? 500 : 400);
        f[k].mode = PM4_FULL; f[k].readable = look_readable; f[k].max_dwords = 1u << 24;
        pm4_frame_begin(&f[k]); pm4_call_begin(&f[k]); pm4_walk_entry(&f[k], cmd[0], ncmd, 0); main_target_note(&f[k]);
        z = gv_scene_target(&w, &h);
        CHECK(w == 1920 && h / 8 == 1080 / 8 && z == 500, "helpers %d: scene %ux%u with %u depth tested draws", k, w, h, z);
    }
}
/* scans cut short name only the targets before the cut (a helper of 960x540 first, the scene of 1920x1080 after it): a cut frame does not
   replace the scene of a whole one, and before a whole one it may only make it larger. Then a PS4 Pro: a checkerboard 960x1080 is 1920x1080 */
static uint32_t walk_note(int cut);
static uint32_t cut_frame(int cut, uint32_t sw, uint32_t sh, uint32_t hw, uint32_t hh)   /* -> the scene, width << 16 | height */
{
    cur = cmd[0]; ncmd = 0;
    bind(0x1500000000ull, 2048, 2048); depth(2048, 2048, 1); draws(900);
    bind(0x1530000000ull, hw, hh); depth(hw, hh, 1); draws(400);
    if (!cut) { bind(0x1520000000ull, sw, sh); depth(sw, sh, 1); draws(300); }
    return walk_note(cut);
}
static uint32_t walk_note(int cut)   /* the frame in cmd[0], walked to its end or cut short -> the scene, width << 16 | height */
{
    static pm4_frame_t f;
    uint32_t w = 0, h = 0;
    f.mode = PM4_FULL; f.readable = look_readable; f.max_dwords = 1u << 24;
    pm4_frame_begin(&f); pm4_call_begin(&f); pm4_walk_entry(&f, cmd[0], ncmd, 0);
    if (cut) f.abort = PM4_ABORT_RESYNC;
    main_target_note(&f); gv_scene_target(&w, &h);
    return w << 16 | (h + 4u) / 8u * 8u;
}
static void c_cut(void)
{
    const uint32_t full = 1920u << 16 | 1080u, half = 960u << 16 | 544u, quarter = 480u << 16 | 272u;
    uint32_t a, b, c;
    g_main_zwhole = 0; g_main_zw = g_main_zh = 0;
    a = cut_frame(0, 1920, 1080, 960, 540); b = cut_frame(1, 1920, 1080, 960, 540);
    CHECK(a == full && b == full, "whole then cut: %ux%u, %ux%u", a >> 16, a & 0xFFFFu, b >> 16, b & 0xFFFFu);
    g_main_zwhole = 0; g_main_zw = g_main_zh = 0;
    a = cut_frame(1, 1920, 1080, 960, 540); b = cut_frame(0, 1920, 1080, 960, 540); c = cut_frame(1, 1920, 1080, 960, 540);
    CHECK(a == half && b == full && c == full, "cut then whole: %ux%u, %ux%u, %ux%u", a >> 16, a & 0xFFFFu, b >> 16, b & 0xFFFFu, c >> 16, c & 0xFFFFu);
    g_main_zwhole = 0; g_main_zw = g_main_zh = 0;
    a = cut_frame(1, 1920, 1080, 480, 270); b = cut_frame(1, 1920, 1080, 960, 540); c = cut_frame(1, 1920, 1080, 480, 270);
    CHECK(a == quarter && b == half && c == half, "cut, larger cut, smaller cut: %ux%u, %ux%u, %ux%u", a >> 16, a & 0xFFFFu, b >> 16, b & 0xFFFFu, c >> 16, c & 0xFFFFu);
    g_main_zwhole = 0; g_main_zw = g_main_zh = 0; gv_half_wide = 1;
    a = cut_frame(0, 960, 1080, 1440, 810);
    gv_half_wide = 0; g_main_zwhole = 0; g_main_zw = g_main_zh = 0;
    CHECK(a == (960u << 16 | 1080u), "checkerboard 960x1080 next to a 1440x810 helper: %ux%u", a >> 16, a & 0xFFFFu);
    /* a menu walked to its end, then the game only in cut frames: twice the depth tested draws are another scene; its helpers alone are not */
    uint32_t d, scene = 1600u << 16 | 904u;
    g_main_zwhole = 0; g_main_zw = g_main_zh = 0; g_main_zdraws = 0;
    cur = cmd[0]; ncmd = 0; bind(0x1520000000ull, 1920, 1080); depth(1920, 1080, 1); draws(20); a = walk_note(0);
    cur = cmd[0]; ncmd = 0; bind(0x1500000000ull, 2048, 2048); depth(2048, 2048, 1); draws(900);
    bind(0x1530000000ull, 960, 540); depth(960, 540, 1); draws(100); bind(0x1540000000ull, 1600, 900); depth(1600, 900, 1); draws(300);
    b = walk_note(1); c = walk_note(1); d = cut_frame(1, 1600, 900, 960, 540);
    g_main_zwhole = 0; g_main_zw = g_main_zh = 0; g_main_zdraws = 0;
    CHECK(a == full && b == scene && c == scene && d == scene, "whole menu, cut scenes, cut helpers: %ux%u, %ux%u, %ux%u, %ux%u",
          a >> 16, a & 0xFFFFu, b >> 16, b & 0xFFFFu, c >> 16, c & 0xFFFFu, d >> 16, d & 0xFFFFu);
}
/* upscale.h asks: does the game read its last picture again? Nobody scans, no render mode is on trial */
static void c_own(void)
{
    static void *buf[3] = { (void *)0x1600000000ull, (void *)0x1600800000ull, (void *)0x1601000000ull };
    /* 0 it does not; 1 it does; 2 it does from the third minute on; 3 a slow game: every walk is cut short; 4 menus alone; 5 a compute shader
       writes the frame; 6 and binds another buffer: the last picture, or the next frame already (was "read again"; nobody can tell); 7 the frame is
       written that way and a pass reads the last one; 8 the lists hold the next frame already; 9 once only; 10 it does, but the game went on during
       every walk; 11 during the first ten */
    static const int feed[12] = { 1, 2, 1, 1, 1, 3, 4, 5, 6, 2, 2, 2 };
    for (int k = 0; k < 12; k++) {
        const int yes = k == 1 || k == 7;
        begin(0); g_search = 0; g_rm.k = -1; g_nown = 0; g_own_read = 0; g_feed = 1; g_look.st = LOOK_IDLE; g_walks = 0; g_look.hits = k == 9 ? 1 : k == 10 ? 2 : 0; memset(&g_look.f, 0, sizeof(g_look.f));   /* left over from another set of buffers */
        frames(30, 1280, 720, 1920, 1080, 900); CHECK(!g_walks, "nobody asks: %d looks", g_walks);
        for (int i = 0; i < 3; i++) g_own[i] = (uint64_t)(uintptr_t)buf[i];
        g_nown = 3; g_own_looks = GV_OWN_LOOKS; g_feed = feed[k]; g_cost = k == 3 ? 4500 : 0;
        if (k >= 10) {
            for (int i = 0; i < (k == 10 ? 2000 : 400) && (k == 10 || g_walks < 10); i++) { g_go_on = 1; frames(1, 1280, 720, 1920, 1080, 900); } g_go_on = 0;
            if (k == 10) { CHECK(!g_own_read && !g_own_looks && g_walks == 18, "too late says neither yes nor no, and there is an end: read %u, %u left, %d walks", g_own_read, g_own_looks, g_walks); continue; }
            CHECK(!g_own_read && g_own_looks == 8, "ten times too late: %u left", g_own_looks); frames(400, 1280, 720, 1920, 1080, 900); CHECK(g_own_read, "then in time: seen"); continue;
        }
        if (k == 9) { for (int i = 0; i < 20 && g_own_looks == GV_OWN_LOOKS; i++) frames(1, 1280, 720, 1920, 1080, 900); g_feed = 1; }
        frames(8, 1280, 720, 0, 0, 10); CHECK(yes || k == 9 || (g_own_looks < GV_OWN_LOOKS && g_own_looks >= GV_OWN_LOOKS - 3), "%d: a menu of ten draws counts little: %u left", k, g_own_looks);
        if (k == 4) { frames(1200, 1280, 720, 0, 0, 10); CHECK(!g_own_read && !g_own_looks && g_walks == 18, "menus alone: there is an end, %u left, %d looks", g_own_looks, g_walks); }
        frames(100, 1280, 720, 1920, 1080, 900); if (k == 2) g_feed = 2;
        frames(400, 1280, 720, 1920, 1080, 900);
        if (yes) CHECK(g_own_read && g_own_looks >= GV_OWN_LOOKS - 6, "%d: seen at the second look: read %u, %u left", k, g_own_read, g_own_looks);
        else if (k == 2) CHECK(g_own_read, "a later scene: seen at the last look and at one more");
        else if (k != 4) CHECK(!g_own_read && !g_own_looks && g_walks <= 12, "%d: six looks and no more: read %u, %u left, %d walks", k, g_own_read, g_own_looks, g_walks);
        const int n = g_walks; frames(300, 1280, 720, 1920, 1080, 900); CHECK(g_walks == n, "%d: then it is quiet: %d", k, g_walks - n);
    }
    g_feed = 0; g_nown = 0; g_cost = 0; g_own_read = 0; g_own_looks = 0;
}
/* one sighting: the second look comes soon, and neither a late look nor a cut one takes it away */
static int next_look(void) { const int n = g_walks; int s = 0; while (g_walks == n && s < 200) { frames(1, 1280, 720, 1920, 1080, 900); s++; } return s; }
static void c_second(void)
{
    for (int k = 0; k < 5; k++) {
        begin(0); g_search = 0; g_rm.k = -1; g_own_read = 0; g_look.st = LOOK_IDLE; g_walks = 0; g_look.hits = 0; memset(&g_look.f, 0, sizeof(g_look.f));
        for (int i = 0; i < 3; i++) g_own[i] = 0x1600000000ull + i * 0x800000ull;
        g_nown = 3; g_own_looks = GV_OWN_LOOKS; g_feed = 1; next_look();
        if (k == 4) {   /* seen in every second look: no proof, and there is an end */
            for (int i = 0; i < 60 && g_own_looks; i++) { g_feed = 1 + (i & 1); next_look(); }
            CHECK(!g_own_read && !g_own_looks, "now and then: read %u, %u left", g_own_read, g_own_looks); continue;
        }
        g_own_looks = 3; g_feed = 2; next_look(); CHECK(!g_own_read && g_own_looks && g_look.hits == 1, "%d: seen in the last look: %u left", k, g_own_looks);
        if (k == 1 || k == 3) { g_go_on = 1; const int s = next_look(); CHECK(!g_go_on && s <= 4 && g_own_looks && !g_own_read, "%d: a late look after %d s: %u left", k, s, g_own_looks); }
        if (k == 2) { g_feed = 1; g_cost = 4500; next_look(); g_cost = 0; g_feed = 2; CHECK(g_look.f.abort && g_look.hits == 1, "cut short, says nothing: %u", g_look.hits); }
        if (k == 3) { for (int i = 0; i < 30 && g_own_looks; i++) { g_go_on = 1; next_look(); } g_go_on = 0; CHECK(!g_own_read && !g_own_looks, "always late: there is an end, %u left", g_own_looks); continue; }
        const int s = next_look(); CHECK(g_own_read && s <= 4, "%d: seen again after %d s: %u", k, s, g_own_read);
    }
    g_feed = 0; g_nown = 0; g_own_read = 0; g_own_looks = 0;
}
static int g_steps, g_half;               /* g_half: one has written a part of its lists: that frame is not walked */
static void others(void)
{
    void *l[1] = { cmd[0] }; uint32_t b[1] = { ncmd * 4u };
    for (int i = 0; i < g_steps; i++) {
        if (g_half) g_look.f.draws = 12345;
        if (i % 3 == 0) gv_look_submit(1, l, b);
        if (i % 3 == 1) gv_look_flip(0);
        if (i % 3 == 2) gv_look_io(g_now += 4000000ull, 3000000u);
        if (g_half) CHECK(g_look.f.draws == 12345, "a frame walked with a list still missing");
    }
}
static void d_threads(void)
{
    for (int place = 0; place < 2; place++) for (int steps = 0; steps < 40; steps++) {
        void *l[1] = { brief }; uint32_t b[1] = { 8u };
        picture(cmd[0], 1280, 720, 0, 0, 500); brief[0] = PKT3(0x10, 0); brief[1] = 0;
        g_cost = g_gone = 0; g_brief = 0; memset((void *)&g_look, 0, sizeof(g_look)); g_look.st = LOOK_ASKED; gv_look_flip(0);
        g_steps = steps; g_race[place] = others; g_half = place;
        gv_look_submit(1, l, b); g_half = 0;
        CHECK(!g_race[place] && g_look.st <= LOOK_DONE, "held up");
        g_main_draws = 0; g_steps = 24; others();
        CHECK(g_brief <= 8, "place %d, %d steps of the others: %u bytes read of a list of 8", place, steps, (uint32_t)g_brief);
        CHECK(g_main_draws && g_main_draws % 500 == 0, "place %d, %d steps: looks go on, %u draws", place, steps, g_main_draws);
    }
}
int main(int argc, char **argv)
{
    g_talk = argc > 1; (void)argv;
    a_case(); b_rest(); c_other(); c_depth(); c_helpers(); c_cut(); c_own(); c_second(); d_threads();
    printf("%d failures\n", bad);
    return bad != 0;
}
"""


def run(name: str, look: str, scan: str, rmode: str) -> tuple[int, str]:
    c, bc = OUT / f"{name}.c", OUT / f"{name}.bc"
    pre = PRE.replace("@SCAN@", scan).replace("@LOOK@", look)
    body = [pre, heal, gate, "static BetaExpState g_bx;\n", real, marker, ups, '#include "opt_status.h"\n', RSCALE, USCALE, rmode, WATCH, T]
    c.write_text("\n".join(body).replace("#pragma once\n", ""), encoding="utf-8", newline="\n")
    r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-I", str(SRC), "-emit-llvm", "-c", str(c), "-o", str(bc)],
                       capture_output=True, text=True)
    if r.returncode:
        return 2, r.stderr[:3000]
    r = subprocess.run([str(LLVM / "lli.exe"), str(bc), *sys.argv[1:]], capture_output=True, text=True, errors="replace")
    return r.returncode, r.stdout[-6000:] + r.stderr[-1500:]


# the two places where a thread can be held up in the middle of its submit
PLAIN = LOOK
for at, i in (("        __atomic_fetch_add(&g_look.busy, 1u, __ATOMIC_SEQ_CST);\n", 0), ("            __atomic_store_n(&g_look.p[at], (const uint32_t *)dcb[i], __ATOMIC_RELEASE);\n", 1)):
    assert LOOK.count(at) == 1, at
    LOOK = LOOK.replace(at, f"race({i});\n" + at)
OUT.mkdir(parents=True, exist_ok=True)
rc, out = run("t", LOOK, SCAN, RMODE)
print(out)
fail = rc != 0
for name, a, b in (
    ("half", "if (full && age < 2u) main_target_note(f);", "if (age < 2u) { main_target_note(f); if (f->abort && g_look.cut < 2u) g_look.cut++; }"),
    ("no_more_time", "GV_LOOK_US << g_look.cut", "GV_LOOK_US"),
    ("too_early", "int st = LOOK_SHUT;", "int st = LOOK_OPEN;"),
    ("too_late", " && !__atomic_load_n(&g_look.age, __ATOMIC_ACQUIRE);", ";"),
    ("over_written", "const uint32_t age = __atomic_load_n(&g_look.age, __ATOMIC_ACQUIRE);", "const uint32_t age = 0;"),
    ("own_no_end", "cost = age || f->draws < 64u ? 1u : 3u", "cost = age || f->draws < 64u ? 0u : 3u"),
    ("own_shown", "(f->own_drawn ? f->own_seen : f->own_read) & ~me)", "(f->own_drawn ? f->own_seen : f->own_read))"),
    ("own_late", "cost = age || f->draws < 64u ? 1u : 3u", "cost = f->draws < 64u ? 1u : 3u"),
    ("own_once", "if (g_look.hits >= 2u)", "if (g_look.hits >= 1u)"),
    ("own_old_hit", "g_look.hits = g_look.more = 0u;", "g_look.more = 0u;"),
    ("own_next_frame", "!(f->own_drawn & ~me) && ", ""),
    ("own_compute", "(f->own_drawn ? f->own_seen : f->own_read) & ~me", "f->own_seen & ~me"),
    ("own_last", "if (read && next < 6u && !g_look.more)", "if (0)"),
    ("own_last_no_end", "next < 6u && !g_look.more", "next < 6u"),
    ("own_second_late", "g_look.hits ? 3000000u : ", ""),
    ("own_cut_says_no", "if (!age && (read || full))", "if (!age)"),
    ("list_gone", "!f->abort && !g_look.lost;", "!f->abort;"),
    ("too_many", "i < count && at < GV_LOOK_N", "i < count && at < 8u"),
    ("empty_flip", "st == LOOK_OPEN && __atomic_load_n(&g_look.n, __ATOMIC_ACQUIRE)", "st == LOOK_OPEN"),
    ("does_not_wait", "whole = !__atomic_load_n(&g_look.busy, __ATOMIC_SEQ_CST)", "whole = 1"),
    ("opens_too_early", "if (__atomic_load_n(&g_look.busy, __ATOMIC_SEQ_CST)) return;", ""),
    ("one_bad_list", "if (f->abort > PM4_ABORT_SIZE)", "if (0)"),
    ("as_often", "g_rm.sure ? 10u * RM_LOOK_US : RM_LOOK_US", "RM_LOOK_US"),
    ("never_again", "g_rm.sure ? 10u * RM_LOOK_US : RM_LOOK_US", "g_rm.sure ? 0u : RM_LOOK_US"),
    ("proven", " || (rm_proven(g_rm.r, g_rm.k, g_rm.mode) && (g_rm.r->ok & 1))) return 0;", ") return 0;"),
    ("too_seldom", "#define RM_LOOK_US 3000000u", "#define RM_LOOK_US 30000000u"),
    ("no_scans", "#define RM_NO_SCANS 3u", "#define RM_NO_SCANS 1u"),
    ("depth", "if (r && zon) { r->zdraws++; r->wzdraws++; }", "if (r) { r->zdraws++; r->wzdraws++; }"),
    ("sizes", "if (r) { r->draws++; r->wdraws++; rt_area(r, &t[i]); }", "if (r) { r->draws++; r->w = t[i].d.pitch; r->h = t[i].w; }"),
):
    hit = [s.count(a) for s in (LOOK, SCAN, RMODE)]
    assert sum(hit) == 1, (name, hit)
    rc, out = run("m_" + name, LOOK.replace(a, b), SCAN.replace(a, b), RMODE.replace(a, b))
    if rc != 1:
        print(f"FAIL: the copy \"{name}\" gives {rc}\n{out[-400:]}")
        fail = True

hook = {h: MAIN[MAIN.index("\nint32_t " + h + "("):] for h in (
    "sceGnmSubmitAndFlipCommandBuffers_hook", "sceGnmSubmitCommandBuffers_hook", "sceGnmSubmitCommandBuffersForWorkload_hook",
    "sceGnmSubmitAndFlipCommandBuffersForWorkload_hook", "sceVideoOutSubmitFlip_hook")}
hook = {h: s[:s.index("\n}\n")] for h, s in hook.items()}
code = re.sub(r"//.*", "", PLAIN)
for ok, what in (
    (all(("gv_look_submit(count, dcb, dcbSz);" in s) == h.startswith("sceGnm") and bool(re.search(r"gv_look_flip\((\(uint32_t\))?index\);", s)) == ("Flip" in h) for h, s in hook.items()), "every submit, every flip"),
    (all("Flip" not in h or s.index("gv_look_submit(") < s.index("gv_look_flip(") < s.index("gv_rewrite(") for h, s in hook.items() if h.startswith("sceGnm")), "noted before the frame ends, and before anything changes the lists"),
    ("if (vcfg_in_submit_get()" in hook["sceVideoOutSubmitFlip_hook"].split("gv_look_flip")[0], "a flip nested in a submit counts once"),
    ("gv_look_io(sceKernelGetProcessTime(), ogl_io(ua_looking(rm_looking())));" in MAIN and "gv_look_" not in MAIN.replace("gv_look_io(", "").replace("gv_look_submit(count, dcb, dcbSz);", "").replace("gv_look_flip(index);", "").replace("gv_look_flip((uint32_t)index);", ""), "one place asks"),
    # the search and its vectors: not a word about them, no lock
    (not re.search(r"\b(g_scan\w*|g_search\w*|g_live|g_probe|g_lock\w*|g_mcw|g_mcc|P|V|Z|S|R|gvc_\w+|gvs_\w+|mv_\w+|\w*[mM]utex\w*)\b", code), "the look knows nothing of the search"),
    (sorted(set(re.findall(r"\bg_\w+", code))) == ["g_dh", "g_disp", "g_dw", "g_look", "g_look_pair", "g_main_h", "g_main_w", "g_ndisp", "g_nown", "g_own", "g_own_looks", "g_own_read", "g_vf"], "its only globals")   # g_own..: the question of upscale.h, answered here where no search runs,
):
    if not ok:
        print("FAIL:", what)
        fail = True
print("test_render_look:", "FAIL" if fail else "PASS")
sys.exit(1 if fail else 0)
