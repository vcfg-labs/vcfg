// NEOMAP (feat120 CAP2, experiment): "is this a Pro?" answered with yes at ONE place of the game. Some games limit
// themselves to 30 on the base console only and run free on a Pro, on a path of their own developers with a variable
// frame time. Told "Pro" everywhere they would also take the Pro's sizes, memory and shader choices, which a base console
// cannot serve; so every other place, and this plugin, keep the truth.
// Off by default, both read once in plugin_load (the game has not run yet):
//   LOG_DIR/neomap            census: every place of the game's code that asks, with the 48 bytes behind it, into the boot
//                             log; then the places that did ask in the running game, how often, and first at which frame
//   LOG_DIR/uncap "neo <k>"   (or "neo <k>,<k>") the places with these numbers get a yes. Nothing on a real Pro
// The numbers come from the image, not from the run, so they are the same in every start: the calls of the function by
// address; then, for a call whose function only hands the answer on, the callers of that function by address.
// The place itself is changed: the call becomes "mov eax, <answer>" of the same length. No hook is needed for that. The
// census puts its counter into the import slot of the game, so calls of the system and of this plugin do not pass it.
#pragma once
/* neomap core (pure: tools/tests/test_neomap.py compiles it on the PC, behind the cores of render_scale.h and game_imports.h) */
#define NEO_MAX 96
enum { NEO_CALL = 1,   // e8: 5 bytes
       NEO_CALLM,      // ff 15: 6 bytes
       NEO_TAIL,       // e9: the last thing its function does
       NEO_REF };      // the address is taken, or a conditional jump: listed, cannot be answered here
typedef struct {
    uintptr_t at;       // the first byte of the instruction
    uint8_t fn;         // which question (k_neo_fn)
    uint8_t kind, yes;  // yes = what "this is a Pro" is here: 0 when the function in between turns the answer round
    int16_t via;        // the place whose function this one calls, -1 = it asks the system itself
} NeoSite;
typedef struct { NeoSite s[NEO_MAX]; uint32_t n, dropped; } NeoMap;

