// draw_guard.c - see draw_guard.h. Pure: no system call, no game memory touched outside g->map's answer and the header of a
// draw that is turned into a NOP. Built with -O2 like pm4scan.c.
#include "draw_guard.h"
#if defined(VCFG_DEV_REMOTE) && VCFG_DEV_REMOTE
#include <string.h>
#include <emmintrin.h>
#include <smmintrin.h>

enum { DGR_SCREEN = 0x00C, DGR_ZINFO = 0x010, DGR_SINFO = 0x011, DGR_ZW = 0x014, DGR_SW = 0x015, DGR_ZSIZE = 0x016,
       DGR_WOFF = 0x080, DGR_WIN = 0x081, DGR_TMASK = 0x08E, DGR_SMASK = 0x08F, DGR_GEN = 0x090, DGR_VSC = 0x094, DGR_VP = 0x10F,
       DGR_CCTL = 0x202, DGR_VTE = 0x206, DGR_VSOUT = 0x207, DGR_MODE0 = 0x292, DGR_CB0 = 0x318 };

// The registers the verdict needs, one bit each: the DGR_ list above, colour targets 0x318-0x38F whole. Most context writes are
// others and are passed over.
static const uint32_t DG_NEEDS[32] = {
    [0x000 >> 5] = 0x00733000u, [0x080 >> 5] = 0x0033C007u, [0x100 >> 5] = 0x00078000u, [0x200 >> 5] = 0x000000C4u, [0x280 >> 5] = 0x00040000u,
    [0x300 >> 5] = 0xFF000000u, [0x320 >> 5] = 0xFFFFFFFFu, [0x340 >> 5] = 0xFFFFFFFFu, [0x360 >> 5] = 0xFFFFFFFFu, [0x380 >> 5] = 0x0000FFFFu };
void dg_forget(dg_t *g) { memset(g->kn, 0, sizeof(g->kn)); memset(g->size, 0, sizeof(g->size)); g->dirty = 1; g->lost++; }
void dg_init(dg_t *g)
{
    const uint32_t *(*m)(uint64_t, uint32_t, int *, void *) = g->map;
    void *u = g->user;
    int act = g->act;
    memset(g, 0, sizeof(*g));
    g->map = m; g->user = u; g->act = act; g->dirty = 1;
}
void dg_flip(dg_t *g) { g->frame++; g->fdraw = 0; }

static inline void dg_regs(dg_t *g, uint32_t off, const uint32_t *v, uint32_t n)
{
    for (uint32_t i = 0; i < n; i++) {
        uint32_t r = off + i;
        if (r >= 0x400u) return;
        if (!((DG_NEEDS[r >> 5] >> (r & 31u)) & 1u) || (g->ctx[r] == v[i] && g->kn[r])) continue;
        g->ctx[r] = v[i]; g->kn[r] = 1; g->dirty = 1;
    }
}
static float dg_f(uint32_t u) { union { uint32_t u; float f; } x = { u }; return x.f; }

