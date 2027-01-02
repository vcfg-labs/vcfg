// RSCALE (feat120 RES, experiment): make a game render fewer pixels by changing ITS OWN resolution constants.
// Switch: LOG_DIR/render_scale, read once in plugin_load (the game has not run yet). No file: nothing is read, scanned
// or written. The file is one line:
//   scan               list the candidates into LOG_DIR/rscale-<TITLE>.txt, write nothing
//   tag [lo hi]        give every candidate (or number lo..hi) a size of its own a little below 1920x1080: the render
//                      targets the PM4 scanner sees then name the candidate that made them (rs_tag / rs_untag)
//   set <n> <w>x<h>    write one candidate (several: "set 3,7 1280x720")
//   pct <p>            Unreal Engine 4: hold the engine's own r.ScreenPercentage at p (25..100). The scan-out and the HUD
//                      stay as they are. Read again every second: another number takes effect in the running game
//   ue [p]             Unreal Engine 4: the code that reads that variable gets p instead (ue_scale.h); without p look only
// A candidate is a place in the game's own image that holds the pair 1920, 1080: two neighbouring int32 (a table or a
// variable), one 8-byte immediate, or two 4-byte immediates of mov instructions close together. The pattern only
// proposes; the measured target sizes decide.
// Every write checks the original bytes first, so a game already changed by a patch file is left alone.
#pragma once
/* rscale core (pure: tools/tests/test_render_scale.py compiles this block on the PC) */
#define RS_MAX 360
enum { RS_DATA = 1,   // two neighbouring int32, 4-byte aligned, outside an instruction
       RS_MOVABS,     // the same 8 bytes as the immediate of mov r64, imm64
       RS_IMM,        // two immediates of mov instructions
       RS_QUAD,       // two neighbouring int64
       RS_READER,     // not a size: the code that reads Unreal 4's render scale (ue_scale.h), alone in its list
       RS_RATE,       // the same for the float of another engine (ue_scale.h, rr_)
       RS_RATIO };    // the same for the number in a list of ratios (ue_scale.h, rq_)
typedef struct {
    uintptr_t w, h;     // addresses of the two values
    uint8_t kind, seg;
    uint8_t prot;       // the rights of its segment. Not writable (code, constants, relocated data): a write opens the page
    uint16_t h_val;     // 1080 or 1088 (the height rounded up to whole tiles)
    uint8_t full;       // which size of g_rs_full it holds
} RsCand;
typedef struct { RsCand c[RS_MAX]; uint32_t n, dropped; } RsList;

// The full size looked for. A PS4 Pro: the game's scene, and its scan-out when that is another size (rm_known in render_mode.h).
static uint16_t g_rs_full[2][2] = { { 1920, 1080 }, { 0, 0 } };
static int g_rs_cur;   // the one of this pass
static const char *rs_kind_name(int k)
{
    static const char *n[8] = { "?", "data", "movabs", "imm", "quad", "reader", "rate", "ratio" };
    return n[k >= 1 && k <= 7 ? k : 0];
}
static uint32_t rs_u32(const uint8_t *p) { uint32_t v; memcpy(&v, p, 4); return v; }

