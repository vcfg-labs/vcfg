// UNCAP (feat120 CAP, experiment): take away the frame limit a game puts on itself. The game's clock is never touched: it
// goes on measuring true time. Off by default.
// Switch: LOG_DIR/uncap, one line, read in plugin_load and then once a second. No file: nothing is read, scanned or written,
// unless the menu row "Unlock FPS" uses the two variables below (uncap_auto.h).
//   ue4         Unreal Engine 4: hold rhi.SyncInterval at 1 where the game wants more (2 = every second refresh = 30 fps),
//               and t.MaxFPS at 60 where the game wants less
//   ue4 <fps>   the same, with the engine's own limiter (t.MaxFPS) at 30..120: "ue4 45" is an even 45 for x2 = 90
//   vblank      DEV BUILDS, together with the flag LOG_DIR/waitmap (it sits in the hooks of that census): a game that waits
//               for N refreshes itself between two flips waits for one
//   neo <k>     (also "neo <k>,<k>") neomap.h: place number k of the game that asks "is this a Pro?" is told yes ("v<k>": a
//               reader of its answer). For the whole start: only this word is read once
//   ps5         neomap.h: the whole game is told yes when it asks "is this a PS5?". For the whole start as well
//   sleep       the same builds and the same second flag: a game that sleeps for the rest of its 33.3 ms does not
// Without the file again (or with another word) the game gets its own values back within a second.
// A name that is not in the image, an object of another shape, another help text, a value outside the plausible range:
// nothing is held. Nothing in the game's code is changed.
#pragma once
/* uncap core (pure: tools/tests/test_uncap.py compiles it on the PC, behind the core of render_scale.h) */
// Both variables are { vtable, variable *, value * } like r.ScreenPercentage (rs_ue_value in render_scale.h), the value one
// copy for the game thread and one for the other threads. rhi.SyncInterval is read by the thread that presents, t.MaxFPS
// by the game thread; each reads its copy once a frame, so both copies are held.
enum { UC_SYNC, UC_FPS, UC_VARS };
static const char *const k_uc_name[UC_VARS] = { "rhi.SyncInterval", "t.MaxFPS" };
static const char *const k_uc_help[UC_VARS] = { "Determines the frequency of VSyncs", "Caps FPS to the given value" };
typedef struct { int on, vbl, slp; uint32_t fps, nneo; uint16_t neo[8]; int ps5; uint32_t ps5at; } UcCmd;   // ue4, vblank, sleep; fps 0 = no number in the flag; neo; ps5, 0 = no address
typedef struct {
    RsUe u;
    volatile uint32_t *val;        // the two copies, 0 = not found (yet)
    uint32_t own[2], put[2];       // the game's own bits; what was written last
} UcVar;
static float uc_f(uint32_t bits) { float f; memcpy(&f, &bits, 4); return f; }
static uint32_t uc_bits(float f) { uint32_t b; memcpy(&b, &f, 4); return b; }

