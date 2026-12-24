#!/usr/bin/env python3
"""dm_less.h: the title is told of R MB less DirectMemory than there is, the top R are ours, and it never gets a refusal that is ours.

The whole header is compiled against a small kernel (blocks handed out from the lowest address that fits, as in the recorded
traces) and the requests go through the same three steps as in sceKernelAllocateDirectMemory_hook (their order there is checked
on the text). 1. The rules alone. 2. Every recorded start with sizes that do not follow the number: what succeeded without the
plugin succeeds with R = 8, 16, 24, 32 MB. 3. The same starts with the last big block smaller by R: our block stays ours. 4. A
search downwards, the last byte as the end, a block the valve moved, a second start after one that ended early, own callers.
5. Broken copies of the header fail 2 to 4."""
import json
import pathlib
import re
import subprocess
import sys

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OUT = ROOT / "build" / "tests" / "dm_less"
HOOKS = (SRC / "debug_hooks.h").read_text(encoding="utf-8")
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
HDR = (SRC / "dm_less.h").read_text(encoding="utf-8")
BUSY = (SRC / "busy_memo.h").read_text(encoding="utf-8")
MARK = BUSY[BUSY.index("/* mark core"):BUSY.index("/* end mark core */")]
MB = 1 << 20


def long64(t: str) -> str:
    """The PS4's long has 64 bits, the one of Windows 32."""
    t = re.sub(r"\blong long\b", "LLT", t)
    t = re.sub(r"\blong\b", "LLT", t)
    return re.sub(r"%(0?)l([xdu])", r"%\1ll\2", t).replace("unsigned LLT", "unsigned long long").replace("LLT", "long long")