// The CIK opcodes, as pm4_known_op of pm4scan.c. Anything else, and a type 0 or 1 header (no recorded game uses them), is not a
// packet: the walk is out of step or the buffer holds the rest of an older frame. What follows in it cannot be trusted.
static int dg_known(uint32_t op)
{
    static const uint32_t k[8] = { 0xFFEF0000u, 0xFFBFF7FFu, 0xEF031FFFu, 0xFFDEEF7Bu, 0x30007FFFu, 0x000000FFu, 0x00000000u, 0x00000000u };
    return (k[op >> 5] >> (op & 31u)) & 1u;
}
// One scissor: right and bottom edge, and empty ones. Unknown: does not limit.
static void dg_scissor(const dg_t *g, uint32_t tl, uint32_t *x0, uint32_t *y0, uint32_t *x1, uint32_t *y1)
{
    if (!g->kn[tl + 1u]) return;
    uint32_t a = g->kn[tl] ? g->ctx[tl] : 0u, b = g->ctx[tl + 1u];
    uint32_t l = a & 0x7FFFu, t = (a >> 16) & 0x7FFFu, r = b & 0x7FFFu, m = (b >> 16) & 0x7FFFu;
    if (l > *x0) *x0 = l;
    if (t > *y0) *y0 = t;
    if (r < *x1) *x1 = r;
    if (m < *y1) *y1 = m;
}
static int dg_past(dg_t *g, uint32_t slot, uint64_t base, uint32_t pitch, uint32_t rows, uint32_t info)
{
    dg_ev_t *e = &g->cur;
    if (e->w <= pitch && e->h <= rows) return 0;
    e->slot = slot; e->base = base; e->pitch = pitch; e->rows = rows; e->info = info;
    return 1;
}
// The state as it is now: 0 = fits, 1 = past the end of a target (g->cur), 2 = not judged, 3 = writes nothing we compare
static int dg_judge(dg_t *g)
{
    const uint32_t *c = g->ctx;
    const uint8_t *k = g->kn;
    uint32_t mask = 0, zf = c[DGR_ZINFO] & 3u, sf = c[DGR_SINFO] & 1u;
    if (!k[DGR_TMASK] || !k[DGR_CCTL] || !k[DGR_ZINFO]) return 2;
    if ((c[DGR_CCTL] >> 4) & 7u) mask = c[DGR_TMASK] & (k[DGR_SMASK] ? c[DGR_SMASK] : ~0u);
    // Bound is enough, tested or not: no recorded game leaves a smaller depth target bound under a draw, and the pass that hung
    // CUSA00411 is a clear. Colour targets do stay bound unwritten, there the mask decides
    int depth = zf || sf, unknown = 0;
    if (depth && (!k[DGR_ZSIZE] || !k[zf ? DGR_ZW : DGR_SW])) { depth = 0; unknown = 1; }
    if (depth && !c[zf ? DGR_ZW : DGR_SW]) depth = 0;
    if (!mask && !depth) return unknown ? 2 : 3;
    // the area: viewport 0 (vertices in window coordinates: the scissors alone), nothing shifted
    if ((k[DGR_WOFF] && c[DGR_WOFF]) || (k[DGR_VSOUT] && (c[DGR_VSOUT] & (1u << 19)))) return 2;
    if (!k[DGR_VTE]) return 2;
    float vx = 16384.0f, vy = 16384.0f;
    if ((c[DGR_VTE] & 0xFu) == 0xFu) {
        if (!k[DGR_VP] || !k[DGR_VP + 1] || !k[DGR_VP + 2] || !k[DGR_VP + 3]) return 2;
        float xs = dg_f(c[DGR_VP]), ys = dg_f(c[DGR_VP + 2]);
        vx = dg_f(c[DGR_VP + 1]) + (xs < 0.0f ? -xs : xs); vy = dg_f(c[DGR_VP + 3]) + (ys < 0.0f ? -ys : ys);
        if (!(vx > 0.0f && vx < 32768.0f && vy > 0.0f && vy < 32768.0f)) return 2;
    }
    uint32_t x0 = 0, y0 = 0, x1 = (uint32_t)(vx + 0.499f), y1 = (uint32_t)(vy + 0.499f);   // a pixel is hit at its centre
    dg_scissor(g, DGR_SCREEN, &x0, &y0, &x1, &y1);
    dg_scissor(g, DGR_WIN, &x0, &y0, &x1, &y1);
    dg_scissor(g, DGR_GEN, &x0, &y0, &x1, &y1);
    if (!k[DGR_MODE0] || (c[DGR_MODE0] & 2u)) dg_scissor(g, DGR_VSC, &x0, &y0, &x1, &y1);
    if ((c[DGR_VTE] & 0xFu) != 0xFu && (x1 >= 16384u || y1 >= 16384u)) return 2;           // no scissor says where it ends
    if (x0 >= x1 || y0 >= y1) return 3;                                                   // nothing is drawn
    dg_ev_t *e = &g->cur;
    e->w = x1; e->h = y1; e->other_w = e->other_h = 0;
    uint32_t zp = ((c[DGR_ZSIZE] & 0x7FFu) + 1u) * 8u, zh = (((c[DGR_ZSIZE] >> 11) & 0x7FFu) + 1u) * 8u, cp0 = 0, ch0 = 0;
    int over = 0;
    for (uint32_t i = 0; i < 8u && !over; i++) {
        if (!((mask >> (4u * i)) & 0xFu)) continue;
        uint32_t r = DGR_CB0 + 15u * i;
        if (!k[r] || !k[r + 1u] || !k[r + 2u] || !k[r + 4u]) { unknown = 1; continue; }
        if (!((c[r + 4u] >> 2) & 0x1Fu) || !c[r]) continue;                                // no format or no address: not bound
        uint32_t p = ((c[r + 1u] & 0x7FFu) + 1u) * 8u, h = (uint32_t)(((uint64_t)(c[r + 2u] & 0x3FFFFFu) + 1u) * 64u / p);
        // SLICE only places the next slice, a one-slice target may carry any value (CUSA00093: pitch 2048, slice of 1920x1088, and
        // it runs). The size the game's library noted next to the registers counts too
        if ((g->size[i] >> 16) > h && (g->size[i] & 0xFFFFu) <= p) h = ((g->size[i] >> 16) + 7u) & ~7u;
        if (!cp0) { cp0 = p; ch0 = h; }
        over = dg_past(g, i, (uint64_t)c[r] << 8, p, h, c[r + 4u]);
        if (over && depth) { e->other_w = zp; e->other_h = zh; }
    }
    if (!over && depth) {
        over = dg_past(g, 8u, (uint64_t)c[zf ? DGR_ZW : DGR_SW] << 8, zp, zh, c[DGR_ZINFO]);
        if (over) { e->other_w = cp0; e->other_h = ch0; }
    }
    return over ? 1 : unknown ? 2 : 0;
}

