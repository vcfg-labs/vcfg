#!/usr/bin/env python3
"""feat120 UPS: classic/source/upscale.h on the host - the REAL functions, compiled from the source text with fakes for the
console calls.

  A. flag off: the registration goes through with the very same pointers, nothing is allocated, registered or logged
  B. flag text (also the four-field text of earlier builds), size rule, flip tail finder
  C. the command list = the game's buffers without their tail, our pass, the tail; the slot of an unfinished pass is never
     written again; a flip without a tail and another handle pass through; a last buffer that is only the tail
  D. the pass: every packet well formed, <= UPS_HEAD_DW dwords, 240 x 135 groups, waits for the game's rendering first
     and for the flip of its own index before the dispatch, code address / registers of ups4, the table
  F. the game's 720p set is registered as ours at 1080p, the pass goes buffer i -> buffer i under the game's own index and
     tail; a 1080p set, a set at another start, too many buffers, PQ, a Pro and too little memory pass through untouched; a
     later 1080p registration switches it off, a later 720p one reuses the memory; SHARED; VideoOutSubmitFlip; missed passes
  G. ups_pool: SHARED with one buffer in the netpool: only with the full canvas layout, one buffer per index again without it;
     its place in the pool of the console logs, against the motion pairs
  H. sizes VideoOut refuses: the rows a game rounds up are left out on the screen and in the pass; any other size goes to the
     screen as 1280x720 with a second pass; the game sees no error it would not get anyway; off = one call as before
     below 1280x720 no size VideoOut takes fits into the game's buffers: ours of 1280x720, when the memory is there; g_ups.half
     says it in a start at a larger size
  I. VOPROBE (dev): every size once, the game's sets untouched, nothing left registered or allocated
"""
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "upscale_stage"
MAIN_C = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")


def func(src, sig):
    i = src.index(sig)
    return src[i:src.index("\n}\n", i) + 2]


