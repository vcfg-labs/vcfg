#!/usr/bin/env python3
"""Launcher failure notes: dev_verdict() decisions and the R3 retry action (launcher/src).

dev_verdict.h is pure C, host-compiled here. do_retry_game() is cut out of main.c and run against a temp directory.
"""
import ctypes
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

import host_cc  # noqa: E402  (tools/tests)

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
SRC = ROOT / "launcher" / "src"

DV_NONE, DV_CRASH, DV_HINT, DV_NEWVER = 0, 1, 2, 3


def _build(code: str, tmp: pathlib.Path, name: str, extra=()):
    c = tmp / (name + ".c")
    c.write_text(code.replace("@X ", host_cc.EXPORT), encoding="utf-8")   # @X: called from Python
    so = tmp / (name + ".so")
    if not host_cc.find():
        raise unittest.SkipTest("no host C compiler")
    subprocess.run(host_cc.cmd("-shared", "-fPIC", "-Wall", "-Werror", "-I", str(SRC), *extra, str(c), "-o", str(so)),
                   check=True, capture_output=True, text=True)
    return ctypes.CDLL(str(so))


class In(ctypes.Structure):
    _fields_ = [("has_crash", ctypes.c_int), ("crash_t", ctypes.c_long), ("proof_t", ctypes.c_long),
                ("safe_state", ctypes.c_int), ("fail_memo", ctypes.c_int),
                ("crash_ver", ctypes.c_char_p), ("game_ver", ctypes.c_char_p), ("inst_ver", ctypes.c_char_p)]


class Out(ctypes.Structure):
    _fields_ = [("crash_live", ctypes.c_int), ("state", ctypes.c_int)]


WRAP = r'''
#include "dev_verdict.h"
@X DevVerdict wrap_verdict(const DevVerdictIn *in) { return dev_verdict(in); }
@X long wrap_flips(const char *s) { return dv_max_flips(s); }
@X int wrap_proves(const char *s) { return dv_log_proves_start(s); }
'''


