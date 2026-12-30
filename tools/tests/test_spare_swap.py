#!/usr/bin/env python3
"""spare_swap.h: the title gets other memory instead of the piece that holds our picture. Runs the real spare.h and spare_swap.h
against a model of DirectMemory with pages of 128 KB: every page has a content, and what the title reads through its mappings is
compared with what it would read without the swap. First single cases, then threads that map, map a second time, unmap, ask and
release at random while the worker moves our picture.
"""
import pathlib
import re
import subprocess
import sys

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "spare_swap"


def read(n):
    return (SRC / n).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


MAIN, HOOKS = read("main.c"), read("debug_hooks.h")
T = r"""
#define _GNU_SOURCE
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdarg.h>
#include <stdlib.h>
#include <pthread.h>
#include <time.h>
#include <unistd.h>
#include <sys/types.h>
#define off_t int64_t             // 32 bits on Windows
#define LOG_DIR "/d"
#define VCFG_TRACE_VERSION "2.38-beta5"
#define MPP_WALK_MAX 200000u
#define FASTER 20u   // the clock of the model
static pthread_mutex_t km = PTHREAD_MUTEX_INITIALIZER, lm = PTHREAD_MUTEX_INITIALIZER;
static char said[1 << 16];
static void lg(const char *f, ...) { pthread_mutex_lock(&lm); va_list a; va_start(a, f); size_t n = strlen(said); if (n < sizeof(said) - 500) vsnprintf(said + n, sizeof(said) - n, f, a); va_end(a); pthread_mutex_unlock(&lm); }
#define STAGE(...) lg(__VA_ARGS__)
static int bad;
#define CHECK(c) do { if (!(c)) { if (__atomic_add_fetch(&bad, 1, __ATOMIC_RELAXED) < 12) printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)
#define PG 0x20000ull
#define GP 16u                    // pages in a granule
#define NG 1024u                  // granules
#define NP (NG * GP)
#define VP 90000u                 // pages of address space
#define VA0 0x200000000ull
static int32_t vmap[VP];          // page of memory, -1 nothing, -2 reserved
static uint32_t vid[VP], ids;     // the mapping call it came from
static uint32_t content[NP];
static uint8_t gone[NP];          // released
static int64_t ours = -1;         // first page of our picture while it is mapped
static uint64_t dm_size = NP * PG;
static int fail_at, kcalls;       // the n-th entry from now fails
static int take_null;             // the kernel chooses an address for an entry without one
static int32_t v_ok(uint64_t v) { return v >= VA0 && v < VA0 + VP * PG; }
static uint64_t g_buf[16] = { 0x1000 };
static int g_mbuf_state, g_mid1080, g_mbase = 15, g_ext_attr_slot = -1, g_nbuf, g_ext_nm = 1, g_handle = 7, g_np_mem, g_shave_n;
static uint64_t g_cv_np_scan;
static void *g_ext_va[8];
typedef struct { int x; } VoAttr; static VoAttr g_ext_attr;
typedef struct { int32_t currentBuffer; } VoFlipStatus;
static int32_t read_flip_status(int32_t h, VoFlipStatus *s) { (void)h; s->currentBuffer = 0; return 0; }
static void pyr_cache_invalidate(void) {}
static int g_batch_map_hooked = 1, g_batch_map2_hooked = 1, g_map2_dm_hooked = 1, g_rel_dm_hooked = 1, g_crel_dm_hooked = 1, g_dm_hooks = 1, g_vquery_hooked;
static struct { void *StubPtr; } Detour_sceKernelVirtualQuery;
typedef struct { void *unk01, *unk02; off_t offset; int unk04, unk05; unsigned isFlexibleMemory:1, isDirectMemory:1, isPooledMemory:1, isCommitted:1; } OrbisKernelVirtualQueryInfo;
typedef struct { uint64_t start, end; int prot, type, flex, direct, pooled, committed; } MppVq;
typedef struct { int32_t a, b, c, d; } MppStats;
typedef int32_t (*MppStatsFn)(MppStats *, size_t);
typedef struct { void *start; off_t offset; size_t length; uint8_t protection, type; int16_t reserved; int32_t operation; } OrbisBatchMapEntry;
static const char g_title_id[] = "CUSA00001";
static char marks[256]; static const char *sw_flag = "1";
static int beta_default(const char *n) { return !strcmp(n, "spare"); }   // spare_swap has to be asked for
static int sceKernelOpen(const char *p, int f, int m) { (void)m; if (f) { strncat(marks, p, 100); return 5; } if (!strcmp(p, "/d/spare_swap")) return sw_flag ? 3 : -1; return -1; }
static long sceKernelWrite(int fd, const void *b, size_t n) { (void)fd; (void)b; return (long)n; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
static int mark_holds(const char *t, const char *v) { return strstr(t, v) != NULL; }
static int flag_fd_text(int fd, char *t, size_t c) { (void)c; if (fd < 0) return 0; strcpy(t, sw_flag); return 1; }
static uint64_t passed;           // time that the model lets go by
static uint64_t sceKernelGetProcessTime(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return ((uint64_t)t.tv_sec * 1000000u + (uint64_t)t.tv_nsec / 1000u) * FASTER + __atomic_load_n(&passed, __ATOMIC_RELAXED); }
static int slow_title; static uint32_t *title_turns;   /* a slow title: its turn goes on once in 50 looks of the call that waits, whatever a sleep of the host takes */
static int sceKernelUsleep(unsigned u) { static uint32_t n; usleep(u / FASTER + 1u); if (__atomic_load_n(&slow_title, __ATOMIC_ACQUIRE) && ++n % 50u == 0) __atomic_add_fetch(title_turns, 1u, __ATOMIC_RELAXED); return 0; }
static size_t sceKernelGetDirectMemorySize(void) { return dm_size; }
static __thread int own; static __thread int my_tid; static int tids;
static int scePthreadGetthreadid(void) { if (!my_tid) my_tid = __atomic_add_fetch(&tids, 1, __ATOMIC_RELAXED); return my_tid; }
static void own_alloc_inc(void) { own++; }
static void own_alloc_dec(void) { own--; }
static int own_alloc_now(void) { return own; }
static int fg_gpu_done(void) { return 1; }
static int mpp_ps4_vq(uint64_t v, MppVq *q) { (void)v; q->direct = 1; q->type = 3; return 0; }
static int32_t sceKernelDirectMemoryQuery(off_t p, int fl, void *o, size_t n)
{
    (void)fl; (void)n;
    pthread_mutex_lock(&km);
    uint64_t i = (uint64_t)p / PG, e;
    while (i < NP && gone[i]) i++;
    for (e = i; e < NP && !gone[e]; e++) {}
    pthread_mutex_unlock(&km);
    if (i >= NP) return (int32_t)0x8002000D;
    uint64_t *q = o; q[0] = i * PG; q[1] = e * PG; ((int32_t *)o)[4] = 3;
    return 0;
}
static void (*meanwhile)(void);  // what the title does at the end of a walk, once
static uint64_t gone_f; static void come_back(void) { gone[gone_f] = 0; }
static void (*at_look)(void);    // what it does right before one address is looked up, once
static int mun_fail;             // this many calls of munmap fail
static int32_t sceKernelVirtualQuery(const void *a, int fl, OrbisKernelVirtualQueryInfo *v, size_t n)
{
    (void)n;
    void (*g)(void) = at_look;
    if (!(fl & 1) && g) { at_look = NULL; g(); }
    uint64_t va = (uint64_t)(uintptr_t)a, i = va < VA0 ? 0 : (va - VA0) / PG;
    pthread_mutex_lock(&km);
    if (fl & 1) while (i < VP && vmap[i] == -1) i++;
    if (i >= VP || (va < VA0 && !(fl & 1)) || vmap[i] == -1) {
        pthread_mutex_unlock(&km);
        void (*f)(void) = meanwhile;
        if ((fl & 1) && f) { meanwhile = NULL; f(); }
        return (int32_t)0x8002000D;
    }
    uint64_t s = i, e = i + 1u;
#define ONE_RUN(x) (vid[x] == vid[(x) - 1u] && (vmap[x] == vmap[(x) - 1u] + 1 || vmap[x] == -2) && vmap[(x) - 1u] != -1)
    while (s && ONE_RUN(s)) s--;
    while (e < VP && ONE_RUN(e)) e++;
    v->unk01 = (void *)(uintptr_t)(VA0 + s * PG); v->unk02 = (void *)(uintptr_t)(VA0 + e * PG);
    v->isDirectMemory = vmap[i] >= 0; v->isPooledMemory = 0; v->offset = vmap[i] >= 0 ? (off_t)((uint64_t)vmap[s] * PG) : 0; v->unk04 = 0x33; v->unk05 = 3;
    pthread_mutex_unlock(&km);
    return 0;
}
static int32_t k_map(uint64_t va, uint64_t len, uint64_t phys)   // the kernel, for the title
{
    int32_t r = 0;
    pthread_mutex_lock(&km);
    kcalls++;
    if (fail_at && !--fail_at) r = (int32_t)0x8002000C;
    if (!r && (!v_ok(va) || va % PG || phys % PG || len % PG || !len || phys >= dm_size || phys + len > dm_size)) r = (int32_t)0x80020016;
    for (uint64_t p = phys / PG; !r && p < (phys + len) / PG; p++) {
        if (ours >= 0 && p >= (uint64_t)ours && p < (uint64_t)ours + 16u * GP) r = (int32_t)0x80020010;
        if (gone[p]) r = (int32_t)0x8002000D;
    }
    if (!r) { ids++; for (uint64_t i = 0; i < len / PG; i++) { vmap[(va - VA0) / PG + i] = (int32_t)(phys / PG + i); vid[(va - VA0) / PG + i] = ids; } }
    pthread_mutex_unlock(&km);
    return r;
}
static uint8_t pic[0x2400000];
#define PICTURE ((uint8_t *)(((uintptr_t)pic + 0x1fffffu) & ~(uintptr_t)0x1fffff))
static int sceKernelMunmap(void *a, size_t n)
{
    pthread_mutex_lock(&km);
    if (mun_fail && mun_fail--) { pthread_mutex_unlock(&km); return (int32_t)0x80020016; }
    if ((uint8_t *)a == PICTURE) ours = -1;
    else for (uint64_t i = 0; i < n / PG; i++) vmap[((uint64_t)(uintptr_t)a - VA0) / PG + i] = -1;
    pthread_mutex_unlock(&km);
    return 0;
}
static uint64_t next_va = VA0 + 40000ull * PG;
static int32_t reserve(void **a, size_t n, int fl, size_t align)
{
    (void)fl;
    pthread_mutex_lock(&km);
    uint64_t v = next_va = (next_va + align - 1u) / align * align;
    next_va += n;
    if (next_va >= VA0 + 65000ull * PG) { v = next_va = VA0 + 40000ull * PG; next_va += n; }
    ids++;
    for (uint64_t i = 0; i < n / PG; i++) { vmap[(v - VA0) / PG + i] = -2; vid[(v - VA0) / PG + i] = ids; }
    pthread_mutex_unlock(&km);
    *a = (void *)(uintptr_t)v;
    return 0;
}
static int32_t stats(MppStats *s, size_t n) { memset(s, 0, n); return 0; }
static int sceKernelDlsym(int h, const char *n, void **f) { (void)h; *f = !strcmp(n, "sceKernelReserveVirtualRange") ? (void *)reserve : (void *)stats; return 0; }
static int regs, takes_over;
static int sceKernelMapDirectMemory(void **a, size_t n, int prot, int fl, off_t p, size_t align)   // our picture
{
    (void)prot; (void)fl; (void)align;
    int r = 0;
    pthread_mutex_lock(&km);
    if (own != 1 || n != 16u * 0x200000u) { __atomic_add_fetch(&bad, 1, __ATOMIC_RELAXED); printf("FAIL: map call\n"); }
    const int32_t s = (int32_t)((uint64_t)p / PG);
    for (uint32_t i = 0; i < VP; i++) if (vmap[i] >= s && vmap[i] < s + (int32_t)(16u * GP)) { r = (int32_t)0x80020010; takes_over++; break; }
    if (!r) ours = s;
    pthread_mutex_unlock(&km);
    *a = PICTURE;
    return r;
}
static int32_t sceVideoOutUnregisterBuffers(int32_t h, int32_t slot) { (void)h; (void)slot; return 0; }
static int32_t reg(int32_t h, int32_t i, void *const *a, int32_t n, const VoAttr *t) { (void)h; (void)i; (void)a; (void)n; (void)t; regs++; return 3; }
#define HOOK_CONTINUE(f, t, ...) reg(__VA_ARGS__)
static void spare_game_mem(uint64_t phys, uint64_t len, int release);
static void (*between)(void);
static int spare_call(int ours);
static void spare_call_end(int *on);
static __thread int nest;         // the kernel library calls a hooked function inside a call
static int32_t title_rel(uint64_t phys, uint64_t len);
@GLUE@
static int32_t call_orig_batch_map(void *en, int num, int *out, int flags, int bm2)
{
    if (SPARE_SWAP_ON()) return SPARE_SWAP_BATCH(en, num, out, flags, bm2);
    OrbisBatchMapEntry *e = en;
    int i = 0; int32_t r = 0;
    if (!e || num <= 0) r = (int32_t)0x80020016;
    for (; r == 0 && i < num; i++) {
        if (take_null && !e[i].start) { take_null = 0; e[i].start = (void *)(VA0 + 7u * PG); }
        if (e[i].operation == 0) r = k_map((uint64_t)(uintptr_t)e[i].start, e[i].length, (uint64_t)e[i].offset);
        else if (e[i].operation == 1) sceKernelMunmap(e[i].start, e[i].length);
        else if (e[i].operation > 4) r = (int32_t)0x80020016;
        if (r) break;
    }
    if (out) *out = i;
    return r;
}
static int32_t call_orig_map(void **a, size_t len, int type, int prot, int flags, long phys, size_t align, const char *name, int kind)
{
    if (SPARE_SWAP_ON()) return SPARE_SWAP_MAP(a, len, type, prot, flags, phys, align, name, kind);
    if (!nest && (flags & 0x10)) { nest = 1; const int32_t q = call_orig_map(a, len, type, prot, flags, phys, align, name, kind); nest = 0; return q; }
    void *v = *a;
    if (!(flags & 0x10)) { const int32_t q = reserve(&v, len, 0, align ? align : PG); if (q) return q; }
    const int32_t r = k_map((uint64_t)(uintptr_t)v, len, (uint64_t)phys);
    if (r == 0) *a = v;
    return r;
}
static int32_t handle_release_dm_common(off_t start, size_t len, int is_checked, void *caller)
{
    (void)caller;
    SPARE_CALL(own_alloc_now());
    if (!own_alloc_now()) SPARE_GAME_REL(start, len);
    SPARE_SWAP_REL(start, len, is_checked);
    pthread_mutex_lock(&km);
    int32_t r = 0;
    const int32_t s = (int32_t)((uint64_t)start / PG), e = s + (int32_t)(len / PG);
    if (ours >= 0 && s < ours + (int32_t)(16u * GP) && e > ours) { __atomic_add_fetch(&bad, 1, __ATOMIC_RELAXED); printf("FAIL: our picture's memory is released\n"); }
    if (is_checked) for (int32_t p = s; p < e; p++) if (p < 0 || p >= (int32_t)NP || gone[p]) { pthread_mutex_unlock(&km); return (int32_t)0x80020002; }   // all or nothing
    for (uint32_t i = 0; i < VP; i++) if (vmap[i] >= s && vmap[i] < e) vmap[i] = -1;   // as the kernel: the mappings go as well
    for (int32_t p = s; p < e; p++) { if (gone[p]) r = (int32_t)0x80020002; gone[p] = 1; }
    pthread_mutex_unlock(&km);
    return r;
}
static int32_t title_rel(uint64_t phys, uint64_t len) { return handle_release_dm_common((off_t)phys, len, 1, NULL); }
#define SPARE_NOW() (g_unmapped.va && !g_unmapped.out)
@HDR@
static int32_t batch(OrbisBatchMapEntry *e, int n, int *out)
{
    SPARE_CALL(own_alloc_now());
    for (int i = 0; e && i < n; i++) if (e[i].operation == 0) SPARE_GAME_MEM(e[i].offset, e[i].length);
    return call_orig_batch_map(e, n, out, (int)0x80020000, 0);
}
static int32_t bmap(uint64_t va, uint64_t phys, uint64_t len)
{
    OrbisBatchMapEntry e = { (void *)(uintptr_t)va, (off_t)phys, len, 0x33, 3, 0, 0 };
    int n = -1;
    const int32_t r = batch(&e, 1, &n);
    CHECK(n == (r == 0));
    return r;
}
static int32_t map2(uint64_t *va, uint64_t phys, uint64_t len, int fixed)
{
    SPARE_CALL(own_alloc_now());
    SPARE_GAME_MEM(phys, len);
    void *a = (void *)(uintptr_t)*va;
    const int32_t r = call_orig_map(&a, len, 3, 0x33, fixed ? 0x10 : 0, (long)phys, 0x200000, "n", 2);
    *va = (uint64_t)(uintptr_t)a;
    return r;
}
static void vq(uint64_t va, int fl, OrbisKernelVirtualQueryInfo *v)
{
    memset(v, 0, sizeof(*v));
    const int32_t r = sceKernelVirtualQuery((void *)(uintptr_t)va, fl, v, sizeof(*v));
    CHECK(r == 0);
    if (r == 0) SPARE_SWAP_QUERY(va, v);
}
static uint32_t *at(uint64_t va) { const int32_t p = __atomic_load_n(&vmap[(va - VA0) / PG], __ATOMIC_RELAXED); if (p < 0) { CHECK(!"mapped"); static uint32_t none; return &none; } return &content[p]; }
static void fill(uint64_t va, uint64_t len, uint32_t t) { for (uint64_t i = 0; i < len / PG; i++) __atomic_store_n(at(va + i * PG), t + (uint32_t)i, __ATOMIC_RELAXED); }
static int same(uint64_t va, uint64_t len, uint32_t t) { for (uint64_t i = 0; i < len / PG; i++) if (__atomic_load_n(at(va + i * PG), __ATOMIC_RELAXED) != t + (uint32_t)i) return 0; return 1; }
static int at_none(uint64_t va) { return __atomic_load_n(&vmap[(va - VA0) / PG], __ATOMIC_RELAXED) == -1; }
static void unmap(uint64_t va, uint64_t len) { sceKernelMunmap((void *)(uintptr_t)va, len); }
static uint64_t set_up(void)      // a new title with our picture in its memory
{
    memset(&g_unmapped, 0, sizeof(g_unmapped)); memset(&g_sw, 0, sizeof(g_sw)); g_sp_busy = 0;
    memset(vmap, 0xff, sizeof(vmap)); memset(gone, 0, sizeof(gone)); memset(content, 0, sizeof(content));
    ours = -1; marks[0] = said[0] = 0; g_mbuf_state = 0; g_ext_attr_slot = -1; fail_at = 0; next_va = VA0 + 40000ull * PG;
    g_vquery_hooked = 1; Detour_sceKernelVirtualQuery.StubPtr = (void *)sceKernelVirtualQuery;
    vmap[VP - 1u] = -2;                                                    // a title always has something mapped
    const uint64_t va = spare_find(16u * 0x200000u);
    if (va) { g_ext_va[0] = (void *)(uintptr_t)va; g_ext_attr_slot = 3; g_mbuf_state = 1; g_np_mem = 1; g_cv_np_scan = va; }
    return va;
}
#define G 0x200000ull
static uint64_t there;
static void maps_it(void) { CHECK(bmap(VA0, there, G) == 0); }
static void part_goes(void) { vmap[0] = -1; }
static void maps_other(void) { k_map(VA0, G, 300u * G); }
static void frees_it(void) { CHECK(title_rel(there, G) == 0); }
static int walk_n;
static uint64_t newer_at;
static void newer_walk(void)     // the title maps something past our hooks, and a whole walk sees it, while an older one ends
{
    SpMap m;
    newer_at = 9u * GP; k_map(VA0 + 9u * G, PG, 400u * G);
    walk_n++; CHECK(!sw_walk(&m, 3, 0));
}
static void (*between)(void);     // the same between the two walks of the way back
static void cases(void)
{
    OrbisKernelVirtualQueryInfo v;
    int n = -1;
    // off: the title gets the piece itself, as before
    sw_flag = NULL; CHECK(set_up()); CHECK(!sw_armed() && ours >= 0);
    CHECK(bmap(VA0, g_unmapped.at, G) == 0 && ours < 0 && vmap[0] == (int32_t)(g_unmapped.at / PG) && !g_sw.moved);
    // on: our picture stays, the title has a view that is right in every way
    sw_flag = "1"; CHECK(set_up()); CHECK(sw_ready() && ours >= 0);
    const uint64_t at0 = g_unmapped.at, p = at0 - 2u * G - PG, len = 20u * G;
    CHECK(bmap(VA0 + PG, p, len) == 0 && ours >= 0 && spare_clear() && g_sw.active == 16u && g_sw.split == 1u);
    fill(VA0 + PG, len, 1000);
    CHECK(same(VA0 + PG, len, 1000));
    for (uint64_t o = 0; o < len; o += 7u * PG) { vq(VA0 + PG + o + 5u, 0, &v); CHECK((uint64_t)(uintptr_t)v.unk01 == VA0 + PG && (uint64_t)(uintptr_t)v.unk02 == VA0 + PG + len && (uint64_t)v.offset == p && v.isDirectMemory); }
    vq(1, 1, &v); CHECK((uint64_t)(uintptr_t)v.unk01 == VA0 + PG && (uint64_t)v.offset == p && (uint64_t)(uintptr_t)v.unk02 == VA0 + PG + len);
    uint64_t a = 0, b = VA0 + 3000u * PG;                                  // a second mapping shows the same
    CHECK(map2(&a, at0 + 3u * PG, 9u * G, 0) == 0 && a && same(a, 9u * G, 1000 + (uint32_t)((at0 + 3u * PG - p) / PG)));
    CHECK(map2(&b, at0 - G, 4u * G, 1) == 0 && b == VA0 + 3000u * PG && same(b, 4u * G, 1000 + (uint32_t)((at0 - G - p) / PG)));
    vq(a + G, 0, &v); CHECK((uint64_t)v.offset + (a - (uint64_t)(uintptr_t)v.unk01) == at0 + 3u * PG);
    unmap(a, 9u * G); unmap(b, 4u * G); unmap(VA0 + PG, len);               // unmapped and mapped again: the content is still there
    sw_refresh(); CHECK(bmap(VA0 + 500u * PG, p, len) == 0 && same(VA0 + 500u * PG, len, 1000) && !g_sw.lost);
    // the title comes to memory that is lent to it already
    const uint64_t f = sw_real(at0 / SP_GRID) * SP_GRID;
    CHECK(f != at0 && bmap(VA0 + 2000u * PG, f, 16u * G) == 0); fill(VA0 + 2000u * PG, 16u * G, 90000);
    CHECK(same(VA0 + 500u * PG, len, 1000) && same(VA0 + 2000u * PG, 16u * G, 90000));
    // a crash with swapped memory: only the swap goes off
    CHECK(spare_crashed() == 1 && !strcmp(marks, "/d/spare_swap-CUSA00001.lost"));
    // several entries, one of them on the piece; an entry that fails; one that is not known
    CHECK(set_up()); const uint64_t q = g_unmapped.at;
    OrbisBatchMapEntry e[4] = { { (void *)VA0, 0, G, 0x33, 3, 0, 0 }, { (void *)(VA0 + G), (off_t)q, 2 * G, 0x33, 3, 0, 0 }, { (void *)VA0, 0, G, 0, 0, 0, 1 }, { (void *)(VA0 + 4 * G), (off_t)(q + G), G, 0x33, 3, 0, 0 } };
    CHECK(batch(e, 4, &n) == 0 && n == 4 && vmap[0] == -1); fill(VA0 + G, 2 * G, 5); CHECK(same(VA0 + 4 * G, G, 5 + GP));
    CHECK(batch(e, 4, NULL) == 0);
    CHECK(set_up()); const uint64_t w = g_unmapped.at; e[1].offset = (off_t)(w - G); e[1].length = 3 * G; fail_at = 3;
    CHECK(batch(e, 4, &n) == (int32_t)0x8002000C && n == 1 && vmap[0] == 0 && vmap[GP] == -1 && vmap[2 * GP] == -1);   // the second part of entry 1
    e[1].operation = 9; CHECK(batch(e, 4, &n) == (int32_t)0x80020016 && n == 1 && g_sw.unknown == 1u);
    CHECK(batch(NULL, 0, &n) != 0 && !g_sw.lock);
    a = 0; fail_at = 2; CHECK(map2(&a, w - G, 3 * G, 0) == (int32_t)0x8002000C && a == 0 && !g_sw.lock);
    for (uint32_t i = 40000u; i < VP - 1u; i++) CHECK(vmap[i] == -1);           // and nothing of it stays
    // no address given: one part goes; what would need several gets our picture
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; const int k = kcalls;
        CHECK(bmap(0, h + 4u * G, 2 * G) != 0 && kcalls == k + 1 && ours >= 0 && !g_sw.lock);
        take_null = 1; CHECK(bmap(0, h - G, 2 * G) == 0 && ours < 0 && g_sw.gives == 1u && !g_sw.large && !g_sw.failed && !g_sw.lock && vmap[7] == (int32_t)((h - G) / PG)); take_null = 0; }
    // the only free granules lie in the range of the call itself: those that the call does not use are taken
    CHECK(set_up()); { const uint64_t h = g_unmapped.at / SP_GRID;
        CHECK(bmap(VA0, h * SP_GRID, 16u * G) == 0); fill(VA0, 16u * G, 1000); unmap(VA0, 16u * G); sw_refresh();
        for (uint64_t g = 0; g < SP_BITS; g++) if (g < h || g >= h + 20u) sp_clr(g_sw.own, g);
        sw_lock(); for (uint64_t g = h; g < h + 16u; g++) if (g_sw.sub[g]) sw_drop(g); sw_unlock();
        for (uint64_t g = h + 16u; g < h + 20u; g++) { g_sw.sub[g] = (uint16_t)(700u + g - h); g_sw.who[699u + g - h] = (uint16_t)(g + 1u); g_sw.active++; }
        sw_lock(); CHECK(sw_assign(h * SP_GRID, 20u * G, 0) == 0); for (uint64_t g = h; g < h + 16u; g++) CHECK(!g_sw.sub[g]);
        g_unmapped.len = 4u * G; CHECK(sw_assign(h * SP_GRID, 20u * G, 0) == 1 && sw_real(h) == h + 16u); g_unmapped.len = 16u * G; sw_unlock(); }
    // nothing free at all: a lent granule never goes to the title twice
    CHECK(set_up()); { const uint64_t h = g_unmapped.at;
        CHECK(bmap(VA0, h, G) == 0); fill(VA0, G, 7); const uint64_t f = sw_real(h / SP_GRID) * SP_GRID;
        CHECK(f + G == dm_size && bmap(VA0 + G, 0, f) == 0 && ours < 0); fill(VA0 + G, f, 30000);
        sp_set(g_sw.freed, h / SP_GRID, h / SP_GRID + 1u); sp_clr(g_sw.own, h / SP_GRID);   // the one that is left cannot be lent
        const int k = kcalls; CHECK(bmap(VA0 + 2000u * G, f, G) == SW_BUSY && kcalls == k && g_sw.failed == 1u);
        a = VA0 + 2000u * G; CHECK(map2(&a, f, G, 1) == SW_BUSY && kcalls == k && same(VA0, G, 30000u + (uint32_t)(h / PG)) && !g_sw.lock); }
    // memory that is not there: the kernel says so
    CHECK(bmap(VA0, SP_BITS * SP_GRID - G, 2 * G) == (int32_t)0x80020016 && bmap(VA0, ~0ull - G + 1u, 2 * G) != 0 && !g_sw.lock);
    CHECK(set_up()); CHECK(bmap(VA0, g_unmapped.at, SP_BITS * SP_GRID) == (int32_t)0x80020016 && ours >= 0 && !g_sw.gives && !g_sw.failed);
    // a lent granule that the title releases: kept while the memory is mapped, released after that
    CHECK(bmap(VA0, g_unmapped.at, G) == 0); { const uint64_t f = sw_real(g_unmapped.at / SP_GRID);
        CHECK(title_rel(f * SP_GRID, G) == 0); sw_refresh(); CHECK(!gone[f * GP]); unmap(VA0, G); sw_refresh(); CHECK(gone[f * GP] && !g_sw.owed && !g_sw.active); }
    // released and allocated again: the granule of the swap is free at once, the one that is lent when it is not in use any more
    CHECK(set_up()); { const uint64_t h = g_unmapped.at;
        CHECK(bmap(VA0, h, 2 * G) == 0 && bmap(VA0 + 9u * G, h + G, G) == 0); fill(VA0, 2 * G, 7);
        const uint64_t f = sw_real(h / SP_GRID), f2 = sw_real(h / SP_GRID + 1u);
        CHECK(title_rel(f * SP_GRID, G) == 0 && !gone[f * GP] && same(VA0, 2 * G, 7) && g_sw.owed == 1u);        // lent
        CHECK(title_rel(f * SP_GRID, G) == (int32_t)0x80020002 && g_sw.owed == 1u);                               // twice
        CHECK(title_rel(h, 2 * G) == 0 && vmap[0] == -1 && vmap[GP] == -1 && vmap[9u * GP] == -1 && ours < 0 && !g_sw.active);   // without an unmap before; our picture goes
        CHECK(gone[h / PG] && gone[h / PG + 2u * GP - 1u] && !gone[h / PG + 2u * GP] && g_sw.owed == 1u && !sp_bit(g_sw.own, h / SP_GRID));
        sw_refresh(); CHECK(gone[f * GP] && !gone[f2 * GP] && !g_sw.owed);
        for (int i = 0; i < 16; i++) gone[f * GP + i] = 0;                                                        // allocated again
        sw_refresh(); CHECK(sp_bit(g_sw.own, f) && !sp_bit(g_sw.freed, f) && bmap(VA0, f * SP_GRID, G) == 0 && vmap[0] == (int32_t)(f * GP)); }
    // a release that the kernel refuses changes nothing
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; CHECK(bmap(VA0, h, G) == 0); fill(VA0, G, 7);
        CHECK(title_rel(h - 2u * G, G) == 0 && title_rel(h - 2u * G, 3u * G) == (int32_t)0x80020002 && same(VA0, G, 7) && g_sw.active == 1u && !gone[h / PG - 1u] && !g_sw.owed); }
    // a mapping that does not go away: its memory is not lent again before a walk has seen that it is free
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; CHECK(bmap(VA0, h, G) == 0); const uint64_t f = sw_real(h / SP_GRID);
        sp_come(h, 1, 1); mun_fail = 1; CHECK(title_rel(h, G) == 0 && !mun_fail && vmap[0] == (int32_t)(f * GP) && (sp_bit(g_sw.used, f) || sp_bit(g_sw.fresh, f)));
        CHECK(!sw_idle(f, 0) && !g_sw.active); unmap(VA0, G); sw_refresh(); sw_refresh(); CHECK(sw_idle(f, 0)); }
    // another thread has put other memory there after the walk saw the address: it stays
    CHECK(set_up()); CHECK(bmap(VA0, g_unmapped.at, G) == 0); at_look = maps_other;
    CHECK(title_rel(g_unmapped.at, G) == 0 && !at_look && vmap[0] == (int32_t)(300u * GP));
    // another thread unmaps a part of it at that moment: the rest is still mapped, its memory is not lent again
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; CHECK(bmap(VA0, h, G) == 0); const uint64_t f = sw_real(h / SP_GRID); at_look = part_goes;
        CHECK(title_rel(h, G) == 0 && !at_look && vmap[1] == (int32_t)(f * GP + 1u) && (sp_bit(g_sw.used, f) || sp_bit(g_sw.fresh, f)) && !sw_idle(f, 0)); }
    // a call that waits in vain while our picture is out already: the next picture is ours, and is wiped as usual
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; sp_come(h, 1, 1); CHECK(ours < 0 && g_unmapped.out); g_sw.hold = 1; g_unmapped.vain = 1; g_unmapped.va = 1;
        sp_come(h, 1, 1); CHECK(g_unmapped.late && !g_unmapped.theirs); g_sw.hold = 0; g_unmapped.va = 0; g_unmapped.vain = g_unmapped.late = 0; }
    // armed, but not on yet: a walk under way does not bring back what is released
    CHECK(set_up()); g_sw.ready = 0; there = 301u * G; meanwhile = frees_it; sw_refresh(); CHECK(!meanwhile && !sp_bit(g_sw.own, 301u) && !g_sw.lock); g_sw.ready = 1;
    // a crash after the last swap is over counts as well; a piece that never became our picture switches off only what has done nothing
    CHECK(set_up()); CHECK(bmap(VA0, g_unmapped.at, G) == 0); unmap(VA0, G); sw_refresh(); sw_lock(); sw_reclaim(0, 0); sw_unlock();
    CHECK(!g_sw.active && spare_crashed() == 1 && !strcmp(marks, "/d/spare_swap-CUSA00001.lost"));
    spare_drop(); CHECK(sw_armed() && sw_ready());
    CHECK(set_up()); spare_refused(); g_mbuf_state = -1; spare_refused(); CHECK(sw_armed() && ours >= 0); g_ext_va[0] = NULL; g_mbuf_state = 1; spare_refused(); CHECK(ours >= 0);
    g_mbuf_state = -1; spare_refused(); CHECK(ours < 0 && !sw_armed() && !sw_ready() && !g_sw.lock); marks[0] = 0; g_unmapped.va = 1; CHECK(spare_crashed() == 1 && !strcmp(marks, "/d/spare-CUSA00001.lost"));
    // release: a part of a swap stays allocated, the rest goes; all of it with our picture on it goes as well
    CHECK(set_up()); const uint64_t z = g_unmapped.at;
    CHECK(bmap(VA0, z, G) == 0); fill(VA0, G, 7); const uint64_t zf = sw_real(z / SP_GRID);
    CHECK(title_rel(zf * SP_GRID - G, 2 * G) == 0 && gone[(zf - 1u) * GP] && !gone[zf * GP] && same(VA0, G, 7));
    CHECK(title_rel(z - G, 2 * G) == 0 && gone[z / PG - 1u] && gone[z / PG] && ours < 0);
    CHECK(!sp_bit(g_sw.own, z / SP_GRID - 1u) && !g_sw.lock);
    CHECK(set_up()); CHECK(bmap(VA0, g_unmapped.at, G) == 0); CHECK(title_rel(0, dm_size) == 0 && ours < 0 && !g_sw.active && gone[0] && gone[NP - 1u]);
    // everything is mapped: the title gets the piece, the kernel refuses nothing
    CHECK(set_up()); const uint64_t y = g_unmapped.at;
    CHECK(bmap(VA0, 0, y) == 0 && bmap(VA0 + y, y, dm_size - y) == 0 && ours < 0 && g_sw.gives == 1u && !g_sw.failed && !spare_clear());
    fill(VA0, dm_size, 3); CHECK(same(VA0, dm_size, 3));
    unmap(VA0 + 100u * G, 400u * G);                                       // and gives some back: our picture comes again
    for (int i = 0; i < 4000 && !spare_clear(); i++) { spare_flip(); spare_io(); usleep(1000); }
    CHECK(spare_clear() && ours >= 0 && regs == 1 && !g_sw.hold && same(VA0, 100u * G, 3));
    CHECK(bmap(VA0 + 100u * G, 100u * G, 380u * G) == 0 && ours >= 0); fill(VA0 + 100u * G, 380u * G, 70000); CHECK(same(VA0, 100u * G, 3) && same(VA0 + 500u * G, 24u * G, 3 + 500u * GP));
    // the title maps or releases while a walk is under way: the walk's list is not older than that
    CHECK(set_up()); there = 300u * G; meanwhile = maps_it; sw_refresh(); CHECK(!meanwhile && sp_bit(g_sw.used, 300u) && !sw_idle(300u, 0));
    there = 301u * G; meanwhile = frees_it; sw_refresh(); CHECK(!meanwhile && !sp_bit(g_sw.own, 301u) && !sw_idle(301u, 0));
    // and it maps the place that our picture is about to go to
    CHECK(set_up()); const uint64_t x = g_unmapped.at;
    CHECK(bmap(VA0 + G, 0, dm_size) == 0 && ours < 0); unmap(VA0 + G, dm_size); passed += 100000000u; there = x; regs = 0;
    CHECK(bmap(VA0 + 1100u * G, 0, x - 2u * G) == 0); fill(VA0 + 1100u * G, x - 2u * G, 40000);
    between = maps_it; for (int i = 0; i < 50 && between; i++) { spare_flip(); spare_io(); passed += 3000000u; }
    CHECK(strstr(said, "the title has just mapped the place") != NULL);
    CHECK(!between && ours < 0 && !regs && !g_sw.hold && same(VA0 + 1100u * G, x - 2u * G, 40000));
    // switched off after a crash, and with memory that the plugin has cut
    g_shave_n = 1; CHECK(set_up() && !sw_armed()); g_shave_n = 0; sw_flag = "0"; CHECK(set_up() && !sw_armed()); sw_flag = "1";
}

// Threads. Each has a part of the title's memory (the borders are inside granules) and of the address space.
#define TH 4u
#define SLOTS 24u
static int stop, low; static uint32_t maps, frames, again, from0, pages;   // the threads share pages [from0, from0 + pages)
typedef struct { uint64_t va, phys, len; uint32_t t; int alias; } Slot;
typedef struct { uint32_t id, seed, limit; } Th;
static uint32_t rnd(uint32_t *s) { *s ^= *s << 13; *s ^= *s >> 17; *s ^= *s << 5; return *s; }
static void *title(void *arg)
{
    Th *h = arg;
    Slot sl[SLOTS]; memset(sl, 0, sizeof(sl));
    const uint32_t part = pages / TH, lo = from0 + h->id * part + (h->id ? 5u : 0u), hi = from0 + (h->id + 1u == TH ? pages : (h->id + 1u) * part + 5u);
    static uint8_t busy[TH][NP]; uint8_t *bz = busy[h->id]; memset(bz, 0, NP);
    uint32_t used = 0, token = (h->id + 1u) << 28, rels = 0;
    static uint8_t pend[TH][NP]; uint8_t *pd = pend[h->id]; memset(pd, 0, NP);
    for (uint32_t turn = 0; !__atomic_load_n(&stop, __ATOMIC_RELAXED); turn++) {
        if (rels && turn % 64u == 0) {
            pthread_mutex_lock(&km);
            for (uint32_t p = lo; p < hi; p++) if (pd[p] && gone[p]) { gone[p] = pd[p] = bz[p] = 0; used--; __atomic_add_fetch(&again, 1u, __ATOMIC_RELAXED); }
            pthread_mutex_unlock(&km);
        }
        const uint32_t i = rnd(&h->seed) % SLOTS;
        Slot *s = &sl[i];
        const uint64_t home = VA0 + (h->id * SLOTS + i) * 384ull * PG;
        if (!s->len) {
            const uint32_t k = rnd(&h->seed) % 100u;
            Slot *o = &sl[rnd(&h->seed) % SLOTS];
            if (k < 15u && o->len && !o->alias && o->len > 2u * PG) {      // a second mapping of a part
                const uint64_t off = rnd(&h->seed) % (o->len / PG - 1u) * PG, n = (1u + rnd(&h->seed) % (uint32_t)((o->len - off) / PG)) * PG;
                if (bmap(home, o->phys + off, n) != 0) { CHECK(!"second mapping"); continue; }
                *s = (Slot){ home, o->phys + off, n, o->t + (uint32_t)(off / PG), 1 + (int)(o - sl) };
                CHECK(same(s->va, n, s->t));
                continue;
            }
            const uint32_t n = 1u + rnd(&h->seed) % (k < 40u ? 380u : 40u), from = lo + rnd(&h->seed) % (hi - lo);
            uint32_t p = from, run = 0;
            for (uint32_t c = 0; c < hi - lo && run < n; c++, p++) { if (p >= hi) { p = lo; run = 0; } run = bz[p] ? 0 : run + 1u; }
            if (run < n || used + n > h->limit || __atomic_load_n(&low, __ATOMIC_RELAXED)) { usleep(20); continue; }
            p -= n;
            uint64_t va = home;
            int32_t r;
            if (k < 80u) {                                                 // one call with up to four entries
                OrbisBatchMapEntry e[4];
                const uint32_t m = n < 4u ? 1u : 1u + rnd(&h->seed) % 4u;
                for (uint32_t j = 0, d = 0; j < m; j++) { const uint32_t c = j + 1u == m ? n - d : n / m; e[j] = (OrbisBatchMapEntry){ (void *)(uintptr_t)(va + d * PG), (off_t)((p + d) * PG), c * PG, 0x33, 3, 0, 0 }; d += c; }
                int done = -1;
                r = batch(e, (int)m, &done);
                CHECK(r || done == (int)m);
            } else r = map2(&va, p * PG, n * PG, 1);
            if (r) { CHECK(!"the kernel has refused a mapping"); printf("  rc 0x%08x\n", (unsigned)r); __atomic_store_n(&stop, 1, __ATOMIC_RELAXED); break; }
            memset(bz + p, 1, n); used += n; token += 1000u;
            *s = (Slot){ va, p * PG, n * PG, token, 0 };
            fill(va, s->len, token);
            __atomic_add_fetch(&maps, 1u, __ATOMIC_RELAXED);
            continue;
        }
        CHECK(same(s->va, s->len, s->t));
        const uint32_t k = rnd(&h->seed) % 100u;
        if (k < 45u) {                                                     // the physical address and the size, as the title knows them
            const uint64_t a = s->va + rnd(&h->seed) % s->len;
            OrbisKernelVirtualQueryInfo v;
            vq(a, 0, &v);
            const uint64_t b = (uint64_t)(uintptr_t)v.unk01, t = (uint64_t)(uintptr_t)v.unk02;
            CHECK(a >= b && a < t && (uint64_t)v.offset + (a - b) == s->phys + (a - s->va));
            if (k < 20u && !s->alias) { token += 1000u; for (uint32_t j = 0; j < SLOTS; j++) if (sl[j].alias == 1 + (int)i) sl[j].t += token - s->t; s->t = token; fill(s->va, s->len, token); }
            continue;
        }
        if (k < 60u) continue;
        for (uint32_t j = 0; j < SLOTS; j++) if (!s->alias && sl[j].alias == 1 + (int)i) { CHECK(same(sl[j].va, sl[j].len, sl[j].t)); unmap(sl[j].va, sl[j].len); sl[j].len = 0; }
        const int rel = !s->alias && k > 94u && rels < (pages == NP ? 40u : 6u);
        if (!rel) unmap(s->va, s->len);
        if (!s->alias) {
            const uint32_t p = (uint32_t)(s->phys / PG), n = (uint32_t)(s->len / PG);
            if (rel) {   // released, and allocated again as soon as the kernel has it
                rels++; CHECK(title_rel(s->phys, s->len) == 0); memset(pd + p, 1, n); used += n;
                for (uint32_t j = 0; j < n; j++) if (p + j >= (p + GP - 1u) / GP * GP && p + j < (p + n) / GP * GP) CHECK(at_none(s->va + j * PG));
                unmap(s->va, s->len);   // borders
            }
            else memset(bz + p, 0, n);
            used -= n;
        }
        s->len = 0;
    }
    for (uint32_t i = 0; i < SLOTS; i++) if (sl[i].len) CHECK(same(sl[i].va, sl[i].len, sl[i].t));
    return NULL;
}
static void *worker(void *a) { (void)a; while (!__atomic_load_n(&stop, __ATOMIC_RELAXED)) { spare_io(); usleep(200); } return NULL; }
static void *render(void *a)
{
    (void)a;
    while (!__atomic_load_n(&stop, __ATOMIC_RELAXED)) {
        spare_flip();
        if (!spare_held() && spare_enter()) { CHECK(ours >= 0 && (uint64_t)ours == g_unmapped.at / PG); spare_left(); frames++; }
        usleep(300);
    }
    return NULL;
}
static int run(uint32_t seed, uint32_t np, uint32_t limit, unsigned ms)   // np: the rest of the memory stays mapped all the time; 1: the walk lost the processor
{
    pthread_t t[TH + 2u]; Th h[TH];
    CHECK(set_up()); stop = low = 0; maps = frames = again = 0; regs = 0; takes_over = 0;
    pages = np; from0 = np == NP ? 0 : (uint32_t)(g_unmapped.at / PG) - 16u * GP;
    if (from0 && from0 + np + 16u > NP) from0 = NP - np - 16u;
    const uint64_t rest = VA0 + 65536ull * PG, top = (uint64_t)(from0 + np) * PG;
    if (from0) { CHECK(top < dm_size && bmap(rest, 0, from0 * PG) == 0 && bmap(rest + top, top, dm_size - top) == 0); fill(rest, from0 * PG, 5); }
    for (uint32_t i = 0; i < TH; i++) { h[i] = (Th){ i, seed * 7919u + i * 104729u + 1u, limit }; pthread_create(&t[i], NULL, title, &h[i]); }
    pthread_create(&t[TH], NULL, worker, NULL); pthread_create(&t[TH + 1u], NULL, render, NULL);
    for (unsigned i = 0; i < 20u; i++) {
        usleep(ms * 50u);
        if (np != NP && i % 4u == 2u) {   // no call of the title is waiting now; what it has unmapped would keep its place until memory is short
            sw_refresh(); sw_lock(); sw_reclaim(0, 0); sw_unlock();
            __atomic_add_fetch(&passed, 1000000000ull, __ATOMIC_RELAXED);
        }
        __atomic_store_n(&low, np != NP && i % 4u && i % 4u != 3u, __ATOMIC_RELAXED);                  // the title gives its memory back at times
    }
    __atomic_store_n(&stop, 1, __ATOMIC_RELAXED);
    for (uint32_t i = 0; i < TH + 2u; i++) pthread_join(t[i], NULL);
    if (from0) CHECK(same(rest, from0 * PG, 5));
    CHECK(!takes_over && !g_sw.lock && !g_unmapped.lock && !g_sw.walk && !g_sp_calls);
    uint32_t act = 0; for (uint32_t i = 0; i < SW_UNITS; i++) if (g_sw.sub[i]) { act++; CHECK(g_sw.who[g_sw.sub[i] - 1u] == i + 1u); }
    uint32_t owed = 0; for (uint32_t i = 0; i < SW_UNITS; i++) owed += sp_bit(g_sw.freed, i) != 0;
    CHECK(act == g_sw.active && owed == g_sw.owed && again);
    printf("seed %u pages %u limit %u: maps %u, frames %u, swapped %u, split %u, taken back %u, given %u, back %d, late %u, no memory %u, allocated again %u\n", seed, np, limit, maps, frames, g_sw.moved, g_sw.split, g_sw.lost, g_sw.gives, regs, g_unmapped.lates, g_sw.failed, again);
    if (np != NP && regs < 2) printf("near %u clear %u out %u tries %u gone %u | %.1500s\n", g_unmapped.near, g_unmapped.clear, g_unmapped.out, g_unmapped.tries, g_unmapped.gone, said);
    if (np != NP) CHECK(g_sw.gives > 1u && regs > 1);
    CHECK(maps > 100u && g_sw.moved && !g_sw.failed && !g_unmapped.lates);
    if (np == NP) CHECK(frames > 100u);
    return np == NP && g_sw.gives >= 3u;   // a walk that loses the processor for long finds every unit touched since, and gives the picture: a busy host, not a fault
}
static int hold_call;                                                     // a call of another thread that stays in the kernel
static void *held_call(void *a)
{
    (void)a;
    sw_lock(); sw_fresh(400u * G, PG); const uint32_t way = sw_out(0); CHECK(way && !spare_swap_on());
    __atomic_store_n(&hold_call, 2, __ATOMIC_RELEASE);
    while (__atomic_load_n(&hold_call, __ATOMIC_ACQUIRE) != 3) usleep(100);
    k_map(VA0, PG, 400u * G);
    sw_in(way);
    return NULL;
}
static void *waits(void *a) { (void)a; sw_lock(); sw_unlock(); return NULL; }
static void fine_cases(void)   // units of 128 KB, as in the plugin
{
    OrbisKernelVirtualQueryInfo v;
    CHECK(SW_UNIT == PG);
    // no free granule of 2 MB, one free unit in each: the title gets those
    CHECK(set_up()); { const uint64_t h = g_unmapped.at;
        for (uint64_t g = 0; g < NG; g++) if (g < h / G || g >= h / G + 16u) CHECK(bmap(VA0 + g * G, g * G, G - PG) == 0);
        sw_refresh(); SpMap m; CHECK(!sw_walk(&m, 3, 0)); for (uint64_t g = 0; g < NG; g++) CHECK((g >= h / G && g < h / G + 16u) || sp_bit(m.used, g));
        const uint64_t va = VA0 + 1100u * G;
        CHECK(bmap(va, h, 2u * G) == 0 && ours >= 0 && !g_sw.gives && g_sw.active == 2u * GP && g_sw.split == 1u); fill(va, 2u * G, 500);
        for (uint64_t i = 0; i < 2u * GP; i++) CHECK(vmap[(va - VA0) / PG + i] % (int32_t)GP == (int32_t)GP - 1);
        vq(va + G, 0, &v); CHECK((uint64_t)(uintptr_t)v.unk01 == va && (uint64_t)(uintptr_t)v.unk02 == va + 2u * G && (uint64_t)v.offset == h);
        CHECK(same(va, 2u * G, 500)); }
    // large enough for a display buffer: one physical run, or our picture is given back
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; sw_big = 4u * G;
        CHECK(bmap(VA0, h, 4u * G) == 0 && ours >= 0 && !g_sw.split && !g_sw.gives); fill(VA0, 4u * G, 9);
        for (uint64_t i = 1; i < 4u * GP; i++) CHECK(vmap[i] == vmap[0] + (int32_t)i);
        CHECK(bmap(VA0 + 8u * G, h - G, 4u * G) == 0 && ours >= 0 && !g_sw.gives); }                                       // on what it has already
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; const uint32_t act = g_sw.active;
        CHECK(bmap(VA0 + 8u * G, h - 2u * G, 4u * G) == 0 && ours < 0 && g_sw.gives == 1u && g_sw.large == 1u && g_sw.active == act && vmap[8u * GP] == (int32_t)((h - 2u * G) / PG) && vmap[11u * GP] == (int32_t)((h + G) / PG)); }
    // the only run that is long enough was used before: a call for a display buffer takes it, any other call takes what is new, in parts
    for (int large = 0; large < 2; large++) {
        CHECK(set_up()); const uint64_t h = g_unmapped.at; sw_big = large ? 4u * G : ~0ull;
        for (uint32_t u = 0, v = 30000u; u < SW_UNITS && u < NP; u++)   // every second granule is in use, but for five of them
            if (u % (2u * GP) < GP && (u < 300u * GP || u >= 305u * GP) && (u < h / PG || u >= h / PG + 16u * GP)) vmap[v++] = (int32_t)u;
        sw_set(g_sw.ever, 300u * GP, 305u * GP); sw_refresh();
        CHECK(bmap(VA0, h, 4u * G) == 0 && ours >= 0 && !g_sw.gives && !g_sw.cut && g_sw.split == !large && !g_sw.stale == !large); }
    // over a unit that is lent, away from our picture: split, and counted
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; sw_big = 4u * G; CHECK(bmap(VA0, h, PG) == 0); const uint64_t f = sw_real(h / PG);
        const int k = kcalls; CHECK(bmap(0, (f / GP - 3u) * G, 4u * G) == SW_BUSY && kcalls == k && g_sw.failed == 1u && ours >= 0 && !g_sw.lock);   // without an address there is no way to split
        CHECK(bmap(VA0 + 8u * G, (f / GP - 3u) * G, 4u * G) == 0 && ours >= 0 && !g_sw.gives && g_sw.cut == 1u && g_sw.split == 1u); }
    sw_big = ~0ull;
    // the type of lent memory has changed: no more of it
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; CHECK(bmap(VA0, h, PG) == 0); const uint64_t f = sw_real(h / PG);
        gone_f = f; gone[f] = 1; meanwhile = come_back; sw_refresh(); CHECK(!gone[f] && !g_sw.typed);                       // the list was old: asked again, it is of our type
        gone[f] = 1; sw_refresh(); gone[f] = 0; CHECK(g_sw.typed && g_sw.got == -1 && ours >= 0);                                             // the model: no longer in the list of this type
        sw_io(); CHECK(strstr(said, "changed the type") != NULL);
        CHECK(bmap(VA0 + G, h + G, PG) == 0 && ours < 0 && g_sw.gives == 1u && !g_sw.large && vmap[GP] == (int32_t)(h / PG + GP)); }
    // the title has unmapped what it had instead of our picture: that does not bind a call that needs one run
    for (int one = 0; one < 2; one++) {
        CHECK(set_up()); const uint64_t h = g_unmapped.at; sw_big = 4u * G;
        for (uint64_t i = 0; i < 4u * GP; i += 2u) CHECK(bmap(VA0 + i * PG, h + i * PG, PG) == 0);
        CHECK(g_sw.active == 2u * GP); for (uint64_t i = 0; i < 4u * GP; i += 2u) vmap[i] = -1;
        take_null = one; CHECK(bmap(one ? 0 : VA0 + 8u * G, h, 4u * G) == 0 && ours >= 0 && !g_sw.gives && !g_sw.cut && !g_sw.split && g_sw.lost == 2u * GP); sw_big = ~0ull; }
    // released while it is lent, but not mapped any more: the kernel has it at once
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; CHECK(bmap(VA0, h, PG) == 0); const uint64_t f = sw_real(h / PG); vmap[0] = -1;
        CHECK(title_rel(f * PG, PG) == 0 && gone[f] && !g_sw.owed && !g_sw.sub[h / PG]); gone[f] = 0; }
    // of two walks the one that began last counts, whichever ends first
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; CHECK(bmap(VA0, h, PG) == 0); SpMap m;
        meanwhile = newer_walk; CHECK(!sw_walk(&m, 3, 0)); CHECK(walk_n == 1 && vmap[newer_at] >= 0 && sp_bit(g_sw.used, vmap[newer_at]) && !g_sw.walk); }
    // no place for a walk: not for ever
    CHECK(set_up()); { SpMap m; for (int i = 0; i < (int)SW_WALKS; i++) g_sw_map_in[i] = 1; CHECK(sw_walk(&m, 3, 0) != NULL && !strcmp(marks, "/d/spare_swap-CUSA00001.lost")); for (int i = 0; i < (int)SW_WALKS; i++) g_sw_map_in[i] = 0; CHECK(!sw_walk(&m, 3, 0)); }
    // lent memory that the title has released is not of another type
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; CHECK(bmap(VA0, h, PG) == 0); const uint64_t f = sw_real(h / PG);
        sw_set(g_sw.freed, f, f + 1u); gone[f] = 1; sw_refresh(); gone[f] = 0; CHECK(!g_sw.typed); }
    // no address given: the title's own entry is used, and is as before afterwards
    CHECK(set_up()); { const uint64_t h = g_unmapped.at; OrbisBatchMapEntry e = { NULL, (off_t)h, PG, 0x33, 3, 0, 0 };
        take_null = 1; CHECK(batch(&e, 1, NULL) == 0 && !take_null && e.start == (void *)(VA0 + 7u * PG) && e.offset == (off_t)h && e.length == PG && vmap[7] == (int32_t)sw_real(h / PG)); }
    // a call without a swap works in the kernel while a walk begins and ends: what it maps later is not lent
    CHECK(set_up()); { pthread_t t; hold_call = 1; pthread_create(&t, NULL, held_call, NULL);
        while (__atomic_load_n(&hold_call, __ATOMIC_ACQUIRE) != 2) usleep(100);
        const uint64_t u = 400u * GP; CHECK(!g_sw.lock && spare_swap_on());
        sw_refresh(); sw_refresh(); CHECK(!sw_idle(u, 0) && bmap(VA0 + G, 401u * G, PG) == 0);                                // others go on
        __atomic_store_n(&hold_call, 3, __ATOMIC_RELEASE); pthread_join(t, NULL);
        sw_refresh(); CHECK(sp_bit(g_sw.used, u) && !sw_idle(u, 0)); unmap(VA0, PG); sw_refresh(); sw_refresh(); CHECK(sw_idle(u, 0)); }
    // a release is with the kernel while a walk begins and ends: the walk may have seen the memory before it went
    CHECK(set_up()); { const uint64_t u = 400u * GP; sw_refresh(); CHECK(sp_bit(g_sw.own, u));
        sw_lock(); sp_clr(g_sw.own, u); const uint32_t way = sw_out(1); CHECK(way); sw_refresh(); CHECK(!sp_bit(g_sw.own, u));
        sw_in(way); sw_refresh(); CHECK(sp_bit(g_sw.own, u)); }
    // the list of such calls is full: the lock stays with the call
    CHECK(set_up()); for (uint32_t i = 0; i < SW_CALLS; i++) g_sw_out[i].who = 1000 + (int)i;
    CHECK(bmap(VA0, 0, G) == 0 && !g_sw.lock && title_rel(2u * G, G) == 0 && !g_sw.lock); memset(g_sw_out, 0, sizeof(g_sw_out));
    // an empty call goes to the kernel once
    { int n = -1; CHECK(batch(NULL, 0, &n) == (int32_t)0x80020016 && !g_sw.lock); }
    // a call that never comes back leaves the mark, once; a slow title does not
    CHECK(set_up()); { pthread_t t; sw_lock(); title_turns = &g_sw.turns; __atomic_store_n(&slow_title, 1, __ATOMIC_RELEASE); pthread_create(&t, NULL, waits, NULL);
        for (int i = 0; i < 400; i++) usleep(1000);
        CHECK(!marks[0]); __atomic_store_n(&slow_title, 0, __ATOMIC_RELEASE);
        for (int i = 0; i < 20000 && !marks[0]; i++) usleep(1000);
        sw_unlock(); pthread_join(t, NULL); CHECK(!strcmp(marks, "/d/spare_swap-CUSA00001.lost")); }
}
int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    const uint32_t seed = argc > 1 ? (uint32_t)atoi(argv[1]) : 1u;
    if (SW_UNIT == SP_GRID) cases();
    else fine_cases();
    if (!bad) { int lost = 0; while (run(seed, NP, 3000u, 2000) && ++lost < 3) printf("seed %u: gave the picture %u times, the walk lost the processor; run again (%d)\n", seed, g_sw.gives, lost); CHECK(lost < 3); }
    if (!bad) run(seed + 100u, 1280u, 320u, 4000);   // 80 granules, 16 of them are the picture's
    printf(bad ? "BAD %d\n" : "ok\n", bad);
    return bad != 0;
}
"""


