#!/usr/bin/env python3
"""Host verification suite for CVOSD (in-game menu and FPS counter in canvas mode).

Compiles and runs real sliced functions from classic/source/main.c together with the real
fg8_table.h, opt_status.h, canvas_live.h, c236tier.h, and overlay/vov.c on the host:
  1. Pad gate & FlexibleMemory-only allocation in canvas mode (no blind menu open, 0 DM bytes).
  2. Canvas DCB overlay splicing: bit-identical when idle, osd8 spliced before final EOP stamp
     when counter/menu/toast active, zero collision with c236tier's 0xB00 table, capture frames
     (shot / bench) stay bit-identical, 10-bit dfmt=9 & Neo T# bit, 720p mid scaling.
  3. Non-canvas frames in a canvas session (busy skip, hibernation with g_work=NULL, FG off,
     60 fps native, fg60 hold): build_dcb_canvas_osd emits cur-only osd8 without RCAS/AA,
     without touching slotb+0x900..0x9DF / STATS_OFF, and avoids cv_pending_slot collisions.
  4. Menu status & FG OFF/ON toggle: opt_status.h marks canvas-inert rows as OPT_INERT
     ("canvas mode") while keeping 2.36 (canvas_mode=0) unchanged; cfg_apply_live + want_fg
     stops and resumes canvas generation in the same session.
  5. Static source checks: both submit paths wired, canvas_live.h untouched, shaders untouched except warp8 / warp8g,
     which are proven equal to their 9dfb76f4 version when mid1080 is not used.
"""
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import host_cc

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
SRC = ROOT / "classic" / "source"
OVERLAY = ROOT / "overlay"
OUT = ROOT / "build" / "tests" / "cvosd"

MAIN_C = (SRC / "main.c").read_text(encoding="utf-8", errors="replace")


def find_toolchain():
    cfg_p = ROOT / "config.json"
    if sys.platform == "win32" and cfg_p.exists():
        cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
        llvm = pathlib.Path(cfg["llvm_bin"])
        return ("win_lli", str(llvm / "clang.exe"), str(llvm / "lli.exe"))
    cc = shutil.which("clang") or shutil.which("cc") or shutil.which("gcc")
    if cc:
        return ("native_cc", cc, None)
    raise RuntimeError("no host C compiler found")


