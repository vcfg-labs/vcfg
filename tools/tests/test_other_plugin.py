#!/usr/bin/env python3
"""OTHER PLUGIN (classic/source/other_plugin.h): a second plugin is found by who calls, the module list may not have it.

The core is compiled unchanged. Names of modules and the kinds of callers are the ones of the crash reports (28.12.2026).
"""
import sys

import test_cvosd as C
from test_other_fg import OTHER_FG_PRX

SRC = C.MAIN_C
ROOT = __file__.replace("\\", "/").rsplit("/tools/", 1)[0]
H = open(ROOT + "/classic/source/other_plugin.h", encoding="utf-8").read().replace("\r\n", "\n")
OTHER_FG_H = open(ROOT + "/overlay/other_fg.h", encoding="utf-8").read().replace("#pragma once\n", "")
CORE = H[H.index("/* other plugin core"):H.index("/* end other plugin core */")]

TICK = r"""
    /* the real look of the io thread and the real line of the report. Each address is looked at once */
    static const struct { const char *name; int hooked, screen; const char *log, *report; } k[] = {
        { "Il2CppUserAssemblies.prx", 0, 0, "asks for it itself", "" },
        { "libSceFont.sprx",          0, 0, "", "" },
        { "xemo_payload.prx",         1, 0, "OTHER PLUGIN: 'xemo_payload.prx'", "  OTHER_PLUGIN: 'xemo_payload.prx' stands" },
        { "libfmod.prx",              0, 0, "asks for it itself", "  OTHER_PLUGIN: 'xemo_payload.prx' stands" },     /* what was found stays */
        { OTHER_FG,                   0, 1, "OTHER PLUGIN: '" OTHER_FG "'", "  OTHER_PLUGIN: '" OTHER_FG "' stands" },
    };
    OP_HOOKED(sceKernelAllocateDirectMemory);
    CK(!op_io_tick() && !g_out[0]); OP_REPORT(1, 2); CK(!g_out[0]);
    for (unsigned i = 0; i < sizeof(k) / sizeof(k[0]); i++) {
        g_op_at[i] = 0x80001234u + i * 0x10000u; g_name = k[i].name; g_op_entry[0] = (uint8_t)(g_real[0] ^ (k[i].hooked ? 0xffu : 0u));
        OP_REPORT(1, 2);
        CK(i ? !strncmp(g_out, k[i - 1].report, strlen(k[i - 1].report)) && (g_out[0] != 0) == (k[i - 1].report[0] != 0) : !g_out[0]);     /* an address nobody has looked at is no plugin */
        g_out[0] = 0;
        CK(op_io_tick() == k[i].screen); CK(k[i].log[0] ? strstr(g_out, k[i].log) != NULL : !g_out[0]);
        CK((strstr(g_out, "OTHER") != NULL) == (k[i].hooked || k[i].screen));
        g_out[0] = 0; CK(!op_io_tick() && !g_out[0]);
        OP_REPORT(1, 2); CK(k[i].report[0] ? !strncmp(g_out, k[i].report, strlen(k[i].report)) : !g_out[0]); g_out[0] = 0;
    }
"""

