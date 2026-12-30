#!/usr/bin/env python3
"""UNCAP AUTO (feat120 AUTO): the menu row "Unlock FPS" (classic/source/uncap_auto.h, config key uncap_auto).

render_scale.h, ue_scale.h, render_mode.h, uncap.h, neomap.h and uncap_auto.h are compiled unchanged around a small console (files in
memory with a disk behind them, a clock, a game image of made-up machine code). A "start" is what plugin_load and the io
thread do. The game's rate, picture and end depend on which of its functions are told "this is a Pro".
A. the rule: images of random functions, each with a known set of evidence; the candidates have to be the ones, and in the
   order, that follow from how the image was made. A frame rate alone, a larger picture, the video output, a function that
   only hands the answer on, evidence too far away or in the next function, another question: no candidate.
B. off: nothing read, scanned or written; a PS4 Pro the same.
C. the first start: limited, fast, never judged, held by the plugin itself; it never changes the game. A fast menu and a
   slow world in every order, in one start and in several: "limited" stays, "fast" ends nothing.
D. every line of the verdict table, before and after a verdict, and how many starts change the game.
E. the record: every cut, damaged copies, another title, an update of the game, a disk that cannot be written.
F. the power goes at every single write, before it and in the middle of it: the game is never changed without the mark on
   the disk, and the search ends at the same place.
G. a flag file, the census, a render size on trial or proven; the self-healers are not told about a start on trial.
J. the engine's own limit (Unreal Engine 4): on trial and proven in the running game, switched on and off there, together with
   the places and with a render size; no effect, another limit, deaths, a cut of the power: never held without the mark.
I. a full GPU, which holds a free game at an even 30 as well: three runs of the console, second by second, and a model of a
   game by what its frames cost. The pauses without generated frames: what they say, how many there are, what ends them.
   The shortest way for "Render scale" and "Unlock FPS" together. Frames are counted while something is open.
H. the texts of the row and its place in the menu.
Then the same program with broken copies of the headers has to fail.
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
OUT = ROOT / "build" / "tests" / "uncap_auto"


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def fn(s: str, head: str) -> str:
    a = s.index(head)
    return s[a:s.index("\n}\n", a) + 3]


MAIN, UPS, RSCALE, RMODE, UAUTO = read("main.c"), read("upscale.h"), read("render_scale.h"), read("render_mode.h"), read("uncap_auto.h")
USCALE = read("ue_scale.h")   # render_mode.h uses it for Unreal 4
RSCALE = RSCALE[:RSCALE.index("static const VoAttr *rs_scanout_note(")]
heal = MAIN[MAIN.index("/* beta heal core */"):MAIN.index("/* end beta heal core */")]
gate = MAIN[MAIN.index("/* mem gate core */"):MAIN.index("/* end mem gate core */")]
ups = (UPS[UPS.index("typedef struct { int on; uint32_t c100; } UpsCfg;"):UPS.index("// Which scan-outs the stage takes")]
       + fn(UPS, "static int ups_size_ok(") + "static int g_ups_auto = 0;\n")
real = "".join(fn(MAIN, h) for h in ("static uint32_t fnv1a_bytes(", "static int flag_fd_text(", "static int mem_read_text("))
marker = fn(MAIN, "static void safe_path(") + fn(MAIN, "static int safe_marker(") + fn(MAIN, "static int beta_exp_write(")

PRE = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_DIR "/data/bb_probe"
#define INJECT_AFTER_FLIPS 120
#define VM_PROT_READ 1
#define VM_PROT_WRITE 2
#define VM_PROT_ALL 7
#define VCFG_IS_BETA 1
#define UPS_OUT_W 1920u
#define UPS_OUT_H 1080u
#define NEO_SELF 0x65, 0x48, 0x8B, 0x04, 0x25, 0x30, 0x00, 0x00, 0x00   /* mov rax, gs:[0x30]: the thread, as Windows has it */
__declspec(dllimport) void *VirtualAlloc(void *, size_t, unsigned long, unsigned long);
/* files in memory; data = what a program reads, disk = what is left when the power goes. The mark of a write: `cut` */
typedef struct { char path[96]; char data[2048], disk[2048]; long n, dn, mtime; int used; } F;
static F g_fs[24];
static struct { int f; long pos; } g_fd[8];
static long g_mt = 100;
static int g_opens, g_writes, g_pages, g_modlists, g_readonly, g_refuse;
static int g_ops, g_cut, g_half, g_dead;               /* disk operations so far; the one the power goes at; in its middle */
static F *fs_find(const char *p) { for (int i = 0; i < 24; i++) if (g_fs[i].used && !strcmp(g_fs[i].path, p)) return &g_fs[i]; return 0; }
static int gone(void) { if (!g_dead && g_cut && ++g_ops == g_cut) g_dead = 1; return g_dead; }
static int sceKernelOpen(const char *p, int flags, int mode)
{
    F *f = fs_find(p);
    g_opens++;
    if (flags && (g_readonly || gone())) return -1;
    if (!f && !flags) return -1;
    for (int i = 0; !f; i++) if (!g_fs[i].used) { f = &g_fs[i]; memset(f, 0, sizeof(*f)); f->used = 1; snprintf(f->path, 96, "%s", p); }
    if (flags) { f->n = f->dn = 0; f->mtime = ++g_mt; g_writes++; }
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
    const int was = g_dead;
    if (f->n + (long)n >= (long)sizeof(f->data)) return -1;
    if (gone()) { if (!was && g_half) { memcpy(f->disk, b, n / 2); f->dn = (long)(n / 2); } return -1; }
    memcpy(f->data + f->n, b, n); f->n += (long)n; f->data[f->n] = 0; f->mtime = ++g_mt;
    memcpy(f->disk, f->data, (size_t)f->n / 3); f->dn = f->n / 3;                  /* until the fsync a part of it at most */
    return (long)n;
}
static int sceKernelClose(int fd) { g_fd[fd - 3].f = 0; return 0; }
static int sceKernelFsync(int fd) { F *f = &g_fs[g_fd[fd - 3].f - 1]; if (gone()) return -1; memcpy(f->disk, f->data, sizeof(f->disk)); f->dn = f->n; return 0; }
static int sceKernelUsleep(unsigned us) { (void)us; return 0; }   /* rm_lock: one thread here, so nobody holds it */
static int sceKernelMkdir(const char *p, int m) { return 0; }
static int sceKernelUnlink(const char *p) { F *f = fs_find(p); if (!f || gone()) return -1; f->used = 0; return 0; }
static int sceKernelRename(const char *a, const char *b) { F *f = fs_find(a), *o = fs_find(b); if (!f || gone()) return -1; if (o) o->used = 0; snprintf(f->path, 96, "%s", b); return 0; }
static void power(void) { for (int i = 0; i < 24; i++) { F *f = &g_fs[i]; memcpy(f->data, f->disk, sizeof(f->data)); f->n = f->dn; f->data[f->n] = 0; } memset(g_fd, 0, sizeof(g_fd)); g_dead = g_cut = g_ops = 0; }   /* back on */
typedef struct { struct { long tv_sec; } st_mtim; long st_size; } Ps4Stat;
static int ps4_stat(const char *p, Ps4Stat *st) { F *f = fs_find(p); if (!f) return -1; st->st_mtim.tv_sec = f->mtime; st->st_size = f->n; return 0; }
static void fs_put(const char *p, const char *t) { int fd = sceKernelOpen(p, 0x601, 0); if (fd < 0) return; sceKernelWrite(fd, t, strlen(t)); sceKernelFsync(fd); sceKernelClose(fd); }
static const char *fs_get(const char *p) { F *f = fs_find(p); if (!f) return ""; f->data[f->n] = 0; return f->data; }

typedef int64_t off_t;
typedef int OrbisKernelModule;
typedef void *OrbisPthread;
typedef struct { void *unk01, *unk02; int64_t offset; int32_t unk04; } OrbisKernelVirtualQueryInfo;
typedef struct { void *address; uint32_t size; int32_t prot; } Seg;
typedef struct { size_t size; char name[256]; Seg segmentInfo[4]; uint32_t segmentCount; } OrbisKernelModuleInfo;
enum { STUBS = 0x100, TLEN = 0x30000, SLOTS = 0x31000, DATA = 0x32000, IEND = 0x34000 };
static uint8_t *g_img, g_clean[IEND];
static int sceKernelGetModuleList(OrbisKernelModule *l, size_t cap, size_t *n) { g_modlists++; l[0] = 1; l[1] = 2; *n = 2; return 0; }
static int sceKernelGetModuleInfo(OrbisKernelModule m, OrbisKernelModuleInfo *i)
{
    snprintf(i->name, sizeof(i->name), "%s", m == 2 ? "eboot.bin" : "libkernel.sprx");
    i->segmentCount = 3;
    i->segmentInfo[0] = (Seg){ g_img, TLEN, 5 }; i->segmentInfo[1] = (Seg){ g_img + SLOTS, 0x1000, 1 }; i->segmentInfo[2] = (Seg){ g_img + DATA, 0x2000, 3 };
    return 0;
}
static void mark_seen(void);
static int sceKernelMprotect(const void *a, size_t n, int prot) { if (prot != VM_PROT_ALL) return 0; g_pages++; mark_seen(); return g_pages == g_refuse ? -1 : 0; }
static int sceKernelVirtualQuery(const void *a, int f, OrbisKernelVirtualQueryInfo *q, size_t n) { return -1; }
static int sceKernelMmap(void *a, size_t n, int prot, int fl, int fd, int64_t o, void **p) { return -1; }
static int sceKernelMunmap(void *a, size_t n) { return 0; }
static off_t sceKernelLseek(int fd, off_t at, int how) { return -1; }
static OrbisPthread scePthreadSelf(void) { void *p; __asm__ volatile("movq %%gs:0x30, %0" : "=r"(p)); return p; }
static int scePthreadGetname(OrbisPthread t, char *n) { n[0] = 0; return 0; }
static uint64_t g_now = 1000000;
static uint64_t g_boot_t0; static int g_title_upgraded;
static uint64_t sceKernelGetProcessTime(void) { return g_now; }
static int vcfg_va_readable(uintptr_t va, size_t len) { return va >= (uintptr_t)g_img && va + len <= (uintptr_t)g_img + IEND; }
static int g_talk;
static char g_said[8192];
#define SAY(...) do { size_t l_ = strlen(g_said); if (l_ < 7000) snprintf(g_said + l_, 1000, __VA_ARGS__); if (g_talk) printf(__VA_ARGS__); } while (0)
#define STAGE(...) do { SAY(__VA_ARGS__); SAY("\n"); } while (0)
#define lg(...) SAY(__VA_ARGS__)

static char g_title_id[16] = "TITLE00001";
static struct { int render_mode, uncap_auto, fps_lock; } g_cfg, g_menu_edit;
static volatile int g_menu_open;
static volatile int g_is_neo = 0;
static int g_bench_enabled = 0, g_adapt_early_crashes, g_adapt_oom_fg_off;
static uint32_t g_flips, g_vo_submit_flips;
static volatile int g_rm_trying, g_rm_left, g_ua_trying; static int g_rm_blamed;
static struct { int state, half; uint32_t own_w, own_h; } g_ups;
static char g_app[8] = "01.00";
static const char *gv_appver(void) { return g_app; }
static uint32_t g_tw, g_th, g_td;
static uint32_t gv_main_target(uint32_t *w, uint32_t *h) { *w = g_tw; *h = g_th; return g_td; }
static uint32_t gv_scene_target(uint32_t *w, uint32_t *h) { *w = g_tw; *h = g_th; return g_td; }
static int gv_has_target(uint32_t w, uint32_t h) { return g_tw + 16u - w <= 32u && g_th + 16u - h <= 32u; }   /* one target a frame here */
static uint32_t gv_target_scans(void) { static uint32_t n; return g_td ? ++n : n; }   /* a new scan every time it is asked */
static int g_plain = -1;                     /* the draws of a frame without a target of the screen's shape; -1 = it has one */
static uint32_t gv_frame_draws(void) { return g_plain >= 0 ? (uint32_t)g_plain : g_td; }
static volatile uint32_t g_cur_gcq, g_vo_sub_w, g_sub_flip;
static volatile int g_fg60_hold;
static void classic_memo_path(char *p, size_t cap) { snprintf(p, cap, LOG_DIR "/classic-%s.auto", g_title_id); }
static int classic_memo_read(char *out, size_t cap) { return 0; }
static uint32_t boot_stage_flips(void) { return g_flips; }
/* what the plugin itself does to the rate */
static struct { uint32_t tight; } g_lk;
static volatile int g_lock_late;
static volatile int g_out_hz = 120, g_st_fg_on = 1, g_hw_flip_rate_applied = 0;
static int32_t g_game_flip_rate = -1;   /* what the game asked VideoOut for */
static int g_syncs;
static void hz_sync_flip_rate_hw(void) { g_syncs++; }
static uint32_t g_em = 2;
static volatile uint32_t cv_fill60;   /* FREE60 (canvas_live.h) */
static int g_planner;
#define VCFG_EFF_MULT_NOW() g_em
#define FPS_LOCK_MAX 60
static int player_lock(void) { return g_cfg.fps_lock > 0 ? g_cfg.fps_lock : 60; }
static int slotplan_on(void) { return g_planner != 0; }
static uint32_t slotplan_n_min(void) { return (uint32_t)g_planner; }
/* the system's functions */
static int32_t sceKernelIsNeoMode(void) { return 0; }
static int32_t f_has(void) { return 0; }
static int32_t f_ps5(void) { return 0; }
static int32_t f_tsc(void) { return 1; }
static int32_t f_gtod(void) { return 2; }
static int32_t f_other(void) { return 77; }
static int32_t sceVideoOutOpen(void) { return 3; }
static int32_t sceVideoOutRegisterBuffers(void) { return 4; }
static int32_t sceKernelDlsym(int h, const char *n, void **p)
{
    *p = !strcmp(n, "sceKernelHasNeoMode") ? (void *)f_has : !strcmp(n, "sceKernelReadTsc") ? (void *)f_tsc : !strcmp(n, "gettimeofday") ? (void *)f_gtod : 0;
    return h == 0x2001 && *p ? 0 : -1;
}
static int32_t sceKernelAvailableFlexibleMemorySize(size_t *n) { *n = 0; return 0; }
static size_t sceKernelGetDirectMemorySize(void) { return 1u << 30; }
static int32_t sceKernelAvailableDirectMemorySize(off_t a, off_t b, size_t al, off_t *p, size_t *n) { *n = 0; return 0; }
"""

