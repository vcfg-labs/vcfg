#!/usr/bin/env python3
"""physhm probe (stage A, classic/source/physhm_probe.h): host tests of the probe core with a fake kernel layer.

The core between "/* physhm core */" and "/* end physhm core */" is compiled for the host (clang -> LLVM bitcode -> lli,
as test_lowmem_valve.py) with PhOps pointing at fakes; raw syscalls 629/630 cannot run on a PC.

1. No flag file: init leaves the probe off, 20000 ticks make no kernel call and no log line.
2. Flag without this title (another CUSA, a longer id, a substring): off, no calls.
3. Flag with the title: nothing before frame PH_FRAME, one full run at it, never again; every taken object is released
   once (fstat checks the fd, unlink right after open, then munmap 0x33, munmap 0x03, close); 0x33 mapping is never
   touched by the CPU. A 629 answer that is not an empty non-file/dir object stops the probe without touching the fd.
4. Verdicts: creator pays once in flex (PS5-like) or in DM, mapper pays (at mmap or at first touch), not in the game
   budget at all, unclear (noise).
5. Failures: open refused (ENOSYS / EPERM), ftruncate refused, mmap 0x03 refused, pattern mismatch, mmap 0x33 refused,
   munmap refused: the probe frees what it took and stops; never a second run.
6. Source guards: no /dev/dmem, fork, budget syscalls, dmem aliasing, GPU submission, MAP_FIXED; raw syscalls only
   20 / 629 / 630; the plugin calls the probe only through PH_CALL (io thread) and ph_install, never in the flip path.
"""
import json
import pathlib
import re
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
PH_H = (SRC / "physhm_probe.h").read_text(encoding="utf-8")
MAIN_C = (SRC / "main.c").read_text(encoding="utf-8")
HOOKS_H = (SRC / "debug_hooks.h").read_text(encoding="utf-8")


def between(src, a, b):
    s = src.find(a)
    assert s >= 0, f"marker not found: {a}"
    e = src.find(b, s)
    assert e > s, f"marker not found: {b}"
    return src[s:e]


CORE = between(PH_H, "/* physhm core */", "/* end physhm core */")

PRELUDE = r"""
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>
extern int printf(const char *, ...);
extern int _vsnprintf(char *, size_t, const char *, va_list);
extern void *malloc(size_t);
extern void free(void *);
extern void exit(int);
#define vsnprintf _vsnprintf
static int g_fail = 0;
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #c); g_fail = 1; } } while (0)
"""

