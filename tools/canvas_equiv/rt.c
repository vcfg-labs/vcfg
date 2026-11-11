/* CPU runtime for canvas kernels lowered from gfx700 IR (see cpuir.py).
 * Buffers live in one pool exactly as on the console (same offsets, same
 * aliasing). Every access is bounds-checked against the descriptor size;
 * an out-of-range access is counted, loads return 0 and stores are dropped
 * like the hardware. LDS is poisoned with NaN before every workgroup.
 * Built without a C runtime: no headers, no libc. */
typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;
typedef unsigned long long u64;

int _fltused = 0;
__declspec(dllexport) u8 *g_pool;
__declspec(dllexport) u64 g_pool_bytes;
__declspec(dllexport) u32 g_table[1024];
__declspec(dllexport) float norms[8192];
__declspec(dllexport) u64 g_oob, g_oob_first;   /* count, (base<<32)|offset of the first */
__declspec(dllexport) u64 g_loads, g_slds;

/* textures: id -> u16 RGBA frame (unorm) or float RGBA surface */
struct tex { void *p; u32 w, h, pitch, kind; };
static struct tex g_tex[16];
__declspec(dllexport) void rt_set_texture(u32 id, void *p, u32 w, u32 h, u32 pitch, u32 kind)
{ g_tex[id].p = p; g_tex[id].w = w; g_tex[id].h = h; g_tex[id].pitch = pitch; g_tex[id].kind = kind; }

static void oob(u32 base, u32 off)
{
    if (!g_oob) g_oob_first = ((u64)base << 32) | off;
    g_oob++;
}
static int ok(u32 base, u32 size, u32 off, u32 width)
{
    u64 end = (u64)off + width;
    if (end > size || (u64)base + end > g_pool_bytes) { oob(base, off); return 0; }
    return 1;
}
/* raw buffer: address = base + soffset + voffset; the whole access must lie in the descriptor */
__declspec(dllexport) u32 rt_ld16(u32 base, u32 size, u32 voff, u32 soff)
{
    u32 off = voff + soff; g_loads++;
    if (!ok(base, size, off, 2)) return 0;
    return *(u16 *)(g_pool + base + off);
}
__declspec(dllexport) u32 rt_ld32(u32 base, u32 size, u32 voff, u32 soff)
{
    u32 off = voff + soff; g_loads++;
    if (!ok(base, size, off, 4) || (off & 3)) return 0;
    return *(u32 *)(g_pool + base + off);
}
__declspec(dllexport) void rt_st16(u32 v, u32 base, u32 size, u32 voff, u32 soff)
{
    u32 off = voff + soff;
    if (!ok(base, size, off, 2)) return;
    *(u16 *)(g_pool + base + off) = (u16)v;
}
__declspec(dllexport) void rt_st32(u32 v, u32 base, u32 size, u32 voff, u32 soff)
{
    u32 off = voff + soff;
    if (!ok(base, size, off, 4) || (off & 3)) return;
    *(u32 *)(g_pool + base + off) = v;
}
/* bytes (F1q zidx: buffer_load_ubyte / buffer_store_byte) */
__declspec(dllexport) u32 rt_ld8(u32 base, u32 size, u32 voff, u32 soff)
{
    u32 off = voff + soff; g_loads++;
    if (!ok(base, size, off, 1)) return 0;
    return *(u8 *)(g_pool + base + off);
}
__declspec(dllexport) void rt_st8(u32 v, u32 base, u32 size, u32 voff, u32 soff)
{
    u32 off = voff + soff;
    if (!ok(base, size, off, 1)) return;
    *(u8 *)(g_pool + base + off) = (u8)v;
}
/* buffer atomic umax (lanes run one after another: plain read-modify-write), returns the old value */
__declspec(dllexport) u32 rt_atomax(u32 v, u32 base, u32 size, u32 voff, u32 soff)
{
    u32 off = voff + soff;
    if (!ok(base, size, off, 4) || (off & 3)) return 0;
    u32 *q = (u32 *)(g_pool + base + off), old = *q;
    if (v > old) *q = v;
    return old;
}
/* scalar buffer load: dword aligned (the hardware ignores the low two bits) */
__declspec(dllexport) u32 rt_sld(u32 base, u32 size, u32 off)
{
    g_slds++;
    if (off & 3) oob(base, off);
    off &= ~3u;
    if (!ok(base, size, off, 4)) return 0;
    return *(u32 *)(g_pool + base + off);
}