class TestDevVerdict(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        cls.lib = _build(WRAP, cls.tmp, "verdict")
        cls.lib.wrap_verdict.argtypes = [ctypes.POINTER(In)]
        cls.lib.wrap_verdict.restype = Out
        cls.lib.wrap_flips.argtypes = [ctypes.c_char_p]
        cls.lib.wrap_flips.restype = ctypes.c_long
        cls.lib.wrap_proves.argtypes = [ctypes.c_char_p]

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def v(self, **kw) -> Out:
        d = dict(has_crash=0, crash_t=0, proof_t=0, safe_state=0, fail_memo=0,
                 crash_ver=b"", game_ver=b"", inst_ver=b"")
        d.update(kw)
        return self.lib.wrap_verdict(ctypes.byref(In(**d)))

    def test_fresh_crash(self) -> None:
        r = self.v(has_crash=1, crash_t=100, proof_t=0)
        self.assertEqual((r.crash_live, r.state), (1, DV_CRASH))

    def test_crash_with_unknown_times_stays_a_crash(self) -> None:
        self.assertEqual(self.v(has_crash=1, crash_t=0, proof_t=500).state, DV_CRASH)
        self.assertEqual(self.v(has_crash=1, crash_t=500, proof_t=0).state, DV_CRASH)

    def test_old_crash_then_good_start(self) -> None:
        r = self.v(has_crash=1, crash_t=100, proof_t=200)
        self.assertEqual((r.crash_live, r.state), (0, DV_NONE))
        self.assertEqual(self.v(has_crash=1, crash_t=200, proof_t=200).state, DV_CRASH)   # not strictly later
        # the crash handler flushes the same start's trace right after the report: not a later good start
        self.assertEqual(self.v(has_crash=1, crash_t=200, proof_t=203).state, DV_CRASH)

    def test_safe_state_one_and_two_are_hints(self) -> None:
        for s in (1, 2):
            r = self.v(safe_state=s)
            self.assertEqual((r.crash_live, r.state), (0, DV_HINT))
        self.assertEqual(self.v(safe_state=0).state, DV_NONE)

    def test_safe_state_with_live_crash_is_a_crash(self) -> None:
        self.assertEqual(self.v(safe_state=2, has_crash=1, crash_t=5).state, DV_CRASH)

    def test_failure_on_older_plugin_says_try_again(self) -> None:
        r = self.v(has_crash=1, crash_ver=b"2.36", inst_ver=b"2.37-beta21")
        self.assertEqual(r.state, DV_NEWVER)
        self.assertEqual(self.v(safe_state=1, game_ver=b"2.36", inst_ver=b"2.37").state, DV_NEWVER)
        self.assertEqual(self.v(fail_memo=1, game_ver=b"2.36", inst_ver=b"2.37").state, DV_NEWVER)
        self.assertEqual(self.v(has_crash=1, crash_ver=b"2.37", inst_ver=b"2.37").state, DV_CRASH)

    def test_rollback_is_not_a_new_version(self) -> None:
        order = [b"2.36", b"2.37-beta9", b"2.37-beta21", b"2.37", b"2.38-beta1", b"2.38", b"2.100"]
        for i, old in enumerate(order):
            for j, inst in enumerate(order):
                want = DV_NEWVER if j > i else DV_CRASH
                self.assertEqual(self.v(has_crash=1, crash_ver=old, inst_ver=inst).state, want, f"{old} -> {inst}")

    def test_crash_version_wins_over_game_version(self) -> None:
        r = self.v(has_crash=1, crash_ver=b"2.37", game_ver=b"2.36", inst_ver=b"2.37")
        self.assertEqual(r.state, DV_CRASH)

    def test_unknown_version_never_claims_new(self) -> None:
        self.assertEqual(self.v(has_crash=1, crash_ver=b"2.36", inst_ver=b"").state, DV_CRASH)
        self.assertEqual(self.v(has_crash=1, crash_ver=b"", game_ver=b"", inst_ver=b"2.37").state, DV_CRASH)
        self.assertEqual(self.v(safe_state=1, game_ver=b"2.36", inst_ver=b"dev").state, DV_HINT)
        self.assertEqual(self.v(safe_state=1, game_ver=b"dev", inst_ver=b"2.37").state, DV_HINT)

    def test_no_failure_no_new_version(self) -> None:
        self.assertEqual(self.v(game_ver=b"2.36", inst_ver=b"2.37").state, DV_NONE)

    def test_launcher_version_is_not_the_plugin_version(self) -> None:
        # only the installed plugin version reaches the verdict, never the launcher's own version
        r = self.v(has_crash=1, crash_ver=b"2.37-beta20", inst_ver=b"2.37-beta20")
        self.assertEqual(r.state, DV_CRASH)
        main_c = (SRC / "main.c").read_text(encoding="utf-8")
        self.assertIn("vi.inst_ver = g_plugin_ver;", main_c)
        self.assertNotIn("inst_ver = a->version", main_c)
        # a pushed dev set has no version record: unknown, not the PKG's version
        self.assertIn('snprintf(g_plugin_ver, sizeof(g_plugin_ver), "%s", dev_plugins_state() == 1 ? "" : info.installed_ver);', main_c)

    def test_frame_stamps(self) -> None:
        self.assertEqual(self.lib.wrap_flips(b"1.0 [t:1 f:30] a\n6.6 [t:2 f:121] b\n"), 121)
        self.assertEqual(self.lib.wrap_flips(b"no stamps"), -1)
        self.assertEqual(self.lib.wrap_proves(b"[t:1 f:119] x"), 0)
        self.assertEqual(self.lib.wrap_proves(b"[t:1 f:120] x"), 1)
        self.assertEqual(self.lib.wrap_proves(b"LADDER step 2 ..."), 1)


RETRY_STUBS = r'''
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#ifdef _WIN32
#include <io.h>
#include <stdint.h>
struct dirent { char d_name[260]; };
typedef struct { intptr_t h; struct _finddata_t fd; int first; struct dirent ent; } DIR;
static DIR *opendir(const char *path)
{
    char pat[1024];
    snprintf(pat, sizeof(pat), "%s/*", path);
    DIR *d = (DIR *)calloc(1, sizeof(DIR));
    if (!d) return NULL;
    d->h = _findfirst(pat, &d->fd);
    if (d->h == -1) { free(d); return NULL; }
    d->first = 1;
    return d;
}
static struct dirent *readdir(DIR *d)
{
    if (!d) return NULL;
    if (d->first) d->first = 0;
    else if (_findnext(d->h, &d->fd) != 0) return NULL;
    snprintf(d->ent.d_name, sizeof(d->ent.d_name), "%s", d->fd.name);
    return &d->ent;
}
static int closedir(DIR *d)
{
    if (!d) return -1;
    _findclose(d->h);
    free(d);
    return 0;
}
#else
#include <dirent.h>
#endif
#include "checkup.h"
typedef struct { char id[12]; struct { int has_crash, safe_state; } dev; } Game;
#define VCFG_VERSION "dev"
static char g_plugin_ver[32];
static int g_crash, g_safe;
@X void after(int has_crash, int safe_state) { g_crash = has_crash; g_safe = safe_state; }
typedef struct { int ngames, sel, turned_off; char status[160]; Game games[2]; } App;
static int g_refreshed;
static char g_status[160];
@X const char *last_status(void) { return g_status; }
static void addlog(App *a, const char *m) { (void)a; (void)m; }
static int file_exists(const char *p) { FILE *f = fopen(p, "rb"); if (f) fclose(f); return f != NULL; }
static void refresh_dev_status(Game *g) { (void)g; g_refreshed++; }
static unsigned char *read_all(const char *p, size_t *n)
{
    FILE *f = fopen(p, "rb"); if (!f) return NULL;
    unsigned char *b = calloc(1, 4096); *n = fread(b, 1, 4095, f); fclose(f); return b;
}
static int write_all(const char *p, const void *d, size_t n) { FILE *f = fopen(p, "wb"); if (!f) return -1; fwrite(d, 1, n, f); fclose(f); return 0; }
@BODY@
@X int paused(const char *id) { return (int)game_paused(id, 0); }
@X int gave_up(const char *id) { return game_paused(id, 0) != 0; }
@X void run_retry(const char *id, int *turned_off, int *refreshed)
{
    App a; memset(&a, 0, sizeof(a)); g_refreshed = 0;
    a.ngames = 1; snprintf(a.games[0].id, sizeof(a.games[0].id), "%s", id);
    a.games[0].dev.has_crash = g_crash; a.games[0].dev.safe_state = g_safe;
    do_retry_game(&a);
    snprintf(g_status, sizeof(g_status), "%s", a.status);
    *turned_off = a.turned_off; *refreshed = g_refreshed;
}
'''


class TestRetryAction(unittest.TestCase):
    ID = "CUSA03173"

    @classmethod
    def setUpClass(cls) -> None:
        src = (SRC / "main.c").read_text(encoding="utf-8")
        m = re.search(r"static void do_retry_game\(App \*a\)\n\{.*?\n\}\n", src, re.S)
        assert m, "do_retry_game not found"
        cls.body = m.group(0)
        parts = []
        for head in (r"static int ini_int\(", r"static int say_off\(App \*a\)\n", r"static const char \*const k_note\[\]", r"enum \{ NOTE_ADAPT",
                     r"static int size_refused\(const char \*rec, const char \*id\)\n", r"static int size_crashes\(",   # with size_ask_again behind it
                     r"static int note_gave_up\(int i, const char \*id, char \*path, size_t cap\)\n", r"static int has_note\(", r"static int strike_off\(", r"static int crash_hold\(", r"static int vectors_ask_again\(", r"static const char \*const k_lost\[\]", r"static unsigned game_paused\("):
            p = re.search(head + (r"[^\n]*\n" if "k_note" in head or "NOTE_" in head else r".*?\n\}\n"), src, re.S)
            assert p, head + " not found"
            parts.append(p.group(0))
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        cls.cfg = cls.tmp / "cfg"
        code = RETRY_STUBS.replace("@BODY@", "".join(parts) + cls.body)
        # CFGDIR relative to the current directory: do_retry_game formats it into char fmt[64], enough for the console's
        # path, too short for a Windows temporary directory
        cls.cwd = os.getcwd()
        os.chdir(cls.tmp)
        cls.lib = _build(code, cls.tmp, "retry", extra=['-DCFGDIR="cfg"'])
        cls.lib.run_retry.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
        cls.lib.last_status.restype = ctypes.c_char_p

    @classmethod
    def tearDownClass(cls) -> None:
        os.chdir(cls.cwd)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self) -> None:
        shutil.rmtree(self.cfg, ignore_errors=True)
        self.cfg.mkdir()
        self.lib.after(0, 0)

    def put(self, *names: str) -> None:
        for n in names:
            (self.cfg / n.replace("<id>", self.ID)).write_text("x\n")

    def run_retry(self):
        off, ref = ctypes.c_int(), ctypes.c_int()
        self.lib.run_retry(self.ID.encode(), ctypes.byref(off), ctypes.byref(ref))
        return off.value, ref.value

    def test_clears_notes_keeps_settings(self) -> None:
        gone = ["safe-<id>.state", "safe-<id>.boot", "regdefer-<id>", "adapt-<id>.ini", "state-<id>.ini",
                "classic-<id>.auto", "late60-<id>.strike", "camvec-<id>.strike", "pro_try-<id>.strike",
                "pro_cls-<id>.strike", "netpool-<id>.nopool", "netpool_scan-<id>.refused",
                "scanout-<id>.miss", "early-<id>.strike", "rmode-<id>.txt", "uncap-<id>.txt"]
        kept = ["config-<id>.ini", "tile_<id>", "boot-<id>.txt", "trace-<id>.txt", "vcfg_ver_<id>",
                "scanout-<id>.early", "vcfg_launcher.ini", "config-CUSA00001.ini", "safe-CUSA00001.state"]
        self.put(*gone, *kept, "crash-<id>.txt")
        self.lib.after(1, 0)
        self.assertEqual(self.run_retry(), (0, 1))
        for n in gone:
            self.assertFalse((self.cfg / n.replace("<id>", self.ID)).exists(), n)
        for n in kept:
            self.assertTrue((self.cfg / n.replace("<id>", self.ID)).exists(), n)

    def test_a_way_to_memory_closed_by_a_crash_is_shown_and_retried(self) -> None:
        # until 2026-12-29 neither CHECK-UP nor RETRY knew these marks: the picture in the title's memory stayed off for the whole version
        for name in ("tailscan", "spare", "spare_swap", "borrow"):
            f = self.cfg / f"{name}-{self.ID}.lost"
            f.write_text("a session with it crashed v=0.0-other\n")
            self.assertEqual(self.lib.paused(self.ID.encode()), 0, name)
            f.write_text("a session with it crashed v=dev\n")
            self.assertEqual(self.lib.paused(self.ID.encode()), 16, name)   # CUP_PART
            self.run_retry()
            self.assertFalse(f.exists(), name)
            self.assertEqual(self.lib.paused(self.ID.encode()), 0, name)

    def test_retry_searches_for_vectors_again(self) -> None:
        # "none 2": two starts of this version searched to the end. What was found stays, and the plugin's stamp stays the last line
        head = f"gvcache 2\ntitle {self.ID}\nver 01.00\nfails 0\n"
        z = "z 08a2710000 fmt 3 num 7 w 1920 h 1080 pitch 2048 alloch 1152 tile 0 zrev 1\n"
        end = "scene 1280\nsearch dev 5\n"
        for name in (f"gvcache-{self.ID}.txt", f"gvcache-{self.ID}-full.txt", f"gvcache-{self.ID}-1280.txt"):
            (self.cfg / name).write_bytes((head + z + "vfails 2\nvfttl 3\nnone 2\nban 08c5120000 3\n" + end).encode())
        other = self.cfg / "gvcache-CUSA00001.txt"
        other.write_bytes((head + "none 2\n" + end).encode())
        found = self.cfg / f"gvcache-{self.ID}-1920.txt"
        found.write_bytes((head + z + end).encode())
        self.run_retry()
        for name in (f"gvcache-{self.ID}.txt", f"gvcache-{self.ID}-full.txt", f"gvcache-{self.ID}-1280.txt"):
            self.assertEqual((self.cfg / name).read_bytes().decode(), head + z + "ban 08c5120000 3\n" + end, name)
        self.assertIn(b"none 2", other.read_bytes())
        self.assertEqual(found.read_bytes().decode(), head + z + end)

    def test_retry_knows_every_mark_of_the_plugin(self) -> None:
        # a new part of the plugin that can give up in a game has to be told to the app too
        marks = set()
        for p in (SRC.parents[1] / "classic" / "source").glob("*.[ch]"):
            marks |= set(re.findall(r'"/([a-z0-9_]+-%s\.(?:lost|strike|nopool|refused|low|auto|miss|state))\b', p.read_text(encoding="utf-8", errors="replace")))
        self.assertGreater(len(marks), 12)
        src = (SRC / "main.c").read_text(encoding="utf-8")
        known = set(re.findall(r'"([a-z0-9_]+-%s[^"]*)"', src[src.index("*const k_lost[]"):src.index("#define LOST_N")] + self.body))
        self.assertEqual(sorted(marks - known), [])

    def test_a_refused_render_size_can_be_retried(self) -> None:
        # the place works, a start at this size failed: "not at this size, choose another one", and nothing brought it back (review of 2026-12-25)
        f, c = self.cfg / f"rmode-{self.ID}.txt", self.cfg / f"config-{self.ID}.ini"
        line = "title %s list 1234 app 01.24 none 0 pick %d ok 8 open -1 mode %d seen 0 again 0 crash 0 tried %s end\n"
        for pick, tried, mode, want in ((5, "5:2", 1, 1), (5, "5:2", 3, 0), (5, "3:1,15:2,5:10", 1, 1), (5, "3:1,15:2,5:10", 3, 1), (5, "3:1,15:2,5:10", 2, 0), (5, "15:2", 1, 0),
                                        (5, "-", 1, 0), (-1, "5:2", 1, 0), (5, "5:2", 0, 0)):
            f.write_text(line % (self.ID, pick, max(mode, 1), tried) + line % (self.ID, 5, 1, "5:30"))    # the second line is an older version of the game
            c.write_text(f"framegen=1\nrender_mode={mode}\n")
            self.assertEqual(self.lib.gave_up(self.ID.encode()), want, (pick, tried, mode))
        f.write_text(line % (self.ID, 5, 1, "5:2"))
        c.write_text("framegen=1\nrender_mode=1\n")
        self.run_retry()
        self.assertFalse(f.exists())
        self.assertTrue(c.exists())
        self.assertEqual(self.lib.gave_up(self.ID.encode()), 0)

    def test_retry_goes_on_with_the_search_for_a_size(self) -> None:
        # render_mode.h stops after two crashed trials ("crashed 2" behind "end"). RETRY asks again: the count goes, the marks of what died stay.
        # Until 2026-12-28 the record was deleted, so the search began with the places that had crashed already
        f, c, crash = self.cfg / f"rmode-{self.ID}.txt", self.cfg / f"config-{self.ID}.ini", self.cfg / f"crash-{self.ID}.txt"
        line = "title %s list 1234 app 01.24 none %d pick %d ok %d open 4 mode 3 seen 1 again 0 crash 77 tried %s end%s\n"
        old = (line % (self.ID, 0, 5, 9, "-", " crashed 2")).replace("1234", "9999")   # another version of the game
        c.write_text("render_mode=3\n")
        #    none pick ok tried   end          died report -> gave up before, the end of the line after RETRY (None: the record is gone)
        for none, pick, ok, tried, end, died, report, gave, want in (
                (0, -1, 0, "1:8,3:8", " crashed 2", 0, 0, 1, ""), (0, -1, 0, "1:8,3:8", " crashed 2", 1, 1, 1, " retry"), (0, -1, 0, "1:8", " scaler crashed 2 left", 1, 1, 1, " scaler left retry"),
                (0, -1, 0, "1:8", " crashed 1", 1, 1, 0, " retry"),   # the second crash, the plugin has not counted it yet
                (0, 5, 3, "5:4", " crashed 2", 0, 0, 1, ""),          # 1600x900 works, two others crashed, a third is chosen
                (0, -1, 0, "1:8", "", 1, 1, 0, " retry"), (0, 5, 8, "1:8", "", 1, 1, 0, " retry"),   # the first crash; only a menu was seen
                (0, -1, 0, "1:8", " crashed 1", 0, 0, 0, " crashed 1"),   # RETRY for something else
                (0, 5, 9, "1:8", "", 1, 1, 0, None),                # it works in the scene and the game crashed: as ever
                (1, -1, 0, "0:1", " small counts", 0, 0, 1, None), (1, -1, 0, "0:1", " flat 3 counts", 0, 0, 1, None), (0, -1, 0, "-", " flat 2 counts", 0, 0, 0, " flat 2 counts"),   # the code that asks for the size: of no use
                (1, -1, 0, "1:8,3:8", " crashed 2", 0, 0, 1, None), (0, 5, 3, "5:8", " crashed 2", 0, 0, 1, None)):   # everything tried; this very size
            case = (none, pick, ok, tried, end, died, report)
            f.write_text(line % (self.ID, none, pick, ok, tried, end) + old)
            crash.unlink(missing_ok=True)
            if report:
                crash.write_text("report\n")
            self.lib.after(died, 0)
            self.assertEqual(self.lib.gave_up(self.ID.encode()), gave, case)
            self.run_retry()
            self.assertEqual(f.read_text() if f.exists() else None, None if want is None else line % (self.ID, none, pick, ok, tried, want) + old, case)
            self.assertEqual(self.lib.gave_up(self.ID.encode()), 0, case)
            self.assertFalse(crash.exists())
            f.unlink(missing_ok=True)

    def test_a_menu_row_that_gave_up_can_be_retried(self) -> None:
        # rmode- / uncap-<TITLE>.txt with "none 1": the rows were hidden until the file was deleted by hand (review 4, 11 c)
        line = "title %s app 01.24 list 1234 none %d fast 0 end\n"
        for name in ("rmode", "uncap"):
            f = self.cfg / f"{name}-{self.ID}.txt"
            self.assertEqual(self.lib.gave_up(self.ID.encode()), 0)
            f.write_text(line % (self.ID, 0))
            self.assertEqual(self.lib.gave_up(self.ID.encode()), 0)
            f.write_text(line % (self.ID, 1))
            self.assertEqual(self.lib.gave_up(self.ID.encode()), 1)
            self.run_retry()
            self.assertFalse(f.exists())
        # the 1080p generated frame and the pool of the game's own: no text, the file alone says so (review 15, 3)
        for name in ("scanout-<id>.lost", "ownpool-<id>.low"):
            self.assertEqual(self.lib.gave_up(self.ID.encode()), 0)
            self.put(name)
            self.assertEqual(self.lib.gave_up(self.ID.encode()), 1)
            self.assertEqual(self.lib.gave_up(b"CUSA00001"), 0)
            self.run_retry()
        self.assertEqual(self.lib.gave_up(self.ID.encode()), 0)
        main_c = (SRC / "main.c").read_text(encoding="utf-8")
        self.assertIn("in->paused = game_paused(g->id, safe);", main_c)

    def test_what_works_stays(self) -> None:
        # review 16, 3: RETRY was offered for .lost / .low and took the found Render scale and Unlock FPS with it
        good = {"rmode": "title X list 1234 app 01.24 none 0 pick 3 ok 1 end\n", "uncap": "title X app 01.24 list 1234 none 0 fast 0 pick 1 sure 1 end\n",
                "pad": "pad hook: tries 1 none 0 \n", "adapt": "adapt_ver = 234\nearly_crashes = 1\nshave2_failed = 1\n",
                "memstrike": "crash = 1766500000\n", "betaexp": "exp = 1\nrun = 1\nsteady = 1\nstall = 0\nearly = 0\noff = 0\ncrash = 0\nkeys = np_slim\n"}
        bad = {"rmode": good["rmode"].replace("none 0", "none 1"), "uncap": good["uncap"].replace("none 0", "none 1"),
               "pad": "pad hook: tries 4 none 1 \n", "adapt": "early_crashes = 2\nframegen = 0\n",
               "memstrike": "crash = 1766500000\nsysflex_off = 1\n", "betaexp": good["betaexp"].replace("off = 0", "off = 1")}
        # one line per version of the game, the running one first (review 17, 4): an older version that did not take it is no verdict
        for n in ("rmode", "uncap"):
            good[n], bad[n] = good[n] + bad[n].replace("1234", "9999"), bad[n] + good[n].replace("1234", "9999")
        path = {n: self.cfg / f"{n}-{self.ID}.{'txt' if n in ('rmode', 'uncap', 'pad') else 'ini'}" for n in good}
        for has_crash, safe_state in ((0, 0), (0, 1), (0, 2), (1, 0)):
            died = has_crash or safe_state == 2   # 1 = a late start, no failure
            for one in (None, *good):   # one of them has given up
                for n, f in path.items():
                    f.write_text(bad[n] if n == one else good[n])
                self.put("scanout-<id>.lost", "ownpool-<id>.low", "netpool-<id>.nopool")
                self.lib.after(has_crash, safe_state)
                self.run_retry()
                self.assertEqual(self.lib.gave_up(self.ID.encode()), 0)   # what is left does not offer the button
                for n, f in path.items():
                    self.assertEqual(f.exists(), not (died or n == one), (n, one, has_crash, safe_state))
                self.assertEqual([p.name for p in self.cfg.iterdir() if p not in path.values()], [])
        for n in bad:   # a verdict offers it, alone
            for f in self.cfg.iterdir():
                f.unlink()
            path[n].write_text(bad[n])
            self.assertEqual(self.lib.gave_up(self.ID.encode()), 1, n)
        path["adapt"].write_text("oom_adapt = 1\noom_fg_off = 1\noom_safe_prev = 0\n")   # FG off after two crashes without memory
        self.lib.after(0, 0)
        self.run_retry()
        self.assertFalse(path["adapt"].exists())

    def test_crash_file_is_renamed_not_deleted(self) -> None:
        (self.cfg / f"crash-{self.ID}.txt").write_text("new crash\n")
        (self.cfg / f"crash-{self.ID}.prev.txt").write_text("older crash\n")
        self.run_retry()
        self.assertFalse((self.cfg / f"crash-{self.ID}.txt").exists())
        self.assertEqual((self.cfg / f"crash-{self.ID}.prev.txt").read_text(), "new crash\n")

    def test_a_note_that_stays_is_reported(self) -> None:
        d = self.cfg / f"safe-{self.ID}.state"   # remove() fails: a non-empty directory; on Windows an open file
        if os.name == "nt":
            with open(d, "w"):
                self.run_retry()
            self.assertIn("COULD NOT BE CLEARED", self.lib.last_status().decode())
            d.unlink()
        else:
            d.mkdir()
            (d / "x").write_text("x")
            self.run_retry()
            self.assertIn("COULD NOT BE CLEARED", self.lib.last_status().decode())
            shutil.rmtree(d)
        self.put("safe-CUSA00001.state")
        self.run_retry()
        self.assertIn("NOTES CLEARED", self.lib.last_status().decode())

    def test_does_nothing_when_vcfg_is_off(self) -> None:
        self.put("vcfg_off", "safe-<id>.state", "crash-<id>.txt", "config-<id>.ini")
        self.assertEqual(self.run_retry(), (1, 0))
        for n in ("safe-<id>.state", "crash-<id>.txt", "config-<id>.ini"):
            self.assertTrue((self.cfg / n.replace("<id>", self.ID)).exists(), n)

    def test_never_names_user_settings(self) -> None:
        self.assertNotIn("config-", self.body)
        self.assertNotIn("tile_", self.body)

    def test_wired_to_r3_only_when_there_is_something_to_retry(self) -> None:
        app_c = (SRC / "app.c").read_text(encoding="utf-8")
        app_h = (SRC / "app.h").read_text(encoding="utf-8")
        main_c = (SRC / "main.c").read_text(encoding="utf-8")
        self.assertIn("PAD_R3 = 0x04", app_h)
        self.assertIn("if (b & PAD_R3 && g->cu.in.paused) return ACT_RETRY_GAME;", app_c)
        self.assertIn("act == ACT_RETRY_GAME) do_retry_game(a)", main_c)


if __name__ == "__main__":
    unittest.main()