PRE = r"""
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "shaders.h"
#include "opt_status.h"
static struct { int upscaler, framegen, render_mode; } g_cfg = { 1, 1, 0 };
#define PKT3(op, nbody, st) (0xC0000000u | (((uint32_t)(nbody) - 1u) << 16) | ((uint32_t)(op) << 8) | ((uint32_t)(st) << 1))
#define LOG_DIR "/x"
#define GV_MAXE 24
#define INJECT_AFTER_FLIPS 120
static char g_last[256];
#define STAGE(...) (g_stage++, (void)snprintf(g_last, sizeof(g_last), __VA_ARGS__))
#define lg(...) ((void)0)
typedef struct { uint32_t format, tilingMode, aspectRatio, width, height, pitchInPixel, option, r0; uint64_t r1; } VoAttr;
typedef struct { uint64_t count, processTime, tsc; int64_t flipArg; uint64_t submitTsc, r0; int32_t gcQueueNum, flipPendingNum, currentBuffer; } VoFlipStatus;
static int g_stage, g_is_neo, g_fmt_supported = 1, g_mid1080, g_cv_720, g_mbuf_state, g_mbase = 16, g_nbuf = 3, g_ngame = 3, g_game_idx_hi = 3;
static uint32_t g_bw = 1280, g_bh = 720, g_pitch = 1280, g_flips, g_t_dfmt = 10;
static uint64_t g_buf[16] = { 0x880000000ull, 0x880400000ull, 0x880800000ull };
static VoAttr g_attr = { 0x80000000u, 0, 0, 1280, 720, 1280, 0, 0, 0 };
static size_t f_free = 0x40000000u; static int f_alloc, f_reg, f_reg_start, f_reg_n, f_submits, f_wait_idx = -1, f_file; static char f_text[32];
static VoAttr f_reg_attr; static uint64_t f_now;
static size_t sceKernelGetDirectMemorySize(void) { return 0x128000000ull; }
static size_t dm_avail(size_t a) { return f_free; }
static size_t dm_avail_range(long s, long e, size_t a, long *at) { return f_free; } static size_t ml_bytes(void) { return 0; }
static int f_cold; static void pyr_cache_invalidate(void) { f_cold++; }
static void own_alloc_inc(void) {} static void own_alloc_dec(void) {}
static size_t f_al, f_step;
static int32_t sceKernelAllocateDirectMemory(long s, long e, size_t n, size_t a, int t, long *p) { f_alloc++; f_al = a; f_free -= n; *p = 0x100000000l; return 0; }
static int32_t sceKernelMapDirectMemory(void **m, size_t n, int pr, int fl, long p, size_t a) { *m = calloc(1, n + 0x200000); *m = (void *)(((uintptr_t)*m + 0x1FFFFF) & ~(uintptr_t)0x1FFFFF); return 0; }
static int32_t sceKernelReleaseDirectMemory(long p, size_t n) { f_alloc--; return 0; }
static int32_t sceKernelMunmap(void *m, size_t n) { return 0; }
#define FLEX_GPU_MAX 8
static struct { void *aligned_va; } g_flex_gpu_slots[FLEX_GPU_MAX];
static uint8_t f_fx[64]; static int f_fx_on, f_fx_n, f_fx_ok = 1; static size_t f_fx_sz;   /* the probe's block */
static void *alloc_flex_gpu(size_t n, size_t a) { if (f_fx_on) { if (!f_fx_ok || a != 0x200000u) return NULL; f_fx_n++; f_fx_sz = n; return f_fx; } void *m = calloc(1, n + a); return (void *)(((uintptr_t)m + a - 1) & ~(uintptr_t)(a - 1)); }
static uint64_t sceKernelGetProcessTime(void) { return f_now; }
static const char *f_uns; static uint32_t f_scene;   /* UNSCALE: the text of its flag, NULL = no file; the scene the scan sees */
static uint32_t gv_scene_wh(void) { return f_scene; }
static void *f_own[4]; static uint32_t f_nown; static int f_own_read;   /* the game's buffers the scanner watches; it saw a title read an older picture */
static void gv_set_own(void *const *b, uint32_t n) { f_nown = n; for (uint32_t i = 0; i < n && i < 4; i++) f_own[i] = b[i]; }
static int gv_own_read(void) { return f_own_read; }
static uint32_t g_vo_submit_flips; static int f_mode; static int rm_now(void) { return f_mode; }   /* the render mode the game draws at now */
static const char *f_shp;
static int f_fxp; static int sceKernelOpen(const char *p, int f, int m) { if (strstr(p, "/unscale")) return f_uns ? 6 : -1; if (strstr(p, "/sharpen")) return f_shp ? 7 : -1; if (strstr(p, "/flexprobe")) return f_fxp ? 8 : -1; return f_file ? 5 : -1; }
static long sceKernelRead(int fd, void *b, size_t n) { if (fd == 6) { memcpy(b, f_uns, strlen(f_uns)); return (long)strlen(f_uns); } if (fd == 7) { memcpy(b, f_shp, strlen(f_shp)); return (long)strlen(f_shp); } size_t l = strlen(f_text); memcpy(b, f_text, l); return (long)l; }
static void sceKernelClose(int fd) { }
static int dcb_mem_ok(uintptr_t a, size_t n) { return 1; }
static uint32_t tile_idx_now(void) { return g_attr.tilingMode == 0 ? 10u : 8u; }
static int32_t insert_wait_flip_done(uint32_t *p, uint32_t n, int32_t h, uint32_t i) { f_wait_idx = (int)i; for (uint32_t k = 0; k < n; k++) p[k] = PKT3(0x10, n - 1, 0) * (k == 0) + (k ? 0xAB000000u + i : 0); return 0; }
static void *f_reg_ad[4]; static size_t f_flex; static int g_safe; static int32_t sceKernelAvailableFlexibleMemorySize(size_t *n) { *n = f_flex; return 0; }
static int32_t (*f_rule)(int32_t start, void *const *ad, int32_t n, const VoAttr *at);
static int32_t f_register(int32_t h, int32_t start, void *const *ad, int32_t n, const VoAttr *at) { f_reg++; int32_t rr = f_rule ? f_rule(start, ad, n, at) : 1; if (rr < 0) return rr; for (int i = 0; i < n && i < 4; i++) f_reg_ad[i] = ad[i]; f_reg_start = start; f_reg_n = n; f_reg_attr = *at; return rr; }
static int32_t f_status(int32_t h, VoFlipStatus *s);
#define HOOK_CONTINUE(name, type, ...) f_##name(__VA_ARGS__)
static uint32_t f_alone, *f_alone_d, f_alone_n; static volatile uint64_t *f_done; static int f_insub;
static int32_t f_sceGnmSubmitCommandBuffers(uint32_t n, void **d, uint32_t *s, void **c, uint32_t *cs) { f_alone += n; f_alone_d = d[0]; f_alone_n = s[0]; return f_insub == 1 ? 0 : -1; }
static void vcfg_in_submit_inc(void) { f_insub++; } static void vcfg_in_submit_dec(void) { f_insub--; }
static int f_during; static size_t f_seen_len; static uint64_t f_seen_room; static void during(void);
static void sceKernelUsleep(uint32_t us) { if (f_during == 1) { f_during = 2; during(); } f_now += us; if (f_done) *f_done = 1; }
#define f_sceVideoOutRegisterBuffers f_register
#define f_sceVideoOutGetFlipStatus f_status
static int32_t sceVideoOutGetFlipStatus(int32_t h, VoFlipStatus *s) { return f_status(h, s); }
static int g_status_hooked = 1;
static int g_canvas_mode, g_cv_lite, g_ups_pool_want; static uint32_t g_cv_np, g_prev_idx, g_prev2_idx; static uint64_t g_ups_pool_va; static int g_og2 = -1;
static int f_unreg, f_unreg_rc, f_dm_n; static uint8_t f_dm[64]; static int32_t (*f_unrule)(int32_t slot);
static int32_t sceVideoOutUnregisterBuffers(int32_t h, int32_t slot) { f_unreg++; return f_unrule ? f_unrule(slot) : f_unreg_rc; }
static void *alloc_dm_range(long s, long e, size_t n, size_t a, int t, long *p) { if (f_free < n || t != 3) return NULL; f_dm_n++; f_free -= n; *p = 0x100000; return f_dm; }
static void free_flex(size_t n);
static void free_dm_block(void **m, long *p, size_t *n, const char *tag) { if (*p < 0) free_flex(*n); else { f_dm_n--; f_free += *n; } *m = NULL; *p = 0; *n = 0; }
#define VCFG_DEV_REMOTE 1
#include "fg8_table_min.h"
#include "pool_min.h"
"""
TESTS = r"""
static void during(void) { f_seen_len = ups_not_ours(0, 0x7000000u); g_shp.last = 0; f_seen_room = shp_room(g_flips + 100000u); }
static int bad; static void ck(int c, const char *w) { printf("%s %s\n", c ? "ok  " : "FAIL", w); if (!c) bad++; }
static uint32_t game[200]; static void *D[2]; static uint32_t S[2]; static void *C[2]; static uint32_t CS[2];
static void mkgame(uint32_t body, uint32_t tail) {
    for (uint32_t i = 0; i < 200; i++) game[i] = 0;
    for (uint32_t i = 0; i < body; i += 2) { game[i] = PKT3(0x46, 1, 0); game[i + 1] = 7; }
    if (tail) { game[body] = PKT3(0x10, tail - 1, 0); game[body + 1] = 0x68750777u; for (uint32_t i = 2; i < tail; i++) game[body + i] = 0x5A000000u + i; }
    D[0] = &game[190]; S[0] = 8; D[1] = game; S[1] = (body + tail) * 4; C[0] = C[1] = NULL; CS[0] = CS[1] = 0; }
static void io(int file, const char *t) { f_file = file; strcpy(f_text, t); f_now += 3000000; ups_io(f_now); }
static int f_skip = -1;   /* a slot the GPU never runs */
static void finish(void) { for (uint32_t s = 0; s < UPS_SLOTS; s++) { if ((int)s == f_skip) continue; uint64_t *t = (uint64_t *)(g_ups.ctl + UPS_SLOTS_OFF + s * UPS_SLOT_BYTES + 0x80); if (!t[3]) { t[0] = 1000; t[1] = 1500; t[2] = t[3] = 1; } } }
/* VideoOut of the console logs: 16:9 only, not under 1280x720; f_min = the only size it takes; pitches */
static int f_only, f_pitch; static size_t f_left;   /* DirectMemory free in a SHARED start */
static int32_t rule(int32_t start, void *const *ad, int32_t n, const VoAttr *a) {
    if (a->width * 9u != a->height * 16u || a->width < 1280u) return (int32_t)0x80290005;
    if (f_only && a->width != 1280u) return (int32_t)0x80290005;
    return f_pitch && a->pitchInPixel != (uint32_t)f_pitch ? (int32_t)0x80290004 : 1; }
static int32_t none(int32_t start, void *const *ad, int32_t n, const VoAttr *a) { return (int32_t)0x80290005; }
static int32_t full(int32_t start, void *const *ad, int32_t n, const VoAttr *a) { return (int32_t)0x80290010; }
/* VideoOut with its sixteen indices and four sets, for the probe */
static int f_fx_no;
static void *vo_at[16]; static int vo_set[16], vo_low, vo_bad; static uint32_t vo_calls;
static size_t g_have;
static int32_t vo_reg(int32_t start, void *const *ad, int32_t n, const VoAttr *a) {
    int s = 0; vo_calls++;
    if (n != 1 || start < vo_low) vo_bad++;                     /* the game's own indices are never named */
    if (ad[0] == f_dm && f_dm_n != 1) vo_bad++;                 /* only while it is allocated */
    if (ad[0] != f_dm && ad[0] != f_fx && (size_t)a->pitchInPixel * ((a->height + 63) & ~63) * 4 > g_have) vo_bad++;
    if (ad[0] == f_fx) { if (f_fx_n != 1) vo_bad++; if (f_fx_no) return (int32_t)0x80290013; }
    if (vo_at[start]) return (int32_t)0x80290010;
    int32_t r = rule(start, ad, n, a); if (r < 0) return r;
    for (int i = 0; i < 16; i++) if (vo_at[i] && vo_set[i] >= s) s = vo_set[i] + 1;
    if (s > 3) return (int32_t)0x8029000F;
    vo_at[start] = ad[0]; vo_set[start] = s; return s; }
static int f_fx_keep;
static int32_t ours(int32_t start, void *const *ad, int32_t n, const VoAttr *a) { if (ad[0] != f_dm && ad[0] != f_fx) return (int32_t)0x80290005; g_have = (size_t)-1; return vo_reg(start, ad, n, a); }
static void free_flex(size_t n) { f_fx_n--; if (n != f_fx_sz) vo_bad++; }
static int32_t vo_unreg(int32_t slot) { int k = 0; if (f_unreg_rc) return f_unreg_rc; if (f_fx_keep && vo_at[15] == f_fx) return -1; for (int i = 0; i < 16; i++) if (vo_at[i] && vo_set[i] == slot) { vo_at[i] = NULL; k = 1; } return k ? 0 : -1; }
int main(int argc, char **argv)
{
    int mode = atoi(argv[1]);
    mkgame(40, 64);
    if (mode == 0) {   /* A: off */
        io(0, ""); io(0, "");
        void *const gad[3] = { (void *)g_buf[0], (void *)g_buf[1], (void *)g_buf[2] }; void *const *ad = gad; const VoAttr *at = &g_attr;
        ups_front_register(7, 0, &ad, 3, &at);
        ck(ad == gad && at == &g_attr && !g_ups.fn, "flag off: the registration keeps the caller's own pointers, no flip gets a pass");
        ck(!f_alloc && !f_reg && !g_stage && g_ups.state == 0 && f_wait_idx < 0, "flag off: no memory, no registration, no log line");
        ck(vo_register_raw(7, 0, gad, 3, &g_attr) == 1 && f_reg_ad[2] == gad[2] && f_reg_attr.width == 1280, "flag off: the raw registration is passed on");
        return bad; }
    if (mode == 1) {   /* B */
        UpsCfg c = ups_parse(NULL); ck(!c.on, "no file = off"); c = ups_parse("0\n"); ck(!c.on, "\"0\" = off");
        c = ups_parse(""); ck(c.on && c.c100 == 80, "an empty file = on with the default"); c = ups_parse(" 50\n"); ck(c.on && c.c100 == 50, "\"50\"");
        c = ups_parse("80 3 1 1"); ck(c.on && c.c100 == 80 && !ups_word("80 3 1 1", "old") && !ups_word("", "old") && !ups_word(NULL, "old"), "the text of earlier builds"); c = ups_parse("65 old\n"); ck(c.on && c.c100 == 65 && ups_word("65 old\n", "old"), "\"65 old\""); c = ups_parse("old"); ck(c.on && c.c100 == 80 && ups_word("old", "old"), "\"old\" alone"); c = ups_parse("9999999999"); ck(c.on && c.c100 == 80, "an unusable number = the default");
        ck(ups_size_ok(1280, 720, 1280) && ups_size_ok(1600, 900, 1664) && !ups_size_ok(1920, 1080, 1920) && !ups_size_ok(1920, 800, 1920) && !ups_size_ok(320, 180, 320), "sizes");
        int e = 0;
        for (uint32_t t = 16; t <= 128; t += 8) { mkgame(20, t); if (ups_tail_dw(game, 20 + t) != t) e++; } mkgame(40, 0); if (ups_tail_dw(game, 40)) e++;
        ck(!e, "tail finder: every length 16..128, none when there is none"); return bad; }
    if (mode == 4) {   /* F */
        static uint8_t gb[4][64]; void *const gad[5] = { gb[0], gb[1], gb[2], gb[3], gb[0] };
        VoAttr a7 = { 0x80000000u, 0, 0, 1280, 720, 1280, 0, 0, 0 }, a10 = a7, apq = a7; a10.width = a10.pitchInPixel = 1920; a10.height = 1080; apq.format = 0x88740000u;
        void *const *ad = gad; const VoAttr *at = &a7;
#define REG(st, n, A) (ad = gad, at = &(A), ups_front_register(7, st, &ad, n, &at), ad == gad && at == &(A))
        f_file = 0; ck(REG(0, 2, a7) && !f_alloc && g_ups.state == 0, "front: no flag file, registration untouched");
        f_file = 1; strcpy(f_text, "0"); ck(REG(0, 2, a7) && !f_alloc && g_ups.state == 0, "front: flag text 0, registration untouched");
        strcpy(f_text, "80");
        ck(REG(0, 2, a10) && REG(2, 2, a7) && REG(0, 5, a7) && REG(0, 1, a7) && REG(0, 2, apq) && !f_alloc && g_ups.state == 0, "front: 1080p, another start, 5 or 1 buffers, PQ: untouched");
        g_is_neo = 1; ck(REG(0, 2, a7) && !f_alloc && g_ups.state == -1, "front: PS4 Pro refused"); g_ups.state = 0;
        { const size_t had = f_free; const int al = f_alloc; g_ups_auto = 1; f_free = 0x4000000u + 2 * 0x900000u - 1; ck(REG(0, 2, a7) && f_alloc == al && g_ups.state == -1 && !g_ups.shared, "front: PS4 Pro, chosen in the menu, one byte short: the game's own set, never shared"); g_ups.state = 0;
          f_free++; ck(!REG(0, 2, a7) && f_alloc == al + 1 && f_free == 0x4000000u && !g_ups.shared && at->width == 1920 && at->height == 1080 && (uint8_t *)ad[1] == (uint8_t *)ad[0] + 0x900000 && ad[0] == (void *)g_ups.mem, "front: PS4 Pro, chosen in the menu: ours of 1920x1080, 9 MB each");
          ck(REG(0, 2, a10) && g_ups.fn == 0, "front: PS4 Pro, a set of 1080p or more: untouched"); g_ups_auto = 0; f_free = had; f_alloc = al; memset(&g_ups, 0, sizeof(g_ups)); }
        g_is_neo = 0;
        ck(vo_register_raw(7, 0, gad, 2, &a7) == 1 && f_reg == 1 && f_reg_ad[0] == gad[0] && f_reg_attr.width == 1280, "raw registration: passed on"); f_reg = 0;
        f_free = 0x4000000u + 0x800000u; f_flex = 0x1000000u + 0x1000000u; g_safe = 1;
        ck(!REG(0, 2, a7) && !f_alloc && g_ups.shared && g_ups.state == 1 && at->width == 1920 && f_free == 0x4800000u, "front, shared: too little DirectMemory, ours in FlexibleMemory");
        ck(vo_register_raw(7, 0, ad, 2, at) == 1 && f_reg_n == 2 && f_reg_ad[0] == gad[0] && f_reg_ad[1] == gad[1] && f_reg_attr.width == 1280 && f_reg_attr.pitchInPixel == 1280, "front, shared: VideoOut gets the game's own set");
        { void *const all[3] = { ad[0], ad[1], gb[3] }; f_reg = 0; ck(vo_register_raw(7, 0, all, 3, at) < 0 && !f_reg && vo_register_raw(7, 14, all + 2, 1, at) == 1 && f_reg_ad[0] == gb[3] && f_reg_attr.width == 1920, "front, shared: one group with ours refused, our own group passed on"); }
        { UpsList L; uint32_t n = 2; ck(ups_front_take(&L, 7, &n, D, S, C, CS, 1) && n == 3 && f_wait_idx == 1, "front, shared: the pass is the same"); }
        {   /* the one buffer in the netpool */
            static uint8_t pool[64]; UpsList L; uint32_t n; int e = 0; uint8_t *own = g_ups.mem;
#define GO(i) (finish(), n = 2, ups_front_take(&L, 7, &n, D, S, C, CS, (i)))
#define OUTP ((const uint32_t *)(g_ups.ctl + UPS_SLOTS_OFF + (g_ups.seq % UPS_SLOTS) * UPS_SLOT_BYTES))[8]
#define TWO(x) (g_buf[0] == (uintptr_t)own && g_buf[1] == (uintptr_t)(own + 0x800000) && OUTP == (uint32_t)((uintptr_t)(own + (x) * 0x800000) >> 8))
#define ONE() (g_buf[0] == (uintptr_t)pool && g_buf[1] == (uintptr_t)pool && OUTP == (uint32_t)((uintptr_t)pool >> 8))
            uint64_t b2 = g_buf[2]; g_buf[0] = (uintptr_t)ad[0]; g_buf[1] = (uintptr_t)ad[1]; g_prev_idx = 1; g_prev2_idx = 0;
            ck(g_ups_pool_want == 1, "pool: asked for when ours are in FlexibleMemory");
            { char k[32]; int kf = f_file; strcpy(k, f_text); f_file = 0; int none = ups_pool_flag(); f_file = 1; strcpy(f_text, "0"); int off = ups_pool_flag(); f_file = kf; strcpy(f_text, k); ck(none == 1 && off == 0, "pool: on without a flag file, off with 0"); }
            g_canvas_mode = 1; g_cv_np = NP_ALL; for (int i = 0; i < 4; i++) e += GO(i & 1) != 1 || !TWO(i & 1);
            ck(!e && !g_ups.pooled, "pool: nothing given: one buffer per index, as before");
            g_ups_pool_va = (uintptr_t)pool; for (int i = 0; i < 4; i++) e += GO(i & 1) != 1 || !ONE();
            ck(!e && g_ups.pooled && g_prev_idx == 1 && g_buf[2] == b2, "pool: every index writes and reads the one buffer; no other index is touched");
            { const uint32_t *t = &OUTP - 8; ck(t[0] == (uint32_t)((uintptr_t)gad[1] >> 8), "pool: the source is still the game's buffer of this index"); }
            ck(vo_register_raw(7, 0, (void *const *)g_ups.fdst, 2, at) == 1 && f_reg_ad[0] == gad[0] && f_reg_ad[1] == gad[1], "pool: VideoOut still gets the game's own set");
            for (int k = 0; k < 3; k++) { g_prev_idx = 1; g_canvas_mode = k != 0; g_cv_np = k == 1 ? NP_ALL & ~4u : NP_ALL; g_cv_lite = k == 2 ? 2 : 0;
                e += GO(0) != 1 || !TWO(0) || g_ups.pooled || g_prev_idx != 0xFFFFFFFFu || g_prev2_idx != 0xFFFFFFFFu; g_prev_idx = 1; e += GO(1) != 1 || !TWO(1) || g_prev_idx != 1;
                g_canvas_mode = 1; g_cv_np = NP_ALL; g_cv_lite = 0; e += GO(0) != 1 || !ONE(); }
            ck(!e, "pool: 2.36, a history outside the pool, the ring: back to one buffer per index, that frame has no partner; then the pool again");
            ck(!REG(0, 2, a7) && !g_ups.pooled && ad[0] == (void *)own && ad[1] == (void *)(own + 0x800000), "pool: a new registration gets one buffer per index");
            g_buf[0] = (uintptr_t)ad[0]; g_buf[1] = (uintptr_t)ad[1]; ck(GO(1) == 1 && ONE(), "pool: and the next flip the one in the pool");
            g_buf[0] = (uintptr_t)own; g_buf[1] = (uintptr_t)(own + 0x800000); ck(GO(1) == 1 && ONE(), "pool: a table written behind our back is put right");
            f_done = (volatile uint64_t *)(void *)(g_ups.ctl + UPS_SLOTS_OFF + ((g_ups.seq + 1) % UPS_SLOTS) * UPS_SLOT_BYTES + 0x98); g_canvas_mode = 0; ck(ups_front_vout(7, 0) == 0 && TWO(0), "pool: the same on the VideoOutSubmitFlip path"); f_done = 0; f_alone = 0;
            g_cv_np = 0; g_ups_pool_va = 0; g_ups_pool_want = 0; }
        memset(&g_ups, 0, sizeof(g_ups)); f_reg = 0; f_wait_idx = -1; f_flex -= 1; ck(REG(0, 2, a7) && g_ups.state == -1, "front, shared: less than 16 MB of FlexibleMemory would be left: refused");
        memset(&g_ups, 0, sizeof(g_ups)); f_flex = 0x10000000u; g_safe = 0; ck(REG(0, 2, a7) && g_ups.state == -1, "front, shared: not for 2.36"); f_flex = 0; g_ups.state = 0;
        f_free = 0x4000000u + 0x800000u; ck(REG(0, 2, a7) && !f_alloc && g_ups.state == -1, "front: less than 64 MB would be left: refused"); g_ups.state = 0; f_free = 0x40000000u;
        ck(!REG(0, 2, a7) && f_alloc == 1 && 0x40000000u - f_free == 0x1000000u && at->width == 1920 && at->height == 1080 && at->pitchInPixel == 1920 && at->format == a7.format && at->tilingMode == 0
           && ad[0] == (void *)g_ups.mem && ad[1] == (void *)(g_ups.mem + 0x800000), "front: two buffers of ours, 16 MB, 1920x1080 in the game's format");
        g_bw = 1920; g_bh = 1080; g_pitch = 1920; g_buf[0] = (uintptr_t)ad[0]; g_buf[1] = (uintptr_t)ad[1]; g_attr = *at;
        int e = 0;
        for (int i = 0; i < 300; i++) { UpsList L; uint32_t n = 2, idx = i & 1; if (i) finish();
            if (!ups_front_take(&L, 7, &n, D, S, C, CS, idx) || n != 3 || L.d[0] != D[0] || L.d[1] != game || L.s[1] != 160 || memcmp((uint8_t *)L.d[2] + L.s[2] - 256, game + 40, 256) || f_wait_idx != (int)idx) e++;
            const uint32_t *t = (const uint32_t *)(g_ups.ctl + UPS_SLOTS_OFF + (g_ups.seq % UPS_SLOTS) * UPS_SLOT_BYTES);
            if (t[0] != (uint32_t)((uintptr_t)gad[idx] >> 8) || (t[2] & 0x3FFF) != 1279 || t[8] != (uint32_t)((uintptr_t)ad[idx] >> 8) || (t[10] & 0x3FFF) != 1919) e++; }
        ck(!e && f_reg == 0 && f_alloc == 1, "front: 300 flips: game's buffer i -> our buffer i, wait for index i, the game's tail last, no registration of our own");
        UpsList L; uint32_t n = 2; ck(!ups_front_take(&L, 8, &n, D, S, C, CS, 0) && !ups_front_take(&L, 7, &n, D, S, C, CS, 2) && n == 2, "front: another handle or index: untouched");
        io(1, "50 old"); ck(g_ups.c100 == 50 && g_ups.old && !ups_own(), "front: \"old\" in play"); g_ups_auto = 1; io(0, "old"); ck(g_ups.c100 == 80 && !g_ups.old && ups_own(), "front: without the file never old"); g_ups_auto = 0;
        io(1, "50"); ck(g_ups.c100 == 50, "front: live sharpness");
        { uint32_t s0 = g_ups.seq, sl; finish(); sl = (s0 + 1) % UPS_SLOTS; uint8_t *sb = g_ups.ctl + UPS_SLOTS_OFF + sl * UPS_SLOT_BYTES; f_done = (volatile uint64_t *)(void *)(sb + 0x98); uint64_t t0 = f_now;
          int r1 = ups_front_vout(7, 1); const uint32_t *t = (const uint32_t *)sb; int lone = f_alone == 1 && g_ups.seq == s0 + 1 && f_now - t0 == 100 && t[0] == (uint32_t)((uintptr_t)gad[1] >> 8) && t[8] == (uint32_t)((uintptr_t)ad[1] >> 8);
          int flip = 0; for (uint32_t i = 0; i < f_alone_n / 4; i++) flip |= f_alone_d[i] >> 16 == 0x6875;
          ck(r1 == 0 && g_ups.missed == 0, "front, VideoOutSubmitFlip: a finished pass is no miss");
          f_done = 0; t0 = f_now; r1 = ups_front_vout(7, 0); ck(r1 == -1 && g_ups.missed == 1 && lone && !flip && !f_insub && f_alone == 2 && f_now - t0 >= 40000 && f_now - t0 <= 40100, "front, VideoOutSubmitFlip: one buffer alone, waited for, given up after 40 ms");
          ck(ups_front_vout(8, 0) == 0 && ups_front_vout(7, 2) == 0 && f_alone == 2, "front, VideoOutSubmitFlip: another handle or index: nothing"); for (uint32_t i = 0; i < UPS_SLOTS; i++) g_ups.busy[i] = 0; }
        { uint32_t m0 = g_ups.missed; int al = f_alone;
          n = 2; ck(ups_front_take(&L, 7, &n, D, S, C, CS, 0) == 1 && g_ups.missed == m0, "miss: a pass that goes out is none");
          for (uint32_t i = 0; i < UPS_SLOTS; i++) g_ups.busy[i] = 0;
          mkgame(40, 0); n = 2; ck(ups_front_take(&L, 7, &n, D, S, C, CS, 1) == -1 && n == 2 && g_ups.missed == m0 + 1, "miss: no flip tail"); mkgame(40, 64);
          n = GV_MAXE - 1; ck(ups_front_take(&L, 7, &n, D, S, C, CS, 0) == -1 && n == GV_MAXE - 1 && g_ups.missed == m0 + 2, "miss: no room in the list");
          f_wait_idx = -1; uint32_t s0 = g_ups.seq; ups_late(1); const uint32_t *t = (const uint32_t *)(g_ups.ctl + UPS_SLOTS_OFF + (g_ups.seq % UPS_SLOTS) * UPS_SLOT_BYTES);
          int flip = 0; for (uint32_t i = 0; i < f_alone_n / 4; i++) flip |= f_alone_d[i] >> 16 == 0x6875;
          ck(f_alone == al + 1 && g_ups.seq == s0 + 1 && f_wait_idx < 0 && !flip && !f_insub && t[0] == (uint32_t)((uintptr_t)gad[1] >> 8) && t[8] == (uint32_t)((uintptr_t)ad[1] >> 8),
             "miss: the late pass goes out alone into the same buffer, without a flip and without waiting for one");
          for (uint32_t i = 0; i < UPS_SLOTS; i++) { g_ups.busy[i] = 1; memset(g_ups.ctl + UPS_SLOTS_OFF + i * UPS_SLOT_BYTES + 0x80, 0, 32); }
          al = f_alone; n = 2; ck(ups_front_take(&L, 7, &n, D, S, C, CS, 1) == -1 && g_ups.missed == m0 + 3, "miss: the slot is still on the GPU"); ups_late(1);
          ck(ups_front_vout(7, 1) == -1 && f_alone == al && g_ups.missed == m0 + 4, "miss, VideoOutSubmitFlip and late pass: the slot is still on the GPU");
          for (uint32_t i = 0; i < UPS_SLOTS; i++) g_ups.busy[i] = 0;
          int lost = 0; for (int i = 0; i < 100; i++) { finish(); n = 2; if (ups_front_take(&L, 7, &n, D, S, C, CS, (uint32_t)i & 1) != 1) { lost++; continue; } if (g_ups.seq % UPS_SLOTS == (uint32_t)f_skip) f_skip = -1;   /* written again: runs */
              if (i == 5) { memset(g_ups.ctl + UPS_SLOTS_OFF + (g_ups.seq % UPS_SLOTS) * UPS_SLOT_BYTES + 0x80, 0, 32); f_skip = g_ups.seq % UPS_SLOTS; ups_refused(n, L.d); } }
          f_skip = -1; ck(!lost, "one submit refused by the driver: every later flip has its pass");
          void *two[2] = { D[0], game }; finish(); n = 2; ups_front_take(&L, 7, &n, D, S, C, CS, 0); uint32_t sl = g_ups.seq % UPS_SLOTS; ups_refused(2, two); ups_refused(0, NULL);
          ck(g_ups.busy[sl] == 1, "a refused list without our pass frees nothing"); finish(); }
        ck(REG(0, 2, a10) && g_ups.fn == 0 && !ups_front_take(&L, 7, &n, D, S, C, CS, 0), "front: the game goes to 1080p: its own buffers, no pass");
        ck(!REG(0, 2, a7) && f_alloc == 1 && g_ups.fn == 2, "front: back at 720p: the same memory"); ck(REG(0, 3, a7) && g_ups.fn == 0, "front: more buffers than allocated: untouched"); return bad; }
    if (mode == 6) {   /* H: sizes VideoOut refuses */
        static uint8_t gb[2][64]; void *const gad[2] = { gb[0], gb[1] }; void *const *ad; const VoAttr *at; UpsList L; uint32_t n; int e = 0;
        ck(ups_rows(1440, 812) == 810 && ups_rows(1440, 816) == 810 && ups_rows(1600, 904) == 900 && ups_rows(1408, 800) == 792, "rows: what a game rounds up is left out");
        ck(ups_rows(1280, 720) == 720 && ups_rows(1440, 810) == 810 && ups_rows(1440, 808) == 808 && ups_rows(1280, 736) == 736 && ups_rows(1366, 768) == 768 && ups_rows(1280, 800) == 800, "rows: 16:9, fewer rows, 16 rows more, other shapes stay");
#define SZ(w_, h_, p_) (VoAttr){ 0x80000000u, 0, 0, (w_), (h_), (p_), 0, 0, 0 }
#define START(A, sh) (memset(&g_ups, 0, sizeof(g_ups)), g_ups.c100 = 80, f_file = 1, strcpy(f_text, "80"), g_safe = 1, f_flex = 0x10000000u, f_free = (sh) ? f_left : 0x40000000u, f_reg = 0, \
        g_ups_pool_va = 0, ad = gad, at = &(A), ups_front_register(7, 0, &ad, 2, &at), g_buf[0] = (uintptr_t)ad[0], g_buf[1] = (uintptr_t)ad[1])
#define TAB(o) ((const uint32_t *)(g_ups.ctl + UPS_SLOTS_OFF + (g_ups.seq % UPS_SLOTS) * UPS_SLOT_BYTES + (o)))
#define SEES(t, a, w, h, p, b, ow, oh, op) ((t)[0] == (uint32_t)((uintptr_t)(a) >> 8) && ((t)[2] & 0x3FFF) == (w) - 1 && ((t)[2] >> 14 & 0x3FFF) == (h) - 1 && ((t)[4] >> 13 & 0x3FFF) == (p) - 1 \
        && (t)[8] == (uint32_t)((uintptr_t)(b) >> 8) && ((t)[10] & 0x3FFF) == (ow) - 1 && ((t)[10] >> 14 & 0x3FFF) == (oh) - 1 && ((t)[12] >> 13 & 0x3FFF) == (op) - 1 \
        && ((const float *)(t))[16] == 1.f / (ow) && ((const float *)(t))[17] == 1.f / (oh) && ((const float *)(t))[18] == (float)(w) && ((const float *)(t))[19] == (float)(h) && ((const float *)(t))[21] == 1.f / (h))
/* in place: the same picture read and written, the memory for the changes, their steps */
#define PLACE(t, a, w, h, p, m) ((t)[0] == (uint32_t)((uintptr_t)(a) >> 8) && !memcmp((t), (t) + 8, 32) && ((t)[2] & 0x3FFF) == (w) - 1 && ((t)[2] >> 14 & 0x3FFF) == (h) - 1 && ((t)[4] >> 13 & 0x3FFF) == (p) - 1 \
        && *(const uint64_t *)((t) + 18) == (uint64_t)(uintptr_t)(m) && ((const float *)(t))[16] == (g_t_dfmt == 9 ? 511.5f : 255.f) && ((const float *)(t))[17] == 1.f / ((const float *)(t))[16] && ((const float *)(t))[20] == 1.f / (w) && ((const float *)(t))[21] == 1.f / (h))
#define CUT(o) (((const float *)TAB(o))[23])            /* not 0: the picture of the display controller (second path of ups4.ll) */
#define K20(o) (TAB(o)[28])                             /* not 0: the 20 texels (third path), numbers at 0xA0 */
        { float a[16], b[16], c[16]; int d = 0; ups_kernel(a, 80); ups_kernel(b, 10); ups_kernel(c, 71); for (int i = 0; i < 16; i++) d |= b[i] != c[i] && __builtin_fabsf(b[i] - c[i]) > 0.02f; ck(!d && __builtin_fabsf(a[0] - 0.4578f) < 1e-4f && __builtin_fabsf(a[15] - 0.415f) < 1e-4f, "numbers: 80 = the fit at .38; below 71 the softness stays at .29");
          ups_kernel(b, 150); ups_kernel(c, 97); ck(!memcmp(b, c, sizeof(b)) && __builtin_fabsf(b[0] - 0.62734f) < 1e-4f, "numbers: above 97 they stay at .55"); }
        VoAttr b812 = SZ(1440, 812, 1536), b810 = SZ(1440, 810, 1536), q900 = SZ(1600, 900, 1664), p720 = SZ(1280, 720, 1280), odd = SZ(1440, 808, 1536);
        f_rule = rule;
        START(b812, 1); int32_t rc = vo_register_raw(7, 0, ad, 2, at);
        ck(g_ups.shared && rc == 1 && f_reg == 1 && f_reg_ad[0] == gad[0] && f_reg_ad[1] == gad[1] && f_reg_attr.width == 1440 && f_reg_attr.height == 810 && f_reg_attr.pitchInPixel == 1536 && !g_ups.small,
           "shared, 1440x812 (the title of the crash): VideoOut gets the game's buffers as 1440x810, no refused call");
        finish(); n = 2; ck(ups_front_take(&L, 7, &n, D, S, C, CS, 1) == 1 && SEES(TAB(0), gad[1], 1440, 810, 1536, ad[1], 1920, 1080, 1920), "shared, 1440x812: our pass reads the same 810 rows, so real and generated frames cover the same rectangle");
        ck(CUT(0) == 0.01f && !K20(0), "shared: our picture is made like the display controller's; 3/4 is exact in binary");
        g_ups.c100 = 79; finish(); n = 2; ck(ups_front_take(&L, 7, &n, D, S, C, CS, 0) == 1 && CUT(0) == 0.f && !K20(0), "shared: another sharpness than 80 is the old filter");
        g_ups.c100 = 80; g_ups.old = 1; finish(); n = 2; ck(ups_front_take(&L, 7, &n, D, S, C, CS, 0) == 1 && CUT(0) == 0.f && !K20(0), "shared: \"old\" is the old filter too");
        ck(g_og2 == 0, "shared: no one group with buffers VideoOut does not know"); g_og2 = -1;
        START(b812, 0); rc = vo_register_raw(7, 0, ad, 2, at); finish(); n = 2;
        ck(!g_ups.shared && rc == 1 && f_reg == 1 && f_reg_attr.width == 1920 && g_og2 == -1 && ups_front_take(&L, 7, &n, D, S, C, CS, 0) == 1 && SEES(TAB(0), gad[0], 1440, 810, 1536, ad[0], 1920, 1080, 1920), "registered, 1440x812: 1080p to VideoOut, the empty rows are not enlarged");
        { float k[16]; ups_kernel(k, 80); ck(CUT(0) == 0.f && K20(0) == 1 && !memcmp(TAB(0xA0), k, sizeof(k)), "registered: real and generated frames both come from ups4: 20 texels, their numbers in the slot");
          g_ups.c100 = 89; finish(); n = 2; ups_front_take(&L, 7, &n, D, S, C, CS, 0); ups_kernel(k, 89); ck(K20(0) == 1 && !memcmp(TAB(0xA0), k, sizeof(k)), "registered: the number in the flag file moves them");
          g_ups.old = 1; finish(); n = 2; ups_front_take(&L, 7, &n, D, S, C, CS, 0); ck(!K20(0) && CUT(0) == 0.f && ((const float *)TAB(0))[22] == 0.89f, "registered: \"old\" is the old filter at that sharpness"); }
        START(q900, 1); rc = vo_register_raw(7, 0, ad, 2, at); ck(rc == 1 && f_reg == 1 && !memcmp(&f_reg_attr, &q900, sizeof(q900)) && !g_ups.small, "shared, 1600x900: as before, the game's own attributes, one call");
        { finish(); n = 2; ups_front_take(&L, 7, &n, D, S, C, CS, 0); uint32_t m = L.s[2] / 4 - 64, disp = 0; const uint32_t *q = L.d[2]; for (uint32_t i = 0; i < m; i += ((q[i] >> 16) & 0x3FFF) + 2) disp += ((q[i] >> 8) & 0xFF) == 0x15; ck(disp == 1 && CUT(0) == -0.01f, "shared, 1600x900: one dispatch; 5/6 falls short of its phases"); }
        for (int k = 0; k < 4; k++) {   /* a size VideoOut does not take at all; k 1: nor another pitch; k 2: rows it was given wrongly; k 3: our picture in the pool */
            VoAttr *A = k == 2 ? &odd : &b810; uint32_t want = k == 1 ? 1280 : 1536; static uint8_t pool[64];
            f_only = 1; f_pitch = k == 1 ? 1280 : 0; START(*A, 1); rc = vo_register_raw(7, 0, ad, 2, at);
            e = !(rc == 1 && f_reg == (k == 1 ? 3 : 2) && f_reg_ad[0] == gad[0] && f_reg_ad[1] == gad[1] && f_reg_attr.width == 1280 && f_reg_attr.height == 720 && f_reg_attr.pitchInPixel == want && g_ups.small == want);
            void *ours = g_ups.fdst[1]; if (k == 3) { g_canvas_mode = 1; g_cv_np = NP_ALL; g_ups_pool_va = (uintptr_t)pool; ours = pool; }
            finish(); n = 2; e |= ups_front_take(&L, 7, &n, D, S, C, CS, 1) != 1; g_canvas_mode = 0; g_cv_np = 0;
            e |= !SEES(TAB(0), gad[1], 1440, A->height, 1536, ours, 1920, 1080, 1920) || !SEES(TAB(UPS_SLOT_T2), ours, 1920, 1080, 1920, gad[1], 1280, 720, want) || CUT(0) != 0.f || CUT(UPS_SLOT_T2) != 0.f || K20(0) || K20(UPS_SLOT_T2);
            const uint32_t *q = L.d[2]; uint32_t m = L.s[2] / 4 - 64, i = 0, disp = 0, order = 1, ud = 0, flush = 0, stamp = 0, tab2 = (uint32_t)(uintptr_t)TAB(UPS_SLOT_T2);
            while (i < m) { uint32_t op = (q[i] >> 8) & 0xFF, len = ((q[i] >> 16) & 0x3FFF) + 2;
                if (op == 0x76 && q[i + 1] == 0x240) { ud++; if (ud == 2 && (q[i + 2] != tab2 || !flush)) order = 0; }
                if (op == 0x46 && q[i + 1] == 0x407 && disp) flush++;
                if (op == 0x15) { disp++; if (disp == 1 && (q[i + 1] != 240 || q[i + 2] != 135)) order = 0; if (disp == 2 && (q[i + 1] != 160 || q[i + 2] != 90 || ud != 2)) order = 0; }
                if (op == 0x47 && q[i + 2] == (uint32_t)(uintptr_t)TAB(0x88)) { stamp = 1; if (disp != 2 || flush != 2) order = 0; }
                i += len; }
            e |= i != m || m > UPS_HEAD_DW || disp != 2 || !order || !stamp || memcmp(q + m, game + 40, 256) != 0;
            ck(!e, k == 0 ? "shared, a size VideoOut refuses: 1280x720 in the game's buffers at its pitch, every pass ends with our picture made smaller into it" : k == 1 ? "the same at a pitch of 1280 when VideoOut wants that"
               : k == 2 ? "the same for 1440x808" : "the same with our picture in the netpool"); if (k == 0) printf("     both passes: %u dwords\n", m); }
        f_only = f_pitch = 0; f_rule = none;
        START(b810, 1); ck(vo_register_raw(7, 0, ad, 2, at) == (int32_t)0x80290005 && f_reg == 3 && !g_ups.small, "shared, everything refused: the first answer");
        START(p720, 1); ck(vo_register_raw(7, 0, ad, 2, at) == (int32_t)0x80290005 && f_reg == 1, "shared, 1280x720 refused: nothing smaller to try");
        f_rule = full; START(b810, 1); ck(vo_register_raw(7, 0, ad, 2, at) == (int32_t)0x80290010 && f_reg == 1, "shared, another error than the size: passed on");
        f_rule = rule; memset(&g_ups, 0, sizeof(g_ups)); g_ups_auto = 0; f_reg = 0;
        ck(vo_register_raw(7, 0, gad, 2, &b812) == (int32_t)0x80290005 && f_reg == 1, "off: one call, VideoOut's answer");
        g_ups_auto = 1; f_reg = 0; ck(vo_register_raw(7, 0, gad, 2, &b812) == 1 && f_reg == 2 && f_reg_ad[1] == gad[1] && f_reg_attr.height == 810 && f_reg_attr.pitchInPixel == 1536, "render mode without room for our buffers: the game's set without the 2 rows");
        f_reg = 0; ck(vo_register_raw(7, 0, gad, 2, &q900) == 1 && f_reg == 1 && vo_register_raw(7, 0, gad, 2, &odd) < 0 && f_reg == 2, "and no second call where there is nothing to leave out");
        /* half the size: no size VideoOut takes fits into the game's buffers */
        VoAttr h540 = SZ(960, 540, 1024), h544 = SZ(960, 544, 1024); const size_t need = 2 * (size_t)UPS_SMALL_BYTES + UPS_KEEP_SMALL;
        f_rule = rule; START(h540, 0); ck(!g_ups.shared && g_ups.half == 1 && vo_register_raw(7, 0, ad, 2, at) == 1 && f_reg == 1 && f_reg_attr.width == 1920, "960x540, registered as ours: VideoOut never sees it");
        for (int k = 0; k < 3; k++) {
            f_left = k == 2 ? 0x1800000 : need; START(*(k == 1 ? &h544 : &h540), 1); const int half = g_ups.half; int al = f_alloc; rc = vo_register_raw(7, 0, ad, 2, at);
            uint8_t *own = g_ups.flow[0]; e = !(half == 1 && g_ups.shared && rc == 1 && f_reg == 2 && f_alloc == al + 1 && f_free == f_left - 2 * (size_t)UPS_SMALL_BYTES && f_reg_ad[0] == own && f_reg_ad[1] == own + UPS_SMALL_BYTES
                && own != gad[0] && !((uintptr_t)own & 0xFFFF) && f_reg_attr.width == 1280 && f_reg_attr.height == 720 && f_reg_attr.pitchInPixel == 1280 && f_reg_attr.format == h540.format);
            finish(); n = 2; e |= ups_front_take(&L, 7, &n, D, S, C, CS, 1) != 1 || !SEES(TAB(0), gad[1], 960, 540, 1024, g_ups.fdst[1], 1920, 1080, 1920) || !SEES(TAB(UPS_SLOT_T2), g_ups.fdst[1], 1920, 1080, 1920, own + UPS_SMALL_BYTES, 1280, 720, 1280);
            ck(!e, k == 0 ? "shared, 960x540: buffers of ours of 1280x720 go to VideoOut, every pass ends in the one of its index" : k == 1 ? "the same for 960x544, 540 rows of it" : "the same with 24 MB left, as in a title measured");
            /* the game registers again: the same buffers; then a size that fits into its own */
            ad = gad; at = &h540; al = f_alloc; ups_front_register(7, 0, &ad, 2, &at); g_buf[0] = (uintptr_t)ad[0]; ck(vo_register_raw(7, 0, ad, 2, at) == 1 && f_alloc == al && f_reg_ad[0] == own && g_ups.half == 1, "a second registration takes no more memory");
            f_only = 1; ad = gad; at = &b810; ups_front_register(7, 0, &ad, 2, &at); vo_register_raw(7, 0, ad, 2, at); finish(); n = 2; ups_front_take(&L, 7, &n, D, S, C, CS, 1); f_only = 0;
            ck(f_reg_ad[1] == gad[1] && f_reg_attr.pitchInPixel == 1536 && SEES(TAB(UPS_SLOT_T2), g_ups.fdst[1], 1920, 1080, 1920, gad[1], 1280, 720, 1536), "and a refused larger set is shown in the game's buffers again");
        }
        f_left = need - 1; START(h540, 1); { int al = f_alloc; ck(!g_ups.half && vo_register_raw(7, 0, ad, 2, at) == (int32_t)0x80290005 && f_reg == 1 && f_alloc == al, "shared, 960x540, one byte short: nothing taken, VideoOut's answer"); }
        START(p720, 1); ck(!g_ups.half, "1280x720 with that memory: half is not possible"); f_left = need; START(p720, 1); ck(g_ups.half == 1 && vo_register_raw(7, 0, ad, 2, at) == 1 && f_reg == 1 && !g_ups.flow[0], "with a byte more it is, and nothing is taken for it"); f_left = 0;
        f_rule = NULL; return bad; }
    if (mode == 8) {   /* J: UNSCALE, a game of 1920x1080 that enlarges its scene itself */
        static uint8_t gb[2][64]; void *const gad[2] = { gb[0], gb[1] }; void *const *ad; const VoAttr *at; UpsList L; uint32_t n; float k[6];
        VoAttr full = SZ(1920, 1080, 1920), low = SZ(1280, 720, 1280);
#define REGU(A) (ad = gad, at = &(A), ups_front_register(7, 0, &ad, 2, &at), ad == gad && at == &(A) && g_ups.fn == 0)
#define TAKEU(i) (finish(), n = 2, ups_front_take(&L, 7, &n, D, S, C, CS, (i)))
#define PATH() (TAB(0)[28])
#define COUNTED(e_, l_) do { finish(); ((uint32_t *)TAB(0xE0))[0] = (e_); ((uint32_t *)TAB(0xE0))[1] = (l_); } while (0)
        g_attr.width = 1920; g_attr.height = 1080; f_free = 0x40000000u; f_flex = 0x10000000u; g_safe = 1; f_file = 0;
        ck(REGU(full) && !f_alloc && !g_stage && g_ups.state == 0, "unscale, no flag file: the game's own buffers, no memory, no line");
        f_uns = "1"; f_free = 0x4000000u + 2 * 0x800000u - 1; ck(REGU(full) && !f_alloc && g_ups.state == 0 && !g_ups.shared, "unscale, DirectMemory short: untouched, never FlexibleMemory, no refusal the render mode would read");
        f_free = 0x40000000u; g_is_neo = 1; ck(REGU(full) && !f_alloc && g_ups.state == 0, "unscale, a Pro: untouched"); g_is_neo = 0;
        ck(!REGU(full) && f_alloc == 1 && g_ups.fn == 2 && g_ups.undo && !g_ups.shared && at->width == 1920 && at->height == 1080 && at->pitchInPixel == 1920 && ad[0] == g_ups.fdst[0], "unscale: two 1080p buffers of ours are registered instead");
        g_buf[0] = (uintptr_t)ad[0]; g_buf[1] = (uintptr_t)ad[1]; void *o1 = ad[1]; f_scene = 0;
        /* was: nothing until the scan has said 1280x720. Without frame generation, or with the game vectors off, no scan ever does, and
           the filter never ran in a whole session (console 23.12); the shader refuses what is not the scaler's pixel by pixel anyway */
        ck(TAKEU(1) == 1 && PATH() == 2, "nobody has scanned the scene: the scaler undone, the shader's own check says what is not its picture");
        f_scene = 1920u << 16 | 1080u;
        ck(TAKEU(1) == 1 && PATH() == 4 && SEES(TAB(0), gad[1], 1920, 1080, 1920, o1, 1920, 1080, 1920), "another scene than 1280x720: the frame as it is, the game's buffer 1 into ours");
        { uint32_t m = L.s[2] / 4 - 64, disp = 0; const uint32_t *q = L.d[2]; for (uint32_t i = 0; i < m; i += ((q[i] >> 16) & 0x3FFF) + 2) disp += ((q[i] >> 8) & 0xFF) == 0x15; ck(disp == 1, "one dispatch"); }
        f_scene = 1600u << 16 | 900u; ck(TAKEU(0) == 1 && PATH() == 4, "a scene of 1600x900: the frame as it is");
        f_scene = 1280u << 16 | 720u; uns_numbers(k, 89); ck(TAKEU(0) == 1 && PATH() == 2 && CUT(0) == 0.f && !memcmp(TAB(0xA0), k, sizeof(k)), "a scene of 1280x720: the scaler undone, the numbers of .47 in the slot");
        g_ups.old = 1; ck(TAKEU(1) == 1 && PATH() == 2, "the word \"old\" of the other flag changes nothing here"); g_ups.old = 0;
        f_uns = "0"; io(0, ""); ck(TAKEU(0) == 1 && PATH() == 4, "in play: 0 = the frame as it is");
        f_uns = "80\n"; io(0, ""); uns_numbers(k, 80); ck(TAKEU(1) == 1 && PATH() == 2 && !memcmp(TAB(0xA0), k, sizeof(k)), "in play: 80 = on with .38");
        { uint32_t e0 = g_ups.undo_edges, l0 = g_ups.undo_left; for (int i = 0; i < 16; i++) { TAKEU(i & 1); COUNTED(700, 20); } int z = 1;
          for (int i = 0; i < 16; i++) { TAKEU(i & 1); z &= TAB(0xE0)[0] == 0 && TAB(0xE0)[1] == 0; } ck(g_ups.undo_edges - e0 == 16 * 700 && g_ups.undo_left - l0 == 16 * 20 && z, "the counters of every pass are added once and start at 0"); }
        io(0, ""); ck(!g_ups.undo_rest && TAKEU(0) == 1 && PATH() == 2, "3 % left as they are: at work");
        for (int i = 0; i < 16; i++) { TAKEU(i & 1); COUNTED(700, 600); } for (int i = 0; i < 16; i++) TAKEU(i & 1);
        io(0, ""); ck(g_ups.undo_rest == 5 && TAKEU(0) == 1 && PATH() == 4, "most left as they are (a menu, a scene at full size): resting, the frame as it is");
        int looks = 0; while (g_ups.undo_rest && looks < 20) { io(0, ""); looks++; } ck(looks == 5 && TAKEU(1) == 1 && PATH() == 2, "10 s later another try");
        f_uns = NULL; io(0, ""); ck(TAKEU(0) == 1 && PATH() == 4, "in play: the file taken away: the frame as it is, our buffers stay");
        ck(REGU(low), "the game goes to 1280x720: its own buffers, this memory is not for that");
        f_uns = "1"; ck(!REGU(full) && f_alloc == 1 && g_ups.fn == 2, "back at 1080p: the same memory");
        return bad; }
    if (mode == 9) {   /* K: "pre", the game's picture sharpened before the display controller takes it */
        static uint8_t gb[2][64], pool[64]; void *const gad[2] = { gb[0], gb[1] }; void *const *ad; const VoAttr *at; UpsList L; uint32_t n;
        VoAttr p720 = SZ(1280, 720, 1280), q900 = SZ(1600, 900, 1664);
#define RUNS(g_) ({ const uint32_t *q_ = L.d[2]; uint32_t m_ = L.s[2] / 4 - 64, i_ = 0, k_ = 0, ud_ = 0; for (; i_ < m_; i_ += ((q_[i_] >> 16) & 0x3FFF) + 2) { uint32_t op_ = (q_[i_] >> 8) & 0xFF; \
            if (op_ == 0x76 && q_[i_ + 1] == 0x240) ud_ = q_[i_ + 2] - (uint32_t)(uintptr_t)TAB(0); if (op_ == 0x15 && k_ < 4) { g_[k_][0] = ud_; g_[k_][1] = q_[i_ + 1]; g_[k_][2] = q_[i_ + 2]; k_++; } } i_ == m_ && m_ <= UPS_HEAD_DW ? k_ : 99u; })
#define ONE(g_) (RUNS(g_) == 1 && g_[0][0] == 0 && CUT(0) == -0.01f)
        uint32_t g[4][3]; f_uns = NULL; g_is_neo = 0; f_rule = none; f_own_read = 0;
        START(p720, 1); ck(g_ups.shared && f_nown == 2 && f_own[0] == gad[0] && f_own[1] == gad[1], "shared: the scanner is told the game's own buffers");
        f_rule = NULL; vo_register_raw(7, 0, ad, 2, at); g_ups_pool_va = (uintptr_t)pool; g_canvas_mode = 1; g_cv_np = NP_ALL;
        ck(TAKEU(1) == 1 && ONE(g), "without the word: one pass, as the display controller");
        io(1, "80 pre"); ck(TAKEU(1) == 1 && g_ups.pooled && RUNS(g) == 3, "\"80 pre\", our picture in the netpool: three passes");
        ck(g[0][0] == UPS_SLOT_T2 && g[0][1] == 160 && g[0][2] == 90 && TAB(UPS_SLOT_T2)[28] == 11 && PLACE(TAB(UPS_SLOT_T2), gad[1], 1280, 720, 1280, pool), "  the game's picture is read, its changes go into the memory of ours");
        ck(g[1][0] == UPS_SLOT_T3 && g[1][1] == 160 && g[1][2] == 90 && TAB(UPS_SLOT_T3)[28] == 12 && PLACE(TAB(UPS_SLOT_T3), gad[1], 1280, 720, 1280, pool), "  and are added to it where it lies");
        ck(g[2][0] == 0 && g[2][1] == 240 && g[2][2] == 135 && CUT(0) == -0.01f && !TAB(0)[28] && SEES(TAB(0), gad[1], 1280, 720, 1280, pool, 1920, 1080, 1920), "  ours from there, as the display controller");
        finish(); uint32_t s0 = g_ups.seq; ups_late(0); ck(g_ups.seq == s0 + 1 && !TAB(UPS_SLOT_T2)[28] | (TAB(UPS_SLOT_T2)[0] != (uint32_t)((uintptr_t)gad[0] >> 8)) && f_alone_n / 4 < 120, "a pass behind the flip leaves the buffer on the screen alone");
        f_own_read = 1; io(1, "80 pre"); ck(TAKEU(0) == 1 && ONE(g), "the title reads its last picture again: not sharpened"); f_own_read = 0;
        io(1, "79 pre"); ck(TAKEU(0) == 1 && RUNS(g) == 1 && CUT(0) == 0.f, "another sharpness: the old filter alone");
        io(1, "80 old pre"); ck(TAKEU(0) == 1 && RUNS(g) == 1 && CUT(0) == 0.f, "with \"old\": the old filter alone");
        io(1, "80 pre"); g_canvas_mode = 0; ck(TAKEU(0) == 1 && !g_ups.pooled && ONE(g), "our picture in FlexibleMemory: not sharpened"); g_canvas_mode = 1;
        ck(TAKEU(0) == 1 && RUNS(g) == 3, "back in the netpool: sharpened again"); io(1, "80"); ck(TAKEU(0) == 1 && ONE(g), "in play: the word taken away");
        START(q900, 1); io(1, "80 pre"); vo_register_raw(7, 0, ad, 2, at); g_ups_pool_va = (uintptr_t)pool; ck(TAKEU(0) == 1 && g_ups.pooled && ONE(g), "a game of 1600x900: not sharpened, the weights are for 1280x720");
        f_nown = 0; START(p720, 0); io(1, "80 pre"); ck(!g_ups.shared && !f_nown && TAKEU(0) == 1 && RUNS(g) == 1 && K20(0) == 1, "buffers of our own on the screen: the word changes nothing");
        return bad; }
    if (mode == 10) {   /* L: the menu row "Upscaler" */
        static uint8_t gb[2][64]; void *const gad[2] = { gb[0], gb[1] }; void *const *ad; const VoAttr *at; UpsList L; uint32_t n; float k[6];
        VoAttr full = SZ(1920, 1080, 1920), p720 = SZ(1280, 720, 1280); uint32_t gg[4][3];
#define ROWS(us_, st_, w_) ({ OptState o_; memset(&o_, 0, sizeof(o_)); o_.upscaler = g_cfg.upscaler; o_.us = ups_row(f_want, f_boot, f_rm); OptStat t_ = opt_row_stat(&o_, OPT_ROW_UPSCALER); o_.us == (us_) && t_.st == (st_) && !strcmp(t_.why, (w_)); })
#define WORKS "it works: more detail in the picture"
#define SOFT "the picture without extra detail"   /* was "": the row says what it does in every state (23.12) */
        int f_want = 0, f_boot = 0, f_rm = OPT_RM_OPEN;
#define LOOK(e_, l_) do { for (int i_ = 0; i_ < 16; i_++) { TAKEU(i_ & 1); COUNTED(700, (l_)); } for (int i_ = 0; i_ < 16; i_++) TAKEU(i_ & 1); io(0, ""); } while (0)
        f_uns = NULL; f_file = 0; g_is_neo = 0; f_rule = NULL; g_safe = 1; f_free = 0x40000000u; f_flex = 0x10000000u;
        for (int s = 0; s <= OPT_US_FILE; s++) for (int u = 0; u < 2; u++) { OptState o; memset(&o, 0, sizeof(o)); o.us = s; o.upscaler = u; char d[80]; OptStat t = opt_row_stat(&o, OPT_ROW_UPSCALER); int shown = opt_row_detail(d, sizeof(d), OPT_ROW_UPSCALER, t), v[OPT_ROW_N] = { 1, 2 };
            if (!shown || strlen(d) > 38 || opt_wants_restart(t) != (u && s == OPT_US_RESTART) || opt_menu_add_upscaler(v, 2, s) != 3 || v[1] != OPT_ROW_UPSCALER || v[2] != 2) bad++; }
        /* was: hidden while nothing is enlarged. The players looked for the row and did not find it, so it is there in every state */
        ck(!bad, "it is there in every state with words that fit the line, in front of the last row; a new start is asked for only where that helps");
        /* the game's set is not ours: every state of "Render scale" gives a reason */
#define RM(w_, b_, r_) (f_want = (w_), f_boot = (b_), f_rm = (r_))
        ck(ROWS(OPT_US_SCALE, OPT_READY, "choose a Render scale first"), "Render scale off");
        RM(2, 0, OPT_RM_OPEN); ck(ROWS(OPT_US_RESTART, OPT_READY, "restart the game to use it"), "Render scale chosen after the start: a new start is offered here, too");
        g_cfg.upscaler = 0; ck(ROWS(OPT_US_RESTART, OPT_OFF, SOFT), "  ... not for Soft"); g_cfg.upscaler = 1;
        RM(2, 2, OPT_RM_TRY); ck(ROWS(OPT_US_WAIT, OPT_READY, "waits for the Render scale test"), "it is on trial"); RM(2, 0, OPT_RM_SOON); ck(ROWS(OPT_US_WAIT, OPT_READY, "waits for the Render scale test"), "it takes hold in the running game in a moment");
        RM(2, 2, OPT_RM_NONE); ck(ROWS(OPT_US_NOSCALE, OPT_INERT, "no Render scale in this game"), "it does not work here"); RM(0, 0, OPT_RM_HIDDEN); ck(ROWS(OPT_US_NOSCALE, OPT_INERT, "no Render scale in this game"), "known from an earlier start");
        RM(3, 3, OPT_RM_FILE); ck(ROWS(OPT_US_FILE, OPT_INERT, "set by a test file, not by this row"), "a test file has the scale");
        { VoAttr k4 = SZ(3840, 2160, 3840); RM(2, 2, OPT_RM_ON); g_is_neo = 1; ck(REGU(k4) && ROWS(OPT_US_PRO, OPT_INERT, "does nothing on a PS4 Pro"), "a PS4 Pro that puts out 4K"); g_is_neo = 0;
          VoAttr pq = SZ(1920, 1080, 1920); pq.format = 0x88740000u; ck(REGU(pq) && ROWS(OPT_US_NONE, OPT_INERT, "not possible in this game"), "a set of a kind it cannot take");
          RM(0, 0, OPT_RM_OPEN); ck(REGU(full) && !f_alloc && ROWS(OPT_US_SCALE, OPT_READY, "choose a Render scale first"), "a new set: judged anew"); }
        RM(0, 0, OPT_RM_OPEN);
        ck(REGU(full) && !f_alloc, "a game of 1080p with the render mode off: untouched");
        g_uns_auto = 1; ck(!REGU(full) && f_alloc == 1 && g_ups.undo && ROWS(OPT_US_CHECK, OPT_READY, "checking the picture of the game"), "the render mode makes the scene smaller: our buffers, no flag file needed");
        g_buf[0] = (uintptr_t)ad[0]; g_buf[1] = (uintptr_t)ad[1]; f_scene = 1280u << 16 | 720u; uns_numbers(k, 89);
        ck(TAKEU(0) == 1 && PATH() == 2 && !memcmp(TAB(0xA0), k, sizeof(k)), "Sharp: the scaler undone");
        g_cfg.upscaler = 0; ck(TAKEU(1) == 1 && PATH() == 4 && ROWS(OPT_US_CHECK, OPT_OFF, SOFT), "Soft: the frame as it is, from the next frame on"); g_cfg.upscaler = 1; ck(TAKEU(1) == 1 && PATH() == 2, "Sharp again");
        io(0, ""); LOOK(700, 20); ck(g_uns_verdict == 1 && ROWS(OPT_US_ON, OPT_ACTIVE, WORKS), "the picture is the scaler's: it works");
        LOOK(700, 650); ck(TAKEU(0) == 1 && PATH() == 4 && g_uns_verdict == 1 && ROWS(OPT_US_REST, OPT_READY, "nothing to do for this picture"), "a menu: at rest, and no verdict against the game");
        f_uns = "0"; io(0, ""); ck(TAKEU(0) == 1 && PATH() == 4 && ROWS(OPT_US_FILE, OPT_INERT, "set by a test file, not by this row"), "the flag file wins over Sharp"); f_uns = "80"; g_cfg.upscaler = 0; io(0, ""); ck(TAKEU(0) == 1 && PATH() == 2, "and over Soft");
        f_uns = NULL; g_cfg.upscaler = 1; io(0, ""); ck(TAKEU(0) == 1 && PATH() == 2, "without it the row again");
        g_uns_verdict = 0; int looks = 0; while (!g_uns_verdict && looks < 40) { LOOK(700, 650); while (g_ups.undo_rest) io(0, ""); looks++; }
        f_mode = 3;   /* was "not possible in this game": SHARPEN does what can be done there */
        ck(looks == 10 && g_uns_verdict == 2 && TAKEU(0) == 1 && PATH() == 5 && ((const float *)TAB(0))[22] == 2.f && RUNS(gg) == 1 && ROWS(OPT_US_ON, OPT_ACTIVE, WORKS), "never the known scaler in ten looks: sharpened instead on its way into our buffer");
        g_cfg.upscaler = 0; ck(TAKEU(0) == 1 && PATH() == 4, "  ... Soft: as it is"); g_cfg.upscaler = 1;
        f_shp = "0"; io(0, ""); ck(TAKEU(0) == 1 && PATH() == 4 && ROWS(OPT_US_FILE, OPT_INERT, "set by a test file, not by this row"), "  ... the flag file has switched it off: the row says so"); f_shp = NULL; io(0, "");
        f_mode = 0; ck(TAKEU(0) == 1 && PATH() == 4 && ROWS(OPT_US_SCALE, OPT_READY, "choose a Render scale first"), "  ... the game draws its own size again: the row does not say that it works");
        g_uns_verdict = 0; f_scene = 1600u << 16 | 900u; int i = 0; for (; !g_uns_verdict && i < 200; i++) io(0, ""); ck(i == 60 && g_uns_verdict == 2, "two minutes of a scene of another size: the same");
        g_uns_auto = 0; g_uns_verdict = 0; f_rule = none;
        START(p720, 0); g_ups_auto = 1; io(0, "");
        ck(TAKEU(0) == 1 && K20(0) == 1 && ROWS(OPT_US_ON, OPT_ACTIVE, WORKS), "buffers of our own, Sharp: 20 texels");
        g_cfg.upscaler = 0; ck(TAKEU(1) == 1 && !K20(0) && CUT(0) == 0.f && ((const float *)TAB(0))[22] == 0.8f && ROWS(OPT_US_ON, OPT_OFF, SOFT), "Soft: the filter before, from the next frame on");
        io(1, "80"); ck(TAKEU(0) == 1 && K20(0) == 1 && ROWS(OPT_US_FILE, OPT_INERT, "set by a test file, not by this row"), "the flag file wins"); g_cfg.upscaler = 1; io(1, "80 old"); ck(TAKEU(0) == 1 && !K20(0), "both ways");
        f_file = 0; START(p720, 1); f_file = 0; io(0, ""); g_ups_pool_va = (uintptr_t)gb; g_canvas_mode = 1; g_cv_np = NP_ALL; f_rule = NULL; vo_register_raw(7, 0, ad, 2, at);
        uint32_t g[4][3]; f_own_read = 0;
        ck(ROWS(OPT_US_CHECK, OPT_READY, "checking the picture of the game"), "shared, before the canvas has the pool");
        ck(TAKEU(1) == 1 && RUNS(g) == 3 && ROWS(OPT_US_ON, OPT_ACTIVE, WORKS), "shared, Sharp: the game's picture sharpened first, no flag file needed");
        g_cfg.upscaler = 0; ck(TAKEU(0) == 1 && ONE(g) && ROWS(OPT_US_ON, OPT_OFF, SOFT), "shared, Soft: as the display controller, from the next frame on"); g_cfg.upscaler = 1;
        ck(TAKEU(1) == 1 && RUNS(g) == 3 && ((const float *)TAB(UPS_SLOT_T2))[22] == 254.f / 255 && ((const float *)TAB(UPS_SLOT_T3))[29] == 254.f / 255, "  what it changes carries the mark, so a frame shown again is not sharpened again");
        f_own_read = 1; ck(TAKEU(1) == 1 && ONE(g) && ROWS(OPT_US_NONE, OPT_INERT, "not possible in this game"), "a title that reads its last picture again: not sharpened, and the row says so"); f_own_read = 0;
        g_canvas_mode = 0; ck(TAKEU(1) == 1 && ONE(g), "no pool: as the display controller"); f_own_read = 0; g_cfg.upscaler = 0; g_cfg.framegen = 0;
        /* was: "needs frame generation switched on". The changes fit anywhere, so the game's picture is sharpened without it, too */
        { uint32_t s0 = g_ups.seq; f_cold = 0; ck(!TAKEU(1) && n == 2 && g_ups.seq == s0 && !ups_front_vout(7, 0) && g_ups.seq == s0 && !f_cold && ROWS(OPT_US_ON, OPT_OFF, SOFT), "  ... frame generation off, Soft: nobody reads our picture, no pass"); g_cfg.upscaler = 1; ck(TAKEU(0) == 1 && !g_ups.pooled && RUNS(g) == 2 && g[0][0] == UPS_SLOT_T2 && g[1][0] == UPS_SLOT_T3 && ROWS(OPT_US_ON, OPT_ACTIVE, WORKS), "  ... Sharp: the game's own picture is sharpened, without the third pass, wherever our memory is"); g_canvas_mode = 1;
          g_prev_idx = g_prev2_idx = 1; f_cold = 0; g_cfg.framegen = 1; ck(TAKEU(1) == 1 && RUNS(g) == 3 && f_cold == 1 && g_prev_idx == 0xFFFFFFFFu && g_prev2_idx == 0xFFFFFFFFu && TAKEU(0) == 1 && f_cold == 1, "  ... switched on again: the next frame has no partner, once"); g_canvas_mode = 0; TAKEU(1); }
        g_flips = 5000; ck(ROWS(OPT_US_NONE, OPT_INERT, "not possible in this game"), "  ... it is on, and the canvas has not taken the pool for good"); g_canvas_mode = 1; g_cv_lite = 1; ck(ROWS(OPT_US_NONE, OPT_INERT, "not possible in this game"), "  ... the same for the small canvas"); g_cv_lite = 0; ck(ROWS(OPT_US_CHECK, OPT_READY, "checking the picture of the game"), "  ... with the whole canvas the next frame has it");
        g_ups_pool_va = 0; g_canvas_mode = 0; ck(ROWS(OPT_US_NONE, OPT_INERT, "not possible in this game"), "  ... it is on, but the pool had no room"); g_flips = 0; g_vo_submit_flips = 5000; ck(ROWS(OPT_US_NONE, OPT_INERT, "not possible in this game"), "  ... also in a game that flips with sceVideoOutSubmitFlip"); g_vo_submit_flips = 0; g_canvas_mode = 1;
        io(1, "80"); ck(TAKEU(0) == 1 && ONE(g) && ROWS(OPT_US_FILE, OPT_INERT, "set by a test file, not by this row"), "the flag file without \"pre\" wins over Sharp");
        VoAttr s900 = SZ(1600, 900, 1664); f_rule = none; START(s900, 1); f_file = 0; f_rule = NULL; vo_register_raw(7, 0, ad, 2, at); io(0, ""); g_ups_pool_va = (uintptr_t)gb;
        ck(TAKEU(0) == 1 && ONE(g) && ROWS(OPT_US_SIZE, OPT_INERT, "only if the game draws 1280x720"), "shared, 1600x900: as the display controller, and the row says why"); g_ups_auto = 0;
        return bad; }
    if (mode == 11) {   /* M: SHARPEN, a game that enlarges its picture itself in a way nobody can undo */
        static uint8_t gb[3][64], pool[64]; void *const gad[3] = { gb[0], gb[1], gb[2] }; void *const *ad; const VoAttr *at; UpsList L; uint32_t n, g[4][3];
        VoAttr full = SZ(1920, 1080, 1920), wide = SZ(1920, 1080, 2048), ten = SZ(1920, 1080, 1920), p720 = SZ(1280, 720, 1280); ten.format = 0x88000000u;
        int f_want = 2, f_boot = 2, f_rm = OPT_RM_ON; f_uns = NULL; f_shp = NULL; f_file = 0; g_is_neo = 0; g_safe = 1; f_flex = 0x10000000u; f_free = 0x40000000u; g_ups_pool_va = 0; g_ups_pool_want = 0; f_step = 0x10000;
#define REGS(A) (ad = gad, at = &(A), ups_front_register(7, 0, &ad, 3, &at), ad == gad && at == &(A) && g_ups.fn == 0)
#define TAKES(i) (finish2(), g_flips++, n = 2, shp_take(&L, 7, &n, D, S, C, CS, (i)))
#define finish2() ((void)(g_ups.ctl ? (finish(), 0) : 0))
#define MARK(o) (((const float *)TAB(o))[29])
        ck(REGS(full) && !f_alloc && !TAKES(0) && n == 2 && !f_alloc && !g_ups.ctl && !g_shp.own && ROWS(OPT_US_WAIT, OPT_READY, "waits for the Render scale test"), "the game draws its own size: nothing is taken, no pass, the scanner is not told");
        RM(0, 0, OPT_RM_OPEN); ck(ROWS(OPT_US_SCALE, OPT_READY, "choose a Render scale first"), "  ... the row"); RM(2, 2, OPT_RM_ON);
        f_mode = 2; g_flips = 200; ck(!TAKES(1) && !f_alloc && ROWS(OPT_US_CHECK, OPT_READY, "checking the picture of the game"), "a mode is chosen in the running game: the generator takes its memory first");
        g_flips = SHP_FLIPS; size_t f0 = f_free; ck(TAKES(1) == 1 && f_alloc == 1 && f0 - f_free == SHP_BYTES && SHP_BYTES >= 240 * 135 * 65 && f_al == 0x10000 && ROWS(OPT_US_ON, OPT_ACTIVE, WORKS), "then 2 MB, and it works without a new start");
        ck(n == 3 && L.d[1] == game && L.s[1] == 160 && RUNS(g) == 2 && g[0][0] == 0 && g[0][1] == 240 && g[0][2] == 135 && g[1][0] == UPS_SLOT_T2 && g[1][1] == 240 && g[1][2] == 135, "two passes between the game's rendering and its flip tail, the tail stays the last");
        ck(TAB(0)[28] == 13 && TAB(UPS_SLOT_T2)[28] == 12 && PLACE(TAB(0), gad[1], 1920, 1080, 1920, g_shp.va) && PLACE(TAB(UPS_SLOT_T2), gad[1], 1920, 1080, 1920, g_shp.va), "  the changes of the buffer the game flips into ours, and added to it");
        { const uint32_t *q = L.d[2]; uint32_t k = L.s[2] / 4 - 64, at = 0, disp = 0; for (uint32_t i = 0; i < k; i += ((q[i] >> 16) & 0x3FFF) + 2) { uint32_t op = (q[i] >> 8) & 0xFF; disp += op == 0x15; if (op == 0x47 && q[i + 2] == (uint32_t)(uintptr_t)TAB(UPS_SLOT_MID)) at = disp; } ck(at == 1, "  a stamp between the two: the log says what each costs"); }
        ck(((const float *)TAB(0))[22] == 254.f / 255 && MARK(UPS_SLOT_T2) == 254.f / 255 && CUT(0) == 0.f, "  what it writes carries the mark the next pass looks for");
        { uint32_t a[32], b[32]; int d = 0; for (int m = 1; m <= 4; m++) { f_mode = m; TAKES(0); shp_weights(a, m, 100); d |= memcmp(TAB(0x74), a + 29, 12) != 0; shp_weights(b, m, 50); for (int i = 29; i < 32; i++) d |= ((float *)b)[i] != ((float *)a)[i] * .5f;
              const float *w = (const float *)a + 29; float mid = 1 - 4 * (w[0] + w[1] + w[2]); static float last = 1; d |= !(mid > last && mid < 1.7f); last = mid; } ck(!d, "stronger for a smaller scene; the weights of each mode in the table, the flag's percent scales them"); f_mode = 2; }
        f_shp = "0"; io(0, ""); ck(!TAKES(0) && ROWS(OPT_US_FILE, OPT_INERT, "set by a test file, not by this row"), "the flag file: 0 = off"); f_shp = "150\n"; io(0, ""); { uint32_t a[32]; shp_weights(a, 2, 150); ck(TAKES(0) == 1 && !memcmp(TAB(0x74), a + 29, 12), "  ... 150 percent"); } f_shp = NULL; io(0, "");
        g_cfg.upscaler = 0; ck(!TAKES(0) && n == 2 && ROWS(OPT_US_ON, OPT_OFF, SOFT), "Soft: no pass at all, from the next frame on"); g_cfg.upscaler = 1; ck(TAKES(0) == 1, "Sharp again");
        f_own_read = 1; ck(!TAKES(0) && f_nown == 16 && f_own[1] == gad[1] && ROWS(OPT_US_NONE, OPT_INERT, "not possible in this game"), "a title that reads its last picture again: left alone, and the row says so"); f_own_read = 0;
        ck(!shp_take(&L, 8, &n, D, S, C, CS, 0) && !TAKES(3) && !TAKES(77), "another VideoOut handle, an index that is not the game's: untouched");
        mkgame(40, 0); ck(!TAKES(0) && n == 2, "no flip tail: the frame goes out as the game made it"); mkgame(40, 64);
        f_skip = (g_ups.seq + 1) % UPS_SLOTS; int went = 0, not = 0; for (int i = 0; i < 40; i++) TAKES(i % 3) ? went++ : not++; ck(went == 16 && not == 24, "a pass the GPU never finishes: its slot is not written again, the frames go out as they are"); f_skip = -1; ck(TAKES(0) == 1, "  ... until it does");
        /* the 2 MB go back */
        TAKES(0); f_skip = g_ups.seq % UPS_SLOTS; uint64_t t0 = f_now; uint8_t *va = g_shp.va; ck(!shp_give_back(0, 0x128000000l, 0x1000000u) && f_now - t0 < 110000u && g_shp.va == va && f_alloc == 1, "the game is refused memory while the GPU is still at it: 100 ms, then ours stays, nothing is freed under a pass"); f_skip = -1;
        finish(); g_shp.in = 1; ck(!shp_give_back(0, 0x128000000l, 0x1000000u) && g_shp.va == va && !g_shp.backs, "  ... or a flip hook"); g_shp.in = 0;
        /* what the other threads see while it waits for the GPU */
        { const long real = g_shp.phys; g_shp.phys = 0x4000000l; f_skip = g_ups.seq % UPS_SLOTS; TAKES(0); f_skip = g_ups.seq % UPS_SLOTS; f_flex = 0x10000000u; f_during = 1; ck(!shp_give_back(0, 0x7000000l, 0x100000u) && f_during == 2 && f_seen_len == 0x4000000u && !f_seen_room && !g_shp.flex && g_shp.va == va, "  ... meanwhile the range is still not the game's to release, and no second memory is taken"); f_skip = -1; g_shp.phys = real; f_flex = 0; }
        finish(); f_free = 0x400000u; ck(!shp_give_back(0, 0x128000000l, 0x800000u + SHP_BYTES + 1) && !shp_give_back(0x1000000l, 0x2000000l, 0x100000u) && g_shp.va == va, "a request that would not fit with it either, or another range: it stays"); ck(shp_give_back(0, 0x128000000l, 0x800000u + SHP_BYTES) == 1 && !f_alloc && !g_shp.va && !shp_give_back(0, 0x128000000l, 0x1000000u), "the passes are through: it goes back, once");
        f_free = 0x40000000u; f_flex = SHP_BYTES + UPS_KEEP_FLEX - 1; for (int i = 0; i < 200; i++) went = TAKES(0); ck(!went && !f_alloc, "and is not taken again in this start"); g_flips += 5000;
        ck(ROWS(OPT_US_NOMEM, OPT_INERT, "no free memory in this game"), "  FlexibleMemory is short, too: the row says so"); f_flex++; g_flips += 64; ck(TAKES(0) == 1 && g_shp.flex && !g_shp.va && !f_alloc && PLACE(TAB(0), gad[0], 1920, 1080, 1920, g_shp.flex) && ROWS(OPT_US_ON, OPT_ACTIVE, WORKS), "  2 MB of that do as well");
        ck(!shp_give_back(0, 0x128000000l, 0x1000000u) && TAKES(1) == 1, "  they are not the game's to ask for");
        /* memory is short from the start */
        memset(&g_shp, 0, sizeof(g_shp)); g_shp.pct = -1; f_flex = 0; f_free = SHP_BYTES + SHP_KEEP - 1; REGS(full); g_flips = 5000; f_alloc = 0; TAKES(0); ck(!TAKES(0) && !f_alloc && !g_ups_pool_want, "one byte short of 2 MB and what stays free: nothing is taken, the netpool is left alone"); f_free++; g_flips += 64; ck(TAKES(0) == 1 && f_alloc == 1 && !g_shp.flex, "  with it: taken");
        /* sets of the game */
        g_t_dfmt = 9; REGS(ten); ck(TAKES(1) == 1 && MARK(UPS_SLOT_T2) == 1.f / 3 && ((const float *)TAB(0))[22] == 1.f / 3 && (TAB(0)[1] >> 20 & 0x3F) == 9 && PLACE(TAB(0), gad[1], 1920, 1080, 1920, g_shp.va) && PLACE(TAB(UPS_SLOT_T2), gad[1], 1920, 1080, 1920, g_shp.va) && ((const float *)TAB(0))[16] == 511.5f, "2_10_10_10: a mark two bits of alpha can hold, changes in half levels"); g_t_dfmt = 10;
        REGS(wide); ck(TAKES(1) == 1 && PLACE(TAB(0), gad[1], 1920, 1080, 2048, g_shp.va) && PLACE(TAB(UPS_SLOT_T2), gad[1], 1920, 1080, 2048, g_shp.va), "a wider pitch of the game's");
        { void *const more[1] = { pool }; void *const *a2 = more; const VoAttr *t2 = &wide; ups_front_register(7, 3, &a2, 1, &t2); ck(TAKES(3) == 1 && TAKES(0) == 1, "a buffer registered later belongs to the set"); t2 = &full; ups_front_register(7, 3, &a2, 1, &t2); ck(!TAKES(3) && TAKES(0) == 1, "  of another kind: not"); }
        VoAttr k4 = SZ(3840, 2160, 3840), pq = SZ(1920, 1080, 1920); pq.format = 0x88740000u; REGS(k4); ck(!TAKES(0), "4K: untouched"); REGS(pq); ck(!TAKES(0), "HDR: untouched"); REGS(full); g_is_neo = 1; ck(!TAKES(0) && ROWS(OPT_US_PRO, OPT_INERT, "does nothing on a PS4 Pro"), "a Pro: untouched, and the row says so"); g_is_neo = 0; ad = gad; at = &full; { void *const six[6] = { gb[0], gb[1], gb[2], pool, pool + 1, pool + 2 }; ad = six; ups_front_register(7, 0, &ad, 6, &at); ck(TAKES(5) == 1 && ROWS(OPT_US_ON, OPT_ACTIVE, WORKS), "six buffers: all of them"); }
        /* sceVideoOutSubmitFlip */
        finish(); { uint32_t s0 = g_ups.seq, al = f_alone; f_done = (volatile uint64_t *)TAB(0x98); f_insub = 0; uint32_t sl = (g_ups.seq + 1) % UPS_SLOTS; f_done = (volatile uint64_t *)(g_ups.ctl + UPS_SLOTS_OFF + sl * UPS_SLOT_BYTES + 0x98); ck(!shp_vout(7, 1) && g_ups.seq == s0 + 1 && f_alone == al + 1 && TAB(0)[28] == 13, "a game that flips with sceVideoOutSubmitFlip: the passes are sent alone and waited for");
            f_done = NULL; s0 = g_ups.missed; t0 = f_now; ck(shp_vout(7, 1) == -1 && f_now - t0 < 45000u && g_ups.missed == s0 + 1, "  ... not through after 40 ms: nothing is made of that frame"); finish(); f_insub = 5; ck(!shp_vout(7, 1), "  ... not sent: the game's frame as it is"); f_insub = 0; finish(); }
        /* a range the game releases: ours is not the game's */
        { const long p = 0x4000000l; g_shp.va = (uint8_t *)1; g_shp.phys = p; ck(ups_not_ours(0, 0x100000u) == 0x100000u && ups_not_ours(0, 0x8000000u) == (size_t)p && ups_not_ours(p, 0x8000000u) == 0 && ups_not_ours(p + 0x100000l, 0x1000u) == 0 && ups_not_ours(p + (long)SHP_BYTES, 0x1000u) == 0x1000u, "the game releases a range with our 2 MB in it: only what lies in front of them");
          g_shp.va = NULL; g_shp.phys = 0; ck(ups_not_ours(p, 0x1000u) == 0x1000u, "  ... ours are gone: all of it"); }
        f_uns = "1"; f_free = 0x40000000u; ad = gad; at = &full; ups_front_register(7, 0, &ad, 3, &at); ck(g_ups.fn == 3 && g_ups.undo, "UNSCALE has the set: its own buffers");
        { const long p = 0x4000000l; g_ups.phys = p; ck(ups_not_ours(0, 0x8000000u) == (size_t)p && ups_not_ours(p + 0x1000000l, 0x1000u) == 0 && ups_not_ours(p + 0x1800000l, 0x1000u) == 0x1000u, "  ... and they are not the game's to release"); g_ups.shared = 1; ck(ups_not_ours(p, 0x1000u) == 0x1000u, "  (SHARED: no DirectMemory)"); g_ups.shared = 0; }
        return bad; }
    if (mode == 7) {   /* I: the probe */
        static uint8_t gb[3][64]; void *const gad[3] = { gb[0], gb[1], gb[2] }; VoAttr full1080 = { 0x80000000u, 0, 0, 1920, 1080, 1920, 0, 0, 0 }, small720 = { 0x80000000u, 0, 0, 1280, 720, 1280, 0, 0, 0 };
        static VopSize l[VOP_MAX]; int nl = vop_list(l), dup = 0, has = 0; static const uint16_t must[8][2] = { { 1344, 756 }, { 1408, 792 }, { 1440, 810 }, { 1472, 828 }, { 1536, 864 }, { 1600, 900 }, { 1664, 936 }, { 1792, 1008 } };
        for (int i = 0; i < nl; i++) for (int j = 0; j < i; j++) dup += !memcmp(&l[i], &l[j], sizeof(l[0]));
        for (int k = 0; k < 8; k++) for (uint32_t r = 1; r <= 16; r = r == 1 ? 4 : r * 2) for (int i = 0; i < nl; i++) if (l[i].w == must[k][0] && l[i].h == ((must[k][1] + r - 1) & ~(r - 1)) && !l[i].pitch) { has++; break; }
        ck(nl <= VOP_MAX && !dup && has == 32, "probe: every size asked for with its rows as given and rounded to 4, 8, 16; none twice"); printf("     %d sizes\n", nl);
#define VO(A, m) (memset(vo_at, 0, sizeof(vo_at)), vo_at[0] = gb[0], vo_at[1] = gb[1], vo_at[2] = gb[2], vo_set[0] = vo_set[1] = vo_set[2] = 0, vo_low = 3, vo_bad = 0, vo_calls = 0, f_unreg = 0, \
        g_stage = 0, g_have = (size_t)(A).pitchInPixel * (((A).height + 63) & ~63) * 4, f_free = (m), f_rule = vo_reg, f_unrule = vo_unreg)
#define CLEAN(k) (vo_at[0] == gb[0] && vo_at[1] == gb[1] && vo_at[2] == gb[2] && !vo_bad && !f_dm_n && ({ int x = 0; for (int i = 3; i < 16; i++) x += vo_at[i] != NULL; x; }) == (k))
        f_file = 0; VO(full1080, 0x800000); vop_note(7, gad, 3, &full1080); ck(!vo_calls && !g_stage, "probe: no flag, nothing");
        vop_run(7, 3, gb[0], &full1080); ck(vo_calls == (uint32_t)nl + 1 && g_stage == nl + 3 && f_unreg > 10 && CLEAN(0) && f_free == 0x800000, "probe, a 1080p set: one answer per size and a control, one line each, no memory, the game's set untouched, nothing left");
        VO(small720, 0x800000); vop_run(7, 3, gb[0], &small720); ck(vo_calls == (uint32_t)nl + 1 && CLEAN(0) && f_free == 0x800000, "probe, a 720p set: larger sizes on 8 MB of ours, given back");
        VO(small720, 0); vop_run(7, 3, gb[0], &small720); ck(vo_calls > 5 && vo_calls < (uint32_t)nl && g_stage == nl + 3 && CLEAN(0), "probe, no memory: those sizes are skipped and said so");
        VO(full1080, 0x800000); vo_at[15] = gb[1]; vo_set[15] = 1; vop_run(7, 3, gb[0], &full1080); ck(vo_calls == (uint32_t)nl + 2 && vo_at[15] == gb[1] && CLEAN(1), "probe, index 15 taken: the next one, the other set stays");
        VO(full1080, 0x800000); f_unreg_rc = -1; vop_run(7, 3, gb[0], &full1080); ck(vo_calls == 1 && g_stage == 3, "probe, a set that cannot be taken back: stops at once"); f_unreg_rc = 0;
        VO(full1080, 0x800000); f_rule = none; vop_run(7, 3, gb[0], &full1080); ck(f_dm_n == 0 && f_unreg == 0 && g_stage == 4, "probe, the control refused twice: stops, memory given back");
        /* FLEXPROBE: the control, then one buffer in FlexibleMemory */
        f_file = 0; f_flex = 0x800000u + 0x200000u + 0x1000000u; f_dm_n = 0; f_fx_on = 1;
#define FX(k) (CLEAN(k) && !f_fx_n)
        VO(full1080, 0); fxp_run(7, 3, gb[0], &full1080); ck(vo_calls == 2 && f_unreg == 2 && f_fx_sz == 0x800000 && FX(0) && strstr(g_last, "TAKES"), "flexprobe, taken: one control, one answer, nothing left");
        f_fx_no = 1; VO(full1080, 0); fxp_run(7, 3, gb[0], &full1080); ck(vo_calls == 2 && f_unreg == 1 && FX(0) && strstr(g_last, "REFUSES") && strstr(g_last, "80290013"), "flexprobe, refused: said with the code, memory given back"); f_fx_no = 0;
        f_flex--; VO(full1080, 0); fxp_run(7, 3, gb[0], &full1080); ck(vo_calls == 1 && FX(0) && strstr(g_last, "no answer"), "flexprobe, the game would keep under 16 MB: no try"); f_flex++;
        f_fx_ok = 0; VO(full1080, 0); fxp_run(7, 3, gb[0], &full1080); ck(vo_calls == 1 && FX(0) && strstr(g_last, "no answer"), "flexprobe, no block: no try"); f_fx_ok = 1;
        VO(full1080, 0x800000); f_rule = none; fxp_run(7, 3, gb[0], &full1080); ck(!f_unreg && FX(0) && f_free == 0x800000 && strstr(g_last, "no answer"), "flexprobe, the control refused twice: no answer, memory given back");
        VO(full1080, 0x800000); g_have = 0; f_rule = ours; fxp_run(7, 3, gb[0], &full1080); ck(vo_calls == 2 && f_fx_sz == 0x800000 && !f_dm_n && !f_fx_n && f_free == 0x800000 && strstr(g_last, "TAKES"), "flexprobe, the control only in our memory: that is given back first, then the answer");
        for (int i = 0; i < FLEX_GPU_MAX; i++) g_flex_gpu_slots[i].aligned_va = gb[0];
        VO(full1080, 0); fxp_run(7, 3, gb[0], &full1080); ck(!vo_calls && FX(0) && strstr(g_last, "no answer"), "flexprobe, no slot free: no try"); memset(g_flex_gpu_slots, 0, sizeof(g_flex_gpu_slots));
        { VoAttr wide = full1080; wide.format = 0xC1060000u; VO(full1080, 0); fxp_run(7, 3, gb[0], &wide); ck(!vo_calls && FX(0) && strstr(g_last, "no answer"), "flexprobe, a 64-bit format: no try"); }
        f_file = f_fxp = 1; VO(full1080, 0x800000); vop_note(7, gad, 3, &full1080); { uint32_t c0 = vo_calls; vop_note(7, gad, 3, &full1080); ck(c0 == (uint32_t)nl + 3 && f_fx_sz == 0x800000 && FX(0) && vo_calls == c0, "both flags: both probes, once per launch"); } f_file = f_fxp = 0;
        VO(full1080, 0); f_fx_keep = 1; fxp_run(7, 3, gb[0], &full1080); ck(f_fx_n == 1 && vo_at[15] == f_fx, "flexprobe, a set that cannot be taken back: its memory stays"); f_fx_keep = 0; f_fx_n = 0; f_fx_on = 0;
        f_rule = NULL; f_unrule = NULL; return bad; }
    if (mode == 5) {   /* the place in the pool: the groups and views of the console logs */
        static const uint64_t grp[NP_NG] = { 10813440, 4849664, 8388608, 327680, 524288 }, view[3] = { 0x2049a8000ull, 0x212484000ull, 0x200000000ull };
        for (int i = 0; i < 3; i++) { NpPlan p; np_plan_at(&p, view[i], 0x2000000, grp); g_np_tail_st = NP_TAIL_FREE; g_np_scan_end = 0;
            uint64_t v = np_ups_place(&p, view[i], 0x2000000, UPS_BUF_BYTES), from = np_tail_from(p.used); int in = p.mask == NP_ALL && v && !(v & 0xFFFF);
            for (int g = 0; g < NP_NG; g++) in = in && (view[i] + p.off[g] + p.bytes[g] <= v);
            ck(in && v + UPS_BUF_BYTES <= view[i] + 0x2000000 && view[i] + from >= v + UPS_BUF_BYTES, "place: behind all five groups, inside the view, on the 64 KB grid, the tail starts after it");
            ck(!np_ups_place(&p, view[i], 0x2000000, UPS_BUF_BYTES), "place: once"); }
        NpPlan p; np_plan_at(&p, view[0], 0x2000000, grp); g_np_tail_st = NP_TAIL_FREE; (void)np_tail_from(p.used); ck(!np_ups_place(&p, view[0], 0x2000000, UPS_BUF_BYTES), "place: not when the motion pairs have the tail");
        g_np_tail_st = NP_TAIL_FREE; np_plan_at(&p, view[0], 0x1800000, grp); ck(!np_ups_place(&p, view[0], 0x1800000, UPS_BUF_BYTES) && g_np_tail_st == NP_TAIL_FREE, "place: a 24 MB pool has no room and its tail stays free"); return bad; }
    /* C, D: the pass, through the real registration */
    void *const gad[3] = { (void *)g_buf[0], (void *)g_buf[1], (void *)g_buf[2] }; void *const *ad = gad; const VoAttr *at = &g_attr;
    UpsList L; uint32_t n;
#define TAKE(h, i) (n = 2, ups_front_take(&L, h, &n, D, S, C, CS, i))
    f_file = 1; strcpy(f_text, "80"); ups_front_register(7, 0, &ad, 3, &at);
    ck(g_ups.state == 1 && f_alloc == 1 && !f_reg && ad[2] == (void *)(g_ups.mem + 0x1000000) && at->format == g_attr.format, "set-up: one allocation, three buffers of ours");
    ck(TAKE(7, 1) && n == 3 && L.d[0] == D[0] && L.s[0] == 8 && L.d[1] == game && L.s[1] == 40 * 4, "list: the game's buffers, the last one without its tail, ours");
    const uint32_t *q = L.d[2]; uint32_t nq = L.s[2] / 4;
    ck(nq - 64 <= UPS_HEAD_DW && !memcmp(q + nq - 64, game + 40, 256), "our command buffer ends with the game's flip tail");
    { uint32_t i = 0, wd = 0, disp = 0, wflip = 0, order = 1, pgm = 0; int w1 = 0; uint32_t head = nq - 64;
      while (i < head) { uint32_t op = (q[i] >> 8) & 0xFF, len = ((q[i] >> 16) & 0x3FFF) + 2;
        if ((q[i] >> 30) != 3) { order = 0; break; }
        if (op == 0x3C) { wd++; if (!disp) w1 = 1; }
        if (op == 0x10) { wflip = i; if (disp || !w1) order = 0; }
        if (op == 0x76 && q[i + 1] == 0x20C) pgm = (((uint64_t)q[i + 2] << 8) | ((uint64_t)q[i + 3] << 40)) == (uint64_t)(uintptr_t)g_ups.ctl;
        if (op == 0x15) { disp++; if (!wflip) order = 0; if (q[i + 1] != 240 || q[i + 2] != 135 || q[i + 3] != 1) order = 0; }
        i += len; }
      ck(i == head && order && disp == 1 && wd == 2 && pgm, "packets well formed: wait for the game, wait for the flip of this index, one dispatch of 240x135, wait for our pass"); printf("     pass: %u dwords\n", head); }
    ck(f_wait_idx == 1 && !memcmp(g_ups.ctl, ups4_code, UPS4_NWORDS * 4), "waits for its own index; the shader is in place");
    { const uint32_t *t = (const uint32_t *)(g_ups.ctl + UPS_SLOTS_OFF + (g_ups.seq % UPS_SLOTS) * UPS_SLOT_BYTES); const float *f = (const float *)t;
      ck(t[0] == (uint32_t)(g_buf[1] >> 8) && (t[2] & 0x3FFF) == 1279 && ((t[2] >> 14) & 0x3FFF) == 719 && t[8] == (uint32_t)((uintptr_t)ad[1] >> 8) && (t[10] & 0x3FFF) == 1919 && ((t[10] >> 14) & 0x3FFF) == 1079, "table: the game's buffer 1 in, our buffer 1 out");
      ck(f[18] == 1280.f && f[19] == 720.f && f[20] == 1.f / 1280 && f[16] == 1.f / 1920 && f[22] == 0.8f && !(t[24] & (1u << 15)), "table: scale, sharpness, normalised sampler"); }
    int e = 0; for (int i = 0; i < 100; i++) { finish(); if (TAKE(7, (uint32_t)(i % 3)) != 1) e++; }
    ck(!e && f_alloc == 1 && !f_reg, "100 more flips: no further memory or registration");
    finish(); for (int i = 0; i < 16; i++) e += TAKE(7, 0) != 1; uint32_t sq = g_ups.seq;
    ck(!e && TAKE(7, 0) == -1 && n == 2 && g_ups.seq == sq, "16 passes not finished by the GPU: the 17th flip goes through untouched, no slot is reused"); finish();
    mkgame(40, 0); ck(TAKE(7, 0) == -1 && n == 2, "no flip tail: untouched"); mkgame(0, 64); C[1] = &game[100]; CS[1] = 24;
    ck(TAKE(7, 2) == 1 && n == 2 && L.s[1] / 4 > 64 && L.d[1] != game, "a last buffer that is only the tail is replaced");
    ck(L.c[1] == &game[100] && L.cs[1] == 24, "and its constant buffer stays in the list");
    g_upm.ctl = (uint8_t *)alloc_flex_gpu(0x20000u, 0x10000u); n = 2;
    ck(upm_wrap(&L, &n, D, S, C, CS, 7, 2) == 1 && n == 3 && L.d[1] == D[0] && L.d[2] != game && L.c[2] == &game[100] && L.cs[2] == 24, "the meter (dev): the same"); mkgame(40, 64);
    C[1] = &game[100]; CS[1] = 24; finish();
    ck(TAKE(7, 2) == 1 && n == 3 && L.c[1] == &game[100] && !L.c[2] && !L.cs[2], "a last buffer with commands keeps its own, ours has none"); mkgame(40, 64);
    ck(!TAKE(8, 0) && n == 2, "another VideoOut handle: untouched"); return bad; }
"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    fg8 = (SRC / "fg8_table.h").read_text(encoding="utf-8").replace("\r\n", "\n")
    mini = ("#define GNM_T6_ALT_TILE_MODE_NEO (1u << 24)\nstatic int g_t_is_neo, g_t6_bit_override = -1; static uint64_t g_scan_lin_lo, g_scan_lin_hi;\n"
            + func(fg8, "static inline void make_t_ex(") + "\n" + func(fg8, "static inline void make_t(") + "\n")
    (OUT / "fg8_table_min.h").write_text(mini, encoding="utf-8")
    np_h = (SRC / "netpool.h").read_text(encoding="utf-8").replace("\r\n", "\n")
    cut = lambda s, a, b: s[s.index(a):s.index(b, s.index(a))]
    (OUT / "pool_min.h").write_text(cut(np_h, "/* netpool core */", "/* ---- flag file ---- */") + cut(MAIN_C, "/* poolbig core */", "/* end poolbig core */")
                                    + cut(MAIN_C, "/* ups pool core */", "/* end ups pool core */"), encoding="utf-8")
    src = (PRE + (SRC / "upscale.h").read_text(encoding="utf-8").replace("#pragma once", "")
           + (SRC / "ups_meter.h").read_text(encoding="utf-8").replace("#pragma once", "")
           + (SRC / "vo_probe.h").read_text(encoding="utf-8").replace("#pragma once", "")
           + "\n" + TESTS)
    (OUT / "t.c").write_text(src, encoding="utf-8")
    r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-I", str(SRC), "-I", str(OUT),
                        "-emit-llvm", "-c", str(OUT / "t.c"), "-o", str(OUT / "t.bc")], capture_output=True, text=True)
    if r.returncode:
        sys.exit("compile failed\n" + r.stderr[-4000:])
    fails = 0
    for mode in ("0", "1", "2", "4", "5", "6", "7", "8", "9", "10", "11"):
        r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(OUT / "t.bc"), mode], capture_output=True, text=True)
        print(r.stdout, end="")
        if r.returncode:
            print(f"mode {mode}: exit {r.returncode} {r.stderr[-500:]}")
            fails += 1
    # the wiring in main.c: one call site, behind the integer test
    # UPS_NOT_OURS: the bitmaps of the menu are asked for in the same place since round 3 (menu_not_ours, test_menu_always.py)
    ok = MAIN_C.count("ups_front_take(") == 1 and "int ups = g_ups.fn ? ups_front_take(" in MAIN_C and MAIN_C.count("ups_front_register(") == 1 and MAIN_C.count("int ups = g_ups.fn ? ups_front_vout(") == 1 and MAIN_C.count("shp_take(") == 1 and MAIN_C.count(": shp_vout(") == 1 and 0 < MAIN_C.find("#define SHP_GIVE_BACK shp_give_back\n") < MAIN_C.find("#define UPS_NOT_OURS(start, len) menu_not_ours(start, ups_not_ours(start, len))\n") < MAIN_C.find("#include \"mids_live.h\"")
    print("ok  " if ok else "FAIL", "main.c: one call site for each entry, behind the flag")
    row = MAIN_C.count("    g_cfg.upscaler      = c.upscaler;") == 1 and "    c->upscaler       = 1;" in MAIN_C   # plugin_load: Soft from the first frame on
    print("ok  " if row else "FAIL", "main.c: the menu's key is known before the first frame, Sharp without one")
    ok = ok and row
    # a missed pass: in both hooks the frame goes out alone before anything (canvas, 2.36, OSD) can read our buffer, and the
    # next frame has no partner; the driver's answer to every submit frees the slot of a refused pass. The second ups_late: a refused pair, whose
    # frame is sent again without the pass (test_refused_pair.py)
    miss = MAIN_C.count("if (ups < 0) {") == 2 and MAIN_C.count("ups_late(") == 2 and MAIN_C.count("if (ups > 0 && rc == 0) ups_late(index);") == 1 and MAIN_C.count("if (r != 0) ups_refused(count, dcb);") == 1
    for name, raw in (("static int32_t flip_inner_ex(", "gnm_submit_and_flip_raw("), ("int32_t sceVideoOutSubmitFlip_hook(", "vo_submit_flip_raw(")):
        body = func(MAIN_C, name)
        i = body.find("if (ups < 0) {")
        block = body[i:body.find("\n    }\n", i)]
        use = [body.find(w) for w in ("canvas_build(", "canvas_build_multi(", "build_dcb_canvas_osd(", "int can_fg8 =", "build_dcb_flow8(")]
        miss = miss and 0 < i < min(u for u in use if u > 0) and len([u for u in use if u > 0]) >= 4
        miss = miss and "g_prev2_idx = g_prev_idx = 0xFFFFFFFFu;" in block and "pyr_cache_invalidate();" in block and raw in block and "return " in block
        gate = body[body.find("if (on_sub_hibernation_gate("):i]   # hibernation must not flip our unwritten buffer as a finished one
        miss = miss and "if (ups >= 0 && !(g_canvas_mode" in gate
        if "ups_late(" in block:
            miss = miss and block.find(raw) < block.find("== 0) ups_late(index);")
    print("ok  " if miss else "FAIL", "main.c: a buffer without our pass is flipped alone in both hooks, before any reader of it")
    ok = ok and miss
    sys.exit("FAILED" if fails or not ok else print("PASS"))


main()