static float u16f(u16 v) { return (float)v * (1.0f / 65535.0f); }
static void fetch(u32 id, int x, int y, float *o)
{
    struct tex *t = &g_tex[id];
    if (!t->p || x < 0 || y < 0 || (u32)x >= t->w || (u32)y >= t->h) {
        oob(0xFFFF0000u | id, ((u32)y << 16) | ((u32)x & 0xFFFF));
        o[0] = o[1] = o[2] = o[3] = 0; return;
    }
    if (t->kind == 0) {
        u16 *p = (u16 *)t->p + ((u64)y * t->pitch + (u32)x) * 4;
        for (int i = 0; i < 4; i++) o[i] = u16f(p[i]);
    } else if (t->kind == 2) {      /* FP16 RGBA (pcnet logits) */
        __fp16 *p = (__fp16 *)t->p + ((u64)y * t->pitch + (u32)x) * 4;
        for (int i = 0; i < 4; i++) o[i] = (float)p[i];
    } else {
        float *p = (float *)t->p + ((u64)y * t->pitch + (u32)x) * 4;
        for (int i = 0; i < 4; i++) o[i] = p[i];
    }
}
__declspec(dllexport) void rt_img_load(u32 dmask, int x, int y, u32 id, float *out)
{
    float v[4]; fetch(id, x, y, v);
    for (int i = 0; i < 4; i++) out[i] = (dmask >> i & 1) ? v[i] : 0.0f;
}
static float floorf_(float x) { float t = (float)(int)x; return t > x ? t - 1.0f : t; }
__declspec(dllexport) void rt_img_sample(u32 dmask, float u, float v, u32 id, float *out)
{
    struct tex *t = &g_tex[id];
    float x = u * (float)t->w - 0.5f, y = v * (float)t->h - 0.5f;
    float fx = floorf_(x), fy = floorf_(y);
    float ax = x - fx, ay = y - fy;
    int x0 = (int)fx, y0 = (int)fy;
    float s[4][4];
    for (int k = 0; k < 4; k++) {
        int xx = x0 + (k & 1), yy = y0 + (k >> 1);
        if (xx < 0) xx = 0; if (yy < 0) yy = 0;
        if ((u32)xx >= t->w) xx = (int)t->w - 1; if ((u32)yy >= t->h) yy = (int)t->h - 1;
        fetch(id, xx, yy, s[k]);
    }
    for (int i = 0; i < 4; i++) {
        float a = s[0][i] + (s[1][i] - s[0][i]) * ax, b = s[2][i] + (s[3][i] - s[2][i]) * ax;
        out[i] = (dmask >> i & 1) ? a + (b - a) * ay : 0.0f;
    }
}
__declspec(dllexport) void rt_img_store(float a, float b, float c, float d, u32 dmask, int x, int y, u32 id)
{
    struct tex *t = &g_tex[id];
    if (!t->p || t->kind != 1 || x < 0 || y < 0 || (u32)x >= t->w || (u32)y >= t->h) { oob(0xFFFF0000u | id, 0); return; }
    float *p = (float *)t->p + ((u64)y * t->pitch + (u32)x) * 4;
    float v[4] = {a, b, c, d};
    for (int i = 0; i < 4; i++) if (dmask >> i & 1) p[i] = v[i];
}

/* exp2 for the lowered llvm.exp2.f32 (deterministic; old and new kernels share it) */
__declspec(dllexport) float exp2f(float x)
{
    if (x != x) return x;
    if (x > 128.0f) return 1.0f / 0.0f;
    if (x < -150.0f) return 0.0f;
    float fi = floorf_(x);
    float f = x - fi;
    int i = (int)fi;
    double r = 1.0, term = 1.0, lf = (double)f * 0.6931471805599453;
    for (int k = 1; k < 14; k++) { term *= lf / k; r += term; }
    double s = 1.0;
    if (i > 0) for (int k = 0; k < i; k++) s *= 2.0; else for (int k = 0; k < -i; k++) s *= 0.5;
    return (float)(r * s);
}
/* log2 for the lowered llvm.log2.f32 (pcnet lz): exponent + 2 atanh series in double, deterministic */
__declspec(dllexport) float log2f(float x)
{
    if (x != x || x < 0.0f) return 0.0f / 0.0f;
    if (x == 0.0f) return -1.0f / 0.0f;
    if (x > 3.4e38f) return x;
    union { float f; u32 u; } v = { x };
    int e = (int)((v.u >> 23) & 255u) - 127;
    if (e == -127) { v.f = x * 8388608.0f; e = (int)((v.u >> 23) & 255u) - 127 - 23; }
    v.u = (v.u & 0x007FFFFFu) | 0x3F800000u;          /* mantissa in [1, 2) */
    double m = v.f, t = (m - 1.0) / (m + 1.0), t2 = t * t, term = t, sum = 0.0;
    for (int k = 1; k < 40; k += 2) { sum += term / k; term *= t2; }
    return (float)((double)e + 2.0 * sum * 1.4426950408889634);
}
void *memset(void *d, int c, u64 n) { volatile u8 *p = d; while (n--) *p++ = (u8)c; return d; }
void *memcpy(void *d, const void *s, u64 n) { volatile u8 *p = d; const u8 *q = s; while (n--) *p++ = *q++; return d; }

