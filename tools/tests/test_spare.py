#!/usr/bin/env python3
"""spare.h: a scan-out in memory that the title owns and has not mapped. Runs the real header against a small model of
DirectMemory: the layout measured on CUSA08308 (Pro, 2026-12-28), the refusals, and the way back when the title comes near.
"""
import pathlib
import re
import subprocess
import sys

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "spare"


def read(n):
    return (SRC / n).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


HDR, MAIN, HOOKS = read("spare.h"), read("main.c"), read("debug_hooks.h")
SWAP_OFF = r"""// spare_swap.h off (test_spare_swap.py has it on)
static void sw_arm(int t) { (void)t; }
static void sw_go(void) {}
static void sw_off(void) {}
static int sw_armed(void) { return 0; }
static int sw_ready(void) { return 0; }
static int sw_crashed(void) { return 0; }
static int sw_held(void) { return 0; }
static const char *sw_walk(SpMap *m, int t, int p) { return sp_walk(m, t, p); }
static void sw_place(uint64_t at, uint64_t len) { __atomic_store_n(&g_unmapped.at, at, __ATOMIC_SEQ_CST); __atomic_store_n(&g_unmapped.len, len, __ATOMIC_SEQ_CST); }
static void sw_hold(uint64_t at) { (void)at; }
static void sw_hold_end(void) {}
static void sw_io(void) {}
"""
T = r"""
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdarg.h>
#include <stdlib.h>
#include <sys/types.h>
#define LOG_DIR "/d"
#define off_t int64_t   /* 32 bits on Windows */
#define VCFG_TRACE_VERSION "2.38-beta5"
#define MPP_WALK_MAX 20000u
#define STAGE(...) snprintf(logt, sizeof(logt), __VA_ARGS__)
static char said[4096];
static void lg(const char *f, ...) { va_list a; va_start(a, f); size_t n = strlen(said); if (n < 3000) vsnprintf(said + n, sizeof(said) - n, f, a); va_end(a); }
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s | %s\n", __LINE__, #c, logt); bad = 1; } } while (0)
static void set_up_done(void), walk_gone(void);
static int bad, is_beta = 1, flag, own, unmaps, waits, map_rc, hit_in_map, hit_in_walk, gone_in_walk, fresh;
static char logt[1024];
static uint64_t now_us = 5, dm_size = 0x167e80000ull;
static uint64_t g_buf[16] = { 0x2a7d00000ull }, g_cv_np_scan;
static int g_canvas_mode, g_mbuf_state, g_mid1080, g_mbase = 15, g_ext_attr_slot, g_nbuf, g_ext_nm = 1, g_handle = 7;
static void *g_ext_va[8];
typedef struct { int x; } VoAttr; static VoAttr g_ext_attr;
typedef struct { int32_t currentBuffer; } VoFlipStatus;
static int shown, unreg_rc, reg_rc, regs, unregs, moved;     // the display: shown = the index on the screen
static int32_t read_flip_status(int32_t h, VoFlipStatus *s) { s->currentBuffer = shown; return 0; }
static int g_np_mem; static uint8_t work, *g_work = &work;
static void pyr_cache_invalidate(void) { fresh++; }
static int g_batch_map_hooked = 1, g_batch_map2_hooked = 1, g_map2_dm_hooked = 1, g_rel_dm_hooked = 1, g_crel_dm_hooked = 1, g_dm_hooks = 1, g_vquery_hooked;
static struct { void *StubPtr; } Detour_sceKernelVirtualQuery;
typedef struct { void *unk01, *unk02; off_t offset; int unk04, unk05; unsigned isFlexibleMemory:1, isDirectMemory:1, isPooledMemory:1, isCommitted:1; } OrbisKernelVirtualQueryInfo;
typedef struct { uint64_t start, end; int prot, type, flex, direct, pooled, committed; } MppVq;
typedef struct { int32_t a, b, c, d; } MppStats;
typedef int32_t (*MppStatsFn)(MppStats *, size_t);
typedef struct { uint64_t s, e; int v; } R;          // allocations: v = type; mappings: v = pooled
static R al[8], mp[8]; static int nal, nmp, dmq_rc, vq_rc, stats_blocks;
#define VA 0x240000000ull
static int beta_default(const char *n) { (void)n; return is_beta; }
static char lost[128]; static const char g_title_id[] = "CUSA00001";
static int sceKernelOpen(const char *p, int f, int m) { return !strcmp(p, "/d/spare-CUSA00001.lost") ? (f || lost[0] ? 5 : -1) : flag ? 3 : -1; }
static long sceKernelWrite(int fd, const void *b, size_t n) { if (fd == 5 && n < sizeof(lost)) { memcpy(lost, b, n); lost[n] = 0; } return (long)n; }
static int sceKernelClose(int fd) { return 0; }
static int mark_holds(const char *t, const char *v) { const char *p = strstr(t, " v="); return p && !strncmp(p + 3, v, strlen(v)); }
static int flag_fd_text(int fd, char *t, size_t c) { if (fd < 0) return 0; strcpy(t, fd == 5 ? lost : flag == 1 ? "0" : "1"); return 1; }
static uint64_t sceKernelGetProcessTime(void) { return now_us; }
static void spare_left(void); static uint64_t leave_at, busy_at;
static uint64_t call_at; static void call_lands(void);
static int sceKernelUsleep(unsigned u) { now_us += u; waits++; if (call_at && now_us >= call_at) { call_at = 0; call_lands(); } if (leave_at && now_us >= leave_at) { leave_at = 0; spare_left(); } if (busy_at && now_us >= busy_at) { busy_at = 0; set_up_done(); } return 0; }
static size_t sceKernelGetDirectMemorySize(void) { return dm_size; }
static int32_t stats(MppStats *s, size_t n) { memset(s, 0, n); s->a = stats_blocks; return 0; }
static int sceKernelDlsym(int h, const char *n, void **f) { *f = (void *)stats; return 0; }
static uint64_t mapped_at, ours_va;                 // ours_va: our mapping, 0 = none
static int ebusy;
static void spare_game_mem(uint64_t phys, uint64_t len, int release);
static int gpu_busy, hit_in_wipe, in_wipe, left;       // left: what is in our picture when it is unmapped
static int fg_gpu_done(void) { return !gpu_busy; }
static void *wipe(void *p, int c, size_t n);
static int32_t sceKernelDirectMemoryQuery(off_t p, int fl, void *o, size_t n)
{
    if (gone_in_walk && !p) walk_gone();
    if (hit_in_walk && !p) spare_game_mem(mapped_at, 0x20000, 0);
    if (dmq_rc) return dmq_rc;
    for (int i = 0; i < nal; i++) if (al[i].e > (uint64_t)p) {
        uint64_t *q = o; q[0] = al[i].s > (uint64_t)p ? al[i].s : (uint64_t)p; q[1] = al[i].e; ((int32_t *)o)[4] = al[i].v; return 0; }
    return (int32_t)0x8002000D;
}
static int32_t sceKernelVirtualQuery(const void *a, int fl, OrbisKernelVirtualQueryInfo *v, size_t n)
{
    const uint64_t va = (uint64_t)(uintptr_t)a;
    if (vq_rc && va) return vq_rc;
    for (int i = 0; i < nmp; i++) if (mp[i].e + VA > va) {
        v->unk01 = (void *)(uintptr_t)(mp[i].s + VA); v->unk02 = (void *)(uintptr_t)(mp[i].e + VA); v->offset = (off_t)mp[i].s;
        v->isDirectMemory = 1; v->isPooledMemory = mp[i].v; return 0; }
    return (int32_t)0x8002000D;
}
static int mpp_ps4_vq(uint64_t v, MppVq *q) { q->direct = 1; q->type = 3; return 0; }
static void own_alloc_inc(void) { own++; }
static void own_alloc_dec(void) { own--; }
static void spare_game_mem(uint64_t phys, uint64_t len, int release);
static int sceKernelMapDirectMemory(void **a, size_t n, int prot, int fl, off_t p, size_t align)
{
    if (own != 1 || prot != 0x33 || (p & 0x1fffff) || (n & 0x1fffff)) { bad = 1; printf("FAIL: map call\n"); }
    if (hit_in_map) spare_game_mem((uint64_t)p - 0x1000000, 0x20000, 0);
    if (map_rc) return map_rc;
    for (int i = 0; i < nmp; i++) if (mp[i].s < (uint64_t)p + n && mp[i].e > (uint64_t)p) return (int32_t)0x80020010;
    mapped_at = (uint64_t)p;
    static uint8_t mem[0x2000000 + 0x400000];           // the same place each time, as the hint of a real call
    *a = (void *)((((uintptr_t)mem + 0x1fffff) & ~(uintptr_t)0x1fffff) + (moved ? 0x200000 : 0));
    ours_va = (uint64_t)(uintptr_t)*a; memset(*a, 7, moved ? 1 : n); return 0;
}
static int32_t sceVideoOutUnregisterBuffers(int32_t h, int32_t slot)
{
    if (h != 7 || slot != 3 || shown == 15 || !ours_va) { bad = 1; printf("FAIL: unregister\n"); }
    if (!unreg_rc) unregs++;
    return unreg_rc;
}
static int32_t reg(int32_t h, int32_t i, void *const *a, int32_t n, const VoAttr *t)
{
    if (h != 7 || i != 15 || n != 1 || (uint64_t)(uintptr_t)a[0] != ours_va) { bad = 1; printf("FAIL: register\n"); }
    if (reg_rc) return reg_rc;
    regs++; return 3;
}
#define HOOK_CONTINUE(f, t, ...) reg(__VA_ARGS__)
// The kernel refuses what is mapped already (0x80020010, measured on the console): the title crashes on that.
static void title_maps(uint64_t phys, uint64_t len)
{
    spare_game_mem(phys, len, 0);
    if (ours_va && phys < mapped_at + 0x2000000 && phys + len > mapped_at) ebusy++;
}
static int sceKernelMunmap(void *a, size_t n) { if (own != 1 || n != 0x2000000 || (uint64_t)(uintptr_t)a != ours_va || g_ext_attr_slot > 0) { bad = 1; printf("FAIL: unmap\n"); } left = ((uint8_t *)a)[0] | ((uint8_t *)a)[n - 1]; ours_va = 0; unmaps++; return 0; }
#define memset(p, c, n) wipe(p, c, n)
@HDR@
#undef memset
#define ONE 0x2000000u
static void *wipe(void *p, int c, size_t n)   // the title comes near the piece while we clear it
{
    if (n >= 0x200000) { in_wipe += g_unmapped.in == 1; if (hit_in_wipe && in_wipe == 3) spare_game_mem(mapped_at - 0x20000, 0x20000, 0); }
    return memset(p, c, n);
}
static int frame(void)       // one flip: 1 = a generated frame was sent
{
    spare_flip();
    if (g_mbuf_state != 1 || spare_held() || !spare_enter()) return 0;
    spare_left();
    return 1;
}
static void reset(void)      // frame 120 of CUSA08308
{
    memset(&g_unmapped, 0, sizeof(g_unmapped)); g_sp_busy = 0; lost[0] = 0; unmaps = waits = regs = unregs = unreg_rc = reg_rc = moved = shown = ebusy = gpu_busy = 0; ours_va = 0; g_ext_attr_slot = -1; g_mbuf_state = 0; map_rc = hit_in_map = flag = dmq_rc = vq_rc = stats_blocks = 0; is_beta = 1;
    nal = 3; al[0] = (R){ 0, 0x67c80000, 0 }; al[1] = (R){ 0x67d00000, 0x6be00000, 3 }; al[2] = (R){ 0x6be64000, 0x167c90000, 3 };
    nmp = 4; mp[0] = (R){ 0, 0x21880000, 0 }; mp[1] = (R){ 0x67d00000, 0x6be00000, 0 }; mp[2] = (R){ 0x6be64000, 0xc60e0000, 0 }; mp[3] = (R){ 0x167c80000, 0x167c90000, 0 };
}
static void set_up_done(void) { spare_busy(0); }
static void walk_gone(void) { g_unmapped.gone = 1; }
static uint64_t land_at;
static void call_lands(void)   // a call that was compared with the old place reaches the kernel now
{
    mp[4] = mp[3]; mp[3] = (R){ land_at, land_at + 0x4000, 0 }; nmp = 5;
    if (ours_va && land_at < mapped_at + ONE && land_at + 0x4000 > mapped_at) ebusy++;
    int on = 1; spare_call_end(&on);
}
static uint64_t set_up(void)  // as safe_try_activate
{
    const uint64_t t = spare_find(ONE);
    g_np_mem = 1; g_cv_np_scan = t; g_ext_va[0] = (void *)(uintptr_t)t; g_buf[15] = t; g_nbuf = 16; g_ext_attr_slot = 3; g_mbuf_state = 1;
    return t;
}
int main(void)
{
    reset();
    uint64_t t = spare_find(ONE);
    CHECK(t && ((uint8_t *)(uintptr_t)t)[0] == 0 && ((uint8_t *)(uintptr_t)t)[ONE - 1] == 0);
    CHECK(mapped_at == 0x167c00000ull - SP_GAP - ONE);                 // high, but not at the used end
    CHECK(mapped_at > 0xd9b60000ull + 0x70000000ull);                  // far above what the title had used at frame 1800
    CHECK(spare_find(ONE) == t && !unmaps);                            // a second set-up gets the same piece
    CHECK(set_up() == t);                                              // the set-up takes it
    spare_game_mem(0xc60e0000, 0x20000, 0); spare_game_mem(0xd9b60000, 0x20000, 1); CHECK(frame());
    spare_game_mem(0x167c80000ull, 0x10000, 0); CHECK(frame());
    spare_game_mem(mapped_at, 0, 0); CHECK(frame());
    title_maps(mapped_at - SP_ZONE - 0x20000, 0x20000); CHECK(frame());
    logt[0] = 0; spare_io(); CHECK(!logt[0]);
    title_maps(mapped_at - SP_ZONE, 0x20000); CHECK(!waits && !frame() && !unmaps);   // near: stops, the call is not held up
    CHECK(g_mbuf_state == 1);
    spare_io(); CHECK(strstr(logt, "generation stops") && !strstr(logt, "session"));
    CHECK(!spare_find(ONE));                                           // no set-up on it meanwhile
    shown = 15; now_us += SP_DRAIN_US; CHECK(!frame() && !unmaps);     // our picture is still on the display
    shown = 0; gpu_busy = 1; CHECK(!frame() && !unmaps); gpu_busy = 0; // or on the GPU
    unreg_rc = (int)0x80290009; CHECK(!frame() && !unmaps); unreg_rc = 0;
    CHECK(!frame() && unmaps == 1 && unregs == 1 && !waits);           // given back at a flip, before the title is there
    spare_io(); CHECK(strstr(logt, "unregistered and unmapped"));
    CHECK(!frame() && unmaps == 1);
    title_maps(mapped_at, 0x20000); CHECK(!waits && !ebusy);
    const R top = mp[3], heap = mp[2]; mp[2].e = mapped_at + 0x20000;  // its heap has come up to the piece
    now_us += 60000000; said[0] = 0; spare_io(); CHECK(!frame() && !regs && strstr(said, "no way back yet: the title is on it"));   // no way back, said once
    said[0] = 0; now_us += 60000000; spare_io(); CHECK(!strstr(said, "no way back") && !regs);
    mp[2] = heap;
    now_us += 60000000; spare_watch(); hit_in_walk = 1; spare_io(); hit_in_walk = 0; CHECK(!frame() && !ours_va);   // a call during the walk
    now_us += 3000000; spare_io(); CHECK(!frame());                    // too early after it
    fresh = 0; now_us += 3000000; spare_io(); CHECK(!fresh && frame() && fresh == 1 && regs == 1 && ours_va == t && g_ext_attr_slot == 3);
    CHECK(((uint8_t *)(uintptr_t)t)[0] == 0 && ((uint8_t *)(uintptr_t)t)[ONE - 1] == 0);
    spare_io(); CHECK(strstr(logt, "goes on") && frame() && fresh == 1);
    CHECK(spare_find(ONE) == t);

    uint64_t t0 = now_us;                                              // straight onto it: the call waits until it is unmapped
    title_maps(mapped_at + ONE - 0x4000, 0x4000); CHECK(!ebusy && unmaps == 3 && now_us >= t0 + SP_DRAIN_US && now_us < t0 + SP_DRAIN_US + 5000);
    t0 = now_us; for (int i = 0; i < 100; i++) title_maps(mapped_at + (uint64_t)i * 0x4000, 0x4000);
    CHECK(now_us == t0 && !ebusy && unmaps == 3);                      // the other entries of the batch do not wait again, no flip needed
    CHECK(!frame()); spare_io();
    now_us += 6000000; spare_io(); CHECK(!frame());                    // the second stop: 10 s
    now_us += 5000000; spare_io(); CHECK(frame()); spare_io();

    spare_flip(); CHECK(!spare_held());                                // a frame that was built before the title's call and is sent after it
    title_maps(mapped_at, 0x4000); CHECK(!ebusy && !spare_enter() && !g_unmapped.in);
    now_us += 60000000; spare_io(); CHECK(frame()); spare_io();
    CHECK(spare_enter()); t0 = now_us; leave_at = now_us + 30000;      // one that is being sent: waited for, then for the GPU
    title_maps(mapped_at, 0x4000); CHECK(!ebusy && !g_unmapped.in && now_us >= t0 + 30000 + SP_DRAIN_US && now_us < t0 + 45000 + SP_DRAIN_US);
    now_us += 90000000; spare_io(); spare_io(); CHECK(frame()); spare_io();
    CHECK(spare_enter()); t0 = now_us;                                 // one that never gets out: waited for once, not per call, and never unmapped
    unmaps = 0; for (int i = 0; i < 50; i++) spare_game_mem(mapped_at, 0x4000, 0);
    CHECK(now_us < t0 + SP_GPU_US + 5000 && !unmaps && g_unmapped.late); spare_left();
    logt[0] = 0; spare_io(); CHECK(!g_unmapped.late && g_unmapped.told && strstr(lost, "still mapped v=2.38-beta5"));
    now_us += SP_DRAIN_US; CHECK(!frame() && unmaps == 1);             // the next flip gives it back
    now_us += 90000000; spare_io(); spare_io(); CHECK(frame());

    now_us += 90000000; map_rc = -1; title_maps(mapped_at, 0x4000); spare_io(); now_us += 90000000; spare_io(); CHECK(!frame());   // the way back fails: later
    map_rc = 0; moved = 1; now_us += 90000000; spare_io(); CHECK(!frame() && !ours_va);                  // another address: not taken
    moved = 0; now_us += 90000000; spare_io(); CHECK(frame());
    title_maps(mapped_at, 0x4000); reg_rc = (int)0x80290010; now_us += 90000000; spare_io(); now_us += 90000000; spare_io();
    CHECK(!frame() && !ours_va && g_unmapped.gone); reg_rc = 0; now_us += 90000000; spare_io(); CHECK(!frame());

    reset(); set_up(); CHECK(frame()); spare_rereg(); spare_busy(0); CHECK(g_mbuf_state == 1 && !g_sp_busy);                          // the title registers anew: ours is there
    title_maps(mapped_at, 0x4000); CHECK(!ebusy); spare_rereg(); spare_busy(0);                                         // ours is away
    CHECK(g_mbuf_state == -1 && !g_buf[15] && g_nbuf == 15); now_us += 90000000; spare_io(); CHECK(!regs && !frame());

    reset(); set_up(); CHECK(frame()); spare_busy(1); t0 = now_us; busy_at = now_us + 900000;              // the title comes in the middle of a set-up
    title_maps(mapped_at, 0x4000); CHECK(!ebusy && !ours_va && now_us >= t0 + 900000 && !g_unmapped.late);
    now_us += 90000000; g_sp_busy = 1; spare_io(); CHECK(!ours_va && !regs); g_sp_busy = 0;                // no way back in one either
    now_us += 90000000; spare_io(); CHECK(ours_va && frame());
    reset(); set_up(); spare_busy(1); t0 = now_us; title_maps(mapped_at, 0x4000); CHECK(ebusy == 1 && now_us < t0 + SP_SETUP_US + 5000); spare_busy(0);   // never for ever

    reset(); set_up(); CHECK(frame()); spare_closed(8); CHECK(g_ext_attr_slot == 3); spare_closed(7);     // VideoOut closed: only the mapping is left
    title_maps(mapped_at, 0x4000); CHECK(!ebusy && !ours_va && !unregs);
    reset(); set_up(); CHECK(frame()); unreg_rc = (int)0x8029000A;                                       // the title has unregistered our slot
    title_maps(mapped_at, 0x4000); CHECK(!ebusy && !ours_va);

    reset(); set_up(); title_maps(mapped_at, 0x4000); now_us += 90000000; spare_watch(); gone_in_walk = 1; spare_io(); spare_io(); gone_in_walk = 0;   // gone during the walk
    CHECK(!regs && !ours_va);

    reset(); set_up(); CHECK(frame());                                                                   // released: not the title's any more
    said[0] = 0; spare_game_mem(mapped_at, 0x4000, 1); CHECK(!ours_va && !frame()); spare_io(); CHECK(strstr(said, "the title releases") && strstr(said, "unmapped"));
    al[2].e = 0x6c000000; mp[2].e = al[2].e;                           // and nothing of the run is the title's any more
    now_us += 90000000; spare_io(); CHECK(!frame() && !spare_find(ONE) && !regs);

    reset(); t = set_up(); CHECK(frame());                              // the title stays on the piece: another place at the same address
    const uint64_t first = mapped_at; title_maps(first, 0x4000); CHECK(!ebusy);
    mp[4] = mp[3]; mp[3] = (R){ first, first + 0x4000, 0 }; nmp = 5; spare_io();
    now_us += SP_MOVE_US / 2; spare_io(); CHECK(!frame() && !regs);    // not at once
    said[0] = 0; now_us += 3000000; spare_io(); CHECK(frame() && regs == 1 && ours_va == t && mapped_at == first - SP_GAP - ONE && strstr(said, "our picture moves"));
    title_maps(first, 0x4000); CHECK(frame());                         // the old place is nothing to us now
    spare_io(); title_maps(mapped_at, 0x4000); CHECK(!ebusy && !frame()); spare_io();   // the new one is
    mp[2].e = first - 0x2000000; now_us += 90000000; spare_io(); CHECK(!frame() && !ours_va);   // its heap comes up to it: nowhere to go
    mp[2].e = first - 0x6000000; now_us += 90000000; spare_io(); CHECK(frame() && !ebusy);       // it has gone back
    reset(); CHECK(spare_enter()); spare_left(); CHECK(!spare_held() && !g_unmapped.sent_us);            // no piece: no effect

    reset(); hit_in_map = 1; CHECK(!spare_find(ONE) && unmaps == 1 && !g_unmapped.len && strstr(logt, "next to it"));
    reset(); in_wipe = 0; CHECK(spare_find(ONE) && in_wipe == ONE / SP_GRID && !g_unmapped.in && strstr(logt, "512 of 512 samples"));
    reset(); in_wipe = 0; hit_in_wipe = 1; CHECK(!spare_find(ONE) && in_wipe == 3 && unmaps == 1 && !g_unmapped.in && strstr(logt, "next to it")); hit_in_wipe = 0;
    reset(); map_rc = -1; CHECK(!spare_find(ONE) && !unmaps && !g_unmapped.len && strstr(logt, "cannot be mapped"));
    reset(); flag = 1; CHECK(!spare_find(ONE));
    reset(); is_beta = 0; CHECK(!spare_find(ONE)); flag = 2; CHECK(spare_find(ONE));
    reset(); mp[0].v = 1; CHECK(!spare_find(ONE) && strstr(logt, "memory pool"));
    reset(); stats_blocks = 9; CHECK(!spare_find(ONE) && strstr(logt, "memory pool"));
    reset(); dmq_rc = -5; CHECK(!spare_find(ONE) && strstr(logt, "not whole"));
    reset(); vq_rc = -5; CHECK(!spare_find(ONE) && strstr(logt, "not readable"));
    reset(); g_rel_dm_hooked = 0; CHECK(!spare_find(ONE) && strstr(logt, "not hooked")); g_rel_dm_hooked = 1;
    reset(); mp[2].e = 0x150000000ull; CHECK(!spare_find(ONE) && strstr(logt, "no large"));     // 380 MB left: too close
    reset(); al[2].v = 0; CHECK(!spare_find(ONE));                     // memory of another type is not taken
    reset(); nal = 2; CHECK(!spare_find(ONE));                         // nor memory nobody has allocated

    reset(); mp[2].e = 0x6c000000; mp[3].s = 0x120000000ull;           // a heap that grows down: the low end
    CHECK(spare_find(ONE) && mapped_at == 0x6c000000ull + SP_GAP);
    reset(); mp[2].e = 0x8c000000; mp[3].s = 0x147c00000ull;           // both sides alike: the middle
    CHECK(spare_find(ONE) && mapped_at > 0xe0000000ull && mapped_at < 0xf0000000ull);
    reset(); al[2].e = 0xe0000000ull; al[3] = (R){ 0xe0000000ull, 0x167c90000ull, 3 }; nal = 4;    // two allocations side by side are one run
    CHECK(spare_find(ONE) && mapped_at == 0x167c00000ull - SP_GAP - ONE);

    reset(); set_up(); CHECK(frame() && spare_enter()); title_maps(mapped_at, 0x4000); CHECK(ebusy == 1 && g_unmapped.vain); spare_left();   // a call has waited in vain,
    now_us += SP_DRAIN_US; CHECK(!frame() && unmaps == 1 && !g_unmapped.vain);                                                                // a flip gives the picture back:
    now_us += 90000000; spare_io(); spare_io(); CHECK(frame());
    { const int u = unmaps; now_us += SP_DRAIN_US; sp_lock(); CHECK(sp_give()); sp_unlock(); CHECK(unmaps == u + 1 && !frame()); }                                         // a call that was counted before the way back gets the lock after it
    now_us += 90000000; spare_io(); spare_io(); CHECK(frame());
    ebusy = 0; title_maps(mapped_at, 0x4000); CHECK(!ebusy && !ours_va);                                                                      // the call of the next stop waits again

    reset(); set_up(); CHECK(frame()); const uint64_t old = mapped_at; title_maps(old, 0x4000); mp[4] = mp[3]; mp[3] = (R){ old, old + 0x4000, 0 }; nmp = 5; spare_io();
    now_us += 3000000; al[2].e = 0x167c90000; land_at = old - SP_GAP - ONE;                                                                   // a call on its way to the new place
    CHECK(spare_call(1) == 0 && !g_sp_calls && spare_call(0) == 1); mp[3].e = old + 0x4000; { const R top = mp[4]; mp[2].e = 0xc60e0000; call_at = now_us + 5000; said[0] = 0; spare_io(); mp[5] = top; nmp = 6; mp[4] = (R){ old, old + 0x4000, 0 }; }
    CHECK(!g_sp_calls && !ebusy && !ours_va && !regs && strstr(said, "has just mapped the new place"));
    reset(); g_sp_calls = 1; land_at = 0x167c00000ull - SP_GAP - ONE; call_at = now_us + 5000; CHECK(!spare_find(ONE) && !ebusy && !g_sp_calls && strstr(logt, "just mapped it"));   // and to the first one
    reset(); g_sp_calls = 1; const uint64_t w0 = now_us; CHECK(!spare_find(ONE) && now_us < w0 + SP_QUIET_US + 5000 && strstr(logt, "do not pause")); g_sp_calls = 0;               // not for ever

    reset(); set_up(); CHECK(frame()); title_maps(mapped_at, 0x4000); map_rc = -1; said[0] = 0;                                               // it cannot be mapped again: given up
    for (int i = 0; i < 30; i++) { now_us += 90000000; spare_io(); }
    CHECK(g_unmapped.gone && g_unmapped.tries == SP_TRIES && strstr(said, "could not be mapped 8 times")); map_rc = 0;
    reset(); set_up(); CHECK(spare_used()); g_unmapped.near_us = now_us + 5; sp_lock(); CHECK(sp_give() && !g_unmapped.gave_us); sp_unlock();
    /* a crash with our picture in the title's memory, or after a call that came too late: not again in this version */
    lost[0] = 0; reset(); CHECK(!spare_crashed() && !lost[0]); set_up(); CHECK(spare_used() && spare_crashed() && strstr(lost, "crashed v=2.38-beta5"));
    reset(); strcpy(lost, "a session with it crashed v=2.38-beta5\n"); CHECK(!spare_on() && !spare_find(ONE)); flag = 2; CHECK(!spare_on()); flag = 0;
    strcpy(lost, "a session with it crashed v=2.38-beta4\n"); CHECK(spare_on());
    /* the title gets the memory without our pixels, and keeps what it has written there itself */
#define PAINT(v) (((uint8_t *)(uintptr_t)ours_va)[0] = ((uint8_t *)(uintptr_t)ours_va)[ONE - 1] = (v))
    reset(); set_up(); CHECK(frame()); PAINT(9); title_maps(mapped_at, 0x4000); CHECK(!ours_va && !left);
    reset(); set_up(); CHECK(frame()); PAINT(9); title_maps(mapped_at - SP_ZONE, 0x20000); now_us += SP_DRAIN_US; CHECK(!frame() && unmaps == 1 && !left);   // at a flip
    reset(); set_up(); CHECK(frame() && spare_enter()); title_maps(mapped_at, 0x4000); CHECK(ebusy == 1); PAINT(5); spare_left();                          // the call went on: title data
    spare_io(); now_us += SP_DRAIN_US; CHECK(!frame() && unmaps == 1 && left == 5 && !g_unmapped.theirs);
    now_us += 90000000; spare_io(); spare_io(); CHECK(frame()); PAINT(9); title_maps(mapped_at, 0x4000); CHECK(!ours_va && !left);                         // the next time it is ours again
    lost[0] = 0; reset(); g_unmapped.late = 1; CHECK(spare_crashed() && lost[0]);
    lost[0] = 0; reset(); g_unmapped.lates = 1; CHECK(spare_crashed() && lost[0]); lost[0] = 0;
    puts(bad ? "FAIL" : "PASS");
    return bad;
}
"""


