// UE SCALE (feat120 CAP, experiment): Unreal Engine 4, the place where the game's code READS r.ScreenPercentage.
// The menu's "Render scale" uses it at 83 / 75 / 67 / 50 (rm_reader in render_mode.h). For tests: the command "ue [p]" of the flag
// file LOG_DIR/render_scale (render_scale.h), read once in plugin_load.
//   ue        look only: what was found goes into LOG_DIR/rscale-<TITLE>.txt, nothing is written
//   ue 67     from the first frame on that code reads 67 (25..100), whatever the game's settings put into the variable later
//   ue 67 hold  the same, and the variable itself is held at 67 as well, both of its floats. For a game that draws the scene smaller and does not enlarge it:
//             code that gets at the value in a way not known here (through the variable's object; a load of another shape) goes on reading the game's own,
//             and if that code decides about the enlarging, it sees nothing to enlarge. Not proven on a console yet, so the menu does not do it
// "pct" of render_scale.h holds the variable itself; this one needs neither its object nor the io thread.
// The code that reads the variable gets at its two floats (game thread, render thread) through a pointer in a static
// variable. Either it asks for the variable by its name once and keeps the pointer:
//   lea rsi, [name]; call find; ...; mov [keep], rcx              the first time
//   mov rax, [keep]; ...; vmovss xmm0, [rax]                      every time; also [rax + 4], [rbx + rcx*4], [r14 + rcx*4]
// or, in newer versions, it takes the pointer out of the static object the start-up code makes (render_scale.h), keep =
// object + 16; the start-up code is known by the help text. The mov in front of the float load becomes "lea rax, [room]",
// as long as it was. room: two equal floats in eight dead bytes, the nops between one function and the next. Code that asks
// for the variable only to SET it (the quality settings do) loads no float through the pointer and is left alone. Code that does
// more with the pointer than load the float (tests it, hands it on) would do something else with another address in it: then no
// reader is changed, and the variable itself is held (render_scale.h). The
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
// ONE INSTRUCTION, as far as the walks between two places need it. A place with the right bytes is not enough where the game is written
// to: what stands between has to be read as the processor reads it. Not in these tables = not known, and then the answer is no.
typedef struct { uint32_t uses, sets; int flow; int32_t to; } RsIns;   // the 64-bit registers it names, those it may change; to: from its end
enum { RI_ON, RI_CALL, RI_IF, RI_JUMP, RI_END };                         // it goes on; a call; a jump that may be taken; one that is; nothing behind it
static uint32_t rs_ins(const uint8_t *p, RsIns *o)   // its length, 0 = not known. It reads up to 15 bytes
{
    uint32_t n = 0, rex = 0, map = 0, imm = 0, small = 0, vex = 0, other = 0, any = 0;
    memset(o, 0, sizeof(*o));
    for (; p[n] == 0x66u || p[n] == 0xF2u || p[n] == 0xF3u || p[n] == 0x2Eu || p[n] == 0x64u || p[n] == 0x65u || p[n] == 0xF0u; n++) {
        small |= p[n] == 0x66u;
        if (n == 8u) return 0;
    }
    if (p[n] == 0xC5u) { vex = map = 1; rex = (p[n + 1u] & 0x80u ? 0u : 4u); other = ~p[n + 1u] >> 3 & 15u; n += 2u; }
    else if (p[n] == 0xC4u) { vex = 1; map = p[n + 1u] & 31u; rex = ~(uint32_t)p[n + 1u] >> 5 & 7u; other = ~p[n + 2u] >> 3 & 15u; n += 3u; }
    else {
        if ((p[n] & 0xF0u) == 0x40u) { any = 1; rex = p[n++] & 15u; }
        if (p[n] == 0x0Fu) { map = p[n + 1u] == 0x38u ? 2u : p[n + 1u] == 0x3Au ? 3u : 1u; n += map == 1u ? 1u : 2u; }
    }
    const uint32_t op = p[n++], z = small ? 2u : 4u, low = 1u << ((op & 7u) | (rex & 1u) << 3);
    uint32_t modrm = 1, R = 0, M = 0;   // R, M: what it does with the two registers of a ModR/M. 1 reads, 2 writes, 4: 8-bit ones
    if (map == 0u) {
        const uint32_t k = op & 7u, wide = op & 1u ? 0u : 4u;
        if (op < 0x40u) {
            if (k > 5u) return 0;
            modrm = k < 4u; imm = k == 4u ? 1u : k == 5u ? z : 0u;
            const uint32_t set = op >= 0x38u ? 0u : 2u;   // cmp
            R = 1u | wide | (k > 1u ? set : 0u); M = 1u | wide | (k < 2u ? set : 0u);
            if (!modrm) o->uses = 1u, o->sets = set ? 1u : 0u;
        } else if (op >= 0x50u && op < 0x60u) { modrm = 0; if (op < 0x58u) o->uses = low; else o->sets = low; }
        else if (op == 0x63u) { R = 2; M = 1; }
        else if (op == 0x68u || op == 0x6Au) { modrm = 0; imm = op == 0x68u ? z : 1u; }
        else if (op == 0x69u || op == 0x6Bu) { R = 2; M = 1; imm = op == 0x69u ? z : 1u; }
        else if (op >= 0x70u && op < 0x80u) { modrm = 0; imm = 1; o->flow = RI_IF; }
        else if (op == 0x80u || op == 0x81u || op == 0x83u) { M = (p[n] >> 3 & 7u) == 7u ? 1u | wide : 3u | wide; imm = op == 0x81u ? z : 1u; }
        else if (op == 0x84u || op == 0x85u) R = M = 1u | wide;
        else if (op == 0x86u || op == 0x87u) R = M = 3u | wide;
        else if (op == 0x88u || op == 0x89u) { R = 1u | wide; M = 2u | wide; }
        else if (op == 0x8Au || op == 0x8Bu) { R = 2u | wide; M = 1u | wide; }
        else if (op == 0x8Du) R = 2;
        else if (op >= 0x90u && op < 0x98u) { modrm = 0; if (op > 0x90u || rex) o->uses = o->sets = low | 1u; }
        else if (op == 0x98u || op == 0x99u) { modrm = 0; o->uses = 1; o->sets = op == 0x98u ? 1u : 4u; }
        else if (op == 0xA8u || op == 0xA9u) { modrm = 0; imm = op == 0xA8u ? 1u : z; o->uses = 1; }
        else if (op >= 0xA4u && op < 0xB0u) { modrm = 0; o->uses = o->sets = 0xC7u; }   // the string instructions: rax, rcx, rdx, rsi, rdi
        else if (op >= 0xB0u && op < 0xC0u) { modrm = 0; imm = op < 0xB8u ? 1u : rex & 8u ? 8u : z; o->sets = low | (op < 0xB8u && !any ? 1u << (op & 3u) : 0u); }
        else if (op == 0xC0u || op == 0xC1u || (op >= 0xD0u && op < 0xD4u)) { M = 3u | wide; imm = op < 0xD0u; o->uses = op >= 0xD2u ? 2u : 0u; }
        else if (op == 0xC2u || op == 0xC3u) { modrm = 0; imm = op == 0xC2u ? 2u : 0u; o->flow = RI_END; }
        else if (op == 0xC6u || op == 0xC7u) { M = 2u | wide; imm = op == 0xC6u ? 1u : z; }
        else if (op == 0xC9u) { modrm = 0; o->sets = 0x30u; }
        else if (op == 0xCCu || op == 0xF4u) { modrm = 0; o->flow = RI_END; }
        else if (op >= 0xD8u && op < 0xE0u) R = M = 0;   // x87. Its fnstsw ax:
        else if (op == 0xE8u || op == 0xE9u) { modrm = 0; imm = 4; o->flow = op == 0xE8u ? RI_CALL : RI_JUMP; }
        else if (op == 0xEBu) { modrm = 0; imm = 1; o->flow = RI_JUMP; }
        else if (op == 0xF6u || op == 0xF7u) {
            const uint32_t e = p[n] >> 3 & 7u;
            M = (e == 2u || e == 3u ? 3u : 1u) | wide; imm = e > 1u ? 0u : op == 0xF6u ? 1u : z;
            if (e > 3u) o->uses = o->sets = 5u;   // rax, rdx
        } else if (op == 0xFEu || op == 0xFFu) {
            const uint32_t e = p[n] >> 3 & 7u;
            if (e == 3u || e == 5u || e == 7u || (op == 0xFEu && e > 1u)) return 0;
            M = (e < 2u ? 3u : 1u) | wide; o->flow = e == 2u ? RI_CALL : e == 4u ? RI_END : RI_ON;
        } else return 0;
        if (op == 0xDFu) o->sets = 1;
    } else if (map == 1u) {
        const uint32_t e = p[n] >> 3 & 7u;
        if (op == 0x0Bu) { modrm = 0; o->flow = RI_END; }
        else if (op == 0x2Au || op == 0x6Eu || op == 0xC4u) { M = 1; imm = op == 0xC4u; }   // a vector takes a register
        else if (op == 0x2Cu || op == 0x2Du || op == 0x50u || op == 0xC5u || op == 0xD7u) { R = 2; imm = op == 0xC5u; }   // and gives it
        else if (op == 0x7Eu) M = 2;
        else if (op == 0x77u) modrm = 0;
        else if ((op >= 0x10u && op < 0x18u) || (op >= 0x28u && op < 0x30u) || (op > 0x50u && op < 0x80u && (op < 0x78u || op > 0x7Bu)) || op == 0xC2u || op == 0xC6u || op >= 0xD0u)
            imm = (op >= 0x70u && op < 0x74u) || op == 0xC2u || op == 0xC6u;
        else if (op == 0xAEu) R = 0;
        else if (vex) return 0;
        else if (op >= 0x18u && op < 0x20u) R = 0;
        else if (op == 0x31u) { modrm = 0; o->sets = 5u; }
        else if (op == 0xA2u) { modrm = 0; o->uses = 3u; o->sets = 15u; }
        else if (op >= 0x40u && op < 0x50u) { R = 3; M = 1; }
        else if (op >= 0x80u && op < 0x90u) { modrm = 0; imm = 4; o->flow = RI_IF; }
        else if (op >= 0x90u && op < 0xA0u) M = 6;
        else if (op == 0xA3u) R = M = 1;
        else if (op == 0xA4u || op == 0xA5u || op == 0xABu || op == 0xACu || op == 0xADu || op == 0xB3u || op == 0xBBu) { R = 1; M = 3; imm = op == 0xA4u || op == 0xACu; o->uses = 2u; }
        else if (op == 0xAFu) { R = 3; M = 1; }
        else if (op == 0xB0u || op == 0xB1u) { R = 5; M = 7; o->uses = o->sets = 1u; }
        else if (op == 0xB6u || op == 0xB7u || op == 0xB8u || op == 0xBCu || op == 0xBDu || op == 0xBEu || op == 0xBFu) { R = 2; M = 5; }
        else if (op == 0xBAu) { M = e == 4u ? 1u : 3u; imm = 1; }
        else if (op == 0xC0u || op == 0xC1u) R = M = 7;
        else if (op == 0xC3u) R = 1;
        else if (op == 0xC7u) { M = 3; o->uses = o->sets = 15u; }
        else if (op >= 0xC8u && op < 0xD0u) { modrm = 0; o->uses = o->sets = low; }
        else return 0;
    } else if (map == 2u) { if (op >= 0xF0u) { R = 3; M = 1; if (vex) o->uses = o->sets = 1u << other; } }
    else if (map == 3u) { imm = 1; if (op >= 0x14u && op < 0x18u) M = 2; else if (op == 0x20u || op == 0x22u) M = 1; else if (op >= 0x60u && op < 0x64u) o->sets = 2u; else if (op == 0xF0u) { R = 2; M = 1; } }
    else return 0;
    if (modrm) {
        const uint32_t m = p[n++], mod = m >> 6, reg = (m >> 3 & 7u) | (rex & 4u) << 1, rm = (m & 7u) | (rex & 1u) << 3;
        if (R & 1u) o->uses |= 1u << reg | (R & 4u && !any ? 1u << (reg & 3u) : 0u);
        if (R & 2u) o->sets |= 1u << reg | (R & 4u && !any ? 1u << (reg & 3u) : 0u);
        if (mod == 3u) {
            if (M & 1u) o->uses |= 1u << rm | (M & 4u && !any ? 1u << (rm & 3u) : 0u);
            if (M & 2u) o->sets |= 1u << rm | (M & 4u && !any ? 1u << (rm & 3u) : 0u);
        } else {
            uint32_t base = m & 7u;
            if (base == 4u) {
                const uint32_t i = (p[n] >> 3 & 7u) | (rex & 2u) << 2;
                base = p[n++] & 7u;
                if (i != 4u) o->uses |= 1u << i;
            }
            if (mod || base != 5u) o->uses |= 1u << (base | (rex & 1u) << 3);
            n += mod == 1u ? 1u : mod == 2u || base == 5u ? 4u : 0u;
        }
    }
    n += imm;
    if (o->flow == RI_IF || o->flow == RI_JUMP) o->to = imm == 1u ? (int8_t)p[n - 1u] : (int32_t)rs_u32(p + n - 4u);
    if (o->flow == RI_CALL) o->sets |= 0xFC7u;   // what a function may use up: rax, rcx, rdx, rsi, rdi, r8 to r11
    return n;
}
// The instruction at q puts an address into reg. Is it still there at the instruction at to? RW_NO: no, something else is, or nothing leads
// from the one to the other. RW_INSIDE: no instruction begins at to. RW_DOUBT: not known, or only on one of two ways; with alone also:
// something in between is told the address, or a jump leaves, so that more than the one at to may work with it.
enum { RW_NO, RW_YES, RW_INSIDE, RW_DOUBT };
static int rs_walk(const uint8_t *q, const uint8_t *to, uint32_t reg, int alone)
{
    const uint8_t *from = q, *over = 0;   // over: where the farthest jump on the way leads
    int doubt = 0;
    RsIns i;
    uint32_t n = rs_ins(q, &i);
    if (!n) return RW_DOUBT;
    for (q += n; q < to; q += n) {
        if ((n = rs_ins(q, &i)) == 0u) return RW_DOUBT;
        const uint8_t *t = q + n + i.to;
        if (i.sets >> reg & 1u) return over > q ? RW_DOUBT : RW_NO;
        doubt |= alone && (i.uses >> reg & 1u);
        if (i.flow == RI_IF || i.flow == RI_JUMP) {
            doubt |= alone && (t <= from || t > to);
            if (i.flow == RI_IF && t > over) over = t;
        }
        if ((i.flow == RI_JUMP || i.flow == RI_END) && over < q + n) return RW_NO;
    }
    return q != to ? RW_INSIDE : doubt ? RW_DOUBT : RW_YES;
}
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
// q: "mov reg, [keep]". The float load through reg, 0 = none, 1 = there is one, but reg is more than the address of the value there: tested, or
// handed on. With another address in it the game would do something else then, so nobody's code is changed.
static uintptr_t us_reader(const uint8_t *q)
{
    const uint32_t reg = us_reg(q);
    for (int d = 7; d <= US_LOAD; d++) {
        const int w = us_load(q + d, reg) ? rs_walk(q, q + d, reg, 1) : RW_INSIDE;
        if (w != RW_INSIDE) return w == RW_YES ? (uintptr_t)(q + d) : w == RW_DOUBT;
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
// Who takes the pointer and loads no float: code that sets the variable, or a reader of a shape not known here. Left alone, but the log of a search names them.
static uintptr_t us_rest[US_MAX];
static uint32_t us_nrest;
// Every reader of the uses in u; [lo, hi) = the code, [wlo, whi) = the writable segment.
static void us_find(UsRead *r, const RsUe *u, const uint8_t *lo, const uint8_t *hi, uintptr_t wlo, uintptr_t whi, int (*readable)(uintptr_t va, size_t len))
{
    uint32_t any = 0;
    us_nrest = 0;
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
            if (!load) {
                if (i < RS_UE_USES && us_nrest++ < US_MAX) us_rest[us_nrest - 1u] = (uintptr_t)q;
                continue;
            }
            if (r->n >= US_MAX || load == 1u) { r->dropped++; continue; }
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
typedef struct { uintptr_t ptr, at; uint32_t field, n, other, over, fresh; float lo, hi, first, ask; } RrRate;   // at: the first place; from over on, but lo and hi: rr_hold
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
        const int w = rs_walk(q, load, obj, 0);   // the nearest one: is it that object?
        if (w == RW_INSIDE) continue;
        if (w != RW_YES || (field & 3u) || field >= 0x10000u || (r->n && (r->ptr != t || r->field != field))) { r->other++; return; }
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
// The byte in front of an instruction that gets other bytes: a prefix would make it another one (48 8B: 64 bits, 66 8B: 16, 0F 8B: a jump).
static int rq_front(uint8_t b) { return (b & 0xF0u) != 0x40u && b != 0x66u && b != 0xF2u && b != 0xF3u && b != 0x0Fu; }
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
            if (t < wlo || t >= whi || (t & 3u) || !rq_front(m[-1])) continue;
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
        if (d < 6u || !rq_front(p[-3 - (int)d]) || next[0] != 0x8Bu || (next[1] >> 3 & 7u) != e || next[1] >> 6 == 3u) continue;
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
    if (r->n < 2u || r->boots != 1u || r->other) return 0;   // the second look is for this engine only
    rq_uses(r, lo, hi);
    return r->puts == 1u && r->uses == 2u && !r->other;   // the start-up and the writer, nobody else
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
// and the player waits for it. The file counts for the same code, every byte of it (rp_code, SSE: a fraction of the search), with the
// segments of the game at the same distances, found by the same build of the plugin, and only while every place is inside the game and the
// 16 bytes there, in code and constants, are the ones found. Anything else: searched anew, written anew.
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
static OrbisKernelModuleInfo g_rp_mi;
static uint32_t rp_code(const uint8_t *text, size_t len)   // two sums in two lanes; the second one is over the first, so the order counts too
{
    uint64_t s[4], h = len;
    const uint8_t *a = text, *end = text + (len & ~(size_t)15);
    __asm__ volatile(
        "pxor %%xmm0, %%xmm0\n\tpxor %%xmm1, %%xmm1\n\t"
        "1: cmpq %1, %0\n\tjae 2f\n\tmovdqu (%0), %%xmm2\n\tpaddq %%xmm2, %%xmm0\n\tpaddq %%xmm0, %%xmm1\n\taddq $16, %0\n\tjmp 1b\n\t"
        "2: movdqu %%xmm0, (%2)\n\tmovdqu %%xmm1, 16(%2)\n\t"
        : "+r"(a) : "r"(end), "r"(s) : "xmm0", "xmm1", "xmm2", "cc", "memory");
    for (int i = 0; i < 4; i++) { h = (h ^ s[i]) * 0x100000001B3ull; h ^= h >> 32; }
    return fnv1a_bytes((uint32_t)h, end, len & 15u);
}
static int rp_place(uintptr_t *p, uintptr_t by, uint32_t *bytes)   // 0 = outside the game
{
    if (!*p) return 1;
    *p += by;
    if (!bytes) return 1;
    for (uint32_t s = 0; s < g_rp_mi.segmentCount && s < 4u; s++) {
        const uintptr_t lo = (uintptr_t)g_rp_mi.segmentInfo[s].address;
        if (*p < lo || g_rp_mi.segmentInfo[s].size < 16u || *p - lo > g_rp_mi.segmentInfo[s].size - 16u) continue;
        if (!vcfg_va_readable(*p, 16)) return 0;
        if (!(g_rp_mi.segmentInfo[s].prot & 2)) *bytes = fnv1a_bytes(*bytes, (const void *)*p, 16);
        return 1;
    }
    return 0;
}
static uint32_t rp_all(uintptr_t by, int bytes)   // moves every address in g_rp; the hash over the bytes there, 0 = a place that cannot be
{
    uint32_t h = 2166136261u, *b = bytes ? &h : 0;
    int ok = 1;
    for (uint32_t i = 0; i < RS_UE_NAMES; i++) ok &= rp_place(&g_rp.ue.name[i], by, b);
    for (uint32_t i = 0; i < RS_UE_MAX; i++) ok &= rp_place(&g_rp.ue.at[i], by, b);
    for (uint32_t i = 0; i < RS_UE_USES; i++) { ok &= rp_place(&g_rp.ue.use[i], by, b); ok &= rp_place(&g_rp.us.keep[i], by, b); }
    for (uint32_t i = 0; i < US_MAX; i++) { ok &= rp_place(&g_rp.us.at[i], by, b); ok &= rp_place(&g_rp.us.load[i], by, b); }
    uintptr_t *const one[8] = { &g_rp.us.room, &g_rp.rr.ptr, &g_rp.rr.at, &g_rp.rq.over, &g_rp.rq.under, &g_rp.rq.copy, &g_rp.rq.boot, &g_rp.rq.put };
    for (uint32_t i = 0; i < 8u; i++) ok &= rp_place(one[i], by, b);
    for (uint32_t i = 0; i < g_rp.n; i++) { ok &= rp_place(&g_rp.c[i].w, by, b); ok &= rp_place(&g_rp.c[i].h, by, b); }
    return ok ? h | 1u : 0u;
}
static uint32_t rp_sum(void) { return fnv1a_bytes(2166136261u, &g_rp.id, g_rp.size - offsetof(__typeof__(g_rp), id)); }
static void rp_path(char *p, size_t cap) { snprintf(p, cap, LOG_DIR "/rplace-%s.bin", g_title_id); }
// Right after the constants outside the code were read: a name there is part of the id. The kind, 0 = nothing that can be used.
static int rp_load(const OrbisKernelModuleInfo *mi, size_t len)   // len: of the code
{
    const uint8_t *text = (const uint8_t *)mi->segmentInfo[0].address;
    static const char build[] = RP_TEXT(VCFG_GIT_SHA);
    char p[64];
    g_rp_text = text; g_rp_len = len; g_rp_mi = *mi;
    g_rp_id = fnv1a_bytes(rp_code(text, len), build, sizeof(build));
    g_rp_id = fnv1a_bytes(g_rp_id, g_rs_full, sizeof(g_rs_full));
    for (uint32_t s = 0; s < mi->segmentCount && s < 4u; s++) {
        const uint64_t seg[3] = { (uintptr_t)mi->segmentInfo[s].address - (uintptr_t)text, mi->segmentInfo[s].size, (uint64_t)mi->segmentInfo[s].prot };
        g_rp_id = fnv1a_bytes(g_rp_id, seg, sizeof(seg));
    }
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
    if ((g_rp.bytes = rp_all(0, 1)) == 0u) return;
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
    for (uint32_t i = 0; i < us_nrest && i < US_MAX; i++) {
        rs_log("no reader %u of %u\n", i, us_nrest);
        us_bytes(us_rest[i], (uintptr_t)hi); us_bytes(us_rest[i] + 32u, (uintptr_t)hi);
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
    if (g_rs_cmd.hold) g_rs_cmd.mode = 4;   // rs_io_tick holds the variable
    STAGE("UE SCALE: %u uses of r.ScreenPercentage, %u readers (%u dropped), %u others, %u now read %u%s", g_rs_ue.uses, g_us.n, g_us.dropped, us_nrest, done, g_rs_cmd.pct, g_rs_cmd.hold ? ", the variable too" : "");
}
