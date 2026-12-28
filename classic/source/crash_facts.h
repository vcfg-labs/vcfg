// CRASH FACTS: what the crash reports of 2.38 did not say and every look at them had to guess (28.12.2026). Written into the report by
// crash_sig_handler (debug_hooks.h), collected with a few plain stores while the game runs.
//   MEM_GROWTH   the game's own DirectMemory since frame 120, and again since the first generated frame: taken, given back, and the
//                thread that took most. Two GB in ten seconds by one thread is no shortage of memory, it is a loop.
//   FLIP_POLLS   does the game still ask for its flips, and what was it told last
//   HOLD         how long we held the game's flipping thread last, and which thread that is
//   TEXT         an engine stops itself behind two or three print calls: the texts they were given. Reports leave the console, so only
//                constants of the module that stopped (its first segment, not writable), and cf_public takes out what could name a person
#pragma once
#define VCFG_CRASH_FACTS 1   // the test harnesses of the functions that call it do not have it
/* crash facts core (pure: tools/tests/test_crash_facts.py compiles it on the PC) */
#define CF_THREADS 8
typedef struct { volatile int32_t tid; volatile uint64_t bytes; char name[24]; } CfThread;
typedef struct {
    volatile uint32_t flip, first;          // counted since this flip; first = it is that of the first generated frame
    uint64_t us;
    size_t free0;                           // the largest free block then
    volatile uint64_t taken, back;
    volatile uint32_t takes, backs;
    CfThread thr[CF_THREADS];               // the last place is for all the others
} CfGrowth;
static void cf_begin(CfGrowth *g, uint32_t flip, int first, uint64_t us, size_t free0)   // the game's thread; an allocation in between may go to either count
{
    __atomic_store_n(&g->flip, 0u, __ATOMIC_RELEASE);
    g->taken = g->back = 0ull; g->takes = g->backs = 0u;
    for (int i = 0; i < CF_THREADS; i++) g->thr[i].bytes = 0ull;
    g->first = (uint32_t)first; g->us = us; g->free0 = free0;
    __atomic_store_n(&g->flip, flip ? flip : 1u, __ATOMIC_RELEASE);
}
static CfThread *cf_thread(CfGrowth *g, int32_t tid, int *fresh)
{
    *fresh = 0;
    for (int i = 0; i < CF_THREADS - 1; i++) {
        int32_t is = __atomic_load_n(&g->thr[i].tid, __ATOMIC_ACQUIRE);
        if (!is && __atomic_compare_exchange_n(&g->thr[i].tid, &is, tid, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) { *fresh = 1; return &g->thr[i]; }
        if (is == tid) return &g->thr[i];
    }
    return &g->thr[CF_THREADS - 1];
}
static const CfThread *cf_most(const CfGrowth *g)
{
    const CfThread *m = &g->thr[0];
    for (int i = 1; i < CF_THREADS; i++) if (g->thr[i].bytes > m->bytes) m = &g->thr[i];
    return m;
}
// The texts of the last print calls before ip: "lea rdi / rsi / rdx / rcx, [rip + d]" in the 96 bytes in front of it, the last one first.
// Returns their number. code: a readable copy of those bytes, code[n] is what lies at ip.
static int cf_leas(const uint8_t *code, int n, uint64_t ip, uint64_t *to, int max)
{
    int k = 0;
    for (int i = n - 7; i >= 0 && k < max; i--) {
        if (code[i] != 0x48u || code[i + 1] != 0x8Du) continue;
        const uint8_t rm = code[i + 2];
        if (rm != 0x3Du && rm != 0x35u && rm != 0x15u && rm != 0x0Du) continue;
        int32_t d;
        memcpy(&d, code + i + 3, 4);
        to[k++] = ip - (uint64_t)(n - i) + 7u + (uint64_t)(int64_t)d;
    }
    return k;
}
// s[0..n) as a line of text: at least 4 characters that print, line ends as spaces. 0 = it is none.
static int cf_text(char *out, size_t cap, const char *s, size_t n)
{
    size_t k = 0;
    for (size_t i = 0; i < n && s[i] && k + 1u < cap; i++) {
        const unsigned char c = (unsigned char)s[i];
        if (c == '\n' || c == '\r' || c == '\t') { out[k++] = ' '; continue; }
        if (c < 32u || c == 127u) return 0;
        out[k++] = (char)c;
    }
    while (k && out[k - 1u] == ' ') k--;
    out[k] = 0;
    return k >= 4u;
}
static int cf_word(char c) { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || (unsigned char)c >= 128u; }
static int cf_at(const char *s, const char *low)   // s begins with low, in any case
{
    for (; *low; s++, low++) if ((*s | (*s >= 'A' && *s <= 'Z' ? 32 : 0)) != *low) return 0;
    return 1;
}
static int cf_source(const char *s, size_t n)      // the name of a source file: "render.cpp"
{
    static const char *const ext[] = { ".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".inl", ".cs" };
    for (size_t i = 0; i < n; i++) if (!cf_word(s[i]) && s[i] != '.' && s[i] != '-') return 0;
    for (unsigned k = 0; k < sizeof(ext) / sizeof(ext[0]); k++) {
        const size_t m = strlen(ext[k]);
        if (n > m && !memcmp(s + n - m, ext[k], m)) return 1;
    }
    return 0;
}
// What of a text may leave the console. Taken out: a path (from its first to its last separator, with everything in between; of a source file the
// name stays, behind any other path the rest goes as well, nobody knows where a name with spaces ends), a word with an @, nine digits or more in a
// row, and what stands behind a word that announces a user. A format (%s) is no name. When in doubt it goes.
static void cf_public(char *out, size_t cap, const char *s)
{
    static const char *const who[] = { "user", "account", "login", "logon", "nick", "gamertag", "psn", "online id", "onlineid", "email", "e-mail", "owner", "author", "player", "home" };
    size_t k = 0, i = 0, p0 = 0, p1 = 0;
    int path = 0;
    for (size_t j = 0; s[j]; j++) {
        if (s[j] != '/' && s[j] != '\\') continue;
        if ((!j || s[j - 1] == ' ') && (!s[j + 1] || s[j + 1] == ' ')) continue;      // a / b
        if (!path) for (p0 = j; p0 && !strchr(" \"'(<[=,", s[p0 - 1]); p0--) { }
        path = 1; p1 = j + 1u;
    }
#define CF_PUT(t) do { for (const char *q_ = (t); *q_ && k + 1u < cap; q_++) out[k++] = *q_; } while (0)
    while (s[i]) {
        if (path && i == p0) {
            size_t e = p1;
            while (s[e] && !strchr(" \"'()<>[],:;", s[e])) e++;
            CF_PUT("(path)");
            if (!cf_source(s + p1, e - p1)) break;
            i = p1;
            for (; i < e && k + 1u < cap; i++) out[k++] = s[i];
            path = 0;
            continue;
        }
        if (!i || s[i - 1] == ' ') {
            size_t e = i, d = 0, most = 0, at = 0;
            for (; s[e] && s[e] != ' '; e++) {
                at |= s[e] == '@';
                d = (s[e] >= '0' && s[e] <= '9') || (d && ((s[e] >= 'a' && s[e] <= 'f') || (s[e] >= 'A' && s[e] <= 'F'))) ? d + 1u : 0u;
                if (d > most) most = d;
            }
            if ((at || most >= 9u) && !(path && e > p0)) { CF_PUT("(...)"); i = e; continue; }
        }
        size_t m = 0;
        for (unsigned w = 0; w < sizeof(who) / sizeof(who[0]) && !m; w++) if (cf_at(s + i, who[w])) m = strlen(who[w]);
        if (!m && cf_at(s + i, "name")) {                          // "name = x", not "namespace" or "a name is missing"
            size_t e = i + 4u;
            while (s[e] == ' ') e++;
            if (s[e] && strchr(":='\"", s[e])) m = 4u;
        }
        if (m) {
            size_t e = i + m;
            while (cf_word(s[e])) e++;
            for (; i < e && k + 1u < cap; i++) out[k++] = s[i];
            while (s[e] && strchr(" :='\"([<#", s[e])) e++;
            if (!s[e] || s[e] == '%') continue;
            CF_PUT(" (...)");
            break;
        }
        if (k + 1u < cap) out[k++] = s[i];
        i++;
    }
#undef CF_PUT
    out[k < cap ? k : cap - 1u] = 0;
}
/* end crash facts core */

static CfGrowth g_cf;
static volatile int32_t g_cf_flip_tid;
static size_t dm_avail(size_t align);
static void crash_write_both(int fd_crash, int fd_boot, const char *fmt, ...) __attribute__((format(printf, 3, 4)));
static int crash_addr_readable(uintptr_t addr, size_t len);
static int crash_constant(uintptr_t addr, size_t len, uintptr_t code);

static void cf_start(uint32_t flips, int first)
{
    g_cf_flip_tid = scePthreadGetthreadid();
    if (!g_cf.flip || (first && !g_cf.first)) cf_begin(&g_cf, flips, first, sceKernelGetProcessTime(), dm_avail(0x10000u));
}
static void cf_game_alloc(size_t len)
{
    if (!__atomic_load_n(&g_cf.flip, __ATOMIC_ACQUIRE)) return;
    int fresh;
    CfThread *t = cf_thread(&g_cf, scePthreadGetthreadid(), &fresh);
    if (fresh) {
        char nm[64];                           // the system writes up to 32 bytes
        memset(nm, 0, sizeof(nm));
        scePthreadGetname(scePthreadSelf(), nm);
        memcpy(t->name, nm, sizeof(t->name) - 1u);
    }
    __atomic_add_fetch(&t->bytes, (uint64_t)len, __ATOMIC_RELAXED);
    __atomic_add_fetch(&g_cf.taken, (uint64_t)len, __ATOMIC_RELAXED);
    __atomic_add_fetch(&g_cf.takes, 1u, __ATOMIC_RELAXED);
}
static void cf_game_free(size_t len)
{
    if (!__atomic_load_n(&g_cf.flip, __ATOMIC_ACQUIRE)) return;
    __atomic_add_fetch(&g_cf.back, (uint64_t)len, __ATOMIC_RELAXED);
    __atomic_add_fetch(&g_cf.backs, 1u, __ATOMIC_RELAXED);
}
static __attribute__((noinline)) void cf_report(int fd_c, int fd_b, uint64_t us)
{
    const CfThread *m = cf_most(&g_cf);
    if (g_cf.flip)
        crash_write_both(fd_c, fd_b, "  MEM_GROWTH: since %s (flip %u, %llu ms ago): the game took %lluM in %u calls, gave back %lluM in %u, most by tid=%d '%s' (%lluM) | largest free block %zuM then, %zuM now\n",
                         g_cf.first ? "the first generated frame" : "frame 120", g_cf.flip, (unsigned long long)((us - g_cf.us) / 1000u), (unsigned long long)(g_cf.taken >> 20), g_cf.takes,
                         (unsigned long long)(g_cf.back >> 20), g_cf.backs, (int)m->tid, m->name, (unsigned long long)(m->bytes >> 20), g_cf.free0 >> 20, dm_avail(0x10000u) >> 20);
    crash_write_both(fd_c, fd_b, "  FLIP_POLLS: %u GetFlipStatus calls since the 2 s line, the last at flip %u: number 0x%llx buffer %d | FLIP COUNT last 0x%llx run %u, flip_once %d\n", g_tb_status_calls, g_tb_poll_flip,
                     (unsigned long long)g_tb_poll_arg, (int)g_tb_poll_buf, (unsigned long long)g_fa.last, g_fa.run, (int)g_fo_on);
    crash_write_both(fd_c, fd_b, "  HOLD: the flip thread tid=%d was held %u us last" SH_STOP_KEY "%d\n", (int)g_cf_flip_tid, g_last_pace_us,
                     sh_stop_kind(scePthreadGetthreadid() == g_cf_flip_tid, g_sh_held_at, us, g_sh_held_kind, g_sh_stop));
}
static __attribute__((noinline)) void cf_report_text(int fd_c, int fd_b, uintptr_t rip)
{
    uint64_t at[6];
    if (rip < 0x10000u + 96u || !crash_addr_readable(rip - 96u, 96u)) return;
    const int n = cf_leas((const uint8_t *)(rip - 96u), 96, (uint64_t)rip, at, 6);
    for (int i = 0; i < n; i++) {
        char t[128], pub[128];
        if (!crash_constant((uintptr_t)at[i], sizeof(t), rip) || !cf_text(t, sizeof(t), (const char *)(uintptr_t)at[i], sizeof(t))) continue;
        cf_public(pub, sizeof(pub), t);
        crash_write_both(fd_c, fd_b, "  TEXT[%d]: 0x%llx \"%s\"\n", i, (unsigned long long)at[i], pub);
    }
}
#define CF_GAME_ALLOC(len) cf_game_alloc(len)
#define CF_GAME_FREE(len) cf_game_free(len)
#define CF_REPORT(c, b, us) cf_report(c, b, us)
#define CF_REPORT_TEXT(c, b, rip) cf_report_text(c, b, rip)
