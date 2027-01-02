#!/usr/bin/env python3
"""MENU: L3 + R3 shows the menu in every start in which a frame can be drawn on, whatever the settings and whatever frame 120
decided (main.c osd_alone, gpu_init_step, menu_memory, menu_start, osd_picture).

Seen on a console on 2026-12-23: "Frame generation: Off" saved at 60 Hz, and from then on the menu "opened" in the log and never
on the screen, so the row could not be switched on again. A public build did not even read the pad in such a start.

The table below runs the real code: read_mode_raw, frame 120 (vout_fg_ctx_init with the ladder's way out), the threads it starts,
gpu_init, the pad, the overlay and both list builders; from flip_inner_ex its own lines (what lets a frame in, the two branches
that draw), put into a small flip hook. The display, the clock, the memory and the pad are simulated. Built twice: as the public
build (VCFG_DEV_REMOTE 0) and as the dev build.
"""
import re
import subprocess
import sys

import test_cvosd as C

C.OUT = C.OUT.parent / "menu_always"      # test_cvosd.py empties its own
M = C.MAIN_C
fn = C.extract_func


def between(a: str, b: str, src: str = M) -> str:
    i = src.index(a)
    return src[i:src.index(b, i)]


def block(src: str, head: str) -> str:
    """The statement that begins with head, up to the brace that closes it."""
    i = src.index(head)
    j = src.index("{", i + len(head) - 1)
    depth = 0
    for k in range(j, len(src)):
        depth += (src[k] == "{") - (src[k] == "}")
        if not depth:
            return src[i:k + 1]
    raise RuntimeError(head)


def macro(name: str) -> str:
    m = re.search(rf"^#define {name}\(.*?(?<!\\)\n", M, re.M | re.S)
    return m[0]


def flip_hook() -> str:
    """The lines of flip_inner_ex that decide about the overlay, in their order, around stand-ins for the rest."""
    f = fn(M, "static int32_t flip_inner_ex(")
    only = re.search(r"^ *menu_rest\(\);\n *const int osd_only = .*$", f, re.M)[0]
    gate = re.search(r"^ *if \(\(g_inject_on \|\| osd_only\) && .*\{$", f, re.M)[0]
    step = re.search(r"^ *if \(!hib_skip && dcb_valid\) gpu_init_step\(handle\);$", f, re.M)[0]
    dcb8 = re.search(r"^ *int dcb8 = .*$\n *uint32_t \*mine = .*$", f, re.M)[0]
    canvas = block(f, "if (!cv_built && cv_osd_pipeline_ok()) {")
    native = block(f, "else if (!g_canvas_mode && (g_inject_on == 8 || osd_only)")
    want = re.search(r"^ *if \(osd_only \|\| g_mid_last\) want_fg = 0;", f, re.M)[0]
    return f"""
static int g_mid_last;                      /* a refused flip behind a generated frame: never here */
static uint32_t g_count = 1u;              /* command buffers of the flip */
static uint32_t g_out[8192], g_out_n;       /* the list with our overlay, 0 dwords: the game's own list went out */
static void flip(uint32_t index)
{{
    static uint32_t game[64];
    uint32_t handle = 1u, count = g_count, dcbSz[1] = {{ sizeof(game) }}, tail64[64] = {{ 0 }};
    void *dcb[1] = {{ game }};
    int hib_skip = 0, dcb_valid = 1;
    const int big = -1;                      /* no slot for a flip of 24 or more command buffers: one here */
    g_out_n = 0u;
    g_flips++;
    g_now_us += 33366u;
    if (g_flips == INJECT_AFTER_FLIPS) vout_fg_ctx_init(handle, 0);
{only}
{gate}
{step}
        if (g_gpu_state == 1 && !g_blind) {{
            uint32_t slot = g_flips & 3u, n = 0u;
{dcb8}
            int cv_built = 0, can_fg8 = g_mbuf_state == 1 && g_work != NULL, want_fg = 1;
{want}
            if (g_canvas_mode) {{
                if (g_co_tag[g_co_last] && cv_osd_want())   /* the GPU is through with the last overlay list when the next one is built */
                    *(volatile uint32_t *)(g_gpu + SLOT0 + g_co_last * SLOT_SZ + CV_OSD_LBL_OFF) = g_co_tag[g_co_last];
                if (can_fg8 && want_fg) g_generated++;
                {canvas}
            }} else if (can_fg8 && want_fg) {{ g_generated++;
            }} {native}
            if (!want_fg && can_fg8) g_generated++;     /* never: the two exclude each other */
            if (n) {{ memcpy(g_out, mine, n * 4u); g_out_n = n; }}
        }}
    }}
    if (g_threads[T_IO] && g_canvas_mode && __atomic_exchange_n(&g_vov_req, 0, __ATOMIC_ACQ_REL)) {{   /* io_thread */
        if (cv_osd_pipeline_ok()) (void)vov_ready();
    }}
}}
"""


FRAME120 = "\n".join(fn(M, s) for s in (
    "static int read_mode_raw(void)", "static int uncap_flip(void)", "static int32_t lock_flip_rate(void)\n{", "static int32_t native_flip_rate(void)\n{", "static int32_t hfr_desired_flip_rate(void)\n{", "static void io_start(void)", "static void mon_start(void)", "static void menu_start(void)",
    "static void ladder_enter_scan_only(void)", "static void ladder_safe_refuse_scan_only(void)",
    "static void vout_fg_ctx_init(uint32_t handle, int from_vout)"))
