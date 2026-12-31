#!/usr/bin/env python3
"""How the two read functions of libScePad are hooked (classic/source/pad_keep.h, 'padhook core') on the host.

 0. source guards: in every build since 2026-12-24 (before, only the test builds had it: the game saw what was pressed in the menu, so
    the guard that kept it out of a public build is gone); placed right behind the other hooks, before the game reads its pad; a function
    is hooked only after padhook_prologue_bad said 0; the hooks never call a twin (Ext) function; the menu's own thread says who it is.
    What the game gets of a read: test_menu_pad.py.
 1. prologue check, with the GoldHEN SDK's own disassembler (HDE64.c): ordinary prologues (frame set-up, register
    saves, the stack guard read through fs:) are accepted, with whole instructions covering at least 14 bytes;
    a relative jump or call, a RIP-relative operand, a return / trap / ud2, an indirect jump or call (another
    plugin's hook, our own pi14 jump) anywhere in the first 14 bytes are refused, with the offset.
 2. whatever the check accepts, the installer's own pi14 test (vcfg_can_patch_pi14, plugin_common.h) accepts too,
    with the same size: an accepted function is always hooked by the 14-byte absolute jump, and its stub is a
    plain copy of position-independent instructions.
 3. padhook_try: the 16-byte thunk becomes a jump to the hook, its target is called with no copy of anything, its bytes are kept for
    the unload; a function that is refused, or whose page does not open, is not touched. (The rule by which the menu's thread gave way
    to the game's reads was tested here: it is gone, the menu always reads for itself.)
    A jump of another plugin that is there already (E9 rel32, nops; the bytes of a player's log): that plugin's target is called, never the
    library behind it, and the unload puts its bytes back, but only over our own jump. When it went first (the GoldHEN SDK writes the
    library's 7 bytes and 9 of its stub) or wrote its 5 bytes again, nothing is touched. A target that is not mapped: refused.
 4. padhook_install: both functions or none, and the note of a start on trial only when they are about to be changed (review 9A, 7: a firmware
    whose functions cannot be taken had "none 1" after two starts, and no line with its bytes any more).
"""
import json
import os
import pathlib

import subprocess

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
OUT = ROOT / "build" / "tests" / "padhook"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
LLVM = pathlib.Path(CFG["llvm_bin"])
SDK = pathlib.Path(CFG["goldhen_sdk"])

src = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")
common = (ROOT / "classic" / "source" / "plugin_common.h").read_text(encoding="utf-8")

# 0. source guards
keep = (ROOT / "classic" / "source" / "pad_keep.h").read_text(encoding="utf-8")
stack = []   # per open #if: True when this branch is inside '#if VCFG_DEV_REMOTE'
seen = 0
for no, line in enumerate(src.splitlines(), 1):
    s = line.strip()
    if s.startswith("#if"):
        stack.append("VCFG_DEV_REMOTE" in s)
    elif s.startswith("#endif"):
        stack.pop()
    elif s.startswith(("padhook_install();", "padhook_remove();", "padhook_holds();", '#include "pad_keep.h"')):
        assert not any(stack), f"main.c:{no} is not in the public build: {s}"
        seen += 1
assert not stack and seen == 4, seen
assert "#if" not in keep
assert src.index('STAGE("hooks installed");') < src.index("    padhook_install();")
tri = keep[keep.index("static int padhook_try("):]
tri = tri[:tri.index("\n}\n")]
assert tri.index("padhook_prologue_bad(") < tri.index("vcfg_hook_install(")
for name in ("padhook_read_state", "padhook_read"):
    body = keep[keep.index(f"static int32_t {name}("):]
    body = body[:body.index("\n}\n")]
    assert "Ext" not in body and body.count("pad_game_read(") == 1 and "slot >= 0" in body
poll = src[src.index("static void *pad_poll_thread(void *arg)"):]
poll = poll[:poll.index("\n}\n")]
assert "g_pad_menu_tid, scePthreadGetthreadid()" in poll