T = r"""
static int bad;
#define CHECK(c, ...) do { if (!(c)) { if (bad++ < 40) { printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } } while (0)
#define REC LOG_DIR "/uncap-TITLE00001.txt"
#define RREC LOG_DIR "/rmode-TITLE00001.txt"
#define CRASH LOG_DIR "/crash-TITLE00001.txt"
#define FLAG LOG_DIR "/uncap"

/* ---- the image: functions of nops with a known set of questions and evidence ---- */
enum { E_T = 1, E_C = 2, E_R = 4, E_SIZE = 8, E_VIDEO = 16, E_REF = 32, E_PS5 = 64, E_GET = 128, E_CALL = 256 };
enum { S_NEO = 17, S_HAS = 23, S_PS5 = 27, S_TSC = 30, S_GTOD = 31, S_OPEN = 32, S_REG = 33 };
#define STUB(i) (STUBS + 16u * (size_t)(i))
#define SLOT(i) (SLOTS + 0x20u + 8u * (size_t)(i))
#define VAR (DATA + 0x104)
static size_t put(size_t at, const char *hex) { for (unsigned v; *hex; hex += 2) { sscanf(hex, "%2x", &v); g_clean[at++] = (uint8_t)v; } return at; }
static size_t rel(size_t at, const char *op, size_t to) { at = put(at, op); int32_t d = (int32_t)(to - (at + 4)); memcpy(g_clean + at, &d, 4); return at + 4; }
static size_t cmp_var(size_t at, const char *imm) { return put(rel(at, "803d", VAR - 1), imm); }
#define MAXF 40
typedef struct { size_t at; int what, places, d_t, d_c, d_r; size_t q[4]; } Fn;    /* d_ = distance of the evidence from the first question */
static Fn g_f[MAXF];
static int g_nf;
static size_t g_end;
static void image0(void)      /* stubs, slots, and the function that asks once and keeps the answer */
{
    memset(g_clean, 0x90, TLEN); memset(g_clean + TLEN, 0, IEND - TLEN);
    for (int i = 0; i < 40; i++) {
        size_t q = rel(STUB(i), "ff25", SLOT(i)); q = put(q, "68"); memcpy(g_clean + q, &i, 4); rel(q + 4, "e9", STUBS);
        uintptr_t v = (uintptr_t)(i == S_NEO ? (void *)sceKernelIsNeoMode : i == S_HAS ? (void *)f_has : i == S_PS5 ? (void *)f_ps5 : i == S_TSC ? (void *)f_tsc : i == S_GTOD ? (void *)f_gtod
                                  : i == S_OPEN ? (void *)sceVideoOutOpen : i == S_REG ? (void *)sceVideoOutRegisterBuffers : (void *)f_other);
        memcpy(g_clean + SLOT(i), &v, 8);
    }
    size_t q = put(0x800, "554889e54883ec20"); q = rel(q, "e8", STUB(S_NEO)); q = rel(put(q, "85c0"), "0f9505", VAR); put(q, "4883c4205dc3");
    g_nf = 0; g_end = 0x1000;
}
static Fn *func(int what, int places, int d_t, int d_c, int d_r)
{
    Fn *f = &g_f[g_nf++];
    *f = (Fn){ g_end, what, places, d_t, d_c, d_r };
    put(f->at, "554889e54883ec20");
    const size_t q0 = f->at + 0x700;
    for (int i = 0; i < places; i++) {
        size_t q = f->q[i] = q0 + 0x20u * (size_t)i;
        if (what & E_REF) put(rel(q, "3a05", VAR), "7402");                       /* cmp al, [v]: cannot be answered */
        else if (what & E_PS5) put(rel(q, "e8", STUB(S_PS5)), "85c07402");
        else if (what & E_CALL) put(rel(q, "e8", STUB(S_HAS)), "85c07402");
        else if (what & E_GET) put(rel(q, "0fb605", VAR), "4883c4205dc3");          /* returns the answer to its callers */
        else put(cmp_var(q, "00"), "7402");
    }
    if (what & E_T) put(q0 + (size_t)(ptrdiff_t)d_t - 2, "c7038988083d");           /* mov dword [rbx], 1/30: the number at d_t */
    if (what & E_C) rel(q0 + (size_t)(ptrdiff_t)d_c, "e8", STUB(g_nf & 1 ? S_TSC : S_GTOD));
    if (what & E_R) put(q0 + (size_t)(ptrdiff_t)d_r - 1, "b80000f041");             /* mov eax, 30.0 */
    if (what & E_SIZE) put(f->at + 0x40, "b9000f0000ba70080000");                   /* 3840, 2160 */
    if (what & E_VIDEO) rel(f->at + 0x60, "e8", STUB(g_nf & 1 ? S_OPEN : S_REG));
    g_end = f->at + 0x1000;
    if (what & E_GET) { put(g_end, "554889e54883ec20"); put(rel(g_end + 8, "e8", f->at + 0x6F0), "85c07402"); put(f->at + 0x6F0, "554889e54883ec20"); for (int i = 8; i < 16; i++) g_clean[f->at + 0x6F0 + i] = 0x90; g_end += 0x400; }
    return f;
}
static uint32_t want_rank(const Fn *f)     /* as the image was made; 0 = no candidate */
{
    static const int kinds[3] = { E_T, E_C, E_R };
    uint32_t best = 0;
    if (f->what & (E_SIZE | E_VIDEO | E_REF | E_PS5 | E_GET)) return 0;
    for (int i = 0; i < f->places; i++) {
        const int d[3] = { f->d_t - 0x20 * i, f->d_c - 0x20 * i, f->d_r - 0x20 * i };
        uint32_t n = 0, near = 9999, strong = 0;
        for (int j = 0; j < 3; j++) if ((f->what & kinds[j]) && d[j] >= -0x400 && d[j] < 0x400) { n++; strong |= j < 2; if ((uint32_t)abs(d[j]) < near) near = (uint32_t)abs(d[j]); }
        const uint32_t r = strong ? (3u - n) * 0x1000u + near + 1u : 0u;
        if (r && (!best || r < best)) best = r;
    }
    return best;
}
static void boot_only(void);
static int cand_of(const Fn *f) { for (uint32_t k = 0; k < g_ua.cands; k++) if (g_ua.cand[k].from == (uintptr_t)g_img + f->at) return (int)k; return -1; }
static void a_rule(void)
{
    int full = 0, none = 0, ps5 = 0;
    for (int round = 0; round < 300; round++) {
        image0();
        const int n = 1 + rand() % 9;
        for (int i = 0; i < n; i++) {
            static const int extra[12] = { 0, 0, 0, 0, 0, 0, E_CALL, E_SIZE, E_VIDEO, E_REF, E_PS5, E_GET };
            const int e = extra[rand() % 12], span = 0x500;
            int d[3];
            for (int j = 0; j < 3; j++) { do d[j] = ((rand() % (2 * span) - span) & ~7) | 1; while (d[j] > -0x20 && d[j] < 0xA0); }   /* odd: no displacement read out of place finds a number */
            if (abs(d[0] - d[1]) < 16) d[1] += 16;
            if (abs(d[0] - d[2]) < 16 || abs(d[1] - d[2]) < 16) d[2] += 40;
            func((rand() & 7) | e, e & E_GET ? 1 : 1 + rand() % 3, d[0], d[1], d[2]);
        }
        boot_only();
        uint32_t used[MAXF] = { 0 };
        for (uint32_t k = 0; k < UA_CANDS; k++) {                                    /* the k-th best by how it was made */
            int best = -1;
            for (int i = 0; i < g_nf; i++) if (!used[i] && want_rank(&g_f[i]) && (best < 0 || want_rank(&g_f[i]) < want_rank(&g_f[best]))) best = i;
            if (best < 0) { CHECK(g_ua.cands == k, "round %d: %u candidates, there are %u", round, g_ua.cands, k); none += k == 0; break; }
            used[best] = 1;
            CHECK(k < g_ua.cands && g_ua.cand[k].rank == want_rank(&g_f[best]), "round %d: candidate %u of %u has rank %x, expected function %d (what %x) with %x", round, k, g_ua.cands,
                  k < g_ua.cands ? g_ua.cand[k].rank : 0u, best, g_f[best].what, want_rank(&g_f[best]));
            full += k == 2;
        }
        for (uint32_t i = 0; i < g_neo.n + g_neo_v.n; i++)                          /* all questions of a candidate, and no other */
            for (int j = 0; j < g_nf; j++) for (int q = 0; q < g_f[j].places; q++)
                if (neo_site(i)->at == (uintptr_t)g_img + g_f[j].q[q]) CHECK(g_ua.of[i] == (want_rank(&g_f[j]) ? cand_of(&g_f[j]) + 1 : 0), "round %d: function %d, question %d belongs to %d", round, j, q, g_ua.of[i]);
        /* where the plugin also knows the function "is this a PS5?" (LOG_DIR/uncap "ps5"), its places change nothing */
        static UaCand c[UA_CANDS]; static uint8_t of[2 * NEO_MAX];
        const uint32_t was = g_neo.n + g_neo_v.n;
        memset(&g_neo, 0, sizeof(g_neo)); memset(&g_neo_v, 0, sizeof(g_neo_v)); g_neo_imp[2].fn = (uintptr_t)f_ps5; neo_scan();
        const uint32_t m = ua_rule(&g_neo, &g_neo_v, (uintptr_t)g_img, (uintptr_t)g_img + TLEN, g_neo_imp, neo_inside, c, of);
        CHECK(m == g_ua.cands && !memcmp(c, g_ua.cand, m * sizeof(c[0])), "round %d: %u candidates with the PS5's places, %u without", round, m, g_ua.cands);
        ps5 += g_neo.n + g_neo_v.n > was;
        if (bad > 10) return;
    }
    CHECK(ps5 > 20, "%d images with a PS5's question", ps5);
    CHECK(full > 20 && none > 20, "the images are too alike: %d full, %d empty", full, none);
}

/* ---- the game of the trial: three functions look like the limit; the best one asks twice ---- */
enum { F0, F1, F2, F_DECOY };
static int g_version;
static void game_image(int cands)
{
    image0();
    put(0x900, "48b88007000038040000");  put(0x920, "48b98007000038040000");        /* two places with 1920x1080, for render_mode.h */
    func(E_SIZE | E_T | E_C, 1, 0x100, 0x140, 0);                                    /* the scan-out of a Pro: never */
    func(cands > 0 ? E_T | E_C : 0, 2, 0x100, 0x200, 0);
    func(cands > 1 ? E_T : 0, 1, 0x200, 0, 0);
    func(cands > 2 ? E_C : 0, 1, 0, 0x200, 0);
    func(E_R, 1, 0, 0, 0x100);
    if (g_version == 1) func(0, 1, 0, 0, 0);                                         /* another version: one more question */
    if (g_version == 2) g_clean[g_f[1].q[0] + 9] = 0x91;                             /* another one: the same places, other code behind one */
}
static struct { int fps0, fps1, right, big, target, crash, hang, stop, menu, film, draws; } G;    /* bit masks of F0..F2; seconds of a menu at 60 and of a film at 30 first */
static int told(void)
{
    int m = 0;
    for (int i = 0; i < 3; i++) for (int q = 0; q < g_f[1 + i].places; q++) if (memcmp(g_img + g_f[1 + i].q[q], g_clean + g_f[1 + i].q[q], 7)) m |= 1 << i;
    return m;
}
static int touched(void) { return memcmp(g_img, g_clean, TLEN) != 0; }
static int g_unmarked;       /* pages opened for a candidate without its mark on the disk */
static void mark_seen(void)
{
    static char t[2048];
    UaRec r[UA_LINES];
    if (g_ua.k < 0 || g_dead) return;
    F *f = fs_find(REC);
    if (f) { memcpy(t, f->disk, sizeof(t)); t[f->dn] = 0; }
    if (!f || ua_read(t, g_title_id, r) < 1 || r[0].open != g_ua.k || r[0].seen) g_unmarked++;
}
static void reset(void)
{
    memcpy(g_img, g_clean, IEND);
    memset(&g_rs, 0, sizeof(g_rs)); memset(&g_rs_cmd, 0, sizeof(g_rs_cmd)); memset(&g_rs_ue, 0, sizeof(g_rs_ue));
    g_rs_ue_done = 0; g_rs_ue_val = 0; g_rs_file = 0; g_rs_fd = -1;
    memset(&g_rm, 0, sizeof(g_rm)); g_rm.k = g_rm.result = g_rm.last = -1;
    memset(&g_ups, 0, sizeof(g_ups)); memset(&g_bx, 0, sizeof(g_bx));
    memset(&g_neo, 0, sizeof(g_neo)); memset(&g_neo_v, 0, sizeof(g_neo_v)); memset(g_neo_imp, 0, sizeof(g_neo_imp)); g_neo_census = g_neo_told = 0; g_neo_cnt = 0;
    memset(&g_ua, 0, sizeof(g_ua)); g_ua.k = -1; g_rm_excused = 0;
    g_rm_trying = g_ua_trying = g_ups_auto = 0; g_flips = g_vo_submit_flips = 0; g_tw = g_th = g_td = 0; g_said[0] = 0;
    g_cur_gcq = g_vo_sub_w = g_sub_flip = 0; g_fg60_hold = 0; g_plain = -1;
    memset(g_uc, 0, sizeof(g_uc)); memset(&g_uc_cmd, 0, sizeof(g_uc_cmd)); g_uc_state = g_uc_auto = 0; g_uc_until = 0;
    g_opens = g_writes = g_pages = g_modlists = 0;
}
static void boot_only(void) { reset(); memset(g_fs, 0, sizeof(g_fs)); g_cfg.uncap_auto = 1; ua_boot(); }
static int bw_over;                           /* before frame 120 no io thread runs, only the black watch */
static void start2(int on, int mode)          /* plugin_load */
{
    reset();
    g_cfg.uncap_auto = on; g_cfg.render_mode = mode;
    g_boot_t0 = g_now; bw_over = 0;
    ua_last_start(); rm_last_start();
    g_title_upgraded = 0;
    rs_boot(); uc_boot(); neo_boot(); ua_boot();
    CHECK(!g_unmarked, "changed without a mark on the disk: %s", fs_get(REC)); g_unmarked = 0;
}
static void start(void) { start2(1, 0); }
static void sec(int fps) { g_now += 1000000; g_flips += (uint32_t)fps; if (g_flips < INJECT_AFTER_FLIPS) { if (!bw_over) bw_over = bw_look(g_now); return; } rs_io_tick(g_now); uc_io_tick(g_now); neo_io_tick(g_now); ua_io_tick(g_now); }
static void secs(int n, int fps) { for (int i = 0; i < n && !g_dead; i++) sec(fps); }
static uint32_t size_at(int h) { uint32_t v; memcpy(&v, g_img + 0x902 + 4 * h, 4); return v; }
static int play(int s)                        /* s seconds; 0 = it died */
{
    const int m = told();
    if (m & G.hang) { secs(s, 0); return 0; }
    for (int i = 0; i < s && !g_dead; i++) {
        if (i == 1) { g_ups.own_w = m & G.big ? 3200 : size_at(0); g_ups.own_h = m & G.big ? 1800 : size_at(1); }
        if (i == 3) { g_tw = m & G.target ? 3200 : g_ups.own_w; g_th = m & G.target ? 1800 : g_ups.own_h; g_td = (uint32_t)G.draws; }
        if (i == 6 && (m & G.crash)) { fs_put(CRASH, "report"); return 0; }
        if (i >= 8 && (m & G.stop)) sec(0);
        else sec(i < G.menu ? 60 : i < G.menu + G.film ? 30 : m & G.right ? G.fps1 : G.fps0);
    }
    return !(m & G.stop);
}
static void plugin(void) { g_out_hz = 120; g_st_fg_on = 1; g_hw_flip_rate_applied = 0; g_em = 2; g_planner = 0; g_lk.tight = 0; g_lock_late = 0; g_cfg.fps_lock = 60; }
static void clean(int cands, int right)
{
    memset(g_fs, 0, sizeof(g_fs)); memset(&G, 0, sizeof(G)); g_version = 0; snprintf(g_app, sizeof(g_app), "01.00");
    g_is_neo = 0; g_game_flip_rate = -1; g_readonly = g_refuse = g_cut = g_dead = g_ops = g_half = 0; plugin();
    G.fps0 = 30; G.fps1 = 60; G.right = right; G.draws = 900;
    game_image(cands);
}
static UaRec now(void) { static UaRec r[UA_LINES]; memset(r, 0, sizeof(r)); r[0].pick = r[0].open = -9; ua_read(fs_get(REC), g_title_id, r); return r[0]; }
static int row(int want) { int b; return ua_row(want, &b); }
static int row_ok(int want, const char *why) { OptState s; memset(&s, 0, sizeof(s)); s.uncap_auto = want; s.uc = ua_row(want, &s.uc_boot); if (strcmp(opt_uncap(&s).why, why)) { printf("the row says \"%s\", not \"%s\"\n", opt_uncap(&s).why, why); return 0; } return 1; }
static void reference(void) { start(); play(60); }                                 /* the first start, done */

static void b_off(void)
{
    clean(3, 1); start2(0, 0); play(60);
    CHECK(!g_writes && !g_pages && !g_modlists && !touched(), "off: %d writes, %d pages, %d module lists", g_writes, g_pages, g_modlists);
    CHECK(row(0) == OPT_UC_OPEN && row_ok(0, "") && row_ok(1, "restart the game to use it"), "off: the row");
    start2(1, 0); play(60); start2(1, 0); CHECK(touched(), "on"); play(60); CHECK(row_ok(1, "it works: the limit is now 60 fps") && row_ok(0, "restart the game to switch it off"), "switched off in the game");
    start2(0, 0); play(60); CHECK(!touched() && !g_pages && !g_modlists && row(0) == OPT_UC_OPEN && now().pick == 0, "off again: %s", fs_get(REC));
    start2(0, 0); CHECK(!g_writes, "off, second start");
    clean(3, 1); g_is_neo = 1;
    for (int i = 0; i < 3; i++) { start(); play(60); CHECK(!g_writes && !g_modlists && !touched() && row(1) == OPT_UC_HIDDEN && row(0) == OPT_UC_HIDDEN, "PS4 Pro"); }
}
static void c_first(void)
{
    clean(3, 1); start();
    CHECK(g_ua.cands == 3 && !touched() && !g_writes && row_ok(1, "measuring the game, play on a minute"), "%u candidates\n%s", g_ua.cands, g_said);
    sec(30); g_ups.own_w = 1920; g_ups.own_h = 1080; g_td = 900;
    secs(48, 30); CHECK(!g_writes, "30 s until frame 900 and 19 s are not enough"); sec(30);
    UaRec r = now(); CHECK(r.ref == 300 && r.w == 1920 && r.h == 1080 && r.open == -1 && !r.none && !r.fast && row_ok(1, "restart the game for the next test") && !touched(), "limited: %s", fs_get(REC));
    /* the edges of the rates; a row has to be unbroken. each 5th = every fifth second at another rate */
    static const struct { int fps, fifth, limited, fast; } e[] = { { 285, 285, 1, 0 }, { 284, 284, 0, 0 }, { 303, 303, 1, 0 }, { 304, 304, 0, 0 }, { 299, 315, 1, 0 }, { 299, 316, 0, 0 },
                                                                   { 295, 310, 1, 0 }, { 308, 296, 0, 0 }, { 335, 335, 0, 0 }, { 336, 336, 0, 1 }, { 600, 600, 0, 1 }, { 240, 240, 0, 0 } };
    for (size_t i = 0; i < sizeof(e) / sizeof(e[0]); i++) {
        clean(3, 1); start(); g_ups.own_w = 1920; g_ups.own_h = 1080; g_td = 900;
        for (int s = 0; s < 40; s++) { g_now += 10000000ull; g_flips += (uint32_t)(s % 5 == 4 ? e[i].fifth : e[i].fps); ua_io_tick(g_now); }
        r = now(); CHECK((r.ref > 0) == e[i].limited && (r.fast > 0) == e[i].fast, "%d.%d and %d.%d fps: %s", e[i].fps / 10, e[i].fps % 10, e[i].fifth / 10, e[i].fifth % 10, fs_get(REC));
    }
    /* a fast menu, then a world at 30; the other way round; both ways: limited, and it stays so */
    clean(3, 1); G.menu = 100; start(); play(60); CHECK(now().fast && !now().ref && !now().none && row_ok(1, "no 30 fps limit seen, nothing to do"), "the menu: %s", fs_get(REC));
    secs(19, 30); CHECK(!now().ref, "19 s"); sec(30); CHECK(now().ref == 300 && now().fast && row_ok(1, "restart the game for the next test"), "then the world: %s", fs_get(REC));
    secs(200, 60); CHECK(now().ref == 300 && row_ok(1, "restart the game for the next test"), "and the menu again: %s", fs_get(REC)); start(); CHECK(told() == 1, "is tried");
    clean(3, 1); start(); play(55); CHECK(now().ref == 300 && !now().fast, "the world first"); secs(9, 60); CHECK(!now().fast, "9 s"); sec(60); CHECK(now().fast && now().ref == 300, "then a fast menu: %s", fs_get(REC)); secs(60, 30); CHECK(now().ref == 300, "and the world again");
    /* only the menu in the first starts: nothing is final, the next starts look on without the search for places */
    clean(3, 1); G.menu = 1000; start(); play(60);
    for (int i = 0; i < 4; i++) { start(); CHECK(!touched() && !g_modlists && row_ok(1, "no 30 fps limit seen, nothing to do"), "looks on"); play(60); CHECK(!g_writes, "nothing new, nothing written"); }
    G.menu = 20; start(); play(80); CHECK(!g_modlists && now().ref == 300, "the world, in the sixth start: %s", fs_get(REC)); start(); CHECK(g_modlists && told() == 1 && g_ua.n == 1, "now it is tried\n%s", g_said);
    start2(0, 0); CHECK(row(0) == OPT_UC_OPEN, "off: the row stays");
    /* a game without a limit, with a film at 30: flat, it is no scene; made of a scene, it cannot be told from a limit. Then the trial needs 180 s above 33.5 */
    clean(3, 0); G.fps0 = 50; G.film = 90; G.draws = 4; start(); play(90); CHECK(!g_writes, "a flat film says nothing"); g_td = 900; secs(60, 50); CHECK(now().fast && !now().ref, "a free game: %s", fs_get(REC)); g_td = 4; secs(90, 30); CHECK(!now().ref, "a flat film later");
    g_td = 900; secs(19, 30); CHECK(!now().ref, "a scene at 30, 19 s"); sec(30); CHECK(now().ref == 300 && now().fast, "20 s: %s", fs_get(REC));
    G.film = 0; G.draws = 900; start(); CHECK(told() == 1, "tried"); play(18 + 179); CHECK(now().pick == -1 && !now().why[0], "179 s above: %s", fs_get(REC)); sec(50); CHECK(now().pick == 0, "180 s: harmless, it runs as before");
    /* what is known to have no scene does not count; where nobody counts the draws, it does */
    clean(3, 1); G.draws = 127; start(); play(300); CHECK(!g_writes && row_ok(1, "measuring the game, play on a minute"), "127 draws"); g_td = 128; secs(20, 30); CHECK(now().ref == 300, "128 draws");
    clean(3, 1); G.draws = 0; start(); play(140); CHECK(now().ref == 300, "no count of the draws: %s", fs_get(REC));
    clean(3, 1); start(); sec(30); g_ups.own_w = 1920; g_ups.own_h = 1080; g_td = 900;
    for (int i = 0; i < 10; i++) { secs(18, 30); sec(20); secs(8, 45); sec(20); }
    CHECK(!g_writes, "broken rows: %s", fs_get(REC));
    for (int i = 0; i < 10; i++) { start(); G.fps0 = 24; play(300); CHECK(!touched() && !g_writes && row_ok(1, "measuring the game, play on a minute"), "a game that never holds 30 is not judged"); }
    clean(3, 1); start(); g_td = 900; secs(100, 30); CHECK(!g_writes, "no scan-out seen: nothing to compare with later");
    /* the plugin's own doing */
    for (int how = 0; how < 10; how++) {
        clean(3, 1); start(); play(4);
        if (how == 0) g_out_hz = 60;
        if (how == 1) g_em = 4;
        if (how == 2) g_cfg.fps_lock = 30;
        if (how == 3) g_cfg.fps_lock = 20;
        if (how == 4) { g_out_hz = 100; g_em = 3; }
        if (how == 5) { g_out_hz = 60; g_st_fg_on = 0; g_hw_flip_rate_applied = 1; }
        if (how == 6) g_planner = 4;
        if (how == 7) { g_out_hz = 60; g_st_fg_on = 0; g_lk.tight = 60; }   /* frames without a pair, held at the pairs' rate */
        if (how == 8) g_lock_late = 1;
        if (how == 9) g_cfg.fps_lock = 35;
        for (int i = 0; i < 60; i++) sec(30);
        CHECK(how == 9 ? now().ref == 300 : !g_writes && row_ok(1, how == 2 || how == 3 ? "set the FPS lock to 60" : how == 5 ? "set the output to 120 Hz" : "set 120 Hz and x2"), "held by the plugin, %d: %s", how, fs_get(REC));
        plugin(); secs(25, 30); CHECK(now().ref == 300, "free again, %d", how);
    }
    static const struct { int hz, em, fg, rate; } ok[] = { { 120, 2, 1, 0 }, { 120, 3, 1, 0 }, { 100, 2, 1, 0 }, { 60, 2, 0, 0 }, { 60, 4, 0, -1 }, { 120, 2, 0, 1 }, { 120, 2, 0, 2 } };
    for (size_t i = 0; i < sizeof(ok) / sizeof(ok[0]); i++) { plugin(); g_out_hz = ok[i].hz; g_em = (uint32_t)ok[i].em; g_st_fg_on = ok[i].fg; g_hw_flip_rate_applied = ok[i].rate; CHECK(!ua_held(300), "not held, %d", (int)i); }
    static const int lk[][3] = { { 30, 300, 2 }, { 33, 300, 2 }, { 35, 300, 0 }, { 40, 400, 2 }, { 43, 400, 2 }, { 45, 400, 0 }, { 60, 569, 0 }, { 59, 569, 2 } };
    plugin(); g_out_hz = 60; CHECK(ua_held(300) == 1, "pairs of 30 + 30"); cv_fill60 = 1; CHECK(!ua_held(300), "FREE60: 60 Hz, the game keeps its own rate"); cv_fill60 = 0;
    for (int i = 0; i < 8; i++) { plugin(); g_cfg.fps_lock = lk[i][0]; CHECK(ua_held(lk[i][1]) == lk[i][2], "lock %d, limit %d", lk[i][0], lk[i][1]); }
    /* nothing to try: known at once, without a single start */
    clean(0, 0); start(); CHECK(now().none == 1 && !touched() && row_ok(1, "does not work in this game, set Off"), "no candidate: %s", fs_get(REC));
    start(); play(60); CHECK(!g_modlists && !g_writes && row_ok(1, "does not work in this game, set Off"), "and not scanned again");
    snprintf(g_app, sizeof(g_app), "01.01"); start(); CHECK(g_modlists && now().none, "another version: looked at again");
}
static int changing(int max, int s)           /* starts of s seconds until nothing more happens; how many changed the game */
{
    int n = 0;
    for (int i = 0; i < max; i++) { start(); n += told() != 0; play(s); }
    return n;
}
static void self_healers(const char *what, int blamed)   /* the start after a death: what is left for the others */
{
    BetaExpState b; beta_exp_parse(fs_get(LOG_DIR "/betaexp-TITLE00001.ini"), &b);
    CHECK((b.exp == 0) == !blamed && !fs_find(LOG_DIR "/safe-TITLE00001.boot") == !blamed, "%s: frame generation %s", what, blamed ? "is not judged" : "is blamed");
}
static void healers_armed(void) { fs_put(LOG_DIR "/safe-TITLE00001.boot", "1"); g_bx.exp = g_bx.run = 1; beta_exp_write(); }
static void d_table(void)
{
    /* good */
    clean(3, 1); reference(); start();
    CHECK(told() == 1 && g_ua.k == 0 && g_ua_trying && row_ok(1, "testing, play on for about a minute") && memcmp(g_img + g_f[1].q[1], g_clean + g_f[1].q[1], 7), "the best one first, all its questions\n%s", g_said);
    int changed = 0; for (int i = 0; i < TLEN; i++) changed += g_img[i] != g_clean[i]; CHECK(changed == 2, "%d bytes changed, one in each question", changed);
    play(24); CHECK(now().pick == -1 && g_ua_trying, "too early: %u frames", g_flips);
    secs(1, 60); CHECK(now().pick == 0 && now().open == 0 && !g_ua_trying && row_ok(1, "it works: the limit is now 60 fps"), "15 s of frames and 10 s more: %s", fs_get(REC));
    for (int i = 0; i < 3; i++) { start(); CHECK(told() == 1 && !g_ua_trying && row_ok(1, "it works: the limit is now 60 fps"), "used from then on"); play(300); }
    /* a proven one held at 30: once is forgiven (a long film), a start in which it runs forgets it, two in a row take it back */
    G.fps1 = 30; start(); play(89); CHECK(now().seen == 1, "59 s"); sec(30); CHECK(now().seen == 3 && now().pick == 0 && !g_ua_trying && row_ok(1, "testing, play on for about a minute"), "held at 30: %s", fs_get(REC));
    start(); CHECK(told() == 1 && now().again == 1, "once"); G.fps1 = 45; play(1); secs(60, 45); start(); CHECK(told() == 1 && now().again == 0, "forgotten: %s", fs_get(REC));
    G.fps1 = 30; play(200); G.fps1 = 60; secs(3 * 170 - 1, 60); CHECK(now().seen == 3, "%d s above, %d s held", g_ua.rate.above, g_ua.rate.held); sec(60); CHECK(now().seen == 1 && row_ok(1, "it works: the limit is now 60 fps"), "three seconds above for each one held: %s", fs_get(REC));
    G.fps1 = 30; start(); play(100); start(); CHECK(told() == 1, "once"); play(100); start(); CHECK(told() == 2 && now().pick == -1 && now().why[0] == UA_NO, "twice in a row: %s", fs_get(REC));
    /* a fast menu and a world that is still at 30: no effect, whether the first start has seen the menu or not, whatever comes first */
    for (int seen = 0; seen < 2; seen++) for (int film = 0; film < 2; film++) {
        clean(3, 2); if (seen) { G.menu = 40; start(); play(100); CHECK(now().fast && now().ref == 300, "%s", fs_get(REC)); G.menu = 0; } else reference();
        start(); CHECK(told() == 1, "tried"); play(35);                                        /* some of the world */
        if (film) secs(60, 30);
        secs(170, 60); CHECK((now().pick == 0) == (!seen && !film), "the menu, %d %d: %s", seen, film, fs_get(REC));
        secs(59, 30); CHECK((now().pick == 0) == (!seen && !film), "59 s of the world, %d %d", seen, film); sec(30);
        CHECK(now().pick == -1 && now().why[0] == UA_NO && g_ua_trying && row_ok(1, "restart the game for the next test"), "the world, %d %d: %s", seen, film, fs_get(REC));
        start(); CHECK(told() == 2, "the next one");
    }
    /* closed in the menu, so taken for good: two starts in the world put it right */
    clean(3, 2); reference(); G.menu = 200; start(); play(60); CHECK(now().pick == 0, "the menu alone: %s", fs_get(REC)); G.menu = 40;
    for (int i = 0; i < 2; i++) { start(); CHECK(told() == 1, "still used"); play(140); CHECK(now().seen == 3, "the world: %s", fs_get(REC)); }
    start(); CHECK(told() == 2 && now().why[0] == UA_NO && now().pick == -1, "put right: %s", fs_get(REC)); play(300); CHECK(now().pick == 1, "and the right one found");
    /* the right one in a game with a fast menu: 180 s above 33.5 */
    clean(3, 1); G.menu = 40; start(); play(100); G.menu = 0; start(); play(15 + 179); CHECK(now().pick == -1 && !now().why[0], "179 s: %s", fs_get(REC)); sec(60); CHECK(now().pick == 0, "180 s: %s", fs_get(REC));
    /* the right one, slowed by the GPU to about 30: not even enough for a limit, nothing is taken back */
    clean(3, 1); reference(); start(); play(40); for (int i = 0; i < 300; i++) sec(i % 20 < 10 ? 30 : 31); CHECK(now().pick == 0 && now().why[0] == 0 && !g_ua.rate.held, "29.5 to 31: %s", fs_get(REC));
    /* no effect: exactly 60 s, then the next ones; at the end never again */
    clean(3, 0); reference(); start(); play(30); secs(59, 30); CHECK(!now().why[0], "59 s"); sec(30); CHECK(now().why[0] == UA_NO && row_ok(1, "restart the game for the next test"), "60 s: %s", fs_get(REC));
    start(); CHECK(told() == 2 && !g_ua.watch.stall, "the second one"); play(120); start(); CHECK(told() == 4, "the third one"); play(120);
    CHECK(now().none && row_ok(1, "does not work in this game, set Off"), "%s", fs_get(REC));
    CHECK(changing(5, 60) == 0 && !g_modlists && !g_writes, "never again");
    clean(3, 4); reference(); CHECK(changing(6, 120) == 6 && now().pick == 2 && now().why[0] == UA_NO && now().why[1] == UA_NO, "the third one is the right one: %s", fs_get(REC));
    /* a film of a scene, 120 s of it held: no effect for now, good after 360 s above 33.5 in the same start. A flat film does not count */
    clean(3, 1); reference(); G.film = 150; start(); play(150); CHECK(now().why[0] == UA_NO, "a film: %s", fs_get(REC)); secs(359, 45); CHECK(now().pick == -1, "359 s"); sec(45);
    CHECK(now().pick == 0 && !now().why[0] && !now().none && row_ok(1, "it works: the limit is now 60 fps"), "after the film: %s", fs_get(REC));
    clean(3, 1); reference(); G.film = 150; G.draws = 4; start(); play(150); CHECK(!now().why[0], "a flat film: %s", fs_get(REC)); g_td = 900; secs(10, 45); CHECK(now().pick == 0, "after the flat film: %s", fs_get(REC));
    /* larger pictures. The scan-out from the first moment, the target from frame 900 */
    clean(3, 1); G.big = 1; reference(); start(); play(3); CHECK(now().why[0] == UA_SIZE && now().pick == -1 && g_ua_trying, "scan-out: %s", fs_get(REC)); secs(60, 60);
    CHECK(now().why[0] == UA_SIZE && now().pick == -1, "nothing else is asked"); start(); CHECK(told() == 2, "next");
    clean(3, 1); G.target = 1; reference(); start(); play(14); CHECK(!now().why[0], "%u frames", g_flips); sec(60); CHECK(now().why[0] == UA_SIZE, "main target: %s", fs_get(REC));
    g_writes = 0; g_tw = 1920; g_th = 1080; secs(100, 60); CHECK(!g_writes && now().why[0] == UA_SIZE && now().pick == -1 && g_ua_trying, "a smaller scene later does not make it good");
    clean(3, 1); reference(); start(); play(40); g_tw = 2560; g_th = 1440; sec(60); CHECK(now().why[0] == UA_SIZE && now().pick == -1, "a proven one too");
    clean(3, 1); reference(); start(); play(14); g_tw = 1920; g_th = 1088; g_ups.own_h = 1088; secs(30, 60); CHECK(now().pick == 0, "rows rounded up are not larger");
    clean(3, 1); reference(); start(); play(14); g_td = 40; g_tw = 3840; g_th = 2160; secs(30, 60); CHECK(now().pick == -1 && !now().why[0], "a loading picture is no measurement"); g_td = 900; g_tw = 1920; g_th = 1080; secs(10, 60); CHECK(now().pick == 0, "the scene is");
    /* deaths: a crash report, no frame, frames that stop */
    for (int how = 0; how < 3; how++) {
        clean(3, 2); fs_put(CRASH, "an old one"); reference(); *(how == 0 ? &G.crash : how == 1 ? &G.hang : &G.stop) = 1;
        start(); healers_armed(); CHECK(told() == 1 && !play(45), "it dies (%d)", how);
        start(); CHECK(told() == 2 && now().why[0] == UA_DIED, "after death %d: %s", how, fs_get(REC)); self_healers("death on trial", 0);
        long long counted; mem_strike_parse(fs_get(LOG_DIR "/memstrike-TITLE00001.ini"), &counted); CHECK(counted == fs_find(CRASH)->mtime, "the crash report counts as seen");
        play(60); CHECK(now().pick == 1, "and on: %s", fs_get(REC));
    }
    clean(3, 4); G.crash = 3; reference(); CHECK(changing(8, 60) == 2 && now().none && row(1) == OPT_UC_NONE, "the second death ends the search: %s", fs_get(REC));
    /* the change stays in force after its verdict: a death then is its own as well */
    for (int how = 0; how < 2; how++) {
        clean(3, 2); reference(); if (how) G.big = 1; start(); healers_armed(); play(how ? 4 : 120); CHECK(now().why[0] == (how ? UA_SIZE : UA_NO), "%s", fs_get(REC)); fs_put(CRASH, "later");
        start(); CHECK(now().why[0] == ((how ? UA_SIZE : UA_NO) | UA_DIED) && told() == 2, "%s", fs_get(REC)); self_healers("death after the verdict", 0);
    }
    /* slower: no verdict, however long */
    clean(3, 1); reference(); G.fps1 = 25; start(); play(2000); CHECK(!now().why[0] && now().pick == -1 && now().again == 0 && row_ok(1, "testing, play on for about a minute"), "25 fps: %s", fs_get(REC));
    G.fps1 = 33; start(); play(2000); CHECK(!now().why[0] && now().pick == -1, "33 fps: %s", fs_get(REC));
    /* closed early: twice nothing, three times the next one, after the last one the first again: nobody has judged them */
    clean(3, 0); start(); play(20); CHECK(!g_writes && !touched(), "20 s are no reference"); reference();
    int n = 0; for (int i = 0; i < 9; i++) { start(); CHECK(told() == 1 << i / 3, "start %d changes %d: %s", i, told(), fs_get(REC)); n += told() != 0; play(20); }
    CHECK(!now().none && n == 9 && now().why[0] == UA_SHORT && now().why[1] == UA_SHORT, "%s", fs_get(REC)); start(); CHECK(told() == 1 && !now().why[1] && !now().why[2], "then from the start: %s", fs_get(REC)); play(100); CHECK(now().why[0] == UA_NO, "and judged when there is time");
    clean(3, 0); G.crash = 1; reference(); start(); play(20); G.crash = 0; for (int i = 0; i < 9; i++) { start(); CHECK(told() == (i / 3 % 2 ? 4 : 2), "one that died does not come again, start %d: %s", i, fs_get(REC)); play(20); }
    clean(3, 1); reference(); start(); play(20); start(); play(20); start(); CHECK(told() == 1, "twice"); play(60); CHECK(now().pick == 0 && now().again == 0, "then played");
    /* a proven one: one death is forgiven, a good start forgets it, two in a row take it back and the search goes on */
    clean(3, 3); reference(); start(); play(60);
    G.crash = 1; start(); play(60); G.crash = 0; start(); CHECK(told() == 1 && now().again == 1, "one death: %s", fs_get(REC)); play(60); start(); CHECK(told() == 1 && now().again == 0, "forgotten"); play(60);
    healers_armed(); fs_put(CRASH, "late"); start(); CHECK(told() == 1, "one late death"); self_healers("a proven one", 1); play(200); fs_put(CRASH, "late again"); start();
    CHECK(told() == 2 && now().why[0] == UA_DIED && now().pick == -1, "two in a row: %s", fs_get(REC)); play(60); CHECK(now().pick == 1, "the next one works");
    fs_put(CRASH, "3"); start(); play(60); fs_put(CRASH, "4"); start(); CHECK(!touched() && now().none, "two of them: the end: %s", fs_get(REC));
    /* a page that does not open, at the first or the second question: nothing is changed */
    for (int i = 1; i <= 2; i++) { clean(3, 1); reference(); g_refuse = i; start(); CHECK(!touched() && !g_ua_trying && now().open == -1 && now().why[0] == UA_NO && row_ok(1, "restart the game for the next test"), "page %d: %s", i, fs_get(REC)); g_refuse = 0; play(60); start(); CHECK(told() == 2, "then the next one"); }
    /* how many starts change the game */
    static const struct { const char *what; int cands, right, crash, s, want; } k[] = { { "right at once, 12 starts", 3, 1, 0, 60, 12 }, { "no effect at all", 3, 0, 0, 120, 3 }, { "all die", 3, 0, 7, 60, 2 }, { "closed after 20 s", 3, 1, 0, 20, 12 }, { "one weak candidate, no effect", 1, 0, 0, 120, 1 }, { "nothing to try", 0, 0, 0, 60, 0 } };
    for (size_t i = 0; i < sizeof(k) / sizeof(k[0]); i++) { clean(k[i].cands, k[i].right); G.crash = k[i].crash; reference(); n = changing(12, k[i].s); CHECK(n == k[i].want, "%s: %d starts changed the game, not %d", k[i].what, n, k[i].want); printf("  %-32s %d changed starts\n", k[i].what, n); }
    clean(3, 1); G.fps0 = 45; CHECK(changing(12, 60) == 0, "a game without a limit is never changed");
}
static void e_record(void)
{
    static char good[UA_TEXT], t[2 * UA_TEXT + 64];
    clean(3, 4); reference(); changing(3, 120);
    snprintf(good, sizeof(good), "%s", fs_get(REC)); CHECK(now().pick == 2 && now().why[0] == UA_NO, "%s", good);
    if (!good[0]) return;
    for (size_t n = 0; n < strlen(good); n++) { snprintf(t, sizeof(t), "%.*s", (int)n, good); fs_put(REC, t); start(); CHECK(n + 1 >= strlen(good) ? told() == 4 : !touched() && g_ua.st == OPT_UC_REF, "cut at %zu: %d", n, told()); }
    srand(7);
    for (int i = 0; i < 20000; i++) {
        snprintf(t, sizeof(t), "%s%s", good, good); size_t n = strlen(t);
        for (int j = 0; j <= rand() % 4; j++) t[(size_t)rand() % n] = (char)(1 + rand() % 255);
        UaRec r[UA_LINES]; int m = ua_read(t, g_title_id, r);
        for (int j = 0; j < m; j++) CHECK(r[j].pick >= -1 && r[j].pick < UA_ALL && r[j].open >= -1 && r[j].open < UA_ALL && r[j].ref >= 0 && r[j].ref <= UA_MOST && (!r[j].ref || (r[j].w > 0 && r[j].h > 0)) && r[j].seen <= 5 && r[j].sure <= 1 && r[j].fast <= 1 && r[j].why[0] <= UA_WHY, "damaged copy %d", i);
        if (i < 600) { fs_put(REC, t); start(); CHECK(!touched() || g_ua.k >= 0, "damaged copy %d", i); }
    }
    snprintf(g_title_id, sizeof(g_title_id), "TITLE00002"); snprintf(t, sizeof(t), LOG_DIR "/uncap-%s.txt", g_title_id);
    fs_put(t, good); start(); CHECK(!touched() && g_ua.n == 1, "another title's record"); snprintf(g_title_id, sizeof(g_title_id), "TITLE00001");
    /* an update starts over, whether the places move or only the code around them changes; the old version finds its line */
    for (int v = 1; v <= 2; v++) {
        fs_put(REC, good); g_version = v; game_image(3); snprintf(g_app, sizeof(g_app), "01.0%d", v); start();
        CHECK(!touched() && g_ua.n == 2 && g_ua.st == OPT_UC_REF, "version %d starts over\n%s", v, g_said); play(60);
        g_version = 0; game_image(3); start(); CHECK(told() == 4 && !g_ua_trying, "the old version finds its line: %s", fs_get(REC));
    }
    clean(3, 1); for (int i = 0; i < 9; i++) { game_image(3); g_clean[g_f[1].q[0] + 9] = (uint8_t)(0x91 + i); reference(); CHECK(g_ua.n <= UA_LINES && now().ref == 300, "%d lines", g_ua.n); }
    clean(3, 1); reference(); g_readonly = 1; start(); CHECK(!touched() && !g_ua_trying && row_ok(1, "restart the game for the next test"), "a record that cannot be written: nothing is changed"); play(60);
    UaRec r[UA_LINES], q[UA_LINES]; memset(r, 0, sizeof(r));
    for (int i = 0; i < UA_LINES; i++) { r[i].list = 0xFFFFFFFFu; snprintf(r[i].app, 8, "99.999"); r[i].none = r[i].fast = 1; r[i].ref = UA_HIGH; r[i].w = r[i].h = 9999; r[i].pick = r[i].open = 2; r[i].seen = 4; r[i].sure = 1; r[i].again = 99; r[i].crash = 9007199254740991LL; r[i].why[0] = r[i].why[1] = r[i].why[2] = r[i].why[3] = 15; }
    CHECK(ua_write(t, UA_TEXT, "TITLE00001", r, UA_LINES) > 0 && ua_read(t, "TITLE00001", q) == UA_LINES && !memcmp(q, r, sizeof(r)), "the longest record comes back the same");
}
static void f_power(void)
{
    /* a whole search: the first start, one without effect, one that dies, the right one, two proven starts */
    int cuts = 0, early = 0;
    for (int half = 0; half < 2; half++)
        for (int cut = 1, over = 0; !over && !bad; cut++) {
            clean(3, 4); G.crash = 2; int went = 0;
            for (int i = 0; i < 16; i++) {
                if (!went) { g_ops = i ? g_ops : 0; g_cut = cut; g_half = half; }
                start(); play(120);
                if (g_dead) {
                    const char *r; power(); went = 1; cuts++; r = fs_get(REC);
                    UaRec x[UA_LINES]; int n = ua_read(r, g_title_id, x);
                    CHECK(!*r || n == 1, "cut %d: the record is damaged: %s", cut, r);
                }
            }
            over = !went; g_cut = 0;
            /* a start that lost its power before its frames were noted gets another try, so no search ends by it */
            const UaRec r = now();
            int dead = 0;
            for (int k = 0; k < UA_CANDS; k++) dead += (r.why[k] & UA_DIED) != 0;
            early += r.pick != 2;
            CHECK(r.pick == 2 && dead == 1, "the power went at write %d%s: %s", cut, half ? ", in the middle" : "", fs_get(REC));
            start(); CHECK(!touched() == !!r.none, "cut %d: and stays so", cut);
        }
    CHECK(cuts > 30, "%d writes", cuts); 
    CHECK(early == 0, "%d searches ended early", early); printf("  power lost at %d writes, %d searches ended early by it\n", cuts, early);
}
static void g_others(void)
{
    static const char *const flags[] = { "neo v1", "ue4", "sleep", "", "ps5" };
    for (int i = 0; i < 5; i++) { clean(3, 1); reference(); fs_put(FLAG, flags[i]); const int w = g_writes; start(); CHECK(g_ua.k < 0 && !g_writes && row_ok(1, "set by a test file, not by this row"), "flag \"%s\", %d", flags[i], w); play(60); CHECK(now().pick == -1, "flag"); }
    clean(3, 1); reference(); fs_put(LOG_DIR "/neomap", ""); start(); CHECK(g_ua.k < 0 && row_ok(1, "set by a test file, not by this row"), "the census");
    /* a render size on trial: nothing else is changed in that start; the measuring changes nothing */
    clean(3, 1); start2(1, 3); CHECK(g_rm_trying && !told() && g_ua.st == OPT_UC_REF && row_ok(1, "measuring the game, play on a minute"), "render size first"); play(60); CHECK(now().ref == 300 && !g_rm_trying, "then its verdict, and the measuring: %s%s", fs_get(RREC), fs_get(REC));
    CHECK(now().w == 1920 && now().h == 1080 && g_ups.own_w == 1280, "the game's own size is 1920x1080: %s", fs_get(REC));
    clean(3, 1); reference(); start2(1, 3); CHECK(g_rm_trying && !told() && g_ua.st == OPT_UC_WAIT && row_ok(1, "waits for the Render scale test"), "measured already: it waits"); play(60);
    start2(1, 3); CHECK(told() == 1 && g_ups_auto && g_ua_trying, "both"); play(60); CHECK(now().pick == 0, "%s", fs_get(REC));
    start2(1, 0); play(60); CHECK(now().pick == 0, "without the render size the scan-out is not larger than the game's own: %s", fs_get(REC));
    start2(1, 1); CHECK(g_rm_trying && !told() && g_ua.st == OPT_UC_WAIT, "another size on trial: the proven answer waits too"); play(60); CHECK(!g_rm_trying && row_ok(1, "restart the game to use it"), "proven, and not in force here"); start2(1, 1); CHECK(told() == 1 && !g_rm_trying, "and is back");
    clean(3, 1); start2(1, 3); play(60); start2(1, 3); play(14); g_tw = 1920; g_th = 1080; secs(30, 60); CHECK(!(now().why[0] & UA_SIZE), "a scene at the game's own size is not the Pro's");
    /* a death on trial does not cost the proven render size anything */
    clean(3, 4); G.crash = 3; start2(1, 3); play(60);
    for (int i = 0; i < 2; i++) { start2(1, 3); CHECK(told() == 1 << i && g_rm.k >= 0, "start %d", i); play(60); }
    start2(1, 3); RmRec r[RM_LINES]; CHECK(rm_read(fs_get(RREC), g_title_id, r) == 1 && r[0].pick >= 0 && !r[0].again && g_ups_auto && !told(), "the render size stays: %s", fs_get(RREC));
    /* and a proven answer beside it: a death counts for both */
    clean(3, 1); start2(1, 3); play(60); start2(1, 3); play(60); fs_put(CRASH, "x"); start2(1, 3);
    CHECK(now().again == 1 && rm_read(fs_get(RREC), g_title_id, r) == 1 && r[0].again == 1, "both proven: %s%s", fs_get(REC), fs_get(RREC));
}
/* ---- a full GPU ----
   A second of a game by what its frames cost, ms / 10. With generated frames a pair takes whole refreshes; without them the game
   takes what it needs: at most 60, or 30 when it is still limited, or whole refreshes too (grid). */
static struct { int gpu, canvas, limited, grid, vo, busy, rate, pauses, off, engine, smooth; } Q;
/* the engine's variables: their names in the read-only segment, the code that registers them in front of the end of the text,
   the objects in the writable segment, made by the start-up code before the first frame */
enum { E_CODE = TLEN - 0x400, E_NAME = SLOTS + 0x800, E_OBJ = DATA + 0x1800, E_VAR = DATA + 0x1900, E_HELP = SLOTS + 0xA00 };
static void name16(uint8_t *p, const char *s) { do { *p++ = (uint8_t)*s; *p++ = 0; } while (*s++); }
static void engine_image(int vars)                    /* bit 0: rhi.SyncInterval, bit 1: t.MaxFPS */
{
    memset(g_clean + E_CODE, 0x90, 0x300);
    for (int i = 0; i < 2; i++) {
        if (!(vars >> i & 1)) continue;
        const int c = E_CODE + 0x100 * i, n = E_NAME + 0x80 * i, o = E_OBJ + 0x40 * i;
        name16(g_clean + n, k_uc_name[i]); name16(g_clean + E_HELP + 0x100 * i, k_uc_help[i]);
        put(c, "488d3d00000000488d3500000000e800000000"); int32_t d = o - (c + 7); memcpy(g_clean + c + 3, &d, 4); d = n - (c + 14); memcpy(g_clean + c + 10, &d, 4);
    }
}
static void engine_set(int i, uint32_t v) { memcpy(g_img + E_VAR + 0x100 * i + 0x48, &v, 4); memcpy(g_img + E_VAR + 0x100 * i + 0x4C, &v, 4); }
static uint32_t engine_get(int i) { uint32_t v[2]; memcpy(v, g_img + E_VAR + 0x100 * i + 0x48, 8); return v[0] == v[1] ? v[0] : 0xFFFFFFFFu; }
static void engine_made(int i, uint32_t v)            /* the start-up code has run */
{
    uintptr_t p = (uintptr_t)(g_img + E_HELP + 0x100 * i); memcpy(g_img + E_VAR + 0x100 * i + 8, &p, 8);
    p = (uintptr_t)(g_img + E_VAR + 0x100 * i); memcpy(g_img + E_OBJ + 0x40 * i + 8, &p, 8); p += 0x48; memcpy(g_img + E_OBJ + 0x40 * i + 16, &p, 8);
    engine_set(i, v);
}
static double engine_fps(void)                        /* what the engine does with them; 0 = no limit */
{
    const double a = Q.engine & 2 ? uc_f(engine_get(1)) : 0.0, b = Q.engine & 1 && engine_get(0) > 1u ? 60.0 / engine_get(0) : 0.0;
    const double c = Q.engine & 2 && a <= 0.0 ? Q.smooth / 10.0 : a;                    /* smoothing: a bound without a name, t.MaxFPS goes before it */
    return c > 0.0 && (b <= 0.0 || c < b) ? c : b;
}
static double g_acc;
static void gsec(void)
{
    const int on = g_st_fg_on && !g_fg60_hold;
    const double vb = 10000.0 / g_out_hz, work = on ? Q.gpu + Q.canvas : Q.gpu;
    double t = work < 166.8 ? 166.8 : work;
    if (on && t < 2 * vb) t = 2 * vb;
    if (on || Q.grid) { int n = 1; while (n * vb < t - 0.2) n++; t = n * vb; }
    const double most = Q.limited > 1 ? 100000.0 / Q.limited : 333.3;                  /* 330 = 33.0 */
    if (Q.limited && t < most) t = most;
    if (Q.engine && engine_fps() > 0.0 && t < 10000.0 / engine_fps()) t = 10000.0 / engine_fps();
    if (player_lock() < 60 && t < 10000.0 / player_lock()) t = 10000.0 / player_lock();
    if (on && Q.rate) t = 100000.0 / Q.rate;                                          /* as it was on the console */
    Q.off += !on;
    for (int i = 0; i < 100; i++) {
        g_now += 10000; g_acc += 100;
        while (g_acc >= t) { g_acc -= t; if (Q.vo) g_vo_submit_flips++; else g_flips++; }
        g_cur_gcq = !Q.vo && g_acc < work; g_vo_sub_w = g_sub_flip + (uint32_t)Q.busy;
        const int was = g_fg60_hold; uc_io_tick(g_now); ua_io_tick(g_now); Q.pauses += !was && g_fg60_hold;
    }
    rs_io_tick(g_now); neo_io_tick(g_now);
}
static void gsecs(int n) { while (n-- > 0) gsec(); }
static void gpu(int g, int c) { Q.gpu = g; Q.canvas = c; }
static void gstart(int mode) { start2(1, mode); g_ups.own_w = size_at(0); g_ups.own_h = size_at(1); g_tw = g_ups.own_w; g_th = g_ups.own_h; g_td = 900; Q.pauses = Q.off = 0; g_acc = 0; plugin(); }
/* three runs on the console, 2026-12-22 and -23: seconds, frames a second x 10, draws; the level comes last */
typedef struct { int s, rate, draws; } Tr;
static const Tr k_ref[] = { { 60, 300, 100 }, { 8, 300, 124 }, { 40, 300, 1302 } };
static const Tr k_try[] = { { 17, 600, 0 }, { 24, 600, 15 }, { 2, 430, 39 }, { 2, 427, 39 }, { 2, 408, 39 }, { 2, 522, 105 }, { 2, 555, 105 }, { 2, 493, 50 }, { 2, 478, 50 }, { 2, 541, 123 }, { 2, 551, 123 }, { 2, 499, 123 },
    { 2, 393, 491 }, { 2, 487, 491 }, { 2, 344, 491 }, { 2, 301, 491 }, { 2, 303, 491 }, { 2, 305, 491 }, { 2, 307, 491 }, { 2, 305, 491 }, { 2, 304, 491 }, { 2, 301, 491 }, { 4, 300, 491 }, { 2, 299, 491 }, { 4, 301, 491 },
    { 2, 300, 491 }, { 4, 299, 491 }, { 2, 298, 491 }, { 2, 299, 491 }, { 2, 300, 491 }, { 2, 301, 491 }, { 2, 297, 491 }, { 2, 299, 491 }, { 2, 300, 491 }, { 2, 301, 491 }, { 60, 300, 491 } };
static const Tr k_720[] = { { 17, 600, 0 }, { 22, 560, 40 }, { 2, 491, 123 }, { 2, 485, 123 }, { 2, 331, 123 }, { 4, 479, 491 }, { 2, 547, 491 }, { 2, 496, 491 }, { 2, 482, 491 }, { 2, 519, 491 }, { 2, 533, 491 }, { 2, 455, 491 }, { 2, 399, 491 },
    { 2, 458, 491 }, { 2, 362, 491 }, { 2, 385, 491 }, { 4, 391, 491 }, { 2, 368, 491 }, { 30, 390, 491 } };
static int trace(const Tr *t, int n, int until)      /* plays it; the second in which *until* (a pick) was there, 0 = never */
{
    int s = 0, at = 0;
    for (int i = 0; i < n; i++) for (int k = 0; k < t[i].s; k++, s++) { Q.rate = t[i].rate; g_td = (uint32_t)t[i].draws; gsec(); if (!at && (until ? now().pick >= 0 : now().ref > 0)) at = s + 1; }
    Q.rate = 0; return at;
}
#define TRACE(t, u) trace(t, (int)(sizeof(t) / sizeof(t[0])), u)
static void i_full(void)
{
    /* the three runs. In the first the game limits itself, its menu stands at 30 as well */
    clean(3, 1); memset(&Q, 0, sizeof(Q)); gpu(270, 59); Q.limited = 1; gstart(0); int at = TRACE(k_ref, 0);
    CHECK(at > 80 && at < 95 && now().ref == 300 && !now().fast && Q.pauses == 1 && Q.off == 3, "the first run, %d s: %s", at, fs_get(REC)); Q.limited = 0;
    char first[UA_TEXT]; snprintf(first, sizeof(first), "%s", fs_get(REC));
    gstart(0); CHECK(told() == 1, "tried"); at = TRACE(k_try, 1);
    CHECK(at > 69 && at <= 69 + 26 && now().pick == 0 && now().sure && !now().why[0] && Q.pauses == 1 && Q.off == 3, "the second run: %d s, %d pauses: %s\n%s", at, Q.pauses, fs_get(REC), g_said);
    CHECK(row_ok(1, "limit is off, but now the GPU is full") && !g_fg60_hold, "the row"); printf("  the level at an even 30: works, known %d s after it began\n", at - 63);
    gsecs(20); g_ua.rate.cap = 0; CHECK(row_ok(1, "it works: the limit is now 60 fps"), "the row at another rate");
    for (int i = 0; i < 3; i++) { gstart(0); gsecs(600); CHECK(told() == 1 && !Q.off && now().pick == 0 && now().sure, "known for good: %d pauses", Q.pauses); }
    fs_put(REC, first); gstart(0); at = TRACE(k_720, 1); CHECK(at > 0 && now().pick == 0 && !Q.off, "the run in 720p: %d s, without a pause: %s", at, fs_get(REC));
    /* a game without a limit that stands at 30 with generated frames only: never tried, so nothing is said to work */
    clean(3, 1); gpu(270, 59); for (int i = 0; i < 3; i++) { gstart(0); gsecs(1200); CHECK(!touched() && !now().ref && !g_ua_trying && row_ok(1, "measuring the game, play on a minute") && !g_fg60_hold && Q.pauses >= 4 && Q.pauses <= 6, "no limit, start %d, %d pauses: %s", i, Q.pauses, fs_get(REC)); }
    Q.limited = 1; gsecs(620); CHECK(now().ref == 300, "and a limit after that is seen: %s", fs_get(REC)); Q.limited = 0;
    /* the GPU is full without generated frames as well: nothing is said, however long and in however many starts, and few pauses */
    clean(3, 1); gpu(320, 10); gstart(0); gsecs(80); CHECK(now().ref == 300, "%s", fs_get(REC));
    for (int i = 0; i < 6; i++) {
        gstart(0); gsecs(1200); CHECK(told() == 1 && now().pick == -1 && !now().why[0] && now().seen == 4 && !now().again && Q.pauses >= 3 && Q.pauses <= 5 && Q.off == 3 * Q.pauses, "start %d: %d pauses: %s", i, Q.pauses, fs_get(REC));
        CHECK(row_ok(1, "GPU is full: try a lower Render scale"), "the row");
    }
    gpu(200, 10); gsecs(660); CHECK(now().pick == 0, "a light scene later: %s", fs_get(REC));
    /* no effect: the GPU had room for more. Known after 60 s at 30, as before */
    static const struct { int gpu, hz, says; } room[] = { { 80, 120, -1 }, { 150, 120, -1 }, { 230, 120, -1 }, { 250, 120, 0 }, { 290, 120, 0 }, { 310, 120, 0 }, { 200, 100, -1 }, { 230, 100, 0 } };
    for (size_t i = 0; i < sizeof(room) / sizeof(room[0]); i++) {
        clean(3, 2); memset(&Q, 0, sizeof(Q)); gpu(room[i].gpu, 10); Q.limited = 1; gstart(0); gsecs(80); gstart(0); g_out_hz = room[i].hz; gsecs(30 + 59);
        CHECK(told() == 1 && !now().why[0], "59 s: %s", fs_get(REC)); gsecs(3);
        CHECK(now().why[0] == (room[i].says ? UA_NO : 0) && now().pick == -1 && Q.pauses == 1, "held, GPU %d at %d Hz: %s\n%s", room[i].gpu, room[i].hz, fs_get(REC), g_said);
        gsecs(600); CHECK(now().why[0] == (room[i].says ? UA_NO : 0) && (room[i].says ? Q.pauses == 1 : Q.pauses <= 4), "and stays so: %d pauses, %s", Q.pauses, fs_get(REC));
    }
    /* not to be told: held with little room, a free game that waits for the refresh, flips that do not go through the queue, a queue that
       never ends. No verdict in the start; after three of them the next candidate, and after the last one the first again */
    for (int how = 0; how < 4; how++) {
        clean(2, 0); memset(&Q, 0, sizeof(Q)); gpu(270, 59); Q.limited = 1; gstart(0); gsecs(80); CHECK(now().ref == 300, "how %d: %s", how, fs_get(REC));
        if (how == 1) { Q.limited = 0; Q.grid = 1; } if (how == 2) { Q.vo = 1; Q.gpu = 100; } if (how == 3) { Q.busy = 1; Q.gpu = 100; }
        for (int i = 0; i < 15; i++) {
            gstart(0); const int c = told(); gsecs(300); if (how == 3) continue;
            CHECK(c == 1 << i / 3 % 2 && !now().none && now().pick == -1, "how %d, start %d changes %d: %s", how, i, c, fs_get(REC));
        }
        CHECK(now().why[0] != UA_NO && now().why[1] != UA_NO && !now().none, "how %d: %s", how, fs_get(REC));
        if (how == 1) { gpu(180, 59); gsecs(700); CHECK(now().pick >= 0, "a lighter scene: %s", fs_get(REC)); }
    }
    /* fast by itself: one pause is not enough, two are; a menu that is over before the row of 15 s has none */
    clean(3, 1); memset(&Q, 0, sizeof(Q)); gpu(270, 59); G.menu = 40; start(); play(100); CHECK(now().fast && now().ref == 300, "%s", fs_get(REC)); G.menu = 0;
    gstart(0); gsecs(60); CHECK(Q.pauses == 1 && now().pick == -1, "one: %s", fs_get(REC)); gsecs(80); CHECK(Q.pauses == 2 && now().pick == 0 && now().sure, "two: %s", fs_get(REC));
    /* what was known of a candidate that is out does not count for the next one */
    clean(3, 3); memset(&Q, 0, sizeof(Q)); gpu(270, 59); reference(); gstart(0); gsecs(60); CHECK(now().pick == 0 && now().sure, "%s", fs_get(REC));
    for (int i = 0; i < 2; i++) { gstart(0); gsecs(40); fs_put(CRASH, i ? "b" : "a"); } gstart(0); CHECK(told() == 2 && now().why[0] == UA_DIED && !now().sure, "%s", fs_get(REC)); gsecs(60); CHECK(Q.pauses == 1 && now().pick == 1 && now().sure, "%s", fs_get(REC));
    /* the bit belongs to others too: cleared by them, set by them; and a pause that a film ends says nothing. It leaves nothing behind */
    for (int how = 0; how < 3; how++) {
        clean(3, 1); memset(&Q, 0, sizeof(Q)); gpu(270, 59); Q.limited = 1; gstart(0); gsecs(80); Q.limited = 0; gstart(0); int s = 0; while (!g_fg60_hold && s++ < 100) gsec();
        CHECK(g_fg60_hold == UA_PAUSE && s > 30 && s < 60, "a pause after %d s", s); gsec();
        if (how == 0) g_fg60_hold = 0;
        if (how == 1) g_fg60_hold = 1;
        if (how == 2) g_td = 20;                                                      /* a film begins */
        gsec(); gsec(); CHECK(!(g_fg60_hold & UA_PAUSE) && (!how || (now().pick == 0) == (how == 1)), "ended, %d: hold %d, %s", how, g_fg60_hold, fs_get(REC));
        if (how == 1) { CHECK(g_fg60_hold == 1, "it is not ours"); g_fg60_hold = 0; }
    }
    clean(3, 1); G.target = 1; G.target = 0; gpu(270, 59); reference(); gstart(0); for (int i = 0; i < 100 && !g_fg60_hold; i++) gsec(); g_ups.own_w = 3200; g_ups.own_h = 1800; gsecs(3); CHECK(now().why[0] & UA_SIZE && !g_fg60_hold, "a larger picture ends the pause: %s", fs_get(REC));
    /* the plugin holds the game itself: no pause */
    for (int how = 0; how < 3; how++) { clean(3, 1); gpu(270, 59); reference(); gstart(0); if (how == 0) g_out_hz = 60; if (how == 1) g_cfg.fps_lock = 30; if (how == 2) g_em = 4; gsecs(200); CHECK(!Q.pauses && !now().why[0] && now().pick == -1, "held by the plugin, %d", how); }
    /* together with a render size: two restarts, and the player has done nothing but play. Start 1 proves the size and measures, start 2 has it and tries */
    clean(3, 1); memset(&Q, 0, sizeof(Q)); gpu(170, 59); Q.limited = 1; gstart(3); CHECK(g_rm_trying && !told() && row_ok(1, "measuring the game, play on a minute"), "start 1");
    gsecs(60); CHECK(now().ref == 300 && now().w == 1920 && !g_rm_trying && g_rm.result == 1, "both in one start: %s%s", fs_get(REC), fs_get(RREC)); CHECK(row_ok(1, "restart the game for the next test"), "the row");
    Q.limited = 0; gstart(3); CHECK(told() == 1 && g_ups_auto && !g_rm_trying && g_ua_trying && size_at(0) == 1280, "start 2"); gsecs(45); CHECK(now().pick == 0 && now().sure == 0, "and its verdict: %s", fs_get(REC));
    gstart(3); CHECK(told() == 1 && g_ups_auto && !g_ua_trying && !g_rm_trying, "both from then on"); gsecs(300); CHECK(!Q.off, "without a pause");
    /* frames are asked for while something is open */
    clean(3, 1); memset(&Q, 0, sizeof(Q)); gpu(170, 59); Q.limited = 1; gstart(0); CHECK(!ua_looking(0) && ua_looking(7) == 7, "not before frame 900"); gsecs(31); CHECK(ua_looking(0) == RM_LOOK_US && ua_looking(7) == 7 && ua_looking(1u << 30) == RM_LOOK_US, "%u", ua_looking(0));
    gsecs(60); CHECK(ua_looking(0) == 10u * RM_LOOK_US, "the reference is there"); gstart(0); gsecs(31); CHECK(ua_looking(0) == RM_LOOK_US, "on trial");
    Q.limited = 0; gpu(270, 59); gsecs(30); CHECK(now().sure && !ua_looking(0) && ua_looking(7) == 7, "known for good: %s", fs_get(REC)); start2(0, 0); CHECK(!ua_looking(0) && ua_looking(7) == 7, "off");
    /* the frame of a menu without a target of the screen's shape: its own draws count, not those of the frame before it */
    clean(3, 1); gstart(0); g_plain = 16; secs(200, 30); CHECK(!g_writes, "16 draws"); g_plain = 400; secs(20, 30); CHECK(now().ref == 300, "400 draws");
    gstart(0); g_plain = 16; secs(200, 60); CHECK(now().pick == -1, "a fast menu: %s", fs_get(REC));
    /* nobody counts the draws: the first 3600 frames say nothing, then the game is taken for one with a fast menu */
    clean(3, 1); gstart(0); g_td = 0; secs(120 + 18, 30); CHECK(!g_writes, "3600 frames"); secs(1, 30); CHECK(now().ref == 300, "then 20 s: %s", fs_get(REC));
    gstart(0); g_td = 0; secs(60 + 178, 60); CHECK(now().pick == -1, "179 s: %s", fs_get(REC)); sec(60); CHECK(now().pick == 0, "180 s: %s", fs_get(REC));
}
/* ---- the engine's own limit ---- */
static uint32_t g_was[2];
static void egame(int cands, int vars, float fps)      /* t.MaxFPS = fps, and a game that would make 48 */
{
    clean(cands, 0); memset(&Q, 0, sizeof(Q)); gpu(208, 0); Q.engine = vars; engine_image(vars); g_was[1] = uc_bits(fps); g_was[0] = 1;
}
static int own_now(void) { return (!(Q.engine & 1) || engine_get(0) == g_was[0]) && (!(Q.engine & 2) || engine_get(1) == g_was[1]); }
static void eplay(int s)                               /* and nothing is ever held before the mark of the candidate is on the disk */
{
    while (s-- > 0 && !g_dead) {
        gsec();
        if (!own_now()) { UaRec r[UA_LINES]; static char t[2048]; F *f = fs_find(REC); if (f) { memcpy(t, f->disk, sizeof(t)); t[f->dn] = 0; } CHECK(f && ua_read(t, g_title_id, r) > 0 && r[0].open == UA_ENGINE, "held without the mark"); }
    }
}
static void estart(int on, int mode)
{
    start2(on, mode); g_ups.own_w = size_at(0); g_ups.own_h = size_at(1); g_tw = g_ups.own_w; g_th = g_ups.own_h; g_td = 900; Q.pauses = Q.off = 0; g_acc = 0; plugin();
    for (int i = 0; i < 2; i++) if (Q.engine >> i & 1) engine_made(i, g_was[i]);
}
static int free_now(void) { return engine_get(1) == uc_bits(120.0f); }
static void s_until_pause(void) { for (int i = 0; i < 100 && !g_fg60_hold; i++) eplay(1); }
static void j_engine(void)
{
    static const char *const MEASURE = "measuring the game, play on a minute", *const SEEK = "searching the limit, up to 2 minutes", *const TRY = "testing, play on for about a minute", *const WORKS = "it works: the limit is now 60 fps", *const NEXT = "restart the game for the next test";
    /* on from the start, with and without places beside it: on trial at frame 900, proven in the same start, held from the first second of the next one */
    for (int cands = 0; cands < 4; cands += 3) {
        egame(cands, 2, 33.0f); estart(1, 0); /* until the engine's variables are found, 120 s at most: "a minute" was not true there (review 4, 15) */
        CHECK(!touched() && row_ok(1, SEEK), "nothing yet\n%s", g_said); eplay(26); CHECK(own_now() && !g_writes, "%u frames", g_flips);
        eplay(5); CHECK(free_now() && g_ua_trying && now().open == UA_ENGINE && row_ok(1, TRY), "on trial: %s", fs_get(REC)); eplay(14);
        CHECK(now().pick == UA_ENGINE && now().seen == 1 && !g_ua_trying && row_ok(1, WORKS) && !Q.pauses, "proven, %u frames: %s\n%s", g_flips, fs_get(REC), g_said); CHECK(!told(), "and no place is touched");
        for (int i = 0; i < 3; i++) { estart(1, 0); CHECK(row_ok(1, WORKS), "the row"); eplay(2); CHECK(free_now() && !g_ua_trying, "held at once"); eplay(100); CHECK(now().pick == UA_ENGINE && !told() && !g_neo.n, "without the search for the places"); }
        /* off and on in the running game, without a new start */
        g_cfg.uncap_auto = 0; CHECK(row_ok(0, ""), "off: no new start"); eplay(3); CHECK(own_now() && now().open == -1 && now().pick == UA_ENGINE && row_ok(0, ""), "its own value is back: %s", fs_get(REC));
        const int w = g_writes; eplay(60); CHECK(own_now() && g_writes == w, "and stays"); g_cfg.uncap_auto = 1; eplay(3); CHECK(free_now() && now().open == UA_ENGINE && row_ok(1, WORKS), "on again: %s", fs_get(REC));
        estart(0, 0); g_writes = 0; eplay(100); CHECK(own_now() && !g_writes && !g_modlists && row_ok(0, ""), "off at the start");
    }
    /* switched on in the running game, in the first start as well; once looked for */
    egame(3, 2, 33.0f); estart(0, 0); eplay(60); CHECK(!g_modlists && !g_writes, "off"); g_cfg.uncap_auto = 1; eplay(4); CHECK(free_now() && row_ok(1, TRY) && g_modlists == 1, "on trial at once: %s\n%s", fs_get(REC), g_said); eplay(15); CHECK(now().pick == UA_ENGINE && row_ok(1, WORKS), "proven: %s", fs_get(REC));
    egame(3, 0, 0.0f); Q.limited = 1; estart(0, 0); eplay(60); g_cfg.uncap_auto = 1; eplay(60); CHECK(g_modlists == 1 && !g_writes && !touched() && row_ok(1, "restart the game to use it"), "another engine: at the next start"); estart(1, 0); CHECK(row_ok(1, MEASURE) && g_ua.cands == 3, "as before");
    eplay(60); CHECK(now().ref == 300 && now().why[UA_ENGINE] == UA_NO && row_ok(1, NEXT), "%s", fs_get(REC)); estart(0, 0); eplay(60); g_cfg.uncap_auto = 1; eplay(60); CHECK(!touched() && row_ok(1, "restart the game to use it"), "known: at the next start");
    egame(3, 2, 33.0f); g_is_neo = 1; estart(0, 0); eplay(60); g_cfg.uncap_auto = 1; eplay(60); CHECK(own_now() && !g_modlists, "PS4 Pro"); g_is_neo = 0;
    egame(3, 2, 33.0f); fs_put(FLAG, "neo v1"); estart(0, 0); eplay(40); g_cfg.uncap_auto = 1; eplay(60); CHECK(own_now() && row_ok(1, "set by a test file, not by this row"), "a flag file"); 
    /* the interval, both, and what is no limit. A game that changes its mind */
    egame(3, 1, 0.0f); g_was[0] = 2; estart(1, 0); eplay(60); CHECK(engine_get(0) == 1 && now().pick == UA_ENGINE, "the interval: %s", fs_get(REC));
    egame(3, 3, 30.0f); g_was[0] = 3; estart(1, 0); eplay(80); CHECK(engine_get(0) == 1 && free_now() && now().pick == UA_ENGINE, "both: %s", fs_get(REC));
    egame(3, 2, 33.0f); estart(1, 0); eplay(50); CHECK(now().pick == UA_ENGINE, "33"); g_was[1] = uc_bits(0.0f); engine_set(1, g_was[1]); eplay(3); CHECK(own_now(), "no limit of its own: left alone"); g_was[1] = uc_bits(45.0f); engine_set(1, g_was[1]); eplay(3); CHECK(free_now(), "45: held");
    /* the engine does not limit it, something else does: known with the reference, no start is lost */
    static const float none[] = { 60.0f, 120.0f, 58.0f };
    for (int i = 0; i < 3; i++) {
        egame(3, 2, none[i]); Q.limited = 1; estart(1, 0); eplay(60); CHECK(own_now() && now().ref == 300 && now().why[UA_ENGINE] == UA_NO && row_ok(1, NEXT), "%.0f: %s", none[i], fs_get(REC));
        estart(1, 0); CHECK(told() == 1, "then the places"); eplay(40); CHECK(own_now(), "alone"); }
    egame(0, 2, 60.0f); Q.limited = 1; estart(1, 0); eplay(60); CHECK(now().none && row_ok(1, "does not work in this game, set Off"), "and no places: %s", fs_get(REC));
    egame(3, 2, 0.0f); for (int i = 0; i < 3; i++) { estart(1, 0); eplay(100); CHECK(own_now() && now().fast && !now().ref && row_ok(1, "no 30 fps limit seen, nothing to do"), "a free game: %s", fs_get(REC)); }
    /* t.MaxFPS at 0, and the bound without a name holds the game: the rate tells, in the first start and without a new one */
    egame(3, 2, 0.0f); Q.smooth = 330; estart(1, 0); eplay(28 + 14); CHECK(own_now() && !Q.pauses && !now().ref && row_ok(1, MEASURE), "it has to stand for 15 s: %s", fs_get(REC)); eplay(8); CHECK(now().ref >= 325 && now().ref <= 335 && now().w == 1920 && Q.pauses == 1 && free_now() && g_ua_trying && now().open == UA_ENGINE && !g_fg60_hold && row_ok(1, TRY), "on trial: %s\n%s", fs_get(REC), g_said);
    eplay(12); CHECK(now().pick == UA_ENGINE && row_ok(1, WORKS) && !told(), "proven: %s", fs_get(REC)); for (int i = 0; i < 2; i++) { estart(1, 0); eplay(2); CHECK(free_now(), "held at once"); eplay(100); CHECK(now().pick == UA_ENGINE && !Q.pauses && row_ok(1, WORKS), "and good: %s", fs_get(REC)); }
    g_cfg.uncap_auto = 0; eplay(3); CHECK(own_now() && row_ok(0, ""), "off: 0 again"); g_cfg.uncap_auto = 1; eplay(3); CHECK(free_now(), "on again");
    /* as the console showed it: 60 for the first 750 frames, then 33 */
    egame(3, 2, 0.0f); gpu(160, 20); estart(1, 0); int at = 0; while (at < 200 && now().pick < 0) { if (g_flips >= 750) Q.smooth = 330; eplay(1); at++; } CHECK(at < 60 && !now().fast, "%d s: %s\n%s", at, fs_get(REC), g_said); printf("  60, then 33 by a bound without a name: proven after %d s, %d pause\n", at, Q.pauses);
    /* switched on in the running game */
    egame(3, 2, 0.0f); Q.smooth = 330; estart(0, 0); eplay(60); CHECK(!Q.pauses && !g_modlists, "off"); g_cfg.uncap_auto = 1; eplay(40); CHECK(free_now() && now().pick == UA_ENGINE && row_ok(1, WORKS), "proven: %s", fs_get(REC));
    /* a rate that stands, but not by a limit: pairs on a full GPU, a full GPU without pairs, nobody sees the GPU, a rate that does not stand */
    egame(3, 2, 0.0f); gpu(190, 50); estart(1, 0); eplay(300); CHECK(own_now() && !now().ref && Q.pauses >= 2 && Q.pauses <= 5 && !g_fg60_hold, "pairs at 40, %d pauses: %s", Q.pauses, fs_get(REC));
    egame(3, 2, 0.0f); gpu(120, 100); estart(1, 0); eplay(300); CHECK(own_now() && !now().ref && Q.pauses >= 2 && Q.pauses <= 5, "pairs at 40, 60 without them: %s", fs_get(REC));
    egame(3, 2, 0.0f); gpu(262, 59); estart(1, 0); eplay(300); CHECK(own_now() && !now().ref && !now().none && Q.pauses >= 3 && Q.pauses <= 5, "pairs at 30: %s", fs_get(REC));
    egame(3, 2, 0.0f); gpu(262, 0); estart(1, 0); g_st_fg_on = 0; eplay(300); CHECK(own_now() && !now().ref, "a full GPU: %s", fs_get(REC));
    egame(3, 2, 0.0f); Q.smooth = 330; Q.vo = 1; estart(1, 0); eplay(300); CHECK(own_now() && !now().ref, "through VideoOut: %s", fs_get(REC));
    egame(3, 2, 0.0f); gpu(150, 0); estart(1, 0); for (int i = 0; i < 300; i++) { Q.limited = i % 10 < 5 ? 380 : 430; eplay(1); } CHECK(own_now() && !now().ref && !Q.pauses, "38 and 43 by turns: %s", fs_get(REC));
    egame(3, 2, 0.0f); gpu(120, 0); estart(1, 0); eplay(200); CHECK(own_now() && now().fast && !Q.pauses, "60 by itself: %s", fs_get(REC));
    /* 33 by something else: tried, given back after 60 s, and the places have nothing to say about 33. The same at 30: then the places */
    egame(3, 2, 0.0f); Q.limited = 330; gpu(150, 0); estart(1, 0); eplay(50); CHECK(free_now() && g_ua_trying, "tried: %s", fs_get(REC)); eplay(70); CHECK(own_now() && now().why[UA_ENGINE] == UA_NO && !now().ref && !now().none && now().open == -1 && !g_fg60_hold && row_ok(1, MEASURE), "no effect: %s\n%s", fs_get(REC), g_said); eplay(200); CHECK(own_now() && !now().ref, "never again: %s", fs_get(REC));
    egame(3, 2, 0.0f); Q.limited = 1; gpu(150, 0); estart(1, 0); eplay(55); CHECK(free_now() && now().ref == 300 && g_ua_trying && row_ok(1, TRY), "30: tried: %s", fs_get(REC)); eplay(65); CHECK(own_now() && now().why[UA_ENGINE] == UA_NO && now().ref == 300 && row_ok(1, NEXT), "30: no effect: %s", fs_get(REC)); estart(1, 0); CHECK(told() == 1, "then the places"); eplay(40); CHECK(own_now(), "alone");
    /* it dies of it: out, and 33 is no reference for the places */
    egame(3, 2, 0.0f); Q.smooth = 330; estart(1, 0); eplay(52); CHECK(free_now() && now().ref > UA_HIGH, "held"); if (now().pick < 0) { fs_put(CRASH, "a"); estart(1, 0); CHECK(now().why[UA_ENGINE] == UA_DIED && !now().ref && !told() && row_ok(1, MEASURE), "died: %s", fs_get(REC)); eplay(60); CHECK(own_now(), "out"); } else CHECK(0, "too late to die");
    /* the row goes off, or the game sets the variable, in the middle of the pause: generation goes on */
    egame(3, 2, 0.0f); Q.smooth = 330; estart(1, 0); s_until_pause(); CHECK(g_fg60_hold == UA_PAUSE, "a pause"); g_cfg.uncap_auto = 0; eplay(2); CHECK(!g_fg60_hold, "off: %d", g_fg60_hold); const int pp = Q.pauses; eplay(200); CHECK(Q.pauses == pp && own_now(), "and no more of them");
    egame(3, 2, 0.0f); Q.smooth = 330; estart(1, 0); s_until_pause(); g_was[1] = uc_bits(33.0f); engine_set(1, g_was[1]); eplay(2); CHECK(!g_fg60_hold && free_now(), "set to 33: %d", g_fg60_hold); eplay(14); CHECK(now().pick == UA_ENGINE, "%s", fs_get(REC));
    /* a second limit behind it: no effect after 60 s, its own value at once, the reference in the same start, then the places */
    egame(3, 2, 30.0f); Q.limited = 1; estart(1, 0); eplay(30 + 60); CHECK(free_now() && !now().why[UA_ENGINE], "not before 60 s: %s", fs_get(REC)); eplay(5); CHECK(own_now() && now().why[UA_ENGINE] == UA_NO && now().open == -1 && !g_ua_trying && !g_fg60_hold && row_ok(1, MEASURE), "no effect: %s\n%s", fs_get(REC), g_said);
    eplay(25); CHECK(now().ref == 300 && row_ok(1, NEXT), "and the reference: %s", fs_get(REC)); estart(1, 0); CHECK(told() == 1, "%s", fs_get(REC)); eplay(60); CHECK(own_now(), "the places alone");
    egame(0, 2, 30.0f); Q.limited = 1; estart(1, 0); eplay(200); CHECK(own_now() && now().none && row_ok(1, "does not work in this game, set Off"), "no places: %s", fs_get(REC));
    egame(3, 2, 33.0f); Q.limited = 1; estart(1, 0); eplay(110); CHECK(own_now() && now().why[UA_ENGINE] == UA_NO, "33 by the engine, 30 by something else: %s", fs_get(REC));
    /* the GPU holds the free game at 30: a pause shows it */
    egame(3, 2, 33.0f); gpu(262, 59); estart(1, 0); eplay(60); CHECK(Q.pauses == 1 && now().pick == UA_ENGINE && now().sure, "a full GPU: %s", fs_get(REC));
    /* the game dies: on trial it is out, and nobody else is blamed; proven once is forgiven, twice in a row is not */
    egame(3, 2, 33.0f); estart(1, 0); healers_armed(); eplay(34); CHECK(free_now(), "held"); fs_put(CRASH, "a"); estart(1, 0); CHECK(now().why[UA_ENGINE] == UA_DIED && !told() && g_ua.st == OPT_UC_REF, "died: %s", fs_get(REC)); self_healers("death on trial", 0); eplay(100); CHECK(own_now() && now().why[UA_ENGINE] == UA_DIED, "out: %s", fs_get(REC));
    egame(0, 2, 33.0f); estart(1, 0); eplay(60); fs_put(CRASH, "a"); estart(1, 0); eplay(60); CHECK(free_now() && now().pick == UA_ENGINE, "once: %s", fs_get(REC)); estart(1, 0); eplay(9); fs_put(CRASH, "b"); estart(1, 0); eplay(9); fs_put(CRASH, "c"); estart(1, 0); eplay(60); CHECK(own_now() && now().pick == -1 && now().why[UA_ENGINE] == UA_DIED && now().none, "twice: %s", fs_get(REC));
    /* dying after it was switched off is not its doing */
    egame(3, 2, 33.0f); estart(1, 0); eplay(34); g_cfg.uncap_auto = 0; eplay(3); fs_put(CRASH, "a"); estart(1, 0); CHECK(!now().why[UA_ENGINE] || !now().list, "%s", fs_get(REC)); eplay(60); CHECK(now().pick == UA_ENGINE, "%s", fs_get(REC));
    /* closed early, however often: it is tried again */
    egame(3, 2, 33.0f); for (int i = 0; i < 8; i++) { estart(1, 0); eplay(34); CHECK(free_now() && now().open == UA_ENGINE && !now().again && now().pick == -1 && !told(), "start %d: %s", i, fs_get(REC)); } eplay(20); CHECK(now().pick == UA_ENGINE, "%s", fs_get(REC));
    /* a variable the game does not obey: at 33 as before, and at 45 */
    for (int f = 33; f <= 45; f += 12) { egame(3, 2, (float)f); Q.limited = 10 * f; gpu(120, 0); estart(1, 0); eplay(900 / f + 59); CHECK(free_now() && !now().why[UA_ENGINE] && now().pick == -1, "%d, 59 s: %s", f, fs_get(REC)); eplay(8); CHECK(own_now() && now().why[UA_ENGINE] == UA_NO, "%d: %s\n%s", f, fs_get(REC), g_said); }
    /* a record that cannot be written: nothing is held */
    egame(3, 2, 33.0f); estart(1, 0); g_readonly = 1; eplay(100); CHECK(own_now() && !g_ua_trying && row_ok(1, NEXT), "no record, no change"); g_readonly = 0;
    /* a render size on trial goes first, and in the same start the engine's limit follows */
    egame(3, 2, 33.0f); estart(1, 3); CHECK(g_rm_trying && row_ok(1, "waits for the Render scale test"), "waits"); int s = 0; while (g_rm_trying && s++ < 100) { eplay(1); CHECK(own_now(), "not before its verdict"); } eplay(60); CHECK(s < 60 && free_now() && now().pick == UA_ENGINE && g_rm.result == 1, "both in one start, %d s: %s%s", s, fs_get(REC), fs_get(RREC)); printf("  Render scale and the engine's limit: both proven in the first start\n");
    estart(1, 3); eplay(3); CHECK(free_now() && g_ups_auto && !g_rm_trying && !g_ua_trying, "both from then on");
    /* the size is changed in the running game while the engine's limit is on trial: one at a time, and only the size is blamed */
    for (int dies = 0; dies < 2; dies++) {
        egame(3, 2, 33.0f); estart(1, 0); eplay(33); CHECK(free_now() && g_ua_trying, "on trial"); g_rm_trying = 1; eplay(2); CHECK(own_now() && !g_ua_trying && now().open == -1 && row_ok(1, "waits for the Render scale test"), "the size first: %s", fs_get(REC)); eplay(100); CHECK(own_now(), "as long as it takes");
        if (dies) { fs_put(CRASH, "a"); estart(1, 0); CHECK(!now().why[UA_ENGINE], "not its fault: %s", fs_get(REC)); }
        g_rm_trying = 0; eplay(50); CHECK(free_now() && now().pick == UA_ENGINE, "then it goes on: %s", fs_get(REC));
    }
    /* a lock at the engine's limit: nothing can be seen, so nothing is said */
    egame(3, 2, 40.0f); g_cfg.fps_lock = 40; estart(1, 0); g_cfg.fps_lock = 40; eplay(400); CHECK(!now().why[UA_ENGINE] && now().pick == -1 && g_ua_trying && !Q.pauses && row_ok(1, "set the FPS lock to 60"), "40 and 40: %s", fs_get(REC)); g_cfg.fps_lock = 60; eplay(25); CHECK(now().pick == UA_ENGINE, "and without the lock: %s", fs_get(REC));
    egame(3, 2, 0.0f); gpu(120, 0); estart(1, 0); g_cfg.fps_lock = 40; eplay(400); CHECK(own_now() && !now().ref && !Q.pauses, "40 is the lock's: %s", fs_get(REC));
    /* the same with a place: it cannot be taken back, so its mark goes until the size has its verdict, and its seconds do not count */
    for (int dies = 0; dies < 2; dies++) {
        clean(3, 1); memset(&Q, 0, sizeof(Q)); gpu(170, 20); Q.limited = 1; gstart(0); gsecs(80); Q.limited = 0; gstart(0); CHECK(told() == 1 && g_ua_trying && now().open == 0, "a place on trial"); gsecs(16); g_rm_trying = 1; gsecs(100);
        CHECK(now().open == -1 && now().pick == -1 && !now().why[0] && told() == 1, "the size first: %s", fs_get(REC));
        if (dies) { fs_put(CRASH, "a"); start(); CHECK(!now().why[0] && !now().again && told() == 1, "not its fault: %s", fs_get(REC)); continue; }
        g_rm_trying = 0; gsecs(3); CHECK(now().open == 0, "marked again: %s", fs_get(REC)); gsecs(15); CHECK(now().pick == 0, "and judged: %s", fs_get(REC));
    }
    /* the player starts the game again in front of the first frame: no death, by the menu or by closing it. Behind frames that have stopped it stays one */
    for (int how = 0; how < 3; how++) {
        clean(3, 1); reference(); start(); CHECK(told() == 1 && now().open == 0 && now().seen == 0, "on trial, no frame yet: %s", fs_get(REC)); const int w = g_writes;
        if (how == 0) { ua_restarts(); CHECK(g_writes == w + 1 && now().seen == 1, "told: %s", fs_get(REC)); ua_restarts(); CHECK(g_writes == w + 1, "once"); }
        if (how == 2) { g_ua.r->seen = 2; ua_save(); ua_restarts(); }
        start(); CHECK(how == 2 ? now().why[0] == UA_DIED && told() == 2 : !now().why[0] && now().again == 1 && told() == 1, "how %d: %s", how, fs_get(REC));
    }
    clean(3, 1); start(); ua_restarts(); start2(0, 0); ua_restarts(); CHECK(!g_writes, "nothing on trial: %s", fs_get(REC));
    /* the size is not decided yet, and the rate has told already: the record is written once, not every second */
    egame(3, 2, 0.0f); Q.smooth = 330; estart(1, 3); CHECK(g_rm_trying, "a size on trial"); g_tw = 1919; g_td = 100; eplay(5); g_td = 900; int before = -1;
    for (int i = 0; i < 120; i++) { g_rm_trying = 1; eplay(1); if (now().ref && before < 0) before = g_writes; } CHECK(before > 0 && g_writes <= before + 1 && own_now() && now().ref > UA_HIGH, "%d writes, then %d: %s", before, g_writes, fs_get(REC));
    g_rm_trying = 0; eplay(14); CHECK(free_now() && now().pick == UA_ENGINE, "and then it is tried: %s", fs_get(REC));
    /* the power goes at every write, with a value and with a bound */
    int cuts = 0;
    for (int cut = 1, over = 0; !over && bad < 10; cut++) {
        egame(1, 2, cut & 1 ? 33.0f : 0.0f); Q.smooth = 330; g_ops = 0; g_cut = cut; int went = 0;
        for (int i = 0; i < 6; i++) { estart(1, 0); eplay(60); if (g_dead) { power(); went = 1; cuts++; UaRec x[UA_LINES]; const char *r = fs_get(REC); CHECK(!*r || ua_read(r, g_title_id, x) == 1, "cut %d: %s", cut, r); } }
        over = !went; g_cut = 0; const UaRec r = now(); CHECK(r.pick == UA_ENGINE || (went && (r.why[UA_ENGINE] & UA_DIED)), "the power went at write %d: %s", cut, fs_get(REC));
    }
    CHECK(cuts > 5, "%d writes", cuts);
}
static void k_sizes(void)   /* a function that names a picture for a Pro; two numbers of 1080p are none */
{
    static const struct { uint32_t w, h, bar; } t[] = { { 3840, 2160, NEO_SIZE }, { 1920, 2160, NEO_SIZE }, { 1920, 1080, 0 }, { 1080, 2160, 0 } };
    static _Alignas(16) uint8_t f[512]; static const GiImp none[NEO_IMPS];
    for (int i = 0; i < 4; i++) {
        memset(f, 0x90, sizeof(f)); memcpy(f + 64, "\x55\x48\x89\xE5", 4); memcpy(f + 256, "\x55\x48\x89\xE5", 4);
        f[96] = 0xB8; memcpy(f + 97, &t[i].w, 4); f[101] = 0xB9; memcpy(f + 102, &t[i].h, 4);
        CHECK(neo_bar((uintptr_t)f + 128, (uintptr_t)f, (uintptr_t)f + sizeof(f), none) == t[i].bar, "%u x %u", t[i].w, t[i].h);
    }
}
static void h_menu(void)
{
    for (int uc = OPT_UC_HIDDEN; uc <= OPT_UC_FILE; uc++) for (int m = 0; m < 2; m++) for (int b = 0; b < 2; b++) {
        OptState s; memset(&s, 0, sizeof(s)); s.uncap_auto = m; s.uc = uc; s.uc_boot = b;
        char t[96]; opt_row_detail(t, sizeof(t), OPT_ROW_UNCAP, opt_row_stat(&s, OPT_ROW_UNCAP)); CHECK(strlen(t) <= 38, "\"%s\"", t);
        char l[600]; opt_format(l, sizeof(l), &s); CHECK(!strstr(l, "uncap_auto") == !(m && uc), "%s", l);
        CHECK(opt_uncap(&s).st != OPT_ACTIVE || (m && b && uc == OPT_UC_ON), "active only when it is");
    }
    for (int fg = 0; fg < 2; fg++) for (int cv = 0; cv < 2; cv++) for (int rm = 0; rm < 2; rm++) {
        int a[OPT_ROW_N], b[OPT_ROW_N], n = opt_menu_add_render(a, opt_menu_rows_cv(fg, 0, 0, cv, a), rm ? OPT_RM_OPEN : OPT_RM_HIDDEN), k = opt_menu_add_uncap(memcpy(b, a, sizeof(b)), n, OPT_UC_HIDDEN);
        CHECK(k == n && !memcmp(a, b, sizeof(int) * (size_t)n), "hidden: the menu as before");
        k = opt_menu_add_uncap(b, n, OPT_UC_OPEN);
        CHECK(k == n + 1 && k <= OPT_ROW_N && k <= 16 && b[k - 1] == OPT_ROW_OPACITY && b[k - 2] == OPT_ROW_UNCAP && (!rm || b[k - 3] == OPT_ROW_RENDER) && !memcmp(a, b, sizeof(int) * (size_t)(n - 1)), "behind Render scale, in front of Opacity");
    }
    printf("  memory: %u bytes of state, %u a record line, %u the record's buffers\n", (unsigned)sizeof(g_ua), (unsigned)sizeof(UaRec), 2u * UA_TEXT);
}
/* a game that asks VideoOut itself for 30: lifted while the row is on, without a search, a trial or a new start (main.c uncap_flip) */
static void l_flip(void)
{
    static const char ON[] = "it works: the limit is now 60 fps", STAY[] = "limit is off, the game stays at 30";
    for (int neo = 0; neo < 2; neo++) {
        clean(0, 0); g_is_neo = neo; g_game_flip_rate = 1; g_out_hz = 60; g_st_fg_on = 0;      /* generation off, 60 Hz */
        start(); secs(12, 30); CHECK(row_ok(1, STAY), "neo %d: held by something else", neo);
        secs(12, 34); CHECK(row_ok(1, ON), "neo %d: 34 fps", neo); secs(12, 48); CHECK(row_ok(1, ON) && !touched() && !g_ua_trying, "neo %d: 48 fps", neo);
        secs(12, 33); CHECK(row_ok(1, STAY), "neo %d: 33 fps is no proof", neo);
        g_st_fg_on = 1; CHECK(row_ok(1, "set 120 Hz and x2"), "neo %d: pairs of 30 + 30", neo);
        g_out_hz = 120; CHECK(row_ok(1, STAY), "neo %d: x2 at 120 Hz does not hold it", neo);
        g_cfg.fps_lock = 30; CHECK(row_ok(1, "set the FPS lock to 60"), "neo %d: the player's lock", neo); plugin();
        /* switched in the running game: VideoOut hears of it within a second, both ways, and the row asks for no new start */
        const int was = g_syncs; secs(5, 30); CHECK(g_syncs == was, "nothing changed");
        g_cfg.uncap_auto = 0; secs(2, 30); CHECK(g_syncs == was + 1 && row(0) == OPT_UC_OPEN && row_ok(0, ""), "neo %d: off", neo);
        g_cfg.uncap_auto = 1; secs(2, 30); CHECK(g_syncs == was + 2, "neo %d: on again", neo); secs(9, 45); CHECK(row_ok(1, ON), "neo %d: at once", neo);
        g_game_flip_rate = 0; CHECK(neo ? row(1) == OPT_UC_HIDDEN : row_ok(1, "does not work in this game, set Off"), "neo %d: a game that asks for every refresh", neo);
    }
    /* started with the row off: it is there to be switched on, a PS4 Pro too, and then it acts at once */
    for (int neo = 0; neo < 2; neo++) {
        clean(0, 0); g_is_neo = neo; g_game_flip_rate = 1; g_out_hz = 60; g_st_fg_on = 0; start2(0, 0); secs(20, 30); CHECK(row(0) == OPT_UC_OPEN, "neo %d: the row", neo);
        g_cfg.uncap_auto = 1; secs(9, 46); CHECK(row_ok(1, ON), "neo %d: live", neo);
        /* it was on once, the record says that no other limit can be lifted, and it was switched off again: the row stays (25.12, it was gone in the game and still there in the app) */
        clean(0, 0); g_is_neo = neo; g_game_flip_rate = 1; g_out_hz = 60; g_st_fg_on = 0; start(); secs(20, 46); CHECK(neo || now().none, "none left to try: %s", fs_get(REC));
        start2(0, 0); secs(20, 30); CHECK(row(0) == OPT_UC_OPEN, "neo %d: off again, the row is still there", neo);
        g_game_flip_rate = 0; CHECK(row(0) == OPT_UC_HIDDEN, "neo %d: nothing to lift at all: no row", neo);
    }
    /* places to search as well: that goes on as before, and "it works" is only said above 33.5 */
    clean(3, 1); g_game_flip_rate = 1; start(); secs(9, 30); CHECK(row_ok(1, "measuring the game, play on a minute"), "the search"); play(60); start(); CHECK(told() == 1, "and its trial"); secs(9, 60); CHECK(g_ua_trying && row_ok(1, "testing, play on for about a minute"), "60 fps in a menu is no verdict"); play(60); CHECK(now().pick == 0 && row_ok(1, ON), "%s", fs_get(REC));
}

/* a start closed before its first frame is no death; a black screen of 40 s is one; an update of the plugin asks again; a pause always ends */
static void m_early(void)
{
    clean(3, 1); reference(); start(); play(60); CHECK(now().pick == 0, "works: %s", fs_get(REC));
    for (int i = 0; i < 2; i++) { start(); play(1); CHECK(!now().seen, "no frame yet"); }
    start(); CHECK(now().pick == 0 && told() == 1, "a proven one, closed early twice: %s", fs_get(REC)); play(60);
    start(); CHECK(now().again == 0 && told() == 1, "played again");
    clean(3, 1); reference(); start(); play(1); start(); CHECK(told() == 1 && now().again == 1, "on trial: once more: %s", fs_get(REC)); play(1);
    start(); CHECK(told() == 2 && now().why[0] == UA_DIED, "twice in a row: it may die without a word: %s", fs_get(REC));
    g_title_upgraded = 1; start(); CHECK(!now().why[0] && !now().none, "another version of the plugin asks again: %s", fs_get(REC));
    clean(3, 2); G.hang = 1; reference(); start(); CHECK(told() == 1, "on trial"); play(39); CHECK(!now().seen, "39 s"); play(3); CHECK(now().seen == 5, "black: %s", fs_get(REC));
    start(); CHECK(told() == 2 && now().why[0] == UA_DIED, "a black screen costs it at once: %s", fs_get(REC));
    int stuck = 0;
    for (int menu = 0; menu < 60; menu++) {   /* the engine's variables are never found, and that is said in the second a pause begins */
        egame(0, 2, 5000.0f); gpu(262, 59); estart(1, 0);
        g_td = 50; Q.rate = 600; eplay(menu); Q.rate = 0; g_td = 900; eplay(400);
        int held = 0; for (int i = 0; i < 100; i++) { eplay(1); held += g_fg60_hold != 0; }
        stuck += held == 100;
    }
    CHECK(!stuck, "generation is held for good in %d of 60 starts", stuck);
}
int main(int argc, char **argv)
{
    g_talk = argc > 1 && argv[1][0] == 'v';
    g_img = VirtualAlloc(0, IEND + 0x10000, 0x3000, 4);
    srand(1);
    a_rule(); b_off(); c_first(); d_table(); e_record(); f_power(); g_others(); i_full(); j_engine(); k_sizes(); h_menu(); l_flip(); m_early();
    printf("%d failures\n", bad);
    return bad != 0;
}
"""