static void dg_mark(dg_t *g, char *o)
{
    o[0] = 0;
    if (!g->mark_at || !g->mark_n) return;
    int wr;
    const char *s = (const char *)g->map(g->mark_at, g->mark_n, &wr, g->user);
    uint32_t i = 0;
    for (; s && i < g->mark_n * 4u && i + 1u < DG_TEXT && s[i]; i++) o[i] = s[i] >= 32 && s[i] < 127 ? s[i] : '?';
    o[i] = 0;
}
static void dg_draw(dg_t *g, uint32_t op, uint64_t at, const uint32_t *p, int wr)
{
    g->draws++; g->fdraw++;
    if (g->dirty) { g->last = dg_judge(g); g->dirty = 0; }
    if (g->last == 0) { g->judged++; return; }
    if (g->last == 2) { g->unknown++; return; }
    if (g->last == 3) { g->no_area++; return; }
    g->judged++; g->over++;
    int cut = 0;
    if (g->act) {
        cut = wr ? 1 : -1;
        if (wr) {   // same length, no predicate; the CP skips the body
            uint32_t h = *p;
            __atomic_store_n((uint32_t *)(uintptr_t)p, (h & 0xFFFF0000u) | 0x1000u, __ATOMIC_RELEASE);
            _mm_sfence();                                                                  // out of the write-combining buffers, before the submit
            g->cut++;
        }
    }
    for (uint32_t i = 0; i < g->n_ev; i++) {
        dg_ev_t *e = &g->ev[i];
        if (e->base == g->cur.base && e->slot == g->cur.slot && e->pitch == g->cur.pitch && e->rows == g->cur.rows) {
            e->hits++;                                                                     // one record per target, the largest area kept
            if (g->cur.w > e->max_w) e->max_w = g->cur.w;
            if (g->cur.h > e->max_h) e->max_h = g->cur.h;
            return;
        }
    }
    if (g->n_ev >= DG_EV_N) return;
    dg_ev_t *e = &g->ev[g->n_ev];
    *e = g->cur;
    e->head = at; e->draw = g->fdraw; e->frame = g->frame; e->hits = 1; e->op = op; e->ps = g->ps; e->cut = cut; e->max_w = e->w; e->max_h = e->h;
    dg_mark(g, e->mark);
    __atomic_store_n(&g->n_ev, g->n_ev + 1u, __ATOMIC_RELEASE);
}