C = r"""
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef long long off64; typedef struct { int x; } Detour;
#define off_t off64
#define LOG_DIR "/data"
#define VCFG_TRACE_VERSION "9.9"
#define INJECT_AFTER_FLIPS 120
static char g_log[1 << 16]; static size_t g_logn;
#define STAGE(...) do { if (g_logn < sizeof(g_log) - 600) { g_logn += (size_t)snprintf(g_log + g_logn, 500, __VA_ARGS__); g_log[g_logn++] = '\n'; g_log[g_logn] = 0; } } while (0)
#define lg(...) do { } while (0)
/* the kernel: blocks sorted by address */
#define NB 4096
typedef struct { long s, e; int t, own; } Blk;
static Blk g_b[NB]; static int g_nb; static size_t g_dm; static int g_own, g_flex_dead;
static int32_t k_alloc(long s, long e, size_t len, size_t al, int type, long *phys)
{
    long a = al < 0x4000 ? 0x4000 : (long)al, lim = e < (long)g_dm ? e : (long)g_dm, at = (s + a - 1) / a * a;
    if ((len & 0x3fff) || !len) return (int32_t)0x80020016;
    for (int i = 0; i <= g_nb; i++) {
        long hi = i < g_nb ? g_b[i].s : lim; if (hi > lim) hi = lim;
        if (at + (long)len <= hi) {
            memmove(g_b + i + 1, g_b + i, (size_t)(g_nb - i) * sizeof(Blk)); g_nb++;
            g_b[i] = (Blk){ at, at + (long)len, type, g_own > 0 }; *phys = at; return 0;
        }
        if (i < g_nb && g_b[i].e > at) at = (g_b[i].e + a - 1) / a * a;
    }
    return (int32_t)0x80020023;
}
static int32_t k_free(long p, size_t len)
{
    for (int i = 0; i < g_nb; i++) if (g_b[i].s == p) {
        if (g_b[i].e != p + (long)len) abort();
        memmove(g_b + i, g_b + i + 1, (size_t)(g_nb - i - 1) * sizeof(Blk)); g_nb--; return 0;
    }
    return -1;
}
typedef struct { uint64_t start, end; int32_t type; uint32_t pad; } MpDmq;
static int g_dmq_fail;
static int32_t sceKernelDirectMemoryQuery(off_t p, int fl, void *q, size_t n)
{
    (void)fl; (void)n; if (g_dmq_fail) return -1;
    for (int i = 0; i < g_nb; i++) if (g_b[i].e > p) {
        int j = i; while (MERGE && j + 1 < g_nb && g_b[j + 1].s == g_b[j].e && g_b[j + 1].t == g_b[j].t) j++;
        *(MpDmq *)q = (MpDmq){ (uint64_t)g_b[i].s, (uint64_t)g_b[j].e, g_b[i].t, 0 }; return 0; }
    return (int32_t)0x8002000D;
}
static uint8_t g_ram[64 << 20];
#define sceKernelAllocateDirectMemory(s, e, l, a, t, p) k_alloc(s, e, l, a, t, p)
#define sceKernelReleaseDirectMemory(p, l) k_free(p, l)
static int32_t sceKernelMapDirectMemory(void **va, size_t l, int pr, int f, long ph, size_t a) { (void)l; (void)pr; (void)f; (void)ph; (void)a; *va = g_ram; return 0; }
static size_t sceKernelGetDirectMemorySize(void) { return g_dm; }
static uint64_t sceKernelGetProcessTime(void) { return 5000; }
static size_t dm_avail_range(long s, long e, size_t al, off_t *st)
{
    size_t best = 0; long at = s; (void)st; if (e > (long)g_dm) e = (long)g_dm;
    for (int i = 0; i <= g_nb; i++) { long hi = i < g_nb && g_b[i].s < e ? g_b[i].s : e, a = (at + (long)al - 1) / (long)al * (long)al;
        if (hi - a > (long)best) best = (size_t)(hi - a); if (i < g_nb && g_b[i].e > at) at = g_b[i].e; }
    return best;
}
static size_t dm_avail(size_t al) { return dm_avail_range(0, (long)g_dm, al, 0); }
/* files */
static char g_flag[64], g_try[128]; static int g_has_try;
static int sceKernelOpen(const char *p, int fl, int m) { (void)m; int t = strstr(p, ".try") != 0; if (fl) { if (t) { g_has_try = 1; g_try[0] = 0; } return 11; } return t ? (g_has_try ? 11 : -1) : g_flag[0] ? 10 : -1; }
static int sceKernelRead(int fd, void *b, size_t n) { const char *s = fd == 11 ? g_try : g_flag; size_t l = strlen(s); if (l > n) l = n; memcpy(b, s, l); return (int)l; }
static int sceKernelWrite(int fd, const void *b, size_t n) { (void)fd; memcpy(g_try, b, n); g_try[n] = 0; return (int)n; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
static int sceKernelUnlink(const char *p) { if (strstr(p, ".try")) g_has_try = 0; return 0; }
/* the plugin around it */
static void *g_pre_mem; static long g_pre_mem_phys; static size_t g_pre_size; static int g_ss_held, g_gpu_state, g_mbuf_state, g_mp_dmsize_hooked;
static uint32_t g_flips; static const char *g_title_id = "T"; static uintptr_t g_self_mod_s = 1, g_self_mod_e = 2; static int g_hook_ok = 1;
static void own_alloc_inc(void) { g_own++; }
static void own_alloc_dec(void) { g_own--; }
static void release_early_mem(void) { if (g_pre_mem) k_free(g_pre_mem_phys, g_pre_size); g_pre_mem = 0; g_pre_mem_phys = 0; g_pre_size = 0; g_ss_held = 0; }
static void *vcfg_hook_install(Detour *d, uint64_t f, void *h, const char *n) { (void)f; (void)h; (void)n; return g_hook_ok ? d : 0; }
static void Detour_RestoreFunction(Detour *d) { (void)d; }
@MARK@
@HDR@
/* the three steps of the allocation hook; g_valve: the memory valve would have the next word */
static int g_valve;
static int32_t game_alloc(long s, long e, size_t len, size_t align, int type, long *phys)
{
    size_t al = align ? align : 0x4000u; const long asked = e; int own = 0;
    e = dml_end(e);
    int32_t r = k_alloc(s, e, len, align, type, phys);
    if ((uint32_t)r == 0x80020023u && dml_refused(s, &e, len, al, &own)) r = k_alloc(s, e, len, align, type, phys);
    g_valve = r != 0 && g_dml.on && !g_dml.back && !own;
    dml_note(asked, len, type, r);
    return r;
}
static void boot(size_t dm, long low, const char *flag, int keep_try)
{
    memset(&g_dml, 0, sizeof(g_dml)); g_nb = 0; g_dm = dm; g_own = 0; g_logn = 0; g_log[0] = 0;
    g_pre_mem = 0; g_pre_mem_phys = 0; g_pre_size = 0; g_ss_held = 0; g_gpu_state = g_mbuf_state = 0; g_dmq_fail = 0; g_hook_ok = 1; g_mp_dmsize_hooked = 0;
    if (!keep_try) g_has_try = 0;
    snprintf(g_flag, sizeof(g_flag), "%s", flag);
    if (low) { long p; g_dml.on = 0; k_alloc(0, low, (size_t)low, 0x4000, 0, &p); }
    dml_start(1);
}
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n%s", __LINE__, #c, g_log); return 1; } } while (0)
static int rules(void)
{
    static const struct { const char *t; size_t r; } a[] = { { "8", 8 }, { "16\n", 16 }, { " 24 x", 24 }, { "32", 32 }, { "0", 0 }, { "", 0 }, { "on", 0 }, { "7", 0 }, { "200", 0 }, { "99999", 0 }, { "64", 64 } };
    for (unsigned i = 0; i < sizeof(a) / sizeof(a[0]); i++) CHECK(dml_amount(a[i].t) == a[i].r << 20);
    long lo, hi;
    CHECK(dml_block(0x129010000, 8 << 20, &lo, &hi) && hi == 0x129000000 && lo == 0x128800000);
    CHECK(dml_true_end(0x1000, 0x1000, 0x5000) == 0x5000 && dml_true_end(0xfff, 0x1000, 0x5000) == 0x4fff && dml_true_end(0x2000, 0x1000, 0x5000) == 0x2000);
    /* the last byte as the end, an unaligned top */
    boot(0x129010000, 0, "8", 0); CHECK(g_dml.on && dml_size_hook() == 0x128800000 && g_dml.asked == 1);
    long p = 0; CHECK(game_alloc(0, 0x1287fffff, 0x128000000, 0x200000, 3, &p) == 0 && g_pre_mem);
    CHECK(game_alloc(0, 0x1287fffff, 0x1000000, 0x200000, 0, &p) == 0 && !g_pre_mem && g_dml.back && dml_size_hook() == 0x129010000);
    /* a search downwards: each step fails until one fits, the block goes back only for a step it is enough for */
    boot(0x100000000, 0, "8", 0); size_t l = 0x40000000; int n = 0; long top = g_dml.lo;
    CHECK(game_alloc(0, top, 0xe0000000, 0x200000, 3, &p) == 0);
    while (game_alloc(0, top, l, 0x200000, 3, &p) != 0) { l /= 2; n++; }
    CHECK(l == 0x20000000 && n == 1 && g_dml.back && !g_pre_mem);   /* 0x20000000 is free only with our block */
    boot(0x100000000, 0, "8", 0); CHECK(game_alloc(0, top, 0xe1000000, 0x200000, 3, &p) == 0);
    for (l = 0x40000000, n = 0; game_alloc(0, top, l, 0x200000, 3, &p) != 0; n++) l /= 2;
    CHECK(l == 0x10000000 && n == 2 && !g_dml.back && g_pre_mem && g_dml.own == 2);
    /* a fixed range at the true top is ours alone to give back */
    boot(0x128000000, 0, "8", 0); CHECK(game_alloc(0x127de0000, 0x128000000, 0x220000, 0x10000, 0, &p) == 0 && p == 0x127de0000 && g_dml.back);
    /* a range below our block that is full: not ours */
    boot(0x128000000, 0, "8", 0); CHECK(game_alloc(0x100000, 0x200000, 0x100000, 0x10000, 0, &p) == 0 && game_alloc(0x100000, 0x200000, 0x100000, 0x10000, 0, &p) != 0 && g_pre_mem);
    /* the valve moved our block: only the end is corrected */
    boot(0x128000000, 0, "8", 0); release_early_mem(); CHECK(game_alloc(0, g_dml.lo, 0x127e00000, 0x200000, 0, &p) == 0 && g_dml.by_valve);
    /* the walk of the memory fails: the gap counts as 0, a request that needs more than our block is refused, the next start is without us */
    boot(0x128000000, 0, "8", 0); g_dmq_fail = 1; CHECK(game_alloc(0, g_dml.lo, 0x800000, 0x200000, 0, &p) == 0 && dml_gap() == 0);
    /* a start that ended early keeps it off, for this version */
    boot(0x128000000, 0, "8", 0); CHECK(g_has_try && strstr(g_try, "v=9.9")); boot(0x128000000, 0, "8", 1); CHECK(!g_dml.on && !g_pre_mem && strstr(g_log, "did not reach"));
    snprintf(g_try, sizeof(g_try), "8 MB v=9.8\n"); boot(0x128000000, 0, "8", 1); CHECK(g_dml.on);
    g_flips = 120; dml_frame120(); CHECK(!g_has_try && strstr(g_log, "is still ours"));
    /* nothing happens without the file, without the hook, without a free top, or when somebody else holds the reserve */
    boot(0x128000000, 0, "", 0); CHECK(!g_dml.on && !g_pre_mem && !g_nb && !g_logn && dml_end(5) == 5); dml_frame120(); CHECK(!g_logn);
    boot(0x128000000, 0x128000000, "8", 0); CHECK(!g_dml.on && !g_pre_mem && !g_has_try && strstr(g_log, "not free any more"));
    memset(&g_dml, 0, sizeof(g_dml)); g_nb = 0; g_hook_ok = 0; dml_start(1); CHECK(!g_dml.on && !g_pre_mem && !g_nb && !g_has_try);
    /* our own calls hear the truth */
    boot(0x128000000, 0, "8", 0); g_self_mod_s = 0; g_self_mod_e = (uintptr_t)-1; CHECK(dml_size_hook() == 0x128000000 && !g_dml.asked); g_self_mod_s = 1; g_self_mod_e = 2;
    /* once the canvas runs, the valve alone decides */
    boot(0x128000000, 0, "8", 0); g_gpu_state = 1; CHECK(game_alloc(0, g_dml.lo, 0x127e00000, 0x200000, 0, &p) != 0 && g_pre_mem);
    release_early_mem(); CHECK(game_alloc(0, g_dml.lo, 0x127e00000, 0x200000, 0, &p) == 0);   /* what the valve freed is within reach */
    memset(&g_dml, 0, sizeof(g_dml)); g_nb = 0; g_logn = 0; g_gpu_state = 0; dml_start(0); CHECK(!g_dml.on && !g_nb && strstr(g_log, "does not take the canvas"));
    return 0;
}
int main(int argc, char **argv)
{
    if (argc < 3) return rules() ? 1 : (puts("rules ok"), 0);
    /* argv[1] = R, argv[2] = mode: 0 the sizes stay, 1 the last big block is smaller by R. stdin: B dm low | A s e len align type ok big | F index | . */
    char op; long R = atoi(argv[1]); int mode = atoi(argv[2]); static long ph[NB], len[NB]; int n = 0, bad = 0, kept = 0, starts = 0, live = 0, got_t = 0, valve = 0; long got_l = 0, got_p = 0; char name[64] = "", fl[8];
    snprintf(fl, sizeof(fl), "%d", (int)R);
    while (scanf(" %c", &op) == 1) {
        if (op == 'B') { long dm, low; if (scanf("%63s %lld %lld", name, &dm, &low) != 3) return 2; boot((size_t)dm, low, fl, 0); n = 0; got_l = 0; starts++; live = g_dml.on; if (!live) g_dml.real = (size_t)dm; }
        else if (op == 'A') {
            long s, e, l, a; int t, ok, big; if (scanf("%lld %lld %lld %lld %d %d %d", &s, &e, &l, &a, &t, &ok, &big) != 7) return 2;
            /* the title counts from the end it was told: what lies in the upper half of the memory moves down with it (one that
               rounds the end down to 2 MB first moves by R, the odd rest above that stays unused) */
            if (live) {
                long all = (long)g_dml.real - g_dml.lo, half = (long)g_dml.real / 2;
                if (s > half) s -= s >= g_dml.hi ? all : g_dml.hi - g_dml.lo;
                if (e == (long)g_dml.real || e == (long)g_dml.real - 1) e -= all;
                else if (e > half && e < (long)g_dml.real) e -= g_dml.hi - g_dml.lo;
            }
            if (mode == 1 && big && live) l -= R << 20;
            /* the title looked for a place step by step (recorded refusals, then one success): it stops at the first that is given */
            if (got_l == l && got_t == t) { ph[n] = got_p; len[n] = ok ? l : 0; if (ok) got_l = 0; n++; continue; }
            ph[n] = 0; len[n] = l; int32_t r = l > 0 ? game_alloc(s, e, (size_t)l, (size_t)a, t, &ph[n]) : 0;
            if (r != 0) len[n] = 0;
            got_l = 0;
            if (!ok && r == 0) { got_l = l; got_t = t; got_p = ph[n]; len[n] = 0; }
            if (ok && r != 0 && g_valve) { valve++; printf("%s R=%d request %d: valve\n", name, (int)R, n); }
            else if (ok && r != 0) { if (bad++ < 5) printf("%s R=%d request %d len 0x%llx refused\n", name, (int)R, n, l); }
            n++;
        } else if (op == 'F') { int i; if (scanf("%d", &i) != 1) return 2; if (len[i]) k_free(ph[i], (size_t)len[i]); len[i] = 0; }
        else if (op == '.') { kept += live && g_pre_mem != 0; }
    }
    printf("R=%d mode=%d starts=%d bad=%d valve=%d kept=%d\n", (int)R, mode, starts, bad, valve, kept);
    return bad != 0;
}
"""