static void uc_names(UcVar *v, const uint8_t *lo, const uint8_t *hi)   // read-only data, more than 256 bytes
{
    const uint8_t *a = lo + 1, *end = hi - 64;
    while (a < end) {
        uint32_t m = 0;
        a = rs_step(a, end, 0x00u, 0x2Eu, &m);   // the high byte of the letter before the '.', and the '.'
        if (!m) break;
        for (int k = 0; k < 16; k++) {
            if (!(m >> k & 1u)) continue;
            for (int i = 0; i < UC_VARS; i++) {
                const uint8_t *p = a + k + 1 - 2 * (strchr(k_uc_name[i], '.') - k_uc_name[i]);
                if (p >= lo && v[i].u.names < RS_UE_NAMES && rs_is16(p, k_uc_name[i], strlen(k_uc_name[i]) + 1u)) v[i].u.name[v[i].u.names++] = (uintptr_t)p;
            }
        }
        a += 16;
    }
}
static int uc_plausible(int i, uint32_t bits)
{
    if (i == UC_SYNC) return bits <= 8u;
    return uc_f(bits) >= -1.0f && uc_f(bits) <= 1000.0f;   // a NaN fails both
}
static volatile uint32_t *uc_find(const UcVar *v, int i, int (*readable)(uintptr_t va, size_t len))
{
    const size_t hl = strlen(k_uc_help[i]);
    for (uint32_t k = 0; k < v->u.n; k++)
        for (uintptr_t f = 0; f <= 16u; f += 8u) {
            uintptr_t o = v->u.at[k] - f, var, val, t;
            if (!readable(o, 24)) continue;
            memcpy(&var, (const void *)(o + 8u), 8);
            memcpy(&val, (const void *)(o + 16u), 8);
            if ((var & 7u) || (val & 3u) || val <= var || val - var >= 0x200u || !readable(var, val - var + 8u)) continue;
            if (!uc_plausible(i, ((volatile uint32_t *)val)[0]) || !uc_plausible(i, ((volatile uint32_t *)val)[1])) continue;
            for (uintptr_t a = var + 8u; a + 8u <= val; a += 8u) {
                memcpy(&t, (const void *)a, 8);
                if (!(t & 1u) && readable(t, 2 * hl) && rs_is16((const uint8_t *)t, k_uc_help[i], hl)) return (volatile uint32_t *)val;
            }
        }
    return 0;
}
static uint32_t uc_want(int i, uint32_t own, const UcCmd *c)
{
    if (!c->on) return own;
    if (i == UC_SYNC) return own > 1u ? 1u : own;
    if (c->fps) return uc_bits((float)c->fps);
    return uc_f(own) > 0.0f && uc_f(own) < 60.0f ? uc_bits(60.0f) : own;
}
// Hold both copies. A value that is not the one written last is the game's: it has changed its mind. 1 = something new.
static int uc_hold(UcVar *v, int i, const UcCmd *c)
{
    int news = 0;
    for (int k = 0; k < 2; k++) {
        uint32_t is = __atomic_load_n(&v->val[k], __ATOMIC_RELAXED);
        if (is != v->put[k]) { v->own[k] = is; v->put[k] = is; news = 1; }
        uint32_t want = uc_want(i, v->own[k], c);
        if (want != is) { __atomic_store_n(&v->val[k], want, __ATOMIC_RELAXED); v->put[k] = want; news = 1; }
    }
    return news;
}
static void uc_parse(const char *s, UcCmd *c)
{
    uint32_t n;
    c->fps = 0;
    c->vbl = !strncmp(s, "vblank", 6) && ((uint8_t)s[6] <= ' ');
    c->slp = !strncmp(s, "sleep", 5) && ((uint8_t)s[5] <= ' ');
    c->on = !strncmp(s, "ue4", 3) && ((uint8_t)s[3] <= ' ');
    if (c->on && rs_num(s + 3, &n)) { c->fps = n; c->on = n >= 30u && n <= 120u; }
    c->ps5 = !strncmp(s, "ps5", 3) && ((uint8_t)s[3] <= ' ');
    c->ps5at = 0;
    if (c->ps5)                                                         // "ps5 <hex>": the import slot by its address, for a test
        for (const char *q = s + 3 + (s[3] == ' '); (*q >= '0' && *q <= '9') || (*q >= 'a' && *q <= 'f'); q++) c->ps5at = c->ps5at << 4 | (uint32_t)(*q <= '9' ? *q - '0' : *q - 'a' + 10);
    c->nneo = 0;
    if (!strncmp(s, "neo ", 4))
        for (const char *q = s + 4; c->nneo < 8u; q++) {
            const uint32_t v = *q == 'v';
            if (!(q = rs_num(q + v, &n)) || n >= 1000u) break;
            c->neo[c->nneo++] = (uint16_t)(n | v << 15);
            if (*q != ',') break;
        }
}
/* end uncap core */