static void neo_add(NeoMap *m, uint32_t from, uintptr_t at, int fn, int kind, int yes, int via)   // sorted by address from number from on
{
    uint32_t i = m->n;
    if (m->n >= NEO_MAX) { m->dropped++; return; }
    while (i > from && m->s[i - 1u].at > at) { m->s[i] = m->s[i - 1u]; i--; }
    if (i > from && m->s[i - 1u].at == at) { memmove(&m->s[i], &m->s[i + 1u], (m->n - i) * sizeof(NeoSite)); return; }
    m->s[i] = (NeoSite){ at, (uint8_t)fn, (uint8_t)kind, (uint8_t)yes, (int16_t)via };
    m->n++;
}
static size_t neo_len(int kind) { return kind == NEO_CALLM ? 6u : 5u; }
// Behind the call of a function that asks and returns the answer, as it is or as a bool. -1 = it does something else with
// it; else what its caller gets on a Pro. p has 48 readable bytes.
static int neo_returns(const uint8_t *p)
{
    int yes = 1, one = p[0] == 0x83u && p[1] == 0xF8u && p[2] == 1u;                   // cmp eax, 1
    if (one || (p[0] == 0x85u && p[1] == 0xC0u)) {                                     // test eax, eax
        p += one ? 3 : 2;
        if (p[0] != 0x0Fu || (p[1] & 0xFEu) != 0x94u || p[2] != 0xC0u) return -1;      // sete al, setne al
        yes = (p[1] == 0x95u) != one;
        p += 3;
        if (p[0] == 0x0Fu && p[1] == 0xB6u && p[2] == 0xC0u) p += 3;                   // movzx eax, al
    }
    for (int i = 0; i < 9; i++) {
        if (*p == 0xC3u) return yes;
        if ((*p & 0xF8u) == 0x58u) p++;                                                // pop
        else if (*p == 0x41u && (p[1] & 0xF8u) == 0x58u) p += 2;
        else if (*p == 0x48u && p[1] == 0x83u && p[2] == 0xC4u) p += 4;                // add rsp
        else return -1;
    }
    return -1;
}
// The callers of the function around place k, when it only hands the answer on. Its start = the nearest call target in the
// 63 bytes before the call that looks like one.
static void neo_callers(NeoMap *m, uint32_t k, uint32_t from, const uint8_t *lo, const uint8_t *hi)
{
    const NeoSite s = m->s[k];
    const uint8_t *in = (const uint8_t *)s.at, *p;
    int yes = s.kind == NEO_TAIL ? 1 : hi - in >= 56 ? neo_returns(in + neo_len(s.kind)) : -1;
    uintptr_t start = 0;
    if (s.kind == NEO_REF || yes < 0 || in - lo < 64) return;
    for (int pass = 0; pass < 2; pass++)
        for (p = lo; (p = gi_rel(p, hi, s.at - 63u, 64u)) != 0; p++) {
            uintptr_t t = gi_to(p);
            const uint8_t *f = (const uint8_t *)t;
            if (p == lo || (p[-1] != 0xE8u && p[-1] != 0xE9u) || (t != s.at && f[0] != 0x55u && f[0] != 0x50u && !(f[0] == 0x48u && f[1] == 0x83u && f[2] == 0xECu))) continue;
            if (pass == 0) { if (t > start) start = t; }
            else if (t == start) neo_add(m, from, (uintptr_t)p - 1u, s.fn, p[-1] == 0xE8u ? NEO_CALL : NEO_TAIL, yes, (int)k);
        }
}
static void neo_sites(NeoMap *m, int fn, uintptr_t slot, const uint8_t *lo, const uint8_t *hi)
{
    const uint32_t first = m->n;
    const uint8_t *p, *q;
    for (p = lo; (p = gi_rel(p, hi, slot, 1u)) != 0; p++) {
        if (p - lo < 3) continue;
        if (p[-2] == 0xFFu && p[-1] == 0x15u) neo_add(m, first, (uintptr_t)p - 2u, fn, NEO_CALLM, 1, -1);
        else if ((p[-3] & 0xFBu) == 0x48u && p[-2] == 0x8Bu && (p[-1] & 0xC7u) == 5u) neo_add(m, first, (uintptr_t)p - 3u, fn, NEO_REF, 1, -1);
        if (p[-2] != 0xFFu || p[-1] != 0x25u) continue;
        for (q = lo; (q = gi_rel(q, hi, (uintptr_t)p - 2u, 1u)) != 0; q++) {   // the stub's users
            if (q - lo < 3) continue;
            int kind = q[-1] == 0xE8u ? NEO_CALL : q[-1] == 0xE9u ? NEO_TAIL : 0;
            if (kind) neo_add(m, first, (uintptr_t)q - 1u, fn, kind, 1, -1);
            else if (q[-2] == 0x0Fu && (q[-1] & 0xF0u) == 0x80u) neo_add(m, first, (uintptr_t)q - 2u, fn, NEO_REF, 1, -1);
            else if ((q[-3] & 0xFBu) == 0x48u && q[-2] == 0x8Du && (q[-1] & 0xC7u) == 5u) neo_add(m, first, (uintptr_t)q - 3u, fn, NEO_REF, 1, -1);
        }
    }
    const uint32_t direct = m->n;
    for (uint32_t k = first; k < direct; k++) neo_callers(m, k, direct, lo, hi);
}
// The bytes that answer place s: as long as the call, or for a jump at a function's end the answer and the return.
static size_t neo_answer(const NeoSite *s, uint8_t *b)
{
    static const uint8_t tail[2][5] = { { 0x31, 0xC0, 0xC3, 0x90, 0x90 },     // xor eax, eax; ret
                                        { 0x31, 0xC0, 0xFF, 0xC0, 0xC3 } };   // xor eax, eax; inc eax; ret
    if (s->kind == NEO_REF) return 0;
    memset(b, 0x90, 6);
    if (s->kind == NEO_TAIL) memcpy(b, tail[s->yes & 1], 5);
    else { memset(b, 0, 5); b[0] = 0xB8u; b[1] = s->yes & 1u; }               // mov eax, answer
    return neo_len(s->kind);
}
/* end neomap core */