FAKES = r"""
/* ---- fake kernel ---- */
#define MB 0x100000ll
typedef struct {
    const char *flag;          /* NULL: no flag file */
    int open_err, ok_from, trunc_rc, map03_rc, map33_rc, unmap33_rc, corrupt;
    int64_t trunc_charge, map_charge, touch_charge, dm_charge, noise;
    int ready_at;   /* stage B: frame at which the creator's ready file appears (0: never) */
    int creator_pattern;   /* stage B: the object holds the creator's pattern */
    int fd7_used;   /* fd 7 (the number 629 returns here) was already open before the sweep */
    int fstat_rc, fstat_mode, unlink_fail_first, unlink_fail_all, keep;   /* keep: close does not give the flex back */
    int64_t fstat_size;
} World;
static World W;
static int64_t flex_now, dm_now;
static int n_calls, n_open, n_unlink, n_fstat, n_trunc, n_map, n_unmap, n_close, n_log, n_flag;
static char seq[64]; static int nseq;
static void *bufs[2]; static int nbufs;
static void *va03, *va33;
static int fd_open = 0, maps_alive = 0;
static char last_name[64];
static char lines[200][256]; static int nlines;

static void ev(char c) { if (nseq < 63) seq[nseq++] = c; seq[nseq] = 0; }
static int f_read_flag(char *body, int n) {
    n_flag++;
    if (!W.flag) return -1;
    int i = 0; for (; W.flag[i] && i < n - 1; i++) body[i] = W.flag[i]; body[i] = 0; return i;
}
/* every 629 call: anonymous (SHM_ANON = (char *)1), leading '/', name length, args 2-4 */
typedef struct { int anon, slash, len; long flags, a3, a4; } Try;
static Try tries[32]; static int ntries; static int anon_open;
static long f_open(const char *name, long flags, long mode, long arg4, int *err) {
    n_calls++; n_open++; ev('O');
    Try *t = &tries[ntries < 32 ? ntries++ : 31];
    t->anon = name == (const char *)1; t->flags = flags; t->a3 = mode; t->a4 = arg4; t->slash = 0; t->len = 0;
    if (!t->anon) {
        int i = 0; for (; name[i] && i < 63; i++) last_name[i] = name[i]; last_name[i] = 0;
        t->slash = name[0] == '/'; t->len = i;
    }
    if (W.open_err && n_open <= W.ok_from) { *err = W.open_err; return -1; }
    anon_open = t->anon;
    *err = 0; fd_open = 1; return 7;
}
static long f_unlink(const char *name, int *err) {
    n_calls++; n_unlink++; ev('U');
    ASSERT(name != (const char *)1); ASSERT(!anon_open);   /* an anonymous object has no name to unlink */
    int same = 1; for (int i = 0; name[i] || last_name[i]; i++) if (name[i] != last_name[i]) { same = 0; break; }
    ASSERT(same);
    if (W.unlink_fail_all || (W.unlink_fail_first && n_unlink == 1)) { *err = 2; return -1; }
    *err = 0; return 0;
}
static int f_trunc(int fd, uint64_t size) {
    n_calls++; n_trunc++; ev('T');
    ASSERT(fd == 7); ASSERT(size == 0x200000u);
    if (W.trunc_rc) return W.trunc_rc;
    flex_now -= W.trunc_charge; dm_now -= W.dm_charge; return 0;
}
static int f_map(uint64_t len, int prot, int flags, int fd, void **va) {
    n_calls++; n_map++; ev(prot == 0x33 ? 'G' : 'M');
    ASSERT(len == 0x200000u); ASSERT(flags == 1); ASSERT(fd == 7); ASSERT(fd_open);
    ASSERT(prot == 0x03 || prot == 0x33);
    if (prot == 0x03 && W.map03_rc) return W.map03_rc;
    if (prot == 0x33 && W.map33_rc) return W.map33_rc;
    if (prot == 0x33) ASSERT(va03 != 0);   /* 0x03 first */
    void *b = malloc(0x200000u); bufs[nbufs++] = b; *va = b;
    if (prot == 0x03) {
        va03 = b; volatile uint64_t *w = (volatile uint64_t *)b;
        for (int i = 0; i < 128; i++) w[i * 2048] = W.creator_pattern ? (0x5643464750484231ull ^ (uint64_t)i) : 0;
    }
    else va33 = b;
    /* the 0x33 view gets a canary the probe must not touch */
    if (prot == 0x33) { volatile uint64_t *w = (volatile uint64_t *)b; for (int i = 0; i < 128; i++) w[i * 2048] = 0xCAFEull; }
    maps_alive++;
    flex_now -= W.map_charge;
    return 0;
}
static int f_unmap(void *va, uint64_t len) {
    n_calls++; n_unmap++; ev(va == va33 ? 'g' : 'm');
    ASSERT(len == 0x200000u); ASSERT(va == va03 || va == va33);
    if (va == va33) {
        volatile uint64_t *w = (volatile uint64_t *)va; int ok = 1;
        for (int i = 0; i < 128; i++) if (w[i * 2048] != 0xCAFEull) ok = 0;
        ASSERT(ok);   /* the probe never wrote through the GPU view */
        if (W.unmap33_rc) return W.unmap33_rc;
    }
    maps_alive--;
    if (va == va03) flex_now += W.map_charge + W.touch_charge; else flex_now += W.map_charge;
    return 0;
}
static int f_close(int fd) {
    n_calls++; n_close++; ev('C'); ASSERT(fd == 7); fd_open = 0;
    if (!W.keep) flex_now += W.trunc_charge; dm_now += W.dm_charge; return 0;
}
static int touched = 0;
static int64_t f_flex(void) {
    /* first query after the pattern is written (word 0 no longer zero): charge the touch, corrupt if asked */
    if (va03 && !touched && ((volatile uint64_t *)va03)[0] != 0) {
        touched = 1; flex_now -= W.touch_charge;
        if (W.corrupt) ((volatile uint64_t *)va03)[2048 * 5] ^= 1u;
    }
    flex_now -= W.noise;
    return flex_now;
}
static int64_t f_dm(void) { return dm_now; }
static int f_vq(const void *va, PhVq *q) {
    q->start = (uint64_t)(uintptr_t)va; q->end = q->start + 0x200000u;
    q->prot = va == va33 ? 0x33 : 0x03; q->type = 3; q->flex = 0; q->direct = 0; q->committed = 1; return 0;
}
/* fd scan before the sweep: read-only, no kernel call counted, never after the first 629 */
static int n_fdq, fdq_after_open;
static int f_fd_used(int fd) {
    n_fdq++; if (n_open) fdq_after_open = 1;
    return fd < 3 || (fd == 7 && W.fd7_used);
}
static int f_fstat(int fd, int64_t *size, int *mode) {
    n_calls++; n_fstat++; ev('S'); ASSERT(fd == 7);
    *size = W.fstat_size; *mode = W.fstat_mode ? W.fstat_mode : 0;
    return W.fstat_rc;
}
static int f_pid(void) { return 4242; }
static void f_log(const char *line) {
    n_log++;
    if (nlines < 200) { int i = 0; for (; line[i] && i < 255; i++) lines[nlines][i] = line[i]; lines[nlines][i] = 0; nlines++; }
}
/* stage B handshake files */
static uint32_t cur_frame; static int n_ready_reads;
static char marks[8][64]; static int nmarks;
static int f_read_text(const char *path, char *buf, int n) {
    n_ready_reads++;
    const char *want = "/data/bb_probe/physhm-b.ready";
    int i = 0; while (want[i] && path[i] == want[i]) i++;
    ASSERT(!want[i] && !path[i]);
    if (!W.ready_at || cur_frame < (uint32_t)W.ready_at) return -1;
    const char *t = "vcfg-phb 1\nname /vcfg-phb\nsize 2097152\npid 77\n";
    int k = 0; for (; t[k] && k < n - 1; k++) buf[k] = t[k]; buf[k] = 0; return k;
}
static int f_write_text(const char *path, const char *text) {
    (void)text;
    if (nmarks < 8) { int i = 0; for (; path[i] && i < 63; i++) marks[nmarks][i] = path[i]; marks[nmarks][i] = 0; nmarks++; }
    ev('w'); return 0;
}
static const PhOps OPS = { f_read_flag, f_open, f_unlink, f_trunc, f_map, f_unmap, f_close, f_flex, f_dm, f_vq, f_pid, f_log, f_fstat, f_fd_used,
                           f_read_text, f_write_text };

static int has_line(const char *needle) {
    for (int k = 0; k < nlines; k++) {
        const char *h = lines[k];
        for (int i = 0; h[i]; i++) {
            int j = 0; while (needle[j] && h[i + j] == needle[j]) j++;
            if (!needle[j]) return 1;
        }
    }
    return 0;
}

static void reset(World w) {
    W = w; flex_now = 200 * MB; dm_now = 40 * MB;
    ntries = 0; anon_open = 0; n_fdq = 0; fdq_after_open = 0; cur_frame = 0; n_ready_reads = 0; nmarks = 0;
    n_calls = n_open = n_unlink = n_fstat = n_trunc = n_map = n_unmap = n_close = n_log = n_flag = 0;
    nseq = 0; seq[0] = 0;
    for (int i = 0; i < nbufs; i++) free(bufs[i]);
    nbufs = 0; va03 = va33 = 0; fd_open = 0; maps_alive = 0; touched = 0; nlines = 0; last_name[0] = 0;
    ph_reset_state();
}
static int streq(const char *a, const char *b) { while (*a && *a == *b) { a++; b++; } return *a == *b; }

/* run init + ticks 0..last for title, return number of runs */
static void drive(const char *title, uint32_t last) {
    ph_init(&OPS, title);
    for (uint32_t f = 0; f <= last; f++) { cur_frame = f; ph_tick(&OPS, f); }
}
static int mark_is(int k, const char *tail) {
    if (k >= nmarks) return 0;
    const char *m = marks[k]; int n = 0, t = 0; while (m[n]) n++; while (tail[t]) t++;
    if (t > n) return 0;
    for (int i = 0; i < t; i++) if (m[n - t + i] != tail[i]) return 0;
    return 1;
}
"""

