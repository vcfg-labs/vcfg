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
    uint32_t done = 0;
    for (uint32_t j = 0; any && j < RS_UE_USES; j++) {
        const uintptr_t near = r->keep[j] - (1u << (RS_NEAR - 1u));
        if (!r->keep[j] || (done >> j & 1u)) continue;
        for (const uint8_t *d32 = lo + 3; (d32 = rs_ref(d32, hi, near, RS_NEAR)) != 0; d32++) {
            const uint8_t *q = d32 - 3;
            const uintptr_t t = q[1] == 0x8Bu ? rs_rip(q) : 0u;
            uint32_t i = 0;
            if (t < wlo || t >= whi) continue;
            while (i < RS_UE_USES && (r->keep[i] != t || (done >> i & 1u))) i++;
            const uintptr_t load = i < RS_UE_USES ? us_reader(q) : 0u;
            if (!load) continue;
            if (r->n >= US_MAX) { r->dropped++; continue; }
            r->by[r->n] = (uint8_t)i; r->at[r->n] = (uintptr_t)q; r->load[r->n++] = load;
        }
        for (uint32_t i = 0; i < RS_UE_USES; i++) if (r->keep[i] && r->keep[i] - near < (1u << RS_NEAR)) done |= 1u << i;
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
// ANOTHER ENGINE keeps the rate of its render size as one float in a settings object and asks for it for every view:
//   mov obj, [ptr]; ...; vmovss x, [obj + field]; ...; vmulss x, x, [view + a]
//   vmaxss x, x, [lowest]; vminss x, x, [highest]; vucomiss last, x; ...; vmovss [view + b], x      (a change makes the targets anew)
// All of this shape has to be there, with limits that make sense for a rate, and every place that has it has to name the same
// pointer and field: then the float is written while the game runs, and neither its code nor a size in it is touched.
typedef struct { uintptr_t ptr, at; uint32_t field, n, other; float lo, hi; } RrRate;   // at: the first place
static uint32_t rr_mem(const uint8_t *m)   // bytes of a ModR/M with a memory operand and what belongs to it, 0 = a register
{
    const uint32_t mod = m[0] >> 6, rm = m[0] & 7u;
    if (mod == 3u) return 0;
    return 1u + (rm == 4u) + (mod == 1u ? 1u : mod == 2u || rm == 5u ? 4u : 0u);
}
static const uint8_t *rr_vex(const uint8_t *p, uint32_t vv, uint32_t op, uint32_t reg)   // "op reg, ..": its ModR/M, 0 = another instruction. vv: W, vvvv, L, pp
{
    const uint8_t *m = p[0] == 0xC5u && p[1] == (0x80u | vv) ? p + 2 : p[0] == 0xC4u && (p[1] & 0x9Fu) == 0x81u && p[2] == vv ? p + 3 : 0;
    return m && m[0] == op && (m[1] >> 3 & 7u) == reg ? m + 1 : 0;
}
static uint32_t rr_const(const uint8_t *p, int (*readable)(uintptr_t va, size_t len))   // the float that "op x, x, [rip + d32]" at p names
{
    const uintptr_t t = (uintptr_t)p + 8u + (uintptr_t)(intptr_t)(int32_t)rs_u32(p + 4);
    return readable(t, 4) ? rs_u32((const uint8_t *)t) : 0u;
}
// p: a vmaxss with a constant. At least 256 bytes on both sides can be read.
static void rr_site(RrRate *r, const uint8_t *p, uintptr_t wlo, uintptr_t whi, int (*readable)(uintptr_t va, size_t len))
{
    const uint32_t x = p[3] >> 3 & 7u, same = (15u - x) << 3 | 2u;   // x, x, ..: vvvv is x
    if (p[0] != 0xC5u || p[1] != (0x80u | same) || p[8] != 0xC5u || p[9] != p[1] || p[10] != 0x5Du || p[11] != p[3]) return;
    float lo, hi;
    uint32_t v = rr_const(p, readable);
    memcpy(&lo, &v, 4);
    v = rr_const(p + 8, readable);
    memcpy(&hi, &v, 4);
    if (!(lo >= 0.05f && lo < 1.0f && hi >= 1.0f && hi <= 8.0f)) return;
    if (p[16] != 0xC5u || p[17] != 0xF8u || p[18] != 0x2Eu || p[19] < 0xC0u || ((p[19] & 7u) != x && (p[19] >> 3 & 7u) != x)) return;
    const uint8_t *m = 0, *mul = 0, *load = 0;
    for (int d = 20; d < 44 && !m; d++) if ((m = rr_vex(p + d, 0x7Au, 0x11u, x)) != 0 && !rr_mem(m)) m = 0;
    if (!m) return;
    for (int d = 5; d <= 11 && !mul; d++) if ((m = rr_vex(p - d, same, 0x59u, x)) != 0 && rr_mem(m) && m + rr_mem(m) == p) mul = p - d;
    if (!mul) return;
    for (int d = 8; d <= 40 && !load; d++) if ((m = rr_vex(mul - d, 0x7Au, 0x10u, x)) != 0 && m[0] >> 6 == 2u && (m[0] & 7u) != 4u) load = mul - d;
    if (!load) return;
    const uint32_t obj = (m[0] & 7u) | (load[0] == 0xC4u && !(load[1] & 0x20u) ? 8u : 0u), field = rs_u32(m + 1);
    for (int d = 7; d <= 160; d++) {
        const uint8_t *q = load - d;
        const uintptr_t t = q[1] == 0x8Bu ? rs_rip(q) : 0u;
        if (t < wlo || t >= whi || (t & 7u) || us_reg(q) != obj) continue;
        if ((field & 3u) || field >= 0x10000u || (r->n && (r->ptr != t || r->field != field))) { r->other++; return; }
        if (!r->n) r->at = (uintptr_t)load;
        r->ptr = t; r->field = field; r->lo = lo; r->hi = hi; r->n++;
        return;
    }
    r->other++;
}
static volatile float *rr_value(const RrRate *r, int (*readable)(uintptr_t va, size_t len))   // 0 = the object is not made yet, or this is no rate
{
    const uintptr_t o = readable(r->ptr, 8) ? __atomic_load_n((const uintptr_t *)r->ptr, __ATOMIC_ACQUIRE) : 0u;
    if (!o || (o & 7u) || !readable(o + r->field, 4)) return 0;
    volatile float *v = (volatile float *)(o + r->field);
    return *v >= 0.25f && *v <= 2.0f && *v >= r->lo && *v <= r->hi ? v : 0;
}
static float rr_share(int mode) { return mode == 1 ? 0.8334f : mode == 2 ? 0.75f : mode == 3 ? 0.6667f : mode == 4 ? 0.5f : 1.0f; }   // of the game's own rate; a hair above: this engine rounds down
// A THIRD ENGINE has a list of ratios, in every pass that works at the size of the scene and where the targets are made:
//   mov e, [obj + field]; ...; dec e; ...; cmp e, count; jae one; ...; lea a, [over]; ...; lea b, [under]; ...    size * over[e] / under[e]
// The start-up has the number from a copy instead, mov e, [copy], and one place writes that, where the settings are applied:
//   mov e, [obj + field]; mov [copy], e
// There the number asked for goes into the object, mov dword [obj + field], number, and the start-up gets it as a constant. The targets
// are made once, so this is for the next start. Everything of it has to be there, and once: every place with this list names the same
// field or is the one start-up, the copy has no other user, nothing jumps between the two instructions or needs e after them, and the
// list has 5/6, 3/4, 2/3 and 1/2.
typedef struct { uintptr_t over, under, copy, boot, put, last; uint32_t field, n, boots, puts, uses, other, len; uint8_t num[5]; } RqRatio;
static int rq_lea(const uint8_t *p) { return (p[0] & 0xFBu) == 0x48u && p[1] == 0x8Du && (p[2] & 0xC7u) == 0x05u; }
static int rq_list(const int32_t *over, const int32_t *under, uint32_t count, uint8_t *num)   // num[mode] = its number in the list
{
    static const uint8_t want[5][2] = { { 0, 0 }, { 5, 6 }, { 3, 4 }, { 2, 3 }, { 1, 2 } };
    for (int m = 1; m <= 4; m++) {
        uint32_t i = 0;
        while (i < count && !(over[i] == want[m][0] && under[i] == want[m][1])) i++;
        if (i == count) return 0;
        num[m] = (uint8_t)(i + 1u);
    }
    return 1;
}
// mov e, [any + d32] at p: its length, 0 = something else. e below 8.
static uint32_t rq_load(const uint8_t *p, uint32_t e, uint32_t *field)
{
    const uint32_t rex = p[0] == 0x41u, sib = (p[rex + 1u] & 7u) == 4u;
    if (p[rex] != 0x8Bu || p[rex + 1u] >> 6 != 2u || (p[rex + 1u] >> 3 & 7u) != e || (sib && p[rex + 2u] != 0x24u)) return 0;
    *field = rs_u32(p + rex + 2u + sib);
    return rex + sib + 6u;
}
// p: a lea with [rip + d32]. At least 256 bytes on both sides can be read.
static void rq_site(RqRatio *r, const uint8_t *p, uintptr_t wlo, uintptr_t whi, int (*readable)(uintptr_t va, size_t len))
{
    const uint8_t *q = p + 7, *c = 0, *dec = 0;
    if (!rq_lea(p)) return;
    while (q <= p + 16 && !rq_lea(q)) q++;
    if (q > p + 16) return;
    uintptr_t over = rs_rip(p), under = rs_rip(q);
    const uintptr_t far = over < under ? under - over : over - under;
    if (far < 16u || far > 256u || (over & 3u) || (far & 3u)) return;
    for (int d = 5; d <= 16 && !c; d++) if (p[-d] == 0x83u && p[1 - d] >> 3 == 0x1Fu && (p[3 - d] | 4) == 0x77) c = p - d;   // cmp e, count; jae / ja
    if (!c || c[2] > 64u) return;
    const uint32_t e = c[1] & 7u, count = c[2];   // ja: one more, not needed
    if (!readable(over, 4u * count) || !readable(under, 4u * count)) return;
    if (!rq_list((const int32_t *)over, (const int32_t *)under, count, r->num)) {
        if (!rq_list((const int32_t *)under, (const int32_t *)over, count, r->num)) return;
        const uintptr_t t = over; over = under; under = t;
    }
    // this is the list: from here on a place that does not fit is one too many
    if (r->over && (r->over != over || r->under != under)) { r->other++; return; }
    r->over = over; r->under = under;
    for (int d = 2; d <= 16 && !dec; d++) if (c[-d] == 0xFFu && c[1 - d] == (0xC8u | e)) dec = c - d;
    for (int d = 6; dec && d <= 48; d++) {
        const uint8_t *m = dec - d;
        uint32_t field;
        if (m[0] == 0x8Bu && m[1] == (0x05u | e << 3)) {
            const uintptr_t t = (uintptr_t)m + 6u + (uintptr_t)(intptr_t)(int32_t)rs_u32(m + 2);
            if (t < wlo || t >= whi || (t & 3u) || (m[-1] & 0xF0u) == 0x40u) continue;
            r->copy = t; r->boot = (uintptr_t)m; r->boots++;
            return;
        }
        if (!rq_load(m, e, &field) || (field & 3u) || field >= 0x10000u) continue;
        if (r->n && r->field != field) break;
        r->field = field; r->n++;
        return;
    }
    r->other++;
}
// p: a cdq, in front of the division by under[e]. It is rarer than the leas, which stand before it.
static void rq_div(RqRatio *r, const uint8_t *p, uintptr_t wlo, uintptr_t whi, int (*readable)(uintptr_t va, size_t len))
{
    const uint8_t *i = p + 1 + (p[1] == 0x41u), *b = 0, *a = 0;
    if (i[0] != 0xF7u || i[1] < 0xF8u) return;   // idiv e
    for (int d = 7; d <= 56 && !b; d++) if (rq_lea(p - d)) b = p - d;
    for (int d = 7; d <= 16 && b && !a; d++) if (rq_lea(b - d)) a = b - d;
    if (!a || (uintptr_t)a == r->last) return;   // width and height: two divisions behind the same two leas
    r->last = (uintptr_t)a;
    rq_site(r, a, wlo, whi, readable);
}
// The copy's users in [lo, hi), and the place that writes it.
static void rq_uses(RqRatio *r, const uint8_t *lo, const uint8_t *hi)
{
    for (const uint8_t *p = lo + 16; (p = rs_ref(p, hi - 32, r->copy - 4u, 3u)) != 0; p++) {   // up to 4 bytes behind the d32: a number
        const uint32_t left = (uint32_t)(r->copy - (uintptr_t)p - 4u) - rs_u32(p);
        if (left > 4u || (p[-1] & 0xC7u) != 0x05u) continue;
        r->uses++;
        const uint32_t e = p[-1] >> 3 & 7u;
        uint32_t field, d = 8;   // the longest: an instruction may begin with 41
        if (left || p[-2] != 0x89u) continue;
        while (d >= 6u && (rq_load(p - 2 - d, e, &field) != d || field != r->field)) d--;
        const uint8_t *next = p + 4 + ((p[4] & 0xFEu) == 0x40u);
        if (d < 6u || next[0] != 0x8Bu || (next[1] >> 3 & 7u) != e || next[1] >> 6 == 3u) continue;
        r->put = (uintptr_t)p - 2u - d; r->len = d + 6u; r->puts++;
    }
    if (r->put && (r->put - (uintptr_t)lo < 256u || (uintptr_t)hi - r->put < 256u)) r->puts = 0;   // no room to look around it
    if (!r->puts) return;
    const uintptr_t in = r->put, out = in + r->len;   // nobody jumps between the two: 32 bits from anywhere, 8 bits from close by
    for (const uint8_t *p = lo + 16; (p = rs_ref(p, hi - 32, in, 4u)) != 0; p++) {
        const uintptr_t t = (uintptr_t)p + 4u + (uintptr_t)(intptr_t)(int32_t)rs_u32(p);
        if ((p[-1] == 0xE9u || (p[-2] == 0x0Fu && (p[-1] & 0xF0u) == 0x80u)) && t > in && t < out && ((uintptr_t)p <= in || (uintptr_t)p > out)) r->other++;
    }
    for (const uint8_t *p = (const uint8_t *)in - 130; p < (const uint8_t *)out + 128; p++) {
        const uintptr_t t = (uintptr_t)p + 2u + (uintptr_t)(intptr_t)(int8_t)p[1];
        if ((p[0] == 0xEBu || (p[0] & 0xF0u) == 0x70u) && t > in && t < out && ((uintptr_t)p < in || (uintptr_t)p >= out)) r->other++;
    }
}
static int rq_found(RqRatio *r, const uint8_t *lo, const uint8_t *hi)   // after rx_find
{
    if (r->n < 2u || !r->boots || r->other) return 0;   // the second look is for this engine only
    rq_uses(r, lo, hi);
    return r->puts && r->uses == 2u && !r->other;   // the start-up and the writer, nobody else
}
// ONE LOOK over the code for all of it: the name of Unreal's variable (00 2E, as rs_ue_name), vmaxss x, x, [rip + d32] of the rate (5F and
// a ModR/M of 05, 0D .. 3D), and the division behind the list of ratios (99 F7 or 99 41). The first 16-byte step that has one of them.
static const uint8_t *rx_step(const uint8_t *a, const uint8_t *end, uint32_t *mask)
{
#define RX(b) { 0x0101010101010101ull * (b), 0x0101010101010101ull * (b) }
    static const _Alignas(16) uint64_t c[7][2] = { RX(0x2Eu), RX(0x5Fu), RX(0xC7u), RX(0x05u), RX(0x99u), RX(0xF7u), RX(0x41u) };
#undef RX
    uint32_t m = 0;
    __asm__ volatile(
        "movdqa (%3), %%xmm6\n\tmovdqa 16(%3), %%xmm7\n\tmovdqa 32(%3), %%xmm8\n\tmovdqa 48(%3), %%xmm9\n\t"
        "movdqa 64(%3), %%xmm10\n\tmovdqa 80(%3), %%xmm11\n\tmovdqa 96(%3), %%xmm12\n\tpxor %%xmm5, %%xmm5\n\t"
        "1: cmpq %2, %0\n\tjae 2f\n\t"
        "movdqu (%0), %%xmm0\n\tmovdqu 1(%0), %%xmm1\n\t"
        "movdqa %%xmm0, %%xmm2\n\tpcmpeqb %%xmm5, %%xmm2\n\tmovdqa %%xmm1, %%xmm3\n\tpcmpeqb %%xmm6, %%xmm3\n\tpand %%xmm3, %%xmm2\n\t"
        "movdqa %%xmm0, %%xmm3\n\tpcmpeqb %%xmm7, %%xmm3\n\tmovdqa %%xmm1, %%xmm4\n\tpand %%xmm8, %%xmm4\n\tpcmpeqb %%xmm9, %%xmm4\n\tpand %%xmm4, %%xmm3\n\tpor %%xmm3, %%xmm2\n\t"
        "pcmpeqb %%xmm10, %%xmm0\n\tmovdqa %%xmm1, %%xmm3\n\tpcmpeqb %%xmm11, %%xmm1\n\tpcmpeqb %%xmm12, %%xmm3\n\tpor %%xmm3, %%xmm1\n\tpand %%xmm1, %%xmm0\n\tpor %%xmm0, %%xmm2\n\t"
        "pmovmskb %%xmm2, %1\n\taddq $16, %0\n\ttestl %1, %1\n\tjz 1b\n\tsubq $16, %0\n\t"
        "2:"
        : "+r"(a), "+r"(m) : "r"(end), "r"(c)
        : "xmm0", "xmm1", "xmm2", "xmm3", "xmm4", "xmm5", "xmm6", "xmm7", "xmm8", "xmm9", "xmm10", "xmm11", "xmm12", "cc", "memory");
    *mask = m;
    return a;
}
static void rx_find(RsUe *u, RrRate *r, RqRatio *q, const uint8_t *lo, const uint8_t *hi, uintptr_t wlo, uintptr_t whi, int (*readable)(uintptr_t va, size_t len))
{
    memset(r, 0, sizeof(*r)); memset(q, 0, sizeof(*q));
    if (hi - lo < 1024) return;
    for (const uint8_t *a = lo + 256, *end = hi - 256; a < end; a += 16) {   // what a look around a hit may read
        uint32_t m = 0;
        a = rx_step(a, end, &m);
        if (!m) break;
        for (int k = 0; k < 16; k++) {
            const uint8_t *p = a + k;
            if (!(m >> k & 1u)) continue;
            if (p[0] == 0x5Fu) rr_site(r, p - 2, wlo, whi, readable);
            else if (p[0] == 0x99u) rq_div(q, p, wlo, whi, readable);
            else rs_ue_at(u, p - 1);
        }
    }
}
static int rq_write(const RqRatio *r, int mode, int prot)   // both places or none: both pages are open before the first byte changes
{
    uint8_t b[16] = { 0 }, c[6] = { 0 };
    const uint8_t *p = (const uint8_t *)r->put;
    const uint32_t rex = p[0] == 0x41u, head = r->len - 6u;
    memcpy(b, p, head);
    b[rex] = 0xC7u; b[rex + 1u] &= 0xC7u;       // mov e, [obj + field] -> mov dword [obj + field], number
    b[head] = r->num[mode];
    b[head + 4u] = 0x66u; b[head + 5u] = 0x90u;
    c[0] = (uint8_t)(0xB8u | (((const uint8_t *)r->boot)[1] >> 3 & 7u));   // mov e, [copy] -> mov e, number
    c[1] = r->num[mode]; c[5] = 0x90u;
    int ok = (prot & 2) || (sceKernelMprotect((void *)r->put, r->len, VM_PROT_ALL) == 0 && sceKernelMprotect((void *)r->boot, 6, VM_PROT_ALL) == 0);
    if (ok) ok = us_put(r->put, b, r->len, 2) && us_put(r->boot, c, 6, 2);
    if (!(prot & 2)) { sceKernelMprotect((void *)r->put, r->len, prot); sceKernelMprotect((void *)r->boot, 6, prot); }   // code does not stay writable
    return ok;
}
/* end ue scale core */

static const uint8_t *g_us_base;
static UsRead g_us;
static int g_us_prot;                        // the rights of the code
static int g_us_by;                          // how this start changes the value: 0 not yet, 1 the room, 2 the pointers, 3 another engine's rate
static _Alignas(16) volatile float g_us_own[8];     // 2: what the code reads
static const volatile float *g_us_game;      // the game's own two floats, 0 = not seen
static RrRate g_rr;                          // g_us_by 3: the other engine's rate
static float g_rr_own, g_rr_put;             // the game's own rate; what was written last
static RqRatio g_rq;
static void rx_look(const uint8_t *lo, const uint8_t *hi, uintptr_t wlo, uintptr_t whi) { rx_find(&g_rs_ue, &g_rr, &g_rq, lo, hi, wlo, whi, vcfg_va_readable); }

// THE PLACES an earlier start has found: LOG_DIR/rplace-<TITLE>.bin. A look over the code of a large game is a tenth of a second and more,
// and the player waits for it. The file counts for the same code (a hash over 256 KB spread over it), found by the same build of the
// plugin, and only while the 16 bytes at every place in the code are the ones found. Anything else: searched anew, written anew.
#ifndef VCFG_GIT_SHA
#define VCFG_GIT_SHA none
#endif
#define RP_TEXT_(x) #x
#define RP_TEXT(x) RP_TEXT_(x)
static struct {
    uint32_t size, sum, id, bytes;   // of the file; of everything behind sum; the code; the bytes at the places
    int kind;                        // RS_READER, RS_RATE, RS_RATIO, or RS_DATA: none of them, the sizes of the code follow
    RsUe ue; UsRead us; RrRate rr; RqRatio rq;
    uint32_t n, dropped;
    RsCand c[RS_MAX];
} g_rp;
static uint32_t g_rp_id;
static const uint8_t *g_rp_text;
static size_t g_rp_len;
static uint32_t rp_code(const uint8_t *text, size_t len)
{
    const size_t step = len > 0x40000u ? len / 0x2000u & ~(size_t)15 : 32u;
    uint64_t h = len, v;
    for (size_t off = 0; off + 32u <= len; off += step)
        for (uint32_t i = 0; i < 32u; i += 8u) { memcpy(&v, text + off + i, 8); h = (h ^ v) * 0x100000001B3ull; h ^= h >> 32; }
    return (uint32_t)h;
}
static void rp_place(uintptr_t *p, uintptr_t by, uint32_t *bytes)
{
    if (!*p) return;
    *p += by;
    if (bytes && *p - (uintptr_t)g_rp_text < g_rp_len && *p - (uintptr_t)g_rp_text + 16u <= g_rp_len) *bytes = fnv1a_bytes(*bytes, (const void *)*p, 16);
}
static uint32_t rp_all(uintptr_t by, int bytes)   // moves every address in g_rp; the hash over the bytes there
{
    uint32_t h = 2166136261u, *b = bytes ? &h : 0;
    for (uint32_t i = 0; i < RS_UE_NAMES; i++) rp_place(&g_rp.ue.name[i], by, b);
    for (uint32_t i = 0; i < RS_UE_MAX; i++) rp_place(&g_rp.ue.at[i], by, b);
    for (uint32_t i = 0; i < RS_UE_USES; i++) { rp_place(&g_rp.ue.use[i], by, b); rp_place(&g_rp.us.keep[i], by, b); }
    for (uint32_t i = 0; i < US_MAX; i++) { rp_place(&g_rp.us.at[i], by, b); rp_place(&g_rp.us.load[i], by, b); }
    uintptr_t *const one[8] = { &g_rp.us.room, &g_rp.rr.ptr, &g_rp.rr.at, &g_rp.rq.over, &g_rp.rq.under, &g_rp.rq.copy, &g_rp.rq.boot, &g_rp.rq.put };
    for (uint32_t i = 0; i < 8u; i++) rp_place(one[i], by, b);
    for (uint32_t i = 0; i < g_rp.n; i++) { rp_place(&g_rp.c[i].w, by, b); rp_place(&g_rp.c[i].h, by, b); }
    return h;
}
static uint32_t rp_sum(void) { return fnv1a_bytes(2166136261u, &g_rp.id, g_rp.size - offsetof(__typeof__(g_rp), id)); }
static void rp_path(char *p, size_t cap) { snprintf(p, cap, LOG_DIR "/rplace-%s.bin", g_title_id); }
// Right after the constants outside the code were read: a name there is part of the id. The kind, 0 = nothing that can be used.
static int rp_load(const uint8_t *text, size_t len)
{
    static const char build[] = RP_TEXT(VCFG_GIT_SHA);
    char p[64];
    g_rp_text = text; g_rp_len = len;
    g_rp_id = fnv1a_bytes(rp_code(text, len), build, sizeof(build));
    g_rp_id = fnv1a_bytes(g_rp_id, g_rs_full, sizeof(g_rs_full));
    for (uint32_t i = 0; i < g_rs_ue.names; i++) { const uintptr_t at = g_rs_ue.name[i] - (uintptr_t)text; g_rp_id = fnv1a_bytes(g_rp_id, &at, sizeof(at)); }
    rp_path(p, sizeof(p));
    const int fd = sceKernelOpen(p, 0, 0);
    if (fd < 0) return 0;
    const long n = (long)sceKernelRead(fd, &g_rp, sizeof(g_rp));
    sceKernelClose(fd);
    if (n < (long)offsetof(__typeof__(g_rp), c) || g_rp.n > RS_MAX || g_rp.size != (uint32_t)n || g_rp.size != offsetof(__typeof__(g_rp), c) + g_rp.n * sizeof(RsCand) ||
        g_rp.id != g_rp_id || g_rp.sum != rp_sum() || rp_all((uintptr_t)text, 1) != g_rp.bytes) return 0;
    g_rs_ue = g_rp.ue; g_us = g_rp.us; g_rr = g_rp.rr; g_rq = g_rp.rq;
    memcpy(g_rs.c, g_rp.c, g_rp.n * sizeof(RsCand)); g_rs.n = g_rp.n; g_rs.dropped = g_rp.dropped;
    return g_rp.kind;
}
static void rp_save(int kind)
{
    char p[64];
    if (g_rs_file || g_rp_kind || !g_rp_text) return;
    memset(&g_rp, 0, sizeof(g_rp));
    g_rp.kind = kind; g_rp.id = g_rp_id;
    g_rp.ue = g_rs_ue; g_rp.us = g_us; g_rp.rr = g_rr; g_rp.rq = g_rq; g_rp.rq.last = 0;
    if (kind == RS_DATA) { memcpy(g_rp.c, g_rs.c, g_rs.n * sizeof(RsCand)); g_rp.n = g_rs.n; g_rp.dropped = g_rs.dropped; }
    g_rp.bytes = rp_all(0, 1);
    (void)rp_all(0u - (uintptr_t)g_rp_text, 0);
    g_rp.size = (uint32_t)(offsetof(__typeof__(g_rp), c) + g_rp.n * sizeof(RsCand));
    g_rp.sum = rp_sum();
    rp_path(p, sizeof(p));
    const int fd = sceKernelOpen(p, 0x601, 0666);
    if (fd < 0) return;
    sceKernelWrite(fd, &g_rp, g_rp.size);   // cut short: the sum tells
    sceKernelClose(fd);
}
static int rr_scan(void)   // rs_ue_boot has looked
{
    if (g_rp_kind) return g_rp_kind == RS_RATE;
    const int ok = g_rr.n && !g_rr.other;
    rs_log("render rate: %u places, %u others, field 0x%x\n", g_rr.n, g_rr.other, g_rr.field);
    if (ok) rp_save(RS_RATE);
    return ok;
}
static int rq_scan(void)
{
    const uint64_t t0 = sceKernelGetProcessTime();
    if (g_rp_kind) return g_rp_kind == RS_RATIO;
    const int ok = rq_found(&g_rq, g_rp_text, g_rp_text + g_rp_len);
    rs_log("list of ratios: %u places, %u start-up, %u others, field 0x%x, %u writers, %u uses of the copy, put 0x%08llx boot 0x%08llx, %u us\n", g_rq.n, g_rq.boots, g_rq.other,
           g_rq.field, g_rq.puts, g_rq.uses, (unsigned long long)(g_rq.put ? g_rq.put - (uintptr_t)g_rp_text + 0x400000u : 0u),
           (unsigned long long)(g_rq.boot ? g_rq.boot - (uintptr_t)g_rp_text + 0x400000u : 0u), (unsigned)(sceKernelGetProcessTime() - t0));
    if (ok) rp_save(RS_RATIO);
    return ok;
}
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
    if (g_rp_kind == RS_READER) return;   // known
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
    rp_save(RS_READER);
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
