#!/usr/bin/env python3
"""physhm creator (stage B, tools/physhm_creator/creator.c): host tests of the creator core with a fake kernel.

The creator is a separate PS4 process (started by an ELF loader) that creates the physhm object the game only opens.
Its core between "/* creator core */" and "/* end creator core */" talks to the kernel through one raw-syscall
pointer, so here every syscall is answered by a fake with a clock.

1. Normal run: stale markers and the stale name are removed first, the object is created with the stage A arguments
   that worked on 11.02 (O_CREAT|O_EXCL|O_RDWR, 0666, type 3), sized 2 MB, mapped 0x03, the pattern written, the
   ready file written; the name is unlinked as soon as the game's attached marker appears; after the done marker the
   view and the fd are released and the ready file removed. Exit 0.
2. The game never attaches: after 600 s the name is unlinked and everything released. Exit 2.
3. Attached but no done: released 120 s after attach. Exit 3.
4. Setup failures (629, ftruncate, mmap): what was taken is released, no ready file. Exit 1.
5. No log file: the run is the same.
6. Source guards: only syscalls 3/4/5/6/10/20/39/73/240/477/480/629/630 in the core (no exit syscall); nothing of
   /dev/dmem, fork, budget, GPU; no libc.
7. Stage C (go flag physhm-c.go, text = target MB, default 32, checked before the stage B flag): the size ladder
   4, 8, 16, 24, 32 MB on "/vcfg-phc" never above the target; each step unmaps the previous view, ftruncates, maps 0x03
   and writes "VCFGPHC1" ^ page per 16 KB page. All good -> 32 MB kept; refused at 32 -> 24; at 16 -> 8 (ftruncate or
   mmap refused: back to the kept size, mapped and patterned again); at 4 -> RESULT CREATOR-NO-POOL, nothing left;
   target 8 -> 8; 40 -> 32; 2 -> NO-POOL without any call. The ready file names the kept size in bytes; after attach
   the creator waits for physhm-c.done up to 30 min (the whole game session), 600 s without a game.
"""
import json
import pathlib
import re
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = (ROOT / "tools" / "physhm_creator" / "creator.c").read_text(encoding="utf-8")


def between(src, a, b):
    s = src.find(a)
    assert s >= 0, f"marker not found: {a}"
    e = src.find(b, s)
    assert e > s, f"marker not found: {b}"
    return src[s:e]


CORE = between(SRC, "/* creator core */", "/* end creator core */")

PRELUDE = r"""
#define PC_HOST_TEST 1
#include <stdint.h>
#include <stddef.h>
extern int printf(const char *, ...);
extern void *malloc(size_t);
extern void free(void *);
extern void exit(int);
static int g_fail = 0;
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #c); g_fail = 1; } } while (0)
"""

