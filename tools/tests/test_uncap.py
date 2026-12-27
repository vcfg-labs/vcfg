#!/usr/bin/env python3
"""UNCAP (feat120 CAP): the lever on a game's own frame limit (classic/source/uncap.h).

The core block of the header is compiled unchanged, behind the core of render_scale.h whose finder it calls:
A. an Unreal 4 image in small: from the names rhi.SyncInterval and t.MaxFPS to the two copies of each value, for the call
   form and the inlined form of the start-up code, with the two registrations next to each other in either order; each
   variable is taken by its own help text, never the neighbour's. Nothing before the start-up code ran.
B. a wrong or missing variable changes nothing: another help text, a longer name, a value out of range, a value outside its
   variable, an address that cannot be read. After every such image not one byte of it differs.
C. the name as the first thing of a segment, and a segment that begins in the middle of the name: no byte before it is read.
D. holding: an interval above 1 becomes 1, a limit below 60 becomes 60, the number of the flag wins; values that limit
   nothing stay; a new value of the game is noticed and held again; without the flag the game's own values come back.
E. the flag file: "ue4", "ue4 45", and the two words for dev builds (their levers: test_waitmap.py); anything else is off.
F. the source: no flag at the start means no work on the io thread, and the variables are written in one place only.
"""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "uncap"
SRC = ROOT / "classic" / "source"
rs = (SRC / "render_scale.h").read_text(encoding="utf-8")
uc = (SRC / "uncap.h").read_text(encoding="utf-8")
main = (SRC / "main.c").read_text(encoding="utf-8")
core = rs[rs.index("/* rscale core"):rs.index("/* end rscale core */")] + uc[uc.index("/* uncap core"):uc.index("/* end uncap core */")]

T = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#ifdef _WIN32
__declspec(dllimport) void *VirtualAlloc(void *, size_t, unsigned long, unsigned long);
__declspec(dllimport) int VirtualProtect(void *, size_t, unsigned long, unsigned long *);
#else
#include <sys/mman.h>
static void *VirtualAlloc(void *addr, size_t n, unsigned long a, unsigned long b) {
    (void)a; (void)b; (void)addr;
    void *p = mmap(NULL, n, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    return p == MAP_FAILED ? NULL : p;
}
static int VirtualProtect(void *addr, size_t n, unsigned long prot, unsigned long *old) {
    (void)old;
    int p;
    switch (prot) {
        case 0x01: p = PROT_NONE; break;                       /* PAGE_NOACCESS */
        case 0x02: p = PROT_READ; break;                        /* PAGE_READONLY */
        case 0x10: p = PROT_EXEC; break;                        /* PAGE_EXECUTE */
        case 0x20: p = PROT_EXEC | PROT_READ; break;            /* PAGE_EXECUTE_READ */
        case 0x40: p = PROT_READ | PROT_WRITE | PROT_EXEC; break; /* PAGE_EXECUTE_READWRITE */
        default:   p = PROT_READ | PROT_WRITE; break;           /* PAGE_READWRITE and friends */
    }
    return mprotect(addr, n, p);
}
#endif
#define VM_PROT_ALL 7
static int sceKernelMprotect(const void *a, size_t n, int prot) { return 0; }
@CORE@
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL: " __VA_ARGS__); printf("\n"); } } while (0)
enum { CODE = 0x1000, NAMES = 0x9000, VARS = 0x10000, HEAP = 0x18000, UEND = 0x20000 };
static _Alignas(64) uint8_t img[UEND], was[UEND];
static uintptr_t closed;                /* one address that cannot be read */
static int rd(uintptr_t va, size_t n)
{ return va >= (uintptr_t)img && va + n <= (uintptr_t)img + UEND && !(closed && closed >= va && closed < va + n); }
static void put(size_t at, const char *hex) { for (unsigned v; *hex; hex += 2) { sscanf(hex, "%2x", &v); img[at++] = (uint8_t)v; } }
static size_t rip(size_t at, const char *op, size_t to)      /* op = rex, opcode, modrm */
{
    put(at, op);
    int32_t d = (int32_t)(to - (at + 7)); memcpy(img + at + 3, &d, 4);
    return at + 7;
}
static void name16(size_t at, const char *n) { do { img[at++] = (uint8_t)*n; img[at++] = 0; } while (*n++); }
static void object(size_t o, size_t var, size_t val, const char *help, uint32_t a, uint32_t b)   /* what the start-up code leaves */
{
    name16(var + 0x300, help);
    uintptr_t p = (uintptr_t)(img + var + 0x300); memcpy(img + var + 8, &p, 8);
    p = (uintptr_t)(img + var); memcpy(img + o + 8, &p, 8);
    p = (uintptr_t)(img + var + val); memcpy(img + o + 16, &p, 8);
    memcpy(img + var + val, &a, 4); memcpy(img + var + val + 4, &b, 4);
}
#define H_SYNC "Determines the frequency of VSyncs in supported RHIs."
#define H_FPS "Caps FPS to the given value.  Set to <= 0 to be uncapped."
static UcVar V[UC_VARS];
static void scan(void)
{
    memset(V, 0, sizeof(V));
    uc_names(V, img + NAMES, img + VARS);
    for (int i = 0; i < UC_VARS; i++)
        if (V[i].u.names) rs_ue_uses(&V[i].u, img + CODE, img + NAMES, (uintptr_t)(img + VARS), (uintptr_t)(img + HEAP));
}
static void noise(void)
{
    static const uint8_t al[8] = { 0x48, 0x8D, 0x05, 0x4C, 0x00, 0x2E, 0x72, 0x89 };
    for (size_t i = 0; i < UEND; i++) img[i] = i < VARS ? al[rand() & 7] : 0;
}
static void hold_all(const char *flag)     /* what the io thread does once the start-up code has run */
{
    UcCmd c;
    uc_parse(flag, &c);
    for (int i = 0; i < UC_VARS; i++) {
        V[i].val = uc_find(&V[i], i, rd);
        if (!V[i].val) continue;
        for (int k = 0; k < 2; k++) V[i].own[k] = V[i].put[k] = V[i].val[k];
        uc_hold(&V[i], i, &c);
    }
}
static uint32_t at(size_t a) { uint32_t v; memcpy(&v, img + a, 4); return v; }
static void unreal(void)
{
    const size_t vs = HEAP + 0x1000, vf = HEAP + 0x2000;     /* the two variables' own blocks */
    for (int k = 0; k < 60; k++) {
        size_t c = CODE + 0x200 + (size_t)(rand() % 0x6000), n = NAMES + 0x100 + 2u * (size_t)(rand() % 0x1000);
        size_t o = VARS + 0x100 + 8u * (size_t)k, o2 = o + 24, n2 = n + 0x200, q;
        const int swap = k & 1;
        /* A: the call form, both variables registered by neighbouring code, in either order */
        noise();
        name16(n, swap ? "t.MaxFPS" : "rhi.SyncInterval"); name16(n2, swap ? "rhi.SyncInterval" : "t.MaxFPS");
        q = rip(c, "488d3d", o); q = rip(q, "488d35", n); put(q, "e800000000"); q += 5;
        q = rip(q, "488d3d", o2); q = rip(q, "488d35", n2); put(q, "e800000000");
        scan();
        CHECK(V[0].u.names == 1u && V[1].u.names == 1u && V[0].u.uses == 1u && V[1].u.uses == 1u, "%d: names %u %u uses %u %u", k,
              V[0].u.names, V[1].u.names, V[0].u.uses, V[1].u.uses);
        memcpy(was, img, UEND);
        hold_all("ue4");
        CHECK(!V[0].val && !V[1].val && !memcmp(was, img, UEND), "%d: something held before the start-up code ran", k);
        object(swap ? o2 : o, vs, 0x48, H_SYNC, 2u, 2u);
        object(swap ? o : o2, vf, 0x60, H_FPS, uc_bits(30.0f), uc_bits(30.0f));
        hold_all("ue4");
        CHECK((uint8_t *)V[0].val == img + vs + 0x48 && (uint8_t *)V[1].val == img + vf + 0x60, "%d: the call form", k);
        CHECK(at(vs + 0x48) == 1u && at(vs + 0x4C) == 1u && at(vf + 0x60) == uc_bits(60.0f) && at(vf + 0x64) == uc_bits(60.0f), "%d: held values", k);
        /* the inlined form of one of them; the other name is not there */
        noise();
        name16(n, "rhi.SyncInterval");
        rip(c, "488d35", n); rip(c + 17, "488905", o + 8); rip(c + 24, "48890d", o); rip(c + 47, "488905", o + 16);
        object(o, vs, 0x50, H_SYNC, 2u, 2u);
        scan(); hold_all("ue4 45");
        CHECK((uint8_t *)V[0].val == img + vs + 0x50 && at(vs + 0x50) == 1u && !V[1].val, "%d: the inlined form", k);
        /* B: images with something wrong */
        for (int w = 0; w < 7; w++) {
            noise();
            name16(n, w == 0 ? "rhi.SyncIntervalX" : "rhi.SyncInterval"); name16(n2, w == 0 ? "xt.MaxFPS2" : "t.MaxFPS");
            q = rip(c, "488d3d", o); rip(q, "488d35", n); q = rip(c + 200, "488d3d", o2); rip(q, "488d35", n2);
            object(o, vs, w == 1 ? 0x210 : 0x48, w == 2 ? H_FPS : H_SYNC, w == 3 ? 9u : 2u, w == 4 ? 0x41F00000u : 2u);
            object(o2, vf, w == 1 ? 0x210 : 0x48, w == 2 ? H_SYNC : H_FPS, w == 3 ? 0x7FC00000u : uc_bits(30.0f), w == 4 ? uc_bits(5000.0f) : uc_bits(30.0f));
            if (w == 5) { memset(img + o + 8, 0, 8); memset(img + o2 + 8, 0, 8); }
            memcpy(was, img, UEND);
            scan();
            closed = w == 6 ? (uintptr_t)(img + vs + 0x4C) : 0;
            hold_all("ue4 45");
            closed = 0;
            CHECK(!V[0].val, "%d: wrong image %d, rhi.SyncInterval taken", k, w);
            CHECK(w == 6 || !V[1].val, "%d: wrong image %d, t.MaxFPS taken", k, w);
            CHECK(w == 6 || !memcmp(was, img, UEND), "%d: wrong image %d was written to", k, w);
        }
        if (bad > 5) return;
    }
}
static void edge(void)      /* C */
{
    uint8_t *p = VirtualAlloc(0, 0x3000, 0x3000, 4);
    unsigned long old;
    static const char *nm[2] = { "rhi.SyncInterval", "t.MaxFPS" };
    VirtualProtect(p, 0x1000, 0x01, &old);
    for (int i = 0; i < 2; i++) {
        memset(p + 0x1000, 0, 0x2000);
        for (size_t j = 0; nm[i][j]; j++) p[0x1000 + 2 * j] = (uint8_t)nm[i][j];
        memset(V, 0, sizeof(V)); uc_names(V, p + 0x1000, p + 0x3000);
        CHECK(V[i].u.names == 1u && V[i].u.name[0] == (uintptr_t)(p + 0x1000), "%s at the start of a segment", nm[i]);
        for (size_t cut = 1; cut < 9; cut++) {
            memset(p + 0x1000, 0, 0x2000);
            for (size_t j = cut; j < 2 * strlen(nm[i]); j++) p[0x1000 + j - cut] = j & 1 ? 0 : (uint8_t)nm[i][j / 2];
            memset(V, 0, sizeof(V)); uc_names(V, p + 0x1000, p + 0x3000);
            CHECK(!V[0].u.names && !V[1].u.names, "%s cut by %u bytes", nm[i], (unsigned)cut);
        }
    }
}
static void holding(void)   /* D */
{
    static uint32_t s[2], f[2];
    UcVar a = { .val = s }, b = { .val = f };
    UcCmd on = { .on = 1 }, off = { 0 }, n45 = { .on = 1, .fps = 45 };
    CHECK(uc_want(UC_SYNC, 0, &on) == 0 && uc_want(UC_SYNC, 1, &on) == 1 && uc_want(UC_SYNC, 2, &on) == 1 && uc_want(UC_SYNC, 4, &n45) == 1, "interval");
    CHECK(uc_want(UC_FPS, uc_bits(0.0f), &on) == uc_bits(0.0f) && uc_want(UC_FPS, uc_bits(-1.0f), &on) == uc_bits(-1.0f) &&
          uc_want(UC_FPS, uc_bits(30.0f), &on) == uc_bits(60.0f) && uc_want(UC_FPS, uc_bits(62.0f), &on) == uc_bits(62.0f) &&
          uc_want(UC_FPS, uc_bits(120.0f), &on) == uc_bits(120.0f), "limit");
    CHECK(uc_want(UC_FPS, uc_bits(0.0f), &n45) == uc_bits(45.0f) && uc_want(UC_FPS, uc_bits(30.0f), &n45) == uc_bits(45.0f), "limit of the flag");
    s[0] = s[1] = 2; f[0] = f[1] = uc_bits(30.0f);
    for (int k = 0; k < 2; k++) { a.own[k] = a.put[k] = s[k]; b.own[k] = b.put[k] = f[k]; }
    CHECK(uc_hold(&a, UC_SYNC, &on) && s[0] == 1 && s[1] == 1 && !uc_hold(&a, UC_SYNC, &on), "hold 2 -> 1, then quiet");
    s[0] = 2; CHECK(uc_hold(&a, UC_SYNC, &on) && s[0] == 1 && a.own[0] == 2, "the game sets 2 again");
    s[0] = 3; CHECK(uc_hold(&a, UC_SYNC, &on) && s[0] == 1 && a.own[0] == 3 && a.own[1] == 2, "the game sets 3");
    CHECK(uc_hold(&a, UC_SYNC, &off) && s[0] == 3 && s[1] == 2 && !uc_hold(&a, UC_SYNC, &off), "the game's own back: %u %u", s[0], s[1]);
    CHECK(uc_hold(&b, UC_FPS, &n45) && f[0] == uc_bits(45.0f) && uc_hold(&b, UC_FPS, &on) && f[1] == uc_bits(60.0f), "45, then no number");
    CHECK(uc_hold(&b, UC_FPS, &off) && f[0] == uc_bits(30.0f) && f[1] == uc_bits(30.0f), "the limit back");
}
int main(void)
{
    UcCmd c;
    unreal();
    edge();
    holding();
    uc_parse("ue4", &c); CHECK(c.on && !c.fps, "ue4");
    uc_parse("ue4\r\n", &c); CHECK(c.on && !c.fps, "ue4 with a line end");
    uc_parse("ue4 45\n", &c); CHECK(c.on && c.fps == 45, "ue4 45");
    CHECK(!c.vbl && !c.slp, "ue4 is not a wait lever");
    uc_parse("vblank\n", &c); CHECK(c.vbl && !c.slp && !c.on, "vblank");
    uc_parse("sleep", &c); CHECK(c.slp && !c.vbl && !c.on, "sleep");
    static const char *no[] = { "", "1", "ue", "ue45", "ue4 0", "ue4 29", "ue4 121", "off", "vblank", " ue4", "ue4x", "ue445" };
    for (int i = 0; i < 12; i++) { uc_parse(no[i], &c); CHECK(!c.on, "\"%s\" switches it on", no[i]); }
    printf("%d failures\n", bad);
    return bad != 0;
}
"""
rc = 0
tick = uc[uc.index("static void uc_io_tick"):]
for ok, what in ((tick.index("if (!g_uc_state) return;") < tick.index("uc_flag("), "without the flag at the start the io thread returns first"),
                 (uc.count("__atomic_store_n(&v->val") == 1, "one place writes the game's variables"),
                 ("if (!g_uc_cmd.on) return;" in uc[uc.index("static void uc_boot"):uc.index("uint64_t t0")], "no flag: no scan"),
                 (main.count("uc_boot();") == 1 and main.count("uc_io_tick(") == 2, "one call of each in main.c")):
    if not ok:
        print("FAIL:", what)
        rc = 1
OUT.mkdir(parents=True, exist_ok=True)
c = OUT / "t.c"
bc = OUT / "t.bc"
c.write_text(T.replace("@CORE@", core), encoding="utf-8", newline="\n")
r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-w", "-emit-llvm", "-c", str(c), "-o", str(bc)],
                   capture_output=True, text=True)
if r.returncode:
    print(r.stderr[:3000])
    sys.exit(1)
r = subprocess.run([str(LLVM / "lli.exe"), str(bc)], capture_output=True, text=True)
print(r.stdout[-3000:], r.stderr[-1500:])
rc = rc or r.returncode
print("test_uncap:", "PASS" if rc == 0 else "FAIL")
sys.exit(1 if rc else 0)
