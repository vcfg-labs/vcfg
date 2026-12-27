// vpad_daemon: system-wide Virtual DualShock 4 + HDMI mode inspector daemon for PS4 automated debugging.
//
// Virtual DS4 registration & packet synthesis adapted from ChiricoG/OneFamily (MIT License, daemon/src/vpad.c):
//   sceMbusInit -> scePadInit -> scePadMbusInit -> scePadSetProcessPrivilege(1) ->
//   scePadVirtualDeviceAddDevice(type=1) -> sceMbusBindDeviceWithUserId -> scePadVirtualDeviceInsertData.
//
// Licence of the adapted code (https://github.com/ChiricoG/OneFamily):
//
//   MIT License
//
//   Copyright (c) 2026 xbox_controller_plugin contributors
//
//   Permission is hereby granted, free of charge, to any person obtaining a copy
//   of this software and associated documentation files (the "Software"), to deal
//   in the Software without restriction, including without limitation the rights
//   to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
//   copies of the Software, and to permit persons to whom the Software is
//   furnished to do so, subject to the following conditions:
//
//   The above copyright notice and this permission notice shall be included in all
//   copies or substantial portions of the Software.
//
//   THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
//   IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
//   FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
//   AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
//   LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
//   OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
//   SOFTWARE.
//
// Safety & BinLoader (port 9090) non-blocking design:
//   - Freestanding, no SDK, no libc, ZERO runtime relocations (asserted by build.ps1 via llvm-readelf).
//   - Uses GoldHEN's built-in syscall 500 (GOLDHEN_SDK_CMD_JAILBREAK / UNJAILBREAK) for authority elevation
//     to SceShellCore (0x3800000000010003ULL) — zero Ring-0 SYS_KEXEC kernel pointer dereferences.
//   - On entry (_start): sends "QUIT\n" to 127.0.0.1:6969 in case an older instance is running, mmaps its own
//     128 KB resident RWX buffer, copies [__start .. k_vpad_end_mark+8) into it, spawns a detached pthread
//     ("vcfg_vpad") inside the resident buffer, logs /data/bb_probe/vpad_daemon.txt, and RETURNS immediately
//     from _start (<120 ms) so GoldHEN BinLoader :9090 stays 100% free for netpool (physhm_creator) and vctl.

#ifndef VP_HOST_TEST
typedef signed char int8_t;
typedef unsigned char uint8_t;
typedef short int16_t;
typedef unsigned short uint16_t;
typedef int int32_t;
typedef unsigned int uint32_t;
typedef long int64_t;
typedef unsigned long uint64_t;
typedef long intptr_t;
typedef unsigned long uintptr_t;
typedef unsigned long size_t;
#else
#include <stdint.h>
#include <stddef.h>
#endif

#define VP_PORT 6969
#define VP_RESIDENT_BYTES 0x20000UL
#define VP_LOG_PATH "/data/bb_probe/vpad_daemon.txt"
#define VP_MAX_SEQ 32

#define DS4_BTN_SHARE     0x000001u
#define DS4_BTN_L3        0x000002u
#define DS4_BTN_R3        0x000004u
#define DS4_BTN_OPTIONS   0x000008u
#define DS4_BTN_UP        0x000010u
#define DS4_BTN_RIGHT     0x000020u
#define DS4_BTN_DOWN      0x000040u
#define DS4_BTN_LEFT      0x000080u
#define DS4_BTN_L2        0x000100u
#define DS4_BTN_R2        0x000200u
#define DS4_BTN_L1        0x000400u
#define DS4_BTN_R1        0x000800u
#define DS4_BTN_TRIANGLE  0x001000u
#define DS4_BTN_CIRCLE    0x002000u
#define DS4_BTN_CROSS     0x004000u
#define DS4_BTN_SQUARE    0x008000u
#define DS4_BTN_PS        0x010000u
#define DS4_BTN_TOUCHPAD  0x100000u

typedef struct {
    uint8_t sin_len;
    uint8_t sin_family;
    uint16_t sin_port;
    uint32_t sin_addr;
    uint8_t sin_zero[8];
} VpSockAddrIn;

typedef struct {
    uint32_t cr_uid;
    uint32_t cr_ruid;
    uint32_t cr_rgid;
    uint32_t cr_groups;
    uint64_t cr_paid;
    uint64_t cr_caps[2];
    void *cr_prison;
    void *fd_cdir;
    void *fd_jdir;
    void *fd_rdir;
} VpJbBackup;

typedef struct {
    uint32_t size;
    uint32_t type;
    uint32_t flags;
    uint32_t reserved;
} VpVirtParam;

typedef struct {
    uint16_t x, y;
    uint8_t finger;
    uint8_t pad[3];
} VpTouch;

typedef struct {
    uint8_t fingers;
    uint8_t pad1[3];
    uint32_t pad2;
    VpTouch touch[2];
} VpTouchData;

// Exact OpenOrbis OrbisPadData layout (orbis/_types/pad.h)
typedef struct {
    uint32_t buttons;
    uint8_t lx, ly;
    uint8_t rx, ry;
    uint8_t l2, r2;
    uint16_t padding;
    float qx, qy, qz, qw;
    float vx, vy, vz;
    float ax, ay, az;
    VpTouchData touch;
    uint8_t connected;
    uint64_t timestamp;
    uint8_t ext[16];
    uint8_t count;
    uint8_t unknown[15];
} VpPadData;

typedef struct __attribute__((packed)) {
    uint32_t size;
    uint8_t encoding;
    uint8_t range;
    uint8_t colorimetry;
    uint8_t depth;
    uint64_t refresh_rate;
    uint64_t resolution;
    uint8_t reserved[8];
} VpVoMode;

typedef struct {
    uint32_t hold_ms;
    uint32_t buttons;
    uint8_t lx, ly, rx, ry, l2, r2;
    uint16_t pad;
} VpStep;

typedef int (*FnPthreadCreate)(void **thr, const void *attr, void *(* entry)(void *), void *arg, const char *name);
typedef int (*FnPthreadDetach)(void *thr);
typedef int (*FnSendNotif)(int dev, const void *req, size_t sz, int blocking);
typedef int32_t (*FnLoadStartMod)(const char *name, size_t argc, const void *argv, uint32_t flags, void *opt, void *res);

typedef int (*FnUserInit)(void *param);
typedef int (*FnGetLoginList)(int32_t list[4]);
typedef int (*FnGetInitUser)(int32_t *uid);
typedef int (*FnGetUserName)(int32_t uid, char *buf, size_t sz);

typedef int (*FnMbusInit)(void);
typedef int (*FnMbusBind)(int handle, int32_t uid);
typedef int (*FnMbusDisc)(int devId);
typedef int (*FnMbusResolve)(int32_t handle, int64_t *outDevId);

typedef int (*FnPadInit)(void);
typedef int (*FnPadMbusInit)(void);
typedef int (*FnPadSetPriv)(int priv);
typedef int (*FnPadSetConn)(int handle, int conn);
typedef int (*FnPadVirtAdd)(const VpVirtParam *p, int *outHandle);
typedef int (*FnPadVirtIns)(int handle, const void *data);
typedef int (*FnPadVirtDel)(int handle);
typedef int32_t (*FnPadGetHandle)(int32_t uid, uint32_t type, uint32_t idx);
typedef int32_t (*FnPadOpen)(int32_t uid, int32_t type, int32_t idx, void *param);
typedef int32_t (*FnPadClose)(int32_t handle);
typedef int32_t (*FnPadReadState)(int32_t handle, void *data);
typedef int32_t (*FnPadGetDevId)(int32_t handle, int64_t *outDevId);
typedef int32_t (*FnPadDiscPort)(int32_t handle);
typedef int32_t (*FnPadDiscDev)(int32_t id);