TESTS = r"""
int main(void) {
    World z = {0};
    /* 1. no flag file */
    reset(z);
    drive("CUSA05571", 20000);
    ASSERT(n_flag == 1); ASSERT(g_ph_on == 0); ASSERT(n_calls == 0); ASSERT(n_log == 0);
    ASSERT(g_ph_res.ran == 0);

    /* 2. flag without this title */
    const char *others[] = { "CUSA00411\n", "CUSA055711", "xCUSA05571", "CUSA05571_x", "", "cusa05571" };
    for (int i = 0; i < 6; i++) {
        World w = z; w.flag = others[i]; reset(w);
        drive("CUSA05571", 20000);
        ASSERT(g_ph_on == 0); ASSERT(n_calls == 0); ASSERT(n_log == 0);
    }

    /* 3. PS5-like: creator pays once at ftruncate, maps free */
    {
        World w = z; w.flag = "CUSA00411 CUSA05571\n"; w.trunc_charge = 2 * MB; reset(w);
        ph_init(&OPS, "CUSA05571");
        ASSERT(g_ph_on == 1); ASSERT(n_calls == 0);
        ASSERT(n_log == 1 && has_line("armed"));
        for (uint32_t f = 0; f < PH_FRAME; f++) ph_tick(&OPS, f);
        ASSERT(n_calls == 0);
        ph_tick(&OPS, PH_FRAME);
        ASSERT(g_ph_res.ran == 1);
        ASSERT(streq(seq, "OSUTMGgmC"));
        ASSERT(maps_alive == 0); ASSERT(fd_open == 0);
        ASSERT(g_ph_res.mismatch == 0);
        ASSERT(g_ph_res.verdict == PH_V_CREATOR_ONCE);
        ASSERT(g_ph_res.gpu_rc == 0);
        ASSERT(has_line("RESULT OK-FOR-STAGE-B creator-paid"));
        ASSERT(has_line("VERDICT charge: CREATOR-PAYS-ONCE"));
        ASSERT(has_line("VERDICT gpu_prot: 0x33 ACCEPTED"));
        ASSERT(has_line("VERDICT freed: yes"));
        ASSERT(has_line("/vcfg-ph-4242-1"));
        int c = n_calls;
        for (uint32_t f = PH_FRAME; f < 40000; f++) ph_tick(&OPS, f);
        ASSERT(n_calls == c);   /* once */
        ASSERT(g_ph_res.ran == 1);
    }
    /* tick that jumps over PH_FRAME still runs once */
    {
        World w = z; w.flag = "CUSA05571"; reset(w);
        ph_init(&OPS, "CUSA05571");
        ph_tick(&OPS, 3); ph_tick(&OPS, PH_FRAME + 77); ph_tick(&OPS, PH_FRAME + 78);
        ASSERT(g_ph_res.ran == 1); ASSERT(n_open == 1);
        ASSERT(g_ph_res.verdict == PH_V_NOT_IN_GAME);
        ASSERT(has_line("VERDICT charge: NOT-IN-GAME-FLEX"));
        ASSERT(has_line("RESULT OK-FOR-STAGE-B nothing-visible"));
    }

    /* 4. mapper pays */
    {
        World w = z; w.flag = "CUSA05571"; w.map_charge = 2 * MB; reset(w);
        drive("CUSA05571", 400);
        ASSERT(g_ph_res.verdict == PH_V_MAPPER_PAYS);
        ASSERT(has_line("VERDICT charge: MAPPER-PAYS"));
        ASSERT(has_line("RESULT PATH-CLOSED"));
        ASSERT(streq(seq, "OSUTMGgmC"));
    }
    {   /* charged when touched (lazy) */
        World w = z; w.flag = "CUSA05571"; w.touch_charge = 2 * MB; reset(w);
        drive("CUSA05571", 400);
        ASSERT(g_ph_res.verdict == PH_V_MAPPER_PAYS);
        ASSERT(has_line("RESULT PATH-CLOSED"));
    }
    {   /* creator pays and mapper pays too */
        World w = z; w.flag = "CUSA05571"; w.trunc_charge = 2 * MB; w.map_charge = 2 * MB; reset(w);
        drive("CUSA05571", 400);
        ASSERT(g_ph_res.verdict == PH_V_MAPPER_PAYS);
    }
    {   /* creator pays once, from the game DM instead of flex */
        World w = z; w.flag = "CUSA05571"; w.dm_charge = 2 * MB; reset(w);
        drive("CUSA05571", 400);
        ASSERT(g_ph_res.verdict == PH_V_CREATOR_DM);
        ASSERT(has_line("VERDICT charge: CREATOR-PAYS-ONCE-DM"));
        ASSERT(has_line("RESULT OK-FOR-STAGE-B creator-paid"));
    }
    {   /* noise: flex keeps falling 300 KB per query */
        World w = z; w.flag = "CUSA05571"; w.noise = 0x4b000; reset(w);
        drive("CUSA05571", 400);
        ASSERT(g_ph_res.verdict == PH_V_UNCLEAR);
        ASSERT(has_line("RESULT UNCLEAR"));
        ASSERT(streq(seq, "OSUTMGgmC"));
    }

    /* 5. failures */
    {
        World w = z; w.flag = "CUSA05571"; w.open_err = 78; w.ok_from = 99; reset(w);   /* ENOSYS */
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OOOOOOOOOO")); ASSERT(g_ph_res.verdict == PH_V_NO_PHYSHM);
        ASSERT(has_line("errno table:"));
        /* the variants, in order (sources in physhm_probe.h) */
        static const Try want[10] = {
            { 0, 1, 0, 0x0a02, 0600, 0x0c },   /* PS5 10.01 exactly */
            { 0, 1, 0, 0x0a02, 0600, 3 },      /* PS5 game-side type 3 */
            { 0, 1, 0, 0x0a02, 0600, 0 },      /* PS5 system-side type 0 / 3-argument call */
            { 0, 1, 0, 0x0202, 0600, 0x0c },   /* no O_EXCL */
            { 0, 1, 0, 0x0202, 0600, 0 },
            { 1, 0, 0, 0x0002, 0600, 0x0c },   /* FreeBSD SHM_ANON */
            { 1, 0, 0, 0x0002, 0600, 0 },
            { 0, 0, 0, 0x0a02, 0600, 0x0c },   /* no leading '/' */
            { 0, 1, 1, 0x0a02, 0600, 0x0c },   /* short name */
            { 0, 1, 0, 0x0a02, 0x0c, 0600 },   /* type third, mode fourth: last (review) */
        };
        ASSERT(ntries == 10);
        for (int k = 0; k < 10 && k < ntries; k++) {
            ASSERT(tries[k].anon == want[k].anon); ASSERT(tries[k].flags == want[k].flags);
            ASSERT(tries[k].a3 == want[k].a3); ASSERT(tries[k].a4 == want[k].a4);
            if (!want[k].anon) ASSERT(tries[k].slash == want[k].slash);
            if (!want[k].anon) ASSERT(want[k].len ? tries[k].len <= 8 : tries[k].len >= 12);
        }
        ASSERT(tries[0].len > 0 && tries[1].len > 0);
        ASSERT(has_line("errno 78")); ASSERT(has_line("RESULT NO-PHYSHM"));
        ASSERT(g_ph_res.ran == 1);
    }
    {
        World w = z; w.flag = "CUSA05571"; w.open_err = 1; w.ok_from = 99; reset(w);    /* EPERM */
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OOOOOOOOOO")); ASSERT(has_line("RESULT NO-PHYSHM"));
    }
    {   /* the console answer of the first variant (EINVAL), the third works: the old path goes on */
        World w = z; w.flag = "CUSA05571"; w.open_err = 22; w.ok_from = 2; w.trunc_charge = 2 * MB; reset(w);
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OOOSUTMGgmC")); ASSERT(ntries == 3);
        ASSERT(has_line("variant 3/10 OPENED"));
        ASSERT(has_line("RESULT OK-FOR-STAGE-B creator-paid"));
        ASSERT(maps_alive == 0); ASSERT(fd_open == 0);
    }
    {   /* anonymous object (variant 6): no unlink at all */
        World w = z; w.flag = "CUSA05571"; w.open_err = 22; w.ok_from = 5; w.trunc_charge = 2 * MB; reset(w);
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OOOOOOSTMGgmC")); ASSERT(n_unlink == 0);
        ASSERT(has_line("variant 6/10 OPENED"));
        ASSERT(has_line("SHM_ANON"));
        ASSERT(has_line("RESULT OK-FOR-STAGE-B creator-paid"));
    }
    {   /* opened but fstat says it is a file: stop, no further variants, fd untouched */
        World w = z; w.flag = "CUSA05571"; w.open_err = 22; w.ok_from = 1; w.fstat_mode = 0100644; w.fd7_used = 1; reset(w);
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OOS")); ASSERT(fd_open == 1); ASSERT(has_line("RESULT NOT-PHYSHM-FD"));
    }
    {
        World w = z; w.flag = "CUSA05571"; w.trunc_rc = (int)0x80020016; reset(w);
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OSUTC")); ASSERT(fd_open == 0);
        ASSERT(has_line("RESULT STOPPED")); ASSERT(has_line("0x80020016"));
    }
    {
        World w = z; w.flag = "CUSA05571"; w.map03_rc = (int)0x8002000c; reset(w);
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OSUTMC")); ASSERT(maps_alive == 0); ASSERT(fd_open == 0);
        ASSERT(has_line("RESULT STOPPED"));
    }
    {
        World w = z; w.flag = "CUSA05571"; w.corrupt = 1; reset(w);
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OSUTMmC")); ASSERT(g_ph_res.mismatch == 1); ASSERT(maps_alive == 0);
        ASSERT(has_line("RESULT STOPPED"));
    }
    {
        World w = z; w.flag = "CUSA05571"; w.trunc_charge = 2 * MB; w.map33_rc = (int)0x80020016; reset(w);
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OSUTMGmC")); ASSERT(maps_alive == 0); ASSERT(fd_open == 0);
        ASSERT(g_ph_res.gpu_rc == (int)0x80020016);
        ASSERT(has_line("VERDICT gpu_prot: 0x33 REFUSED"));
        ASSERT(has_line("RESULT GPU-PROT-REFUSED"));
    }
    {   /* munmap of the 0x33 view refused: do not close the object under a live mapping, keep going */
        World w = z; w.flag = "CUSA05571"; w.unmap33_rc = (int)0x80020016; reset(w);
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OSUTMGgm")); ASSERT(fd_open == 1);
        ASSERT(has_line("RESULT STOPPED"));
        ASSERT(has_line("left mapped"));
        ASSERT(n_unlink == 1);   /* the name went right after open: nothing named is left behind */
    }
    /* review B1: the answer of 629 is checked with fstat before anything touches the fd */
    {
        World w = z; w.flag = "CUSA05571"; w.fstat_mode = 0100644; w.fd7_used = 1; reset(w);   /* a file already open */
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OS")); ASSERT(fd_open == 1);   /* no ftruncate, no close, no unlink */
        ASSERT(has_line("RESULT NOT-PHYSHM-FD"));
    }
    {
        World w = z; w.flag = "CUSA05571"; w.fstat_mode = 0040755; reset(w);   /* a directory, even on a free number */
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OS")); ASSERT(has_line("RESULT NOT-PHYSHM-FD"));
    }
    /* review B4: FreeBSD fstat of shared memory says S_IFREG (uipc_shm.c:229): S_IFREG size 0 is ours when its number
       was free before the sweep */
    {
        World w = z; w.flag = "CUSA05571"; w.fstat_mode = 0100600; w.trunc_charge = 2 * MB; reset(w);
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OSUTMGgmC")); ASSERT(n_fdq > 0); ASSERT(fdq_after_open == 0);
        ASSERT(has_line("was free before"));
        ASSERT(has_line("RESULT OK-FOR-STAGE-B creator-paid"));
    }
    {
        World w = z; w.flag = "CUSA05571"; w.fstat_mode = 0100600; w.fd7_used = 1; reset(w);
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OS")); ASSERT(fd_open == 1); ASSERT(has_line("RESULT NOT-PHYSHM-FD"));
    }
    {   /* no flag: no fd scan either */
        reset(z); drive("CUSA05571", 20000); ASSERT(n_fdq == 0);
    }
    {
        World w = z; w.flag = "CUSA05571"; w.fstat_size = 4096; reset(w);       /* not empty */
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OS")); ASSERT(has_line("RESULT NOT-PHYSHM-FD"));
    }
    {
        World w = z; w.flag = "CUSA05571"; w.fstat_rc = (int)0x80020009; reset(w);   /* fstat refused */
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OS")); ASSERT(has_line("RESULT NOT-PHYSHM-FD"));
    }
    /* review B2: early unlink refused -> again at the end */
    {
        World w = z; w.flag = "CUSA05571"; w.trunc_charge = 2 * MB; w.unlink_fail_first = 1; reset(w);
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OSUTMGgmCU"));
        ASSERT(has_line("RESULT OK-FOR-STAGE-B creator-paid"));
    }
    /* review M1: a leak decides RESULT */
    {
        World w = z; w.flag = "CUSA05571"; w.trunc_charge = 2 * MB; w.unlink_fail_all = 1; reset(w);
        drive("CUSA05571", 400);
        ASSERT(streq(seq, "OSUTMGgmCU"));
        ASSERT(has_line("RESULT LEAK")); ASSERT(!has_line("RESULT OK-FOR-STAGE-B"));
    }
    {
        World w = z; w.flag = "CUSA05571"; w.trunc_charge = 2 * MB; w.keep = 1; reset(w);
        drive("CUSA05571", 400);
        ASSERT(has_line("VERDICT freed: no"));
        ASSERT(has_line("RESULT LEAK")); ASSERT(!has_line("RESULT OK-FOR-STAGE-B"));
    }

    /* ---- stage B: the object comes from another process (the creator), the game only opens it ---- */
    {   /* flag parsing: stage=b only as a whole token next to a listed title */
        World w = z; w.flag = "CUSA05571 stage=bx"; reset(w); ph_init(&OPS, "CUSA05571"); ASSERT(g_ph_on == 1); ASSERT(g_ph_stage_b == 0);
        w.flag = "stage=b"; reset(w); ph_init(&OPS, "CUSA05571"); ASSERT(g_ph_on == 0);
        w.flag = "CUSA05571 stage=b\n"; reset(w); ph_init(&OPS, "CUSA05571"); ASSERT(g_ph_on == 1); ASSERT(g_ph_stage_b == 1);
        ASSERT(has_line("stage B"));
    }
    {   /* success: creator ready before frame 150, nothing charged to the game */
        World w = z; w.flag = "CUSA05571 stage=b"; w.ready_at = 1; w.creator_pattern = 1; w.fstat_size = 0x200000;
        w.fstat_mode = 0110600; reset(w);
        drive("CUSA05571", 2000);
        ASSERT(streq(seq, "OSUwMGgmCw")); ASSERT(n_trunc == 0);
        ASSERT(ntries == 1 && tries[0].flags == 0x2 && tries[0].a3 == 0 && tries[0].a4 == 3 && tries[0].slash == 1);
        ASSERT(mark_is(0, "/physhm-b.attached")); ASSERT(mark_is(1, "/physhm-b.done"));
        ASSERT(has_line("creator pattern: 128 words, 0 wrong"));
        ASSERT(has_line("RESULT B-OTHER-PROCESS-PAYS"));
        ASSERT(maps_alive == 0); ASSERT(fd_open == 0);
        int c = n_calls; for (uint32_t f = 2000; f < 9000; f++) ph_tick(&OPS, f); ASSERT(n_calls == c);
    }
    {   /* the game pays when it maps or touches the creator's object */
        World w = z; w.flag = "CUSA05571 stage=b"; w.ready_at = 1; w.creator_pattern = 1; w.fstat_size = 0x200000;
        w.map_charge = 2 * MB; reset(w);
        drive("CUSA05571", 2000);
        ASSERT(has_line("RESULT B-GAME-PAYS"));
        World v = w; v.map_charge = 0; v.touch_charge = 2 * MB; reset(v);
        drive("CUSA05571", 2000);
        ASSERT(has_line("RESULT B-GAME-PAYS"));
    }
    /* review B5: the game does not pay, but mmap with the GPU prot 0x33 is refused -> the path is useless for canvas,
       so a separate RESULT B-GPU-PROT-REFUSED, never the success line B-OTHER-PROCESS-PAYS */
    {
        World w = z; w.flag = "CUSA05571 stage=b"; w.ready_at = 1; w.creator_pattern = 1; w.fstat_size = 0x200000;
        w.fstat_mode = 0110600; w.map33_rc = (int)0x80020016; reset(w);
        drive("CUSA05571", 2000);
        ASSERT(streq(seq, "OSUwMGmCw")); ASSERT(maps_alive == 0); ASSERT(fd_open == 0);
        ASSERT(g_ph_res.gpu_rc == (int)0x80020016);
        ASSERT(has_line("VERDICT gpu_prot: 0x33 REFUSED"));
        ASSERT(has_line("RESULT B-GPU-PROT-REFUSED"));
        ASSERT(!has_line("RESULT B-OTHER-PROCESS-PAYS"));
    }
    {   /* B5: the game pays AND 0x33 is refused -> B-GAME-PAYS wins (path closed by budget), as stage A reports
           PATH-CLOSED over GPU-PROT-REFUSED */
        World w = z; w.flag = "CUSA05571 stage=b"; w.ready_at = 1; w.creator_pattern = 1; w.fstat_size = 0x200000;
        w.map_charge = 2 * MB; w.map33_rc = (int)0x80020016; reset(w);
        drive("CUSA05571", 2000);
        ASSERT(has_line("RESULT B-GAME-PAYS")); ASSERT(!has_line("RESULT B-OTHER-PROCESS-PAYS"));
    }
    {   /* waits for the creator: no kernel call before ready, checks the file about once a second */
        World w = z; w.flag = "CUSA05571 stage=b"; w.ready_at = 900; w.creator_pattern = 1; w.fstat_size = 0x200000; reset(w);
        ph_init(&OPS, "CUSA05571");
        for (uint32_t f = 0; f < 900; f++) { cur_frame = f; ph_tick(&OPS, f); }
        ASSERT(n_calls == 0); ASSERT(n_ready_reads > 10 && n_ready_reads < 40);
        for (uint32_t f = 900; f < 1000; f++) { cur_frame = f; ph_tick(&OPS, f); }
        ASSERT(has_line("RESULT B-OTHER-PROCESS-PAYS"));
    }
    {   /* no creator at all: give up once, nothing taken */
        World w = z; w.flag = "CUSA05571 stage=b"; reset(w);
        drive("CUSA05571", 12000);
        ASSERT(n_calls == 0); ASSERT(has_line("RESULT B-NO-CREATOR")); ASSERT(g_ph_res.ran == 1);
    }
    {   /* open by name refused: done marker so the creator cleans up early */
        World w = z; w.flag = "CUSA05571 stage=b"; w.ready_at = 1; w.open_err = 2; w.ok_from = 99; reset(w);
        drive("CUSA05571", 2000);
        ASSERT(streq(seq, "Ow")); ASSERT(mark_is(0, "/physhm-b.done")); ASSERT(has_line("RESULT B-OPEN-REFUSED"));
    }
    {   /* wrong size: not the creator's object -> fd untouched, done marker */
        World w = z; w.flag = "CUSA05571 stage=b"; w.ready_at = 1; w.fstat_size = 0; reset(w);
        drive("CUSA05571", 2000);
        ASSERT(streq(seq, "OSw")); ASSERT(fd_open == 1); ASSERT(has_line("RESULT NOT-PHYSHM-FD"));
    }
    {   /* console 09.11: fstat counts the 2 MB object in 16 KB pages -> 128 is the creator's object (mode 0666) */
        World w = z; w.flag = "CUSA05571 stage=b"; w.ready_at = 1; w.creator_pattern = 1; w.fstat_size = 128;
        w.fstat_mode = 0110666; reset(w);
        drive("CUSA05571", 2000);
        ASSERT(streq(seq, "OSUwMGgmCw")); ASSERT(n_trunc == 0);
        ASSERT(has_line("size unit: 16K pages")); ASSERT(has_line("RESULT B-OTHER-PROCESS-PAYS"));
        ASSERT(maps_alive == 0); ASSERT(fd_open == 0);
    }
    {   /* bytes still say so */
        World w = z; w.flag = "CUSA05571 stage=b"; w.ready_at = 1; w.creator_pattern = 1; w.fstat_size = 0x200000; reset(w);
        drive("CUSA05571", 2000);
        ASSERT(has_line("size unit: bytes")); ASSERT(has_line("RESULT B-OTHER-PROCESS-PAYS"));
    }
    {   /* 64 pages = 1 MB: neither unit matches -> not ours */
        World w = z; w.flag = "CUSA05571 stage=b"; w.ready_at = 1; w.creator_pattern = 1; w.fstat_size = 64; reset(w);
        drive("CUSA05571", 2000);
        ASSERT(streq(seq, "OSw")); ASSERT(fd_open == 1); ASSERT(has_line("RESULT NOT-PHYSHM-FD"));
        ASSERT(!has_line("size unit:"));
    }
    {   /* pattern differs: stop, release, done */
        World w = z; w.flag = "CUSA05571 stage=b"; w.ready_at = 1; w.creator_pattern = 0; w.fstat_size = 0x200000; reset(w);
        drive("CUSA05571", 2000);
        ASSERT(streq(seq, "OSUwMmCw")); ASSERT(has_line("RESULT B-NOT-SAME-OBJECT")); ASSERT(maps_alive == 0);
    }

    if (g_fail) { printf("physhm probe tests: FAILED\n"); exit(1); }
    printf("physhm probe tests: all passed\n");
    return 0;
}
"""