def body(src, head):
    i = src.index(head)
    return src[i:src.index("\n}\n", i)]


def main():
    bad = []
    for head, call in (("static int32_t call_orig_map(", "HOOK_CONTINUE("), ("static int32_t call_orig_batch_map(", "HOOK_CONTINUE(")):
        b = body(HOOKS, head)
        if not 0 < b.find("if (SPARE_SWAP_ON()) return SPARE_SWAP_") < b.find(call):
            bad.append(head + " does not ask the swap first")
    b = body(HOOKS, "static int32_t handle_release_dm_common(")
    if not 0 < b.find("SPARE_GAME_REL(") < b.find("SPARE_SWAP_REL(") < b.find("g_shaves"):
        bad.append("a release does not go through the swap")
    if "SPARE_SWAP_QUERY(" not in body(HOOKS, "int32_t sceKernelVirtualQuery_hook("):
        bad.append("VirtualQuery shows the swapped memory")
    if '"spare_swap"' in body(MAIN, "static int beta_default("):
        bad.append("spare_swap is on by default")
    glue = re.search(r"static void spare_game_mem\(.*?static void spare_swap_query\([^\n]*\n", MAIN, re.S).group(0)
    spare = read("spare.h")
    hold = "sw_hold(at ? at : old);"
    if spare.count(hold) != 1:
        bad.append("the way back does not hold the place")
    spare = spare.replace(hold, "{ void (*f)(void) = between; between = NULL; if (f) f(); } " + hold)
    big = "#define SW_BIG 0x7E0000ull "
    swap = read("spare_swap.h")
    if swap.count(big) != 1:
        bad.append("the size of a display buffer")
    swap = swap.replace(big, "static uint64_t sw_big = ~0ull;\n#define SW_BIG sw_big ")   # only fine_cases asks for one physical run
    OUT.mkdir(parents=True, exist_ok=True)
    text = T.replace("@GLUE@", glue).replace("@HDR@", spare + swap)
    text = re.sub(r"\blong phys\b", "int64_t phys", text).replace("(long)", "(int64_t)")   # long has 32 bits on Windows
    (OUT / "t.c").write_text(text, encoding="utf-8")
    ps = []
    for exe, unit in (("t", "0x200000ull"), ("fine", "0x20000ull")):   # the cases by hand count in units of 2 MB; the plugin has 128 KB
        subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-Wall", "-Wextra", "-Wno-unused", "-Wno-sign-compare", "-pthread",
                                   "-DSW_UNIT=" + unit, "-DSW_HANG=500u", "-o", str(OUT / exe), str(OUT / "t.c"), posix=True), check=True)
        ps += [subprocess.Popen([str(OUT / exe), str(s)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for s in (sys.argv[1:] or ["1", "2"])]
    for p in ps:
        out = p.communicate(timeout=90)[0]
        print(out.strip())
        if p.returncode:
            bad.append("the model")
    for m in bad:
        print("FAIL", m)
    print("test_spare_swap:", "FAILED" if bad else "PASSED")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