typedef int32_t (*FnHidInit)(void);
typedef int32_t (*FnHidGetDevId)(int32_t handle, int64_t *outDevId);
typedef int32_t (*FnHidDiscPort)(int32_t handle);
typedef int32_t (*FnHidDiscDev)(int32_t devId);
typedef int32_t (*FnHidDiscHandle)(int32_t handle);

typedef int32_t (*FnVoGetCur)(uint64_t dev, VpVoMode *out);

#ifndef VP_HOST_TEST
static int64_t vp_sys(int64_t n, int64_t a1, int64_t a2, int64_t a3, int64_t a4, int64_t a5, int64_t a6, int *err)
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
    if (cf) {
        if (err) *err = (int)rax;
        return -1;
    }
    if (err) *err = 0;
    return rax;
}
#define VP_SYS(n, a1, a2, a3, a4, a5, a6, ep) \
    vp_sys((n), (int64_t)(intptr_t)(a1), (int64_t)(intptr_t)(a2), (int64_t)(intptr_t)(a3), \
           (int64_t)(intptr_t)(a4), (int64_t)(intptr_t)(a5), (int64_t)(intptr_t)(a6), (ep))
#endif

static void vp_zero(void *dst, size_t n)
{
    volatile uint8_t *p = (volatile uint8_t *)dst;
    for (size_t i = 0; i < n; i++) p[i] = 0;
}

static void vp_copy(void *dst, const void *src, size_t n)
{
    volatile uint8_t *d = (volatile uint8_t *)dst;
    const volatile uint8_t *s = (const volatile uint8_t *)src;
    for (size_t i = 0; i < n; i++) d[i] = s[i];
}

static size_t vp_slen(const char *s)
{
    size_t n = 0;
    while (s[n]) n++;
    return n;
}

static int vp_streq(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

static int vp_starts(const char *s, const char *pre)
{
    while (*pre && *s == *pre) { s++; pre++; }
    return *pre == 0;
}

static uint16_t vp_htons(uint16_t v)
{
    return (uint16_t)((v >> 8) | (v << 8));
}

// String builder without libc
typedef struct {
    char *buf;
    int cap;
    int n;
} VpSb;

static void sb_init(VpSb *b, char *buf, int cap)
{
    b->buf = buf;
    b->cap = cap;
    b->n = 0;
    if (cap > 0) buf[0] = 0;
}

static void sb_s(VpSb *b, const char *s)
{
    while (*s && b->n + 1 < b->cap) b->buf[b->n++] = *s++;
    if (b->cap > 0) b->buf[b->n] = 0;
}

static void sb_c(VpSb *b, char c)
{
    if (b->n + 1 < b->cap) {
        b->buf[b->n++] = c;
        b->buf[b->n] = 0;
    }
}

static void sb_i(VpSb *b, int64_t v)
{
    char t[24];
    int k = 0;
    uint64_t u = v < 0 ? (uint64_t)(-v) : (uint64_t)v;
    if (v < 0) sb_c(b, '-');
    do { t[k++] = (char)('0' + (int)(u % 10u)); u /= 10u; } while (u && k < 22);
    while (k > 0) sb_c(b, t[--k]);
}

static void sb_x(VpSb *b, uint64_t v)
{
    char t[20];
    int k = 0;
    sb_s(b, "0x");
    do {
        int d = (int)(v & 15u);
        t[k++] = (char)(d < 10 ? '0' + d : 'a' + d - 10);
        v >>= 4;
    } while (v && k < 18);
    while (k > 0) sb_c(b, t[--k]);
}

static const char *parse_u64(const char *p, uint64_t *out, int base_hint)
{
    while (*p == ' ' || *p == '\t') p++;
    int base = base_hint;
    if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) {
        base = 16;
        p += 2;
    } else if (base == 0) {
        base = 10;
    }
    uint64_t v = 0;
    int any = 0;
    while (*p) {
        char ch = *p;
        int d = -1;
        if (ch >= '0' && ch <= '9') d = ch - '0';
        else if (base == 16 && ch >= 'a' && ch <= 'f') d = ch - 'a' + 10;
        else if (base == 16 && ch >= 'A' && ch <= 'F') d = ch - 'A' + 10;
        if (d < 0 || d >= base) break;
        v = v * (uint64_t)base + (uint64_t)d;
        any = 1;
        p++;
    }
    if (!any) return 0;
    *out = v;
    return p;
}

// Command-line parser (host-testable)
static int vp_parse_seq(const char *args, VpStep *steps, int max_steps)
{
    uint64_t cnt = 0;
    const char *p = parse_u64(args, &cnt, 10);
    if (!p || cnt == 0 || (int)cnt > max_steps) return -1;
    for (int i = 0; i < (int)cnt; i++) {
        uint64_t ms = 0, btn = 0, lx = 128, ly = 128, rx = 128, ry = 128, l2 = 0, r2 = 0;
        p = parse_u64(p, &ms, 10);
        if (!p || *p != ',') return -1;
        p = parse_u64(p + 1, &btn, 16);
        if (!p) return -1;
        if (*p == ',') {
            p = parse_u64(p + 1, &lx, 10); if (!p || *p != ',') return -1;
            p = parse_u64(p + 1, &ly, 10); if (!p || *p != ',') return -1;
            p = parse_u64(p + 1, &rx, 10); if (!p || *p != ',') return -1;
            p = parse_u64(p + 1, &ry, 10); if (!p || *p != ',') return -1;
            p = parse_u64(p + 1, &l2, 10); if (!p || *p != ',') return -1;
            p = parse_u64(p + 1, &r2, 10); if (!p) return -1;
        } else {
            if (btn & DS4_BTN_L2) l2 = 255;
            if (btn & DS4_BTN_R2) r2 = 255;
        }
        steps[i].hold_ms = (uint32_t)(ms > 60000u ? 60000u : ms);
        steps[i].buttons = (uint32_t)btn;
        steps[i].lx = (uint8_t)(lx > 255u ? 255u : lx);
        steps[i].ly = (uint8_t)(ly > 255u ? 255u : ly);
        steps[i].rx = (uint8_t)(rx > 255u ? 255u : rx);
        steps[i].ry = (uint8_t)(ry > 255u ? 255u : ry);
        steps[i].l2 = (uint8_t)(l2 > 255u ? 255u : l2);
        steps[i].r2 = (uint8_t)(r2 > 255u ? 255u : r2);
        steps[i].pad = 0;
    }
    return (int)cnt;
}

static void vp_fill_pad_packet(VpPadData *out, uint32_t btn, uint8_t lx, uint8_t ly,
                               uint8_t rx, uint8_t ry, uint8_t l2, uint8_t r2, uint64_t ts_us)
{
    vp_zero(out, sizeof(*out));
    out->buttons = btn;
    out->lx = lx;
    out->ly = ly;
    out->rx = rx;
    out->ry = ry;
    out->l2 = l2;
    out->r2 = r2;
    out->qw = 1.0f;
    out->ay = -1.0f;
    out->connected = 1;
    out->count = 1;
    out->timestamp = ts_us;
    if (btn & DS4_BTN_TOUCHPAD) {
        out->touch.fingers = 1;
        out->touch.touch[0].finger = 0;
        out->touch.touch[0].x = 960;
        out->touch.touch[0].y = 470;
    }
}

#ifndef VP_HOST_TEST