CODE = r"""
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define OTHER_FG "@OTHER_FG@"
@OTHER_FG_H@
@CORE@
#include <stdarg.h>
typedef struct { void *unk01, *unk02; char name[32]; } OrbisKernelVirtualQueryInfo;
static char g_out[512];
static const char *g_name = "";
static uint8_t g_real[16] = { 0xE9, 1, 2, 3, 4, 5, 6, 7 };
#define sceKernelAllocateDirectMemory g_real
static uintptr_t g_self_mod_s, g_self_mod_e;
static int sceKernelVirtualQuery(const void *a, int f, OrbisKernelVirtualQueryInfo *q, size_t n) { (void)a; (void)f; (void)n; q->unk01 = (void *)0x80000000u; snprintf(q->name, sizeof(q->name), "%s", g_name); return 0; }
static void crash_write_both(int c, int b, const char *f, ...) { va_list v; (void)c; (void)b; va_start(v, f); vsnprintf(g_out, sizeof(g_out), f, v); va_end(v); }
#define STAGE(...) snprintf(g_out, sizeof(g_out), __VA_ARGS__)
@REST@
#define CK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); bad = 1; } } while (0)
int main(void)
{
    int bad = 0;
    volatile uintptr_t at[OP_CALLS] = { 0 };
    const uintptr_t gs = 0x400000u, ge = 0x2400000u, ss = 0x90000000u, se = 0x90200000u;
    /* the game's own calls and ours are never kept */
    for (uintptr_t a = gs; a < ge; a += 0x10001u) CK(!op_note(at, a, gs, ge, ss, se));
    CK(!op_note(at, ss, gs, ge, ss, se) && !op_note(at, se - 1u, gs, ge, ss, se) && !at[0]);
    CK(!op_note(at, 0u, gs, ge, ss, se) && !at[0]);
    /* the bounds are not known: nothing is claimed */
    CK(!op_note(at, 0x80001234u, 0u, 0u, ss, se) && !op_note(at, 0x80001234u, gs, ge, 0u, 0u) && !at[0]);
    /* the edges belong to somebody else */
    CK(op_note(at, ge, gs, ge, ss, se) && op_note(at, se, gs, ge, ss, se) && at[0] == ge && at[1] == se);
    /* each address once, and no more than there is room for */
    for (int k = 0; k < 3; k++) for (uintptr_t i = 0; i < 40u; i++) op_note(at, 0x80000000u + i * 16u, gs, ge, ss, se);
    for (int i = 2; i < OP_CALLS; i++) CK(at[i] == 0x80000000u + (uintptr_t)(i - 2) * 16u);

    CK(op_kind(OTHER_FG, 1) == OP_FRAMES && op_kind(OTHER_FG, 0) == OP_FRAMES);
    /* they are in players' games too, and make no frames: nothing on the screen. The last ones are the game's own: a plugin only when the jump says so */
    static const char *const other[] = { "aio_fix_505.prx", "game_patch.prx", "xemo_payload.prx", "BeachMenu156.prx", "AkSoundEngine.prx", "Il2CppUserAssemblies.prx", "libfmod.prx" };
    for (unsigned i = 0; i < sizeof(other) / sizeof(other[0]); i++) CK(op_kind(other[i], 0) == OP_ASKS && op_kind(other[i], 1) == OP_PLUGIN);
    /* the system's own */
    static const char *const sys[] = { "libSceFont.sprx", "libSceFios2.prx", "libkernel_sys.sprx", "libc.prx" };
    for (unsigned i = 0; i < sizeof(sys) / sizeof(sys[0]); i++) CK(op_kind(sys[i], 0) == OP_NOTHING && op_kind(sys[i], 1) == OP_NOTHING);
    /* no name: only the jump says that somebody is there */
    CK(op_kind("", 0) == OP_NOTHING && op_kind("anon:0123", 0) == OP_NOTHING && op_kind("", 1) == OP_PLUGIN);
    @TICK@
    printf(bad ? "FAILED\n" : "OK\n");
    return bad;
}
"""


def main() -> int:
    print(C.run_c("other_plugin", CODE.replace("@OTHER_FG@", OTHER_FG_PRX).replace("@OTHER_FG_H@", OTHER_FG_H).replace("@CORE@", CORE).replace("@REST@", H[H.index("static volatile uintptr_t g_op_at"):]).replace("@TICK@", TICK)).strip())
    d = open(ROOT + "/classic/source/debug_hooks.h", encoding="utf-8").read().replace("\r\n", "\n")
    i = d.index("HOOK32(sceKernelAllocateDirectMemory);")
    assert d[i:].split("\n")[1].strip() == "OP_HOOKED(sceKernelAllocateDirectMemory);", "our jump is kept right behind its writing"
    h = C.extract_func(d, "int32_t sceKernelAllocateDirectMemory_hook(")
    assert h.count("OP_CALLER(caller);") == 1 and h.rindex("if (!own_alloc_now()) {", 0, h.index("OP_CALLER(caller);")) > 0, "the game's requests only"
    assert SRC.index('#include "other_plugin.h"') < SRC.index('#include "debug_hooks.h"')
    assert SRC.index("if (op_io_tick() && !g_other_fg) g_other_fg = 1;") < SRC.index("vn_event_s(VN_OTHER_FG,"), "the same notice, once"
    print("test_other_plugin: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
