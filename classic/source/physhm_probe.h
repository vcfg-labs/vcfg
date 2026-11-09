// physhm probe, stage A: does the game process get physical shared memory (physhm_open, raw syscall 629) and which
// budget pays for it. Off unless /data/bb_probe/physhm_probe lists this title (whole word, e.g. "CUSA05571").
// Runs once on the plugin's io thread at the first wake with g_flips >= PH_FRAME (after the frame-120 setup), never on
// the flip path. Takes 2 MB: physhm_open -> fstat check -> physhm_unlink -> ftruncate -> mmap prot 0x03 (CPU
// writes/reads one word per 16 KB page) -> a second mmap prot 0x33 (map, VirtualQuery, unmap only: no CPU or GPU
// access through it) -> munmap -> close (unlink again only if the first one was refused). Flex and DirectMemory are
// logged after every step. Any refusal: free what was taken, stop.
// Never: /dev/dmem*, fork, budget syscalls, GPU work, MAP_FIXED, anything on the game's own memory.
// Output: /data/bb_probe/physhm-<TITLE>.txt (own file, like mem-<TITLE>.txt of memprobe.h).
// The core below talks to the kernel only through PhOps, so tools/tests/test_physhm_probe.py runs it on a PC.
// Idea only (no code taken): PS5 measurements in a GPL-3.0 project, see E:\ngfg\work\swarm\shm_gpu\SHM_GPU.txt 1.3, 5.
#pragma once
// Stage C (flag token "stage=c"): the creator's pool of 4..32 MB, CPU check, then one real GPU dispatch through the
// plugin's own submit path (vout_submit_dcb = the original sceGnmSubmitCommandBuffers, as the decoupled-flip FG uses)
// with the classic label fence (EOP write + CPU poll), see ph_run_c. Shader: classic/physhm_shaders/phc.ll, compiled by
// classic/gen_shaders.py into physhm_shader.h (committed, like shaders.h).
#include "physhm_shader.h"

/* physhm core */
#define PH_FRAME 150u
#define PH_SIZE 0x200000u
#define PH_PAGE 0x4000u
#define PH_SIZE_PAGES (PH_SIZE / PH_PAGE) /* 128: what fstat reports for the object when it counts 16 KB pages */
#define PH_ANON ((const char *)1)   /* FreeBSD SHM_ANON: an anonymous object, no name */

// Syscall 629 arguments tried in order, first that opens wins (CUSA05571 run 1 on 11.02: the PS5 set -> EINVAL, so
// the call exists). Open sources only; no PS4 caller with arguments was found in open code (2026-11-09: GitHub code
// search "physhm_open"/"sys_physhm_open" gives syscall tables and NID stubs only).
//   PS5   = mihawk-99/PS5_MihawkOS native/pw_physical_shared.h:17,27@ee6f530 (GPL, idea only): physhm_open(name,
//           O_CREAT|O_EXCL|O_RDWR, 0600, 0x0c), 4th = "type", unlink right after open.
//   Sisr  = same project docs/PLAN.md:3990-3991@ee6f530: system object seen as type 3 by the game, type 0 by the system.
//   FBSD  = freebsd/freebsd-src sys/kern/uipc_shm.c@59bc2f0 (stable/9, PS4 kernel base, BSD): sys_shm_open accepts
//           O_RDONLY/O_RDWR + O_CREAT|O_EXCL|O_TRUNC only (:543-548), SHM_ANON = anonymous (:558), name must start
//           with '/' (:571).
//   hyp   = hypothesis, no source (asked for by the lead: argument order, name form).
typedef struct {
    int anon, noslash, shortname;
    long flags, a3, a4;
    const char *src;
} PhTry;
#define PH_NTRY 10
// Stage B: the creator (tools/physhm_creator/creator.c, a separate process) owns the object; handshake files.
#define PH_B_NAME "/vcfg-phb"
#define PH_B_PAT 0x5643464750484231ull   /* "VCFGPHB1" ^ page, written by the creator */
#define PH_B_WAIT 3600u                  /* frames after PH_FRAME to wait for the ready file (~2 min at 30 fps) */
#define PH_B_DIR "/data/bb_probe"
#define PH_FD_SCAN 1024             /* fd numbers checked (read-only) before the sweep */
// Stage C: the creator (tools/physhm_creator/creator.c, go flag physhm-c.go) keeps the largest of 4/8/16/24/32 MB it
// could size, map and touch, and names it in physhm-c.ready ("size <bytes>").
#define PH_C_NAME "/vcfg-phc"
#define PH_C_PAT 0x5643464750484331ull   /* "VCFGPHC1" ^ page, written by the creator */
#define PH_C_NEW 0x50484332u             /* the GPU writes PH_C_NEW ^ dword index over the whole pool */
#define PH_C_WAIT 9000u                  /* frames after PH_FRAME to wait for the ready file (~5 min at 30 fps) */
#define PH_C_MB_MAX 32u
#define PH_C_OWN 0x8000u                 /* plugin-owned block: shader, DCB, label, results */
#define PH_C_O_CODE 0x0u
#define PH_C_O_DCB 0x400u
#define PH_C_O_LABEL 0x800u
#define PH_C_O_OUT 0x1000u               /* out[0] sum, out[1] threads, out[16 + 2 * page + k] the page's first dwords */
#define PH_C_GPU_MS 3000u                /* label poll limit; past it nothing the GPU may still write is freed */
#define PH_C_SEQ 0x50480001u
#define PH_PKT3(op, nbody, st) (0xC0000000u | (((uint32_t)(nbody) - 1u) << 16) | ((uint32_t)(op) << 8) | ((uint32_t)(st) << 1))
static const PhTry k_ph_try[PH_NTRY] = {
    { 0, 0, 0, 0x0a02, 0600, 0x0c, "PS5 10.01 exact" },
    { 0, 0, 0, 0x0a02, 0600, 3, "PS5 Sisr game-side type 3" },
    { 0, 0, 0, 0x0a02, 0600, 0, "PS5 Sisr system-side type 0 / 3-argument call" },
    { 0, 0, 0, 0x0202, 0600, 0x0c, "FBSD flags without O_EXCL, PS5 type" },
    { 0, 0, 0, 0x0202, 0600, 0, "FBSD flags without O_EXCL, type 0" },
    { 1, 0, 0, 0x0002, 0600, 0x0c, "FBSD SHM_ANON, PS5 type" },
    { 1, 0, 0, 0x0002, 0600, 0, "FBSD SHM_ANON, type 0" },
    { 0, 1, 0, 0x0a02, 0600, 0x0c, "hyp: name without leading '/'" },
    { 0, 0, 1, 0x0a02, 0600, 0x0c, "hyp: short name" },
    { 0, 0, 0, 0x0a02, 0x0c, 0600, "hyp: type third, mode fourth" },   /* last: an unknown "type" 0x180 (review) */
};
#define PH_PROT_CPU 0x03
#define PH_PROT_GPU 0x33
#define PH_MAP_SHARED 0x1
#define PH_PAT 0x5643464750485331ull   /* "VCFGPHS1" ^ page index */
#define PH_FULL 0x180000ll          /* a drop of >= 1.5 MB = the 2 MB object */
#define PH_ZERO 0x40000ll           /* within +-256 KB = nothing */
#define PH_S_IFMT 0170000
#define PH_S_IFREG 0100000
#define PH_S_IFDIR 0040000

typedef struct {
    uint64_t start, end;
    int prot, type, flex, direct, committed;
} PhVq;

typedef struct {
    int (*read_flag)(char *body, int n);                                   /* bytes read, < 0: no file */
    long (*sys_open)(const char *name, long flags, long mode, long arg4, int *err);   /* fd, or -1 and errno */
    long (*sys_unlink)(const char *name, int *err);
    int (*ftrunc)(int fd, uint64_t size);                                  /* 0 or SCE error code */
    int (*map)(uint64_t len, int prot, int flags, int fd, void **va);
    int (*unmap)(void *va, uint64_t len);
    int (*close_fd)(int fd);
    int64_t (*flex_av)(void);                                              /* -1: query refused */
    int64_t (*dm_av)(void);
    int (*vquery)(const void *va, PhVq *q);
    int (*pid)(void);
    void (*log)(const char *line);
    int (*fstat_fd)(int fd, int64_t *size, int *mode);                    /* 0 or SCE error code */
    int (*fd_used)(int fd);                                                /* read-only: 0 = no open fd there */
    int (*read_text)(const char *path, char *buf, int n);                  /* stage B handshake: bytes, < 0 none */
    int (*write_text)(const char *path, const char *text);
    /* stage C */
    int (*own_alloc)(uint64_t len, void **va);   /* plugin-owned CPU+GPU memory (prot 0x33): 0 or SCE error */
    int (*own_free)(void *va, uint64_t len);
    void (*cache_flush)(const volatile void *va, uint64_t len);   /* CPU cache lines written back + invalidated */
    /* submit ndw dwords and poll *label for seq up to timeout_ms: 0 done, 1 timeout, else the submit's error code */
    /* ... 2: not submitted (no safe moment, review C2d) */
    int (*gpu_run)(uint32_t *dcb, uint32_t ndw, volatile uint32_t *label, uint32_t seq, uint32_t timeout_ms);
    uint64_t (*now_us)(void);   /* process time, for the length of the CPU passes over the pool (review C3) */
} PhOps;

