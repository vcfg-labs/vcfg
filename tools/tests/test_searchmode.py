#!/usr/bin/env python3
"""SEARCHMODE regression & integration tests:
  T1. SEARCH mode budgets (25 ms piece walk, gap 1, 15 s gv_scan CPU cap, 1s/2s/4s scan pauses, 5 s writer-unknown
      pause) and removal of the 24/64 piece limit (an 80-piece heavy frame walks to PM4_RS_DONE 'complete').
  T2. SEARCH -> LOCKED on confirmed vectors (all scanners off: walk, gvp, pairs, profile, cam; zero scans across +200 s
      covering the CUSA13323 86 s -> 192 s span), LOCKED -> SEARCH on target loss with KEEPVEC 10 s retry, and back to
      LOCKED on re-confirmation.
  T3. Camera survival after velocity GIVE_UP (CUSA05571 scenario): depth kept alive + 2.5 s cam-only scans while cam_cb
      searches; LOCKED + deferred GVCAM unmap when camera confirms; full gv_scan stop if cam_cb gives up (6 zero-CB
      game scans).
  T4. Static checks: main.c !gv_search_locked() gates, untouched gvcam.h / pm4scan.*, 7-bit ASCII clean.
"""
import os
import pathlib
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "searchmode"


def find_cc() -> list[str]:
    for c in ("clang", "gcc", "cc"):
        p = shutil.which(c)
        if p:
            return [p]
    raise RuntimeError("no host C compiler found")


COMMON_H = r"""#pragma once
#include <stdint.h>
#include <stddef.h>
typedef struct {
    void *unk01;
    void *unk02;
    uint64_t offset;
    int32_t unk04;
    int32_t unk05;
    unsigned isFlexibleMemory : 1;
    unsigned isDirectMemory : 1;
    unsigned isStack : 1;
    unsigned isPooledMemory : 1;
    unsigned isCommitted : 1;
    char name[32];
} OrbisKernelVirtualQueryInfo;
struct proc_info {
    char titleid[16];
    char version[8];
};
int sys_sdk_proc_info(struct proc_info *pi);
int32_t sceKernelVirtualQuery(const void *, int, OrbisKernelVirtualQueryInfo *, size_t);
int32_t sceKernelQueryMemoryProtection(void *, void **, void **, int32_t *);
uint64_t sceKernelGetProcessTime(void);
int sceKernelIsNeoMode(void);
int32_t sceKernelOpen(const char *, int, int);
int64_t sceKernelRead(int32_t, void *, size_t);
int32_t sceKernelClose(int32_t);
int32_t sceKernelMkdir(const char *, int);
int32_t sceKernelUnlink(const char *);
#define klog(...) do {} while (0)
"""


