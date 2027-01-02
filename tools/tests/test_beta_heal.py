#!/usr/bin/env python3
"""BETAHEAL: a beta start with the beta defaults on that crashes, hangs after the steady mark (the flip watchdog saw
no flip for BETA_EXP_STALL_TICKS s), or ends before the steady mark for the second start in a row, turns every beta
default off for that title from the next start (classic/source/main.c "beta heal core", beta_exp_heal,
beta_exp_steady, beta_exp_io_tick; state in LOG_DIR/betaexp-<TITLE>.ini). The run marker stays for the whole session:
plugin_unload does not run when the user closes a game, so a quit while the game still flips must not count.

Host-compiled: the core (parse / bad / format / watchdog) and beta_exp_heal + beta_exp_steady + beta_exp_io_tick on an
in-memory file system (sceKernel* stubs), driven start by start: clean starts, one early quit, two early ends in a
row, a late hang, a stall that recovers, a short stall, a rest-mode gap, crashes, an old crash report on the first
start, a crash on an already healed title, an unwritable state file, a state file of the previous format, a flag file
or a config key (not listed in keys), a release build (no state).
Source checks: plugin_load runs beta_exp_heal before the first flag reader, both flip counters reach beta_exp_steady,
the IO thread runs the watchdog before its I/O gate, beta_default honours g_beta_exp_off, a new version deletes the
state, the adapt writers are untouched.
"""
from __future__ import annotations

import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"
OVERLAY = ROOT / "overlay"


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
/* the real overlay/ps4_stat.h on a stub sceKernelStat that fills the FreeBSD-9 bytes the PS4 kernel writes */
#define PS4_STAT_WRAPPERS 1
typedef struct OrbisKernelStat OrbisKernelStat;
static int sceKernelStat(const char *p, OrbisKernelStat *st);
static int sceKernelFstat(int fd, OrbisKernelStat *st) { (void)fd; (void)st; return -1; }
#include "ps4_stat.h"
static char g_title_id[16] = "CUSA00512";
static int g_bench_enabled = 0;
static int g_beta_exp_off = 0;
static int g_beta_ini_set = 0;   /* BETADEF: the config keys a config file set (post_budget 1, late_tail 2, fade_hi 4) */
/* in-memory file system: path, bytes, mtime (seconds, nanoseconds), 512-byte blocks */
typedef struct { char path[96]; char data[1024]; long n; long long mtime; int used; long long nsec, blocks; } F;
static F g_fs[32];
static long long g_now = 1000;
typedef struct { int f; long pos; int used; } FD;
static FD g_fd[16];
static int g_fail_write = 0;   /* 1: opening a file for writing fails (a full or read-only /data) */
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
    if (flags && g_fail_write) return -1;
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
static int sceKernelUsleep(unsigned us) { (void)us; return 0; }
static int sceKernelClose(int fd) { g_fd[fd].used = 0; return 0; }
static int sceKernelMkdir(const char *p, int m) { (void)p; (void)m; return 0; }
static int sceKernelStat(const char *p, OrbisKernelStat *st)
{
    F *f = fs_find(p);
    if (!f) return -1;
    unsigned char *b = (unsigned char *)st;
    long long size = f->n, blocks = f->blocks ? f->blocks : 8;
    memset(b, 0xEE, 120);   /* garbage around the fields read */
    memcpy(b + 40, &f->mtime, 8);   /* st_mtim.tv_sec */
    memcpy(b + 48, &f->nsec, 8);    /* st_mtim.tv_nsec */
    memcpy(b + 72, &size, 8);       /* st_size */
    memcpy(b + 80, &blocks, 8);     /* st_blocks */
    return 0;
}