static uint64_t vp_now_us(void)
{
    struct { int64_t sec; int64_t nsec; } ts;
    int e = 0;
    ts.sec = 0;
    ts.nsec = 0;
    VP_SYS(232 /* clock_gettime */, 4 /* CLOCK_MONOTONIC */, &ts, 0, 0, 0, 0, &e);
    return (uint64_t)ts.sec * 1000000ULL + (uint64_t)ts.nsec / 1000ULL;
}

static void vp_sleep_us(uint64_t us)
{
    struct { int64_t sec; int64_t nsec; } req;
    int e = 0;
    req.sec = (int64_t)(us / 1000000ULL);
    req.nsec = (int64_t)((us % 1000000ULL) * 1000ULL);
    VP_SYS(240 /* nanosleep */, &req, 0, 0, 0, 0, 0, &e);
}

static void vp_log_line(const char *msg, int trunc)
{
    int e = 0;
    int flags = trunc ? 0x601 /* O_WRONLY|O_CREAT|O_TRUNC */ : 0x209 /* O_WRONLY|O_CREAT|O_APPEND */;
    int64_t fd = VP_SYS(5 /* open */, VP_LOG_PATH, flags, 0666, 0, 0, 0, &e);
    if (fd >= 0) {
        size_t n = vp_slen(msg);
        if (n > 0) VP_SYS(4 /* write */, fd, msg, n, 0, 0, 0, &e);
        VP_SYS(4 /* write */, fd, "\n", 1, 0, 0, 0, &e);
        VP_SYS(6 /* close */, fd, 0, 0, 0, 0, 0, &e);
    }
}

static int vp_dlsym(int h, const char *sym, void **out)
{
    int e = 0;
    void *p = 0;
    if (h > 0 && VP_SYS(591, h, sym, &p, 0, 0, 0, &e) == 0 && p != 0) {
        *out = p;
        return 0;
    }
    return -1;
}

static void vp_resolve_kernel_fns(FnPthreadCreate *out_create, FnPthreadDetach *out_detach,
                                  FnSendNotif *out_notif, FnLoadStartMod *out_load)
{
    *out_create = 0;
    *out_detach = 0;
    if (out_notif) *out_notif = 0;
    if (out_load) *out_load = 0;

    // Scan already-loaded modules in this process via sys_dynlib_get_list (592).
    // IMPORTANT: 3rd argument of syscall 592 is size_t* (8 bytes on Orbis x86_64), NEVER int*!
    uint32_t handles[256];
    size_t count = 0;
    int e = 0;
    if (VP_SYS(592, handles, 256, &count, 0, 0, 0, &e) == 0 && count > 0) {
        if (count > 256u) count = 256u;
        for (size_t i = 0; i < count; i++) {
            int mh = (int)handles[i];
            if (!*out_create) vp_dlsym(mh, "scePthreadCreate", (void **)out_create);
            if (!*out_detach) vp_dlsym(mh, "scePthreadDetach", (void **)out_detach);
            if (out_notif && !*out_notif) vp_dlsym(mh, "sceKernelSendNotificationRequest", (void **)out_notif);
            if (out_load && !*out_load) vp_dlsym(mh, "sceKernelLoadStartModule", (void **)out_load);
        }
    }
}
#endif /* !VP_HOST_TEST */

typedef struct {
    VpJbBackup jb_orig;
    VpJbBackup jb_elev;
    int jb_have_orig;
    int jb_have_elev;
    int jb_active;
    FnSendNotif fn_notif;
    FnLoadStartMod fn_load_mod;
    FnUserInit fn_user_init;
    FnGetLoginList fn_login_list;
    FnGetInitUser fn_init_user;
    FnGetUserName fn_user_name;
    FnMbusInit fn_mbus_init;
    FnMbusBind fn_mbus_bind;
    FnMbusDisc fn_mbus_disc;
    FnMbusResolve fn_mbus_res;
    FnPadInit fn_pad_init;
    FnPadMbusInit fn_pad_mbus_init;
    FnPadSetPriv fn_pad_priv;
    FnPadSetConn fn_pad_conn;
    FnPadVirtAdd fn_virt_add;
    FnPadVirtIns fn_virt_ins;
    FnPadVirtDel fn_virt_del;
    FnPadGetHandle fn_pad_geth;
    FnPadOpen fn_pad_open;
    FnPadClose fn_pad_close;
    FnPadReadState fn_pad_readst;
    FnPadGetDevId fn_pad_devid;
    FnPadDiscPort fn_pad_discp;
    FnPadDiscDev fn_pad_discd;
    FnHidInit fn_hid_init;
    FnHidGetDevId fn_hid_devid;
    FnHidDiscPort fn_hid_discp;
    FnHidDiscDev fn_hid_discd;
    FnHidDiscHandle fn_hid_disch;
    FnVoGetCur fn_vo_cur;

    int subsys_ready;
    volatile int boot_ack;
    int vhandle;
    int32_t bound_uid;
    int last_bind_rc;
    char user_name[64];

    uint32_t cur_btn;
    uint8_t cur_lx, cur_ly, cur_rx, cur_ry, cur_l2, cur_r2;
    uint64_t state_expire_us;
    uint64_t last_send_us;
    uint32_t last_sent_btn;
    uint8_t last_sent_lx, last_sent_ly, last_sent_rx, last_sent_ry, last_sent_l2, last_sent_r2;
    int has_sent_first;

    VpStep seq[VP_MAX_SEQ];
    int seq_len;
    int seq_idx;
    uint64_t seq_step_end_us;
} VpDaemon;

#ifndef VP_HOST_TEST
static void vp_notify(VpDaemon *d, const char *text)
{
    if (!d->fn_notif || !text) return;
    struct {
        int32_t type, reqId, priority, msgId, targetId, userId, unk1, unk2, appId, errorNum, unk3;
        uint8_t useIcon;
        char message[1024];
        char iconUri[1024];
        char unk[1024];
    } req;
    vp_zero(&req, sizeof(req));
    req.targetId = -1;
    int k = 0;
    while (text[k] && k < 1020) { req.message[k] = text[k]; k++; }
    req.message[k] = 0;
    d->fn_notif(0, &req, sizeof(req), 0);
}

static int vp_load_sprx(VpDaemon *d, const char *full_path, const char *probe_sym, int *out_h)
{
    *out_h = 0;
    // 1. Check if already loaded in this process
    if (probe_sym) {
        uint32_t handles[256];
        size_t count = 0;
        int e = 0;
        if (VP_SYS(592, handles, 256, &count, 0, 0, 0, &e) == 0 && count > 0) {
            if (count > 256u) count = 256u;
            for (size_t i = 0; i < count; i++) {
                void *fn = 0;
                if (vp_dlsym((int)handles[i], probe_sym, &fn) == 0 && fn) {
                    *out_h = (int)handles[i];
                    return 0;
                }
            }
        }
    }
    // 2. Properly load + relocate + start via libkernel sceKernelLoadStartModule (NEVER raw syscall 594!)
    if (!d->fn_load_mod) return -1;
    int32_t mh = d->fn_load_mod(full_path, 0, 0, 0, 0, 0);
    if (mh > 0) {
        *out_h = (int)mh;
        return 0;
    }
    return (int)mh;
}

static void vp_ensure_hid(VpDaemon *d)
{
    if (d->fn_hid_init) return;
    int h_hid = 0;
    if (vp_load_sprx(d, "/system/common/lib/libSceHidControl.sprx", "sceHidControlInit", &h_hid) == 0) {
        vp_dlsym(h_hid, "sceHidControlInit", (void **)&d->fn_hid_init);
        vp_dlsym(h_hid, "sceHidControlGetDeviceId", (void **)&d->fn_hid_devid);
        vp_dlsym(h_hid, "sceHidControlDisconnectPort", (void **)&d->fn_hid_discp);
        vp_dlsym(h_hid, "sceHidControlDisconnectDevice", (void **)&d->fn_hid_discd);
        vp_dlsym(h_hid, "sceHidControlDisconnectHandle", (void **)&d->fn_hid_disch);
        if (d->fn_hid_init) d->fn_hid_init();
    }
}

