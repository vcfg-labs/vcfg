#!/usr/bin/env python3
"""feat120 UPS: classic/source/upscale.h on the host - the REAL functions, compiled from the source text with fakes for the
console calls.

  A. flag off: gnm_submit_and_flip_raw hands over the very same pointers, count and index, nothing is allocated,
     registered or written, and the flip status is not changed (the default path is untouched)
  B. flag text, size rule, index rule (never on the game's indices nor on the plugin's own group), flip tail finder
  C. the stage: set-up once and only when the flag was there at the start, enough memory left, base console; the
     command list = the game's buffers without their tail, our pass, the tail; ring order; the slot of an unfinished
     pass is never written again; a flip without a tail, a 1080p scan-out, another handle and show = 0 pass through
  D. the pass: every packet well formed, <= UPS_HEAD_DW dwords, 240 x 135 groups, waits for the game's rendering first
     and for the ring buffer's flip before the dispatch, code address / registers of ups4
  E. the status map: the game and the pacers see the source buffer, not ours
  F. FRONT order: without the flag's fourth field the registration is untouched; with it the game's 720p set is registered
     as ours at 1080p, the pass goes buffer i -> buffer i under the game's own index and tail, the RING stage stays out of
     it; a 1080p set, a set at another start, too many buffers, PQ, a Pro and too little memory pass through untouched; a
     later 1080p registration switches it off, a later 720p one reuses the memory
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
TB_H = (SRC / "two_buffer_test.h").read_text(encoding="utf-8").replace("\r\n", "\n")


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
#define PKT3(op, nbody, st) (0xC0000000u | (((uint32_t)(nbody) - 1u) << 16) | ((uint32_t)(op) << 8) | ((uint32_t)(st) << 1))
#define LOG_DIR "/x"
#define GV_MAXE 24
#define INJECT_AFTER_FLIPS 120
#define STAGE(...) (g_stage++)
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
static void own_alloc_inc(void) {} static void own_alloc_dec(void) {}
static int32_t sceKernelAllocateDirectMemory(long s, long e, size_t n, size_t a, int t, long *p) { f_alloc++; f_free -= n; *p = 0x100000000l; return 0; }
static int32_t sceKernelMapDirectMemory(void **m, size_t n, int pr, int fl, long p, size_t a) { *m = calloc(1, n + 0x200000); *m = (void *)(((uintptr_t)*m + 0x1FFFFF) & ~(uintptr_t)0x1FFFFF); return 0; }
static int32_t sceKernelReleaseDirectMemory(long p, size_t n) { f_alloc--; return 0; }
static int32_t sceKernelMunmap(void *m, size_t n) { return 0; }
static void *alloc_flex_gpu(size_t n, size_t a) { void *m = calloc(1, n + a); return (void *)(((uintptr_t)m + a - 1) & ~(uintptr_t)(a - 1)); }
static uint64_t sceKernelGetProcessTime(void) { return f_now; }
static int sceKernelOpen(const char *p, int f, int m) { return f_file ? 5 : -1; }
static long sceKernelRead(int fd, void *b, size_t n) { size_t l = strlen(f_text); memcpy(b, f_text, l); return (long)l; }
static void sceKernelClose(int fd) { }
static int dcb_mem_ok(uintptr_t a, size_t n) { return 1; }
static uint32_t tile_idx_now(void) { return g_attr.tilingMode == 0 ? 10u : 8u; }
static int32_t insert_wait_flip_done(uint32_t *p, uint32_t n, int32_t h, uint32_t i) { f_wait_idx = (int)i; for (uint32_t k = 0; k < n; k++) p[k] = PKT3(0x10, n - 1, 0) * (k == 0) + (k ? 0xAB000000u + i : 0); return 0; }
static void *f_reg_ad[4]; static size_t f_flex; static int g_safe; static int32_t sceKernelAvailableFlexibleMemorySize(size_t *n) { *n = f_flex; return 0; }
static int32_t f_register(int32_t h, int32_t start, void *const *ad, int32_t n, const VoAttr *at) { f_reg++; for (int i = 0; i < n && i < 4; i++) f_reg_ad[i] = ad[i]; f_reg_start = start; f_reg_n = n; f_reg_attr = *at; return 1; }
static int32_t f_status(int32_t h, VoFlipStatus *s);
#define HOOK_CONTINUE(name, type, ...) f_##name(__VA_ARGS__)
static uint32_t f_alone, *f_alone_d, f_alone_n; static volatile uint64_t *f_done; static int f_insub;
static int32_t f_sceGnmSubmitCommandBuffers(uint32_t n, void **d, uint32_t *s, void **c, uint32_t *cs) { f_alone += n; f_alone_d = d[0]; f_alone_n = s[0]; return f_insub == 1 ? 0 : -1; }
static void vcfg_in_submit_inc(void) { f_insub++; } static void vcfg_in_submit_dec(void) { f_insub--; }
static void sceKernelUsleep(uint32_t us) { f_now += us; if (f_done) *f_done = 1; }
#define f_sceVideoOutRegisterBuffers f_register
#define f_sceVideoOutGetFlipStatus f_status
static int32_t sceVideoOutGetFlipStatus(int32_t h, VoFlipStatus *s) { return f_status(h, s); }
static int g_status_hooked = 1;
#include "fg8_table_min.h"
"""
MID = r"""
#define VCFG_STATUS_MAP(cur) ups_status_map(cur)
static struct { uint32_t count; void **dcb; uint32_t *sz; void **ccb; uint32_t *csz; uint32_t index; void *d[32]; uint32_t s[32]; } f_last;
static int32_t gnm_sf_raw_call(int wl, uint32_t w, uint32_t count, void *dcb[], uint32_t *sz, void *ccb[], uint32_t *csz, uint32_t h, uint32_t index, uint32_t mode, int64_t arg)
{ f_submits++; f_last.count = count; f_last.dcb = dcb; f_last.sz = sz; f_last.ccb = ccb; f_last.csz = csz; f_last.index = index;
  for (uint32_t i = 0; i < count && i < 32; i++) { f_last.d[i] = dcb[i]; f_last.s[i] = sz[i]; } return 0; }
static uint64_t sceKernelGetProcessTimeCounter(void) { return 1; }
static uint64_t g_raw_enter_t; static int g_rs_gnm; static void rs_raw_end(int *r, uint32_t k, uint64_t t) {}
static int f_cur; static int32_t f_status(int32_t h, VoFlipStatus *s) { memset(s, 0, sizeof(*s)); s->currentBuffer = f_cur; return 0; }
"""
TESTS = r"""
static int bad; static void ck(int c, const char *w) { printf("%s %s\n", c ? "ok  " : "FAIL", w); if (!c) bad++; }
static uint32_t game[200]; static void *D[2]; static uint32_t S[2]; static void *C[2]; static uint32_t CS[2];
static void mkgame(uint32_t body, uint32_t tail) {
    for (uint32_t i = 0; i < 200; i++) game[i] = 0;
    for (uint32_t i = 0; i < body; i += 2) { game[i] = PKT3(0x46, 1, 0); game[i + 1] = 7; }
    if (tail) { game[body] = PKT3(0x10, tail - 1, 0); game[body + 1] = 0x68750777u; for (uint32_t i = 2; i < tail; i++) game[body + i] = 0x5A000000u + i; }
    D[0] = &game[190]; S[0] = 8; D[1] = game; S[1] = (body + tail) * 4; C[0] = C[1] = NULL; CS[0] = CS[1] = 0; }
static int32_t flip(uint32_t idx, int h) { g_flips++; return gnm_submit_and_flip_raw(0, 0, 2, D, S, C, CS, (uint32_t)h, idx, 1, 42); }
static void io(int file, const char *t) { f_file = file; strcpy(f_text, t); f_now += 3000000; ups_io(f_now); }
static int same(void) { return f_last.dcb == D && f_last.sz == S && f_last.ccb == C && f_last.csz == CS && f_last.count == 2; }
static void finish(void) { for (uint32_t s = 0; s < UPS_SLOTS; s++) { uint64_t *t = (uint64_t *)(g_ups.ctl + UPS_SLOTS_OFF + s * UPS_SLOT_BYTES + 0x80); if (!t[3]) { t[0] = 1000; t[1] = 1500; t[2] = t[3] = 1; } } }
int main(int argc, char **argv)
{
    int mode = atoi(argv[1]);
    mkgame(40, 64);
    if (mode == 0) {   /* A: off */
        io(0, "");
        for (int i = 0; i < 300; i++) { flip(i % 3, 7); if (!same() || f_last.index != (uint32_t)(i % 3)) bad++; }
        ck(!bad, "flag off: 300 flips handed over with the caller's own pointers, count and index");
        ck(!f_alloc && !f_reg && !g_stage && g_ups.state == 0 && f_wait_idx < 0, "flag off: no memory, no registration, no log line");
        int e = 0; VoFlipStatus st; for (f_cur = -1; f_cur < 16; f_cur++) { read_flip_status(7, &st); e |= st.currentBuffer != f_cur; }
        ck(!e, "flag off: the flip status is not changed");
        io(1, "80"); flip(0, 7);
        ck(same() && !f_alloc && g_ups.state == -1, "a flag that appears later takes no memory in this game");
        return bad; }
    if (mode == 1) {   /* B */
        UpsCfg c = ups_parse(NULL); ck(!c.on, "no file = off"); c = ups_parse("0\n"); ck(!c.on, "\"0\" = off");
        c = ups_parse(""); ck(c.on && c.c100 == 80 && c.bufs == 3 && c.show == 1, "an empty file = on with the defaults");
        c = ups_parse("50 4 0"); ck(c.on && c.c100 == 50 && c.bufs == 4 && c.show == 0, "\"50 4 0\"");
        c = ups_parse("9999999999 9 1"); ck(c.on && c.c100 == 80 && c.bufs == 3, "unusable numbers = the defaults");
        ck(ups_size_ok(1280, 720, 1280) && ups_size_ok(1600, 900, 1664) && !ups_size_ok(1920, 1080, 1920) && !ups_size_ok(1920, 800, 1920) && !ups_size_ok(320, 180, 320), "sizes");
        int e = 0;
        for (int hi = 1; hi <= 16; hi++) for (int mb = hi; mb <= 16; mb++) for (int me = mb; me <= 16; me++) for (int n = 3; n <= 4; n++) {
            int b = ups_base_index(hi, me > mb ? mb : 0, me > mb ? me : 0, n);
            if (b >= 0 && (b < hi || b + n > 16 || (me > mb && b < me && b + n > mb))) e++; }
        ck(!e, "the index rule never overlaps the game's or our own group"); ck(ups_base_index(3, 0, 0, 3) == 9 && ups_base_index(3, 12, 16, 4) == 8 && ups_base_index(3, 3, 10, 3) == 13 && ups_base_index(14, 0, 0, 3) == -1, "index examples");
        for (uint32_t t = 16; t <= 128; t += 8) { mkgame(20, t); if (ups_tail_dw(game, 20 + t) != t) e++; } mkgame(40, 0); if (ups_tail_dw(game, 40)) e++;
        ck(!e, "tail finder: every length 16..128, none when there is none"); return bad; }
    if (mode == 3) { g_is_neo = 1; io(1, "80"); g_flips = 125; flip(0, 7); ck(g_ups.state == -1 && !f_alloc && same(), "PS4 Pro: refused, untouched");
        g_is_neo = 0; g_ups.state = 0; f_free = 0x4000000u + 0x1000000u; flip(0, 7); ck(g_ups.state == -1 && !f_alloc && same(), "less than 64 MB would be left: refused, untouched");
        g_ups.state = 0; f_free = 0x40000000u; g_bw = 1920; g_bh = 1080; flip(0, 7); ck(g_ups.state == -1 && !f_alloc && same(), "1080p scan-out: refused, untouched"); return bad; }
    if (mode == 4) {   /* F */
        static uint8_t gb[4][64]; void *const gad[5] = { gb[0], gb[1], gb[2], gb[3], gb[0] };
        VoAttr a7 = { 0x80000000u, 0, 0, 1280, 720, 1280, 0, 0, 0 }, a10 = a7, apq = a7; a10.width = a10.pitchInPixel = 1920; a10.height = 1080; apq.format = 0x88740000u;
        void *const *ad = gad; const VoAttr *at = &a7;
#define REG(st, n, A) (ad = gad, at = &(A), ups_front_register(7, st, &ad, n, &at), ad == gad && at == &(A))
        f_file = 0; ck(REG(0, 2, a7) && !f_alloc && g_ups.state == 0, "front: no flag file, registration untouched");
        f_file = 1; strcpy(f_text, "80 3 1"); ck(REG(0, 2, a7) && !f_alloc && g_ups.state == 0, "front: flag of the ring order, registration untouched");
        strcpy(f_text, "80 3 1 1");
        ck(REG(0, 2, a10) && REG(2, 2, a7) && REG(0, 5, a7) && REG(0, 1, a7) && REG(0, 2, apq) && !f_alloc && g_ups.state == 0, "front: 1080p, another start, 5 or 1 buffers, PQ: untouched");
        g_is_neo = 1; ck(REG(0, 2, a7) && !f_alloc && g_ups.state == -1, "front: PS4 Pro refused"); g_is_neo = 0; g_ups.state = 0;
        ck(vo_register_raw(7, 0, gad, 2, &a7) == 1 && f_reg == 1 && f_reg_ad[0] == gad[0] && f_reg_attr.width == 1280, "raw registration: passed on"); f_reg = 0;
        f_free = 0x4000000u + 0x800000u; f_flex = 0x1000000u + 0x1000000u; g_safe = 1;
        ck(!REG(0, 2, a7) && !f_alloc && g_ups.shared && g_ups.state == 2 && at->width == 1920 && f_free == 0x4800000u, "front, shared: too little DirectMemory, ours in FlexibleMemory");
        ck(vo_register_raw(7, 0, ad, 2, at) == 1 && f_reg_n == 2 && f_reg_ad[0] == gad[0] && f_reg_ad[1] == gad[1] && f_reg_attr.width == 1280 && f_reg_attr.pitchInPixel == 1280, "front, shared: VideoOut gets the game's own set");
        { void *const all[3] = { ad[0], ad[1], gb[3] }; f_reg = 0; ck(vo_register_raw(7, 0, all, 3, at) < 0 && !f_reg && vo_register_raw(7, 14, all + 2, 1, at) == 1 && f_reg_ad[0] == gb[3] && f_reg_attr.width == 1920, "front, shared: one group with ours refused, our own group passed on"); }
        { UpsList L; uint32_t n = 2; ck(ups_front_take(&L, 7, &n, D, S, C, CS, 1) && n == 3 && f_wait_idx == 1, "front, shared: the pass is the same"); }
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
        g_flips = 500; io(1, "80 3 1 1"); f_last.dcb = 0; flip(0, 7); ck(same() && f_last.index == 0 && g_ups.state == 2, "front: the ring stage stays out of the raw submit");
        VoFlipStatus st; f_cur = 1; read_flip_status(7, &st); ck(st.currentBuffer == 1, "front: flip status not mapped");
        UpsList L; uint32_t n = 2; ck(!ups_front_take(&L, 8, &n, D, S, C, CS, 0) && !ups_front_take(&L, 7, &n, D, S, C, CS, 2) && n == 2, "front: another handle or index: untouched");
        io(1, "50 3 1 1"); ck(g_ups.c100 == 50, "front: live sharpness");
        { uint32_t s0 = g_ups.seq, sl; finish(); sl = (s0 + 1) % UPS_SLOTS; uint8_t *sb = g_ups.ctl + UPS_SLOTS_OFF + sl * UPS_SLOT_BYTES; f_done = (volatile uint64_t *)(void *)(sb + 0x98); uint64_t t0 = f_now;
          ups_front_vout(7, 1); const uint32_t *t = (const uint32_t *)sb; int lone = f_alone == 1 && g_ups.seq == s0 + 1 && f_now - t0 == 100 && t[0] == (uint32_t)((uintptr_t)gad[1] >> 8) && t[8] == (uint32_t)((uintptr_t)ad[1] >> 8);
          int flip = 0; for (uint32_t i = 0; i < f_alone_n / 4; i++) flip |= f_alone_d[i] >> 16 == 0x6875;
          ck(!ups_missed((uintptr_t)ad[1]), "front, VideoOutSubmitFlip: a finished pass is no miss");
          f_done = 0; t0 = f_now; ups_front_vout(7, 0); ck(lone && !flip && !f_insub && f_alone == 2 && f_now - t0 >= 40000 && f_now - t0 <= 40100, "front, VideoOutSubmitFlip: one buffer alone, waited for, given up after 40 ms");
          ups_front_vout(8, 0); ups_front_vout(7, 2); ck(f_alone == 2, "front, VideoOutSubmitFlip: another handle or index: nothing"); for (uint32_t i = 0; i < UPS_SLOTS; i++) g_ups.busy[i] = 0; }
        { uint32_t m0 = g_ups.missed; ck(ups_missed((uintptr_t)ad[0]) && !ups_missed((uintptr_t)ad[1]) && !ups_missed((uintptr_t)gb[3]) && m0 == 1, "miss: the pass given up after 40 ms marks its own buffer only");
          n = 2; ck(ups_front_take(&L, 7, &n, D, S, C, CS, 0) && !ups_missed((uintptr_t)ad[0]) && g_ups.missed == m0, "miss: the next pass into that buffer clears it");
          for (uint32_t i = 0; i < UPS_SLOTS; i++) g_ups.busy[i] = 0;
          mkgame(40, 0); n = 2; ck(!ups_front_take(&L, 7, &n, D, S, C, CS, 1) && n == 2 && ups_missed((uintptr_t)ad[1]) && !ups_missed((uintptr_t)ad[0]) && g_ups.missed == m0 + 1, "miss: no flip tail"); mkgame(40, 64);
          n = GV_MAXE - 1; ck(!ups_front_take(&L, 7, &n, D, S, C, CS, 0) && ups_missed((uintptr_t)ad[0]) && g_ups.missed == m0 + 2, "miss: no room in the list");
          for (uint32_t i = 0; i < UPS_SLOTS; i++) { g_ups.busy[i] = 1; memset(g_ups.ctl + UPS_SLOTS_OFF + i * UPS_SLOT_BYTES + 0x80, 0, 32); }
          n = 2; ck(!ups_front_take(&L, 7, &n, D, S, C, CS, 1) && g_ups.missed == m0 + 3, "miss: the slot is still on the GPU"); int al = f_alone; ups_front_vout(7, 1); ck(f_alone == al && g_ups.missed == m0 + 4, "miss, VideoOutSubmitFlip: the slot is still on the GPU");
          for (uint32_t i = 0; i < UPS_SLOTS; i++) g_ups.busy[i] = 0; ck(!REG(0, 2, a7) && !g_ups.stale, "miss: a new registration starts clean"); }
        ck(REG(0, 2, a10) && g_ups.fn == 0 && !ups_front_take(&L, 7, &n, D, S, C, CS, 0), "front: the game goes to 1080p: its own buffers, no pass");
        ck(!REG(0, 2, a7) && f_alloc == 1 && g_ups.fn == 2, "front: back at 720p: the same memory"); ck(REG(0, 3, a7) && g_ups.fn == 0, "front: more buffers than allocated: untouched"); return bad; }
    /* C, D, E */
    io(1, "80 3 1"); for (int i = 0; i < 100; i++) flip(i % 3, 7);
    ck(same() && !f_alloc, "nothing before the frame-120 set-up"); g_flips = 125;
    flip(1, 7);
    ck(g_ups.state == 1 && f_alloc == 1 && f_reg == 1 && f_reg_start == 9 && f_reg_n == 3, "set-up: one allocation, one group of 3 at index 9");
    ck(f_reg_attr.width == 1920 && f_reg_attr.height == 1080 && f_reg_attr.pitchInPixel == 1920 && f_reg_attr.format == g_attr.format && f_reg_attr.tilingMode == 0, "the group is 1920x1080 in the game's format and tiling");
    ck(f_last.count == 3 && f_last.index == 9 && f_last.d[0] == D[0] && f_last.s[0] == 8 && f_last.d[1] == game && f_last.s[1] == 40 * 4, "list: the game's buffers, the last one without its tail, ours; flip of ring buffer 0");
    const uint32_t *q = f_last.d[2]; uint32_t nq = f_last.s[2] / 4;
    ck(nq - 64 <= UPS_HEAD_DW && !memcmp(q + nq - 64, game + 40, 256), "our command buffer ends with the game's flip tail");
    { uint32_t i = 0, wd = 0, disp = 0, wflip = 0, order = 1, pgm = 0; int w1 = 0; uint32_t head = nq - 64;
      while (i < head) { uint32_t op = (q[i] >> 8) & 0xFF, len = ((q[i] >> 16) & 0x3FFF) + 2;
        if ((q[i] >> 30) != 3) { order = 0; break; }
        if (op == 0x3C) { wd++; if (!disp) w1 = 1; }
        if (op == 0x10) { wflip = i; if (disp || !w1) order = 0; }
        if (op == 0x76 && q[i + 1] == 0x20C) pgm = (((uint64_t)q[i + 2] << 8) | ((uint64_t)q[i + 3] << 40)) == (uint64_t)(uintptr_t)g_ups.ctl;
        if (op == 0x15) { disp++; if (!wflip) order = 0; if (q[i + 1] != 240 || q[i + 2] != 135 || q[i + 3] != 1) order = 0; }
        i += len; }
      ck(i == head && order && disp == 1 && wd == 2 && pgm, "packets well formed: wait for the game, wait for the ring buffer, one dispatch of 240x135, wait for our pass"); printf("     pass: %u dwords\n", head); }
    ck(f_wait_idx == 9 && !memcmp(g_ups.ctl, ups4_code, UPS4_NWORDS * 4), "waits for its own ring buffer; the shader is in place");
    { const uint32_t *t = (const uint32_t *)(g_ups.ctl + UPS_SLOTS_OFF + (g_ups.seq % UPS_SLOTS) * UPS_SLOT_BYTES); const float *f = (const float *)t;
      ck(t[0] == (uint32_t)(g_buf[1] >> 8) && (t[2] & 0x3FFF) == 1279 && ((t[2] >> 14) & 0x3FFF) == 719 && t[8] == (uint32_t)((uintptr_t)g_ups.mem >> 8) && (t[10] & 0x3FFF) == 1919 && ((t[10] >> 14) & 0x3FFF) == 1079, "table: the flipped buffer in, ring buffer 0 out");
      ck(f[18] == 1280.f && f[19] == 720.f && f[20] == 1.f / 1280 && f[16] == 1.f / 1920 && f[22] == 0.8f && !(t[24] & (1u << 15)), "table: scale, sharpness, normalised sampler"); }
    VoFlipStatus st; f_cur = 9; read_flip_status(7, &st); ck(st.currentBuffer == 1, "status: ring buffer 0 on the screen reads as the game's buffer 1");
    f_cur = 10; read_flip_status(7, &st); ck(st.currentBuffer == 10, "status: a ring buffer never shown is left as it is"); f_cur = 2; read_flip_status(7, &st); ck(st.currentBuffer == 2, "status: the game's own buffer is left as it is");
    int e = 0; for (int i = 0; i < 100; i++) { finish(); flip(i % 3, 7); if (f_last.index != 9u + (uint32_t)((i + 1) % 3) || g_ups.src[f_last.index] != i % 3) e++; }
    ck(!e && f_alloc == 1 && f_reg == 1, "100 more flips: ring in order, no further memory or registration");
    finish(); for (int i = 0; i < 16; i++) flip(0, 7); uint32_t sq = g_ups.seq; flip(0, 7);
    ck(g_ups.seq == sq && same(), "16 passes not finished by the GPU: the 17th flip goes through untouched, no slot is reused"); finish();
    mkgame(40, 0); flip(0, 7); ck(same(), "no flip tail: untouched"); mkgame(0, 64); flip(2, 7);
    ck(f_last.count == 2 && f_last.s[1] / 4 > 64 && f_last.d[1] != game, "a last buffer that is only the tail is replaced"); mkgame(40, 64);
    flip(0, 8); ck(same(), "another VideoOut handle: untouched"); io(1, "80 3 0"); flip(0, 7); ck(same() && f_last.index == 0, "show 0: the display scaler, untouched");
    io(1, "50"); flip(0, 7); ck(!same() && g_ups.c100 == 50, "live sharpness"); g_bw = 1920; g_bh = 1080; g_pitch = 1920; flip(0, 7); ck(same(), "the game goes to 1080p: untouched"); g_bw = 1280; g_bh = 720; g_pitch = 1280;
    io(0, ""); flip(0, 7); ck(same() && f_alloc == 1, "flag removed: untouched"); return bad; }
"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    fg8 = (SRC / "fg8_table.h").read_text(encoding="utf-8").replace("\r\n", "\n")
    mini = ("#define GNM_T6_ALT_TILE_MODE_NEO (1u << 24)\nstatic int g_t_is_neo, g_t6_bit_override = -1; static uint64_t g_scan_lin_lo, g_scan_lin_hi;\n"
            + func(fg8, "static inline void make_t_ex(") + "\n" + func(fg8, "static inline void make_t(") + "\n")
    (OUT / "fg8_table_min.h").write_text(mini, encoding="utf-8")
    src = (PRE + MID + (SRC / "upscale.h").read_text(encoding="utf-8").replace("#pragma once", "")
           + func(MAIN_C, "static int32_t gnm_submit_and_flip_raw(").replace("&g_rs_gnm", "&g_rs_gnm")
           + "\n" + func(TB_H, "static int32_t read_flip_status(") + "\n" + TESTS)
    (OUT / "t.c").write_text(src, encoding="utf-8")
    r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-I", str(SRC), "-I", str(OUT),
                        "-emit-llvm", "-c", str(OUT / "t.c"), "-o", str(OUT / "t.bc")], capture_output=True, text=True)
    if r.returncode:
        sys.exit("compile failed\n" + r.stderr[-4000:])
    fails = 0
    for mode in "01234":
        r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(OUT / "t.bc"), mode], capture_output=True, text=True)
        print(r.stdout, end="")
        if r.returncode:
            print(f"mode {mode}: exit {r.returncode} {r.stderr[-500:]}")
            fails += 1
    # the wiring in main.c: one call site, behind the integer test
    ok = MAIN_C.count("ups_take(") == 1 and "if (__atomic_load_n(&g_ups.want, __ATOMIC_RELAXED) &&\n        ups_take(" in MAIN_C
    ok = ok and MAIN_C.count("ups_front_take(") == 1 and "if (g_ups.fn && ups_front_take(" in MAIN_C and MAIN_C.count("ups_front_register(") == 1 and MAIN_C.count("if (g_ups.fn) ups_front_vout(") == 1
    print("ok  " if ok else "FAIL", "main.c: one call site for each order, behind the flag")
    # a missed pass: the canvas asks before it takes the frame, and a frame it leaves out makes the next one cold
    cv = (SRC / "canvas_live.h").read_text(encoding="utf-8")
    i, j, k = cv.find("if (ups_missed(B)) return 0;"), cv.find("if (cv_pending_seq) {   /* the previous"), cv.find("|| cv_last_seq + 1u != seq ||")
    miss = cv.count("ups_missed(") == 1 and 0 < cv.find("static uint32_t canvas_build_locked(") < i < j < k and MAIN_C.count("#define UPS_MISS_GATE 1") == 1
    miss = miss and MAIN_C.find("#define UPS_MISS_GATE 1") < MAIN_C.find('#include "canvas_live.h"')
    print("ok  " if miss else "FAIL", "canvas_live.h: a buffer without our pass is left out before the frame is taken")
    ok = ok and miss
    sys.exit("FAILED" if fails or not ok else print("PASS"))


main()