PAD_START = fn(M, "static void pad_poll_start(void)\n{")
UPS = fn(M, "static OsdPic osd_picture(")

STUBS_A = r"""
#define INJECT_AFTER_FLIPS 120
#define LOG_DIR "/data/bb_probe"
#define STAGE(...) ((void)0)
#define HK(name)
#define gate_done() 0
#define klog(...) ((void)0)
#define GVL_ON 1u
#define WORK_SZ_8 0x190000u
#define WORK_SZ 0x220000u
#define GPU_SZ_BASE 0x20000u
#define MON_OFF 0xE00u
#define GV_MAXE 24u
#define VCFG_BENCH 0
#define g_nbuf g_nbuf_vo      /* vov.c has one of its own */
#define LADDER_CALL(x) x
#define LADDER_IO_START() io_start()
static uint32_t g_gpu_sz = GPU_SZ_BASE, g_xcam_off, g_hud_file_packed, g_sh8_end;
static size_t g_back;                     /* bytes given back */
static void free_dm_block(void **va, long *phys, size_t *sz, const char *tag) { (void)tag; g_back += *va ? *sz : 0u; *va = NULL; *phys = 0; *sz = 0; }
static void gpu_init_gv(uint8_t *addr);
static void gpu_init_work(void);
static void *g_pre_gpu, *g_pre_work, *g_pre_mem;
static long g_pre_gpu_phys = -1, g_pre_work_phys, g_pre_mem_phys;
static size_t g_pre_work_sz, g_pre_size;
static uint8_t *g_work;
static int g_work_garlic, g_gpu_menu, g_generated, g_work_taken;
static volatile uint32_t *g_mon, *g_done;
static volatile int g_prof_fg_none;
static int g_cc_iolazy, g_lg_async, g_mon_on, g_late60_flag, g_late60_in_own, g_ab_x_flag;
static int32_t g_bench_pack_off;
static void *alloc_work_early(size_t sz, int type) { static uint8_t m[WORK_SZ]; (void)type; g_work_taken += (int)sz; g_pre_work_phys = 0x10000; return m; }
static int cusa10249_audio_fix(void) { return 0; }
static void pyr_cache_invalidate(void) {}
static int gv_armed(void) { return 1; }
static int g_gv_shaders;
static void gv_set_shaders(uint8_t *g, uint32_t a, uint32_t b, uint32_t c, uint32_t d) { (void)g; (void)a; (void)b; (void)c; (void)d; g_gv_shaders++; }
static void gv_pairs_set_pcopy(uint32_t a, uint32_t b, uint32_t c) { (void)a; (void)b; (void)c; }
static int gv_cam_mv_on(void) { return 0; }
static uint32_t gv_rsrc_gv8[2], gv_rsrc_gvc8[2], gv_rsrc_warp8g[2];
static int sceKernelOpen(const char *p, int f, int m) { (void)p; (void)f; (void)m; return -1; }
static long sceKernelRead(int fd, void *b, size_t n) { (void)fd; (void)b; (void)n; return -1; }
static int sceKernelClose(int fd) { (void)fd; return 0; }
static int mbufs_ready(uint32_t handle) { (void)handle; return g_mbuf_state == 1; }
"""