static void vp_priv_enter(VpDaemon *d)
{
    int e = 0;
    if (d->jb_have_elev && !d->jb_active) {
        VpJbBackup tmp = d->jb_elev;
        VP_SYS(500, 3 /* GOLDHEN_SDK_CMD_UNJAILBREAK */, &tmp, 0, 0, 0, 0, &e);
        d->jb_active = 1;
    }
}
static void vp_priv_leave(VpDaemon *d)
{
    int e = 0;
    if (d->jb_have_orig && d->jb_active && d->vhandle < 0) {
        VpJbBackup tmp = d->jb_orig;
        VP_SYS(500, 3 /* GOLDHEN_SDK_CMD_UNJAILBREAK */, &tmp, 0, 0, 0, 0, &e);
        d->jb_active = 0;
    }
}

static int vp_init_subsys(VpDaemon *d)
{
    if (d->subsys_ready) return 0;
    int e = 0;
    char msg[180];
    VpSb sb;

    vp_log_line("INIT step1 jailbreak", 0);
    if (!d->jb_have_orig) {
        VpJbBackup jb1, jb2;
        vp_zero(&jb1, sizeof(jb1));
        vp_zero(&jb2, sizeof(jb2));
        if (VP_SYS(500, 2 /* GOLDHEN_SDK_CMD_JAILBREAK */, &jb1, 0, 0, 0, 0, &e) == 0) {
            d->jb_orig = jb1;
            d->jb_have_orig = 1;
            int64_t r2 = VP_SYS(500, 2, &jb2, 0, 0, 0, 0, &e);
            if (r2 == 0 && jb2.fd_rdir != 0) {
                jb2.cr_paid = 0x3800000000010003ULL;
                jb2.cr_caps[0] = ~0ULL;
                jb2.cr_caps[1] = ~0ULL;
                d->jb_elev = jb2;
                d->jb_have_elev = 1;
                d->jb_active = 1;
                VP_SYS(500, 3 /* GOLDHEN_SDK_CMD_UNJAILBREAK */, &jb2, 0, 0, 0, 0, &e);
            }
        }
    } else {
        vp_priv_enter(d);
    }

    int h_us = 0, h_mb = 0, h_pad = 0, h_vo = 0;
    int lr = vp_load_sprx(d, "/system/common/lib/libSceUserService.sprx", "sceUserServiceInitialize", &h_us);
    sb_init(&sb, msg, sizeof(msg));
    sb_s(&sb, "INIT step2 UserService lr="); sb_x(&sb, (uint64_t)(uint32_t)lr); sb_s(&sb, " h="); sb_i(&sb, h_us);
    vp_log_line(msg, 0);
    if (lr == 0 && h_us > 0) {
        vp_dlsym(h_us, "sceUserServiceInitialize", (void **)&d->fn_user_init);
        vp_dlsym(h_us, "sceUserServiceGetLoginUserIdList", (void **)&d->fn_login_list);
        vp_dlsym(h_us, "sceUserServiceGetInitialUser", (void **)&d->fn_init_user);
        vp_dlsym(h_us, "sceUserServiceGetUserName", (void **)&d->fn_user_name);
        uint32_t prio = 0x2bc;
        if (d->fn_user_init) d->fn_user_init(&prio);
    }

    lr = vp_load_sprx(d, "/system/common/lib/libSceMbus.sprx", "sceMbusInit", &h_mb);
    sb_init(&sb, msg, sizeof(msg));
    sb_s(&sb, "INIT step3 Mbus lr="); sb_x(&sb, (uint64_t)(uint32_t)lr); sb_s(&sb, " h="); sb_i(&sb, h_mb);
    vp_log_line(msg, 0);
    if (lr == 0 && h_mb > 0) {
        vp_dlsym(h_mb, "sceMbusInit", (void **)&d->fn_mbus_init);
        vp_dlsym(h_mb, "sceMbusBindDeviceWithUserId", (void **)&d->fn_mbus_bind);
        vp_dlsym(h_mb, "sceMbusDisconnectDevice", (void **)&d->fn_mbus_disc);
        vp_dlsym(h_mb, "sceMbusResolveByHandle", (void **)&d->fn_mbus_res);
        if (d->fn_mbus_init) d->fn_mbus_init();
    }

    lr = vp_load_sprx(d, "/system/common/lib/libSceVideoOut.sprx", "sceVideoOutGetCurrentOutputMode_", &h_vo);
    sb_init(&sb, msg, sizeof(msg));
    sb_s(&sb, "INIT step4 VideoOut lr="); sb_x(&sb, (uint64_t)(uint32_t)lr); sb_s(&sb, " h="); sb_i(&sb, h_vo);
    vp_log_line(msg, 0);
    if (lr == 0 && h_vo > 0) {
        vp_dlsym(h_vo, "sceVideoOutGetCurrentOutputMode_", (void **)&d->fn_vo_cur);
    }

    lr = vp_load_sprx(d, "/system/common/lib/libScePad.sprx", "scePadVirtualDeviceAddDevice", &h_pad);
    sb_init(&sb, msg, sizeof(msg));
    sb_s(&sb, "INIT step5 Pad lr="); sb_x(&sb, (uint64_t)(uint32_t)lr); sb_s(&sb, " h="); sb_i(&sb, h_pad);
    vp_log_line(msg, 0);
    if (lr != 0 || h_pad <= 0) {
        vp_log_line("INIT ERR: libScePad load failed", 0);
        vp_priv_leave(d);
        return -1;
    }
    vp_dlsym(h_pad, "scePadInit", (void **)&d->fn_pad_init);
    vp_dlsym(h_pad, "scePadMbusInit", (void **)&d->fn_pad_mbus_init);
    vp_dlsym(h_pad, "scePadSetProcessPrivilege", (void **)&d->fn_pad_priv);
    vp_dlsym(h_pad, "scePadSetConnection", (void **)&d->fn_pad_conn);
    vp_dlsym(h_pad, "scePadVirtualDeviceAddDevice", (void **)&d->fn_virt_add);
    vp_dlsym(h_pad, "scePadVirtualDeviceInsertData", (void **)&d->fn_virt_ins);
    vp_dlsym(h_pad, "scePadVirtualDeviceDeleteDevice", (void **)&d->fn_virt_del);
    vp_dlsym(h_pad, "scePadGetHandle", (void **)&d->fn_pad_geth);
    vp_dlsym(h_pad, "scePadOpen", (void **)&d->fn_pad_open);
    vp_dlsym(h_pad, "scePadClose", (void **)&d->fn_pad_close);
    vp_dlsym(h_pad, "scePadReadState", (void **)&d->fn_pad_readst);
    vp_dlsym(h_pad, "scePadGetDeviceId", (void **)&d->fn_pad_devid);
    vp_dlsym(h_pad, "scePadDisconnectPort", (void **)&d->fn_pad_discp);
    vp_dlsym(h_pad, "scePadDisconnectDevice", (void **)&d->fn_pad_discd);
    if (!d->fn_mbus_bind) vp_dlsym(h_pad, "sceMbusBindDeviceWithUserId", (void **)&d->fn_mbus_bind);

    if (d->fn_pad_init) d->fn_pad_init();
    if (d->fn_pad_mbus_init) d->fn_pad_mbus_init();
    if (d->fn_pad_priv) d->fn_pad_priv(1);

    if (!d->fn_virt_add || !d->fn_virt_ins) {
        vp_log_line("INIT ERR: VirtualDevice symbols missing", 0);
        vp_priv_leave(d);
        return -2;
    }
    d->subsys_ready = 1;
    vp_priv_leave(d);
    vp_log_line("INIT OK subsys_ready=1", 0);
    return 0;
}