static void fs_put(const char *p, const char *t) { F *f = fs_make(p); f->n = (long)strlen(t); memcpy(f->data, t, (size_t)f->n); f->mtime = ++g_now; }
static void fs_rm(const char *p) { F *f = fs_find(p); if (f) f->used = 0; }
"""

DRIVER = r"""
static uint64_t g_t = 0;
static uint32_t g_fl = 0;
static void boot(void)
{
    g_beta_exp_off = 0;
    g_bx_armed = 0;
    g_bx_steady = 0;
    g_bx_watch = 0;
    g_bx_w_t = 0;
    memset(&g_bx_w, 0, sizeof(g_bx_w));
    memset(&g_bx, 0, sizeof(g_bx));
    g_fl = 0;
    printf("BOOT\n");
    beta_exp_heal();
    F *f = fs_find(LOG_DIR "/betaexp-CUSA00512.ini");
    printf("OFF %d np720_default %d\n", g_beta_exp_off, beta_default("np720"));
    if (f) {
        BetaExpState d;
        f->data[f->n] = 0;
        beta_exp_parse(f->data, &d);
        printf("FILE exp=%d run=%d off=%d early=%d\n", d.exp, d.run, d.off, d.early);
        printf("KEYS %s\n", d.keys);
    } else printf("FILE none\n");
}
static void crash(void) { fs_put(LOG_DIR "/crash-CUSA00512.txt", "=== CRASH SIGSEGV flips=900\n"); printf("CRASH\n"); }
static void steady(void) { beta_exp_steady(); beta_exp_steady(); }
/* the IO thread: one watchdog second, the game flipping (flip = 1) or not; many passes inside one second */
static void sec(int flip)
{
    for (int i = 0; i < 4; i++) { g_t += 250000ull; if (flip) g_fl += 15; beta_exp_io_tick(g_t, g_fl); }
}
static void play(int s) { for (int i = 0; i < s; i++) sec(1); }
static void hang(int s) { for (int i = 0; i < s; i++) sec(0); }
static void dump(void) { F *f = fs_find(LOG_DIR "/betaexp-CUSA00512.ini"); BetaExpState d; f->data[f->n] = 0; beta_exp_parse(f->data, &d); printf("DISK steady=%d stall=%d early=%d\n", d.steady, d.stall, d.early); }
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
        r = subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-I", str(OVERLAY),
                            str(c), "-o", str(exe)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30).stdout
    return out.splitlines()


def states(lines: list[str]) -> list[str]:
    return [ln for ln in lines if ln.startswith(("OFF ", "FILE "))]


ALL_KEYS = ("load_gate+np_slim+ring_auto+scan_tail+sysflex_probe+sysflex+early_first+gf_ladder+res_plan+"
            "pool_log+np720+valve_flex+gov_depth+flip64+post_only+two_canvas+vout_ahead+lock_rate+spare+tail_arena+post_budget+late_tail+fade_hi")