FAKES = r"""
typedef struct {
    int log_fail, open_err, trunc_err, map_err, no_go;
    int64_t attach_at_ms, done_at_ms;
    const char *c_go;              /* stage C go flag text (NULL: no physhm-c.go) */
    int trunc_err_mb, map_err_mb;  /* stage C: refuse growing to this size (MB) */
    int back_err;                  /* stage C: refuse the ftruncate back to the kept size */
    int fstat_pages;               /* stage C: fstat reports the size in 16 KB pages */
    int stuck_mb;                  /* stage C: ftruncate to this size "succeeds" but the object stays at the old size */
    int fstat_err;                 /* stage C: fstat refused */
} World;
static World W;
static int64_t now_ms;
static char ev[64]; static int nev;
static char logbuf[16384]; static int nlog;
static char ready[256]; static int nready, ready_exists;
static void *buf; static int phys_open, maps;
static char names[8][32]; static int nnames;
static int bad_sys;
static int64_t map_len, trunc_last, trunc_req, obj_size; static int stage_c, n_fstat;
#define BUF_SZ 0x2000000

static int seq_eq(const char *a, const char *b) { while (*a && *a == *b) { a++; b++; } return *a == *b; }
static void e(char c) { if (nev < 63) ev[nev++] = c; ev[nev] = 0; }
static int ends(const char *p, const char *t) {
    int n = 0, k = 0; while (p[n]) n++; while (t[k]) k++;
    if (k > n) return 0;
    for (int i = 0; i < k; i++) if (p[n - k + i] != t[i]) return 0;
    return 1;
}
static int has(const char *needle) {
    for (int i = 0; i < nlog; i++) { int j = 0; while (needle[j] && i + j < nlog && logbuf[i + j] == needle[j]) j++; if (!needle[j]) return 1; }
    return 0;
}
enum { FD_LOG = 3, FD_READY = 4, FD_POLL = 5, FD_GO = 6, FD_CGO = 7, FD_PHYS = 9 };

static int64_t fsys(int64_t n, int64_t a1, int64_t a2, int64_t a3, int64_t a4, int64_t a5, int64_t a6, int *err) {
    (void)a5; (void)a6;
    *err = 0;
    switch (n) {
    case 4: {   /* write */
        const char *p = (const char *)(intptr_t)a2;
        if (a1 == FD_LOG) for (int64_t i = 0; i < a3 && nlog < (int)sizeof(logbuf) - 1; i++) logbuf[nlog++] = p[i];
        else if (a1 == FD_READY) for (int64_t i = 0; i < a3 && nready < 255; i++) ready[nready++] = p[i];
        else ASSERT(0);
        return a3;
    }
    case 5: {   /* open */
        const char *p = (const char *)(intptr_t)a1;
        ASSERT(ends(p, "") && p[0] == '/');
        if (ends(p, "/physhm-creator.txt")) { ASSERT(a2 == 0x601); if (W.log_fail) { *err = 13; return -1; } return FD_LOG; }
        if (ends(p, stage_c ? "/physhm-c.ready" : "/physhm-b.ready")) { ASSERT(a2 == 0x601); e('R'); ready_exists = 1; nready = 0; return FD_READY; }
        if (ends(p, stage_c ? "/physhm-c.attached" : "/physhm-b.attached")) { ASSERT(a2 == 0); if (W.attach_at_ms && now_ms >= W.attach_at_ms) return FD_POLL; *err = 2; return -1; }
        if (ends(p, stage_c ? "/physhm-c.done" : "/physhm-b.done")) { ASSERT(a2 == 0); if (W.done_at_ms && now_ms >= W.done_at_ms) return FD_POLL; *err = 2; return -1; }
        if (ends(p, "/physhm-c.go")) { ASSERT(a2 == 0); if (!W.c_go) { *err = 2; return -1; } stage_c = 1; return FD_CGO; }
        if (ends(p, "/physhm-b.go")) { ASSERT(a2 == 0); ASSERT(!stage_c); if (W.no_go) { *err = 2; return -1; } return FD_GO; }
        ASSERT(0); *err = 2; return -1;
    }
    case 3: {   /* read: only the stage C go flag */
        ASSERT(a1 == FD_CGO); ASSERT(stage_c);
        char *p = (char *)(intptr_t)a2; int64_t i = 0;
        for (; W.c_go && W.c_go[i] && i < a3; i++) p[i] = W.c_go[i];
        return i;
    }
    case 189: {   /* fstat: st_size at byte 80 of the PS4 struct stat */
        ASSERT(stage_c); ASSERT(a1 == FD_PHYS); n_fstat++;
        if (W.fstat_err) { *err = 9; return -1; }
        uint8_t *st = (uint8_t *)(intptr_t)a2;
        for (int i = 0; i < 120; i++) st[i] = 0xEE;   /* garbage around st_size */
        *(int64_t *)(st + 80) = W.fstat_pages ? obj_size / 0x4000 : obj_size;
        return 0;
    }
    case 6:   /* close */
        if (a1 == FD_PHYS) { e('C'); phys_open = 0; }
        return 0;
    case 10: {   /* unlink */
        const char *p = (const char *)(intptr_t)a1;
        if (stage_c) ASSERT(ends(p, "/physhm-c.ready") || ends(p, "/physhm-c.attached") || ends(p, "/physhm-c.done"));
        else ASSERT(ends(p, "/physhm-b.ready") || ends(p, "/physhm-b.attached") || ends(p, "/physhm-b.done"));
        if (ends(p, stage_c ? "/physhm-c.ready" : "/physhm-b.ready")) ready_exists = 0;
        e('u'); return 0;
    }
    case 73:   /* munmap */
        ASSERT((void *)(intptr_t)a1 == buf); ASSERT(maps == 1); ASSERT(a2 == map_len); if (!stage_c) ASSERT(a2 == 0x200000);
        e('m'); maps--; return 0;
    case 240: {   /* nanosleep */
        const int64_t *ts = (const int64_t *)(intptr_t)a1;
        now_ms += ts[0] * 1000 + ts[1] / 1000000; return 0;
    }
    case 477:   /* mmap */
        e('M');
        ASSERT(a1 == 0); ASSERT(a3 == 3); ASSERT(a4 == 1); ASSERT(a5 == FD_PHYS); ASSERT(a6 == 0);
        if (!stage_c) ASSERT(a2 == 0x200000);
        ASSERT(a2 == trunc_last); ASSERT(a2 <= BUF_SZ); ASSERT(maps == 0);   /* one view at a time, of the object's size */
        if (stage_c) ASSERT(a2 == obj_size);   /* never a view (and so no touch) beyond what fstat confirmed */
        if (W.map_err) { *err = W.map_err; return -1; }
        if (W.map_err_mb && a2 == ((int64_t)W.map_err_mb << 20)) { *err = 12; return -1; }
        maps++; map_len = a2;
        for (int64_t i = 0; i < a2 / 0x4000; i++) ((volatile uint64_t *)buf)[i * 2048] = 0;   /* a fresh view: no pattern */
        return (int64_t)(intptr_t)buf;
    case 480:   /* ftruncate */
        e('T'); ASSERT(a1 == FD_PHYS); if (!stage_c) ASSERT(a2 == 0x200000);
        ASSERT(maps == 0);   /* never resized under a live view */
        { int64_t req = a2; if (req > trunc_req) trunc_req = req; else if (W.back_err && req < trunc_req) { *err = 22; return -1; } }
        if (W.trunc_err) { *err = W.trunc_err; return -1; }
        if (W.trunc_err_mb && a2 == ((int64_t)W.trunc_err_mb << 20)) { *err = 12; return -1; }
        if (W.back_err && a2 < trunc_req) { *err = 22; return -1; }
        trunc_last = a2;
        if (!(W.stuck_mb && a2 == ((int64_t)W.stuck_mb << 20))) obj_size = a2;
        return 0;
    case 629: {
        e('P');
        const char *p = (const char *)(intptr_t)a1; int i = 0; for (; p[i] && i < 31; i++) names[nnames & 7][i] = p[i]; names[nnames & 7][i] = 0; nnames++;
        ASSERT(a2 == 0x0a02); ASSERT(a3 == 0666); ASSERT(a4 == 3);
        { const char *w = stage_c ? "/vcfg-phc" : "/vcfg-phb"; int same = 1;
          for (int k = 0; p[k] || w[k]; k++) if (p[k] != w[k]) { same = 0; break; } ASSERT(same); }
        if (W.open_err) { *err = W.open_err; return -1; }
        phys_open = 1; return FD_PHYS;
    }
    case 630: {
        e('X');
        const char *p = (const char *)(intptr_t)a1; int same = 1; const char *w = stage_c ? "/vcfg-phc" : "/vcfg-phb";
        for (int i = 0; p[i] || w[i]; i++) if (p[i] != w[i]) { same = 0; break; }
        ASSERT(same);
        return 0;
    }
    case 20: return 77;   /* getpid */
    case 39: return 1;    /* getppid */
    default: bad_sys = 1; *err = 78; return -1;
    }
}
static const PcOps OPS = { fsys };

static int run(World w) {
    W = w; now_ms = 0; nev = 0; ev[0] = 0; nlog = 0; nready = 0; ready_exists = 0; phys_open = 0; maps = 0; nnames = 0; bad_sys = 0;
    map_len = 0; trunc_last = 0; trunc_req = 0; obj_size = 0; stage_c = 0; n_fstat = 0;
    for (int i = 0; i < (int)sizeof(logbuf); i++) logbuf[i] = 0;
    for (int i = 0; i < 256; i++) ready[i] = 0;
    return pc_main(&OPS);
}
"""

