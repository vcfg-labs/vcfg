// UE SCALE (feat120 CAP, experiment): Unreal Engine 4, the place where the game's code READS r.ScreenPercentage.
// The menu's "Render scale" uses it at 83 / 75 / 67 / 50 (rm_reader in render_mode.h). For tests: the command "ue [p]" of the flag
// file LOG_DIR/render_scale (render_scale.h), read once in plugin_load.
//   ue        look only: what was found goes into LOG_DIR/rscale-<TITLE>.txt, nothing is written
//   ue 67     from the first frame on that code reads 67 (25..100), whatever the game's settings put into the variable later
// "pct" of render_scale.h holds the variable itself; this one needs neither its object nor the io thread.
// The code that reads the variable gets at its two floats (game thread, render thread) through a pointer in a static
// variable. Either it asks for the variable by its name once and keeps the pointer:
//   lea rsi, [name]; call find; ...; mov [keep], rcx              the first time
//   mov rax, [keep]; ...; vmovss xmm0, [rax]                      every time; also [rax + 4], [rbx + rcx*4], [r14 + rcx*4]
// or, in newer versions, it takes the pointer out of the static object the start-up code makes (render_scale.h), keep =
// object + 16; the start-up code is known by the help text. The mov in front of the float load becomes "lea rax, [room]",
// as long as it was. room: two equal floats in eight dead bytes, the nops between one function and the next. Code that asks
// for the variable only to SET it (the quality settings do) loads no float through the pointer and is left alone. The
// engine's own rules behind the load (a view that is never scaled) still hold.
#pragma once
/* ue scale core (pure: tools/tests/test_ue_scale.py compiles it on the PC, behind the core of render_scale.h) */
#define US_MAX 8
#define US_LOAD 64        // bytes from the mov to the float load
typedef struct {
    uintptr_t keep[RS_UE_USES];   // per use of the name: the static variable, 0 = none
    uintptr_t at[US_MAX], load[US_MAX];   // the mov, and the float load through its register
    uint8_t by[US_MAX];                   // whose static variable it reads: keep[by]
    uintptr_t room;
    uint32_t n, dropped;
} UsRead;
static uint32_t us_reg(const uint8_t *p) { return (p[2] >> 3 & 7u) | (p[0] & 4u) << 1; }   // the register of "REX.W op modrm"
// Is p "vmovss xmm, [reg]", [reg + 4] or [reg + any * 4]?
static int us_load(const uint8_t *p, uint32_t reg)
{
    uint32_t high = 0;
    if (p[0] == 0xC5u && (p[1] & 0x7Fu) == 0x7Au && p[2] == 0x10u) p += 3;
    else if (p[0] == 0xC4u && (p[1] & 0x1Fu) == 1u && p[2] == 0x7Au && p[3] == 0x10u) { high = p[1] & 0x20u ? 0u : 8u; p += 4; }
    else return 0;
    const uint32_t mod = p[0] >> 6, rm = p[0] & 7u;
    if (mod > 1u) return 0;
    if (rm != 4u) return (rm | high) == reg && (mod ? p[1] == 0u || p[1] == 4u : rm != 5u);
    if (((p[1] & 7u) | high) != reg || (!mod && (p[1] & 7u) == 5u)) return 0;
    if (p[1] >> 6 == 2u) return !mod || p[2] == 0u;
    return p[1] == 0x24u && (!mod || p[2] == 0u || p[2] == 4u);   // rsp or r12 as the base, no index
}
static uintptr_t us_reader(const uint8_t *q)   // q: "mov reg, [keep]". The float load through reg, 0 = none
{
    const uint32_t reg = us_reg(q);
    for (int d = 7; d <= US_LOAD; d++) {
        if (us_load(q + d, reg)) return (uintptr_t)(q + d);
        if ((q[d] & 0xFBu) == 0x48u && (q[d + 1] == 0x8Bu || q[d + 1] == 0x8Du) && us_reg(q + d) == reg) return 0;   // reg is something else now
    }
    return 0;
}
static uintptr_t us_store(const uint8_t *p, int *d, uintptr_t wlo, uintptr_t whi)   // the next static variable that takes a 64-bit register, from p + *d on
{
    for (; *d <= 96; ++*d) {
        const uintptr_t t = p[*d + 1] == 0x89u ? rs_rip(p + *d) : 0u;
        if (t >= wlo && t < whi && !(t & 7u)) { ++*d; return t; }
    }
    return 0;
}
// The code at p names r.ScreenPercentage. Any code: the first static variable that takes a register behind it. The start-up
// code (it names the help text as well): the third field of the object, whose address it takes right there for the call,
// or whose first two fields it stores, in either order, where the call is inlined.
static uintptr_t us_keep(const uint8_t *p, uintptr_t wlo, uintptr_t whi, int (*readable)(uintptr_t va, size_t len))
{
    static const char help[] = "To render in lower resolution";
    uintptr_t object = 0;
    int start = 0, d = 7;
    for (int i = 2; i <= 97; i++) {   // -1, 1, -2, 2 ... -48, 48
        const uint8_t *q = p + (i & 1 ? i / 2 : -(i / 2));
        const uintptr_t t = q[1] == 0x8Du ? rs_rip(q) : 0u;
        if (t >= wlo && t < whi) { if (!object && !(t & 7u) && i < 50) object = t; }
        else if (t && readable(t, 2 * sizeof(help)) && rs_is16((const uint8_t *)t, help, sizeof(help) - 1u)) start = 1;
    }
    const uintptr_t one = us_store(p, &d, wlo, whi), two = us_store(p, &d, wlo, whi);
    if (!start) return one;
    if (!object && one && (one + 8u == two || two + 8u == one)) object = one < two ? one : two;
    return object ? object + 16u : 0u;
}
static uintptr_t us_room(const uint8_t *q, const uint8_t *hi)   // eight nops right in front of a function
{
    static const uint8_t want[12] = { 0x90, 0x90, 0x90, 0x90, 0x90, 0x90, 0x90, 0x90, 0x55, 0x48, 0x89, 0xE5 };   // ...; push rbp; mov rbp, rsp
    const uint8_t *f = (const uint8_t *)(((uintptr_t)q + 31u) & ~(uintptr_t)15u);
    for (uint32_t i = 0; i < 0x80000u && f + 4 <= hi; i++, f += 16) if (!memcmp(f - 8, want, 12)) return (uintptr_t)(f - 8);
    return 0;
}
// Every reader of the uses in u; [lo, hi) = the code, [wlo, whi) = the writable segment.
static void us_find(UsRead *r, const RsUe *u, const uint8_t *lo, const uint8_t *hi, uintptr_t wlo, uintptr_t whi, int (*readable)(uintptr_t va, size_t len))
{
    uint32_t any = 0;
    if (hi - lo < 512) return;
    lo += 128; hi -= 128;   // what a look around a hit may read
    for (uint32_t i = 0; i < u->uses && i < RS_UE_USES; i++) {
        const uint8_t *use = (const uint8_t *)u->use[i];
        if (use >= lo && use < hi) r->keep[i] = us_keep(use, wlo, whi, readable);
        any |= r->keep[i] != 0;
    }
    for (uint32_t rex = 0x48u; any && rex <= 0x4Cu; rex += 4u) {
        const uint8_t *a = lo;
        while (a < hi) {
            uint32_t m = 0;
            a = rs_step(a, hi, rex, 0x8Bu, &m);
            if (!m) break;
            for (int k = 0; k < 16; k++) {
                const uint8_t *q = a + k;
                const uintptr_t t = m >> k & 1u ? rs_rip(q) : 0u;
                uint32_t i = 0;
                if (t < wlo || t >= whi) continue;
                while (i < RS_UE_USES && r->keep[i] != t) i++;
                const uintptr_t load = i < RS_UE_USES ? us_reader(q) : 0u;
                if (!load) continue;
                if (r->n >= US_MAX) { r->dropped++; continue; }
                r->by[r->n] = (uint8_t)i; r->at[r->n] = (uintptr_t)q; r->load[r->n++] = load;
            }
            a += 16;
        }
    }
    if (r->n) r->room = us_room((const uint8_t *)r->load[0], hi);
}
static int us_put(uintptr_t at, const void *b, size_t n, int prot)
{
    if (!(prot & 2) && sceKernelMprotect((void *)at, n, VM_PROT_ALL) != 0) return 0;
    memcpy((void *)at, b, n);
    if (!(prot & 2)) sceKernelMprotect((void *)at, n, prot);   // code does not stay writable
    return !memcmp((const void *)at, b, n);
}
// 67 and 83 mean two thirds and five sixths, a hair below: a size rounded up must not become 1281 or 1601.
static float us_float(uint32_t pct) { return pct == 67u ? 66.666664f : pct == 83u ? 83.33333f : (float)pct; }
// All readers or none: their number, 0 = every one is as it was. The constant is there before the first one.
static uint32_t us_write(const UsRead *r, uint32_t pct, int prot)
{
    const float p = us_float(pct), two[2] = { p, p };
    uint8_t was[US_MAX][7], b[7];
    if (!r->n || !r->room || r->dropped || !us_put(r->room, two, 8, prot)) return 0;
    for (uint32_t i = 0; i < r->n; i++) {
        const int32_t d = (int32_t)((intptr_t)r->room - (intptr_t)(r->at[i] + 7u));
        memcpy(was[i], (const void *)r->at[i], 7);
        memcpy(b, was[i], 3);
        b[1] = 0x8Du;   // mov reg, [rip + d32] -> lea reg, [rip + d32]
        memcpy(b + 3, &d, 4);
        if (us_put(r->at[i], b, 7, prot)) continue;
        while (i-- > 0) us_put(r->at[i], was[i], 7, prot);
        return 0;
    }
    return r->n;
}
// THE RUNNING GAME. The code asks for the value in every frame, so another one acts at once. A start whose code reads the room
// gets it there. In any other start the code stays as it is: the static variables that keep the pointer get the address of two
// floats of ours. Both are one aligned store of eight bytes, so the game reads the old value or the new one, never a half.
// The game's own two floats, which its settings go on writing to; 0 = the code has not asked for them yet, or they are something else.
static const volatile float *us_game(const UsRead *r, const volatile float *ours, int (*readable)(uintptr_t va, size_t len))
{
    uintptr_t val = 0;
    for (uint32_t i = 0; i < r->n; i++) {
        const uintptr_t t = __atomic_load_n((const uintptr_t *)r->keep[r->by[i]], __ATOMIC_ACQUIRE);
        if (!t || (t & 3u) || t == (uintptr_t)ours || (val && t != val)) return 0;
        val = t;
    }
    if (!val || !readable(val, 8)) return 0;
    const volatile float *v = (const volatile float *)val;
    return v[0] >= 25.0f && v[0] <= 200.0f && v[1] >= 25.0f && v[1] <= 200.0f ? v : 0;
}
static void us_point(const UsRead *r, const volatile float *val)
{
    for (uint32_t i = 0; i < r->n; i++) __atomic_store_n((uintptr_t *)r->keep[r->by[i]], (uintptr_t)val, __ATOMIC_RELEASE);
}
static int us_two(uintptr_t at, float a, float b, int prot)   // at: on the 8 byte grid
{
    const float two[2] = { a, b };
    uint64_t v;
    memcpy(&v, two, 8);
    if (__atomic_load_n((const uint64_t *)at, __ATOMIC_RELAXED) == v) return 1;
    if (!(prot & 2) && sceKernelMprotect((void *)at, 8, VM_PROT_ALL) != 0) return 0;
    __atomic_store_n((uint64_t *)at, v, __ATOMIC_RELEASE);
    if (!(prot & 2)) sceKernelMprotect((void *)at, 8, prot);
    return 1;
}
/* end ue scale core */

