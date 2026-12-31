#!/usr/bin/env python3
"""below30 / shallow_queue in the in-game menu and in the app.

1. In-game menu (classic/source/main.c, overlay/vov.c): one row per setting before Opacity, toggled by Left/Right,
   MENU_NROWS equal to the rows drawn, and the overlay draws that many rows.
2. Plugin INI (compiled from main.c with host clang): an old config-<TITLE>.ini without the two keys loads the
   defaults 0 / 1; the menu toggles them; the menu save (cfg_save_game_ini) writes them and they read back.
3. App (launcher/src, compiled with host clang): the game settings panel toggles the two fields with Left/Right
   (a game has no Pipeline control any more: 05 CHECK-UP), an old ini without the keys loads the defaults, and both files the app
   writes carry them.
"""
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8", errors="replace")
APP_C = (ROOT / "launcher" / "src" / "app.c").read_text(encoding="utf-8", errors="replace")
APP_MAIN = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8", errors="replace")
CLANG = shutil.which("clang-22") or shutil.which("clang")


def function(text, name):
    m = re.search(r"^static [^\n]*\b" + re.escape(name) + r"\([^\n]*\)\n\{", text, re.M)
    pos = text.index("{", m.start())
    depth, end = 1, pos + 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[m.start():end]


def build_run(src, extra_args=()):
    with tempfile.TemporaryDirectory() as td:
        t = pathlib.Path(td)
        (t / "t.c").write_text(src)
        exe = t / "t"
        r = subprocess.run([CLANG, "-O0", "-w", "-I", str(ROOT / "classic" / "source"), *extra_args, str(t / "t.c"), "-o", str(exe)], capture_output=True, text=True)
        if r.returncode:
            raise AssertionError("build failed:\n" + r.stderr[-3000:])
        return subprocess.run([str(exe), str(t)], capture_output=True, text=True)


class TestMenuRows(unittest.TestCase):
    def test_rows_and_adjust(self) -> None:
        osd = function(MAIN, "osd_build_slot")
        menu = osd[osd.index("OptState os; opt_state_now(&c, &os);"):osd.rindex("vov_cpy(m.hints")]
        labels = re.findall(r'vov_row\(&m, "([^"]+)"', menu)
        self.assertEqual(labels[-3:], ["Below 30 FPS", "Low latency", "Opacity"])
        self.assertIn('if (VIS(OPT_ROW_B30)) vov_row(&m, "Below 30 FPS", VOV_TOGGLE, c.below30, 0, "");', menu)
        self.assertIn('if (VIS(OPT_ROW_SHQ)) vov_row(&m, "Low latency", VOV_TOGGLE, c.shallow_queue, 0, "");', menu)
        n = int(re.search(r"#define MENU_NROWS (\d+)", MAIN).group(1))
        self.assertEqual(n, len(labels))
        adj = function(MAIN, "menu_adjust_row")
        for row, field in (("B30", "below30"), ("SHQ", "shallow_queue")):   # rows by name since 5043112
            self.assertIn(f"case OPT_ROW_{row}: c->{field} = !c->{field}; break;", adj)
        self.assertIn("case OPT_ROW_OPACITY: c->menu_opacity", adj)
        vh = (ROOT / "overlay" / "vov.h").read_text()
        vc = (ROOT / "overlay" / "vov.c").read_text()
        cap = int(re.search(r"VovRow rows\[(\d+)\];", vh).group(1))
        self.assertGreaterEqual(cap, n)
        self.assertIn(f"int total = m->nrows > {cap} ? {cap} : m->nrows", vc)
        # the rows a player can see at once (5043112: 10 of the 15) fit the full 720 px panel without scrolling: status
        # line on: HEAD 168, FOOT 56, ROW >= 40 up to 12 rows, >= 32 above
        optn = (ROOT / "classic" / "source" / "opt_status.h").read_text(encoding="utf-8")
        never = re.search(r"case OPT_ROW_MODE:.*?return 0;", optn, re.S)[0].count("case OPT_ROW_")
        shown = n - never
        self.assertEqual((n, shown), (15, 10))
        max_h = int(re.search(r"#define VOV_MAX_H\s+(\d+)u", vh).group(1))
        self.assertLessEqual(168 + shown * 40 + 56, max_h)
        self.assertIn("int min_row = nrows > 11 ? 32 : 40;", vc)   # 12 until the menu got one more line under its footer: 12 rows and the line have to fit
        self.assertIn("if (ROW < min_row)", vc)