DRIVER_C = r"""
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

#define VN_HOST 1
#define SLOG_HOST 1
#define PROF_HOST 1

static uint64_t g_now = 1000000ull;
static uint64_t g_clock_step_per_pkt = 0;

uint64_t vn_now(void) { return g_now; }
int vn_host_flag(char *b, int cap) { (void)b; (void)cap; return -1; }
void vn_host_send(const char *msg) { (void)msg; }

uint64_t slog_now(void) { return g_now; }
int slog_host_flag(char *b, int cap) { (void)b; (void)cap; return -1; }
int slog_host_open(const char *path, const char *old) { (void)path; (void)old; return -1; }
int slog_host_write(int fd, const char *s, size_t n) { (void)fd; (void)s; return (int)n; }

static uint32_t g_prof_opens = 0, g_prof_writes = 0;
uint64_t prof_now(void) { return g_now; }
int prof_flag_read(char *b, int cap) {
    const char *s = "*\n";
    int n = (int)strlen(s);
    if (n >= cap) n = cap - 1;
    memcpy(b, s, (size_t)n);
    b[n] = 0;
    return n;
}
int prof_open_file(const char *path, const char *old) { (void)path; (void)old; g_prof_opens++; return 7; }
int host_prof_io_write(int fd, const void *p, size_t n) { (void)fd; (void)p; g_prof_writes++; return (int)n; }
void prof_close(int fd) { (void)fd; }
void prof_host_mid(void) {}

#include <Common.h>

#include "vnotify.c"
#include "scanlog.c"
#include "pm4scan.c"
#include "gvcal.c"
#include "gvwide.c"

static char g_cur_title[16] = "CUSA13323";
static char g_cur_ver[8] = "02.19";

uint64_t sceKernelGetProcessTime(void) {
    if (g_clock_step_per_pkt) g_now += g_clock_step_per_pkt;
    return g_now;
}
int sceKernelIsNeoMode(void) { return 0; }
int sys_sdk_proc_info(struct proc_info *pi) {
    strcpy(pi->titleid, g_cur_title);
    strcpy(pi->version, g_cur_ver);
    return 0;
}

typedef struct { char path[112]; char text[1024]; int used; } mem_file_t;
static mem_file_t g_fs[16];
static int g_open_idx[32];

static void fs_clear(void) {
    memset(g_fs, 0, sizeof(g_fs));
    for (int i = 0; i < 32; i++) g_open_idx[i] = -1;
}
static void fs_set(const char *path, const char *text) {
    for (int i = 0; i < 16; i++) {
        if (g_fs[i].used && strcmp(g_fs[i].path, path) == 0) {
            snprintf(g_fs[i].text, sizeof(g_fs[i].text), "%s", text);
            return;
        }
    }
    for (int i = 0; i < 16; i++) {
        if (!g_fs[i].used) {
            g_fs[i].used = 1;
            snprintf(g_fs[i].path, sizeof(g_fs[i].path), "%s", path);
            snprintf(g_fs[i].text, sizeof(g_fs[i].text), "%s", text);
            return;
        }
    }
}
static const char *fs_get(const char *path) {
    for (int i = 0; i < 16; i++)
        if (g_fs[i].used && strcmp(g_fs[i].path, path) == 0) return g_fs[i].text;
    return NULL;
}

int32_t sceKernelOpen(const char *p, int f, int m) {
    (void)f; (void)m;
    for (int i = 0; i < 16; i++) {
        if (g_fs[i].used && strcmp(g_fs[i].path, p) == 0) {
            for (int fd = 3; fd < 32; fd++) {
                if (g_open_idx[fd] < 0) { g_open_idx[fd] = i; return fd; }
            }
        }
    }
    return -1;
}
int64_t sceKernelRead(int32_t fd, void *b, size_t n) {
    if (fd < 3 || fd >= 32 || g_open_idx[fd] < 0) return -1;
    const char *s = g_fs[g_open_idx[fd]].text;
    size_t sl = strlen(s);
    if (sl > n) sl = n;
    memcpy(b, s, sl);
    g_open_idx[fd] = -1;
    return (int64_t)sl;
}
int32_t sceKernelClose(int32_t fd) {
    if (fd >= 3 && fd < 32) g_open_idx[fd] = -1;
    return 0;
}
int32_t sceKernelMkdir(const char *p, int m) { (void)p; (void)m; return 0; }
int32_t sceKernelUnlink(const char *p) {
    for (int i = 0; i < 16; i++)
        if (g_fs[i].used && strcmp(g_fs[i].path, p) == 0) g_fs[i].used = 0;
    return 0;
}
int64_t sceKernelWrite(int32_t fd, const void *b, size_t n) { (void)fd; (void)b; return (int64_t)n; }

static size_t g_flex_avail = 64u << 20;
int32_t sceKernelAvailableFlexibleMemorySize(size_t *o) { *o = g_flex_avail; return 0; }
int32_t sceKernelMapFlexibleMemory(void **a, size_t len, int prot, int flags) {
    (void)prot; (void)flags;
    void *p = mmap((void *)0x0900000000ull, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (p == MAP_FAILED) return -1;
    *a = p;
    return 0;
}
int32_t sceKernelMunmap(void *a, size_t len) {
    if (a && len) munmap(a, len);
    return 0;
}

static uintptr_t g_vq_lo = 0, g_vq_hi = 0;
int32_t sceKernelVirtualQuery(const void *addr, int flags, OrbisKernelVirtualQueryInfo *info, size_t infoSize) {
    (void)flags; (void)infoSize;
    uintptr_t a = (uintptr_t)addr;
    if ((a >= g_vq_lo && a < g_vq_hi) || (a >= 0x0900000000ull && a < 0x0980000000ull)) {
        memset(info, 0, sizeof(*info));
        info->unk01 = (void *)(a & ~0xFFFFull);
        info->unk02 = (void *)((a & ~0xFFFFull) + 0x1000000ull);
        info->unk04 = 0x33;
        info->isCommitted = 1;
        info->isDirectMemory = 1;
        return 0;
    }
    return -1;
}
int32_t sceKernelQueryMemoryProtection(void *addr, void **start, void **end, int32_t *prot) {
    uintptr_t a = (uintptr_t)addr;
    if ((a >= g_vq_lo && a < g_vq_hi) || (a >= 0x0900000000ull && a < 0x0980000000ull)) {
        if (start) *start = (void *)(a & ~0xFFFFull);
        if (end) *end = (void *)((a & ~0xFFFFull) + 0x1000000ull);
        if (prot) *prot = 0x33;
        return 0;
    }
    return -1;
}

static char g_bb_dir[512];
static void map_bb_path(const char *path, char *out, size_t cap) {
    if (g_bb_dir[0] && strncmp(path, "/data/bb_probe/", 15) == 0)
        snprintf(out, cap, "%s/%s", g_bb_dir, path + 15);
    else
        snprintf(out, cap, "%s", path);
}
static FILE *host_fopen(const char *path, const char *mode) {
    char p[640];
    map_bb_path(path, p, sizeof(p));
    return fopen(p, mode);
}
static int host_rename(const char *src, const char *dst) {
    char s[640], d[640];
    map_bb_path(src, s, sizeof(s));
    map_bb_path(dst, d, sizeof(d));
    int r = rename(s, d);
    if (r == 0 && strncmp(dst, "/data/bb_probe/", 15) == 0) {
        FILE *f = fopen(d, "rb");
        if (f) {
            char buf[2048];
            size_t n = fread(buf, 1, sizeof(buf) - 1u, f);
            buf[n] = 0;
            fclose(f);
            fs_set(dst, buf);
        }
    }
    return r;
}

static char g_log[131072];
static size_t g_log_len = 0;
static void log_clear(void) { g_log_len = 0; g_log[0] = 0; }
static int log_seen(const char *s) { return strstr(g_log, s) != NULL; }
void lg(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
void lg(const char *fmt, ...) {
    char b[512];
    va_list ap; va_start(ap, fmt);
    int k = vsnprintf(b, sizeof(b), fmt, ap);
    va_end(ap);
    if (k <= 0) return;
    size_t n = (size_t)k < sizeof(b) ? (size_t)k : sizeof(b) - 1u;
    if (g_log_len + n + 1u < sizeof(g_log)) {
        memcpy(g_log + g_log_len, b, n);
        g_log_len += n;
        g_log[g_log_len] = 0;
    }
}

uint32_t gv_rsrc_gvc8[2] = { 0x111u, 0x222u };
uint32_t gv_rsrc_gv8[2] = { 0, 0 };
uint32_t gv_rsrc_warp8g[2] = { 0, 0 };
uint32_t gv_rsrc_gvz8[2] = { 0, 0 };
volatile int g_gv_cal_winner = -1, g_gv_cal_locked = 0;

#define fopen  host_fopen
#define rename host_rename
#include "gv.c"
#undef fopen
#undef rename

#define prof_write host_prof_io_write
#include "profile.c"
#undef prof_write
#include "profile_pairs.c"

#define ASSERT(c) do { if (!(c)) { \
    size_t _o = g_log_len > 2000u ? g_log_len - 2000u : 0u; \
    printf("LOG TAIL:\n%s\nASSERT FAILED line %d: %s\n", g_log + _o, __LINE__, #c); \
    fflush(stdout); exit(1); \
} } while (0)
#define PKT3_RAW(op, cnt) ((3u << 30) | ((((uint32_t)(cnt)) & 0x3FFFu) << 16) | ((uint32_t)(op) << 8))

static size_t g_notes_file_off = 0;
static size_t gvw_file_size(void) {
    char p[640];
    snprintf(p, sizeof(p), "%s/gvw-CUSA13323.txt", g_bb_dir);
    FILE *f = fopen(p, "rb");
    if (!f) return 0;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fclose(f);
    return sz > 0 ? (size_t)sz : 0u;
}
static void notes_clear(void) {
    gvw_flush();
    g_notes_file_off = gvw_file_size();
}
static int note_seen(const char *s) {
    gvw_flush();
    char p[640];
    snprintf(p, sizeof(p), "%s/gvw-CUSA13323.txt", g_bb_dir);
    FILE *f = fopen(p, "rb");
    if (!f) return 0;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    if (sz <= 0 || (size_t)sz <= g_notes_file_off) { fclose(f); return 0; }
    size_t len = (size_t)sz - g_notes_file_off;
    static char buf[131072];
    if (len >= sizeof(buf)) len = sizeof(buf) - 1u;
    fseek(f, (long)g_notes_file_off, SEEK_SET);
    size_t n = fread(buf, 1, len, f);
    buf[n] = 0;
    fclose(f);
    return strstr(buf, s) != NULL;
}

static void *test_gv_alloc(size_t len, size_t align, int type) {
    (void)align; (void)type;
    void *p = mmap((void *)0x0920000000ull, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    return p == MAP_FAILED ? NULL : p;
}

static void emit_ctx(uint32_t *dcb, uint32_t *n, uint32_t off, uint32_t v) {
    dcb[(*n)++] = PKT3_RAW(0x69, 1); dcb[(*n)++] = off; dcb[(*n)++] = v;
}
static void emit_cb0(uint32_t *dcb, uint32_t *n, uint64_t base, uint32_t w, uint32_t h, uint32_t fmt, uint32_t num) {
    uint32_t ah = (h + 7u) & ~7u;
    emit_ctx(dcb, n, 0x202u, 1u << 4);
    emit_ctx(dcb, n, 0x08Eu, 0xFu);
    emit_ctx(dcb, n, 0x08Fu, 0xFu);
    emit_ctx(dcb, n, 0x318u, (uint32_t)(base >> 8));
    emit_ctx(dcb, n, 0x319u, w / 8u - 1u);
    emit_ctx(dcb, n, 0x31Au, w * ah / 64u - 1u);
    emit_ctx(dcb, n, 0x31Cu, (fmt << 2) | (num << 8));
    emit_ctx(dcb, n, 0x31Du, 14u);
    union { float f; uint32_t u; } sx = { (float)w * 0.5f }, ox = { (float)w * 0.5f }, sy = { -(float)h * 0.5f }, oy = { (float)h * 0.5f };
    emit_ctx(dcb, n, 0x10Fu, sx.u); emit_ctx(dcb, n, 0x110u, ox.u);
    emit_ctx(dcb, n, 0x111u, sy.u); emit_ctx(dcb, n, 0x112u, oy.u);
}
static void emit_depth(uint32_t *dcb, uint32_t *n, uint64_t zbase) {
    emit_ctx(dcb, n, 0x010u, (3u << 0));           // DB_Z_INFO: Z32F, tile 0
    emit_ctx(dcb, n, 0x012u, (uint32_t)(zbase >> 8));
    emit_ctx(dcb, n, 0x014u, (uint32_t)(zbase >> 8));
    emit_ctx(dcb, n, 0x016u, (1920u / 8u - 1u) | ((1088u / 8u - 1u) << 11));
    emit_ctx(dcb, n, 0x017u, 1920u * 1088u / 64u - 1u);
    emit_ctx(dcb, n, 0x200u, (1u << 1) | (1u << 2) | (4u << 4)); // Z_ENABLE | Z_WRITE | ZFUNC_GREATER
}
static void emit_draws(uint32_t *dcb, uint32_t *n, int count) {
    for (int i = 0; i < count; i++) {
        dcb[(*n)++] = PKT3_RAW(0x2D, 1);
        dcb[(*n)++] = 3u;
        dcb[(*n)++] = 2u;
    }
}
static void emit_tsharp_sample(uint32_t *dcb, uint32_t *n, uint32_t sh_off, uint64_t base, uint32_t w, uint32_t h) {
    dcb[(*n)++] = PKT3_RAW(0x10, 0);
    dcb[(*n)++] = 0x68750005u;
    dcb[(*n)++] = PKT3_RAW(0x76, 8);
    dcb[(*n)++] = sh_off;
    dcb[(*n)++] = (uint32_t)(base >> 8);
    dcb[(*n)++] = ((uint32_t)((base >> 40) & 0x3Fu)) | (5u << 20) | (7u << 26);
    dcb[(*n)++] = (w - 1u) | ((h - 1u) << 14);
    dcb[(*n)++] = (9u << 28) | (14u << 20);
    dcb[(*n)++] = (w - 1u) << 13;
    dcb[(*n)++] = 0u; dcb[(*n)++] = 0u; dcb[(*n)++] = 0u;
}

static void reset_runtime(const char *title, const char *ver, const char *gvscan_txt, const char *gvwide_txt,
                          const char *cam_txt, uint8_t *gpu_stub) {
    if (g_scan_only) gv_scan_only_stop(NULL);
    else {
        g_scan_only = 1;
        gv_scan_only_stop(NULL);
    }
    memset(&GC, 0, sizeof(GC));
    memset(&GCAM, 0, sizeof(GCAM));
    memset(GCS, 0, sizeof(GCS));
    memset(&GP, 0, sizeof(GP));
    memset(GPS, 0, sizeof(GPS));
    memset(&GQ, 0, sizeof(GQ));
    g_camcb = 0; g_gvc_cam[0] = 0; g_gvc_cam_dirty = 0;
    g_gvc_req = 0; g_gvc_vgood = 0; g_gvc_zgood = 0;
    g_search_locked = 0; g_mv_done = 0; g_cam_only_scan = 0;
    g_cam_only_t_last = 0; g_cam_only_us = 0; g_cam_only_zero = 0;
    g_ps_frames = 0;
    memset((void *)g_ps_calls, 0, sizeof(g_ps_calls));
    memset((void *)g_ps_dw, 0, sizeof(g_ps_dw));
#if GV_FIT
    memset((void *)&g_gvf_box, 0, sizeof(g_gvf_box));
    g_mvinv_req = 0;
#endif
    strcpy(g_cur_title, title);
    strcpy(g_cur_ver, ver);
    strcpy(g_title, title);
    strcpy(g_appver, ver);
    fs_clear();
    if (gvscan_txt) fs_set(GV_DIR "/gv_scan", gvscan_txt);
    if (gvwide_txt) fs_set(GV_DIR "/gv_wide", gvwide_txt);
    if (cam_txt) fs_set(GV_DIR "/cam_cb", cam_txt);
    fs_set(GV_DIR "/profile", "*\n");

    ASSERT(gv_probe_load(test_gv_alloc) == 1);
    uint64_t disp[2] = { g_vq_lo + (56u << 20), g_vq_lo + (68u << 20) };
    gv_set_shaders(gpu_stub, 256u, 512u, 768u, 1024u);
    gv_set_display(disp, 2, 1920u, 1080u);
    gv_start(1);
    g_pd_dpitch = 1920u; g_pd_dtile = 14u; g_pd_dfmt = 10u; g_pd_rate = 1000u;
    log_clear();
    notes_clear();
}

int main(int argc, char **argv) {
    if (argc > 1) snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    size_t arena_sz = 96u << 20;
    uint8_t *arena = (uint8_t *)mmap((void *)0x0880000000ull, arena_sz, PROT_READ | PROT_WRITE,
                                     MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    ASSERT(arena != MAP_FAILED && (uintptr_t)arena < (1ull << 47));
    g_vq_lo = (uintptr_t)arena;
    g_vq_hi = g_vq_lo + arena_sz;
    uint8_t *gpu_stub = arena + (84u << 20);

    uint64_t z_addr    = g_vq_lo + (8u << 20);
    uint64_t vel_addr  = g_vq_lo + (20u << 20);
    uint64_t half_addr = g_vq_lo + (32u << 20);
    uint64_t col_addr  = g_vq_lo + (40u << 20);

    void *od[GV_MAXE]; uint32_t os[GV_MAXE]; void *oc[GV_MAXE]; uint32_t ocs[GV_MAXE];

    // =========================================================================
    // T1: SEARCH budgets + removal of 24/64 piece limit (80-piece heavy frame)
    // =========================================================================
    reset_runtime("CUSA13323", "02.19", "*\n", NULL, "* shadow\n", gpu_stub);
    ASSERT(g_mvsearch == 1 && g_gvscan == 1 && gv_search_locked() == 0);
    ASSERT(g_scan_cpu_ms == 15000u);
    ASSERT(R.rs.gap == GVS_SEARCH_GAP && R.rs.max_pieces == PM4_RS_PIECES_MAX);
    ASSERT(probe_pause_us(0) == 1000000u && probe_pause_us(1) == 2000000u);
    P.empty = ZFG_EMPTY_FAST + 6u;
    ASSERT(probe_pause_us(0) == 4000000u);
    P.empty = 0;

    // Explicit walk=18 in gv_wide (!g_gvscan) stays honored while default gets 25 ms
    reset_runtime("CUSA13323", "02.19", NULL, "CUSA13323 walk=18\n", NULL, gpu_stub);
    g_scan_state = 1;
    frame_begin();
    ASSERT(R.pf.budget_us == 18000u);
    R.begun = 0; g_scan_state = 0; pm4_resume_abort(&R.rs);

    reset_runtime("CUSA13323", "02.19", "* min=1 cpu=60000\n", NULL, "* shadow\n", gpu_stub);
    g_scan_state = 1;
    frame_begin();
    ASSERT(R.pf.budget_us == 25000u);
    R.begun = 0; pm4_resume_abort(&R.rs);

    // Build 80 submit calls (each 4 draws = 320 draws total): > 24 and > 64 pieces!
    uint32_t *calls[80];
    uint32_t call_dw[80];
    uint32_t *dcb_pool = (uint32_t *)(arena + (1u << 20));
    uint32_t off = 0;
    for (int c = 0; c < 80; c++) {
        calls[c] = dcb_pool + off;
        uint32_t n = 0;
        if (c == 0) {
            emit_depth(calls[c], &n, z_addr);
            emit_cb0(calls[c], &n, vel_addr, 1920u, 1080u, 5u, 7u);
        } else if (c == 40) {
            emit_cb0(calls[c], &n, half_addr, 960u, 540u, 5u, 7u);
        } else if (c == 79) {
            emit_cb0(calls[c], &n, col_addr, 1920u, 1080u, 10u, 4u);
            emit_tsharp_sample(calls[c], &n, 0x00Cu, vel_addr, 1920u, 1080u);
            emit_tsharp_sample(calls[c], &n, 0x014u, half_addr, 960u, 540u);
        }
        emit_draws(calls[c], &n, 66);
        call_dw[c] = n;
        off += (n + 15u) & ~15u;
    }

    // Arm scan #1 and make every 64 packets exceed the 25 ms fine budget so the 80-call frame takes > 70 pieces
    g_scan_state = 1;
    int frames_run = 0;
    while (g_scan_state == 1 && frames_run < 400) {
        frames_run++;
        for (int c = 0; c < 80; c++) {
            void *dcbs[1] = { calls[c] };
            uint32_t szs[1] = { call_dw[c] * 4u };
            g_clock_step_per_pkt = 26000u;
            gv_rewrite(1u, dcbs, szs, NULL, NULL, od, os, oc, ocs, c == 79 ? 1 : 0);
            g_clock_step_per_pkt = 0;
        }
        gv_frame_end();
    }
    ASSERT(g_scan_state == 2);
    g_now += 10000u;
    gv_io_tick();
    ASSERT(P.scans == 1u);
    ASSERT(g_scan_rs.result == PM4_RS_DONE);
    ASSERT(g_scan_rs.pieces >= 70u);   // well past old 24 and 64 piece limits!
    ASSERT(g_scan.draws == 80u * 66u);
    ASSERT(log_seen("complete") && !log_seen("piece limit"));
    ASSERT(Z.ok == 1 && Z.addr == z_addr);
    ASSERT(V.ok == 1 && V.addr == vel_addr);
    printf("T1 SEARCH budgets (25 ms, gap 1, 1s/2s/4s, cpu 15 s) + 80-piece frame completed (%u pieces, %u draws, 0 piece limit)\n",
           g_scan_rs.pieces, g_scan.draws);

    // =========================================================================
    // T2: SEARCH -> LOCKED -> SEARCH (with KEEPVEC) -> LOCKED
    // =========================================================================
    uint32_t tdesc[8], tbytes = 0, vgen = 0, zbytes = 0, zgen = 0;
    uint64_t vaddr_out = 0, zaddr_out = 0;
    float vscale = 0.0f;
    int zrev_out = 0;
    ASSERT(gv_mvfg_target(tdesc, &vaddr_out, &tbytes, &vgen, &vscale) == 1 && vaddr_out == vel_addr);
    ASSERT(gv_zfg_target(tdesc, &zaddr_out, &zbytes, &zrev_out, &zgen) == 1 && zaddr_out == z_addr);

    // Let gvc_tick observe V.gen = 2 before canvas checks accumulate (as on PS4 where bb_io ticks every 10 ms)
    g_now += 10000u;
    gv_io_tick();

    // Arm fake pending scanner/pair/cam/gvfit work right before confirmation to prove LOCKED cleans it all up
    g_scan_state = 1;
    GP.want = 2;
    GCAM.want = 2;
    float dummy_st[192] = { 0 };
    gv_mvfg_fit(dummy_st, vgen);
#if GV_FIT
    ASSERT(g_gvf_box.full == 1u);
#endif

    for (int i = 0; i < 30; i++) { gv_mvfg_good(); gv_zfg_good(); }
    log_clear();
    notes_clear();
    g_now += 20000u;
    gv_io_tick();

    ASSERT(gv_search_locked() == 1);
    ASSERT(log_seen("GVS SEARCH -> LOCKED: scanners off (walk, gvp, pairs, profile, cam)"));
    ASSERT(note_seen("SEARCH -> LOCKED: scanners off (walk, gvp, pairs, profile, cam)"));
    ASSERT(g_scan_state == 0 && GP.want == 0 && GCAM.want == 0);
#if GV_FIT
    ASSERT(g_gvf_box.full == 0u);
#endif

    // Simulate +200 s (covering CUSA13323 86 s -> 192 s) across 300 frames while LOCKED:
    // ZERO new scans, ZERO walks, ZERO submit stats, ZERO gvfit boxes, ZERO pairs/cam/profile activity!
    uint32_t scans_at_lock = P.scans;
    uint32_t walked_at_lock = R.walked;
    uint32_t cam_probes_at_lock = GCAM.probes;
    uint32_t prof_writes_at_lock = g_prof_writes;
    g_ps_frames = 0;
    log_clear();
    notes_clear();

    for (int f = 0; f < 300; f++) {
        void *dcbs[1] = { calls[0] };
        uint32_t szs[1] = { call_dw[0] * 4u };
        gv_note_submit(2, 1u, szs);
        ASSERT(gv_rewrite(1u, dcbs, szs, NULL, NULL, od, os, oc, ocs, 1) == 0);
        gv_frame_flip(0u, 1920u, 14u, 10u, 1000u);
        gv_frame_end();
        gv_mvfg_fit(dummy_st, vgen);
        ASSERT(gv_mvfg_target(tdesc, &vaddr_out, &tbytes, &vgen, &vscale) == 1);
        ASSERT(gv_zfg_target(tdesc, &zaddr_out, &zbytes, &zrev_out, &zgen) == 1);
        g_now += 670000ull;   // 300 * 0.67 s = 201 s (> 120 s ZFG_REFRESH_US, past 192 s!)
        gv_io_tick();
        if (!gv_search_locked()) prof_io_tick(g_cur_title, g_cur_ver, g_now);
    }

    ASSERT(gv_search_locked() == 1);
    ASSERT(P.scans == scans_at_lock);
    ASSERT(R.walked == walked_at_lock);
    ASSERT(g_ps_frames == 0u);
    ASSERT(GP.want == 0 && g_gp_pend < 0);
    ASSERT(GCAM.probes == cam_probes_at_lock && GCAM.want == 0);
    ASSERT(g_prof_writes == prof_writes_at_lock);
#if GV_FIT
    ASSERT(g_gvf_box.full == 0u);
#endif
    ASSERT(!log_seen("GVP scan ") && !note_seen("walk scan "));

    // Drop confirmed vectors -> LOCKED -> SEARCH, KEEPVEC holds off 960x540 decoy and retries vel_addr at +10 s
    gv_mvfg_invalid_gen(vgen);
    g_now += 20000u;
    gv_io_tick();
    ASSERT(gv_search_locked() == 0);
    ASSERT(log_seen("GVS LOCKED -> SEARCH: scanners on (walk, gvp, pairs, profile, cam)"));
    ASSERT(note_seen("LOCKED -> SEARCH: scanners on (walk, gvp, pairs, profile, cam)"));
    ASSERT(g_scan_state == 1);   // immediately re-armed on transition to SEARCH!
    ASSERT(!V.ok || V.addr != half_addr);

    // At +5 s (< 10 s KEEPVEC retry), 960x540 decoy is still held back
    g_now += 5000000ull;
    mvfg_pick();
    ASSERT(!V.ok);

    // At +10.5 s, KEEPVEC / gvcache retries vel_addr ahead of 960x540; 30 good checks -> SEARCH -> LOCKED again!
    g_now += 5500000ull;
    gv_io_tick();
    ASSERT(V.ok && V.addr == vel_addr);
    ASSERT(gv_mvfg_target(tdesc, &vaddr_out, &tbytes, &vgen, &vscale) == 1);
    for (int i = 0; i < 30; i++) gv_mvfg_good();
    log_clear();
    notes_clear();
    g_now += 20000u;
    gv_io_tick();
    ASSERT(gv_search_locked() == 1);
    ASSERT(log_seen("GVS SEARCH -> LOCKED: scanners off (walk, gvp, pairs, profile, cam)"));
    ASSERT(note_seen("SEARCH -> LOCKED: scanners off (walk, gvp, pairs, profile, cam)"));
    printf("T2 SEARCH -> LOCKED (201 s: 0 scans/walks/pairs/profile/gvfit/cam) -> SEARCH (KEEPVEC 10 s retry) -> LOCKED: OK\n");

    // =========================================================================
    // T3a: Velocity GIVE_UP keeps depth + 2.5 s cam-only scans; camera confirm -> LOCKED + free
    // =========================================================================
    reset_runtime("CUSA05571", "01.00", "* min=1\n", NULL, "* shadow\n", gpu_stub);
    ASSERT(g_gvscan == 1 && g_scan_mbs == 0 && g_camcb == 1);

    // Build a simple 1-call gameplay frame with depth + colour (0 velocity RTs)
    uint32_t *cam_dcb = (uint32_t *)(arena + (2u << 20));
    uint32_t cam_ndw = 0;
    emit_depth(cam_dcb, &cam_ndw, z_addr);
    emit_draws(cam_dcb, &cam_ndw, 130);
    emit_cb0(cam_dcb, &cam_ndw, col_addr, 1920u, 1080u, 10u, 4u);
    emit_draws(cam_dcb, &cam_ndw, 10);

    // Run 1 gameplay scan so Z.ok == 1, then allocate GVCAM memory and seed 1 camera candidate
    g_scan_state = 1;
    {
        void *dcbs[1] = { cam_dcb };
        uint32_t szs[1] = { cam_ndw * 4u };
        gv_rewrite(1u, dcbs, szs, NULL, NULL, od, os, oc, ocs, 1);
        gv_frame_end();
    }
    g_now += 10000u;
    gv_io_tick();
    ASSERT(Z.ok == 1 && Z.addr == z_addr && P.scans == 1u);
    ASSERT(gvcam_ensure_mem() == 1 && g_gcm != NULL && g_gcg != NULL);
    GCAM.ncand = 1;
    GCAM.cand[0].used = 1;

    // Trigger velocity time-limit GIVE_UP while cam_cb is still searching (!GCAM.trusted_any)
    g_scan_t_last = g_now;
    g_now += 65000000ull;
    gv_io_tick();

    ASSERT(g_mv_done == 1 && !V.ok);
    ASSERT(g_scan_done == 0 && Z.ok == 1);          // depth & gvcam kept alive for camera!
    ASSERT(g_cam_only_scan == 1 && gvcam_active() == 1 && g_gcm != NULL);
    ASSERT(gv_mvfg_target(tdesc, &vaddr_out, &tbytes, &vgen, &vscale) == 0);
    ASSERT(gv_zfg_target(tdesc, &zaddr_out, &zbytes, &zrev_out, &zgen) == 0); // g_scan_mbs == 0
    ASSERT(log_seen("keeping depth alive, cam-only scan every 2.5 s"));

    // Verify 2.5 s cam-only scan cadence (not armed at +1.5 s, armed at +2.6 s with 10 ms walk budget)
    P.t_scan = g_now;
    g_scan_state = 0;
    g_now += 1500000ull;
    gv_io_tick();
    ASSERT(g_scan_state == 0);
    g_now += 1100000ull;
    gv_io_tick();
    ASSERT(g_scan_state == 1);
    frame_begin();
    ASSERT(R.pf.budget_us == GVS_CAM_WALK_US);
    R.begun = 0; g_scan_state = 0;

    // Camera confirms -> transitions SEARCH -> LOCKED, stores gvcache, frees GVCAM after 4 flips!
    GCAM.emitted_any = 1;
    GCAM.last_emit_frame = R.frames;
    GCAM.trusted_any = 1;
    snprintf(g_gvc_cam, sizeof(g_gvc_cam), "cam 0201a7cca0 bytes 256 vs 4 65535 kind 1 off 0 prev -1 row 2 score 180");
    g_gvc_cam_dirty = 1;
    log_clear();
    notes_clear();
    g_now += 20000u;
    gv_io_tick();

    ASSERT(g_cam_only_scan == 0 && gv_search_locked() == 1);
    ASSERT(log_seen("GVS SEARCH -> LOCKED: scanners off (walk, gvp, pairs, profile, cam)"));
    ASSERT(note_seen("SEARCH -> LOCKED: scanners off (walk, gvp, pairs, profile, cam)"));
    ASSERT(fs_get(GV_DIR "/gvcache-CUSA05571.txt") != NULL &&
           strstr(fs_get(GV_DIR "/gvcache-CUSA05571.txt"), "cam 0201a7cca0") != NULL);

    for (int f = 0; f < 5; f++) {
        gv_frame_end();
        g_now += 16667u;
        gv_io_tick();
    }
    ASSERT(g_gcm == NULL && g_gcg == NULL);
    printf("T3a velocity GIVE_UP -> depth kept + 2.5 s cam-only -> camera trusted -> LOCKED + GVCAM freed: OK\n");

    // =========================================================================
    // T3b: Velocity GIVE_UP + cam_cb finds 0 camera CBs in 6 game scans -> full gv_scan stop
    // =========================================================================
    reset_runtime("CUSA05571", "01.00", "* min=1\n", NULL, "* shadow\n", gpu_stub);
    g_scan_state = 1;
    {
        void *dcbs[1] = { cam_dcb };
        uint32_t szs[1] = { cam_ndw * 4u };
        gv_rewrite(1u, dcbs, szs, NULL, NULL, od, os, oc, ocs, 1);
        gv_frame_end();
    }
    g_now += 10000u;
    gv_io_tick();
    ASSERT(Z.ok == 1 && GCAM.ncand == 0);

    g_scan_t_last = g_now;
    g_now += 65000000ull;
    gv_io_tick();
    ASSERT(g_cam_only_scan == 1 && g_scan_done == 0 && Z.ok == 1);

    for (int k = 0; k < 6; k++) {
        g_now += 2600000ull;
        gv_io_tick();
        ASSERT(g_scan_state == 1);
        void *dcbs[1] = { cam_dcb };
        uint32_t szs[1] = { cam_ndw * 4u };
        gv_rewrite(1u, dcbs, szs, NULL, NULL, od, os, oc, ocs, 1);
        gv_frame_end();
        g_now += 10000u;
        gv_io_tick();
    }
    ASSERT(g_cam_only_scan == 0 && GCAM.done == 1 && g_scan_done == 1 && !Z.ok);
    ASSERT(log_seen("GVS gv_scan: the search is over"));
    printf("T3b velocity GIVE_UP + 6 zero-CB cam-only game scans -> deferred gv_scan stop + Z cleared: OK\n");

    munmap(arena, arena_sz);
    return 0;
}
"""