@unittest.skipUnless(cc(), "no host C compiler")
class TestBetaHealRuns(unittest.TestCase):
    ON = "OFF 0 np720_default 1"
    HEALED = "OFF 1 np720_default 0"

    def test_clean_starts_stay_on(self) -> None:
        # steady, then the user closes the game while it still flips (no exit hook runs): never counts
        out = run("boot(); steady(); play(60); boot(); steady(); play(3); boot();")
        self.assertEqual(states(out), [self.ON, "FILE exp=1 run=1 off=0 early=0"] * 3)
        self.assertIn("KEYS " + ALL_KEYS, out)
        self.assertEqual(sum("flip watchdog armed" in ln for ln in out), 2)   # once per start
        self.assertFalse(any("BETA EXPERIMENTS OFF" in ln for ln in out))
        self.assertFalse(any("stall marker" in ln for ln in out))

    def test_run_marker_stays_after_steady(self) -> None:
        out = run("boot(); steady(); play(5); dump();")
        self.assertIn("DISK steady=1 stall=0 early=0", out)
        self.assertEqual(states(out), [self.ON, "FILE exp=1 run=1 off=0 early=0"])

    def test_one_early_quit_does_not_count(self) -> None:
        # a quit at the title screen (before the steady mark) once, then a normal start: stays on, early back to 0
        out = run("boot(); boot(); steady(); play(2); boot();")
        self.assertEqual(states(out), [self.ON, "FILE exp=1 run=1 off=0 early=0",
                                       self.ON, "FILE exp=1 run=1 off=0 early=1",
                                       self.ON, "FILE exp=1 run=1 off=0 early=0"])
        self.assertTrue(any("ended before the steady mark (1 in a row" in ln for ln in out))
        self.assertFalse(any("BETA EXPERIMENTS OFF" in ln for ln in out))

    def test_two_early_ends_turn_off(self) -> None:
        # hung (or killed) before the steady mark on two starts in a row: off from the third start, until one without them has run
        out = run("boot(); boot(); boot(); boot(); steady(); boot();")
        self.assertEqual(states(out), [self.ON, "FILE exp=1 run=1 off=0 early=0",
                                       self.ON, "FILE exp=1 run=1 off=0 early=1",
                                       self.HEALED, "FILE exp=0 run=0 off=1 early=0",
                                       self.HEALED, "FILE exp=0 run=0 off=1 early=0",
                                       self.ON, "FILE exp=1 run=1 off=0 early=0"])
        off = [ln for ln in out if "BETA EXPERIMENTS OFF after crash #" in ln]
        self.assertEqual(len(off), 1)
        self.assertIn("after crash #1 (the second start in a row that ended before the steady mark", off[0])
        self.assertIn("STAGE BETA EXPERIMENTS OFF: that start ran with " + ALL_KEYS, out)
        self.assertEqual(out.count("KEYS " + ALL_KEYS), 5)   # the healed state keeps the keys of the bad start
        self.assertEqual(sum("flip watchdog armed" in ln for ln in out), 0)   # not armed while off

    def test_two_early_ends_come_back_once(self) -> None:
        # a player who closed the game twice on its first screens leaves the same: the first start without them that runs brings them back
        out = run("boot(); boot(); boot(); steady(); boot(); steady(); boot(); boot(); boot(); steady(); boot();")
        self.assertEqual([ln[:5] for ln in out if ln.startswith("OFF ")], ["OFF 0", "OFF 0", "OFF 1", "OFF 0", "OFF 0", "OFF 0", "OFF 1", "OFF 0"])
        # a game that hangs early with them: tried again once, then off for good
        out = run("boot(); boot(); boot(); steady(); boot(); boot(); boot(); steady(); boot(); steady(); boot();")
        self.assertEqual([ln[:5] for ln in out if ln.startswith("OFF ")], ["OFF 0", "OFF 0", "OFF 1", "OFF 0", "OFF 0", "OFF 1", "OFF 1", "OFF 1"])

    def test_crash_and_late_hang_stay_off(self) -> None:
        for bad in ("boot(); crash();", "boot(); steady(); play(3); hang(30);"):
            out = run(bad + " boot(); steady(); boot(); steady(); boot();")
            self.assertEqual([ln[:5] for ln in out if ln.startswith("OFF ")], ["OFF 0", "OFF 1", "OFF 1", "OFF 1"], bad)

    def test_left_on_the_home_screen_is_no_hang(self) -> None:
        away = "boot(); steady(); play(3); g_game_left = 1; hang(300); "
        self.assertEqual(states(run(away + "boot();"))[2], self.ON)                                         # closed there
        self.assertEqual(states(run(away + "g_game_left = 0; play(5); boot();"))[2], self.ON)               # or played on
        self.assertEqual(states(run(away + "g_game_left = 0; hang(30); boot();"))[2], self.HEALED)          # it hangs when it is in front again
        self.assertEqual(states(run("boot(); steady(); hang(30); g_game_left = 1; hang(9); boot();"))[2], self.HEALED)   # hung first, then closed in the menu
        self.assertEqual(states(run("boot(); steady(); play(3); hang(4); g_game_left = 1; hang(30); boot();"))[2], self.HEALED)   # the menu came 4 s behind the hang

    def test_closed_in_the_ps_menu_is_no_early_end(self) -> None:
        offs = lambda sc: [ln[:5] for ln in run(sc) if ln.startswith("OFF ")]
        self.assertEqual(offs("boot(); beta_exp_left(1); boot(); beta_exp_left(1); boot(); beta_exp_left(1); boot();"), ["OFF 0"] * 4)
        self.assertEqual(offs("boot(); beta_exp_left(1); beta_exp_left(0); boot(); boot();"), ["OFF 0", "OFF 0", "OFF 1"])      # back in the game, and then it ended
        self.assertEqual(offs("boot(); boot(); beta_exp_left(1); boot(); boot();"), ["OFF 0", "OFF 0", "OFF 0", "OFF 1"])       # it does not take back an early end before it
        self.assertEqual(offs("boot(); steady(); beta_exp_left(1); hang(30); boot();"), ["OFF 0", "OFF 1"])                       # behind the steady mark it says nothing
        self.assertEqual(offs("boot(); beta_exp_left(1); crash(); boot();"), ["OFF 0", "OFF 1"])                                 # a crash is a crash

    def test_late_hang_turns_off(self) -> None:
        # review HIGH 1: a hang long after the steady mark (no crash report), then the user closes the game
        out = run("boot(); steady(); play(1800); hang(25); dump(); boot(); boot();")
        self.assertIn("DISK steady=1 stall=1 early=0", out)
        self.assertEqual(states(out)[2:], [self.HEALED, "FILE exp=0 run=0 off=1 early=0"] * 2)
        self.assertTrue(any("after crash #1 (the last start stopped flipping after the steady mark: hung)" in ln for ln in out))
        self.assertEqual(sum("stall marker set" in ln for ln in out), 1)

    def test_stall_that_recovers_does_not_count(self) -> None:
        # a long load without flips: the marker goes back to 0 when the flips resume, a later quit is normal
        out = run("boot(); steady(); hang(30); play(5); dump(); boot();")
        self.assertIn("DISK steady=1 stall=0 early=0", out)
        self.assertEqual(states(out)[2:], [self.ON, "FILE exp=1 run=1 off=0 early=0"])
        self.assertEqual(sum("stall marker set" in ln for ln in out), 1)
        self.assertEqual(sum("stall marker cleared" in ln for ln in out), 1)

    def test_short_stall_does_not_count(self) -> None:
        # 22 s: the longest level load among the five marks in 341 starts of testers (2026-12-24); the limit was 10 s until then
        out = run("boot(); steady(); play(30); hang(24); boot();")
        self.assertEqual(states(out)[2:], [self.ON, "FILE exp=1 run=1 off=0 early=0"])

    def test_rest_mode_gap_is_one_second(self) -> None:
        # rest mode suspends every thread: one IO pass after an hour sees the same flip count once, then flips go on
        out = run("boot(); steady(); play(5); g_t += 3600000000ull; beta_exp_io_tick(g_t, g_fl); play(5); dump(); boot();")
        self.assertIn("DISK steady=1 stall=0 early=0", out)
        self.assertEqual(states(out)[2:], [self.ON, "FILE exp=1 run=1 off=0 early=0"])

    def test_watchdog_off_before_steady(self) -> None:
        # before the steady mark the boot may load without flips: no watchdog, the early rule covers it
        out = run("boot(); hang(60); dump();")
        self.assertIn("DISK steady=0 stall=0 early=0", out)

    def test_crash_after_steady(self) -> None:
        out = run("boot(); steady(); play(10); crash(); boot();")
        self.assertEqual(states(out)[2:], [self.HEALED, "FILE exp=0 run=0 off=1 early=0"])
        self.assertTrue(any("after crash #1 (crash report)" in ln for ln in out))

    def test_crash_before_steady_counts_once(self) -> None:
        out = run("boot(); crash(); boot(); boot();")
        self.assertEqual(sum("after crash #" in ln for ln in out), 1)
        self.assertTrue(any("after crash #1 (crash report)" in ln for ln in out))

    def test_old_crash_report_on_first_start(self) -> None:
        # a crash report from before this state existed (older session / no beta defaults): not counted
        out = run("crash(); boot(); steady(); boot();")
        self.assertEqual(states(out), [self.ON, "FILE exp=1 run=1 off=0 early=0"] * 2)

    def test_crash_report_with_zero_mtime(self) -> None:
        # BUG 1 (base Slim 12-18): a report written over FTP after the steady mark read mtime 0; it still counts
        out = run('boot(); steady(); play(10); crash(); fs_find(LOG_DIR "/crash-CUSA00512.txt")->mtime = 0; boot(); boot();')
        self.assertEqual(states(out)[2:4], [self.HEALED, "FILE exp=0 run=0 off=1 early=0"])
        self.assertEqual(sum("after crash #" in ln for ln in out), 1)
        self.assertTrue(any("crash report /data/bb_probe/crash-CUSA00512.txt stat=0x0 mtime=0" in ln for ln in out))

    def test_crash_report_absent_logs_stat(self) -> None:
        out = run("boot();")
        self.assertTrue(any("crash report /data/bb_probe/crash-CUSA00512.txt stat=0xffffffff" in ln and "sig=0" in ln
                            for ln in out))

    def test_older_build_state_mtime_seen(self) -> None:
        # a state of a build up to 6dfb10f8 stored the plain mtime of the report it had seen: not a new crash
        out = run('crash(); fs_put(LOG_DIR "/betaexp-CUSA00512.ini", "exp = 1\\nrun = 1\\nsteady = 1\\noff = 0\\ncrash = 1001\\n"); '
                  'fs_find(LOG_DIR "/crash-CUSA00512.txt")->mtime = 1001; boot();')
        self.assertEqual(states(out), [self.ON, "FILE exp=1 run=1 off=0 early=0"])

    def test_state_of_build_before_stat_fix_seen(self) -> None:
        # builds up to 4066ebfb read st_mtim.tv_sec from byte 48 (the real nsec) and st_size from byte 80 (the real
        # blocks) and stored beta_crash_sig of those: the same report is not a new crash after the update
        old_sig = (8 << 32) + 777 + 1
        out = run('crash(); F *c = fs_find(LOG_DIR "/crash-CUSA00512.txt"); c->mtime = 5000; c->nsec = 777; c->blocks = 8; '
                  f'fs_put(LOG_DIR "/betaexp-CUSA00512.ini", "exp = 1\\nrun = 1\\nsteady = 1\\noff = 0\\ncrash = {old_sig}\\n"); '
                  'boot(); steady(); boot();')
        self.assertEqual(states(out), [self.ON, "FILE exp=1 run=1 off=0 early=0"] * 2)
        self.assertTrue(any(f"old-sig={old_sig}" in ln for ln in out))

    def test_plain_mtime_state_of_build_before_stat_fix_seen(self) -> None:
        # a state of a build up to 6dfb10f8 holds the plain "mtime" those builds read: the real nsec
        out = run('crash(); F *c = fs_find(LOG_DIR "/crash-CUSA00512.txt"); c->mtime = 5000; c->nsec = 777; '
                  'fs_put(LOG_DIR "/betaexp-CUSA00512.ini", "exp = 1\\nrun = 1\\nsteady = 1\\noff = 0\\ncrash = 777\\n"); boot();')
        self.assertEqual(states(out), [self.ON, "FILE exp=1 run=1 off=0 early=0"])

    def test_real_mtime_and_size_in_signature(self) -> None:
        # the stat fields come from the FreeBSD-9 offsets: mtime 5000 s, size 28 bytes, not nsec or blocks
        out = run('crash(); F *c = fs_find(LOG_DIR "/crash-CUSA00512.txt"); c->mtime = 5000; c->nsec = 777; c->blocks = 8; boot();')
        sig = (28 << 32) + 5000 + 1
        self.assertTrue(any("stat=0x0 mtime=5000 size=28 " in ln and f"sig={sig} " in ln for ln in out), out)

    def test_new_crash_after_stat_fix_state_counts(self) -> None:
        # the state now holds the real signature: a rewritten report (new mtime) is a new crash
        out = run('boot(); steady(); play(10); crash(); F *c = fs_find(LOG_DIR "/crash-CUSA00512.txt"); c->nsec = 777; boot();')
        self.assertEqual(states(out)[2:], [self.HEALED, "FILE exp=0 run=0 off=1 early=0"])

    def test_crash_while_healed(self) -> None:
        out = run("boot(); boot(); boot(); crash(); boot();")
        self.assertEqual(states(out)[-2:], [self.HEALED, "FILE exp=0 run=0 off=1 early=0"])
        self.assertEqual(sum("after crash #" in ln for ln in out), 1)

    def test_new_version_retries(self) -> None:
        # check_title_version_upgrade deletes the state file (source check below): the next start is a first one
        out = run('boot(); boot(); boot(); fs_rm(LOG_DIR "/betaexp-CUSA00512.ini"); boot();')
        self.assertEqual(states(out)[-2:], [self.ON, "FILE exp=1 run=1 off=0 early=0"])

    def test_unwritable_state_turns_off_this_start(self) -> None:
        # review MED 5: no run marker on disk -> no beta default this start (a hang could never be seen)
        out = run("g_fail_write = 1; boot(); steady(); g_fail_write = 0; boot();")
        self.assertEqual(states(out), [self.HEALED, "FILE none", self.ON, "FILE exp=1 run=1 off=0 early=0"])
        self.assertEqual(sum("BETA EXPERIMENTS OFF for this start:" in ln and "not writable" in ln for ln in out), 1)
        self.assertEqual(sum("flip watchdog armed" in ln for ln in out), 0)   # disarmed: its steady() does nothing

    def test_previous_format_state(self) -> None:
        # a state of the first beta21 build (run cleared at the steady mark; run = 1 = hung or killed early): one
        # early end, not off
        out = run('fs_put(LOG_DIR "/betaexp-CUSA00512.ini", "exp = 1\\nrun = 1\\noff = 0\\ncrash = 0\\nkeys = np720\\n"); boot();')
        self.assertEqual(states(out), [self.ON, "FILE exp=1 run=1 off=0 early=1"])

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
    s.exp = 1; s.run = 1; s.steady = 1; s.stall = 1; s.early = 3; s.off = 2; s.crash_sec = 4503601362037587LL;
    snprintf(s.keys, sizeof(s.keys), "%s", "load_gate+np_slim+ring_auto+scan_tail+sysflex_probe+sysflex+early_first+"
             "gf_ladder+res_plan+pool_log+np720+valve_flex+gov_depth+flip64+post_only+two_canvas+vout_ahead+lock_rate+spare+tail_arena+post_budget+late_tail+fade_hi");
    char t[BETA_EXP_TEXT_CAP];
    int n = beta_exp_format(t, sizeof(t), &s, "CUSA00512");
    beta_exp_parse(t, &r);
    printf("RT %d %d %d %d %d %d %lld %d\n", r.exp, r.run, r.steady, r.stall, r.early, r.off, r.crash_sec, n < (int)sizeof(t) && !strcmp(r.keys, s.keys));
    beta_exp_parse("exp = 1\r\nrun = 0\r\nkeys = a+b\r\n", &r);
    printf("CRLF %d %d %s\n", r.exp, r.run, r.keys);
    beta_exp_parse(NULL, &r);
    printf("NULL %d %d %d\n", r.exp, r.run, r.off);
