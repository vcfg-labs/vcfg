// vctl (VCFG console control): one command per run, for automated test runs from the PC.
//
// Sent to the owner's GoldHEN BinLoader (port 9090) it executes inside the loader's host process (whereami showed:
// system process NPXS21002, not a process of its own). So it is as small and as passive as it can be: it reads ONE
// command from /data/bb_probe/vctl_cmd.txt, resolves the system's own launch service functions with the dynamic
// linker syscalls, makes the call the command asks for, writes what happened to /data/bb_probe/vctl.txt and RETURNS
// from the entry point. No sockets, no threads, no loops, no memory taken, never the exit syscall (it would kill the
// host). A missing symbol or a refused call is written to the log and nothing is called.
//
// Commands (one line, single spaces, nothing after it; <req> = 8 hex digits chosen by the PC run that owns the call):
//   <req> probe                          resolve the exported names and ask the kernel where the library is mapped;
//                                        prints the segments; reads NO byte of system code, calls nothing
//   <req> scan                           probe + the search for the two unexported functions inside the checked
//                                        segment (reads code bytes there); calls nothing
//   <req> appid  CUSAxxxxx               the running app id (on the owner's firmware: of the big app, whatever it is)
//   <req> kill   CUSAxxxxx <appid hex8>  close the app ONLY when the running app id is exactly the given one (the id
//                                        the same run got from its own launch): another app in front is never closed
//   <req> launch CUSAxxxxx <userid>      start the title for that user (the id is in /data/vcfg_launcher.log: 'uid=')
// The command file is removed as soon as it is read (one command, one run). The log ends with 'END <req>': the PC
// accepts only the answer that carries its own request number.
//
// Safety (review of 2026-11-18): no byte of system code is read before the address is proven to lie inside an
// executable segment of the launch service library (module info, syscall 593); a refused initializer ends the run
// with nothing called.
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
/* a title id the launch service may be asked about: CUSA and five digits, nothing else */
static int vc_title_ok(const char *t)
{
    if (t[0] != 'C' || t[1] != 'U' || t[2] != 'S' || t[3] != 'A') return 0;
    for (int i = 4; i < 9; i++) if (t[i] < '0' || t[i] > '9') return 0;
    return t[9] == 0;
}
/* exactly eight lower-case hex digits (a request number, an app id); the value goes to *out */
static int vc_hex8(const char *t, uint32_t *out)
{
    uint32_t v = 0;
    for (int i = 0; i < 8; i++) {
        char ch = t[i];
        int d = (ch >= '0' && ch <= '9') ? ch - '0' : (ch >= 'a' && ch <= 'f') ? ch - 'a' + 10 : -1;
        if (d < 0) return 0;
        v = (v << 4) | (uint32_t)d;
    }
    if (t[8] != 0) return 0;
    *out = v;
    return 1;
}

/* the kernel's module info (syscall 593, the block sceKernelGetModuleInfo fills): where the library is mapped */
typedef struct { const unsigned char *addr; uint32_t size; int32_t prot; } VcSeg;
typedef struct { uint64_t size; char name[256]; VcSeg seg[4]; uint32_t nseg; unsigned char fp[20]; } VcModInfo;
_Static_assert(sizeof(VcModInfo) == 0x160, "module info block");
/* 1 when [p, p+len) lies inside one readable and executable segment of the module. Addresses are compared as
   numbers: a candidate address is not a pointer into anything until this says so. */