// The questions. sceKernelHasNeoMode (is the hardware a Pro) is not linked, so it is asked for by name.
static const char *const k_neo_fn[2] = { "sceKernelIsNeoMode", "sceKernelHasNeoMode" };
#define NEO_LIBKERNEL 0x2001   // the handle of libkernel in every process
static const char *const k_neo_kind[5] = { "?", "call", "call", "jump", "address" };
typedef struct { volatile uint64_t key; volatile uint32_t n, flip; uint32_t told; } NeoAsk;   // key = return address | question << 56
#define NEO_ASKS 64
static NeoMap g_neo;
static NeoAsk g_neo_ask[NEO_ASKS];
static OrbisKernelModuleInfo g_neo_mi;
static GiImp g_neo_imp[2];
static int g_neo_census;
static uint32_t g_neo_tries;   // looks for an import that was not there at the start
static int32_t neo_note(int fn, const void *ra)   // the game's threads: atomics only
{
    uint64_t key = (uint64_t)(uintptr_t)ra | (uint64_t)fn << 56;
    for (uint32_t i = 0; i < NEO_ASKS; i++) {
        uint64_t z = 0, was = __atomic_load_n(&g_neo_ask[i].key, __ATOMIC_ACQUIRE);
        if (was != key && (was || (!__atomic_compare_exchange_n(&g_neo_ask[i].key, &z, key, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE) && z != key))) continue;
        if (!was && !z) __atomic_store_n(&g_neo_ask[i].flip, boot_stage_flips(), __ATOMIC_RELAXED);
        __atomic_add_fetch(&g_neo_ask[i].n, 1u, __ATOMIC_RELEASE);
        break;
    }
    return ((int32_t (*)(void))g_neo_imp[fn].fn)();
}
static int32_t neo_is_hook(void) { return neo_note(0, __builtin_return_address(0)); }
static int32_t neo_has_hook(void) { return neo_note(1, __builtin_return_address(0)); }
static unsigned long long neo_va(uintptr_t a) { return a - (uintptr_t)g_neo_mi.segmentInfo[0].address + 0x400000u; }   // as patch files write it
static int neo_scan(void)   // 1 = the import was found
{
    const uint8_t *text = (const uint8_t *)g_neo_mi.segmentInfo[0].address;
    size_t len = rs_readable((uintptr_t)text, g_neo_mi.segmentInfo[0].size, vcfg_va_readable);
    uint64_t t0 = sceKernelGetProcessTime();
    uint32_t stubs = 0, found = len > 256u ? gi_slots(g_neo_imp, 2, text, text + len, vcfg_va_readable, &stubs) : 0u;
    for (int f = 0; f < 2; f++) if (g_neo_imp[f].slot) neo_sites(&g_neo, f, g_neo_imp[f].slot, text, text + len);
    lg("NEOMAP: %u import slots seen, %s at 0x%llx, %s at 0x%llx, %u places (%u dropped), %u us\n", stubs, k_neo_fn[0],
       g_neo_imp[0].slot ? neo_va(g_neo_imp[0].slot) : 0ull, k_neo_fn[1], g_neo_imp[1].slot ? neo_va(g_neo_imp[1].slot) : 0ull, g_neo.n,
       g_neo.dropped, (unsigned)(sceKernelGetProcessTime() - t0));
    if (!found) return 0;
    for (uint32_t k = 0; g_neo_census && k < g_neo.n; k++) {
        const NeoSite *s = &g_neo.s[k];
        const uint8_t *p = (const uint8_t *)s->at + (s->kind == NEO_REF ? 7u : neo_len(s->kind));
        char via[24] = "", hex[100] = "";
        if (s->via >= 0) snprintf(via, sizeof(via), " via %d%s", s->via, s->yes ? "" : " (turned)");
        for (size_t i = 0; i < 48u && p + 48 <= text + len; i++) snprintf(hex + 2 * i, 3, "%02x", p[i]);
        lg("NEOMAP: %u %s %s at 0x%08llx%s | %s\n", k, s->fn ? "has" : "is", k_neo_kind[s->kind], neo_va(s->at), via, hex);
    }
    void *const hk[2] = { (void *)&neo_is_hook, (void *)&neo_has_hook };
    for (int f = 0; g_neo_census && f < 2; f++)
        if (g_neo_imp[f].slot && !gi_put(g_neo_imp[f].slot, &hk[f], 8, gi_prot(&g_neo_mi, g_neo_imp[f].slot)))
            lg("NEOMAP: the slot of %s cannot be written, no counting\n", k_neo_fn[f]);
    return 1;
}
static void neo_boot(void)   // plugin_load, after uc_boot
{
    Ps4Stat st;
    void *has = NULL;
    g_neo_census = ps4_stat(LOG_DIR "/neomap", &st) == 0;
    if (!g_neo_census && !g_uc_cmd.nneo) return;
    if (!rs_image(&g_neo_mi)) { g_neo_census = 0; STAGE("NEOMAP: no eboot.bin among the modules, nothing done"); return; }
    g_neo_imp[0].fn = (uintptr_t)sceKernelIsNeoMode;
    if (sceKernelDlsym(NEO_LIBKERNEL, k_neo_fn[1], &has) == 0) g_neo_imp[1].fn = (uintptr_t)has;
    int ok = neo_scan();
    if (!ok) STAGE("NEOMAP: the game's import of the question is not there at the start%s", g_uc_cmd.nneo ? ": UNCAP neo does nothing" : ", looking again later");
    for (uint32_t i = 0; ok && i < g_uc_cmd.nneo; i++) {
        uint32_t k = g_uc_cmd.neo[i];
        uint8_t b[6];
        size_t n = k < g_neo.n && g_is_neo <= 0 ? neo_answer(&g_neo.s[k], b) : 0u;
        uintptr_t at = n ? g_neo.s[k].at : 0u;
        STAGE("UNCAP: neo %u of %u: %s 0x%08llx", k, g_neo.n, g_is_neo > 0 ? "this is a Pro, nothing done" : !n ? "no such place, nothing done" :
              gi_put(at, b, n, gi_prot(&g_neo_mi, at)) ? "this place is told it runs on a Pro," : "NOT written,", n ? neo_va(at) : 0ull);
    }
}
static void neo_io_tick(uint64_t now)   // io thread, once a second with the census flag
{
    static uint64_t next;
    if (!g_neo_census || now < next) return;
    next = now + 1000000ull;
    if (!g_neo_imp[0].slot && !g_neo_imp[1].slot && g_neo_tries < 20u) { g_neo_tries++; if (!neo_scan()) return; lg("NEOMAP: found late, at flip %u\n", boot_stage_flips()); }
    for (uint32_t i = 0; i < NEO_ASKS; i++) {   // a line at the first calls, then at ten times as many
        uint32_t n = __atomic_load_n(&g_neo_ask[i].n, __ATOMIC_ACQUIRE);
        uintptr_t ra = (uintptr_t)(g_neo_ask[i].key & 0xFFFFFFFFFFFFull);
        if (!n || n < g_neo_ask[i].told) continue;
        g_neo_ask[i].told = n * 10u;
        int k = 0;
        while (k < (int)g_neo.n && g_neo.s[k].at + neo_len(g_neo.s[k].kind) != ra) k++;
        lg("NEOMAP: asked (%s) from 0x%08llx = place %d: %u times, first at flip %u\n", g_neo_ask[i].key >> 56 ? "has" : "is", neo_va(ra),
           k < (int)g_neo.n ? k : -1, n, g_neo_ask[i].flip);
    }
}
