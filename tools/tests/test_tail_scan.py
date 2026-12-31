#!/usr/bin/env python3
"""TAILSCAN (classic/source/tail_scan.h, flag LOG_DIR/tail_scan, off without it): our picture behind the title's own display buffer.
The layouts seen: two 4K buffers 64 MB apart, two at 1080p 16 MB and 8 MB apart, a pooled or empty place behind them, 8 MB behind buffer 0 and
104 MB behind buffer 1. It is taken at the end of the block, only when it
and its twin are empty; the title writes to the twin later: generation ends and the place is not used again in this version.
ARENA (flag LOG_DIR/tail_arena, off without it): a pool title with all its direct memory in the one block with the display buffers. The layouts are those of
testers' logs of 2.38-beta2 (CUSA24899, 12824, 12529, 14650 on a Pro, 08308). The older checks run twice: with the flag and no pool, and without the flag in a
pool title. Neither may change one of them.
The classic order of main.c (TAILSCAN with ARENA in it, BORROW, SPARE) runs as it stands there: a PS4 Pro at 1080p with the linear scan-out
(CUSA14650, CUSA18886: 0x790000 behind buffer 0, a 0x800000 picture) gets the arena only where it would refuse, and not after a strike."""
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "tail_scan"


def read(n):
    return (SRC / n).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