def build(hdr: str, name: str, merge: int = 0) -> pathlib.Path:
    OUT.mkdir(parents=True, exist_ok=True)
    c, exe = OUT / f"{name}.c", OUT / f"{name}.exe"
    body = "\n".join(x for x in hdr.split("\n") if not x.startswith("#pragma"))
    c.write_text(f"#define MERGE {merge}\n" + long64(C.replace("@MARK@", MARK).replace("@HDR@", body)), encoding="utf-8")
    subprocess.run(host_cc.cmd("-O1", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-Wno-unused-but-set-global", "-Wno-unused-but-set-variable", "-Wno-format", str(c), "-o", str(exe)), check=True)
    return exe


def replay_input(traces: list[dict]) -> str:
    """The starts whose boot requests fit the simple kernel without the plugin (first fit, the recorded sizes)."""
    out = []
    for t in traces:
        dm, low = int(t["dm_size"], 16), int(t["pre_occupied_low"], 16)
        ev = [e for e in t["events"] if e["op"] in ("alloc", "release_id") and e["flips"] == 0]
        top = [e for e in ev if e["op"] == "alloc" and e["orig_ret"] == "0x0" and int(e["e"], 16) >= dm - 1]
        big = max(top, key=lambda e: int(e["len"], 16))["id"] if top else None
        rows, idx = [f"B {t['trace_key']} {dm} {low}"], {}
        for e in ev:
            if e["op"] == "alloc":
                idx[e["id"]] = len(idx)
                rows.append("A %d %d %d %d %d %d %d" % (int(e["s"], 16), int(e["e"], 16), int(e["len"], 16), int(e["align"], 16), e["type"],
                                                        e["orig_ret"] == "0x0", e["id"] == big))
            elif e["id"] in idx:
                rows.append(f"F {idx[e['id']]}")
        out.append("\n".join(rows) + "\n.\n")
    return out


def run(exe: pathlib.Path, *args, inp: str = "") -> subprocess.CompletedProcess:
    return subprocess.run([str(exe), *map(str, args)], input=inp, capture_output=True, text=True)


def main() -> int:
    traces = json.loads((ROOT / "tools" / "tests" / "real_traces.json").read_text(encoding="utf-8"))
    exe, merged = build(HDR, "ok"), build(HDR, "merged", 1)
    for x in (exe, merged):
        r = run(x)
        assert r.returncode == 0, r.stdout
    print("1, 4. rules, ends, search downwards, valve, second start, own callers: ok")
    blocks = replay_input(traces)
    # the simple kernel without the plugin must itself give what was recorded; the other starts say nothing about dm_less
    fit = [b for b in blocks if run(exe, 0, 0, inp=b).returncode == 0]
    print(f"   {len(fit)} of {len(blocks)} recorded starts are repeated by the simple kernel")
    assert len(fit) >= 150
    for x in (exe, merged):
        for R in (8, 16, 24, 32):
            r = run(x, R, 0, inp="".join(fit))
            assert r.returncode == 0, r.stdout
            print("2. sizes that do not follow:", r.stdout.strip())
    for R in (8, 16, 24):
        r = run(exe, R, 1, inp="".join(fit))
        assert r.returncode == 0, r.stdout
        print("3. the largest block follows:", r.stdout.strip())
        kept = int(re.search(r"kept=(\d+)", r.stdout)[1])
        assert kept >= 0.9 * len(fit), kept
    for name, a, b in (
        ("the block is never given back", "    if (!dml_ours(s, end, len, align, g_dml.lo, g_dml.hi, gap)) {", "    if (1) {"),
        ("later requests keep the smaller end", "return g_dml.on && g_dml.back ? dml_true_end(e, g_dml.lo, g_dml.real) : e;", "return e;"),
        ("the gap below our block is not counted", "long a = lo - gap > s ? lo - gap : s,", "long a = lo > s ? lo : s,"),
        ("it goes back for a refusal that is not ours", "return len > 0u && b > lo && b > a && (size_t)(b - a) >= len;", "return 1;"),
    ):
        assert HDR.count(a) == 1, name
        x = build(HDR.replace(a, b), "broken")
        rc = [run(x).returncode, run(x, 8, 0, inp="".join(fit)).returncode]
        assert any(rc), f"not caught: {name}"
        print("5. caught:", name)
    # the hooks: end corrected first, then the kernel, then dm_less, then (not for the title's own refusal) the valve
    h = HOOKS[HOOKS.index("int32_t sceKernelAllocateDirectMemory_hook("):]
    order = ["e = dml_end(e);", "int32_t r = HOOK_CONTINUE(sceKernelAllocateDirectMemory", "dml_refused(s, &e, len, eff_align, &dml_own)",
             "!dml_own && (uint32_t)r == 0x80020023u && e > s", "dml_note(e_asked, len, type, r);"]
    at = [h.index(x) for x in order]
    assert at == sorted(at), at
    v = HOOKS[HOOKS.index("int32_t sceKernelAvailableDirectMemorySize_hook("):]
    assert v.index("dml_end((long)e)") < v.index("HOOK_CONTINUE")
    assert MAIN.index("dml_start(m == 8 && g_canvas_mode && !g_safe_never);") < MAIN.index("int ss_flag = (m == 8")
    ctx = MAIN[MAIN.index("static void vout_fg_ctx_init(uint32_t handle, int from_vout)\n{"):]
    assert ctx.index("dml_frame120();") < ctx.index("safe_try_activate(handle);"), "before the canvas decides"
    print("test_dm_less: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