#if VCFG_DEV_REMOTE
#include "uncap_wait.h"
#endif
static UcVar g_uc[UC_VARS];
static UcCmd g_uc_cmd;
static int g_uc_state;   // 0 no flag at the start, 1 looking for the variables, 2 done looking
static int g_uc_auto;    // uncap_auto.h gives the word, not the flag file
static uint64_t g_uc_until;   // looking until then
static void uc_flag(UcCmd *c)
{
    static char t[32];   // plugin_load first, then the io thread only
    memset(c, 0, sizeof(*c));
    int fd = sceKernelOpen(LOG_DIR "/uncap", 0, 0);
    if (fd < 0) return;
    long n = (long)sceKernelRead(fd, t, sizeof(t) - 1u);
    sceKernelClose(fd);
    t[n > 0 ? n : 0] = 0;
    uc_parse(t, c);
}
static int uc_scan(const OrbisKernelModuleInfo *mi)   // the names, the code that uses them, the writable addresses near it. 1 = there is something to look for
{
    const uint8_t *text = (const uint8_t *)mi->segmentInfo[0].address;
    size_t tlen = 0;
    uintptr_t wlo = 0, whi = 0;
    memset(g_uc, 0, sizeof(g_uc));
    g_uc_state = 0; g_uc_until = 0;
    for (uint32_t s = 0; s < mi->segmentCount && s < 4u; s++) {
        const uint8_t *lo = (const uint8_t *)mi->segmentInfo[s].address;
        size_t len = rs_readable((uintptr_t)lo, mi->segmentInfo[s].size, vcfg_va_readable);
        if (s == 0) tlen = len;
        if (len <= 256u) continue;
        if (mi->segmentInfo[s].prot & 2) { wlo = (uintptr_t)lo; whi = wlo + len; }
        else uc_names(g_uc, lo, lo + len);
    }
    for (int i = 0; i < UC_VARS; i++) {
        if (g_uc[i].u.names && whi) rs_ue_uses(&g_uc[i].u, text, text + tlen, wlo, whi);
        if (g_uc[i].u.names || !g_uc_auto) STAGE("UNCAP: %s: %u names, %u uses, %u addresses near them", k_uc_name[i], g_uc[i].u.names, g_uc[i].u.uses, g_uc[i].u.n);
        if (g_uc[i].u.n) g_uc_state = 1;
    }
    return g_uc_state;
}
// plugin_load, after the hooks
static void uc_boot(void)
{
    static OrbisKernelModule list[256];
    static OrbisKernelModuleInfo mi;
    uc_flag(&g_uc_cmd);
#if VCFG_DEV_REMOTE
    g_uc_main = scePthreadGetthreadid();
    g_uc_vbl_on = g_uc_cmd.vbl;
    g_uc_slp_on = g_uc_cmd.slp;
    if (g_uc_vbl_on || g_uc_slp_on) { g_uc_state = 2; STAGE("UNCAP: %s, works with " LOG_DIR "/waitmap only", g_uc_vbl_on ? "vblank" : "sleep"); return; }
#endif
    if (!g_uc_cmd.on) return;
    size_t nm = 0;
    int found = 0;
    uint64_t t0 = sceKernelGetProcessTime();
    if (sceKernelGetModuleList(list, 256, &nm) != 0) nm = 0;
    for (size_t i = 0; i < nm && i < 256 && !found; i++) {
        memset(&mi, 0, sizeof(mi));
        mi.size = sizeof(mi);
        found = sceKernelGetModuleInfo(list[i], &mi) == 0 && !strcmp(mi.name, "eboot.bin");
    }
    if (!found) { STAGE("UNCAP: no eboot.bin among %u modules, nothing done", (unsigned)nm); return; }
    uc_scan(&mi);
    STAGE("UNCAP: searched in %u us%s", (unsigned)(sceKernelGetProcessTime() - t0), g_uc_state ? "" : ": not an Unreal 4 image, nothing will be held");
}
static void uc_say(int i, const UcVar *v)
{
    static uint32_t lines;
    if (++lines > 60u) return;   // a game that sets its value all the time
    if (i == UC_SYNC) lg("UNCAP: %s: the game wants %u / %u, held at %u / %u\n", k_uc_name[i], v->own[0], v->own[1], v->put[0], v->put[1]);
    else lg("UNCAP: %s: the game wants %.1f / %.1f, held at %.1f / %.1f\n", k_uc_name[i], (double)uc_f(v->own[0]), (double)uc_f(v->own[1]),
            (double)uc_f(v->put[0]), (double)uc_f(v->put[1]));
}
// io thread, every pass: the held values; once a second the flag again and the variables the game has not made yet
static void uc_io_tick(uint64_t now)
{
    static uint64_t next;
    if (!g_uc_state) return;
    if (now >= next) {
        next = now + 1000000ull;
        if (!g_uc_auto) uc_flag(&g_uc_cmd);
        if (!g_uc_until) g_uc_until = now + 120000000ull;
        for (int i = 0; g_uc_state == 1 && i < UC_VARS; i++) {
            UcVar *v = &g_uc[i];
            if (v->val || !v->u.n || !(v->val = uc_find(v, i, vcfg_va_readable))) continue;
            for (int k = 0; k < 2; k++) v->own[k] = v->put[k] = v->val[k];
            uc_say(i, v);   // the game's own values, before anything is written
        }
        int left = 0;
        for (int i = 0; i < UC_VARS; i++) left += g_uc[i].u.n && !g_uc[i].val;
        if (g_uc_state == 1 && (!left || now > g_uc_until)) {
            g_uc_state = 2;
            for (int i = 0; i < UC_VARS; i++) if (!g_uc[i].val) lg("UNCAP: %s not found, nothing held for it\n", k_uc_name[i]);
        }
    }
#if VCFG_DEV_REMOTE
    __atomic_store_n(&g_uc_vbl_on, g_uc_cmd.vbl, __ATOMIC_RELAXED);
    __atomic_store_n(&g_uc_slp_on, g_uc_cmd.slp, __ATOMIC_RELAXED);
    uc_wait_say(now);
#endif
    for (int i = 0; i < UC_VARS; i++) if (g_uc[i].val && uc_hold(&g_uc[i], i, &g_uc_cmd)) uc_say(i, &g_uc[i]);
}
