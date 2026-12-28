// OTHER PLUGIN: who stands between the game and us (28.12.2026).
//
// The check by name (debug_hooks.h, crash_load_modules) needs the plugin in the module list. In 109 of 146 crash reports with a second
// plugin the list held the game's own modules only, and nothing was said. A plugin that hooked sceKernelAllocateDirectMemory after us
// is seen without the list: the game's requests come to us from ITS code. The mapping of that address has the file's name.
//
// The hook only keeps the address of a call from outside the game's image and ours (a few compares, 8 addresses at the most); the io
// thread looks at it. Two facts are written down: the module, and whether the first bytes of the system function are still our jump.
// If they are not, that module has hooked the function. If they are, it only asks for memory itself: a game's own library does too.
// The words OTHER PLUGIN, in the log and in the crash report (OTHER_PLUGIN), are for a foreign jump or a plugin known by its name. A module
// that only asks may be the game's own (Il2CppUserAssemblies.prx, a sound library): it gets a line of its own, "asks for DirectMemory itself".
// The screen speaks of a plugin that generates frames only (other_fg.h knows the name of its mapping).
// NOT seen: a plugin that hooked the function before us (we are called first then), unless the module list has it.
#pragma once
#include "../../overlay/other_fg.h"
/* other plugin core (pure: tools/tests/test_other_plugin.py compiles it on the PC) */
#define OP_CALLS 8
enum { OP_NOTHING, OP_ASKS, OP_PLUGIN, OP_FRAMES };   // nothing to say; a module that asks for itself; a plugin; it generates frames too: the screen as well
// 1 = this address is new and was kept. text_s..text_e: the game's image, self_s..self_e: ours.
static int op_note(volatile uintptr_t *at, uintptr_t c, uintptr_t text_s, uintptr_t text_e, uintptr_t self_s, uintptr_t self_e)
{
    if (!c || text_e <= text_s || self_e <= self_s) return 0;             // not known whose code is whose
    if ((c >= text_s && c < text_e) || (c >= self_s && c < self_e)) return 0;
    for (int i = 0; i < OP_CALLS; i++) {
        uintptr_t is = __atomic_load_n(&at[i], __ATOMIC_ACQUIRE);
        if (!is && __atomic_compare_exchange_n(&at[i], &is, c, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return 1;
        if (is == c) return 0;
    }
    return 0;
}
static int op_ends(const char *s, const char *end)
{
    const size_t n = strlen(s), m = strlen(end);
    return n >= m && !strcmp(s + n - m, end);
}
static int op_kind(const char *name, int hooked)   // name of the mapping; hooked: the system function does not start with our jump any more
{
    if (other_fg_module(name)) return OP_FRAMES;
    if (op_ends(name, ".sprx") || !strncmp(name, "libSce", 6) || !strncmp(name, "libkernel", 9) || !strncmp(name, "libc.", 5)) return OP_NOTHING;   // the system's own
    return hooked ? OP_PLUGIN : op_ends(name, ".prx") ? OP_ASKS : OP_NOTHING;
}
/* end other plugin core */

static volatile uintptr_t g_op_at[OP_CALLS];
static uintptr_t g_op_text_s, g_op_text_e;     // the game's image, debug_hooks_install
static uint8_t g_op_entry[8];                  // the first bytes of the system function with our jump in them
static int g_op_have;
static char g_op_name[32];                     // the plugin that was found last, for the crash report
static uintptr_t g_op_from;                    // its call; 0 = none was found
#define OP_HOOKED(fn) do { memcpy(g_op_entry, (const void *)(uintptr_t)(fn), sizeof(g_op_entry)); g_op_have = 1; } while (0)
#define OP_IMAGE(s, e) do { g_op_text_s = (s); g_op_text_e = (e); } while (0)
#define OP_CALLER(c) op_note(g_op_at, (uintptr_t)(c), g_op_text_s, g_op_text_e, g_self_mod_s, g_self_mod_e)

#define OP_REPORT(c, b) do { if (g_op_from) crash_write_both(c, b, "  OTHER_PLUGIN: '%s' stands in front of AllocateDirectMemory, caller 0x%lx\n", g_op_name, (unsigned long)g_op_from); } while (0)

static int op_io_tick(void)   // io thread: the next address nobody has looked at yet. 1 = tell the player
{
    static int done;
    if (done >= OP_CALLS) return 0;
    const uintptr_t c = __atomic_load_n(&g_op_at[done], __ATOMIC_ACQUIRE);
    if (!c) return 0;
    done++;
    OrbisKernelVirtualQueryInfo vq;
    memset(&vq, 0, sizeof(vq));
    if (sceKernelVirtualQuery((const void *)c, 0, &vq, sizeof(vq)) != 0) return 0;
    char name[32];
    snprintf(name, sizeof(name), "%.31s", vq.name);
    const int hooked = g_op_have && memcmp(g_op_entry, (const void *)(uintptr_t)sceKernelAllocateDirectMemory, sizeof(g_op_entry)) != 0;
    const int kind = op_kind(name, hooked);
    if (kind == OP_NOTHING) return 0;
    if (kind == OP_ASKS) {
        STAGE("DirectMemory: '%s' asks for it itself (caller 0x%lx, +0x%lx in its mapping), a module of the game or a plugin", name, (unsigned long)c, (unsigned long)(c - (uintptr_t)vq.unk01));
        return 0;
    }
    memcpy(g_op_name, name, sizeof(g_op_name));
    g_op_from = c;
    STAGE("OTHER PLUGIN: '%s' asks for DirectMemory (caller 0x%lx, +0x%lx in its mapping), the system function starts with %s", name, (unsigned long)c,
          (unsigned long)(c - (uintptr_t)vq.unk01), !g_op_have ? "bytes we did not keep" : hooked ? "a jump that is not ours: it has hooked it too" : "our jump: its own request");
    return kind == OP_FRAMES;
}