TESTS = r"""
int main(void) {
    buf = malloc(BUF_SZ);
    World z = {0};
    {   /* 1. normal */
        World w = z; w.attach_at_ms = 5000; w.done_at_ms = 8000;
        int rc = run(w);
        ASSERT(rc == 0); ASSERT(seq_eq(ev, "uuuXPTMRXmCu")); ASSERT(!bad_sys);
        ASSERT(!phys_open); ASSERT(maps == 0); ASSERT(!ready_exists);
        volatile uint64_t *q = (volatile uint64_t *)buf; int bad = 0;
        for (int i = 0; i < 128; i++) if (q[i * 2048] != (0x5643464750484231ull ^ (uint64_t)i)) bad++;
        ASSERT(bad == 0);
        ASSERT(seq_eq(ready, "vcfg-phb 1\nname /vcfg-phb\nsize 2097152\npid 77\n"));
        ASSERT(has("attached")); ASSERT(has("RESULT CREATOR-OK"));
        ASSERT(now_ms >= 8000 && now_ms < 9000);
    }
    {   /* 2. never attaches */
        World w = z; int rc = run(w);
        ASSERT(rc == 2); ASSERT(seq_eq(ev, "uuuXPTMRXmCu")); ASSERT(has("RESULT CREATOR-NO-GAME"));
        ASSERT(now_ms >= 600000 && now_ms < 601000); ASSERT(!phys_open && maps == 0 && !ready_exists);
    }
    {   /* 3. attached, no done */
        World w = z; w.attach_at_ms = 1000; int rc = run(w);
        ASSERT(rc == 3); ASSERT(seq_eq(ev, "uuuXPTMRXmCu")); ASSERT(has("RESULT CREATOR-NO-DONE"));
        ASSERT(now_ms >= 121000 && now_ms < 122500);
    }
    {   /* 4. setup failures */
        World w = z; w.open_err = 22; int rc = run(w);
        ASSERT(rc == 1); ASSERT(seq_eq(ev, "uuuXP")); ASSERT(has("errno 22")); ASSERT(has("RESULT CREATOR-FAILED"));
        w = z; w.trunc_err = 12; rc = run(w);
        ASSERT(rc == 1); ASSERT(seq_eq(ev, "uuuXPTXC")); ASSERT(!phys_open);
        w = z; w.map_err = 12; rc = run(w);
        ASSERT(rc == 1); ASSERT(seq_eq(ev, "uuuXPTMXC")); ASSERT(!phys_open); ASSERT(!ready_exists);
    }
    {   /* 5. no log file */
        World w = z; w.log_fail = 1; w.attach_at_ms = 100; w.done_at_ms = 200; int rc = run(w);
        ASSERT(rc == 0); ASSERT(seq_eq(ev, "uuuXPTMRXmCu")); ASSERT(nlog == 0);
    }
    {   /* 6. task #4: no go flag -> the context is not confirmed as a standalone process, so refuse and take nothing.
           Nothing is created or mapped and no name is touched; _start returns (never exit), so a host process lives on. */
        World w = z; w.no_go = 1; w.attach_at_ms = 100; w.done_at_ms = 200; int rc = run(w);
        ASSERT(rc == 4); ASSERT(seq_eq(ev, "")); ASSERT(!bad_sys);
        ASSERT(!phys_open); ASSERT(maps == 0); ASSERT(!ready_exists);
        ASSERT(has("RESULT CREATOR-REFUSED"));
    }
    /* ---- 7. stage C: size ladder 4, 8, 16, 24, 32 MB ---- */
    {   /* all steps good, default target (empty go flag) -> 32 MB */
        World w = z; w.c_go = ""; w.no_go = 1; w.attach_at_ms = 5000; w.done_at_ms = 8000;
        int rc = run(w);
        ASSERT(rc == 0); ASSERT(stage_c); ASSERT(!bad_sys);
        ASSERT(seq_eq(ev, "uuuXPTMmTMmTMmTMmTMRXmCu"));
        ASSERT(seq_eq(ready, "vcfg-phc 1\nname /vcfg-phc\nsize 33554432\npid 77\n"));
        ASSERT(has("stage C target 32 MB (default)")); ASSERT(has("RESULT CREATOR-OK 32 MB"));
        volatile uint64_t *q = (volatile uint64_t *)buf; int bad = 0;
        for (int i = 0; i < 2048; i++) if (q[i * 2048] != (0x5643464750484331ull ^ (uint64_t)i)) bad++;
        ASSERT(bad == 0);
        ASSERT(!phys_open && maps == 0 && !ready_exists);
        ASSERT(now_ms >= 8000 && now_ms < 9000);
    }
    {   /* the go flag text "32\n" is the same; a stage B flag lying around is not looked at */
        World w = z; w.c_go = "32\n"; w.attach_at_ms = 100; w.done_at_ms = 200;
        int rc = run(w);
        ASSERT(rc == 0); ASSERT(seq_eq(ev, "uuuXPTMmTMmTMmTMmTMRXmCu")); ASSERT(has("stage C target 32 MB (go flag)"));
    }
    {   /* ftruncate to 32 MB refused -> back to 24 MB, mapped and patterned again */
        World w = z; w.c_go = "32"; w.trunc_err_mb = 32; w.attach_at_ms = 100; w.done_at_ms = 200;
        int rc = run(w);
        ASSERT(rc == 0); ASSERT(seq_eq(ev, "uuuXPTMmTMmTMmTMmTTMRXmCu"));
        ASSERT(seq_eq(ready, "vcfg-phc 1\nname /vcfg-phc\nsize 25165824\npid 77\n"));
        ASSERT(has("step 32 MB refused: keep 24 MB")); ASSERT(has("RESULT CREATOR-OK 24 MB"));
        volatile uint64_t *q = (volatile uint64_t *)buf; int bad = 0;
        for (int i = 0; i < 1536; i++) if (q[i * 2048] != (0x5643464750484331ull ^ (uint64_t)i)) bad++;
        ASSERT(bad == 0); ASSERT(!phys_open && maps == 0 && !ready_exists);
    }
    {   /* mmap of 32 MB refused -> 24 MB */
        World w = z; w.c_go = "32"; w.map_err_mb = 32; w.attach_at_ms = 100; w.done_at_ms = 200;
        int rc = run(w);
        ASSERT(rc == 0); ASSERT(seq_eq(ev, "uuuXPTMmTMmTMmTMmTMTMRXmCu"));
        ASSERT(seq_eq(ready, "vcfg-phc 1\nname /vcfg-phc\nsize 25165824\npid 77\n"));
    }
    {   /* refused at 16 MB -> keep 8 MB, no 24/32 step tried */
        World w = z; w.c_go = "32"; w.trunc_err_mb = 16; w.attach_at_ms = 100; w.done_at_ms = 200;
        int rc = run(w);
        ASSERT(rc == 0); ASSERT(seq_eq(ev, "uuuXPTMmTMmTTMRXmCu"));
        ASSERT(seq_eq(ready, "vcfg-phc 1\nname /vcfg-phc\nsize 8388608\npid 77\n"));
        ASSERT(has("RESULT CREATOR-OK 8 MB")); ASSERT(!has("step 24 MB"));
        volatile uint64_t *q = (volatile uint64_t *)buf; int bad = 0;
        for (int i = 0; i < 512; i++) if (q[i * 2048] != (0x5643464750484331ull ^ (uint64_t)i)) bad++;
        ASSERT(bad == 0);
    }
    {   /* refused at 4 MB (ftruncate, or mmap) -> NO-POOL: name unlinked, fd closed, no ready file */
        World w = z; w.c_go = "32"; w.trunc_err_mb = 4; w.attach_at_ms = 100; w.done_at_ms = 200;
        int rc = run(w);
        ASSERT(rc == 5); ASSERT(seq_eq(ev, "uuuXPTXC")); ASSERT(has("RESULT CREATOR-NO-POOL"));
        ASSERT(!phys_open && maps == 0 && !ready_exists); ASSERT(nready == 0);
        w = z; w.c_go = "32"; w.map_err_mb = 4; rc = run(w);
        ASSERT(rc == 5); ASSERT(seq_eq(ev, "uuuXPTMXC")); ASSERT(has("RESULT CREATOR-NO-POOL"));
        ASSERT(!phys_open && maps == 0 && !ready_exists);
    }
    {   /* target 8: never above it */
        World w = z; w.c_go = "8"; w.attach_at_ms = 100; w.done_at_ms = 200;
        int rc = run(w);
        ASSERT(rc == 0); ASSERT(seq_eq(ev, "uuuXPTMmTMRXmCu")); ASSERT(has("RESULT CREATOR-OK 8 MB"));
        w.c_go = "20"; rc = run(w);   /* 20: 4, 8, 16 */
        ASSERT(rc == 0); ASSERT(seq_eq(ev, "uuuXPTMmTMmTMRXmCu")); ASSERT(has("RESULT CREATOR-OK 16 MB"));
        w.c_go = "40"; rc = run(w);   /* capped to 32 */
        ASSERT(rc == 0); ASSERT(seq_eq(ev, "uuuXPTMmTMmTMmTMmTMRXmCu")); ASSERT(has("capped to 32"));
        w.c_go = "2"; rc = run(w);    /* below the first step: nothing at all */
        ASSERT(rc == 5); ASSERT(seq_eq(ev, "")); ASSERT(has("RESULT CREATOR-NO-POOL")); ASSERT(!bad_sys);
    }
    {   /* the way back to the kept size refused: everything released, CREATOR-FAILED */
        World w = z; w.c_go = "32"; w.trunc_err_mb = 16; w.back_err = 1;
        int rc = run(w);
        ASSERT(rc == 1); ASSERT(seq_eq(ev, "uuuXPTMmTMmTTXC")); ASSERT(has("RESULT CREATOR-FAILED at ftruncate back"));
        ASSERT(!phys_open && maps == 0 && !ready_exists);
    }
    {   /* no game: 600 s, then released */
        World w = z; w.c_go = "32"; int rc = run(w);
        ASSERT(rc == 2); ASSERT(has("RESULT CREATOR-NO-GAME")); ASSERT(now_ms >= 600000 && now_ms < 601000);
        ASSERT(!phys_open && maps == 0 && !ready_exists);
    }
    {   /* attached, no done: the creator stays 30 min (the game session), then releases */
        World w = z; w.c_go = "32"; w.attach_at_ms = 1000; int rc = run(w);
        ASSERT(rc == 3); ASSERT(has("RESULT CREATOR-NO-DONE")); ASSERT(seq_eq(ev, "uuuXPTMmTMmTMmTMmTMRXmCu"));
        ASSERT(now_ms >= 1801000 && now_ms < 1802500);
        ASSERT(!phys_open && maps == 0 && !ready_exists);
    }
    {   /* done at minute 20: still there, released then */
        World w = z; w.c_go = "32"; w.attach_at_ms = 1000; w.done_at_ms = 1200000; int rc = run(w);
        ASSERT(rc == 0); ASSERT(now_ms >= 1200000 && now_ms < 1201000);
    }
    {   /* review C1: fstat in 16 KB pages is accepted the same way */
        World w = z; w.c_go = "32"; w.fstat_pages = 1; w.attach_at_ms = 100; w.done_at_ms = 200;
        int rc = run(w);
        ASSERT(rc == 0); ASSERT(seq_eq(ev, "uuuXPTMmTMmTMmTMmTMRXmCu")); ASSERT(n_fstat == 5);
        ASSERT(has("= 16K pages: ok")); ASSERT(has("RESULT CREATOR-OK 32 MB"));
    }
    {   /* review C1: ftruncate to 16 MB "succeeds" but the object stays at 8 MB: no mmap, no touch, keep 8 MB */
        World w = z; w.c_go = "32"; w.stuck_mb = 16; w.attach_at_ms = 100; w.done_at_ms = 200;
        int rc = run(w);
        ASSERT(rc == 0); ASSERT(seq_eq(ev, "uuuXPTMmTMmTTMRXmCu"));
        ASSERT(has("NOT the size asked for")); ASSERT(has("step 16 MB refused: keep 8 MB"));
        ASSERT(seq_eq(ready, "vcfg-phc 1\nname /vcfg-phc\nsize 8388608\npid 77\n"));
        w.stuck_mb = 4; rc = run(w);   /* not even 4 MB: NO-POOL, nothing mapped */
        ASSERT(rc == 5); ASSERT(seq_eq(ev, "uuuXPTXC")); ASSERT(has("RESULT CREATOR-NO-POOL"));
    }
    {   /* review C1: fstat refused -> the step counts as refused */
        World w = z; w.c_go = "32"; w.fstat_err = 1;
        int rc = run(w);
        ASSERT(rc == 5); ASSERT(seq_eq(ev, "uuuXPTXC")); ASSERT(has("RESULT CREATOR-NO-POOL"));
    }
    {   /* stage C open refused */
        World w = z; w.c_go = "32"; w.open_err = 22; int rc = run(w);
        ASSERT(rc == 1); ASSERT(seq_eq(ev, "uuuXP")); ASSERT(has("RESULT CREATOR-FAILED at physhm_open"));
    }
    if (g_fail) { printf("physhm creator tests: FAILED\n"); exit(1); }
    printf("physhm creator tests: all passed\n");
    return 0;
}
"""