STUBS_B = r"""
/* ---- threads: which of the three a start has ---- */
enum { T_IO, T_PAD, T_MON };
static int g_threads[3];
typedef void *OrbisPthread;
static void *io_thread(void *a) { return a; }
static void *pad_poll_thread(void *a) { return a; }
static void *mon_thread(void *a) { return a; }
static int scePthreadCreate(OrbisPthread *t, void *at, void *(*f)(void *), void *arg, const char *name)
{
    (void)t; (void)at; (void)arg; (void)name;
    g_threads[f == io_thread ? T_IO : f == pad_poll_thread ? T_PAD : T_MON]++;
    return 0;
}
static void cc_read_cuts(void) {}
static void bw_stop(void) {}

/* ---- the files and frame 120's surroundings ---- */
static fg_config_t g_file;
static int g_adapt_early_crashes, g_known_game = 1, g_dbg_hooks, g_safe, g_safe_done, g_safe_never, g_safe_early, g_safe_active;
static int g_ss_miss_new, g_ngame = 2, g_game_idx_hi = 2, g_auto_np_waiting, g_auto_canvas = 1, g_ov_only, g_cls60_native, g_fg_inert_rate, g_nbuf = 2, g_vout_fg_inited;
static int g_opt_phase, g_opt_early, g_opt_marker, g_tile_override, g_tile_sweep, g_is_neo, g_scan_only;
static volatile int g_late60_active, g_mem_hibernating;
static int32_t g_game_flip_rate = 1;
static int g_lock_rate, g_lock_rate_set;
static int player_lock(void) { return 60; }
static int g_blind;                       /* the game's lists end without a flip packet the plugin knows */
static uint32_t g_pitch = 1920u;
static struct { uint32_t format, tilingMode; } g_attr = { 0x80002200u, 0u };
static uint64_t g_buf[16];
static uint16_t g_buf_pitch[16];
static const char *g_refuse;               /* what frame 120's checks say about frame generation, NULL: it runs */
static void init_title_id(void) {}
static int parse_ini_file(const char *p, fg_config_t *c, void *h) { (void)h; if (!strstr(p, "config-")) return 0; *c = g_file; return 1; }
static void load_adapt_ini(fg_config_t *c, void *h) { (void)h; if (g_adapt_early_crashes >= 2) c->framegen = c->mode = 0; }
static int g_pro_try_strike_armed;
static void pro_try_strike_clear(void) { }
static void cfg_reload_from_disk(int force) { fg_config_t c = g_file; (void)force; load_adapt_ini(&c, NULL); cfg_apply_live(&c, "init"); }
static void flush_map_run(void) {}
static void crash_load_modules(void) {}
static void crash_handlers_install(void) {}
static int crash_rotate_stale(void) { return 1; }
#define gfl_setup_enter() 1   /* gf_ladder.h: test_gf_ladder.py */
#define gfl_setup_leave() ((void)0)
static int safe_marker(int op) { (void)op; return 0; }
static void safe_arrived(void) {}
static void ss_miss_drop(void) {}
static void classic_memo_res_check(void) {}
static int late60_alloc_quiet_now(void) { return 1; }
static int fg_res_supported(uint32_t w, uint32_t h) { return w == 1920u && h == 1080u; }
static int native60_blocks_fg(void) { return g_detected_60fps && g_out_hz < 100; }
static int sceKernelIsNeoMode(void) { return 0; }
static void tile_load(void) {}
static uint32_t tile_idx_now(void) { return 10u; }
static void gv_set_display(const uint64_t *b, int n, uint32_t w, uint32_t h) { (void)b; (void)n; (void)w; (void)h; }
static void gv_start(int on) { (void)on; }
static int gv_scan_only_on(void) { return g_scan_only; }
static void gv_scan_only_start(void) { g_scan_only = 1; }
static void save_adapt_ini(void) {}
static void prodiag_log_frame120(uint32_t h) { (void)h; }
static void release_early_dump(void) {}
static void release_early_mem(void) {}
static void release_early_work(void) {}
static void release_early_gpu(void) {}
static void release_pbuf(void) {}
static void canvas_lite_drop(void) {}
static void canvas_close(void) {}
static void safe_refuse(const char *why) { snprintf(g_inert_reason, sizeof(g_inert_reason), "INERT: SAFE %s", why); }
/* the outcomes of the real one; its ways to them are test_auto_canvas.py's and test_late60.py's */
static void spare_busy(int on) { (void)on; }
static void safe_try_activate(uint32_t handle)
{
    (void)handle;
    g_safe_done = 1;
    if (g_fg_off && !g_cfg.overlay && !g_detected_60fps) return;
    if (!g_fmt_supported) { safe_refuse("FMT"); return; }
    if (g_ov_only) { g_safe_active = 1; return; }
    if (g_refuse) { safe_refuse(g_refuse); return; }
    g_safe_active = 1; g_mbuf_state = 1; g_pre_work = g_dm_arena;
}
static void ladder_finish_frame120(uint32_t h) { (void)h; }

/* ---- upscale.h: what osd_picture asks ---- */
#define UPS_SMALL_W 1280u
#define UPS_SMALL_H 720u
static struct { int shared; int32_t handle; uint32_t fn, small; void *fsrc[4], *flow[4], **show; struct { uint32_t width, height, pitchInPixel; } fgame; } g_ups;
"""

