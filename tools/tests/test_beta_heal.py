#!/usr/bin/env python3
"""BETAHEAL: a beta start with the beta defaults on that crashes, or never reaches the steady mark (hung / killed),
turns every beta default off for that title from the next start (classic/source/main.c "beta heal core",
beta_exp_heal, beta_exp_steady; state in LOG_DIR/betaexp-<TITLE>.ini).

Host-compiled: the core (parse / bad / format) and beta_exp_heal + beta_exp_steady on an in-memory file system
(sceKernel* stubs), driven start by start: clean start, hang, crash after the steady mark, an old crash report on the
first start, a crash on an already healed title, a flag file or a config key (not listed in keys), a release build
(no state).
Source checks: plugin_load runs beta_exp_heal before the first flag reader, both flip counters reach beta_exp_steady,
beta_default honours g_beta_exp_off, a new version deletes the state, the adapt writers are untouched.
"""
from __future__ import annotations

import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def between(s: str, a: str, b: str) -> str:
    i = s.index(a)
    return s[i:s.index(b, i)]


def fn(s: str, head: str) -> str:
    return between(s, head, "\n}\n") + "\n}\n"


def cc() -> str | None:
    return next((shutil.which(c) for c in ("cc", "gcc", "clang") if shutil.which(c)), None)


STUBS = r"""
#include <stdio.h>
#include <string.h>
#include <stddef.h>
#include <stdint.h>
#define LOG_DIR "/data/bb_probe"
#define INJECT_AFTER_FLIPS 120
#define STAGE(...) (printf("STAGE "), printf(__VA_ARGS__), printf("\n"))
typedef struct { struct { long long tv_sec, tv_nsec; } st_mtim; } OrbisKernelStat;
static char g_title_id[16] = "CUSA00512";
static int g_bench_enabled = 0;
static int g_beta_exp_off = 0;
static int g_beta_ini_set = 0;   /* BETADEF: the config keys a config file set (post_budget 1, late_tail 2, fade_hi 4) */
/* in-memory file system: path, bytes, mtime */
typedef struct { char path[96]; char data[1024]; long n; long long mtime; int used; } F;
static F g_fs[32];
static long long g_now = 1000;
typedef struct { int f; long pos; int used; } FD;
static FD g_fd[16];
static F *fs_find(const char *p) { for (int i = 0; i < 32; i++) if (g_fs[i].used && !strcmp(g_fs[i].path, p)) return &g_fs[i]; return NULL; }
static F *fs_make(const char *p)
{
    F *f = fs_find(p);
    if (f) return f;
    for (int i = 0; i < 32; i++) if (!g_fs[i].used) { memset(&g_fs[i], 0, sizeof(F)); g_fs[i].used = 1; snprintf(g_fs[i].path, 96, "%s", p); return &g_fs[i]; }
    return NULL;
}
static int sceKernelOpen(const char *p, int flags, int mode)
{
    (void)mode;
    F *f = flags ? fs_make(p) : fs_find(p);
    if (!f) return -1;
    if (flags & 0x400) { f->n = 0; f->mtime = ++g_now; }
    for (int i = 0; i < 16; i++) if (!g_fd[i].used) { g_fd[i].used = 1; g_fd[i].f = (int)(f - g_fs); g_fd[i].pos = 0; return i; }
    return -1;
}
static long sceKernelRead(int fd, void *b, size_t n)
{
    F *f = &g_fs[g_fd[fd].f];
    long k = f->n - g_fd[fd].pos;
    if (k > (long)n) k = (long)n;
    if (k < 0) k = 0;
    memcpy(b, f->data + g_fd[fd].pos, (size_t)k);
    g_fd[fd].pos += k;
    return k;
}
static long sceKernelWrite(int fd, const void *b, size_t n)
{
    F *f = &g_fs[g_fd[fd].f];
    memcpy(f->data + f->n, b, n);
    f->n += (long)n;
    f->mtime = ++g_now;
    return (long)n;
}
static int sceKernelClose(int fd) { g_fd[fd].used = 0; return 0; }
static int sceKernelMkdir(const char *p, int m) { (void)p; (void)m; return 0; }
static int sceKernelStat(const char *p, OrbisKernelStat *st)
{
    F *f = fs_find(p);
    if (!f) return -1;
    st->st_mtim.tv_sec = f->mtime;
    return 0;
}
static void fs_put(const char *p, const char *t) { F *f = fs_make(p); f->n = (long)strlen(t); memcpy(f->data, t, (size_t)f->n); f->mtime = ++g_now; }
static void fs_rm(const char *p) { F *f = fs_find(p); if (f) f->used = 0; }
"""