''')
        self.assertIn("RT 1 1 1 1 3 2 4503601362037587 1", out)   # the longest keys still fit the write buffer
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
        self.assertIn("g_flips++;\n    oom_adapt_flip(gate_flips(g_flips));", self.main)
        self.assertIn("uint32_t vf = ++g_vo_submit_flips;\n    oom_adapt_flip(gate_flips(vf));", self.main)

    def test_watchdog_on_io_thread_before_gate(self) -> None:
        io = fn(self.main, "static void *io_thread(void *arg)")
        tick = "beta_exp_io_tick(sceKernelGetProcessTime(), g_flips + g_vo_submit_flips);"
        self.assertEqual(self.main.count(tick), 1)
        self.assertLess(io.index(tick), io.index("if (__atomic_exchange_n(&g_io_gate, 1u, __ATOMIC_ACQUIRE)) continue;"))

    def test_no_run_clear_in_session(self) -> None:
        # the run marker is only ever set or cleared by beta_exp_heal: no exit hook runs on a normal quit
        io = between(self.main, "// BETAHEAL (beta heal core above): the state of this start", "// once per boot from both flip counters")
        self.assertEqual(io.count("g_bx.run = "), 2)   # beta_exp_heal: 0 when off, 1 when armed
        self.assertNotIn("g_bx.run", fn(self.main, "static void beta_exp_steady(void)"))

    def test_new_version_deletes_state(self) -> None:
        up = fn(self.main, "static void check_title_version_upgrade(void)")
        self.assertIn('LOG_DIR "/betaexp-%s.ini"', up)

    def test_adapt_writers_untouched(self) -> None:
        # the heal keeps its own file: no adapt writer knows betaexp, and early_crashes / oom_adapt keys stay as they are
        self.assertNotIn("betaexp", read("debug_hooks.h"))
        self.assertNotIn("betaexp", fn(self.main, "static int save_adapt_ini(void)"))


if __name__ == "__main__":
    unittest.main()