block = keep[keep.index("/* padhook core */"):keep.index("/* end padhook core */")]
tryfn = keep[keep.index("// 1 hooked, 0 refused"):keep.index("/* pad note core")]
inst = keep[keep.index("static int padhook_fit("):]
inst = "\n".join(l for l in inst.splitlines() if not l.startswith("//"))
hexfn = keep[keep.index("static void padhook_hex("):keep.index("// 1 hooked, 0 refused")]
jump = common[common.index("static inline void vcfg_write_pi14_jump"):common.index("static inline void *vcfg_hook_install(")]
l2 = common[common.index("static inline int vcfg_is_l2_thunk"):common.index("static inline void vcfg_build_stub")]
pi14 = l2 + common[common.index("static inline int vcfg_can_patch_pi14"):common.index("static inline void vcfg_write_pi14_jump")]

C = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "HDE64.h"
#define ASSERT(x) do { if (!(x)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
''' + block + pi14 + jump + r"""
typedef struct { int n; } Detour;
#define VM_PROT_ALL 7
static int g_closed, g_opened, g_installs, g_stub = 1;
static int sceKernelMprotect(void *p, size_t n, int prot) { g_opened++; return g_closed ? -1 : 0; }
static void *vcfg_hook_install(Detour *d, uint64_t fn, void *hk, const char *name) { g_installs++; return g_stub ? hk : NULL; }
""" + hexfn + tryfn + r"""
static uint8_t f_state[64], f_read[64], g_padsave_s[16], g_padsave_r[16];
#define scePadReadState f_state
#define scePadRead f_read
static Detour Detour_scePadReadState, Detour_scePadRead;
static int g_padhook_s, g_padhook_r, g_pad_tries = -1, g_notes, g_note, g_unreadable; static uintptr_t g_padimpl_s, g_padimpl_r; static char g_line[400];
static uintptr_t g_nowhere;
static int vcfg_va_readable(uintptr_t va, size_t n) { return !g_unreadable && va != g_nowhere; }
static int pad_note(int n) { g_notes++; g_note = n; return 1; }
static int padhook_may(void) { g_pad_tries = 1; pad_note(1); return 1; }
#define STAGE(...) snprintf(g_line, sizeof(g_line), __VA_ARGS__)
#define UNHOOK(x) ((void)0)
static int32_t padhook_read_state(int32_t h, void *d) { return 0; }
static int32_t padhook_read(int32_t h, void *d, int32_t n) { return 0; }
""" + inst + r'''
/* a vector is 'bytes' followed by int3 padding, so a check that runs past it stops on a trap */
static int check(const char *hex, size_t *len, size_t *at)
{
    static uint8_t b[64];
    size_t n = 0;
    memset(b, 0xCC, sizeof(b));
    for (const char *p = hex; p[0] && p[1]; ) {
        if (*p == ' ') { p++; continue; }
        unsigned v; sscanf(p, "%2x", &v); b[n++] = (uint8_t)v; p += 2;
    }
    int r = padhook_prologue_bad(b, 14, len, at);
    if (r == 0) {   /* 2: the installer takes its pi14 path for the same bytes */
        size_t ins = 0;
        ASSERT(vcfg_can_patch_pi14((uint64_t)(uintptr_t)b, "t", &ins) == 1 && ins == *len);
    }
    return r;
}
int main(void)
{
    size_t len = 0, at = 0;
    /* 1. accepted */
    ASSERT(check("55 4889e5 4157 4156 53 4883ec18 4889fb", &len, &at) == 0 && len == 16);
    ASSERT(check("55 4889e5 4883ec20 64488b042528000000", &len, &at) == 0 && len == 17);   /* fs:[0x28] is absolute */
    ASSERT(check("48895c2408 4889742410 48897c2418", &len, &at) == 0 && len == 15);
    /* 1. refused: a thunk that sets a flag and jumps (what the Ext twins are believed to look like) */
    ASSERT(check("31c9 e910000000", &len, &at) == 2 && at == 2);
    ASSERT(check("b901000000 e900000000", &len, &at) == 2 && at == 5);
    ASSERT(check("e900100000 90909090909090909090", &len, &at) == 2 && at == 0);          /* another plugin's E9 hook */
    ASSERT(check("55 e800000000 4889e5 4883ec10", &len, &at) == 2 && at == 1);
    ASSERT(check("55 4889e5 7505 4883ec10 90909090", &len, &at) == 2 && at == 4);
    ASSERT(check("55 0f8410000000 4883ec10 9090", &len, &at) == 2 && at == 1);
    ASSERT(check("55 488b0500100000 4889e5 9090", &len, &at) == 3 && at == 1);            /* mov rax,[rip+x] */
    ASSERT(check("488d0d00000000 55 4889e5 909090", &len, &at) == 3 && at == 0);          /* lea rcx,[rip] */
    ASSERT(check("ff2500000000 1122334455667788", &len, &at) == 3 && at == 0);            /* jmp [rip]: SDK x64 jump */
    ASSERT(check("48b81122334455667788 ffe0 9090", &len, &at) == 5 && at == 10);         /* our own pi14 jump */
    ASSERT(check("55 4889e5 ffd0 4883ec10 909090", &len, &at) == 5 && at == 4);           /* call rax */
    ASSERT(check("31c0 c3", &len, &at) == 4 && at == 2);
    { int r = check("55 0f0b", &len, &at); ASSERT(r != 0 && at == 1);                     /* ud2 */
      printf("  ud2 -> reason %d at +%u\n", r, (unsigned)at); }
    ASSERT(check("55 4889e5 0f05 90909090909090", &len, &at) == 4 && at == 4);            /* syscall */
    ASSERT(check("4889f8", &len, &at) == 4 && at == 3);                                   /* runs into the padding */
    ASSERT(check("06 909090909090909090909090909090", &len, &at) == 1 && at == 0);       /* invalid in 64-bit */
    { int r = check("c5f877 909090909090909090909090", &len, &at); ASSERT(r != 0);        /* VEX: never accepted */
      printf("  VEX vzeroupper -> reason %d at +%u\n", r, (unsigned)at); }
    /* the thunks seen on the owner's console 2026-11-18 (bytes from the PADHOOK: REFUSED line) */
    {
        static const uint8_t rs[16] = { 0x31,0xd2,0xe9,0x49,0xec,0xff,0xff,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90 };
        static const uint8_t rd[16] = { 0x31,0xc9,0xe9,0xe9,0xed,0xff,0xff,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90 };
        static const uint8_t rse[16] = { 0xba,0x01,0x00,0x00,0x00,0xe9,0x26,0xec,0xff,0xff,0x90,0x90,0x90,0x90,0x90,0x90 };
        int64_t d = 0;
        if (!padhook_thunk(rs, 0xD2, &d) || d != 7 + (int64_t)(int32_t)0xffffec49) { printf("FAILED thunk ReadState %lld\n", (long long)d); return 1; }
        if (!padhook_thunk(rd, 0xC9, &d) || d != 7 + (int64_t)(int32_t)0xffffede9) { printf("FAILED thunk Read %lld\n", (long long)d); return 1; }
        if (padhook_thunk(rs, 0xC9, &d) || padhook_thunk(rd, 0xD2, &d) || padhook_thunk(rse, 0xD2, &d)) { printf("FAILED thunk: wrong register or the Ext twin accepted\n"); return 1; }
        uint8_t x[16]; memcpy(x, rs, 16); x[9] = 0xC3;            /* something after the jump that is not padding */
        if (padhook_thunk(x, 0xD2, &d)) { printf("FAILED thunk: bytes after the jump are not nops\n"); return 1; }
        memcpy(x, rs, 16); x[2] = 0xEB;
        if (padhook_thunk(x, 0xD2, &d)) { printf("FAILED thunk: not a near jump\n"); return 1; }
        memcpy(x, rs, 16); x[3] = 0xf9; x[4] = x[5] = x[6] = 0xff;   /* a jump to itself: distance 0 */
        if (padhook_thunk(x, 0xD2, &d)) { printf("FAILED thunk: zero distance\n"); return 1; }
        /* another plugin's jump, from a player's log (2.38-beta2, 2026-12-26) */
        static const uint8_t js[16] = { 0xe9,0xfb,0x3e,0xb4,0x7f,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90 };
        if (padhook_thunk(js, 0xD2, &d) != 2 || d != 5 + (int64_t)0x7fb43efb || padhook_thunk(js, 0xC9, &d) != 2 || padhook_thunk(rs, 0xD2, &d) != 1) { printf("FAILED jump of another plugin\n"); return 1; }
        memcpy(x, js, 16); x[12] = 0xC3;
        if (padhook_thunk(x, 0xD2, &d)) { printf("FAILED jump: something behind it\n"); return 1; }
        memcpy(x, js, 16); x[1] = 0x03; x[2] = x[3] = x[4] = 0;      /* into its own nops */
        if (padhook_thunk(x, 0xD2, &d)) { printf("FAILED jump into itself\n"); return 1; }
    }
    /* 3. padhook_try */
    {
        static const uint8_t thunk[16] = { 0x31,0xd2,0xe9,0x49,0xec,0xff,0xff,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90 };
        static const uint8_t plain[16] = { 0x55,0x48,0x89,0xe5,0x41,0x57,0x41,0x56,0x53,0x48,0x83,0xec,0x18,0x48,0x89,0xfb };
        static const uint8_t other[16] = { 0xff,0x25,0x00,0x00,0x00,0x00,0x11,0x22,0x33,0x44,0x55,0x66,0x77,0x88,0x90,0x90 };   /* another plugin was there first */
        uint8_t f[32], save[16]; char why[64]; uintptr_t impl = 0, hk = 0x1122334455667788ull; Detour d;
        memcpy(f, thunk, 16);
        ASSERT(padhook_try(&d, (uintptr_t)f, (void *)hk, "f", why, sizeof(why), 0xD2, &impl, save) == 1 && !g_installs);
        ASSERT(impl == (uintptr_t)f + 7 - 0x13b7 && !memcmp(save, thunk, 16));
        ASSERT(f[0] == 0x48 && f[1] == 0xB8 && !memcmp(f + 2, &hk, 8) && f[10] == 0xFF && f[11] == 0xE0 && f[15] == 0x90);
        memcpy(f, thunk, 16); impl = 0; g_closed = 1;
        ASSERT(!padhook_try(&d, (uintptr_t)f, (void *)hk, "f", why, sizeof(why), 0xD2, &impl, save) && !impl && !memcmp(f, thunk, 16)); g_closed = 0;
        g_opened = 0; memcpy(f, other, 16);
        ASSERT(!padhook_try(&d, (uintptr_t)f, (void *)hk, "f", why, sizeof(why), 0xD2, &impl, save) && !impl && !memcmp(f, other, 16) && !g_opened && !g_installs);
        ASSERT(!padhook_try(&d, 0, (void *)hk, "f", why, sizeof(why), 0xD2, &impl, save) && !impl && !g_opened);
        memcpy(f, plain, 16);
        ASSERT(padhook_try(&d, (uintptr_t)f, (void *)hk, "f", why, sizeof(why), 0xD2, &impl, save) == 1 && !impl && g_installs == 1);
    }
    /* 4. padhook_install */
    {
        static const uint8_t ts[16] = { 0x31,0xd2,0xe9,0x49,0xec,0xff,0xff,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90 }, tr[16] = { 0x31,0xc9,0xe9,0xe9,0xed,0xff,0xff,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90 };
        static const uint8_t odd[16] = { 0x33,0xd2,0xe9,0x49,0xec,0xff,0xff,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90 }, plain[16] = { 0x55,0x48,0x89,0xe5,0x41,0x57,0x41,0x56,0x53,0x48,0x83,0xec,0x18,0x48,0x89,0xfb };
        const struct { const uint8_t *s, *r; int closed, unreadable, stub, hooks, note; } c[] = {      /* note: what the disk says at the end, -9 = nothing was written */
            { ts, tr, 0, 0, 1, 2, 1 }, { odd, odd, 0, 0, 1, 0, -9 }, { ts, odd, 0, 0, 1, 0, -9 }, { odd, tr, 0, 0, 1, 0, -9 }, { ts, tr, 1, 0, 1, 0, -9 }, { ts, tr, 0, 1, 1, 0, -9 },
            { plain, plain, 0, 0, 1, 2, 1 }, { plain, tr, 0, 0, 0, 0, 0 }, { ts, plain, 0, 0, 0, 1, 1 } };
        for (int i = 0; i < 9; i++) {
            memcpy(f_state, c[i].s, 16); memcpy(f_read, c[i].r, 16); g_closed = c[i].closed; g_unreadable = c[i].unreadable; g_stub = c[i].stub; g_note = -9; g_notes = g_padhook_s = g_padhook_r = 0; g_line[0] = 0;
            padhook_install();
            if (g_padhook_s + g_padhook_r != c[i].hooks || g_note != c[i].note) { printf("case %d: %d %d, note %d: %s\n", i, g_padhook_s, g_padhook_r, g_note, g_line); return 1; }
            ASSERT(!strncmp(g_line, c[i].hooks == 2 ? "PADHOOK: hooked scePadReadState (" : c[i].hooks ? "PADHOOK: REFUSED in half" : "PADHOOK: REFUSED scePad", 24 - 2 * (c[i].hooks == 0)));
            if (!c[i].hooks) ASSERT(!memcmp(f_state, c[i].s, 16) && !memcmp(f_read, c[i].r, 16));
            if (c[i].s == odd) ASSERT(strstr(g_line, "33d2e949ecffff"));      /* every start says how the library begins */
            if (c[i].s == ts) { padhook_remove(); ASSERT(!memcmp(f_state, ts, 16)); }
        }
    }
    /* another plugin was there first */
    {
        static const uint8_t lib[16] = { 0x31,0xd2,0xe9,0x49,0xec,0xff,0xff,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90 }, tr[16] = { 0x31,0xc9,0xe9,0xe9,0xed,0xff,0xff,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90,0x90 };
        uint8_t js[16], jr[16], sdk[16];
        memset(js, 0x90, 16); js[0] = 0xE9; js[1] = 0x00; js[2] = 0x10; js[3] = js[4] = 0; memcpy(jr, js, 16); jr[2] = 0x20;
        memcpy(sdk, lib, 7); memcpy(sdk + 7, "\xff\x25\0\0\0\0\x11\x22\x33", 9);   /* what Detour_RestoreFunction of the SDK writes for a 7-byte prologue */
        g_closed = g_unreadable = 0; g_stub = 1;
        for (int i = 0; i < 6; i++) {
            const int both = i != 3;   /* 3: that plugin has only the one function */
            memcpy(f_state, js, 16); memcpy(f_read, both ? jr : tr, 16); g_padhook_s = g_padhook_r = 0; g_padimpl_s = g_padimpl_r = 0; g_line[0] = 0;
            g_nowhere = i == 4 ? (uintptr_t)f_state + 0x1005 : i == 5 ? (uintptr_t)f_read + 0x2005 : 0;
            padhook_install();
            if (i >= 4) { ASSERT(!g_padhook_s && !g_padhook_r && !memcmp(f_state, js, 16) && !memcmp(f_read, jr, 16) && strstr(g_line, "to nowhere")); continue; }
            ASSERT(g_padhook_s && g_padhook_r && f_state[0] == 0x48 && f_read[0] == 0x48 && strstr(g_line, "another plugin's jump"));
            ASSERT(g_padimpl_s == (uintptr_t)f_state + 0x1005 && g_padimpl_r == (both ? (uintptr_t)f_read + 0x2005 : (uintptr_t)f_read + 7 - 0x1217));   /* it is called, not the library behind it */
            if (i == 1) { memcpy(f_state, sdk, 16); memcpy(f_read, tr, 16); }        /* it was unloaded first */
            if (i == 2) { memcpy(f_state, js, 5); memcpy(f_read, jr, 5); }           /* it has written its jump again */
            uint8_t s0[16], r0[16]; memcpy(s0, f_state, 16); memcpy(r0, f_read, 16);
            padhook_remove();
            if (i == 0 || i == 3) ASSERT(!memcmp(f_state, js, 16) && !memcmp(f_read, both ? jr : tr, 16));   /* its own bytes are back */
            else ASSERT(!memcmp(f_state, s0, 16) && !memcmp(f_read, r0, 16));
            ASSERT(!g_padhook_s && !g_padhook_r);
        }
        g_nowhere = 0;
    }
    printf("test_padhook: source guards, prologue check (accepts %d, refuses 17), same as the pi14 installer, padhook_try, padhook_install: OK\n", 3);
    return 0;
}
'''
OUT.mkdir(parents=True, exist_ok=True)
cf = OUT / "padhook.c"
cf.write_text(C, encoding="utf-8")
cc = [str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-w", "-emit-llvm", "-c", f"-I{SDK / 'include'}"]
subprocess.run(cc + [str(cf), "-o", str(OUT / "padhook.bc")], check=True)
subprocess.run(cc + [str(SDK / "source" / "HDE64.c"), "-o", str(OUT / "hde64.bc")], check=True)
subprocess.run([str(LLVM / "llvm-link.exe"), str(OUT / "padhook.bc"), str(OUT / "hde64.bc"), "-o", str(OUT / "all.bc")], check=True)
subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(OUT / "all.bc")], check=True)