def run(name: str, rmode: str, uauto: str) -> tuple[int, str]:
    c, bc = OUT / f"{name}.c", OUT / f"{name}.bc"
    body = [PRE, heal, gate, "static BetaExpState g_bx;\n", real, marker, ups, '#include "opt_status.h"\n', RSCALE, USCALE, rmode,
            '#include "uncap.h"\n#include "game_imports.h"\n#include "neomap.h"\n', uauto, "#define BW_HOST\n" + read("black_watch.h"), T]
    c.write_text("\n".join(body).replace("#pragma once\n", ""), encoding="utf-8", newline="\n")
    r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-I", str(SRC), "-emit-llvm", "-c", str(c), "-o", str(bc)],
                       capture_output=True, text=True)
    if r.returncode:
        return 2, r.stderr[:3000]
    try:
        r = subprocess.run([str(LLVM / "lli.exe"), str(bc), *sys.argv[1:]], capture_output=True, text=True, errors="replace", timeout=600)
    except subprocess.TimeoutExpired:
        return 3, "no end"
    return r.returncode, r.stdout[-9000:] + r.stderr[-1500:]


OUT.mkdir(parents=True, exist_ok=True)
rc, out = run("t", RMODE, UAUTO)
print(out)
fail = rc != 0
# a broken copy has to be noticed. (name, header, what, instead)
M = (
    ("evidence", "u", "if (!(what & (NEO_TIME | NEO_CLOCK)) ||", "if (!what ||"),
    ("bars", "u", " || neo_bar(s->at, lo, hi, im) ||", " ||"),
    ("getter", "u", " || neo_for_all(calls, readers, i)) continue;", ") continue;"),
    ("question", "u", "        if (s->fn > 1u || !neo_answer(s, b)) continue;                     //", "        if (!neo_answer(s, b)) continue; //"),
    ("order", "u", "for (; k > 0 && c[k - 1u].rank > rank; k--)", "for (; 0; k--)"),
    ("twice", "u", "if (k < n && c[k].rank <= rank) continue;", ""),
    ("no_mark", "u", "    if (ua_save()) return 1;", "    if (ua_save() || 1) return 1;"),
    ("late_mark", "u", "r->open = k; r->seen = 0; r->crash = rm_crash_sig();", "r->seen = 0; r->crash = rm_crash_sig();"),
    ("fsync", "u", "const int kept = sceKernelFsync(fd) >= 0;", "const int kept = 1;"),
    ("in_place", "u", 'snprintf(tmp, sizeof(tmp), "%s.tmp", p);', 'snprintf(tmp, sizeof(tmp), "%s", p);'),
    ("rollback", "u", "for (uint32_t i = 0; i < done && !ok; i++)", "for (uint32_t i = 0; 0; i++)"),
    ("low", "u", "UA_LOW = 285", "UA_LOW = 284"),
    ("high", "u", "UA_HIGH = 315", "UA_HIGH = 316"),
    ("free", "u", "UA_FREE = 335", "UA_FREE = 336"),
    ("ref_s", "u", "UA_REF_S = 20", "UA_REF_S = 19"),
    ("free_s", "u", "UA_FREE_S = 10", "UA_FREE_S = 9"),
    ("same_s", "u", "UA_SAME_S = 60", "UA_SAME_S = 59"),
    ("frame900", "u", "#define UA_SHOWN 900u", "#define UA_SHOWN 700u"),
    ("dead", "u", "#define UA_MAX_DEAD 2", "#define UA_MAX_DEAD 3"),
    ("short", "u", "#define UA_MAX_SHORT 3", "#define UA_MAX_SHORT 4"),
    ("proven2", "u", ": proven ? 2 : *died", ": proven ? 3 : *died"),
    ("early_dies", "u", "const int early = !crash && !r->seen;", "const int early = 0;"),
    ("early_ever", "u", "(early ? proven ? 3 : 2 :", "(early ? 99 :"),
    ("black", "u", "{ g_ua.r->seen = 5; ua_save(); }", "{ }"),
    ("forget", "u", "for (int i = 0; i < g_ua.n && g_title_upgraded; i++) forgot", "for (int i = 0; i < 0; i++) forgot"),
    ("none_paused", "u", "if (r->none) { if (g_ua.look.run) ua_afresh(); return; }", "if (r->none) return;"),
    ("proven1", "u", ": proven ? 2 : *died", ": proven ? 1 : *died"),
    ("scanout", "u", "if (so_w > (uint32_t)r->w + 15u || so_h > (uint32_t)r->h + 15u || ", "if ("),
    ("target", "u", "(draws >= 128u && (t_w > w + 16u || t_h > h + 16u))", "0"),
    ("size_last", "u", "if (r->why[k] & UA_SIZE) return;", ""),
    ("top", "u", "UA_TOP = 303", "UA_TOP = 304"),
    ("top_low", "u", "UA_TOP = 303", "UA_TOP = 302"),
    ("scene", "u", "|| (draws ? draws < UA_SCENE : flips < 4u * UA_SHOWN) ||", "|| (!draws && flips < 4u * UA_SHOWN) ||"),
    ("scene_128", "u", "#define UA_SCENE 128u", "#define UA_SCENE 127u"),
    ("nobody_counts", "u", "|| (draws ? draws < UA_SCENE : flips < 4u * UA_SHOWN) ||", "|| draws < UA_SCENE ||"),
    ("not_counted_yet", "u", "|| (draws ? draws < UA_SCENE : flips < 4u * UA_SHOWN) ||", "|| (draws && draws < UA_SCENE) ||"),
    ("weight", "u", "UA_WEIGHT = 3", "UA_WEIGHT = 2"),
    ("fast_known", "u", "held = easy && no < UA_SAME_S ? UA_SAME_S : no;", "held = no;"),
    ("menu_wins", "u", "s->above >= UA_FREE_S && s->above >= UA_WEIGHT * held", "s->above >= UA_FREE_S"),
    ("not_sticky", "u", "    if (fast) r->fast = 1;", "    if (fast) { r->fast = 1; r->ref = 0; }"),
    ("fast_is_final", "u", "        if (!was->none) g_ua.r = was;\n", ""),
    ("scan_again", "u", "(was->none || (was->fast && !was->ref && was->why[UA_ENGINE]))", "was->none"),
    ("held_forgiven", "u", "(out || (proven && r->seen != 3))", "(out || proven)"),
    ("held_unseen", "u", "shown = v == UA_NO ? 3 : 1,", "shown = 1,"),
    ("held_at_once", "u", "if (v != UA_SIZE && g_ua.proven) {", "if (0) {"),
    ("held", "u", "return hz >= 36u * n ? 0 : pairs ? 1 : 3;", "return 0;"),
    ("tight", "u", " || __atomic_load_n(&g_lk.tight, __ATOMIC_RELAXED)", ""),
    ("the lock", "u", "if (player_lock() < FPS_LOCK_MAX && player_lock() * 10 <= UA_FREE - 300 + lim) return 2;", ""),
    ("the lock at 30 only", "u", "player_lock() * 10 <= UA_FREE - 300 + lim)", "player_lock() <= 30)"),
    ("the default lock", "u", "if (player_lock() < FPS_LOCK_MAX && player_lock()", "if (player_lock()"),
    ("the lock is a limit", "u", "blind || g_ua.rate.rate + 15u >= 10u * (uint32_t)player_lock())", "blind)"),
    ("two at once", "u", "if (k >= 0 && g_ua_trying && (g_rm_trying != 0) == (r->open == k)) {", "if (0) {"),
    ("two at once count", "u", " || (k >= 0 && g_rm_trying);", ";"),
    ("waits for ever", "u", "if (g_ua.st == OPT_UC_WAIT && !g_rm_trying && !now) {", "if (0) {"),
    ("x2 without generation", "u", "return hz >= 36u * n ? 0 : pairs ? 1 : 3;", "return hz < 36u * n;"),
    ("the player's restart", "u", "    g_ua.r->seen = 1;\n    ua_save();\n}\nstatic int ua_row", "}\nstatic int ua_row"),
    ("the lock's text", "u", "<= UA_FREE - 300 + lim) return 2;", "<= UA_FREE - 300 + lim) return 1;"),
    ("blame", "u", "{ rm_blame(); g_rm_excused = 1; }", "g_rm_excused = 1;"),
    ("excuse", "r", "if (g_rm_excused && proven) { crash = 0; r->seen = 1; }", ""),
    ("render_first", "u", "if (g_rm_trying && r->ref) {", "if (0) {"),
    ("render_only", "u", "if (g_rm_trying && r->ref) {", "if (g_rm_trying) {"),
    ("no_pause", "u", "l->run = want && ready && !l->wait;", "l->run = 0;"),
    ("pause_at_once", "u", "l->run = want && ready && !l->wait;", "l->run = want && !l->wait;"),
    ("pause_for_ever", "u", "    if (!l->run && paused) __atomic_fetch_and(", "    if (0) __atomic_fetch_and("),
    ("pause_clears_all", "u", "if (!l->run && paused) __atomic_fetch_and(&g_fg60_hold, ~UA_PAUSE,", "if (!l->run && paused) __atomic_fetch_and(&g_fg60_hold, 0,"),
    ("as_often", "u", ": l->gap < UA_GAP_MAX ? 2 * l->gap : l->gap;", ": l->gap;"),
    ("known_again", "u", " && !r->sure, g_ua.rate.cap >= UA_LOOK_S, lim)", ", g_ua.rate.cap >= UA_LOOK_S, lim)"),
    ("known_for_the_next", "u", "static void ua_out(UaRec *r, int k, int why)\n{\n    r->sure = 0;\n", "static void ua_out(UaRec *r, int k, int why)\n{\n"),
    ("room", "u", " && all && hz && idle * 100u >= all * (rate * 10u / hz + 5u) ? -1 : 0;", " ? -1 : 0;"),
    ("more_room", "u", "(rate * 10u / hz + 5u)", "(rate * 10u / hz + 20u)"),
    ("less_room", "u", "(rate * 10u / hz + 5u)", "(rate * 10u / hz - 7u)"),
    ("held_without_a_pause", "u", "const int no = score < 0 ? s->held : 0,", "const int no = s->held,"),
    ("one_pause_is_enough", "u", "return score > easy ||", "return score > 0 ||"),
    ("full_counts", "u", "(r->seen == 4 || (k == UA_ENGINE && !proven))", "(k == UA_ENGINE && !proven)"),
    ("one_round", "u", "late <= UA_SHORT; late += UA_SHORT", "late < UA_SHORT; late += UA_SHORT"),
    ("round_kept", "u", "if (r->why[i] == UA_SHORT) r->why[i] = 0;", ";"),
    ("queue_not_seen", "u", "    if (l->run > 1 && g_vo_submit_flips != vo) l->idle = l->all = 0;", "    ;"),
    ("queue_open", "u", " && __atomic_load_n(&g_sub_flip, __ATOMIC_ACQUIRE) == __atomic_load_n(&g_vo_sub_w, __ATOMIC_ACQUIRE);", ";"),
    ("another_frames_draws", "u", "? gv_frame_draws() : 0u;", "? drawn : 0u;"),
    ("saved_every_second", "u", "&& !other && !stood) return;", "&& !other && r->ref <= UA_HIGH) return;"),
    ("pause_in_the_mean", "u", "(paused ? (uint32_t)lim : s->rate)", "s->rate"),
    ("full_gpu_is_a_limit", "u", " && paused <= UA_FREE, fast", ", fast"),
    ("bound_not_seen", "u", "own = real ? real : ua_engine_bound() ? r->ref : 0,", "own = real,"),
    ("bound_without_pause", "u", "stood = over && at > UA_HIGH && l->all && l->idle * 10u >= l->all && l->rate + 15u >= at && l->rate <= at + 15u;", "stood = at > UA_HIGH && g_ua.even.n >= UA_LOOK_S && !r->ref;"),
    ("bound_full_gpu", "u", " && l->idle * 10u >= l->all && l->rate + 15u >= at", " && l->rate + 15u >= at"),
    ("bound_free", "u", " && l->rate <= at + 15u;", ";"),
    ("bound_any_rate", "u", "    if (!e->n || rate + UA_EVEN < e->hi || rate > e->lo + UA_EVEN)", "    if (!e->n)"),
    ("bound_ref_stays", "u", "    if (k == UA_ENGINE && r->ref > UA_HIGH) r->ref = r->w = r->h = 0;", ""),
    ("pause_left_on", "u", "    if (g_ua.look.run) __atomic_fetch_and(&g_fg60_hold, ~UA_PAUSE, __ATOMIC_ACQ_REL);\n    memset", "    memset"),
    ("pause_row_off", "u", "!r->ref && g_cfg.uncap_auto, (at", "!r->ref, (at"),
    ("engine_no_mark", "u", "    if (!ua_mark(r, UA_ENGINE)) {", "    if (0) {"),
    ("engine_early", "u", "(flips >= UA_SHOWN || r->pick == UA_ENGINE)", "1"),
    ("engine_late", "u", "(flips >= UA_SHOWN || r->pick == UA_ENGINE)", "flips >= UA_SHOWN"),
    ("engine_and_size", "u", "&& own && g_cfg.uncap_auto && !g_rm_trying &&", "&& own && g_cfg.uncap_auto &&"),
    ("engine_not_given_back", "u", "    g_uc_cmd.on = 0;\n", ""),
    ("engine_row_off", "u", "    if (engine && !g_cfg.uncap_auto) {", "    if (0) {"),
    ("engine_mark_stays", "u", "    r->open = g_ua.k = -1;", "    g_ua.k = -1;"),
    ("engine_at_30", "u", "lim = engine && own ? own : 300,", "lim = 300,"),
    ("engine_without_limit", "u", "    if (engine) g_uc_cmd.on = own > 0;\n", ""),
    ("engine_or_something_else", "u", "const int other = open &&", "const int other = 0 &&"),
    ("engine_asked_again", "u", "        g_ua.asked = 1;\n", ""),
    ("engine_closed_early", "u", "(r->seen == 4 || (k == UA_ENGINE && !proven))", "(r->seen == 4)"),
    ("engine_needs_a_start", "u", "    *boot = live ? want :", "    *boot ="),
    ("engine_out", "u", "    if (engine && r->why[k]) {", "    if (0) {"),
    ("engine_57", "u", "uc_f(own) * 10.0f < UA_MOST ?", "uc_f(own) * 10.0f < UA_MOST + 20 ?"),
    ("no_frames", "u", "return rm && rm < us ? rm : us;", "return rm;"),
    ("flip_live", "u", "if (was >= 0 && on != was) hz_sync_flip_rate_hw();", ";"),
    ("flip_proof", "u", "if (g_ua_flips10 > UA_FREE) return OPT_UC_ON;", "return OPT_UC_ON;"),
    ("flip_row_off", "u", "return alone || g_ua.st == OPT_UC_HIDDEN ? OPT_UC_OPEN : -1;", "return alone ? OPT_UC_OPEN : -1;"),
    ("flip_over_trial", "u", "if (g_game_flip_rate < 1 || g_ua.k >= 0) return -1;", "if (g_game_flip_rate < 1) return -1;"),
    ("hand", "u", 'if (g_neo_census || ps4_stat(LOG_DIR "/uncap", &st) == 0) {', "if (0) {"),
    ("pro", "u", "if (!g_ua.want || g_is_neo > 0) return;", "if (!g_ua.want) return;"),
    ("off", "u", "if (!g_ua.want || g_is_neo > 0) return;", "if (g_is_neo > 0) return;"),
    ("code_around", "u", "h = fnv1a_bytes(h, (const void *)(s->at - 16u), 48);", ";"),
    ("rescan", "u", "if (was && (was->none ||", "if (was && (0 ||"),
    ("render_size", "u", "const int small = g_rm.k >= 0;", "const int small = 0;"),
    ("scanout_unknown", "u", "|| !g_ups.own_w ||", "||"),
)


