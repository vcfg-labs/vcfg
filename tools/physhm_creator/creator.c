// physhm creator (VCFG stage B): a separate PS4 process that owns a 2 MB physhm object the game only opens.
// Own code, no SDK and no libc: raw FreeBSD/PS4 syscalls only (numbers from open syscall tables).
//
// Two ways a loader may run this .bin (see REPORT_PHYSHM.txt, "STAGE B - LAUNCH / RAW .bin"):
//   - its own process (e.g. ps4-payload-dev/elfldr): safe to do the full blocking flow;
//   - a thread or a call inside the loader's own process (the closed GoldHEN BinLoader on 9090 is undocumented):
//     then exiting would kill the host, and blocking ~10 min would freeze it.
// We cannot tell the two apart from inside, so: (1) the entry RETURNS, it never calls the exit syscall, so a host
// process survives; (2) the full flow runs only when the owner, having first run whereami.bin and confirmed a
// standalone process, creates the flag file /data/bb_probe/physhm-b.go. With no go flag the creator writes
// "RESULT CREATOR-REFUSED" and returns at once, taking nothing. See task 4 in the report for the thread case.
//
// With the go flag: remove stale markers and the stale name -> physhm_open("/vcfg-phb", O_CREAT|O_EXCL|O_RDWR, 0666,
// type 3) (the stage A arguments that opened on 11.02) -> ftruncate 2 MB -> mmap 0x03 -> pattern "VCFGPHB1" ^ page per
// 16 KB page -> /data/bb_probe/physhm-b.ready -> wait for physhm-b.attached (600 s) -> unlink the name -> wait for
// physhm-b.done (120 s) -> munmap, close, remove the ready file -> return. Log: /data/bb_probe/physhm-creator.txt.
// Never: /dev/dmem, fork, budget calls, GPU work, MAP_FIXED. No globals that need an initializer (no relocations):
// production calls pc_raw directly, so the .bin runs with its entry at file offset 0 and an empty .rela.dyn / no GOT.
//
// Stage C (go flag /data/bb_probe/physhm-c.go, checked before the stage B flag; its text = target MB, default 32):
// stale physhm-c.* markers and the stale name go -> physhm_open("/vcfg-phc", 0xa02, 0666, type 3) -> size ladder
// 4, 8, 16, 24, 32 MB, never above the target: each step unmaps the previous view, ftruncates to the new size, maps it
// 0x03 and writes "VCFGPHC1" ^ page into every 16 KB page. The first refused step is undone (ftruncate back to the last
// good size, map it again, pattern again) and the largest good size is kept; if even 4 MB fails: RESULT
// CREATOR-NO-POOL. physhm-c.ready ("vcfg-phc 1", name, size in bytes, pid) -> wait for physhm-c.attached (600 s) ->
// unlink the name -> wait for physhm-c.done for the whole game session (30 min) -> munmap, close, remove ready.

#ifndef PC_HOST_TEST
typedef long int64_t;
typedef unsigned long uint64_t;
typedef long intptr_t;
#endif

/* creator core */
#ifdef PC_HOST_TEST
// Host test only: the kernel is reached through one function pointer so tools/tests/test_physhm_creator.py can fake it.
typedef struct {
    int64_t (*sys)(int64_t n, int64_t a1, int64_t a2, int64_t a3, int64_t a4, int64_t a5, int64_t a6, int *err);
} PcOps;
static const PcOps *g_pc_ops;
#define PC_SYS(n, a1, a2, a3, a4, a5, a6, errp)                                                                     \
    g_pc_ops->sys((n), (int64_t)(intptr_t)(a1), (int64_t)(intptr_t)(a2), (int64_t)(intptr_t)(a3),                   \
                  (int64_t)(intptr_t)(a4), (int64_t)(intptr_t)(a5), (int64_t)(intptr_t)(a6), (errp))