static int32_t vp_find_user(VpDaemon *d)
{
    int32_t list[4] = { -1, -1, -1, -1 };
    if (d->fn_login_list && d->fn_login_list(list) == 0) {
        for (int i = 0; i < 4; i++) {
            if (list[i] > 0 && (uint32_t)list[i] != 0xffffffffu) return list[i];
        }
    }
    int32_t uid = -1;
    if (d->fn_init_user && d->fn_init_user(&uid) == 0 && uid > 0) return uid;
    return -1;
}

static void vp_disconnect_phys_ds4(VpDaemon *d, int32_t uid)
{
    if (uid <= 0) return;
    vp_ensure_hid(d);
    int32_t ph = -1;
    int opened = 0;
    if (d->fn_pad_geth) ph = d->fn_pad_geth(uid, 0, 0);
    if (ph < 0 && d->fn_pad_open) {
        ph = d->fn_pad_open(uid, 0, 0, 0);
        if (ph >= 0) opened = 1;
    }
    if (ph >= 0 && ph != d->vhandle) {
        uint8_t st[256];
        if (d->fn_pad_readst) { vp_zero(st, sizeof(st)); d->fn_pad_readst(ph, st); }
        int64_t dev[4] = { 0, 0, 0, 0 };
        if (d->fn_pad_devid) d->fn_pad_devid(ph, dev);
        if (dev[0] <= 0 && d->fn_hid_devid) d->fn_hid_devid(ph, dev);
        if (dev[0] <= 0 && d->fn_mbus_res) d->fn_mbus_res(ph, dev);
        if (d->fn_pad_discp) d->fn_pad_discp(ph);
        if (d->fn_hid_discp) d->fn_hid_discp(ph);
        if (d->fn_hid_disch) d->fn_hid_disch(ph);
        if (d->fn_pad_discd) d->fn_pad_discd(ph);
        if (dev[0] > 0 && (uint32_t)dev[0] != 0xffffffffu) {
            if (d->fn_mbus_disc) d->fn_mbus_disc((int32_t)dev[0]);
            if (d->fn_hid_discd) d->fn_hid_discd((int32_t)dev[0]);
            if (d->fn_pad_discd && (int32_t)dev[0] != ph) d->fn_pad_discd((int32_t)dev[0]);
        }
        if (opened && d->fn_pad_close) d->fn_pad_close(ph);
        vp_sleep_us(100000ULL);
    }
}

static void vp_close_pad(VpDaemon *d)
{
    if (d->vhandle >= 0) {
        int64_t dev[4] = { 0, 0, 0, 0 };
        if (d->fn_pad_devid) d->fn_pad_devid(d->vhandle, dev);
        if (dev[0] <= 0 && d->fn_mbus_res) d->fn_mbus_res(d->vhandle, dev);
        if (d->fn_pad_conn) d->fn_pad_conn(d->vhandle, 0);
        if (d->fn_mbus_disc && dev[0] > 0 && (uint32_t)dev[0] != 0xffffffffu)
            d->fn_mbus_disc((int32_t)dev[0]);
        vp_sleep_us(25000ULL);
        if (d->fn_virt_del) d->fn_virt_del(d->vhandle);
        d->vhandle = -1;
    }
    d->has_sent_first = 0;
    d->state_expire_us = 0;
    d->seq_len = 0;
    d->seq_idx = 0;
    d->cur_btn = 0;
    d->cur_lx = d->cur_ly = d->cur_rx = d->cur_ry = 128;
    d->cur_l2 = d->cur_r2 = 0;
    vp_priv_leave(d);
}

static int vp_open_pad(VpDaemon *d, int merge_phys, int pulse_ps)
{
    int rc = vp_init_subsys(d);
    if (rc != 0) return rc;
    vp_priv_enter(d);
    int32_t uid = vp_find_user(d);
    if (merge_phys && uid > 0) {
        vp_close_pad(d);
        vp_disconnect_phys_ds4(d, uid);
    }
    if (d->vhandle < 0) {
        VpVirtParam vp;
        vp_zero(&vp, sizeof(vp));
        vp.size = sizeof(vp);
        vp.type = 1; // DualShock 4
        int vh = -1;
        int ar = d->fn_virt_add(&vp, &vh);
        if (ar < 0 || vh < 0) {
            vp_priv_leave(d);
            return ar < 0 ? ar : -3;
        }
        d->vhandle = vh;
    }
    d->bound_uid = uid;
    vp_zero(d->user_name, sizeof(d->user_name));
    if (uid > 0 && d->fn_user_name) d->fn_user_name(uid, d->user_name, sizeof(d->user_name) - 1);
    if (d->fn_pad_conn) d->fn_pad_conn(d->vhandle, 1);
    d->last_bind_rc = -1;
    if (uid > 0 && d->fn_mbus_bind) {
        d->last_bind_rc = d->fn_mbus_bind(d->vhandle, uid);
    }
    d->cur_btn = 0;
    d->cur_lx = d->cur_ly = d->cur_rx = d->cur_ry = 128;
    d->cur_l2 = d->cur_r2 = 0;
    d->has_sent_first = 0;

    if (pulse_ps) {
        d->seq[0].hold_ms = 130;
        d->seq[0].buttons = DS4_BTN_PS;
        d->seq[0].lx = d->seq[0].ly = d->seq[0].rx = d->seq[0].ry = 128;
        d->seq[0].l2 = d->seq[0].r2 = 0;
        d->seq_len = 1;
        d->seq_idx = 0;
        d->seq_step_end_us = vp_now_us() + 130000ULL;
        d->cur_btn = DS4_BTN_PS;
    }
    return 0;
}