def static_checks() -> None:
    main_c = (SRC / "main.c").read_text(encoding="utf-8")
    gv_c = (SRC / "gv.c").read_text(encoding="utf-8")

    assert "int gv_search_locked(void);" in main_c
    io_blk = main_c[main_c.index("static void *io_thread(void *arg)"):]
    io_blk = io_blk[:io_blk.index("\nstatic ", 10)]
    assert "if (!gv_search_locked())" in io_blk and "prof_io_tick(" in io_blk

    vout = main_c[main_c.index("int32_t sceVideoOutSubmitFlip_hook("):]
    vout = vout[:vout.index("\n}\n") + 3]
    assert vout.count("if (!gv_search_locked()) prof_flip();") == 2

    assert "SEARCH -> LOCKED: scanners off (walk, gvp, pairs, profile, cam)" in gv_c
    assert "LOCKED -> SEARCH: scanners on (walk, gvp, pairs, profile, cam)" in gv_c

    for fn in ("gv.c", "main.c", "gvcam.h", "pm4scan.c", "pm4scan.h"):
        b = (SRC / fn).read_bytes()
        bad = [i for i, x in enumerate(b) if x >= 128]
        assert not bad, f"{fn} has non-ASCII bytes at {bad[:5]}"

    # Ensure gvcam.h and pm4scan.* are completely untouched vs 3299672 / a684a7e
    chk = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", "3299672^{commit}"], capture_output=True)
    if chk.returncode == 0:
        d = subprocess.run(
            ["git", "-C", str(ROOT), "diff", "--name-only", "3299672", "--",
             "classic/source/gvcam.h", "classic/source/pm4scan.c", "classic/source/pm4scan.h"],
            capture_output=True, text=True, check=True
        ).stdout.strip()
        assert d == "", f"forbidden camera/pm4scan diff vs 3299672: {d}"

    print("T4 static: main.c !gv_search_locked() gates, transition logs, 7-bit ASCII, 0 gvcam.h/pm4scan.* diffs: OK")


