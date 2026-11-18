#!/usr/bin/env python3
"""SLIM (2026-11-18): the plugin does frame generation only; the options that are not it are fixed off and not offered.

1. classic/source/main.c cfg_slim (the real function, run on the host): whatever a config says, the live config has
   preset 0, sharpness 0, Enhance 0, below30 0, shallow_queue 0, and nothing else is touched.
2. launcher/src/app.c settings_row_visible (the real function): only Frame generation (0), Performance overlay (4)
   and the last row (7: pipeline control / theme) are offered, with FG on or off.
3. No path writes those fields into g_cfg past cfg_slim.
"""
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")
APP = (ROOT / "launcher" / "src" / "app.c").read_text(encoding="utf-8")
LLVM = pathlib.Path("E:/Documents/ps4-framegen/llvm/bin")


def func(src: str, head: str) -> str:
    s = src.index(head)
    e = src.index("\n}\n", s) + 3
    return src[s:e]


CFG_T = MAIN[MAIN.index("typedef struct {\n    int framegen;"):MAIN.index("} fg_config_t;") + len("} fg_config_t;")]
C = ("#include <stdio.h>\n#include <string.h>\n#include <stdint.h>\n" + CFG_T + "\n" + func(MAIN, "static void cfg_slim(fg_config_t *c)") +
     "typedef struct { int fg, preset, sharp, enhance, overlay, b30, shq; } Settings;\n" +
     func(APP, "static int settings_row_visible(const Settings *s, int lock20, int row)") + r"""
#define CHECK(x) do { if (!(x)) { printf("FAILED line %d: %s\n", __LINE__, #x); return 1; } } while (0)
int main(void)
{
    fg_config_t a, b;
    memset(&a, 0x5a, sizeof(a));
    a.framegen = 1; a.preset = 2; a.sharpness = 100; a.upscale = 2; a.below30 = 1; a.shallow_queue = 1; a.overlay = 3;
    a.hud_protect = 1; a.fps_lock = 30; a.game_vectors = 1;
    b = a;
    cfg_slim(&b);
    CHECK(b.preset == 0 && b.sharpness == 0 && b.upscale == 0 && b.below30 == 0 && b.shallow_queue == 0);
    a.preset = a.sharpness = a.upscale = a.below30 = a.shallow_queue = 0;
    CHECK(memcmp(&a, &b, sizeof(a)) == 0);                       /* nothing else changed */
    for (int fg = 0; fg < 2; fg++) for (int preset = 0; preset < 3; preset++) for (int lock20 = 0; lock20 < 2; lock20++) {
        Settings s = { fg, preset, 40, 1, 0, 1, 1 };
        int seen = 0;
        for (int row = -1; row < 10; row++) if (settings_row_visible(&s, lock20, row)) seen |= 1 << row;
        CHECK(seen == ((1 << 0) | (1 << 4) | (1 << 7)));
    }
    printf("slim: OK\n");
    return 0;
}
""")


def main() -> int:
    live = func(MAIN, "static void cfg_apply_live(const fg_config_t *c_in, const char *reason)")
    assert live.index("cfg_slim(&slim);") < live.index("g_cfg = *c;"), "cfg_apply_live applies cfg_slim before g_cfg"
    for f in ("preset", "sharpness", "upscale", "below30", "shallow_queue"):
        for m in re.finditer(r"g_cfg\.%s\s*=(?!=)\s*([^;]+);" % f, MAIN):
            assert m.group(1).strip() == "0", f"g_cfg.{f} is written past cfg_slim: {m.group(0)}"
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
