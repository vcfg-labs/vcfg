#!/usr/bin/env python3
"""What a menu row says is what the plugin does (review 4 of feat120): opt_status.h, one line per case that once said
something else. Every case is a state as main.c opt_state_now fills it, the row, and the state and words it has to show.
The same cases against broken copies of the header have to fail."""
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OPT = (SRC / "opt_status.h").read_text(encoding="utf-8")
MAIN = (SRC / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
CLANG = shutil.which("clang-22") or shutil.which("clang")

# frame generation runs in the canvas on its own flow, everything else at its default
BASE = "s.framegen = 1; s.started = 1; s.fg_path = 1; s.canvas_mode = 1; s.active_ver = 1; s.eff_mult = 2; s.nmid = 1; s.fps_lock = 60; s.out_hz = 60;"
HUD_WAIT, HUD_NO, HUD_ON = "acts once game vectors are found", "works only with game vectors", "static ui guard"
CASES = [
    # HUD protection: the canvas reads the switch only in frames made from game vectors and in the 2.37 tier
    ("s.hud_protect = 1; s.game_vectors = 1; s.cv_gv_state = 1;", "HUD", "READY", HUD_WAIT),
    ("s.hud_protect = 1; s.game_vectors = 1; s.cv_gv_state = 2;", "HUD", "READY", HUD_WAIT),
    ("s.hud_protect = 1; s.game_vectors = 1; s.cv_gv_state = 0;", "HUD", "INERT", HUD_NO),
    ("s.hud_protect = 1; s.game_vectors = 0; s.cv_gv_state = 1;", "HUD", "INERT", HUD_NO),
    ("s.hud_protect = 1; s.game_vectors = 1; s.cv_gv_state = 3;", "HUD", "ACTIVE", HUD_ON),
    ("s.hud_protect = 1; s.game_vectors = 1; s.cv_gv_state = 4; s.hud_rect = 1;", "HUD", "ACTIVE", "static + hud rect"),
    ("s.hud_protect = 1; s.active_ver = 2;", "HUD", "ACTIVE", HUD_ON),
    ("s.hud_protect = 1; s.canvas_mode = 0; s.active_ver = 2;", "HUD", "ACTIVE", HUD_ON),
    ("s.hud_protect = 0; s.game_vectors = 1; s.cv_gv_state = 1;", "HUD", "OFF", ""),
    # FG version 2.37 while L3 makes the frames: why
    ("s.fg_ver = 2; s.active_ver = 2;", "FG_VER", "ACTIVE", "2.37 fast"),
    ("s.fg_ver = 2; s.c236_st = 2; s.game_vectors = 1; s.cv_gv_state = 3;", "FG_VER", "LIMITED", "game vectors in use -> l3"),
    ("s.fg_ver = 2; s.c236_st = 1; s.game_vectors = 1; s.cv_gv_state = 2;", "FG_VER", "LIMITED", "game vectors in use -> l3"),
    ("s.fg_ver = 2; s.neo = 1; s.gov_tier = 2;", "FG_VER", "LIMITED", "not on a PS4 Pro -> l3"),
    ("s.fg_ver = 2; s.c236_st = 1; s.gov_tier = 2; s.game_vectors = 1; s.cv_gv_state = 1;", "FG_VER", "LIMITED", "gpu budget -> l3"),
    ("s.fg_ver = 2; s.c236_st = 1; s.game_vectors = 1; s.cv_gv_state = 1;", "FG_VER", "READY", "switching to 2.37"),
    ("s.fg_ver = 2; s.c236_st = 3;", "FG_VER", "READY", "switching to 2.37"),
    ("s.fg_ver = 2; s.c236_oom = 1; s.cv_gv_state = 3;", "FG_VER", "LIMITED", "2.37 unavailable -> l3"),
    ("s.fg_ver = 2; s.c236_st = 1; s.eff_mult = 4; s.out_hz = 120;", "FG_VER", "LIMITED", "x3/x4 -> l3"),
    ("s.fg_ver = 2; s.c236_st = 0;", "FG_VER", "LIMITED", "layout -> l3"),   # the ring, pc-lite, canvas_720
    ("s.fg_ver = 1; s.neo = 1;", "FG_VER", "ACTIVE", "l3 neural"),
    ("s.fg_ver = 0;", "FG_VER", "ACTIVE", "l3 neural"),   # the former Auto: the same as L3
    ("s.fg_ver = 1; s.canvas_mode = 0;", "FG_VER", "LIMITED", "l3 cannot run here -> 2.37"),
    ("s.fg_ver = 2; s.canvas_mode = 0;", "FG_VER", "ACTIVE", "2.37"),
    # the canvas has stopped for the session (seen in a log of 24.12.2026: "ready: waiting for buffers" until the game was closed)
    ("s.stopped = 1; s.fg_path = 0;", "FG", "INERT", "stopped, restart the game"), ("s.stopped = 2; s.fg_path = 0;", "FG", "INERT", "crisis"),
    ("s.stopped = 1; s.fg_path = 0; s.game_vectors = 1; s.cv_gv_state = 1;", "GV", "INERT", "fg inert"), ("s.stopped = 1; s.framegen = 0;", "FG", "OFF", ""),
    # frame generation comes with the next start: a switch that is off will not be at work there either
    ("s.fg_next = 1; s.force_fg = 0;", "FORCE", "OFF", ""),
    ("s.fg_next = 1; s.force_fg = 1;", "FORCE", "READY", "fg needs a restart"),
    ("s.fg_next = 1; s.game_vectors = 0;", "GV", "OFF", ""),
    ("s.fg_next = 1; s.hud_protect = 0;", "HUD", "OFF", ""),
    ("s.fg_next = 1; s.fg_mult = 2;", "MULT", "READY", "fg needs a restart"),
    # ... and a restart that would not bring it is not offered (review 9A, 4: the rows asked for one again and again)
    ("s.fg_next = 2; s.fg_mult = 2;", "MULT", "READY", "fg comes later"), ("s.fg_next = 2;", "FG_VER", "READY", "fg comes later"), ("s.fg_next = 2; s.game_vectors = 1;", "GV", "READY", "fg comes later"),
    ("s.fg_next = 3; s.fg_mult = 2;", "MULT", "INERT", "fg inert"), ("s.fg_next = 3; s.hud_protect = 1;", "HUD", "INERT", "fg inert"), ("s.fg_next = 3; s.force_fg = 0;", "FORCE", "OFF", ""),
    ("s.fg_next = 1; s.detected_60fps = 1; s.target_hz = 60; s.fg_mult = 2;", "MULT", "INERT", "fg inert"), ("s.fg_next = 1; s.detected_60fps = 1; s.target_hz = 120; s.fg_mult = 2;", "MULT", "READY", "fg needs a restart"),
    # Render scale: nothing says that it works, or that it never will, while the start is still looking or the game undoes it
    ("s.render_mode = 3; s.rm_boot = 3; s.rm = OPT_RM_ON;", "RENDER", "ACTIVE", "it works: the game draws 1280x720"),
    ("s.render_mode = 3; s.rm_boot = 3; s.rm = OPT_RM_BACK;", "RENDER", "INERT", "the game changes it back, try another"),
    ("s.render_mode = 3; s.rm_boot = 3; s.rm = OPT_RM_UNSEEN;", "RENDER", "LIMITED", "no effect so far, play on or set Off"),
    ("s.render_mode = 3; s.rm_boot = 3; s.rm = OPT_RM_NONE;", "RENDER", "INERT", "does not work in this game, set Off"),
    ("s.render_mode = 1; s.rm_boot = 3; s.rm = OPT_RM_CRASHED;", "RENDER", "INERT", "off: the game crashed twice in tests"),   # another size does not help
    ("s.render_mode = 0; s.rm_boot = 0; s.rm = OPT_RM_CRASHED;", "RENDER", "OFF", ""),
    ("s.render_mode = 2; s.rm_boot = 3; s.rm = OPT_RM_UNSEEN;", "RENDER", "READY", "restart the game to use it"),   # not live there
    ("s.render_mode = 0; s.rm_boot = 0; s.rm = OPT_RM_BACK;", "RENDER", "OFF", ""),
    # a native 60 fps game at 60 Hz: what to do, not the plugin's own reason ("SAFE 60FPS NATIVE")
    ('opt_norm_reason(s.fg_why, sizeof(s.fg_why), "INERT: SAFE 60FPS NATIVE");', "FG", "INERT", "60 fps game: set 120 Hz"),
    ('opt_norm_reason(s.fg_why, sizeof(s.fg_why), "60FPS NATIVE (FG OFF)");', "FG", "INERT", "60 fps game: set 120 Hz"),
    ('opt_norm_reason(s.fg_why, sizeof(s.fg_why), "INERT: SAFE 60FPS NATIVE"); s.out_hz = 120;', "FG", "INERT", "60 fps game"),
    ('opt_norm_reason(s.fg_why, sizeof(s.fg_why), "INERT: RES 1280x720");', "FG", "INERT", "res 1280x720"),
    ("s.native60 = 1; s.fg_path = 0;", "FG", "INERT", "60 fps game: set 120 Hz"),
    # FPS lock at its default: a cap where the display could show more and no pairs are made
    ("s.framegen = 0; s.out_hz = 120;", "LOCK", "ACTIVE", "caps the game at 60"),
    ("s.framegen = 0; s.out_hz = 60;", "LOCK", "OFF", ""),
    ("s.out_hz = 120;", "LOCK", "OFF", ""),
    # ... and at 120 (full_rate.h): no cap, and what to do when a game runs too fast; pairs still say their number, and a game that needs none has none
    ("s.framegen = 0; s.out_hz = s.target_hz = 120; s.fps_lock = 120;", "LOCK", "ACTIVE", "no limit. Too fast? Set 60"),
    ("s.out_hz = s.target_hz = 120; s.fps_lock = 120;", "LOCK", "LIMITED", "60 now: 120 Hz with x2"),
    ("s.out_hz = s.target_hz = 120; s.fps_lock = 120; s.full = 1; s.fg_path = 0;", "LOCK", "ACTIVE", "no limit. Too fast? Set 60"),
    ("s.framegen = 0; s.out_hz = 60; s.target_hz = 120; s.fps_lock = 120;", "LOCK", "READY", "60 now, the output is 60 Hz"),
    ("s.framegen = 0; s.out_hz = s.target_hz = 60; s.fps_lock = 120;", "LOCK", "OFF", ""),
    ("s.framegen = 0; s.out_hz = s.target_hz = 120; s.fps_lock = 120; s.asks30 = 1;", "LOCK", "LIMITED", "60 here: needs Unlock FPS"),
    ("s.out_hz = s.target_hz = 120; s.fps_lock = 120; s.full = 1; s.fg_path = 0;", "FG", "READY", "not needed, the game makes 120"),
    ("s.out_hz = s.target_hz = 100; s.fps_lock = 120; s.full = 1; s.fg_path = 0;", "FG", "READY", "not needed, the game makes 100"),
    ("s.out_hz = s.target_hz = 120; s.fps_lock = 120; s.full = 2; s.fg_path = 0;", "FG", "READY", "looking at the game's own rate"),
    ("s.out_hz = s.target_hz = 120; s.fps_lock = 120; s.full = 1; s.fg_path = 0; s.game_vectors = 1;", "GV", "READY", "fg paused"),
    ('s.out_hz = s.target_hz = 120; s.fps_lock = 120; s.full = 1; s.fg_path = 0; s.hz_live = 2; opt_norm_reason(s.fg_why, sizeof(s.fg_why), "INERT: SAFE 60FPS NATIVE");', "FG", "READY", "not needed, the game makes 120"),   # not "starts in about 10 seconds"
    ("s.out_hz = s.target_hz = 120; s.fps_lock = 120; s.uncap_auto = s.uc_boot = 1; s.uc = OPT_UC_ON;", "UNCAP", "ACTIVE", "it works: the limit is off"),
    ("s.out_hz = s.target_hz = 120; s.uncap_auto = s.uc_boot = 1; s.uc = OPT_UC_ON;", "UNCAP", "ACTIVE", "it works: the limit is now 60 fps"),
    # both looks of the plugin: Force FG at 60 Hz (rest), and this one. The rows go by the output of now
    ("s.force_fg = 1; s.rest = 1; s.fg_path = 0; s.target_hz = 120; s.fps_lock = 120;", "LOCK", "READY", "60 now, the output is 60 Hz"),
    ("s.force_fg = 1; s.rest = 1; s.fg_path = 0; s.fps_lock = 120;", "FORCE", "READY", "not needed, game makes 60"),
    ("s.force_fg = 1; s.rest = 1; s.fg_path = 0; s.fps_lock = 120; s.game_vectors = 1;", "GV", "READY", "fg paused"),
    ("s.force_fg = 1; s.out_hz = s.target_hz = 120; s.fps_lock = 120;", "FORCE", "ACTIVE", "fg forced"),
    ("s.uncap_auto = s.uc_boot = 1; s.uc = OPT_UC_SEEK;", "UNCAP", "READY", "searching the limit, up to 2 minutes"),
    # Output: a switch is promised only while the display runs another rate (the line of main.c)
    ("s.target_hz = 120; s.out_hz = 120; g_hz_apply_req = 1; PENDING", "HZ", "ACTIVE", "120 hz rgb 24b"),
    ("s.target_hz = 120; s.out_hz = 60; g_hz_apply_req = 1; PENDING", "HZ", "READY", "switches in a moment"),
    ("s.target_hz = 120; s.out_hz = 120; g_menu_open = 1; g_cfg.target_hz = 60; PENDING", "HZ", "READY", "switches in a moment"),
    ("s.target_hz = 60; s.out_hz = 60; g_hz_apply_req = 1; PENDING", "HZ", "OFF", ""),
    ("s.target_hz = 60; s.out_hz = 60; g_menu_open = 1; g_cfg.target_hz = 120; PENDING", "HZ", "OFF", ""),   # 120 was saved and a start did not ask for it: the display runs 60 already (review 9A, answer 5)
    ("s.target_hz = 60; s.out_hz = 120; g_menu_open = 1; g_cfg.target_hz = 120; PENDING", "HZ", "READY", "switches in a moment"),
    ("s.target_hz = 120; s.out_hz = 60; s.hz_err = 1; PENDING", "HZ", "INERT", "display refused, x asks again"),   # was "display unsupported": seen on one that had run 120 Hz minutes before
    ("s.target_hz = 120; s.out_hz = 60; s.hz_err = 2; PENDING", "HZ", "READY", "not set at start, x tries it"),
    ("s.fg_path = 0; opt_norm_reason(s.fg_why, sizeof(s.fg_why), \"SAFE CANVAS HDR PQ\");", "FG", "INERT", "safe canvas hdr pq"),
]
# what the header line shows for a reason of the log that holds an old name (nobody knows what L3, 2.37 and Render scale are)
SHOWN = {"l3 neural": "the big neural network, best picture", "2.37 fast": "the light one, takes less of the GPU", "2.37": "the light one, takes less of the GPU",
         "l3 cannot run here -> 2.37": "no Quality here, Performance runs", "game vectors in use -> l3": "game vectors in use, Quality runs", "not on a PS4 Pro -> l3": "not on a PS4 Pro, Quality runs",
         "gpu budget -> l3": "GPU is full, a lighter Quality runs", "switching to 2.37": "changing to Performance", "2.37 unavailable -> l3": "no memory for it, Quality runs",
         "x3/x4 -> l3": "x3 and x4 always run in Quality", "layout -> l3": "not possible now, Quality runs", "governor -> 2.37": "Performance runs at the moment",
         "waits for the Render scale test": "waits for the Upscaling test", "GPU is full: try a lower Render scale": "GPU is full: try more Upscaling",
         "choose a Render scale first": "switch Upscaling on first", "no Render scale in this game": "no Upscaling in this game"}
CASES += [("s.fg_ver = 1; s.active_ver = 2;", "FG_VER", "LIMITED", "governor -> 2.37"), ("s.uncap_auto = s.uc_boot = 1; s.uc = OPT_UC_WAIT;", "UNCAP", "READY", "waits for the Render scale test"),
          ("s.uncap_auto = s.uc_boot = 1; s.uc = OPT_UC_FULL;", "UNCAP", "READY", "GPU is full: try a lower Render scale"), ("s.upscaler = 1; s.us = OPT_US_SCALE;", "UPSCALER", "READY", "choose a Render scale first"),
          ("s.upscaler = 1; s.us = OPT_US_WAIT;", "UPSCALER", "READY", "waits for the Render scale test"), ("s.upscaler = 1; s.us = OPT_US_NOSCALE;", "UPSCALER", "INERT", "no Render scale in this game")]
assert set(SHOWN) == {c[3] for c in CASES} & set(SHOWN)
OLD = re.compile(r"\bl3\b|2\.37|render scale|upscaler|fg version", re.I)
assert set(re.findall(r'opt_stat\(OPT_\w+, "([^"]*)"\)', OPT)) >= set(SHOWN) - {"2.37"} and all(w in SHOWN for w in re.findall(r'"([^"]*)"', "\n".join(ln for ln in OPT.splitlines() if "opt_stat(" in ln)) if OLD.search(w)), "a reason with an old name has no new words"
PENDING = re.search(r"    (s->hz_pending = .*;)\n", MAIN)[1]
# a game that turns to HDR while the canvas runs (its group registered again as 0x88740000): the menu waited "for buffers" (2026-12-28)
HDR_STOP = re.search(r"static int canvas_hdr_stop\(void\) \{ return ([^;]*); \}", MAIN)[1]
for mode, why, fmt, want in ((1, 1, 0x88740000, 1), (0, 1, 0x88740000, 0), (1, 0, 0x88740000, 0), (1, 1, 0x80000000, 0), (1, 2, 0x88740000, 0)):
    e = HDR_STOP.replace("__atomic_load_n(&cv_stop_why, __ATOMIC_RELAXED)", str(why)).replace("g_canvas_mode", str(mode)).replace("g_cv_scanout_fmt", str(fmt))
    assert bool(eval(re.sub(r"(\d)u\b", r"\1", e).replace("&&", "and"))) == bool(want), (mode, why, hex(fmt))
assert '!why[0] && canvas_hdr_stop() ? "SAFE CANVAS HDR PQ" : why);' in MAIN
assert "    s->stopped = fg_stopped();\n" in MAIN and "g_inert_reason[0] == 0 && !fg_stopped();" in MAIN
BROKEN = [
    ("a canvas that has stopped waits for its buffers", "    if (s->stopped) return", "    if (0) return"),
    ("a restart that brings nothing", "return f.st != OPT_READY ? opt_stat(OPT_INERT, \"fg inert\") : opt_stat(OPT_READY, opt_wants_restart(f) ? \"fg needs a restart\" : \"fg comes later\");", "(void)f; return opt_stat(OPT_READY, \"frame generation needs a restart\");"),
    ("a switch from 60 to 60", "if (s->hz_pending && (thz > 60 || ohz > 60))", "if (s->hz_pending)"),
    ("HUD protection says it works on the own flow", "if (s->canvas_mode && s->active_ver != 2 && s->cv_gv_state < 3)", "if (0)"),
    ("2.37 blames the layout for the vectors", 'if (s->cv_gv_state >= 2) return opt_stat(OPT_LIMITED, "game vectors', 'if (0) return opt_stat(OPT_LIMITED, "game vectors'),
    ("120 at 60 Hz says no limit", "(!o || s->asks30) ? FPS_LOCK_MAX : s->fps_lock;", "s->asks30 ? FPS_LOCK_MAX : s->fps_lock;"),
    ("a game that needs no pairs waits for buffers", "    if (s->full) return opt_stat(OPT_READY,", "    if (0) return opt_stat(OPT_READY,"),
    ("the FPS lock keeps quiet", "    case OPT_ROW_LOCK: return opt_lock(s);\n", ""),
    ("2.37 blames the layout for a Pro", "if (s->neo)", "if (0)"),
    ("2.37 blames the layout for the budget", "if (s->gov_tier > 0)", "if (0)"),
    ("the log's words on the screen", "opt_new_words(t.why)", "t.why"),
]


def run(header: str) -> list[str]:
    body = "".join(f"    {{ OptState s; memset(&s, 0, sizeof(s)); {BASE} g_menu_open = g_hz_apply_req = 0; g_cfg.target_hz = 120; {c} say(&s, OPT_ROW_{row}); }}\n"
                   for c, row, _, _ in CASES)
    code = r"""
#include <string.h>
#include "opt_status.h"
static int g_hz_apply_req, g_menu_open;
static struct { int target_hz; } g_cfg;
#define PENDING """ + PENDING.replace("s->", "s.") + r"""
static void say(const OptState *s, int row)
{
    static const char *const st[] = { "OFF", "ACTIVE", "READY", "INERT", "LIMITED" };
    char d[80];
    OptStat t = opt_row_stat(s, row);
    opt_row_detail(d, sizeof(d), row, t);
    printf("%s|%s|%u|%s\n", st[t.st], t.why, (unsigned)strlen(d), d);
}
int main(void)
{
""" + body + "    return 0;\n}\n"
    with tempfile.TemporaryDirectory() as td:
        t = pathlib.Path(td)
        (t / "opt_status.h").write_text(header, encoding="utf-8")
        shutil.copy(SRC / "pace_policy.h", t / "pace_policy.h")
        (t / "t.c").write_text(code, encoding="utf-8")
        r = subprocess.run([CLANG, "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", str(t / "t.c"), "-o", str(t / "t.exe")],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-3000:]
        out = subprocess.run([str(t / "t.exe")], capture_output=True, text=True, check=True).stdout.splitlines()
    assert len(out) == len(CASES)
    bad = []
    for (c, row, st, why), got in zip(CASES, out):
        g_st, g_why, n, line = got.split("|")
        if (g_st, g_why) != (st, why):
            bad.append(f"{row}: {c}\n    wanted {st} \"{why}\", got {g_st} \"{g_why}\"")
        elif int(n) > 38:   # the overlay's header line
            bad.append(f"{row}: \"{why}\" makes a line of {n} characters")
        elif why in SHOWN and line != SHOWN[why] or OLD.search(line):
            bad.append(f"{row}: \"{why}\" is shown as \"{line}\"")
    return bad


if __name__ == "__main__":
    fail = run(OPT)
    print("\n".join(fail))
    if not fail:
        for name, a, b in BROKEN:
            assert OPT.count(a) == 1, (name, OPT.count(a))
            if not run(OPT.replace(a, b)):
                fail.append(name)
                print(f"FAIL: the broken copy \"{name}\" passes")
        print(f"{len(CASES)} cases, {len(BROKEN)} broken copies")
    print("test_menu_truth:", "FAIL" if fail else "PASS")
    sys.exit(1 if fail else 0)