// Does an instruction start with the byte at o? B8..BF and C7 are also operands (ModR/M) of the byte in front of them:
// 8B B8 d32 is mov edi, [rax + d32], and a write there would move a field of a structure. Any instruction compilers use
// with such an operand says no; that loses the few moves that follow a constant ending in one of these bytes. The bytes
// below 0x40 end an instruction themselves when they are the operand: 48 8B 03 | BE imm32 is mov rax, [rbx] and a move.
static int rs_modrm(uint32_t op)
{
    static const uint8_t with[] = { 0x01, 0x03, 0x09, 0x0B, 0x21, 0x23, 0x29, 0x2B, 0x31, 0x33, 0x39, 0x3B, 0x63, 0x69,
                                    0x6B, 0x80, 0x81, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88, 0x89, 0x8A, 0x8B, 0x8D };
    return memchr(with, (int)op, sizeof(with)) != 0;
}
// An address inside an instruction can hold the pattern too: C7 05 | 7E BD 80 07 | 00 00 00 00 is mov dword [rip +
// 0x780BD7E], 0, and BD 80 07 00 00 in it reads as mov ebp, 1920. Only an instruction with an immediate of its own behind
// the address has the two zero bytes; a write there would move the address.
static int rs_in_rip(const uint8_t *o, size_t b)   // is o the first or second byte of such an address?
{
    for (size_t n = 2; n <= 3 && n <= b; n++) {
        const uint8_t *q = o - n;   // opcode, ModR/M: mov [rip], imm / add, cmp ... [rip], imm / test [rip], imm / imul r, [rip], imm
        if ((q[1] & 0xC7u) == 0x05u && (q[0] == 0xC7u || q[0] == 0x81u || q[0] == 0xF7u || q[0] == 0x69u)) return 1;
    }
    return 0;
}
static int rs_op(const uint8_t *o, const uint8_t *lo)
{
    size_t b = (size_t)(o - lo);
    if (rs_in_rip(o, b)) return 0;
    if (b >= 1 && rs_modrm(o[-1]) && (o[-1] >= 0x40u || b < 2 || !rs_modrm(o[-2]))) return 0;
    if (b >= 2 && o[-2] == 0x0Fu) return 0;                                  // two-byte opcode: movss, movzx, cvt
    return !(b >= 3 && o[-3] == 0xC5u) && !(b >= 4 && o[-4] == 0xC4u);       // the same with a VEX prefix
}
// Is p the 4-byte immediate of a "mov r32, imm32" or "mov dword [mem], imm32"? lo = first readable byte.
// Compares (81 /7, 3D) are no: they ask which size it is, they do not set it.
static int rs_mov_imm(const uint8_t *p, const uint8_t *lo)
{
    size_t b = (size_t)(p - lo);
    if (b >= 1 && p[-1] >= 0xB8u && p[-1] <= 0xBFu) return rs_op(p - 1, lo);
    for (size_t n = 2; n <= 7 && n <= b; n++) {   // n bytes from the C7 to the immediate
        uint32_t m = p[1 - (int)n], mod = m >> 6, sib = (m & 7u) == 4u, rip = (m & 0xC7u) == 0x05u;
        if (p[-(int)n] != 0xC7u || (m & 0x38u) || mod == 3u) continue;
        if (n == 2u + sib + (rip || mod == 2u ? 4u : mod) && rs_op(p - n, lo)) return 1;
    }
    return 0;
}
static int rs_is_h(uint32_t v) { const uint32_t h = g_rs_full[g_rs_cur][1]; return v == h || v == ((h + 15u) & ~15u); }
static void rs_add(RsList *l, const uint8_t *w, const uint8_t *h, int kind, int seg, uint32_t hv)
{
    if (l->n >= RS_MAX) { l->dropped++; return; }
    RsCand *c = &l->c[l->n++];
    c->w = (uintptr_t)w; c->h = (uintptr_t)h; c->kind = (uint8_t)kind; c->seg = (uint8_t)seg; c->h_val = (uint16_t)hv; c->full = (uint8_t)g_rs_cur;
}
// Two widths near one height ("width, height, pitch" of a call): the nearer one is the pair, the first one of equals.
static void rs_add_imm(RsList *l, const uint8_t *w, const uint8_t *h, int seg, uint32_t hv)
{
    for (uint32_t k = l->n; k-- > 0u && l->c[k].seg == seg && l->c[k].w + 100u > (uintptr_t)w;) {
        RsCand *o = &l->c[k];
        if (o->kind != RS_IMM || o->h != (uintptr_t)h) continue;
        if (llabs((intptr_t)w - (intptr_t)h) < llabs((intptr_t)o->w - (intptr_t)o->h)) o->w = (uintptr_t)w;
        return;
    }
    rs_add(l, w, h, RS_IMM, seg, hv);
}
// p: a dword 1920 inside [lo, hi). Decides what it is and adds it.
#define RS_IMM_REACH 40
static void rs_look(RsList *l, const uint8_t *p, const uint8_t *lo, const uint8_t *hi, int text, int seg)
{
    uint32_t next = p + 8 <= hi ? rs_u32(p + 4) : 0u;
    if (rs_is_h(next)) {
        int movabs = text && p - lo >= 2 && (p[-2] & 0xFEu) == 0x48u && p[-1] >= 0xB8u && p[-1] <= 0xBFu;
        if (movabs) { rs_add(l, p, p + 4, RS_MOVABS, seg, next); return; }
        if (((uintptr_t)p & 3u) == 0) { rs_add(l, p, p + 4, RS_DATA, seg, next); return; }
    }
    if (((uintptr_t)p & 7u) == 0 && p + 16 <= hi && next == 0u && rs_is_h(rs_u32(p + 8)) && rs_u32(p + 12) == 0u) {
        rs_add(l, p, p + 8, RS_QUAD, seg, rs_u32(p + 8));
        return;
    }
    if (!text || !rs_mov_imm(p, lo)) return;
    for (int d = 5; d <= RS_IMM_REACH; d++) {   // the nearest height, after the width first
        const uint8_t *q = p + d;
        if (q + 4 <= hi && rs_is_h(rs_u32(q)) && rs_mov_imm(q, lo)) { rs_add_imm(l, p, q, seg, rs_u32(q)); return; }
        q = p - d;
        if (q >= lo && rs_is_h(rs_u32(q)) && rs_mov_imm(q, lo)) { rs_add_imm(l, p, q, seg, rs_u32(q)); return; }
    }
}
// The first 16-byte step at or after a that may hold the bytes b0 b1 at one of its 16 offsets; steps while a < end and
// reads up to 16 bytes past the last step. In assembly because this file is built without optimization, and the scan
// (up to 170 MB of code) is time the player waits.
static const uint8_t *rs_step(const uint8_t *a, const uint8_t *end, uint32_t b0, uint32_t b1, uint32_t *mask)
{
    const uint64_t c0 = 0x0101010101010101ull * b0, c1 = 0x0101010101010101ull * b1;
    uint32_t m = 0;
    __asm__ volatile(
        "movq %3, %%xmm4\n\tpunpcklqdq %%xmm4, %%xmm4\n\t"
        "movq %4, %%xmm5\n\tpunpcklqdq %%xmm5, %%xmm5\n\t"
        "1: cmpq %2, %0\n\tjae 2f\n\t"
        "movdqu (%0), %%xmm0\n\tmovdqu 1(%0), %%xmm1\n\t"
        "pcmpeqb %%xmm4, %%xmm0\n\tpcmpeqb %%xmm5, %%xmm1\n\tpand %%xmm1, %%xmm0\n\t"
        "pmovmskb %%xmm0, %1\n\taddq $16, %0\n\ttestl %1, %1\n\tjz 1b\n\tsubq $16, %0\n\t"
        "2:"
        : "+r"(a), "+r"(m) : "r"(end), "r"(c0), "r"(c1) : "xmm0", "xmm1", "xmm4", "xmm5", "cc", "memory");
    *mask = m;
    return a;
}
// Every byte offset of [a, a + n). The block belongs to [lo, hi), which is what a look around a hit may read.
static void rs_scan(RsList *l, const uint8_t *a, size_t n, const uint8_t *lo, const uint8_t *hi, int text, int seg)
{
    const uint8_t *end = a + n, *fast = hi - lo > 32 ? hi - 32 : lo;
    const uint32_t full = g_rs_full[g_rs_cur][0];
    if (end > hi - 4) end = hi - 4;
    if (fast > end) fast = end;
    while (a < fast) {
        uint32_t m = 0;
        a = rs_step(a, fast, full & 255u, full >> 8, &m);
        if (!m) break;
        for (int k = 0; k < 16; k++)
            if ((m >> k & 1u) && a + k < end && rs_u32(a + k) == full) rs_look(l, a + k, lo, hi, text, seg);
        a += 16;
    }
    for (; a < end; a++) if (rs_u32(a) == full) rs_look(l, a, lo, hi, text, seg);   // the last bytes one by one
}
// One segment of the game's image. A writable one ends in .bss: reading an untouched page there would take memory for
// it, so the scan stops after 1 MB of zeros.
#define RS_ZERO_STOP 0x100000u
static size_t rs_segment(RsList *l, const uint8_t *lo, size_t len, int prot, int seg)   // prot: 1 read, 2 write, 4 execute
{
    const int text = (prot & 4) != 0, writable = (prot & 2) != 0;
    size_t off = 0, zeros = 0;
    uint32_t was = l->n;
    while (off < len) {
        size_t n = len - off < 0x4000u ? len - off : 0x4000u;
        if (writable) {
            const uint64_t *q = (const uint64_t *)(lo + off);
            size_t k = 0;
            while (k < n / 8u && !q[k]) k++;
            zeros = k == n / 8u ? zeros + n : 0;
            if (zeros >= RS_ZERO_STOP) break;
            if (zeros) { off += n; continue; }
        } else {
            n = len - off;
        }
        rs_scan(l, lo + off, n, lo, lo + len, text, seg);
        off += n;
    }
    for (uint32_t k = was; k < l->n; k++) l->c[k].prot = (uint8_t)prot;
    return off;
}
// How much of a segment can be read. As a rule all of it is one mapping; when somebody has changed the rights of some of
// its pages since (a patch loader), it is walked page by page and ends at the first page that cannot be read.
static size_t rs_readable(uintptr_t lo, size_t len, int (*readable)(uintptr_t va, size_t len))
{
    size_t off = 0;
    if (readable(lo, len)) return len;
    while (off < len && readable(lo + off, len - off < 0x4000u ? len - off : 0x4000u)) off += 0x4000u;
    return off < len ? off : len;
}
// Size number k of the tag start: 18 widths x 20 heights, all below 1920x1080 and far enough apart to survive an
// engine that rounds up to 8 or 16 pixels. Neighbouring numbers differ in both, so the height confirms the width.
static void rs_tag(uint32_t k, uint32_t *w, uint32_t *h)
{
    *w = 1888u - 32u * (k % 18u);
    *h = 1064u - 16u * ((k % 18u + k / 18u) % 20u);
}
// The number a target of w x h was made from, -1 = none. Rounding up by at most 15 is undone.
static int rs_untag(uint32_t w, uint32_t h)
{
    if (w > 1888u + 15u || w < 1344u || h > 1064u + 7u || h < 760u) return -1;
    uint32_t wi = (1888u + 15u - w) / 32u, hi = (1064u + 7u - h) / 16u;
    if (wi >= 18u || hi >= 20u) return -1;
    uint32_t wt = 1888u - 32u * wi, ht = 1064u - 16u * hi;
    if (w < wt || h < ht) return -1;
    return (int)(wi + 18u * ((hi + 20u - wi) % 20u));
}
static int rs_still(const RsCand *c)   // the original bytes are still there
{
    return rs_u32((const uint8_t *)c->w) == g_rs_full[c->full][0] && rs_u32((const uint8_t *)c->h) == c->h_val;
}
static int rs_write(const RsCand *c, uint32_t w, uint32_t h)
{
    if (!rs_still(c)) return 0;
    uintptr_t a = c->w < c->h ? c->w : c->h, e = (c->w > c->h ? c->w : c->h) + 4u;
    if (!(c->prot & 2) && sceKernelMprotect((void *)a, e - a, VM_PROT_ALL) != 0) return 0;
    memcpy((void *)c->w, &w, 4);
    memcpy((void *)c->h, &h, 4);
    if (!(c->prot & 2)) sceKernelMprotect((void *)a, e - a, c->prot);   // code does not stay writable
    return rs_u32((const uint8_t *)c->w) == w && rs_u32((const uint8_t *)c->h) == h;
}
// UNREAL ENGINE 4. The render scale is the console variable r.ScreenPercentage. The game's start-up code makes a static
// object for it: "lea rsi, [name]; lea rdi, [object]; call", or the same inlined with stores into the object. The object
// is { vtable, variable *, value * }, the value two floats inside the variable (game thread, render thread). So: the name
// in the read-only data, the code that takes its address, the writable addresses that code names; and once the start-up
// code has run, the one of them that has this shape and whose variable carries the help text of r.ScreenPercentage: the
// next variable of the same source file has the same shape. Nothing in the code is changed. Only the game thread's float
// is held: the engine reads this variable there, when it lays out a view, and passes the result on; the other float
// belongs to the render thread, which may be in the middle of a frame.
#define RS_UE_MAX 32
#define RS_UE_USES 8
#define RS_UE_NAMES 8   // a linker that does not merge strings leaves one copy per source file that uses the name
typedef struct {
    uintptr_t name[RS_UE_NAMES];
    uintptr_t at[RS_UE_MAX];      // writable addresses near a use, the nearest first
    uintptr_t use[RS_UE_USES];    // the code that takes the address of a name
    uint32_t n, names, uses;
} RsUe;
static int rs_is16(const uint8_t *p, const char *s, size_t n)   // the n characters of s in UTF-16
{
    size_t i = 0;
    while (i < n && p[2 * i] == (uint8_t)s[i] && p[2 * i + 1] == 0u) i++;
    return i == n;
}
static void rs_ue_at(RsUe *u, const uint8_t *p)
{
    static const char name[] = "r.ScreenPercentage";   // UTF-16 in the game, with its end
    if (u->names < RS_UE_NAMES && rs_is16(p, name, sizeof(name))) u->name[u->names++] = (uintptr_t)p;
}
static void rs_ue_name(RsUe *u, const uint8_t *lo, const uint8_t *hi)   // more than 256 bytes
{
    const uint8_t *a = lo + 1, *end = hi - 2 * 19 - 16;   // + 1: a hit is the second byte of the name, which has 19 characters
    while (a < end) {
        uint32_t m = 0;
        a = rs_step(a, end, 0x00u, 0x2Eu, &m);   // the high byte of 'r' and the '.': rarer than a letter and its 0
        if (!m) break;
        for (int k = 0; k < 16; k++) if (m >> k & 1u) rs_ue_at(u, a + k - 1);
        a += 16;
    }
}
// Who names an address? The next d32 in [a, end) that is the last part of its instruction and leads into [t, t + 2^bits); 0 = none.
// It reads up to 19 bytes past end. By itself such a d32 is rare in the code, the moves and leas around it are not.
static const uint8_t *rs_ref(const uint8_t *a, const uint8_t *end, uintptr_t t, uint32_t bits)
{
    static const _Alignas(16) uint32_t step[2][4] = { { 0, 4, 8, 12 }, { 12, 12, 12, 12 } };
    while (a < end) {
        uint32_t m = 0;
        __asm__ volatile(
            "movd %3, %%xmm4\n\tpshufd $0, %%xmm4, %%xmm4\n\tpaddd (%5), %%xmm4\n\tmovdqa 16(%5), %%xmm3\n\t"
            "movd %4, %%xmm6\n\tpcmpeqd %%xmm5, %%xmm5\n\tpxor %%xmm7, %%xmm7\n\t"
            "1: cmpq %2, %0\n\tjae 2f\n\t"
            "movdqu (%0), %%xmm1\n\tpaddd %%xmm4, %%xmm1\n\tpsrld %%xmm6, %%xmm1\n\tpcmpeqd %%xmm7, %%xmm1\n\tpsubd %%xmm5, %%xmm4\n\t"
            "movdqu 1(%0), %%xmm0\n\tpaddd %%xmm4, %%xmm0\n\tpsrld %%xmm6, %%xmm0\n\tpcmpeqd %%xmm7, %%xmm0\n\tpor %%xmm0, %%xmm1\n\tpsubd %%xmm5, %%xmm4\n\t"
            "movdqu 2(%0), %%xmm0\n\tpaddd %%xmm4, %%xmm0\n\tpsrld %%xmm6, %%xmm0\n\tpcmpeqd %%xmm7, %%xmm0\n\tpor %%xmm0, %%xmm1\n\tpsubd %%xmm5, %%xmm4\n\t"
            "movdqu 3(%0), %%xmm0\n\tpaddd %%xmm4, %%xmm0\n\tpsrld %%xmm6, %%xmm0\n\tpcmpeqd %%xmm7, %%xmm0\n\tpor %%xmm0, %%xmm1\n\tpsubd %%xmm5, %%xmm4\n\t"
            "paddd %%xmm3, %%xmm4\n\t"
            "pmovmskb %%xmm1, %1\n\taddq $16, %0\n\ttestl %1, %1\n\tjz 1b\n\tsubq $16, %0\n\t"
            "2:"
            : "+r"(a), "+r"(m) : "r"(end), "r"((uint32_t)((uintptr_t)a + 4u - t)), "r"(bits), "r"(step)
            : "xmm0", "xmm1", "xmm3", "xmm4", "xmm5", "xmm6", "xmm7", "cc", "memory");
        if (!m) return 0;
        for (int k = 0; k < 16 && a + k < end; k++) if (!(((uint32_t)((uintptr_t)a + 4u - t) + (uint32_t)k + rs_u32(a + k)) >> bits)) return a + k;
        a += 16;
    }
    return 0;
}
#define RS_NEAR 16u   // bits: one look finds the users of everything this close together
// The address a "lea / mov r64, [rip + d32]" or "mov [rip + d32], r64" at p names, 0 = none.
static uintptr_t rs_rip(const uint8_t *p)
{
    if ((p[0] & 0xFBu) != 0x48u || (p[1] != 0x8Du && p[1] != 0x89u && p[1] != 0x8Bu) || (p[2] & 0xC7u) != 0x05u) return 0;
    return (uintptr_t)p + 7u + (uintptr_t)(intptr_t)(int32_t)rs_u32(p + 3);
}
static void rs_ue_near(RsUe *u, const uint8_t *q, uintptr_t wlo, uintptr_t whi)
{
    uintptr_t t = rs_rip(q);
    if (t < wlo || t >= whi || (t & 7u)) return;
    for (uint32_t i = 0; i < u->n; i++) if (u->at[i] == t) return;
    if (u->n < RS_UE_MAX) u->at[u->n++] = t;
}
// Every use of the name in the code [lo, hi); [wlo, whi) = the writable segment.
static void rs_ue_uses(RsUe *u, const uint8_t *lo, const uint8_t *hi, uintptr_t wlo, uintptr_t whi)
{
    const uint8_t *end = hi - lo > 64 ? hi - 32 : lo;
    uint32_t done = 0;
    for (uint32_t j = 0; j < u->names; j++) {
        const uintptr_t t = u->name[j] - (1u << (RS_NEAR - 1u));
        if (done >> j & 1u) continue;
        for (const uint8_t *d32 = lo + 3; (d32 = rs_ref(d32, end, t, RS_NEAR)) != 0; d32++) {
            const uint8_t *p = d32 - 3;
            const uintptr_t to = p[1] == 0x8Du ? rs_rip(p) : 0u;
            uint32_t i = 0;
            while (i < u->names && (u->name[i] != to || (done >> i & 1u))) i++;
            if (i == u->names) continue;
            if (u->uses < RS_UE_USES) u->use[u->uses] = (uintptr_t)p;
            u->uses++;
            for (int d = 4; d <= 160; d++) {
                if (p + d + 7 <= hi) rs_ue_near(u, p + d, wlo, whi);
                if (d <= 96 && p - d >= lo) rs_ue_near(u, p - d, wlo, whi);
            }
        }
        for (uint32_t i = 0; i < u->names; i++) if (u->name[i] - t < (1u << RS_NEAR)) done |= 1u << i;
    }
}
// Does the variable [var, val) point to the help text of r.ScreenPercentage? The same words in every version seen.
static int rs_ue_help(uintptr_t var, uintptr_t val, int (*readable)(uintptr_t va, size_t len))
{
    static const char help[] = "To render in lower resolution";
    for (uintptr_t a = var + 8u, t; a + 8u <= val; a += 8u) {
        memcpy(&t, (const void *)a, 8);
        if (!(t & 1u) && readable(t, 2 * sizeof(help)) && rs_is16((const uint8_t *)t, help, sizeof(help) - 1u)) return 1;
    }
    return 0;
}
// The two floats, when one of the addresses is (a field of) the finished object; 0 = not yet, or none of them is.
static volatile float *rs_ue_value(const RsUe *u, int (*readable)(uintptr_t va, size_t len))
{
    for (uint32_t i = 0; i < u->n; i++)
        for (uintptr_t f = 0; f <= 16u; f += 8u) {
            uintptr_t o = u->at[i] - f, var, val;
            if (!readable(o, 24)) continue;
            memcpy(&var, (const void *)(o + 8u), 8);
            memcpy(&val, (const void *)(o + 16u), 8);
            if ((var & 7u) || (val & 3u) || val <= var || val - var >= 0x200u || !readable(var, val - var + 8u)) continue;
            const volatile float *v = (const volatile float *)val;
            if (v[0] < 25.0f || v[0] > 200.0f || v[1] < 25.0f || v[1] > 200.0f) continue;
            if (rs_ue_help(var, val, readable)) return (volatile float *)val;
        }
    return 0;
}
static void rs_ue_hold(volatile float *val, float want) { if (val[0] != want) val[0] = want; }   // the game thread's float
typedef struct { int mode; uint32_t lo, hi, w, h, nset, pct, hold; uint16_t set[16]; } RsCmd;   // mode 0 off, 1 scan, 2 tag, 3 set, 4 pct, 5 ue
static const char *rs_num(const char *s, uint32_t *v)
{
    while (*s == ' ') s++;
    if (*s < '0' || *s > '9') return 0;
    for (*v = 0; *s >= '0' && *s <= '9'; s++) *v = *v * 10u + (uint32_t)(*s - '0');
    return s;
}
static void rs_parse(const char *s, RsCmd *c)
{
    memset(c, 0, sizeof(*c));
    c->hi = RS_MAX - 1u;
    if (!strncmp(s, "scan", 4)) c->mode = 1;
    else if (!strncmp(s, "tag", 3)) {
        c->mode = 2;
        const char *q = rs_num(s + 3, &c->lo);
        if (q) rs_num(q, &c->hi);
    } else if (!strncmp(s, "pct", 3)) {
        if (rs_num(s + 3, &c->pct) && c->pct >= 25u && c->pct <= 100u) c->mode = 4;
    } else if (!strncmp(s, "ue", 2) && (s[2] <= ' ')) {
        const char *q = rs_num(s + 2, &c->pct);
        if (!q) c->pct = 0;
        if (!c->pct || (c->pct >= 25u && c->pct <= 100u)) c->mode = 5;
        c->hold = c->mode == 5 && c->pct && !strncmp(q, " hold", 5);
    } else if (!strncmp(s, "set", 3)) {
        const char *q = s + 2;
        uint32_t v;
        do {
            q = rs_num(q + 1, &v);
            if (!q || c->nset >= 16u || v >= RS_MAX) return;
            c->set[c->nset++] = (uint16_t)v;
        } while (*q == ',');
        q = rs_num(q, &c->w);
        if (!q || *q != 'x' || !rs_num(q + 1, &c->h) || c->w < 640u || c->h < 360u || c->w > 1920u || c->h > 1080u) return;
        c->mode = 3;
    }
}
/* end rscale core */