static void vp_pump_pad(VpDaemon *d, uint64_t now)
{
    if (d->vhandle < 0 || !d->fn_virt_ins) return;

    if (d->seq_len > 0) {
        while (d->seq_idx < d->seq_len && now >= d->seq_step_end_us) {
            d->seq_idx++;
            if (d->seq_idx < d->seq_len) {
                const VpStep *st = &d->seq[d->seq_idx];
                d->cur_btn = st->buttons;
                d->cur_lx = st->lx; d->cur_ly = st->ly;
                d->cur_rx = st->rx; d->cur_ry = st->ry;
                d->cur_l2 = st->l2; d->cur_r2 = st->r2;
                d->seq_step_end_us = now + (uint64_t)st->hold_ms * 1000ULL;
            } else {
                d->seq_len = 0;
                d->seq_idx = 0;
                d->cur_btn = 0;
                d->cur_lx = d->cur_ly = d->cur_rx = d->cur_ry = 128;
                d->cur_l2 = d->cur_r2 = 0;
            }
        }
    } else if (d->state_expire_us && now >= d->state_expire_us) {
        d->state_expire_us = 0;
        d->cur_btn = 0;
        d->cur_lx = d->cur_ly = d->cur_rx = d->cur_ry = 128;
        d->cur_l2 = d->cur_r2 = 0;
    }

    int is_neutral = (d->cur_btn == 0 && d->cur_l2 == 0 && d->cur_r2 == 0 &&
                      d->cur_lx >= 124 && d->cur_lx <= 132 &&
                      d->cur_ly >= 124 && d->cur_ly <= 132 &&
                      d->cur_rx >= 124 && d->cur_rx <= 132 &&
                      d->cur_ry >= 124 && d->cur_ry <= 132);
    int changed = (!d->has_sent_first ||
                   d->cur_btn != d->last_sent_btn ||
                   d->cur_lx != d->last_sent_lx || d->cur_ly != d->last_sent_ly ||
                   d->cur_rx != d->last_sent_rx || d->cur_ry != d->last_sent_ry ||
                   d->cur_l2 != d->last_sent_l2 || d->cur_r2 != d->last_sent_r2);

    if (is_neutral && !changed && (now - d->last_send_us) < 16000ULL) return;

    VpPadData pkt;
    vp_fill_pad_packet(&pkt, d->cur_btn, d->cur_lx, d->cur_ly, d->cur_rx, d->cur_ry, d->cur_l2, d->cur_r2, now);
    d->fn_virt_ins(d->vhandle, &pkt);
    d->last_send_us = now;
    d->last_sent_btn = d->cur_btn;
    d->last_sent_lx = d->cur_lx; d->last_sent_ly = d->cur_ly;
    d->last_sent_rx = d->cur_rx; d->last_sent_ry = d->cur_ry;
    d->last_sent_l2 = d->cur_l2; d->last_sent_r2 = d->cur_r2;
    d->has_sent_first = 1;
}
#else
static uint64_t vp_now_us(void) { return 1000000ULL; }
static int vp_init_subsys(VpDaemon *d) { (void)d; return 0; }
static int vp_open_pad(VpDaemon *d, int merge, int pulse) { (void)d; (void)merge; (void)pulse; return 0; }
static void vp_close_pad(VpDaemon *d) { d->vhandle = -1; }
static void vp_pump_pad(VpDaemon *d, uint64_t now) { (void)d; (void)now; }
static void vp_priv_enter(VpDaemon *d) { (void)d; }
static void vp_priv_leave(VpDaemon *d) { (void)d; }
static void vp_notify(VpDaemon *d, const char *text) { (void)d; (void)text; }
#endif /* !VP_HOST_TEST */

static void vp_handle_cmd(VpDaemon *d, char *cmd, char *reply, int reply_cap, int *quit_out)
{
    // Strip trailing CR/LF/spaces
    size_t len = vp_slen(cmd);
    while (len > 0 && (cmd[len - 1] == '\n' || cmd[len - 1] == '\r' || cmd[len - 1] == ' ')) {
        cmd[--len] = 0;
    }
    VpSb sb;
    sb_init(&sb, reply, reply_cap);

    if (vp_streq(cmd, "PING")) {
        int hz = 60;
        uint64_t rcode = 0, rescode = 0;
        if (d->fn_vo_cur) {
            vp_priv_enter(d);
            VpVoMode cur;
            vp_zero(&cur, sizeof(cur));
            cur.size = sizeof(cur);
            if (d->fn_vo_cur(0x7000, &cur) == 0) {
                rcode = cur.refresh_rate;
                rescode = cur.resolution;
                hz = (rcode == 13u) ? 120 : (rcode == 12u) ? 100 : 60;
            }
            vp_priv_leave(d);
        }
        sb_s(&sb, "OK PONG active="); sb_i(&sb, d->vhandle >= 0 ? 1 : 0);
        sb_s(&sb, " handle="); sb_x(&sb, (uint64_t)(uint32_t)d->vhandle);
        sb_s(&sb, " uid="); sb_x(&sb, (uint64_t)(uint32_t)d->bound_uid);
        sb_s(&sb, " bind_rc="); sb_x(&sb, (uint64_t)(uint32_t)d->last_bind_rc);
        sb_s(&sb, " user="); sb_s(&sb, d->user_name[0] ? d->user_name : "none");
        sb_s(&sb, " hz="); sb_i(&sb, hz);
        sb_s(&sb, " ref_code="); sb_i(&sb, (int64_t)rcode);
        sb_s(&sb, " res_code="); sb_i(&sb, (int64_t)rescode);
        sb_s(&sb, " seq_rem="); sb_i(&sb, d->seq_len > d->seq_idx ? (d->seq_len - d->seq_idx) : 0);
        sb_c(&sb, '\n');
        return;
    }
    if (vp_streq(cmd, "OPEN") || vp_starts(cmd, "OPEN ")) {
        int merge = vp_starts(cmd, "OPEN merge");
        int pulse = vp_starts(cmd, "OPEN pulse");
        int rc = vp_open_pad(d, merge, pulse);
        if (rc == 0) {
            sb_s(&sb, "OK OPEN handle="); sb_x(&sb, (uint64_t)(uint32_t)d->vhandle);
            sb_s(&sb, " uid="); sb_x(&sb, (uint64_t)(uint32_t)d->bound_uid);
            sb_s(&sb, " bind_rc="); sb_x(&sb, (uint64_t)(uint32_t)d->last_bind_rc);
            sb_s(&sb, " user="); sb_s(&sb, d->user_name[0] ? d->user_name : "none");
            sb_c(&sb, '\n');
        } else {
            sb_s(&sb, "ERR OPEN rc="); sb_i(&sb, rc); sb_c(&sb, '\n');
        }
        return;
    }
    if (vp_streq(cmd, "CLOSE")) {
        vp_close_pad(d);
        sb_s(&sb, "OK CLOSE\n");
        return;
    }
    if (vp_starts(cmd, "STATE ")) {
        if (d->vhandle < 0 && vp_open_pad(d, 0, 0) != 0) {
            sb_s(&sb, "ERR STATE open_failed\n");
            return;
        }
        uint64_t btn = 0, lx = 128, ly = 128, rx = 128, ry = 128, l2 = 0, r2 = 0;
        const char *p = parse_u64(cmd + 6, &btn, 16);
        if (!p) { sb_s(&sb, "ERR STATE syntax\n"); return; }
        if (*p) {
            p = parse_u64(p, &lx, 10);
            if (p && *p) p = parse_u64(p, &ly, 10);
            if (p && *p) p = parse_u64(p, &rx, 10);
            if (p && *p) p = parse_u64(p, &ry, 10);
            if (p && *p) p = parse_u64(p, &l2, 10);
            if (p && *p) p = parse_u64(p, &r2, 10);
        } else {
            if (btn & DS4_BTN_L2) l2 = 255;
            if (btn & DS4_BTN_R2) r2 = 255;
        }
        uint64_t now = vp_now_us();
        d->seq_len = 0;
        d->seq_idx = 0;
        d->cur_btn = (uint32_t)btn;
        d->cur_lx = (uint8_t)lx; d->cur_ly = (uint8_t)ly;
        d->cur_rx = (uint8_t)rx; d->cur_ry = (uint8_t)ry;
        d->cur_l2 = (uint8_t)l2; d->cur_r2 = (uint8_t)r2;
        int is_n = (d->cur_btn == 0 && d->cur_l2 == 0 && d->cur_r2 == 0 &&
                    d->cur_lx >= 124 && d->cur_lx <= 132 && d->cur_ly >= 124 && d->cur_ly <= 132 &&
                    d->cur_rx >= 124 && d->cur_rx <= 132 && d->cur_ry >= 124 && d->cur_ry <= 132);
        d->state_expire_us = is_n ? 0 : (now + 5000000ULL);
        vp_pump_pad(d, now);
        sb_s(&sb, "OK STATE btn="); sb_x(&sb, btn); sb_c(&sb, '\n');
        return;
    }
    if (vp_starts(cmd, "SEQ ")) {
        if (d->vhandle < 0 && vp_open_pad(d, 0, 0) != 0) {
            sb_s(&sb, "ERR SEQ open_failed\n");
            return;
        }
        VpStep tmp[VP_MAX_SEQ];
        int n = vp_parse_seq(cmd + 4, tmp, VP_MAX_SEQ);
        if (n <= 0) {
            sb_s(&sb, "ERR SEQ syntax\n");
            return;
        }
        for (int i = 0; i < n; i++) d->seq[i] = tmp[i];
        d->state_expire_us = 0;
        uint64_t now = vp_now_us();
        d->seq_len = n;
        d->seq_idx = 0;
        d->cur_btn = d->seq[0].buttons;
        d->cur_lx = d->seq[0].lx; d->cur_ly = d->seq[0].ly;
        d->cur_rx = d->seq[0].rx; d->cur_ry = d->seq[0].ry;
        d->cur_l2 = d->seq[0].l2; d->cur_r2 = d->seq[0].r2;
        d->seq_step_end_us = now + (uint64_t)d->seq[0].hold_ms * 1000ULL;
        vp_pump_pad(d, now);
        uint32_t total_ms = 0;
        for (int i = 0; i < n; i++) total_ms += d->seq[i].hold_ms;
        sb_s(&sb, "OK SEQ steps="); sb_i(&sb, n); sb_s(&sb, " total_ms="); sb_i(&sb, total_ms); sb_c(&sb, '\n');
        return;
    }
    if (vp_streq(cmd, "AVSTAT")) {
        vp_init_subsys(d);
        if (!d->fn_vo_cur) {
            sb_s(&sb, "ERR AVSTAT no_vo\n");
            return;
        }
        vp_priv_enter(d);
        VpVoMode cur;
        vp_zero(&cur, sizeof(cur));
        cur.size = sizeof(cur);
        int r = d->fn_vo_cur(0x7000, &cur);
        vp_priv_leave(d);
        sb_s(&sb, "OK AVSTAT rc="); sb_x(&sb, (uint64_t)(uint32_t)r);
        sb_s(&sb, " refresh="); sb_i(&sb, (int64_t)cur.refresh_rate);
        sb_s(&sb, " res="); sb_i(&sb, (int64_t)cur.resolution);
        sb_s(&sb, " enc="); sb_i(&sb, cur.encoding);
        sb_s(&sb, " depth="); sb_i(&sb, cur.depth);
        sb_s(&sb, " range="); sb_i(&sb, cur.range);
        sb_c(&sb, '\n');
        return;
    }
    if (vp_starts(cmd, "NOTIFY ")) {
        vp_notify(d, cmd + 7);
        sb_s(&sb, "OK NOTIFY\n");
        return;
    }
    if (vp_streq(cmd, "QUIT")) {
        *quit_out = 1;
        sb_s(&sb, "OK QUIT\n");
        return;
    }
    sb_s(&sb, "ERR UNKNOWN_CMD\n");
}