DRIVER = r"""
static void boot(void)
{
    g_beta_exp_off = 0;
    g_bx_armed = 0;
    g_bx_steady = 0;
    memset(&g_bx, 0, sizeof(g_bx));
    printf("BOOT\n");
    beta_exp_heal();
    F *f = fs_find(LOG_DIR "/betaexp-CUSA00512.ini");
    printf("OFF %d np720_default %d\n", g_beta_exp_off, beta_default("np720"));
    if (f) { f->data[f->n] = 0; printf("FILE exp=%d run=%d off=%d\n", g_bx.exp, g_bx.run, g_bx.off); printf("KEYS %s\n", g_bx.keys); }
    else printf("FILE none\n");
}
static void crash(void) { fs_put(LOG_DIR "/crash-CUSA00512.txt", "=== CRASH SIGSEGV flips=900\n"); printf("CRASH\n"); }
static void steady(void) { beta_exp_steady(); beta_exp_steady(); }
static void reset(void) { memset(g_fs, 0, sizeof(g_fs)); printf("RESET\n"); }
int main(void)
{
    SCENARIO
    return 0;
}
"""


def run(scenario: str, beta: int = 1) -> list[str]:
    m = read("main.c")
    table = between(m, "static const char *const k_beta_on[]", "};") + "};\n"
    io = between(m, "// BETAHEAL (beta heal core above): the state of this start",
                 "// once per boot from both flip counters")
    ini = between(m, "static const char *const k_beta_ini[]", "};") + "};\n"
    src = (STUBS + f"#define VCFG_IS_BETA {beta}\n" + table + ini + fn(m, "static int beta_ini_bit(const char *name)") +
           fn(m, "static int beta_default(const char *name)") +
           fn(m, "static int flag_fd_text(int fd, char *t, size_t cap)") +
           fn(m, "static int mem_read_text(const char *path, char *t, size_t cap)") +
           between(m, "/* beta heal core */", "/* end beta heal core */") + io +
           DRIVER.replace("SCENARIO", scenario))
    with tempfile.TemporaryDirectory() as d:
        c = pathlib.Path(d) / "t.c"
        c.write_text(src, encoding="utf-8")
        exe = pathlib.Path(d) / "t"
        compiler = cc()
        assert compiler is not None, "no host C compiler"
        r = subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", str(c), "-o", str(exe)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30).stdout
    return out.splitlines()


def states(lines: list[str]) -> list[str]:
    return [ln for ln in lines if ln.startswith(("OFF ", "FILE "))]


ALL_KEYS = ("load_gate+np_slim+ring_auto+scan_tail+sysflex_probe+sysflex+early_first+gf_ladder+res_plan+borrow+"
            "acq_probe+load_pause+pool_log+np720+valve_flex+gov_depth+post_budget+late_tail+fade_hi")


