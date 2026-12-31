#!/usr/bin/env python3
"""WARM OFF: a start with "Frame generation: Off" in the file sets it up all the same, so the menu can switch it on at once.

Runs warm_may, warm_tick, read_mode_raw's rule and the two places that hold the file's word back while it is being set up. The owner
of the console had to start a game again for every try of a multiplier (2026-12-24), only because generation was off at its start.
"""
import json, re, subprocess, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLANG = str(Path(json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["llvm_bin"]) / "clang.exe")
M = (ROOT / "classic/source/main.c").read_text(encoding="utf-8").replace("\r\n", "\n")


def fn(head):
    at = M.index("\n" + head) + 1
    return M[at:M.index("\n}\n", at) + 3]


CORE = M[M.index("/* warm off core (tools/tests/test_warm_off.py) */"):M.index("/* end warm off core */")]
assert re.search(r"#define WARM_DEFAULT [01]\b", CORE)
C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define LOG_DIR "/data/bb_probe"
#define INJECT_AFTER_FLIPS 120
typedef struct { int framegen, overlay_only, post_only; } fg_config_t;
static fg_config_t g_cfg;
static char g_title_id[16] = "CUSA00001";
static int g_adapt_early_crashes, g_adapt_oom_fg_off, g_fg_off, g_boot_fg_off;
static volatile int g_st_fg_on, g_warm_held, g_pair_late;
static uint32_t g_flips, g_vo_submit_flips;
static volatile int g_out_hz = 60;
static int adapt_fg_forced_off(void) { return g_adapt_early_crashes >= 2 || g_adapt_oom_fg_off; }
/* the disk */
static struct { char name[96], text[8]; int there; } F[8];
static int ops, writes, readonly;
static int at(const char *p) { for (int i = 0; i < 8; i++) if (F[i].there && !strcmp(F[i].name, p)) return i; return -1; }
static void put(const char *p, const char *t) { int i = at(p); for (int k = 0; i < 0 && k < 8; k++) if (!F[k].there) i = k; F[i].there = 1; strcpy(F[i].name, p); strcpy(F[i].text, t); }
static int sceKernelOpen(const char *p, int fl, int m) { (void)m; ops++; if (fl) { if (readonly) return -1; put(p, ""); writes++; } return at(p) < 0 ? -1 : 3 + at(p); }
static int sceKernelClose(int fd) { return fd; }
static long sceKernelWrite(int fd, const void *b, size_t n) { memcpy(F[fd - 3].text, b, n); F[fd - 3].text[n] = 0; return (long)n; }
static int sceKernelUnlink(const char *p) { int i = at(p); if (i >= 0) F[i].there = 0; return 0; }
static int mem_read_text(const char *p, char *t, size_t n) { int i = at(p); if (i < 0) return 0; snprintf(t, n, "%s", F[i].text); return 1; }
#define PROOF LOG_DIR "/fgok-CUSA00001"
#define CRASH LOG_DIR "/crash-CUSA00001.txt"
#define FLAG LOG_DIR "/warm_off"
""" + CORE + r"""
static int bad;
#define CHECK(c, ...) do { if (!(c)) { bad++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)
static uint64_t t = 1;
static void secs(int n) { for (int i = 0; i < n; i++) { t += 1000000; g_flips += 30; warm_tick(t); } }
int main(void)
{
    fg_config_t off = { 0, 0 }, counter = { 0, 1 };
    /* the switch file, the proof */
    CHECK(!warm_may(&off), "no proof");
    put(PROOF, "1\n"); CHECK(warm_may(&off) == WARM_DEFAULT, "the default");
    put(FLAG, "0"); CHECK(!warm_may(&off), "the file says off"); put(FLAG, "1"); CHECK(warm_may(&off), "the file says on");
    CHECK(!warm_may(&counter), "the counter alone");
    /* the crash guard: a start with nothing of it, the proof stays for later */
    g_adapt_early_crashes = 2; CHECK(!warm_may(&off) && at(PROOF) >= 0, "two early crashes"); g_adapt_early_crashes = 1; CHECK(warm_may(&off), "one");
    g_adapt_early_crashes = 0; g_adapt_oom_fg_off = 1; CHECK(!warm_may(&off), "out of memory"); g_adapt_oom_fg_off = 0;
    /* the last start left a crash report: this start and the next ones are clean until generation has run well again */
    put(CRASH, "x"); CHECK(!warm_may(&off) && at(PROOF) < 0, "after a crash"); sceKernelUnlink(CRASH); CHECK(!warm_may(&off), "and later");
    char id0 = g_title_id[0]; put(PROOF, "1\n"); g_title_id[0] = 0; CHECK(!warm_may(&off), "no title"); g_title_id[0] = id0;
    /* the proof is written once, after 30 s in a row of generated frames, past frame 720 */
    sceKernelUnlink(PROOF); g_cfg.framegen = 1; g_st_fg_on = 1; g_flips = 0; writes = 0;
    secs(22); CHECK(g_flips < 720 && !writes, "too early"); secs(28); CHECK(!writes, "28 s after frame 720");
    g_st_fg_on = 0; secs(3); g_st_fg_on = 1; secs(29); CHECK(!writes, "a loading screen between: from the beginning");
    g_fg_off = 1; secs(40); CHECK(!writes, "switched off: no proof"); g_fg_off = 0;
    CHECK(!warm_held(), "no proof: not held as ever");
    readonly = 1; secs(31); CHECK(!writes, "cannot be written");
    const int o = ops; secs(600); CHECK(ops == o, "and is not tried in every second after that");
    printf("%d wrong\n", bad);
    return bad != 0;
}
"""
C2 = C.replace("    readonly = 1; secs(31); CHECK(!writes, \"cannot be written\");\n", "    secs(29); CHECK(!writes, \"29 s\"); secs(1); CHECK(writes == 1 && at(PROOF) >= 0 && warm_may(&off), \"30 s\");\n")
assert C2 != C
# the proof says whether the flip thread was held in that start: only then the next one is held as ever (SUBMIT HOLD)
C2 = C2.replace('warm_may(&off), "30 s");', 'warm_may(&off) && !strcmp(F[at(PROOF)].text, "2\\n") && !warm_held(), "30 s, nothing held it");')
C3 = C2.replace("secs(29);", "g_warm_held = 1; secs(29);", 1).replace('"2\\n") && !warm_held(), "30 s, nothing held it"', '"3\\n") && warm_held() == \'3\', "30 s, held"')
assert C3.count("g_warm_held = 1") == 1 and "30 s, held" in C3 and "nothing held it" in C2
# held, but the pairs were late: generation runs in it (warm_may), the hold did not do well
C4 = C3.replace("g_warm_held = 1;", "g_warm_held = g_pair_late = 1;", 1).replace('"3\\n") && warm_held() == \'3\', "30 s, held"', '"2\\n") && !warm_held(), "30 s, held and late"')
# late for a while (a level appears), then on time: 30 s of these first
C5 = C3.replace("g_warm_held = 1; secs(29);", "g_warm_held = g_pair_late = 1; secs(20); g_pair_late = 0; secs(29);", 1)
# from 100 Hz on nobody looks at the length of the pairs: nothing is said of the hold, and an old "1" is not judged
C6 = C3.replace("g_warm_held = 1; secs(29);", "g_warm_held = 1; g_out_hz = 120; secs(29);", 1).replace('"3\\n") && warm_held() == \'3\', "30 s, held"', '"2\\n") && !warm_held(), "30 s, held at 120 Hz"')
assert "held at 120 Hz" in C6 and "held and late" in C4 and "secs(20); g_pair_late = 0" in C5


def old(then, expect):
    """A "1" of an older version: on trial. The first start sees it, and only what it says of the hold is in doubt."""
    s = C2.replace("sceKernelUnlink(PROOF); g_cfg.framegen = 1;", 'put(PROOF, "1\\n"); CHECK(warm_held() == \'1\' && warm_may(&off), "on trial"); g_cfg.framegen = 1;')
    a, b = s.index("    secs(22);"), s.index("    const int o = ops;")
    s = s[:a] + "    g_flips = 720; " + then + f' CHECK({expect}, "%s", F[at(PROOF)].text);\n' + s[b:]
    return s if "secs(600)" in s else ""


OLD = [old("g_warm_held = 1; secs(29); CHECK(!writes, \"29 s\"); secs(1);", "writes == 1 && warm_held() == '3' && warm_may(&off)"),          # it earns it again
       old("g_warm_held = g_pair_late = 1; secs(30);", "writes == 1 && !warm_held() && warm_may(&off)"),                                       # 20 fps under the hold
       old("g_warm_held = 0; g_pair_late = 1; secs(100); g_warm_held = 1; g_pair_late = 0; secs(30);", "writes == 1 && warm_held() == '3'")]   # a slow scene that nothing held says nothing
OLD.append(old("g_warm_held = 1; g_out_hz = 120; secs(100); CHECK(!writes, \"120 Hz\"); g_out_hz = 60; secs(30);", "writes == 1 && warm_held() == '3'"))
assert all(OLD)
with tempfile.TemporaryDirectory() as d:
    for i, src in enumerate((C, C2, C3, C4, C5, C6, *OLD)):
        f, exe = Path(d, f"t{i}.c"), Path(d, f"t{i}.exe")
        f.write_text(src, encoding="utf-8")
        subprocess.run([CLANG, "-O1", "-Wall", "-Wno-unused", str(f), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True)
        print(r.stdout, end="")
        assert r.returncode == 0
# the start: set up as if it were on, the file keeps its word, and off from frame 120 the way the menu does it
load = fn("static void load_early_adapt_cfg(void)")
a, b, c, e = (load.index(x) for x in ("apply_adapt_ini(&c, NULL);", "const int warm = !c.framegen && warm_may(&c);", "if (warm) c.framegen = 1;", "g_cfg.framegen     = c.framegen;"))
assert a < b < c < e, "after the crash guard has spoken, before anything reads it"
assert "g_boot_fg_off      = warm ? 2 : !c.framegen;" in load
raw = fn("static int read_mode_raw(void)")
assert raw.index("if (g_adapt_early_crashes >= 2) return 0;") < raw.index("if (g_boot_fg_off == 1) return") < raw.index("if (!c.framegen && !g_boot_fg_off) return")
rel = M[M.rindex("\nstatic void cfg_reload_from_disk(int force)\n{"):]
rel = rel[:rel.index("\n}\n")]
assert rel.index("hfr_allows_60fps_fg()) c.framegen = 0;") < rel.index("if (g_boot_fg_off == 2) c.framegen = 1;") < rel.index("cfg_apply_live(&c,")
assert 'g_boot_fg_off == 2 ? 0 : c.framegen);' in fn("static void cfg_save_game_ini(void)")
ctx = fn("static void vout_fg_ctx_init(uint32_t handle, int from_vout)")
i = ctx.index("if (g_boot_fg_off == 2) {")
assert ctx.index("safe_try_activate(handle);") < ctx.index("__atomic_store_n(&g_fg_decided, 1") < i and "g_boot_fg_off = 3;\n        cfg_reload_from_disk(1);" in ctx[i:]
off = ctx[i:ctx.index("\n    }\n", i)]
assert re.search(r"if \(__atomic_exchange_n\(&g_pro_try_strike_armed, 0, \w+\) == 1\) pro_try_strike_clear\(\);", off), "FG off shows no frame that would clear it"
assert not re.search(r"g_boot_fg_off\s*(\)|&&|\|\|)", re.sub(r"!c\.framegen && !g_boot_fg_off\)", "", M)), "every reader says which start it means"
print("PASS test_warm_off")
