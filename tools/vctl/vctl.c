// vctl (VCFG console control): one command per run, for automated test runs from the PC.
//
// Sent to the owner's GoldHEN BinLoader (port 9090) it executes inside the loader's host process (whereami showed:
// system process NPXS21002, not a process of its own). So it is as small and as passive as it can be: it reads ONE
// command from /data/bb_probe/vctl_cmd.txt, resolves the system's own launch service functions with the dynamic
// linker syscalls, makes the call the command asks for, writes what happened to /data/bb_probe/vctl.txt and RETURNS
// from the entry point. No sockets, no threads, no loops, no memory taken, never the exit syscall (it would kill the
// host). A missing symbol or a refused call is written to the log and nothing is called.
//
// Commands (one line: verb [TITLE] [user id]):
//   probe                        resolve the functions only, call nothing
//   appid  CUSAxxxxx             ask the launch service for the running app id of the title
//   kill   CUSAxxxxx             appid, then close that app
//   launch CUSAxxxxx <userid>    start the title for that user (the id is in /data/vcfg_launcher.log: 'uid=')
//
// No SDK, no libc, no relocations (the build asserts it), like whereami.c / creator.c in tools/physhm_creator.

#ifndef VC_HOST_TEST
typedef long int64_t;
typedef unsigned long uint64_t;
typedef long intptr_t;
typedef unsigned int uint32_t;
typedef int int32_t;
typedef unsigned long uintptr_t;
#endif

/* vctl core */
#ifdef VC_HOST_TEST
typedef struct {
    int64_t (*sys)(int64_t n, int64_t a1, int64_t a2, int64_t a3, int64_t a4, int64_t a5, int64_t a6, int *err);
} VcOps;
static const VcOps *g_vc_ops;
#define VC_SYS(n, a1, a2, a3, a4, a5, a6, errp)                                                                     \
    g_vc_ops->sys((n), (int64_t)(intptr_t)(a1), (int64_t)(intptr_t)(a2), (int64_t)(intptr_t)(a3),                   \
                  (int64_t)(intptr_t)(a4), (int64_t)(intptr_t)(a5), (int64_t)(intptr_t)(a6), (errp))
#else
static int64_t vc_raw(int64_t n, int64_t a1, int64_t a2, int64_t a3, int64_t a4, int64_t a5, int64_t a6, int *err);
#define VC_SYS(n, a1, a2, a3, a4, a5, a6, errp)                                                                     \
    vc_raw((n), (int64_t)(intptr_t)(a1), (int64_t)(intptr_t)(a2), (int64_t)(intptr_t)(a3),                          \
           (int64_t)(intptr_t)(a4), (int64_t)(intptr_t)(a5), (int64_t)(intptr_t)(a6), (errp))
#endif

#define VC_CMD "/data/bb_probe/vctl_cmd.txt"
#define VC_LOG "/data/bb_probe/vctl.txt"
#define VC_LIB "/system/common/lib/libSceSystemService.sprx"

typedef struct { int64_t fd; char line[256]; int n; } VcCtx;

static void vc_s(VcCtx *c, const char *s) { while (*s && c->n < 250) c->line[c->n++] = *s++; }
static void vc_d(VcCtx *c, int64_t v)
{
    char t[24];
    int k = 0;
    uint64_t u = v < 0 ? (uint64_t)(-v) : (uint64_t)v;
    if (v < 0) vc_s(c, "-");
    do { t[k++] = (char)('0' + (int)(u % 10u)); u /= 10u; } while (u && k < 22);
    while (k > 0 && c->n < 250) c->line[c->n++] = t[--k];
}
static void vc_x(VcCtx *c, uint64_t u)
{
    vc_s(c, "0x");
    for (int sh = 28; sh >= 0; sh -= 4) {
        int d = (int)((u >> sh) & 15u);
        if (c->n < 250) c->line[c->n++] = (char)(d < 10 ? '0' + d : 'a' + d - 10);
    }
}
static void vc_end(VcCtx *c)
{
    int e = 0;
    c->line[c->n++] = '\n';
    if (c->fd >= 0) VC_SYS(4, c->fd, c->line, c->n, 0, 0, 0, &e);
    c->n = 0;
}
static int vc_eq(const char *a, const char *b) { while (*a && *a == *b) { a++; b++; } return *a == *b; }
/* a title id the launch service may be asked about: four capital letters and five digits, nothing else */
static int vc_title_ok(const char *t)
{
    for (int i = 0; i < 4; i++) if (t[i] < 'A' || t[i] > 'Z') return 0;
    for (int i = 4; i < 9; i++) if (t[i] < '0' || t[i] > '9') return 0;
    return t[9] == 0;
}