static int vcfg_va_readable(uintptr_t va, size_t len);   // main.c, next to plugin_load
static RsList g_rs;
static RsCmd g_rs_cmd;
static RsUe g_rs_ue;
static int g_rs_ue_done;               // the image was searched for the variable
static volatile float *g_rs_ue_val;    // the variable, once the game has made it
static int g_rs_ue_read;               // this start goes by the code that reads the variable (rm_reader): nothing is held
static int g_rs_file;                  // LOG_DIR/render_scale was there at the start: it wins over the config key render_mode
static int g_rs_fd = -1;
static uint8_t g_rm_pct[5] = { 0, 83, 75, 67, 50 };   // r.ScreenPercentage for the config key render_mode (render_mode.h)
static void rm_choose(uintptr_t base);
static int rm_reader(const OrbisKernelModuleInfo *mi);
static void rm_not_written(void);
static void rm_io(void);
static int rm_live(void);
static int rm_ready(void);
static int rm_known(void);
static int rm_rate(const OrbisKernelModuleInfo *mi);
static int rm_ratio(const OrbisKernelModuleInfo *mi);
static float us_float(uint32_t pct);
static void rx_look(const uint8_t *lo, const uint8_t *hi, uintptr_t wlo, uintptr_t whi);   // ue_scale.h: one look for the code of every engine
static int rp_load(const OrbisKernelModuleInfo *mi, size_t len);
static void rp_save(int kind);
static int g_rp_kind;                  // what an earlier start has found in this executable (rp_load), 0 = searched anew
static void rs_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void rs_log(const char *fmt, ...)
{
    static char b[320];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(b, sizeof(b), fmt, ap);
    va_end(ap);
    if (g_rs_fd >= 0 && n > 0) sceKernelWrite(g_rs_fd, b, n < (int)sizeof(b) ? (size_t)n : sizeof(b) - 1u);
}
static int rs_flag(RsCmd *c)   // 0 = no flag file
{
    static char t[96];   // plugin_load first, then the io thread only
    int fd = sceKernelOpen(LOG_DIR "/render_scale", 0, 0);
    if (fd < 0) return 0;
    long n = (long)sceKernelRead(fd, t, sizeof(t) - 1u);
    sceKernelClose(fd);
    t[n > 0 ? n : 0] = 0;
    rs_parse(t, c);
    return 1;
}
// The first look of the start: the name in the constants, and the code of every engine; of Unreal 4 also the uses of the name and the
// writable addresses near them. What an earlier start has found in this executable is taken from its file instead.
static void rs_ue_boot(const OrbisKernelModuleInfo *mi)
{
    uint64_t t0 = sceKernelGetProcessTime();
    const uint8_t *text = (const uint8_t *)mi->segmentInfo[0].address;
    const size_t tlen = rs_readable((uintptr_t)text, mi->segmentInfo[0].size, vcfg_va_readable);
    uintptr_t wlo = 0, whi = 0, wend = 0;
    g_rs_ue_done = 1;
    for (uint32_t s = 1; s < mi->segmentCount && s < 4u; s++) {
        const uint8_t *lo = (const uint8_t *)mi->segmentInfo[s].address;
        size_t len = rs_readable((uintptr_t)lo, mi->segmentInfo[s].size, vcfg_va_readable);
        if (len <= 256u) continue;
        if (mi->segmentInfo[s].prot & 2) { wlo = (uintptr_t)lo; whi = wlo + len; wend = wlo + mi->segmentInfo[s].size; }
        else rs_ue_name(&g_rs_ue, lo, lo + len);
    }
    g_rp_kind = g_rs_file ? 0 : rp_load(mi, tlen);
    if (g_rp_kind) {
        rs_log("known places: kind %d, %u us\n", g_rp_kind, (unsigned)(sceKernelGetProcessTime() - t0));
        return;
    }
    rx_look(text, text + tlen, wlo, wend);
    const uint64_t t1 = sceKernelGetProcessTime();
    if (g_rs_ue.names && whi) rs_ue_uses(&g_rs_ue, text, text + tlen, wlo, whi);
    rs_log("one look %u us; unreal 4: %u names, %u uses, %u addresses near them, %u us\n", (unsigned)(t1 - t0), g_rs_ue.names, g_rs_ue.uses, g_rs_ue.n,
           (unsigned)(sceKernelGetProcessTime() - t1));
}
static int rs_image(OrbisKernelModuleInfo *mi)   // the game's own module
{
    static OrbisKernelModule list[256];
    size_t nm = 0;
    if (sceKernelGetModuleList(list, 256, &nm) != 0) nm = 0;
    for (size_t i = 0; i < nm && i < 256; i++) {
        memset(mi, 0, sizeof(*mi));
        mi->size = sizeof(*mi);
        if (sceKernelGetModuleInfo(list[i], mi) == 0 && !strcmp(mi->name, "eboot.bin")) return 1;
    }
    return 0;
}
// io thread, every pass; once a second: the start's verdict (render_mode.h), and Unreal 4: the percentage of the flag
// ("pct") or of the menu, held in the variable when the game has made it.
static void rs_io_tick(uint64_t now)
{
    static uint64_t next;
    static float own;   // the game's own value
    static uint32_t told;
    if (now < next) return;
    next = now + 1000000ull;
    rm_io();
    if (rm_live() || g_rs_ue_read) return;
    if (g_rs_file ? g_rs_cmd.mode != 4 : g_rs_cmd.mode != 0 || !rm_ready()) return;   // no Unreal 4 start
    RsCmd c;
    uint32_t pct = g_rs_file ? (rs_flag(&c) && (c.mode == 4 || c.hold) ? c.pct : 0u) : g_rm_pct[g_cfg.render_mode];
    if (!g_rs_ue_done && pct) {   // switched on in the running game
        static OrbisKernelModuleInfo mi;
        g_rs_ue_done = 1;
        if (rs_image(&mi)) rs_ue_boot(&mi);
    }
    if (!g_rs_ue.n || (!g_rs_ue_val && !pct)) return;
    if (!g_rs_ue_val) {
        g_rs_ue_val = rs_ue_value(&g_rs_ue, vcfg_va_readable);
        if (!g_rs_ue_val) return;
        own = g_rs_ue_val[0];
        lg("RSCALE: r.ScreenPercentage found, the game's own value %.1f\n", (double)own);
    }
    const int both = g_rs_cmd.hold;   // "ue 75 hold": the number the changed code has, for the render thread too
    float want = pct ? both ? us_float(pct) : (float)pct : own;
    const int other = told != pct + 1u;
#ifdef GV_HAS_SCENE_CHANGED
    if (other) gv_scene_changed();   // in front of the write: behind it the engine may throw the targets away that we still read
#endif
    rs_ue_hold(g_rs_ue_val, want);
    if (both) rs_ue_hold(g_rs_ue_val + 1, want);
    if (other) {
        told = pct + 1u;
        lg("RSCALE: r.ScreenPercentage held at %.1f\n", (double)want);
    }
}
// plugin_load, after the hooks: the flag file, else the config key render_mode
static void rs_boot(void)
{
    static char t[96];
    static OrbisKernelModuleInfo mi;
    g_rs_file = rs_flag(&g_rs_cmd);
    if (!g_rs_file && (g_cfg.render_mode <= 0 || (g_is_neo > 0 && !rm_known()))) return;
    if (g_rs_file && !g_rs_cmd.mode) { STAGE("RSCALE: " LOG_DIR "/render_scale not understood, nothing done"); return; }
    if (!rs_image(&mi)) { STAGE("RSCALE: no eboot.bin among the modules, nothing done"); return; }
    if (!g_rs_file) g_rs_cmd.mode = 1;   // the menu's mode: look first, rm_choose decides
    snprintf(t, sizeof(t), LOG_DIR "/rscale-%s.txt", g_title_id);
    g_rs_fd = sceKernelOpen(t, 0x601, 0666);
    uint64_t t0 = sceKernelGetProcessTime();
    uintptr_t base = (uintptr_t)mi.segmentInfo[0].address;
    if (g_rs_cmd.mode == 1 || g_rs_cmd.mode >= 4) rs_ue_boot(&mi);
    if (g_rs_cmd.mode == 5) return;   // us_boot goes on from here (ue_scale.h)
    if (!g_rs_file && g_rs_ue.n) {   // Unreal 4: the code that reads the percentage; none found: rs_io_tick holds the variable
        g_rs_cmd.mode = 0;
        g_rs_ue_read = rm_reader(&mi);
        if (g_rs_fd >= 0) { sceKernelClose(g_rs_fd); g_rs_fd = -1; }
        if (!g_rs_ue_read) STAGE("RENDER MODE: Unreal 4, r.ScreenPercentage %u from the running game", g_rm_pct[g_cfg.render_mode]);
        return;
    }
    if (!g_rs_file && (rm_rate(&mi) || rm_ratio(&mi))) {   // another engine that asks for its rate or ratio: no size in the game is touched
        g_rs_cmd.mode = 0;
        if (g_rs_fd >= 0) { sceKernelClose(g_rs_fd); g_rs_fd = -1; }
        return;
    }
    for (uint32_t s = 0; g_rs_cmd.mode < 4 && s < mi.segmentCount && s < 4u; s++) {
        const uint8_t *lo = (const uint8_t *)mi.segmentInfo[s].address;
        size_t len = mi.segmentInfo[s].size, done = 0;
        int prot = mi.segmentInfo[s].prot;
        uint32_t was = g_rs.n;
        uint64_t t1 = sceKernelGetProcessTime();
        if (s == 0 && g_rp_kind == RS_DATA) continue;   // the code: rp_load has the list. The small segments are read again
        for (g_rs_cur = 0; g_rs_cur < 2 && g_rs_full[g_rs_cur][0]; g_rs_cur++) {
        size_t can = rs_readable((uintptr_t)lo, len, vcfg_va_readable);
        if (can > 64u) done = rs_segment(&g_rs, lo, can, prot, (int)s);
        }
        g_rs_cur = 0;
        rs_log("segment %u +0x%llx size 0x%llx prot %d scanned 0x%llx in %u us, %u candidates\n", s,
               (unsigned long long)((uintptr_t)lo - base), (unsigned long long)len, prot, (unsigned long long)done,
               (unsigned)(sceKernelGetProcessTime() - t1), g_rs.n - was);
        if (s == 0) rp_save(RS_DATA);
    }
    if (!g_rs_file) rm_choose(base);
    uint32_t written = 0, refused = 0;
    for (uint32_t k = 0; k < g_rs.n; k++) {
        const RsCand *c = &g_rs.c[k];
        uint32_t w = 0, h = 0;
        if (g_rs_cmd.mode == 2 && k >= g_rs_cmd.lo && k <= g_rs_cmd.hi) rs_tag(k, &w, &h);
        for (uint32_t j = 0; g_rs_cmd.mode == 3 && j < g_rs_cmd.nset; j++)
            if (g_rs_cmd.set[j] == k) { w = g_rs_cmd.w; h = g_rs_cmd.h; }
        // the address as patch files write it: image base 0x400000
        rs_log("%3u %-6s seg %u w 0x%08llx h %+d %ux%u", k, rs_kind_name(c->kind), c->seg,
               (unsigned long long)(c->w - base + 0x400000u), (int)((intptr_t)c->h - (intptr_t)c->w), g_rs_full[c->full][0], c->h_val);
        const uint8_t *p = (const uint8_t *)c->w - 12;
        if ((uintptr_t)p >= (uintptr_t)mi.segmentInfo[c->seg & 3u].address) rs_log(" | %02x%02x%02x%02x %02x%02x%02x%02x %02x%02x%02x%02x", p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8], p[9], p[10], p[11]);
        if (w) {
            int ok = rs_write(c, w, h);
            written += (uint32_t)ok; refused += (uint32_t)!ok;
            rs_log(" | -> %ux%u%s", w, h, ok ? "" : " NOT written");
        }
        rs_log("\n");
    }
    rs_log("end: %u candidates, %u dropped, %u written, %u refused, %u us\n", g_rs.n, g_rs.dropped, written, refused,
           (unsigned)(sceKernelGetProcessTime() - t0));
    if (g_rs_fd >= 0) { sceKernelClose(g_rs_fd); g_rs_fd = -1; }
    STAGE("RSCALE: mode %d, %u candidates (%u dropped), %u written, %u refused, %u us -> rscale-%s.txt", g_rs_cmd.mode,
          g_rs.n, g_rs.dropped, written, refused, (unsigned)(sceKernelGetProcessTime() - t0), g_title_id);
    if (!g_rs_file && refused) rm_not_written();
}
// RegisterBuffers in a tag start: VideoOut refuses the odd sizes of the tags, so a tagged attribute names its candidate
// and is registered as 1920x1080. The picture may be skewed; the start goes on and the scanner sees the other tags.
static int g_rs_scanout = -1;   // the candidate that sizes the scan-out, -1 = none seen
static const VoAttr *rs_scanout_note(const VoAttr *attr, VoAttr *fixed)
{
    int k = attr ? rs_untag(attr->width, attr->height) : -1;
    if (k < 0 || (uint32_t)k >= g_rs.n) return attr;
    g_rs_scanout = k;
    lg("RSCALE: the scan-out is %ux%u pitch %u = candidate %d -> registered as 1920x1080\n", attr->width, attr->height,
       attr->pitchInPixel, k);
    *fixed = *attr;
    fixed->width = 1920u; fixed->height = 1080u; fixed->pitchInPixel = 1920u;
    return fixed;
}
