#!/usr/bin/env python3
"""Host tests for HDMI mode safety (overlay/vo_mode_hfr.h, hz_live recovery, privilege lockout)."""
import json
import pathlib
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


fn_priv_enter = extract_func(MAIN_C, "static int hz_priv_enter(")
fn_priv_leave = extract_func(MAIN_C, "static void hz_priv_leave(")
fn_is_conf = extract_func(MAIN_C, "static int hz_is_confirmed(")
fn_conf_save = extract_func(MAIN_C, "static void hz_confirm_save(")
fn_flush_conf = extract_func(MAIN_C, "static void hz_flush_confirm_save_io(")
fn_conf_acc = extract_func(MAIN_C, "static void hz_confirm_accept(")
fn_cfg_save = extract_func(MAIN_C, "static void cfg_save_game_ini(")
hfr60_core = MAIN_C[MAIN_C.index("/* hfr60 regime core */"):MAIN_C.index("/* end hfr60 regime core */")]

TMP_LOG_DIR = (OUT / "tmp_bb_probe").resolve()
if TMP_LOG_DIR.exists():
    for _p in TMP_LOG_DIR.glob("*"):
        _p.unlink()
TMP_LOG_DIR.mkdir(parents=True, exist_ok=True)
TMP_LOG_DIR_C = str(TMP_LOG_DIR).replace("\\", "/")