/* SceLncService takes a 24-byte packed parameter block (the launcher's working call, launcher/src/main.c) */
typedef struct __attribute__((packed)) {
    uint32_t size;
    int32_t user_id;
    uint32_t app_opt;
    uint64_t crash_report;
    uint32_t check_flag;
} VcLnc24;

typedef int (*VcInitFn)(void);
typedef int (*VcLaunchFn)(const char *, const char **, void *);
typedef int (*VcAppIdFn)(const char *);
typedef int (*VcKillFn)(int);
typedef int (*VcBigAppFn)(void);                 /* sceSystemServiceGetAppIdOfBigApp: the running game's app id */
typedef int (*VcSysKillFn)(int, int, int, int);  /* sceSystemServiceKillApp(app id, -1, 0, 0) */

#ifdef VC_HOST_TEST
static int vc_main(const VcOps *o)
{
    g_vc_ops = o;
#else
static int vc_main(void)
{
#endif
    VcCtx cx;
    VcCtx *c = &cx;
    int e = 0;
    char cmd[96];
    char *verb = cmd, *title = cmd, *uids = cmd;
    int64_t n = 0;

    c->fd = VC_SYS(5, VC_LOG, 0x601, 0666, 0, 0, 0, &e);   /* O_WRONLY|O_CREAT|O_TRUNC */
    c->n = 0;
    vc_s(c, "vctl pid "); vc_d(c, VC_SYS(20, 0, 0, 0, 0, 0, 0, &e)); vc_end(c);
    {   /* which process the loader ran this in: sysctl kern.proc.pathname.-1 (as whereami) */
        int mib[4];
        char path[512];
        uint64_t len = sizeof(path);
        mib[0] = 1; mib[1] = 14; mib[2] = 12; mib[3] = -1;
        int64_t pr = VC_SYS(202, mib, 4, path, &len, 0, 0, &e);
        if (pr == 0 && len > 1 && len <= sizeof(path)) { path[len - 1] = 0; vc_s(c, "path "); vc_s(c, path); vc_end(c); }
        else { vc_s(c, "path unavailable"); vc_end(c); }
    }

    /* the command: read once, then cut into verb, title, user id */
    {
        int64_t fd = VC_SYS(5, VC_CMD, 0, 0, 0, 0, 0, &e);   /* O_RDONLY */
        if (fd >= 0) {
            n = VC_SYS(3, fd, cmd, sizeof(cmd) - 1, 0, 0, 0, &e);
            VC_SYS(6, fd, 0, 0, 0, 0, 0, &e);
        }
        if (n < 0) n = 0;
        cmd[n] = 0;
        int field = 0;
        for (int64_t i = 0; i < n; i++) {
            char ch = cmd[i];
            if (ch == '\r' || ch == '\n') { cmd[i] = 0; break; }
            if (ch == ' ') {
                cmd[i] = 0;
                field++;
                if (field == 1) title = cmd + i + 1;
                else if (field == 2) uids = cmd + i + 1;
            }
        }
        if (field < 1) title = cmd + n;
        if (field < 2) uids = cmd + n;
    }
    int is_probe = vc_eq(verb, "probe"), is_appid = vc_eq(verb, "appid"), is_kill = vc_eq(verb, "kill");
    int is_launch = vc_eq(verb, "launch");
    vc_s(c, "command '"); vc_s(c, verb); vc_s(c, "' title '"); vc_s(c, title); vc_s(c, "'"); vc_end(c);
    if (!is_probe && !is_appid && !is_kill && !is_launch) {
        vc_s(c, "RESULT VCTL-REFUSED unknown command, nothing called"); vc_end(c);
        goto done;
    }
    if (!is_probe && !vc_title_ok(title)) {
        vc_s(c, "RESULT VCTL-REFUSED bad title id, nothing called"); vc_end(c);
        goto done;
    }
    int32_t uid = 0;
    if (is_launch) {
        int64_t v = 0;
        int digits = 0;
        for (const char *p = uids; *p >= '0' && *p <= '9' && digits < 10; p++, digits++) v = v * 10 + (*p - '0');
        if (!digits || v <= 0 || v > 0x7fffffffLL) {
            vc_s(c, "RESULT VCTL-REFUSED launch needs a user id, nothing called"); vc_end(c);
            goto done;
        }
        uid = (int32_t)v;
    }

    /* the system's launch service library: a handle from the dynamic linker (594), then its functions by name (591) */
    int handle = -1;
    int64_t r = VC_SYS(594, VC_LIB, 0, &handle, 0, 0, 0, &e);
    vc_s(c, "module load -> "); vc_d(c, r); vc_s(c, " errno "); vc_d(c, e); vc_s(c, " handle "); vc_d(c, handle); vc_end(c);
    if (r != 0 || handle < 0) {
        vc_s(c, "RESULT VCTL-NOLIB the launch service library is not available here, nothing called"); vc_end(c);
        goto done;
    }
    void *p_init = 0, *p_launch = 0, *p_appid = 0, *p_kill = 0;
    /* the sceLncUtil* functions: from the launch utility library when the system has one, else from this library */
    int h2 = -1;
    int64_t rl = VC_SYS(594, "/system/common/lib/libSceLncUtil.sprx", 0, &h2, 0, 0, 0, &e);
    vc_s(c, "lnc util module load -> "); vc_d(c, rl); vc_s(c, " errno "); vc_d(c, e); vc_s(c, " handle "); vc_d(c, h2); vc_end(c);
    int hl = (rl == 0 && h2 >= 0) ? h2 : handle;
    int64_t r1 = VC_SYS(591, hl, "sceLncUtilInitialize", &p_init, 0, 0, 0, &e);
    int64_t r2 = VC_SYS(591, hl, "sceLncUtilLaunchApp", &p_launch, 0, 0, 0, &e);
    int64_t r3 = VC_SYS(591, hl, "sceLncUtilGetAppId", &p_appid, 0, 0, 0, &e);
    int64_t r4 = VC_SYS(591, hl, "sceLncUtilKillApp", &p_kill, 0, 0, 0, &e);
    /* the library exports the sceSystemService* names; the sceLncUtil* ones are internal on the owner's firmware
       (the first probe on the console found none of them) */
    void *p_sl = 0, *p_big = 0, *p_sk = 0;
    if (VC_SYS(591, handle, "sceSystemServiceLaunchApp", &p_sl, 0, 0, 0, &e) != 0) p_sl = 0;
    if (VC_SYS(591, handle, "sceSystemServiceGetAppIdOfBigApp", &p_big, 0, 0, 0, &e) != 0) p_big = 0;
    if (VC_SYS(591, handle, "sceSystemServiceKillApp", &p_sk, 0, 0, 0, &e) != 0) p_sk = 0;
    if (r1 != 0) p_init = 0;
    if (r2 != 0) p_launch = 0;
    /* The launch utility's initializer is not exported, and without it the service answers 0x80940001 (the second
       console step). The launcher (launcher/src/main.c, do_launch_game) finds it the same way on this firmware and
       calls it at every launch: sceSystemServiceLaunchApp makes a near call to sceLncUtilLaunchApp, and
       sceLncUtilInitialize sits 0x20 bytes before that. Every byte pattern is checked; no match, no call. */
    int derived = 0;
    if (p_sl && (!p_launch || !p_init)) {
        const unsigned char *code = (const unsigned char *)p_sl;
        for (int off = 0x28; off <= 0x58; off++) {
            if (code[off] != 0xE8) continue;
            int32_t rel = (int32_t)((uint32_t)code[off + 1] | ((uint32_t)code[off + 2] << 8) | ((uint32_t)code[off + 3] << 16) |
                                    ((uint32_t)code[off + 4] << 24));
            if (rel <= 0x800 || rel >= 0x3000) continue;
            const unsigned char *cand = code + off + 5 + rel;
            if (cand[0] != 0x48 || cand[1] != 0x89 || cand[2] != 0xD1) continue;
            if (!p_launch) p_launch = (void *)(uintptr_t)cand;
            const unsigned char *ic = cand - 0x20;
            if (!p_init && ic[0] == 0x48 && ic[1] == 0x8D && ic[2] == 0x3D) { p_init = (void *)(uintptr_t)ic; derived = 1; }
            break;
        }
    }
    vc_s(c, "initializer by the launcher's pattern: "); vc_s(c, derived ? "found" : "not found"); vc_end(c);
    if (r3 != 0) p_appid = 0;
    if (r4 != 0) p_kill = 0;
    vc_s(c, "symbols: init "); vc_s(c, p_init ? "yes" : "no"); vc_s(c, ", launch "); vc_s(c, p_launch ? "yes" : "no");
    vc_s(c, ", appid "); vc_s(c, p_appid ? "yes" : "no"); vc_s(c, ", kill "); vc_s(c, p_kill ? "yes" : "no"); vc_end(c);
    vc_s(c, "symbols: sys launch "); vc_s(c, p_sl ? "yes" : "no"); vc_s(c, ", big app id "); vc_s(c, p_big ? "yes" : "no");
    vc_s(c, ", sys kill "); vc_s(c, p_sk ? "yes" : "no"); vc_end(c);
    if (is_probe) {
        vc_s(c, "RESULT VCTL-PROBE-OK (resolved only, nothing called)"); vc_end(c);
        goto done;
    }
    if (p_init) {
        int ir = ((VcInitFn)p_init)();
        vc_s(c, "sceLncUtilInitialize -> "); vc_x(c, (uint32_t)ir); vc_end(c);
    }
    if (is_appid || is_kill) {
        if (!p_appid && !p_big) { vc_s(c, "RESULT VCTL-NOSYM app id function, nothing called"); vc_end(c); goto done; }
        int id;
        if (p_appid) { id = ((VcAppIdFn)p_appid)(title); vc_s(c, "sceLncUtilGetAppId -> "); }
        else { id = ((VcBigAppFn)p_big)(); vc_s(c, "sceSystemServiceGetAppIdOfBigApp -> "); }
        vc_x(c, (uint32_t)id); vc_end(c);
        if (is_appid) { vc_s(c, "RESULT VCTL-APPID "); vc_x(c, (uint32_t)id); vc_end(c); goto done; }
        if (id <= 0) { vc_s(c, "RESULT VCTL-NOTRUNNING the title has no running app, nothing closed"); vc_end(c); goto done; }
        if (!p_kill && !p_sk) { vc_s(c, "RESULT VCTL-NOSYM kill function, nothing called"); vc_end(c); goto done; }
        int kr;
        if (p_kill) { kr = ((VcKillFn)p_kill)(id); vc_s(c, "sceLncUtilKillApp -> "); }
        else { kr = ((VcSysKillFn)p_sk)(id, -1, 0, 0); vc_s(c, "sceSystemServiceKillApp -> "); }
        vc_x(c, (uint32_t)kr); vc_end(c);
        vc_s(c, kr == 0 ? "RESULT VCTL-KILLED" : "RESULT VCTL-KILL-REFUSED"); vc_end(c);
        goto done;
    }
    /* launch */
    if (!p_launch && !p_sl) { vc_s(c, "RESULT VCTL-NOSYM launch function, nothing called"); vc_end(c); goto done; }
    {
        VcLnc24 p;
        p.size = sizeof(p); p.user_id = uid; p.app_opt = 0; p.crash_report = 0; p.check_flag = 0;
        int lr;
        if (p_launch) { lr = ((VcLaunchFn)p_launch)(title, 0, &p); vc_s(c, "sceLncUtilLaunchApp -> "); }
        else { lr = ((VcLaunchFn)p_sl)(title, 0, &p); vc_s(c, "sceSystemServiceLaunchApp -> "); }
        vc_x(c, (uint32_t)lr); vc_end(c);
        vc_s(c, lr >= 0 ? "RESULT VCTL-LAUNCHED" : "RESULT VCTL-LAUNCH-REFUSED"); vc_end(c);
    }
done:
    if (c->fd >= 0) VC_SYS(6, c->fd, 0, 0, 0, 0, 0, &e);
    return 0;
}
/* end vctl core */

#ifndef VC_HOST_TEST
// Raw FreeBSD amd64 syscall: rax = number, rdi rsi rdx r10 r8 r9; carry set -> rax = errno.
static int64_t vc_raw(int64_t n, int64_t a1, int64_t a2, int64_t a3, int64_t a4, int64_t a5, int64_t a6, int *err)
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

// Entry from the loader. The stack is realigned to 16 bytes here: the system library functions called below use
// aligned SSE stores, and how the loader calls the entry is not ours to assume. It RETURNS, never the exit syscall.
__attribute__((used, force_align_arg_pointer, section(".text.start"))) void _start(void)
{
    (void)vc_main();
}
#endif
