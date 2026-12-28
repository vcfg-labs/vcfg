#!/usr/bin/env python3
"""The menu row "Unlock FPS" and a game that asks VideoOut itself for 30 pictures a second (SetFlipRate 1).

Runs the plugin's own functions: what VideoOut gets when the game asks (sceVideoOutSetFlipRate_hook), and when the row or
frame generation is switched in the running game (hz_sync_flip_rate_hw). Found on the owner's console on 2026-12-24: generation
off, 60 Hz, a smaller render size and "Unlock FPS" on, and the game stayed at 30.
"""
import re, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAIN = (ROOT / "classic/source/main.c").read_text(encoding="utf-8").replace("\r\n", "\n")


def fn(head):
    at = MAIN.index("\n" + head + "\n{") + 1
    return MAIN[at:MAIN.index("\n}\n", at) + 3]


C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static struct { int framegen, uncap_auto; } g_cfg;
static int g_fg_off, g_ov_only, g_boot_fg_off, g_cls60_native, g_safe = 1, g_safe_active, g_bench_enabled, g_dbg_hooks, g_hooks_installed = 1, g_handle = 5;
static int g_flip_own, g_fg_inert_rate, g_fg_decided, g_inject_on = 8, g_mbuf_state = 1, g_fmt_supported = 1, native60;
static uint32_t g_bw = 1920, g_bh = 1080, g_flips = 500, g_vo_submit_flips;
#define INJECT_AFTER_FLIPS 120u
static int g_lock_rate, g_lock_rate_set, the_lock = 60;
static int player_lock(void) { return the_lock; }
static int fg_res_supported(uint32_t w, uint32_t h) { return w == 1920 && h == 1080; }
static int native60_blocks_fg(void) { return native60; }
static int32_t g_game_flip_rate = -1;
static volatile int32_t g_hw_flip_rate_applied = -1;
static volatile int g_out_hz = 60;
static const char *g_title_id = "TITLE00001";
static uint8_t stub[16] = { 0x48, 0x8b };
static struct { void *StubPtr; } Detour_sceVideoOutSetFlipRate = { stub };
static int calls; static int32_t got = -9;
static int32_t real(int32_t h, int32_t r) { (void)h; calls++; got = r; return 0; }
#define HOOK_CONTINUE(f, t, h, r) real(h, r)
static void crash_handlers_install(void) {}
static int mode_raw = 8;
static int read_mode_raw(void) { return mode_raw; }
static int vcfg_in_family(const char *t, const char *f) { (void)t; (void)f; return 0; }
#define lg(...) ((void)0)
#define STAGE(...) ((void)0)
""" + "".join(fn(h) for h in ("static int uncap_flip(void)", "static int32_t lock_flip_rate(void)", "static int32_t native_flip_rate(void)", "static int32_t hfr_desired_flip_rate(void)", "static void hz_sync_flip_rate_hw(void)",
                              "static void flip_own_tick(void)", "static void flip_own_unload(void)",
                              "int32_t sceVideoOutSetFlipRate_hook(int32_t handle, int32_t rate)")) + r"""
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)
static void start(int fg, int row, int active)   /* active: frame 120 has set frame generation up */
{
    g_cfg.framegen = fg; g_cfg.uncap_auto = row; g_safe_active = active; g_ov_only = g_fg_off = g_boot_fg_off = g_cls60_native = g_bench_enabled = 0;
    g_flip_own = g_fg_inert_rate = g_fg_decided = native60 = 0; g_inject_on = 8; g_mbuf_state = g_fmt_supported = g_hooks_installed = 1; g_bw = 1920; g_out_hz = 60;
    g_game_flip_rate = -1; g_hw_flip_rate_applied = -1; calls = 0; got = -9; g_lock_rate = g_lock_rate_set = 0; the_lock = 60;
}
int main(void)
{
    /* what VideoOut gets, for every rate the game can ask for */
    for (int fg = 0; fg < 2; fg++) for (int row = 0; row < 2; row++) for (int active = 0; active < 2; active++) for (int rate = 0; rate < 3; rate++) {
        start(fg, row, active); sceVideoOutSetFlipRate_hook(5, rate);
        const int want = (fg && active) || row ? 0 : rate;
        CHECK(calls == 1 && got == want && g_hw_flip_rate_applied == want && g_game_flip_rate == rate, "generation %d, row %d, set up %d: asked %d, got %d, not %d", fg, row, active, rate, got, want);
        hz_sync_flip_rate_hw(); CHECK(calls == 1, "nothing has changed: no second call");
    }
    /* the row in the running game, generation off since the start: at once, both ways */
    for (int rate = 1; rate < 3; rate++) {
        start(0, 0, 0); sceVideoOutSetFlipRate_hook(5, rate); CHECK(got == rate, "its own rate");
        g_cfg.uncap_auto = 1; hz_sync_flip_rate_hw(); CHECK(calls == 2 && got == 0, "on: %d", got);
        g_cfg.uncap_auto = 0; hz_sync_flip_rate_hw(); CHECK(calls == 3 && got == rate, "off: the game has its rate back, %d", got);
    }
    /* generation switched off in the game (it was set up): the row decides */
    start(1, 1, 1); sceVideoOutSetFlipRate_hook(5, 1); g_cfg.framegen = 0; hz_sync_flip_rate_hw(); CHECK(got == 0 && calls == 1, "the row is on");
    g_cfg.uncap_auto = 0; hz_sync_flip_rate_hw(); CHECK(got == 1, "and off"); g_cfg.framegen = 1; hz_sync_flip_rate_hw(); CHECK(got == 0, "generation again");
    /* native 60 taken by cls60 with generation set up: the game's own rate, until the pairs are back */
    start(1, 0, 1); sceVideoOutSetFlipRate_hook(5, 0); g_cls60_native = 1; sceVideoOutSetFlipRate_hook(5, 1); CHECK(got == 1, "a menu at 30 in native 60: %d", got);
    sceVideoOutSetFlipRate_hook(5, 0); CHECK(got == 0, "the fight again"); sceVideoOutSetFlipRate_hook(5, 1);
    g_cls60_native = 0; hz_sync_flip_rate_hw(); CHECK(got == 0, "the pairs pace the game again: %d", got);
    /* the overlay alone (g_ov_only) leaves the rate to the game unless the row is on */
    start(1, 0, 1); g_ov_only = 1; sceVideoOutSetFlipRate_hook(5, 1); CHECK(got == 1, "overlay"); g_cfg.uncap_auto = 1; hz_sync_flip_rate_hw(); CHECK(got == 0, "overlay, row on");
    /* a game that never asks, or asks for every refresh, is left alone */
    start(0, 1, 0); hz_sync_flip_rate_hw(); CHECK(!calls, "it has not asked"); sceVideoOutSetFlipRate_hook(5, 0); hz_sync_flip_rate_hw(); CHECK(calls == 1 && got == 0, "every refresh");
    /* the measurement, no display, a bad rate */
    start(0, 1, 0); g_bench_enabled = 1; sceVideoOutSetFlipRate_hook(5, 1); CHECK(got == 1, "the bench"); hz_sync_flip_rate_hw(); CHECK(calls == 1, "the bench");
    start(0, 1, 0); g_game_flip_rate = 1; g_handle = -1; hz_sync_flip_rate_hw(); CHECK(!calls, "no handle"); g_handle = 5;
    start(0, 1, 0); CHECK(!sceVideoOutSetFlipRate_hook(5, 7) && !calls && g_game_flip_rate == -1, "a bad rate");
    /* lock_rate: the display makes the player's lock where it is a whole part of the output rate and no pairs are made */
    for (int asks = -1; asks < 2; asks++) for (int ov = 0; ov < 2; ov++) for (int k = 0; k < 5; k++) {
        static const int lk[5] = { 30, 20, 60, 40, 45 }, hz[5] = { 60, 60, 120, 120, 60 }, r[5] = { 1, 2, 1, 2, 0 };
        start(0, 0, 0); g_ov_only = ov; g_lock_rate = 1; the_lock = lk[k]; g_out_hz = hz[k];
        if (asks >= 0) sceVideoOutSetFlipRate_hook(5, asks);
        const int own = asks > 0 ? asks : 0, want = own > r[k] ? own : r[k];
        flip_own_tick(); if (want || asks >= 0) CHECK(got == want, "lock %d at %d, asked %d: %d, not %d", lk[k], hz[k], asks, got, want); else CHECK(!calls, "a lock it cannot make: no call");
        if (asks >= 0) { sceVideoOutSetFlipRate_hook(5, asks); CHECK(got == want, "the game asks again: %d", got); }
        int c = calls; flip_own_tick(); CHECK(calls == c, "once");
        the_lock = 60; if (hz[k] == 60) { flip_own_tick(); CHECK(asks < 0 && !r[k] ? !calls : got == own, "the lock is off: %d", got); }
    }
    start(1, 0, 1); g_lock_rate = 1; the_lock = 30; sceVideoOutSetFlipRate_hook(5, 0); g_fg_decided = 1; flip_own_tick(); CHECK(got == 0, "pairs of 30 + 30 are the lock: %d", got);
    g_mbuf_state = -1; flip_own_tick(); CHECK(got == 1, "no pairs in this start: %d", got); the_lock = 60; flip_own_tick(); CHECK(got == 0, "the lock is off: %d", got);
    start(1, 0, 1); g_lock_rate = 1; the_lock = 30; sceVideoOutSetFlipRate_hook(5, 0); g_cfg.framegen = 0; flip_own_tick(); CHECK(got == 1, "generation off in the game: %d", got);
    g_cfg.framegen = 1; flip_own_tick(); CHECK(got == 0, "and on"); g_cfg.framegen = 0; flip_own_tick(); g_hooks_installed = 0; flip_own_unload(); CHECK(got == 0, "unload: the game's own again, %d", got);
    start(0, 0, 0); the_lock = 30; flip_own_tick(); CHECK(!calls, "switched off");
    /* flip_rate_own: a start that ends without generated frames gives the game its rate back, and takes it again with the pairs */
    for (int hz = 60; hz <= 120; hz += 60) for (int rate = 1; rate < 3; rate++) for (int why = 0; why < 6; why++) {
        start(1, 0, 1); g_flip_own = 1; g_out_hz = hz; sceVideoOutSetFlipRate_hook(5, rate);
        flip_own_tick(); CHECK(calls == 1 && got == 0, "frame 120 is ahead");
        g_fg_decided = 1; flip_own_tick(); CHECK(calls == 1 && got == 0, "the pairs run");
        if (why == 0) g_inject_on = 0; else if (why == 1) g_mbuf_state = -1; else if (why == 2) g_fmt_supported = 0;
        else if (why == 3) g_bw = 1000; else if (why == 4) native60 = 1; else g_fg_off = 1;
        flip_own_tick(); flip_own_tick(); CHECK(calls == 2 && got == rate, "why %d: once, its own rate %d, got %d", why, rate, got);
        sceVideoOutSetFlipRate_hook(5, 3 - rate); CHECK(got == 3 - rate, "why %d: the game changes it", why);
        sceVideoOutSetFlipRate_hook(5, 0); flip_own_tick(); CHECK(got == 0, "why %d: every refresh", why);
        sceVideoOutSetFlipRate_hook(5, rate); CHECK(got == rate, "why %d: and back", why);
        g_cfg.uncap_auto = 1; flip_own_tick(); CHECK(got == 0, "why %d: Unlock FPS wins", why); g_cfg.uncap_auto = 0; flip_own_tick();
        g_inject_on = 8; g_mbuf_state = g_fmt_supported = 1; g_bw = 1920; native60 = g_fg_off = 0;
        flip_own_tick(); CHECK(got == 0, "why %d: the pairs are back", why);
        g_hooks_installed = 0; flip_own_unload(); CHECK(got == rate, "unload"); int c = calls; flip_own_unload(); flip_own_tick(); CHECK(calls == c, "once");
    }
    /* its file is not there: as before; a game that never asked, another mode: no call */
    start(1, 0, 1); sceVideoOutSetFlipRate_hook(5, 1); g_fg_decided = 1; g_mbuf_state = -1; flip_own_tick(); flip_own_unload(); CHECK(calls == 1 && got == 0, "off");
    start(1, 0, 1); g_flip_own = g_fg_decided = 1; g_inject_on = 0; flip_own_tick(); flip_own_unload(); CHECK(!calls, "it has not asked");
    start(1, 0, 1); g_flip_own = g_fg_decided = 1; g_game_flip_rate = 1; g_inject_on = 5; flip_own_tick(); CHECK(!calls, "mode 5");
    printf(bad ? "%d wrong\n" : "all right\n", bad);
    return bad != 0;
}
"""

with tempfile.TemporaryDirectory() as d:
    src, exe = Path(d, "t.c"), Path(d, "t.exe")
    src.write_text(C, encoding="utf-8")
    subprocess.run(["clang", "-O1", "-Wall", "-Werror", "-Wno-unused", str(src), "-o", str(exe)], check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
print(r.stdout, end="")
assert r.returncode == 0
# the running game: the row's change is noticed by the io thread, on every console
UA = (ROOT / "classic/source/uncap_auto.h").read_text(encoding="utf-8")
tick = UA[UA.index("static void ua_io_tick(uint64_t now)   //"):]
assert re.match(r"[^\n]*\r?\n\{\r?\n    ua_flip_tick\(now\);", tick), "before every early return"
# flip_rate_own: off in every build without its file; at the unload nothing of ours may set the rate after it
assert '"/flip_rate_own", 0, 0), "flip_rate_own", 1);' in MAIN and '"flip_rate_own"' not in MAIN[MAIN.index("k_beta_on[] = {"):].split(";")[0]
assert "    g_hooks_installed = 0;\n    flip_own_unload();\n" in MAIN
print("PASS test_flip_rate_unlock")