def mutant(m):
    name, where, a, b = m
    src = UAUTO if where == "u" else RMODE
    assert src.count(a) == 1, (name, src.count(a))
    s = src.replace(a, b)
    return name, run("m_" + name, s if where == "r" else RMODE, s if where == "u" else UAUTO)


if rc == 0 and len(sys.argv) == 1:
    with concurrent.futures.ThreadPoolExecutor(2) as ex:
        for name, (rc, out) in ex.map(mutant, M):
            if rc != 1:
                print(f"FAIL: the broken copy \"{name}\" gives {rc}\n{out[-600:]}")
                fail = True
    print(f"{len(M)} broken copies")

# main.c: where the pieces are called, the config key, the crash handler
load = MAIN[MAIN.index("load_early_adapt_cfg();"):]
order = [load.index(x) for x in ("ua_last_start();", "rm_last_start();", "beta_exp_heal();", "safe_marker(0)", "rs_boot();", "uc_boot();", "neo_boot();", "ua_boot();")]
hooks = read("debug_hooks.h")
label = re.search(r'#define OPT_UNCAP_LABEL "([^"]+)"', read("opt_status.h")).group(1)   # the READMEs speak to players: the row's name, not the key
for ok, what in (
    (order == sorted(order), "plugin_load: the last start is settled before the self-healers, the game changed after them and after the other three"),
    (MAIN.count("ua_boot();") == 1 and MAIN.count("ua_last_start();") == 1 and MAIN.count("ua_io_tick(") == 2, "one call of each"),
    ('strcmp(key, "uncap_auto") == 0) c->uncap_auto = (val != 0);' in MAIN, "the config key"),
    ("g_cfg.uncap_auto    = c.uncap_auto;" in MAIN, "the early config"),
    (re.search(r"c->uncap_auto\s+= 0;", MAIN), "off by default"),
    ('    fprintf(f, "uncap_auto = %d\\n", c.uncap_auto ? 1 : 0);' in MAIN, "the menu's save"),
    ("case OPT_ROW_UNCAP: c->uncap_auto = !c->uncap_auto; break;" in MAIN, "left / right"),
    (len(re.findall(r"nvis = opt_menu_add_render\(vis, nvis, os\.rm\);\n +nvis = opt_menu_add_uncap\(vis, nvis, os\.uc\);", MAIN)) == MAIN.count("nvis = opt_menu_rows_cv(") == 4, "the row is drawn and counted the same way"),
    (MAIN.index("vov_row(&m, OPT_RENDER_LABEL") < MAIN.index("vov_row(&m, OPT_UNCAP_LABEL") < MAIN.index('vov_row(&m, "Opacity"'), "drawn where it is counted"),
    (hooks.index("} else if (RM_TRYING) {") < hooks.index("} else if (UA_TRYING) {") < hooks.index('} else if (strncmp(g_title_id, "CUSA", 4) == 0) {', hooks.index("} else if (RM_TRYING) {")), "a crash on trial adapts nothing"),
    ("#define UA_TRYING g_ua_trying" in MAIN, "the crash handler sees the flag"),
    ('"uncap_auto"' in (ROOT / "launcher/src/main.c").read_text(encoding="utf-8", errors="replace"), "the app keeps the key"),
    (not re.search(r"CUSA\d", UAUTO), "no title in the code"),
    ("gv_look_io(sceKernelGetProcessTime(), ogl_io(ua_looking(rm_looking())));" in MAIN, "frames are asked for"),
    (MAIN.count("!__atomic_load_n(&g_fg60_hold, __ATOMIC_ACQUIRE);") == 2, "both hooks stop generating in a pause"),
    (len(re.findall(r"    const uint32_t subs = __atomic_load_n\(&g_vo_sub_w, __ATOMIC_ACQUIRE\);\n    vcfg_in_submit_inc\(\);\n    int32_t rc = flip_inner_ex\([01], (?:.*\n){1,8}?    __atomic_store_n\(&g_sub_flip, subs, __ATOMIC_RELEASE\);\n", MAIN)) == 2, "a flip closes the submits in front of it"),
    (all(f"**{label}" in (ROOT / f).read_text(encoding="utf-8") for f in ("README.md", "README_RU.md")), f"both READMEs name the row {label}"),
):
    if not ok:
        print("FAIL:", what)
        fail = True
print("test_uncap_auto:", "FAIL" if fail else "PASS")
sys.exit(1 if fail else 0)
