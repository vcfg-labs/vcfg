#!/usr/bin/env python3
"""Canvas (ngfg) memory at frame 120: the CANVAS LOWMEM / CANVAS FORMAT refusals of safe_try_activate.

The canvas takes all of its DirectMemory late (late_alloc: nothing in plugin_load), at frame 120:
one 1080p scanout buffer (8 MB, 2 MB aligned) + the canvas pool (CV_POOL_BYTES) + control + base.
Runs the real allocator hooks (debug_hooks.h) and safe_try_activate (main.c) on the simulated kernel of
test_lowmem_valve.py, with g_canvas_mode = 1 and the real canvas constants.

1. CUSA05571 (canvas boot reserve): a game that sizes its arena from sceKernelAvailableDirectMemorySize over the whole
   pool is told about the whole canvas budget (CV_BOOT_RESERVE), not only the 8 MB of one display buffer; that reserve
   alone does not mark the memory tight, so frame 120 sets up the canvas from the memory the game left free.
2. Unchanged: other titles in canvas mode and CUSA05571 outside canvas mode keep the 8 MB reserve and g_mem_tight.
3. CUSA05571: a real shortage after the reserve (arena shave) still refuses with CANVAS LOWMEM.
4. Real boot traces (tools/tests/real_traces.json) in canvas mode: CUSA13323 and CUSA10249 on the base PS4 leave far
   less DirectMemory than the canvas needs, so both stay refused (CUSA10249 by its 2_10_10_10 scanout first, and by
   LOWMEM if the format were accepted). Prints the measured free memory.
"""
import importlib.util
import json
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
_spec = importlib.util.spec_from_file_location("lowmem_valve_src", ROOT / "tools" / "tests" / "test_lowmem_valve.py")
lv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lv)
PLAN_H = (ROOT / "classic" / "source" / "canvas_plan.h").read_text(encoding="utf-8")
LIVE_H = (ROOT / "classic" / "source" / "canvas_live.h").read_text(encoding="utf-8")
TRACES = json.loads((ROOT / "tools" / "tests" / "real_traces.json").read_text(encoding="utf-8"))


def define(src: str, name: str) -> str:
    m = re.search(r"#define %s (\S+)" % name, src)
    assert m, name
    return m.group(1)


CV_POOL = define(PLAN_H, "CV_POOL_BYTES")
CV_CTL = define(LIVE_H, "CV_CTL_BYTES")
CV_LIMIT = re.search(r"#define CV_LIMIT (\(.*?\))", LIVE_H).group(1)
RESET_SHAVE = lv.extract_between(lv.TESTS_MAIN_C, "static void reset_shave_state(void)", "static void setup_early_buffers_top_first(void)")

PRE = f"""
static int g_canvas_mode = 1, g_is_neo;
static unsigned g_t_dfmt = 10;
static int canvas_release_blocked(void) {{ return 0; }}
static void canvas_forget_pool(void) {{}}
#define CV_POOL_BYTES {CV_POOL}
#define CV_CTL_BYTES {CV_CTL}
#define CV_LIMIT {CV_LIMIT}
"""


def replay_c(tkey: str, flex: str) -> str:
    tr = next(t for t in TRACES if t["trace_key"] == tkey)
    out = [f"static void replay_{tkey}(void)", "{",
           f"    canvas_boot_reset({tr['dm_size']}ULL, \"{tr['title_id']}\");",
           f"    g_sim_flex_avail = {flex}u;",
           "    long id_phys[64]; size_t id_len[64];",
           "    memset(id_phys, 0, sizeof(id_phys)); memset(id_len, 0, sizeof(id_len));",
           "    g_own_alloc++;",
           "    { long lp = 0; void *lv = NULL; "
           f"ASSERT(raw_sceKernelAllocateDirectMemory(0, {tr['pre_occupied_low']}LL, {tr['pre_occupied_low']}ULL, 0x4000u, 0, &lp) == 0); "
           f"ASSERT(raw_sceKernelMapDirectMemory(&lv, {tr['pre_occupied_low']}ULL, 0x33, 0, lp, 0x4000u) == 0); }}",
           "    g_own_alloc--;"]
    for ev in tr["events"]:
        if ev["op"] == "release_id":
            rid = ev["id"]
            out.append(f"    if (id_len[{rid}]) {{ sceKernelReleaseDirectMemory(id_phys[{rid}], id_len[{rid}]); id_len[{rid}] = 0; }}")
        elif ev["op"] == "reg_buffers":
            out.append(f"    g_ngame = {ev['start'] + ev['num']}; g_game_idx_hi = {ev['start'] + ev['num']};")
        elif ev["op"] == "alloc" and ev["orig_ret"] == "0x0":
            aid = ev["id"]
            out.append("    {")
            out.append("        long p = 0; void *va = NULL;")
            out.append(f"        ASSERT(sceKernelAllocateDirectMemory({ev['s']}LL, {ev['e']}LL, {ev['len']}ULL, {ev['align']}ULL, {ev['type']}, &p) == 0);")
            out.append(f"        ASSERT(sceKernelMapDirectMemory(&va, {ev['len']}ULL, 0x33, 0, p, {ev['align']}ULL) == 0 && va != NULL);")
            out.append(f"        id_phys[{aid}] = p; id_len[{aid}] = {ev['len']}ULL;")
            out.append("    }")
    out.append("}")
    return "\n".join(out)


