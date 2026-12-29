#!/usr/bin/env python3
"""Host tests for HDMI mode safety (real plugin + real launcher functions)."""
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN_C = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
LMAIN_C = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
LLVM = pathlib.Path(cfg["llvm_bin"])
OUT = ROOT / "build" / "tests" / "hz_safety"
OUT.mkdir(parents=True, exist_ok=True)


def extract_func(src: str, sig: str) -> str:
    i = src.index(sig)
    b = src.index("{", i)
    depth = 0
    for j in range(b, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    raise RuntimeError(f"Unclosed function: {sig}")


fn_priv_enter = next(l for l in (ROOT / "classic" / "source" / "start_mark.h").read_text(encoding="utf-8").splitlines() if l.startswith("static inline int sm_same_run(")) + "\n" + extract_func(MAIN_C, "static int hz_priv_enter(")
fn_priv_leave = extract_func(MAIN_C, "static int hz_priv_back(") + "\n" + extract_func(MAIN_C, "static void hz_priv_leave(")
fn_live_read = extract_func(MAIN_C, "static int hz_live_marker_read(")
fn_live_write = extract_func(MAIN_C, "static void hz_live_marker(")
fn_live_clear = extract_func(MAIN_C, "static void hz_live_marker_clear(")
fn_fnv = extract_func(MAIN_C, "static uint32_t fnv1a_bytes(")
fn_init_edid = extract_func(MAIN_C, "static void hz_init_edid(void)")
fn_io_tick = extract_func(MAIN_C, "static void hz_io_tick(uint64_t now)")
# the stale-marker check runs once per process (a static): one renamed copy of the real function per simulated start
io_ticks = "\n".join(fn_io_tick.replace("hz_io_tick(", f"hz_io_tick_{k}(") for k in range(6))
fn_conf_to = extract_func(MAIN_C, "static void hz_confirm_timeout_io(")
fn_is_conf = extract_func(MAIN_C, "static int hz_is_confirmed(") + "\n" + extract_func(MAIN_C, "static int hz_confirmed_any(")
fn_conf_save = extract_func(MAIN_C, "static void hz_confirm_save(")
fn_flush_conf = extract_func(MAIN_C, "static void hz_flush_confirm_save_io(")
fn_conf_acc = extract_func(MAIN_C, "static void hz_confirm_accept(")
fn_hz_revert = extract_func(MAIN_C, "static void hz_revert(void)")
fn_hz_apply = "#define AVS_NOT_OFFERED ((int32_t)0x809a0005)\n" + extract_func(MAIN_C, "static int32_t hz_ask(") + "\n" + extract_func(MAIN_C, "static int hz_apply_mode(")
assert "#define AVS_NOT_OFFERED ((int32_t)0x809a0005)\n" in MAIN_C
fn_try = MAIN_C[MAIN_C.index("#define HZ_TRY_US "):MAIN_C.index("static void hz_sync_flip_rate_hw(void)", MAIN_C.index("#define HZ_TRY_US "))]
defs_hz = "\n".join(re.findall(r"^#define HZ_(?:ASKED|NOT_HERE) .*$", MAIN_C, re.M))
fn_hz_mon = extract_func(MAIN_C, "static void hz_monitor_step(int live_hz)")
fn_cfg_save = extract_func(MAIN_C, "static void cfg_save_game_ini(")
BUSY_H = (ROOT / "classic" / "source" / "busy_memo.h").read_text(encoding="utf-8").replace("\r\n", "\n")
memo_fns = "\n".join([
    extract_func(MAIN_C, "static int classic_memo_keeps_on_upgrade("),
    extract_func(MAIN_C, "static int classic_memo_res_gt1080(") if "static int classic_memo_res_gt1080(" in MAIN_C else "",
    extract_func(MAIN_C, "static void classic_memo_path("),
    "static int g_memo_retry;\n" + extract_func(MAIN_C, "static int classic_memo_read("),
    "#define GBM_WHY \"CANVAS GPU BUSY\"\nstatic int g_memo_wait;\nstatic int g_memo_canvas_next;\nstatic char g_memo_line[192];\n" + "\n".join(extract_func(BUSY_H, "static inline unsigned " + f) for f in ("gbm_wait_first(", "gbm_num(")),   # memo_retry, flag off
    extract_func(MAIN_C, "static void classic_memo_write("),
])
# plugin_load's block that fills g_pro_res_gt1080 before the game registers its buffers
_i = MAIN_C.rindex("    if (", 0, MAIN_C.index("static char s_phi_ld["))
fn_pro_hi = "static void plugin_load_pro_hi(void)\n{\n" + extract_func(MAIN_C[_i:], "    if (") + "\n}"
# the 2.36 tier's work: the real set-up / release and the io thread's set-up + two-phase drain block
TIER_H = (ROOT / "classic" / "source" / "c236tier.h").read_text(encoding="utf-8").replace("\r\n", "\n")
fn_c236_alloc = extract_func(TIER_H, "static int cv_c236_alloc(")
c236_copies = re.findall(r"memcpy\(w \+ (\w+), (\w+), (\w+) \* 4u\);", fn_c236_alloc)
assert len(c236_copies) >= 20
_i = MAIN_C.index("        if (g_canvas_mode && g_inject_on == 8 &&\n            (!__atomic_load_n(&cv_c236_user_off")
_j = MAIN_C.index("        // c236fix: the live A/B toggle of the tier's arbiter", _i)
_live = (ROOT / "classic" / "source" / "canvas_live.h").read_text(encoding="utf-8").replace("\r\n", "\n")
_k = _live.index("            static uint32_t s_ran, s_held;")
IDLE = _live[_k:_live.index("        }\n", _k)]
c236_code = "\n".join([
    *(f"#define {at} 0u\n#define {n} 1u\nstatic const uint32_t {code}[1] = {{ 0u }};" for at, code, n in c236_copies),
    fn_c236_alloc,
    extract_func(TIER_H, "static void cv_c236_release_ex("),
    extract_func(MAIN_C, "static void canvas_c236_setup("),
    extract_func(MAIN_C, "static void hz_sync_fg_ver("),
    "static void c236_io_tick(void)\n{\n" + MAIN_C[_i:_j] + "}",
    "static void c236_idle_frame(uint32_t vec)\n{\n" + IDLE + "}",
])
fn_med3 = extract_func(MAIN_C, "static uint32_t med3_u32(")
hfr60_core = MAIN_C[MAIN_C.index("/* hfr60 regime core */"):MAIN_C.index("/* end hfr60 regime core */")]
fn_launcher_rec = extract_func(LMAIN_C, "static void launcher_recover_hz_live(void)")

TMP_LOG_DIR = (OUT / "tmp_bb_probe").resolve()
if TMP_LOG_DIR.exists():
    for _p in TMP_LOG_DIR.glob("*"):
        _p.unlink()
TMP_LOG_DIR.mkdir(parents=True, exist_ok=True)
TMP_LOG_DIR_C = TMP_LOG_DIR.name   # relative (run with cwd=OUT): the product builds paths in char[96]

TEST_C = r'''
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdarg.h>
#include <fcntl.h>
#ifdef _WIN32
#include <io.h>
#else
#include <unistd.h>
#define _O_WRONLY O_WRONLY
#define _O_RDONLY O_RDONLY
#define _O_CREAT O_CREAT
#define _O_TRUNC O_TRUNC
#define _O_BINARY 0
#define _open open
#define _read read
#define _write write
#define _close close
#endif
#include "vo_mode_hfr.h"

#define ASSERT(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
#define LOG_DIR "''' + TMP_LOG_DIR_C + r'''"
#define CFGDIR LOG_DIR

struct jailbreak_backup {
    uint64_t cr_paid;
    uint64_t cr_caps[2];
    int tag;
    void *fd_rdir;
};
static uint64_t g_mock_root = 0xffffa5cc0429eee8ull;   /* the kernel's node of the game's root folder (addresses as the kernel logs show them) */

typedef int32_t (*AvsInitFn)(void);
typedef int32_t (*AvsGetEdidFn)(uint8_t *);
typedef int32_t (*AvsChange3Fn)(uint64_t, const void *, const uint32_t *, const VoModeHfr *, const uint32_t *, const void *, uint64_t);
typedef int32_t (*VoGetCurModeFn)(uint64_t, VoModeHfr *);
typedef int32_t (*VoCfgModeFn)(int32_t, uint32_t, const VoModeHfr *, const void *, uint32_t, uint32_t);

static volatile int g_hz_priv_lock = 0;
static volatile int g_hz_priv_broken = 0;
static volatile int g_hz_in_priv = 0;
static int g_hz_need_full_jb = 0;
static unsigned g_hz_kern = 0;
static int g_hz_has_saved = 0;
static VoModeHfr g_hz_saved_cur;
static int g_jb_rc = 0;
static int g_unjb_rc = 0;
static int g_unjb_calls = 0;
static int g_lg_count = 0;
static int g_stage_count = 0;
static char g_last_lg[256];

static int g_is_game_proc = 1, g_bench_enabled = 0, g_handle = 1;
static volatile int g_out_hz = 60;
static volatile int g_hz_last_err = 0;
static volatile int g_hz_confirm_save_req = 0;
static volatile int g_cfg_save_req = 0;
static volatile uint32_t g_edid_crc = 0;
static volatile uint64_t g_hz_confirm_until = 0;
static int g_hz_confirm_sec_shown = -1;
static char g_osd_toast[64];
static uint64_t g_osd_toast_until = 0;
static char g_title_id[16] = "CUSA00001";
static int g_reg_deferred = 0, g_user_reg_mode = 0, g_user_shave_mode = 0;
static int g_boot_fg_off;
static int g_tile_override = -1, g_beta_ini_set = 0, g_post_budget = 0, g_late_tail = 0, g_fade_hi = 0;
static uint32_t g_last_disk_hash = 0;
static int g_hz_mon_pend = 0, g_hz_mon_cnt = 0;
#define INJECT_AFTER_FLIPS 120
static uint32_t g_flips = 1000, g_vo_submit_flips = 0;
static int g_safe = 0, g_safe_done = 0, g_hz_vo_mod = 10;
static volatile int g_hz_apply_req = 0;

typedef struct {
    int framegen, mode, preset, sharpness, upscale, upscale_factor, present_copy, two_buffer;
    int manual_mode, pace_order, shave_mode, reg_mode, post_mid, hud_protect, game_vectors;
    int fps_lock, force_fg, below30, shallow_queue, menu_hold_ms, menu_opacity, overlay;
    uint32_t menu_combo;
    int pro_try, fg_path, fg_ver, target_hz, fg_mult, cv_gv, overlay_only, audio_fix_ini, audio_fix;
    int post_only;
} fg_config_t;
static fg_config_t g_cfg, g_menu_edit;

/* plugin_load's Pro > 1080p fallback */
static int g_is_neo = 0, g_pro_res_gt1080 = 0;
static uint32_t g_bw = 1920, g_bh = 1080, g_cv_short_10th_mb = 0;
static size_t g_cv_fail_need = 0, g_cv_fail_free = 0, g_cv_fail_short = 0;

/* the 2.36 tier's work memory: alloc_flex_gpu / free_dm_block count what is mapped */
#define CV_C236_WORK_BYTES 0x583000u
#define CV_HISTORY_OFFSET 0u
#define CV_NP_HISTORY 1
#define CV_SFENCE() ((void)0)
static int g_canvas_mode = 0, g_inject_on = 8, g_mbuf_state = 1, g_mem_hibernating = 0, g_c236_file_present = 0, g_c236_file_on = 0;
static int g_cv_c236 = 0, g_cv_lite = 0, g_cv_720 = 0, g_cv_np = 0, g_cv_hist = 0;
static volatile int g_safe_active = 1, cv_c236_user_off = 0, cv_c236_low = 0, cv_c236_idle = 0, g_cv_c236_oom = 0;
static uint8_t g_work_mem[16], *g_work = g_work_mem, *cv_c236_work = NULL;
static uint32_t cv_c236_flex = 0, cv_c236_prev = 0, cv_c236_keep = 0, cv_c236_zc_seq = 0, cv_c236_pm_seq = 0, cv_c236_ep_seq = 0;
static uint32_t cv_last_used_c236 = 0;
static int cv_fault = 0;
static volatile uint32_t cv_c236_ask = 0;   /* a frame could have run on the tier (canvas_live.h) */
static uint64_t cv_c236_pool = 0;
static uint8_t g_flex_mem[4][64];
static int g_flex_allocs = 0, g_flex_frees = 0, g_mock_gpu_busy = 0;
static int sceKernelAvailableFlexibleMemorySize(size_t *n) { *n = 64u << 20; return 0; }
static void *alloc_flex_gpu(size_t n, size_t al) { (void)n; (void)al; return g_flex_mem[g_flex_allocs++ & 3]; }
static void free_dm_block(void **p, long *ph, size_t *n, const char *w) { (void)ph; (void)n; (void)w; *p = NULL; g_flex_frees++; }
static int canvas_release_blocked(void) { return g_mock_gpu_busy; }
static int cut_blocks8(void) { return 0; }
static const char *canvas_mode_name(void) { return "test"; }
static uint64_t cv_addr(uint32_t off) { return off; }

/* Mock VideoOut / AvSetting state shared by real plugin & real launcher functions */
static int32_t g_mock_getcur_pre_rc = 0;
static int32_t g_mock_getcur_post_rc = 0;
static VoModeHfr g_mock_getcur_pre_mode;
static VoModeHfr g_mock_getcur_post_mode;
static int g_mock_getcur_calls = 0;
static int32_t g_mock_chg3_rc = 0;
static const int32_t *g_mock_chg3_answers = NULL;   /* one per call, instead of g_mock_chg3_rc */
static char g_mock_chg3_flags[64];                  /* 0, 8 (0x8000), a: any mode, given back to the system */
static int g_mock_jb_calls = 0;
static int g_mock_chg3_calls = 0;
static VoModeHfr g_mock_last_chg3_mode;
static int g_mock_query_hz = 60;
static int g_mock_query_calls = 0;
static int g_mock_flip_rate_syncs = 0;
static int g_mock_follow = 0;           /* 1: an accepted mode change moves what hz_query_active reads */
static int32_t g_mock_edid_rc = 0;
static uint8_t g_mock_edid_serial = 1;  /* another value = another display */
static int g_mock_edid_calls = 0;
static int g_mock_edid_at_chg3 = -1;    /* EDID reads before the first mode change */

static int32_t mock_getcur(uint64_t bus, VoModeHfr *m) {
    (void)bus;
    g_mock_getcur_calls++;
    if (g_mock_getcur_calls == 1) {
        if (g_mock_getcur_pre_rc == 0) *m = g_mock_getcur_pre_mode;
        return g_mock_getcur_pre_rc;
    }
    if (g_mock_getcur_post_rc == 0) *m = g_mock_getcur_post_mode;
    return g_mock_getcur_post_rc;
}
static int32_t mock_avs_init(void) { return 0; }
static int32_t mock_get_edid(uint8_t *e) {
    g_mock_edid_calls++;
    if (g_mock_edid_rc == 0) { e[0x7e] = 1; e[12] = g_mock_edid_serial; e[0x80] = 2; }
    return g_mock_edid_rc;
}
static int g_mock_synced, g_mock_chg3_synced;   /* marks on the disk, and how many when the display was asked first */
static int32_t mock_chg3(uint64_t bus, const void *a, const uint32_t *b, const VoModeHfr *m,
                         const uint32_t *c, const void *d, uint64_t flags) {
    (void)bus; (void)a; (void)b; (void)c; (void)d;
    size_t nf = strlen(g_mock_chg3_flags);
    if (!nf) g_mock_chg3_synced = g_mock_synced;
    if (nf < 60) { g_mock_chg3_flags[nf] = m && m->refresh_rate == 0xffffffffffffffffull ? 'a' : flags == 0x8000u ? '8' : flags ? '?' : '0'; g_mock_chg3_flags[nf + 1] = 0; }
    if (flags != 0 || (m && m->refresh_rate != 0xffffffffffffffffull)) {
        if (!g_mock_chg3_calls++) g_mock_edid_at_chg3 = g_mock_edid_calls;
        if (m) g_mock_last_chg3_mode = *m;
        if (m && g_mock_follow && g_mock_chg3_rc == 0) g_mock_query_hz = vo_hz_from_code(m->refresh_rate);
    }
    return g_mock_chg3_answers ? *g_mock_chg3_answers++ : g_mock_chg3_rc;
}
static int32_t mock_cfg_mode(int32_t h, uint32_t o, const VoModeHfr *m, const void *p, uint32_t sz, uint32_t fl) {
    (void)h; (void)o; (void)m; (void)p; (void)sz; (void)fl;
    return 0;
}

static void sceKernelUsleep(unsigned us) { (void)us; }
static uint64_t g_mock_now = 1000000ull;
static uint64_t sceKernelGetProcessTime(void) { return g_mock_now; }
static int sceKernelMkdir(const char *p, int m) { (void)p; (void)m; return 0; }
static int win_rename(const char *src, const char *dst) {
    remove(dst);
    return rename(src, dst);
}
#define rename win_rename
static int sceKernelOpen(const char *p, int flags, int mode) {
    int wf = (flags & 0x601) ? (_O_WRONLY | _O_CREAT | _O_TRUNC | _O_BINARY) : (_O_RDONLY | _O_BINARY);
    return _open(p, wf, mode ? 0666 : 0);
}
static long sceKernelRead(int fd, void *b, size_t n) { return (long)_read(fd, b, (unsigned)n); }
static long sceKernelWrite(int fd, const void *b, size_t n) { return (long)_write(fd, b, (unsigned)n); }
static int g_mock_synced = 0, g_mock_chg3_synced = -1;
static int sceKernelFsync(int fd) { (void)fd; g_mock_synced++; return 0; }
static int sceKernelClose(int fd) { return _close(fd); }
static int sceKernelUnlink(const char *p) { return remove(p); }
static int sceKernelLoadStartModule(const char *p, size_t a, const void *b, uint32_t f, void *o, int *r) {
    (void)a; (void)b; (void)f; (void)o; (void)r;
    if (strstr(p, "VideoOut")) return 10;
    if (strstr(p, "AvSetting")) return 20;
    return -1;
}
static int sceKernelDlsym(int mod, const char *sym, void **out) {
    (void)mod;
    if (strcmp(sym, "sceVideoOutGetCurrentOutputMode_") == 0) { *out = (void *)mock_getcur; return 0; }
    if (strcmp(sym, "sceAvSettingGetHdmiRawEdid") == 0) { *out = (void *)mock_get_edid; return 0; }
    if (strcmp(sym, "sceAvSettingInit") == 0) { *out = (void *)mock_avs_init; return 0; }
    if (strcmp(sym, "sceAvSettingChangeOutputMode3") == 0) { *out = (void *)mock_chg3; return 0; }
    if (strcmp(sym, "sceVideoOutConfigureOutputMode_") == 0) { *out = (void *)mock_cfg_mode; return 0; }
    *out = NULL;
    return -1;
}
static uint32_t menu_combo_sanitize(uint32_t c) { return c ? c : 6u; }
static int forcefg_player_lock(void) { return g_cfg.fps_lock; }
static int adapt_fg_forced_off(void) { return 0; }
static void cfg_reload_from_disk(int force) { (void)force; }
static int hz_from_vo_code(uint64_t code) { return vo_hz_from_code(code); }
static int hz_mods(int *vo, int *av) { if (vo) *vo = 10; if (av) *av = 20; return 1; }
static int hz_vo_mod_only(void) { return g_hz_vo_mod; }
static int g_mock_blind_after = 0;   /* 1: the output cannot be read once the display was asked */
static int hz_query_active(int vo) { (void)vo; g_mock_query_calls++; return g_mock_blind_after && g_mock_chg3_calls ? -1 : g_mock_query_hz; }
static void hz_sync_timing_for_out(int hz) { __atomic_store_n(&g_out_hz, hz, __ATOMIC_RELEASE); }
static void hz_sync_flip_rate_hw(void) { g_mock_flip_rate_syncs++; }
static int file_exists(const char *p) { FILE *f = fopen(p, "rb"); if (!f) return 0; fclose(f); return 1; }
typedef struct { struct { long long tv_sec; } st_mtim; } Ps4Stat;   /* the time is the first number the case has written for it */
static struct { char p[200]; long long t; } g_mock_mtime[4];
static int ps4_stat(const char *p, Ps4Stat *st) {
    if (!file_exists(p)) return -1;
    for (int i = 0; i < 4; i++) if (!strcmp(g_mock_mtime[i].p, p)) { st->st_mtim.tv_sec = g_mock_mtime[i].t; return 0; }
    st->st_mtim.tv_sec = 0; return 0;
}
static void put(int i, const char *p, long long t) { if (!file_exists(p)) { FILE *f = fopen(p, "wb"); fputs("x", f); fclose(f); } snprintf(g_mock_mtime[i].p, sizeof(g_mock_mtime[i].p), "%s", p); g_mock_mtime[i].t = t; }
#define VCFG_TRACE_VERSION "9.9"
''' + extract_func(BUSY_H, "static inline int mark_holds(") + "\n" + extract_func(MAIN_C, "static int flag_fd_text(") + r'''
static unsigned char *read_all(const char *p, size_t *len) {
    FILE *f = fopen(p, "rb");
    if (!f) { *len = 0; return NULL; }
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    unsigned char *b = (unsigned char *)malloc((size_t)(n > 0 ? n : 1));
    *len = n > 0 ? fread(b, 1, (size_t)n, f) : 0;
    fclose(f);
    return b;
}
static void vlog(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_last_lg, sizeof(g_last_lg), fmt, ap);
    va_end(ap);
    g_lg_count++;
}

static int sys_sdk_jailbreak(struct jailbreak_backup *b) {
    g_mock_jb_calls++;
    if (g_jb_rc != 0) return g_jb_rc;
    b->cr_paid = 0x1234ULL;
    b->cr_caps[0] = 0;
    b->cr_caps[1] = 0;
    b->tag = 42;
    b->fd_rdir = (void *)(uintptr_t)g_mock_root;
    return 0;
}
static int sys_sdk_unjailbreak(struct jailbreak_backup *b) {
    g_unjb_calls++;
    if (b->tag == 42) return g_unjb_rc;
    return 0;
}
static void lg(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_last_lg, sizeof(g_last_lg), fmt, ap);
    va_end(ap);
    g_lg_count++;
}
#define STAGE(...) do { g_stage_count++; } while (0)

''' + "\n".join([
    fn_fnv, fn_priv_enter, fn_priv_leave, fn_live_clear, fn_live_write, fn_live_read, fn_init_edid,
    defs_hz, fn_is_conf, fn_conf_save, fn_try, fn_conf_acc,
    fn_hz_revert, fn_hz_apply, fn_conf_to, fn_flush_conf, fn_hz_mon, c236_code, io_ticks, memo_fns, fn_pro_hi, fn_cfg_save, fn_med3, hfr60_core, fn_launcher_rec,
]) + r'''

static void write_hz_live_file(const VoHzLiveFile *hlf) {
    FILE *f = fopen(LOG_DIR "/hz_live", "wb");
    if (f) { fwrite(hlf, 1, sizeof(*hlf), f); fclose(f); }
}

static int case_core(void) {
    /* 1. Shared ABI layout checks */
    ASSERT(sizeof(VoModeHfr) == 32);
    ASSERT(offsetof(VoModeHfr, encoding) == 4);
    ASSERT(offsetof(VoModeHfr, depth) == 7);
    ASSERT(offsetof(VoModeHfr, refresh_rate) == 8);
    ASSERT(offsetof(VoModeHfr, resolution) == 16);
    ASSERT(sizeof(VoHzLiveFile) == 56 && sizeof(VoHzLiveFile) % 8 == 0);   /* 48 before edid_crc (version 2) */

    /* 2. vo_hz_from_code distinguishes unknown from 60 */
    ASSERT(vo_hz_from_code(13u) == 120);
    ASSERT(vo_hz_from_code(12u) == 100);
    ASSERT(vo_hz_from_code(3u) == 60);
    ASSERT(vo_hz_from_code(0u) == -1);
    ASSERT(vo_hz_from_code(99u) == -1);

    /* 3. vo_mode_build_revert60 preserves 2160p YUV and 720p */
    VoModeHfr saved4k, rev;
    memset(&saved4k, 0xff, sizeof(saved4k));
    saved4k.size = sizeof(VoModeHfr);
    saved4k.encoding = 2u; saved4k.range = 0u; saved4k.colorimetry = 2u; saved4k.depth = 30u;
    saved4k.refresh_rate = 13u; saved4k.resolution = 15u; saved4k.reserved[0] = 0u;
    vo_mode_build_revert60(&rev, &saved4k, NULL);
    ASSERT(rev.size == 32 && rev.encoding == 2u && rev.range == 0u && rev.colorimetry == 2u && rev.depth == 30u);
    ASSERT(rev.resolution == 15u && rev.refresh_rate == 3u && rev.reserved[1] == 0xffu);

    VoModeHfr cur720 = saved4k;
    cur720.encoding = 1u; cur720.depth = 24u; cur720.resolution = 7u; cur720.refresh_rate = 13u;
    vo_mode_build_revert60(&rev, NULL, &cur720);
    ASSERT(rev.resolution == 7u && rev.refresh_rate == 3u && rev.encoding == 1u);

    vo_mode_build_revert60(&rev, NULL, NULL);
    ASSERT(rev.size == 32 && rev.resolution == 11u && rev.refresh_rate == 3u && rev.encoding == 1u && rev.depth == 24u);

    /* 4. VoHzLiveFile round-trip & corruption rejection */
    VoHzLiveFile hlf, parsed;
    vo_hz_live_fill(&hlf, 120, &saved4k, 1);
    ASSERT(vo_hz_live_parse(&hlf, sizeof(hlf), &parsed) == 1);
    ASSERT(parsed.active_hz == 120 && parsed.has_saved == 1 && parsed.edid_crc == 0u && parsed.saved_mode.resolution == 15u);
    ASSERT(vo_hz_live_parse("120\n", 4, &parsed) == 0);
    hlf.magic ^= 1u;
    ASSERT(vo_hz_live_parse(&hlf, sizeof(hlf), &parsed) == 0);

    /* 5. REAL launcher_recover_hz_live(): already 60 Hz -> 0 switches, marker removed */
    VoModeHfr cur60 = cur720; cur60.refresh_rate = 3u;
    vo_hz_live_fill(&hlf, 120, &saved4k, 1);
    write_hz_live_file(&hlf);
    g_mock_getcur_calls = 0; g_mock_chg3_calls = 0; g_mock_chg3_rc = 0;
    g_mock_getcur_pre_rc = 0; g_mock_getcur_pre_mode = cur60;
    launcher_recover_hz_live();
    ASSERT(g_mock_chg3_calls == 0 && !file_exists(LOG_DIR "/hz_live"));

    /* 6. REAL launcher_recover_hz_live(): ChangeOutputMode3 fails -> marker KEPT */
    write_hz_live_file(&hlf);
    g_mock_getcur_calls = 0; g_mock_chg3_calls = 0; g_mock_chg3_rc = -1;
    g_mock_getcur_pre_rc = 0; g_mock_getcur_pre_mode = cur720;
    g_mock_getcur_post_rc = 0; g_mock_getcur_post_mode = cur720;
    launcher_recover_hz_live();
    /* rev22 r4 (lead): the revert goes to the LIVE mode at 60 Hz (resolution 7), not to the marker's stored mode
       (resolution 15): the launcher has no EDID crc and cannot tell whether a leftover marker belongs to the display
       connected now. Before: the marker's mode won (asserted resolution 15). */
    ASSERT(g_mock_chg3_calls == 1 && g_mock_last_chg3_mode.resolution == 7u && g_mock_last_chg3_mode.refresh_rate == 3u);
    ASSERT(file_exists(LOG_DIR "/hz_live"));

    /* 6a. live descriptor not usable (resolution 0) although it reads as 120 Hz: the marker's mode is the fallback */
    {
        VoModeHfr cur_bad = cur720; cur_bad.resolution = 0u;
        write_hz_live_file(&hlf);
        g_mock_getcur_calls = 0; g_mock_chg3_calls = 0; g_mock_chg3_rc = -1;
        g_mock_getcur_pre_rc = 0; g_mock_getcur_pre_mode = cur_bad;
        g_mock_getcur_post_rc = 0; g_mock_getcur_post_mode = cur_bad;
        launcher_recover_hz_live();
        ASSERT(g_mock_chg3_calls == 1 && g_mock_last_chg3_mode.resolution == 15u && g_mock_last_chg3_mode.refresh_rate == 3u);
        ASSERT(file_exists(LOG_DIR "/hz_live"));
    }

    /* 6b. REAL launcher_recover_hz_live(): post-query unreadable -> marker KEPT */
    write_hz_live_file(&hlf);
    g_mock_getcur_calls = 0; g_mock_chg3_calls = 0; g_mock_chg3_rc = 0;
    g_mock_getcur_pre_rc = 0; g_mock_getcur_pre_mode = cur720;
    g_mock_getcur_post_rc = -1;
    launcher_recover_hz_live();
    ASSERT(g_mock_chg3_calls == 1 && file_exists(LOG_DIR "/hz_live"));

    /* 6c. REAL launcher_recover_hz_live(): post-query still 120 Hz -> marker KEPT */
    g_mock_getcur_calls = 0; g_mock_chg3_calls = 0; g_mock_chg3_rc = 0;
    g_mock_getcur_post_rc = 0; g_mock_getcur_post_mode = cur720;
    launcher_recover_hz_live();
    ASSERT(g_mock_chg3_calls == 1 && file_exists(LOG_DIR "/hz_live"));

    /* 7. REAL launcher_recover_hz_live(): succeeds & post-query confirms 60 Hz -> marker removed */
    g_mock_getcur_calls = 0; g_mock_chg3_calls = 0; g_mock_chg3_rc = 0;
    g_mock_getcur_pre_rc = 0; g_mock_getcur_pre_mode = cur720;
    g_mock_getcur_post_rc = 0; g_mock_getcur_post_mode = cur60;
    launcher_recover_hz_live();
    ASSERT(g_mock_chg3_calls == 1 && !file_exists(LOG_DIR "/hz_live"));

    /* 8. (was: an unreadable status allows two blind switches) -> case_hz2_launcher: none, the system restores 60 Hz */

    /* 9. A.1: Privilege lockout blocks hz_apply_mode(13u); hz_revert still tries unprivileged 60 Hz */
    struct jailbreak_backup jb;
    g_hz_priv_broken = 0; g_jb_rc = 0; g_unjb_rc = -5; g_unjb_calls = 0; g_lg_count = 0; g_stage_count = 0;
    ASSERT(hz_priv_enter(&jb, 0) == 1);
    hz_priv_leave(&jb, 1);
    ASSERT(g_hz_priv_broken == 1 && g_hz_in_priv == 0 && g_hz_priv_lock == 0);
    ASSERT(g_lg_count == 1 && g_stage_count == 1 && strstr(g_last_lg, "restore failed") != NULL);
    ASSERT(hz_priv_enter(&jb, 0) == 0);
    ASSERT(hz_priv_enter(&jb, 1) == 0);
    g_mock_chg3_calls = 0; g_hz_last_err = 0;
    ASSERT(hz_apply_mode(13u, 1) == -1 && g_hz_last_err == 1 && g_mock_chg3_calls == 0);
    /* Also refused when hz_priv_enter fails (!had) even if not marked broken */
    g_hz_priv_broken = 0; g_jb_rc = -1; g_hz_last_err = 0; g_mock_chg3_calls = 0;
    ASSERT(hz_apply_mode(13u, 1) == -1 && g_hz_last_err == 1 && g_mock_chg3_calls == 0);
    /* hz_revert with g_hz_priv_broken == 1 still sends one unprivileged 60 Hz revert */
    g_hz_priv_broken = 1; g_jb_rc = 0; g_out_hz = 120; g_mock_chg3_calls = 0; g_mock_chg3_rc = 0; g_mock_query_hz = 60;
    hz_revert();
    ASSERT(g_mock_chg3_calls == 1 && g_mock_last_chg3_mode.refresh_rate == 3u);
    g_hz_priv_broken = 0; g_unjb_rc = 0;

    /* 10. A.2: hz_revert rr==0 with unreadable status (-1) syncs timing to 60 Hz and keeps hz_live */
    vo_hz_live_fill(&hlf, 120, &saved4k, 1);
    write_hz_live_file(&hlf);
    g_out_hz = 120; g_mock_chg3_calls = 0; g_mock_chg3_rc = 0; g_mock_query_hz = -1; g_mock_query_calls = 0;
    hz_revert();
    ASSERT(g_mock_query_calls == 6);
    ASSERT(g_out_hz == 60 && file_exists(LOG_DIR "/hz_live"));
    remove(LOG_DIR "/hz_live");

    /* 11. A.10: hz_monitor_step requires 2 consecutive equal reads */
    vo_hz_live_fill(&hlf, 120, &saved4k, 1);
    write_hz_live_file(&hlf);
    g_out_hz = 120; g_cfg.target_hz = 120; g_menu_edit.target_hz = 120; g_hz_confirm_until = 0;
    g_hz_mon_pend = 0; g_hz_mon_cnt = 0;
    hz_monitor_step(60);
    ASSERT(g_out_hz == 120 && g_cfg.target_hz == 120 && file_exists(LOG_DIR "/hz_live"));
    hz_monitor_step(120);
    ASSERT(g_out_hz == 120 && g_cfg.target_hz == 120 && file_exists(LOG_DIR "/hz_live"));
    hz_monitor_step(60);
    ASSERT(g_out_hz == 120 && file_exists(LOG_DIR "/hz_live"));
    hz_monitor_step(60);
    ASSERT(g_out_hz == 60 && g_cfg.target_hz == 60 && !file_exists(LOG_DIR "/hz_live"));

    /* 12. First 120 Hz confirmation writes target_hz = 120 and atomic hz_confirmed.ini */
    remove(LOG_DIR "/hz_confirmed.ini");
    remove(LOG_DIR "/hz_confirmed.ini.tmp");
    remove(LOG_DIR "/config-CUSA00001.ini");
    memset(&g_cfg, 0, sizeof(g_cfg));
    g_cfg.framegen = 1; g_cfg.mode = 8; g_cfg.target_hz = 120; g_cfg.fg_mult = 2;
    g_out_hz = 120; g_edid_crc = 0xCAFEBABEu; g_hz_confirm_until = 9999999ull;
    g_hz_confirm_save_req = 0; g_cfg_save_req = 0;
    hz_confirm_accept(1000000ull);
    ASSERT(g_hz_confirm_save_req == 120 && g_cfg_save_req == 1 && g_hz_confirm_until == 0ull);
    if (__atomic_exchange_n(&g_cfg_save_req, 0, __ATOMIC_ACQ_REL)) cfg_save_game_ini();
    {
        FILE *cf = fopen(LOG_DIR "/config-CUSA00001.ini", "rb");
        ASSERT(cf != NULL);
        char ibuf[2048];
        size_t got = fread(ibuf, 1, sizeof(ibuf) - 1, cf);
        fclose(cf);
        ibuf[got] = 0;
        ASSERT(strstr(ibuf, "target_hz = 120") != NULL);
    }
    {
        FILE *hf = fopen(LOG_DIR "/hz_confirmed.ini", "rb");
        ASSERT(hf != NULL);
        char hbuf[256];
        size_t got = fread(hbuf, 1, sizeof(hbuf) - 1, hf);
        fclose(hf);
        hbuf[got] = 0;
        ASSERT(strstr(hbuf, "cafebabe:120") != NULL);
        ASSERT(fopen(LOG_DIR "/hz_confirmed.ini.tmp", "rb") == NULL);
    }
    /* 12b. EDID crc 0: a rate the display does not run is not saved. Until review 4 (12 b) one that it runs and the player has
       just kept was clamped as well, and the reload of the file took 120 Hz away again right after "120 HZ CONFIRMED". It is
       safe to save: with crc 0 hz_is_confirmed says no at the next start, so that one asks again and falls back after 15 s */
    g_edid_crc = 0u; g_hz_confirm_save_req = 0; g_cfg.target_hz = 120; g_out_hz = 120;
    cfg_save_game_ini();
    {
        FILE *cf = fopen(LOG_DIR "/config-CUSA00001.ini", "rb");
        ASSERT(cf != NULL);
        char ibuf[2048];
        size_t got = fread(ibuf, 1, sizeof(ibuf) - 1, cf);
        fclose(cf);
        ibuf[got] = 0;
        ASSERT(strstr(ibuf, "target_hz = 120") != NULL && !hz_is_confirmed(0u, 120));
    }
    /* refused there. With nothing refused the start still waits for the display's name (round 2), and until then the file keeps the rate:
       a start asks no display it does not know, so the 120 in the file cannot take the picture away */
    g_out_hz = 60; g_hz_last_err = 0;
    cfg_save_game_ini();
    {
        char ibuf[2048] = { 0 };
        FILE *cf = fopen(LOG_DIR "/config-CUSA00001.ini", "rb");
        ASSERT(cf != NULL); (void)fread(ibuf, 1, sizeof(ibuf) - 1, cf); fclose(cf);
        ASSERT(strstr(ibuf, "target_hz = 120") != NULL);
    }
    g_hz_last_err = 1;
    cfg_save_game_ini();
    g_hz_last_err = 0;
    {
        FILE *cf = fopen(LOG_DIR "/config-CUSA00001.ini", "rb");
        ASSERT(cf != NULL);
        char ibuf[2048];
        size_t got = fread(ibuf, 1, sizeof(ibuf) - 1, cf);
        fclose(cf);
        ibuf[got] = 0;
        ASSERT(strstr(ibuf, "target_hz = 60") != NULL);
    }
    /* 12c. When confirmation timer is still active, target_hz must still clamp to 60 */
    g_edid_crc = 0xCAFEBABEu; g_hz_confirm_until = 9999999ull; g_cfg.target_hz = 120; g_out_hz = 120;
    cfg_save_game_ini();
    {
        FILE *cf = fopen(LOG_DIR "/config-CUSA00001.ini", "rb");
        ASSERT(cf != NULL);
        char ibuf[2048];
        size_t got = fread(ibuf, 1, sizeof(ibuf) - 1, cf);
        fclose(cf);
        ibuf[got] = 0;
        ASSERT(strstr(ibuf, "target_hz = 60") != NULL);
    }
    g_hz_confirm_until = 0ull;

    /* 13. HFR 60->120 regime ratchet + A.4 expiry backoff */
    {
        Hfr60State st;
        memset(&st, 0, sizeof(st));
        for (int i = 0; i < 60; i++)
            hfr60_regime_step(&st, 120, 1, 0, 0, 4u, 33366u, 33366u, 1000u);
        ASSERT(st.regime == 0 && st.probe_rem == 0u);
        int probed = 0;
        for (int i = 0; i < 20; i++) {
            uint32_t dtu = st.probe_rem ? 16683u : 33366u;
            uint32_t hold = st.probe_rem ? 2600u : 19366u;
            hfr60_regime_step(&st, 120, 1, 0, 0, st.probe_rem ? 2u : 4u, dtu, dtu, hold);
            if (st.probe_rem) probed = 1;
        }
        ASSERT(probed == 1 && st.regime == 1);

        /* (b) Heavy stretch drops out of 60 regime, then recovers back to 60 regime after cooldown */
        for (int i = 0; i < 24; i++)
            hfr60_regime_step(&st, 120, 1, 0, 0, 2u, 29000u, 29000u, 0u);
        ASSERT(st.regime == 0 && st.cooldown > 0u);
        for (int i = 0; i < 160; i++) {
            uint32_t dtu = st.probe_rem ? 16683u : 33366u;
            uint32_t hold = st.probe_rem ? 2600u : 19366u;
            hfr60_regime_step(&st, 120, 1, 0, 0, st.probe_rem ? 2u : 4u, dtu, dtu, hold);
        }
        ASSERT(st.regime == 1);

        /* (c) True self-capped 30 fps game: hold_u small -> 0 probes, never enters regime */
        memset(&st, 0, sizeof(st));
        int any_probe = 0;
        for (int i = 0; i < 300; i++) {
            hfr60_regime_step(&st, 120, 1, 0, 0, 4u, 33366u, 33366u, 1000u);
            if (st.probe_rem) any_probe = 1;
        }
        ASSERT(any_probe == 0 && st.regime == 0);

        /* (d) GPU-bound 30 fps game appearing fast-unpaced before probe: aborts probe in 4 slow frames and cools down
           (r4 HZ-3: a fixed 120-frame cool-down, no back-off: 88 calls after the abort it has 32 frames left, not > 80) */
        memset(&st, 0, sizeof(st));
        int slow_starts = 0, prev_s = 0;
        for (int i = 0; i < 100; i++) {
            uint32_t dtu = st.probe_rem ? 30000u : 33366u;
            uint32_t hold = st.probe_rem ? 0u : 14000u;
            hfr60_regime_step(&st, 120, 1, 0, 0, st.probe_rem ? 2u : 4u, dtu, dtu, hold);
            if (st.probe_rem && !prev_s) slow_starts++;
            prev_s = st.probe_rem != 0;
        }
        ASSERT(slow_starts == 1 && st.regime == 0 && st.probe_rem == 0 && st.cooldown > 0u);

        /* A.4: unpaced dt in 21.5..23.5 ms band (22500 us) over 1800 frames (was 90 probes). r4 HZ-3: <= 14, not <= 6:
           the back-off that gave 4 also held a real 60 fps title at 30 for up to 40 s */
        memset(&st, 0, sizeof(st));
        int probe_starts = 0, prev_p = 0;
        for (int i = 0; i < 1800; i++) {
            uint32_t dtu = st.probe_rem ? 22500u : 33366u;
            uint32_t hold = st.probe_rem ? 0u : 14000u;
            hfr60_regime_step(&st, 120, 1, 0, 0, st.probe_rem ? 2u : 4u, dtu, dtu, hold);
            if (st.probe_rem && !prev_p) probe_starts++;
            prev_p = st.probe_rem != 0;
        }
        printf("hfr60 22.5ms band probes in 1800 frames: %d\n", probe_starts);
        ASSERT(probe_starts <= 14 && st.regime == 0);
    }

    return 0;
}

/* A new game process on a readable 60 Hz output, no marker on disk */
static void hz_reset(void) {
    g_hz_has_saved = 0; memset(&g_hz_saved_cur, 0, sizeof(g_hz_saved_cur));
    g_hz_need_full_jb = 0; g_hz_priv_broken = 0; g_jb_rc = 0; g_unjb_rc = 0;
    g_edid_crc = 0; g_out_hz = 60; g_cfg.target_hz = 60; g_menu_edit.target_hz = 60;
    g_hz_confirm_until = 0; g_hz_last_err = 0; g_cfg_save_req = 0;
    g_mock_edid_rc = 0; g_mock_edid_serial = 1; g_mock_edid_calls = 0; g_mock_edid_at_chg3 = -1;
    g_mock_getcur_calls = 0; g_mock_chg3_calls = 0; g_mock_chg3_rc = 0; g_mock_query_hz = 60; g_mock_query_calls = 0;
    g_mock_follow = 1;
    memset(&g_mock_last_chg3_mode, 0, sizeof(g_mock_last_chg3_mode));
    remove(LOG_DIR "/hz_live");
}
static VoModeHfr mode_of(uint64_t resolution, uint64_t refresh, uint8_t encoding, uint8_t range) {
    VoModeHfr m;
    memset(&m, 0xff, sizeof(m));
    m.size = sizeof(m); m.encoding = encoding; m.range = range; m.colorimetry = 1u; m.depth = 24u;
    m.refresh_rate = refresh; m.resolution = resolution; m.reserved[0] = 0u;
    return m;
}
static void live_mode(int32_t rc, VoModeHfr m) {   /* what sceVideoOutGetCurrentOutputMode_ answers, every call */
    g_mock_getcur_pre_rc = g_mock_getcur_post_rc = rc;
    g_mock_getcur_pre_mode = g_mock_getcur_post_mode = m;
}
static void put_marker(VoModeHfr saved, uint32_t crc) {
    VoHzLiveFile f;
    vo_hz_live_fill(&f, 120, &saved, 1);
    f.edid_crc = crc;
    write_hz_live_file(&f);
}
static int get_marker(VoHzLiveFile *f) {
    size_t n = 0;
    unsigned char *b = read_all(LOG_DIR "/hz_live", &n);
    int ok = b && vo_hz_live_parse(b, n, f);
    free(b);
    return ok;
}
static uint32_t display_crc(uint8_t serial) {   /* the crc hz_init_edid computes for that display */
    hz_reset();
    g_mock_edid_serial = serial;
    live_mode(0, mode_of(11u, 3u, 1u, 1u));
    hz_init_edid();
    uint32_t crc = g_edid_crc;
    hz_reset();
    return crc;
}

/* HZ-1: the saved mode is the live one; the marker counts only when the live mode is no 60 Hz mode, for the same EDID */
static int case_hz1_live_mode_wins(void) {
    uint32_t crc = display_crc(1);
    ASSERT(crc != 0u);
    hz_reset();
    put_marker(mode_of(15u, 3u, 2u, 0u), crc);   /* stale: the settings changed from 2160p YUV to 1080p RGB since */
    live_mode(0, mode_of(11u, 3u, 1u, 1u));
    hz_init_edid();
    ASSERT(g_edid_crc == crc && g_hz_has_saved == 1);
    ASSERT(g_hz_saved_cur.resolution == 11u && g_hz_saved_cur.encoding == 1u && g_hz_saved_cur.refresh_rate == 3u);
    return 0;
}
static int case_hz1_marker_same_display(void) {
    uint32_t crc = display_crc(1);
    for (int fail = 0; fail < 2; fail++) {   /* the live mode still 120 Hz, then the live read failing */
        hz_reset();
        put_marker(mode_of(15u, 13u, 2u, 0u), crc);
        live_mode(fail ? -1 : 0, mode_of(11u, 13u, 1u, 1u));
        hz_init_edid();
        ASSERT(g_hz_has_saved == 1 && g_hz_saved_cur.resolution == 15u && g_hz_saved_cur.encoding == 2u);
        ASSERT(g_hz_saved_cur.refresh_rate == 3u);
    }
    return 0;
}
static int case_hz1_foreign_marker_ignored(void) {
    uint32_t crc = display_crc(1), other = display_crc(2);
    ASSERT(crc && other && crc != other);
    for (int k = 0; k < 6; k++) {   /* live high / failing x other display / marker crc unknown / own EDID unreadable */
        hz_reset();
        put_marker(mode_of(15u, 3u, 2u, 0u), (k >> 1) == 0 ? other : 0u);
        if ((k >> 1) == 2) g_mock_edid_rc = -1;
        live_mode((k & 1) ? -1 : 0, mode_of(11u, 13u, 1u, 1u));
        hz_init_edid();
        ASSERT(g_hz_has_saved == 0);
        ASSERT(((k >> 1) == 2) == (g_edid_crc == 0u));
    }
    /* a version-1 file (48 bytes) is a marker without a stored mode */
    hz_reset();
    {
        uint8_t v1[48];
        VoModeHfr m = mode_of(15u, 3u, 2u, 0u);
        uint32_t head[4] = { VO_HZ_LIVE_MAGIC, 1u, 120u, 1u };
        memcpy(v1, head, 16); memcpy(v1 + 16, &m, 32);
        FILE *f = fopen(LOG_DIR "/hz_live", "wb");
        ASSERT(f != NULL);
        fwrite(v1, 1, sizeof(v1), f); fclose(f);
    }
    live_mode(-1, mode_of(11u, 13u, 1u, 1u));
    hz_init_edid();
    ASSERT(g_hz_has_saved == 0 && file_exists(LOG_DIR "/hz_live"));
    return 0;
}
/* HZ-1 end to end: a stale marker of the old TV, 120 Hz on the new one, nobody confirms: the 15 s revert goes to the mode
   the new TV showed; the marker written meanwhile names this display (EDID read before the switch), crc 0 when unknown */
static int case_hz1_timeout_revert_and_marker(void) {
    uint32_t crc = display_crc(1), other = display_crc(2);
    VoHzLiveFile f;
    for (int same = 0; same < 2; same++) {
        hz_reset();
        put_marker(mode_of(15u, 3u, 2u, 0u), same ? crc : other);
        live_mode(0, mode_of(11u, 3u, 1u, 0u));
        g_cfg.target_hz = 120;
        ASSERT(hz_apply_mode(13u, 1) == 0 && g_out_hz == 120 && g_hz_confirm_until != 0ull);
        ASSERT(g_mock_edid_at_chg3 >= 1);
        ASSERT(get_marker(&f) && f.edid_crc == crc && f.has_saved && f.saved_mode.resolution == 11u);
        hz_confirm_timeout_io(99000000ull);
        ASSERT(g_mock_last_chg3_mode.resolution == 11u && g_mock_last_chg3_mode.encoding == 1u);
        ASSERT(g_mock_last_chg3_mode.range == 0u && g_mock_last_chg3_mode.refresh_rate == 3u);
        ASSERT(g_out_hz == 60 && g_cfg.target_hz == 60 && !file_exists(LOG_DIR "/hz_live"));
    }
    hz_reset();
    g_mock_edid_rc = -1;
    live_mode(0, mode_of(11u, 3u, 1u, 1u));
    ASSERT(hz_apply_mode(13u, 1) == 0 && get_marker(&f) && f.edid_crc == 0u && f.has_saved);
    hz_reset();
    return 0;
}

/* HZ-2 a: the stale-marker check of a target-60 start acts only on what it can read */
static int case_hz2_plugin_stale_marker(void) {
    static void (*const tick[5])(uint64_t) = { hz_io_tick_0, hz_io_tick_1, hz_io_tick_2, hz_io_tick_3, hz_io_tick_4 };
    uint32_t crc = display_crc(1), other = display_crc(2);
    /* status unreadable: nothing is sent, the marker stays, one log line; the later ticks add nothing */
    hz_reset();
    put_marker(mode_of(15u, 3u, 2u, 0u), crc);
    live_mode(-1, mode_of(11u, 3u, 1u, 1u));
    g_mock_query_hz = -1; g_lg_count = 0;
    for (int i = 0; i < 6; i++) tick[0](1000000ull + 3000000ull * (uint64_t)i);
    ASSERT(g_mock_chg3_calls == 0 && file_exists(LOG_DIR "/hz_live"));
    ASSERT(g_out_hz == 60 && g_lg_count == 1 && strstr(g_last_lg, "unreadable") != NULL);
    /* reads 60: the marker goes, nothing is sent */
    hz_reset();
    put_marker(mode_of(15u, 3u, 2u, 0u), crc);
    for (int i = 0; i < 6; i++) tick[1](1000000ull + 3000000ull * (uint64_t)i);
    ASSERT(g_mock_chg3_calls == 0 && !file_exists(LOG_DIR "/hz_live"));
    /* reads 120: one revert, to the marker's mode of this display, or to the current mode at 60 Hz for a foreign marker */
    for (int k = 2; k < 4; k++) {
        hz_reset();
        put_marker(mode_of(15u, 3u, 2u, 0u), k == 2 ? crc : other);
        live_mode(0, mode_of(11u, 13u, 1u, 1u));
        g_mock_query_hz = 120;
        for (int i = 0; i < 6; i++) tick[k](1000000ull + 3000000ull * (uint64_t)i);
        ASSERT(g_mock_chg3_calls == 1 && g_mock_last_chg3_mode.refresh_rate == 3u);
        ASSERT(g_mock_last_chg3_mode.resolution == (k == 2 ? 15u : 11u));
        ASSERT(g_out_hz == 60 && !file_exists(LOG_DIR "/hz_live"));
    }
    /* no marker (the default 60 Hz player): neither a query nor a switch */
    hz_reset();
    for (int i = 0; i < 6; i++) tick[4](1000000ull + 3000000ull * (uint64_t)i);
    ASSERT(g_mock_chg3_calls == 0 && g_mock_query_calls == 0 && g_mock_getcur_calls == 0 && g_mock_edid_calls == 0);
    return 0;
}
/* HZ-2 b: the launcher, the same: unreadable status -> no switch on any start, the marker unchanged */
static int case_hz2_launcher(void) {
    VoHzLiveFile f0, f1;
    hz_reset();
    put_marker(mode_of(15u, 3u, 2u, 0u), 0x1234u);
    ASSERT(get_marker(&f0));
    live_mode(-1, mode_of(11u, 3u, 1u, 1u));
    for (int start = 0; start < 4; start++) {
        g_mock_getcur_calls = 0;
        launcher_recover_hz_live();
        ASSERT(g_mock_chg3_calls == 0 && get_marker(&f1) && memcmp(&f0, &f1, sizeof(f0)) == 0);
    }
    /* a marker that does not parse (an old dev build): the same three answers */
    FILE *f = fopen(LOG_DIR "/hz_live", "wb");
    ASSERT(f != NULL);
    fwrite("120\n", 1, 4, f); fclose(f);
    launcher_recover_hz_live();
    ASSERT(g_mock_chg3_calls == 0 && file_exists(LOG_DIR "/hz_live"));
    live_mode(0, mode_of(11u, 13u, 1u, 1u));
    g_mock_getcur_calls = 0; g_mock_getcur_post_mode = mode_of(11u, 3u, 1u, 1u);
    launcher_recover_hz_live();
    ASSERT(g_mock_chg3_calls == 1 && g_mock_last_chg3_mode.resolution == 11u && g_mock_last_chg3_mode.refresh_rate == 3u);
    ASSERT(!file_exists(LOG_DIR "/hz_live"));
    return 0;
}

/* HZ-3: one game frame as tick() sees it. paced_own / free_own: the title's own time (us) at the 30 fps pace and when the
   regime or a probe lifts it (a 30 fps title in the band looks faster while paced). Returns the frame's length. */
typedef struct { Hfr60State st; uint32_t ring[3]; } HfrSim;
static uint32_t hfr_frame(HfrSim *s, int ohz, uint32_t paced_own, uint32_t free_own) {
    int lifted = s->st.regime || s->st.probe_rem;
    uint32_t own = lifted ? free_own : paced_own, pace = lifted ? 16683u : 33366u;
    uint32_t dtu = own > pace ? own : pace;
    s->ring[0] = s->ring[1]; s->ring[1] = s->ring[2]; s->ring[2] = dtu;
    hfr60_regime_step(&s->st, ohz, 1, 0, 0, lifted ? 2u : 4u, dtu, med3_u32(s->ring[0], s->ring[1], s->ring[2]), dtu - own);
    return dtu;
}
static void hfr_sim_reset(HfrSim *s) {
    memset(s, 0, sizeof(*s));
    s->ring[0] = s->ring[1] = s->ring[2] = 33366u;
}
static int case_hz3_band_title_probe_count(void) {
    static const uint32_t free_own[4] = { 21500u, 22500u, 23500u, 30000u };   /* the band, and the 4-slow-frames abort */
    for (int k = 0; k < 4; k++) {
        HfrSim s;
        hfr_sim_reset(&s);
        int starts = 0;
        for (int i = 0; i < 1800; i++) {
            uint32_t was = s.st.probe_rem;
            (void)hfr_frame(&s, 120, 19366u, free_own[k]);
            starts += s.st.probe_rem && !was;
            ASSERT(s.st.regime == 0);
        }
        printf("hfr60 30 fps title, %u us unpaced: %d probes in 1800 frames\n", free_own[k], starts);
        ASSERT(starts >= 1 && starts <= 14);
    }
    return 0;
}
static int case_hz3_60fps_title_back_within_5s(void) {
    static const uint32_t free_own[3] = { 22500u, 30000u, 23500u };
    uint64_t worst_us = 0;
    int worst_fr = 0;
    for (int k = 0; k < 3; k++) {
        HfrSim base;
        hfr_sim_reset(&base);
        for (int i = 0; i < 6000; i++) (void)hfr_frame(&base, 120, 19366u, free_own[k]);   /* every probe has failed */
        for (int phase = 0; phase < 1400; phase++) {   /* the title turns to a steady 16.7 ms at every phase of the cycle */
            HfrSim s = base;
            uint64_t t = 0;
            int n = 0;
            while (!s.st.regime && n < 5000) { t += hfr_frame(&s, 120, 16700u, 16700u); n++; }
            if (t > worst_us) worst_us = t;
            if (n > worst_fr) worst_fr = n;
            for (int i = 0; i < 300; i++) (void)hfr_frame(&s, 120, 16700u, 16700u);
            ASSERT(s.st.regime == 1);   /* and it stays there */
            (void)hfr_frame(&base, 120, 19366u, free_own[k]);
        }
    }
    /* after a heavy stretch threw it out of the regime */
    HfrSim s;
    hfr_sim_reset(&s);
    s.st.regime = 1;
    while (s.st.regime) (void)hfr_frame(&s, 120, 29000u, 29000u);
    uint64_t t = 0;
    while (!s.st.regime && t < 60000000ull) t += hfr_frame(&s, 120, 16700u, 16700u);
    if (t > worst_us) worst_us = t;
    printf("hfr60 60 fps title back in the regime: worst %.2f s, %d frames\n", (double)worst_us / 1e6, worst_fr);
    ASSERT(worst_us <= 5000000ull && worst_fr <= 300);
    return 0;
}
static int case_hz3_inert_at_60hz(void) {
    Hfr60State zero;
    memset(&zero, 0, sizeof(zero));
    for (uint32_t own = 8000u; own <= 40000u; own += 500u) {
        HfrSim s;
        hfr_sim_reset(&s);
        for (int i = 0; i < 400; i++) {
            (void)hfr_frame(&s, 60, own, own);
            ASSERT(memcmp(&s.st, &zero, sizeof(zero)) == 0);
        }
        /* a state left from 120 Hz is gone with the first 60 Hz frame */
        for (int i = 0; i < 200; i++) (void)hfr_frame(&s, 120, own, own);
        (void)hfr_frame(&s, 60, own, own);
        ASSERT(memcmp(&s.st, &zero, sizeof(zero)) == 0);
    }
    return 0;
}

/* HZ-4: plugin_load learns "frame above 1080p" from the line the real memo writer wrote on the start before */
static int pro_hi_after_memo(const char *why, uint32_t w, uint32_t h, int neo_then, int neo_now) {
    remove(LOG_DIR "/pro_hi_CUSA00001");
    remove(LOG_DIR "/classic-CUSA00001.auto");
    g_bw = w; g_bh = h; g_is_neo = neo_then;
    if (why) classic_memo_write(why, 0x80000000u);
    g_is_neo = neo_now; g_pro_res_gt1080 = 0;
    plugin_load_pro_hi();
    remove(LOG_DIR "/classic-CUSA00001.auto");
    return g_pro_res_gt1080;
}
static int case_hz4_pro_memo_fallback(void) {
    ASSERT(pro_hi_after_memo("CANVAS RES", 3840u, 2160u, 1, 1) == 1);
    ASSERT(pro_hi_after_memo("CANVAS RES", 2560u, 1440u, 1, 1) == 1);
    ASSERT(pro_hi_after_memo("CANVAS RES", 1920u, 1200u, 1, 1) == 1);
    g_cv_fail_need = 0x12345678u; g_cv_fail_free = 0x12345678u; g_cv_fail_short = 0x12345678u; g_cv_short_10th_mb = 2913u;
    ASSERT(pro_hi_after_memo("CANVAS RES", 3840u, 2160u, 1, 1) == 1);   /* the longest line still fits the buffer */
    g_cv_fail_need = g_cv_fail_free = g_cv_fail_short = 0; g_cv_short_10th_mb = 0;
    ASSERT(pro_hi_after_memo("CANVAS RES", 1280u, 720u, 1, 1) == 0);    /* the same tag, a small frame */
    ASSERT(pro_hi_after_memo("CANVAS RES", 1600u, 900u, 1, 1) == 0);
    ASSERT(pro_hi_after_memo("CANVAS NEO", 3840u, 2160u, 1, 1) == 0);
    ASSERT(pro_hi_after_memo("CANVAS LOWMEM", 3840u, 2160u, 1, 1) == 0);
    ASSERT(pro_hi_after_memo("CANVAS RES", 3840u, 2160u, 0, 1) == 0);   /* written outside Pro mode */
    ASSERT(pro_hi_after_memo("CANVAS RES", 3840u, 2160u, 1, 0) == 0);   /* a base PS4 never looks */
    ASSERT(pro_hi_after_memo(NULL, 3840u, 2160u, 1, 1) == 0);
    g_is_neo = 0;
    return 0;
}

/* HZ-5: FG version L3 -> 2.37 at every point of the two-phase release: one work block, never a second one over it */
static int case_hz5_c236_toggle_while_draining(void) {
    g_is_neo = 0;   /* the tier is base PS4 only */
    for (int wait = 0; wait < 8; wait++) {
        g_canvas_mode = 1; g_cfg.fg_ver = 2; g_mock_gpu_busy = 0; cv_last_used_c236 = 0u;
        g_flex_allocs = g_flex_frees = 0;
        hz_sync_fg_ver();            /* the menu: FG version 2.37 */
        c236_io_tick(); c236_io_tick();
        ASSERT(g_cv_c236 == 1 && !cv_c236_work && !g_flex_allocs);   /* review 4 (7): no frame for the tier, no memory */
        cv_c236_ask = 1u;            /* the first frame it could make: before, the choice alone took the memory */
        cv_fault = 1; c236_io_tick();
        ASSERT(cv_c236_ask == 1u && !g_flex_allocs && g_cv_c236 == 1);   /* the canvas stopped for good: its pool may be on its way back (review 15, 1) */
        cv_fault = 0;
        c236_io_tick();
        ASSERT(!cv_c236_ask);
        ASSERT(g_cv_c236 == 2 && cv_c236_work && g_flex_allocs - g_flex_frees == 1);
        uint8_t *w = cv_c236_work;
        g_cfg.fg_ver = 1; hz_sync_fg_ver();   /* L3; the GPU still holds a frame: phase 1 only, nothing is unmapped */
        g_mock_gpu_busy = 1;
        for (int i = 0; i < wait; i++) c236_io_tick();
        ASSERT(g_flex_frees == 0 && cv_c236_work == w && g_cv_c236 == (wait >= 2 ? 0 : 2));
        g_cfg.fg_ver = 2; hz_sync_fg_ver();   /* back to 2.37 before the release */
        c236_io_tick();
        ASSERT(g_cv_c236 == 2 && cv_c236_work == w);
        ASSERT(g_flex_allocs == 1 && g_flex_frees == 0);
        /* L3 for good: freed once, and only after the GPU let go */
        g_cfg.fg_ver = 1; hz_sync_fg_ver();
        for (int i = 0; i < 6; i++) c236_io_tick();
        ASSERT(g_flex_frees == 0 && cv_c236_work == w && g_cv_c236 == 0);
        g_mock_gpu_busy = 0;
        c236_io_tick();
        ASSERT(g_flex_allocs == 1 && g_flex_frees == 1 && !cv_c236_work && g_cv_c236 == 0);
    }
    /* 2.37, a check of vectors has asked for the work and the vectors are the game's: 5.5 MB go back, and do not come again for a request from before */
    g_cfg.fg_ver = 2; hz_sync_fg_ver(); g_flex_allocs = g_flex_frees = 0; g_mock_gpu_busy = 0;
    cv_c236_ask = 1u; c236_io_tick(); ASSERT(g_cv_c236 == 2 && cv_c236_work);
    cv_c236_ask = 1u; cv_c236_idle = 1;
    for (int i = 0; i < 9; i++) c236_io_tick();
    ASSERT(!cv_c236_work && g_flex_allocs == 1 && g_flex_frees == 1 && g_cv_c236 == 1);
    cv_c236_idle = 0; c236_io_tick(); ASSERT(g_cv_c236 == 2 && cv_c236_work && g_flex_allocs == 2);   /* the vectors are gone: a frame asks */
    cv_c236_idle = 1; for (int i = 0; i < 3; i++) { g_mock_gpu_busy = 1; c236_io_tick(); } cv_c236_idle = 0; c236_io_tick();
    ASSERT(g_cv_c236 == 2 && cv_c236_work && g_flex_frees == 1);                                         /* gone before the GPU let go: it stays */
    g_cfg.fg_ver = 1; hz_sync_fg_ver(); g_mock_gpu_busy = 0; for (int i = 0; i < 6; i++) c236_io_tick();
    /* the canvas: when that is so */
    { uint32_t vec = 2u; g_cv_c236 = 2; cv_c236_prev = 0u;
      for (int i = 0; i < 300; i++) { c236_idle_frame(vec); ASSERT(!cv_c236_idle); }                     /* being checked */
      vec = 1u; for (int i = 0; i < 119; i++) { c236_idle_frame(vec); ASSERT(!cv_c236_idle); } c236_idle_frame(vec); ASSERT(cv_c236_idle);
      c236_idle_frame(0u); ASSERT(!cv_c236_idle); cv_c236_prev = 1u; c236_idle_frame(0u); cv_c236_prev = 0u;
      for (int i = 0; i < 300; i++) { c236_idle_frame(1u); ASSERT(!cv_c236_idle); }                      /* a frame of the tier has run: kept, as ever */
      g_cv_c236 = 0; }
    g_canvas_mode = 0; g_cfg.fg_ver = 0;
    return 0;
}

/* A display that says no is asked once, and the console is left as it was (the black screen of 2026-12-23) */
static int apply(const int32_t *answers, int jb) {
    g_hz_need_full_jb = jb; g_hz_priv_broken = 0; g_hz_priv_lock = 0; g_jb_rc = g_unjb_rc = 0;
    g_out_hz = 60; g_mock_query_hz = 60; g_hz_last_err = 0; g_mock_follow = 0; g_mock_edid_rc = 0; g_mock_edid_serial = 1; g_edid_crc = 0; g_hz_has_saved = 0;
    g_mock_getcur_pre_rc = g_mock_getcur_post_rc = 0; g_mock_getcur_calls = 0; g_mock_chg3_calls = 0; g_mock_chg3_flags[0] = 0; g_mock_jb_calls = 0;
    VoModeHfr c; memset(&c, 0xff, sizeof(c)); c.size = sizeof(c); c.encoding = 1u; c.depth = 24u; c.refresh_rate = 3u; c.resolution = 11u;
    g_mock_getcur_pre_mode = g_mock_getcur_post_mode = c;
    g_mock_chg3_answers = answers;
    int r = hz_apply_mode(13u, 0);
    g_mock_chg3_answers = NULL;
    return r;
}
static int case_no_is_no(void) {
    const int32_t NO = (int32_t)0x809a0005, BUSY = (int32_t)0x809a000b;
    sceKernelUnlink(LOG_DIR "/hz_live");
    { static int32_t a[8]; a[0] = NO; a[1] = BUSY; ASSERT(apply(a, 0) == -1); }                 /* what the display of that evening said */
    ASSERT(!strcmp(g_mock_chg3_flags, "08") && g_hz_last_err == 1 && g_out_hz == 60 && !g_hz_need_full_jb && strstr(g_osd_toast, "REFUSED 120 HZ") && strlen(g_osd_toast) < 32);
    ASSERT(!file_exists(LOG_DIR "/hz_live") && g_mock_jb_calls == 3);                             /* the mode, the EDID, the question */
    { static int32_t a[8]; a[0] = BUSY; ASSERT(apply(a, 0) == -1 && !strcmp(g_mock_chg3_flags, "0")); }
    { static int32_t a[8]; a[0] = -1; ASSERT(apply(a, 0) == -1 && !strcmp(g_mock_chg3_flags, "0")); }
    { static int32_t a[8]; a[0] = NO; g_mock_query_hz = 60; ASSERT(apply(a, 0) == -1 && !strncmp(g_mock_chg3_flags, "08", 2)); }   /* taken, but the output does not follow: taken back */
    ASSERT(strstr(g_mock_chg3_flags, "088a"));
    { static int32_t a[8]; a[0] = a[1] = a[2] = NO; a[3] = BUSY; ASSERT(apply(a, 0) == -1 && !strcmp(g_mock_chg3_flags, "0808") && !g_hz_need_full_jb); }   /* the same answer for want of rights */
    { static int32_t a[8]; a[0] = a[1] = a[2] = a[3] = NO; ASSERT(apply(a, 0) == -1 && !strcmp(g_mock_chg3_flags, "0808")); }
    { static int32_t a[8]; a[0] = a[1] = NO; ASSERT(apply(a, 1) == -1 && !strcmp(g_mock_chg3_flags, "08")); g_hz_need_full_jb = 0; }
    /* refused, and the output cannot be read any more: nothing was changed, so nothing is taken back */
    { static int32_t a[8]; a[0] = NO; a[1] = BUSY; g_mock_blind_after = 1; int r = apply(a, 0); g_mock_blind_after = 0; ASSERT(r == -1 && !strcmp(g_mock_chg3_flags, "08")); }
    return 0;
}
/* a game that crashes inside the change is not put through it again at every start */
static void fresh(void);
static int case_a_crash_in_the_change(void) {
    static const char *const rep[2] = { LOG_DIR "/crash-CUSA00001.txt", LOG_DIR "/crash-CUSA00001.prev.txt" };
#define CLEAN() (sceKernelUnlink(LOG_DIR "/hz_try"), sceKernelUnlink(rep[0]), sceKernelUnlink(rep[1]), sceKernelUnlink(LOG_DIR "/hz_died-CUSA00001"))
#define TICK1() hz_io_tick_5(g_mock_now)
    sceKernelUnlink(LOG_DIR "/hz_confirmed.ini"); CLEAN(); fresh(); hz_init_edid(); hz_confirm_save(g_edid_crc, 120);
    for (int prev = 0; prev < 2; prev++) for (int d = -1; d <= 5; d++) {   /* the report: d s after the mark, where frame 120 has left it */
        CLEAN(); fresh(); TICK1(); ASSERT(g_out_hz == 120 && file_exists(LOG_DIR "/hz_try"));
        put(0, LOG_DIR "/hz_try", 1000); put(1, rep[prev], 1000 + d);
        fresh(); TICK1();
        const int in = d >= 0 && d <= 3;
        ASSERT(in == !g_mock_chg3_flags[0] && in == file_exists(LOG_DIR "/hz_died-CUSA00001"));
        if (!in) continue;
        ASSERT(g_out_hz == 60 && !strcmp(g_osd_toast, "120 HZ CRASHED: PICK IT IN MENU") && strlen(g_osd_toast) < 32);
        for (int i = 0; i < 3; i++) { sceKernelUnlink(rep[prev]); fresh(); TICK1(); ASSERT(!g_mock_chg3_flags[0]); }     /* the good starts since do not bring it back */
        strcpy(g_title_id, "CUSA00002"); fresh(); TICK1(); ASSERT(g_out_hz == 120); strcpy(g_title_id, "CUSA00001");      /* another game has nothing to do with it */
        g_mock_now += 11000000ull; g_flips += 60; TICK1(); fresh(); TICK1(); ASSERT(!g_mock_chg3_flags[0]);                /* nor does its good end clear this one */
        fresh(); g_hz_apply_req = HZ_ASKED; TICK1(); ASSERT(g_out_hz == 120 && !file_exists(LOG_DIR "/hz_died-CUSA00001"));   /* the player asks */
        g_hz_confirm_until = 0; g_mock_now += 11000000ull; g_flips += 60; TICK1(); fresh(); TICK1(); ASSERT(g_out_hz == 120);
        CLEAN(); fresh(); TICK1(); put(0, LOG_DIR "/hz_try", 1000); put(1, rep[prev], 1000 + d); fresh(); TICK1(); ASSERT(!g_mock_chg3_flags[0]);
        sceKernelUnlink(LOG_DIR "/hz_died-CUSA00001"); put(0, LOG_DIR "/hz_try", 1000); put(1, rep[1], 1000 + d);   /* RETRY: the note goes, the report is kept as .prev */
        fresh(); TICK1(); ASSERT(g_out_hz == 120);
        { FILE *f = fopen(LOG_DIR "/hz_died-CUSA00001", "wb"); fputs("crashed 1 s into the change to 120 Hz v=9.8\n", f); fclose(f); }
        put(0, LOG_DIR "/hz_try", 2000);   /* the mark of the start before, long after that report */
        fresh(); TICK1(); ASSERT(g_out_hz == 120);                                                                       /* another version tries again */
    }
    /* the game that crashed is not the next one that asks: its note is written before the mark of this one takes the place of its mark */
    CLEAN(); fresh(); TICK1(); put(0, LOG_DIR "/hz_try", 1000); put(1, rep[0], 1001);
    strcpy(g_title_id, "CUSA00002"); fresh(); TICK1(); ASSERT(g_out_hz == 120 && file_exists(LOG_DIR "/hz_died-CUSA00001") && !file_exists(LOG_DIR "/hz_died-CUSA00002"));
    strcpy(g_title_id, "CUSA00001"); fresh(); TICK1(); ASSERT(!g_mock_chg3_flags[0] && !strcmp(g_osd_toast, "120 HZ CRASHED: PICK IT IN MENU"));
    /* a report of another game's crash, or the mark of another game, is not ours */
    CLEAN(); strcpy(g_title_id, "CUSA00002"); fresh(); TICK1(); strcpy(g_title_id, "CUSA00001"); put(0, LOG_DIR "/hz_try", 1000); put(1, rep[0], 1001); fresh(); TICK1(); ASSERT(g_out_hz == 120);
    CLEAN(); memset(g_mock_mtime, 0, sizeof(g_mock_mtime)); sceKernelUnlink(LOG_DIR "/hz_confirmed.ini");
    return 0;
}
/* what a start asks, and what the player asks in the menu */
static void fresh(void) {
    g_cfg.target_hz = 120; g_hz_last_err = 0; g_hz_confirm_until = 0; g_mock_follow = 1; g_mock_chg3_rc = 0; g_mock_chg3_answers = NULL; g_hz_try_t = 0;
    g_hz_need_full_jb = 0; g_hz_priv_broken = 0; g_jb_rc = g_unjb_rc = 0; g_out_hz = 60; g_mock_query_hz = 60; g_mock_edid_rc = 0; g_mock_edid_serial = 1; g_edid_crc = 0;
    g_mock_chg3_flags[0] = 0; g_mock_edid_calls = 0; g_hz_apply_req = 1; g_osd_toast[0] = 0; g_mock_now += 100000000ull;
}
static int case_a_start_asks_only_what_it_knows(void) {
    sceKernelUnlink(LOG_DIR "/hz_confirmed.ini"); sceKernelUnlink(LOG_DIR "/hz_live"); sceKernelUnlink(LOG_DIR "/hz_try");
#define TICK() hz_io_tick_5(g_mock_now)
    /* kept nowhere: said, and nothing is asked of the system for it, neither the display's name nor credentials (a console that went off, 2026-12-25) */
    g_mock_jb_calls = 0; fresh(); for (int i = 0; i < 20; i++) { TICK(); g_mock_now += 1000000ull; }
    ASSERT(!g_mock_chg3_flags[0] && g_out_hz == 60 && g_hz_last_err == HZ_NOT_HERE && !g_hz_apply_req && !strcmp(g_osd_toast, "120 HZ: PICK IT IN GAME MENU"));
    ASSERT(!g_mock_edid_calls && !g_mock_jb_calls);
    hz_confirm_save(0xcafebabeu, 100); fresh(); TICK(); ASSERT(!g_mock_edid_calls && !g_mock_jb_calls);        /* another rate */
    hz_confirm_save(0xcafebabeu, 120); fresh(); TICK();                                    /* on another display: this one is asked, and it is not the one */
    ASSERT(!g_mock_chg3_flags[0] && g_out_hz == 60 && g_hz_last_err == HZ_NOT_HERE && !strcmp(g_osd_toast, "NEW DISPLAY: NOT 120 HZ YET") && g_mock_edid_calls);
    sceKernelUnlink(LOG_DIR "/hz_confirmed.ini"); fresh(); TICK();
    g_hz_apply_req = 1; TICK(); ASSERT(!g_mock_chg3_flags[0]);                          /* another row */
    g_hz_apply_req = HZ_ASKED | 1; TICK(); ASSERT(!strcmp(g_mock_chg3_flags, "0") && g_out_hz == 120 && g_hz_confirm_until && !g_hz_last_err);   /* the player: asked, with the question */
    const uint32_t crc = g_edid_crc; g_hz_confirm_until = 0; hz_confirm_save(crc, 120);
    ASSERT(file_exists(LOG_DIR "/hz_try")); g_mock_now += 9900000ull; g_flips += 1000; TICK(); ASSERT(file_exists(LOG_DIR "/hz_try"));
    g_mock_now += 200000ull; TICK(); ASSERT(!file_exists(LOG_DIR "/hz_try") && !g_hz_try_t);   /* outlived */
    fresh(); TICK(); ASSERT(!strcmp(g_mock_chg3_flags, "0") && g_out_hz == 120 && !g_hz_confirm_until);       /* known: at once, no question */
    g_mock_now += 60000000ull; TICK(); ASSERT(file_exists(LOG_DIR "/hz_try"));            /* a minute, but no frames */
    ASSERT(g_mock_synced && g_mock_chg3_synced == g_mock_synced);                         /* the mark was on the disk before the display was asked */
    /* the game was closed then, or ended by itself: the console went on, so the rate is asked for again at every start */
    for (int i = 0; i < 5; i++) { fresh(); g_mock_now += 3000000ull; TICK(); ASSERT(!strcmp(g_mock_chg3_flags, "0") && g_out_hz == 120 && !g_hz_last_err && file_exists(LOG_DIR "/hz_try")); }
    /* the console stood still and was started again: one start at 60 Hz, said; the one after it asks */
#define REBOOT() (g_mock_root = ((0xffff0000ull | ((g_mock_root >> 32) * 40503u + 1u & 0x7fffu)) << 32) + 0x5f8a5638u)
    REBOOT(); fresh(); TICK(); ASSERT(!g_mock_chg3_flags[0] && g_hz_last_err == HZ_NOT_HERE && !strcmp(g_osd_toast, "120 HZ FAILED: 60 HZ THIS TIME"));
    g_hz_apply_req = 1; TICK(); ASSERT(!g_mock_chg3_flags[0]);                            /* not in the same start */
    fresh(); TICK(); ASSERT(!strcmp(g_mock_chg3_flags, "0") && g_out_hz == 120);
    for (int i = 0; i < 3; i++) { fresh(); TICK(); ASSERT(g_out_hz == 120); }             /* closed early once more: still no second time */
    g_mock_now += 11000000ull; g_flips += 60; TICK(); ASSERT(!file_exists(LOG_DIR "/hz_try"));   /* outlived: the account is clear */
    fresh(); TICK(); REBOOT(); fresh(); TICK(); ASSERT(!g_mock_chg3_flags[0] && !strcmp(g_osd_toast, "120 HZ FAILED: 60 HZ THIS TIME"));
    fresh(); g_mock_edid_serial = 7; hz_init_edid(); hz_confirm_save(g_edid_crc, 120); g_hz_apply_req = 0;   /* (known below) */
    fresh(); TICK(); ASSERT(g_out_hz == 120); REBOOT();                                   /* and it stood still again: twice in a row */
    for (int i = 0; i < 4; i++) { fresh(); TICK(); ASSERT(!g_mock_chg3_flags[0] && !strcmp(g_osd_toast, "120 HZ FAILED TWICE: SEE MENU") && strlen(g_osd_toast) < 32); if (i & 1) REBOOT(); }
    fresh(); g_hz_apply_req = HZ_ASKED; TICK(); ASSERT(!strcmp(g_mock_chg3_flags, "0") && g_out_hz == 120);   /* the player may try */
    fresh(); TICK(); ASSERT(!g_mock_chg3_flags[0]);                                       /* closed too early to tell: it stays at that */
    fresh(); g_hz_apply_req = HZ_ASKED; TICK(); g_mock_now += 11000000ull; g_flips += 60; TICK(); ASSERT(!file_exists(LOG_DIR "/hz_try"));
    fresh(); TICK(); ASSERT(g_out_hz == 120);                                             /* outlived: as before */
    g_mock_root = (g_mock_root >> 32 << 32) + 0x0429eee8u; fresh(); TICK(); ASSERT(g_out_hz == 120);          /* another node of the same kernel, whatever the clock says or how long it rested */
    /* the same run of the console has two numbers, 2 apart: closed early, not a console that stood still */
    for (int i = 0; i < 6; i++) { g_mock_root ^= 2ull << 32; fresh(); TICK(); ASSERT(g_out_hz == 120 && !g_hz_last_err); }
    /* nobody can tell which run of the console it is: closed, so it is asked for; what is known of before still counts */
    static const uint64_t dark[] = { 0, 0xffffffff82201f00ull, 0x0000000812340000ull };
    for (int i = 0; i < 3; i++) { const uint64_t keep = g_mock_root; g_hz_kern = 0; g_mock_root = dark[i]; fresh(); TICK(); ASSERT(g_out_hz == 120 && !g_hz_last_err && !g_hz_kern); g_mock_root = keep; REBOOT(); fresh(); TICK(); ASSERT(g_out_hz == 120); }
    g_hz_kern = 0; g_mock_root = 0; fresh(); TICK(); ASSERT(g_out_hz == 120); g_mock_root = 0xffffa5cc0429eee8ull;
    /* taken back in the game, with circle or by the end of the 15 s: the console is alive, so nothing is left */
    for (int how = 0; how < 2; how++) {
        fresh(); g_hz_apply_req = HZ_ASKED; g_mock_edid_serial = 5; TICK(); ASSERT(g_out_hz == 120 && g_hz_confirm_until && file_exists(LOG_DIR "/hz_try"));
        g_mock_now += 3000000ull; if (how) hz_confirm_timeout_io(g_mock_now); else { g_hz_confirm_until = 0; g_cfg.target_hz = 60; g_hz_apply_req = 1; TICK(); }
        ASSERT(g_out_hz == 60 && !file_exists(LOG_DIR "/hz_try") && !g_hz_try_t);
    }
    fresh(); TICK(); ASSERT(file_exists(LOG_DIR "/hz_try"));
    REBOOT(); fresh(); g_mock_edid_serial = 7; TICK(); ASSERT(!strcmp(g_mock_chg3_flags, "0") && g_out_hz == 120);   /* another display has nothing to do with it */
    { FILE *f = fopen(LOG_DIR "/hz_try", "wb"); fprintf(f, "%08x:120\n", (unsigned)crc); fclose(f); } fresh(); TICK(); ASSERT(g_out_hz == 120);   /* the mark of the build before */
    g_mock_now += 11000000ull; g_flips += 60; TICK(); ASSERT(!file_exists(LOG_DIR "/hz_try"));
    /* the display was changed while the game ran: it is the one of now that counts */
    fresh(); TICK(); ASSERT(g_out_hz == 120); g_cfg.target_hz = 60; g_hz_apply_req = 1; TICK(); ASSERT(g_out_hz == 60);
    g_mock_chg3_flags[0] = 0; g_mock_edid_serial = 9; g_cfg.target_hz = 120; g_hz_apply_req = 1; TICK(); ASSERT(!g_mock_chg3_flags[0] && g_hz_last_err == HZ_NOT_HERE);
    /* it does not tell what it is at first (seen on a console at 5 s, and it answered later): looked at again for 10 s, nothing asked meanwhile */
    sceKernelUnlink(LOG_DIR "/hz_try"); fresh(); g_mock_edid_rc = -1;
    for (int i = 0; i < 40; i++) { TICK(); g_mock_now += 100000ull; } ASSERT(!g_mock_chg3_flags[0] && g_hz_apply_req && !g_hz_last_err && g_mock_edid_calls <= 10);   /* 4 s, two reads each */
    g_mock_edid_rc = 0; g_mock_now += 1000000ull; TICK(); ASSERT(g_out_hz == 120 && !g_hz_confirm_until && !g_hz_apply_req);
    sceKernelUnlink(LOG_DIR "/hz_try"); fresh(); g_mock_edid_rc = -1;
    for (int i = 0; i < 200; i++) { TICK(); g_mock_now += 100000ull; } ASSERT(!g_mock_chg3_flags[0] && g_hz_last_err == HZ_NOT_HERE && !strcmp(g_osd_toast, "UNKNOWN DISPLAY: NOT 120 HZ") && strlen(g_osd_toast) < 32);
    /* the cable is put in, or the television switched on, minutes later: it is still looked for, seldom, and not for ever */
    g_osd_toast[0] = 0; g_mock_edid_calls = 0;
    for (int i = 0; i < 180; i++) { TICK(); g_mock_now += 1000000ull; } ASSERT(!g_mock_chg3_flags[0] && !g_osd_toast[0] && g_mock_edid_calls >= 10 && g_mock_edid_calls <= 14);
    g_mock_edid_rc = 0; for (int i = 0; i < 31; i++) { TICK(); g_mock_now += 1000000ull; } ASSERT(g_out_hz == 120 && !g_hz_confirm_until && !g_hz_last_err && !g_hz_apply_req);
    sceKernelUnlink(LOG_DIR "/hz_try"); fresh(); g_mock_edid_rc = -1;
    for (int i = 0; i < 900; i++) { TICK(); g_mock_now += 1000000ull; } ASSERT(!g_hz_apply_req && g_hz_last_err == HZ_NOT_HERE && !g_mock_chg3_flags[0]); g_mock_edid_calls = 0;
    g_hz_apply_req = 1; TICK(); ASSERT(!g_mock_edid_calls);
    g_mock_edid_rc = 0; g_hz_has_saved = 0;
    /* the player does not wait for the next look, and what he then says counts at once */
    sceKernelUnlink(LOG_DIR "/hz_try"); fresh(); g_mock_edid_rc = -1; for (int i = 0; i < 13; i++) { TICK(); g_mock_now += 1000000ull; } ASSERT(g_hz_last_err == HZ_NOT_HERE && g_hz_apply_req);
    g_hz_apply_req |= HZ_ASKED; TICK(); ASSERT(g_out_hz == 120 && g_hz_confirm_until); g_cfg.target_hz = 60; g_hz_apply_req = 1; TICK(); ASSERT(g_out_hz == 60);
    g_mock_edid_rc = 0; g_hz_has_saved = 0; g_hz_confirm_until = 0;
    /* kept by hand while the display had no name yet (seen on a console: confirm=1 edid=00000000): noted when it has one, so the next start knows it */
    sceKernelUnlink(LOG_DIR "/hz_try"); sceKernelUnlink(LOG_DIR "/hz_confirmed.ini"); fresh(); g_mock_edid_rc = -1; g_hz_apply_req = HZ_ASKED; TICK();
    ASSERT(g_out_hz == 120 && g_hz_confirm_until && !g_edid_crc); hz_confirm_accept(g_mock_now); ASSERT(g_hz_confirm_until); g_mock_now += 1600000ull; hz_confirm_accept(g_mock_now); TICK(); ASSERT(!hz_is_confirmed(crc, 120));
    for (int i = 0; i < 5; i++) { g_mock_now += 1000000ull; TICK(); } g_mock_edid_calls = 0; TICK(); ASSERT(!g_mock_edid_calls && g_hz_confirm_save_req == 120);   /* once a second */
    g_mock_edid_rc = 0; g_mock_now += 1000000ull; TICK(); ASSERT(hz_is_confirmed(crc, 120) && !g_hz_confirm_save_req && g_out_hz == 120);
    fresh(); TICK(); ASSERT(g_out_hz == 120 && !g_hz_confirm_until);
    sceKernelUnlink(LOG_DIR "/hz_confirmed.ini"); fresh(); g_mock_edid_rc = -1; g_hz_apply_req = HZ_ASKED; TICK(); g_mock_now += 1600000ull; hz_confirm_accept(g_mock_now);
    for (int i = 0; i < 100; i++) { g_mock_now += 1000000ull; TICK(); } ASSERT(!g_hz_confirm_save_req);                  /* it never says: not for ever */
    g_mock_edid_rc = 0; hz_confirm_save(crc, 120); g_hz_has_saved = 0;
    /* PS and back while the question is open: the console went to 60 by itself, then X (console 3d014caf). Nothing is kept, on either way to the disk */
    for (int save = 0; save < 2; save++) {
        sceKernelUnlink(LOG_DIR "/hz_try"); sceKernelUnlink(LOG_DIR "/hz_confirmed.ini"); sceKernelUnlink(LOG_DIR "/config-CUSA00001.ini");
        fresh(); g_hz_apply_req = HZ_ASKED; TICK(); ASSERT(g_out_hz == 120 && g_hz_confirm_until);
        g_mock_query_hz = 60; g_mock_now += 5000000ull; TICK(); ASSERT(g_hz_confirm_until);
        hz_confirm_accept(g_mock_now); if (save) cfg_save_game_ini(); else TICK();
        ASSERT(!hz_is_confirmed(crc, 120) && !g_hz_confirm_save_req && g_out_hz == 60 && g_cfg.target_hz == 60 && g_cfg_save_req);
        cfg_save_game_ini(); { char b[2048] = {0}; FILE *f = fopen(LOG_DIR "/config-CUSA00001.ini", "rb"); ASSERT(f); (void)!fread(b, 1, sizeof(b) - 1, f); fclose(f); ASSERT(strstr(b, "target_hz = 60")); }
        /* asked again, and the display stays with it: kept */
        g_cfg.target_hz = 120; g_hz_apply_req = HZ_ASKED; g_mock_now += 1000000ull; TICK(); ASSERT(g_out_hz == 120 && g_hz_confirm_until);
        g_mock_now += 5000000ull; hz_confirm_accept(g_mock_now); TICK(); ASSERT(hz_is_confirmed(crc, 120) && g_out_hz == 120);
    }
    g_cfg_save_req = 0;
    /* nothing can be read from the output: nothing is asked, not even the EDID, until it can */
    sceKernelUnlink(LOG_DIR "/hz_try"); fresh(); g_mock_query_hz = -1; g_mock_getcur_calls = 0;
    for (int i = 0; i < 100; i++) { g_mock_now += 100000ull; TICK(); }
    ASSERT(!g_mock_chg3_flags[0] && !g_mock_edid_calls && !g_mock_getcur_calls && g_hz_apply_req);
    g_mock_query_hz = 60; g_mock_now += 600000ull; TICK(); ASSERT(g_out_hz == 120 && !g_hz_apply_req);
    /* back to 60 is always asked for */
    g_cfg.target_hz = 60; g_mock_query_hz = -1; g_hz_apply_req = 1; g_mock_chg3_flags[0] = 0; TICK(); ASSERT(g_mock_chg3_flags[0] == '8');
    /* refused: other rows and hot reloads leave the display alone, the player may ask again */
    sceKernelUnlink(LOG_DIR "/hz_try"); fresh(); g_mock_follow = 0; g_mock_chg3_rc = (int32_t)0x809a000b; TICK(); ASSERT(!strcmp(g_mock_chg3_flags, "0") && g_hz_last_err == 1);
    for (int i = 0; i < 5; i++) { g_hz_apply_req = 1; TICK(); } ASSERT(!strcmp(g_mock_chg3_flags, "0"));
    g_hz_apply_req = HZ_ASKED; TICK(); ASSERT(!strcmp(g_mock_chg3_flags, "00"));
    sceKernelUnlink(LOG_DIR "/hz_try"); g_hz_try_t = 0; g_mock_chg3_rc = 0; g_mock_query_hz = 60; g_out_hz = 60; g_cfg.target_hz = 60;
    return 0;
}

int main(void) {
    static const struct { const char *name; int (*fn)(void); } cases[] = {
        { "core", case_core },
        { "hz1_live_mode_wins", case_hz1_live_mode_wins },
        { "hz1_marker_same_display", case_hz1_marker_same_display },
        { "hz1_foreign_marker_ignored", case_hz1_foreign_marker_ignored },
        { "hz1_timeout_revert_and_marker", case_hz1_timeout_revert_and_marker },
        { "hz2_plugin_stale_marker", case_hz2_plugin_stale_marker },
        { "hz2_launcher", case_hz2_launcher },
        { "hz3_band_title_probe_count", case_hz3_band_title_probe_count },
        { "hz3_60fps_title_back_within_5s", case_hz3_60fps_title_back_within_5s },
        { "hz3_inert_at_60hz", case_hz3_inert_at_60hz },
        { "hz4_pro_memo_fallback", case_hz4_pro_memo_fallback },
        { "hz5_c236_toggle_while_draining", case_hz5_c236_toggle_while_draining },
        { "no_is_no", case_no_is_no },
        { "a_start_asks_only_what_it_knows", case_a_start_asks_only_what_it_knows },
        { "a_crash_in_the_change", case_a_crash_in_the_change },
    };
    int bad = 0;
    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        int r = cases[i].fn();
        printf("%s %s\n", r ? "FAIL" : "ok  ", cases[i].name);
        bad += r != 0;
    }
    if (bad) return 1;
    printf("test_hz_safety: PASS\n");
    return 0;
}
'''

c_file = OUT / "test_hz_safety.c"
bc_file = OUT / "test_hz_safety.bc"
c_file.write_text(TEST_C, encoding="utf-8", newline="\n")
subprocess.run([
    str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-fno-builtin",
    "-D_CRT_SECURE_NO_WARNINGS",
    "-I", str(ROOT / "overlay"), "-emit-llvm", "-c", str(c_file), "-o", str(bc_file)
], check=True)
r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc_file)], capture_output=True, text=True, cwd=OUT)
print(r.stdout.strip())
if r.stderr:
    print(r.stderr.strip())