@unittest.skipUnless(CLANG, "no host clang")
class TestPluginIni(unittest.TestCase):
    def test_old_ini_defaults_menu_toggle_save_and_reload(self) -> None:
        struct = re.search(r"typedef struct \{.*?\} fg_config_t;", MAIN, re.S)[0]
        fam = (ROOT / "overlay" / "title_families.h").read_text().replace("#pragma once", "")
        combo = (ROOT / "overlay" / "menu_combo.h").read_text().replace("#pragma once", "")
        opt = (ROOT / "classic" / "source" / "opt_status.h").read_text(encoding="utf-8").replace("#pragma once", "")
        kv = (ROOT / "classic" / "source" / "ini_kv.h").read_text(encoding="utf-8").replace("#pragma once", "")   # 4c7a3dd
        funcs = "\n".join(function(MAIN, n) for n in ("fnv1a_bytes", "adapt_fg_forced_off", "cfg_slim", "cfg_apply_title_defaults", "cfg_defaults",
                                                     "parse_ini_file_ex", "parse_ini_file", "menu_adjust_row",
                                                     "cfg_save_game_ini"))
        src = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
""" + combo + fam + opt + r"""
// state the cut functions read since: 5043112 (target_hz, multiplier), 4b03191 (force_fg), 7457555 (beta_default), b7de9ad
static int g_auto_route, g_canvas_mode, g_slotplan, g_adapt_oom_fg_off, g_adapt_oom_safe_prev, g_out_hz = 60;
static int menu_gv_canvas(void) { return g_canvas_mode; }   /* not a start with FG off in the file */
static int g_user_reg_mode, g_user_shave_mode, g_reg_deferred, g_beta_ini_set, g_boot_fg_off;
static uint32_t g_edid_crc; static uint64_t g_hz_confirm_until; static int g_hz_last_err;
static int beta_default(const char *n) { (void)n; return 0; }
static int hz_is_confirmed(uint32_t crc, int hz) { (void)hz; (void)crc; return 1; }
static void hz_flush_confirm_save_io(void) {}
#ifdef _WIN32
static int rename_over(const char *a, const char *b) { remove(b); return rename(a, b); }   // as on the console: replaces
#define rename rename_over
#endif
static char g_dir[512];
#define LOG_DIR "%s"
static int g_known_game, g_detected_60fps, g_is_neo = 0, g_tile_override = -1, g_tile_sweep, g_t6_bit_override = -1, g_adapt_early_crashes = 0, g_adapt_audio_fix_off = 0, g_adapt_oom_adapt = 0, g_post_budget = 0, g_late_tail = 0, g_fade_hi = 0;
static char g_title_id[16] = "CUSA18723";
static char g_family_id[16] = "CUSA18723";
static char g_osd_toast[32]; static uint64_t g_osd_toast_until; static uint32_t g_last_disk_hash;
static void tile_load(int idx) { (void)idx; }
static void lg(const char *f, ...) { (void)f; }
static uint64_t sceKernelGetProcessTime(void) { return 0; }
static int sceKernelMkdir(const char *p, int m) { (void)p; (void)m; return 0; }
static FILE *g_rf;
static int sceKernelOpen(const char *p, int f, int m) { (void)f; (void)m; g_rf = fopen(p, "rb"); return g_rf ? 3 : -1; }
static long sceKernelRead(int fd, void *b, size_t n) { (void)fd; return (long)fread(b, 1, n, g_rf); }
static int sceKernelClose(int fd) { (void)fd; fclose(g_rf); return 0; }
""" + struct + r"""
static fg_config_t g_cfg;
static int forcefg_player_lock(void) { return g_cfg.fps_lock; }
""" + kv + r"""
static void cfg_reload_from_disk(int force) { (void)force; }
""" + funcs.replace('LOG_DIR "/config-%s.ini", g_title_id', 'LOG_DIR "/config-%s.ini", g_dir, g_title_id') + r"""
int main(int argc, char **argv) {
    snprintf(g_dir, sizeof(g_dir), "%s", argv[1]);
    char path[600]; snprintf(path, sizeof(path), "%s/config-CUSA18723.ini", g_dir);
    FILE *f = fopen(path, "w");   // a config written before the two settings existed
    fputs("[bb_probe]\nframegen = 1\nmode = 8\npreset = 0\nsharpness = 0\nupscale = 1\nfps_lock = 30\nhud_protect = 1\n", f);
    fclose(f);
    fg_config_t c; cfg_defaults(&c);
    if (!parse_ini_file(path, &c, 0)) return 10;
    printf("old %d %d\n", c.below30, c.shallow_queue);
    menu_adjust_row(&c, OPT_ROW_B30, 1); menu_adjust_row(&c, OPT_ROW_SHQ, -1);
    printf("menu %d %d\n", c.below30, c.shallow_queue);
    g_cfg = c;
    cfg_save_game_ini();
    fg_config_t d; cfg_defaults(&d);
    if (!parse_ini_file(path, &d, 0)) return 11;
    printf("reload %d %d\n", d.below30, d.shallow_queue);
    f = fopen(path, "r"); char line[128];
    while (fgets(line, sizeof line, f)) if (strstr(line, "below30") || strstr(line, "shallow_queue")) printf("file %s", line);
    fclose(f);
    return 0;
}
"""
        r = build_run(src)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = r.stdout.splitlines()
        self.assertIn("old 0 0", out)
        self.assertIn("menu 1 1", out)
        self.assertIn("reload 1 1", out)
        self.assertIn("file below30 = 1", out)
        self.assertIn("file shallow_queue = 1", out)


@unittest.skipUnless(CLANG, "no host clang")
class TestApp(unittest.TestCase):
    def test_panel_rows_toggle_the_settings(self) -> None:
        src = r"""