def body(src, head):
    i = src.index(head)
    return src[i:src.index("\n}\n", i)]


def main():
    bad = []
    if not 0 < HOOKS.find("const int spare_hit = SPARE_CRASHED();") < HOOKS.find("!spare_hit && !g_crash_game_oom") < HOOKS.find('"/%s-%s.strike", g_pro_strike_kind'):
        bad.append("debug_hooks.h: a crash with our picture is not marked before the Pro strike")
    b = body(HOOKS, "static int32_t handle_game_batch_map(")
    if not 0 < b.find("SPARE_GAME_MEM(ent[i]") < b.find("call_orig_batch_map("):
        bad.append("BatchMap: the title's mapping is not compared before the call")
    for head, call in (("static int32_t handle_game_map(", "handle_game_map_inner("), ("static int32_t handle_release_dm_common(", "g_shaves")):
        b = body(HOOKS, head)
        if not 0 < b.find("SPARE_GAME_") < b.find(call):
            bad.append(head + " is not compared before the call")
        if not 0 < b.find("SPARE_CALL(own_alloc_now());") < b.find("SPARE_GAME_"):
            bad.append(head + " is not counted while it is under way")
    if "SPARE_CALL(own_alloc_now());" not in body(HOOKS, "static int32_t handle_game_batch_map("):
        bad.append("BatchMap is not counted while it is under way")
    if "|| SPARE_USED())" not in (ROOT / "classic" / "source" / "mids_live.h").read_text(encoding="utf-8"):
        bad.append("mids_live.h: buffers are added to the slot of our picture")
    if not re.search(r"br_find\(one\);.*?spare_find\(one\);.*?NO MBUF: not enough", MAIN, re.S):
        bad.append("main.c: spare_find is not the last source before the refusal")
    if len(re.findall(r"tail_flip\(\);[^\n]*(?:\n\s*)?spare_flip\(\);", MAIN)) != 2:
        bad.append("main.c: spare_flip is not at the top of both flip hooks")
    for head, need in (("fg_submit_try_enter(int needs_work", "(needs_work && !spare_enter())"), ("fg_submit_leave(void)\n{", "spare_left();"),
                       ("static int mbufs_ready(", "&& !spare_held()")):
        if need not in body(MAIN, head):
            bad.append("main.c: " + need + " is missing")
    if "cleanup(spare_reg_end))) = spare_rereg();" not in body(MAIN, "int32_t sceVideoOutRegisterBuffers_hook("):
        bad.append("main.c: spare_rereg is missing in the RegisterBuffers hook")
    calls = [i for i in range(len(MAIN)) if MAIN.startswith("safe_try_activate(handle);", i)]
    if not calls or any("spare_busy(1);" not in MAIN[i - 60:i] or "spare_busy(0);" not in MAIN[i:i + 60] for i in calls):
        bad.append("main.c: a set-up runs without spare_busy")
    if "prodiag_wd_poll(" in body(MAIN, "static int32_t flip_inner_ex(") + body(MAIN, "int32_t sceVideoOutSubmitFlip_hook("):
        bad.append("main.c: a flip hook reads the generated picture without spare_enter")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "t.c").write_text(T.replace("@HDR@", HDR + SWAP_OFF), encoding="utf-8")
    subprocess.run(host_cc.cmd("-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-Wall", "-Wno-unused", "-o", str(OUT / "t"), str(OUT / "t.c")), check=True)
    r = subprocess.run([str(OUT / "t")], capture_output=True, text=True, env={"ASAN_OPTIONS": "detect_leaks=0"})
    print(r.stdout + r.stderr[-1500:], *bad, sep="\n")
    return 1 if bad or r.returncode else 0


if __name__ == "__main__":
    sys.exit(main())