// Copy with streaming loads: 64 bytes a bus read on write-combined memory, a plain copy elsewhere. Returns where src[0] is
__attribute__((target("sse4.1")))
static const uint32_t *dg_fetch(uint32_t *win, const uint32_t *src, uint32_t n)
{
    uint32_t skip = (uint32_t)(((uintptr_t)src & 15u) / 4u), k = (skip + n + 3u) / 4u;    // whole 16 byte units, inside the pages of src
    const uint8_t *s = (const uint8_t *)(src - skip);
    __m128i *d = (__m128i *)(void *)win;
    for (uint32_t i = 0; i < k; i++) _mm_store_si128(d + i, _mm_stream_load_si128((__m128i *)(uintptr_t)(s + i * 16u)));
    return win + skip;
}

// How many lists a top-level buffer calls: counted again at the flip, more than at the submit = the game fills it in afterwards
uint32_t dg_calls(dg_t *g, uint64_t dcb, uint32_t ndw)
{
    int wr;
    uint32_t c = 0;
    const uint32_t *p = dcb & 3u ? NULL : g->map(dcb, ndw, &wr, g->user);
    for (uint32_t i = 0; p && i < ndw;) {
        uint32_t h = p[i], op = (h >> 8) & 0xFFu, n = ((h >> 16) & 0x3FFFu) + 2u;
        if ((h >> 30) == 2u) { i++; continue; }
        if (op == 0x10u && n == 0x4001u) n = 1u;
        if ((h >> 30) != 3u || !dg_known(op) || n > ndw - i) break;
        c += op == 0x3Fu;
        i += n;
    }
    return c;
}

typedef struct { uint64_t a; const uint32_t *p; uint32_t at, n; int wr; } dg_lv_t;

