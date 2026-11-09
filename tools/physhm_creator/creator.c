// physhm creator (VCFG stage B): a separate PS4 process that owns a 2 MB physhm object the game only opens.
// Own code, no SDK and no libc: raw FreeBSD/PS4 syscalls only (numbers from open syscall tables). Built as a static
// PIE ELF for an ELF loader that runs each payload as its own process (ps4-payload-dev/elfldr, port 9021).
// Flow: remove stale markers and the stale name -> physhm_open("/vcfg-phb", O_CREAT|O_EXCL|O_RDWR, 0666, type 3)
// (the stage A arguments that opened on 11.02) -> ftruncate 2 MB -> mmap 0x03 -> pattern "VCFGPHB1" ^ page per
// 16 KB page -> /data/bb_probe/physhm-b.ready -> wait for physhm-b.attached (600 s) -> unlink the name -> wait for
// physhm-b.done (120 s) -> munmap, close, remove the ready file -> exit. Log: /data/bb_probe/physhm-creator.txt.
// Never: /dev/dmem, fork, budget calls, GPU work, MAP_FIXED. No globals that need zeroing (the loader does not
// clear .bss): all state lives on the stack.

#ifndef PC_HOST_TEST
typedef long int64_t;
typedef unsigned long uint64_t;
typedef long intptr_t;
#endif

/* creator core */
typedef struct {
    int64_t (*sys)(int64_t n, int64_t a1, int64_t a2, int64_t a3, int64_t a4, int64_t a5, int64_t a6, int *err);
} PcOps;

#define PC_SIZE 0x200000
#define PC_PAGE 0x4000
#define PC_PAT 0x5643464750484231ull   /* "VCFGPHB1" */
#define PC_ATTACH_TICKS 6000           /* x 100 ms = 600 s */
#define PC_DONE_TICKS 1200             /* x 100 ms = 120 s */
#define PC_NAME "/vcfg-phb"
#define PC_DIR "/data/bb_probe"

#define PC_SYS(n, a1, a2, a3, a4, a5, a6, errp)                                                                     \
    o->sys((n), (int64_t)(intptr_t)(a1), (int64_t)(intptr_t)(a2), (int64_t)(intptr_t)(a3), (int64_t)(intptr_t)(a4), \
           (int64_t)(intptr_t)(a5), (int64_t)(intptr_t)(a6), (errp))

typedef struct {
    const PcOps *o;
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
    const PcOps *o = c->o;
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

static int pc_exists(const PcOps *o, const char *path)
{
    int e = 0;
    int64_t fd = PC_SYS(5, path, 0, 0, 0, 0, 0, &e);
    if (fd < 0) return 0;
    PC_SYS(6, fd, 0, 0, 0, 0, 0, &e);
    return 1;
}

// Polls every 100 ms; returns the number of 100 ms ticks waited, or -1 on timeout.
static int64_t pc_wait(const PcOps *o, const char *path, int64_t ticks)
{
    int e = 0;
    int64_t ts[2];
    for (int64_t k = 0; k < ticks; k++) {
        if (pc_exists(o, path)) return k;
        ts[0] = 0;
        ts[1] = 100000000;
        PC_SYS(240, ts, 0, 0, 0, 0, 0, &e);
    }
    return pc_exists(o, path) ? ticks : -1;
}

static int pc_main(const PcOps *o)
{
    PcCtx cx;
    PcCtx *c = &cx;
    int e = 0;
    c->o = o;
    c->n = 0;
    c->logfd = PC_SYS(5, PC_DIR "/physhm-creator.txt", 0x601, 0666, 0, 0, 0, &e);
    int64_t pid = PC_SYS(20, 0, 0, 0, 0, 0, 0, &e);
    pc_s(c, "CREATOR start pid "); pc_d(c, pid); pc_s(c, " name " PC_NAME " size "); pc_x(c, PC_SIZE); pc_end(c);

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
        t.o = o; t.logfd = -1; t.n = 0;
        pc_s(&t, "vcfg-phb 1\nname " PC_NAME "\nsize "); pc_d(&t, PC_SIZE); pc_s(&t, "\npid "); pc_d(&t, pid); pc_s(&t, "\n");
        if (rf >= 0) { PC_SYS(4, rf, t.line, t.n, 0, 0, 0, &e); PC_SYS(6, rf, 0, 0, 0, 0, 0, &e); }
        pc_rc(c, "ready file written (open)", rf, rf < 0 ? e : 0);
    }
    int code;
    int64_t waited = pc_wait(o, PC_DIR "/physhm-b.attached", PC_ATTACH_TICKS);
    if (waited < 0) {
        pc_s(c, "no attached marker in 600 s"); pc_end(c);
        code = 2;
    } else {
        pc_s(c, "game attached after "); pc_d(c, waited * 100); pc_s(c, " ms"); pc_end(c);
        r = PC_SYS(630, PC_NAME, 0, 0, 0, 0, 0, &e);
        pc_rc(c, "physhm_unlink " PC_NAME " after attach (630)", r, e);
        linked = 0;
        int64_t d = pc_wait(o, PC_DIR "/physhm-b.done", PC_DONE_TICKS);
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

static const PcOps g_pc_ops = { pc_raw };

// Entry from the ELF loader (rsp aligned as after a call). Never returns.
__attribute__((noreturn, used)) void _start(void)
{
    int e = 0;
    int rc = pc_main(&g_pc_ops);
    for (;;) pc_raw(1 /*exit*/, rc, 0, 0, 0, 0, 0, &e);
}
#endif