static int vc_in_seg(const VcModInfo *mi, uintptr_t p, uint64_t len)
{
    for (uint32_t i = 0; i < mi->nseg && i < 4; i++) {
        const VcSeg *s = &mi->seg[i];
        uintptr_t a = (uintptr_t)s->addr;
        if ((s->prot & 5) != 5 || !a || s->size < len) continue;
        if (p >= a && (uint64_t)(p - a) <= (uint64_t)s->size - len) return 1;
    }
    return 0;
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
    char *tok[4];
    const char *req = "-", *verb = "", *title = "", *arg = "";
    int nt = 1, bad = 0, stuck = 0;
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

    /* the command: read once, removed at once (a command is never executed twice), then the WHOLE line is checked:
       printable fields divided by single spaces, at most four, nothing after the line end */
    {
        int64_t fd = VC_SYS(5, VC_CMD, 0, 0, 0, 0, 0, &e);   /* O_RDONLY */
        if (fd >= 0) {
            n = VC_SYS(3, fd, cmd, sizeof(cmd) - 1, 0, 0, 0, &e);
            VC_SYS(6, fd, 0, 0, 0, 0, 0, &e);
            /* unlink: our own file in /data/bb_probe. A command that cannot be removed would be there for the next
               run too: it is not executed even once. */
            if (VC_SYS(10, VC_CMD, 0, 0, 0, 0, 0, &e) != 0) stuck = 1;
        }
        if (n < 0) n = 0;
        if (n >= (int64_t)sizeof(cmd) - 1) bad = 1;           /* longer than any command: not ours */
        cmd[n] = 0;
        tok[0] = cmd; tok[1] = tok[2] = tok[3] = cmd + n;
        int64_t i = 0;
        for (; i < n; i++) {
            char ch = cmd[i];
            if (ch == '\n' || (ch == '\r' && i + 1 < n && cmd[i + 1] == '\n')) break;
            if (ch == ' ') {
                cmd[i] = 0;
                if (nt < 4) tok[nt] = cmd + i + 1;
                nt++;
            } else if (ch < 0x21 || ch > 0x7e) bad = 1;
        }
        if (i < n) {
            int64_t after = i + (cmd[i] == '\r' ? 2 : 1);
            cmd[i] = 0;
            if (after != n) bad = 1;
        }
        if (nt > 4) bad = 1;
        for (int k = 0; k < nt && k < 4; k++) if (!*tok[k]) bad = 1;
    }
    uint32_t reqv = 0, want_id = 0;
    if (!bad && vc_hex8(tok[0], &reqv)) req = tok[0]; else bad = 1;
    if (!bad && nt >= 2) verb = tok[1];
    if (!bad && nt >= 3) title = tok[2];
    if (!bad && nt >= 4) arg = tok[3];
    vc_s(c, "req "); vc_s(c, req); vc_s(c, " command '"); vc_s(c, verb); vc_s(c, "' title '"); vc_s(c, title); vc_s(c, "'");
    vc_end(c);
    int is_probe = vc_eq(verb, "probe") && nt == 2, is_appid = vc_eq(verb, "appid") && nt == 3;
    int is_kill = vc_eq(verb, "kill") && nt == 4, is_launch = vc_eq(verb, "launch") && nt == 4;
    int is_scan = vc_eq(verb, "scan") && nt == 2;
    if (stuck) {
        vc_s(c, "RESULT VCTL-REFUSED the command file cannot be removed, nothing called"); vc_end(c);
        goto done;
    }
    if (bad || (!is_probe && !is_scan && !is_appid && !is_kill && !is_launch)) {
        vc_s(c, "RESULT VCTL-REFUSED not a whole known command, nothing called"); vc_end(c);
        goto done;
    }
    if (!is_probe && !is_scan && !vc_title_ok(title)) {
        vc_s(c, "RESULT VCTL-REFUSED bad title id, nothing called"); vc_end(c);
        goto done;
    }
    if (is_kill && (!vc_hex8(arg, &want_id) || (int32_t)want_id <= 0)) {
        vc_s(c, "RESULT VCTL-REFUSED kill needs the app id of the run's own launch, nothing called"); vc_end(c);
        goto done;
    }
    int32_t uid = 0;
    if (is_launch) {
        int64_t v = 0;
        int digits = 0;
        const char *p = arg;
        for (; *p >= '0' && *p <= '9' && digits < 10; p++, digits++) v = v * 10 + (*p - '0');
        if (!digits || *p || v <= 0 || v > 0x7fffffffLL) {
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
       sceLncUtilInitialize sits 0x20 bytes before that. Every byte pattern is checked; no match, no call.
       Nothing is read on trust: the kernel says where the library's code is mapped, and every byte looked at (the
       exported function's first 0x60 bytes, the call target and the 0x20 bytes before it) must lie inside that
       code. No module info, or an address outside it: no search, the functions stay unknown. */
    int derived = 0;
    /* The block is the one sceKernelGetModuleInfo fills (OpenOrbis OrbisKernelModuleInfo, 0x160 bytes; the plugin
       reads it on this console in every game). It sits in a larger area whose rest is a known pattern: if the
       kernel wrote more than 0x160 bytes the layout is not the assumed one and nothing is taken from it. */
    union { VcModInfo mi; unsigned char room[0x400]; } mb;
    VcModInfo *mi = &mb.mi;
    for (unsigned i = sizeof(VcModInfo); i < sizeof(mb.room); i++) mb.room[i] = 0xA5;
    mi->size = sizeof(VcModInfo);
    mi->nseg = 0;
    int64_t rm = VC_SYS(593, handle, mi, 0, 0, 0, 0, &e);
    int past = 0;
    for (unsigned i = sizeof(VcModInfo); i < sizeof(mb.room); i++) if (mb.room[i] != 0xA5) past = 1;
    int mapped = rm == 0 && !past && mi->size == sizeof(VcModInfo) && mi->nseg >= 1 && mi->nseg <= 4;
    vc_s(c, "module info -> "); vc_d(c, rm); vc_s(c, " segments "); vc_d(c, mapped ? (int64_t)mi->nseg : 0);
    if (past) vc_s(c, " (the kernel wrote past the block: layout unknown, not used)");
    vc_end(c);
    /* what the kernel said, for the owner to look at before a 'scan' is ever sent: every segment, and where the
       exported launch function lies in it. Numbers only; no byte of the library is read here. */
    for (uint32_t i = 0; mapped && i < mi->nseg; i++) {
        uintptr_t a = (uintptr_t)mi->seg[i].addr, f = (uintptr_t)p_sl;
        vc_s(c, "segment "); vc_d(c, i); vc_s(c, " addr "); vc_x(c, (uint64_t)a >> 32); vc_s(c, ":"); vc_x(c, (uint64_t)a);
        vc_s(c, " size "); vc_x(c, mi->seg[i].size); vc_s(c, " prot "); vc_d(c, mi->seg[i].prot);
        if (p_sl && f >= a && f - a < mi->seg[i].size) { vc_s(c, " sys launch at +"); vc_x(c, (uint64_t)(f - a)); }
        vc_end(c);
    }
    if (!is_probe && p_sl && (!p_launch || !p_init) && mapped && vc_in_seg(mi, (uintptr_t)p_sl, 0x60)) {
        const unsigned char *code = (const unsigned char *)p_sl;
        for (int off = 0x28; off <= 0x58; off++) {
            if (code[off] != 0xE8) continue;
            int32_t rel = (int32_t)((uint32_t)code[off + 1] | ((uint32_t)code[off + 2] << 8) | ((uint32_t)code[off + 3] << 16) |
                                    ((uint32_t)code[off + 4] << 24));
            if (rel <= 0x800 || rel >= 0x3000) continue;
            uintptr_t cu = (uintptr_t)p_sl + (uintptr_t)(off + 5) + (uintptr_t)(intptr_t)rel;
            if (cu < 0x20 || !vc_in_seg(mi, cu - 0x20, 0x20 + 3)) continue;
            const unsigned char *cand = (const unsigned char *)cu;
            if (cand[0] != 0x48 || cand[1] != 0x89 || cand[2] != 0xD1) continue;
            if (!p_launch) p_launch = (void *)(uintptr_t)cand;
            const unsigned char *ic = cand - 0x20;
            if (!p_init && ic[0] == 0x48 && ic[1] == 0x8D && ic[2] == 0x3D) { p_init = (void *)(uintptr_t)ic; derived = 1; }
            break;
        }
    }
    vc_s(c, "initializer by the launcher's pattern: "); vc_s(c, is_probe ? "not searched (probe reads no code)" : derived ? "found" : "not found"); vc_end(c);
    if (r3 != 0) p_appid = 0;
    if (r4 != 0) p_kill = 0;
    vc_s(c, "symbols: init "); vc_s(c, p_init ? "yes" : "no"); vc_s(c, ", launch "); vc_s(c, p_launch ? "yes" : "no");
    vc_s(c, ", appid "); vc_s(c, p_appid ? "yes" : "no"); vc_s(c, ", kill "); vc_s(c, p_kill ? "yes" : "no"); vc_end(c);
    vc_s(c, "symbols: sys launch "); vc_s(c, p_sl ? "yes" : "no"); vc_s(c, ", big app id "); vc_s(c, p_big ? "yes" : "no");
    vc_s(c, ", sys kill "); vc_s(c, p_sk ? "yes" : "no"); vc_end(c);
    if (is_probe) {
        vc_s(c, "RESULT VCTL-PROBE-OK (names resolved, module info asked; no code byte read, nothing called)"); vc_end(c);
        goto done;
    }
    if (is_scan) {
        vc_s(c, p_init && p_launch ? "RESULT VCTL-SCAN-OK" : "RESULT VCTL-SCAN-NOTFOUND");
        vc_s(c, " (code bytes read only inside the checked segment, nothing called)"); vc_end(c);
        goto done;
    }
    if (p_init) {
        int ir = ((VcInitFn)p_init)();
        vc_s(c, "sceLncUtilInitialize -> "); vc_x(c, (uint32_t)ir); vc_end(c);
        if (ir != 0) {
            vc_s(c, "RESULT VCTL-INIT-REFUSED the launch service client did not start, nothing else called"); vc_end(c);
            goto done;
        }
    }
    if (is_appid || is_kill) {
        if (!p_appid && !p_big) { vc_s(c, "RESULT VCTL-NOSYM app id function, nothing called"); vc_end(c); goto done; }
        int id;
        if (p_appid) { id = ((VcAppIdFn)p_appid)(title); vc_s(c, "sceLncUtilGetAppId -> "); }
        else { id = ((VcBigAppFn)p_big)(); vc_s(c, "sceSystemServiceGetAppIdOfBigApp -> "); }
        vc_x(c, (uint32_t)id); vc_end(c);
        if (is_appid) { vc_s(c, "RESULT VCTL-APPID "); vc_x(c, (uint32_t)id); vc_end(c); goto done; }
        if (id <= 0) { vc_s(c, "RESULT VCTL-NOTRUNNING the title has no running app, nothing closed"); vc_end(c); goto done; }
        if ((uint32_t)id != want_id) {
            vc_s(c, "RESULT VCTL-KILL-REFUSED the running app is not the one this run started, nothing closed"); vc_end(c);
            goto done;
        }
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
        /* a started app answers with its app id: the run keeps it and gives it back to kill */
        vc_s(c, lr > 0 ? "RESULT VCTL-LAUNCHED " : "RESULT VCTL-LAUNCH-REFUSED "); vc_x(c, (uint32_t)lr); vc_end(c);
    }
done:
    vc_s(c, "END "); vc_s(c, req); vc_end(c);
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