TESTS_C = r"""
static void canvas_boot_reset(size_t dm, const char *tid)
{
    sim_reset(dm);
    reset_shave_state();
    for (int i = 0; i < 15; i++) { g_title_id[i] = tid[i]; if (!tid[i]) break; }
    g_title_id[15] = 0;
    g_canvas_mode = 1;
    g_cv_boot_reserve_n = 0; g_cv_reserve_off = 0;
    g_cfg.audio_fix = strcmp(tid, "CUSA10249") == 0 ? 1 : 0;
    g_cfg.shave_mode = (strcmp(tid, "CUSA13323") == 0) ? 2 : 0;   // cfg_apply_title_defaults (CUSA11456 family)
    g_t_dfmt = 10;
    g_safe_done = 0; g_safe_active = 0; g_last_safe_refuse[0] = 0;
    g_pbuf = NULL; g_pcopy_avail = 0;
    g_bw = 1920; g_bh = 1080; g_pitch = 1920;
    g_fmt_supported = 1; g_ngame = 2; g_game_idx_hi = 2;
    memset(g_buf, 0, sizeof(g_buf));
    g_buf[0] = 0x100000000ULL;
    g_buf[1] = 0x100800000ULL;
    g_vo_slots = 1u; g_vo_log_n = 0; g_vo_fail_count = 0; g_vo_fail2_left = 0; g_vo_force_n3 = -1;
    g_vo_unreg_fail_slot = -1; g_og2 = 0;
}

// Canvas need at frame 120: one 2 MB-aligned 1080p scanout + pool + control + base.
static size_t canvas_need(void) { return 0x800000u + CV_POOL_BYTES + CV_CTL_BYTES + GPU_SZ_BASE; }

// The game sizes one arena from AvailableDirectMemorySize over the whole pool and takes all of it.
static size_t game_takes_available(void)
{
    off_t st = 0; size_t av = 0;
    ASSERT(sceKernelAvailableDirectMemorySize(0, (off_t)sceKernelGetDirectMemorySize(), 0x200000u, &st, &av) == 0);
    long p = 0; void *va = NULL;
    ASSERT(av > 0 && sceKernelAllocateDirectMemory(0, (long)sceKernelGetDirectMemorySize(), av, 0x200000u, 3, &p) == 0);
    ASSERT(sceKernelMapDirectMemory(&va, av, 0x33, 0, p, 0x200000u) == 0 && va != NULL);
    return av;
}

static int refused(const char *why) { return strcmp(g_last_safe_refuse, why) == 0; }

static void test_reserve_05571(void)
{
    // 1. CUSA05571 in canvas mode: the game is told about the whole canvas budget and leaves it free.
    canvas_boot_reset(0x40000000u, "CUSA05571");
    size_t av = game_takes_available();
    printf("CUSA05571 canvas: game sized its arena 0x%zx, free 0x%zx (2 MB blocks 0x%zx), canvas needs 0x%zx, tight %d\n",
           av, dm_avail(0x10000u), dm_avail(0x200000u), canvas_need(), g_mem_tight);
    ASSERT(g_mem_tight == 0);
    ASSERT(av == 0x40000000u - CV_BOOT_RESERVE);
    ASSERT(dm_avail(0x200000u) >= canvas_need());
    // a second query sees the 32 MB left: below reserve + 16 MB nothing is cut (as the 8 MB branch below 16 MB)
    off_t st = 0; size_t av2 = 1;
    ASSERT(sceKernelAvailableDirectMemorySize(0, 0x40000000L, 0x200000u, &st, &av2) == 0 && av2 == CV_BOOT_RESERVE);
    ASSERT(g_mem_tight == 0);
    safe_try_activate(1u);
    ASSERT(g_last_safe_refuse[0] == 0);
    ASSERT(g_safe_active == 1 && g_mbuf_state == 1 && g_nbuf - g_mbase == 1);
    ASSERT(g_pre_work != NULL && g_pre_work_sz == CV_POOL_BYTES && g_pre_gpu != NULL);
    printf("CUSA05571 canvas: activated, free after the canvas 0x%zx (control 0x%x still to come)\n",
           dm_avail(0x10000u), CV_CTL_BYTES);
    ASSERT(dm_avail(0x10000u) >= CV_CTL_BYTES);

    // 3. a real shortage after the reserve (the game asks for more than is left -> arena shave) still refuses
    canvas_boot_reset(0x40000000u, "CUSA05571");
    game_takes_available();
    long p = 0;
    g_flips = 60;   // a streaming allocation in game, before frame 120
    ASSERT(sceKernelAllocateDirectMemory(0, 0x40000000L, 0x2400000u, 0x200000u, 3, &p) == 0);
    printf("CUSA05571 canvas: game took 0x2400000 more with 0x%zx free -> shaves %d, tight %d\n",
           (size_t)CV_BOOT_RESERVE, g_shave_n, g_mem_tight);
    ASSERT(g_mem_tight == 1 && g_shave_n == 1);
    g_flips = 120;
    safe_try_activate(1u);
    ASSERT(refused("CANVAS LOWMEM") && g_safe_active == 0);
}

// Review 5 (5e81601) non-blockers: no cut after the frame-120 check, and no cut on small or fragmented ranges.
static void test_reserve_limits_05571(void)
{
    // a. after a canvas refusal (here FORMAT) the game is told the real free memory, not 0
    canvas_boot_reset(0x40000000u, "CUSA05571");
    game_takes_available();
    g_t_dfmt = 9;
    safe_try_activate(1u);
    ASSERT(refused("CANVAS FORMAT"));
    off_t st = 0; size_t av = 0;
    ASSERT(sceKernelAvailableDirectMemorySize(0, 0x40000000L, 0x200000u, &st, &av) == 0);
    printf("CUSA05571 canvas: after CANVAS FORMAT the game is told 0x%zx (free 0x%zx)\n", av, dm_avail(0x200000u));
    ASSERT(av == dm_avail(0x200000u) && av == CV_BOOT_RESERVE);
    // the same after a LOWMEM refusal with more memory free (no cut at all once the check ran)
    canvas_boot_reset(0x40000000u, "CUSA05571");
    g_mem_tight = 1;
    safe_try_activate(1u);
    ASSERT(refused("CANVAS LOWMEM"));
    ASSERT(sceKernelAvailableDirectMemorySize(0, 0x40000000L, 0x200000u, &st, &av) == 0 && av == 0x40000000u);

    // b. fragmented: 2 x 20 MB free, largest block 20 MB < reserve + 16 MB -> nothing cut, not tight
    canvas_boot_reset(0x40000000u, "CUSA05571");
    long f0 = 0, f1 = 0, f2 = 0;
    g_own_alloc++;
    ASSERT(raw_sceKernelAllocateDirectMemory(0, 0x40000000L, 0x1EC00000u, 0x200000u, 3, &f0) == 0);   // [0, 0x1ec00000)
    ASSERT(raw_sceKernelAllocateDirectMemory(0x20000000L, 0x40000000L, 0x1EC00000u, 0x200000u, 3, &f1) == 0);
    (void)f2;
    g_own_alloc--;
    ASSERT(dm_avail(0x200000u) == 0x1400000u);
    ASSERT(sceKernelAvailableDirectMemorySize(0, 0x40000000L, 0x200000u, &st, &av) == 0 && av == 0x1400000u);
    ASSERT(sceKernelAvailableDirectMemorySize(0, 0x20000000L, 0x200000u, &st, &av) == 0 && av == 0x1400000u);
    ASSERT(g_mem_tight == 0 && g_cv_boot_reserve_n == 0);
    // c. exactly reserve + 16 MB in one block: cut to 16 MB; one 2 MB step less: not cut
    canvas_boot_reset(0x40000000u, "CUSA05571");
    g_own_alloc++;
    ASSERT(raw_sceKernelAllocateDirectMemory(0, 0x40000000L, 0x40000000u - CV_BOOT_RESERVE - 0x1000000u, 0x200000u, 3, &f2) == 0);
    g_own_alloc--;
    ASSERT(sceKernelAvailableDirectMemorySize(0, 0x40000000L, 0x200000u, &st, &av) == 0 && av == 0x1000000u);
    long f3 = 0;
    g_own_alloc++;
    ASSERT(raw_sceKernelAllocateDirectMemory(0, 0x40000000L, 0x200000u, 0x200000u, 3, &f3) == 0);
    g_own_alloc--;
    ASSERT(sceKernelAvailableDirectMemorySize(0, 0x40000000L, 0x200000u, &st, &av) == 0 &&
           av == CV_BOOT_RESERVE + 0x1000000u - 0x200000u);
    ASSERT(g_mem_tight == 0);
}

static void test_unchanged_elsewhere(void)
{
    // 2a. another title in canvas mode: 8 MB reserve, tight, CANVAS LOWMEM (as before)
    canvas_boot_reset(0x40000000u, "CUSA00411");
    size_t av = game_takes_available();
    ASSERT(av == 0x40000000u - 0x800000u && g_mem_tight == 1);
    safe_try_activate(1u);
    ASSERT(refused("CANVAS LOWMEM"));
    // 2b. CUSA05571 outside canvas mode: 8 MB reserve, tight (as before)
    canvas_boot_reset(0x40000000u, "CUSA05571");
    g_canvas_mode = 0;
    av = game_takes_available();
    ASSERT(av == 0x40000000u - 0x800000u && g_mem_tight == 1);
    g_canvas_mode = 1;
}

__REPLAYS__

static void test_real_traces_canvas(void)
{
    replay_CUSA13323_0x13ca00000();
    printf("CUSA13323 base PS4 trace, canvas mode: free 0x%zx (2 MB blocks 0x%zx), ours 0x%zx, shaved %d, tight %d, canvas needs 0x%zx\n",
           dm_avail(0x10000u), dm_avail(0x200000u), g_pre_size, g_shave_n, g_mem_tight, canvas_need());
    ASSERT(g_mem_tight == 1 && dm_avail(0x10000u) + g_pre_size < canvas_need());
    safe_try_activate(1u);
    ASSERT(refused("CANVAS LOWMEM"));

    replay_CUSA10249_0x137200000();
    printf("CUSA10249 base PS4 trace, canvas mode: free 0x%zx (2 MB blocks 0x%zx), ours 0x%zx, shaved %d, tight %d, canvas needs 0x%zx\n",
           dm_avail(0x10000u), dm_avail(0x200000u), g_pre_size, g_shave_n, g_mem_tight, canvas_need());
    ASSERT(g_mem_tight == 1 && dm_avail(0x10000u) + g_pre_size < canvas_need());
    g_t_dfmt = 9;   // scanout 0x88000000 (2_10_10_10) at frame 120
    safe_try_activate(1u);
    ASSERT(refused("CANVAS FORMAT"));
    g_safe_done = 0; g_last_safe_refuse[0] = 0; g_t_dfmt = 10;   // the same memory with an 8888 scanout
    safe_try_activate(1u);
    ASSERT(refused("CANVAS LOWMEM"));
}

int main(void)
{
    test_unchanged_elsewhere();
    test_reserve_05571();
    test_reserve_limits_05571();
    test_real_traces_canvas();
    printf("canvas lowmem: CUSA05571 boot reserve, unchanged titles and real-trace refusals passed\n");
    return 0;
}
"""