def extract_func(src: str, sig: str) -> str:
    idx = src.index(sig)
    # Walk braces to find the matching closing brace of the function body
    brace = src.index("{", idx)
    depth = 0
    i = brace
    while i < len(src):
        ch = src[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[idx:i + 1]
        i += 1
    raise RuntimeError(f"unmatched brace for {sig}")


def run_c(name: str, code: str) -> str:
    OUT.mkdir(parents=True, exist_ok=True)
    src_p = OUT / f"{name}.c"
    src_p.write_text(code, encoding="utf-8", newline="\n")
    mode, cc, lli = find_toolchain()
    inc = [f"-I{SRC}", f"-I{OVERLAY}"]
    if mode == "win_lli":
        bc = OUT / f"{name}.bc"
        cmd = [cc, "--target=x86_64-pc-windows-msvc", "-O1", "-Wall", "-Wno-unused-function",
               "-Wno-unused-variable", "-Wno-unused-parameter", "-Wno-incompatible-pointer-types",
               *inc, "-emit-llvm", "-c", str(src_p), "-o", str(bc)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise AssertionError(f"compile {name} failed:\n{r.stderr}")
        r2 = subprocess.run([lli, "--dlopen=msvcrt.dll", str(bc)], capture_output=True, text=True)
        if r2.returncode != 0:
            raise AssertionError(f"run {name} failed (rc={r2.returncode}):\n{r2.stdout}\n{r2.stderr}")
        return r2.stdout
    exe = OUT / f"{name}.bin"
    cmd = [cc, "-O1", "-Wall", "-Wno-unused-function", "-Wno-unused-variable",
           *inc, str(src_p), "-o", str(exe)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f"compile {name} failed:\n{r.stderr}")
    r2 = subprocess.run([str(exe)], capture_output=True, text=True)
    if r2.returncode != 0:
        raise AssertionError(f"run {name} failed (rc={r2.returncode}):\n{r2.stdout}\n{r2.stderr}")
    return r2.stdout


def build_runtime_harness() -> str:
    cfg_struct = MAIN_C[MAIN_C.index("typedef struct {\n    int framegen;"):MAIN_C.index("} fg_config_t;") + len("} fg_config_t;")]
    fn_vov_ready = "\n".join(extract_func(MAIN_C, f) for f in (
        "static int osd_alone(void)", "static int fg_next_start(void)", "static int menu_gv_canvas(void)", "static void *menu_memory(size_t sz, size_t align, long *phys)\n{", "static void *vov_dm(size_t sz, size_t keep)", "static int vov_ready(void)"))
    fn_overlay_label = extract_func(MAIN_C, "static const char *overlay_label(int ov)")
    fn_vov_row = extract_func(MAIN_C, "static void vov_row(VovMenu *m,")
    fn_cv_osd_want = extract_func(MAIN_C, "static int cv_osd_want(void)")
    fn_cv_osd_pipe = extract_func(MAIN_C, "static int osd_fits(void)") + "\n" + extract_func(MAIN_C, "static int cv_osd_pipeline_ok(void)")
    fn_cv_menu_open = extract_func(MAIN_C, "static int cv_menu_can_open(int *waiting_out)")
    fn_osd_build = extract_func(MAIN_C, "static void osd_build_slot(") + "\n" + extract_func(MAIN_C, "static uint32_t osd_xy_fit(")
    fn_cv_emit_one = extract_func(MAIN_C, "static uint32_t *cv_osd_emit_one(")
    fn_cv_splice_multi = extract_func(MAIN_C, "static uint32_t cv_osd_splice_canvas_dcb_multi(")
    fn_cv_splice = extract_func(MAIN_C, "static uint32_t cv_osd_splice_canvas_dcb(")
    co = MAIN_C.index("static uint32_t g_co_tag[4]")   # its places
    live = (SRC / "canvas_live.h").read_text(encoding="utf-8")
    fn_cv_native = extract_func(live, "static int canvas_slot_open(uint32_t slot)") + "\n" + MAIN_C[co:MAIN_C.index("static uint32_t build_dcb_canvas_osd(", co)] + extract_func(MAIN_C, "static uint32_t build_dcb_canvas_osd(")
    fn_cfg_slim = extract_func(MAIN_C, "static void cfg_slim(fg_config_t *c)")
    keep = (SRC / "pad_keep.h").read_text(encoding="utf-8")
    fn_pad_keep = keep[keep.index("#define PAD_ALIVE_US"):keep.index("/* end pad keep core */")]
    fn_menu_adj = extract_func(MAIN_C, "static void menu_adjust_row(")
    fn_pad_real = extract_func(MAIN_C, "static void menu_none(void)") + "\n" + extract_func(MAIN_C, "static void menu_short_press(") + "\n" + extract_func(MAIN_C, "static void pad_menu_real(")

    return r"""
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>

#define PKT3(op, nbody, st) (0xC0000000u | (((uint32_t)(nbody) - 1u) << 16) | ((uint32_t)(op) << 8) | ((uint32_t)(st) << 1))
#define PASS_BARRIER() do { *p++ = PKT3(0x46, 1, 0); *p++ = 0x00000407; \
        *p++ = PKT3(0x58, 6, 0); *p++ = 0x80400000; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0A; } while (0)
#define SET_PASS(off, r1, r2) do { uint64_t pg_ = gb + (off); \
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x20C; *p++ = (uint32_t)(pg_ >> 8); *p++ = (uint32_t)(pg_ >> 40); \
        *p++ = PKT3(0x76, 3, 1); *p++ = 0x212; *p++ = (r1); *p++ = (r2); } while (0)

#define GPU_SZ 0x20000u
#define SLOT_SZ 0x1000u
#define SLOT0 0x1000u
#define DCB8_OFF 0x1C000u
#define DCB8_SZ  0x1000u
#define STATS_OFF 0x960u
#define CV_CTL_BYTES 0x20000u
#define CV_SLOT_BYTES 0x8000u
#define CV_DCB 0x2000u
#define CV_DCB_END 0x6E00u
#define CV_OSD_LBL_OFF 0x240u
#define CV_OSD_EPI_DW 84u
#define CV_SFENCE() __atomic_thread_fence(__ATOMIC_RELEASE)

#define OSD8_RSRC1 0x002C00C2u
#define OSD8_RSRC2 0x00000184u
#define RCAS8_RSRC1 0x002C018Fu
#define RCAS8_RSRC2 0x00018184u

static uint32_t g_hud_packed = 0;
#include "vov.c"
#include "vov_glue.h"
#include "fg8_table.h"
#include "opt_status.h"
#include "mem_fit.h"

""" + cfg_struct + r"""

typedef struct {
    uint32_t buttons;
    uint8_t lx, ly, rx, ry;
    uint8_t l2, r2;
    uint64_t timestamp;
    uint8_t connected;
} PadDataRaw;

#define PAD_L3       0x0002u
#define PAD_R3       0x0004u
#define PAD_OPTIONS  0x0008u
#define PAD_UP       0x0010u
#define PAD_RIGHT    0x0020u
#define PAD_DOWN     0x0040u
#define PAD_LEFT     0x0080u
#define PAD_TRIANGLE 0x1000u
#define PAD_CIRCLE   0x2000u
#define PAD_CROSS    0x4000u
#define PAD_SQUARE   0x8000u

static uint64_t g_now_us = 1000000ull;
static uint64_t sceKernelGetProcessTime(void) { return g_now_us; }

static int g_flex_fail = 0, g_flex_calls = 0, g_dm_calls = 0, g_dm_fail = 0;
static uint8_t g_flex_arena[VOV_MEM_SZ + 0x20000u];
static uint8_t g_dm_arena[VOV_MEM_SZ + 0x20000u];
static void *alloc_flex_gpu(size_t sz, size_t align)
{
    (void)align;
    g_flex_calls++;
    if (g_flex_fail || sz > VOV_MEM_SZ + 0x10000u) return NULL;
    memset(g_flex_arena, 0, sz);
    return g_flex_arena;
}
static int g_dm_no_flex = 0;   /* main.c: alloc_dm_range never falls back to FlexibleMemory */
static uint32_t g_flips = 0;
/* main.c alloc_dm -> alloc_dm_range: a failed DirectMemory allocation falls back to FlexibleMemory
   unless g_dm_no_flex */
static void *alloc_dm(size_t sz, size_t align, int type)
{
    (void)type;
    g_dm_calls++;
    if (g_dm_fail || sz > VOV_MEM_SZ + 0x10000u) return g_dm_no_flex ? NULL : alloc_flex_gpu(sz, align);
    memset(g_dm_arena, 0, sz);
    return g_dm_arena;
}
static size_t g_dm_av = 0x1000000u;
static size_t dm_avail(size_t align) { (void)align; return g_dm_av; }
static int is_cusa06782(void) { return 0; }
/* MENU (main.c menu_memory): what the game leaves; flex: how much FlexibleMemory is free */
static size_t g_flex_av = 0x4000000u;
static int32_t sceKernelAvailableFlexibleMemorySize(size_t *out) { *out = g_flex_av; return 0; }
static size_t sceKernelGetDirectMemorySize(void) { return 0x128000000ull; }
static void *alloc_dm_range(long s, long e, size_t sz, size_t align, int type, long *phys)
{
    (void)s; (void)e;
    void *m = alloc_dm(sz, align, type);
    if (m) *phys = 0x10000;
    return m;
}

static char g_log_buf[4096];
static int g_log_n = 0;
static void lg(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int k = vsnprintf(g_log_buf + g_log_n, sizeof(g_log_buf) - (size_t)g_log_n, fmt, ap);
    va_end(ap);
    if (k > 0) g_log_n += k;
}

static char g_title_id[16] = "CUSA07820";

static int g_mem_tight = 0;
static int g_valve_flex_work = 0;   /* main.c: work block from FlexibleMemory after the memory valve */
static int g_canvas_mode = 1;
static int g_inject_on = 8;
static int g_gpu_state = 1;
static int g_mbuf_state = 1, g_boot_fg_off = 0;   /* frames are generated: osd_alone() is 0 (the other starts: test_menu_always.py) */
static volatile int g_fg_decided = 1;
static volatile uint64_t g_menu_ask = 0;
static volatile int g_menu_seen = 0;
static volatile uint32_t g_menu_drawn = 0, g_menu_shows = 0;
static volatile uint64_t g_pad_game_t = 1;
static uint32_t g_vo_submit_flips = 0;
enum { VN_NO_MENU = 30 };
static int g_notices; static const char *g_notice = "";
static void vn_event_s(uint32_t k, const char *s) { if (k == VN_NO_MENU) { g_notices++; g_notice = s; } }
static int g_hints; static uint32_t g_hint_s; static char g_hint[40];
static void vn_event_full(uint32_t k, uint32_t a, uint32_t b, const char *s) { (void)b; if (k == VN_NO_MENU) { g_hints++; g_hint_s = a; snprintf(g_hint, sizeof(g_hint), "%s", s); } }
typedef struct { uint64_t va; uint32_t w, h, pitch; } OsdPic;
static OsdPic g_osd_real;   /* SHARED: the real frame on the screen (2h) */
static volatile uint32_t *g_osd_done; static uint32_t g_osd_done_seq;      /* MENU: when the last list is through, and the bitmaps of such a start */
static void *g_menu_va; static long g_menu_phys; static size_t g_menu_sz;
static int g_sh8_ok = 1;
static uint32_t g_sh8_off[17];
static volatile int g_fmt_supported = 1;
static uint32_t g_bw = 1920u, g_bh = 1080u;
static int g_bench_enabled = 0, g_bench_offscreen = 0;
static int g_shot_sup = 0;
static int shot_osd_suppress(uint32_t seq) { (void)seq; return g_shot_sup; }

static volatile int g_menu_open = 0, g_menu_sel = 0, g_cfg_save_req = 0;
static volatile int g_menu_row = 0;
static volatile uint64_t g_osd_toast_until = 0;
static char g_osd_toast[48];
static char g_inert_reason[48];
static volatile uint32_t g_osd_real_fps_x10 = 300u, g_osd_out_fps_x10 = 600u, g_last_gpu_ms_x100 = 420u;
static volatile int g_fg_off = 0;
static int g_detected_60fps = 0, g_auto_route = 1;
static int g_reg_deferred = 0, g_user_reg_mode = 0, g_user_shave_mode = 0;
static fg_config_t g_cfg, g_menu_edit;

static volatile uint32_t cv_pending_seq = 0;
static uint32_t cv_pending_slot = 0;
static uint32_t cv_next_seq = 0, cv_next_slot = 0;   /* two_canvas: the one behind it */
static int cv_two_on = 0;
static volatile uint32_t cv_label_mem[2], *cv_label = cv_label_mem, *cv_next_label = cv_label_mem + 1;
static int cv_next_open(void) { return cv_next_seq && *cv_next_label != cv_next_seq; }
static uint32_t cv_dcb_end = CV_DCB_END;
static uint32_t cv_last_dfmt = 10u;
static uint32_t cv_gov_pend_cold = 0u, cv_keep_only = 0u;   /* cv_keep_only: FREE60, no generated frame in front of this one */
static int g_cv_720 = 0;
static int g_cv_lite = 0;   /* 2 / 4: ring mode, the overlay opaque on both */

static uint8_t g_gpu_mem[GPU_SZ] __attribute__((aligned(4096)));
static uint8_t *g_gpu = g_gpu_mem;
static uint8_t g_cv_ctl_mem[CV_CTL_BYTES] __attribute__((aligned(4096)));
static uint8_t *cv_ctl = g_cv_ctl_mem;

static void canvas_scene_texture(uint32_t *t, uint64_t a, uint32_t w, uint32_t h, uint32_t pitch, uint32_t tidx, uint32_t dfmt)
{
    make_t(t, a, w, h, pitch, tidx);
    t[1] = (t[1] & ~(63u << 20)) | (dfmt << 20);
}

static int g_cv_c236 = 0;
static volatile int g_st_fg_on = 1;                  /* main.c: frames are being generated */
static uint32_t cv_last_seq = 0;
static volatile uint32_t cv_last_used_c236 = 0;
static int fg_stopped(void) { return 0; }   /* the canvas goes on: test_menu_truth.py, test_menu_close_save.py */
static volatile int g_out_hz = 60, cv_c236_user_off = 0, g_cv_gv_state = 0, g_slotplan = 0;
static volatile int g_cv_gv_on = 1, g_cv_hud_on = 1;
static volatile uint32_t cv_mvg_mvmode = 0, cv_mvg_shadow = 0, cv_mvg_vtgt = 0;
static int gv_canvas_vec_state(void) { return g_cv_gv_state; }
static volatile uint64_t g_hz_confirm_until = 0;
static uint32_t fg_eff_mult_now(void)
{
    return (g_out_hz >= 100 && g_cfg.fg_mult >= 3) ? (g_out_hz >= 115 && g_cfg.fg_mult >= 4 ? 4u : 3u) : 2u;
}
static void hz_confirm_accept(uint64_t now) { (void)now; g_hz_confirm_until = 0; }
static void hz_confirm_cancel_pad(uint64_t now) { (void)now; g_hz_confirm_until = 0; g_cfg.target_hz = 60; g_menu_edit.target_hz = 60; }

static void opt_state_now(const fg_config_t *c, OptState *s)
{
    memset(s, 0, sizeof(*s));
    s->framegen = c->framegen; s->preset = c->preset; s->sharpness = c->sharpness; s->upscale = c->upscale;
    s->hud_protect = c->hud_protect; s->game_vectors = g_canvas_mode ? c->cv_gv : c->game_vectors; s->fps_lock = c->fps_lock;
    s->below30 = c->below30; s->shallow_queue = c->shallow_queue;
    s->started = 1; s->fg_path = 1; s->mode8 = 1; s->nmid = 1; s->rcas_shader = 1;
    s->canvas_mode = g_canvas_mode;
    s->cv_gv_state = g_cv_gv_state;
    s->fg_ver = c->fg_ver;
    s->target_hz = (c->target_hz == 100 || c->target_hz == 120) ? c->target_hz : 60;
    s->fg_mult = (c->fg_mult >= 3 && c->fg_mult <= 4) ? c->fg_mult : 2;
    s->out_hz = g_out_hz;
    s->eff_mult = (int)fg_eff_mult_now();
    s->active_ver = (!g_canvas_mode || (g_cv_c236 == 2 && !cv_c236_user_off)) ? 2 : 1;
}

static uint32_t menu_combo_sanitize(int c) { return c ? (uint32_t)c : (PAD_L3 | PAD_R3); }
static void menu_combo_name(uint32_t c, char *o, size_t n) { (void)c; vov_cpy(o, "L3+R3", n); }
static void tile_hotkey(int d) { (void)d; }
static void cfg_defaults(fg_config_t *c) { memset(c, 0, sizeof(*c)); c->framegen = 1; c->mode = 8; c->menu_opacity = 85; c->menu_hold_ms = 3000; c->target_hz = 60; c->fg_mult = 2; }
static void beta_ini_commit(const fg_config_t *c) { (void)c; }

""" + fn_cfg_slim + r"""

static void cfg_apply_live(const fg_config_t *c_in, const char *reason)
{
    (void)reason;
    fg_config_t slim = *c_in;
    cfg_slim(&slim);
    g_cfg = slim;
    g_fg_off = !slim.framegen;
}
static int forcefg_player_lock(void) { return g_cfg.fps_lock; }   /* FORCEFG: force_fg = 0 (test_forcefg covers 1) */

static volatile int g_vov_state;
static volatile int g_vov_req;
static const uint8_t *g_vov_pal, *g_vov_pix;
static char g_vov_title[48];

""" + fn_vov_ready + "\n" + fn_cv_osd_want + "\n" + fn_cv_osd_pipe + "\n" + fn_cv_menu_open + "\n" + \
        fn_overlay_label + "\n" + fn_vov_row + "\n" + fn_osd_build + "\n" + fn_cv_emit_one + "\n" + \
        fn_cv_splice_multi + "\n" + fn_cv_splice + "\n" + fn_cv_native + r"""

static uint64_t g_combo_t = 0, g_pad_last_ts = 0, g_pad_rep_t = 0;
static volatile uint64_t g_pad_answer_until = 0, g_pad_menu_t = 0;
#define PAD_L2 0x0100u
#define PAD_R2 0x0200u
#define MR_ASK_US 8000000ull   /* menu_restart.h: test_menu_restart.py */
#define MR_READ_US 300000ull
static volatile int g_mr_can, g_mr_press;
static volatile uint64_t g_mr_until;
static uint32_t g_pad_prev_nav = 0, g_pad_last_raw = 0;
static int g_combo_fired = 0;
static volatile uint32_t g_pad_calls[2];

""" + fn_pad_keep + "\n" + fn_menu_adj + "\n" + fn_pad_real + r"""

#define CHECK(cond) do { if (!(cond)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #cond); return 1; } } while (0)

static uint32_t build_fake_canvas_dcb(uint32_t *mine, uint32_t slot, uint32_t seq, const uint32_t *tail64)
{
    uint8_t *slotb = g_gpu + SLOT0 + slot * SLOT_SZ;
    uint64_t label = (uint64_t)(uintptr_t)(slotb + 0x900u);
    uint32_t *p = mine;
    /* Simulated canvas / c236tier body before the exact 84-dword epilogue of canvas_build_locked() */
    *p++ = PKT3(0x76, 4, 1); *p++ = 0x207u; *p++ = 64; *p++ = 1; *p++ = 1;
    uint64_t c236_tb = (uint64_t)(uintptr_t)(slotb + 0xB00u);
    *p++ = PKT3(0x76, 3, 1); *p++ = 0x240u; *p++ = (uint32_t)c236_tb; *p++ = (uint32_t)(c236_tb >> 32);
    *p++ = PKT3(0x15, 4, 1); *p++ = 240u; *p++ = 135u; *p++ = 1; *p++ = 1;
    PASS_BARRIER();
    /* Exact 84-dword epilogue from canvas_live.h:3622-3626 */
    *p++ = PKT3(0x47, 5, 0); *p++ = 0x00000528u; *p++ = (uint32_t)label;
    *p++ = 0x40000000u | ((uint32_t)(label >> 32) & 0xFFFFu); *p++ = seq; *p++ = 0;
    *p++ = PKT3(0x3C, 6, 0); *p++ = 0x13u; *p++ = (uint32_t)label; *p++ = (uint32_t)(label >> 32);
    *p++ = seq; *p++ = 0xFFFFFFFFu; *p++ = 0x0Au;
    *p++ = PKT3(0x58, 6, 0); *p++ = 0x80C40000u; *p++ = 1; *p++ = 0; *p++ = 0; *p++ = 0; *p++ = 0x0Au;
    for (uint32_t i = 0; i < 64u; ++i) *p++ = tail64[i];
    return (uint32_t)(p - mine);
}

static int find_shader_pass(const uint32_t *dcb, uint32_t n, uint64_t pgm_addr, uint32_t r1, uint32_t r2)
{
    uint32_t lo = (uint32_t)(pgm_addr >> 8), hi = (uint32_t)(pgm_addr >> 40);
    for (uint32_t i = 0; i + 8u <= n; ++i) {
        if (dcb[i] == PKT3(0x76, 3, 1) && dcb[i + 1] == 0x20Cu && dcb[i + 2] == lo && dcb[i + 3] == hi &&
            dcb[i + 4] == PKT3(0x76, 3, 1) && dcb[i + 5] == 0x212u && dcb[i + 6] == r1 && dcb[i + 7] == r2)
            return (int)i;
    }
    return -1;
}

static void reset_pad_state(void)
{
    g_menu_open = 0; g_menu_sel = 0; g_combo_t = 0; g_combo_fired = 0;
    g_pad_last_ts = 0; g_pad_last_raw = 0; g_pad_prev_nav = 0;
    g_vov_state = 0; g_vov_req = 0; g_flex_calls = 0; g_dm_calls = 0;
    g_flex_fail = 0; g_dm_fail = 0; g_log_n = 0; g_log_buf[0] = 0;
    g_menu_va = NULL; g_menu_sz = 0;
    g_now_us = 1000000ull;
}

static void hold_combo(uint32_t hold_ms)
{
    PadDataRaw pkt;
    memset(&pkt, 0, sizeof(pkt));
    pkt.buttons = PAD_L3 | PAD_R3;
    pkt.lx = pkt.ly = pkt.rx = pkt.ry = 0x80;
    g_now_us += 16000ull;   /* a new packet: with the time of the last one the hold would not start */
    pkt.timestamp = g_now_us;
    pad_menu_real(&pkt);
    g_now_us += (uint64_t)hold_ms * 1000ull + 50000ull;
    pkt.timestamp = g_now_us;
    pad_menu_real(&pkt);
}

int main(void)
{
    cfg_defaults(&g_cfg);
    g_sh8_off[14] = 0xA000u;
    g_sh8_off[15] = 0xB000u;
    uint32_t tail64[64];
    for (uint32_t i = 0; i < 64u; ++i) tail64[i] = 0xCAFE0000u + i;
    uint32_t nop64[64];
    memset(nop64, 0, sizeof(nop64));
    nop64[0] = PKT3(0x10, 63, 0);

    /* ---- TEST 1: Pad gate in canvas mode ---- */
    /* 1a: pass 15 missing -> must NOT open or swallow pad */
    reset_pad_state();
    g_canvas_mode = 1; g_sh8_off[15] = 0;
    hold_combo(3000);
    CHECK(g_menu_open == 0 && g_flex_calls == 0 && g_dm_calls == 0);
    g_sh8_off[15] = 0xB000u;

    /* 1b: gpu_state == 0 with the generated frame's buffers there -> must NOT open (a start without them: test_menu_always.py) */
    reset_pad_state();
    g_gpu_state = 0;
    hold_combo(3000);
    CHECK(g_menu_open == 0 && g_flex_calls == 0 && g_dm_calls == 0);
    g_gpu_state = 1;

    /* 1c: unsupported display format -> must NOT open */
    reset_pad_state();
    g_fmt_supported = 0;
    hold_combo(3000);
    CHECK(g_menu_open == 0 && g_flex_calls == 0 && g_dm_calls == 0);
    g_fmt_supported = 1;

    /* 1d: tight memory (FlexMem fails) -> 0 DirectMemory calls, 1 log line, menu stays CLOSED */
    reset_pad_state();
    g_flex_fail = 1;
    hold_combo(3000);
    CHECK(g_menu_open == 0);
    CHECK(g_dm_calls == 0);
    CHECK(g_flex_calls > 0);
    CHECK(g_vov_state == -1);
    CHECK(strstr(g_log_buf, "overlay: no memory, asked again when the menu is asked for") != NULL);
    /* Retry hold -> no duplicate log line, still closed */
    int log_len_once = g_log_n;
    g_combo_fired = 0; g_combo_t = 0;
    hold_combo(3000);
    CHECK(g_menu_open == 0 && g_log_n == log_len_once);
    /* the failure is not for good: what draws a frame does not ask again, one hold asks once, and opens when the memory is there */
    int flex_calls_failed = g_flex_calls;
    CHECK(vov_ready() == 0 && g_flex_calls == flex_calls_failed);
    g_combo_fired = 0; g_combo_t = 0;
    hold_combo(3000);
    int flex_calls_hold = g_flex_calls;
    CHECK(g_menu_open == 0 && g_vov_state == -1 && flex_calls_hold > flex_calls_failed);
    hold_combo(3000);   /* g_combo_fired: still held, no second round */
    CHECK(g_flex_calls == flex_calls_hold);
    g_flex_fail = 0;
    g_combo_fired = 0; g_combo_t = 0;
    hold_combo(3000);
    CHECK(g_menu_open == 1 && g_vov_state == 1);

    /* 1e: classic 2.36 mode (!g_canvas_mode) still allows DM fallback when FlexMem fails */
    reset_pad_state();
    g_canvas_mode = 0; g_flex_fail = 1; g_dm_fail = 0;
    CHECK(vov_ready() == 1);
    CHECK(g_dm_calls == 1);
    g_canvas_mode = 1;

    /* 1e2: the work block took FlexibleMemory after the memory valve (CUSA17722): the overlay takes no FlexibleMemory.
     *      Classic: DirectMemory only. Canvas: no DirectMemory either, the overlay is off. */
    reset_pad_state();
    g_valve_flex_work = 1; g_canvas_mode = 0;
    CHECK(vov_ready() == 1);
    CHECK(g_flex_calls == 0 && g_dm_calls == 1);
    reset_pad_state();
    g_valve_flex_work = 2; g_canvas_mode = 1;
    CHECK(vov_ready() == 0 && g_vov_state == 0);   /* not for good: it waits for the flag to clear */
    CHECK(g_flex_calls == 0 && g_dm_calls == 0);
    /* classic, no DirectMemory either: the menu waits too, and the failed DirectMemory tries do not fall back to
       FlexibleMemory (g_dm_no_flex); once the work block is gone (flag cleared) it takes FlexibleMemory */
    reset_pad_state();
    g_flips += 60u;
    g_valve_flex_work = 1; g_canvas_mode = 0; g_flex_fail = 0; g_dm_fail = 1;
    CHECK(vov_ready() == 0 && g_vov_state == 0 && g_flex_calls == 0 && g_dm_calls == 4 && g_dm_no_flex == 0);
    /* the retry (every frame while the menu waits) tries DirectMemory once per 60 flips only: alloc_dm logs each
       failure */
    g_flips += 59u;
    CHECK(vov_ready() == 0 && g_vov_state == 0 && g_dm_calls == 4);
    /* and only the sizes the largest free DirectMemory block holds */
    g_flips += 1u; g_dm_av = 0x10000u;
    CHECK(vov_ready() == 0 && g_vov_state == 0 && g_dm_calls == 4);
    g_flips += 60u; g_dm_av = (VOV_BUF_SZ + 0xFFFFu) & ~(size_t)0xFFFFu; g_dm_fail = 0;
    CHECK(vov_ready() == 1 && g_vov_state == 1 && g_dm_calls == 5 && g_flex_calls == 0);
    reset_pad_state();
    g_dm_av = 0x1000000u; g_dm_fail = 1;
    g_valve_flex_work = 0;
    CHECK(vov_ready() == 1 && g_vov_state == 1 && g_flex_calls == 1);
    g_dm_fail = 0; g_canvas_mode = 1;
    g_valve_flex_work = 0;

    /* 1e2b: little FlexibleMemory is left to the game: its thread stacks come from there (Horizon Zero Dawn, "BinkStartAsyncThread failed"). DirectMemory first,
     *       two bitmaps with 8 MB kept, one with 2 MB kept when FlexibleMemory is as good as gone; the game's last only when there is nothing else */
    for (int canvas = 0; canvas < 2; canvas++) {
        reset_pad_state(); g_canvas_mode = canvas; g_flex_av = 0; g_dm_av = 0x3980000u;
        CHECK(vov_ready() == 1 && g_flex_calls == 0 && g_dm_calls == 1 && g_menu_va && g_menu_sz == ((2u * VOV_BUF_SZ + 0xFFFFu) & ~(size_t)0xFFFFu) && g_dm_no_flex == 0);
        reset_pad_state(); g_canvas_mode = canvas; g_dm_av = 0x408000u;                       /* 4 MB: in play */
        CHECK(vov_ready() == 1 && g_flex_calls == 0 && g_dm_calls == 1 && g_menu_sz == ((VOV_BUF_SZ + 0xFFFFu) & ~(size_t)0xFFFFu));
        reset_pad_state(); g_canvas_mode = canvas; g_flex_av = 0x400000u;                     /* 4 MB of FlexibleMemory: the 8 MB rule holds, and there is no such block */
        CHECK(vov_ready() == 1 && g_flex_calls == 1 && g_dm_calls == 0 && !g_menu_va);
        reset_pad_state(); g_canvas_mode = canvas; g_flex_av = 0; g_dm_av = 0x100000u;        /* nothing anywhere: as before */
        CHECK(vov_ready() == 1 && g_flex_calls == 1 && g_dm_calls == 0 && !g_menu_va);
        reset_pad_state(); g_canvas_mode = canvas; g_flex_av = 0x600000u + 0x100000u; g_dm_av = 0x3980000u;   /* room for two bitmaps, not for ten */
        CHECK(vov_ready() == 1 && g_flex_calls == 1 && g_dm_calls == 0);
    }
    g_flex_av = 0x4000000u; g_dm_av = 0x1000000u; g_canvas_mode = 1;

    /* 1e3: let go too early. The first short press is only in the log (a game may use the buttons itself), a second one within 10 s says
     *      how the menu is opened, once; both down in passing is nothing, nor is a menu that was held open and closed */
    reset_pad_state(); g_flex_fail = 0; g_canvas_mode = 1; g_hints = 0;
    {
        PadDataRaw p; memset(&p, 0, sizeof(p)); p.lx = p.ly = p.rx = p.ry = 0x80;
        const uint32_t ms[6] = { 20, 700, 700, 30, 900, 2900 }, gap[6] = { 500, 15000, 500, 500, 500, 500 };   /* held, then let go for */
        const int want[6] = { 0, 0, 0, 0, 1, 1 };
        for (int i = 0; i < 6; i++) {
            p.buttons = PAD_L3 | PAD_R3; p.timestamp = g_now_us; pad_menu_real(&p);
            g_now_us += ms[i] * 1000ull;
            p.buttons = 0; p.timestamp = g_now_us; pad_menu_real(&p);
            CHECK(g_hints == want[i] && !g_menu_open);
            g_now_us += gap[i] * 1000ull;
        }
        CHECK(g_hint_s == 3 && !strcmp(g_hint, "L3+R3") && strstr(g_log_buf, "menu: L3+R3 held 700 of 3000 ms, not opened") && !strstr(g_log_buf, "held 20 of"));
    }

    /* 1f: canvas mode drawable -> opens menu, allocates FlexMem only (0 DM), sets g_vov_req during hold */
    reset_pad_state();
    g_canvas_mode = 1; g_flex_fail = 0;
    {
        PadDataRaw pkt; memset(&pkt, 0, sizeof(pkt));
        pkt.buttons = PAD_L3 | PAD_R3; pkt.lx = pkt.ly = pkt.rx = pkt.ry = 0x80; pkt.timestamp = g_now_us;
        pad_menu_real(&pkt);
        CHECK(g_vov_req == 1);        /* signaled io_thread at start of hold */
        CHECK(g_menu_open == 0);
        g_now_us += 3100000ull;
        pkt.timestamp = g_now_us;
        pad_menu_real(&pkt);
        CHECK(g_menu_open == 1);
        g_menu_seen = 1; g_pad_menu_t = g_now_us; pad_keep(&pkt, 1, g_now_us);
        CHECK(pkt.buttons == 0);      /* what the game gets, once it is on the screen (pad_keep.h; the menu's own read is not the game's any more) */
        CHECK(g_dm_calls == 0);       /* 0 DirectMemory bytes in canvas mode */
        CHECK(g_flex_calls == 1);
    }
    /* 1g: format turns unsupported while menu open -> auto-closes, stops swallowing pad */
    g_fmt_supported = 0;
    {
        PadDataRaw pkt; memset(&pkt, 0, sizeof(pkt));
        pkt.buttons = PAD_CROSS; pkt.lx = pkt.ly = pkt.rx = pkt.ry = 0x80; pkt.timestamp = ++g_now_us;
        pad_menu_real(&pkt);
        CHECK(g_menu_open == 0);
        { PadDataRaw q = pkt; q.buttons = 0; pad_keep(&q, 1, g_now_us); pad_keep(&pkt, 1, g_now_us); }
        CHECK(pkt.buttons == PAD_CROSS); /* not swallowed! */
    }
    g_fmt_supported = 1;
    printf("1 pad_gate: OK\n");

    /* ---- TEST 2: Canvas DCB overlay splicing & c236tier non-collision ---- */
    const uint64_t B_VA = 0x100000000ull, MID_VA = 0x101000000ull;
    const uint32_t slot = 2u, seq = 300u;
    uint8_t *slotb = g_gpu + SLOT0 + slot * SLOT_SZ;
    uint32_t *mine = (uint32_t *)(g_cv_ctl_mem + slot * CV_SLOT_BYTES + CV_DCB);
    uint32_t ref_dcb[256];

    /* 2a: idle (nothing to draw) -> bit-identical DCB, 0 allocs */
    reset_pad_state();
    g_cfg.overlay = 0; g_menu_open = 0; g_osd_toast_until = 0; g_cfg.dbg_mark_gen = 0;
    uint32_t n0 = build_fake_canvas_dcb(mine, slot, seq, tail64);
    memcpy(ref_dcb, mine, n0 * 4u);
    uint32_t n_idle = cv_osd_splice_canvas_dcb(mine, n0, B_VA, MID_VA, 1920u, 10u, slot, seq);
    CHECK(n_idle == n0);
    CHECK(memcmp(mine, ref_dcb, n0 * 4u) == 0);
    CHECK(g_flex_calls == 0 && g_dm_calls == 0);

    /* 2b: submit thread never allocates in canvas mode; sets g_vov_req and stays bit-identical until io_thread runs */
    g_cfg.overlay = 1; /* SMALL TL */
    uint32_t n_pre = cv_osd_splice_canvas_dcb(mine, n0, B_VA, MID_VA, 1920u, 10u, slot, seq);
    CHECK(n_pre == n0);
    CHECK(memcmp(mine, ref_dcb, n0 * 4u) == 0);
    CHECK(g_vov_req == 1 && g_flex_calls == 0 && g_dm_calls == 0);
    /* io_thread services g_vov_req */
    CHECK(vov_ready() == 1 && g_flex_calls == 1 && g_dm_calls == 0);

    /* 2c: c236tier table (0xB00..0xDF0) and STATS_OFF (0x960) pre-filled with sentinel; splice osd8 -> ZERO collision */
    uint8_t c236_snap[0x300], stats_snap[32];
    for (size_t i = 0; i < sizeof(c236_snap); ++i) c236_snap[i] = (uint8_t)((i * 37u + 11u) & 0xFFu);
    for (size_t i = 0; i < sizeof(stats_snap); ++i) stats_snap[i] = (uint8_t)(0xA0u + i);
    memcpy(slotb + 0xB00u, c236_snap, sizeof(c236_snap));
    memcpy(slotb + STATS_OFF, stats_snap, sizeof(stats_snap));
    *(volatile uint64_t *)(slotb + 0x900u) = 0x1122334455667788ull;

    cv_last_dfmt = 10u;
    uint32_t n_osd = cv_osd_splice_canvas_dcb(mine, n0, B_VA, MID_VA, 1920u, 10u, slot, seq);
    CHECK(n_osd == n0 + 66u);   /* a pass per picture since 24.12: with one for both, B was behind the panel of the mid too */
    /* Verify osd8 pass is present AFTER original body and BEFORE final 84-dword epilogue */
    int osd_at = find_shader_pass(mine, n_osd, (uint64_t)(uintptr_t)(g_gpu + g_sh8_off[15]), OSD8_RSRC1, OSD8_RSRC2);
    CHECK(osd_at > 0 && (uint32_t)osd_at < n_osd - CV_OSD_EPI_DW);
    CHECK(memcmp(mine + (n_osd - CV_OSD_EPI_DW), ref_dcb + (n0 - CV_OSD_EPI_DW), CV_OSD_EPI_DW * 4u) == 0);
    /* Verify NO collision with c236tier's 0xB00 table, STATS_OFF, or slotb+0x900 */
    CHECK(memcmp(slotb + 0xB00u, c236_snap, sizeof(c236_snap)) == 0);
    CHECK(memcmp(slotb + STATS_OFF, stats_snap, sizeof(stats_snap)) == 0);
    CHECK(*(volatile uint64_t *)(slotb + 0x900u) == 0x1122334455667788ull);
    /* Verify distinct WC/UC cpage table descriptors: each picture is read and written by its own pass (T#cur = T#out), dfmt=10 */
    uint32_t *tb_osd = (uint32_t *)(g_cv_ctl_mem + slot * CV_SLOT_BYTES + 0x7400u);
    uint32_t *tb_mid = (uint32_t *)(g_cv_ctl_mem + slot * CV_SLOT_BYTES + 0x7640u);
    CHECK(tb_osd[8] == (uint32_t)(B_VA >> 8) && tb_osd[16] == (uint32_t)(B_VA >> 8));
    CHECK(tb_mid[8] == (uint32_t)(MID_VA >> 8) && tb_mid[16] == (uint32_t)(MID_VA >> 8));
    CHECK(((tb_osd[9] >> 20) & 63u) == 10u && ((tb_mid[17] >> 20) & 63u) == 10u);
    CHECK((tb_osd[139] >> 24) == 2u && (tb_mid[139] >> 24) == 1u && ((tb_mid[139] ^ tb_osd[139]) & 0xFFFFFFu) == 0u && tb_mid[138] == tb_osd[138]);
    /* Verify dispatch dimensions match (cols*2, rows*2) */
    uint32_t disp_i = (uint32_t)osd_at + 8u;
    CHECK(mine[disp_i] == PKT3(0x15, 4, 1));
    CHECK(mine[disp_i + 1] == (tb_osd[139] & 0xFFu) * 2u);
    CHECK(mine[disp_i + 2] == ((tb_osd[139] >> 8) & 0xFFu) * 2u);

    /* FREE60: no generated frame in front of this one: the overlay on the real frame only, and no address of a buffer nobody has waited for */
    for (int s720 = 0; s720 < 2; s720++) {
        cv_keep_only = 1u; g_cv_720 = s720;
        n0 = build_fake_canvas_dcb(mine, slot, seq, tail64);
        n_osd = cv_osd_splice_canvas_dcb(mine, n0, B_VA, MID_VA, 1920u, 10u, slot, seq);
        CHECK(n_osd == n0 + 33u && tb_osd[8] == (uint32_t)(B_VA >> 8) && tb_osd[16] == (uint32_t)(B_VA >> 8) && (tb_osd[139] >> 24) == 2u);
        cv_keep_only = 0u; g_cv_720 = 0;
    }

    /* 2d: Capture frames (shot / bench) stay clean (bit-identical) even with menu OPEN & counter ON */
    g_menu_open = 1; g_menu_edit = g_cfg;
    n0 = build_fake_canvas_dcb(mine, slot, seq, tail64);
    memcpy(ref_dcb, mine, n0 * 4u);
    g_shot_sup = 1;
    CHECK(cv_osd_splice_canvas_dcb(mine, n0, B_VA, MID_VA, 1920u, 10u, slot, seq) == n0);
    CHECK(memcmp(mine, ref_dcb, n0 * 4u) == 0);
    g_shot_sup = 0; g_bench_offscreen = 1;
    CHECK(cv_osd_splice_canvas_dcb(mine, n0, B_VA, MID_VA, 1920u, 10u, slot, seq) == n0);
    CHECK(memcmp(mine, ref_dcb, n0 * 4u) == 0);
    g_bench_offscreen = 0; g_bench_enabled = 1;
    CHECK(cv_osd_splice_canvas_dcb(mine, n0, B_VA, MID_VA, 1920u, 10u, slot, seq) == n0);
    CHECK(memcmp(mine, ref_dcb, n0 * 4u) == 0);
    g_bench_enabled = 0;

    /* 2e: 10-bit display format (dfmt=9) + PS4 Pro Neo T# bit (g_t_is_neo=1) */
    cv_last_dfmt = 9u; g_t_dfmt = 9u; g_t_is_neo = 1;
    n0 = build_fake_canvas_dcb(mine, slot, seq, tail64);
    n_osd = cv_osd_splice_canvas_dcb(mine, n0, B_VA, MID_VA, 1920u, 10u, slot, seq);
    CHECK(n_osd == n0 + 66u);
    CHECK(((tb_osd[9] >> 20) & 63u) == 9u && ((tb_mid[17] >> 20) & 63u) == 9u);
    CHECK(tb_osd[14] == GNM_T6_ALT_TILE_MODE_NEO && tb_mid[22] == GNM_T6_ALT_TILE_MODE_NEO);
    g_t_is_neo = 0; cv_last_dfmt = 10u; g_t_dfmt = 10u;

    /* 2f: g_cv_720 == 1 -> two passes (B 1080p at cpage+0x7400, mid 720p s=2 at cpage+0x7640) */
    g_cv_720 = 1;
    n0 = build_fake_canvas_dcb(mine, slot, seq, tail64);
    n_osd = cv_osd_splice_canvas_dcb(mine, n0, B_VA, MID_VA, 1920u, 10u, slot, seq);
    CHECK(n_osd == n0 + 66u);
    uint32_t *tb_m720 = (uint32_t *)(g_cv_ctl_mem + slot * CV_SLOT_BYTES + 0x7640u);
    CHECK((tb_osd[139] >> 24) == 2u);
    CHECK((tb_m720[139] >> 24) == 1u);
    CHECK(((tb_m720[138] >> 12) & 0xFu) == 2u); /* scale s=2 (2/3) for 720p mid */
    CHECK((tb_m720[10] & 0x3FFFu) == 1279u && ((tb_m720[10] >> 14) & 0x3FFFu) == 719u);
    g_cv_720 = 0;

    /* 2g: ring mode (g_cv_lite 2 / 4): B is the next A, so the overlay goes on both, opaque (the mid already has it from A) */
    g_cv_lite = 2;
    n0 = build_fake_canvas_dcb(mine, slot, seq, tail64);
    n_osd = cv_osd_splice_canvas_dcb(mine, n0, B_VA, MID_VA, 1920u, 10u, slot, seq);
    CHECK(n_osd == n0 + 66u && (tb_osd[139] >> 24) == 2u && (tb_mid[139] >> 24) == 1u && tb_mid[8] == (uint32_t)(MID_VA >> 8));
    CHECK(((tb_osd[139] >> 16) & 255u) == 255u && ((tb_mid[139] >> 16) & 255u) == 255u);
    g_cv_720 = 1; g_cv_lite = 4;   /* 720p: a pass per picture too */
    n0 = build_fake_canvas_dcb(mine, slot, seq, tail64);
    n_osd = cv_osd_splice_canvas_dcb(mine, n0, B_VA, MID_VA, 1920u, 10u, slot, seq);
    CHECK(n_osd == n0 + 66u && (tb_osd[139] >> 24) == 2u && (tb_m720[139] >> 24) == 1u);
    CHECK(((tb_osd[139] >> 16) & 255u) == 255u && ((tb_m720[139] >> 16) & 255u) == 255u);
    g_cv_720 = 0; g_cv_lite = 0;

    /* 2h: SHARED: B is not on the screen, so the real frame's overlay goes on the game's own 1280x720 buffer, last, with a table no
     *     other pass has; the generated one as ever */
    {
        const OsdPic real = { 0x300000000ull, 1280u, 720u, 1280u };
        const uint64_t mids[3] = { MID_VA, MID_VA + 0x1000000ull, MID_VA + 0x2000000ull };
        for (int c720 = 0; c720 < 2; c720++) for (uint32_t nm = 1u; nm <= 3u; nm++) {
            uint32_t *tb_real = (uint32_t *)(g_cv_ctl_mem + slot * CV_SLOT_BYTES + 0x7400u);   /* B's, which has no pass here */
            g_osd_real = real; g_cv_720 = c720;
            n0 = build_fake_canvas_dcb(mine, slot, seq, tail64);
            memcpy(ref_dcb, mine, n0 * 4u);
            n_osd = cv_osd_splice_canvas_dcb_multi(mine, n0, B_VA, mids, nm, 1920u, 10u, slot, seq);
            CHECK(n_osd == n0 + (nm + 1u) * 33u);
            CHECK(memcmp(mine + (n_osd - CV_OSD_EPI_DW), ref_dcb + (n0 - CV_OSD_EPI_DW), CV_OSD_EPI_DW * 4u) == 0);
            CHECK(tb_real[8] == (uint32_t)(real.va >> 8) && (tb_real[139] >> 24) == 2u && (tb_real[10] & 0x3FFFu) == 1279u);
            CHECK((tb_real[138] >> 12 & 15u) == 2u && (tb_real[138] & 0xFFFu) == 42u);     /* 64 px and 512 px wide on 1080p: two thirds */
            const uint32_t *last = mine + (n_osd - CV_OSD_EPI_DW - 33u) + 7u;                 /* the last pass reads that table */
            CHECK(last[0] == PKT3(0x76, 3, 1) && last[2] == (uint32_t)(uintptr_t)tb_real);
            uint32_t *tb_1 = (uint32_t *)(g_cv_ctl_mem + slot * CV_SLOT_BYTES + 0x7640u);
            CHECK(tb_1[16] == (uint32_t)(MID_VA >> 8) && (tb_1[139] >> 24) == 1u);
        }
        memset(&g_osd_real, 0, sizeof(g_osd_real)); g_cv_720 = 0;
    }
    printf("2 canvas_splice: OK\n");

    /* ---- TEST 3: Native frames in a canvas session (build_dcb_canvas_osd) ---- */
    /* 3a: idle -> returns 0 */
    g_menu_open = 0; g_cfg.overlay = 0; g_osd_toast_until = 0;
    uint32_t *out_m = NULL;
    CHECK(build_dcb_canvas_osd(&out_m, B_VA, 1920u, 1080u, 1920u, 10u, 1920u * 1088u * 4u, slot, 400u, nop64) == 0);

    /* 3b: busy skip with cv_pending_seq != 0 on SAME slot -> switches to (slot+1)&3, leaves pending slot untouched */
    g_menu_open = 1;
    cv_pending_seq = 399u; cv_pending_slot = slot;
    uint8_t pend_tb_snap[560];
    for (size_t i = 0; i < sizeof(pend_tb_snap); ++i) pend_tb_snap[i] = (uint8_t)(i ^ 0x5Au);
    memcpy(slotb + SLOT_TB2_OFF, pend_tb_snap, sizeof(pend_tb_snap));
    *(volatile uint64_t *)(slotb + 0x900u) = 0xDEADBEEFCAFEBABEull;
    g_t_dfmt = 9u; /* 10-bit display format */
    uint32_t n_nat = build_dcb_canvas_osd(&out_m, B_VA, 1920u, 1080u, 1920u, 10u, 1920u * 1088u * 4u, slot, 400u, nop64);
    CHECK(n_nat > 64u && out_m == (uint32_t *)(g_gpu + DCB8_OFF + ((slot + 1u) & 3u) * DCB8_SZ));
    /* Pending slot's table, label, c236 table, and stats are 100% untouched! */
    CHECK(memcmp(slotb + SLOT_TB2_OFF, pend_tb_snap, sizeof(pend_tb_snap)) == 0);
    CHECK(*(volatile uint64_t *)(slotb + 0x900u) == 0xDEADBEEFCAFEBABEull);
    CHECK(memcmp(slotb + 0xB00u, c236_snap, sizeof(c236_snap)) == 0);
    CHECK(memcmp(slotb + STATS_OFF, stats_snap, sizeof(stats_snap)) == 0);
    /* Check native DCB: has osd8, NO rcas8, flags=2 (cur only), dfmt=9, ends with nop64, own slotb+0x900 untouched */
    CHECK(find_shader_pass(out_m, n_nat, (uint64_t)(uintptr_t)(g_gpu + g_sh8_off[15]), OSD8_RSRC1, OSD8_RSRC2) >= 0);
    CHECK(find_shader_pass(out_m, n_nat, (uint64_t)(uintptr_t)(g_gpu + g_sh8_off[14]), RCAS8_RSRC1, RCAS8_RSRC2) < 0);
    CHECK(memcmp(out_m + (n_nat - 64u), nop64, 64u * 4u) == 0);
    uint8_t *slotb_alt = g_gpu + SLOT0 + ((slot + 1u) & 3u) * SLOT_SZ;
    uint32_t *tb_alt = (uint32_t *)(slotb_alt + SLOT_TB2_OFF);
    CHECK((tb_alt[139] >> 24) == 2u);
    CHECK(((tb_alt[9] >> 20) & 63u) == 9u);
    /* two_canvas: a second canvas behind it, its place is passed over as well */
    cv_next_seq = 400u; cv_next_slot = (slot + 1u) & 3u; memset(g_co_tag, 0, sizeof(g_co_tag));
    CHECK(build_dcb_canvas_osd(&out_m, B_VA, 1920u, 1080u, 1920u, 10u, 1920u * 1088u * 4u, slot, 401u, nop64) > 64u);
    CHECK(out_m == (uint32_t *)(g_gpu + DCB8_OFF + ((slot + 2u) & 3u) * DCB8_SZ));
    /* FG off, both through and left for good: their places are free again; the older one alone through: only its own */
    static const struct { int older, newer; uint32_t place; } gone[3] = { { 0, 0, 2u }, { 1, 0, 0u }, { 1, 1, 0u } };
    for (int i = 0; i < 3; i++) {
        cv_two_on = 1; cv_label_mem[0] = gone[i].older ? cv_pending_seq : 0u; cv_label_mem[1] = gone[i].newer ? cv_next_seq : 0u; memset(g_co_tag, 0, sizeof(g_co_tag));
        CHECK(build_dcb_canvas_osd(&out_m, B_VA, 1920u, 1080u, 1920u, 10u, 1920u * 1088u * 4u, slot, 401u, nop64) > 64u);
        CHECK(out_m == (uint32_t *)(g_gpu + DCB8_OFF + ((slot + gone[i].place) & 3u) * DCB8_SZ));
        memset(g_co_tag, 0, sizeof(g_co_tag));
        CHECK(build_dcb_canvas_osd(&out_m, B_VA, 1920u, 1080u, 1920u, 10u, 1920u * 1088u * 4u, slot + 1u, 402u, nop64) > 64u);
        CHECK(out_m == (uint32_t *)(g_gpu + DCB8_OFF + ((slot + (gone[i].newer ? 1u : 2u)) & 3u) * DCB8_SZ));
    }
    cv_two_on = 0;
    cv_next_seq = 0; memset(g_co_tag, 0, sizeof(g_co_tag));
    cv_pending_seq = 0; g_t_dfmt = 10u;

    /* 3c: FG off / hibernation (no g_work) with tail64 -> still draws cur-only overlay, slotb+0x900 preserved */
    *(volatile uint64_t *)(slotb + 0x900u) = 0x123456789ABCDEF0ull;
    g_fg_off = 1;
    n_nat = build_dcb_canvas_osd(&out_m, B_VA, 1920u, 1080u, 1920u, 10u, 1920u * 1088u * 4u, slot, 401u, tail64);
    CHECK(n_nat > 64u && out_m == (uint32_t *)(g_gpu + DCB8_OFF + slot * DCB8_SZ));
    CHECK(*(volatile uint64_t *)(slotb + 0x900u) == 0x123456789ABCDEF0ull);
    CHECK(memcmp(out_m + (n_nat - 64u), tail64, 64u * 4u) == 0);
    /* 3d: FG switched off with the last canvas frame never harvested (its place stays taken for good), the GPU one frame
       behind the game: no list, label or table of a frame the GPU still has to run is written again */
    memset(g_co_tag, 0, sizeof(g_co_tag));
    cv_pending_seq = 499u; cv_pending_slot = 499u & 3u;
    {
        uint32_t *prev_m = NULL, prev_n = 0u, prev_tag = 0u, prev_place = 0u;
        static uint32_t prev_copy[1024];
        for (uint32_t f = 500u; f < 540u; ++f) {
            uint32_t nn = build_dcb_canvas_osd(&out_m, B_VA, 1920u, 1080u, 1920u, 10u, 1920u * 1088u * 4u, f & 3u, f, nop64);
            CHECK(nn > 64u);
            uint32_t place = (uint32_t)(((uint8_t *)out_m - (g_gpu + DCB8_OFF)) / DCB8_SZ);
            CHECK(place != cv_pending_slot);
            if (prev_m) {
                CHECK(place != prev_place && memcmp(prev_m, prev_copy, prev_n * 4u) == 0);
                *(volatile uint32_t *)(g_gpu + SLOT0 + prev_place * SLOT_SZ + CV_OSD_LBL_OFF) = prev_tag;   /* now the GPU is through with it */
            }
            prev_m = out_m; prev_n = nn; prev_tag = f; prev_place = place;
            memcpy(prev_copy, out_m, nn * 4u);
        }
        /* the GPU stands: the three places fill, then the frame goes without the overlay; a list that was never sent frees its place */
        cv_pending_slot = 0u; memset(g_co_tag, 0, sizeof(g_co_tag));
        for (uint32_t f = 601u; f < 604u; ++f) CHECK(build_dcb_canvas_osd(&out_m, B_VA, 1920u, 1080u, 1920u, 10u, 1920u * 1088u * 4u, f & 3u, f, nop64) > 64u);
        CHECK(build_dcb_canvas_osd(&out_m, B_VA, 1920u, 1080u, 1920u, 10u, 1920u * 1088u * 4u, 0u, 604u, nop64) == 0);
        canvas_osd_unsent();
        CHECK(build_dcb_canvas_osd(&out_m, B_VA, 1920u, 1080u, 1920u, 10u, 1920u * 1088u * 4u, 1u, 605u, nop64) > 64u);
        CHECK(out_m == (uint32_t *)(g_gpu + DCB8_OFF + 3u * DCB8_SZ));
        cv_pending_seq = 0u; memset(g_co_tag, 0, sizeof(g_co_tag));
    }
    g_fg_off = 0;
    printf("3 native_canvas_osd: OK\n");

    /* ---- TEST 4: opt_status canvas-inert rows & FG OFF/ON toggle ---- */
    OptState st;
    fg_config_t cfg; cfg_defaults(&cfg);
    g_canvas_mode = 1;
    opt_state_now(&cfg, &st);
    CHECK(opt_fg(&st).st == OPT_ACTIVE);
    /* Game vectors act in canvas mode too (the canvas engine reads cv_gv): off -> OFF, on -> live state */
    CHECK(opt_row_stat(&st, OPT_ROW_GV).st == OPT_OFF);
    st.game_vectors = 1;
    st.cv_gv_state = 0; CHECK(opt_row_stat(&st, OPT_ROW_GV).st == OPT_INERT && strcmp(opt_row_stat(&st, OPT_ROW_GV).why, "not found") == 0);
    st.cv_gv_state = 1; CHECK(opt_row_stat(&st, OPT_ROW_GV).st == OPT_READY && strcmp(opt_row_stat(&st, OPT_ROW_GV).why, "searching") == 0);
    st.cv_gv_state = 2; CHECK(opt_row_stat(&st, OPT_ROW_GV).st == OPT_READY && strcmp(opt_row_stat(&st, OPT_ROW_GV).why, "verifying") == 0);
    st.cv_gv_state = 3; CHECK(opt_row_stat(&st, OPT_ROW_GV).st == OPT_ACTIVE && strcmp(opt_row_stat(&st, OPT_ROW_GV).why, "locked") == 0);
    st.cv_gv_state = 4; CHECK(opt_row_stat(&st, OPT_ROW_GV).st == OPT_ACTIVE && strcmp(opt_row_stat(&st, OPT_ROW_GV).why, "camera vectors") == 0);
    st.game_vectors = 0; st.cv_gv_state = 0;
    {   /* both canvas and classic hide the five dead SLIM rows (10 visible with FG on, 4 with FG off) */
        int a[OPT_ROW_N], b[OPT_ROW_N];
        int na = opt_menu_rows_cv(1, 0, 30, 1, a), nb = opt_menu_rows_cv(1, 0, 30, 0, b);
        CHECK(nb == opt_menu_rows(1, 0, 30, b) && nb == OPT_ROW_N - 5);
        CHECK(na == OPT_ROW_N - 5);
        CHECK(opt_menu_index_of(a, na, OPT_ROW_FG) == 0 && opt_menu_index_of(a, na, OPT_ROW_FG_VER) == 1 &&
              opt_menu_index_of(a, na, OPT_ROW_HZ) == 2 && opt_menu_index_of(a, na, OPT_ROW_MULT) == 3 &&
              opt_menu_index_of(a, na, OPT_ROW_COUNTER) == 4 && opt_menu_index_of(a, na, OPT_ROW_GV) == 5);
        CHECK(opt_menu_index_of(a, na, OPT_ROW_MODE) < 0 && opt_menu_index_of(a, na, OPT_ROW_SHARP) < 0 &&
              opt_menu_index_of(a, na, OPT_ROW_AA) < 0 && opt_menu_index_of(a, na, OPT_ROW_B30) < 0 &&
              opt_menu_index_of(a, na, OPT_ROW_SHQ) < 0);
        CHECK(opt_menu_index_of(a, na, OPT_ROW_HUD) == 6 && opt_menu_index_of(a, na, OPT_ROW_LOCK) == 7 &&
              opt_menu_index_of(a, na, OPT_ROW_FORCE) == 8 && opt_menu_index_of(a, na, OPT_ROW_OPACITY) == 9);
        CHECK(opt_menu_rows_cv(0, 0, 30, 1, a) == 5);
    }
    /* HUD protection: real ON/OFF toggle */
    st.hud_protect = 0; CHECK(opt_row_stat(&st, OPT_ROW_HUD).st == OPT_OFF);
    /* review 4, 6: the canvas's own flow (no vectors, not the 2.37 tier) does not read the switch, so the row no longer
       says "active" there (test_menu_truth.py); with locked vectors it is what it was */
    st.hud_protect = 1; CHECK(opt_row_stat(&st, OPT_ROW_HUD).st == OPT_INERT && strcmp(opt_row_stat(&st, OPT_ROW_HUD).why, "works only with game vectors") == 0);
    st.cv_gv_state = 3; CHECK(opt_row_stat(&st, OPT_ROW_HUD).st == OPT_ACTIVE && strcmp(opt_row_stat(&st, OPT_ROW_HUD).why, "static ui guard") == 0);
    st.hud_rect = 1; CHECK(opt_row_stat(&st, OPT_ROW_HUD).st == OPT_ACTIVE && strcmp(opt_row_stat(&st, OPT_ROW_HUD).why, "static + hud rect") == 0);
    st.hud_protect = 0; st.hud_rect = 0; st.cv_gv_state = 0;
    int inert_rows[5] = { OPT_ROW_MODE, OPT_ROW_SHARP, OPT_ROW_AA, OPT_ROW_B30, OPT_ROW_SHQ };
    for (int i = 0; i < 5; ++i) {
        OptStat r = opt_row_stat(&st, inert_rows[i]);
        CHECK(r.st == OPT_INERT && strcmp(r.why, "canvas mode") == 0);
        char det[64];
        CHECK(opt_row_detail(det, sizeof(det), inert_rows[i], r) != 0);
        CHECK(strlen(det) <= 38u);
        if (inert_rows[i] == OPT_ROW_MODE) CHECK(strcmp(det, "CLASSIC MODE: canvas mode") == 0);
    }
    /* Classic 2.36 (canvas_mode == 0): rows behave as before */
    g_canvas_mode = 0;
    opt_state_now(&cfg, &st);
    CHECK(opt_mode(&st).st == OPT_OFF && opt_sharp(&st).st == OPT_OFF && opt_aa(&st).st == OPT_OFF);
    /* FG OFF -> ON live toggle via cfg_apply_live & want_fg */
    g_canvas_mode = 1; g_detected_60fps = 0;
    cfg.framegen = 0; cfg_apply_live(&cfg, NULL);
    CHECK(g_fg_off == 1);
    int want_off = (!g_fg_off || (!g_canvas_mode && 1)) && (!g_detected_60fps || (g_cfg.fps_lock == 30 && !g_auto_route));
    CHECK(want_off == 0);
    cfg.framegen = 1; cfg_apply_live(&cfg, NULL);
    CHECK(g_fg_off == 0);
    int want_on = (!g_fg_off || (!g_canvas_mode && 1)) && (!g_detected_60fps || (g_cfg.fps_lock == 30 && !g_auto_route));
    CHECK(want_on == 1);
    printf("4 menu_status_and_toggle: OK\n");
    return 0;
}
"""


# shaders.h blocks of the two warps, as llc 22.1.8 generates them from the .ll files proven below.
WARP_BLOCK_SHA = {
    "warp8": "41d1f7fbd7ad89f58b6613767b3040a3891ae393b74e322b8ecfedf076eebc30",
    "warp8g": "b24b0809d82401517e42ef9775cf5d31ac0c0cac1715d4627e2a27eae283e387",
}


def git_show(path: str) -> str:
    r = subprocess.run(["git", "-C", str(ROOT), "show", f"9dfb76f4:{path}"], capture_output=True, check=True)
    return r.stdout.decode("utf-8").replace("\r\n", "\n")


def shader_blocks(header: str) -> dict:
    """name -> text of one shader in shaders.h (its three defines and its code array); "" -> everything else."""
    blocks = {}
    pat = re.compile(r"#define (\w+)_RSRC1 .*?\n\};\n", re.S)
    for m in pat.finditer(header):
        blocks[m.group(1).lower()] = m.group(0)
    blocks[""] = pat.sub("", header)
    return blocks


def optimized_ir(name: str, ir: str) -> str:
    """The shader after -O2 for gfx700, with values and labels numbered by first appearance and without comments."""
    clang = find_toolchain()[1]
    OUT.mkdir(parents=True, exist_ok=True)
    src = OUT / f"{name}.ll"
    src.write_text(ir, encoding="utf-8", newline="\n")
    r = subprocess.run([clang, "--target=amdgcn--", "-mcpu=gfx700", "-nogpulib", "-O2", "-w", "-S", "-emit-llvm",
                        "-x", "ir", str(src), "-o", "-"], capture_output=True, text=True)
    assert r.returncode == 0, f"{name}: clang cannot optimise amdgcn IR:\n{r.stderr[-2000:]}"
    out = [ln.split(" ; preds")[0].rstrip() for ln in r.stdout.splitlines()
           if not ln.startswith(("; ModuleID", "source_filename"))]
    assert sum("llvm.amdgcn.image.store" in ln for ln in out) >= 2, f"{name}: no image store left"
    names = {}
    number = lambda m: "%" + str(names.setdefault(m.group(1), len(names)))
    text = re.sub(r"^([\w.$-]+):", r"%\1:", "\n".join(out), flags=re.M)   # labels are written without the %
    return re.sub(r"%([\w.$-]+)", number, text)


def check_warp_baseline() -> None:
    """warp8 / warp8g with mid1080 not used are the 9dfb76f4 shaders.

    Outside mid1080 every table gives T#out the W and H of T#cur (checked on the source first), and the shader reads only
    W-1 and H-1 of that dword. Reading them from T#out again must make the optimiser drop the whole mid1080 mapping and
    leave the 9dfb76f4 shader, instruction for instruction. warp8g also rebuilds the store coordinate from the lane number:
    the dispatch is 64 x 1 x 1 threads in one wave64, so the lane is the thread id."""
    flow = extract_func(MAIN_C, "static uint32_t build_dcb_flow8(")
    assert "fill_table8_wh(tb, P, C, M1, g_bw, g_bh, pitch, tidx," in flow
    assert re.findall(r"make_t\((tb2? \+ (?:8|16), [^)]*)\)", flow) == [
        "tb + 16, M1, g_mid1080_w, g_mid1080_h, g_mid1080_pitch, tidx",     # inside if (g_mid1080), next assert
        "tb2 + 16, M2, g_mid1080_w, g_mid1080_h, g_mid1080_pitch, tidx",
        "tb2 + 16, M2, g_bw, g_bh, pitch, tidx"]
    assert re.search(r"if \(g_mid1080\) \{[^\n]*\n\s*make_t\(tb \+ 16, M1,", flow)
    assert re.search(r"if \(g_mid1080\) \{[^\n]*\n\s*make_t\(tb2 \+ 16, M2, g_mid1080_w.*?\}\s*else make_t\(tb2 \+ 16, M2, g_bw",
                     flow, re.S)
    # beta21 #34 late_tail: DCB2 (the real frame's own flip) sets the compute state again before its passes
    assert "*p++ = 0x207; *p++ = 64; *p++ = 1; *p++ = 1;" in flow and flow.count("0x207") == 2
    assert re.search(r"PASS_BARRIER\(\);\s*\*p\+\+ = PKT3\(0x76, 4, 1\); \*p\+\+ = 0x207; \*p\+\+ = 64; \*p\+\+ = 1; "
                     r"\*p\+\+ = 1;\s*EMIT_REAL_WORK\(\);", flow), "the second 0x207 is DCB2's (late_tail)"
    table_h = (SRC / "fg8_table.h").read_text(encoding="utf-8").replace("\r\n", "\n")
    wh = extract_func(table_h, "static inline void fill_table8_wh(")
    assert "make_t(tb + 8, C, w, h, pitch, tidx);" in wh and "make_t(tb + 16, M, w, h, pitch, tidx);" in wh
    tier_h = (SRC / "c236tier.h").read_text(encoding="utf-8").replace("\r\n", "\n")
    tier_t = re.findall(r"canvas_scene_texture\(tb \+ (8|16), \w+, ([^)]*)\);", tier_h)
    assert tier_t == [("8", "1920u, 1080u, pitch, tile, dfmt"), ("16", "1920u, 1080u, pitch, tile, dfmt")] * 2
    users = {p.name: len(re.findall(r"\bWARP8G?_RSRC1\b", p.read_text(encoding="utf-8", errors="replace")))
             for p in SRC.glob("*.[ch]") if p.name != "shaders.h"}
    assert {k: v for k, v in users.items() if v} == {"main.c": 5, "c236tier.h": 1}, users   # 4 passes + gv_rsrc_warp8g

    for name, dim in (("warp8", "%to2"), ("warp8g", "%tw2")):
        ir = (ROOT / "classic" / "shaders" / f"{name}.ll").read_text(encoding="utf-8").replace("\r\n", "\n")
        assert sorted(re.findall(rf"= (\w+ i32 {dim}, \d+)\n", ir)) == [f"and i32 {dim}, 16383", f"lshr i32 {dim}, 14"]
        assert len(re.findall(rf"{dim}\b", ir)) == 3, f"{name}: another use of T#cur dword 2"
        new = optimized_ir(f"{name}_new", ir)
        base = optimized_ir(f"{name}_base", git_show(f"classic/shaders/{name}.ll"))
        assert new != base   # with the mapping still reachable the two differ: the comparison below is not empty
        swaps = [(f"{dim} = extractelement <8 x i32> %tc, i32 2\n", f"{dim} = extractelement <8 x i32> %to, i32 2\n")]
        if name == "warp8g":
            swaps.append(("%lane = call i32 @llvm.amdgcn.mbcnt.hi(i32 -1, i32 %mlo)\n", "%lane = add i32 %tid, 0\n"))
        for a, b in swaps:
            assert ir.count(a) == 1, f"{name}: {a.strip()}"
            ir = ir.replace(a, b)
        assert optimized_ir(f"{name}_same_size", ir) == base, f"{name}: not the 9dfb76f4 shader when mid1080 is not used"

    # feat120 UPS: ups4 (the upscaler), rin8 / rout8 (scene_rect.h), sqv8 (velfind.h) and vecp8 (gvprobe.h) are new shaders and are taken out first; all others must be the ones of 9dfb76f4
    text = re.sub(r"#define (?:UPS4|RIN8|ROUT8|SQV8|VECP8)_RSRC1 .*?\n\};\n\n?", "", (SRC / "shaders.h").read_text(encoding="utf-8").replace("\r\n", "\n"), flags=re.S)
    cur = shader_blocks(text)
    was = shader_blocks(git_show("classic/source/shaders.h"))
    assert cur.keys() == was.keys()
    diff = {k for k in cur if cur[k] != was[k]}
    # #35 fade_hi: me1 and me1c read a new flag bit; with it off they keep the old thresholds
    assert diff <= set(WARP_BLOCK_SHA) | {"me1", "me1c", "osd8"}, f"shaders.h: other shaders changed vs 9dfb76f4: {diff}"
    print("5a warp_baseline: OK")


def find_llc() -> "str | None":
    """llc 22.1.8, the one shaders.h is generated with (VCFG_LLC, config.json, PATH or the LLVM 22 package); another version makes
    other code for the same .ll, so it cannot check the header."""
    for llc in (os.environ.get("VCFG_LLC"), host_cc.llvm("llc"), shutil.which("llc"), "/usr/lib/llvm-22/bin/llc"):
        if llc and pathlib.Path(llc).exists():
            ver = subprocess.run([llc, "--version"], capture_output=True, text=True).stdout
            if re.search(r"LLVM version 22\.1\.8\b", ver):
                return llc
    return None


def check_warp_blocks() -> None:
    """warp8 / warp8g in shaders.h: the pinned blocks, and what llc makes of the .ll files when llc 22.1.8 is here."""
    cur = shader_blocks((SRC / "shaders.h").read_text(encoding="utf-8").replace("\r\n", "\n"))
    for name, sha in WARP_BLOCK_SHA.items():
        got = hashlib.sha256(cur[name].encode()).hexdigest()
        assert got == sha, f"shaders.h: {name} is not the block generated from the proven {name}.ll ({got})"
    print("5b warp_blocks pinned: OK")
    llc = find_llc()
    if not llc:
        print("SKIPPED: shaders.h against what llc makes of warp8.ll and warp8g.ll, needs llc 22.1.8 (VCFG_LLC, or llc_gfx700 in config.json)")
        return
    ll_dir = OUT / "warp_ll"
    shutil.rmtree(ll_dir, ignore_errors=True)
    ll_dir.mkdir(parents=True)
    for name in WARP_BLOCK_SHA:
        shutil.copy(ROOT / "classic" / "shaders" / f"{name}.ll", ll_dir)
    out = OUT / "warp_rebuilt.h"
    r = subprocess.run([sys.executable, str(ROOT / "classic" / "gen_shaders.py"), llc, str(ll_dir), str(out)],
                       capture_output=True, text=True)
    assert r.returncode == 0, f"gen_shaders.py failed:\n{r.stdout}\n{r.stderr}"
    new = shader_blocks(out.read_text(encoding="utf-8"))
    for name in WARP_BLOCK_SHA:
        assert new[name] == cur[name], f"shaders.h: {name} differs from what llc 22.1.8 makes of {name}.ll"
    print("5c warp_blocks rebuild: OK")


def check_static_invariants() -> None:
    # Both submit paths must splice canvas OSD and build native canvas OSD, and guard canvas_submit_error / wait_screen by cv_built
    assert MAIN_C.count("cv_osd_splice_canvas_dcb(") >= 3, "expected def + 2 submit call sites for cv_osd_splice_canvas_dcb"
    assert MAIN_C.count("build_dcb_canvas_osd(") >= 3, "expected def + 2 submit call sites for build_dcb_canvas_osd"
    assert "if (cv_built && rc != 0) canvas_submit_error(rc == (int32_t)0x80290012 ? 0 : rc);" in MAIN_C   # 0 since 23.12: refused by a full flip queue, never sent
    assert "if (cv_built && s_rc != 0) canvas_submit_error(s_rc);" in MAIN_C
    assert "if (cv_built && !gpu_flip && second_flip && (s_rc != 0 || !canvas_wait_screen(slot, vf)))" in MAIN_C   # FREE60: a frame without a generated one waits for nothing
    assert "if (!g_canvas_mode || cv_built)" in MAIN_C
    assert "int dm_try = !is_cusa06782() && !g_canvas_mode;" in MAIN_C
    assert "if (g_canvas_mode && __atomic_exchange_n(&g_vov_req, 0, __ATOMIC_ACQ_REL))" in MAIN_C
    # No shaders modified relative to commit 9dfb76f4 (when present in git), except warp8 / warp8g, which mid1080 changed
    # (2bc964e3): check_warp_baseline proves those two equal 9dfb76f4 when T#out has the size of T#cur. shot_live.h left
    # the list when the shot capture learned the Neo alt_tile footprint; canvas_live.h is checked by its epilogue
    # layout below (gvtrust changed the vector check in canvas_harvest, not the list builder)
    chk = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", "9dfb76f4^{commit}"], capture_output=True)
    if chk.returncode == 0:
        d = subprocess.run(
            ["git", "-C", str(ROOT), "diff", "--name-only", "9dfb76f4", "--",
             "classic/shaders", "classic/source/shaders.h", "classic/gen_shaders.py"],
            capture_output=True, text=True, check=True,
        ).stdout.split()
        # beta21 #35: me1 / me1c gain the fade_hi branch (consts.flags bit 13, test_me1_fade_hi); the bit is clear unless
        # the option sets it, so their output is 9dfb76f4's by default
        # feat120 UPS: ups4.ll is a new shader of its own stage (flag upscale); no classic pass uses it
        assert set(d) <= {"classic/shaders/ups4.ll", "classic/shaders/warp8.ll", "classic/shaders/warp8g.ll", "classic/source/shaders.h",
                          "classic/shaders/me1.ll", "classic/shaders/me1c.ll", "classic/shaders/osd8.ll",
                          "classic/shaders/rin8.ll", "classic/shaders/rout8.ll", "classic/shaders/sqv8.ll",
                          "classic/shaders/vecp8.ll"}, \
            f"unexpected shader diff vs 9dfb76f4: {d}"
        check_warp_baseline()
    else:
        print("SKIPPED: warp8 / warp8g and the other shaders against 9dfb76f4, needs the whole git history (git fetch --unshallow)")
    check_warp_blocks()
    # Verify canvas_live.h epilogue layout still matches CV_OSD_EPI_DW (6 + 7 + 7 + 64 = 84 dwords)
    live_h = (SRC / "canvas_live.h").read_text(encoding="utf-8")
    epi_m = re.search(
        r"p = canvas_stamp\(p, label, 0, seq\);\s+"
        r"\*p\+\+ = PKT3\(0x3C, 6, 0\);.*?"
        r"\*p\+\+ = PKT3\(0x58, 6, 0\);.*?"
        r"for \(uint32_t i = 0; i < 64u; \+\+i\) \*p\+\+ = tail\[i\];",
        live_h,
        re.S,
    )
    assert epi_m is not None, "canvas_live.h epilogue does not match CV_OSD_EPI_DW=84"
    print("5 static_invariants: OK")


def main() -> int:
    try:
        out = run_c("test_cvosd", build_runtime_harness())
        print(out.strip())
        for tag in ("1 pad_gate: OK", "2 canvas_splice: OK", "3 native_canvas_osd: OK", "4 menu_status_and_toggle: OK"):
            assert tag in out, f"missing {tag}"
        check_static_invariants()
        print("test_cvosd: PASS")
        return 0
    finally:
        if OUT.exists():
            shutil.rmtree(OUT, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