#include "app.h"
#include <stdio.h>
static App g_app;
int main(void) {
    App *a = &g_app;
    a->ngames = 1; a->games[0].installed = 1; a->games[0].s = SETTINGS_DEFAULT;
    a->tab = TAB_GAMES; a->detail = 1; a->row = 0;
    Settings *s = &a->games[0].s;
    printf("default %d %d\n", s->b30, s->shq);
    for (int i = 0; i < 5; i++) app_input(a, PAD_DOWN);   // 0 -> 4 -> 0 -> 4 -> 0 -> 4
    app_input(a, PAD_RIGHT);
    app_input(a, PAD_DOWN); app_input(a, PAD_LEFT);
    printf("toggled %d %d row %d dirty %d\n", s->b30, s->shq, a->row, a->dirty);
    app_input(a, PAD_DOWN); int r7 = a->row;
    app_input(a, PAD_DOWN); int wrap = a->row;
    app_input(a, PAD_UP);
    printf("last %d wrap %d now %d\n", r7, wrap, a->row);
    a->tab = TAB_DEFAULTS; a->row = 10; a->dark_theme = 1; app_input(a, PAD_RIGHT);
    printf("theme %d\n", a->dark_theme);
    a->tab = TAB_GAMES; a->detail = 1; a->row = 4; a->games[0].s.fg = 0; a->games[0].menu_off = 1;
    app_input(a, PAD_RIGHT); printf("menu_off %d", a->games[0].menu_off);     // another row
    a->row = 0; app_input(a, PAD_RIGHT); app_input(a, PAD_LEFT); printf(" %d fg %d\n", a->games[0].menu_off, a->games[0].s.fg);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as td:
            t = pathlib.Path(td)
            (t / "h.c").write_text(src)
            exe = t / "h"
            r = subprocess.run([CLANG, "-O0", "-w", "-fno-builtin", "-I", str(ROOT / "launcher" / "src"), "-I", str(ROOT / "overlay"),
                                str(t / "h.c"), str(ROOT / "launcher" / "src" / "app.c"), str(ROOT / "launcher" / "src" / "ui.c"),
                                "-o", str(exe)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            out = subprocess.run([str(exe)], capture_output=True, text=True).stdout.splitlines()
        self.assertIn("default 0 0", out)
        # rows of today: 5 and 6 (Below 30, Low latency) are never shown (d0b3e79 slim), 7..9 not for this engine (5043112),
        # 10 is the Theme, in the defaults only (Pipeline control was there in a game until 2.38-beta5)
        self.assertIn("toggled 0 0 row 0 dirty 1", out)
        self.assertIn("last 4 wrap 0 now 4", out)
        self.assertIn("theme 0", out)
        self.assertIn("menu_off 1 0 fg 0", out)   # Off chosen in the app takes the game out of plugins.ini, as ever

    def test_a_game_switched_off_in_its_own_menu_stays_mapped(self) -> None:
        # the in-game Off wrote framegen = 0, and the app then took the plugin out of plugins.ini: no menu any more, no way back
        line = lambda text, head: text[text.index(head):text.index("\n", text.index(head))]   # noqa: E731
        rule = re.search(r"g->menu_off = (!ini_int.*);", APP_MAIN)[1]
        r = build_run('#include "app.h"\n#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n' + function(APP_MAIN, "ini_int")
                      + "\n".join(["", line(APP_MAIN, "static int hz_sanitize("), line(APP_MAIN, '#define MENU_SAVED "'), line(APP_MAIN, "static int hz_only("), ""]) + r"""
int main(void) {
    static const char *f[] = { "framegen = 0\n; per-game profile for X (saved from L3+R3 menu)\n", "framegen=0\nmenu_off=1\n", "framegen=0\n", "framegen = 1\n; per-game profile for X (saved from L3+R3 menu)\n", "overlay=1\n" };
    for (int i = 0; i < 5; i++) {
        Game g; memset(&g, 0, sizeof(g)); const char *s = f[i];
        g.s.fg = ini_int(s, "framegen", 1); g.s.target_hz = 60; g.menu_off = @RULE@;
        printf("%d%d", g.menu_off, hz_only(&g)); g.testing = TESTING_UNSTABLE; printf("%d ", hz_only(&g));
    }
    return 0;
}
""".replace("@RULE@", rule), ("-I", str(ROOT / "launcher" / "src"), "-I", str(ROOT / "overlay")))
        self.assertEqual(r.stdout, "110 110 000 000 000 ")
        self.assertIn('(saved from L3+R3 menu)\\n", g_title_id);', MAIN)   # what the plugin writes into the file
        self.assertEqual(APP_MAIN.count("hz_only(g)) ? ov_prx(g)"), 3)       # every list of build_map asks it
        self.assertIn('if (!s->fg && g->menu_off) {', function(APP_MAIN, "save_settings"))

    def test_multiplier_auto_survives_the_app(self) -> None:
        # Auto (5): the app read it as X2, and the next save of anything wrote that (review 4, 14 c)
        app_c = (ROOT / "launcher" / "src" / "app.c").read_text(encoding="utf-8")
        app_h = (ROOT / "launcher" / "src" / "app.h").read_text(encoding="utf-8")
        settings = app_h[app_h.index("#define MULT_AUTO 5"):app_h.index("#define SETTINGS_DEFAULT")]
        line = lambda text, head: text[text.index(head):text.index("\n", text.index(head))]   # noqa: E731
        r = build_run("#include <stdio.h>\n#include <string.h>\n" + settings
                      + "\n".join([line(APP_MAIN, "static int mult_sanitize("), line(app_c, "static const char *mult_name("), function(app_c, "target_fps_str"),
                                   line(app_c, "static void step("), function(app_c, "change")]) + r"""
int main(void) {
    Settings s; memset(&s, 0, sizeof(s));
    for (int m = 0; m < 8; m++) printf("%d", mult_sanitize(m));
    for (int d = 1; d >= -1; d -= 2) for (int m = 2; m <= 5; m++) { s.fg_mult = m; change(&s, 9, d); printf(" %d>%d", m, s.fg_mult); }
    s.fg_mult = 5; s.target_hz = 120; printf("\n%s %s", mult_name(5), target_fps_str(&s, 1));
    s.target_hz = 100; printf(" %s", target_fps_str(&s, 1)); s.target_hz = 60; printf(" %s\n", target_fps_str(&s, 1));
    return 0;
}
""")
        self.assertEqual(r.stdout.split("\n")[:2], ["22234522 2>3 3>4 4>5 5>2 2>5 3>2 4>3 5>4", "AUTO 120 100 60"])
        opt = (ROOT / "classic" / "source" / "opt_status.h").read_text(encoding="utf-8")
        self.assertIn("#define FG_MULT_AUTO 5 ", opt)   # the same number in the plugin

    def test_the_number_with_fg_off_is_the_free_rate(self) -> None:
        # a game at FPS lock 120 and 120 Hz without FG makes 120, and its card said 30 (long session, 2026-12-31)
        app_c = (ROOT / "launcher" / "src" / "app.c").read_text(encoding="utf-8")
        app_h = (ROOT / "launcher" / "src" / "app.h").read_text(encoding="utf-8")
        settings = app_h[app_h.index("#define MULT_AUTO 5"):app_h.index("#define SETTINGS_DEFAULT")]
        r = build_run("#include <stdio.h>\n#include <string.h>\n#define LOCK_FREE 9\n" + settings + function(app_c, "native_fps_str") + r"""
int main(void) {
    Settings s; memset(&s, 0, sizeof(s));
    for (int hz = 60; hz <= 120; hz += hz == 60 ? 40 : 20) { s.target_hz = hz; printf("%s %s %s ", native_fps_str(&s, LOCK_FREE, 1), native_fps_str(&s, 0, 1), native_fps_str(&s, LOCK_FREE, 0)); }
    return 0;
}
""")
        self.assertEqual(r.stdout.split(), "30 30 30 100 30 30 120 30 30".split())
        self.assertIn("#define LOCK_FREE 9 ", app_h)
        self.assertEqual(app_c.count("native_fps_str("), 3)   # the card and the game's page
        self.assertEqual(app_c.count("native_plugin(a, g))"), 2)   # by one rule

    def test_old_ini_loads_the_defaults_and_both_files_carry_the_keys(self) -> None:
        ini_int = function(APP_MAIN, "ini_int")
        r = build_run("#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n" + ini_int + r"""
int main(void) {
    const char *old = "framegen=1\npreset=0\nsharpness=40\nenhance=1\noverlay=0\nfps_lock=30\n";
    const char *now = "framegen=1\nbelow30=1\nshallow_queue=1\n";
    printf("old %d %d\n", ini_int(old, "below30", 0) != 0, ini_int(old, "shallow_queue", 0) != 0);
    printf("new %d %d\n", ini_int(now, "below30", 0) != 0, ini_int(now, "shallow_queue", 0) != 0);
    return 0;
}
""")
        self.assertIn("old 0 0", r.stdout)
        self.assertIn("new 1 1", r.stdout)
        load = APP_MAIN[APP_MAIN.index("static void load_settings("):APP_MAIN.index("static void save_settings(")]
        # 5043112 added fg_ver, target_hz and fg_mult after them (Settings has ten fields now)
        self.assertEqual(load.count('ini_int(s, "below30", 0) != 0, ini_int(s, "shallow_queue", 0) != 0,'), 1)
        self.assertEqual(load.count('ini_int(t, "below30", 0) != 0, ini_int(t, "shallow_queue", 0) != 0,'), 1)
        save = function(APP_MAIN, "save_settings")
        self.assertEqual(save.count('below30=%d\\nshallow_queue=%d\\n'), 2)   # launcher ini + config-<TITLE>.ini
        self.assertIn("a->defaults.b30, a->defaults.shq,", save)
        self.assertIn("lk, s->b30, s->shq,", save)
        self.assertIn("#define SETTINGS_DEFAULT ((Settings){ 1, 0, 40, 1, 0, 0, 0, 1, 60, 2 })", (ROOT / "launcher" / "src" / "app.h").read_text())


if __name__ == "__main__":
    unittest.main()
