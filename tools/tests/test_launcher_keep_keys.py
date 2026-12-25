#!/usr/bin/env python3
"""The app's settings save keeps the per-title keys it has no row for (beta21).

save_settings (launcher/src/main.c) rewrites config-<CUSA>.ini from the app's own rows. Before beta21 it carried only
force_fg = 1 from the old file; post_budget, late_tail and fade_hi (the experimental keys, set by hand) were dropped on
every app save. keep_keys_append (the 'keep keys core' block, compiled for the host here) now copies each of the four
that is on (non-zero) in the old text as key=1. post_budget, late_tail and fade_hi are on by default in a beta build
(plugin BETADEF), so an explicit 0 is kept as key=0; absent writes nothing (the plugin default decides). force_fg = 0
writes nothing.

Checks:
1. sources: the key list, save_settings reads the old file once, appends after pro_try / fg_path, frees the text after;
2. the real function on the host: each key alone, all four, 0 / absent, spaces and CRLF, the last value wins, a key
   that only starts with a kept name, a NULL old text, and a full buffer (nothing written past cap).
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
KEYS = ("force_fg", "post_budget", "late_tail", "fade_hi")


def between(src: str, a: str, b: str) -> str:
    s = src.find(a)
    assert s >= 0, a
    e = src.find(b, s)
    assert e > s, b
    return src[s:e]


def check_sources() -> None:
    core = between(MAIN, "/* keep keys core */", "/* end keep keys core */")
    assert 'static const char *const k_keep_keys[] = { "force_fg", "post_budget", "late_tail", "fade_hi" };' in core
    assert "fopen" not in core and "read_all" not in core, "the core works on text only"
    ss = between(MAIN, "static void save_settings(App *a)", "\n}\n")
    assert ss.count("unsigned char *cb = read_all(path, &cn);") == 1
    i_rd = ss.index("unsigned char *cb = read_all(path, &cn);")
    i_pt = ss.index("pro_try_append(buf, sizeof(buf), a->pro_try);", i_rd)
    i_fp = ss.index("fg_path_append(buf, sizeof(buf), a->fg_path);", i_rd)
    i_kk = ss.index("keep_keys_append(buf, sizeof(buf), (const char *)cb);")
    i_fr = ss.index("free(cb);", i_kk)
    i_wr = ss.index("write_all(path, buf, strlen(buf));", i_kk)
    assert i_rd < i_pt < i_fp < i_kk < i_fr < i_wr, (i_rd, i_pt, i_fp, i_kk, i_fr, i_wr)
    assert '"force_fg=1\\n"' not in ss and "int ff = 0;" not in ss, "the old force_fg-only path is gone"


C_MAIN = r"""
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#define CHECK(x) do { if (!(x)) { printf("FAILED line %d: %s\n", __LINE__, #x); return 1; } } while (0)
%INI%
%CORE%
static const char *save(const char *old)
{
    static char buf[768];
    snprintf(buf, sizeof(buf), "framegen=1\npreset=0\n");
    keep_keys_append(buf, sizeof(buf), old);
    return buf;
}
int main(void)
{
    const char *base = "framegen=1\npreset=0\n";
    CHECK(strcmp(save(NULL), base) == 0);
    CHECK(strcmp(save(""), base) == 0);
    CHECK(strcmp(save("framegen=0\nsharpness=40\n"), base) == 0);
    CHECK(strcmp(save("force_fg=1\n"), "framegen=1\npreset=0\nforce_fg=1\n") == 0);
    CHECK(strcmp(save("post_budget = 1\n"), "framegen=1\npreset=0\npost_budget=1\n") == 0);
    CHECK(strcmp(save("late_tail=1\r\n"), "framegen=1\npreset=0\nlate_tail=1\n") == 0);
    CHECK(strcmp(save("  fade_hi = 1\n"), "framegen=1\npreset=0\nfade_hi=1\n") == 0);
    /* all four, in any order in the old file: written in the table order */
    CHECK(strcmp(save("fade_hi=1\nlate_tail=1\nframegen=0\npost_budget=1\nforce_fg=1\n"),
                 "framegen=1\npreset=0\nforce_fg=1\npost_budget=1\nlate_tail=1\nfade_hi=1\n") == 0);
    /* force_fg = 0: nothing written; an experimental key = 0 is kept (a beta turns it on when absent);
       the last value of a key wins (as the plugin parser) */
    CHECK(strcmp(save("force_fg=0\n"), base) == 0);
    CHECK(strcmp(save("force_fg=0\npost_budget=0\nlate_tail = 0\r\nfade_hi=0\n"),
                 "framegen=1\npreset=0\npost_budget=0\nlate_tail=0\nfade_hi=0\n") == 0);
    CHECK(strcmp(save("post_budget=1\npost_budget=0\n"), "framegen=1\npreset=0\npost_budget=0\n") == 0);
    CHECK(strcmp(save("fade_hi=0\nlate_tail=1\n"), "framegen=1\npreset=0\nlate_tail=1\nfade_hi=0\n") == 0);
    CHECK(strcmp(save("late_tail=0\nlate_tail=1\n"), "framegen=1\npreset=0\nlate_tail=1\n") == 0);
    /* a key that only starts with a kept name is not that key */
    CHECK(strcmp(save("fade_hi_x=1\nlate_tail2=1\n"), base) == 0);
    /* full buffer: nothing past cap, the text stays terminated */
    {
        char small[24]; snprintf(small, sizeof(small), "framegen=1\npreset=0\n");
        size_t n = keep_keys_append(small, sizeof(small), "force_fg=1\nfade_hi=1\n");
        CHECK(n == strlen(small) && n < sizeof(small) && strcmp(small, base) == 0);
        char fit[32]; snprintf(fit, sizeof(fit), "framegen=1\npreset=0\n");
        n = keep_keys_append(fit, sizeof(fit), "force_fg=1\nfade_hi=1\n");
        CHECK(strcmp(fit, "framegen=1\npreset=0\nforce_fg=1\n") == 0 && n == strlen(fit));
    }
    printf("OK\n");
    return 0;
}
"""


def run_c() -> None:
    cc = next((shutil.which(c) for c in ("cc", "gcc", "clang") if shutil.which(c)), None)
    if not cc:
        print("test_launcher_keep_keys: no host C compiler, function check skipped")
        return
    ini = between(MAIN, "static int ini_int(const char *text, const char *key, int def)", "\n}\n") + "\n}\n"
    core = between(MAIN, "/* keep keys core */", "/* end keep keys core */")
    with tempfile.TemporaryDirectory() as d:
        dp = pathlib.Path(d)
        src = dp / "t.c"
        exe = dp / "t"
        src.write_text(C_MAIN.replace("%INI%", ini).replace("%CORE%", core), encoding="utf-8")
        win = ["-D_CRT_SECURE_NO_WARNINGS"] if sys.platform == "win32" else []
        subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", *win, "-o", str(exe), str(src)], check=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True)
        assert out.returncode == 0 and out.stdout.strip() == "OK", out.stdout + out.stderr


def main() -> int:
    check_sources()
    run_c()
    print("test_launcher_keep_keys: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