#else
// Production: call the raw syscall wrapper directly. No function-pointer table, so no relocation is emitted.
static int64_t pc_raw(int64_t n, int64_t a1, int64_t a2, int64_t a3, int64_t a4, int64_t a5, int64_t a6, int *err);
#define PC_SYS(n, a1, a2, a3, a4, a5, a6, errp)                                                                     \
    pc_raw((n), (int64_t)(intptr_t)(a1), (int64_t)(intptr_t)(a2), (int64_t)(intptr_t)(a3),                          \
           (int64_t)(intptr_t)(a4), (int64_t)(intptr_t)(a5), (int64_t)(intptr_t)(a6), (errp))
#endif

#define PC_SIZE 0x200000
#define PC_PAGE 0x4000
#define PC_PAT 0x5643464750484231ull   /* "VCFGPHB1" */
#define PC_ATTACH_TICKS 6000           /* x 100 ms = 600 s */
#define PC_DONE_TICKS 1200             /* x 100 ms = 120 s */
#define PC_NAME "/vcfg-phb"
#define PC_DIR "/data/bb_probe"
#define PC_GO PC_DIR "/physhm-b.go"    /* owner's confirmation (after whereami) that this is a standalone process */
#define PC_C_GO PC_DIR "/physhm-c.go"  /* stage C: the same confirmation; its text is the target size in MB */
#define PC_C_NAME "/vcfg-phc"
#define PC_C_PAT 0x5643464750484331ull /* "VCFGPHC1" */
#define PC_C_MB_DEF 32
#define PC_C_MB_MAX 32
#define PC_C_DONE_TICKS 18000         /* x 100 ms = 30 min: the creator lives for the whole game session */

typedef struct {
    int64_t logfd;
    char line[256];
    int n;
} PcCtx;

static void pc_s(PcCtx *c, const char *s) { while (*s && c->n < 250) c->line[c->n++] = *s++; }
static void pc_d(PcCtx *c, int64_t v)
{
    char t[24];
    int k = 0;
    uint64_t u = v < 0 ? (uint64_t)(-v) : (uint64_t)v;
    if (v < 0) pc_s(c, "-");
    do { t[k++] = (char)('0' + (int)(u % 10u)); u /= 10u; } while (u && k < 22);
    while (k > 0 && c->n < 250) c->line[c->n++] = t[--k];
}
static void pc_x(PcCtx *c, uint64_t v)
{
    char t[20];
    int k = 0;
    do { int d = (int)(v & 15u); t[k++] = (char)(d < 10 ? '0' + d : 'a' + d - 10); v >>= 4; } while (v && k < 18);
    pc_s(c, "0x");
    while (k > 0 && c->n < 250) c->line[c->n++] = t[--k];
}
static void pc_end(PcCtx *c)
{
    int e = 0;
    c->line[c->n++] = '\n';
    if (c->logfd >= 0) PC_SYS(4, c->logfd, c->line, c->n, 0, 0, 0, &e);
    c->n = 0;
}
// "<what> -> <ret> errno <e>"
static void pc_rc(PcCtx *c, const char *what, int64_t r, int e)
{
    pc_s(c, what); pc_s(c, " -> "); pc_d(c, r); pc_s(c, " errno "); pc_d(c, e); pc_end(c);
}

static int pc_exists(const char *path)
{
    int e = 0;
    int64_t fd = PC_SYS(5, path, 0, 0, 0, 0, 0, &e);
    if (fd < 0) return 0;
    PC_SYS(6, fd, 0, 0, 0, 0, 0, &e);
    return 1;
}

// Polls every 100 ms; returns the number of 100 ms ticks waited, or -1 on timeout.
static int64_t pc_wait(const char *path, int64_t ticks)
{
    int e = 0;
    int64_t ts[2];
    for (int64_t k = 0; k < ticks; k++) {
        if (pc_exists(path)) return k;
        ts[0] = 0;
        ts[1] = 100000000;
        PC_SYS(240, ts, 0, 0, 0, 0, 0, &e);
    }
    return pc_exists(path) ? ticks : -1;
}

// Stage C ladder step k (0..4): 4, 8, 16, 24, 32 MB. Computed, no table (no relocation).
static int64_t pc_c_step_mb(int k) { return k < 3 ? (int64_t)4 << k : 24 + 8 * (int64_t)(k - 3); }

