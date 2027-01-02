#!/usr/bin/env python3
"""RENDER MODE (feat120 MODES): the menu row "Render scale" (classic/source/render_mode.h, config key render_mode).

render_scale.h and render_mode.h are compiled unchanged around a small console (files in memory, a game image with six
places that hold 1920x1080, a clock) and a game that takes its size from one of them. A "start" is what plugin_load and
the io thread do: settle the last start, choose and change one place, watch the game, end.
A. off and no flag files: no scan, no write, no page opened, also after a mode was on; a PS4 Pro the same.
B. the search: writable data first, then movabs, then close register moves; a place without effect, one that kills the
   game (crash report, hang without a frame, frames that stop) costs one start each and is not used again; the mark is on
   the disk before the image is changed; the self-healers do not blame frame generation for it. Nothing left: the image
   stays untouched, the row says so and goes when the mode is off.
C. the proven place: used at once, at every size; one crash is forgiven, two in a row are not, also late in the game; an
   odd menu later does not take the verdict back.
D. the player closes the game early: nothing is lost; three times in a row counts.
E. the record: every cut and thousands of damaged copies are read without harm; another title's line is not used; a
   changed executable starts over and the old one still finds its line; a line written by hand is used; a record that
   cannot be written means an unchanged game.
F. the flag files win over the menu.
G. Unreal 4, the order of the three ways: the code that reads the percentage when there is some (ue_scale.h), else the held
   variable (nothing in the image is changed, the percentage follows the menu, off gives the game's own value back), and the
   1920x1080 places only in a game of another engine. The first one has a record: the mark before the change, a dead start
   costs that size only, a scene that stays at 1080p costs all, a page that does not open costs nothing; a menu whose
   1920x1080 target has the most draws does not count against it; the variable is not held on top of it.
H. sizes, the texts of the row, where it is in the menu.
J. Ultra Performance (960x540): a place that sizes the scan-out is never asked for it before a start at 1280x720 has seen that it
   can be shown; the row says what comes next; a death, no effect, a refusal at half cost half only and the larger sizes stay
   proven; Unreal's reader goes there at once; a 1080p scene with helper targets of 960x540 is no success; the modes 1..3 leave
   the same record as before.
N. a PS4 Pro: a start with a mode chosen and no size noted changes nothing and notes scan-out and scene; the next one looks for that
   pair, the scene's before the scan-out's; another scan-out than noted: no verdict, noted anew; a game of 1920x1080 as on the base
   console; a death costs one start; on the base console the file is never read or written.
M. the sizes as shares of the game's own full size: 1920x1080 gives the table the base console has, number for number; every other
   pair is 16:9 to the pixel, never above the share by more than half a step, and the row says the real pair.
L. another engine: its render rate is found by the shape of the code around it, all of it; written while the game runs, never a size
   or its code; the game's own rate comes back with off, and counts when the player changes it; a half shape is nothing, nor is a
   pointer of another function; an engine that rounds the rate has it written once, one that puts its own back is left alone.
   Where the code asks for the size, "no effect" holds for that start only, and a flat menu does not say that it works. A restart
   from the menu is no death. The file of the places: every byte of the code, the segments, no place outside the game.
K. Unreal in the running game: another mode, or off, acts within two seconds, the mark first and only the mode the row stays at;
   a start with the row off gets it through the pointer, its code untouched, and off gives every byte back; a death costs the mode
   it had then; without the pointer, or with something else behind it, as before; every other game says "restart".
I. the scan-out stays 1920x1080 and the scene alone gets the size: that works too. Only a frame of the scene decides (a menu
   does not, however long), in two scans that agree; a target that has the size by chance below a 1080p scene does not
   count; a game that is never scanned, or never shows a scene, does not hold up the search.
P. the code that asks for the size (Unreal, a rate, a list of ratios) and a scene that stays small on the screen: the game has its own value back in the
   running game, by the pointer, the object or later, never a made up one; the record leaves the title alone until off and on or RETRY. "No effect" on
   the scene for a minute in three starts does the same; menus, title screens, a stopped game, and a Pro's scene that has the percentage's size do not.
Then the same program with a broken copy of the header has to fail (the mark, the ranking, the limit, the blame, the verdicts).
"""
import concurrent.futures
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "render_mode"


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def fn(s: str, head: str) -> str:
    a = s.index(head)
    return s[a:s.index("\n}\n", a) + 3]


MAIN, UPS, RSCALE, RMODE = read("main.c"), read("upscale.h"), read("render_scale.h"), read("render_mode.h")
WATCH = "#define BW_HOST\nstatic int ua_dark(void) { return 0; }\nstatic void ua_black(void) {}\nstatic int bw_over;\n" + read("black_watch.h")
USCALE, GVC = read("ue_scale.h"), read("gv.c")
target = GVC[GVC.index("static uint32_t g_main_w, g_main_h"):GVC.index("static void process_scan(void)")]
RSCALE = RSCALE[:RSCALE.index("static const VoAttr *rs_scanout_note(")]   # only a tag start uses it
heal = MAIN[MAIN.index("/* beta heal core */"):MAIN.index("/* end beta heal core */")]
gate = MAIN[MAIN.index("/* mem gate core */"):MAIN.index("/* end mem gate core */")]
ups = (UPS[UPS.index("typedef struct { int on; uint32_t c100; } UpsCfg;"):UPS.index("// Which scan-outs the stage takes")]
       + fn(UPS, "static int ups_size_ok(") + "static int g_ups_auto = 0;\n" + fn(UPS, "static const char *ups_flag("))
real = "".join(fn(MAIN, h) for h in ("static uint32_t fnv1a_bytes(", "static int flag_fd_text(", "static int mem_read_text("))
marker = fn(MAIN, "static void safe_path(") + fn(MAIN, "static int safe_marker(") + fn(MAIN, "static int beta_exp_write(")

PRE = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#define LOG_DIR "/data/bb_probe"
#define INJECT_AFTER_FLIPS 120
#define VM_PROT_ALL 7
#define VCFG_IS_BETA 1
#define UPS_OUT_W 1920u
#define UPS_OUT_H 1080u
/* files in memory; `log` = what the start did, in order: 'M' record written, 'I' a page of the image opened */
typedef struct { char path[96]; char data[4096]; long n, mtime; int used; } F;
static F g_fs[24];
static struct { int f; long pos; } g_fd[8];
static long g_mt = 100;
static int g_writes, g_mprotect, g_modlists, g_readonly;
static char g_order[64];
static void order(char c) { size_t n = strlen(g_order); if (n + 1 < sizeof(g_order)) { g_order[n] = c; g_order[n + 1] = 0; } }
static F *fs_find(const char *p) { for (int i = 0; i < 24; i++) if (g_fs[i].used && !strcmp(g_fs[i].path, p)) return &g_fs[i]; return 0; }
static int sceKernelOpen(const char *p, int flags, int mode)
{
    F *f = fs_find(p);
    if (flags && g_readonly) return -1;
    if (!f && !flags) return -1;
    for (int i = 0; !f; i++) if (!g_fs[i].used) { f = &g_fs[i]; memset(f, 0, sizeof(*f)); f->used = 1; snprintf(f->path, 96, "%s", p); }
    if (flags) { f->n = 0; f->mtime = ++g_mt; g_writes++; if (strstr(p, "/rmode-")) order('M'); }
    for (int i = 0; i < 8; i++) if (g_fd[i].f == 0) { g_fd[i].f = (int)(f - g_fs) + 1; g_fd[i].pos = 0; return i + 3; }
    return -1;
}
static long sceKernelRead(int fd, void *b, size_t n)
{
    F *f = &g_fs[g_fd[fd - 3].f - 1]; long k = f->n - g_fd[fd - 3].pos;
    if (k > (long)n) k = (long)n;
    memcpy(b, f->data + g_fd[fd - 3].pos, (size_t)k); g_fd[fd - 3].pos += k;
    return k;
}
static long sceKernelWrite(int fd, const void *b, size_t n)
{
    F *f = &g_fs[g_fd[fd - 3].f - 1];
    if (f->n + (long)n >= (long)sizeof(f->data)) return -1;
    memcpy(f->data + f->n, b, n); f->n += (long)n; f->data[f->n] = 0; f->mtime = ++g_mt;
    return (long)n;
}
static int sceKernelClose(int fd) { g_fd[fd - 3].f = 0; return 0; }
static int sceKernelFsync(int fd) { (void)fd; return 0; }
static int g_naps, g_free_at;                         /* rm_lock: the other thread lets go after so many milliseconds */
static volatile uint32_t g_rm_lock;
static int sceKernelUsleep(unsigned us) { (void)us; if (++g_naps == g_free_at) g_rm_lock = 0; return 0; }
static int sceKernelMkdir(const char *p, int m) { (void)p; (void)m; return 0; }
static int sceKernelUnlink(const char *p) { F *f = fs_find(p); if (!f) return -1; f->used = 0; return 0; }
static int sceKernelRename(const char *a, const char *b) { F *f = fs_find(a); if (!f) return -1; sceKernelUnlink(b); snprintf(f->path, 96, "%s", b); return 0; }
typedef struct { struct { long tv_sec; } st_mtim; long st_size; } Ps4Stat;
static int ps4_stat(const char *p, Ps4Stat *st) { F *f = fs_find(p); if (!f) return -1; st->st_mtim.tv_sec = f->mtime; st->st_size = f->n; return 0; }
static void fs_put(const char *p, const char *t) { int fd = sceKernelOpen(p, 0x601, 0); sceKernelWrite(fd, t, strlen(t)); sceKernelClose(fd); }
static const char *fs_get(const char *p) { F *f = fs_find(p); if (!f) return ""; f->data[f->n] = 0; return f->data; }

typedef int OrbisKernelModule;
typedef struct { void *address; uint32_t size; int32_t prot; } Seg;
typedef struct { size_t size; char name[256]; Seg segmentInfo[4]; uint32_t segmentCount; } OrbisKernelModuleInfo;
static _Alignas(64) uint8_t g_img[0x18000], g_clean[0x18000];
static uint32_t g_data_len = 0x1000;
enum { DATA = 0x8000, TEXT_LEN = 0x7000, DATA_LEN = 0x1000, HEAP = 0x10000 };
static int sceKernelGetModuleList(OrbisKernelModule *l, size_t cap, size_t *n) { (void)cap; g_modlists++; l[0] = 1; l[1] = 2; *n = 2; return 0; }
static int sceKernelGetModuleInfo(OrbisKernelModule m, OrbisKernelModuleInfo *i)
{
    snprintf(i->name, sizeof(i->name), "%s", m == 2 ? "eboot.bin" : "libkernel.sprx");
    i->segmentCount = 2;
    i->segmentInfo[0] = (Seg){ g_img, TEXT_LEN, 5 }; i->segmentInfo[1] = (Seg){ g_img + DATA, g_data_len, 3 };
    return 0;
}
static int g_refuse, g_refuse_from;    /* always, or from this page on */
static int sceKernelMprotect(const void *a, size_t n, int prot) { (void)a; (void)n; if (prot == VM_PROT_ALL) { g_mprotect++; order('I'); } return g_refuse || (g_refuse_from && prot == VM_PROT_ALL && g_mprotect >= g_refuse_from) ? -1 : 0; }
static uint64_t g_now = 1000000;
static uint64_t g_boot_t0; static int g_title_upgraded;
static uint64_t sceKernelGetProcessTime(void) { return g_now; }
static int vcfg_va_readable(uintptr_t va, size_t len) { return va >= (uintptr_t)g_img && va + len <= (uintptr_t)g_img + sizeof(g_img); }
static int g_talk;
#define STAGE(...) do { if (g_talk) { printf(__VA_ARGS__); printf("\n"); } } while (0)
#define lg(...) do { if (g_talk) printf(__VA_ARGS__); } while (0)

static char g_title_id[16] = "TITLE00001";
static struct { int render_mode; } g_cfg, g_menu_edit;
static volatile int g_menu_open;
static int g_is_neo = 0, g_bench_enabled = 0, g_adapt_early_crashes, g_adapt_oom_fg_off;
static uint32_t g_flips, g_vo_submit_flips;
static volatile int g_rm_trying, g_rm_left; static int g_rm_blamed;
static struct { int state, half; uint32_t own_w, own_h; } g_ups;
static int g_can;                       /* what ups_front_register finds out: a set below 1280x720 can be shown */
static char g_app[8] = "01.00";
static const char *gv_appver(void) { return g_app; }
static uint32_t g_tw, g_th, g_td;
static uint32_t g_scene_w, g_scene_h;   /* another target of the same frame */
#define PM4RT_TSONLY 0x1000u
static int sr_size(uint32_t w, uint32_t h) { (void)w; (void)h; return 0; }   /* scene_rect.h: no rectangle */
typedef struct { uint32_t w, h, draws, flags, zdraws; } pm4_rt_t;
static uint32_t g_tz, g_sz;             /* depth tested draws of the two */
typedef struct { pm4_rt_t rt[64]; uint32_t nrt, draws, abort; } pm4_frame_t;
@TARGET@
static int g_every = 1;                 /* seconds from scan to scan */
static int g_noscan;
static void scan_frame(void)            /* a shadow map, the target with the most draws, the other one, one only bound as a texture */
{
    static pm4_frame_t f;
    static int s;
    if (!g_tw || g_noscan || ++s % g_every) return;
    f.nrt = 4; f.draws = g_td;
    f.rt[0] = (pm4_rt_t){ 2048, 2048, 900, 0, 900 }; f.rt[1] = (pm4_rt_t){ g_tw, g_th, 30, 0, g_tz };
    f.rt[2] = (pm4_rt_t){ g_scene_w, g_scene_h, g_scene_w ? 10 : 0, 0, g_sz }; f.rt[3] = (pm4_rt_t){ 1280, 720, 40, PM4RT_TSONLY };
    main_target_note(&f);
}
static void classic_memo_path(char *p, size_t cap) { snprintf(p, cap, LOG_DIR "/classic-%s.auto", g_title_id); }
static int classic_memo_read(char *out, size_t cap) { char p[96]; classic_memo_path(p, sizeof(p)); if (!fs_find(p)) return 0; snprintf(out, cap, "%s", fs_get(p)); return 1; }
"""

PRE = PRE.replace("@TARGET@", target)
T = r"""
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)
#define REC LOG_DIR "/rmode-TITLE00001.txt"
#define CRASH LOG_DIR "/crash-TITLE00001.txt"
static void put(size_t at, const char *hex) { for (; *hex; hex += 2) { unsigned v; sscanf(hex, "%2x", &v); g_clean[at++] = (uint8_t)v; } }
/* the places, in the order the scan numbers them */
enum { MEM = 0, MOVABS, REGS, MOVABS2, FILM, VAR };
static const uint16_t k_at[6][2] = { { 0x103, 0x10A }, { 0x202, 0x206 }, { 0x301, 0x307 }, { 0x402, 0x406 }, { 0x501, 0x506 }, { DATA + 0x40, DATA + 0x44 } };
static void image(int var, int shift)
{
    memset(g_clean, 0x90, TEXT_LEN); memset(g_clean + TEXT_LEN, 0, sizeof(g_clean) - TEXT_LEN);
    put(0x100, "c745f880070000c745fc38040000");       /* two stores into a table */
    put(0x200, "48b88007000038040000");               /* mov rax, imm64 */
    put(0x300, "b98007000041b838040000");             /* mov ecx, 1920; mov r8d, 1080 */
    put(0x400, "48b98007000038040000");
    put(0x500, "ba80070000b940040000");               /* 1920x1088 */
    if (var) put(DATA + 0x40, "8007000038040000");
    if (shift) put(0x600, "48b88007000038040000");    /* another version of the game: one place more */
}
/* the game */
static int right, crashes, hangs, stops;              /* the place it takes its size from; bit masks of places it dies of */
static int scene1080;                                 /* its scene target does not follow the scan-out */
static uint32_t size_at(int k, int h) { uint32_t v; memcpy(&v, g_img + k_at[k][h], 4); return v; }
static int changed(int k) { return memcmp(g_img + k_at[k][0], g_clean + k_at[k][0], 4) != 0; }
static int hit(int mask) { for (int k = 0; k < 6; k++) if ((mask >> k & 1) && changed(k)) return 1; return 0; }
static int touched(void) { return memcmp(g_img, g_clean, sizeof(g_img)) != 0; }
static int touched_code(void) { return memcmp(g_img, g_clean, TEXT_LEN) != 0; }
static void start(int mode)                           /* plugin_load */
{
    memcpy(g_img, g_clean, sizeof(g_img));
    memset(&g_rs, 0, sizeof(g_rs)); memset(&g_rs_cmd, 0, sizeof(g_rs_cmd)); memset(&g_rs_ue, 0, sizeof(g_rs_ue));
    g_rs_ue_done = 0; g_rs_ue_val = 0; g_rs_ue_read = 0; g_scene_w = g_scene_h = 0; g_rs_file = 0; g_rs_fd = -1;
    memset(&g_rm, 0, sizeof(g_rm)); g_rm.k = g_rm.result = g_rm.last = -1;
    memset(&g_ups, 0, sizeof(g_ups)); memset(&g_bx, 0, sizeof(g_bx)); g_ups.half = g_can;
    g_rm_trying = g_rm_left = g_ups_auto = 0; g_flips = g_vo_submit_flips = 0; g_tw = g_th = g_td = 0; g_main_w = g_main_h = g_main_draws = g_main_nsizes = g_main_scans = 0;
    g_writes = g_mprotect = g_modlists = 0; g_order[0] = 0;
    g_cfg.render_mode = mode; gv_half_wide = g_is_neo;
    { static const RmFull b = { 1920, 1080, 1920, 1080 }; rm_sizes(&b); g_rs_full[0][0] = 1920; g_rs_full[0][1] = 1080; g_rs_full[1][0] = g_rs_full[1][1] = 0; g_rm_sized = 0; }
    memset(&g_rr, 0, sizeof(g_rr)); g_rr_own = g_rr_put = 0; g_us_by = 0; g_us_game = 0; g_rm_stay = -1; memset((void *)g_us_own, 0, sizeof(g_us_own)); memset(&g_us, 0, sizeof(g_us)); 
    g_boot_t0 = g_now; bw_over = 0;
    rm_last_start();
    g_title_upgraded = 0;
    rs_boot();
    us_boot();
}
/* a start without a frame has no io thread, only the black watch (main.c starts the thread at frame 120; here it runs from the first second with frames on) */
static void sec(int fps) { g_now += 1000000; g_flips += (uint32_t)fps; scan_frame(); if (!g_flips) { if (!bw_over) bw_over = bw_look(g_now); } else rs_io_tick(g_now); }
static uint32_t g_round = 1;                          /* the game rounds its rows up to this */
static int play(int s)                                /* s seconds of the game; 0 = it died */
{
    if (hit(hangs)) { for (int i = 0; i < s; i++) sec(0); return 0; }
    for (int i = 0; i < s; i++) {
        if (i == 1) { g_ups.own_w = size_at(right, 0); g_ups.own_h = (size_at(right, 1) + g_round - 1u) & ~(g_round - 1u); }
        if (i == 5) { g_tw = scene1080 ? 1920 : g_ups.own_w; g_th = scene1080 ? 1080 : g_ups.own_h; g_td = 40; }    /* a loading picture */
        if (i == 45) g_td = 900;
        if (i == 6 && hit(crashes)) { fs_put(CRASH, "report"); return 0; }
        if (i >= 8 && hit(stops)) { sec(0); continue; }
        sec(30);
    }
    return !hit(stops);
}
static void game(int r, int c, int h, int s) { right = r; crashes = c; hangs = h; stops = s; scene1080 = 0; }
static void clean(void) { memset(g_fs, 0, sizeof(g_fs)); snprintf(g_app, sizeof(g_app), "01.00"); g_is_neo = 0; g_readonly = g_refuse = 0; }
static RmRec now(void) { static RmRec r[RM_LINES]; memset(r, 0, sizeof(r)); int n = rm_read(fs_get(REC), g_title_id, r); CHECK(n >= 1, "no record: %s", fs_get(REC)); return r[0]; }
static int row(int want) { int b; return rm_row(want, &b); }
static int row_ok(int want, const char *why) { OptState s; memset(&s, 0, sizeof(s)); s.render_mode = want; s.rm = rm_row(want, &s.rm_boot); rm_words(s.rm_text, sizeof(s.rm_text), want, s.rm_boot); return !strcmp(opt_render(&s).why, why); }

