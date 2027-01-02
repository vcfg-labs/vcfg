#!/usr/bin/env python3
"""UE SCALE (feat120 CAP): Unreal Engine 4, the code that reads r.ScreenPercentage gets another number (classic/source/ue_scale.h).

The core block of the header is compiled unchanged, behind the core of render_scale.h whose finder it calls:
A. an image in small, code that looks the variable up by its name: every form of the float load, two readers, a look-up
   behind its reader. After the write each reader's mov is a lea of the same register to two equal floats in dead bytes,
   and no other byte of the image differs.
B. start-up code, the call form and the inlined form with its two stores in either order, a neighbour variable registered
   right in front and right behind: the pointer is the third field of the right object, a reader of the neighbour stays.
C. nothing is written: code that only sets the variable, a register that is loaded again before the float load, a load too
   far away, a load of another field, a longer name, another help text, no dead bytes, more readers than fit.
D. a page that does not open: every reader is as it was, and the constant is there before the first one is changed.
E. the command: "ue", "ue 67"; a number out of range is off. 67 and 83 give whole sizes, never one more.
F. the source: only the command "ue" gets here, once, before the game runs.
"""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])
OUT = ROOT / "build" / "tests" / "ue_scale"
SRC = ROOT / "classic" / "source"
rs = (SRC / "render_scale.h").read_text(encoding="utf-8")
us = (SRC / "ue_scale.h").read_text(encoding="utf-8")
main = (SRC / "main.c").read_text(encoding="utf-8")
core = rs[rs.index("/* rscale core"):rs.index("/* end rscale core */")] + us[us.index("/* ue scale core"):us.index("/* end ue scale core */")]

T = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include <math.h>
#define VM_PROT_ALL 7
static uintptr_t shut; static int opened, closed_again;
static int sceKernelMprotect(const void *a, size_t n, int prot)
{
    if (prot == VM_PROT_ALL && shut && (uintptr_t)a <= shut && (uintptr_t)a + n > shut) return -1;
    if (prot == VM_PROT_ALL) opened++; else if (prot == 5) closed_again++;
    return 0;
}
@CORE@
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL: " __VA_ARGS__); printf("\n"); } } while (0)
enum { CODE = 0x1000, NAMES = 0x9000, VARS = 0x10000, UEND = 0x18000 };
static _Alignas(64) uint8_t img[UEND], was[UEND];
static int rd(uintptr_t va, size_t n) { return va >= (uintptr_t)img && va + n <= (uintptr_t)img + UEND; }
static size_t put(size_t at, const char *hex) { for (unsigned v; *hex; hex += 2) { sscanf(hex, "%2x", &v); img[at++] = (uint8_t)v; } return at; }
static size_t rip(size_t at, const char *op, size_t to)      /* op = rex, opcode, modrm */
{
    put(at, op);
    int32_t d = (int32_t)(to - (at + 7)); memcpy(img + at + 3, &d, 4);
    return at + 7;
}
static void name16(size_t at, const char *n) { do { img[at++] = (uint8_t)*n; img[at++] = 0; } while (*n++); }
#define NAME "r.ScreenPercentage"
#define HELP "To render in lower resolution and upscale for better performance"
static void noise(void)
{
    static const uint8_t al[12] = { 0x48, 0x8D, 0x05, 0x4C, 0x00, 0x2E, 0x72, 0x89, 0x8B, 0xC5, 0xFA, 0x10 };
    for (size_t i = 0; i < UEND; i++) img[i] = i < VARS ? al[rand() % 12] : 0;
    memset(img + CODE + 0x7F00, 0xCC, 0x100);
}
static size_t room(size_t at) { at = (at + 15) & ~(size_t)15; put(at, "c30f1f0000000090909090909090" "9090554889e5"); return at + 8; }   /* a ret, and the next function */
static RsUe U; static UsRead R;
static void scan(void)
{
    memset(&U, 0, sizeof(U)); memset(&R, 0, sizeof(R));
    rs_ue_name(&U, img + NAMES, img + VARS);
    rs_ue_uses(&U, img + CODE, img + NAMES, (uintptr_t)(img + VARS), (uintptr_t)(img + UEND));
    us_find(&R, &U, img + CODE, img + NAMES, (uintptr_t)(img + VARS), (uintptr_t)(img + UEND), rd);
    memcpy(was, img, UEND);
}
static size_t lookup(size_t c, size_t name, size_t keep)     /* the first time: find it, keep the pointer */
{
    c = rip(c, "488d35", name); c = put(c, "ff9088000000" "31c9" "4885c0" "740c" "488b08" "4889c7" "ff5140" "4889c1");
    c = rip(c, "488d3d", keep + 8);
    return rip(c, "48890d", keep);
}
/* the mov, what follows it, and the register both name */
static const struct { const char *mov, *gap, *load; } FORM[] = {
    { "488b05", "c5f057c9", "c5fa1000" },            /* [rax] */
    { "488b05", "", "c5fa104004" },                  /* [rax + 4] */
    { "488b1d", "e800000000" "4863c8", "c5fa10048b" },   /* [rbx + rcx*4] */
    { "4c8b35", "e800000000" "4863c8", "c4c17a10048e" }, /* [r14 + rcx*4] */
    { "4c8b3d", "4863c8", "c4c17a10048f" },          /* [r15 + rcx*4] */
    { "488b0d", "0fb6c0", "c5fa106104" },            /* xmm4, [rcx + 4] */
    { "4c8b05", "", "c4c17a1000" },                  /* [r8] */
    { "4c8b2d", "", "c4c17a10448d00" },              /* [r13 + rcx*4 + 0] */
};
enum { FORMS = sizeof(FORM) / sizeof(FORM[0]) };
static size_t reader(size_t c, int f, size_t keep) { return put(put(rip(c, FORM[f].mov, keep), FORM[f].gap), FORM[f].load); }
/* every reader reads two floats p in the dead bytes; nothing else differs. sites: where the movs are */
static void changed(const char *what, int k, const size_t *sites, uint32_t n, size_t dead, uint32_t pct)
{
    opened = closed_again = 0;
    CHECK(R.n == n && R.room == (uintptr_t)(img + dead), "%s %d: %u readers, room 0x%zx", what, k, R.n, R.room ? (size_t)(R.room - (uintptr_t)img) : 0);
    if (R.n != n) return;
    CHECK(us_write(&R, pct, 5) == n, "%s %d: written", what, k);
    CHECK(opened == (int)n + 1 && closed_again == opened, "%s %d: %d pages opened, %d closed", what, k, opened, closed_again);
    for (uint32_t i = 0; i < n; i++) {
        const uint8_t *q = img + sites[i], *w = was + sites[i];
        float v[2];
        CHECK(q[0] == w[0] && q[1] == 0x8D && q[2] == w[2] && rs_rip(q) == (uintptr_t)(img + dead), "%s %d: reader %u is not a lea of the constant", what, k, i);
        memcpy(v, (const void *)rs_rip(q), 8);
        CHECK(v[0] == v[1] && fabsf(v[0] - (float)pct) < 0.5f, "%s %d: %f %f", what, k, v[0], v[1]);
        memcpy(was + sites[i], q, 7);
    }
    memcpy(was + dead, img + dead, 8);
    CHECK(!memcmp(was, img, UEND), "%s %d: another byte was changed", what, k);
}
static void untouched(const char *what, int k)
{
    CHECK(us_write(&R, 67u, 5) == 0u && !memcmp(was, img, UEND), "%s %d: written (%u readers, room %d)", what, k, R.n, R.room != 0);
}
int main(void)
{
    srand(5);
    for (int k = 0; k < 40 * FORMS && bad < 8; k++) {
        const int f = k % FORMS;
        const size_t c = CODE + 0x400 + (size_t)(rand() % 0x3000), n = NAMES + 0x100 + 2u * (size_t)(rand() % 0x1000), h = n + 0x100;
        const size_t keep = VARS + 0x100 + 8u * (size_t)(rand() % 0x400), o = VARS + 0x3000 + 8u * (size_t)(rand() % 0x100);
        size_t at[4], e, d;
        /* A */
        noise(); name16(n, NAME); name16(h, HELP);
        e = lookup(c, n, keep); at[0] = e + 5; e = reader(e + 5, f, keep); d = room(e + 40);
        scan(); CHECK(!us_nrest, "look-up %d: %u others", k, us_nrest); changed("look-up", k, at, 1, d, 67u);
        noise(); name16(n, NAME);
        at[0] = c; e = reader(c, f, keep); e = lookup(e + 300, n, keep); at[1] = e + 0x900; e = reader(at[1], (f + 3) % FORMS, keep); d = room(c + 80);
        scan();
        if (R.n == 2 && R.at[0] > R.at[1]) { uintptr_t t = R.at[0]; R.at[0] = R.at[1]; R.at[1] = t; }
        if (R.load[0] < R.load[1]) changed("two readers", k, at, 2, d, 83u); else { CHECK(R.n == 2, "two readers %d: %u", k, R.n); d = room(e + 20); }
        /* B: o - 24 and o + 24 are the neighbours */
        for (int w = 0; w < 4; w++) {
            noise(); name16(n, NAME); name16(h, HELP); name16(n + 0x300, "r.Neighbour"); name16(n + 0x400, "Another help text");
            if (w < 2) {
                e = rip(c, "488d1d", o - 24); e = rip(e, "488d35", n + 0x300); e = rip(e, "488d0d", n + 0x400); e = put(e, "e800000000" "4c89f7" "4889de" "4c89e2" "e800000000");
                e = w ? rip(rip(e, "488d35", n), "488d3d", o) : rip(rip(e, "488d1d", o), "488d35", n);
                e = rip(e, "488d0d", h); e = put(e, "488d5590" "41b840000000" "c745900000c842" "4889df" "e800000000" "4c89ff" "4889de" "4c89e2" "e800000000");
                e = rip(e, "488d1d", o + 24); e = rip(e, "488d35", n + 0x300);
            } else {
                e = rip(c, "488d35", o - 24); e = put(e, w == 2 ? "e800000000" "488b0d00000000" "4885c9" "750c" "e800000000" "488b0d00000000" "488b01" "0f57d2" : "e800000000" "488b0d00000000" "488b01" "0f57d2");
                e = rip(e, "488d0d", h); e = rip(e, "488d15", n); e = put(e, "ff5010"); e = rip(e, "488d0d", h + 0x20);
                e = w == 2 ? rip(rip(e, "488905", o + 8), "48890d", o) : rip(rip(e, "48890d", o), "488905", o + 8);
                e = put(e, "4889c1" "488b10" "ff5218"); e = rip(e, "488905", o + 16); e = rip(e, "488905", o + 32);
            }
            at[1] = e + 0x700; reader(at[1], f, o + 16 - 24); at[2] = at[1] + 0x100; reader(at[2], f, o + 16 + 24);
            at[0] = at[2] + 0x100; e = reader(at[0], f, o + 16); d = room(e + 60);
            scan(); changed(w < 2 ? "start-up code" : "start-up code, inlined", k * 4 + w, at, 1, d, 75u);
        }
        /* C */
        noise(); name16(n, NAME);                                                                    /* only sets it */
        e = lookup(c, n, keep); e = rip(e, "488b1d", keep); e = put(e, "4885db" "740c" "488b03" "4889df" "ff5060"); room(e + 40);
        scan(); CHECK(R.n == 0u && us_nrest == 1u && us_rest[0] > (uintptr_t)(img + c) && ((uint8_t *)us_rest[0])[1] == 0x8B && rs_rip((uint8_t *)us_rest[0]) == (uintptr_t)(img + keep), "setter %d: %u named", k, us_nrest); untouched("setter", k);
        noise(); name16(n, NAME);                                                                    /* the register is loaded again */
        e = lookup(c, n, keep); at[0] = e; e = rip(e, FORM[f].mov, keep); e = rip(e, FORM[f].mov, keep + 0x40); e = put(put(e, FORM[f].gap), FORM[f].load); room(e + 40);
        scan(); CHECK(R.n == 0u, "register loaded again %d", k); untouched("register loaded again", k);
        noise(); name16(n, NAME);                                                                    /* a call between: rax is its answer */
        e = lookup(c, n, keep); e = rip(e, "488b05", keep); e = put(e, "e800000000" "c5fa1000"); room(e + 40);
        scan(); CHECK(R.n == 0u && !R.dropped, "the answer of a call %d: %u %u", k, R.n, R.dropped); untouched("the answer of a call", k);
        for (int w = 0; w < 5; w++) {   /* more than the address of the value: nobody is changed, the good reader neither */
            noise(); name16(n, NAME);
            e = lookup(c, n, keep); e = reader(e, f, keep); e = rip(e + 0x80, w == 1 || w == 2 ? "488b1d" : "488b05", keep);
            if (w == 0) { e = put(e, "4885c0" "7513"); e = rip(e, "488d35", n); e = put(e, "e800000000"); e = rip(e, "488905", keep); }   /* made when it is asked for the first time */
            else e = put(e, w == 1 ? "4889df" "e800000000" : w == 2 ? "488b03" "ff5010" : w == 3 ? "0f8400010000" : "7403" "4889f8");      /* handed on; its first field; a way out; one of two */
            e = put(e, w == 1 || w == 2 ? "c5fa1003" : "c5fa1000"); room(e + 40);
            scan(); CHECK(R.n == 1u && R.dropped == 1u, "doubt %d %d: %u %u", w, k, R.n, R.dropped); untouched("doubt", k * 5 + w);
        }
        noise(); name16(n, NAME);                                                                    /* too far */
        e = lookup(c, n, keep); e = rip(e, FORM[f].mov, keep); memset(img + e, 0x90, 80); e = put(e + 80, FORM[f].load); room(e + 40);
        scan(); CHECK(R.n == 0u, "too far %d", k); untouched("too far", k);
        noise(); name16(n, NAME);                                                                    /* another field, another register */
        e = lookup(c, n, keep); e = rip(e, "488b05", keep); memset(img + e, 0x90, 80); static const char *const other[] = { "c5fa104008", "c5fa1003", "c5fa10048b", "c5fa10448808", "c4c17a1000" }; e = put(e, other[k % 5]); room(e + 90);
        scan(); CHECK(R.n == 0u, "another field %d", k); untouched("another field", k);
        noise(); name16(n, NAME "X");
        e = lookup(c, n, keep); e = reader(e, f, keep); room(e + 40);
        scan(); CHECK(R.n == 0u, "longer name %d", k); untouched("longer name", k);
        noise(); name16(n, NAME); name16(h, "Another help text");                                    /* an object, but not by its help text */
        e = rip(c, "488d1d", o); e = rip(e, "488d35", n); e = rip(e, "488d0d", h); e = reader(e + 0x200, f, o + 16); room(e + 40);
        scan(); CHECK(R.n == 0u, "another help text %d", k); untouched("another help text", k);
        noise(); name16(n, NAME);                                                                    /* no dead bytes */
        e = lookup(c, n, keep); reader(e, f, keep);
        scan(); CHECK(R.n == 1u && !R.room, "no room %d: %u", k, R.n); untouched("no room", k);
        noise(); name16(n, NAME); e = lookup(c, n, keep);                                            /* nine readers */
        for (int i = 0; i < 9; i++) e = reader(e + 0x80, f, keep);
        room(e + 40);
        scan(); CHECK(R.n == US_MAX && R.dropped == 1u, "nine readers %d: %u %u", k, R.n, R.dropped); untouched("nine readers", k);
        /* D */
        noise(); name16(n, NAME);
        e = lookup(c, n, keep); at[0] = e; e = reader(e, f, keep); d = room(e + 40);
        scan(); shut = (uintptr_t)(img + at[0] + 2);
        CHECK(us_write(&R, 75u, 5) == 0u && !memcmp(img + at[0], was + at[0], 7), "closed reader %d", k);
        shut = (uintptr_t)(img + d);
        memcpy(img, was, UEND);
        CHECK(us_write(&R, 75u, 5) == 0u && !memcmp(img, was, UEND), "closed room %d", k);
        shut = 0;
        noise(); name16(n, NAME);
        e = lookup(c, n, keep); at[0] = e; e = reader(e, f, keep); at[1] = e + 0x80; e = reader(at[1], f, keep); d = room(e + 40);
        scan(); shut = (uintptr_t)(img + at[1] + 2);
        CHECK(R.n == 2u && us_write(&R, 75u, 5) == 0u && !memcmp(img + at[0], was + at[0], 7) && !memcmp(img + at[1], was + at[1], 7), "the second of two closed %d: %u", k, R.n);
        shut = 0;
    }
    /* one instruction: length, flow, the registers it names and changes (bit 0 = rax); compared with llvm-objdump over 6.8 million of 9 games */
    static const struct { const char *hex; uint32_t len; int flow; uint32_t uses, sets; } INS[] = {
        { "488b0512345678", 7, 0, 0, 1 }, { "4c8b7b10", 4, 0, 8, 0x8000 }, { "428b448308", 5, 0, 0x100 | 8, 1 }, { "41807c245c00", 6, 0, 0x1000, 0 }, { "b101", 2, 0, 0, 2 }, { "750e", 2, 2, 0, 0 },
        { "0f94c1", 3, 0, 0, 2 }, { "20ca", 2, 0, 6, 4 }, { "410fb68d71120000", 8, 0, 0x2000, 2 }, { "41c6857012000001", 8, 0, 0x2000, 0 }, { "c5fa1080cc110000", 8, 0, 1, 0 }, { "c4c17a59442440", 7, 0, 0x1000, 0 },
        { "c5fa5f05e7a69401", 8, 0, 0, 0 }, { "c5f82ec8", 4, 0, 0, 0 }, { "e811223344", 5, 1, 0, 0xFC7 }, { "ff9088000000", 6, 1, 1, 0xFC7 }, { "e911223344", 5, 3, 0, 0 }, { "0f8411223344", 6, 2, 0, 0 }, { "c3", 1, 4, 0, 0 },
        { "0f0b", 2, 4, 0, 0 }, { "ffe0", 2, 4, 1, 0 }, { "55", 1, 0, 0x20, 0 }, { "415f", 2, 0, 0, 0x8000 }, { "48b81122334455667788", 10, 0, 0, 1 }, { "49c7c400000000", 7, 0, 0, 0x1000 }, { "66c7033412", 5, 0, 8, 0 },
        { "4869c0e8030000", 7, 0, 1, 1 }, { "f7fe", 2, 0, 0x45, 5 }, { "99", 1, 0, 1, 4 }, { "48f7d8", 3, 0, 1, 1 }, { "a900010000", 5, 0, 1, 0 }, { "f3480f2ac1", 5, 0, 2, 0 }, { "c4e1fb2cc0", 5, 0, 0, 1 }, { "c5f97ec1", 4, 0, 0, 2 },
        { "c4e37914c103", 6, 0, 0, 2 }, { "0f1f840000000000", 8, 0, 1, 0 }, { "f3aa", 2, 0, 0xC7, 0xC7 }, { "4887c8", 3, 0, 3, 3 }, { "c5f877", 3, 0, 0, 0 }, { "d6", 0, 0, 0, 0 }, { "0f05", 0, 0, 0, 0 } };
    for (size_t i = 0; i < sizeof(INS) / sizeof(INS[0]); i++) {
        RsIns o; memset(img, 0x24, 32); put(0, INS[i].hex); const uint32_t len = rs_ins(img, &o);
        CHECK(len == INS[i].len && (!len || (o.flow == INS[i].flow && o.uses == INS[i].uses && o.sets == INS[i].sets)), "%s: %u flow %d uses %x sets %x", INS[i].hex, len, o.flow, o.uses, o.sets);
    }
    /* E */
    RsCmd c;
    rs_parse("ue\n", &c); CHECK(c.mode == 5 && c.pct == 0u, "ue: mode %d %u", c.mode, c.pct);
    rs_parse("ue 67\n", &c); CHECK(c.mode == 5 && c.pct == 67u, "ue 67: mode %d %u", c.mode, c.pct);
    CHECK(!c.hold, "no hold"); rs_parse("ue 75 hold\n", &c); CHECK(c.mode == 5 && c.pct == 75u && c.hold, "ue 75 hold: mode %d %u %u", c.mode, c.pct, c.hold);
    static const char *odd[] = { "ue hold", "ue 10 hold", "pct 75 hold", "ue 75 holt" }; for (int i = 0; i < 4; i++) { rs_parse(odd[i], &c); CHECK(!c.hold, "\"%s\" holds", odd[i]); }
    static const char *no[] = { "ue 10", "ue 120", "uex", "u", "ue67" };
    for (int i = 0; i < 5; i++) { rs_parse(no[i], &c); CHECK(c.mode == 0, "\"%s\" gives mode %d", no[i], c.mode); }
    static const struct { uint32_t pct; float w, h; } SIZE[] = { { 67, 1280, 720 }, { 75, 1440, 810 }, { 83, 1600, 900 }, { 50, 960, 540 }, { 100, 1920, 1080 } };
    for (int i = 0; i < 5; i++) {
        noise(); name16(NAMES + 0x100, NAME); room(reader(lookup(CODE + 0x400, NAMES + 0x100, VARS + 0x100), 0, VARS + 0x100) + 40);
        scan(); us_write(&R, SIZE[i].pct, 5);
        float v; memcpy(&v, (const void *)R.room, 4);
        volatile float a = v * 0.01f, b = v / 100.0f;
        CHECK(ceilf(1920.0f * a) == SIZE[i].w && ceilf(1080.0f * a) == SIZE[i].h && ceilf(1920.0f * b) == SIZE[i].w && ceilf(1080.0f * b) == SIZE[i].h,
              "%u%% gives %f x %f, %f x %f", SIZE[i].pct, 1920.0f * a, 1080.0f * a, 1920.0f * b, 1080.0f * b);
    }
    printf("%d failures\n", bad);
    return bad != 0;
}
"""
OUT.mkdir(parents=True, exist_ok=True)
c, bc = OUT / "t.c", OUT / "t.bc"
c.write_text(T.replace("@CORE@", core), encoding="utf-8", newline="\n")
r = subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-w", "-emit-llvm", "-c", str(c), "-o", str(bc)],
                   capture_output=True, text=True)
if r.returncode:
    print(r.stderr[:3000])
    sys.exit(1)
r = subprocess.run([str(LLVM / "lli.exe"), str(bc)], capture_output=True, text=True)
print(r.stdout[-3000:], r.stderr[-1500:])
ok = r.returncode == 0

# F
code = lambda t: "\n".join(l.split("//")[0] for l in t.splitlines())
for what, good in (
        ("the scan runs for its command only", "if (g_rs_cmd.mode != 5 || " in us),
        ("one caller, right after rs_boot", code(main).count("us_boot();") == 1 and 0 < code(main).index("us_boot();") - code(main).index("    rs_boot();") < 40),
        ("one writer", code(us).count("us_write(") == 2 and code(us).count("memcpy((void *)") == 1),
        ("the 1920x1080 scan does not run", "for (uint32_t s = 0; g_rs_cmd.mode < 4 && s < mi.segmentCount" in rs),
        ("the io thread does nothing", "if (g_rs_file ? g_rs_cmd.mode != 4 :" in rs),
        ("no log ring in plugin_load", " lg(" not in code(us))):
    if not good:
        ok = False
        print("FAIL:", what)
print("test_ue_scale:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