static const uint8_t *g_us_base;
static UsRead g_us;
static int g_us_prot;                        // the rights of the code
static int g_us_by;                          // how this start changes the value: 0 not yet, 1 the room, 2 the pointers
static _Alignas(16) volatile float g_us_own[8];     // 2: what the code reads
static const volatile float *g_us_game;      // the game's own two floats, 0 = not seen
static void us_bytes(uintptr_t at, uintptr_t end)   // up to 32 bytes of code as text: a reader of another shape can be read from a log
{
    static char t[72];
    int n = 0;
    for (uint32_t i = 0; i < 32u && at + i < end; i++) n += snprintf(t + n, sizeof(t) - (size_t)n, "%02x", ((const uint8_t *)at)[i]);
    rs_log("    0x%08llx %s\n", (unsigned long long)(at - (uintptr_t)g_us_base + 0x400000u), t);
}
// The readers of this image; the name and its uses are known (rs_ue_boot), the log file is open.
static void us_scan(const OrbisKernelModuleInfo *mi)
{
    const uint64_t t0 = sceKernelGetProcessTime();
    const uint8_t *text = (const uint8_t *)mi->segmentInfo[0].address, *hi = text + rs_readable((uintptr_t)text, mi->segmentInfo[0].size, vcfg_va_readable);
    uintptr_t wlo = 0, whi = 0;
    g_us_base = text;
    g_us_prot = mi->segmentInfo[0].prot;
    for (uint32_t s = 1; s < mi->segmentCount && s < 4u; s++)
        if (mi->segmentInfo[s].prot & 2) { wlo = (uintptr_t)mi->segmentInfo[s].address; whi = wlo + mi->segmentInfo[s].size; }
    memset(&g_us, 0, sizeof(g_us));
    us_find(&g_us, &g_rs_ue, text, hi, wlo, whi, vcfg_va_readable);
    for (uint32_t i = 0; i < g_rs_ue.uses && i < RS_UE_USES; i++) {
        rs_log("use %u, kept at 0x%08llx\n", i, (unsigned long long)(g_us.keep[i] ? g_us.keep[i] - (uintptr_t)text + 0x400000u : 0u));
        for (uint32_t k = 0; k < 6u; k++) us_bytes(g_rs_ue.use[i] + 32u * k, (uintptr_t)hi);
    }
    for (uint32_t i = 0; i < g_us.n; i++) {
        rs_log("reader %u, the float load at +%u\n", i, (unsigned)(g_us.load[i] - g_us.at[i]));
        us_bytes(g_us.at[i], (uintptr_t)hi); us_bytes(g_us.load[i], (uintptr_t)hi);
    }
    rs_log("room 0x%08llx, %u readers, %u dropped, %u us\n", (unsigned long long)(g_us.room ? g_us.room - (uintptr_t)text + 0x400000u : 0u), g_us.n, g_us.dropped,
           (unsigned)(sceKernelGetProcessTime() - t0));
}
// plugin_load, right after rs_boot: the command "ue".
static void us_boot(void)
{
    static OrbisKernelModuleInfo mi;
    if (g_rs_cmd.mode != 5 || !g_rs_ue_done || !rs_image(&mi)) return;
    us_scan(&mi);
    if (g_rs_fd >= 0) { sceKernelClose(g_rs_fd); g_rs_fd = -1; }
    const uint32_t done = g_rs_cmd.pct ? us_write(&g_us, g_rs_cmd.pct, mi.segmentInfo[0].prot) : 0u;
    STAGE("UE SCALE: %u uses of r.ScreenPercentage, %u readers (%u dropped), %u now read %u", g_rs_ue.uses, g_us.n, g_us.dropped, done, g_rs_cmd.pct);
}