// Target MB from the go flag text: first decimal number; none -> 32; above 32 -> 32; below 4 -> 0 (no step fits).
static int64_t pc_c_target(PcCtx *c)
{
    int e = 0;
    char b[32];
    int64_t n = 0;
    int64_t fd = PC_SYS(5, PC_C_GO, 0, 0, 0, 0, 0, &e);
    if (fd >= 0) { n = PC_SYS(3, fd, b, (int64_t)sizeof(b) - 1, 0, 0, 0, &e); PC_SYS(6, fd, 0, 0, 0, 0, 0, &e); }
    if (n < 0) n = 0;
    int64_t v = 0, digits = 0;
    for (int64_t i = 0; i < n; i++) {
        if (b[i] >= '0' && b[i] <= '9') { if (v < 100000) v = v * 10 + (b[i] - '0'); digits++; }
        else if (digits) break;
    }
    if (!digits) v = PC_C_MB_DEF;
    pc_s(c, "stage C target "); pc_d(c, v); pc_s(c, " MB"); pc_s(c, digits ? " (go flag)" : " (default)");
    if (v > PC_C_MB_MAX) { v = PC_C_MB_MAX; pc_s(c, ", capped to 32"); }
    pc_end(c);
    return v < 4 ? 0 : v;
}

static void pc_c_touch(PcCtx *c, int64_t va, int64_t size)
{
    volatile uint64_t *w = (volatile uint64_t *)(intptr_t)va;
    for (uint64_t i = 0; i < (uint64_t)size / PC_PAGE; i++) w[i * (PC_PAGE / 8)] = PC_C_PAT ^ i;
    pc_s(c, "pattern written: "); pc_d(c, size / PC_PAGE); pc_s(c, " pages"); pc_end(c);
}

// Review C1: a ftruncate the kernel accepted is trusted only if fstat (syscall 189) then names the size, in bytes or in
// 16 KB pages (the plugin saw "size 128" for the 2 MB object in stage B). Otherwise the step counts as refused and no
// page of it is touched: touching a page the kernel did not back would fault inside the host process.
// struct stat of the PS4 libkernel (OpenOrbis toolchain, the one sceKernelFstat fills): st_size at byte 80.
static int pc_c_size_ok(PcCtx *c, int64_t fd, int64_t size)
{
    int e = 0;
    uint64_t st[32];   /* 256 bytes, more than struct stat */
    for (int i = 0; i < 32; i++) st[i] = 0;
    int64_t r = PC_SYS(189, fd, st, 0, 0, 0, 0, &e);
    int64_t got = r < 0 ? -1 : (int64_t)st[10];
    int ok = r >= 0 && (got == size || got == size / PC_PAGE);
    pc_s(c, "fstat (189) -> "); pc_d(c, r); pc_s(c, " errno "); pc_d(c, e); pc_s(c, " size "); pc_d(c, got);
    pc_s(c, ok ? (got == size ? " = bytes: ok" : " = 16K pages: ok") : " - NOT the size asked for"); pc_end(c);
    return ok;
}

