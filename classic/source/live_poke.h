// LIVE POKE (feat120, dev builds only): hold a few numbers in the data of the running game (a quality rate, the limits of
// its dynamic resolution), to see whether it takes another value without a new start. No code is changed or called.
// Switch: LOG_DIR/live_poke, looked at every second while the game runs. A text counts once it was read twice the same (an
// upload may be half done). No file or an empty one: every value is put back. One entry a line or between ';', at most 8:
//   <address> [<offset> ...] <f|u> <new|?> <lo>..<hi>
//   49d1478 139d0 1c f 0.6667 0.5..1; 3e57cbc u 1280 640..1920
// address: hex, as patch files write it (image base 0x400000). An offset (hex, a lone f is the type: write 0f): the 8 bytes at
// the place so far are a pointer, the offset is added to it. f = float, u = uint32. lo..hi (new inside it): what the game's
// value may be; with another one there this is not the place, and nothing is written. '?' instead of new: only look, a line
// for every change. The way is walked again every second, so an object that was made anew is found again.
#pragma once
/* live poke core (tools/tests/test_live_poke.py compiles this block and the one of poke.h on the PC) */
#define LPK_MAX 8
#define LPK_STEPS 6
typedef struct { uint64_t at; uint32_t off[LPK_STEPS], n; char kind; int look; double now, lo, hi; } LpkOne;
typedef struct {
    LpkOne e;
    uintptr_t a;           // where the way ended last time
    uint32_t own, set;     // the game's value there, the one written last (looking: the one seen last)
    int have, told;        // own and set are valid; what the log has said already (bit = 1 << LPK_*)
} LpkPlace;
enum { LPK_SAME, LPK_WROTE, LPK_AGAIN, LPK_SEEN, LPK_RANGE, LPK_WAY };   // nothing new; written; the game had overwritten it; looking: a new value; refused; no way