enum { PH_V_NONE = 0, PH_V_NO_PHYSHM, PH_V_CREATOR_ONCE, PH_V_CREATOR_DM, PH_V_NOT_IN_GAME, PH_V_MAPPER_PAYS, PH_V_UNCLEAR };

typedef struct {
    int ran, verdict, gpu_rc, mismatch;
    int64_t flex[10], dm[10];
} PhResult;

static int g_ph_on = 0;
static PhResult g_ph_res;
static char g_ph_title[16];
static int g_ph_stage_b = 0;      // flag token "stage=b": open the creator's object instead of creating one
static uint32_t g_ph_b_next = 0;  // next frame to look for the creator's ready file
static int g_ph_stage_c = 0;      // flag token "stage=c": the creator's 4..32 MB pool + one GPU read/write dispatch

static void ph_reset_state(void)
{
    char *p = (char *)&g_ph_res;
    for (unsigned i = 0; i < sizeof(g_ph_res); i++) p[i] = 0;
    g_ph_on = 0;
    g_ph_title[0] = 0;
    g_ph_stage_b = 0;
    g_ph_b_next = 0;
    g_ph_stage_c = 0;
}

static void ph_log(const PhOps *o, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
static void ph_log(const PhOps *o, const char *fmt, ...)
{
    char buf[300];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    buf[sizeof(buf) - 1] = 0;
    o->log(buf);
}

static void ph_fmt(char *b, unsigned n, const char *fmt, ...) __attribute__((format(printf, 3, 4)));
static void ph_fmt(char *b, unsigned n, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(b, n, fmt, ap);
    va_end(ap);
    b[n - 1] = 0;
}

static int ph_word_ch(char c) { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_'; }

// Whole word, case-sensitive ("CUSA055711" or "xCUSA05571" do not list CUSA05571).
static int ph_listed(const char *body, const char *w)
{
    int n = 0;
    while (w[n]) n++;
    if (!n) return 0;
    for (int i = 0; body[i]; i++) {
        if (i > 0 && ph_word_ch(body[i - 1])) continue;
        int j = 0;
        while (j < n && body[i + j] == w[j]) j++;
        if (j == n && !ph_word_ch(body[i + n])) return 1;
    }
    return 0;
}

// Whole token separated by blanks (start/end of text, space, tab, CR, LF): "stage=b", not "stage=bx".
static int ph_blank(char c) { return c == 0 || c == ' ' || c == '\t' || c == '\r' || c == '\n'; }
static int ph_token(const char *body, const char *w)
{
    int n = 0;
    while (w[n]) n++;
    for (int i = 0; body[i]; i++) {
        if (i > 0 && !ph_blank(body[i - 1])) continue;
        int j = 0;
        while (j < n && body[i + j] == w[j]) j++;
        if (j == n && ph_blank(body[i + n])) return 1;
    }
    return 0;
}

// Plugin load: one read of the flag file, nothing else. Off: no kernel call, no log line, ever.
static void ph_init(const PhOps *o, const char *title)
{
    char body[256];
    int n = o->read_flag(body, (int)sizeof(body));
    if (n <= 0) return;
    if (n >= (int)sizeof(body)) n = (int)sizeof(body) - 1;
    body[n] = 0;
    if (!ph_listed(body, title)) return;
    int i = 0;
    for (; title[i] && i < (int)sizeof(g_ph_title) - 1; i++) g_ph_title[i] = title[i];
    g_ph_title[i] = 0;
    g_ph_on = 1;
    g_ph_stage_c = ph_token(body, "stage=c");
    g_ph_stage_b = !g_ph_stage_c && ph_token(body, "stage=b");
    if (g_ph_stage_c)
        ph_log(o, "physhm probe armed: title %s, stage C: from frame %u the io thread waits up to %u frames for the "
                  "creator's ready file, then opens its pool once, checks it on the CPU and runs one GPU read/write "
                  "dispatch", g_ph_title, PH_FRAME, PH_C_WAIT);
    else if (g_ph_stage_b)
        ph_log(o, "physhm probe armed: title %s, stage B: from frame %u the io thread waits up to %u frames for the "
                  "creator's ready file, then opens its object once", g_ph_title, PH_FRAME, PH_B_WAIT);
    else
        ph_log(o, "physhm probe armed: title %s, runs once at frame >= %u on the io thread (2 MB, prot 0x03 then 0x33)",
               g_ph_title, PH_FRAME);
}

static const char *const k_ph_step[10] = { "before", "after physhm_open + unlink", "after ftruncate", "after mmap 0x03",
                                           "after CPU write", "after mmap 0x33", "after munmap 0x33",
                                           "after munmap 0x03", "after close", "end" };

static void ph_point(const PhOps *o, int k)
{
    PhResult *r = &g_ph_res;
    r->flex[k] = o->flex_av();
    r->dm[k] = o->dm_av();
    ph_log(o, "STEP %d %s: flex_av 0x%llx (%+lld KB vs before) dm_free 0x%llx (%+lld KB vs before)", k, k_ph_step[k],
           (long long)r->flex[k], (long long)(r->flex[k] - r->flex[0]) / 1024, (long long)r->dm[k],
           (long long)(r->dm[k] - r->dm[0]) / 1024);
}

static void ph_vq(const PhOps *o, const void *va, const char *tag)
{
    PhVq q;
    q.start = q.end = 0;
    q.prot = q.type = q.flex = q.direct = q.committed = 0;
    int rc = o->vquery(va, &q);
    ph_log(o, "VQ %s va %p -> rc 0x%08x range 0x%llx..0x%llx prot 0x%x type %d flexible %d direct %d committed %d", tag, va,
           (unsigned)rc, (unsigned long long)q.start, (unsigned long long)q.end, q.prot, q.type, q.flex, q.direct,
           q.committed);
}

static int ph_cls(int64_t drop) { return drop >= PH_FULL ? 2 : (drop <= PH_ZERO && drop >= -PH_ZERO ? 0 : 1); }

static int64_t ph_min3(int64_t a, int64_t b, int64_t c) { int64_t m = a < b ? a : b; return m < c ? m : c; }

static int ph_verdict(const PhResult *r)
{
    for (int k = 0; k <= 5; k++)
        if (r->flex[k] < 0 || r->dm[k] < 0) return PH_V_UNCLEAR;
    int cf = ph_cls(r->flex[0] - r->flex[2]), cd = ph_cls(r->dm[0] - r->dm[2]);
    int mf = ph_cls(r->flex[2] - ph_min3(r->flex[3], r->flex[4], r->flex[5]));
    int md = ph_cls(r->dm[2] - ph_min3(r->dm[3], r->dm[4], r->dm[5]));
    if (mf == 2 || md == 2) return PH_V_MAPPER_PAYS;
    if (cf == 1 || cd == 1 || mf == 1 || md == 1) return PH_V_UNCLEAR;
    if (cf == 2) return PH_V_CREATOR_ONCE;
    if (cd == 2) return PH_V_CREATOR_DM;
    return PH_V_NOT_IN_GAME;
}

static void ph_run(const PhOps *o, uint32_t flips)
{
    PhResult *r = &g_ph_res;
    char name[48], shown[48];
    int pid = o->pid();
    ph_log(o, "START title %s frame %u pid %d size 0x%x, up to %d syscall 629 variants", g_ph_title, flips, pid, PH_SIZE,
           PH_NTRY);
    ph_point(o, 0);
    // Review B4: FreeBSD fstat of shared memory reports S_IFREG (uipc_shm.c:229@59bc2f0), so a real physhm may look
    // like a file. Which fd numbers are taken is noted first (read-only); a S_IFREG answer is accepted only on a
    // number that was free before the sweep.
    static uint8_t used[PH_FD_SCAN];
    int nused = 0;
    for (int i = 0; i < PH_FD_SCAN; i++) { used[i] = (uint8_t)(o->fd_used(i) != 0); nused += used[i]; }
    ph_log(o, "fd numbers 0..%d in use before the sweep: %d", PH_FD_SCAN - 1, nused);
    int err = 0, errs[PH_NTRY], anon = 0;
    long fdl = -1;
    int k = 0;
    for (; k < PH_NTRY; k++) {
        const PhTry *t = &k_ph_try[k];
        if (t->shortname) ph_fmt(name, sizeof(name), "/vph%d", pid % 100);
        else ph_fmt(name, sizeof(name), "%svcfg-ph-%d-%d", t->noslash ? "" : "/", pid, k + 1);
        const char *arg = t->anon ? PH_ANON : name;
        ph_fmt(shown, sizeof(shown), "%s", t->anon ? "SHM_ANON" : name);
        err = 0;
        fdl = o->sys_open(arg, t->flags, t->a3, t->a4, &err);
        errs[k] = fdl < 0 ? err : 0;
        ph_log(o, "physhm_open (syscall 629) variant %d/%d %s: name %s args 0x%lx 0%lo 0x%lx -> %ld errno %d (%s)", k + 1,
               PH_NTRY, fdl < 0 ? "refused" : "OPENED", shown, t->flags, t->a3, t->a4, fdl, err, t->src);
        if (fdl >= 0) { anon = t->anon; break; }
    }
    if (fdl < 0) {
        char tab[160];
        int n = 0;
        for (int i = 0; i < PH_NTRY && n < (int)sizeof(tab) - 8; i++) {
            ph_fmt(tab + n, (unsigned)(sizeof(tab) - (unsigned)n), "%s%d:%d", i ? " " : "", i + 1, errs[i]);
            while (tab[n]) n++;
        }
        r->verdict = PH_V_NO_PHYSHM;
        ph_log(o, "errno table: %s", tab);
        ph_log(o, "VERDICT open: REFUSED for all %d variants: the game process cannot create physhm with them", PH_NTRY);
        ph_log(o, "RESULT NO-PHYSHM (nothing was taken)");
        return;
    }
    int fd = (int)fdl;
    // Review B1: 629 is known on PS4 only from emulator tables. Any fd >= 0 could be someone else's (a save file,
    // our log): before ftruncate/mmap/close touch it, it must look like a new empty object, not a file or directory.
    // Otherwise stop and leave the fd alone (no ftruncate, no close, no 630).
    {
        int64_t sz = -1;
        int mode = 0;
        int src = o->fstat_fd(fd, &sz, &mode);
        ph_log(o, "fstat(fd %d) -> 0x%08x mode 0%o size %lld", fd, (unsigned)src, (unsigned)mode, (long long)sz);
        int ft = mode & PH_S_IFMT;
        int was_free = fd >= 0 && fd < PH_FD_SCAN && !used[fd];
        ph_log(o, "fd %d %s", fd, was_free ? "was free before the sweep" : "was IN USE (or out of the scanned range) before the sweep");
        if (src != 0 || sz != 0 || ft == PH_S_IFDIR || (ft == PH_S_IFREG && !was_free)) {
            ph_log(o, "RESULT NOT-PHYSHM-FD (syscall 629 returned %d, which is not a new empty physhm object: "
                      "the probe stops and does not touch, truncate or close it)", fd);
            return;
        }
    }
    // Review B2: the name goes right away (an fd or a view keeps the object, as measured on PS5), so a crash on any
    // later step leaves nothing named in the kernel. Refused: tried again after close.
    int unlinked = 0;
    if (anon) {
        unlinked = 1;
        ph_log(o, "SHM_ANON object: no name, nothing to unlink");
    } else {
        long ur = o->sys_unlink(name, &err);
        ph_log(o, "physhm_unlink (syscall 630) right after open -> %ld errno %d", ur, err);
        unlinked = ur >= 0;
    }
    ph_point(o, 1);
    const char *stop = 0;
    int left = 0;
    void *va = 0;
    int rc = o->ftrunc(fd, PH_SIZE);
    ph_log(o, "ftruncate(fd %d, 0x%x) -> 0x%08x", fd, PH_SIZE, (unsigned)rc);
    ph_point(o, 2);
    if (rc) { stop = "ftruncate"; goto close_out; }
    rc = o->map(PH_SIZE, PH_PROT_CPU, PH_MAP_SHARED, fd, &va);
    ph_log(o, "mmap(NULL, 0x%x, prot 0x03, MAP_SHARED, fd %d, 0) -> 0x%08x va %p", PH_SIZE, fd, (unsigned)rc, va);
    if (rc || !va) { stop = "mmap 0x03"; va = 0; goto close_out; }
    ph_point(o, 3);
    ph_vq(o, va, "cpu");
    {
        volatile uint64_t *w = (volatile uint64_t *)va;
        const unsigned pages = PH_SIZE / PH_PAGE, step = PH_PAGE / 8u;
        for (unsigned i = 0; i < pages; i++) w[i * step] = PH_PAT ^ i;
        ph_point(o, 4);
        unsigned bad = 0;
        for (unsigned i = 0; i < pages; i++)
            if (w[i * step] != (PH_PAT ^ i)) bad++;
        ph_log(o, "CPU pattern: %u words written, %u read back wrong", pages, bad);
        if (bad) { r->mismatch = 1; stop = "pattern mismatch"; goto unmap_cpu; }
    }
    {
        void *vg = 0;
        rc = o->map(PH_SIZE, PH_PROT_GPU, PH_MAP_SHARED, fd, &vg);
        ph_log(o, "mmap(NULL, 0x%x, prot 0x33, MAP_SHARED, fd %d, 0) -> 0x%08x va %p", PH_SIZE, fd, (unsigned)rc, vg);
        r->gpu_rc = (rc || !vg) ? (rc ? rc : -1) : 0;
        if (r->gpu_rc == 0) {
            ph_point(o, 5);
            ph_vq(o, vg, "gpu");
            rc = o->unmap(vg, PH_SIZE);
            ph_log(o, "munmap(0x33 view) -> 0x%08x", (unsigned)rc);
            ph_point(o, 6);
            if (rc) { left = 1; stop = "munmap 0x33"; }
        } else {
            r->flex[5] = r->flex[6] = r->flex[4];
            r->dm[5] = r->dm[6] = r->dm[4];
        }
    }
unmap_cpu:
    rc = o->unmap(va, PH_SIZE);
    ph_log(o, "munmap(0x03 view) -> 0x%08x", (unsigned)rc);
    ph_point(o, 7);
    if (rc) { left = 1; if (!stop) stop = "munmap 0x03"; }
    if (left) {
        ph_log(o, "a view is left mapped: fd %d kept until the game exits (no close under a live view); name %s",
               fd, unlinked ? "already unlinked" : "STILL LINKED");
        ph_log(o, "RESULT STOPPED at %s", stop);
        return;
    }
close_out:
    rc = o->close_fd(fd);
    ph_log(o, "close(fd %d) -> 0x%08x", fd, (unsigned)rc);
    ph_point(o, 8);
    if (!unlinked) {
        long ur = o->sys_unlink(name, &err);
        ph_log(o, "physhm_unlink (syscall 630) again after close -> %ld errno %d", ur, err);
        unlinked = ur >= 0;
    }
    ph_point(o, 9);
    int freed;
    {
        int64_t df = r->flex[9] - r->flex[0], dd = r->dm[9] - r->dm[0];
        freed = r->flex[9] >= 0 && r->dm[9] >= 0 && ph_cls(-df) == 0 && ph_cls(-dd) == 0;
        ph_log(o, "VERDICT freed: %s (flex %+lld KB, dm %+lld KB vs before; name %s)", freed ? "yes" : "no",
               (long long)df / 1024, (long long)dd / 1024, unlinked ? "unlinked" : "STILL LINKED");
    }
    const char *leak = !unlinked ? "the name could not be unlinked" : (!freed ? "flex/DM did not come back" : 0);
    if (stop) { ph_log(o, "RESULT STOPPED at %s%s%s", stop, leak ? "; LEAK: " : "", leak ? leak : ""); return; }
    r->verdict = ph_verdict(r);
    {
        int64_t cf = r->flex[0] - r->flex[2], cd = r->dm[0] - r->dm[2];
        int64_t mf = r->flex[2] - ph_min3(r->flex[3], r->flex[4], r->flex[5]);
        int64_t md = r->dm[2] - ph_min3(r->dm[3], r->dm[4], r->dm[5]);
        static const char *const vn[] = { "-", "NO-PHYSHM", "CREATOR-PAYS-ONCE", "CREATOR-PAYS-ONCE-DM",
                                          "NOT-IN-GAME-FLEX", "MAPPER-PAYS", "UNCLEAR" };
        ph_log(o, "VERDICT charge: %s (ftruncate: flex -%lld KB dm -%lld KB; mmap+touch: flex -%lld KB dm -%lld KB)",
               vn[r->verdict], (long long)cf / 1024, (long long)cd / 1024, (long long)mf / 1024, (long long)md / 1024);
    }
    if (r->gpu_rc == 0) ph_log(o, "VERDICT gpu_prot: 0x33 ACCEPTED by mmap (no GPU access was made)");
    else ph_log(o, "VERDICT gpu_prot: 0x33 REFUSED rc 0x%08x", (unsigned)r->gpu_rc);
    // Review B3: in stage A the game is creator and mapper at once. OK only means stage B is worth doing; what a
    // mapping in ANOTHER process costs is answered by stage B alone.
    if (r->verdict == PH_V_MAPPER_PAYS) ph_log(o, "RESULT PATH-CLOSED (mapping physhm charges the game)");
    else if (r->gpu_rc) ph_log(o, "RESULT GPU-PROT-REFUSED");
    else if (r->verdict == PH_V_UNCLEAR) ph_log(o, "RESULT UNCLEAR (the game changed its memory during the probe: run again)");
    else if (leak) ph_log(o, "RESULT LEAK (%s: no OK while the object may still be held; repeat the probe)", leak);
    else if (r->verdict == PH_V_NOT_IN_GAME)
        ph_log(o, "RESULT OK-FOR-STAGE-B nothing-visible (neither sizing nor mapping showed in the game's flex/DM; "
                  "a pool the probe cannot see may still pay)");
    else
        ph_log(o, "RESULT OK-FOR-STAGE-B creator-paid (the game paid at ftruncate; stage A cannot tell what a mapping "
                  "in another process costs)");
    if (leak && (r->verdict == PH_V_MAPPER_PAYS || r->gpu_rc || r->verdict == PH_V_UNCLEAR))
        ph_log(o, "RESULT LEAK (%s)", leak);
}

// Once: the first call with flips >= PH_FRAME.
static const char *const k_ph_b_step[6] = { "before", "after open + unlink", "after mmap 0x03",
                                             "after reading all 128 pages", "after mmap 0x33", "after close" };
static void ph_point_b(const PhOps *o, int k)
{
    PhResult *r = &g_ph_res;
    r->flex[k] = o->flex_av();
    r->dm[k] = o->dm_av();
    ph_log(o, "STEP B%d %s: flex_av 0x%llx (%+lld KB vs before) dm_free 0x%llx (%+lld KB vs before)", k, k_ph_b_step[k],
           (long long)r->flex[k], (long long)(r->flex[k] - r->flex[0]) / 1024, (long long)r->dm[k],
           (long long)(r->dm[k] - r->dm[0]) / 1024);
}

// Stage B: open the creator's object by name (no O_CREAT), never size it; read its pattern; map 0x33; release.
// Markers: physhm-b.attached once the name is unlinked here, physhm-b.done at the end (the creator then frees).
static void ph_run_b(const PhOps *o, uint32_t flips)
{
    PhResult *r = &g_ph_res;
    const char *att = PH_B_DIR "/physhm-b.attached", *done = PH_B_DIR "/physhm-b.done";
    ph_log(o, "START stage B title %s frame %u: open %s (629 O_RDWR, mode 0, type 3), creator size 0x%x", g_ph_title,
           flips, PH_B_NAME, PH_SIZE);
    ph_point_b(o, 0);
    static uint8_t used[PH_FD_SCAN];
    int nused = 0;
    for (int i = 0; i < PH_FD_SCAN; i++) { used[i] = (uint8_t)(o->fd_used(i) != 0); nused += used[i]; }
    ph_log(o, "fd numbers 0..%d in use before open: %d", PH_FD_SCAN - 1, nused);
    int err = 0;
    long fdl = o->sys_open(PH_B_NAME, 0x2, 0, 3, &err);
    ph_log(o, "physhm_open (syscall 629) %s O_RDWR 0 3 -> %ld errno %d", PH_B_NAME, fdl, err);
    if (fdl < 0) {
        o->write_text(done, "open refused\n");
        ph_log(o, "RESULT B-OPEN-REFUSED errno %d (the game cannot open the creator's object by name)", err);
        return;
    }
    int fd = (int)fdl;
    {
        int64_t sz = -1;
        int mode = 0;
        int src = o->fstat_fd(fd, &sz, &mode);
        int ft = mode & PH_S_IFMT, was_free = fd >= 0 && fd < PH_FD_SCAN && !used[fd];
        ph_log(o, "fstat(fd %d) -> 0x%08x mode 0%o size %lld; fd %s before open", fd, (unsigned)src, (unsigned)mode,
               (long long)sz, was_free ? "was free" : "was IN USE");
        // Console 09.11 (CUSA05571): fstat on the creator's 2 MB object reported size 128 = PH_SIZE / 16 KB, i.e. this
        // object type counts its size in 16 KB pages, not bytes (stage A saw 0 before ftruncate either way). Both units
        // name the same object; anything else is not ours.
        int sz_ok = sz == (int64_t)PH_SIZE || sz == (int64_t)PH_SIZE_PAGES;
        if (src == 0 && sz_ok)
            ph_log(o, "size unit: %s (%lld == 0x%x %s)", sz == (int64_t)PH_SIZE ? "bytes" : "16K pages", (long long)sz,
                   PH_SIZE, sz == (int64_t)PH_SIZE ? "bytes" : "/ 0x4000");
        if (src != 0 || !sz_ok || ft == PH_S_IFDIR || (ft == PH_S_IFREG && !was_free)) {
            o->write_text(done, "not the creator's object\n");
            ph_log(o, "RESULT NOT-PHYSHM-FD (fd %d is not the creator's 2 MB object: not touched, not closed)", fd);
            return;
        }
    }
    {
        long ur = o->sys_unlink(PH_B_NAME, &err);
        ph_log(o, "physhm_unlink (syscall 630) %s right after open -> %ld errno %d (ENOENT 2 = the creator was first)",
               PH_B_NAME, ur, err);
    }
    o->write_text(att, "attached\n");
    ph_point_b(o, 1);
    void *va = 0;
    int rc = o->map(PH_SIZE, PH_PROT_CPU, PH_MAP_SHARED, fd, &va);
    ph_log(o, "mmap(NULL, 0x%x, prot 0x03, MAP_SHARED, fd %d, 0) -> 0x%08x va %p", PH_SIZE, fd, (unsigned)rc, va);
    const char *stop = 0;
    int left = 0;
    if (rc || !va) { stop = "mmap 0x03"; va = 0; goto close_b; }
    ph_point_b(o, 2);
    {
        volatile uint64_t *w = (volatile uint64_t *)va;
        const unsigned pages = PH_SIZE / PH_PAGE, step = PH_PAGE / 8u;
        unsigned bad = 0;
        for (unsigned i = 0; i < pages; i++)
            if (w[i * step] != (PH_B_PAT ^ i)) bad++;
        ph_log(o, "creator pattern: %u words, %u wrong", pages, bad);
        ph_point_b(o, 3);
        if (bad) { r->mismatch = 1; stop = "pattern"; goto unmap_b; }
    }
    {
        void *vg = 0;
        rc = o->map(PH_SIZE, PH_PROT_GPU, PH_MAP_SHARED, fd, &vg);
        ph_log(o, "mmap(NULL, 0x%x, prot 0x33, MAP_SHARED, fd %d, 0) -> 0x%08x va %p", PH_SIZE, fd, (unsigned)rc, vg);
        r->gpu_rc = (rc || !vg) ? (rc ? rc : -1) : 0;
        if (r->gpu_rc == 0) {
            ph_point_b(o, 4);
            ph_vq(o, vg, "gpu");
            rc = o->unmap(vg, PH_SIZE);
            ph_log(o, "munmap(0x33 view) -> 0x%08x", (unsigned)rc);
            if (rc) { left = 1; stop = "munmap 0x33"; }
        } else {
            r->flex[4] = r->flex[3];
            r->dm[4] = r->dm[3];
        }
    }
unmap_b:
    rc = o->unmap(va, PH_SIZE);
    ph_log(o, "munmap(0x03 view) -> 0x%08x", (unsigned)rc);
    if (rc) { left = 1; if (!stop) stop = "munmap 0x03"; }
    if (left) {
        o->write_text(done, "stopped\n");
        ph_log(o, "a view is left mapped: fd %d kept until the game exits; RESULT B-STOPPED at %s", fd, stop);
        return;
    }
close_b:
    rc = o->close_fd(fd);
    ph_log(o, "close(fd %d) -> 0x%08x", fd, (unsigned)rc);
    ph_point_b(o, 5);
    o->write_text(done, "done\n");
    if (stop && r->mismatch) { ph_log(o, "RESULT B-NOT-SAME-OBJECT (the creator's pattern was not there)"); return; }
    if (stop) { ph_log(o, "RESULT B-STOPPED at %s", stop); return; }
    {
        int64_t mf = 0, md = 0;
        int bad = 0;
        for (int k = 0; k <= 4; k++) {
            if (r->flex[k] < 0 || r->dm[k] < 0) bad = 1;
            if (r->flex[0] - r->flex[k] > mf) mf = r->flex[0] - r->flex[k];
            if (r->dm[0] - r->dm[k] > md) md = r->dm[0] - r->dm[k];
        }
        int cf = ph_cls(mf), cd = ph_cls(md);
        ph_log(o, "VERDICT B charge: game flex -%lld KB, game dm -%lld KB at most between open and the last mapping",
               (long long)mf / 1024, (long long)md / 1024);
        if (r->gpu_rc == 0) ph_log(o, "VERDICT gpu_prot: 0x33 ACCEPTED by mmap (no GPU access was made)");
        else ph_log(o, "VERDICT gpu_prot: 0x33 REFUSED rc 0x%08x", (unsigned)r->gpu_rc);
        // Order mirrors stage A (ph_run result): a budget charge closes the path first, then a refused GPU prot
        // (useless for canvas) wins over the success line, then noise, then success.
        if (cf == 2 || cd == 2)
            ph_log(o, "RESULT B-GAME-PAYS (opening/mapping the creator's object charged the game: path closed)");
        else if (r->gpu_rc)
            ph_log(o, "RESULT B-GPU-PROT-REFUSED (the game did not pay, but mmap 0x33 was refused: no GPU path for canvas)");
        else if (bad || cf == 1 || cd == 1)
            ph_log(o, "RESULT B-UNCLEAR (the game changed its memory during the probe, or a query failed: run again)");
        else
            ph_log(o, "RESULT B-OTHER-PROCESS-PAYS (the creator's 2 MB did not show in the game's flex/DM)");
    }
}

// ---- stage C ----
static const char *const k_ph_c_step[9] = { "before", "after open + unlink", "after mmap 0x03", "after the CPU check",
                                            "after mmap 0x33", "after the own block", "after the GPU dispatch",
                                            "after the CPU verify", "after release" };
static void ph_point_c(const PhOps *o, int k)
{
    PhResult *r = &g_ph_res;
    r->flex[k] = o->flex_av();
    r->dm[k] = o->dm_av();
    ph_log(o, "STEP C%d %s: flex_av 0x%llx (%+lld KB vs before) dm_free 0x%llx (%+lld KB vs before)", k, k_ph_c_step[k],
           (long long)r->flex[k], (long long)(r->flex[k] - r->flex[0]) / 1024, (long long)r->dm[k],
           (long long)(r->dm[k] - r->dm[0]) / 1024);
}

// "size <bytes>" of the ready file: 4, 8, 16, 24 or 32 MB, else 0.
static uint64_t ph_c_ready_size(const char *t)
{
    for (int i = 0; t[i]; i++) {
        if ((i == 0 || t[i - 1] == '\n') && t[i] == 's' && t[i + 1] == 'i' && t[i + 2] == 'z' && t[i + 3] == 'e' &&
            t[i + 4] == ' ') {
            uint64_t v = 0;
            int j = i + 5, n = 0;
            while (t[j] >= '0' && t[j] <= '9' && n < 12) { v = v * 10u + (uint64_t)(t[j] - '0'); j++; n++; }
            if (!n || (t[j] != '\n' && t[j] != 0)) return 0;
            uint64_t mb = v >> 20;
            if ((v & 0xFFFFFu) || !(mb == 4 || mb == 8 || mb == 16 || mb == 24 || mb == 32)) return 0;
            return v;
        }
    }
    return 0;
}

// One dispatch: group g = 16 KB page g of the pool (phc.ll). User data: V# pool (the 0x33 view), V# out (own block).
// Packets as the classic build_dcb: SET_SH_REG, DISPATCH_DIRECT, EOP label write (cache flush + 32-bit seq), WAIT_REG_MEM
// on it, SURFACE_SYNC; one SURFACE_SYNC before the dispatch so no stale line of the pool is read.
static uint32_t ph_c_dcb(uint32_t *p0, uint64_t code, uint64_t pool, uint32_t pool_sz, uint64_t out, uint32_t out_sz,
                         uint64_t lbl, uint32_t seq)
{
    uint32_t *p = p0;
    uint32_t vs[8] = { (uint32_t)pool, (uint32_t)(pool >> 32) & 0xFFFFu, pool_sz, 0x00027FACu,
                       (uint32_t)out, (uint32_t)(out >> 32) & 0xFFFFu, out_sz, 0x00027FACu };
    *p++ = PH_PKT3(0x58, 6, 0); *p++ = 0x80C40000u; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0Au;
    *p++ = PH_PKT3(0x76, 3, 1); *p++ = 0x20C; *p++ = (uint32_t)(code >> 8); *p++ = (uint32_t)(code >> 40);
    *p++ = PH_PKT3(0x76, 3, 1); *p++ = 0x212; *p++ = PHC_RSRC1; *p++ = PHC_RSRC2;
    *p++ = PH_PKT3(0x76, 4, 1); *p++ = 0x207; *p++ = 64; *p++ = 1; *p++ = 1;
    *p++ = PH_PKT3(0x76, 9, 1); *p++ = 0x240; for (int i = 0; i < 8; i++) *p++ = vs[i];
    *p++ = PH_PKT3(0x15, 4, 1); *p++ = pool_sz / PH_PAGE; *p++ = 1; *p++ = 1; *p++ = 1;
    *p++ = PH_PKT3(0x47, 5, 0); *p++ = 0x00000528u; *p++ = (uint32_t)lbl; *p++ = 0x40000000u | ((uint32_t)(lbl >> 32) & 0xFFFFu);
    *p++ = seq; *p++ = 0;
    *p++ = PH_PKT3(0x3C, 6, 0); *p++ = 0x13; *p++ = (uint32_t)lbl; *p++ = (uint32_t)(lbl >> 32); *p++ = seq;
    *p++ = 0xFFFFFFFFu; *p++ = 0x0A;
    *p++ = PH_PKT3(0x58, 6, 0); *p++ = 0x80C40000u; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0Au;
    return (uint32_t)(p - p0);
}

// Review C2/C2b: when to submit from the io thread. Nothing locks sceGnmSubmitCommandBuffers against the game's own
// submit on its render thread. g_flips grows at the START of the game's flip hook (main.c flip_inner_ex, on_sub),
// BEFORE the original submit is called, so "right after the change" is inside the game's submit window. The marks main.c
// sets after the original submit returns (g_rel_t, g_last_submit_enter_t) are declared after this header and are not
// visible here. 4 ms alone is not enough either (review C2c): in a frame-generation frame the hook may sleep after
// g_flips++ (shq wait up to 40 ms, the pacer, pre_hold), submits, holds about half a frame and submits again.
// So the moment needs all of: g_flips changed; PH_C_QUIET_US passed without another change; and no thread is inside a
// submit hook - main.c g_in_submit_tid[] (declared before this header) is non-zero for a thread between
// vcfg_in_submit_inc and _dec, which brackets flip_inner_ex in the SubmitAndFlip hooks and the original call in the
// SubmitCommandBuffers hooks. A change of g_flips starts the quiet time again. PH_C_FLIP_WAIT_US in all while no
// thread was seen in a hook (no flip, or flips too close together: the submit goes as before, logged). Review C2d: once
// a thread was seen in a hook after a flip, the search goes on (window after window) up to PH_C_BUSY_WAIT_US in all;
// no empty table after a flip by then = no_safe: nothing is submitted (RESULT C-NO-SAFE-MOMENT, all released).
#define PH_C_FLIP_WAIT_US 100000u
#define PH_C_BUSY_WAIT_US 1000000u
#define PH_C_QUIET_US 4000u
typedef struct {
    int seen, quiet;          /* a flip was seen; then PH_C_QUIET_US passed without another one */
    uint32_t f_from, f_flip;  /* g_flips at the start, at the last change seen */
    uint32_t again;           /* changes during a quiet time (each restarted it) */
    uint32_t busy_seen;       /* polls after the quiet time that found a thread inside a submit hook */
    int busy_last;            /* the last poll found one (a LIMIT end with a thread in a hook) */
    int no_safe;              /* review C2d: no moment, and a thread was seen in a hook after a flip: do not submit */
    uint64_t t_flip, t_end;   /* us from the start: last change seen, end of the wait */
} PhMoment;
static PhMoment ph_c_moment(uint32_t (*flips)(void), int (*in_hook)(void), uint64_t (*now)(void),
                            void (*nap)(uint32_t us))
{
    PhMoment m;
    m.seen = m.quiet = 0;
    m.again = m.busy_seen = 0;
    m.busy_last = m.no_safe = 0;
    m.t_flip = 0;
    uint64_t t0 = now(), t;
    uint32_t last = flips();
    m.f_from = m.f_flip = last;
    while ((t = now()) - t0 < (m.busy_seen ? PH_C_BUSY_WAIT_US : PH_C_FLIP_WAIT_US)) {
        uint32_t f = flips();
        if (f != last) {
            if (m.seen) m.again++;
            m.seen = 1;
            last = m.f_flip = f;
            m.t_flip = t - t0;
        } else if (m.seen && t - t0 - m.t_flip >= PH_C_QUIET_US) {
            m.busy_last = in_hook() != 0;
            if (!m.busy_last) { m.quiet = 1; break; }
            m.busy_seen++;
        }
        nap(100);
    }
    m.t_end = now() - t0;
    m.no_safe = !m.quiet && m.busy_seen > 0;
    return m;
}

// Stage C: open the creator's pool by name (no O_CREAT, never sized here), check it on the CPU, then one GPU dispatch
// reads all of it (checksum + the creator's per-page words into the own block) and writes a new pattern over all of it.
// Runs on the io thread, once. Any failure: release everything and stop; the game runs on. Only a GPU that has not
// answered (timeout / ambiguous submit error) keeps the views, the fd and the own block for the rest of the session.
static void ph_run_c(const PhOps *o, uint32_t flips, uint64_t size)
{
    PhResult *r = &g_ph_res;
    const char *att = PH_B_DIR "/physhm-c.attached", *done = PH_B_DIR "/physhm-c.done";
    const uint32_t pages = (uint32_t)(size / PH_PAGE), mb = (uint32_t)(size >> 20);
    ph_log(o, "START stage C title %s frame %u: open %s (629 O_RDWR, mode 0, type 3), creator size 0x%llx (%u MB, %u pages)",
           g_ph_title, flips, PH_C_NAME, (unsigned long long)size, mb, pages);
    ph_point_c(o, 0);
    static uint8_t used[PH_FD_SCAN];
    int nused = 0;
    for (int i = 0; i < PH_FD_SCAN; i++) { used[i] = (uint8_t)(o->fd_used(i) != 0); nused += used[i]; }
    ph_log(o, "fd numbers 0..%d in use before open: %d", PH_FD_SCAN - 1, nused);
    int err = 0;
    long fdl = o->sys_open(PH_C_NAME, 0x2, 0, 3, &err);
    ph_log(o, "physhm_open (syscall 629) %s O_RDWR 0 3 -> %ld errno %d", PH_C_NAME, fdl, err);
    if (fdl < 0) {
        o->write_text(done, "open refused\n");
        ph_log(o, "RESULT C-OPEN-REFUSED errno %d", err);
        return;
    }
    int fd = (int)fdl;
    {
        int64_t sz = -1;
        int mode = 0;
        int src = o->fstat_fd(fd, &sz, &mode);
        int ft = mode & PH_S_IFMT, was_free = fd >= 0 && fd < PH_FD_SCAN && !used[fd];
        ph_log(o, "fstat(fd %d) -> 0x%08x mode 0%o size %lld; fd %s before open", fd, (unsigned)src, (unsigned)mode,
               (long long)sz, was_free ? "was free" : "was IN USE");
        int sz_ok = sz == (int64_t)size || sz == (int64_t)pages;   // bytes, or 16 KB pages as on the console (stage B)
        if (src == 0 && sz_ok) ph_log(o, "size unit: %s", sz == (int64_t)size ? "bytes" : "16K pages");
        if (src != 0 || !sz_ok || ft == PH_S_IFDIR || (ft == PH_S_IFREG && !was_free)) {
            o->write_text(done, "not the creator's object\n");
            ph_log(o, "RESULT NOT-PHYSHM-FD (fd %d is not the creator's %u MB pool: not touched, not closed)", fd, mb);
            return;
        }
    }
    {
        long ur = o->sys_unlink(PH_C_NAME, &err);
        ph_log(o, "physhm_unlink (syscall 630) %s right after open -> %ld errno %d (ENOENT 2 = the creator was first)",
               PH_C_NAME, ur, err);
    }
    o->write_text(att, "attached\n");
    ph_point_c(o, 1);
    const char *stop = 0, *res = 0;
    int keep = 0, rc;
    void *va = 0, *vg = 0, *own = 0;
    uint32_t sum = 0;
    rc = o->map(size, PH_PROT_CPU, PH_MAP_SHARED, fd, &va);
    ph_log(o, "mmap(NULL, 0x%llx, prot 0x03, MAP_SHARED, fd %d, 0) -> 0x%08x va %p", (unsigned long long)size, fd,
           (unsigned)rc, va);
    if (rc || !va) { va = 0; stop = "mmap 0x03"; res = "C-STOPPED"; goto release; }
    ph_point_c(o, 2);
    {
        volatile uint64_t *w = (volatile uint64_t *)va;
        volatile uint32_t *d = (volatile uint32_t *)va;
        const unsigned step = PH_PAGE / 8u;
        unsigned bad = 0;
        uint64_t t0 = o->now_us();
        o->cache_flush(va, size);
        uint64_t t1 = o->now_us();
        for (unsigned i = 0; i < pages; i++)
            if (w[i * step] != (PH_C_PAT ^ i)) bad++;
        uint64_t t2 = o->now_us();
        for (uint64_t i = 0; i < size / 4u; i++) sum += d[i];
        uint64_t t3 = o->now_us();
        ph_log(o, "creator pattern: %u pages, %u wrong; CPU sum of all %llu dwords 0x%08x", pages, bad,
               (unsigned long long)(size / 4u), sum);
        ph_log(o, "CPU passes: clflush %llu us, pattern %llu us, sum of %u MB %llu us", (unsigned long long)(t1 - t0),
               (unsigned long long)(t2 - t1), mb, (unsigned long long)(t3 - t2));
        ph_point_c(o, 3);
        if (bad) { r->mismatch = 1; stop = "pattern"; res = "C-NOT-SAME-OBJECT"; goto release; }
    }
    rc = o->map(size, PH_PROT_GPU, PH_MAP_SHARED, fd, &vg);
    ph_log(o, "mmap(NULL, 0x%llx, prot 0x33, MAP_SHARED, fd %d, 0) -> 0x%08x va %p", (unsigned long long)size, fd,
           (unsigned)rc, vg);
    r->gpu_rc = (rc || !vg) ? (rc ? rc : -1) : 0;
    if (r->gpu_rc) { vg = 0; stop = "mmap 0x33"; res = "C-GPU-PROT-REFUSED"; goto release; }
    ph_point_c(o, 4);
    ph_vq(o, vg, "gpu");
    {
        uint64_t g = (uint64_t)(uintptr_t)vg;
        if ((g & 0xFFu) || ((g + size - 1u) >> 48)) {   // mmap gives 16 KB alignment; a V# base must be below 2^48
            ph_log(o, "0x33 view %p is not usable for a V# (alignment or above 48 bits)", vg);
            stop = "GPU VA"; res = "C-GPU-VA-BAD"; goto release;
        }
    }
    rc = o->own_alloc(PH_C_OWN, &own);
    ph_log(o, "own block 0x%x prot 0x33 -> 0x%08x va %p", PH_C_OWN, (unsigned)rc, own);
    if (rc || !own || ((uint64_t)(uintptr_t)own & 0xFFu) || (((uint64_t)(uintptr_t)own + PH_C_OWN - 1u) >> 48)) {
        if (!rc && own) { o->own_free(own, PH_C_OWN); }
        own = 0; stop = "own block"; res = "C-NO-OWN-MEM"; goto release;
    }
    ph_point_c(o, 5);
    {
        uint8_t *b = (uint8_t *)own;
        for (uint32_t i = 0; i < PH_C_OWN; i++) b[i] = 0;
        const uint32_t *code = phc_code;
        uint32_t *cd = (uint32_t *)(b + PH_C_O_CODE);
        for (uint32_t i = 0; i < PHC_NWORDS; i++) cd[i] = code[i];
        volatile uint32_t *out = (volatile uint32_t *)(b + PH_C_O_OUT);
        volatile uint32_t *label = (volatile uint32_t *)(b + PH_C_O_LABEL);
        uint32_t out_sz = 64u + pages * 8u;
        uint32_t *dcb = (uint32_t *)(b + PH_C_O_DCB);
        uint32_t ndw = ph_c_dcb(dcb, (uint64_t)(uintptr_t)cd, (uint64_t)(uintptr_t)vg, (uint32_t)size,
                                (uint64_t)(uintptr_t)out, out_sz, (uint64_t)(uintptr_t)label, PH_C_SEQ);
        o->cache_flush(va, size);   // nothing of the pool may wait in a CPU cache while the GPU reads it
        o->cache_flush(own, PH_C_OWN);
        rc = o->gpu_run(dcb, ndw, label, PH_C_SEQ, PH_C_GPU_MS);
        ph_log(o, "GPU dispatch: %u groups x 64 threads, %u dwords of commands -> %s rc 0x%08x label 0x%08x", pages, ndw,
               rc == 0 ? "done" : (rc == 1 ? "TIMEOUT" : (rc == 2 ? "NOT SUBMITTED (no safe moment)" : "SUBMIT FAILED")),
               (unsigned)rc, *label);
        ph_point_c(o, 6);
        if (rc == 2) {   // review C2d: the GPU got nothing, so everything can go
            stop = "no safe moment to submit"; res = "C-NO-SAFE-MOMENT";
            goto release;
        }
        if (rc) {
            keep = 1;
            stop = rc == 1 ? "GPU timeout" : "GPU submit";
            res = rc == 1 ? "C-GPU-TIMEOUT" : "C-GPU-SUBMIT-FAIL";
            goto release;
        }
        uint64_t t4 = o->now_us();
        o->cache_flush(own, PH_C_OWN);
        o->cache_flush(va, size);
        uint64_t t5 = o->now_us();
        uint32_t copy_bad = 0, wbad = 0;
        for (uint32_t i = 0; i < pages; i++) {
            uint64_t want = PH_C_PAT ^ i;
            if (out[16u + 2u * i] != (uint32_t)want || out[17u + 2u * i] != (uint32_t)(want >> 32)) copy_bad++;
        }
        int read_ok = out[0] == sum && out[1] == pages * 64u && !copy_bad;
        ph_log(o, "GPU read: sum 0x%08x (CPU 0x%08x), threads %u of %u, creator words wrong %u of %u -> %s", out[0], sum,
               out[1], pages * 64u, copy_bad, pages, read_ok ? "OK" : "FAIL");
        volatile uint32_t *d = (volatile uint32_t *)va;
        uint32_t first_bad = 0xFFFFFFFFu;
        for (uint32_t i = 0; i < (uint32_t)(size / 4u); i++)
            if (d[i] != (PH_C_NEW ^ i)) { if (!wbad) first_bad = i; wbad++; }
        uint64_t t6 = o->now_us();
        ph_log(o, "GPU write: %u of %u dwords wrong (first at dword %u) -> %s", wbad, (uint32_t)(size / 4u),
               wbad ? first_bad : 0u, wbad ? "FAIL" : "OK");
        ph_log(o, "CPU passes: clflush %llu us, read check + write check of %u MB %llu us", (unsigned long long)(t5 - t4),
               mb, (unsigned long long)(t6 - t5));
        ph_point_c(o, 7);
        if (!read_ok) { stop = "GPU read"; res = "C-GPU-READ-FAIL"; }
        else if (wbad) { stop = "GPU write"; res = "C-GPU-WRITE-FAIL"; }
    }
release:
    if (keep) {
        o->write_text(done, "gpu did not answer\n");
        ph_log(o, "the GPU may still use the pool and the own block: fd %d, both views and the own block are kept until "
                  "the game exits (nothing freed under a live GPU job)", fd);
        ph_log(o, "RESULT %s at %s", res, stop);
        return;
    }
    {
        int left = 0;
        if (own) { rc = o->own_free(own, PH_C_OWN); ph_log(o, "own block freed -> 0x%08x", (unsigned)rc); }
        if (vg) { rc = o->unmap(vg, size); ph_log(o, "munmap(0x33 view) -> 0x%08x", (unsigned)rc); if (rc) left = 1; }
        if (va) { rc = o->unmap(va, size); ph_log(o, "munmap(0x03 view) -> 0x%08x", (unsigned)rc); if (rc) left = 1; }
        if (left) {
            o->write_text(done, "stopped\n");
            ph_log(o, "a view is left mapped: fd %d kept until the game exits; RESULT C-STOPPED at munmap%s%s", fd,
                   stop ? " after " : "", stop ? stop : "");
            return;
        }
        rc = o->close_fd(fd);
        ph_log(o, "close(fd %d) -> 0x%08x", fd, (unsigned)rc);
        ph_point_c(o, 8);
        o->write_text(done, "done\n");
    }
    if (stop) { ph_log(o, "RESULT %s at %s", res, stop); return; }
    {
        int64_t mf = 0, md = 0;
        int bad = 0;
        for (int k = 0; k <= 7; k++) {
            if (r->flex[k] < 0 || r->dm[k] < 0) bad = 1;
            if (r->flex[0] - r->flex[k] > mf) mf = r->flex[0] - r->flex[k];
            if (r->dm[0] - r->dm[k] > md) md = r->dm[0] - r->dm[k];
        }
        int cf = ph_cls(mf), cd = ph_cls(md);
        ph_log(o, "VERDICT C charge: game flex -%lld KB, game dm -%lld KB at most between open and the CPU verify "
                  "(the own block is 0x%x)", (long long)mf / 1024, (long long)md / 1024, PH_C_OWN);
        ph_log(o, "VERDICT C gpu: the dispatch read all %u MB of the creator's pool and wrote all of it", mb);
        if (cf == 2 || cd == 2)
            ph_log(o, "RESULT C-GAME-PAYS %u (GPU read/write worked, but the pool charged the game: path closed)", mb);
        else if (bad || cf == 1 || cd == 1)
            ph_log(o, "RESULT C-UNCLEAR %u (GPU read/write worked; the game changed its memory or a query failed)", mb);
        else
            ph_log(o, "RESULT C-GPU-RW-OK %u (GPU read and wrote the creator's %u MB; not in the game's flex/DM)", mb, mb);
    }
}

static void ph_tick(const PhOps *o, uint32_t flips)
{
    if (!g_ph_on || g_ph_res.ran || flips < PH_FRAME) return;
    if (g_ph_stage_c) {
        if (flips < g_ph_b_next) return;
        g_ph_b_next = flips + 30u;   // about once a second
        char rb[128];
        int n = o->read_text(PH_B_DIR "/physhm-c.ready", rb, (int)sizeof(rb));
        static const char head[] = "vcfg-phc 1\n";
        int ready = n >= 11;
        for (int i = 0; ready && i < 11; i++) ready = rb[i] == head[i];
        if (!ready) {
            if (flips >= PH_FRAME + PH_C_WAIT) {
                g_ph_res.ran = 1;
                ph_log(o, "RESULT C-NO-CREATOR (no ready file from the creator by frame %u; nothing was taken)", flips);
            }
            return;
        }
        if (n >= (int)sizeof(rb)) n = (int)sizeof(rb) - 1;
        rb[n] = 0;
        g_ph_res.ran = 1;
        uint64_t size = ph_c_ready_size(rb);
        if (!size) {
            o->write_text(PH_B_DIR "/physhm-c.done", "bad ready file\n");
            ph_log(o, "RESULT C-BAD-READY (the ready file names no size of 4/8/16/24/32 MB; nothing was taken)");
            return;
        }
        ph_run_c(o, flips, size);
        return;
    }
    if (g_ph_stage_b) {
        if (flips < g_ph_b_next) return;
        g_ph_b_next = flips + 30u;   // about once a second
        char rb[64];
        int n = o->read_text(PH_B_DIR "/physhm-b.ready", rb, (int)sizeof(rb));
        int ready = n >= 10 && rb[0] == 'v' && rb[1] == 'c' && rb[2] == 'f' && rb[3] == 'g' && rb[4] == '-' &&
                    rb[5] == 'p' && rb[6] == 'h' && rb[7] == 'b' && rb[8] == ' ' && rb[9] == '1';
        if (!ready) {
            if (flips >= PH_FRAME + PH_B_WAIT) {
                g_ph_res.ran = 1;
                ph_log(o, "RESULT B-NO-CREATOR (no ready file from the creator by frame %u; nothing was taken)", flips);
            }
            return;
        }
        g_ph_res.ran = 1;
        ph_run_b(o, flips);
        return;
    }
    g_ph_res.ran = 1;
    ph_run(o, flips);
}
/* end physhm core */

// ---- PS4 side ----
#define PH_CALL(x) do { if (g_ph_on) { x; } } while (0)

// Raw FreeBSD amd64 syscall: rax = number, args rdi rsi rdx r10; carry set -> rax = errno.
static long ph_syscall_raw(long n, long a1, long a2, long a3, long a4, int *err)
{
    long rax = n, rdi = a1, rsi = a2, rdx = a3;
    register long r10 __asm__("r10") = a4;
    unsigned char cf = 0;
    __asm__ __volatile__("syscall\n\tsetc %1"
                         : "+a"(rax), "=q"(cf), "+D"(rdi), "+S"(rsi), "+d"(rdx), "+r"(r10)
                         :
                         : "rcx", "r8", "r9", "r11", "memory", "cc");
    if (cf) { *err = (int)rax; return -1; }
    *err = 0;
    return rax;
}

// SIGSYS ignored around the call: a syscall the kernel does not have then returns ENOSYS instead of raising SIGSYS
// (the plugin's crash handler would end the game). The previous action (crash handler) is put back right after.
static long ph_syscall(long n, long a1, long a2, long a3, long a4, int *err)
{
    OrbisSigaction ign, old;
    memset(&ign, 0, sizeof(ign));
    memset(&old, 0, sizeof(old));
    ign.sa_handler = (void (*)(int, void *, void *))(uintptr_t)1;   // SIG_IGN
    int saved = sigaction(12 /*SIGSYS*/, &ign, &old) == 0;
    long r = ph_syscall_raw(n, a1, a2, a3, a4, err);
    if (saved) sigaction(12, &old, NULL);
    return r;
}

static int ph_ps4_read_flag(char *body, int n)
{
    int fd = sceKernelOpen(LOG_DIR "/physhm_probe", 0, 0);
    if (fd < 0) return -1;
    int got = (int)sceKernelRead(fd, body, (size_t)(n - 1));
    sceKernelClose(fd);
    return got;
}
static long ph_ps4_open(const char *name, long flags, long mode, long arg4, int *err)
{
    return ph_syscall(629, (long)(uintptr_t)name, flags, mode, arg4, err);
}
static long ph_ps4_unlink(const char *name, int *err) { return ph_syscall(630, (long)(uintptr_t)name, 0, 0, 0, err); }
static int ph_ps4_ftrunc(int fd, uint64_t size) { return sceKernelFtruncate(fd, (off_t)size); }
static int ph_ps4_map(uint64_t len, int prot, int flags, int fd, void **va)
{
    return sceKernelMmap(NULL, (size_t)len, prot, flags, fd, 0, va);
}
static int ph_ps4_unmap(void *va, uint64_t len) { return sceKernelMunmap(va, (size_t)len); }
static int ph_ps4_close(int fd) { return sceKernelClose(fd); }
// 1 = an open fd has this number (fstat answers), 0 = EBADF (0x80020009), anything else counted as in use.
static int ph_ps4_read_text(const char *path, char *buf, int n)
{
    int fd = sceKernelOpen(path, 0, 0);
    if (fd < 0) return -1;
    int got = (int)sceKernelRead(fd, buf, (size_t)(n - 1));
    sceKernelClose(fd);
    if (got >= 0) buf[got] = 0;
    return got;
}
static int ph_ps4_write_text(const char *path, const char *text)
{
    int fd = sceKernelOpen(path, 0x601, 0666);
    if (fd < 0) return fd;
    sceKernelWrite(fd, text, strlen(text));
    sceKernelClose(fd);
    return 0;
}
static int ph_ps4_fd_used(int fd)
{
    union { OrbisKernelStat st; uint8_t raw[512]; } u;
    memset(&u, 0, sizeof(u));
    int rc = sceKernelFstat(fd, &u.st);
    return rc == (int)0x80020009 ? 0 : 1;
}
static int ph_ps4_fstat(int fd, int64_t *size, int *mode)
{
    union { OrbisKernelStat st; uint8_t raw[512]; } u;   // room to spare if the kernel struct is larger
    memset(&u, 0, sizeof(u));
    int rc = sceKernelFstat(fd, &u.st);
    *size = rc == 0 ? (int64_t)u.st.st_size : -1;
    *mode = rc == 0 ? (int)u.st.st_mode : 0;
    return rc;
}
static int64_t ph_ps4_flex(void)
{
    size_t v = mp_flex_av();
    return v == (size_t)-1 ? -1 : (int64_t)v;
}
// DirectMemory not allocated = pool size - sum of the chunks the DirectMemoryQuery walk returns (a 2 MB charge shows
// even when it comes from a hole that is not the largest one).
static int64_t ph_ps4_dm(void)
{
    uint64_t dm = sceKernelGetDirectMemorySize(), pos = 0, used = 0;
    for (int n = 0; n < 8192 && pos < dm; n++) {
        MpDmq q;
        memset(&q, 0, sizeof(q));
        if (sceKernelDirectMemoryQuery((off_t)pos, 1, &q, sizeof(q)) != 0) return (int64_t)(dm - used);
        if (q.end <= pos || q.start >= q.end || q.end > dm || q.start < pos) return -1;
        used += q.end - q.start;
        pos = q.end;
    }
    return (int64_t)(dm - used);
}
static int ph_ps4_vquery(const void *va, PhVq *q)
{
    OrbisKernelVirtualQueryInfo vq;
    memset(&vq, 0, sizeof(vq));
    int rc = mp_vquery_raw(va, &vq);
    if (rc == 0) {
        q->start = (uint64_t)(uintptr_t)vq.unk01;
        q->end = (uint64_t)(uintptr_t)vq.unk02;
        q->prot = vq.unk04;
        q->type = vq.unk05;
        q->flex = vq.isFlexibleMemory;
        q->direct = vq.isDirectMemory;
        q->committed = vq.isCommitted;
    }
    return rc;
}
static int ph_ps4_pid(void)
{
    int err = 0;
    long p = ph_syscall_raw(20 /*getpid*/, 0, 0, 0, 0, &err);
    return p < 0 ? 0 : (int)p;
}
#define PH_LINES_MAX 300u
static uint32_t g_ph_lines = 0;
static void ph_ps4_log(const char *msg)
{
    if (g_in_crash || g_ph_lines >= PH_LINES_MAX) return;
    char line[400], path[64];
    uint64_t us = sceKernelGetProcessTime();
    int n = snprintf(line, sizeof(line), "%5llu.%03llu f:%u %s\n", (unsigned long long)(us / 1000000ull),
                     (unsigned long long)(us / 1000ull % 1000ull), g_flips, msg);
    if (n <= 0) return;
    if ((size_t)n >= sizeof(line)) n = (int)sizeof(line) - 1;
    snprintf(path, sizeof(path), LOG_DIR "/physhm-%s.txt", g_title_id);
    int fd = sceKernelOpen(path, g_ph_lines == 0 ? 0x601 : 0x209, 0666);   // first line truncates, then append
    g_ph_lines++;
    if (fd < 0) return;
    sceKernelWrite(fd, line, (size_t)n);
    sceKernelClose(fd);
}

// Stage C. Own block: FlexibleMemory prot 0x33 like alloc_flex_gpu (g_own_alloc marks it as the plugin's own).
static int ph_ps4_own_alloc(uint64_t len, void **va)
{
    *va = NULL;
    __atomic_add_fetch(&g_own_alloc, 1, __ATOMIC_ACQ_REL);   // io thread: atomic, the game's threads read it (review C4)
    int rc = sceKernelMapFlexibleMemory(va, (size_t)len, 0x33 /*PROT_CPU_RW | PROT_GPU_RW*/, 0);
    __atomic_sub_fetch(&g_own_alloc, 1, __ATOMIC_ACQ_REL);
    return rc;
}
static int ph_ps4_own_free(void *va, uint64_t len) { return sceKernelMunmap(va, (size_t)len); }
static void ph_ps4_cache_flush(const volatile void *va, uint64_t len)
{
    __asm__ volatile("mfence" ::: "memory");
    for (uint64_t a = (uint64_t)(uintptr_t)va & ~63ull, e = (uint64_t)(uintptr_t)va + len; a < e; a += 64u)
        __asm__ volatile("clflush (%0)" : : "r"((const void *)(uintptr_t)a) : "memory");
    __asm__ volatile("mfence" ::: "memory");
}
static uint64_t ph_ps4_now_us(void) { return sceKernelGetProcessTime(); }
// The plugin's own submit path (main.c): the original sceGnmSubmitCommandBuffers, one DCB, no CCB, on the game's
// graphics ring, as the decoupled-flip frame generation submits its compute DCB. Defined after this header.
static int32_t vout_submit_dcb(uint32_t *mine, uint32_t n_dwords);
// The moment of the submit: ph_c_moment (core, review C2b) on g_flips; the frame path is not touched.
static uint32_t ph_ps4_flips(void) { return __atomic_load_n(&g_flips, __ATOMIC_ACQUIRE); }
// Review C2c: any thread inside a submit hook (main.c g_in_submit_tid[], read atomically; our own thread is never in one
// here, vout_submit_dcb comes after the wait).
static int ph_ps4_in_hook(void)
{
    for (int i = 0; i < VCFG_TLS_SLOTS; i++)
        if (__atomic_load_n(&g_in_submit_tid[i], __ATOMIC_ACQUIRE) != 0) return 1;
    return 0;
}
static void ph_ps4_nap(uint32_t us) { sceKernelUsleep(us); }
static int ph_ps4_gpu_run(uint32_t *dcb, uint32_t ndw, volatile uint32_t *label, uint32_t seq, uint32_t timeout_ms)
{
    char m[300];
    PhMoment mo = ph_c_moment(ph_ps4_flips, ph_ps4_in_hook, ph_ps4_now_us, ph_ps4_nap);
    int32_t rc = 0;
    if (!mo.no_safe) {
        __asm__ volatile("mfence" ::: "memory");
        rc = vout_submit_dcb(dcb, ndw);
    }
    snprintf(m, sizeof(m), "submit moment: %s; g_flips %u -> %u, last change at +%llu us, %u change(s) in a quiet time, "
             "%u poll(s) saw a thread in a submit hook, %s at +%llu us (quiet %u us, limits %u / %u us), rc 0x%08x",
             mo.quiet ? "QUIET after a flip, no thread in a submit hook"
                      : (mo.no_safe ? "NO SAFE MOMENT (a thread was in a submit hook after every flip)"
                                    : (!mo.seen ? "LIMIT, NO flip" : "LIMIT, flips kept coming")),
             mo.f_from, mo.f_flip, (unsigned long long)mo.t_flip, mo.again, mo.busy_seen,
             mo.no_safe ? "NOT submitted, gave up" : "submit", (unsigned long long)mo.t_end, PH_C_QUIET_US,
             PH_C_FLIP_WAIT_US, PH_C_BUSY_WAIT_US, (unsigned)rc);
    ph_ps4_log(m);
    if (mo.no_safe) return 2;
    if (rc != 0) return (rc == 1 || rc == 2) ? -1 : (int)rc;
    uint64_t t0 = sceKernelGetProcessTime(), dl = t0 + (uint64_t)timeout_ms * 1000u;
    while (*label != seq && sceKernelGetProcessTime() < dl) sceKernelUsleep(500);
    if (*label != seq) return 1;
    snprintf(m, sizeof(m), "GPU label seen after %llu us", (unsigned long long)(sceKernelGetProcessTime() - t0));
    ph_ps4_log(m);
    return 0;
}

static const PhOps g_ph_ops = { ph_ps4_read_flag, ph_ps4_open, ph_ps4_unlink, ph_ps4_ftrunc, ph_ps4_map, ph_ps4_unmap,
                                ph_ps4_close, ph_ps4_flex, ph_ps4_dm, ph_ps4_vquery, ph_ps4_pid, ph_ps4_log,
                                ph_ps4_fstat, ph_ps4_fd_used, ph_ps4_read_text, ph_ps4_write_text,
                                ph_ps4_own_alloc, ph_ps4_own_free, ph_ps4_cache_flush, ph_ps4_gpu_run, ph_ps4_now_us };

// debug_hooks_install(), after mp_install(): reads the flag file only.
static void ph_install(void) { ph_init(&g_ph_ops, g_title_id); }
// io thread loop (main.c io_thread), through PH_CALL.
static void ph_io_tick(void) { ph_tick(&g_ph_ops, g_flips); }