/* ---- lanes: plain calls, or fibers when the kernel has barriers ---- */
typedef void (*kernel_t)(u32 *tbl, u32 gx, u32 gy, u32 tid);
typedef void *(__stdcall *ConvertThreadToFiber_t)(void *);
typedef int (__stdcall *ConvertFiberToThread_t)(void);
typedef void *(__stdcall *CreateFiber_t)(u64, void (__stdcall *)(void *), void *);
typedef void (__stdcall *SwitchToFiber_t)(void *);
typedef void (__stdcall *DeleteFiber_t)(void *);
static ConvertThreadToFiber_t pConvert; static ConvertFiberToThread_t pBack;
static CreateFiber_t pCreate; static SwitchToFiber_t pSwitch; static DeleteFiber_t pDelete;
__declspec(dllexport) void rt_fiber_api(void *a, void *b, void *c, void *d, void *e)
{ pConvert = a; pBack = b; pCreate = c; pSwitch = d; pDelete = e; }

enum { RUN = 0, BARRIER = 1, DONE = 2 };
static void *g_main, *g_fiber[64];
static volatile int g_state[64];
static int g_lane;
static kernel_t g_kernel; static u32 g_gx, g_gy;
__declspec(dllexport) u64 g_barriers;
static void __stdcall lane_proc(void *arg)
{
    u32 tid = (u32)(u64)arg;
    for (;;) {
        g_kernel(g_table, g_gx, g_gy, tid);
        g_state[tid] = DONE;
        pSwitch(g_main);
    }
}
__declspec(dllexport) void rt_barrier(void)
{
    g_barriers++;
    if (!g_main) return;           /* plain mode: a barrier in a lane-by-lane run is an error */
    g_state[g_lane] = BARRIER;
    pSwitch(g_main);
}
/* ds_swizzle_b32 (bit-mask mode only: offset bit 15 clear; and / or / xor masks inside each 32-lane half): every lane
   of the wave must take part (fiber mode); a lane that reads a lane which did not reach the same swizzle, or a quad
   pattern, counts as out of bounds (fail closed) */
static u32 g_xchg[64], g_swz_n[64];
__declspec(dllexport) u32 rt_swizzle(u32 v, u32 pat)
{
    if (!g_main || (pat & 0x8000u)) { g_oob++; return 0; }
    int me = g_lane;
    g_xchg[me] = v;
    u32 n = ++g_swz_n[me];
    rt_barrier();
    u32 j = (u32)me & 31u, src = ((u32)me & 32u) | ((((j & (pat & 31u)) | ((pat >> 5) & 31u)) ^ ((pat >> 10) & 31u)) & 31u);
    u32 r = g_xchg[src];
    if (g_swz_n[src] != n) g_oob++;
    rt_barrier();
    return r;
}
static u32 mxcsr_get(void) { u32 v; __asm__ volatile("stmxcsr %0" : "=m"(v)); return v; }
static void mxcsr_set(u32 v) { __asm__ volatile("ldmxcsr %0" : : "m"(v)); }

/* returns 0, or -1 when lanes disagree about a barrier */
__declspec(dllexport) int rt_run(kernel_t k, u32 ngx, u32 ngy, int fibers)
{
    u32 saved = mxcsr_get();
    mxcsr_set((saved & ~0x6000u) | 0x8040u);   /* FTZ + DAZ, round to nearest: gfx700 FLOAT_MODE 0xc0 */
    int status = 0;
    g_kernel = k;
    if (fibers) {
        g_main = pConvert(0);
        for (u32 i = 0; i < 64; i++) g_fiber[i] = pCreate(1 << 16, lane_proc, (void *)(u64)i);
    }
    u64 bar0 = g_barriers;
    for (u32 gy = 0; gy < ngy && !status; gy++)
        for (u32 gx = 0; gx < ngx && !status; gx++) {
            u32 nan = 0x7FC00001u;
            for (int i = 0; i < 8192; i++) ((u32 *)norms)[i] = nan;
            g_gx = gx; g_gy = gy;
            if (!fibers) {
                for (u32 t = 0; t < 64; t++) k(g_table, gx, gy, t);
                if (g_barriers != bar0) { status = -2; }
                continue;
            }
            for (int t = 0; t < 64; t++) g_state[t] = RUN;
            for (;;) {
                int running = 0, waiting = 0, done = 0;
                for (int t = 0; t < 64; t++) {
                    if (g_state[t] == RUN) { g_lane = t; pSwitch(g_fiber[t]); }
                }
                for (int t = 0; t < 64; t++) {
                    if (g_state[t] == BARRIER) waiting++;
                    else if (g_state[t] == DONE) done++;
                    else running++;
                }
                if (done == 64) break;
                if (running) { status = -1; break; }
                for (int t = 0; t < 64; t++) if (g_state[t] == BARRIER) g_state[t] = RUN;
            }
            if (status) break;
        }
    if (fibers) {
        /* fibers that never finished (status != 0) are abandoned with their stacks */
        for (u32 i = 0; i < 64; i++) if (!status) pDelete(g_fiber[i]);
        pBack(); g_main = 0;
    }
    mxcsr_set(saved);
    return status;
}