static int lpk_hex(const char **s, uint64_t *v)
{
    int n = 0;
    while (**s == ' ') (*s)++;
    for (*v = 0; pk_nib(**s) >= 0 && n < 9; (*s)++, n++) *v = *v << 4 | (uint64_t)pk_nib(**s);
    return n >= 1 && n <= 8;
}
static int lpk_num(const char **s, double *v)
{
    const char *p = *s;
    while (*p == ' ') p++;
    const int neg = *p == '-';
    p += neg;
    if (*p < '0' || *p > '9') return 0;
    for (*v = 0; *p >= '0' && *p <= '9'; p++) *v = *v * 10.0 + (*p - '0');
    if (*p == '.' && p[1] >= '0' && p[1] <= '9') {   // "0.5..1": the second point is not a part of it
        double k = 0.1;
        for (p++; *p >= '0' && *p <= '9'; p++, k /= 10.0) *v += k * (*p - '0');
    }
    if (neg) *v = -*v;
    *s = p;
    return 1;
}
static int lpk_parse(const char *s, LpkOne *p)   // the number of entries, -1 = not understood
{
    int n = 0;
    for (;;) {
        while (*s == ' ' || *s == ';' || *s == '\n' || *s == '\r') s++;
        if (!*s) return n;
        if (n >= LPK_MAX) return -1;
        LpkOne *e = &p[n++];
        uint64_t v;
        memset(e, 0, sizeof(*e));
        if (!lpk_hex(&s, &e->at) || e->at < 0x400000u) return -1;
        for (;;) {
            if (*s != ' ') return -1;
            while (*s == ' ') s++;
            if ((*s == 'f' || *s == 'u') && s[1] == ' ') { e->kind = *s++; break; }
            if (e->n >= LPK_STEPS || !lpk_hex(&s, &v)) return -1;
            e->off[e->n++] = (uint32_t)v;
        }
        while (*s == ' ') s++;
        if (*s == '?') { e->look = 1; s++; }
        else if (!lpk_num(&s, &e->now)) return -1;
        if (*s != ' ' || !lpk_num(&s, &e->lo) || s[0] != '.' || s[1] != '.') return -1;
        s += 2;
        if (!lpk_num(&s, &e->hi) || (!e->look && !(e->now >= e->lo && e->now <= e->hi))) return -1;
        if (e->kind == 'u' && (e->now < 0 || e->now > 4294967295.0 || e->now != (double)(uint32_t)e->now)) return -1;
        while (*s == ' ' || *s == '\r') s++;
        if (*s && *s != ';' && *s != '\n') return -1;
    }
}
static uint32_t lpk_bits(char kind, double v)
{
    const float f = (float)v;
    uint32_t u = 0;
    if (kind == 'u') return (uint32_t)v;
    memcpy(&u, &f, 4);
    return u;
}
static double lpk_val(char kind, uint32_t u)
{
    float f;
    memcpy(&f, &u, 4);
    return kind == 'u' ? (double)u : (double)f;
}
static int lpk_in(const LpkOne *e, double v)   // the limits as the game would store them: 0.7 in the text is its 0.7
{
    return e->kind == 'u' ? v >= e->lo && v <= e->hi : v >= (double)(float)e->lo && v <= (double)(float)e->hi;
}
// The address of the value, 0 = no way: *step = the pointer (from 0) that cannot be read, n = the place itself. rights: 1 read, 2 write.
static uintptr_t lpk_walk(const LpkOne *e, uintptr_t base, int (*rights)(uintptr_t va, size_t len), uint32_t *step)
{
    uintptr_t a = base + (uintptr_t)e->at - 0x400000u, p;
    for (*step = 0; *step < e->n; (*step)++) {
        if ((a & 7u) || !(rights(a, 8) & 1)) return 0;
        memcpy(&p, (const void *)a, 8);
        a = p + e->off[*step];
    }
    const int need = e->look ? 1 : 3;
    return !(a & 3u) && (rights(a, 4) & need) == need ? a : 0;
}
// One look at a place. *was = the value found there.
static int lpk_step(LpkPlace *p, uintptr_t base, int (*rights)(uintptr_t va, size_t len), uint32_t *was, uint32_t *step)
{
    const uintptr_t a = lpk_walk(&p->e, base, rights, step);
    if (!a) return LPK_WAY;
    if (a != p->a) { p->a = a; p->have = 0; }   // another object: it has a value of its own
    const uint32_t cur = *was = __atomic_load_n((const uint32_t *)a, __ATOMIC_RELAXED);
    const int ours = p->have && cur == p->set, had = p->have;
    const double v = lpk_val(p->e.kind, cur);
    if (p->e.look) {
        p->have = 1; p->set = cur;
        return ours ? LPK_SAME : LPK_SEEN;
    }
    const uint32_t want = lpk_bits(p->e.kind, p->e.now);
    if (ours && want == cur) return LPK_SAME;
    if (!ours && !lpk_in(&p->e, v)) return LPK_RANGE;   // also what is no number at all
    if (!had) p->own = cur;
    p->have = 1; p->set = want;
    __atomic_store_n((uint32_t *)a, want, __ATOMIC_RELAXED);
    return had && !ours ? LPK_AGAIN : LPK_WROTE;
}
static int lpk_back(const LpkPlace *p, uintptr_t base, int (*rights)(uintptr_t va, size_t len))   // 1 = the game's value is there again
{
    uint32_t step;
    if (p->e.look || !p->have || lpk_walk(&p->e, base, rights, &step) != p->a) return 0;
    if (__atomic_load_n((const uint32_t *)p->a, __ATOMIC_RELAXED) != p->set) return 0;   // the game has written its own
    __atomic_store_n((uint32_t *)p->a, p->own, __ATOMIC_RELAXED);
    return 1;
}
static int lpk_same_place(const LpkOne *x, const LpkOne *y)
{
    return x->at == y->at && x->n == y->n && x->kind == y->kind && x->look == y->look && !memcmp(x->off, y->off, sizeof(x->off));
}
/* end live poke core */

