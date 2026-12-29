#!/usr/bin/env python3
"""Issue #61 (CUSA24705, 2.36 field reports 819BD5 / B939CE): a game block the kernel places inside a live shave tail.

1. shave_alias_tail_end truth table (pure helper in classic/source/debug_hooks.h).
2. Replay of the 819BD5 / B939CE shave + kernel block sequence through the real record_shave_entry / shave_alias_guard /
   find_shave_for_batch_entry / handle_release_dm_common (shave loop) code: a kernel-returned phys is never a tail-only
   BatchMap entry and its release goes to the kernel, not 'shave-tail-sub' (which unmapped the game's live VA).
   A tail the kernel never re-issued (CUSA10213 / CUSA11260 / CUSA12607 tail-page releases) keeps the tail path, and
   CUSA04529-family audio_fix keeps its pre-shaved tail (Alloc 5 lands there by design), and so does any boot-phase
   shave (no flip, no GPU): boot arenas are mapped after the next allocation lands at the cut, and their straddle Map
   needs the full tail (test_lowmem_valve multi-arena).
3. Static: shave_game_alloc refuses a runtime real shave for CUSA24705 (family CUSA28561) before release_pbuf, logged
   once; the AllocDM hook runs the alias guard on every game success.
Compiled with the host C compiler (gcc / cc / clang on PATH; skipped with a message when none).
"""
from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

import test_lowmem_valve as lv  # noqa: E402  (host_text: the console's 64-bit long)

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOOKS_H = (ROOT / "classic" / "source" / "debug_hooks.h").read_text(encoding="utf-8")


def between(src: str, a: str, b: str) -> str:
    s = src.find(a)
    assert s >= 0, f"start marker not found: {a}"
    e = src.find(b, s + len(a))
    assert e > s, f"end marker not found: {b}"
    return src[s:e]


def c_function(text: str, name: str) -> str:
    m = re.search(r"^static [^\n]*\b" + re.escape(name) + r"\([^\n]*\)\r?\n\{", text, re.M)
    assert m, f"function {name} not found"
    pos = text.index("{", m.start())
    depth, end = 1, pos + 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[m.start():end]


def check_static() -> None:
    helper = c_function(HOOKS_H, "shave_no_runtime_real_title")
    assert '"CUSA24705"' in helper and 'VCFG_TITLE_IS(g_title_id, "CUSA28561")' in helper
    shave = c_function(HOOKS_H, "shave_game_alloc")
    refuse = shave.find("shave_no_runtime_real_title()")
    assert refuse > 0, "shave_game_alloc must refuse the runtime real shave for CUSA24705"
    cond = shave[shave.rfind("if (", 0, refuse):refuse]
    assert "!boot_phase" in cond and "shave_av >= 0x4000u" in cond, "only post-boot real shaves are refused"
    blk = shave[refuse:shave.find("}\n    }", refuse)]
    assert "g_shave_rt_refused_logged" in blk and "STAGE(" in blk and "return (int32_t)0x80020023u;" in blk
    assert refuse < shave.find("release_pbuf()") and refuse < shave.find("hibernate_flex_work()"), \
        "refused before the plugin gives anything back"
    hook = between(HOOKS_H, "int32_t sceKernelAllocateDirectMemory_hook(", "static Detour Detour_sceKernelMapDirectMemory2")
    tail = hook[hook.rfind("shave_alias_guard(") - 400:]
    assert "r == 0 && phys" in tail and "shave_alias_guard(*phys, len);" in tail
    assert "SHAVE ALIAS: game block phys=" in c_function(HOOKS_H, "shave_alias_guard")
    print("static: passed")