def main() -> None:
    try:
        OUT.mkdir(parents=True, exist_ok=True)
        inc = OUT / "inc"
        inc.mkdir(parents=True, exist_ok=True)
        (inc / "Common.h").write_text(COMMON_H, encoding="utf-8")
        c_file = OUT / "driver.c"
        bin_file = OUT / "driver"
        c_file.write_text(DRIVER_C, encoding="utf-8")

        cc = find_cc()
        subprocess.run(
            cc + [
                "-O1", "-g", "-DGV_FIT=1",
                "-I", str(inc), "-I", str(SRC), "-I", str(ROOT / "overlay"),
                str(c_file), str(SRC / "gvfit.c"), str(SRC / "camcb.c"),
                "-o", str(bin_file),
            ],
            check=True
        )
        bb = OUT / "bb_probe"
        bb.mkdir(parents=True, exist_ok=True)
        r = subprocess.run([str(bin_file), str(bb)], capture_output=True, text=True)
        if r.stdout:
            print(r.stdout, end="")
        if r.returncode != 0:
            if r.stderr:
                print(r.stderr[-4000:], file=sys.stderr)
            raise SystemExit(f"test_searchmode driver failed with exit {r.returncode}")

        static_checks()
        print("test_searchmode: ALL TESTS PASSED")
    finally:
        if OUT.exists():
            shutil.rmtree(OUT, ignore_errors=True)


if __name__ == "__main__":
    main()
