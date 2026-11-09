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

static void ph_reset_state(void)
{
    char *p = (char *)&g_ph_res;
    for (unsigned i = 0; i < sizeof(g_ph_res); i++) p[i] = 0;
    g_ph_on = 0;
    g_ph_title[0] = 0;
    g_ph_stage_b = 0;
    g_ph_b_next = 0;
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
    g_ph_stage_b = ph_token(body, "stage=b");
    if (g_ph_stage_b)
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

static void ph_tick(const PhOps *o, uint32_t flips)
{
    if (!g_ph_on || g_ph_res.ran || flips < PH_FRAME) return;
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

static const PhOps g_ph_ops = { ph_ps4_read_flag, ph_ps4_open, ph_ps4_unlink, ph_ps4_ftrunc, ph_ps4_map, ph_ps4_unmap,
                                ph_ps4_close, ph_ps4_flex, ph_ps4_dm, ph_ps4_vquery, ph_ps4_pid, ph_ps4_log,
                                ph_ps4_fstat, ph_ps4_fd_used, ph_ps4_read_text, ph_ps4_write_text };

// debug_hooks_install(), after mp_install(): reads the flag file only.
static void ph_install(void) { ph_init(&g_ph_ops, g_title_id); }
// io thread loop (main.c io_thread), through PH_CALL.
static void ph_io_tick(void) { ph_tick(&g_ph_ops, g_flips); }