HDR, MAIN = read("tail_scan.h"), read("main.c")
CL0 = "    if (!m && !g_canvas_mode && dm_avail(0x200000) < one && tail_on()) {"
CLASSIC = MAIN[MAIN.index(CL0):MAIN.index("#endif", MAIN.index(CL0))]   # TAILSCAN, BORROW, SPARE of safe_try_activate
T = r"""
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#define LOG_DIR "/d"
#define VCFG_TRACE_VERSION "9"
static int is_beta;
#define VCFG_IS_BETA is_beta
typedef struct { uint64_t start, end; int prot, type, flex, direct, pooled, committed; } MppVq;
static uint32_t g_flips = 9; static int g_st_fg_on;
static int bad, g_is_neo, g_np_mem = 1, g_ngame = 2, cv_fault, flag = 1, g_canvas_mode, g_mbuf_state = 1, g_mid1080 = 1; static uint64_t g_cv_np_scan = 7; static uint64_t g_buf[16]; static char g_title_id[16] = "CUSA00001", lost[128], logt[4096];
#define STAGE(...) do { size_t n = strlen(logt); snprintf(logt + n, sizeof(logt) - n, __VA_ARGS__); strcat(logt, "\n"); } while (0)
static uint64_t bs, step, tail_end, dirty[4]; static int tail_direct, tail_pooled, tail_prot, gone, one_block, heap_pooled; static uint64_t longer, block_end = 0x4040000000ull;
typedef struct { int complete; uint64_t pool_committed, direct; } MppWalk;
#define MPP_WALK_MAX 20000u
static int arena_flag, walk_ok = 1; static uint64_t pool, direct; static size_t stride = 0x800000;
static size_t scan_surface_stride(void) { return stride; }
static int mpp_ps4_vq(uint64_t v, MppVq *q)
{
    const uint64_t i = (v - 0x4000000000ull) / step, b = 0x4000000000ull + i * step;
    if (one_block && i >= 2 && v < block_end) { memset(q, 0, sizeof(*q)); q->start = 0x4000000000ull + step + bs; q->end = block_end; q->direct = 1; q->committed = 1; q->prot = 0x33; return 0; }
    if (i >= 2) return -1;
    q->type = 3; q->committed = 1;
    if (v < b + bs) { q->start = b; q->end = b + bs; q->direct = 1; q->prot = 0x33; return 0; }
    if (v >= b + tail_end || tail_end == bs) { q->start = b + step; q->end = b + step + bs; q->direct = 1; q->prot = 0x33; return 0; }   /* the next one, with a hole before it */
    if (one_block) { q->start = b + bs; q->end = i ? block_end : b + step; q->direct = 1; q->pooled = i && heap_pooled; q->prot = 0x33; return 0; }
    q->start = b + bs; q->end = b + tail_end + (i ? longer : 0); q->direct = tail_direct; q->pooled = tail_pooled; q->prot = tail_prot; return 0;
}
static void mpp_walk(int (*vq)(uint64_t, MppVq *), uint32_t most, MppWalk *o) { o->complete = walk_ok; o->pool_committed = pool; o->direct = direct; }
static int vcfg_probe_copy(void *d, const void *s, size_t n)
{
    const uint64_t a = (uint64_t)(uintptr_t)s; memset(d, 0, n);
    for (int i = 0; i < 4; i++) if (dirty[i] && a <= dirty[i] && dirty[i] < a + 0x1000) memset(d, 7, n);
    return !gone;
}
static int beta_default(const char *n) { (void)n; return is_beta; }
static int sceKernelOpen(const char *p, int f, int m) { return strstr(p, ".lost") ? (f || lost[0] ? 5 : -1) : strstr(p, "/tail_arena") ? (arena_flag ? 7 : -1) : flag ? 6 : -1; }
static int flag_fd_text(int fd, char *t, size_t c) { if (fd < 0) return 0; strcpy(t, fd == 5 ? lost : (fd == 7 ? arena_flag : flag) == 2 ? "0" : "1"); return 1; }
static long sceKernelWrite(int fd, const void *b, size_t n) { memcpy(lost, b, n); lost[n] = 0; return (long)n; }
static int sceKernelClose(int fd) { return 0; }
static int mark_holds(const char *t, const char *v) { const char *p = strstr(t, " v="); return p && !strncmp(p + 3, v, strlen(v)); }
#include "tail_scan.h"
static uint64_t T0;                                                     /* tail_io remembers when it looked last: each part begins later */
#define tail_io(x) tail_io(T0 + (x))
static void lay(uint64_t size, uint64_t st, uint64_t end) { bs = size; step = st; tail_end = end; tail_direct = 1; tail_pooled = gone = 0; tail_prot = 0x33; memset(dirty, 0, sizeof(dirty)); logt[0] = 0; g_buf[0] = 0x4000000000ull; g_buf[1] = g_buf[0] + st; }
#define CHECK(c) do { if (!(c)) { bad++; printf("FAIL line %d: %s\n%s", __LINE__, #c, logt); } } while (0)
#define FHD 0x7E9000ull
static void old(void)
{
    const uint64_t b1 = 0x4001000000ull;
    T0 += 5000000000ull; memset(&g_arena, 0, sizeof(g_arena)); g_tail_scan = 0; g_tail_stop = 0; g_ngame = 2; cv_fault = 0; is_beta = 0; flag = 1; g_canvas_mode = 0; g_mbuf_state = 1; g_mid1080 = 1; g_cv_np_scan = 7; lost[0] = 0; longer = 0; one_block = 0;
    lay(FHD, 0x1000000, 0x1000000); CHECK(tail_find(FHD) == b1 + 0x1000000 - 0x7F0000 && g_tail_twin == 0x4000000000ull + 0x1000000 - 0x7F0000 && g_tail_len == 0x7F0000);
    CHECK(tail_find(0x7F8000) == b1 + 0x800000);
    dirty[0] = b1 + FHD + 0x1000; dirty[1] = 0x4000000000ull + FHD + 0x20000; CHECK(tail_find(FHD) != 0);                /* the padding of the tiled picture */
    dirty[2] = 0x4000000000ull + 0xC00000; CHECK(!tail_find(FHD)); dirty[2] = b1 + 0xFFF000; CHECK(!tail_find(FHD));     /* either of them in use */
    lay(FHD, 0x800000, 0x800000); CHECK(!tail_find(FHD));                                                                /* 8 MB apart */
    lay(FHD, 0x1000000, FHD); CHECK(!tail_find(FHD)); CHECK(!tail_find(0x7E0000));                                                                    /* nothing behind it but addresses */
    lay(FHD, 0x1000000, 0x1000000); tail_pooled = 1; CHECK(!tail_find(FHD)); tail_pooled = 0; tail_direct = 0; CHECK(!tail_find(FHD)); tail_direct = 1; tail_prot = 3; CHECK(!tail_find(FHD));
    lay(FHD, 0x1000000, 0x1000000); gone = 1; CHECK(!tail_find(FHD)); gone = 0; g_ngame = 1; CHECK(!tail_find(FHD)); g_ngame = 2;   /* no twin */
    lay(0x1FA4000, 0x4000000, 0x4000000); CHECK(tail_find(0x1FA4000) == 0x4004000000ull + 0x4000000 - 0x1FB0000);
    CHECK(tail_on()); flag = 0; CHECK(!tail_on()); is_beta = 1; CHECK(tail_on()); flag = 2; CHECK(!tail_on()); is_beta = 0; CHECK(!tail_on()); flag = 1;
    /* 8.09 MB behind buffer 0, a large block behind buffer 1: taken one buffer distance behind buffer 1, never further back in the block */
    lay(FHD, 0x1000000, 0x1000000); one_block = 1; CHECK(tail_find(FHD) == b1 + 0x1000000 - 0x7F0000 && g_tail_twin == b1 - 0x7F0000 && strstr(logt, "..0x4040000000"));
    dirty[0] = b1 + 0x1000000; CHECK(tail_find(FHD) == b1 + 0x1000000 - 0x7F0000); dirty[0] = 0x403FFFF000ull; CHECK(tail_find(FHD) != 0);      /* the heap beyond is not ours to look at */
    dirty[0] = b1 + 0xC00000; CHECK(!tail_find(FHD)); dirty[0] = b1 + 0xFFF000; CHECK(!tail_find(FHD)); dirty[0] = b1 - 0x400000; CHECK(!tail_find(FHD));   /* either place in use */
    lay(FHD, 0x1000000, 0x1000000); heap_pooled = 1; CHECK(!tail_find(FHD)); heap_pooled = 0; CHECK(!tail_find(0x3F0000));                       /* the distance itself holds two pictures */
    { const uint64_t t = g_buf[0]; g_buf[0] = g_buf[1]; g_buf[1] = t; CHECK(tail_find(FHD) != 0 && g_tail_twin + tail_find(FHD) == 2 * b1 + 0x1000000 - 2 * 0x7F0000); }   /* the higher buffer is number 0 */
    lay(FHD, 0x1000000, 0x1000000); g_ngame = 1; CHECK(!tail_find(FHD)); g_ngame = 2; g_tail_scan = tail_find(FHD) != 0; CHECK(g_tail_scan);      /* no twin; and the watch */
    for (uint64_t t = 1; t < 40; t++) tail_io(10000000 + t * 1000000); CHECK(!cv_fault && g_tail_scan);
    dirty[1] = b1 - 0x400000; for (int i = 0; i < 16; i++) tail_io(60000000 + i * 1000000ull); CHECK(cv_fault == 1 && lost[0] && !g_tail_scan); cv_fault = 0; lost[0] = 0;
    lay(FHD, 0x800000, 0x800000); CHECK(!tail_find(FHD)); lay(FHD, 0x2000000, 0x2000000); CHECK(!tail_find(FHD)); one_block = 0;                /* no room, or room for two, behind buffer 0 */
    lay(FHD, 0x40000000, 0x40000000); CHECK(!tail_find(FHD));                                                                                 /* a large block behind each: the heap is behind them */
    {   /* three buffers: the large block behind the middle one, then behind the last one, and a gap of another size before it */
        MppVq b[3] = { { 0x1000000, 0x17E9000 }, { 0x2000000, 0x27E9000 }, { 0x9000000, 0x97E9000 } }, t[3] = { { 0x17E9000, 0x2000000 }, { 0x27E9000, 0x9000000 }, { 0x97E9000, 0xA000000 } };
        tail_cap(b, t, 3, 0x7F0000); CHECK(t[1].end == 0x9000000 && t[2].end == 0xA000000);
        b[2].start = 0x3000000; b[2].end = 0x37E9000; t[1].end = 0x3000000; t[2].start = 0x37E9000; tail_cap(b, t, 3, 0x7F0000); CHECK(t[2].end == 0x4000000);
        t[2].end = 0xA000000; t[1].end = 0x2FF0000; tail_cap(b, t, 3, 0x7F0000); CHECK(t[2].end == 0xA000000);
    }
    lay(FHD, 0x1000000, 0x1000000); longer = 0x20000; CHECK(!tail_find(FHD)); longer = 0;                                /* not alike */
    lay(FHD, 0x1000000, 0x1000000); g_tail_scan = tail_find(FHD) != 0; for (uint64_t t = 1; t < 100; t++) tail_io(t * 1000000); CHECK(!cv_fault && !lost[0] && tail_on());
    dirty[0] = b1 + 0xC00000; for (int i = 0; i < 20; i++) tail_io(200000000 + i * 1000000ull); CHECK(!cv_fault);                                                      /* our own picture */
    dirty[1] = 0x4000000000ull + 0xC00000; for (int i = 0; i < 16; i++) tail_io(300000000 + i * 1000000ull); CHECK(cv_fault == 1 && lost[0] && !tail_on() && !g_tail_scan);
    strcpy(lost, "old v=8\n"); CHECK(tail_on()); lost[0] = 0;
    cv_fault = 0; lay(FHD, 0x1000000, 0x1000000); g_tail_scan = tail_find(FHD) != 0; g_buf[0] += 0x40000000; tail_io(400000000); CHECK(cv_fault == 1 && !lost[0] && !g_tail_scan);   /* other buffers */
    g_mbuf_state = 1; g_canvas_mode = 1; tail_flip(); CHECK(g_mbuf_state == 1);                      /* a canvas start: cv_fault stops it */
    g_canvas_mode = 0; tail_flip(); CHECK(g_mbuf_state == -1 && !g_mid1080); g_mbuf_state = 1; tail_flip(); CHECK(g_mbuf_state == -1);   /* classic, also after a new set-up */
    g_cv_np_scan = 8; g_mbuf_state = 1; tail_flip(); CHECK(g_mbuf_state == 1);                       /* a picture elsewhere is not touched */
}
#define MB 0x100000ull
static void fresh(void) { memset(&g_arena, 0, sizeof(g_arena)); g_tail_scan = 0; g_tail_stop = 0; cv_fault = 0; lost[0] = 0; g_mbuf_state = 1; g_canvas_mode = 0; g_np_mem = 1; flag = 1; arena_flag = 1; walk_ok = 1; memset(dirty, 0, sizeof(dirty)); gone = 0; logt[0] = 0; }
/* two buffers st apart in one block of mb megabytes, all the direct memory there is */
static void block(uint64_t size, uint64_t st, uint64_t mb) { lay(size, st, st); one_block = 1; heap_pooled = 0; block_end = 0x4000000000ull + mb * MB; pool = 800 * MB; direct = mb * MB; g_ngame = 2; fresh(); }
static uint64_t take(size_t one) { const uint64_t a = tail_find(one); if (a) { g_tail_scan = 1; g_cv_np_scan = a; } return a; }
static void arena(void)
{
    const uint64_t base = 0x4000000000ull, b1 = base + 0x800000, end = b1 + FHD, at = ((end + 64 * MB) & ~0xFFFFull) - 0x10000 - 0x800000;
    T0 += 5000000000ull;
    /* CUSA24899 and most of them: 8 MB apart, 112 MB behind the last one */
    block(FHD, 0x800000, 128); CHECK(take(0x800000) == at && g_tail_twin >= end + MB && g_tail_twin + g_tail_len == at && at + 0x810000 <= end + 64 * MB);
    block(FHD, 0x800000, 512); CHECK(take(0x800000) == at);                                                          /* CUSA37321 */
    block(FHD, 0x800000, 64); CHECK(take(0x800000) == base + 64 * MB - 0x810000);                                    /* CUSA12824 */
    block(0x7EC000, 0x800000, 16); CHECK(!take(0x800000) && strstr(logt, "no room"));                                /* CUSA12529: full */
    block(0x870000, 0x1000000, 128); CHECK(take(0x900000) && g_tail_twin >= base + 0x1870000);                       /* CUSA14650 on a Pro */
    block(0x1FA4000, 0x2000000, 512); CHECK(take(0x2000000) != 0);                                                   /* CUSA37321 on a Pro, 4K */
    { const uint64_t fit = ((end + MB + 0xFFFF) & ~0xFFFFull) + 0x820000;                                            /* the smallest that does, and 64 KB less */
      block(FHD, 0x800000, 128); block_end = fit; direct = fit - base; CHECK(take(0x800000) == fit - 0x810000);
      block(FHD, 0x800000, 128); block_end = fit - 0x10000; direct = block_end - base; CHECK(!take(0x800000) && strstr(logt, "no room")); }
    /* off, and what is no arena */
    block(FHD, 0x800000, 128); arena_flag = 0; is_beta = 0; CHECK(!take(0x800000) && !strstr(logt, "arena")); is_beta = 1; CHECK(take(0x800000) == at);
    block(FHD, 0x800000, 128); arena_flag = 2; CHECK(!take(0x800000) && !strstr(logt, "arena"));
    block(FHD, 0x800000, 128); pool = 0; CHECK(!take(0x800000) && strstr(logt, "no kernel pool"));
    block(FHD, 0x800000, 128); direct = 2286 * MB; CHECK(!take(0x800000) && strstr(logt, "other direct memory"));    /* CUSA08308: a heap */
    block(FHD, 0x800000, 128); direct += MB; CHECK(!take(0x800000)); direct--; CHECK(take(0x800000)); direct = 127 * MB; CHECK(!take(0x800000));
    block(FHD, 0x800000, 128); walk_ok = 0; CHECK(!take(0x800000)); walk_ok = 1; g_ngame = 1; CHECK(!take(0x800000)); g_ngame = 2; heap_pooled = 1; CHECK(!take(0x800000));
    /* the watch of the io thread: a line on a change only, every 5 s, our own pages do not count once pictures are generated, at most 40 lines */
    { uint64_t t = 1000000000000ull; int n = 0;
      #define WATCH() (logt[0] = 0, arena_watch(t += 5000001ull), strstr(logt, "arena watch") != NULL)
      block(FHD, 0x800000, 128); CHECK(!WATCH()); take(0x800000); CHECK(WATCH() && strstr(logt, "in it 0 of")); CHECK(!WATCH());
      dirty[0] = at + 0x5000; CHECK(WATCH() && strstr(logt, "in it 1 of")); g_st_fg_on = 1; CHECK(WATCH() && strstr(logt, "in it not looked at")); g_st_fg_on = 0;
      dirty[0] = at + 0x800000; CHECK(WATCH() && strstr(logt, "behind it")); logt[0] = 0; dirty[0] = 0; arena_watch(t + 1u); CHECK(!logt[0] && !cv_fault);
      for (int i = 0; i < 100; i++) { dirty[0] = i & 1 ? at + 0x800000 : 0; n += WATCH(); } CHECK(n == 36); }
    /* something lies there: in the picture, at its edges, between the buffer and it */
    { const uint64_t d[] = { at, at + 0x7FF000, at + 0x123000, at - 0x10000, at - 0x1000, at + 0x800000, at + 0x80F000, at - 0x400000 };
      for (int i = 0; i < 8; i++) { block(FHD, 0x800000, 128); dirty[0] = d[i]; CHECK(!take(0x800000) && strstr(logt, "the title uses it")); } }
    block(FHD, 0x800000, 128); dirty[0] = end + 0x50000; CHECK(take(0x800000));                                      /* what belongs to the last buffer */
    block(FHD, 0x800000, 128); gone = 1; CHECK(!take(0x800000));
    /* in use: our own picture is no reason, each edge ends it in the same flip, on both paths; then the file, once */
    block(FHD, 0x800000, 128); take(0x800000); dirty[0] = at + 0x5000; dirty[1] = at + 0x7FF000;
    for (int i = 0; i < 40; i++) { tail_flip(); tail_io(1000000000ull + i * 1000000ull); } CHECK(!cv_fault && g_mbuf_state == 1 && g_tail_scan && !lost[0]);
    { const uint64_t d[] = { at - 0x10000, at - 0x1000, at + 0x800000, at + 0x80F000 };
      for (int i = 0; i < 4; i++) for (int cv = 0; cv < 2; cv++) {
          block(FHD, 0x800000, 128); take(0x800000); g_canvas_mode = cv; tail_flip(); CHECK(!cv_fault && g_mbuf_state == 1);
          dirty[0] = d[i]; tail_flip(); CHECK(cv_fault == 1 && g_mbuf_state == (cv ? 1 : -1) && !lost[0] && g_tail_scan);
          tail_io(1); CHECK(lost[0] && !g_tail_scan && !tail_on()); lost[0] = 0; tail_io(2); CHECK(!lost[0]); } }
    block(FHD, 0x800000, 128); take(0x800000); gone = 1; tail_flip(); CHECK(cv_fault == 1);                          /* given back by the title */
    /* a page between the buffer and the picture that the set-up did not look at: within 16 looks */
    block(FHD, 0x800000, 128); take(0x800000); dirty[0] = g_tail_twin + 0x103000; tail_flip(); CHECK(!cv_fault);
    for (int i = 0; i < 16; i++) tail_io(2000000000ull + i * 1000000ull); CHECK(cv_fault == 1 && lost[0] && strstr(logt, "between its last display buffer"));
    /* the title shows a buffer on our place: the same flip. One elsewhere: not the arena's business */
    block(FHD, 0x800000, 128); take(0x800000); g_buf[1] = at - 0x700000; tail_flip(); CHECK(cv_fault == 1);
    block(FHD, 0x800000, 128); take(0x800000); g_buf[1] = at - 0x1000000; tail_flip(); CHECK(!cv_fault);
    /* the line for the logs: with the flag off too, and nothing but the line */
    block(FHD, 0x800000, 128); arena_flag = 0; arena_note(); CHECK(strstr(logt, "arena: would take 0x40047d0000 (free 2957 of 2957 looked at") && !cv_fault && !lost[0] && !g_tail_scan && !g_arena.p.len && !g_tail_stop && g_mbuf_state == 1);
    dirty[0] = at + 0x3000; logt[0] = 0; arena_note(); CHECK(strstr(logt, "(free 2956 of 2957") && strstr(logt, "first in use 0x40047d3000"));
    pool = 0; logt[0] = 0; arena_note(); CHECK(strstr(logt, "would take nothing: the title has no kernel pool (pooled 0 MB, direct 128 MB)"));
    block(FHD, 0x800000, 128); take(0x800000); logt[0] = 0; arena_note(); CHECK(!logt[0]);                           /* not over our own picture */
}
/* the classic order after mid1080 (main.c, safe_try_activate), its text as it is there: TAILSCAN (ARENA in it), BORROW, SPARE */
static int g_scan_lin, g_cv_720, g_mem_tight, br_calls, spare_calls; static size_t dm_free;
enum { MEM_BORROW = 1 };
static size_t dm_avail(size_t al) { (void)al; return dm_free; }
static int mem_on(int k) { (void)k; return 1; }
static uint64_t br_find(size_t one) { (void)one; br_calls++; return 0; }
static uint64_t spare_find(size_t one) { (void)one; spare_calls++; return 0; }
static uint64_t classic_pick(size_t one)   /* 0 = the start refuses with NO DISPLAY MEM */
{
    uint8_t *m = NULL; int nm = 0;
    g_tail_scan = 0; g_np_mem = 0; g_cv_np_scan = 0; br_calls = spare_calls = 0;
/*CLASSIC*/
    (void)nm; (void)spare;
    return (uint64_t)(uintptr_t)m;
}
static void classic(void)
{
    const uint64_t base = 0x4000000000ull, b1 = base + 0x1000000;
    uint64_t a;
    T0 += 5000000000ull; is_beta = 1; dm_free = 0;
    /* a Pro at 1080p, linear scan-out (CUSA14650, CUSA18886): 16 MB apart in a 128 MB block, 0x790000 behind buffer 0, less than the 0x800000 picture */
    g_is_neo = 1; g_scan_lin = 1;
    block(0x870000, 0x1000000, 128); a = classic_pick(0x800000);
    CHECK(a && a == g_arena.p.at && g_arena.p.len == 0x800000 && !(a & 0xFFFF) && a >= b1 + 0x870000 + MB && a + 0x810000 <= base + 128 * MB);
    CHECK(g_tail_scan && g_np_mem && g_cv_np_scan == a && strstr(logt, "TAILSCAN buffer 0") && strstr(logt, "-> 0x0 no room") && !br_calls && !spare_calls);
    /* struck: a crash or a refusal of this version, the title in the place, the flag off -> the start refuses as before */
    block(0x870000, 0x1000000, 128); strcpy(lost, "a crash v=9\n"); CHECK(!classic_pick(0x800000) && !g_tail_scan && !g_np_mem && !g_arena.p.len && !br_calls && spare_calls == 1);
    block(0x870000, 0x1000000, 128); dirty[0] = base + 0x5000000; CHECK(!classic_pick(0x800000) && !g_tail_scan && strstr(logt, "the title uses it"));
    block(0x870000, 0x1000000, 128); arena_flag = 2; CHECK(!classic_pick(0x800000) && !g_tail_scan && !strstr(logt, "arena"));
    /* the last resort only: with DirectMemory for the picture neither is asked; a place behind the twin comes before the arena */
    block(0x870000, 0x1000000, 128); dm_free = 0x800000; CHECK(!classic_pick(0x800000) && !strstr(logt, "TAILSCAN") && !g_arena.p.len); dm_free = 0;
    lay(FHD, 0x1000000, 0x1000000); one_block = 0; fresh(); CHECK(classic_pick(0x800000) == b1 + 0x800000 && !g_arena.p.len && g_tail_scan);
    /* the tiled scan-out of a Pro (0x900000) as before */
    g_scan_lin = 0; block(0x870000, 0x1000000, 128); a = classic_pick(0x900000); CHECK(a && a == g_arena.p.at && g_arena.p.len == 0x900000);
    /* a base console: unchanged, BORROW after it where there is no arena */
    g_is_neo = 0; g_scan_lin = 0;
    block(FHD, 0x800000, 128); a = classic_pick(0x800000); CHECK(a == ((base + 0x800000 + FHD + 64 * MB) & ~0xFFFFull) - 0x10000 - 0x800000 && g_tail_scan && !br_calls);
    block(FHD, 0x800000, 128); pool = 0; CHECK(!classic_pick(0x800000) && br_calls == 1 && spare_calls == 1);
    block(FHD, 0x800000, 128); strcpy(lost, "a crash v=9\n"); CHECK(!classic_pick(0x800000) && !g_tail_scan && br_calls == 1);
}
int main(void)
{
    arena_flag = 1; pool = 0; direct = 128 * MB; old();                    /* the flag, and a heap: as before it */
    arena_flag = 0; pool = 800 * MB; old();                                /* an arena without the flag: as before it */
    arena();
    classic();
    printf("%d failures\n", bad);
    return bad != 0;
}
"""