@unittest.skipUnless(cc(), "no host C compiler")
class TestBetaHealRuns(unittest.TestCase):
    def test_clean_starts_stay_on(self) -> None:
        out = run("boot(); steady(); boot(); steady(); boot();")
        self.assertEqual(states(out), ["OFF 0 np720_default 1", "FILE exp=1 run=1 off=0"] * 3)
        self.assertIn("KEYS " + ALL_KEYS, out)
        self.assertEqual(sum("steady, run marker cleared" in ln for ln in out), 2)   # once per start
        self.assertFalse(any("BETA EXPERIMENTS OFF" in ln for ln in out))

    def test_hang_turns_off(self) -> None:
        out = run("boot(); boot(); boot(); steady(); boot();")
        self.assertEqual(states(out), ["OFF 0 np720_default 1", "FILE exp=1 run=1 off=0",
                                       "OFF 1 np720_default 0", "FILE exp=0 run=0 off=1",
                                       "OFF 1 np720_default 0", "FILE exp=0 run=0 off=1",
                                       "OFF 1 np720_default 0", "FILE exp=0 run=0 off=1"])
        off = [ln for ln in out if "BETA EXPERIMENTS OFF after crash #" in ln]
        self.assertEqual(len(off), 1)
        self.assertIn("after crash #1 (the last start never reached the steady mark: hung or killed)", off[0])
        self.assertIn("STAGE BETA EXPERIMENTS OFF: that start ran with " + ALL_KEYS, out)
        self.assertEqual(out.count("KEYS " + ALL_KEYS), 4)   # the healed state keeps the keys of the bad start
        self.assertEqual(sum("steady, run marker cleared" in ln for ln in out), 0)   # not armed while off

    def test_crash_after_steady(self) -> None:
        out = run("boot(); steady(); crash(); boot();")
        self.assertEqual(states(out)[2:], ["OFF 1 np720_default 0", "FILE exp=0 run=0 off=1"])
        self.assertTrue(any("after crash #1 (crash report)" in ln for ln in out))

    def test_crash_before_steady_counts_once(self) -> None:
        out = run("boot(); crash(); boot(); boot();")
        self.assertEqual(sum("after crash #" in ln for ln in out), 1)
        self.assertTrue(any("after crash #1 (crash report)" in ln for ln in out))

    def test_old_crash_report_on_first_start(self) -> None:
        # a crash report from before this state existed (older session / no beta defaults): not counted
        out = run("crash(); boot(); steady(); boot();")
        self.assertEqual(states(out), ["OFF 0 np720_default 1", "FILE exp=1 run=1 off=0"] * 2)

    def test_crash_while_healed(self) -> None:
        out = run("boot(); boot(); crash(); boot();")
        self.assertEqual(states(out)[-2:], ["OFF 1 np720_default 0", "FILE exp=0 run=0 off=1"])
        self.assertEqual(sum("after crash #" in ln for ln in out), 1)

    def test_new_version_retries(self) -> None:
        # check_title_version_upgrade deletes the state file (source check below): the next start is a first one
        out = run('boot(); boot(); fs_rm(LOG_DIR "/betaexp-CUSA00512.ini"); boot();')
        self.assertEqual(states(out)[-2:], ["OFF 0 np720_default 1", "FILE exp=1 run=1 off=0"])

    def test_flag_file_not_in_keys(self) -> None:
        out = run('fs_put(LOG_DIR "/np720", "0"); boot();')
        keys = next(ln for ln in out if ln.startswith("KEYS "))
        self.assertNotIn("np720", keys.split()[1].split("+"))
        self.assertIn("gov_depth", keys)

    def test_config_key_not_in_keys(self) -> None:
        # late_tail = 0 / 1 in config-<TITLE>.ini (g_beta_ini_set bit 2): the key decides, not the heal's to turn off
        out = run('g_beta_ini_set = 2; boot();')
        keys = next(ln for ln in out if ln.startswith("KEYS ")).split()[1].split("+")
        self.assertNotIn("late_tail", keys)
        self.assertIn("post_budget", keys)
        self.assertIn("fade_hi", keys)

    def test_release_build_no_state(self) -> None:
        out = run("boot(); boot();", beta=0)
        self.assertEqual(states(out), ["OFF 0 np720_default 0", "FILE none"] * 2)

    def test_parse_format_round_trip(self) -> None:
        out = run(r'''
    BetaExpState s, r;
    memset(&s, 0, sizeof(s));
    s.exp = 1; s.run = 1; s.off = 2; s.crash_sec = 1734567890LL;
    snprintf(s.keys, sizeof(s.keys), "np720+gov_depth");
    char t[384];
    beta_exp_format(t, sizeof(t), &s, "CUSA00512");
    beta_exp_parse(t, &r);
    printf("RT %d %d %d %lld %s\n", r.exp, r.run, r.off, r.crash_sec, r.keys);
    beta_exp_parse("exp = 1\r\nrun = 0\r\nkeys = a+b\r\n", &r);
    printf("CRLF %d %d %s\n", r.exp, r.run, r.keys);
    beta_exp_parse(NULL, &r);
    printf("NULL %d %d %d\n", r.exp, r.run, r.off);
''')
        self.assertIn("RT 1 1 2 1734567890 np720+gov_depth", out)
        self.assertIn("CRLF 1 0 a+b", out)
        self.assertIn("NULL 0 0 0", out)


class TestBetaHealSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.main = read("main.c")

    def test_beta_default_honours_heal(self) -> None:
        self.assertIn("if (!(VCFG_IS_BETA) || g_beta_exp_off) return 0;", fn(self.main, "static int beta_default(const char *name)"))

    def test_plugin_load_order(self) -> None:
        load = self.main[self.main.index("plugin_load enter: title=%s"):]
        pre = self.main[self.main.index("s32 attr_public __attribute__((force_align_arg_pointer)) plugin_load("):]
        self.assertLess(pre.index("check_title_version_upgrade();"), pre.index("beta_exp_heal();"))
        self.assertLess(load.index("beta_exp_heal();"), load.index("flags_note();"))
        self.assertLess(load.index("beta_exp_heal();"), load.index("mem_flags_read();"))
        self.assertLess(load.index("beta_exp_heal();"), load.index("debug_hooks_install();"))
        self.assertEqual(self.main.count("    beta_exp_heal();"), 1)

    def test_steady_from_both_flip_counters(self) -> None:
        flip = fn(self.main, "static void oom_adapt_flip(uint32_t n)")
        self.assertIn("if (n == INJECT_AFTER_FLIPS + 600) beta_exp_steady();", flip)
        self.assertIn("if (n == INJECT_AFTER_FLIPS + 600) oom_fg_off_expire();", flip)   # OOMADAPT unchanged
        self.assertIn("g_flips++;\n    oom_adapt_flip(g_flips);", self.main)
        self.assertIn("uint32_t vf = ++g_vo_submit_flips;\n    oom_adapt_flip(vf);", self.main)

    def test_new_version_deletes_state(self) -> None:
        up = fn(self.main, "static void check_title_version_upgrade(void)")
        self.assertIn('LOG_DIR "/betaexp-%s.ini"', up)

    def test_adapt_writers_untouched(self) -> None:
        # the heal keeps its own file: no adapt writer knows betaexp, and early_crashes / oom_adapt keys stay as they are
        self.assertNotIn("betaexp", read("debug_hooks.h"))
        self.assertNotIn("betaexp", fn(self.main, "static int save_adapt_ini(void)"))


if __name__ == "__main__":
    unittest.main()