static int pc_stage_c(PcCtx *c, int64_t pid)
{
    int e = 0;
    int64_t r;
    int64_t target = pc_c_target(c);
    if (!target) {
        pc_s(c, "RESULT CREATOR-NO-POOL (target below the 4 MB step; nothing was taken) exit 5"); pc_end(c);
        return 5;
    }
    r = PC_SYS(10, PC_DIR "/physhm-c.ready", 0, 0, 0, 0, 0, &e);
    pc_rc(c, "unlink stale physhm-c.ready", r, e);
    r = PC_SYS(10, PC_DIR "/physhm-c.attached", 0, 0, 0, 0, 0, &e);
    pc_rc(c, "unlink stale physhm-c.attached", r, e);
    r = PC_SYS(10, PC_DIR "/physhm-c.done", 0, 0, 0, 0, 0, &e);
    pc_rc(c, "unlink stale physhm-c.done", r, e);
    r = PC_SYS(630, PC_C_NAME, 0, 0, 0, 0, 0, &e);
    pc_rc(c, "physhm_unlink stale " PC_C_NAME " (630)", r, e);
    int64_t fd = PC_SYS(629, PC_C_NAME, 0x0a02, 0666, 3, 0, 0, &e);
    pc_rc(c, "physhm_open " PC_C_NAME " 0xa02 0666 type 3 (629)", fd, e);
    if (fd < 0) { pc_s(c, "RESULT CREATOR-FAILED at physhm_open exit 1"); pc_end(c); return 1; }
    int linked = 1;
    int64_t va = 0, kept = 0;
    const char *fail = 0;
    for (int k = 0; k < 5 && pc_c_step_mb(k) <= target; k++) {
        int64_t mb = pc_c_step_mb(k), size = mb << 20;
        if (va) {   // the previous view goes first: the object is resized with no live mapping
            r = PC_SYS(73, va, kept, 0, 0, 0, 0, &e);
            pc_rc(c, "munmap previous view (73)", r, e);
            if (r < 0) { fail = "munmap before resize"; goto failed; }
            va = 0;
        }
        r = PC_SYS(480, fd, size, 0, 0, 0, 0, &e);
        pc_s(c, "step "); pc_d(c, mb); pc_s(c, " MB: "); pc_rc(c, "ftruncate (480)", r, e);
        int64_t nv = -1;
        if (r >= 0 && !pc_c_size_ok(c, fd, size)) r = -1;   // accepted but the object did not become this size
        if (r >= 0) {
            nv = PC_SYS(477, 0, size, 0x03, 0x1, fd, 0, &e);
            pc_s(c, "step "); pc_d(c, mb); pc_s(c, " MB: mmap prot 0x03 MAP_SHARED (477) -> "); pc_x(c, (uint64_t)nv);
            pc_s(c, " errno "); pc_d(c, e); pc_end(c);
            if (nv == 0) nv = -1;
        }
        if (nv == -1) {   // this step is refused: back to the last good size, mapped and patterned again
            pc_s(c, "step "); pc_d(c, mb); pc_s(c, " MB refused: keep "); pc_d(c, kept >> 20); pc_s(c, " MB"); pc_end(c);
            if (!kept) break;
            r = PC_SYS(480, fd, kept, 0, 0, 0, 0, &e);
            pc_rc(c, "ftruncate back to the kept size (480)", r, e);
            if (r < 0 || !pc_c_size_ok(c, fd, kept)) { fail = "ftruncate back"; goto failed; }
            va = PC_SYS(477, 0, kept, 0x03, 0x1, fd, 0, &e);
            pc_s(c, "mmap the kept size again (477) -> "); pc_x(c, (uint64_t)va); pc_s(c, " errno "); pc_d(c, e); pc_end(c);
            if (va == -1 || va == 0) { va = 0; fail = "mmap of the kept size"; goto failed; }
            pc_c_touch(c, va, kept);
            break;
        }
        va = nv;
        kept = size;
        pc_c_touch(c, va, kept);
    }
    if (!kept) {
        r = PC_SYS(630, PC_C_NAME, 0, 0, 0, 0, 0, &e); pc_rc(c, "physhm_unlink " PC_C_NAME " (630)", r, e);
        r = PC_SYS(6, fd, 0, 0, 0, 0, 0, &e); pc_rc(c, "close physhm fd (6)", r, e);
        pc_s(c, "RESULT CREATOR-NO-POOL (even 4 MB was refused) exit 5"); pc_end(c);
        return 5;
    }
    {
        int64_t rf = PC_SYS(5, PC_DIR "/physhm-c.ready", 0x601, 0666, 0, 0, 0, &e);
        PcCtx t;
        t.logfd = -1; t.n = 0;
        pc_s(&t, "vcfg-phc 1\nname " PC_C_NAME "\nsize "); pc_d(&t, kept); pc_s(&t, "\npid "); pc_d(&t, pid); pc_s(&t, "\n");
        if (rf >= 0) { PC_SYS(4, rf, t.line, t.n, 0, 0, 0, &e); PC_SYS(6, rf, 0, 0, 0, 0, 0, &e); }
        pc_rc(c, "ready file written (open)", rf, rf < 0 ? e : 0);
        pc_s(c, "pool kept: "); pc_d(c, kept >> 20); pc_s(c, " MB"); pc_end(c);
    }
    int code;
    int64_t waited = pc_wait(PC_DIR "/physhm-c.attached", PC_ATTACH_TICKS);
    if (waited < 0) {
        pc_s(c, "no attached marker in 600 s"); pc_end(c);
        code = 2;
    } else {
        pc_s(c, "game attached after "); pc_d(c, waited * 100); pc_s(c, " ms"); pc_end(c);
        r = PC_SYS(630, PC_C_NAME, 0, 0, 0, 0, 0, &e);
        pc_rc(c, "physhm_unlink " PC_C_NAME " after attach (630)", r, e);
        linked = 0;
        int64_t d = pc_wait(PC_DIR "/physhm-c.done", PC_C_DONE_TICKS);
        if (d < 0) { pc_s(c, "no done marker in 30 min after attach"); pc_end(c); code = 3; }
        else { pc_s(c, "game done after "); pc_d(c, d * 100); pc_s(c, " ms more"); pc_end(c); code = 0; }
    }
    if (linked) { r = PC_SYS(630, PC_C_NAME, 0, 0, 0, 0, 0, &e); pc_rc(c, "physhm_unlink " PC_C_NAME " (630)", r, e); }
    r = PC_SYS(73, va, kept, 0, 0, 0, 0, &e);
    pc_rc(c, "munmap (73)", r, e);
    r = PC_SYS(6, fd, 0, 0, 0, 0, 0, &e);
    pc_rc(c, "close physhm fd (6)", r, e);
    r = PC_SYS(10, PC_DIR "/physhm-c.ready", 0, 0, 0, 0, 0, &e);
    pc_rc(c, "unlink physhm-c.ready", r, e);
    pc_s(c, code == 0 ? "RESULT CREATOR-OK " : (code == 2 ? "RESULT CREATOR-NO-GAME " : "RESULT CREATOR-NO-DONE "));
    pc_d(c, kept >> 20); pc_s(c, " MB exit "); pc_d(c, code); pc_end(c);
    return code;

failed:
    if (linked) { r = PC_SYS(630, PC_C_NAME, 0, 0, 0, 0, 0, &e); pc_rc(c, "physhm_unlink " PC_C_NAME " (630)", r, e); }
    if (va) { r = PC_SYS(73, va, kept, 0, 0, 0, 0, &e); pc_rc(c, "munmap (73)", r, e); }
    r = PC_SYS(6, fd, 0, 0, 0, 0, 0, &e);
    pc_rc(c, "close physhm fd (6)", r, e);
    pc_s(c, "RESULT CREATOR-FAILED at "); pc_s(c, fail); pc_s(c, " exit 1"); pc_end(c);
    return 1;
}