static int lpk_rights(uintptr_t va, size_t len)
{
    OrbisKernelVirtualQueryInfo vq;
    memset(&vq, 0, sizeof(vq));
    if (va < 0x10000u || sceKernelVirtualQuery((const void *)va, 0, &vq, sizeof(vq)) != 0 || (uintptr_t)vq.unk02 < va + len) return 0;
    return (int)vq.unk04 & 3;
}
static LpkPlace g_lpk[LPK_MAX];
static int g_lpk_n;
static void lpk_say(int i, int what, uint32_t was, uint32_t step)
{
    LpkPlace *p = &g_lpk[i];
    const int d = p->e.kind == 'f' ? 4 : 0;
    if (what == LPK_SAME || (what >= LPK_RANGE || what == LPK_AGAIN ? p->told >> what & 1 : 0)) return;
    p->told |= 1 << what;
    const double v = lpk_val(p->e.kind, was);
    if (what == LPK_WAY) lg("LPOKE %d: no way, %s %u cannot be %s now\n", i, step < p->e.n ? "pointer" : "the value behind pointer", step, step < p->e.n || p->e.look ? "read" : "written");
    else if (what == LPK_RANGE) lg("LPOKE %d: %.*f at %llx is not in %.*f..%.*f, nothing written\n", i, d, v, (unsigned long long)p->a, d, p->e.lo, d, p->e.hi);
    else if (what == LPK_SEEN) lg("LPOKE %d: %llx is %.*f\n", i, (unsigned long long)p->a, d, v);
    else lg("LPOKE %d: %llx %.*f -> %.*f%s\n", i, (unsigned long long)p->a, d, v, d, p->e.now, what == LPK_AGAIN ? " (the game had overwritten it; held from here on without a line)" : "");
}
static void lpk_take(const char *t, uintptr_t base)   // a new text: what is no longer in it goes back
{
    static LpkOne in[LPK_MAX];
    static LpkPlace was[LPK_MAX];
    const int n = lpk_parse(t, in), had = g_lpk_n;
    if (n < 0) { lg("LPOKE: not understood, the list before stays\n"); return; }
    memcpy(was, g_lpk, sizeof(was));
    memset(g_lpk, 0, sizeof(g_lpk));
    g_lpk_n = n;
    for (int i = 0; i < n; i++) g_lpk[i].e = in[i];
    for (int k = 0; k < had; k++) {
        int i = 0;
        while (i < n && !lpk_same_place(&was[k].e, &in[i])) i++;
        if (i < n) { g_lpk[i] = was[k]; g_lpk[i].e = in[i]; g_lpk[i].told = 0; }
        else if (lpk_back(&was[k], base, lpk_rights)) lg("LPOKE: %llx put back to %.4f\n", (unsigned long long)was[k].a, lpk_val(was[k].e.kind, was[k].own));
    }
    lg("LPOKE: %d places\n", n);
}
static void lpk_io(uint64_t now)   // io thread
{
    static char t[600], last[600], used[600];
    static OrbisKernelModuleInfo mi;
    static uint64_t next;
    static uintptr_t base;
    if (now < next) return;
    next = now + 1000000ull;
    int fd = sceKernelOpen(LOG_DIR "/live_poke", 0, 0);
    long got = fd < 0 ? 0 : (long)sceKernelRead(fd, t, sizeof(t) - 1u);
    if (fd >= 0) sceKernelClose(fd);
    t[got > 0 ? got : 0] = 0;
    if (!t[0] && !used[0] && !last[0]) return;
    const int twice = !strcmp(t, last);
    memcpy(last, t, sizeof(last));
    if (!base && !(base = rs_image(&mi) ? (uintptr_t)mi.segmentInfo[0].address : 0)) return;
    if (twice && strcmp(t, used)) { memcpy(used, t, sizeof(used)); lpk_take(t, base); }
    for (int i = 0; i < g_lpk_n; i++) {
        uint32_t was = 0, step = 0;
        const int what = lpk_step(&g_lpk[i], base, lpk_rights, &was, &step);
        lpk_say(i, what, was, step);
    }
}