void dg_walk(dg_t *g, uint64_t dcb, uint32_t ndw)
{
    dg_lv_t st[DG_DEPTH + 1], v;               // v: the list being read; st[0..d-1]: where its callers go on
    uint32_t *win = g->win + (4u - (((uintptr_t)g->win & 15u) / 4u)) % 4u;
    uint32_t cb = 0, ib_n = 0, np = 0;
    uint64_t ring = 0;                         // a chain that comes back to this one runs in a circle
    int d = 0;
    if (!dcb || !ndw) return;
    v.a = dcb; v.at = 0; v.n = ndw; v.wr = 0;
    v.p = (dcb & 3u) ? NULL : g->map(dcb, ndw, &v.wr, g->user);
    if (!v.p) { g->unread++; dg_forget(g); return; }
    const uint32_t *q = NULL, *e = NULL;       // the next packet and the end of what is in the window
    for (;;) {
        uint32_t left = v.n - v.at;
        if (!left) {
            g->dwords += v.n;
            if (!d) break;
            v = st[--d]; q = e = NULL;
            continue;
        }
        if (q >= e) {
refill:;
            uint32_t k = left < DG_WIN ? left : DG_WIN;
            q = dg_fetch(win, v.p + v.at, k); e = q + k;
        }
        uint32_t h = q[0], n = ((h >> 16) & 0x3FFFu) + 2u, op = (h >> 8) & 0xFFu;
        if ((h >> 30) != 3u) {
            if ((h >> 30) == 2u) { v.at++; q++; continue; }                                // filler
            goto lost;
        }
        uint32_t nd = op == 0x10u ? 2u : n;                                                // of a NOP only the first word of the body is read
        if (nd > (uint32_t)(e - q) && nd <= DG_WIN && nd <= left) goto refill;
        const uint32_t *b = q + 1;
        uint32_t nb = n - 1u, cbw = cb;                                                    // cbw: the packet before set colour target cbw - 1
        np++; cb = 0;
        if (op == 0x69u) {                                                                 // SET_CONTEXT_REG
            if (n > left) goto lost;
            uint32_t off = b[0] & 0xFFFFu;
            if (nb < 2u) goto next;
            dg_regs(g, off, n <= DG_WIN ? b + 1 : v.p + v.at + 2u, nb - 1u);
            if (nb >= 6u && off >= DGR_CB0 && off < DGR_CB0 + 8u * 15u && (off - DGR_CB0) % 15u == 0) {
                cb = (off - DGR_CB0) / 15u + 1u;
                if (g->size[cb - 1u]) { g->size[cb - 1u] = 0; g->dirty = 1; }
            }
            goto next;
        }
        if (op == 0x10u) {
            if (n == 0x4001u) n = 1u;                                                      // a NOP of one dword
            if (n > left) goto lost;
            if (n >= 2u) {
                uint32_t t = b[0], first = t == 0x68750001u ? 2u : t == 0x6875000Eu ? 3u : 0u;
                if (cbw && n == 2u) { g->size[cbw - 1u] = t; g->dirty = 1; }               // the target's size, height << 16 | width
                else if (n > first && first) { g->mark_at = v.a + (uint64_t)(v.at + first) * 4u; g->mark_n = n - first < 12u ? n - first : 12u; }
            }
            goto next;
        }
        if (n > left || !dg_known(op)) goto lost;
        switch (op) {
        case 0x76: {                                                                      // SET_SH_REG: the pixel shader, for the record
            uint32_t off = b[0] & 0xFFFFu;
            if (off <= 8u && off + nb - 1u > 8u && n <= DG_WIN) g->ps = b[1u + 8u - off];
            break;
        }
        case 0x12: dg_forget(g); break;                                                   // CLEAR_STATE
        case 0x61: case 0x73: g->loads++; dg_forget(g); break;                            // LOAD_CONTEXT_REG, SET_CONTEXT_REG_INDIRECT
        case 0x24: case 0x25: case 0x27: case 0x2C: case 0x2D: case 0x2E: case 0x30: case 0x35: case 0x38: case 0x9C: case 0x9D:
            dg_draw(g, op, v.a + (uint64_t)v.at * 4u, v.p + v.at, v.wr);
            break;
        case 0x8D: g->odd_draws++; break;                                                 // DISPATCH_DRAW: not judged
        case 0x15: case 0x16: g->dispatches++; break;
        case 0x3F: {                                                                      // INDIRECT_BUFFER
            if (nb < 3u) break;
            uint64_t a = (uint64_t)(b[0] & ~3u) | ((uint64_t)(b[1] & 0xFFFFu) << 32);
            uint32_t sz = b[2] & 0xFFFFFu, chain = (b[2] >> 20) & 1u;
            int wr = 0, loop = a == v.a || a == ring;
            if (!sz) break;
            g->ibs++;
            for (int i = 0; i < d; i++) loop |= st[i].a == a;
            if (!(ib_n & (ib_n + 1u))) ring = a;                                           // moved at 1, 3, 7, .. so any circle is met
            const uint32_t *p = loop || ++ib_n > 4096u || (!chain && d >= DG_DEPTH) ? NULL : g->map(a, sz, &wr, g->user);
            if (!p) {
                g->unread++; dg_forget(g);
                if (chain) { v.n = v.at + n; }                                             // nothing behind a chain is run
                break;
            }
            g->dwords += chain ? v.at + n : 0u;
            v.at += n;
            if (!chain) st[d++] = v;
            v.a = a; v.p = p; v.at = 0; v.n = sz; v.wr = wr;
            q = e = NULL;
            continue;
        }
        default: break;
        }
next:
        v.at += n;
        q = n < (uint32_t)(e - q) ? q + n : e;
        continue;
lost:   // not a packet: the rest of this list is not read
        g->bad++; dg_forget(g);
        v.n = v.at; q = e = NULL;
    }
    g->packets += np;
}
#endif