MAIN = r"""
/* the picture our list draws on, from the table its user data points to */
typedef struct { uint64_t va; uint32_t w, h, xy; } Drawn;
static Drawn drawn(void)
{
    Drawn d = { 0 };
    for (uint32_t i = 0; i + 4u <= g_out_n; i++)
        if (g_out[i] == PKT3(0x76, 3, 1) && g_out[i + 1] == 0x240u) {
            const uint32_t *t = (const uint32_t *)(uintptr_t)(g_out[i + 2] | (uint64_t)g_out[i + 3] << 32);
            d.va = (uint64_t)t[8] << 8 | (uint64_t)(t[9] & 0xFFu) << 40;
            d.w = (t[10] & 0x3FFFu) + 1u; d.h = (t[10] >> 14 & 0x3FFFu) + 1u; d.xy = t[138];
        }
    return d;
}
static int find_pass(uint32_t code)
{
    const uint64_t pg = (uint64_t)(uintptr_t)(g_gpu + code);
    int n = 0;
    for (uint32_t i = 0; i + 4u <= g_out_n; i++)
        n += g_out[i] == PKT3(0x76, 3, 1) && g_out[i + 1] == 0x20Cu && g_out[i + 2] == (uint32_t)(pg >> 8) && g_out[i + 3] == (uint32_t)(pg >> 40);
    return n;
}
static uint32_t pad(uint32_t buttons)
{
    PadDataRaw p;
    memset(&p, 0, sizeof(p));
    p.buttons = buttons; p.lx = p.ly = p.rx = p.ry = 0x80;
    p.timestamp = g_now_us;
    if (g_threads[T_PAD]) { g_pad_menu_t = g_now_us; pad_menu_real(&p); }   /* the menu's thread; until 2026-12-24 a dev build had the menu on the game's reads */
    pad_keep(&p, 1, g_now_us);                                             /* the game's read */
    return p.buttons;
}
static void frames(int n, uint32_t buttons) { while (n--) { flip((uint32_t)n & 1u); pad(buttons); } }

typedef struct {
    const char *name;
    int fg, hz, overlay, only, canvas, safe, never, ec, det60;
    const char *refuse;
    int fmt; uint32_t w, h;
    int shared, small;
    size_t flex, dm;
    int menu, restart;      /* expected: the menu is on the picture; "Frame generation: On" asks for a restart, 2 = for one more try */
    const char *none;       /* why there is no menu */
} Start;
#define HD 1, 1920u, 1080u, 0, 0, 0x4000000u, 0x4000000u
static const Start k_start[] = {
    /* name                             fg  hz ov on cv sf nv ec 60 refused            the picture and the memory              menu restart */
    { "FG on, canvas",                   1, 60, 0, 0, 1, 1, 0, 0, 0, NULL,             HD,                                         1, 0 },
    { "FG off",                          0, 60, 0, 0, 0, 0, 0, 0, 0, NULL,             HD,                                         1, 1 },
    { "FG off, deferred start",          0, 60, 0, 0, 0, 1, 0, 0, 0, NULL,             HD,                                         1, 1 },
    { "FG off, counter",                 0, 60, 1, 0, 0, 0, 0, 0, 0, NULL,             HD,                                         1, 1 },
    { "FG off, counter only",            0, 60, 1, 1, 0, 1, 0, 0, 0, NULL,             HD,                                         1, 1 },
    { "FG off, 120 Hz",                  0,120, 0, 0, 0, 1, 0, 0, 0, NULL,             HD,                                         1, 1 },
    { "FG off, 120 Hz, counter",         0,120, 1, 0, 0, 1, 0, 0, 0, NULL,             HD,                                         1, 1 },
    { "FG off, a native 60 game",        0, 60, 0, 0, 0, 0, 0, 0, 1, NULL,             HD,                                         1, 1 },
    { "FG off by two crashes",           1, 60, 0, 0, 0, 0, 0, 2, 0, NULL,             HD,                                         1, 1 },
    { "two starts that did not arrive",  1, 60, 0, 0, 0, 1, 1, 0, 0, NULL,             HD,                                         1, 2 },
    { "canvas, no memory",               1, 60, 0, 0, 1, 1, 0, 0, 0, "CANVAS LOWMEM",  HD,                                         1, 0 },
    { "canvas, no memory, 120 Hz",       1,120, 0, 0, 1, 1, 0, 0, 0, "CANVAS LOWMEM",  HD,                                         1, 0 },
    { "canvas, a native 60 game",        1, 60, 0, 0, 1, 1, 0, 0, 1, "60FPS NATIVE",   HD,                                         1, 0 },
    { "classic, no memory",              1, 60, 0, 0, 0, 1, 0, 0, 0, "NO DISPLAY MEM", HD,                                         1, 0 },
    { "classic, early set-up failed",    1, 60, 0, 0, 0, 0, 0, 0, 0, "NO DISPLAY MEM", HD,                                         1, 0 },
    { "a size frame generation lacks",   1, 60, 0, 0, 0, 1, 0, 0, 0, "RES 1600x900",   1, 1600u, 900u, 0, 0, 0x4000000u, 0x4000000u, 1, 0 },
    { "FG off, the display enlarges",    0, 60, 0, 0, 0, 1, 0, 0, 0, NULL,             1, 1920u, 1080u, 1, 0, 0x4000000u, 0x4000000u, 1, 1 },
    { "refused, the display enlarges",   1, 60, 0, 0, 1, 1, 0, 0, 0, "CANVAS LOWMEM",  1, 1920u, 1080u, 1, 1, 0x4000000u, 0x4000000u, 1, 0 },
    { "FG off, FlexibleMemory full",     0, 60, 0, 0, 0, 0, 0, 0, 0, NULL,             1, 1920u, 1080u, 0, 0, 0x100000u, 0x4000000u,  1, 1 },
    { "FG off, no memory at all",        0, 60, 0, 0, 0, 0, 0, 0, 0, NULL,             1, 1920u, 1080u, 0, 0, 0x100000u, 0x80000u,    0, 1, "no free memory" },
    { "canvas refused, nothing left",    1, 60, 0, 0, 1, 1, 0, 0, 0, "CANVAS LOWMEM",  1, 1920u, 1080u, 0, 0, 0x100000u, 0x80000u,    0, 0, "no free memory" },
    { "an unknown picture format",       1, 60, 0, 0, 1, 1, 0, 0, 0, "CANVAS FORMAT",  0, 1920u, 1080u, 0, 0, 0x4000000u, 0x4000000u, 0, 0, "picture format" },
    { "a postage stamp",                 1, 60, 0, 0, 1, 1, 0, 0, 0, "CANVAS RES",     1, 320u, 180u, 0, 0, 0x4000000u, 0x4000000u,   0, 0, "picture size" },
    { "FG off, no flip packet found",    0, 60, 0, 0, 0, 0, 0, 0, 0, NULL,             HD,                                         0, 1, "its frames cannot be drawn on" },
};
#define CK(c) do { if (!(c)) { printf("FAIL %s, line %d: %s\n", s->name, __LINE__, #c); bad = 1; } } while (0)

static int run(const Start *s)
{
    int bad = 0;
    uint8_t *shown[2] = { (uint8_t *)(uintptr_t)0x300000000ull, (uint8_t *)(uintptr_t)0x301000000ull };
    cfg_defaults(&g_file); cfg_defaults(&g_cfg);
    g_file.sharpness = 40; g_file.upscale = 1;              /* an old file: no picture option of old may run beside the overlay */
    g_file.framegen = s->fg; g_file.target_hz = s->hz; g_file.overlay = s->overlay; g_file.overlay_only = s->only; g_file.fps_lock = 60;
    g_blind = s->none && *s->none == 'i';
    g_adapt_early_crashes = s->ec; g_detected_60fps = s->det60; g_refuse = s->refuse; g_out_hz = 60;
    /* load_early_adapt_cfg and plugin_load */
    const int on = s->fg && s->ec < 2;
    g_fg_off = g_boot_fg_off = !on;
    g_ov_only = !on && ((s->only && s->overlay > 0) || s->hz > 60);
    g_canvas_mode = s->canvas; g_safe = s->safe; g_safe_never = s->never;
    g_inject_on = 0; g_mbuf_state = 0; g_gpu_state = 0; g_fg_decided = 0; g_work = NULL; g_gpu = NULL; g_sh8_ok = 0;
    g_fmt_supported = s->fmt; g_bw = s->w; g_bh = s->h; g_pitch = (s->w + 127u) & ~127u;
    g_flex_av = s->flex; g_dm_av = s->dm; g_vov_state = 0;
    g_buf[0] = 0x100000000ull; g_buf[1] = 0x101000000ull;
    if (s->shared) {
        g_ups.shared = 1; g_ups.handle = 1; g_ups.fn = 2u; g_ups.show = g_ups.fsrc;
        for (int i = 0; i < 2; i++) g_ups.fsrc[i] = shown[i];
        g_ups.fgame.width = s->small ? 960u : 1600u; g_ups.fgame.height = s->small ? 540u : 900u; g_ups.fgame.pitchInPixel = s->small ? 960u : 1664u;
        if (s->small) { g_ups.small = 1280u; g_ups.show = g_ups.flow; g_ups.flow[0] = shown[0]; g_ups.flow[1] = shown[1]; }
    }

    /* 1. until frame 120 and for 200 frames after it: nothing is taken and no list is touched while nothing is to be drawn */
    frames(100, PAD_L3 | PAD_R3);
    CK(!g_menu_open);                                       /* before frame 120 there is nothing to show it with */
    frames(20, 0);
    frames(200, 0);
    const int fg = g_mbuf_state == 1;
    CK(fg == (on && !s->refuse && !s->never));
    if (!fg && !s->overlay) CK(g_flex_calls == 0 && g_dm_calls == 0 && g_gpu_state == 0 && g_work_taken == 0);
    if (!fg && !s->overlay) for (int i = 0; i < 4; i++) { flip(i & 1); CK(g_out_n == 0u); }
    CK(g_threads[T_IO] == 1 && g_threads[T_PAD] == 1);      /* settings, output rate, restart; the pad */
    CK(g_threads[T_MON] == fg);
    /* 2. a short press of the two buttons is the game's: still nothing taken */
    frames(9, PAD_L3 | PAD_R3); frames(4, 0);
    if (!fg && !s->overlay) CK(g_flex_calls == 0 && g_dm_calls == 0);
    /* 3. held for 3 s: the menu is on the picture the screen shows */
    frames(170, PAD_L3 | PAD_R3);
    CK(g_menu_open == s->menu);
    CK((strstr(g_log_buf, "menu opened") != NULL) == s->menu);
    if (!s->menu) {                                         /* said by the system, once, with the reason */
        frames(5, 0); frames(170, PAD_L3 | PAD_R3);
        CK(!g_menu_open && !strstr(g_log_buf, "menu opened"));
        char *l = strstr(g_log_buf, "menu: cannot be drawn (");
        CK(l && !strncmp(l + 23, s->none, strlen(s->none)) && !strstr(l + 1, "menu: cannot"));
        CK(!strcmp(g_notice, s->none));
    }
    CK(g_notices == !s->menu);
    CK((pad(PAD_L3 | PAD_R3) == 0) == s->menu);             /* the game gets its pad while there is no menu */
    if (s->menu) {
        flip(1);
        Drawn d = drawn();
        if (!fg) {
            CK(g_out_n > 64u);
            CK(find_pass(g_sh8_off[15]) == 1 && find_pass(g_sh8_off[14]) == 0);     /* osd8 and nothing else */
            CK(d.va == (s->shared ? (uint64_t)(uintptr_t)shown[1] : g_buf[1]));
            CK(d.w == (!s->shared ? s->w : s->small ? 1280u : 1600u));
            CK((d.xy >> 12 & 15u) == (s->shared && s->small ? 2u : 0u) && d.xy >> 28 == (s->shared && !s->small ? 12u : 0u));     /* 2/3; 5/6 */
            CK(g_work == NULL && g_work_taken == 0 && g_gv_shaders == 0);
            CK(g_taken == GPU_SZ_BASE + (size_t)((2u * VOV_BUF_SZ + 0xFFFFu) & ~0xFFFFu));
            CK((g_dm_calls == 0) == (s->flex >= g_taken + MF_FLEX_MARGIN));
        }
    }
    /* 4. what the row says when it is switched on */
    OptState o;
    memset(&o, 0, sizeof(o));
    o.framegen = 1; o.fps_lock = 60;
    for (int k = 0; k < 4; k++) {                           /* the overlay draws 38 characters */
        char d[64];
        o.fg_next = k < 3 ? k : 0; o.fg_retry = k == 3; o.detected_60fps = k == 1; o.target_hz = 60;
        CK(k == 0 || (opt_row_detail(d, sizeof(d), OPT_ROW_FG, opt_fg(&o)) && strlen(d) <= 38u));
    }
    memset(&o, 0, sizeof(o));
    o.framegen = 1; o.started = 1; o.fg_next = fg_next_start(); o.fg_retry = g_safe_never && !g_boot_fg_off;   /* opt_state_now */
    opt_norm_reason(o.fg_why, sizeof(o.fg_why), g_inert_reason);
    if (s->restart == 1 && s->det60) {                      /* the next start would not generate at 60 Hz either: that comes first */
        o.detected_60fps = 1; o.target_hz = 60; o.fps_lock = 60;
        CK(!strcmp(opt_fg(&o).why, "60 fps game, set 120 Hz first") && !opt_wants_restart(opt_fg(&o)));
        o.target_hz = 120;
    }
    CK(opt_wants_restart(opt_fg(&o)) == (s->restart != 0));
    CK(opt_wants_restart(opt_row_stat(&o, OPT_ROW_MULT)) == (s->restart == 1));
    if (s->restart) CK(!strcmp(opt_fg(&o).why, s->restart == 1 ? "restart the game to use it" : "failed twice, restart to try again"));
    CK(g_prof_fg_none == (s->restart == 1) && g_cc_iolazy == (s->restart == 1));
    {   /* "Game vectors": the canvas setting also in a start without FG, the next one begins with the canvas (console: Off with cv_gv = 1) */
        fg_config_t x = g_cfg;
        menu_adjust_row(&x, OPT_ROW_GV, 1);
        const int canvas = g_canvas_mode || fg_next_start();
        CK((x.cv_gv != g_cfg.cv_gv) == canvas && (x.game_vectors != g_cfg.game_vectors) == !canvas);
    }
    if (s->restart == 1) {                                  /* switched on and saved, 120 Hz too: until that restart the game keeps its own pace */
        const int was = read_mode_raw();
        CK(was == (g_ov_only ? 8 : 0));
        g_file.framegen = 1; g_file.target_hz = 120;
        cfg_reload_from_disk(0); g_out_hz = 120; frames(4, 0);
        CK((g_cfg.framegen && !g_fg_off) || s->ec);
        CK(read_mode_raw() == was && hfr_desired_flip_rate() == g_game_flip_rate && g_mbuf_state == 0);
        g_out_hz = 60;
    }
    /* 5. closed again: the game's own lists */
    if (s->menu && !fg && !s->overlay) {
        const size_t bitmaps = g_menu_sz, taken = g_taken;
        uint8_t *block = g_gpu;
        g_cfg.framegen = 1; g_fg_off = 0;
        frames(4, 0); frames(2, PAD_CIRCLE);
        CK(!g_menu_open && !strcmp(g_osd_toast, s->restart == 1 ? "FG: WITH THE NEXT START" : "FG: NOT RUNNING"));   /* not a rate it does not run at */
        frames(80, 0);
        CK(g_out_n == 0u);
        /* nothing shown any more: the bitmaps are the game's again, but not while the GPU may read them, and not at once */
        frames(300, 0);
        CK(bitmaps && g_menu_va && g_back == 0u);           /* 10 s, and the last list is not through */
        *g_osd_done = g_osd_done_seq;
        flip(0);
        CK(!g_menu_va && g_back == bitmaps && g_vov_state == 0 && g_gpu == block && g_gpu_state == 1);
        frames(9, PAD_L3 | PAD_R3); frames(9, 0);           /* a short press takes nothing, also with the block there */
        CK(!g_menu_va && g_taken == taken && g_back == bitmaps);
        frames(130, PAD_L3 | PAD_R3);                       /* and the menu comes back */
        flip(1);
        CK(g_menu_open && g_out_n > 64u && g_taken == taken + bitmaps && g_menu_sz == bitmaps && g_gpu == block);
        *g_osd_done = g_osd_done_seq;
        flip(0); flip(1);
        CK(g_menu_va && g_back == bitmaps);                 /* it is shown */
        frames(4, 0); frames(2, PAD_CIRCLE);
        *g_osd_done = g_osd_done_seq;
        for (int i = 0; i < 90; i++) { flip(i & 1); if (g_out_n) *g_osd_done = g_osd_done_seq; }
        CK(g_menu_va);                                      /* the toast was there 2.5 s (1.5 until 2026-12-24: too short to read): 5 s are not over */
        frames(200, 0);
        CK(!g_menu_va && g_back == 2u * bitmaps);
        frames(130, PAD_L3 | PAD_R3);
        CK(g_menu_open);
        /* the game releases a wide range: what is ours in it is not its own. FlexibleMemory has no address there */
        const int dm = g_menu_phys > 0;
        const long at = 0x10000, end = at + (long)g_menu_sz;
        CK(g_menu_va && dm == (g_flex_av < 0x200000u));
        CK(menu_not_ours(0, 0x1000000u) == (dm ? (size_t)at : 0x1000000u) && menu_not_ours(at + 0x4000, 0x4000u) == (dm ? 0u : 0x4000u));
        CK(menu_not_ours(0, (size_t)at) == (size_t)at && menu_not_ours(end, 0x4000u) == 0x4000u);
        if (!s->det60) {                                    /* a list with it that was never sent: not waited for for ever */
            frames(4, 0); frames(2, PAD_CIRCLE); frames(60, 0);
            *g_osd_done = g_osd_done_seq ^ 1u;
            frames(600, 0);
            CK(g_menu_va);
            frames(400, 0);
            CK(!g_menu_va && menu_not_ours(0, 0x1000000u) == 0x1000000u);
        }
    }
    /* 6. frame generation starts after the menu (the late start of a native 60 game): the same block, now with its work memory */
    if (s->det60 && on && s->menu) {
        uint8_t *was = g_gpu;
        g_gpu[g_sh8_off[15]] ^= 0xFFu; g_gpu[0x5000] ^= 0xFFu;   /* a shader the GPU may be running is not written again */
        const uint8_t osd0 = g_gpu[g_sh8_off[15]], luma0 = g_gpu[0x5000];
        g_inject_on = 8; g_mbuf_state = 1; g_pre_work = g_dm_arena; g_refuse = NULL;
        flip(0);
        CK(g_gpu == was && g_gpu_state == 1 && g_work == g_dm_arena && !g_gpu_menu && g_gv_shaders == 1);
        CK(g_gpu[g_sh8_off[15]] == osd0 && g_gpu[0x5000] == luma0);
        CK(g_sh8_off[10] >= g_sh8_end && !memcmp(g_gpu + g_sh8_off[10], gv8_code, sizeof(gv8_code)));
        int g = g_generated;
        flip(1);
        CK(g_generated == g + 1);
        /* and ends again (the game takes the display memory back) right after a menu: the generated frames' lists had the bitmaps, so the
           5 s count from there, not from the last list without generation */
        frames(200, 0); frames(2, PAD_CIRCLE);
        CK(!g_menu_open && g_menu_va);
        g_osd_toast_until = 0; g_mbuf_state = -1;
        if (g_osd_done) *g_osd_done = g_osd_done_seq;
        flip(0);
        CK(osd_alone() && g_menu_va);
        frames(140, 0); CK(g_menu_va);
        frames(20, 0); CK(!g_menu_va);
    }
    if (!bad) printf("ok   %-32s menu %s, FG on: %s, taken for it 0x%zx (%s)\n", s->name, s->menu ? "shown" : "not possible",
                     s->restart ? "restart" : fg ? "runs" : opt_fg(&o).why, g_taken, g_dm_calls ? "DirectMemory" : g_flex_calls ? "FlexibleMemory" : "nothing");
    return bad;
}
int main(int argc, char **argv)
{
    (void)argc; (void)argv;
    return run(&k_start[CASE]);
}
"""