def run(name, hdr, classic=CLASSIC):
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "tail_scan.h").write_text(hdr, encoding="utf-8")
    c, bc = d / "t.c", d / "t.bc"
    c.write_text(T.replace("/*CLASSIC*/", classic), encoding="utf-8", newline="\n")
    subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-w", "-I", str(d), "-emit-llvm", "-c", str(c), "-o", str(bc)], check=True)
    try:
        r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return 3, "no end within 60 s"
    return r.returncode, r.stdout[-1500:] + r.stderr[-300:]


def main() -> int:
    rc, out = run("t", HDR)
    print(out)
    fail = rc != 0
    for name, a, b in (("start", "(t->end - need) & ~(TAIL_GRID - 1u)", "(t->start + TAIL_GRID - 1u) & ~(TAIL_GRID - 1u)"), ("pooled", "t->pooled || ", ""), ("direct", "!t->direct || ", ""),
                       ("prot", "(t->prot & 0x30) != 0x30 || ", ""), ("hole", "t->start != b->end || ", ""), ("used", "if (u || (span", "if ((span"), ("twin", "if (twin < 0) return 0;", ""),
                       ("watch", "tail_used(g_tail_twin, g_tail_len, turn++ & 15u, 16u)", "0"), ("block", " || t->end - t->start >= 2u * need", ""), ("cap", "    tail_cap(vb, vt, 8, len);", ""), ("touch", "t[lo].end != b[hi].start || ", ""), ("beyond", "t[hi].end = end;", ";"),
                       ("alike", " || (span && t.end - b.start != span)", ""), ("moved", "if (g_buf[0] != g_tail_buf0) {", "if (0) {"), ("ar_pool", "if (!pool) return", "if (0) return"), ("ar_direct", "direct - block >= ARENA_OTHER", "0"), ("ar_look", "e->end - e->start > ARENA_LOOK ?", "0 ?"),
                       ("ar_room", "end < o->lo + 2u * TAIL_GRID", "end < o->lo + 3u * TAIL_GRID"), ("ar_used", "if (s.free != s.looked) return 0;", ""), ("ar_flag", "if (twin < 0 && arena_on())", "if (twin < 0)"),
                       ("ar_flip", "if (a) { g_arena.hit = a; tail_native(); }", ""), ("ar_edge", "tail_used(p->at + p->len + off[i], 0x1000u, 0, 1)", "0"), ("ar_buf", "g_buf[i] != g_arena.buf[i] && ", "0 && "),
                       ("ar_file", 'tail_lost("the title uses the end of its display memory");', ""), ("ar_note", "if (g_tail_scan) return;   // a picture", "// a picture"), ("ar_walk", "w->complete ? ", "1 ? "),
                       ("lost", "return !(flag_fd_text(sceKernelOpen(p, 0, 0), t, sizeof(t)) && mark_holds(t, VCFG_TRACE_VERSION));", "return 1;")):
        assert HDR.count(a) == 1, name
        rc, out = run("m_" + name, HDR.replace(a, b))
        if rc != 1:
            print(f"FAIL: the copy without \"{name}\" gives {rc}\n{out}")
            fail = True
    for name, a, b in (("cl_linear", CL0, CL0.replace("!g_canvas_mode && ", "!g_canvas_mode && !g_scan_lin && ")), ("cl_pro", CL0, CL0.replace("!g_canvas_mode && ", "!g_canvas_mode && !g_is_neo && ")),
                       ("cl_last", "dm_avail(0x200000) < one && tail_on()", "tail_on()")):
        assert CLASSIC.count(a) == 1, name
        rc, out = run("m_" + name, HDR, CLASSIC.replace(a, b))
        if rc != 1:
            print(f"FAIL: the classic order with \"{name}\" changed gives {rc}\n{out}")
            fail = True
    for ok, what in ((re.search(r"g_np_mem = 1;", MAIN) and "g_cv_np_scan = t; g_tail_scan = 1;" in MAIN, "taken as a picture that is not ours to release"),
                     ("if (g_tail_scan) { g_tail_scan = 0; tail_lost(" in MAIN, "a refusal costs this title only"),
                     (MAIN.index("if (!m && !g_canvas_mode && dm_avail(0x200000) < one && tail_on()) {") < MAIN.index('safe_refuse("NO DISPLAY MEM");'), "the classic path asks before it refuses"),
                     ("!in.have_reserve && !g_is_neo && one != CV_720_SURFACE && tail_on()" in MAIN, "the canvas on a base console only"),
                     ("tail_io(sceKernelGetProcessTime());" in MAIN, "the twin is watched"),
                     (MAIN.count("tail_flip();") == 2, "both flip hooks stop a classic start"),
                     (read("mempool_probe.h").count("        arena_note();\n") == 1, "the line for the logs, at each look at the pool"),
                     (MAIN.index("tail_find(one) : 0;") < MAIN.index("form = np_fit_scan(pl, &in, va, size, one);"), "before the pool scan-out"),
                     (not re.search(r"Munmap|ReleaseDirect|memset\(\(void|MapDirect", HDR), "the title's memory is never changed or given back")):
        if not ok:
            print("FAIL: wiring:", what)
            fail = True
    print("test_tail_scan:", "FAIL" if fail else "OK")
    return fail


if __name__ == "__main__":
    sys.exit(main())