if r.returncode != 0:
    sys.exit(r.returncode)

# Static wiring assertions against real source files
assert '#include "vo_mode_hfr.h"' in MAIN_C
assert '#include "../../overlay/vo_mode_hfr.h"' in LMAIN_C
assert "never see a root change" not in MAIN_C
assert "struct { uint32_t size, pad; uint64_t f[12]; }" not in LMAIN_C
assert "s_hz_rev_retries < 2" in MAIN_C
assert "hz monitor: HDMI output changed externally" in MAIN_C
assert "if (rc1 == 0 && grc2 == 0 && after_hz > 0 && after_hz <= 60)" in LMAIN_C
assert "blind_tries" not in LMAIN_C and "blind_tries" not in MAIN_C   # no blind mode switch left to count
assert "g_hz_priv_broken" in fn_hz_apply

# 60 Hz x2 pacing == beta21 (P1-6) and the governor's refresh class (P1-7)
PACE_H = (ROOT / "classic" / "source" / "pace_policy.h").read_text(encoding="utf-8").replace("\r\n", "\n")
CV_H = (ROOT / "classic" / "source" / "canvas_live.h").read_text(encoding="utf-8").replace("\r\n", "\n")
assert "q8 >= (10000ull << 8)" in PACE_H and "hz10 >= 800u" in PACE_H
assert "vb_period_q8_from_window_hfr" in PACE_H and "vb_period_q8_from_hz10_hfr" in PACE_H
assert "int64_t clamp_q8 = (ohz >= 100) ? 64 : 32;" in MAIN_C
assert "(!hfr_p && nvb <= 2u)" in MAIN_C and "(pace_pcopy() ? 5u : (pace_pre ? 3u : 4u))" in MAIN_C
assert "cv_gov_last_vb_us = 60u" in CV_H
assert "uint32_t vb_cls = vb_us < 9200u ? 120u : (vb_us < 12500u ? 100u : 60u);" in CV_H
# 1 us of PLL jitter stays in the same refresh class
_vb_cls = lambda u: 120 if u < 9200 else (100 if u < 12500 else 60)
assert _vb_cls(16683) == _vb_cls(16684) == 60
assert _vb_cls(10000) == _vb_cls(10001) == 100
assert _vb_cls(8341) == _vb_cls(8342) == 120
print("test_hz_safety static wiring: PASS")