HARNESS = r"""
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#define off_t int64_t   /* 32 bits on Windows */
#include "title_families.h"
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #c); exit(1); } } while (0)
#define SPARE_GAME_MEM(phys, len) ((void)0)
#define SPARE_GAME_REL(phys, len) ((void)0)
#define SPARE_CALL(ours) ((void)0)
#define SPARE_SWAP_REL(phys, len, checked) ((void)0)
#define SHAVE_MAX 512
static char g_title_id[16] = "CUSA00000";
static struct { int audio_fix; } g_cfg;
static int g_stage_alias = 0;
#define STAGE(...) do { if (strstr(#__VA_ARGS__, "SHAVE ALIAS")) g_stage_alias++; printf(__VA_ARGS__); printf("\n"); } while (0)
static void api_ring_push(const char *fmt, ...) { printf("ring: %s\n", fmt); }
static int scePthreadGetthreadid(void) { return 1001; }
#include "own_alloc.h"
static uint32_t g_flips = 1;   /* runtime unless a case says boot */
static int g_gpu_state = 0;
static uint32_t g_dbg_releases = 0;
static int g_mem_hibernating = 0;
static void try_recover_hibernated_work(void) {}
static size_t g_af_preshave_len = 0;
static int g_c10249_tail_pending = 0;
static int g_unmaps = 0;
static int g_munmaps = 0;
static size_t g_munmap_bytes = 0;
static uintptr_t g_munmap_last = 0;
static int sceKernelMunmap(void *va, size_t len) { g_munmaps++; g_munmap_bytes += len; g_munmap_last = (uintptr_t)va; return 0; }
__FLEX__
static void unmap_shave_flex_vmaps(long s, long e) { g_unmaps++; real_unmap_shave_flex_vmaps(s, e); }
__TYPES__
static ShaveEntry g_shaves[SHAVE_MAX];
static int g_shave_n = 0;
static long g_shave_phys = 0, g_shave_end = 0;
static size_t g_shave_real_len = 0, g_shave_orig_len = 0;
static void shave_lock(void) {}
static void shave_unlock(void) {}
static int g_shave_type = 0;
__FUNCS__
__RELEASE__
        }
    }
    return 1;   /* passed to the kernel (len clipped as the hook would) */
}

static void reset(const char *title, int af)
{
    memset(g_shaves, 0, sizeof(g_shaves));
    g_shave_n = 0;
    refresh_shave_globals();
    strcpy(g_title_id, title);
    g_cfg.audio_fix = af;
    g_stage_alias = 0;
    g_unmaps = 0;
    g_flips = 1;
    memset(g_flex_vmap, 0, sizeof(g_flex_vmap));
    g_flex_vmap_n = 0;
    g_munmaps = 0;
    g_munmap_bytes = 0;
}
static int flex_find(uintptr_t vs, uintptr_t ve)
{
    for (uint32_t i = 0; i < g_flex_vmap_n; i++)
        if (g_flex_vmap[i].va_start == vs && g_flex_vmap[i].va_end == ve) return (int)i;
    return -1;
}
/* a shave: the plugin records the entry, then the hook's success path runs the guard (same order as the AllocDM hook) */
static void shave(long phys, size_t real, size_t len) { record_shave_entry(phys, real, len, 0); shave_alias_guard(phys, len); }
static void kernel_block(long phys, size_t len) { shave_alias_guard(phys, len); }
static int batch_kind(long phys, size_t len)
{
    OrbisBatchMapEntry e;
    memset(&e, 0, sizeof(e));
    e.offset = phys;
    e.length = len;
    int k = 0;
    return find_shave_for_batch_entry(&e, &k) ? k : 0;
}
static int release(long phys, size_t len) { return handle_release_dm_common(phys, len, 0, NULL); }

int main(void)
{
    /* 1. truth table: tail [0x100, 0x200) */
    ASSERT(shave_alias_tail_end(0x100, 0x200, 0x200, 0x240) == 0x200);   /* after the tail */
    ASSERT(shave_alias_tail_end(0x100, 0x200, 0x0c0, 0x100) == 0x200);   /* ends at cut: the real part */
    ASSERT(shave_alias_tail_end(0x100, 0x200, 0x140, 0x180) == 0x140);   /* inside: trimmed */
    ASSERT(shave_alias_tail_end(0x100, 0x200, 0x1c0, 0x240) == 0x1c0);   /* straddles end */
    ASSERT(shave_alias_tail_end(0x100, 0x200, 0x100, 0x140) == 0x100);   /* at cut: retired */
    ASSERT(shave_alias_tail_end(0x100, 0x200, 0x0c0, 0x140) == 0x100);   /* straddles cut: retired */
    ASSERT(shave_alias_tail_end(0x100, 0x200, 0x140, 0x140) == 0x200);   /* empty block */
    ASSERT(shave_alias_tail_end(0x100, 0x100, 0x0c0, 0x140) == 0x100);   /* no tail */

    /* 2a. B939CE: shave #6 real part inside shave #5's tail, then kernel blocks in #6's tail */
    reset("CUSA00000", 0);
    shave(0x111efc000L, 0x78000, 0x108000);
    shave(0x132188000L, 0x78000, 0x108000);
    shave(0x12f500000L, 0x6c000, 0x380000);
    ASSERT(batch_kind(0x12f500000L, 0x380000) == 1);
    shave(0x12f580000L, 0x6c000, 0x200000);
    ASSERT(g_stage_alias == 1);
    ASSERT(g_shaves[2].orig_len == 0x80000);                 /* #5 tail ends at #6 */
    ASSERT(batch_kind(0x12f580000L, 0x200000) == 1);          /* straddle of #6, was tail-only of #5 */
    ASSERT(&g_shaves[3] == find_shave_for_batch_entry(&(OrbisBatchMapEntry){.offset = 0x12f580000L, .length = 0x200000}, NULL));
    kernel_block(0x12f604000L, 0x40000);
    kernel_block(0x12f71c000L, 0x40000);
    kernel_block(0x12f788000L, 0x40000);
    ASSERT(batch_kind(0x12f604000L, 0x40000) == 0);
    ASSERT(batch_kind(0x12f71c000L, 0x40000) == 0);
    ASSERT(batch_kind(0x12f788000L, 0x40000) == 0);
    g_unmaps = 0;
    ASSERT(release(0x12f810000L, 0x70000) == 1);
    ASSERT(release(0x12f708000L, 0x78000) == 1);
    ASSERT(g_unmaps == 0);                                     /* no shave-tail-sub unmap of a live game VA */
    ASSERT(g_shaves[0].orig_len == 0x108000 && g_shaves[1].orig_len == 0x108000);   /* untouched tails */

    /* 2b. 819BD5: kernel blocks inside the tails of shaves #2 / #3 */
    reset("CUSA00000", 0);
    shave(0x1290e4000L, 0x74000, 0x100000);
    shave(0x11f9b4000L, 0x6c000, 0x100000);
    shave(0x11fd34000L, 0x6c000, 0x100000);
    kernel_block(0x11fa60000L, 0x40000);
    ASSERT(batch_kind(0x11fa60000L, 0x40000) == 0);          /* was 'BatchMap tail-only OK: entry 0/2' */
    shave(0x11fe34000L, 0x6c000, 0x100000);
    kernel_block(0x11fcd0000L, 0x40000);
    kernel_block(0x11fdc4000L, 0x40000);
    ASSERT(batch_kind(0x11fdc4000L, 0x40000) == 0);          /* was 'BatchMap tail-only OK: entry 1/2' */
    ASSERT(g_stage_alias == 2);
    /* #1's tail had no kernel block: its tail-sub release stays on the tail path */
    ASSERT(release(0x1291ac000L, 0x38000) == 0 && g_unmaps == 1);
    g_unmaps = 0;
    ASSERT(release(0x11fa38000L, 0x7c000) == 1);
    ASSERT(release(0x11fdc4000L, 0x70000) == 1);
    ASSERT(g_unmaps == 0);
    /* a full release of a trimmed shave still frees only its real part in the kernel */
    ASSERT(release(0x11f9b4000L, 0x100000) == 1 && g_shaves[1].orig_len == 0);

    /* 2c. existing shaving titles: a tail the kernel never re-issued keeps the tail-sub path */
    reset("CUSA11260", 0);
    shave(0x120000000L, 0x3c00000, 0x4000000);
    kernel_block(0x110000000L, 0x200000);
    ASSERT(g_stage_alias == 0 && g_shaves[0].orig_len == 0x4000000);
    ASSERT(release(0x123e00000L, 0x200000) == 0 && g_unmaps == 1);
    ASSERT(g_shaves[0].orig_len == 0x3e00000);
    /* tail-only synthetic chunk (real 0, above the pool): its own success never trims anything */
    reset("CUSA10213", 0);
    shave(0x140000000L, 0, 0x800000);
    ASSERT(g_stage_alias == 0 && g_shaves[0].orig_len == 0x800000);

    /* 2d. CUSA04529-family audio_fix: Alloc 5 in the pre-shaved tail stays the tail */
    reset("CUSA10249", 1);
    record_shave_entry(0x121000000L, 0x15200000, 0x15800000, 0);
    kernel_block(0x136200000L, 0x600000);
    ASSERT(g_stage_alias == 0 && g_shaves[0].orig_len == 0x15800000);
    /* same pattern without audio_fix in the boot phase: the arena is not mapped yet, its straddle needs the tail */
    reset("CUSA10249", 0);
    g_flips = 0;
    record_shave_entry(0x121000000L, 0x15200000, 0x15800000, 0);
    kernel_block(0x136200000L, 0x600000);
    ASSERT(g_stage_alias == 0 && g_shaves[0].orig_len == 0x15800000);
    /* same pattern without audio_fix at runtime: trimmed */
    reset("CUSA10249", 0);
    record_shave_entry(0x121000000L, 0x15200000, 0x15800000, 0);
    kernel_block(0x136200000L, 0x600000);
    ASSERT(g_stage_alias == 1 && g_shaves[0].orig_len == 0x15200000);

    /* 2d2. another thread's scan claims the slot this thread has just added: the record goes to the next slot and
       the other thread's claim stays. */
    reset("CUSA00000", 0);
    {
        uint32_t at = g_flex_vmap_n;
        g_flex_vmap[at].va_start = 0x700000000UL;
        record_flex_vmap_ex((void *)0x900000000UL, 0x100000, 0x200000000L, 3, 0, 0, 0, 0);
        ASSERT(g_flex_vmap[at].va_start == 0x700000000UL && g_flex_vmap[at].va_end == 0);
        ASSERT(flex_find(0x900000000UL, 0x900100000UL) == (int)at + 1 && g_flex_vmap_n == at + 2);
    }

    /* 2e. the shaved arena was already mapped with its tail on FlexibleMemory when a kernel block lands in the tail:
       the flex VA over the cut part stays mapped (the game's arena uses it) but leaves the phys keying. A release /
       tail-sub of the game's real block never unmaps it; the arena's full release (Case A) unmaps all of it. */
    reset("CUSA00000", 0);
    {
        const long P = 0x200000000L;
        const uintptr_t VA = 0x900000000UL;
        record_shave_entry(P, 0x100000, 0x400000, 0);
        record_flex_vmap_ex((void *)(VA + 0x100000), 0x300000, P + 0x100000, 3, 0, VA, VA + 0x400000, P);
        kernel_block(P + 0x200000, 0x80000);
        ASSERT(g_stage_alias == 1 && g_shaves[0].orig_len == 0x200000);
        int lo = flex_find(VA + 0x100000, VA + 0x200000), hi = flex_find(VA + 0x200000, VA + 0x400000);
        ASSERT(lo >= 0 && hi >= 0 && g_munmaps == 0);
        ASSERT(g_flex_vmap[lo].alias_owner == 0 && g_flex_vmap[lo].phys_start == P + 0x100000);
        ASSERT(g_flex_vmap[hi].alias_owner == P + 1 && g_flex_vmap[hi].phys_start == P + 0x200000);
        ASSERT(g_flex_vmap[hi].arena_va_start == VA && g_flex_vmap[hi].arena_va_end == VA + 0x400000);
        /* a phys-keyed unmap over the game block (its own shave tail) misses the arena's detached VA */
        unmap_shave_flex_vmaps(P + 0x200000, P + 0x300000);
        ASSERT(g_munmaps == 0 && flex_find(VA + 0x200000, VA + 0x400000) == hi);
        ASSERT(release(P + 0x200000, 0x80000) == 1 && g_munmaps == 0);
        /* the arena's full release unmaps the kept tail [cut, ne) and the detached cut part [ne, old end) */
        ASSERT(release(P, 0x400000) == 1 && g_shaves[0].orig_len == 0);
        ASSERT(g_munmaps == 2 && g_munmap_bytes == 0x300000);
        ASSERT(flex_find(VA + 0x100000, VA + 0x200000) < 0 && flex_find(VA + 0x200000, VA + 0x400000) < 0);
    }
    /* the same with a flex entry that starts inside the cut part: tagged whole, no split */
    reset("CUSA00000", 0);
    {
        const long P = 0x200000000L;
        const uintptr_t VA = 0x900000000UL;
        record_shave_entry(P, 0x100000, 0x400000, 0);
        record_flex_vmap_ex((void *)(VA + 0x100000), 0x100000, P + 0x100000, 3, 0, VA, VA + 0x400000, P);
        record_flex_vmap_ex((void *)(VA + 0x300000), 0x100000, P + 0x300000, 3, 0, VA, VA + 0x400000, P);
        kernel_block(P + 0x200000, 0x80000);
        ASSERT(g_flex_vmap_n == 2 && g_flex_vmap[0].alias_owner == 0 && g_flex_vmap[1].alias_owner == P + 1);
        ASSERT(release(P, 0x400000) == 1 && g_munmaps == 2 && g_munmap_bytes == 0x200000);
    }

    /* 2f. tail-only shave (real 0) at runtime: retiring it would leave orig_len 0 (a dead slot whose release goes to the
       kernel over the game's block): the guard skips it, base behaviour, one line */
    reset("CUSA00000", 0);
    record_shave_entry(0x300000000L, 0, 0x800000, 0);
    kernel_block(0x300200000L, 0x80000);                        /* inside the tail: trimmed, orig_len stays > 0 */
    ASSERT(g_stage_alias == 1 && g_shaves[0].orig_len == 0x200000 && g_shaves[0].real_len == 0);
    kernel_block(0x2fff00000L, 0x200000);                       /* straddles the cut: a retire, skipped, one line */
    ASSERT(g_stage_alias == 2 && g_shaves[0].orig_len == 0x200000);
    kernel_block(0x300000000L, 0x40000);                        /* at the cut: skipped again, no second line */
    ASSERT(g_stage_alias == 2 && g_shaves[0].orig_len == 0x200000);
    ASSERT(release(0x300000000L, 0x200000) == 0 && g_shaves[0].orig_len == 0);   /* shave-syn, as before the guard */
    /* 2g. Case C from the start of a trimmed shave: the slot ends at orig_len 0, so its detached flex part goes back
       to the phys keying (base behaviour) instead of a dead owner */
    reset("CUSA00000", 0);
    {
        const long P = 0x200000000L;
        const uintptr_t VA = 0x900000000UL;
        record_shave_entry(P, 0x100000, 0x400000, 0);
        record_flex_vmap_ex((void *)(VA + 0x100000), 0x300000, P + 0x100000, 3, 0, VA, VA + 0x400000, P);
        kernel_block(P + 0x200000, 0x80000);
        int hi = flex_find(VA + 0x200000, VA + 0x400000);
        ASSERT(hi >= 0 && g_flex_vmap[hi].alias_owner == P + 1);
        ASSERT(release(P, 0x180000) == 1 && g_shaves[0].orig_len == 0 && g_shaves[0].real_len == 0);
        ASSERT(g_flex_vmap[hi].alias_owner == 0 && g_flex_vmap[hi].phys_start == P + 0x200000);
        ASSERT(g_munmaps == 1);                                   /* only [cut, rel_e) of the kept tail */
    }

    /* 3. title helper */
    strcpy(g_title_id, "CUSA24705"); ASSERT(shave_no_runtime_real_title());
    strcpy(g_title_id, "CUSA28561"); ASSERT(shave_no_runtime_real_title());
    strcpy(g_title_id, "CUSA11260"); ASSERT(!shave_no_runtime_real_title());
    printf("shave alias replay: passed\n");
    return 0;
}
"""