def static_checks():
    code = re.sub(r"//[^\n]*", "", PH_H)
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
    for bad in ("/dev/dmem", "fork", "SetGameDirectMemoryLimit", "EnableDmemAliasing", "ProtectDirectMemoryForPID",
                "sceGnm", "Submit", "MapDirectMemory", "AllocateDirectMemory", "budget"):
        assert bad not in code, f"physhm_probe.h must not use {bad}"
    nums = set(int(n) for n in re.findall(r"ph_syscall\(\s*(\d+)", code))
    assert nums and nums <= {20, 629, 630}, f"raw syscalls {nums}"
    assert re.search(r"#define\s+PH_MAP_SHARED\s+0x1\b", PH_H), "MAP_SHARED only, no MAP_FIXED"
    assert re.search(r"#define\s+PH_SIZE\s+0x200000u?\b", PH_H), "2 MB"
    assert re.search(r"#define\s+PH_CALL\(x\)\s+do\s*\{\s*if\s*\(g_ph_on\)", PH_H), "PH_CALL gated by g_ph_on"
    # plugin hooks: include, install, io thread tick, fallback for the host replay harness
    assert '#include "physhm_probe.h"' in HOOKS_H
    inst = between(HOOKS_H, "static void debug_hooks_install(void)", "static void debug_hooks_remove(void)")
    assert "ph_install();" in inst
    assert re.search(r"#ifndef PH_CALL\s*\n#define PH_CALL\(x\) do \{ \} while \(0\)", HOOKS_H)
    io = between(MAIN_C, "static void *io_thread(void *arg)", "static void *mon_thread(void *arg)")
    assert "PH_CALL(ph_io_tick());" in io
    flip = between(MAIN_C, "static int32_t flip_inner_ex(", "\n}\n")
    assert "ph_" not in flip, "never in the flip path"
    refs = [l for l in MAIN_C.splitlines() if re.search(r"\bph_|g_ph_|PH_CALL", l)]
    assert refs == ["        PH_CALL(ph_io_tick());   // physhm probe (stage A): once, off unless /data/bb_probe/physhm_probe lists the title"], refs
    hrefs = [l.strip() for l in HOOKS_H.splitlines() if re.search(r"\bph_|g_ph_|PH_CALL|physhm", l)]
    assert len(hrefs) == 5, hrefs


def main():
    static_checks()
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    out = pathlib.Path(tempfile.mkdtemp(prefix="physhm_test_"))
    src = out / "t.c"
    src.write_text(PRELUDE + CORE + FAKES + TESTS, encoding="utf-8")
    llvm = pathlib.Path(cfg["llvm_bin"])
    bc = out / "t.bc"
    subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-Wall", "-Wextra", "-Werror",
                    "-Wno-format", "-fno-builtin", "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True)
    subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], check=True)


if __name__ == "__main__":
    main()