def program(case: int, dev: int) -> str:
    h = C.build_runtime_harness()
    h = h[:h.index("static uint32_t build_fake_canvas_dcb(")]
    # what the harness of test_cvosd.py has fixed, and a start changes
    h = h.replace("static uint8_t *g_gpu = g_gpu_mem;", "static uint8_t *g_gpu;")
    h = h.replace("    memset(g_flex_arena, 0, sz);\n    return g_flex_arena;",
                  "    g_taken += sz;\n    return g_flex_calls == 1 ? g_gpu_mem : g_flex_arena;")
    h = h.replace("    memset(g_dm_arena, 0, sz);\n    return g_dm_arena;", "    g_taken += sz;\n    return g_dm_calls == 1 ? g_gpu_mem : g_dm_arena;")
    h = h.replace("static int g_flex_fail = 0,", "static size_t g_taken;\nstatic int g_flex_fail = 0,")
    assert h.count("g_taken") == 3 and "static uint8_t *g_gpu;" in h
    h = h.replace("static uint8_t g_gpu_mem[GPU_SZ] __attribute__((aligned(4096)));\n", "")
    h = h.replace("static uint8_t g_flex_arena[", "static uint8_t g_gpu_mem[GPU_SZ] __attribute__((aligned(4096)));\nstatic uint8_t g_flex_arena[")
    h = re.sub(r"^#define SET_PASS.*?(?<!\\)\n", lambda m: m[0] + macro("TS_EOP"), h, flags=re.M | re.S, count=1)
    h = re.sub(r"^#define (OSD8|RCAS8)_RSRC\d .*\n", "", h, flags=re.M)
    h = h.replace('#include "vov.c"', '#define _CRT_SECURE_NO_WARNINGS\n#include "vov.c"\n#include "shaders.h"')
    draw = "\n".join(fn(M, s) for s in ("static void gpu_init(void)", "static void gpu_init_gv(uint8_t *addr)\n{", "static void gpu_init_work(void)\n{",
                                          "static void menu_rest(void)", "static size_t menu_not_ours(long start, size_t len)", "static void calc_rcas_params(", "static uint32_t pic_flush_bytes(uint32_t pitch, uint32_t h, uint32_t tidx)",
                                          "static uint32_t build_dcb_post8("))
    draw = between("static const uint32_t cs_code[] = {", "\n\n") + "\nstatic void pb_eff(int l, int s, int e, int *so, int *eo) { (void)l; *so = s; *eo = e; }\nstatic int g_pb_level;\n" \
           "static uint32_t g_pro_wd_last_seq, g_pro_wd_last_slot, g_pro_wd_pend_seq, g_pro_wd_pend_slot;\n" + draw
    step = ("static int g_adapt_oom_fg_off;\n#include \"fg_state.h\"\n" + between("static volatile uint32_t g_fgs_why = 0", "// 1 the first time") + fn(M, "static int fgs_pass_first(uint32_t why, int vout)") +
            fn(M, "static void fgs_pass(uint32_t why, int vout, const char *what)") + fn(M, "static inline __attribute__((unused)) int adapt_fg_forced_off(void)") +
            between("static int g_post_ok = 0;", "static int cv_osd_pipeline_ok(void)") + fn(M, "static int flip_idx_ok(uint32_t i)") + fn(M, "static void gpu_init_step(uint32_t handle)"))
    return (f"#define VCFG_DEV_REMOTE {dev}\n#define CASE {case}\n" + h + STUBS_A + STUBS_B + draw + "\n" + step + "\n"
            + "static void pad_poll_start(void);\n" + FRAME120 + "\n" + PAD_START + "\n" + UPS + "\n" + flip_hook() + MAIN)


