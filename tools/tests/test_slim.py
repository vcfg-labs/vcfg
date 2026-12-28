#!/usr/bin/env python3
"""SLIM (2026-11-18): the plugin does frame generation only; the options that are not it are fixed off and not offered.

1. classic/source/main.c cfg_slim (the real function, run on the host): whatever a config says, the live config has
   preset 0, sharpness 0, Enhance 0, below30 0, shallow_queue 0, and nothing else is touched.
2. launcher/src/app.c settings_row_visible (the real function): only Frame generation (0), Performance overlay (4)
   and the last row (7: pipeline control / theme) are offered, with FG on or off.
3. No path writes those fields into g_cfg past cfg_slim.
"""
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")
APP = (ROOT / "launcher" / "src" / "app.c").read_text(encoding="utf-8")
LLVM = pathlib.Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"])


def func(src: str, head: str) -> str:
    s = src.index(head)
    e = src.index("\n}\n", s) + 3
    return src[s:e]


CFG_T = MAIN[MAIN.index("typedef struct {\n    int framegen;"):MAIN.index("} fg_config_t;") + len("} fg_config_t;")]
C = ("#include <stdio.h>\n#include <string.h>\n#include <stdint.h>\n" + CFG_T + "\n" + func(MAIN, "static void cfg_slim(fg_config_t *c)") +
     "typedef struct { int fg, preset, sharp, enhance, overlay, b30, shq, fg_ver, target_hz, fg_mult; } Settings;\n" +
     re.search(r"^enum \{ ROWS_DEFAULTS = .*?\};", APP, re.M).group(0) + "\n" +
     func(APP, "static int settings_row_visible(const Settings *s, int lock20, int row)") + r"""
#define CHECK(x) do { if (!(x)) { printf("FAILED line %d: %s\n", __LINE__, #x); return 1; } } while (0)
int main(void)
{
    fg_config_t a, b;
    memset(&a, 0x5a, sizeof(a));
    a.framegen = 1; a.preset = 2; a.sharpness = 100; a.upscale = 2; a.below30 = 1; a.shallow_queue = 1; a.overlay = 3;
    a.hud_protect = 1; a.fps_lock = 30; a.game_vectors = 1; a.fg_ver = 1; a.target_hz = 120; a.fg_mult = 4;
    b = a;
    cfg_slim(&b);
    CHECK(b.preset == 0 && b.sharpness == 0 && b.upscale == 0 && b.below30 == 0 && b.shallow_queue == 0);
    a.preset = a.sharpness = a.upscale = a.below30 = a.shallow_queue = 0;
    CHECK(memcmp(&a, &b, sizeof(a)) == 0);                       /* nothing else changed */
    for (int fg = 0; fg < 2; fg++) for (int preset = 0; preset < 3; preset++) for (int lock20 = 0; lock20 < 2; lock20++) {
        Settings s = { fg, preset, 40, 1, 0, 1, 1, 0, 60, 2 };
        int want0 = (1 << 0) | (1 << 4) | (1 << 8) | (fg ? ((1 << 7) | (1 << 9)) : 0);
        for (int own = 0; own < 3; own++) for (int ver = 0; ver < 3; ver++) {   /* the defaults; a game; a game without Render scale */
            int flags = lock20 | (own == 0 ? ROWS_DEFAULTS : own == 2 ? ROWS_NO_SCALE : 0), seen = 0;
            int game = (1 << 11) | (1 << 12) | (1 << 14) | (own == 1 ? 1 << 13 : 0) | (fg ? (1 << 15) | (1 << 17) | (1 << 18) | (ver != 2 ? 1 << 16 : 0) : 0);
            const int want = want0 | (own ? 0 : 1 << 10);        /* the Theme, in the defaults only */
            s.fg_ver = ver;
            for (int row = 0; row < 19; row++) if (settings_row_visible(&s, flags, row)) seen |= 1 << row;   /* all of k_row_order */
            CHECK(seen == (want | (own ? game : 0)));
            CHECK(!(seen & ((1 << 1) | (1 << 2) | (1 << 3) | (1 << 5) | (1 << 6))));   /* the rows slim fixed off */
            seen = 0;                                            /* post_only: Sharpness and Anti-aliasing come back, only with FG off */
            for (int row = 0; row < 19; row++) if (settings_row_visible(&s, flags | ROWS_POST, row)) seen |= 1 << row;
            CHECK(seen == (want | (own ? game : 0) | (fg ? 0 : (1 << 2) | (1 << 3))));
        }
    }
    printf("slim: OK\n");
    return 0;
}
""")