def main() -> None:
    out = ROOT / "build" / "tests"
    out.mkdir(parents=True, exist_ok=True)
    source = out / "test_canvas_lowmem.c"
    bitcode = out / "test_canvas_lowmem.bc"
    replays = replay_c("CUSA13323_0x13ca00000", "0x2C00000") + "\n" + replay_c("CUSA10249_0x137200000", "0xE00000")
    full_c = (
        lv.HARNESS_C + PRE + lv.HOOKS_DECLS + "\n#ifndef CV_BOOT_RESERVE\n#define CV_BOOT_RESERVE 0x2000000u\n#endif\n"
        "#ifndef CV_RESERVE_OFF_FLAG\nstatic int g_cv_reserve_off;\n#endif\n"
        + lv.HOOKS_VMAP + "\n" + lv.MAIN_ALLOC_PART1 + "\n" + lv.HOOKS_CORE
        + "\n" + lv.HOOKS_VQUERY + "\n" + lv.MAIN_ALLOC_PART2 + "\n" + lv.MAIN_SAFE_ACTIVATE + "\n" + RESET_SHAVE
        + TESTS_C.replace("__REPLAYS__", replays)
    )
    full_c = re.sub(r"\b(0x[0-9a-fA-F]+)L\b", r"\1LL", full_c)
    full_c = re.sub(r"\b(\d+)L\b", r"\1LL", full_c)
    full_c = full_c.replace("unsigned long long", "uint64_t").replace("long long", "int64_t").replace("unsigned long", "uint64_t")
    full_c = re.sub(r"\blong\b", "int64_t", full_c)
    source.write_text(full_c, encoding="utf-8")
    llvm = pathlib.Path(cfg["llvm_bin"])
    subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-Wall", "-Wextra",
                    "-Wno-unused-function", "-Werror", "-fno-builtin", "-emit-llvm", "-c", str(source), "-o", str(bitcode)],
                   check=True)
    subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bitcode)], check=True)


if __name__ == "__main__":
    main()