TEST_C = r'''
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdarg.h>
#include <fcntl.h>
#include <io.h>
#include "vo_mode_hfr.h"

#define ASSERT(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
#define LOG_DIR "''' + TMP_LOG_DIR_C + r'''"

struct jailbreak_backup {
    uint64_t cr_paid;
    uint64_t cr_caps[2];
    int tag;
};

static volatile int g_hz_priv_lock = 0;
static volatile int g_hz_priv_broken = 0;
static volatile int g_hz_in_priv = 0;
static int g_jb_rc = 0;
static int g_unjb_rc = 0;
static int g_unjb_calls = 0;
static int g_lg_count = 0;
static int g_stage_count = 0;
static char g_last_lg[256];

static volatile int g_out_hz = 60;
static volatile int g_hz_confirm_save_req = 0;
static volatile int g_cfg_save_req = 0;
static volatile uint32_t g_edid_crc = 0;
static volatile uint64_t g_hz_confirm_until = 0;
static int g_hz_confirm_sec_shown = -1;
static char g_osd_toast[64];
static uint64_t g_osd_toast_until = 0;
static char g_title_id[16] = "CUSA00001";
static int g_reg_deferred = 0, g_user_reg_mode = 0, g_user_shave_mode = 0;
static int g_tile_override = -1, g_beta_ini_set = 0, g_post_budget = 0, g_late_tail = 0, g_fade_hi = 0;
static uint32_t g_last_disk_hash = 0;

typedef struct {
    int framegen, mode, preset, sharpness, upscale, upscale_factor, present_copy, two_buffer;
    int manual_mode, pace_order, shave_mode, reg_mode, post_mid, hud_protect, game_vectors;
    int fps_lock, force_fg, below30, shallow_queue, menu_hold_ms, menu_opacity, overlay;
    uint32_t menu_combo;
    int pro_try, fg_path, fg_ver, target_hz, fg_mult, cv_gv, overlay_only, audio_fix_ini, audio_fix;
} fg_config_t;
static fg_config_t g_cfg;

static void sceKernelUsleep(unsigned us) { (void)us; }
static uint64_t sceKernelGetProcessTime(void) { return 1000000ull; }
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
static int sceKernelClose(int fd) { return _close(fd); }
static int sceKernelUnlink(const char *p) { return remove(p); }
static uint32_t menu_combo_sanitize(uint32_t c) { return c ? c : 6u; }
static int forcefg_player_lock(void) { return g_cfg.fps_lock; }
static void cfg_reload_from_disk(int force) { (void)force; }

static int sys_sdk_jailbreak(struct jailbreak_backup *b) {
    if (g_jb_rc != 0) return g_jb_rc;
    b->cr_paid = 0x1234ULL;
    b->cr_caps[0] = 0;
    b->cr_caps[1] = 0;
    b->tag = 42;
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

''' + fn_priv_enter + "\n" + fn_priv_leave + "\n" + fn_is_conf + "\n" + fn_conf_save + "\n" + fn_flush_conf + "\n" + fn_conf_acc + "\n" + fn_cfg_save + "\n" + hfr60_core + r'''

static int sim_launcher_recover(const VoHzLiveFile *file_in, int have_file,
                                int32_t pre_grc, const VoModeHfr *pre_cur,
                                int32_t chg_rc, int32_t post_grc, const VoModeHfr *post_cur,
                                int *chg_calls_out, VoModeHfr *sent_rev_out)
{
    int marker_exists = 1;
    *chg_calls_out = 0;
    const VoModeHfr *saved_ptr = (have_file && file_in->has_saved && vo_mode_valid(&file_in->saved_mode)) ? &file_in->saved_mode : NULL;
    int cur_hz = (pre_grc == 0) ? vo_hz_from_code(pre_cur->refresh_rate) : -1;
    if (cur_hz > 0 && cur_hz <= 60) {
        marker_exists = 0;
    } else {
        VoModeHfr rev;
        vo_mode_build_revert60(&rev, saved_ptr, (pre_grc == 0 && vo_mode_valid(pre_cur)) ? pre_cur : NULL);
        *sent_rev_out = rev;
        (*chg_calls_out)++;
        int after_hz = (post_grc == 0) ? vo_hz_from_code(post_cur->refresh_rate) : -1;
        if (chg_rc == 0 && post_grc == 0 && after_hz > 0 && after_hz <= 60)
            marker_exists = 0;
    }
    return marker_exists;
}

int main(void) {
    /* 1. Shared ABI layout checks */
    ASSERT(sizeof(VoModeHfr) == 32);
    ASSERT(offsetof(VoModeHfr, encoding) == 4);
    ASSERT(offsetof(VoModeHfr, depth) == 7);
    ASSERT(offsetof(VoModeHfr, refresh_rate) == 8);
    ASSERT(offsetof(VoModeHfr, resolution) == 16);
    ASSERT(sizeof(VoHzLiveFile) == 48);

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

    /* Fallback only when both saved and cur are invalid */
    vo_mode_build_revert60(&rev, NULL, NULL);
    ASSERT(rev.size == 32 && rev.resolution == 11u && rev.refresh_rate == 3u && rev.encoding == 1u && rev.depth == 24u);

    /* 4. VoHzLiveFile round-trip & corruption rejection */
    VoHzLiveFile hlf, parsed;
    vo_hz_live_fill(&hlf, 120, &saved4k, 1);
    ASSERT(vo_hz_live_parse(&hlf, sizeof(hlf), &parsed) == 1);
    ASSERT(parsed.active_hz == 120 && parsed.has_saved == 1 && parsed.saved_mode.resolution == 15u);
    ASSERT(vo_hz_live_parse("120\n", 4, &parsed) == 0);
    hlf.magic ^= 1u;
    ASSERT(vo_hz_live_parse(&hlf, sizeof(hlf), &parsed) == 0);

    /* 5. Launcher recovery: already 60 Hz -> 0 mode switches, marker removed */
    VoModeHfr cur60 = cur720; cur60.refresh_rate = 3u;
    VoModeHfr sent; int chg_calls = 0;
    ASSERT(sim_launcher_recover(NULL, 0, 0, &cur60, 0, 0, &cur60, &chg_calls, &sent) == 0);
    ASSERT(chg_calls == 0);

    /* 6. Launcher recovery: ChangeOutputMode3 fails -> marker KEPT */
    vo_hz_live_fill(&hlf, 120, &saved4k, 1);
    ASSERT(sim_launcher_recover(&hlf, 1, 0, &cur720, -1, 0, &cur720, &chg_calls, &sent) == 1);
    ASSERT(chg_calls == 1 && sent.resolution == 15u && sent.refresh_rate == 3u);

    /* 7. Launcher recovery: post-query fails (-1) -> marker KEPT */
    ASSERT(sim_launcher_recover(&hlf, 1, 0, &cur720, 0, -1, &cur60, &chg_calls, &sent) == 1);

    /* 8. Launcher recovery: post-query still 120 Hz -> marker KEPT */
    ASSERT(sim_launcher_recover(&hlf, 1, 0, &cur720, 0, 0, &cur720, &chg_calls, &sent) == 1);

    /* 9. Launcher recovery: succeeds and post-query confirms 60 Hz -> marker removed */
    ASSERT(sim_launcher_recover(&hlf, 1, 0, &cur720, 0, 0, &cur60, &chg_calls, &sent) == 0);
    ASSERT(chg_calls == 1 && sent.resolution == 15u && sent.refresh_rate == 3u);

    /* 10. Privilege window restore failure logs error and locks out further switches */
    struct jailbreak_backup jb;
    g_hz_priv_broken = 0; g_unjb_rc = -5; g_unjb_calls = 0; g_lg_count = 0; g_stage_count = 0;
    ASSERT(hz_priv_enter(&jb, 0) == 1);
    hz_priv_leave(&jb, 1);
    ASSERT(g_hz_priv_broken == 1 && g_hz_in_priv == 0 && g_hz_priv_lock == 0);
    ASSERT(g_lg_count == 1 && g_stage_count == 1 && strstr(g_last_lg, "restore failed") != NULL);
    ASSERT(hz_priv_enter(&jb, 0) == 0);
    ASSERT(hz_priv_enter(&jb, 1) == 0);

    /* 11. First 120 Hz confirmation writes target_hz = 120 and atomic hz_confirmed.ini (P0-3 / D15) */
    remove(LOG_DIR "/hz_confirmed.ini");
    remove(LOG_DIR "/hz_confirmed.ini.tmp");
    remove(LOG_DIR "/config-CUSA00001.ini");
    memset(&g_cfg, 0, sizeof(g_cfg));
    g_cfg.framegen = 1; g_cfg.mode = 8; g_cfg.target_hz = 120; g_cfg.fg_mult = 2;
    g_out_hz = 120; g_edid_crc = 0xCAFEBABEu; g_hz_confirm_until = 9999999ull;
    g_hz_confirm_save_req = 0; g_cfg_save_req = 0;
    hz_confirm_accept(1000000ull);
    ASSERT(g_hz_confirm_save_req == 120 && g_cfg_save_req == 1 && g_hz_confirm_until == 0ull);
    /* Simulate io_thread order: cfg_save_game_ini() called immediately after g_cfg_save_req */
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
    /* When EDID crc is 0, target_hz must still clamp to 60 */
    g_edid_crc = 0u; g_hz_confirm_save_req = 0; g_cfg.target_hz = 120;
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
    /* When confirmation timer is still active, target_hz must still clamp to 60 */
    g_edid_crc = 0xCAFEBABEu; g_hz_confirm_until = 9999999ull; g_cfg.target_hz = 120;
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

    /* 12. HFR 60->120 regime ratchet fix (P0-4) */
    {
        /* (a) Late-60 game: 30 fps menu -> 14 ms native capability under 120 Hz x4 pacing (33.4 ms paced, hold 19.4 ms) */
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

        /* (d) GPU-bound 30 fps game appearing fast-unpaced before probe: aborts probe in 4 slow frames and backs off */
        memset(&st, 0, sizeof(st));
        int probe_starts = 0, prev_p = 0;
        for (int i = 0; i < 100; i++) {
            uint32_t dtu = st.probe_rem ? 30000u : 33366u;
            uint32_t hold = st.probe_rem ? 0u : 14000u;
            hfr60_regime_step(&st, 120, 1, 0, 0, st.probe_rem ? 2u : 4u, dtu, dtu, hold);
            if (st.probe_rem && !prev_p) probe_starts++;
            prev_p = st.probe_rem != 0;
        }
        ASSERT(probe_starts == 1 && st.regime == 0 && st.probe_rem == 0 && st.backoff >= 1u && st.cooldown > 80u);
    }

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
r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(bc_file)], capture_output=True, text=True)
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
assert "if (rr == 0 && grc2 == 0 && after_hz > 0 && after_hz <= 60)" in LMAIN_C or "if (rc1 == 0 && grc2 == 0 && after_hz > 0 && after_hz <= 60)" in LMAIN_C

# Step 4 static checks: P1-6 (60 Hz x2 pacing == beta21) & P1-7 (governor refresh class)
PACE_H = (ROOT / "classic" / "source" / "pace_policy.h").read_text(encoding="utf-8").replace("\r\n", "\n")
CV_H = (ROOT / "classic" / "source" / "canvas_live.h").read_text(encoding="utf-8").replace("\r\n", "\n")
assert "q8 >= (10000ull << 8)" in PACE_H and "hz10 >= 800u" in PACE_H
assert "vb_period_q8_from_window_hfr" in PACE_H and "vb_period_q8_from_hz10_hfr" in PACE_H
assert "int64_t clamp_q8 = (ohz >= 100) ? 64 : 32;" in MAIN_C
assert "(!hfr_p && nvb <= 2u)" in MAIN_C and "(pace_pcopy() ? 5u : (pace_pre ? 3u : 4u))" in MAIN_C
assert "cv_gov_last_vb_us = 60u" in CV_H
assert "uint32_t vb_cls = vb_us < 9200u ? 120u : (vb_us < 12500u ? 100u : 60u);" in CV_H
# Confirm 1 us PLL jitter stays in the same refresh class
_vb_cls = lambda u: 120 if u < 9200 else (100 if u < 12500 else 60)
assert _vb_cls(16683) == _vb_cls(16684) == 60
assert _vb_cls(10000) == _vb_cls(10001) == 100
assert _vb_cls(8341) == _vb_cls(8342) == 120
print("test_hz_safety static wiring: PASS")