#ifndef VP_HOST_TEST
static const char k_thr_name[] = "vcfg_vpad";

static void *vp_worker_thread(void *arg)
{
    VpDaemon *d = (VpDaemon *)arg;
    if (!d) return 0;
    d->vhandle = -1;
    d->bound_uid = -1;
    d->cur_lx = d->cur_ly = d->cur_rx = d->cur_ry = 128;
    d->boot_ack = 1;
    vp_log_line("WORKER ENTER", 0);

    int e = 0;
    int sock = (int)VP_SYS(97 /* socket */, 2 /* AF_INET */, 2 /* SOCK_DGRAM */, 0, 0, 0, 0, &e);
    if (sock < 0) {
        vp_log_line("WORKER ERR: socket() failed", 0);
        return 0;
    }
    int one = 1;
    VP_SYS(105 /* setsockopt */, sock, 0xffff /* SOL_SOCKET */, 0x0004 /* SO_REUSEADDR */, &one, 4, 0, &e);

    VpSockAddrIn addr;
    vp_zero(&addr, sizeof(addr));
    addr.sin_len = sizeof(addr);
    addr.sin_family = 2; /* AF_INET */
    addr.sin_port = vp_htons(VP_PORT);
    addr.sin_addr = 0;   /* INADDR_ANY */

    int bound = 0;
    for (int bt = 0; bt < 20; bt++) {
        if (VP_SYS(104 /* bind */, sock, &addr, sizeof(addr), 0, 0, 0, &e) >= 0) { bound = 1; break; }
        vp_sleep_us(25000ULL);
    }
    if (!bound) {
        char msg[128];
        VpSb sb; sb_init(&sb, msg, sizeof(msg));
        sb_s(&sb, "WORKER ERR: bind(6969) failed errno="); sb_i(&sb, e);
        vp_log_line(msg, 0);
        VP_SYS(6 /* close */, sock, 0, 0, 0, 0, 0, &e);
        return 0;
    }
    VP_SYS(92 /* fcntl */, sock, 4 /* F_SETFL */, 4 /* O_NONBLOCK */, 0, 0, 0, &e);
    vp_log_line("WORKER READY udp=6969", 0);

    FnPthreadCreate dummy_c = 0;
    FnPthreadDetach dummy_d = 0;
    vp_resolve_kernel_fns(&dummy_c, &dummy_d, &d->fn_notif, &d->fn_load_mod);
    vp_notify(d, "VCFG Remote Pilot Active (:6969)");

    int quit = 0;
    while (!quit) {
        uint64_t t0 = vp_now_us();

        // Drain all arrived UDP datagrams
        for (int k = 0; k < 16 && !quit; k++) {
            char rxbuf[1024];
            VpSockAddrIn peer;
            uint32_t peer_len = sizeof(peer);
            vp_zero(&peer, sizeof(peer));
            int64_t nr = VP_SYS(29 /* recvfrom */, sock, rxbuf, sizeof(rxbuf) - 1, 0, &peer, &peer_len, &e);
            if (nr <= 0) break;
            rxbuf[nr] = 0;
            char txbuf[512];
            vp_handle_cmd(d, rxbuf, txbuf, sizeof(txbuf), &quit);
            size_t txn = vp_slen(txbuf);
            if (txn > 0) {
                VP_SYS(133 /* sendto */, sock, txbuf, txn, 0, &peer, peer_len, &e);
            }
        }

        vp_pump_pad(d, vp_now_us());

        uint64_t dt = vp_now_us() - t0;
        if (dt < 4000ULL) vp_sleep_us(4000ULL - dt);
    }

    vp_close_pad(d);
    VP_SYS(6 /* close */, sock, 0, 0, 0, 0, 0, &e);
    VpJbBackup jb_save = d->jb_orig;
    int have_jb = d->jb_have_orig;
    VP_SYS(73 /* munmap */, d, 0x4000UL, 0, 0, 0, 0, &e);
    if (have_jb) {
        VP_SYS(500, 3 /* GOLDHEN_SDK_CMD_UNJAILBREAK */, &jb_save, 0, 0, 0, 0, &e);
    }
    vp_log_line("WORKER EXIT CLEAN", 0);
    return 0;
}

static void vp_send_prev_quit(void)
{
    int e = 0;
    int s = (int)VP_SYS(97 /* socket */, 2 /* AF_INET */, 2 /* SOCK_DGRAM */, 0, 0, 0, 0, &e);
    if (s < 0) return;
    VpSockAddrIn lo;
    vp_zero(&lo, sizeof(lo));
    lo.sin_len = sizeof(lo);
    lo.sin_family = 2;
    lo.sin_port = vp_htons(VP_PORT);
    lo.sin_addr = 0x0100007fU; /* 127.0.0.1 in network byte order on little-endian x86_64 */
    VP_SYS(133 /* sendto */, s, "QUIT\n", 5, 0, &lo, sizeof(lo), &e);
    VP_SYS(6 /* close */, s, 0, 0, 0, 0, 0, &e);
    vp_sleep_us(90000ULL);
}