def static_checks():
    code = re.sub(r"//[^\n]*", "", SRC)
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
    for bad in ("/dev/dmem", "fork", "budget", "Dmem", "sceGnm", "#include <std", "#include <unistd", "#include <sys"):
        assert bad not in code, f"creator.c must not use {bad}"
    core = re.sub(r"/\*.*?\*/", "", CORE, flags=re.S)
    nums = set(int(n) for n in re.findall(r"PC_SYS\(\s*(\d+)", core))
    assert nums and nums <= {3, 4, 5, 6, 10, 20, 39, 73, 189, 240, 477, 480, 629, 630}, nums
    # review C1: every stage C step and the way back are confirmed by fstat before any page is touched
    assert CORE.count("pc_c_size_ok(c, fd,") == 2
    assert re.search(r"PC_SYS\(\s*477\s*,\s*0\s*,", core), "mmap at address 0 (no MAP_FIXED)"
    assert all(m == "0" for m in re.findall(r"PC_SYS\(\s*477\s*,\s*(\w+)", core)), "every mmap at address 0"
    assert re.search(r"#define\s+PC_C_MB_MAX\s+32\b", SRC) and re.search(r"#define\s+PC_C_MB_DEF\s+32\b", SRC)
    # review B6 / task #4: no relocations and never exit the host.
    # The old static ops table (static const PcOps g_pc_ops = { pc_raw }) forced an R_X86_64_RELATIVE: it must be gone;
    # production calls pc_raw directly, PcOps exists only for the host test (#ifdef PC_HOST_TEST).
    nocmt = re.sub(r"//[^\n]*", "", SRC)
    nocmt = re.sub(r"/\*.*?\*/", "", nocmt, flags=re.S)
    assert not re.search(r"static\s+const\s+PcOps\s+\w+\s*=\s*\{", nocmt), "no static ops table (needs a relocation)"
    assert "noreturn" not in nocmt, "_start must return, never exit the host process"
    assert "#ifdef PC_HOST_TEST" in nocmt, "PcOps indirection is test-only"
    assert re.search(r"#define\s+PC_SYS\([^)]*\)\s*\\?\s*\n?\s*pc_raw\(", nocmt), "production PC_SYS calls pc_raw directly"
    assert not re.search(r"PC_SYS\(\s*1\b", core) and not re.search(r"pc_raw\(\s*1\b", nocmt), "no exit syscall (1)"


def main():
    static_checks()
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    out = pathlib.Path(tempfile.mkdtemp(prefix="physhm_creator_test_"))
    src = out / "t.c"
    src.write_text(PRELUDE + CORE + FAKES + TESTS, encoding="utf-8")
    llvm = pathlib.Path(cfg["llvm_bin"])
    bc = out / "t.bc"
    subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-Wall", "-Wextra", "-Werror",
                    "-fno-builtin", "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True)
    subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], check=True)


if __name__ == "__main__":
    main()