#ifdef PC_HOST_TEST
static int pc_main(const PcOps *o)
{
    g_pc_ops = o;
#else
static int pc_main(void)
{
#endif
    PcCtx cx;
    PcCtx *c = &cx;
    int e = 0;
    c->logfd = PC_SYS(5, PC_DIR "/physhm-creator.txt", 0x601, 0666, 0, 0, 0, &e);
    c->n = 0;
    int64_t pid = PC_SYS(20, 0, 0, 0, 0, 0, 0, &e);
    int64_t ppid = PC_SYS(39, 0, 0, 0, 0, 0, 0, &e);
    pc_s(c, "CREATOR start pid "); pc_d(c, pid); pc_s(c, " ppid "); pc_d(c, ppid); pc_end(c);

    // Stage C first: its go flag is the owner's confirmation too (a stage B flag may still lie around).
    if (pc_exists(PC_C_GO)) {
        int code = pc_stage_c(c, pid);
        if (c->logfd >= 0) PC_SYS(6, c->logfd, 0, 0, 0, 0, 0, &e);
        return code;
    }
    pc_s(c, "stage B: name " PC_NAME " size "); pc_x(c, PC_SIZE); pc_end(c);

    // Task 4: run the full flow only when the owner has confirmed (with whereami) a standalone process.
    if (!pc_exists(PC_GO)) {
        pc_s(c, "RESULT CREATOR-REFUSED (no " PC_C_GO " or " PC_GO "; this build never exits, so it cannot risk a "
                "host process. Run whereami.bin first; if it is a separate process, create a go flag, else discuss) "
                "exit 4");
        pc_end(c);
        if (c->logfd >= 0) PC_SYS(6, c->logfd, 0, 0, 0, 0, 0, &e);
        return 4;
    }

    int64_t r = PC_SYS(10, PC_DIR "/physhm-b.ready", 0, 0, 0, 0, 0, &e);
    pc_rc(c, "unlink stale physhm-b.ready", r, e);
    r = PC_SYS(10, PC_DIR "/physhm-b.attached", 0, 0, 0, 0, 0, &e);
    pc_rc(c, "unlink stale physhm-b.attached", r, e);
    r = PC_SYS(10, PC_DIR "/physhm-b.done", 0, 0, 0, 0, 0, &e);
    pc_rc(c, "unlink stale physhm-b.done", r, e);
    r = PC_SYS(630, PC_NAME, 0, 0, 0, 0, 0, &e);
    pc_rc(c, "physhm_unlink stale " PC_NAME " (630)", r, e);

    int64_t fd = PC_SYS(629, PC_NAME, 0x0a02, 0666, 3, 0, 0, &e);
    pc_rc(c, "physhm_open " PC_NAME " 0xa02 0666 type 3 (629)", fd, e);
    if (fd < 0) {
        pc_s(c, "RESULT CREATOR-FAILED at physhm_open"); pc_end(c);
        if (c->logfd >= 0) PC_SYS(6, c->logfd, 0, 0, 0, 0, 0, &e);
        return 1;
    }
    int linked = 1;
    int64_t va = 0;
    const char *fail = 0;
    r = PC_SYS(480, fd, PC_SIZE, 0, 0, 0, 0, &e);
    pc_rc(c, "ftruncate 2 MB (480)", r, e);
    if (r < 0) { fail = "ftruncate"; goto failed; }
    va = PC_SYS(477, 0, PC_SIZE, 0x03, 0x1, fd, 0, &e);
    pc_s(c, "mmap 2 MB prot 0x03 MAP_SHARED (477) -> "); pc_x(c, (uint64_t)va); pc_s(c, " errno "); pc_d(c, e); pc_end(c);
    if (va == -1 || va == 0) { va = 0; fail = "mmap"; goto failed; }
    {
        volatile uint64_t *w = (volatile uint64_t *)(intptr_t)va;
        for (uint64_t i = 0; i < PC_SIZE / PC_PAGE; i++) w[i * (PC_PAGE / 8)] = PC_PAT ^ i;
        pc_s(c, "pattern written: 128 words"); pc_end(c);
    }
    {
        int64_t rf = PC_SYS(5, PC_DIR "/physhm-b.ready", 0x601, 0666, 0, 0, 0, &e);
        PcCtx t;
        t.logfd = -1; t.n = 0;
        pc_s(&t, "vcfg-phb 1\nname " PC_NAME "\nsize "); pc_d(&t, PC_SIZE); pc_s(&t, "\npid "); pc_d(&t, pid); pc_s(&t, "\n");
        if (rf >= 0) { PC_SYS(4, rf, t.line, t.n, 0, 0, 0, &e); PC_SYS(6, rf, 0, 0, 0, 0, 0, &e); }
        pc_rc(c, "ready file written (open)", rf, rf < 0 ? e : 0);
    }
    int code;
    int64_t waited = pc_wait(PC_DIR "/physhm-b.attached", PC_ATTACH_TICKS);
    if (waited < 0) {
        pc_s(c, "no attached marker in 600 s"); pc_end(c);
        code = 2;
    } else {
        pc_s(c, "game attached after "); pc_d(c, waited * 100); pc_s(c, " ms"); pc_end(c);
        r = PC_SYS(630, PC_NAME, 0, 0, 0, 0, 0, &e);
        pc_rc(c, "physhm_unlink " PC_NAME " after attach (630)", r, e);
        linked = 0;
        int64_t d = pc_wait(PC_DIR "/physhm-b.done", PC_DONE_TICKS);
        if (d < 0) { pc_s(c, "no done marker in 120 s after attach"); pc_end(c); code = 3; }
        else { pc_s(c, "game done after "); pc_d(c, d * 100); pc_s(c, " ms more"); pc_end(c); code = 0; }
    }
    if (linked) { r = PC_SYS(630, PC_NAME, 0, 0, 0, 0, 0, &e); pc_rc(c, "physhm_unlink " PC_NAME " (630)", r, e); }
    r = PC_SYS(73, va, PC_SIZE, 0, 0, 0, 0, &e);
    pc_rc(c, "munmap (73)", r, e);
    r = PC_SYS(6, fd, 0, 0, 0, 0, 0, &e);
    pc_rc(c, "close physhm fd (6)", r, e);
    r = PC_SYS(10, PC_DIR "/physhm-b.ready", 0, 0, 0, 0, 0, &e);
    pc_rc(c, "unlink physhm-b.ready", r, e);
    pc_s(c, code == 0 ? "RESULT CREATOR-OK" : (code == 2 ? "RESULT CREATOR-NO-GAME" : "RESULT CREATOR-NO-DONE"));
    pc_s(c, " exit "); pc_d(c, code); pc_end(c);
    if (c->logfd >= 0) PC_SYS(6, c->logfd, 0, 0, 0, 0, 0, &e);
    return code;

failed:
    if (linked) { r = PC_SYS(630, PC_NAME, 0, 0, 0, 0, 0, &e); pc_rc(c, "physhm_unlink " PC_NAME " (630)", r, e); }
    if (va) { r = PC_SYS(73, va, PC_SIZE, 0, 0, 0, 0, &e); pc_rc(c, "munmap (73)", r, e); }
    r = PC_SYS(6, fd, 0, 0, 0, 0, 0, &e);
    pc_rc(c, "close physhm fd (6)", r, e);
    pc_s(c, "RESULT CREATOR-FAILED at "); pc_s(c, fail); pc_s(c, " exit 1"); pc_end(c);
    if (c->logfd >= 0) PC_SYS(6, c->logfd, 0, 0, 0, 0, 0, &e);
    return 1;
}
/* end creator core */

#ifndef PC_HOST_TEST
// Raw FreeBSD amd64 syscall: rax = number, rdi rsi rdx r10 r8 r9; carry set -> rax = errno.
static int64_t pc_raw(int64_t n, int64_t a1, int64_t a2, int64_t a3, int64_t a4, int64_t a5, int64_t a6, int *err)
{
    int64_t rax = n, rdi = a1, rsi = a2, rdx = a3;
    register int64_t r10 __asm__("r10") = a4;
    register int64_t r8 __asm__("r8") = a5;
    register int64_t r9 __asm__("r9") = a6;
    unsigned char cf = 0;
    __asm__ __volatile__("syscall\n\tsetc %1"
                         : "+a"(rax), "=q"(cf), "+D"(rdi), "+S"(rsi), "+d"(rdx), "+r"(r10), "+r"(r8), "+r"(r9)
                         :
                         : "rcx", "r11", "memory", "cc");
    if (cf) { *err = (int)rax; return -1; }
    *err = 0;
    return rax;
}

// Entry from the loader. It RETURNS (ret): never the exit syscall, so a loader that runs this .bin as a thread or a
// call inside its own process is not killed. For a true standalone process, returning here faults after the work is
// already done and cleaned up (no crt) - harmless, the flash is untouched. See REPORT_PHYSHM.txt task 4.
__attribute__((used, section(".text.start"))) void _start(void)
{
    (void)pc_main();
}
#endif