def check_behaviour() -> int:
    cc = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")
    if not cc:
        print("shave alias replay: SKIPPED (no host C compiler)")
        return 0
    types = between(HOOKS_H, "typedef struct {\n    long phys;", "static ShaveEntry g_shaves[SHAVE_MAX];")
    types += between(HOOKS_H, "typedef struct {\n    void *start;\n    off_t offset;", "} OrbisBatchMapEntry;") + "} OrbisBatchMapEntry;\n"
    flex = between(HOOKS_H, "#define FLEX_VMAP_MAX", "static void record_flex_vmap_ex(")
    flex += between(HOOKS_H, "static void record_flex_vmap_ex(", "\n}\n") + "\n}\n"
    flex += "\n".join(c_function(HOOKS_H, n) for n in ("detach_shave_flex_vmaps", "reattach_alias_flex_vmaps",
                                                      "unmap_alias_flex_vmaps"))
    flex += "\n" + c_function(HOOKS_H, "unmap_shave_flex_vmaps").replace(
        "static void unmap_shave_flex_vmaps(", "static void real_unmap_shave_flex_vmaps(")
    funcs = "\n".join(c_function(HOOKS_H, n) for n in (
        "cusa04529_audio_title", "cusa04529_audio_fix", "shave_no_runtime_real_title", "refresh_shave_globals",
        "record_shave_entry", "shave_alias_tail_end"))
    funcs += "\n" + between(HOOKS_H, "static long g_shave_alias_logged[SHAVE_MAX];", "\n") + "\n"
    funcs += c_function(HOOKS_H, "shave_alias_tailonly_note") + "\n"
    funcs += c_function(HOOKS_H, "shave_alias_guard") + "\n" + c_function(HOOKS_H, "find_shave_for_batch_entry")
    rel = between(HOOKS_H, "static int32_t handle_release_dm_common(", "    // Hard physical-range guard")
    rel = rel.rstrip()
    assert rel.endswith("            }\n        }\n    }"), "release loop shape changed"
    # drop the closing braces of the shave loop and its if: HARNESS closes them and returns 'passed to the kernel'
    rel = rel[:rel.rfind("}")].rstrip()
    rel = rel[:rel.rfind("}")]
    src = (HARNESS.replace("__FLEX__", flex).replace("__TYPES__", types).replace("__FUNCS__", funcs)
           .replace("__RELEASE__", rel))
    with tempfile.TemporaryDirectory() as td:
        c = pathlib.Path(td) / "shave_alias.c"
        exe = pathlib.Path(td) / "shave_alias"
        c.write_text(lv.host_text(src), encoding="utf-8")
        subprocess.run([cc, "-O0", "-Wall", "-Wno-unused-function", "-Wno-unused-variable",
                        "-Wno-unused-but-set-variable", "-I", str(ROOT / "overlay"), "-I", str(ROOT / "classic" / "source"), str(c), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True)
        tail = [ln for ln in r.stdout.splitlines() if ln.startswith(("ASSERT", "shave alias", "SHAVE ALIAS"))]
        print("\n".join(tail))
        return r.returncode


def main() -> int:
    check_static()
    rc = check_behaviour()
    print("shave alias: " + ("FAILED" if rc else "passed"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