static void a_off(void)
{
    clean(); image(1, 0); game(VAR, 0, 0, 0);
    start(0); play(60);
    CHECK(!g_writes && !g_mprotect && !g_modlists && !touched() && !g_ups_auto, "off: %d writes, %d pages, %d module lists", g_writes, g_mprotect, g_modlists);
    CHECK(row(0) == OPT_RM_OPEN && row_ok(0, "") && row_ok(3, "restart the game to use it"), "off: the row");
    start(3); play(60); start(0); play(60);           /* off again: the start before is settled, the game is its own */
    CHECK(!touched() && !g_mprotect && !g_modlists && !g_ups_auto && row(0) == OPT_RM_OPEN, "off after on");
    start(0); play(60);
    CHECK(!g_writes, "off, second start: %d writes", g_writes);
    clean(); g_is_neo = 1; start(3); play(60);
    CHECK(!g_writes && !touched() && !g_modlists && row(3) == OPT_RM_TRY && row(0) == OPT_RM_OPEN, "PS4 Pro: nothing before the size is known");
}
static void b_search(void)
{
    clean(); image(1, 0); game(VAR, 0, 0, 0);
    start(3);
    CHECK(g_rs.n == 6, "%u places", g_rs.n);
    CHECK(changed(VAR) && size_at(VAR, 0) == 1280 && size_at(VAR, 1) == 720 && !changed(MOVABS), "the variable goes first");
    CHECK(g_ups_auto && g_rm_trying && row(3) == OPT_RM_TRY && row_ok(3, "testing, play on for about a minute"), "on trial");
    CHECK(ups_parse(ups_flag((char[48]){ 0 }, 48)).on, "the upscaler is on without its file");
    play(60);
    RmRec r = now();
    CHECK(r.pick == VAR && r.ok == (1 << 3 | 1) && !r.ntried && !g_rm_trying && !g_rm_left && row_ok(3, "it works: the game draws 1280x720"), "it works: %s", fs_get(REC));

    /* no variable; the right place is the pair of register moves: movabs, movabs, then this one; never the table's stores */
    clean(); image(0, 0); game(REGS, 0, 0, 0);
    int first[3];
    for (int i = 0; i < 3; i++) { start(3); first[i] = g_rm.k; CHECK(strstr(g_order, "MI") && !strstr(g_order, "IM"), "the mark comes before the change: %s", g_order); play(60);
        CHECK(i == 2 || row_ok(3, "no effect yet, restart to try again"), "start %d: the row", i); }
    CHECK(first[0] == MOVABS && first[1] == MOVABS2 && first[2] == REGS, "order %d %d %d", first[0], first[1], first[2]);
    r = now(); CHECK(r.pick == REGS && r.ntried == 2 && rm_why(&r, MOVABS) == 1, "%s", fs_get(REC));

    /* deadly places: each costs one start, the next one goes on; frame generation is not blamed */
    for (int how = 0; how < 3; how++) {
        clean(); image(0, 0); game(REGS, how == 0 ? 1 << MOVABS : 0, how == 1 ? 1 << MOVABS : 0, how == 2 ? 1 << MOVABS : 0);
        fs_put(CRASH, "an old one");
        start(3); CHECK(g_rm.k == MOVABS, "how %d", how);
        fs_put(LOG_DIR "/safe-TITLE00001.boot", "1");
        g_bx.exp = g_bx.run = 1; beta_exp_write();
        CHECK(!play(45), "it dies (%d)", how);
        start(3);
        CHECK(g_rm.k == MOVABS2 && rm_why(g_rm.r, MOVABS) == 1 << 3, "after death %d: place %d, %s", how, g_rm.k, fs_get(REC));
        CHECK(!fs_find(LOG_DIR "/safe-TITLE00001.boot"), "the safe mode's mark is gone");
        BetaExpState b; beta_exp_parse(fs_get(LOG_DIR "/betaexp-TITLE00001.ini"), &b);
        CHECK(b.exp == 0, "the beta defaults are not judged by that start");
        long long counted; mem_strike_parse(fs_get(LOG_DIR "/memstrike-TITLE00001.ini"), &counted);
        CHECK(counted == fs_find(CRASH)->mtime, "the crash report counts as seen");
        play(60); start(3); CHECK(g_rm.k == REGS, "and on"); play(60); CHECK(now().pick == REGS, "found");
    }
    /* everything hangs, no crash report: three starts, then never again (crashes: m_crashes) */
    clean(); image(0, 0); game(REGS, 0, 63, 0);
    for (int i = 0; i < 3; i++) { start(3); CHECK(touched(), "start %d", i); play(60); }
    for (int i = 0; i < 2; i++) { start(3); CHECK(!touched() && !g_ups_auto && g_rm.k < 0, "after %d dead starts", RM_MAX_DEAD); play(60); }
    CHECK(!g_writes || g_writes == 1, "only the list is written: %d", g_writes);
    CHECK(row(3) == OPT_RM_NONE, "row %d", row(3));
    CHECK(row_ok(3, "does not work in this game, set Off") && now().none == 1, "%s", fs_get(REC));
    CHECK(row_ok(0, ""), "off: no new start needed, the game is as it was");
    start(0); CHECK(row(0) == OPT_RM_HIDDEN && row(3) != OPT_RM_HIDDEN && !touched(), "and at the next start the row goes");
    snprintf(g_app, sizeof(g_app), "01.05"); start(0); CHECK(row(0) == OPT_RM_OPEN, "a game update: open again");

    /* a size at the very start of a segment: the log shows the 12 bytes in front of a place, and in front of a segment may be nothing at all */
    clean(); image(1, 0); put(DATA, "8007000038040000"); game(VAR, 0, 0, 0); start(3);
    { char l[2][240]; for (int i = 0; i < 2; i++) { char w[32]; snprintf(w, sizeof(w), "w 0x%08x", 0x400000 + DATA + (i ? 0x40 : 0)); const char *a = strstr(fs_get(LOG_DIR "/rscale-TITLE00001.txt"), w); snprintf(l[i], sizeof(l[i]), "%.*s", a ? (int)strcspn(a, "\n") : 0, a ? a : ""); }
      CHECK(strstr(l[0], "1920x1080") && !strstr(l[0], " | 0") && strstr(l[1], " | 0"), "the first place of the data: '%s', a later one: '%s'", l[0], l[1]); }
    /* nothing has an effect: at most RM_MAX_TRIES starts change the game */
    clean(); image(1, 1); game(MEM, 0, 0, 0); scene1080 = 1;
    int n = 0;
    for (int i = 0; i < 12; i++) { start(3); n += touched(); play(60); }
    CHECK(n == RM_MAX_TRIES && row(3) == OPT_RM_NONE, "%d starts changed the game", n);
    /* the scan-out follows but the scene does not: no gain, no effect */
    clean(); image(1, 0); game(VAR, 0, 0, 0); scene1080 = 1;
    start(3); play(40); CHECK(now().pick == VAR && !(now().ok & 1), "a loading picture alone: a verdict for now");
    play(60); CHECK(now().pick == -1 && rm_why(g_rm.r, VAR) == 1, "the scene is still 1080p: %s", fs_get(REC));
    CHECK(changed(VAR) && !g_rm_trying && g_rm_left, "no effect, and the changed bytes are still there: a crash later in this start is not frame generation's");
    /* the page does not open: nothing written, the next start tries the next one */
    clean(); image(0, 0); game(MOVABS, 0, 0, 0); g_refuse = 1; start(3);
    CHECK(!touched() && !g_ups_auto && !g_rm_trying && !g_rm_left && row(3) == OPT_RM_NEXT && now().open == -1, "a closed page: %s", fs_get(REC));
    g_main_nsizes = 1; g_main_sizes[0] = 1280u << 16 | 720u;
    CHECK(gv_has_target(1280, 720) && gv_has_target(1296, 736) && gv_has_target(1264, 704) && !gv_has_target(1297, 720) && !gv_has_target(1263, 720) && !gv_has_target(1280, 737) && !gv_has_target(1920, 1080), "16 pixels");
    /* no RegisterBuffers call was seen: that is no measurement */
    clean(); image(1, 0); game(VAR, 0, 0, 0); start(3); for (int i = 0; i < 60; i++) sec(30);
    CHECK(now().pick == -1 && !now().ntried && row(3) == OPT_RM_TRY, "no scan-out seen: %s", fs_get(REC));
}
static void c_proven(void)
{
    clean(); image(1, 0); game(VAR, 0, 0, 0);
    start(3); play(60);
    start(3); CHECK(!g_rm_trying && row(3) == OPT_RM_ON && changed(VAR), "proven: on at once");
    CHECK(play(300), "plays");
    g_tw = 1920; g_th = 1080; g_td = 2000; for (int i = 0; i < 30; i++) sec(30);
    CHECK(now().pick == VAR, "an odd menu later changes nothing: %s", fs_get(REC));
    /* the other sizes: the same place, on trial once */
    for (int m = 1; m <= 2; m++) {
        start(m); CHECK(g_rm.k == VAR && g_rm_trying && size_at(VAR, 0) == g_rm_w[m] && size_at(VAR, 1) == g_rm_h[m], "mode %d", m);
        CHECK(play(60) && now().ok == ((1 << 3 | 1) | (m == 2 ? 6 : 2)), "mode %d: %s", m, fs_get(REC));
    }
    /* a game that rounds its rows up (1440x810 -> 1440x812, console 2026-12-22) has the size asked for */
    { char keep[RM_TEXT]; snprintf(keep, sizeof(keep), "%s", fs_get(REC)); clean(); g_round = 4;
      start(2); play(60); CHECK(g_ups.own_h == 812 && now().pick == VAR && (now().ok & 4), "rounded rows: %s", fs_get(REC)); g_round = 1; fs_put(REC, keep); }
    CHECK(rm_effect(2, 1440, 810, 0, 0, 0) && rm_effect(2, 1440, 816, 0, 0, 0) && !rm_effect(2, 1440, 826, 0, 0, 0) && !rm_effect(2, 1440, 808, 0, 0, 0)
          && !rm_effect(2, 1424, 810, 0, 0, 0) && !rm_effect(2, 1920, 1080, 0, 0, 0), "rounded up only, by less than 16");
    /* a proven size: one crash is forgiven, a good start forgets it, two in a row are not */
    crashes = 1 << VAR; start(3); play(60);
    crashes = 0; start(3); CHECK(changed(VAR), "after one crash"); play(60); CHECK(now().again == 1, "still counted: a later crash would be the second");
    start(3); CHECK(now().again == 0 && changed(VAR), "a good start forgets it");
    crashes = 1 << VAR; play(60); start(3); CHECK(changed(VAR), "one"); play(60);
    start(3); CHECK(!touched() && !g_ups_auto && row_ok(3, "not at this size, choose another one"), "two in a row: %s", fs_get(REC));
    start(1); CHECK(changed(VAR) && !g_rm_trying && !now().none, "1600x900 was proven and stays: %s", fs_get(REC));
    /* the same late in the game, after the verdict; it dies at the largest size only */
    clean(); game(VAR, 0, 0, 0); start(1); play(200); fs_put(CRASH, "late"); start(1); CHECK(changed(VAR), "one late crash"); play(200); fs_put(CRASH, "late again");
    start(1); CHECK(!touched() && row_ok(1, "not at this size, choose another one") && row_ok(3, "restart the game to use it"), "1600x900 only: %s", fs_get(REC));
    start(3); CHECK(changed(VAR) && play(60) && row(3) == OPT_RM_ON, "1280x720 still works");
}
/* review 17: a start that dies on trial takes back what it had armed. {before, after}; a verdict stays, and so does the canvas' strike under a classic one */
static void strike_is(const char *k, const char *want) { char p[96]; snprintf(p, sizeof(p), LOG_DIR "/%s", k); CHECK(!strcmp(fs_get(p), want), "%s is '%s'", k, fs_get(p)); }
static void strike_put(const char *k, const char *t) { char p[96]; snprintf(p, sizeof(p), LOG_DIR "/%s", k); sceKernelUnlink(p); if (t) fs_put(p, t); }
static void strikes(void)
{
    static const char T0[] = "pro_try-TITLE00001.strike", C0[] = "pro_cls-TITLE00001.strike", L[] = "late60-TITLE00001.strike", V[] = "camvec-TITLE00001.strike", P[] = "pad-TITLE00001.txt";
    strike_put(T0, "armed: canvas try did not reach 600 generated frames\n"); strike_put(L, "late60\n"); strike_put(V, "camvec 1\n"); strike_put(P, "pad hook: tries 2 none 0 \n");
    rm_blame(); strike_is(T0, ""); strike_is(L, ""); strike_is(V, ""); strike_is(P, "");
    strike_put(T0, "armed: canvas\n"); strike_put(C0, "armed: classic\n"); strike_put(V, "camvec 2\n"); strike_put(P, "pad hook: tries -1 none 0 \n");
    rm_blame(); strike_is(T0, "armed: canvas\n"); strike_is(C0, ""); strike_is(V, "camvec 1\n"); strike_is(P, "pad hook: tries -1 none 0 \n");
    strike_put(C0, "black\n"); rm_blame(); strike_is(T0, "armed: canvas\n"); strike_is(C0, "black\n");
    strike_put(C0, 0); strike_put(T0, "crash sig=11 flips=300\n"); strike_put(P, "pad hook: tries 3 none 1 \n"); rm_blame(); strike_is(T0, "crash sig=11 flips=300\n"); strike_is(P, "pad hook: tries 3 none 1 \n");
    strike_put(T0, 0); strike_put(V, 0); strike_put(P, 0);
}
static int blamed(void) { BetaExpState b; beta_exp_parse(fs_get(LOG_DIR "/betaexp-TITLE00001.ini"), &b); return b.exp != 0; }   /* frame generation */
static void judged(void) { g_bx.exp = g_bx.run = 1; beta_exp_write(); }
#define MEMO LOG_DIR "/classic-TITLE00001.auto"
static void c_other_sizes(void)
{
    /* one size is proven in the scene, another one dies at once or has no effect: that costs the other one only */
    for (int how = 0; how < 3; how++) for (int m = 1; m <= 2; m++) {
        clean(); image(1, 0); game(VAR, 0, 0, 0); start(m); play(60); CHECK(now().ok == (1 << m | 1), "%s", fs_get(REC));
        start(3); CHECK(changed(VAR) && g_rm_trying, "1280x720 on trial");
        if (how == 0) crashes = 1 << VAR; else if (how == 1) hangs = 1 << VAR; else scene1080 = 1;
        play(60); crashes = hangs = scene1080 = 0;
        start(3); CHECK(!touched() && row_ok(3, "not at this size, choose another one") && !now().none, "how %d: 1280x720 is out: %s", how, fs_get(REC));
        start(4); CHECK(!touched(), "and half with it");
        start(3 - m); CHECK(changed(VAR) && g_rm_trying, "how %d: the size between may be tried", how); play(2 * 60);
        start(m); CHECK(changed(VAR) && !g_rm_trying && row(m) == OPT_RM_ON, "how %d: mode %d stays proven: %s", how, m, fs_get(REC)); play(60);
    }
    /* a place that never worked: out for every size, as before */
    clean(); image(1, 0); game(REGS, 1 << VAR, 0, 0); start(3); play(60); start(1); CHECK(!changed(VAR) && touched(), "never proven");
}
static void c_menu(void)
{
    /* the verdict of a menu, then the scene hangs or crashes, in the same start or in the next one */
    for (int how = 0; how < 2; how++) for (int next = 0; next < 2; next++) {
        clean(); image(1, 0); game(VAR, 0, 0, 0); start(3); play(40);
        CHECK(g_rm.result == 1 && now().ok == 1 << 3 && g_rm_trying, "a menu: works for now, still on trial: %s", fs_get(REC));
        if (next) { start(3); CHECK(!g_rm_trying && row(3) == OPT_RM_ON, "for the start the size works"); play(3); CHECK(g_rm_trying, "from its first seconds on"); play(40); CHECK(g_rm_trying, "a crash would be its fault"); }
        judged();
        if (how) fs_put(CRASH, "in the scene"); else for (int i = 0; i < 15; i++) sec(0);
        CHECK(now().seen == (how ? 1 : 2), "how %d: %s", how, fs_get(REC));
        start(3); CHECK(!changed(VAR) && touched() && rm_why(g_rm.r, VAR) == 1 << 3 && now().pick == -1, "how %d, next %d: the next place: %s", how, next, fs_get(REC));
        CHECK(!blamed(), "not the fault of frame generation");
        strikes();
    }
    /* frames that stop and go on are no hang; the scene ends the trial and the watch */
    clean(); image(1, 0); game(VAR, 0, 0, 0); start(3); play(40); for (int i = 0; i < 15; i++) sec(0); CHECK(now().seen == 2, "a long loading"); sec(30); CHECK(now().seen == 1, "goes on");
    play(60); CHECK(!g_rm_trying && (now().ok & 1), "the scene: %s", fs_get(REC)); judged(); for (int i = 0; i < 15; i++) sec(0); CHECK(now().seen == 1, "from here on a crash report counts");
    fs_put(CRASH, "later"); start(3); CHECK(changed(VAR) && blamed(), "one is forgiven and is judged by the others too");
    /* the place is proven at 1600x900, at 1280x720 there are menus only: nothing is held against it, nothing is proven */
    clean(); start(1); play(60);
    for (int i = 0; i < 5; i++) { start(3); CHECK(changed(VAR) && g_rm_trying, "menu %d", i); play(40); CHECK(now().ok == (1 << 1 | 1) && now().again == 0 && g_rm_trying && row_ok(3, "it works: the game draws 1280x720"), "menu %d: %s", i, fs_get(REC)); }
    fs_put(CRASH, "in the scene"); start(3); CHECK(!touched() && row(3) == OPT_RM_NOSIZE, "one death"); start(1); CHECK(changed(VAR) && !g_rm_trying, "1600x900 stays");
    start(2); play(100); CHECK(now().ok == (1 << 2 | 1 << 1 | 1), "the scene proves the next one: %s", fs_get(REC));
}
static void c_memo(void)
{
    /* the canvas refused 1280x720 and wrote its memo; the start after that is at 1920x1080 */
    for (int how = 0; how < 2; how++) {
        clean(); image(1, 0); game(VAR, 0, 0, 0); start(3); play(60); fs_put(MEMO, "CANVAS RES need=0x0 fmt=0x80000000 1280x720 neo=0");
        start(3); play(60); CHECK(fs_find(MEMO) != 0, "kept while the size is on");
        if (how) { crashes = 1 << VAR; play(10); start(3); play(10); crashes = 0; }
        start(how ? 3 : 0); CHECK(!touched(), "how %d: the game's own size", how); sec(30); g_ups.own_w = 1920; g_ups.own_h = 1080; for (int i = 0; i < 9; i++) sec(30);
        CHECK(!fs_find(MEMO), "how %d: the memo goes", how);
    }
    static const char *const other[3] = { "CANVAS LOWMEM need=0x0 1280x720 neo=0", "CANVAS RES need=0x0 fmt=0x80000000 1920x1080 neo=0", "CANVAS RES need=0x0 fmt=0x80000000 1280x720 neo=0" };
    for (int i = 0; i < 3; i++) {
        if (i == 2) clean();   /* a game the row was never used in */
        fs_put(MEMO, other[i]); start(0); g_ups.own_w = 1920; g_ups.own_h = 1080; for (int s = 0; s < 9; s++) sec(30); CHECK(fs_find(MEMO) != 0, "memo %d stays", i);
    }
    clean(); start(3); play(60); fs_put(MEMO, other[2]); start(0); g_ups.own_w = 1280; g_ups.own_h = 720; for (int s = 0; s < 9; s++) sec(30); CHECK(fs_find(MEMO) != 0, "the game itself is at 1280x720");
}
static void d_closed(void)
{
    clean(); image(1, 0); game(VAR, 0, 0, 0);
    start(3); play(12); start(3); CHECK(g_rm.k == VAR && now().again == 1, "closed early once: %s", fs_get(REC)); play(12);
    start(3); CHECK(g_rm.k == VAR, "twice"); play(60);
    CHECK(now().pick == VAR && now().again == 0, "then played");
    clean(); for (int i = 0; i < 3; i++) { start(3); CHECK(g_rm.k == VAR, "%d", i); play(12); }
    start(3); CHECK(g_rm.k != VAR, "three times in a row without a verdict: the next place");
    /* ended before a frame, no crash report: the player may have closed it. Once more on trial; a place that works is not lost by it */
    clean(); start(3); play(2); start(3); CHECK(g_rm.k == VAR && now().again == 1, "closed before a frame: once more (%d) %s", g_rm.k, fs_get(REC));
    play(2); start(3); CHECK(g_rm.k == MOVABS, "twice in a row on trial: it may die without a word");
    clean(); start(3); play(60); start(3); CHECK(now().pick == VAR, "works: %s", fs_get(REC));
    for (int i = 0; i < 2; i++) { play(2); start(3); CHECK(g_rm.k == VAR, "a proven place, closed early %d times", i + 1); }
    play(60); start(3); CHECK(g_rm.k == VAR && now().again == 0, "played again: %s", fs_get(REC));
    for (int i = 0; i < 3; i++) { play(2); start(3); }
    CHECK(g_rm.k != VAR, "three times in a row: the game may not start with it");
    g_title_upgraded = 1; start(3); CHECK(g_rm.k == VAR && !now().none, "another version of the plugin asks again: %s", fs_get(REC));
    /* no frame for 40 s: that is a black screen, at once */
    clean(); hangs = 1 << VAR; start(3); play(39); CHECK(now().seen == 0, "39 s"); start(3); CHECK(g_rm.k == VAR, "39 s without a frame: a slow start");
    play(41); CHECK(now().seen == 3, "41 s: %s", fs_get(REC)); start(3); CHECK(g_rm.k == MOVABS, "41 s without a frame");
    clean(); hangs = 1 << VAR; start(3); play(45); hangs = 0; play(30); CHECK(now().seen == 1, "a very slow start is no black screen: %s", fs_get(REC));
    /* "no effect" is a fact about the game and stays through an update of the plugin */
    clean(); right = MOVABS; start(3); play(60); start(3); CHECK(g_rm.k == MOVABS, "no effect: the next place"); play(60);
    g_title_upgraded = 1; start(3); CHECK(g_rm.k == MOVABS && rm_why(g_rm.r, VAR) == 1, "it stays: %s", fs_get(REC));
}
static void e_record(void)
{
    static char good[RM_TEXT], t[RM_TEXT + 64];
    clean(); image(0, 0); game(REGS, 1 << MOVABS, 0, 0);
    for (int i = 0; i < 3; i++) { start(3); play(60); }
    snprintf(good, sizeof(good), "%s", fs_get(REC));
    CHECK(now().pick == REGS && now().ntried == 2, "%s", good);
    /* every cut: the line is used whole or not at all */
    for (size_t n = 0; n < strlen(good); n++) {
        snprintf(t, sizeof(t), "%.*s", (int)n, good); fs_put(REC, t); start(3);
        CHECK(n >= (size_t)(strstr(good, " end") - good) + 4 ? g_rm.k == REGS : g_rm.k == MOVABS, "cut at %zu: place %d", n, g_rm.k);
    }
    srand(7);
    for (int i = 0; i < 20000; i++) {
        snprintf(t, sizeof(t), "%s%s", good, good); size_t n = strlen(t);
        for (int j = 0; j <= rand() % 4; j++) t[(size_t)rand() % n] = (char)(1 + rand() % 255);
        RmRec r[RM_LINES]; int m = rm_read(t, g_title_id, r);
        for (int j = 0; j < m; j++) CHECK(r[j].pick >= -1 && r[j].pick < RS_MAX && r[j].open < RS_MAX && r[j].mode >= 0 && r[j].mode <= 4 && r[j].ntried <= RM_TRIED, "damaged copy %d", i);
        if (i < 2000) { fs_put(REC, t); start(3); CHECK(!touched() || g_rm.k >= 0, "damaged copy %d", i); }
    }
    snprintf(g_title_id, sizeof(g_title_id), "TITLE00002"); snprintf(t, sizeof(t), LOG_DIR "/rmode-%s.txt", g_title_id);
    fs_put(t, good); start(3); CHECK(g_rm.k == MOVABS && g_rm.n == 1, "another title's record"); snprintf(g_title_id, sizeof(g_title_id), "TITLE00001");
    /* the game is updated and later taken back */
    fs_put(REC, good); crashes = 0; image(0, 1); snprintf(g_app, sizeof(g_app), "01.01");
    start(3); CHECK(g_rm.n == 2 && g_rm.k == MOVABS, "a new executable starts over"); play(60);
    image(0, 0); snprintf(g_app, sizeof(g_app), "01.00"); start(3); CHECK(g_rm.n == 2 && g_rm.k == REGS && !g_rm_trying, "the old one finds its line: %s", fs_get(REC));
    for (int i = 0; i < 6; i++) { image(i & 1, i & 2); start(3); CHECK(g_rm.n <= RM_LINES, "%d lines", g_rm.n); }
    /* by hand */
    clean(); image(1, 0); game(MEM, 0, 0, 0); fs_put(REC, "pick 0\n"); start(3); CHECK(g_rm.k == MEM && g_rm_trying && g_rm.n == 1, "by hand");
    play(60); start(3); CHECK(g_rm.k == MEM && !g_rm_trying && g_rm.n == 1, "by hand, proven: %s", fs_get(REC));
    fs_put(REC, "pick 300\n"); start(3); CHECK(!touched(), "by hand, no such place");
    snprintf(t, sizeof(t), "%spick 5\n", good); fs_put(REC, t); image(0, 0); game(REGS, 0, 0, 0); image(1, 0); start(3); CHECK(g_rm.k == VAR, "by hand, added to a record");
    clean(); g_readonly = 1; start(3); CHECK(!touched() && !g_ups_auto && !g_rm_trying, "a record that cannot be written");
    /* the longest record fits */
    RmRec r[RM_LINES]; memset(r, 0, sizeof(r));
    for (int i = 0; i < RM_LINES; i++) { r[i].list = 0xFFFFFFFFu; snprintf(r[i].app, 8, "99.999"); r[i].none = 1; r[i].pick = r[i].open = 359; r[i].ok = 63; r[i].mode = 4; r[i].again = 99; r[i].crash = 9007199254740991LL;
        for (int j = 0; j < RM_TRIED; j++) { r[i].tried[j].k = (uint16_t)(344 + j); r[i].tried[j].why = 31; } r[i].ntried = RM_TRIED; }
    CHECK(rm_write(t, RM_TEXT, "TITLE00001", r, RM_LINES) > 0, "the longest record");
    RmRec q[RM_LINES]; CHECK(rm_read(t, "TITLE00001", q) == RM_LINES && !memcmp(&q[3], &r[3], sizeof(r[0])), "and comes back the same");
}
static void f_flags(void)
{
    clean(); image(1, 0); game(VAR, 0, 0, 0); fs_put(LOG_DIR "/render_scale", "scan");
    start(3); play(60); CHECK(!touched() && !fs_find(REC) && !g_ups_auto && row(3) == OPT_RM_FILE && row_ok(3, "set by a test file, not by this row"), "scan wins");
    fs_put(LOG_DIR "/render_scale", "set 1 1600x900"); start(3); play(60);
    CHECK(changed(MOVABS) && !changed(VAR) && size_at(MOVABS, 0) == 1600 && !fs_find(REC), "set wins");
    fs_put(LOG_DIR "/render_scale", "nonsense"); start(3); CHECK(!touched(), "a file not understood: nothing");
    clean(); fs_put(LOG_DIR "/upscale", "0"); start(3); char t[48]; CHECK(g_ups_auto && !ups_parse(ups_flag(t, 48)).on, "upscale 0 wins");
    fs_put(LOG_DIR "/upscale", "120"); CHECK(ups_parse(ups_flag(t, 48)).c100 == 120, "its sharpness too");
    clean(); start(0); CHECK(!ups_parse(ups_flag(t, 48)).on, "no file, no mode: no upscaler");
    /* no memory for the upscaler: the row says it; switched off, the canvas's memo about the low scan-out goes */
    clean(); start(3); g_ups.state = -1; play(60); CHECK(row_ok(3, "works, but no memory for a sharp image"), "no memory");
    fs_put(LOG_DIR "/classic-TITLE00001.auto", "CANVAS RES 1280x720"); sec(30); CHECK(fs_find(LOG_DIR "/classic-TITLE00001.auto") != 0, "kept while on");
    g_cfg.render_mode = 0; sec(30); CHECK(!fs_find(LOG_DIR "/classic-TITLE00001.auto"), "gone when off");
    fs_put(LOG_DIR "/classic-TITLE00001.auto", "CANVAS LOWMEM"); sec(30); CHECK(fs_find(LOG_DIR "/classic-TITLE00001.auto") != 0, "another reason stays");
}
static void name16(size_t at, const char *n) { do { g_clean[at++] = (uint8_t)*n; g_clean[at++] = 0; } while (*n++); }
static void rip(size_t at, const char *op, size_t to) { put(at, op); int32_t d = (int32_t)(to - (at + 7)); memcpy(g_clean + at + 3, &d, 4); }
static float *unreal(void)                            /* the engine's start-up code has run */
{
    uintptr_t t = (uintptr_t)(g_img + HEAP + 0x1000), p = (uintptr_t)(g_img + HEAP + 0x100);
    for (int i = 0; i < 64; i++) { g_img[HEAP + 0x1000 + 2 * i] = (uint8_t)("To render in lower resolution and upscale for better performance"[i]); g_img[HEAP + 0x1001 + 2 * i] = 0; }
    memcpy(g_img + HEAP + 0x108, &t, 8); memcpy(g_img + DATA + 0x208, &p, 8); p += 0x48; memcpy(g_img + DATA + 0x210, &p, 8);
    float *v = (float *)(g_img + HEAP + 0x148); v[0] = v[1] = 90.0f;
    return v;
}
static void g_unreal(void)
{
    clean(); image(1, 0); game(VAR, 0, 0, 0);
    name16(0x3000, "r.ScreenPercentage"); rip(0x1000, "488d3d", DATA + 0x200); rip(0x1007, "488d35", 0x3000);
    start(1); sec(30);
    CHECK(!touched() && !fs_find(REC) && !g_ups_auto && row(1) == OPT_RM_WAIT, "Unreal 4: names %u uses %u n %u, row %d", g_rs_ue.names, g_rs_ue.uses, g_rs_ue.n, row(1));
    float *v = unreal(); sec(30); CHECK(v[0] == 83.0f && v[1] == 90.0f && row_ok(1, "it works: the game draws at 83 percent"), "quality: %.1f", v[0]);
    g_cfg.render_mode = 2; sec(30); CHECK(v[0] == 75.0f, "balanced"); g_cfg.render_mode = 3; sec(30); CHECK(v[0] == 67.0f, "performance");
    v[0] = 100.0f; sec(30); CHECK(v[0] == 67.0f, "held");
    g_cfg.render_mode = 0; sec(30); CHECK(v[0] == 90.0f && row_ok(0, ""), "off: the game's own value");
    start(0); v = unreal(); for (int i = 0; i < 5; i++) sec(30); CHECK(v[0] == 90.0f && !g_modlists && !rm_now(), "off from the start: not even searched");
    g_cfg.render_mode = 3; sec(30); sec(30); CHECK(v[0] == 67.0f && row(3) == OPT_RM_LIVE && !g_mprotect, "switched on in the running game");
    fs_put(LOG_DIR "/render_scale", "pct 50"); start(3); v = unreal(); sec(30); CHECK(v[0] == 50.0f && row(3) == OPT_RM_FILE, "the flag file wins: %.1f", v[0]);
}
/* a game whose code reads the percentage: the look-up by name, the reader, dead bytes in front of the next function */
enum { SITE = 0x2030, ROOM = 0x21F8 };
static void reader_image(void)
{
    clean(); image(1, 0); game(VAR, 0, 0, 0);
    name16(0x3000, "r.ScreenPercentage"); rip(0x1000, "488d3d", DATA + 0x200); rip(0x1007, "488d35", 0x3000);
    rip(0x2000, "488d35", 0x3000); put(0x2007, "ff9088000000" "4889c1"); rip(0x2010, "48890d", DATA + 0x300);
    rip(SITE, "488b05", DATA + 0x300); put(SITE + 7, "c5f057c9" "c5fa1000"); put(0x2200, "554889e5");
}
static float reads(void)                              /* what the game's code reads; 0 = its own variable */
{
    float v[2];
    if (g_img[SITE + 1] == 0x8B) return 0.0f;
    memcpy(v, g_img + ROOM, 8);
    CHECK(g_img[SITE + 1] == 0x8D && rs_rip(g_img + SITE) == (uintptr_t)(g_img + ROOM) && v[0] == v[1], "the reader's bytes");
    return v[0];
}
static int places(void) { return hit(63); }           /* was one of the 1920x1080 places changed? */
static int uplay(int s, int deadly, int scene)        /* deadly = a mask of modes; scene: 0 follows the code, 1 stays at 1080p */
{
    const float p = reads(), q = p ? p : 100.0f;
    for (int i = 0; i < s; i++) {
        if (i == 1) { g_ups.own_w = 1920; g_ups.own_h = 1080; }
        if (i == 5) { g_tw = 1920; g_th = 1080; g_td = 40; }
        if (i == 6 && p && (deadly >> g_cfg.render_mode & 1)) { fs_put(CRASH, "report"); return 0; }
        if (i == 45) { g_td = 900; g_scene_w = scene ? 1920u : (uint32_t)(19.2f * q + 0.5f); g_scene_h = scene ? 1080u : (uint32_t)(10.8f * q + 0.5f); }
        sec(30);
    }
    return 1;
}
static void g_reader(void)
{
    static const float pct[4] = { 0, 83.33333f, 75.0f, 66.666664f };
    static const char *size[4] = { "", "it works: the game draws 1600x900", "it works: the game draws 1440x810", "it works: the game draws 1280x720" };
    float *v;
    reader_image(); start(0); CHECK(!touched() && !g_modlists, "off: not even searched");
    for (int m = 3; m >= 1; m--) {
        start(m);
        CHECK(reads() == pct[m] && !places() && strstr(g_order, "MI") && !strstr(g_order, "IM"), "mode %d: the code reads %.3f, order %s", m, reads(), g_order);
        CHECK(!g_ups_auto && g_rm_trying && row_ok(m, "testing, play on for about a minute"), "mode %d: on trial, the scan-out stays, no upscaler", m);
        v = unreal(); uplay(60, 0, 0);
        CHECK(v[0] == 90.0f && v[1] == 90.0f, "mode %d: the variable is not held on top of it: %.1f", m, v[0]);
        CHECK(now().pick == 0 && (now().ok & (1 << m | 1)) == (1 << m | 1) && !g_rm_trying && row_ok(m, size[m]), "mode %d: %s", m, fs_get(REC));
    }
    start(3); CHECK(reads() == pct[3] && !g_rm_trying && row_ok(3, "it works: the game draws 1280x720") && g_rm.n == 1, "proven: %s", fs_get(REC));
    CHECK(row_ok(1, "changes in a moment") && row_ok(0, "restart the game to switch it off"), "another size: now; off: the game's own value is not known yet");
    g_cfg.render_mode = 1; CHECK(row_ok(1, "changes in the running game"), "with cross; until 2026-12-23 it changed as soon as it was picked"); g_cfg.render_mode = 3;
    start(0); CHECK(!touched() && row(0) == OPT_RM_OPEN, "off");

    /* it dies at 1280x720: that size is out, for the variable too; the larger ones are tried */
    reader_image(); start(3); CHECK(!uplay(60, 1 << 3, 0), "dies");
    start(3); CHECK(!touched() && !g_rm_trying && row_ok(3, "not at this size, choose another one"), "after a dead start: %s", fs_get(REC));
    v = unreal(); uplay(60, 0, 0); CHECK(v[0] == 90.0f, "and the variable is not held at the deadly size: %.1f", v[0]);
    start(2); CHECK(reads() == pct[2] && uplay(60, 1 << 3, 0) && row_ok(2, "it works: the game draws 1440x810"), "the next larger one: %s", fs_get(REC));
    start(3); CHECK(!touched(), "still out");
    reader_image(); for (int m = 1; m <= 3; m++) { if (m == 3) start(0); start(m); uplay(60, 14, 0); }   /* off and on after two crashes: the third size */
    start(1); CHECK(!touched() && row_ok(1, "does not work in this game, set Off") && !places(), "dead at every size: %s", fs_get(REC));
    /* proven, then two crashes in a row */
    reader_image(); start(3); uplay(60, 0, 0); start(3); uplay(60, 1 << 3, 0); start(3); CHECK(reads() != 0.0f, "one crash is forgiven"); uplay(60, 1 << 3, 0);
    start(3); CHECK(!touched(), "two in a row are not");

    /* the scene stays at 1080p */
    /* "no effect so far" in a busy menu that keeps its size, then the scene behind it kills the game: learnt at the first crash (review of 2026-12-25: 12 of 12 starts died) */
    for (int how = 0; how < 3; how++) {   /* 0 it dies, 1 it is closed, 2 it is closed and the scene comes in the sixth start */
        int used = 0; reader_image();
        for (int i = 0; i < 6; i++) {
            start(3); if (reads() == 0.0f) continue;
            used++; g_ups.own_w = 1920; g_ups.own_h = 1080; g_tw = 1920; g_th = 1080; g_td = 900; for (int j = 0; j < 45; j++) sec(30);
            CHECK(g_rm.result == 0 && !g_rm_trying && g_rm_left && now().seen == 4 && now().open >= 0, "how %d, start %d: %s", how, i, fs_get(REC));
            if (how == 0) fs_put(CRASH, "report");
        }
        CHECK(used == (how ? 6 : 1), "how %d: used in %d starts: %s", how, used, fs_get(REC));
        if (how == 1) { start(3); for (int j = 0; j < 3; j++) sec(0); start(3); CHECK(reads() != 0.0f, "closed before a frame after that: %s", fs_get(REC)); }
        if (how == 2) { uplay(60, 0, 0); CHECK(g_rm.result == 1 && now().seen == 1 && now().pick >= 0, "the scene after all: %s", fs_get(REC)); }
    }
    reader_image(); start(3); uplay(60, 0, 1);
    CHECK(now().pick == -1 && row_ok(3, "no effect so far, play on or set Off"), "no effect: %s", fs_get(REC));
    CHECK(!now().ntried && !now().none, "it may have been a menu: nothing is held against it: %s", fs_get(REC));
    start(3); CHECK(reads() == pct[3] && g_rm_trying, "tried again");
    /* the page does not open: the variable is held as before, and nothing is held against the size */
    reader_image(); g_refuse = 1; start(3); v = unreal(); sec(30);
    CHECK(!touched_code() && v[0] == 67.0f && row(3) == OPT_RM_LIVE && !g_rm_trying && now().open == -1 && !now().ntried, "a closed page: %.1f %s", v[0], fs_get(REC));
    g_refuse = 0; start(3); CHECK(reads() == pct[3], "the next start tries again");
    /* no dead bytes: the variable, never a 1920x1080 place */
    reader_image(); put(0x2200, "90909090"); start(3); v = unreal(); sec(30);
    CHECK(!touched_code() && !fs_find(REC) && v[0] == 67.0f && row(3) == OPT_RM_LIVE, "no room: %.1f", v[0]);
    reader_image(); g_readonly = 1; start(3); CHECK(!touched() && !g_rm_trying, "a record that cannot be written");
    /* the flag file wins */
    reader_image(); fs_put(LOG_DIR "/render_scale", "pct 50"); start(3); v = unreal(); sec(30); CHECK(!touched_code() && v[0] == 50.0f && !fs_find(REC), "pct");
    fs_put(LOG_DIR "/render_scale", "ue"); start(3); CHECK(!touched() && !fs_find(REC) && row(3) == OPT_RM_FILE, "ue: look only");
    fs_put(LOG_DIR "/render_scale", "ue 75"); start(3); v = unreal(); sec(30); CHECK(reads() == 75.0f && v[0] == 90.0f && !fs_find(REC) && !g_ups_auto, "ue 75");
    for (int p = 75; p >= 67; p -= 8) {   /* and the variable with it: whoever reads, and however, sees one number */
        fs_put(LOG_DIR "/render_scale", p == 75 ? "ue 75 hold" : "ue 67 hold"); start(3); sec(30); v = unreal(); sec(30); const float w = p == 75 ? 75.0f : 66.666664f; CHECK(reads() == w && v[0] == w && v[1] == w && !fs_find(REC) && row(3) == OPT_RM_FILE, "ue %d hold: %.2f %.2f %.2f", p, reads(), v[0], v[1]);
        v[0] = v[1] = 100.0f; sec(30); CHECK(v[0] == w && v[1] == w, "held"); }
    fs_put(LOG_DIR "/render_scale", "pct 50"); start(3); v = unreal(); sec(30); CHECK(v[0] == 50.0f && v[1] == 90.0f, "pct as it was: %.1f %.1f", v[0], v[1]);
}
/* the scan-out stays 1920x1080 and the scene alone gets the size: seconds, then what the frames look like */
static void frames(int s, uint32_t w, uint32_t h, uint32_t ow, uint32_t oh, uint32_t draws)
{
    g_tw = w; g_th = h; g_scene_w = ow; g_scene_h = oh; g_td = draws;
    for (int i = 0; i < s; i++) sec(30);
}
static void s_start(int m) { clean(); image(1, 0); game(99, 0, 0, 0); start(m); g_ups.own_w = 1920; g_ups.own_h = 1080; }
static int struck(int m) { RmRec r = now(); return r.ntried == 1 && (r.tried[0].why & 1) && r.pick == -1 && row_ok(m, "no effect yet, restart to try again"); }
static void i_scene(void)
{
    CHECK(rm_scene(3, 1280, 720, 127, 1) == -1 && rm_scene(3, 0, 0, 0, 0) == -1 && rm_scene(3, 1280, 720, 128, 1) == 1 && rm_scene(3, 1296, 736, 128, 1) == 1
          && !rm_scene(3, 1297, 720, 128, 1) && !rm_scene(3, 1280, 737, 128, 1) && !rm_scene(3, 1280, 720, 128, 0) && !rm_scene(1, 1920, 1080, 900, 1), "the rule");
    static const char *size[4] = { "", "it works: the game draws 1600x900", "it works: the game draws 1440x810", "it works: the game draws 1280x720" };
    for (int m = 1; m <= 3; m++) {   /* the menu is drawn at 1080p and says nothing, the scene does; its picture ends in a 1080p target */
        s_start(m); int k = g_rm.k;
        frames(300, 1920, 1080, 0, 0, 40);
        CHECK(g_rm_trying && g_rm.result < 0 && now().open == k && !now().ntried && row_ok(m, "testing, play on for about a minute"), "mode %d, menu: %s", m, fs_get(REC));
        frames(20, g_rm_w[m], g_rm_h[m], 1920, 1080, 900);
        CHECK(!g_rm_trying && now().pick == k && (now().ok & (1 << m | 1)) == (1 << m | 1) && row_ok(m, size[m]), "mode %d, scene: %s", m, fs_get(REC));
        frames(60, 1920, 1080, 0, 0, 40); frames(60, 1920, 1080, 0, 0, 900);
        CHECK(now().pick == k && row_ok(m, size[m]), "mode %d: a proven one stays: %s", m, fs_get(REC));
        start(m); CHECK(g_rm.k == k && !g_rm_trying && g_rm.n == 1, "mode %d: the next start", m);
    }
    /* a bloom step or a half size target of 1280x720 below a scene of 1080p */
    s_start(3); frames(60, 1920, 1080, 1280, 720, 900); CHECK(struck(3), "by chance: %s", fs_get(REC));
    /* the scene stays at 1080p */
    s_start(3); frames(40, 1920, 1080, 0, 0, 40); frames(20, 1920, 1080, 0, 0, 900); CHECK(struck(3), "no effect: %s", fs_get(REC));
    /* smaller, but not the size asked for */
    s_start(3); frames(60, 960, 540, 1920, 1080, 900); CHECK(struck(3), "another size: %s", fs_get(REC));
    s_start(1); frames(60, 1600, 900, 1920, 1080, 900); CHECK(now().pick >= 0 && !now().ntried, "1600x900: %s", fs_get(REC));
    /* one scan, looked at again every second, does not decide; the second one does, and one that differs starts over */
    g_every = 40; s_start(3); for (int i = 0; i < 200 && gv_target_scans() < 1u; i++) frames(1, 1280, 720, 1920, 1080, 900);
    frames(30, 1280, 720, 1920, 1080, 900); CHECK(g_rm.result < 0 && g_rm.same > RM_SURE && gv_target_scans() == 1u, "one scan: %s", fs_get(REC));
    frames(40, 1920, 1080, 1280, 720, 900); CHECK(g_rm.result < 0 && gv_target_scans() == 2u, "another one, the other way: %s", fs_get(REC));
    frames(40, 1280, 720, 1920, 1080, 900); CHECK(g_rm.result < 0 && gv_target_scans() == 3u, "back: %s", fs_get(REC));
    frames(40, 1280, 720, 1920, 1080, 900); CHECK(g_rm.result == 1 && now().pick >= 0 && !now().ntried, "two that agree: %s", fs_get(REC));
    g_every = 1;
    /* no frame is ever scanned: no effect, as the scan-out says, but not before 3600 frames */
    g_noscan = 1; s_start(3); frames(100, 1280, 720, 0, 0, 900); CHECK(g_rm.result < 0, "not yet"); frames(40, 1280, 720, 0, 0, 900); CHECK(struck(3), "no scan: %s", fs_get(REC)); g_noscan = 0;
    /* only menus: three starts without a verdict, then the next place */
    s_start(3); int k = g_rm.k; for (int i = 0; i < 3; i++) { CHECK(g_rm.k == k, "menu start %d", i); g_ups.own_w = 1920; g_ups.own_h = 1080; frames(120, 1920, 1080, 0, 0, 40); start(3); }
    CHECK(g_rm.k >= 0 && g_rm.k != k, "a game without a scene: %s", fs_get(REC));
    /* the scene is smaller and the game does not enlarge it: not a success, seen before the verdict, behind it, and in a start with a proven record */
    g_small = 1; s_start(3); frames(60, 1280, 720, 1920, 1080, 900); CHECK(struck(3) && g_rm.small && !g_rm_trying, "small from the start: %s", fs_get(REC));
    frames(60, 1280, 720, 1920, 1080, 900); CHECK(struck(3), "the size of its targets does not take that back: %s", fs_get(REC));
    g_small = 0; s_start(3); frames(60, 1280, 720, 1920, 1080, 900); CHECK(now().pick >= 0 && !now().ntried && !g_rm.small, "large");
    g_small = 1; frames(3, 1280, 720, 1920, 1080, 900); CHECK(struck(3) && !(now().ok & 31), "seen later: %s", fs_get(REC));
    k = g_rm.k; g_small = 0; start(3); CHECK(g_rm.k != k && !g_rm.small, "the next start takes the next place: %s", fs_get(REC));
    s_start(3); frames(60, 1280, 720, 1920, 1080, 900); start(2); g_ups.own_w = 1920; g_ups.own_h = 1080; frames(60, 1440, 810, 1920, 1080, 900); start(3); CHECK(!g_rm_trying && g_rm.n == 1, "proven at two sizes");
    g_small = 1; g_ups.own_w = 1920; g_ups.own_h = 1080; frames(30, 1280, 720, 1920, 1080, 900); CHECK(struck(3), "a proven one: %s", fs_get(REC));
    /* nobody is asked where the scan-out has the size itself */
    clean(); image(1, 0); game(99, 0, 0, 0); g_small_asked = 0; start(3); g_ups.own_w = 1280; g_ups.own_h = 720; frames(60, 1280, 720, 0, 0, 900); CHECK(!g_small_asked && now().pick >= 0, "a smaller scan-out: %s", fs_get(REC));
    g_small = 0;
    /* a crash on trial is still a death */
    s_start(3); k = g_rm.k; frames(60, 1920, 1080, 0, 0, 40); fs_put(CRASH, "report"); start(3); CHECK(g_rm.k != k && rm_why(&g_rm.rec[0], k) == 1 << 3, "died in the menu: %s", fs_get(REC));
}
/* a record as the modes 1..3 leave it */
static int plain(void) { RmRec r = now(); int ok = !(r.ok & 48); for (int i = 0; i < r.ntried; i++) ok &= r.tried[i].why < 16; return ok; }
static void j_half(void)
{
    static const char *step = "1280x720 works, restart for 960x540", *not = "960x540 not possible, draws 1280x720", *works = "it works: the game draws 960x540", *trial = "testing, play on for about a minute";
    RmRec r;
#define AT(w, h) (size_at(VAR, 0) == (w) && size_at(VAR, 1) == (h))
    for (int m = 1; m <= 3; m++) { clean(); image(1, 0); game(VAR, 0, 0, 0); g_can = 1; start(m); play(100); start(m); play(100); CHECK(plain() && g_rm.want == m, "mode %d leaves no trace of half: %s", m, fs_get(REC)); }
    /* nothing known: 1280x720 first, then half, then proven */
    clean(); start(4); CHECK(AT(1280, 720) && g_rm_trying && row_ok(4, trial) && row_ok(3, "restart the game to use it"), "the first start: %s", fs_get(REC));
    play(60); r = now(); CHECK(r.pick == VAR && r.ok == (RM_ROOM | 1 << 3 | 1) && r.mode == 3 && row_ok(4, step), "it can be shown: %s", fs_get(REC));
    start(4); CHECK(AT(960, 540) && g_rm_trying && g_ups_auto && now().mode == 4 && row_ok(4, trial), "the second start: %s", fs_get(REC));
    CHECK(play(60) && now().ok == (RM_ROOM | 1 << 4 | 1 << 3 | 1) && row_ok(4, works), "works: %s", fs_get(REC));
    start(4); CHECK(AT(960, 540) && !g_rm_trying && row_ok(4, works), "proven"); play(60);
    g_round = 8; start(4); play(60); CHECK(g_ups.own_h == 544 && now().pick == VAR, "a game that rounds 540 up to 544"); g_round = 1;
    CHECK(rm_effect(4, 960, 544, 0, 0, 0) && !rm_effect(4, 1280, 720, 0, 0, 0), "the size");
    start(3); CHECK(AT(1280, 720) && !g_rm_trying, "and back to Performance"); play(60); start(0); CHECK(!touched() && row(0) == OPT_RM_OPEN, "off");
    /* the memory is not there: half is never asked for, start after start */
    clean(); g_can = 0; for (int i = 0; i < 4; i++) { start(4); CHECK(AT(1280, 720), "start %d", i); play(60); CHECK(row_ok(4, not) && plain(), "start %d: %s", i, fs_get(REC)); }
    CHECK(!opt_wants_restart((OptStat){ 0, not }) && opt_wants_restart((OptStat){ 0, step }), "only one of the two asks for a restart");
    /* it was there once and is not any more: this start dies, the next one is at 1280x720 for good */
    clean(); g_can = 1; start(3); play(60); CHECK(plain(), "Performance first");
    start(4); CHECK(AT(1280, 720) && !g_rm_trying && row_ok(4, trial), "a proven size, nothing known about half: %s", fs_get(REC)); play(60); CHECK(row_ok(4, step), "now known");
    start(4); CHECK(AT(960, 540), "half"); crashes = 1 << VAR; CHECK(!play(60), "dies"); crashes = 0;
    start(4); CHECK(AT(1280, 720) && !g_rm_trying && rm_why(g_rm.r, VAR) == 1 << 4 && row_ok(4, not), "after a death at half: %s", fs_get(REC)); play(60);
    CHECK(row_ok(4, not) && now().pick == VAR && (now().ok & (1 << 3)), "Performance stays proven: %s", fs_get(REC));
    start(4); CHECK(AT(1280, 720), "not again"); play(60);
    for (int m = 3; m >= 1; m--) { start(m); CHECK(size_at(VAR, 0) == g_rm_w[m], "mode %d is not touched by it", m); play(60); CHECK(now().ok >> m & 1, "mode %d", m); }
    /* hangs without a frame, and three starts closed early */
    clean(); start(4); play(60); start(4); CHECK(AT(960, 540), "half"); hangs = 1 << VAR; play(45); hangs = 0; start(4); CHECK(AT(1280, 720) && row_ok(4, not), "no frame: %s", fs_get(REC));
    clean(); start(4); play(60); for (int i = 0; i < 3; i++) { start(4); CHECK(AT(960, 540), "closed early, start %d", i); play(12); } start(4); CHECK(AT(1280, 720) && now().pick == VAR, "three times without a verdict: %s", fs_get(REC));
    /* it dies at 1280x720: the next place, never half */
    clean(); crashes = 1 << VAR; start(4); CHECK(!play(60), "dies"); start(4); CHECK(g_rm.k == MOVABS && size_at(MOVABS, 0) == 1280 && rm_why(g_rm.r, VAR) == 1 << 3, "the search goes on at 1280x720: %s", fs_get(REC)); crashes = 0;
    /* nothing works at all */
    clean(); game(99, 0, 0, 0); int n = 0; for (int i = 0; i < 12; i++) { start(4); n += touched(); g_ups.own_w = 1920; g_ups.own_h = 1080; g_tw = 1920; g_th = 1080; g_td = 900; for (int s = 0; s < 60; s++) sec(30); }
    CHECK(n == RM_MAX_TRIES && row_ok(4, "does not work in this game, set Off"), "%d starts, %s", n, fs_get(REC));
    /* the scene alone: frames of a 1080p scene have helper targets of the size, one of them with the most draws */
    for (int k = 0; k < 4; k++) {
        s_start(4); frames(60, 1280, 720, 1920, 1080, 900); CHECK(row_ok(4, step), "the scene alone can always be shown, also without memory: %s", fs_get(REC));
        start(4); g_ups.own_w = 1920; g_ups.own_h = 1080; CHECK(g_rm.mode == 4 && g_rm_trying, "half");
        g_tz = k == 0 ? 60 : k == 1 ? 300 : 0; g_sz = k == 0 ? 400 : k == 1 ? 63 : 0;
        if (k == 2) frames(200, 960, 540, 0, 0, 900);       /* no depth tested draws at all: says nothing */
        else if (k == 3) { g_tz = 64; frames(60, 976, 556, 1920, 1080, 128); }
        else frames(60, 960, 540, 1920, 1080, 900);
        g_tz = g_sz = 0;
        if (k == 0) { CHECK(!g_rm.result && now().pick >= 0 && now().ok == (RM_ROOM | 1 << 3 | 1) && row_ok(4, "no effect yet, restart to try again"), "helper targets are no success: %s", fs_get(REC)); start(4); CHECK(g_rm.mode == 3 && !g_rm_trying && row_ok(4, not), "back at 1280x720: %s", fs_get(REC)); }
        else if (k == 2) CHECK(g_rm.result < 0, "no scene, no verdict");
        else CHECK(g_rm.result == 1 && (now().ok & 1 << 4) && row_ok(4, works), "the scene has the size (%d): %s", k, fs_get(REC));
    }
    CHECK(rm_scene_half(960, 540, 63) == -1 && rm_scene_half(1920, 1080, 64) == 0 && rm_scene_half(977, 540, 900) == 0 && rm_scene_half(943, 540, 900) == 0 && rm_scene_half(960, 557, 900) == 0 && rm_scene_half(944, 524, 64) == 1, "the rule");
    /* Unreal: at once */
    for (int k = 0; k < 3; k++) {
        reader_image(); g_can = 0; start(4); CHECK(reads() == 50.0f && !g_ups_auto && row_ok(4, trial), "50 percent: %.1f", reads());
        if (k == 2) { CHECK(!uplay(60, 1 << 4, 0), "dies"); }
        else { g_sz = 500; g_tz = 40; uplay(60, 0, k); CHECK(g_rm.result == !k && row_ok(4, k ? "no effect yet, restart to try again" : works), "k %d: %s", k, fs_get(REC)); }
        g_sz = g_tz = 0; start(4);
        if (!k) CHECK(reads() == 50.0f && !g_rm_trying, "proven");
        else { CHECK(reads() == 66.666664f && row_ok(4, trial), "67 percent after it: %s", fs_get(REC)); uplay(60, 0, 0); CHECK((now().ok & (1 << 3)) && row_ok(4, not), "works: %s", fs_get(REC)); start(3); CHECK(reads() == 66.666664f && !g_rm_trying, "Performance proven"); }
    }
    clean(); image(1, 0); name16(0x3000, "r.ScreenPercentage"); rip(0x1000, "488d3d", DATA + 0x200); rip(0x1007, "488d35", 0x3000);
    start(4); float *v = unreal(); sec(30); CHECK(v[0] == 50.0f && rm_now() == 4 && row_ok(4, "it works: the game draws at 50 percent"), "the held variable: %.1f", v[0]);
    g_can = 0;
}
static float *keep(void)                              /* the code has asked for the variable once */
{
    float *v = unreal(); uintptr_t p = (uintptr_t)v; memcpy(g_img + DATA + 0x300, &p, 8); return v;
}
static float code_reads(void)                         /* the game's own load, patched or not */
{
    float v[2]; uintptr_t p;
    if (g_img[SITE + 1] == 0x8D) return reads();
    memcpy(&p, g_img + DATA + 0x300, 8); memcpy(v, (void *)p, 8); CHECK(v[0] == v[1], "both threads read the same");
    return v[0];
}
static int follow(int s, int deadly)                  /* the scene follows the code */
{
    for (int i = 0; i < s; i++) {
        const float q = code_reads();
        g_ups.own_w = 1920; g_ups.own_h = 1080; g_tw = 1920; g_th = 1080; g_td = 900; g_scene_w = (uint32_t)(19.2f * q + 0.5f); g_scene_h = (uint32_t)(10.8f * q + 0.5f);
        g_sz = 500; g_tz = 40;
        if (q != 90.0f && (deadly >> g_rm.mode & 1)) { fs_put(CRASH, "report"); g_sz = g_tz = 0; return 0; }
        sec(30);
    }
    g_sz = g_tz = 0;
    return 1;
}
static void k_live(void)
{
    static const float pct[5] = { 90.0f, 83.33333f, 75.0f, 66.666664f, 50.0f };
    static const char *soon = "changes in the running game", *trial = "testing, play on for about a minute", *works[5] = { "", "it works: the game draws 1600x900", "it works: the game draws 1440x810", "it works: the game draws 1280x720", "it works: the game draws 960x540" };
    static uint8_t img[sizeof(g_img)];
    float *v;
    for (int from = 0; from <= 3; from += 3) {        /* a start with the row off; a start whose code was changed */
        reader_image(); start(from); v = keep(); memcpy(img, g_img, sizeof(img)); follow(60, 0); CHECK(code_reads() == pct[from], "before: %.1f", code_reads());
        for (int m = 4; m >= 1; m--) {
            g_cfg.render_mode = m; if (m == g_rm.want) continue;
            if (g_us_by) CHECK(row_ok(m, soon), "mode %d: said at once", m);
            g_order[0] = 0; sec(30); CHECK(code_reads() != pct[m] && row_ok(m, soon), "mode %d: not before the row has stayed there", m);
            sec(30); CHECK(code_reads() == pct[m] && g_rm_trying == (m != from) && row_ok(m, m != from ? trial : works[m]) && now().mode == m && now().open == 0, "from %d, mode %d: %.1f %s", from, m, code_reads(), fs_get(REC));
            CHECK(g_us_by == (from ? 1 : 2) && (from ? strstr(g_order, "MI") && !strstr(g_order, "IM") : !g_mprotect && !touched_code()), "the mark first: %s", g_order);
            CHECK(v[0] == 90.0f && v[1] == 90.0f && !places() && !g_ups_auto, "the variable is the game's");
            follow(60, 0); CHECK(!g_rm_trying && row_ok(m, works[m]) && now().ok >> m & 1, "mode %d: %s", m, fs_get(REC));
        }
        g_cfg.render_mode = 2; sec(30); sec(30); CHECK(code_reads() == pct[2] && !g_rm_trying && row_ok(2, works[2]), "a proven one: at once");
        g_cfg.render_mode = 3; sec(30); g_cfg.render_mode = 4; sec(30); g_cfg.render_mode = 1; sec(30); CHECK(code_reads() == pct[2], "on the way to another mode"); sec(30); CHECK(code_reads() == pct[1], "there");
        g_cfg.render_mode = 0; CHECK(row_ok(0, soon), "off, too"); sec(30); sec(30); CHECK(code_reads() == 90.0f && now().open == -1 && row_ok(0, "") && !g_rm_trying && row(0) == OPT_RM_OPEN, "off: %.1f %s", code_reads(), fs_get(REC));
        if (!from) CHECK(!memcmp(img, g_img, sizeof(img)), "off: every byte is back");
        v[0] = v[1] = 80.0f; sec(30); CHECK(code_reads() == 80.0f, "off: the game's settings count again"); v[0] = v[1] = 90.0f; sec(30);
        fs_put(CRASH, "later"); start(1); CHECK(reads() == pct[1] && !g_rm_trying && now().ntried == 0, "a crash with the row off costs nothing: %s", fs_get(REC));
        CHECK(g_rm.n == 1, "one record for both ways");
    }
    /* a death: the mode it had then */
    for (int from = 0; from <= 3; from += 3) {
        reader_image(); start(3); keep(); follow(60, 0); start(from); keep(); follow(10, 0); g_cfg.render_mode = 4; CHECK(!follow(60, 1 << 4), "dies at half");
        start(4); CHECK(reads() == pct[3] && rm_why(g_rm.r, 0) == 1 << 4 && !g_rm_trying && row_ok(4, "960x540 not possible, draws 1280x720"), "half only: %s", fs_get(REC));
        keep(); follow(5, 0); g_cfg.render_mode = 0; sec(30); sec(30); g_cfg.render_mode = 4; sec(30); sec(30); CHECK(code_reads() == pct[3] && row_ok(4, "960x540 not possible, draws 1280x720"), "nor in the running game: %.1f", code_reads());
    }
    reader_image(); for (int m = 1; m <= 4; m++) { if (m == 3) start(0); start(m); uplay(60, 30, 0); }   /* off and on after two crashes */
    start(0); keep(); g_cfg.render_mode = 2; follow(5, 0); CHECK(code_reads() == 90.0f && !touched_code() && row_ok(2, "does not work in this game, set Off"), "dead at every size");
    /* closed soon after the change, before a verdict: no death */
    reader_image(); start(3); keep(); follow(60, 0); g_cfg.render_mode = 2; sec(30); sec(30); follow(3, 0); CHECK(g_rm_trying && now().seen == 1, "frames after the change: %s", fs_get(REC));
    start(2); CHECK(reads() == pct[2] && g_rm_trying && now().ntried == 0, "closed early: once more: %s", fs_get(REC));
    /* no effect */
    reader_image(); start(0); keep(); g_cfg.render_mode = 3; sec(30); sec(30); g_sz = 500; g_ups.own_w = 1920; g_ups.own_h = 1080; frames(60, 1920, 1080, 1920, 1080, 900); g_sz = 0; CHECK(g_rm.result == 0 && row_ok(3, "no effect so far, play on or set Off"), "no effect: %s", fs_get(REC));
    /* the pointer is not there yet, or leads to something else: nothing of the game is changed but the variable, as before */
    for (int k = 0; k < 4; k++) {
        reader_image(); start(0); v = unreal();
        uintptr_t p = k == 1 ? (uintptr_t)(g_img + HEAP + 0x108) : k == 2 ? 1u : k == 3 ? (uintptr_t)-64 : 0; memcpy(g_img + DATA + 0x300, &p, 8);
        g_cfg.render_mode = 3; sec(30); sec(30); uintptr_t q; memcpy(&q, g_img + DATA + 0x300, 8);
        CHECK(q == p && !touched_code() && v[0] == 67.0f && row(3) == OPT_RM_LIVE && !fs_find(REC), "k %d: held: %.1f", k, v[0]);
        q = (uintptr_t)v; memcpy(g_img + DATA + 0x300, &q, 8); for (int i = 0; i < 5; i++) sec(30); CHECK(g_us_by == 0 && v[0] == 67.0f, "k %d: and it stays with that", k);
        g_cfg.render_mode = 0; sec(30); CHECK(v[0] == 90.0f, "off");
    }
    /* no record */
    reader_image(); start(0); keep(); g_readonly = 1; g_cfg.render_mode = 3; for (int i = 0; i < 5; i++) sec(30); CHECK(code_reads() == 90.0f && !touched_code() && row_ok(3, "restart the game to use it"), "no record, no change"); g_readonly = 0;
    g_cfg.render_mode = 2; sec(30); sec(30); CHECK(code_reads() == pct[2], "later it can be written");
    /* the page closed after the start */
    reader_image(); start(3); keep(); follow(60, 0); g_refuse = 1; g_cfg.render_mode = 2; sec(30); sec(30); CHECK(reads() == pct[3] && now().open == -1 && row_ok(2, "restart the game to use it"), "a closed page: %s", fs_get(REC)); g_refuse = 0;
    /* a PS4 Pro, a flag file, another engine */
    reader_image(); start(0); keep(); g_is_neo = 1; g_cfg.render_mode = 3; sec(30); sec(30); CHECK(code_reads() == 90.0f && !g_modlists, "not on a Pro"); g_is_neo = 0;
    clean(); image(1, 0); game(VAR, 0, 0, 0); start(0); memcpy(img, g_img, sizeof(img)); g_cfg.render_mode = 3; for (int i = 0; i < 5; i++) sec(30);
    CHECK(!memcmp(img, g_img, sizeof(img)) && !g_mprotect && !g_writes && row_ok(3, "restart the game to use it"), "another engine: at the next start");
    start(3); play(60); g_cfg.render_mode = 1; sec(30); sec(30); CHECK(size_at(VAR, 0) == 1280 && row_ok(1, "restart the game to use it"), "and from a mode to another one");
}
/* mov rax, [ptr]; vmovss xmm0, [rax + 0x11cc]; vmovss xmm1, [r12 + 0x44]; vmulss xmm0, xmm0, [r12 + 0x40]; vmaxss; vminss; compare; store */
enum { PTR = DATA + 0x400, OBJ = HEAP + 0x4000 };
static void rate_site(size_t at, size_t ptr, const char *field)
{
    rip(at, "488b05", ptr); put(at + 60, "c5fa1080"); put(at + 64, field); put(at + 68, "c4c17a104c2444" "c4c17a59442440");
    rip(at + 83, "fa5f05", 0x3400); rip(at + 91, "fa5d05", 0x3404); put(at + 82, "c5"); put(at + 90, "c5");
    put(at + 98, "c5f82ec8" "7502" "7b34" "c4c17a11442444");
}
static void rate_image(void)
{
    clean(); image(1, 0); game(VAR, 0, 0, 0); put(0x3400, "cdcccc3d" "00008040");
    rate_site(0x2400, PTR, "cc110000"); rate_site(0x2600, PTR, "cc110000");
}
static volatile float *rate_object(float v) { uintptr_t p = (uintptr_t)(g_img + OBJ); memcpy(g_img + PTR, &p, 8); memcpy(g_img + OBJ + 0x11cc, &v, 4); return (volatile float *)(g_img + OBJ + 0x11cc); }
static void rate_play(int s, volatile float *v, int follows)
{
    for (int i = 0; i < s; i++) {
        const float q = follows ? *v : 1.0f;
        g_ups.own_w = 1920; g_ups.own_h = 1080; g_tw = 1920; g_th = 1080; g_td = 900; g_scene_w = (uint32_t)(1920 * q); g_scene_h = (uint32_t)(1080 * q);
        g_sz = 500; g_tz = 40; sec(30);
    }
    g_sz = g_tz = 0;
}
/* the open menu: Left / Right only pick a size. The first pick has the running game looked at, a second of rest or cross (g_cfg) gives it the size */
static void l_menu(void)
{
    static const char *look = "one moment, looking at the game", *pick = "changes in a moment", *off = "goes off in a moment", *soon = "changes in the running game";
    static uint8_t img[sizeof(g_img)];
    for (int k = 0; k < 4; k++) {   /* Unreal by its code, by its variable, a render rate, any other engine */
        volatile float *v = 0;
        if (k == 0) { reader_image(); start(0); keep(); }
        else if (k == 1) { reader_image(); start(0); v = unreal(); uintptr_t p = 0; memcpy(g_img + DATA + 0x300, &p, 8); }
        else if (k == 2) { rate_image(); start(0); v = rate_object(1.0f); }
        else { clean(); image(1, 0); game(VAR, 0, 0, 0); start(0); }
        for (int i = 0; i < 5; i++) sec(30);
        g_menu_open = 1; g_menu_edit.render_mode = 0; sec(30); CHECK(!g_modlists && row_ok(0, "") && !rm_waits(0), "engine %d: an open menu alone looks at nothing", k);
        memcpy(img, g_img, sizeof(img));
        g_menu_edit.render_mode = 3; CHECK(row_ok(3, look) && rm_waits(3) && rm_looks(3), "engine %d: picked", k);
        for (int i = 0; i < 9; i++) sec(30);
        CHECK(!memcmp(img, g_img, sizeof(img)) && !g_mprotect && !rm_now(), "engine %d: nothing is changed by a pick", k);
        if (k == 3) { CHECK(row_ok(3, "restart the game to use it") && !rm_waits(3), "any other engine: the next start"); g_menu_open = 0; continue; }
        CHECK(row_ok(3, pick) && rm_waits(3) && !rm_looks(3) && row_ok(0, "") && !rm_waits(0), "engine %d: the running game would take it", k);
        g_cfg.render_mode = 3; CHECK(!rm_waits(3), "in force"); if (k != 1) CHECK(row_ok(3, soon), "engine %d: said at once", k);
        sec(30); sec(30); CHECK(k == 0 ? code_reads() > 66.0f && code_reads() < 67.0f : k == 1 ? *v == 67.0f : *v == 0.6667f, "engine %d: cross gives it to the game", k);
        g_menu_edit.render_mode = 1; CHECK(row_ok(1, pick) && rm_waits(1), "engine %d: another one", k); for (int i = 0; i < 5; i++) sec(30);
        CHECK(k == 0 ? code_reads() < 67.0f : k == 1 ? *v == 67.0f : *v == 0.6667f, "engine %d: it keeps the first one", k);
        g_menu_edit.render_mode = 0; CHECK(row_ok(0, off) && rm_waits(0), "engine %d: off is picked too", k); sec(30); sec(30); CHECK(rm_now() == 3, "engine %d: still on", k);
        g_cfg.render_mode = 0; sec(30); sec(30); CHECK(k == 0 ? code_reads() == 90.0f : k == 1 ? *v == 90.0f : *v == 1.0f, "engine %d: off", k); CHECK(row_ok(0, "") && !rm_waits(0), "engine %d", k);
        g_menu_open = 0;
    }
}
static void l_rate(void)
{
    static const float rate[5] = { 1.0f, 0.8334f, 0.75f, 0.6667f, 0.5f };
    static const char *works[5] = { "", "it works: the game draws 1600x900", "it works: the game draws 1440x810", "it works: the game draws 1280x720", "it works: the game draws 960x540" };
    volatile float *v;
    for (int m = 1; m <= 4; m++) {   /* chosen before the start: the object is made while the game loads */
        rate_image(); start(m); CHECK(!touched() && g_rm.k == 0 && g_rm_trying && !g_ups_auto && g_rs.c[0].kind == RS_RATE && now().open == 0, "mode %d: on trial, nothing written: %s", m, fs_get(REC));
        for (int i = 0; i < 5; i++) sec(30);
        CHECK(!touched(), "no object yet"); v = rate_object(1.0f); sec(30); CHECK(*v == rate[m] && !touched_code() && !places(), "mode %d: %.4f", m, *v); CHECK(rm_now() == m, "mode %d, on trial: upscale.h is told %d", m, rm_now());
        rate_play(60, v, 1); CHECK(row_ok(m, works[m]) && !g_rm_trying && now().ok >> m & 1, "mode %d: %s", m, fs_get(REC));
        start(m); CHECK(!g_rm_trying && g_rm.n == 1, "proven");
    }
    rate_image(); start(0); v = rate_object(1.0f); for (int i = 0; i < 5; i++) sec(30); CHECK(*v == 1.0f && !g_modlists && !rm_now(), "off: not even searched");
    for (int m = 3; m >= 0; m--) { g_cfg.render_mode = m; sec(30); if (m < 3) CHECK(*v != rate[m] && row_ok(m, "changes in the running game"), "mode %d: said, not yet done", m); sec(30); CHECK(rm_now() == m, "live, mode %d: upscale.h is told %d", m, rm_now()); CHECK(*v == rate[m] && now().open == (m ? 0 : -1), "live, mode %d: %.4f", m, *v); if (m) { rate_play(60, v, 1); CHECK(row_ok(m, works[m]), "works: %s", fs_get(REC)); } }
    CHECK(!touched_code() && !places() && row_ok(0, ""), "off");
    g_cfg.render_mode = 3; sec(30); sec(30); *v = 0.9f; sec(30); CHECK(*v == 0.9f * 0.6667f, "the player's own setting counts: %.4f", *v); g_cfg.render_mode = 0; sec(30); sec(30); CHECK(*v == 0.9f, "and comes back: %.4f", *v);
    *v = 1.0f; g_cfg.render_mode = 2; sec(30); sec(30); fs_put(CRASH, "report"); start(2); CHECK(now().pick == 0 && g_rm.k == 0, "a proven one, one crash: %s", fs_get(REC));
    /* the targets do not follow: the game's own rate again */
    rate_image(); start(3); v = rate_object(1.0f); rate_play(60, v, 0); CHECK(!rm_now() && g_rm.result == 0 && *v == 0.6667f && row_ok(3, "no effect so far, play on or set Off") && !now().ntried, "no effect: %.3f %s", *v, fs_get(REC));
    for (int i = 0; i < 4; i++) { start(3); v = rate_object(1.0f); rate_play(45, v, 0); CHECK(*v == 0.6667f && g_rm.k == 0 && g_rm.result == 0, "closed in a menu with a scene in it: tried again, %s", fs_get(REC)); }
    rate_play(60, v, 1); CHECK(row_ok(3, works[3]) && (now().ok & 9) == 9, "the scene behind that menu: %s", fs_get(REC));
    /* something else behind the pointer */
    for (int k = 0; k < 3; k++) { rate_image(); start(3); v = rate_object(k == 0 ? 0.0f : k == 1 ? 100.0f : -1.0f); float w = *v; for (int i = 0; i < 5; i++) sec(30); CHECK(*v == w, "k %d: no rate, not written", k); }
    /* the code of a real game between the pointer and the rate: branches, other fields of the object */
    rate_image(); for (size_t at = 0x2400; at <= 0x2600; at += 0x200) put(at + 7, "41807c245c00" "b101" "750e" "488b8858140000" "83791c02" "0f94c1" "488b5008" "488b5228" "0fb6f2" "39f1");
    start(3); CHECK(g_rs.c[0].kind == RS_RATE && g_rr.n == 2 && !g_rr.other, "a real shape");
    /* a part of the shape is missing, or the places disagree: the 1920x1080 places as before */
    for (int k = 0; k < 14; k++) {
        rate_image();
        if (k > 8) for (size_t at = 0x2420; at <= 0x2620; at += 0x200)   /* the pointer is another function's; the register has something else, by a move, a call, on one of two ways; unknown code */
            put(at, k == 9 ? "c3554889e5" : k == 10 ? "4889f0" : k == 11 ? "e800000000" : k == 12 ? "7403" "4889f0" : "d6");
        if (k == 0) put(0x3400, "0000003f" "0000803e"); else if (k == 1) { put(0x2400 + 98, "90909090"); put(0x2600 + 98, "90909090"); }
        else if (k == 2) { put(0x2400 + 106, "90909090909090"); put(0x2600 + 106, "90909090909090"); } else if (k == 3) { put(0x2400 + 75, "90909090909090"); put(0x2600 + 75, "90909090909090"); }
        else if (k == 4) put(0x2600 + 64, "d0110000"); else if (k == 5) rip(0x2600, "488b05", PTR + 8); else if (k == 6) rip(0x2600, "488b0d", PTR);
        else if (k == 7) { put(0x2400 + 60, "90909090"); put(0x2600 + 60, "90909090"); } else if (k == 8) { rip(0x2400 + 91, "fa5f05", 0x3404); rip(0x2600 + 91, "fa5f05", 0x3404); put(0x2400 + 90, "c5"); put(0x2600 + 90, "c5"); }
        start(3); CHECK(g_rm.k == VAR && size_at(VAR, 0) == 1280 && g_us_by == 0, "k %d: not a rate", k);
    }
}
/* a game with a list of ratios: two passes and the maker of the targets, the start-up, the place where the settings are applied */
enum { OVER = 0x3400, UNDER = 0x3440, COPY = DATA + 0x600, PASS = 0x2400, MAKER = 0x2600, PASS2 = 0x2700, BOOT = 0x2800, PUT = 0x2A00 };
static void rip2(size_t at, const char *op, size_t to) { put(at, op); int32_t d = (int32_t)(to - (at + 6)); memcpy(g_clean + at + 2, &d, 4); }   /* without REX */
static void ratio_list(size_t at, const char *hex) { for (int i = 0; hex[i]; i++) { g_clean[at + 4 * (size_t)i] = (uint8_t)(hex[i] - '0'); memset(g_clean + at + 4 * (size_t)i + 1, 0, 3); } }
static void ratio_site(size_t at, const char *load) { put(at, load); put(at + 6, "448bb3bc010000" "ffc8" "41d3fe" "83f80f" "732f" "4898"); rip(at + 25, "488d0d", OVER); rip(at + 32, "488d15", UNDER); put(at + 39, "8b0c81" "8b3482" "440faff1" "4489f0" "99" "f7fe"); }
static void ratio_image(void)
{
    clean(); image(1, 0); game(VAR, 0, 0, 0); ratio_list(OVER, "123457911115372"); ratio_list(UNDER, "234568911112424");
    ratio_site(PASS, "8b833c010000"); ratio_site(MAKER, "8b803c010000"); ratio_site(PASS2, "8b833c010000");
    rip2(BOOT, "8b15", COPY); put(BOOT + 6, "be01000000" "bf01000000" "ffca" "83fa0e" "7717" "4863d2"); rip(BOOT + 26, "488d35", OVER); rip(BOOT + 33, "488d3d", UNDER);
    put(BOOT + 40, "8b3496" "8b3c97" "0fafc6" "0fafce" "4c8da424f0020000" "c5fc57c0" "488db424e0020000" "4531ed" "99" "f7ff"); rip2(BOOT + 78, "8905", COPY + 12); put(BOOT + 84, "89c8" "99" "f7ff");   /* width and height */
    put(PUT, "418b84243c010000"); rip2(PUT + 8, "8905", COPY); put(PUT + 14, "418b8424d4010000");
}
static int ratio_now(void)   /* what the game computes with: 0 = its own size, -1 = the two disagree */
{
    static const uint8_t set[8] = { 0x41, 0xC7, 0x84, 0x24, 0x3C, 1, 0, 0 };
    const int in = !memcmp(g_img + PUT, set, 8) && g_img[PUT + 12] == 0x66 && g_img[PUT + 13] == 0x90 ? (int)rs_u32(g_img + PUT + 8) : 0, at = g_img[BOOT] == 0xBA && g_img[BOOT + 5] == 0x90 ? (int)rs_u32(g_img + BOOT + 1) : 0;
    if (!in && !at && (memcmp(g_img + PUT, g_clean + PUT, 14) || memcmp(g_img + BOOT, g_clean + BOOT, 6))) return -1;
    return in == at ? in : -1;
}
static void ratio_play(int s, int follows)
{
    const int k = follows ? ratio_now() : 0;
    const uint32_t a = k > 0 ? g_img[OVER + 4 * (k - 1)] : 1, b = k > 0 ? g_img[UNDER + 4 * (k - 1)] : 1;
    for (int i = 0; i < s; i++) {
        g_ups.own_w = 1920; g_ups.own_h = 1080; g_tw = 1920; g_th = 1080; g_td = 900; g_scene_w = 1920 * a / b; g_scene_h = 1080 * a / b;
        g_sz = 500; g_tz = 40; sec(30);
    }
    g_sz = g_tz = 0;
}
static void l_ratio(void)
{
    static const int number[5] = { 0, 5, 3, 2, 1 };
    static const char *works[5] = { "", "it works: the game draws 1600x900", "it works: the game draws 1440x810", "it works: the game draws 1280x720", "it works: the game draws 960x540" };
    for (int m = 1; m <= 4; m++) {
        ratio_image(); start(m);
        CHECK(ratio_now() == number[m] && !places() && !g_ups_auto && g_rs.n == 1 && g_rs.c[0].kind == RS_RATIO && g_rm_trying && now().open == 0 && !strncmp(g_order, "MI", 2), "mode %d: %d %s %s", m, ratio_now(), g_order, fs_get(REC));
        CHECK(memcmp(g_img + PUT + 14, g_clean + PUT + 14, 64) == 0 && memcmp(g_img + BOOT + 6, g_clean + BOOT + 6, 64) == 0, "nothing behind them");
        ratio_play(60, 1); CHECK(row_ok(m, works[m]) && !g_rm_trying && (now().ok >> m & 1), "mode %d: %s", m, fs_get(REC));
        start(m); CHECK(!g_rm_trying && ratio_now() == number[m] && row(m) == OPT_RM_ON, "proven");
        g_cfg.render_mode = m == 1 ? 2 : 1; sec(30); sec(30); CHECK(ratio_now() == number[m] && row_ok(g_cfg.render_mode, "restart the game to use it"), "another one is for the next start");
        start(0); CHECK(!touched(), "off: as it was");
    }
    ratio_image(); start(0); ratio_play(5, 1); g_cfg.render_mode = 3; for (int i = 0; i < 5; i++) sec(30); CHECK(!touched() && row_ok(3, "restart the game to use it"), "chosen in the game: the next start");
    /* no effect, a death, a page that does not open: the first one or the second one */
    ratio_image(); start(3); ratio_play(60, 0); CHECK(g_rm.result == 0 && row_ok(3, "no effect so far, play on or set Off"), "no effect: %s", fs_get(REC)); start(3); CHECK(ratio_now() == 2 && !now().ntried, "tried again");
    ratio_image(); start(3); ratio_play(10, 1); fs_put(CRASH, "report"); start(3); CHECK(!touched() && row_ok(3, "not at this size, choose another one"), "one death: %s", fs_get(REC)); start(1); CHECK(ratio_now() == 5, "another size");
    for (int k = 1; k <= 2; k++) { ratio_image(); g_refuse_from = k; start(3); g_refuse_from = 0; CHECK(ratio_now() == 0 && !places() && g_rm.k < 0 && now().open == -1 && !now().ntried && !g_rm_trying, "page %d does not open: all or nothing, %s", k, fs_get(REC)); start(3); CHECK(ratio_now() == 2, "the next start tries again"); }
    /* something is missing, there twice, or used by others as well: the 1920x1080 places as before */
    for (int k = 0; k < 19; k++) {
        ratio_image();
        if (k == 0) ratio_list(OVER, "123497911115372"); else if (k == 1) ratio_site(PASS, "8b8340010000"); else if (k == 2) { rip2(PASS2, "8b05", COPY); }
        else if (k == 3) rip2(0x2C00, "8b0d", COPY); else if (k == 4) put(PUT + 0x30, "ebd6"); else if (k == 5) put(PUT + 14, "89c1909090909090");
        else if (k == 6) { put(PASS, "909090909090"); put(MAKER + 25, "90909090909090"); put(PASS2 + 25, "90909090909090"); } else if (k == 7) put(PUT + 8, "909090909090");
        else if (k == 8) { put(0x2B00, "418b84243c010000"); rip2(0x2B08, "8905", COPY); put(0x2B0E, "418b8424d4010000"); } else if (k == 9) put(PASS2 + 13, "9090");
        else if (k == 10) put(PUT, "418b842440010000"); else if (k == 11) { put(0x2C00, "0f8400000000"); int32_t d = PUT + 8 - 0x2C06; memcpy(g_clean + 0x2C02, &d, 4); }
        else if (k == 12) { rip(PASS2 + 25, "488d0d", OVER + 0x100); rip(PASS2 + 32, "488d15", UNDER + 0x100); memcpy(g_clean + OVER + 0x100, g_clean + OVER, 0x80); }
        else if (k == 13) put(BOOT + 26, "90909090909090");
        else if (k == 15 || k == 16) { put(PUT, k == 15 ? "488b833c010000" : "668b833c010000"); rip2(PUT + 7, "8905", COPY); put(PUT + 13, "8b83d4010000" "90"); }   /* it writes 64 bits, or 16 */
        else if (k == 17) {   /* a second start-up with a copy of its own, the one that is written */
            memcpy(g_clean + 0x2C00, g_clean + BOOT, 90); rip2(0x2C00, "8b15", COPY + 0x20); rip(0x2C00 + 26, "488d35", OVER); rip(0x2C00 + 33, "488d3d", UNDER); rip2(0x2C00 + 78, "8905", COPY + 0x2C); rip2(PUT + 8, "8905", COPY + 0x20);
        }
        else if (k == 14) { put(MAKER + 25, "90909090909090"); put(PASS2 + 25, "90909090909090"); put(PASS + 55, "89c8" "99" "f7fe"); }   /* one place with two divisions is one place */
        else { put(0x2C00, "c705"); int32_t d = COPY - 0x2C0A; memcpy(g_clean + 0x2C02, &d, 4); }
        start(3); CHECK(g_rm.k == VAR && size_at(VAR, 0) == 1280 && !memcmp(g_img + PUT, g_clean + PUT, 14) && !memcmp(g_img + BOOT, g_clean + BOOT, 6), "k %d: not this engine", k);
    }
    /* the other order of the two lists, ja and jae, and a lea of another list in the game */
    ratio_image(); for (int i = 0; i < 3; i++) { size_t at = i == 0 ? PASS : i == 1 ? MAKER : PASS2; rip(at + 25, "488d0d", UNDER); rip(at + 32, "488d15", OVER); }
    ratio_site(0x2D00, "8b833c010000"); rip(0x2D00 + 25, "488d0d", 0x3600); rip(0x2D00 + 32, "488d15", 0x3640); start(3); CHECK(ratio_now() == 2, "the other order: %d", ratio_now());
}
/* UNSCALE: a start that draws at 1280x720 for certain tells upscale.h; a scaler it cannot undo is remembered behind "end" */
static void l_scaler(void)
{
    g_uns_auto = 0; g_uns_verdict = 0;
    ratio_image(); start(3); CHECK(!g_uns_auto && !now().foreign, "on trial: not yet"); ratio_play(60, 1);
    for (int m = 1; m <= 4; m++) { start(m); CHECK(g_uns_auto == (m == 3), "mode %d: %d, %s", m, g_uns_auto, fs_get(REC)); if (m != 3) { ratio_image(); start(3); ratio_play(60, 1); } g_uns_auto = 0; }
    g_uns_auto = 0; start(3); CHECK(g_uns_auto && strstr(fs_get(REC), " end counts\n"), "proven: %s", fs_get(REC));
    g_uns_verdict = 1; ratio_play(5, 1); CHECK(!now().foreign, "the known scaler");
    g_uns_verdict = 2; ratio_play(5, 1); CHECK(now().foreign && strstr(fs_get(REC), " end scaler counts\n") && now().pick == 0 && (now().ok & 8), "another one: %s", fs_get(REC));
    g_uns_auto = g_uns_verdict = 0; start(3); CHECK(!g_uns_auto && ratio_now() == 2 && row(3) == OPT_RM_ON && now().foreign, "the next start draws small and leaves the picture alone: %s", fs_get(REC));
    { char *w = strstr(fs_get(REC), " scaler"); CHECK(w != NULL, "there"); if (w) memcpy(w, "       ", 7); } start(3); CHECK(g_uns_auto && !now().foreign && now().pick == 0, "the word taken out by hand: %s", fs_get(REC));
    g_uns_auto = 0; reader_image(); start(3); unreal(); uplay(60, 0, 0); start(3); CHECK(!g_rm_trying && row(3) == OPT_RM_ON && !g_uns_auto, "a proven percentage gives no 1280x720");
    g_uns_auto = 0; g_uns_verdict = 0;
}
/* the file of the places: the next start knows them and does the same; anything that does not fit is searched anew */
#define PLACES LOG_DIR "/rplace-TITLE00001.bin"
static void places_image(int k) { if (k == 0) { clean(); image(1, 0); game(VAR, 0, 0, 0); } else if (k == 1) rate_image(); else if (k == 2) ratio_image(); else reader_image(); }
static void l_places(void)
{
    static const int kind[4] = { RS_DATA, RS_RATE, RS_RATIO, RS_READER };
    static uint8_t first[sizeof(g_img)];
    static F file;
    for (int k = 0; k < 4; k++) {
        places_image(k); start(3); memcpy(first, g_img, sizeof(first));
        const RsList was = g_rs; const uint32_t list = now().list; const int st = g_rm.st, at = g_rm.k;
        CHECK(!g_rp_kind && fs_find(PLACES), "kind %d: searched, written", k);
        for (int i = 0; i < 2; i++) { sceKernelUnlink(REC); start(3); CHECK(g_rp_kind == kind[k] && !memcmp(first, g_img, sizeof(first)) && !memcmp(&was, &g_rs, sizeof(was)) && now().list == list && g_rm.n == 1 && g_rm.k == at && g_rm.st == st, "kind %d: known, the same start", k); }
        file = *fs_find(PLACES);
        /* every byte and every length */
        for (long i = 0; i < file.n; i++) for (int cut = 0; cut < 2; cut++) {
            F *f = fs_find(PLACES); memcpy(f->data, file.data, sizeof(file.data)); f->n = cut ? i : file.n; if (!cut) f->data[i] ^= 0x10;
            sceKernelUnlink(REC); start(3); CHECK(!g_rp_kind && !memcmp(first, g_img, sizeof(first)), "kind %d: byte %ld, cut %d", k, i, cut);
            if (bad > 5) return;
        }
        /* another version of the game */
        g_clean[0x700] ^= 1; start(3); CHECK(!g_rp_kind, "kind %d: other code", k); start(3); CHECK(g_rp_kind == kind[k], "known again");
        /* and the bytes at the places are looked at once more */
        if (k == 0 || k == 2) {
            const size_t place = k ? PUT + 15 : 0x20C;
            g_clean[place] ^= 1; start(3); const uint32_t id = g_rp_id;
            g_clean[place] ^= 1; start(3); CHECK(!g_rp_kind, "back"); g_clean[place] ^= 1;
            memcpy(&g_rp, fs_find(PLACES)->data, (size_t)fs_find(PLACES)->n); g_rp.id = id; g_rp.sum = rp_sum(); memcpy(fs_find(PLACES)->data, &g_rp, g_rp.size);
            start(3); CHECK(!g_rp_kind, "kind %d: another byte at a place", k); g_clean[place] ^= 1;
        }
        /* no disk; the flag file neither reads nor writes it */
        sceKernelUnlink(PLACES); sceKernelUnlink(REC); fs_put(LOG_DIR "/render_scale", "scan"); start(3); CHECK(!g_rp_kind && !fs_find(PLACES), "kind %d: the flag file", k); sceKernelUnlink(LOG_DIR "/render_scale");
        g_readonly = 1; start(3); CHECK(!g_rp_kind && !fs_find(PLACES), "no disk"); g_readonly = 0;
    }
    /* chosen in the running game: known there as well */
    reader_image(); start(3); sceKernelUnlink(REC); start(0); CHECK(!g_rs_ue_done, "off: nothing is read"); keep(); g_cfg.render_mode = 3; sec(30); sec(30); CHECK(g_rp_kind == RS_READER && g_us.n && g_us_by == 2 && code_reads() == 66.666664f, "live: known, %d %.1f", g_us_by, code_reads());
}
/* an engine that changes the rate it is given: rounded in steps, to the nearest or down, at once or later; or its own again, always */
static void l_rounding(void)
{
    static const float rate[5] = { 1.0f, 0.8334f, 0.75f, 0.6667f, 0.5f }, step[4] = { 0.01f, 0.05f, 0.1f, 0.1f };
    for (int e = 0; e < 4; e++) for (int m = 1; m <= 4; m++) for (int own = 0; own < 2; own++) for (int late = 0; late < (e < 2 ? 2 : 1); late++) {   /* a tenth that comes later cannot be told from the player */
        const float mine = own ? 0.9f : 1.0f;
        rate_image(); start(m); volatile float *v = rate_object(mine); int writes = 0;
        for (int i = 0; i < 60; i++) {
            const float was = *v; sec(30); writes += *v != was;
            if (!late || i > 20) *v = floorf(*v / step[e] + (e == 3 ? 0.01f : 0.5f)) * step[e];
            CHECK(fabsf(*v - mine * rate[m]) <= step[e], "steps of %.2f, mode %d, second %d: %.3f", step[e], m, i, *v);
        }
        CHECK(writes == 1 && g_rr_own == mine, "steps of %.2f, mode %d: written %d times, its own %.3f", step[e], m, writes, g_rr_own);
        g_cfg.render_mode = 0; sec(30); sec(30); CHECK(*v == mine, "steps of %.2f, mode %d: off gives %.3f", step[e], m, *v);
    }
    for (int m = 1; m <= 3; m += 2) for (int own = 0; own < 2; own++) {   /* its own again every time; steps of a half */
        rate_image(); start(m); volatile float *v = rate_object(1.0f); int writes = 0;
        for (int i = 0; i < 30; i++) { const float was = *v; sec(30); writes += *v != was; *v = own ? 1.0f : floorf(*v * 2.0f + 0.5f) * 0.5f; }
        CHECK(writes <= 4 && *v == 1.0f, "mode %d: left alone after %d writes, at %.2f", m, writes, *v);
        sec(30); CHECK(*v == 1.0f && !rm_now(), "and it stays, nothing to sharpen: %d", rm_now());
        CHECK(row(m) == OPT_RM_BACK && row_ok(m, "the game changes it back, try another"), "mode %d: the row says so, %d", m, row(m));
        const float before = *v; sec(30); CHECK(*v == before && row(0) != OPT_RM_BACK, "nothing by itself");
        g_cfg.render_mode = 2; sec(30); sec(30); sec(30);   /* another choice: written again, and this time the game keeps it */
        CHECK(fabsf(*v - 0.75f) < 0.001f && row(2) != OPT_RM_BACK && g_rr_own == 1.0f, "mode %d: another choice starts again: %.3f, row %d", m, *v, row(2));
        for (int i = 0; i < 9; i++) { sec(30); *v = 1.0f; } CHECK(row(2) == OPT_RM_BACK && *v == 1.0f, "and ends again");
        g_cfg.render_mode = 0; sec(30); sec(30); CHECK(*v == 1.0f && row(0) == OPT_RM_OPEN, "off: %d", row(0));
    }
}
/* a flat menu, a menu with a scene in it, the scene: what the row says, and what is kept */
static void l_menus(void)
{
    /* review 4 (11 b): the size is in the game's code all the same and the start goes on looking, so no "does not work" */
    static const char *yes = "it works: the game draws 1280x720", *no = "no effect so far, play on or set Off", *test = "testing, play on for about a minute";
    for (int e = 0; e < 3; e++) {
        if (e == 0) reader_image(); else if (e == 1) rate_image(); else ratio_image();
        for (int i = 0; i < 4; i++) {
            start(3); if (e == 1) rate_object(1.0f);
            g_ups.own_w = 1920; g_ups.own_h = 1080; frames(50, 1920, 1080, 0, 0, 40); CHECK(row_ok(3, test) && g_rm_trying, "engine %d, a flat menu does not say that it works: %s", e, fs_get(REC));
            if (i & 1) { frames(30, 1920, 1080, 1920, 1080, 900); CHECK(row_ok(3, no) && !now().ntried, "engine %d, a menu with a scene in it: %s", e, fs_get(REC)); }
        }
        frames(60, 1920, 1080, 1280, 720, 900); CHECK(row_ok(3, yes) && (now().ok & 9) == 9 && !g_rm_trying, "engine %d, the scene: %s", e, fs_get(REC));
        start(3); frames(50, 1920, 1080, 0, 0, 40); CHECK(row_ok(3, yes) && !g_rm_trying, "engine %d, proven", e);
    }
}
/* menu_restart.h: the player wants the new start */
static void l_wanted(void)
{
    rate_image();
    for (int i = 0; i < 5; i++) { start(3); CHECK(g_rm.k == 0 && g_rm_trying, "restart %d", i); if (i & 1) sec(30); if (i & 2) for (int s = 0; s < 6; s++) sec(30); rm_wanted(1); CHECK(now().open == -1 && !now().ntried && !now().again, "wanted: %s", fs_get(REC)); }
    start(3); rm_wanted(1); rm_wanted(0); CHECK(now().open == 0, "refused: the start goes on, on trial: %s", fs_get(REC));
    start(3); CHECK(g_rm.k == 0 && now().again == 1, "and ends before the first frame: once more: %s", fs_get(REC));
    start(3); CHECK(!touched() && g_rm.k < 0 && now().ntried == 1, "and again: %s", fs_get(REC));
    rate_image(); start(3); volatile float *v = rate_object(1.0f); rate_play(60, v, 1); rm_wanted(1); start(3); CHECK(!g_rm_trying && g_rm.k == 0, "a proven one stays proven: %s", fs_get(REC));
    rate_image(); start(0); rm_wanted(1); rm_wanted(0); CHECK(!g_writes, "off: no record");
}
/* the check of the file: any byte of a large game, the order, the segments, a place outside */
static void l_file(void)
{
    static uint8_t big[0x100010];
    srand(3); for (size_t i = 0; i < sizeof(big); i++) big[i] = (uint8_t)rand();
    const uint32_t h = rp_code(big, sizeof(big));
    for (int i = 0; i < 300 && bad < 5; i++) { const size_t at = ((size_t)rand() << 12 ^ (size_t)rand()) % sizeof(big); const uint8_t x = (uint8_t)(1 + rand() % 255); big[at] ^= x; CHECK(rp_code(big, sizeof(big)) != h, "byte 0x%zx", at); big[at] ^= x; }
    uint8_t t[16]; memcpy(t, big + 0x8000, 16); memcpy(big + 0x8000, big + 0x9000, 16); memcpy(big + 0x9000, t, 16); CHECK(rp_code(big, sizeof(big)) != h, "two pieces changed places");
    memcpy(big + 0x9000, big + 0x8000, 16); memcpy(big + 0x8000, t, 16); CHECK(rp_code(big, sizeof(big)) == h && rp_code(big, sizeof(big) - 1) != h, "the same again, and a shorter one");
    reader_image(); start(3); start(3); CHECK(g_rp_kind == RS_READER, "known");
    g_data_len -= 0x10; start(3); CHECK(!g_rp_kind, "another segment"); g_data_len += 0x10; start(3); start(3); CHECK(g_rp_kind == RS_READER, "known again");
    for (int k = 0; k < 2; k++) {
        F *f = fs_find(PLACES); memcpy(&g_rp, f->data, (size_t)f->n);
        if (k) g_rp.us.keep[0] += 0x4000000; else g_rp.us.room -= 0x4000000;
        g_rp.sum = rp_sum(); memcpy(f->data, &g_rp, g_rp.size); sceKernelUnlink(REC); start(3); CHECK(!g_rp_kind && reads() == 66.666664f, "a place outside the game");
    }
}
static int rm_taken(uint32_t rows) { for (int i = 0; i < RM_NTAKEN; i++) if (g_rm_taken[i] == rows) return 1; return 0; }
static void m_shares(void)
{
    static const uint16_t base[5][2] = { { 0, 0 }, { 1600, 900 }, { 1440, 810 }, { 1280, 720 }, { 960, 540 } }; static const uint8_t pct[5] = { 0, 83, 75, 67, 50 };
    static const struct { RmFull f; uint16_t s[4][2]; const char *row; } c[] = {
        { { 3840, 2160, 3840, 2160 }, { { 3200, 1800 }, { 2880, 1620 }, { 2560, 1440 }, { 1920, 1080 } }, "2560x1440 -> 4K" },
        { { 2560, 1440, 2560, 1440 }, { { 2240, 1260 }, { 1920, 1080 }, { 1600, 900 }, { 1280, 720 } }, "1600x900 -> 2560x1440" },
        { { 3200, 1800, 3200, 1800 }, { { 2560, 1440 }, { 2240, 1260 }, { 1920, 1080 }, { 1600, 900 } }, "1920x1080 -> 3200x1800" },
        { { 2880, 1620, 2880, 1620 }, { { 2560, 1440 }, { 2240, 1260 }, { 1920, 1080 }, { 1600, 900 } }, "1920x1080 -> 2880x1620" },
        { { 3360, 1890, 3360, 1890 }, { { 2880, 1620 }, { 2560, 1440 }, { 2240, 1260 }, { 1600, 900 } }, "2240x1260 -> 3360x1890" },
        { { 3840, 2160, 2560, 1440 }, { { 2240, 1260 }, { 1920, 1080 }, { 1600, 900 }, { 1280, 720 } }, "1600x900 -> 4K" },        /* the game scales up itself */
        { { 3840, 2160, 1920, 2160 }, { { 1600, 1800 }, { 1440, 1620 }, { 1280, 1440 }, { 960, 1080 } }, "1280x1440 -> 4K" },        /* checkerboard */
        { { 3200, 1800, 1600, 1800 }, { { 1280, 1440 }, { 1120, 1260 }, { 960, 1080 }, { 800, 900 } }, "960x1080 -> 3200x1800" },
        { { 1920, 1080, 1920, 1080 }, { { 1600, 900 }, { 1440, 810 }, { 1280, 720 }, { 960, 540 } }, "" } };
    static const uint8_t num[5] = { 0, 5, 3, 2, 1 }, den[5] = { 1, 6, 4, 3, 2 };
    char t[40];
    for (int m = 0; m <= 4; m++) CHECK(g_rm_w[m] == base[m][0] && g_rm_h[m] == base[m][1] && g_rm_pct[m] == pct[m], "the table before anything has asked, mode %d", m);
    for (uint32_t i = 0; i < sizeof(c) / sizeof(c[0]); i++) {
        rm_sizes(&c[i].f); const int wide = c[i].f.w * 9u == c[i].f.h * 16u;
        for (int m = 1; m <= 4; m++) {
            const uint32_t w = g_rm_w[m], h = g_rm_h[m]; const float share = (float)c[i].f.h * num[m] / den[m];
            CHECK(w == c[i].s[m - 1][0] && h == c[i].s[m - 1][1], "%ux%u, mode %d: %ux%u", c[i].f.w, c[i].f.h, m, w, h);
            /* 16:9 to the pixel was the whole rule once. A Pro refused 1696x954, 2144x1206 and 2400x1350 all the same (players' logs, beta 2) */
            const int seen = c[i].f.h == 1080u || rm_taken(h);
            CHECK(seen && w % 8u == 0 && h - share <= 120.0f && share - h <= 120.0f && w < c[i].f.w && h < c[i].f.h && (!wide || w * 9u == h * 16u) && (m == 1 || h < g_rm_h[m - 1]), "%ux%u, mode %d: a size VideoOut takes, %ux%u", c[i].f.w, c[i].f.h, m, w, h);
            CHECK(c[i].f.h == c[i].f.so_h ? g_rm_pct[m] == pct[m] : g_rm_pct[m] < pct[m], "%u%%", g_rm_pct[m]);
            for (int boot = 0; boot <= 4; boot++) { rm_words(t, sizeof(t), m, boot); CHECK(strlen(t) <= 38 && !!t[0] == !!c[i].row[0], "\"%s\"", t); }
        }
        rm_pair(t, sizeof(t), 3); CHECK(!strcmp(t, c[i].row), "%s", t);
        rm_words(t, sizeof(t), 3, 3); CHECK(!c[i].row[0] || (!strncmp(t, "it works: ", 10) && !strcmp(t + 10, c[i].row)), "%s", t);
        rm_words(t, sizeof(t), 3, 0); CHECK(!c[i].row[0] || !strncmp(t, "restart for ", 12), "%s", t);
        rm_words(t, sizeof(t), 0, 3); CHECK(!t[0], "off has no words");
    }
    CHECK(!memcmp(g_rm_w + 1, (uint16_t[]){ 1600, 1440, 1280, 960 }, 8) && !memcmp(g_rm_h + 1, (uint16_t[]){ 900, 810, 720, 540 }, 8) && !memcmp(g_rm_pct, pct, 5), "1920x1080 worked out is the table");
}
#define SIZE LOG_DIR "/rmsize-TITLE00001.txt"
static void pro_frames(int s, uint32_t so_w, uint32_t so_h, uint32_t w, uint32_t h)
{
    const int same = w == so_w && h == so_h;
    for (int i = 0; i < s; i++) { g_ups.own_w = so_w; g_ups.own_h = so_h; g_tw = w; g_th = h; g_td = 900; g_tz = 700; g_scene_w = same ? 0 : so_w; g_scene_h = same ? 0 : so_h; g_sz = same ? 0 : 4; sec(30); }
    g_tz = g_sz = 0;
}
static void put_pair(size_t at, uint32_t w, uint32_t h) { memcpy(g_clean + at, &w, 4); memcpy(g_clean + at + 4, &h, 4); }
static void pro_clean(void) { clean(); g_is_neo = 1; }
static void n_pro(void)
{
    static const char *trial = "testing, play on for about a minute";
    static const struct { RmFull f; const char *file; int pairs; uint16_t s[5][2], so[5][2]; const char *on, *next; } c[] = {
        { { 3840, 2160, 3840, 2160 }, "3840x2160 3840x2160 end\n", 0, { { 0 }, { 3200, 1800 }, { 2880, 1620 }, { 2560, 1440 }, { 1920, 1080 } }, { { 0 }, { 3200, 1800 }, { 2880, 1620 }, { 2560, 1440 }, { 1920, 1080 } }, "it works: 2560x1440 -> 4K", "restart for 2560x1440 -> 4K" },
        { { 2560, 1440, 2560, 1440 }, "2560x1440 2560x1440 end\n", 0, { { 0 }, { 2240, 1260 }, { 1920, 1080 }, { 1280, 720 }, { 1280, 720 } }, { { 0 }, { 2240, 1260 }, { 1920, 1080 }, { 1280, 720 }, { 1280, 720 } }, "it works: 1280x720 -> 2560x1440", "restart for 1280x720 -> 2560x1440" },
        { { 3840, 2160, 2560, 1440 }, "3840x2160 2560x1440 end\n", 1, { { 0 }, { 2240, 1260 }, { 1920, 1080 }, { 1600, 900 }, { 1280, 720 } }, { { 0 }, { 3840, 2160 }, { 3840, 2160 }, { 3840, 2160 }, { 3840, 2160 } }, "it works: 1600x900 -> 4K", "restart for 1600x900 -> 4K" },
        { { 3840, 2160, 1920, 2160 }, "3840x2160 1920x2160 end\n", 1, { { 0 }, { 1600, 1800 }, { 1440, 1620 }, { 1280, 1440 }, { 960, 1080 } }, { { 0 }, { 3840, 2160 }, { 3840, 2160 }, { 3840, 2160 }, { 3840, 2160 } }, "it works: 1280x1440 -> 4K", "restart for 1280x1440 -> 4K" } };
    for (uint32_t i = 0; i < sizeof(c) / sizeof(c[0]); i++) {
        const RmFull *f = &c[i].f;
        for (int m = 1; m <= 4; m++) {
            pro_clean(); image(1, 0); put_pair(DATA + 0x40, f->w, f->h); if (c[i].pairs) put_pair(DATA + 0x60, f->so_w, f->so_h);
            start(m); CHECK(!touched() && g_rm.k < 0 && !fs_find(REC) && row_ok(m, trial), "case %u, the first start changes nothing", i);
            pro_frames(60, f->so_w, f->so_h, f->w, f->h);
            CHECK(!strcmp(fs_get(SIZE), c[i].file) && !touched() && (m != 3 || row_ok(3, c[i].next)), "case %u: noted: %s", i, fs_get(SIZE));
            start(m); CHECK(size_at(VAR, 0) == c[i].s[m][0] && size_at(VAR, 1) == c[i].s[m][1] && g_rm_trying && g_rm.mode == m && row_ok(m, trial), "case %u, mode %d: %ux%u", i, m, size_at(VAR, 0), size_at(VAR, 1));
            CHECK(!changed(MEM) && !changed(MOVABS) && !changed(REGS) && !memcmp(g_img + DATA + 0x60, g_clean + DATA + 0x60, 8), "case %u: the base console's places and the scan-out's stay", i);
            pro_frames(60, c[i].so[m][0], c[i].so[m][1], c[i].s[m][0], c[i].s[m][1]);
            CHECK(!g_rm_trying && now().ok >> m & 1 && (m != 3 || row_ok(3, c[i].on)), "case %u, mode %d works: %s", i, m, fs_get(REC));
            start(m); CHECK(!g_rm_trying && size_at(VAR, 0) == c[i].s[m][0], "proven"); start(0); CHECK(!touched() && row(0) == OPT_RM_OPEN, "off");
        }
    }
    /* the scene's pair first, also where the scan-out's looks more like the right place */
    pro_clean(); image(1, 0); put_pair(DATA + 0x40, 3840, 2160); put_pair(0x202, 2560, 1440); fs_put(SIZE, "3840x2160 2560x1440 end\n"); start(3); CHECK(size_at(MOVABS, 0) == 1600 && size_at(VAR, 0) == 3840, "the scene's pair first: %u %u", size_at(MOVABS, 0), size_at(VAR, 0));
    /* the scene has no pair of its own: the scan-out's is changed, and the scene follows it */
    pro_clean(); image(1, 0); put_pair(DATA + 0x40, 3840, 2160); fs_put(SIZE, "3840x2160 1920x2160 end\n"); start(3); CHECK(size_at(VAR, 0) == 2560 && size_at(VAR, 1) == 1440, "the scan-out's pair");
    pro_frames(60, 2560, 1440, 1280, 1440); CHECK(now().ok >> 3 & 1, "checkerboard follows: %s", fs_get(REC));
    /* no effect, and a death */
    start(2); pro_frames(60, 3840, 2160, 1920, 2160); CHECK(g_rm.result == 0 && now().pick >= 0 && !(now().ok & 1 << 2) && (now().ok & 1 << 3) && !now().none, "no effect: %s", fs_get(REC));
    pro_clean(); image(1, 0); put_pair(DATA + 0x40, 3840, 2160); fs_put(SIZE, "3840x2160 3840x2160 end\n"); start(3); fs_put(CRASH, "report"); start(3); CHECK(!touched() || g_rm.k != VAR, "a death: one start: %s", fs_get(REC));
    /* the console puts out 1080p now */
    pro_clean(); image(1, 0); put_pair(DATA + 0x60, 3840, 2160); fs_put(SIZE, "3840x2160 3840x2160 end\n"); start(3); CHECK(touched(), "4K is looked for");
    pro_frames(10, 1920, 1080, 1920, 1080); CHECK(!fs_find(SIZE) && now().open == -1 && now().ntried == 0 && !g_rm_trying, "another scan-out: no verdict: %s", fs_get(REC));
    start(3); CHECK(!touched(), "noted anew"); pro_frames(60, 1920, 1080, 1920, 1080); CHECK(!strcmp(fs_get(SIZE), "1920x1080 1920x1080 end\n"), "%s", fs_get(SIZE));
    /* and then it is a game of the base console */
    for (int m = 1; m <= 3; m++) { sceKernelUnlink(REC); /* else Balanced is proven by Quality, the same size */ start(m); CHECK(g_rm.k == VAR && size_at(VAR, 0) == g_rm_w[m] && size_at(VAR, 1) == 720u && row_ok(m, trial), "1920x1080 on a Pro, mode %d: %u", m, size_at(VAR, 1)); play(60); CHECK(now().ok >> m & 1, "works"); }
    /* nothing to see: loading pictures, a menu; the largest scene of several */
    pro_clean(); start(3); for (int i = 0; i < 30; i++) { g_ups.own_w = 3840; g_ups.own_h = 2160; g_tw = 3840; g_th = 2160; g_td = 40; g_scene_w = g_scene_h = 0; sec(30); } CHECK(!fs_find(SIZE) && row_ok(3, trial), "no scene yet");
    for (int i = 0; i < 40; i++) pro_frames(1, 3840, 2160, i % 3 ? 2304 : 2816, i % 3 ? 1296 : 1584); CHECK(!strcmp(fs_get(SIZE), "3840x2160 2816x1584 end\n"), "%s", fs_get(SIZE));
    /* a 2D game: its scene is never large enough. The row says so after two minutes of play, and the search goes on */
    pro_clean(); start(3); pro_frames(100, 1920, 1080, 480, 270); CHECK(row_ok(3, trial), "two minutes are not over");
    for (int i = 0; i < 200; i++) sec(0); CHECK(row_ok(3, trial), "a game that stands still is not watched");
    pro_frames(60, 1920, 1080, 480, 270); CHECK(!fs_find(SIZE) && row(3) == OPT_RM_UNSEEN && row_ok(3, "no effect so far, play on or set Off") && row(0) == OPT_RM_OPEN && rm_looking(), "no scene in two minutes");
    pro_frames(60, 1920, 1080, 1600, 900); CHECK(!strcmp(fs_get(SIZE), "1920x1080 1600x900 end\n") && row(3) == OPT_RM_OPEN, "a scene after all: %s", fs_get(SIZE));
    /* a file that is not whole */
    for (int k = 0; k < 5; k++) { static const char *torn[5] = { "", "3840x2160 3840x2160", "3840x2160 end\n", "99999x2160 3840x2160 end\n", "100x100 100x100 end\n" }; fs_put(SIZE, torn[k]); start(3); CHECK(!touched(), "k %d", k); }
    /* the row off: nothing is looked at */
    pro_clean(); start(0); pro_frames(60, 3840, 2160, 3840, 2160); CHECK(!g_writes && !g_modlists && !rm_looking(), "off on a Pro");
    g_cfg.render_mode = 3; CHECK(row_ok(3, trial) && rm_looking(), "chosen in the running game"); pro_frames(60, 3840, 2160, 3840, 2160); CHECK(row_ok(3, "restart for 2560x1440 -> 4K") && fs_find(SIZE) && !rm_looking(), "one start is saved");
    g_menu_open = 1; g_menu_edit.render_mode = 3; for (int i = 0; i < 5; i++) sec(30); CHECK(row_ok(3, "restart for 2560x1440 -> 4K") && !rm_waits(3), "the same in the open menu: nothing is being looked at");
    g_menu_edit.render_mode = 2; for (int i = 0; i < 5; i++) sec(30); CHECK(row(2) == OPT_RM_OPEN && !rm_waits(2), "another size is for the next start too"); g_menu_open = 0;
    /* off at the start, and an earlier start has noted the size. For another scan-out: a new search. For this one: none */
    start(0); g_cfg.render_mode = 3; pro_frames(4, 1920, 1080, 1920, 1080); CHECK(row_ok(3, trial) && !g_rm_sized, "noted for another scan-out");
    start(0); g_cfg.render_mode = 3; pro_frames(2, 3840, 2160, 3840, 2160); CHECK(row_ok(3, "restart for 2560x1440 -> 4K") && !rm_looking() && !touched(), "noted before");
    /* Unreal: the percentage counts from the scan-out */
    reader_image(); g_is_neo = 1; fs_put(SIZE, "3840x2160 2560x1440 end\n"); start(2); CHECK(reads() == 50.0f, "75 percent of a scene that is at 67: %.1f", reads());
    g_is_neo = 0;
    clean(); image(1, 0); fs_put(SIZE, "3840x2160 3840x2160 end\n"); start(3); play(60); CHECK(size_at(VAR, 0) == 1280 && !strcmp(fs_get(SIZE), "3840x2160 3840x2160 end\n") && row_ok(3, "it works: the game draws 1280x720"), "the base console does not read it");
}
/* VideoOut refuses the size of a trial: CUSA05725 died six times that way, 18723, 28863 and 16596 too */
static void o_refused(void)
{
    static const char *file = "2560x1440 2560x1440 end\n";
    char rec0[RM_TEXT];
    #define PRO2K() do { pro_clean(); image(1, 0); put_pair(DATA + 0x40, 2560, 1440); fs_put(SIZE, file); } while (0)
    PRO2K(); start(1); const int k = g_rm.k; CHECK(k >= 0 && now().open == k && size_at(VAR, 1) == 1260, "on trial: %d %u", k, size_at(VAR, 1)); rm_refused(2240, 1260);
    CHECK(now().open == -1 && now().ntried == 1 && now().tried[0].k == k && now().tried[0].why == 1 << 1 && !now().again, "on the disk at once, this size only: %s", fs_get(REC));
    CHECK(!g_rm_trying && g_rm_left && g_rm.k < 0, "the trial is over, and the crash behind it adapts nothing");
    fs_put(CRASH, "report"); start(1); CHECK(g_rm.k != k, "not once more"); start(2); CHECK(g_rm.k == k && size_at(VAR, 1) == 1080, "another size of the same place");
    /* the game lives on: it has asked for the size, and that is no proof */
    PRO2K(); start(1); rm_refused(2240, 1260); pro_frames(60, 2240, 1260, 2240, 1260);
    CHECK(now().open == -1 && now().tried[0].why == 1 << 1 && now().pick < 0 && !now().ok, "still refused after a minute of play: %s", fs_get(REC));
    PRO2K(); start(3); rm_refused(1280, 1440); CHECK(now().tried[0].why == (1 << 1 | 1 << 2 | 1 << 3 | 1 << 4), "half a picture: %s", fs_get(REC));
    snprintf(rec0, sizeof(rec0), "%s", fs_get(REC));
    for (int m = 1; m <= 4; m++) { start(m); CHECK(g_rm.k != k, "at no size, mode %d", m); fs_put(REC, rec0); }
    PRO2K(); start(3); g_rm.r->seen = 1; rm_save(); rm_refused(1280, 1440); CHECK(now().open == k && !now().ntried, "a picture was shown: not the trial's fault: %s", fs_get(REC));
    PRO2K(); start(3); g_rm.r->seen = 1; rm_save(); rm_refused(1280, 720); CHECK(now().open == -1 && now().tried[0].why == 1 << 3, "the first registration passed, the second with our size did not: %s", fs_get(REC));
    PRO2K(); start(3); g_rm.r->seen = 1; rm_save(); rm_refused(1920, 1080); CHECK(now().open == k && !now().ntried, "another size of the game's own: %s", fs_get(REC));
    PRO2K(); start(1); rm_refused(2240, 1264); CHECK(now().tried[0].why == 1 << 1, "rounded rows are no half picture: %s", fs_get(REC));
    PRO2K(); start(3); pro_frames(60, 1280, 720, 1280, 720); start(3); CHECK(!g_rm_trying && g_rm.k == k, "proven"); rm_refused(1280, 1440); CHECK(!now().ntried && g_rm.k == k, "a proven one stays: %s", fs_get(REC));
    PRO2K(); start(0); rm_refused(1280, 1440); CHECK(!fs_find(REC), "off: no record");
    reader_image(); g_is_neo = 1; fs_put(SIZE, file); start(3); CHECK(g_rm.k >= 0 && rm_is_reader(&g_rs), "the reader"); rm_refused(1280, 1440); CHECK(!now().ntried, "the reader leaves the scan-out alone"); g_is_neo = 0;
    /* two threads */
    PRO2K(); start(1); g_rm_lock = 1; g_naps = 0; g_free_at = 5; rm_refused(2240, 1260); CHECK(g_naps == 5 && !g_rm_lock && now().tried[0].why == 1 << 1, "it waits for the io thread: %d", g_naps);
    PRO2K(); start(1); g_rm_lock = 1; g_naps = g_free_at = 0; rm_refused(2240, 1260); CHECK(g_naps == 200 && g_rm_lock && now().open == k && !now().ntried, "but not for ever, and touches nothing: %d", g_naps);
    int w0 = g_writes; pro_frames(60, 2240, 1260, 2240, 1260); CHECK(g_writes == w0 && !g_rm.r->seen && g_naps == 200, "the io thread leaves the record alone and does not wait"); g_rm_lock = 0; pro_frames(60, 2240, 1260, 2240, 1260); CHECK(g_writes > w0 && now().ok >> 1 & 1, "and does it later: %s", fs_get(REC));
    PRO2K(); start(1); pro_frames(3, 2240, 1260, 2240, 1260); CHECK(!g_rm_lock, "it is given back"); rm_wanted(1); rm_wanted(0); CHECK(!g_rm_lock, "here too"); rm_black(); CHECK(!g_rm_lock && now().seen == 3, "and here");
    reader_image(); start(3); keep(); follow(60, 0); g_rm_lock = 1; g_cfg.render_mode = 2; sec(30); sec(30); CHECK(reads() == 66.666664f && g_rm_lock, "the live change waits for the record: %.1f", reads());
    g_rm_lock = 0; sec(30); sec(30); CHECK(reads() == 75.0f && !g_rm_lock, "and comes the next second: %.1f", reads());
    /* a proof is for a size: another version of the plugin on a Pro asks once more, with the same place */
    PRO2K(); start(1); pro_frames(60, 2240, 1260, 2240, 1260); CHECK(now().ok >> 1 & 1, "proven: %s", fs_get(REC)); g_title_upgraded = 1; start(1); g_title_upgraded = 0; CHECK(g_rm_trying && g_rm.k == k && now().pick == k && !now().ok, "on trial again: %s", fs_get(REC));
    clean(); image(1, 0); start(3); play(60); CHECK(now().ok >> 3 & 1, "base"); g_title_upgraded = 1; start(3); g_title_upgraded = 0; CHECK(!g_rm_trying && now().ok >> 3 & 1, "the base console's sizes are the same: %s", fs_get(REC));
    /* two rows of the menu, one size (1080p on a Pro: Quality and Balanced are 1600x900): what one of them has shown counts for both */
    #define PRO1K() do { pro_clean(); image(1, 0); put_pair(DATA + 0x40, 1920, 1080); fs_put(SIZE, "1920x1080 1920x1080 end\n"); } while (0)
    PRO1K(); start(1); const int q = g_rm.k; CHECK(q >= 0, "1080p on trial"); rm_refused(1280, 720); start(2); CHECK(g_rm.k != q, "refused in Quality, so not asked in Balanced"); start(3); CHECK(g_rm.k != q, "nor in Performance");
    PRO1K(); start(2); CHECK(g_rm.k == q, "Balanced"); fs_put(CRASH, "report"); start(1); CHECK(g_rm.k != q, "it died in Balanced, so not asked in Quality: %s", fs_get(REC));
    PRO1K(); start(1); pro_frames(60, 1280, 720, 1280, 720); start(2); CHECK(g_rm.k == q && !g_rm_trying, "proven in Quality is proven in Balanced: %s", fs_get(REC));
    /* the size the game has without us is no size of ours */
    PRO2K(); start(1); rm_refused(2560, 1440); CHECK(now().open == k && !now().ntried, "its own size: %s", fs_get(REC)); rm_refused(2560, 1448); CHECK(now().open == k && !now().ntried, "its own size, rows rounded up");
    /* 1280x720: nothing smaller to ask for */
    for (int m = 1; m <= 3; m++) { pro_clean(); image(1, 0); put_pair(DATA + 0x40, 1280, 720); fs_put(SIZE, "1280x720 1280x720 end\n"); start(m); CHECK(!touched() && g_rm.k < 0 && !g_rm_trying, "a 720p game, mode %d", m); }
    /* whatever a Pro game puts out, no start asks VideoOut for a size nobody has seen it take (1440x810 and 960x540 are such) */
    static const uint16_t outs[] = { 2160, 1890, 1800, 1620, 1440, 1260, 1080, 900 };
    for (uint32_t i = 0; i < sizeof(outs) / sizeof(outs[0]); i++) for (int m = 1; m <= 4; m++) {
        const uint32_t h0 = outs[i], w0 = h0 * 16u / 9u; char t[48]; snprintf(t, sizeof(t), "%ux%u %ux%u end\n", w0, h0, w0, h0);
        pro_clean(); image(1, 0); put_pair(DATA + 0x40, w0, h0); fs_put(SIZE, t); start(m);
        const uint32_t w = size_at(VAR, 0), h = size_at(VAR, 1); CHECK(rm_taken(h) && h != 900u && w * 9u == h * 16u && h < h0, "%ux%u, mode %d: %ux%u was never taken", w0, h0, m, w, h);
    }
    g_is_neo = 1; rm_sizes(&(RmFull){ 3840, 2160, 1920, 1080 }); CHECK(g_rm_h[1] == 900u && g_rm_h[2] == 900u && g_rm_h[3] == 720u, "a 1080p scene behind 4K: %u %u %u", g_rm_h[1], g_rm_h[2], g_rm_h[3]);
    g_is_neo = 0; rm_sizes(&(RmFull){ 1920, 1080, 1920, 1080 });
}
static void h_menu(void)
{
    static const char *name[5] = { "Off", "Quality", "Balanced", "Performance", "Ultra Perf." };
    for (int m = 1; m <= 4; m++) {
        CHECK(g_rm_w[m] * 9 == g_rm_h[m] * 16, "mode %d is 16:9 to the pixel", m);
        uint32_t pitch = (g_rm_w[m] + 127u) & ~127u, rows = (g_rm_h[m] + 63u) & ~63u;
        CHECK(ups_size_ok(g_rm_w[m], g_rm_h[m], pitch) && pitch * rows < 1920u * 1088u, "mode %d: %ux%u for the upscaler and in the game's 1080p memory", m, pitch, rows);
        CHECK(m == 1 || g_rm_w[m] < g_rm_w[m - 1], "smaller step by step");
    }
    for (int rm = OPT_RM_HIDDEN; rm <= OPT_RM_NOHALF; rm++) for (int m = 0; m < 5; m++) for (int b = 0; b < 5; b++) {
        OptState s; memset(&s, 0, sizeof(s)); s.render_mode = m; s.rm = rm; s.rm_boot = b;
        char t[64]; opt_row_detail(t, sizeof(t), OPT_ROW_RENDER, opt_row_stat(&s, OPT_ROW_RENDER));
        CHECK(strlen(t) <= 38, "\"%s\"", t);
        CHECK(!strcmp(opt_render_name(m), name[m]), "name %d", m);
    }
    for (int fg = 0; fg < 2; fg++) for (int p = 0; p < 3; p++) for (int cv = 0; cv < 2; cv++) {
        int a[OPT_ROW_N], b[OPT_ROW_N], n = opt_menu_rows_cv(fg, p, 0, cv, a), k = opt_menu_add_render(memcpy(b, a, sizeof(b)), n, OPT_RM_HIDDEN);
        CHECK(k == n && !memcmp(a, b, sizeof(int) * (size_t)n), "hidden: the menu as before");
        k = opt_menu_add_render(b, n, OPT_RM_OPEN);
        CHECK(k == n + 1 && k <= OPT_ROW_N && b[k - 1] == OPT_ROW_OPACITY && b[k - 2] == OPT_ROW_RENDER && !memcmp(a, b, sizeof(int) * (size_t)(n - 1)), "shown: in front of Opacity");
    }
}
/* two crashed trials, whatever the candidate and the size, and Render scale is off there */
#define PREV LOG_DIR "/crash-TITLE00001.prev.txt"
static int limited(int m) { return !touched() && !g_ups_auto && !g_rm_trying && g_rm.k < 0 && row(m) == OPT_RM_CRASHED && row_ok(m, "off: the game crashed twice in tests") && g_rm.r->crashed == 2 && !g_rm.r->none; }
static void die(void) { char t[24]; static int n; snprintf(t, sizeof(t), "report %d", ++n); fs_put(CRASH, t); }
static void retry(void)                               /* RETRY in the launcher: size_ask_again and the report (test_launcher_dev_verdict.py) */
{
    char t[RM_TEXT]; snprintf(t, sizeof(t), "%s", fs_get(REC));
    char *c = strstr(t, " crashed "); if (c) { char *e = c + 9 + strspn(c + 9, "0123456789"); memmove(c, e, strlen(e) + 1); }
    const int report = fs_find(CRASH) != 0;
    if (report) { sceKernelRename(CRASH, PREV); c = strchr(t, '\n'); snprintf(c, 9, " retry\n"); }
    fs_put(REC, t);
}
static void m_crashes(void)
{
    /* two candidates. how = the player asks again: 0 off and on, 1 in the running game, 2 RETRY in the launcher, 3 the same before the plugin has seen the second report */
    for (int how = 0; how < 4; how++) {
        clean(); image(0, 0); game(REGS, 1 << MOVABS | 1 << MOVABS2, 0, 0);
        start(3); CHECK(g_rm.k == MOVABS && !play(60), "the first"); start(3); CHECK(g_rm.k == MOVABS2 && now().crashed == 1 && !play(60), "the second: %s", fs_get(REC));
        if (how < 3) {
            for (int i = 0; i < 3; i++) { start(3); CHECK(limited(3), "start %d: %s", i, fs_get(REC)); judged(); CHECK(play(60) && !g_rm_trying && !g_rm_left, "the game runs as it is, and a crash is not the size's"); }
            CHECK(row(1) == OPT_RM_CRASHED && row(4) == OPT_RM_CRASHED && row(0) == OPT_RM_OPEN && row_ok(0, ""), "every size, and off is off");
            start(1); CHECK(limited(1), "another size does not ask again");
        }
        if (how == 0) { start(0); CHECK(!touched() && !now().crashed && row(0) == OPT_RM_OPEN, "off: %s", fs_get(REC)); }
        if (how == 1) { start(3); play(20); g_cfg.render_mode = 0; sec(30); CHECK(!now().crashed && row_ok(0, ""), "off in the game: %s", fs_get(REC)); g_cfg.render_mode = 3; sec(30); CHECK(!touched() && row_ok(3, "restart the game to use it") && row_ok(1, "restart the game to use it"), "and on: %d", row(3)); }
        if (how > 1) { retry(); CHECK(!fs_find(CRASH), "RETRY"); }
        start(3); CHECK(g_rm.k == REGS && !now().crashed && rm_why(g_rm.r, MOVABS) == 1 << 3 && rm_why(g_rm.r, MOVABS2) == 1 << 3 && !strstr(fs_get(REC), "retry"), "how %d: the next one, and the dead ones stay: %d %s", how, g_rm.k, fs_get(REC));
        CHECK(play(60) && now().pick == REGS && row(3) == OPT_RM_ON, "how %d: it works: %s", how, fs_get(REC));
        start(3); CHECK(!g_rm_trying && now().crashed == 0 && now().again == 0, "how %d: kept: %s", how, fs_get(REC));
    }
    /* RETRY without a new report: an old .prev is no crash of the last start */
    clean(); image(1, 0); game(VAR, 0, 0, 0); fs_put(PREV, "an old one"); start(3); play(12); retry(); start(3); CHECK(g_rm.k == VAR && !now().crashed, "closed: %s", fs_get(REC));
    /* two sizes: a place that dies at 1600x900 may work at 1440x810 */
    clean(); game(VAR, 1 << VAR, 0, 0); start(1); play(60); start(2); CHECK(g_rm.k == VAR && now().crashed == 1 && !play(60), "the second size"); start(3); CHECK(limited(3), "two sizes: %s", fs_get(REC)); start(4); CHECK(limited(4), "half");
    /* a start without a report in between says nothing and takes nothing back; a hang neither */
    clean(); game(VAR, 0, 0, 0); start(1); play(12); die(); start(2); CHECK(now().crashed == 1, "one"); play(12); start(2); CHECK(g_rm.k == VAR && now().crashed == 1, "closed: %s", fs_get(REC)); play(3);
    for (int i = 0; i < 15; i++) sec(0); start(2); CHECK(touched() && now().crashed == 1, "stopped: %s", fs_get(REC)); play(12); die(); start(2); CHECK(limited(2), "the second report: %s", fs_get(REC));
    /* the scene proves a size: the count is zero again. A menu does not */
    clean(); image(0, 0); game(MOVABS2, 1 << MOVABS, 0, 0); start(3); play(60); start(3); play(40); CHECK((now().ok & 1 << 3) && now().crashed == 1, "a menu: %s", fs_get(REC)); play(60); CHECK((now().ok & 1) && !now().crashed, "the scene: %s", fs_get(REC));
    /* crashes at other sizes do not take the proven one away */
    crashes = 1 << MOVABS2; start(1); CHECK(!play(60), "dies"); start(2); CHECK(!play(60), "dies"); crashes = 0; start(2); CHECK(limited(2) && row(3) == OPT_RM_OPEN && row_ok(3, "restart the game to use it"), "two others: %s", fs_get(REC));
    start(3); CHECK(changed(MOVABS2) && !g_rm_trying && row(3) == OPT_RM_ON && row(4) == OPT_RM_CRASHED && row_ok(0, "restart the game to switch it off"), "the proven one works on: %s", fs_get(REC)); play(60);
    die(); start(3); CHECK(changed(MOVABS2) && now().crashed == 2, "its own crash is no trial: %s", fs_get(REC));
    /* a verdict of "no effect" ends the trial, but the changed bytes stay: a crash of that start counts, is not frame generation's, and no report is no crash */
    for (int report = 0; report < 2; report++) {
        clean(); image(1, 0); game(VAR, 0, 0, 0); scene1080 = 1; start(3); play(60); CHECK(g_rm_left && now().open == -1 && now().left && !now().crashed, "no effect: %s", fs_get(REC));
        judged(); if (report) die(); start(3); CHECK(g_rm.k != VAR && now().crashed == report && !now().left && blamed() == !report, "report %d: %s", report, fs_get(REC));
    }
    /* the page does not open (a place in the code: the variable of image(1, 0) lies in writable data, nothing is refused there): nothing of ours is in the game, so a crash is not the size's */
    clean(); image(0, 0); g_refuse = 1; start(3); g_refuse = 0; CHECK(g_rm.k < 0 && !touched() && rm_why(g_rm.r, MOVABS) == 1 && !now().left, "nothing was written: %s", fs_get(REC));
    judged(); die(); start(3); CHECK(!now().crashed && blamed() && g_rm.k == MOVABS2, "and its crash does not count: %s", fs_get(REC)); image(1, 0);
    /* the same when VideoOut has refused the size */
    for (int report = 0; report < 2; report++) {
        clean(); game(VAR, 0, 0, 0); start(2); rm_refused(1440, 810); CHECK(now().open == -1 && now().left && rm_why(g_rm.r, VAR) == 1 << 2, "refused: %s", fs_get(REC));
        judged(); if (report) die(); start(2); CHECK(g_rm.k != VAR && now().crashed == report && blamed() == !report, "refused, report %d: %s", report, fs_get(REC));
    }
    /* another version of the plugin, and of the game */
    clean(); game(VAR, 1 << VAR, 0, 0); start(1); play(60); start(2); play(60); start(3); CHECK(limited(3), "%s", fs_get(REC)); g_title_upgraded = 1; start(3); CHECK(limited(3) && now().crashed == 2, "a new plugin does not crash it again: %s", fs_get(REC));
    /* the records of beta2 to beta4 have no count: two dead places stop it once, until RETRY; with a count, places that died without a report are asked again */
    { char o[RM_TEXT]; clean(); start(3); snprintf(o, sizeof(o), "%s", fs_get(REC)); char *e = strstr(o, " tried "); CHECK(e && strstr(o, " counts\n"), "%s", o);
      if (e) strcpy(e, " tried 0:8,1:8 end\n"); else strcpy(o, "title TITLE00001 list 0 end\n"); fs_put(REC, o); { char *q = strstr(o, " open "); if (q) { char *z = strchr(q + 6, ' '); memmove(q + 8, z, strlen(z) + 1); memcpy(q, " open -1", 8); fs_put(REC, o); } }
      g_title_upgraded = 1; start(3); g_title_upgraded = 0; CHECK(now().crashed == 2 && now().ntried == 2 && !touched(), "an old record: %s", fs_get(REC));
      snprintf(o, sizeof(o), "%s", fs_get(REC)); e = strstr(o, " crashed 2"); CHECK(e, "%s", o); if (e) memmove(e, e + 10, strlen(e + 10) + 1); fs_put(REC, o);   /* RETRY takes the count only */
      start(3); CHECK(touched() && now().ntried == 2, "asked again: %s", fs_get(REC)); play(12);
      g_title_upgraded = 1; start(3); g_title_upgraded = 0; CHECK(!rm_why(g_rm.r, 0) && !rm_why(g_rm.r, 1) && now().crashed < 2, "the next version asks again: %s", fs_get(REC)); }
    clean(); judged(); start(3); die(); g_title_upgraded = 1; start(3); CHECK(g_rm.k == MOVABS && now().crashed == 1, "one crash before the update: its place stays off: %s", fs_get(REC)); g_title_upgraded = 1; play(12); start(3); CHECK(now().crashed == 1 && rm_why(g_rm.r, VAR), "%s", fs_get(REC));
    clean(); start(1); play(60); start(2); play(60); start(3); CHECK(limited(3), "%s", fs_get(REC)); image(1, 1); start(3); CHECK(touched() && !now().crashed, "a new version of the game: %s", fs_get(REC)); image(1, 0); start(3); CHECK(limited(3), "and the old one again: %s", fs_get(REC));
    /* Unreal, and a size changed in the running game */
    reader_image(); start(1); uplay(60, 14, 0); start(2); uplay(60, 14, 0); start(3); CHECK(limited(3) && reads() == 0.0f, "Unreal: %s", fs_get(REC));
    keep(); sec(30); sec(30); CHECK(row(3) == OPT_RM_CRASHED, "it stays: %d", row(3)); g_cfg.render_mode = 2; sec(30); sec(30); CHECK(code_reads() == 90.0f && row(2) == OPT_RM_CRASHED, "nor another size: %.1f, row %d", code_reads(), row(2));
    g_cfg.render_mode = 0; sec(30); sec(30); g_cfg.render_mode = 3; sec(30); sec(30); CHECK(code_reads() == 66.666664f && g_rm_trying && now().crashed == 0, "off and on: %.1f %s", code_reads(), fs_get(REC));
    /* the file: a line of an older version, and every new word behind "end", where an older version does not read */
    { RmRec r[RM_LINES], w; char t[RM_TEXT]; const char *old = "title TITLE00001 list 1234abcd app 01.00 none 0 pick -1 ok 0 open 2 mode 3 seen 1 again 0 crash 5 tried 0:8,1:2 end";
      snprintf(t, sizeof(t), "%s\n%s scaler\n", old, old); CHECK(rm_read(t, g_title_id, r) == 2 && !r[0].crashed && !r[0].left && !r[0].retry && !r[0].foreign && r[1].foreign && r[0].ntried == 2, "an old line");
      char q[RM_TEXT]; CHECK(rm_write(q, sizeof(q), g_title_id, r, 2) && !strcmp(q, t), "written as it was: %s", q);
      w = r[1]; w.crashed = 2; w.left = 1; r[0] = r[1] = r[2] = r[3] = w; CHECK(rm_write(t, sizeof(t), g_title_id, r, 4) > 0 && strstr(t, " end scaler crashed 2 left\n"), "a new one: %s", t);
      memset(r, 0, sizeof(r)); CHECK(rm_read(t, g_title_id, r) == 4 && r[3].crashed == 2 && r[3].left && r[3].foreign && r[3].open == 2 && r[3].ntried == 2, "read back");
      for (int i = 0; i < RM_TRIED; i++) { w.tried[i].k = (uint16_t)(100 + i); w.tried[i].why = 31; } w.ntried = RM_TRIED; w.crash = 99999999999999999ll; w.open = 100; w.pick = 100; w.ok = 63; w.again = 99; snprintf(w.app, sizeof(w.app), "01.0123");
      r[0] = r[1] = r[2] = r[3] = w; CHECK(rm_write(t, sizeof(t), g_title_id, r, 4) > 0, "four full lines fit"); }
    clean();
}
/* the code that asks for the size, and it is no use: the scene stays small on the screen, or shows no effect in three starts. The game has its own value back */
static const char *const p_none = "does not work in this game, set Off";
static int p_out(void) { RmRec r = now(); return r.none == 1 && r.pick == -1 && r.open == -1 && !r.ok && rm_why(&r, 0) == 1 && g_rm.k < 0 && !g_rm_trying && !rm_now() && row_ok(g_cfg.render_mode, p_none); }
static void p_scene(int s, uint32_t w, uint32_t h) { g_ups.own_w = g_rm_full.so_w; g_ups.own_h = g_rm_full.so_h; g_tz = 40; g_sz = 500; frames(s, g_rm_full.so_w, g_rm_full.so_h, w, h, 900); g_tz = g_sz = 0; }
static void p_small(void)
{
    static uint8_t img[sizeof(g_img)];
    float *v;
    for (int from = 0; from <= 3; from += 3) for (int m = 1; m <= 4; m++) {   /* the row off at the start, or on; a proven size too */
        reader_image(); start(from); keep(); memcpy(img, g_img, sizeof(img)); g_cfg.render_mode = m; follow(60, 0); const float p = code_reads(); CHECK(p < 84.0f && !now().none, "mode %d: %.1f", m, p);
        g_small = 1; follow(10, 0); CHECK(code_reads() == p && !now().small, "through a target in between: nobody knows");
        g_small = 2; v = (float *)(g_img + HEAP + 0x148); follow(1, 0); CHECK(code_reads() == 90.0f && v[0] == 90.0f && now().small && p_out() && !g_rm_left && !now().left, "from %d, mode %d: its own again, %.1f %s", from, m, code_reads(), fs_get(REC));
        if (!from) CHECK(!memcmp(img, g_img, sizeof(img)), "every byte is back");
        g_small = 0; follow(30, 0); v[0] = v[1] = 80.0f; follow(2, 0); CHECK(code_reads() == 80.0f && p_out(), "the game's settings count: %.1f", code_reads());
        start(m); CHECK(!touched() && p_out() && g_rm.n == 1, "the next start leaves it alone: %s", fs_get(REC));
        start(5 - m); CHECK(!touched() && p_out(), "at every size");
        snprintf(g_app, sizeof(g_app), "01.00"); g_title_upgraded = 1; start(m); g_title_upgraded = 0; CHECK(!touched() && p_out(), "a new plugin does not ask again, as for every place without effect: %s", fs_get(REC));
        start(0); CHECK(!touched() && row(0) == OPT_RM_OPEN && !now().none && !now().small && !now().ntried, "off: %s", fs_get(REC));
        start(m); CHECK(reads() != 0.0f && g_rm_trying, "and on: asked again");
        /* off and on in the running game */
        keep(); g_small = 2; follow(40, 0); g_small = 0; CHECK(p_out(), "again"); g_cfg.render_mode = 0; follow(3, 0); CHECK(!now().none && !now().ntried && row_ok(0, ""), "off: %s", fs_get(REC));
        g_cfg.render_mode = m; follow(3, 0); CHECK(code_reads() == p && g_rm_trying, "on: %.1f %s", code_reads(), fs_get(REC));
    }
    /* RETRY in the launcher deletes a record with "none 1" */
    reader_image(); start(3); keep(); g_small = 2; follow(40, 0); g_small = 0; CHECK(p_out(), "small"); sceKernelUnlink(REC); start(3); CHECK(reads() != 0.0f, "RETRY");
    /* the game's own value: one pointer is empty, and the finished object tells; neither: nothing is made up, a crash is still ours, and it comes when it is known */
    reader_image(); start(3); unreal(); g_small = 2; p_scene(40, 1280, 720); CHECK(reads() == 90.0f && p_out() && !g_rm_left, "by the object: %.1f", reads());
    reader_image(); start(3); p_scene(40, 1280, 720); CHECK(reads() == 66.666664f && p_out() && g_rm_left && now().left, "not known: %.1f %s", reads(), fs_get(REC)); keep(); sec(30); CHECK(reads() == 90.0f, "known now: %.1f", reads());
    reader_image(); start(3); p_scene(40, 1280, 720); die(); start(3); CHECK(!touched() && now().crashed == 1 && !now().left, "a crash of that start: %s", fs_get(REC));
    g_small = 0;
    /* the scan-out is another one: nobody asks */
    reader_image(); start(3); keep(); g_small = 2; g_small_asked = 0; g_ups.own_w = 1280; g_ups.own_h = 720; frames(60, 1280, 720, 0, 0, 900); CHECK(!g_small_asked && reads() != 90.0f, "a smaller scan-out"); g_small = 0;
    /* a render rate, the player's own one too; a list of ratios goes on until the game ends */
    for (int own = 0; own < 2; own++) { rate_image(); start(3); volatile float *r = rate_object(own ? 0.9f : 1.0f); rate_play(60, r, 1); g_small = 2; rate_play(2, r, 1); g_small = 0; CHECK(*r == (own ? 0.9f : 1.0f) && p_out(), "the rate %.3f: %s", *r, fs_get(REC)); rate_play(60, r, 1); CHECK(*r == (own ? 0.9f : 1.0f) && p_out(), "and it stays"); start(3); CHECK(!touched() && p_out(), "the next start"); }
    for (int report = 0; report < 2; report++) {
        ratio_image(); start(3); ratio_play(60, 1); g_small = 2; ratio_play(60, 1); g_small = 0; CHECK(ratio_now() == 2 && now().none && now().small && now().left && g_rm_left && !rm_now() && row_ok(3, p_none), "ratio: %s", fs_get(REC));
        if (report) die(); start(3); CHECK(!touched() && p_out() && now().crashed == report, "ratio, the next start: %s", fs_get(REC)); start(0); start(3); CHECK(ratio_now() == 2, "off and on");
    }
}
static void p_flat(void)
{
    reader_image();
    for (int i = 1; i <= 3; i++) {   /* the scene keeps its size: two starts as ever, the third one ends it */
        start(3); keep(); p_scene(90, 1920, 1080); CHECK(reads() == 66.666664f && row_ok(3, "no effect so far, play on or set Off") && now().flat == i - 1, "start %d, under a minute: %s", i, fs_get(REC));
        p_scene(40, 1920, 1080); CHECK(now().flat == i && (i < 3 ? reads() == 66.666664f && !now().none && !now().ntried : reads() == 90.0f && p_out()), "start %d: %.1f %s", i, reads(), fs_get(REC));
        p_scene(200, 1920, 1080); CHECK(now().flat == i, "once in a start: %s", fs_get(REC));
    }
    start(3); CHECK(!touched() && p_out(), "left alone"); start(0); start(3); CHECK(reads() != 0.0f && !now().flat, "off and on: %s", fs_get(REC));
    /* the scene has the size after all: from the beginning again */
    reader_image(); for (int i = 0; i < 2; i++) { start(3); keep(); p_scene(140, 1920, 1080); } CHECK(now().flat == 2, "two"); p_scene(60, 1280, 720); CHECK(!now().flat && now().pick == 0 && (now().ok & 9) == 9, "it works: %s", fs_get(REC));
    /* no scene: a flat menu, one without depth tested draws, our menu open, a game that stands, a title screen for 50 seconds */
    for (int k = 0; k < 5; k++) {
        reader_image(); for (int i = 0; i < 5; i++) {
            start(3); keep(); g_ups.own_w = 1920; g_ups.own_h = 1080;
            if (k == 0) frames(300, 1920, 1080, 0, 0, 40); else if (k == 1) frames(300, 1920, 1080, 1920, 1080, 900);
            else if (k == 2) { p_scene(40, 1920, 1080); g_menu_open = 1; g_menu_edit.render_mode = 3; p_scene(300, 1920, 1080); g_menu_open = 0; }
            else if (k == 3) { p_scene(40, 1920, 1080); g_sz = 500; for (int s = 0; s < 300; s++) sec(0); g_sz = 0; } else p_scene(85, 1920, 1080);
        }
        CHECK(!now().flat && !now().none && reads() == 66.666664f, "k %d: %s", k, fs_get(REC));
    }
    /* seldom looked at, one frame in 50 seconds: behind the verdict it takes two more of them */
    { reader_image(); start(3); keep(); g_every = 50; uint32_t at = 0; for (int i = 0; i < 900 && !now().flat; i++) { p_scene(1, 1920, 1080); if (g_rm.result < 0) at = gv_target_scans(); } g_every = 1; CHECK(now().flat == 1 && gv_target_scans() >= at + 3u, "%u looks behind %u: %s", gv_target_scans() - at, at, fs_get(REC)); }
    /* players' Pros at 4K: the scene has what 53 and 47 percent make of it, the verdict asks for another size. Nothing may be taken away there */
    static const struct { const char *size; int m; float pct; uint32_t w, h; } pro[2] = { { "3840x2160 2721x1531 end\n", 2, 53.0f, 2036, 1144 }, { "3840x2160 2716x1528 end\n", 3, 47.0f, 1805, 1016 } };
    for (int k = 0; k < 2; k++) for (int other = 0; other < 2; other++) {
        reader_image(); g_is_neo = 1; fs_put(SIZE, pro[k].size);
        for (int i = 0; i < 4; i++) { start(pro[k].m); if (i < 3) CHECK(reads() == pro[k].pct, "%.1f percent", reads()); keep(); p_scene(150, other ? 2720 : pro[k].w, other ? 1530 : pro[k].h); CHECK(g_rm.result == 0 || g_rm.k < 0, "no effect, by the size of the mode"); }
        CHECK(other ? p_out() : !now().flat && !now().none && reads() == pro[k].pct, "a Pro, %d %d: %s", k, other, fs_get(REC)); g_is_neo = 0;
    }
    /* half the size has a verdict of its own; a rate; the sizes of the running game count like starts */
    reader_image(); start(4); keep(); p_scene(300, 1920, 1080); { RmRec r = now(); CHECK(!r.flat && rm_why(&r, 0) == 1 << 4, "half: %s", fs_get(REC)); }
    rate_image(); for (int i = 0; i < 3; i++) { start(3); volatile float *r = rate_object(1.0f); rate_play(140, r, 0); CHECK(i < 2 ? *r == 0.6667f : *r == 1.0f && p_out(), "a rate, start %d: %.3f %s", i, *r, fs_get(REC)); }
    reader_image(); start(3); keep(); for (int m = 3; m >= 1; m--) { g_cfg.render_mode = m; p_scene(140, 1920, 1080); } CHECK(code_reads() == 90.0f && p_out(), "three sizes in one game: %.1f %s", code_reads(), fs_get(REC));
    /* the record */
    { RmRec r[RM_LINES], q[RM_LINES]; char t[RM_TEXT]; memset(r, 0, sizeof(r));
      for (int i = 0; i < RM_LINES; i++) { r[i].list = 0xFFFFFFFFu; snprintf(r[i].app, 8, "99.999"); r[i].none = 1; r[i].pick = r[i].open = 359; r[i].ok = 63; r[i].mode = 4; r[i].again = r[i].crashed = 99; r[i].crash = 9007199254740991LL; r[i].foreign = r[i].left = r[i].counts = r[i].small = 1; r[i].flat = 3;
          for (int j = 0; j < RM_TRIED; j++) { r[i].tried[j].k = (uint16_t)(344 + j); r[i].tried[j].why = 31; } r[i].ntried = RM_TRIED; }
      CHECK(rm_write(t, RM_TEXT, "TITLE00001", r, RM_LINES) > 0 && rm_read(t, "TITLE00001", q) == RM_LINES && !memcmp(&q[3], &r[3], sizeof(r[0])), "the longest record: %s", t); }
    clean();
}
int main(int argc, char **argv)
{
    g_talk = argc > 1; (void)argv;
    m_crashes(); a_off(); b_search(); c_proven(); c_other_sizes(); c_menu(); c_memo(); d_closed(); e_record(); f_flags(); g_unreal(); g_reader(); i_scene(); j_half(); k_live(); l_rate(); l_menu(); l_ratio(); l_scaler(); l_places(); l_rounding(); l_menus(); l_wanted(); l_file(); m_shares(); n_pro(); o_refused(); h_menu(); p_small(); p_flat();
    printf("%d failures\n", bad);
    return bad != 0;
}
"""


def run(name: str, rmode: str, uscale: str = USCALE) -> tuple[int, str]:
    c, bc = OUT / f"{name}.c", OUT / f"{name}.bc"
    body = [PRE, heal, gate, "static BetaExpState g_bx;\n", real, marker, ups, '#include "opt_status.h"\n', RSCALE, uscale,
            '#define GV_HAS_SCENE_SMALL 1\nstatic int g_small, g_small_asked; static int gv_scene_small(void) { g_small_asked++; return g_small; }\n', rmode, WATCH, T]
    c.write_text("\n".join(body).replace("#pragma once\n", ""), encoding="utf-8", newline="\n")
    r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-w", "-I", str(SRC), "-emit-llvm", "-c", str(c), "-o", str(bc)],
                       capture_output=True, text=True)
    if r.returncode:
        return 2, r.stderr[:3000]
    r = subprocess.run([str(LLVM / "lli.exe"), str(bc), *sys.argv[1:]], capture_output=True, text=True, errors="replace")
    return r.returncode, r.stdout[-6000:] + r.stderr[-1500:]


OUT.mkdir(parents=True, exist_ok=True)
rc, out = run("t", RMODE)
print(out)
fail = rc != 0
# a broken copy has to be noticed; three at a time
M = []
for name, a, b in (
    ("no_mark", "    if (!rm_save()) {\n        r->open = -1;", "    if (0) {\n        r->open = -1;"),
    ("rank", "return c->prot & 2 ? 0 : 4;", "return 4;"),
    ("limit", "if (out >= RM_MAX_TRIES || dead >= RM_MAX_DEAD) return -1;", ""),
    ("blame", "if (died && !proven) rm_blame();", ""),
    ("left", "    g_rm_left = !good;\n", ""),
    ("blame_strikes", "    rm_unstrike();\n", ""),
    ("blame_verdict", '!strncmp(t, "armed", 5)', "1"),
    ("blame_older", "        if (!i) i = 1;", "        if (0) i = 1;"),
    ("blame_camvec", 'const int two = i == 3 && strstr(t, " 2") != NULL;', "const int two = 0;"),
    ("blame_pad_held", ' && !strstr(t, "tries -")', ""),
    ("reader_last", "    rm_choose(base);\n    if (g_rm.k < 0 ||", "    return 0;\n    if (g_rm.k < 0 ||"),
    ("reader_size", "(rm_is_reader(l) ? 0 : 1 << 3)", "1 << 3"),
    ("reader_menu", "rm_is_reader(&g_rs) ? draws < 128u || has", "rm_is_reader(&g_rs) ? rm_effect(g_rm.mode, g_rm_w[g_rm.mode], g_rm_h[g_rm.mode], w, h, draws)"),
    ("scene_chance", "return has && t_w <= g_rm_w[mode] + 16u && t_h <= g_rm_h[mode] + 16u;", "return has;"),
    ("scene_size", "return has && t_w", "return t_w"),
    ("scene_menu", "if (draws < 128u) return -1;", "if (draws < 128u) return 0;"),
    ("scene_scans", "(!alone || draws < 128u || scans != g_rm.from)", "1"),
    ("scene_noscan", "if (good < 0 && !draws && flips >= 4u * RM_FLIPS) good = 0;", ""),
    ("reader_upscaler", "    if (rm_is_reader(&g_rs)) {\n        STAGE", "    g_ups_auto = 1;\n    if (rm_is_reader(&g_rs)) {\n        STAGE"),
    ("other_dead", "if ((r->ok & 0x1E) && mode < 3) why &= ~(1 << 3);", ""),
    ("other_none", "if (mode != RM_HALF && r->pick == k && (r->ok & 1) &&", "if (0 &&"),
    ("menu_watch", "(g_rm.result < 0 || !firm)", "(g_rm.result < 0)"),
    ("menu_fault", "if (r->open >= 0 && r->seen != RM_NOEFF) g_rm_trying = !firm;", ""),
    ("noeff_mark", "r->open = k; r->seen = RM_NOEFF; r->again = 0;", "r->open = -1; r->again = 0;"),
    ("noeff_held", "(proven || r->seen == RM_NOEFF)", "(proven)"),
    ("noeff_trial", "if (r->open >= 0 && r->seen != RM_NOEFF) g_rm_trying", "if (r->open >= 0) g_rm_trying"),
    ("noeff_after", "    if (good && r->seen == RM_NOEFF) r->seen = 1;\n", ""),
    ("menu_two", ": firm ? 2 : *died ? 1 : 3)", ": proven ? 2 : *died ? 1 : 3)"),
    ("early_dies", "const int early = !crash && !r->seen;", "const int early = 0;"),
    ("early_ever", "(early ? proven ? 3 : 2 :", "(early ? 99 :"),
    ("early_proven", "(early ? proven ? 3 : 2 :", "(early ? 2 :"),
    ("black", "g_rm.r->seen = 3; rm_save();", ""),
    ("black_slow", "!was || was == 3 || s == 0", "!was || (was != 3 && s == 0)"),
    ("forget", "for (int i = 0; i < g_rm.n && g_title_upgraded; i++) stamped", "for (int i = 0; i < 0; i++) stamped"),
    ("forget_crash", "    if (r->crashed) {\n        const int ok = g_is_neo", "    if (0) {\n        const int ok = g_is_neo"),
    ("forget_old", "const int old = !r->counts && dead >= RM_MAX_CRASHED;", "const int old = 0;"),
    ("forget_old_ever", "const int old = !r->counts && dead", "const int old = dead"),
    ("forget_all", "if (r->tried[i].why & 1) { r->tried[n].k", "if (0) { r->tried[n].k"),
    ("menu_pick", "if (!(r->ok & 0x1E)) { r->pick = -1; r->ok = 0; }", ""),
    ("menu_blame", "        proven = rm_firm(r, k, r->mode);\n", ""),
    ("menu_size", "if (!seen && r->pick == k && (r->ok & 1) && !rm_proven(r, k, mode)) { r->again = 0; return; }", ""),
    ("memo", "if (g_rm.k < 0) { rm_memo(); return; }", "if (g_rm.k < 0) return;"),
    ("memo_mine", "g_rm.memo || !g_rm.n ||", "g_rm.memo ||"),
    ("live_way", "if (m != was) g_rm_stay = -1;", "if (0) g_rm_stay = -1;"),
    ("live_mark", "if (k >= 0) rm_begin(r, k, m, rm_crash_sig());\n    else {", "if (k < 0) {"),
    ("live_back", "} else if (g_us_by == 2) us_point(&g_us, g_us_game);", "}"),
    ("live_own", "if (g_us_by == 1 && g_rm.k < 0 && g_us_game) us_two(", "if (0) us_two("),
    ("live_new", "g_rm.result = g_rm.last = -1; g_rm.same = g_rm.sure = g_rm.small = 0;", ""),
    ("rate_back", "g_rm.k >= 0 ? rr_share", "g_rm.k >= 0 && g_rm.result ? rr_share"),
    ("rate_near", "off < (g_rr.fresh ? 0.101f : 0.03f)", "off == 0.0f"),
    ("rate_fresh", "(g_rr.fresh ? 0.101f : 0.03f)", "0.03f"),
    ("rate_over", "if (g_rr.over > 2u) {", "if (0) {"),
    ("rate_again", "if (g_rr.over >= 3u) { g_rr.over = g_rr.fresh = 0; g_rr_put = 0.0f; }", ""),
    ("rate_mute", "g_rm.k >= 0 && g_rr.over > 2u) return OPT_RM_BACK;", "0) return OPT_RM_BACK;"),
    ("menu_look", " || (g_menu_open && g_menu_edit.render_mode > 0)", ""),
    ("menu_said", "    if (want && rm_ready() && (!g_rs_ue_done || g_rm_busy) && g_menu_open) return OPT_RM_LOOK;", "    ;"),
    ("menu_pick_live", "    if (want != g_cfg.render_mode && (rm_can(want) || (g_rs_ue.n && !g_rs_ue_read))) return OPT_RM_PICK;\n", ""),
    ("menu_pick_var", "(rm_can(want) || (g_rs_ue.n && !g_rs_ue_read))) return OPT_RM_PICK;", "rm_can(want)) return OPT_RM_PICK;"),
    ("rate_first", "if (now < g_rr.first) *v = g_rr.first;", ""),
    ("unseen", "const int unseen = !good && rm_is_reader(&g_rs) && g_rm.mode != RM_HALF;", "const int unseen = 0;"),
    ("flat_menu", "!g_rm.sure && !rm_firm(g_rm.r, g_rm.k, g_rm.mode)) return OPT_RM_TRY;", "0) return OPT_RM_TRY;"),
    ("wanted", "if (on) { open = r->open; r->open = -1;", "if (on) { open = r->open;"),
    ("wanted_no", "else { r->open = open; open = -1; }", "else open = -1;"),
    ("share_near", "taken[i] - want > want - (taken[i + 1] < want ? taken[i + 1] : want)", "1"),
    ("share_list", "1440, 1260, 1080, 900, 720", "1440, 1206, 1080, 954, 720"),
    ("share_twice", "while (i < RM_NTAKEN && taken[i] >= rows) i++;", ""),
    ("share_base", "if (full_h == 1080u) rows = so", "if (0) rows = so"),
    ("share_low", "rows = taken[i < RM_NTAKEN || (m == 4 && !so) ? i : RM_NTAKEN - 1];", "rows = taken[i];"),
    ("share_scanout", "const int so = g_is_neo > 0 && g_rm_full.so_h == full_h;", "const int so = 0;"),
    ("share_scene", "const int so = g_is_neo > 0 && g_rm_full.so_h == full_h;", "const int so = g_is_neo > 0;"),
    ("share_half", "(m == 4 && !so)", "m == 4"),
    ("share_pro", "(g_is_neo > 0 ? g_rm_pro_h : g_rm_base_h)[mode]", "g_rm_base_h[mode]"),
    ("same_out", " | rm_same(mode))) != 0; }", " | 1 << mode)) != 0; }"),
    ("same_proven", "(r->ok & rm_same(mode)); }", "(r->ok >> mode & 1); }"),
    ("refused_own", "r->open >= 0 && !own && ", "r->open >= 0 && "),
    ("refused_own_rows", "h >= g_rm_full.so_h && h - g_rm_full.so_h < 16u;", "h == g_rm_full.so_h;"),
    ("refused_half", "if (half || m == g_rm.mode) rm_mark(", "if (m == g_rm.mode) rm_mark("),
    ("refused_all", "if (half || m == g_rm.mode) rm_mark(", "rm_mark("),
    ("refused_open", "        r->open = -1; r->again = 0;\n        g_rm.k = -1;", "        g_rm.k = -1;"),
    ("refused_ends", "g_rm.k = -1; g_rm.result = 0;\n        g_rm_trying = 0;", "g_rm_trying = 0;"),
    ("refused_left", "g_rm_trying = 0; g_rm_left = 1;   // RM_TRYING", "g_rm_trying = 0;   // RM_TRYING"),
    ("refused_save", "const int kept = rm_save();", "const int kept = 1;"),
    ("refused_dark", "(rm_dark() || (h >= g_rs_cmd.h && h - g_rs_cmd.h < 16u))", "(h >= g_rs_cmd.h && h - g_rs_cmd.h < 16u)"),
    ("refused_late", "(rm_dark() || (h >= g_rs_cmd.h && h - g_rs_cmd.h < 16u))", "rm_dark()"),
    ("refused_any", " && (rm_dark() || (h >= g_rs_cmd.h && h - g_rs_cmd.h < 16u))) {", ") {"),
    ("refused_round", "const int half = w % 16u || h < rows || h - rows > 15u;", "const int half = w * 9u != h * 16u;"),
    ("refused_reader", "if (g_rm.k < 0 || !g_rm.r || rm_is_reader(&g_rs) || !rm_lock(200)) return;", "if (g_rm.k < 0 || !g_rm.r || !rm_lock(200)) return;"),
    ("refused_proven", "!own && !rm_proven(r, k, g_rm.mode) && (rm_dark()", "!own && (rm_dark()"),
    ("lock_none", "    for (; __atomic_exchange_n(&g_rm_lock, 1u, __ATOMIC_ACQUIRE); ms--) {", "    for (; 0; ms--) {"),
    ("lock_ever", "        if (ms <= 0) return 0;", "        if (ms <= -900) return 0;"),
    ("lock_io", "static void rm_io(void) { if (!rm_lock(0)) return; rm_io_step(); rm_unlock(); }", "static void rm_io(void) { rm_io_step(); }"),
    ("lock_live", "    else if (rm_can(m) && rm_lock(0)) {", "    else if (rm_can(m)) {"),
    ("lock_live_kept", "        if (!rm_change(m)) g_rm_stay = m;\n        rm_unlock();\n", "        if (!rm_change(m)) g_rm_stay = m;\n"),
    ("lock_kept", "static void rm_unlock(void) { __atomic_store_n(&g_rm_lock, 0u, __ATOMIC_RELEASE); }", "static void rm_unlock(void) { }"),
    ("proof_size", "    if (g_is_neo > 0) r->ok = 0;", "    ;"),
    ("proof_base", "    if (g_is_neo > 0) r->ok = 0;", "    r->ok = 0;"),
    ("no_smaller", "    if (g_is_neo > 0 && !rm_is_reader(&g_rs) && g_rm_h[m] >= g_rm_full.h) k = -1;", "    ;"),
    ("pro_order", "if (c->full) return 6;", ""),
    ("pro_unseen", "g_rm.learn_s < RM_LEARN_S ? OPT_RM_TRY : OPT_RM_UNSEEN", "OPT_RM_TRY"),
    ("pro_still", "flips != g_rm.learn_flips && ", ""),
    ("pro_asked", "if (!g_rm.asked && g_ups.own_w) {", "if (0) {"),
    ("pro_other", " && f.so_w == g_ups.own_w && f.so_h == g_ups.own_h", ""),
    ("pro_most", "if (s_w * s_h > l->w * l->h)", "if (1)"),
    ("half_first", "(rm_is_reader(l) || (r->pick >= 0 && (r->ok & RM_ROOM)))", "1"),
    ("half_room", "g_ups.own_w == UPS_OUT_W || g_ups.half ? RM_ROOM : 0", "RM_ROOM"),
    ("half_helper", "good = rm_scene_half(w, h, z);", "(void)z;"),
    ("half_few", "if (zdraws < RM_ZDRAWS) return -1;", ""),
    ("pro_menu", "if (want && rm_ready() && (!g_rs_ue_done", "if (want && (!g_rs_ue_done"),
    ("half_costs", "rm_mark(r, k, mode == RM_HALF ? RM_HALF : 0);", "rm_mark(r, k, 0);"),
    ("half_loses", "if (mode == RM_HALF) r->ok &= ~(1 << RM_HALF);\n        else if", "if"),
    ("half_next", "const int next = g_rm.mode == RM_HALF ? RM_HALF - 1 : g_rm.mode;", "const int next = g_rm.mode;"),
    ("half_trace", "if (g_rm.want == RM_HALF && g_rm.mode != RM_HALF &&", "if (g_rm.mode != RM_HALF &&"),
    ("crashed_limit", "r->crashed >= RM_MAX_CRASHED && !rm_firm(r, r->pick, mode) ? -1 : rm_left(l, r, mode);", "rm_left(l, r, mode);"),
    ("crashed_proven", "r->crashed >= RM_MAX_CRASHED && !rm_firm(r, r->pick, mode) ?", "r->crashed >= RM_MAX_CRASHED ?"),
    ("crashed_closed", "if (crash && !rm_firm(r, k, r->mode)) r->crashed++;", "if (*died && !rm_firm(r, k, r->mode)) r->crashed++;"),
    ("crashed_own", "if (crash && !rm_firm(r, k, r->mode)) r->crashed++;", "if (crash) r->crashed++;"),
    ("crashed_scene", "    if (seen) r->crashed = 0;\n", ""),
    ("crashed_menu", "    if (seen) r->crashed = 0;\n", "    r->crashed = 0;\n"),
    ("crashed_none", "return r->crashed >= RM_MAX_CRASHED ? OPT_RM_CRASHED : OPT_RM_NOSIZE;", "return OPT_RM_NOSIZE;"),
    ("crashed_off", "again = r->retry || (!g_cfg.render_mode && r->crashed >= RM_MAX_CRASHED);", "again = r->retry;"),
    ("crashed_off_live", "if (r && !g_cfg.render_mode && r->crashed >= RM_MAX_CRASHED) {", "if (0) {"),
    ("crashed_retry", "again = r->retry ||", "again ="),
    ("crashed_prev", 'rm_crash_sig_of(r->retry ? ".prev.txt" : ".txt")', 'rm_crash_sig_of(".txt")'),
    ("crashed_left", "    r->left = !good && r->open < 0;\n", ""),
    ("crashed_refused", "        r->left = 1;\n", ""),
    ("crashed_left_blame", "{ r->crashed++; rm_blame(); }", "r->crashed++;"),
    ("crashed_not_written", "g_rm_left = g_rm.r->left = 0;\n    rm_save();", "g_rm_left = 0;"),
    ("crashed_row", "    if (want && g_rm.r && rm_next(&g_rs, g_rm.r, want) < 0 && rm_left(&g_rs, g_rm.r, want) >= 0) return OPT_RM_CRASHED;", "    ;"),
    ("crashed_row_on", "    if (g_rm.st == OPT_RM_CRASHED && (!want || rm_next(&g_rs, g_rm.r, want) >= 0)) return OPT_RM_OPEN;", "    ;"),
    ("small_reader", "gv_scene_small() > 1)", "0)"),
    ("small_via", "gv_scene_small() > 1)", "gv_scene_small())"),
    ("back_live", "    rm_change(g_rm.want);\n", "    g_rm.k = -1;\n"),
    ("back_mark", "    rm_mark(r, k, 0);\n    r->open = r->pick = -1;", "    r->open = r->pick = -1;"),
    ("back_object", "g_us_game = rs_ue_value(&g_rs_ue, vcfg_va_readable);", ";"),
    ("back_ratio", "const int ratio = g_rs.c[0].kind == RS_RATIO;\n    rm_useless", "const int ratio = 0;\n    rm_useless"),
    ("back_left", "if (g_rm_left) { r->left = 1; rm_save(); }", ""),
    ("again_start", "if (!g_cfg.render_mode && rm_again(r)) {", "if (0) {"),
    ("again_live", "if (r && !g_cfg.render_mode && rm_again(r)) {", "if (0) {"),
    ("again_mark", "r->tried[i].why &= (uint16_t)~1;", ";"),
    ("flat_title", "#define RM_FLAT_S 60 ", "#define RM_FLAT_S 5 "),
    ("flat_looks", "#define RM_FLAT_SCANS 3u", "#define RM_FLAT_SCANS 0u"),
    ("flat_one", "#define RM_FLATS 3 ", "#define RM_FLATS 1 "),
    ("flat_scene", "gv_scene_target(&w, &h) < RM_ZDRAWS || rm_follows()", "rm_follows()"),
    ("flat_follows", " || rm_follows()) return 0;", ") return 0;"),
    ("flat_once", "if (g_rm.flat || g_rm.small", "if (g_rm.small"),
    ("flat_open", "flips == was || g_menu_open) return 0;", "flips == was) return 0;"),
    ("flat_still", "flips == was || g_menu_open) return 0;", "g_menu_open) return 0;"),
    ("flat_works", "    if (seen) r->flat = 0;\n", ""),
    ("flat_half", "g_rm.result != 0 || g_rm.mode == RM_HALF ||", "g_rm.result != 0 ||"),
    ("flat_live", "g_rm.flat_s = g_rm.flat = 0; g_rm.flat_n = 0;", ""),
    ("verdict", "return draws < 128u || (t_w <= so_w + 16u && t_h <= so_h + 16u);", "return 1;"),
):
    assert RMODE.count(a) == 1, name
    M.append((name, RMODE.replace(a, b), USCALE, 1))

for name, a, b in (   # the search for the list of ratios
    ("ratio_five", "{ 5, 6 }", "{ 4, 5 }"),
    ("ratio_field", "if (r->n && r->field != field) break;", ""),
    ("ratio_uses", "r->uses == 2u &&", ""),
    ("ratio_writer", "return r->puts == 1u &&", "return"),
    ("ratio_jump", "(p[-2] == 0x0Fu && (p[-1] & 0xF0u) == 0x80u)", "0"),
    ("ratio_short", "(p[0] == 0xEBu || (p[0] & 0xF0u) == 0x70u)", "(0)"),
    ("ratio_needed", " || next[0] != 0x8Bu || (next[1] >> 3 & 7u) != e || next[1] >> 6 == 3u) continue;", ") continue;"),
    ("ratio_one", "if (r->over && (r->over != over || r->under != under)) { r->other++; return; }", ""),
    ("places_id", "g_rp.id != g_rp_id ||", ""),
    ("places_sum", "g_rp.sum != rp_sum() ||", ""),
    ("places_bytes", "rp_all((uintptr_t)text, 1) != g_rp.bytes)", "!rp_all((uintptr_t)text, 1))"),
    ("places_base", "    (void)rp_all(0u - (uintptr_t)g_rp_text, 0);\n", ""),
    ("places_flag", "if (g_rs_file || g_rp_kind || !g_rp_text) return;", "if (g_rp_kind || !g_rp_text) return;"),
    ("ratio_front", "!rq_front(p[-3 - (int)d]) || ", ""),
    ("ratio_boots", "r->boots != 1u ||", "!r->boots ||"),
    ("rate_walk", "if (w != RW_YES || (field & 3u)", "if ((field & 3u)"),
    ("walk_end", "if ((i.flow == RI_JUMP || i.flow == RI_END) && over < q + n) return RW_NO;", ""),
    ("walk_sets", "if (i.sets >> reg & 1u) return over > q ? RW_DOUBT : RW_NO;", ""),
    ("places_seg", "g_rp_id = fnv1a_bytes(g_rp_id, seg, sizeof(seg));", ""),
    ("places_in", "        return 1;\n    }\n    return 0;\n}\nstatic uint32_t rp_all", "        return 1;\n    }\n    return 1;\n}\nstatic uint32_t rp_all"),
    ("places_order", "paddq %%xmm0, %%xmm1", "paddq %%xmm2, %%xmm1"),
    ("ratio_twice", "|| (uintptr_t)a == r->last", ""),
    ("ratio_all", " && sceKernelMprotect((void *)r->boot, 6, VM_PROT_ALL) == 0);", ");"),
    ("ratio_turned", "        const uintptr_t t = over; over = under; under = t;\n", ""),
):
    assert USCALE.count(a) == 1, name
    M.append((name, RMODE, USCALE.replace(a, b), None))   # it may also die of an address it has not found
with concurrent.futures.ThreadPoolExecutor(3) as ex:
    for (name, _, _, good), (rc, out) in zip(M, ex.map(lambda m: run("m_" + m[0], m[1], m[2]), M)):
        if rc in (0, 2) or (good and rc != good):
            print(f"FAIL: the copy without \"{name}\" gives {rc}\n{out[-400:]}")
            fail = True
print(f"{len(M)} broken copies")

# main.c: where the pieces are called, the config key, the crash handler
load = MAIN[MAIN.index("load_early_adapt_cfg();"):]
order = [load.index(x) for x in ("rm_last_start();", "beta_exp_heal();", "safe_marker(0)", "rs_boot();")]
for ok, what in (
    (order == sorted(order), "plugin_load: the last start is settled before the self-healers, the image changed after them"),
    ('strcmp(key, "render_mode") == 0) c->render_mode = (val >= 1 && val <= 4) ? val : 0;' in MAIN, "the config key"),
    ("g_cfg.render_mode   = c.render_mode;" in MAIN, "the early config"),
    (0 < MAIN.index("    io_started = 1;\n    bw_stop();\n") < MAIN.index("scePthreadCreate(&th2, NULL, io_thread") and "num=%d\", handle, startIndex, bufferNum);\n    bw_start();\n" in MAIN,
     "the black watch runs from the first RegisterBuffers on and is over before the io thread starts"),
    (0 < MAIN.find("\n    gv_half_wide = g_is_neo;") < MAIN.index("\n    rs_boot();"), "a Pro counts checkerboard targets"),
    (re.search(r"c->render_mode\s+= 0;", MAIN), "off by default"),
    ('    fprintf(f, "render_mode = %d\\n", c.render_mode);' in MAIN, "the menu's save"),
    ("case OPT_ROW_RENDER: c->render_mode = (c->render_mode + (dir > 0 ? 1 : 4)) % 5; break;" in MAIN, "left / right"),
    (MAIN.count("opt_menu_add_render(vis, nvis, os.rm)") == MAIN.count("nvis = opt_menu_rows_cv(") == 4, "the row is drawn and counted the same way"),
    ("if (g_rs_cmd.mode == 2) attr = rs_scanout_note(attr, &rs_attr);" in MAIN, "1440x810 is a size of a tag start too: only that start may change it"),
    ("} else if (RM_TRYING) {" in read("debug_hooks.h"), "a crash on trial adapts nothing"),
    (read("debug_hooks.h").count("        sceKernelUnlink(LOG_DIR \"/hz_try\");") == 2 and all(re.search(w + r"_TRYING\) \{\n        sceKernelUnlink\(LOG_DIR \"/hz_try\"\);", read("debug_hooks.h")) for w in ("RM", "UA")),
     "a crash on trial takes no output rate from the game"),
    ("int ss_early = (RM_TRYING || __atomic_load_n(&g_late60_active" in MAIN and "&& !RM_TRYING &&\n            strcmp(why, \"FLIP COUNT\") != 0" in MAIN,
     "a refusal at a size on trial leaves the reserve and the pool for the next start"),
    ("    rm_answer(rn, attr);\n" in MAIN[MAIN.index("ml_make_room(\"VideoOut refused the game's buffers\");"):][:260], "a size VideoOut does not take is marked in the game's own registration"),
    ("int32_t rd = vo_register_raw(handle, startIndex, addresses, bufferNum, attr);" in MAIN and "                rm_answer(rd, attr);\n" in MAIN, "the deferred registration: the retry with the exact rows, and the mark"),
    ("        rm_answer(r0, attr);\n        s_slot0_extended = 0;\n" in MAIN, "the game's later buffers: the mark"),
    ("#define RM_TRYING (g_rm_trying || g_rm_left)" in MAIN, "nor does one after a size without effect"),
    ('"render_mode"' in (ROOT / "launcher/src/main.c").read_text(encoding="utf-8", errors="replace"), "the app keeps the key"),
):
    if not ok:
        print("FAIL:", what)
        fail = True
print("test_render_mode:", "FAIL" if fail else "PASS")
sys.exit(1 if fail else 0)