def main() -> int:
    n = MAIN[:MAIN.index("#define CK(")].count('    { "')
    bad = 0
    for dev in (0, 1):
        print("dev build" if dev else "public build")
        for case in range(n):
            try:
                print(C.run_c(f"menu_always_{dev}", program(case, dev)).rstrip())
            except AssertionError as e:
                bad += 1
                print(e)
    assert not bad, f"{bad} starts"
    # what the settings need from that thread is called in a public build, in every state
    clang = C.find_toolchain()[1]
    r = subprocess.run([clang, "-E", "-P", "-x", "c", "-w", "-DVCFG_DEV_REMOTE=0", "-"], input=fn(M, "static void *io_thread(void *arg)\n{"),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    io = r.stdout
    assert "REM_IO_TICK" in io and "wm_tick" not in io
    for call in ("hz_flush_confirm_save_io();", "hz_io_tick(", "menu_save_io(", "menu_restart_io(", "rs_io_tick(", "ua_io_tick(", "ups_io("):
        at = io.index(call)
        head = io[io.index("for (;;) {"):at]
        assert head.count("{") - head.count("}") == 1, call      # in the loop itself, under no condition
    # the menu itself asks opt_status.h with the same facts, and menu_restart.h goes by the word in the text
    now = fn(M, "static void opt_state_now(const fg_config_t *c, OptState *s)\n{")
    assert "s->fg_next = fg_next_start() ? adapt_fg_forced_off() ? g_early_final ? 3 : 2 : 1 : 0;" in now and "s->fg_retry = g_safe_never && g_boot_fg_off != 1;" in now
    # the crash guard's framegen = 0 and mode = 0 are not saved as the player's: mode 0 would switch everything off for good
    assert 'fprintf(f, "mode = %d\\n", adapt_fg_forced_off() ? 8 : c.mode);' in fn(M, "static void cfg_save_game_ini(void)\n{")
    # what another thread goes by is written last: the block of the GPU, the open menu
    g, p = fn(M, "static void gpu_init(void)"), fn(M, "static void pad_menu_real(")
    assert g.index("__atomic_store_n(&g_gpu_state, 1, __ATOMIC_RELEASE);") > max(g.rindex("g_sh8_off["), g.rindex("g_sh8_ok"), g.rindex("g_gpu = "))
    assert "__atomic_load_n(&g_gpu_state, __ATOMIC_ACQUIRE) == 1" in fn(M, "static int cv_osd_pipeline_ok(void)")
    at = p.index("__atomic_store_n(&g_menu_open, 1, __ATOMIC_RELEASE);")
    assert p.count("g_menu_open = 1;") == 0 and at > max(p.index("g_menu_seen = open_said = 0;"), p.index("open_at = g_flips"), p.index("g_menu_edit = g_cfg;"))
    # the release hook asks for the bitmaps too (mids_live.h ml_not_ours)
    assert "#define UPS_NOT_OURS(start, len) menu_not_ours(start, ups_not_ours(start, len))\n#include \"mids_live.h\"" in M
    # both flip hooks tell the splice what the real frame is before they call it
    assert len(re.findall(r"osd_real_set\([^;]*;\n *n = \(nm_out == 1u\) \? cv_osd_splice_canvas_dcb\(", M)) == 2
    # the other flip hook has the same lines
    v = fn(M, "int32_t sceVideoOutSubmitFlip_hook(")
    for s in ("menu_rest();", "const int osd_only = g_inject_on == 0 && osd_alone() && (cv_osd_want() || post_on());", "if ((g_inject_on || osd_only) && ",
              "if (!hib_skip) gpu_init_step((uint32_t)handle);", "int dcb8 = (g_inject_on == 8 || osd_only) && ",
              "if (osd_only || g_mid_last) want_fg = 0;", "if (!cv_built && cv_osd_pipeline_ok()) {",
              "} else if (!g_canvas_mode && (g_inject_on == 8 || osd_only) && !post_stop(1, 0) && g_sh8_ok && osd_fits()) {"):
        assert v.count(s) == 1, s
    assert v.count("osd_picture(handle, u_idx)") == 2
    print("test_menu_always: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