def main() -> int:
    order = re.search(r"k_row_order\[\] = \{([^}]*)\}", APP).group(1)
    assert sorted(int(x) for x in order.split(",")) == list(range(19)), "a new row: extend the loop and the masks of this test"
    live = func(MAIN, "static void cfg_apply_live(const fg_config_t *c_in, const char *reason)")
    assert live.index("cfg_slim(&slim);") < live.index("g_cfg = *c;"), "cfg_apply_live applies cfg_slim before g_cfg"
    for f in ("preset", "sharpness", "upscale", "below30", "shallow_queue"):
        for m in re.finditer(r"g_cfg\.%s\s*=(?!=)\s*([^;]+);" % f, MAIN):
            assert m.group(1).strip() == "0", f"g_cfg.{f} is written past cfg_slim: {m.group(0)}"
    # second review (2026-11-18), B: the ways the five values still reached running code
    assert re.search(r"g_boot_preset\s*=\s*0;", MAIN) and not re.search(r"g_boot_preset\s*=\s*c\.preset", MAIN), \
        "the early preset (shave14's two-generated-frames reserve) is Quality whatever the file says"
    adj = MAIN[MAIN.index("menu_adjust_row(&g_menu_edit, row, dir);"):]
    assert adj.index("cfg_slim(&e); g_menu_edit = e;") < adj.index("cfg_apply_live(&g_menu_edit, NULL);"), \
        "the in-game menu shows the value that is applied"
    new_engine = (ROOT / "plugin" / "source" / "a20_copy_impl.h").read_text(encoding="utf-8")
    parse = func(new_engine, "static void a21_parse_key(const char *line,int *enabled)")
    for key, var in (("preset", "a21_preset = 0"), ("sharp", "a21_sharp=0u"), ("enhance", "a21_enhance=0u")):
        assert re.search(r'sscanf\(line,"%s=%%d",&v\)==1\) %s;' % (key, re.escape(var)), parse), \
            f"the bundled new-engine plugin fixes {key} off when it reads vcfg.ini"
    menu = func(new_engine, "static void a21_menu_adjust(unsigned row,int dir,int cross)")
    assert "#define A21_MENU_ROWS 3u" in new_engine and "a21_preset = (a21_preset" not in menu, \
        "the new engine's menu cannot change Mode / Sharpness / Enhance"
    for dead in ('"Mode"', '"Sharpness"', '"Anti-aliasing"'):
        assert f'a21_vov_row(&m,{dead}' not in new_engine, f"dead row {dead} removed from a21_build_menu"
    assert not re.search(r"a21_(sharp|enhance|preset)\s*=\s*(?![0=\s])\S", new_engine), \
        "no other write of the new engine's three options"
    launcher = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8")
    save = func(launcher, "static void save_settings(App *a)")
    assert save.index("settings_slim(&a->defaults, a->post_only);") < save.index("write_all(") and "settings_slim(&a->games[i].s, a->post_only)" in save, \
        "the app writes the five options as off before anything is saved"
    init = re.search(r"static volatile fg_config_t g_cfg = \{ 1, 8, 0, 0 /\* SLIM: no sharpening \*/, 0,", MAIN)
    assert init, "the built-in config starts with sharpness 0 and Enhance 0"
    out = ROOT / "build" / "tests"
    out.mkdir(parents=True, exist_ok=True)
    (out / "test_slim.c").write_text(C, encoding="utf-8", newline="\n")
    subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-Wall", "-Wno-unused-function", "-emit-llvm", "-c",
                    str(out / "test_slim.c"), "-o", str(out / "test_slim.bc")], check=True)
    r = subprocess.run([str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(out / "test_slim.bc")], capture_output=True, text=True)
    print(r.stdout.strip() or r.stderr.strip())
    return 0 if r.returncode == 0 and "slim: OK" in r.stdout else 1


if __name__ == "__main__":
    sys.exit(main())