__attribute__((used, section(".vpad_end"))) static const char k_vpad_end_mark[8] = "VPADEND";
__attribute__((used, force_align_arg_pointer, section(".text.start"))) void _start(void);

static int64_t vp_alloc_resident_code(const void *src, size_t copy_bytes, int *out_mode, int *out_err)
{
    int e = 0;
    // Path A: anonymous RWX mmap (GoldHEN kernel RWX patch)
    int64_t mem = VP_SYS(477 /* mmap */, 0, VP_RESIDENT_BYTES, 7 /* RWX */, 0x1002 /* MAP_ANON|MAP_PRIVATE */, -1, 0, &e);
    if (mem > 0) {
        vp_copy((void *)(uintptr_t)mem, src, copy_bytes);
        *out_mode = 1;
        *out_err = 0;
        return mem;
    }
    int rwx_err = e;

    // Path B: Orbis JIT shared memory (sys_jitshm_create=533 + sys_jitshm_alias=534)
    int64_t jfd = VP_SYS(533 /* sys_jitshm_create */, 0, VP_RESIDENT_BYTES, 7 /* RWX */, 0, 0, 0, &e);
    if (jfd >= 0) {
        int64_t afd = VP_SYS(534 /* sys_jitshm_alias */, jfd, 3 /* RW */, 0, 0, 0, 0, &e);
        if (afd >= 0) {
            int64_t rw = VP_SYS(477 /* mmap */, 0, VP_RESIDENT_BYTES, 3 /* RW */, 1 /* MAP_SHARED */, afd, 0, &e);
            int64_t rx = (rw > 0) ? VP_SYS(477 /* mmap */, 0, VP_RESIDENT_BYTES, 5 /* RX */, 1 /* MAP_SHARED */, jfd, 0, &e) : -1;
            if (rw > 0 && rx > 0) {
                vp_copy((void *)(uintptr_t)rw, src, copy_bytes);
                VP_SYS(73 /* munmap */, rw, VP_RESIDENT_BYTES, 0, 0, 0, 0, &e);
                VP_SYS(6 /* close */, afd, 0, 0, 0, 0, 0, &e);
                VP_SYS(6 /* close */, jfd, 0, 0, 0, 0, 0, &e);
                *out_mode = 2;
                *out_err = 0;
                return rx;
            }
            if (rw > 0) VP_SYS(73 /* munmap */, rw, VP_RESIDENT_BYTES, 0, 0, 0, 0, &e);
            if (rx > 0) VP_SYS(73 /* munmap */, rx, VP_RESIDENT_BYTES, 0, 0, 0, 0, &e);
            VP_SYS(6 /* close */, afd, 0, 0, 0, 0, 0, &e);
        }
        VP_SYS(6 /* close */, jfd, 0, 0, 0, 0, 0, &e);
    }
    *out_mode = 0;
    *out_err = rwx_err ? rwx_err : e;
    return -1;
}

static void vp_boot(void)
{
    int e = 0;
    vp_log_line("VPAD BOOT START", 1);
    vp_send_prev_quit();

    FnPthreadCreate fn_create = 0;
    FnPthreadDetach fn_detach = 0;
    vp_resolve_kernel_fns(&fn_create, &fn_detach, 0, 0);
    if (!fn_create) {
        vp_log_line("VPAD ERR: scePthreadCreate missing", 0);
        return;
    }

    uintptr_t img_base = (uintptr_t)&_start;
    uintptr_t img_end = (uintptr_t)&k_vpad_end_mark[0] + sizeof(k_vpad_end_mark);
    size_t copy_bytes = (size_t)(img_end - img_base);
    if (copy_bytes == 0 || copy_bytes > VP_RESIDENT_BYTES - 0x1000UL) {
        char msg[128];
        VpSb sb; sb_init(&sb, msg, sizeof(msg));
        sb_s(&sb, "VPAD ERR: unexpected image size="); sb_i(&sb, (int64_t)copy_bytes);
        vp_log_line(msg, 0);
        return;
    }

    int alloc_mode = 0, alloc_err = 0;
    int64_t code_mem = vp_alloc_resident_code((const void *)img_base, copy_bytes, &alloc_mode, &alloc_err);
    if (code_mem <= 0) {
        char msg[128];
        VpSb sb; sb_init(&sb, msg, sizeof(msg));
        sb_s(&sb, "VPAD ERR: resident code alloc failed errno="); sb_i(&sb, alloc_err);
        vp_log_line(msg, 0);
        return;
    }

    int64_t state_mem = VP_SYS(477 /* mmap */, 0, 0x4000UL, 3 /* RW */, 0x1002 /* MAP_ANON|MAP_PRIVATE */, -1, 0, &e);
    if (state_mem <= 0) {
        char msg[128];
        VpSb sb; sb_init(&sb, msg, sizeof(msg));
        sb_s(&sb, "VPAD ERR: state mmap RW failed errno="); sb_i(&sb, e);
        vp_log_line(msg, 0);
        VP_SYS(73 /* munmap */, code_mem, VP_RESIDENT_BYTES, 0, 0, 0, 0, &e);
        return;
    }

    vp_zero((void *)(uintptr_t)state_mem, sizeof(VpDaemon));
    uintptr_t worker_off = (uintptr_t)&vp_worker_thread - img_base;
    void *(*res_worker)(void *) = (void *(*)(void *))((uintptr_t)code_mem + worker_off);
    const char *res_name = (const char *)((uintptr_t)code_mem + ((uintptr_t)&k_thr_name[0] - img_base));

    void *thr = 0;
    int trc = fn_create(&thr, 0, res_worker, (void *)(uintptr_t)state_mem, res_name);
    if (trc != 0) {
        char msg[128];
        VpSb sb; sb_init(&sb, msg, sizeof(msg));
        sb_s(&sb, "VPAD ERR: scePthreadCreate rc="); sb_x(&sb, (uint64_t)(uint32_t)trc);
        vp_log_line(msg, 0);
        VP_SYS(73 /* munmap */, state_mem, 0x4000UL, 0, 0, 0, 0, &e);
        VP_SYS(73 /* munmap */, code_mem, VP_RESIDENT_BYTES, 0, 0, 0, 0, &e);
        return;
    }
    if (fn_detach && thr) fn_detach(thr);

    volatile VpDaemon *vd = (volatile VpDaemon *)(uintptr_t)state_mem;
    for (int w = 0; w < 250 && !vd->boot_ack; w++) {
        vp_sleep_us(1000ULL);
    }

    {
        char msg[200];
        VpSb sb; sb_init(&sb, msg, sizeof(msg));
        sb_s(&sb, "VPAD BOOT OK mode="); sb_i(&sb, alloc_mode);
        sb_s(&sb, " ack="); sb_i(&sb, vd->boot_ack);
        sb_s(&sb, " code="); sb_x(&sb, (uint64_t)code_mem);
        sb_s(&sb, " state="); sb_x(&sb, (uint64_t)state_mem);
        sb_s(&sb, " copied="); sb_i(&sb, (int64_t)copy_bytes);
        vp_log_line(msg, 0);
    }
}

__attribute__((used, force_align_arg_pointer, section(".text.start"))) void _start(void)
{
    vp_boot();
}

#endif /* !VP_HOST_TEST */
