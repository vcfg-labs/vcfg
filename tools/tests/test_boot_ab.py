#!/usr/bin/env python3
"""Host tests for tools/shot/boot_ab.py: fake console, fake capture, fake time. No network: any socket raises."""
import contextlib
import hashlib
import io
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(os.environ.get("VCFG_TEST_ROOT", str(Path(__file__).resolve().parents[2]))).resolve()
sys.path[:0] = [str(ROOT / "tools" / "shot"), str(Path(__file__).resolve().parent)]
import l3_standin   # noqa: E402

NO_STAND = l3_standin.install(ROOT)
if NO_STAND:
    print("SKIPPED: two checks of the list of what a stand lacks, needs tools/pipeline/l3/stand_queue.py (not public)", flush=True)
import boot_ab as B   # noqa: E402

T = "CUSA18723"
_rng = np.random.default_rng(1)
_art = {k: np.kron(_rng.integers(40, 220, (9, 16, 3)), np.ones((20, 20, 1))) for k in ("splash", "menu", "title", "g0", "g1", "g2")}
_n = [0]


def png(name, noise=0.0, toast=False):
    if name is None:
        return None
    a = {"black": np.full((180, 320, 3), 16.0), "blue": np.zeros((180, 320, 3)) + [0, 0, 255]}.get(name)
    a = (_art[name] if a is None else a).copy()
    if toast:
        a[10:50, 10:120] = 250
    if noise:
        a += _rng.normal(0, noise, a.shape)
    b = io.BytesIO()
    Image.fromarray(a.clip(0, 255).astype(np.uint8)).save(b, "PNG")
    return b.getvalue()


def moving(_s):
    _n[0] += 1
    return f"g{_n[0] % 3}"


class Clock:
    def __init__(self):
        self.t, self.run = float(int(time.time())), None

    def time(self):
        return self.t

    def sleep(self, s):
        end = self.t + s
        while self.t < end:
            self.t += min(1.0, end - self.t)
            r = self.run
            if r and r.sampler and r.con.began is not None and int(self.t) % 2 == 0 and not r.sampler._halt.is_set():
                r.sampler.tick()


class Con:
    """A console on which the splash ends after 12 s, unless a test changes it."""

    def __init__(self, clock, installed):
        self.c, self.disk = clock, dict(installed)
        self.calls, self.klog, self.began, self.title = [], "", None, ""
        self.names, self.crash, self.probe = ["probe.log"], {"crash-%s.txt" % T: "old"}, "old line\n"
        self.st, self.front, self.launch_rc, self.kill_rc, self.push_out = None, ("VCTL-APPID", 0), (0, 0x60015F0C), 0, "ok"
        self.state, self.connected, self.payload_logged, self.lacks = {"adapt-%s.ini" % T: b"a"}, True, True, []
        self.build, self.built_log = ("x", "classic"), True
        self.leave, self.screen, self.receiver, self.at, self.n = 12, None, True, {}, 0
        self.inert = self.plugin = True

    def log(self, text):
        self.klog += time.strftime("%H:%M:%S", time.localtime(self.c.t)) + ".000 " + text + "\n"

    def since(self):
        return None if self.began is None else self.c.t - self.began

    def tick(self):
        s = self.since()
        if s is None:
            return
        if self.leave is not None and s >= self.leave and not self.left:
            self.left = True
            self.log("<118>[SceShellUI] I/PSM.UI : OnFocusActiveSceneChanged [SplashScreen : SplashScreenScene] -> [AppScreen : X]")
        for at in sorted(k for k in self.at if s >= k):
            self.at.pop(at)(self)

    def status(self):
        self.tick()
        return self.st if self.st is not None else {"state": "HTTP/1.1 200 Ok", "code": "200", **({"title": self.title} if self.title else {})}

    def klog_alive(self):
        return self.receiver

    def klog_connected(self):
        return self.connected

    def missing(self, _t):
        return self.lacks

    def title_files(self, _t):
        return dict(self.state)

    def state_restore(self, _t, base):
        self.calls.append("state_restore")
        self.state = dict(base)

    def klog_mark(self):
        return len(self.klog)

    def klog_since(self, m):
        self.tick()
        return self.klog[m:]

    def installed(self, names):
        return {n: self.disk.get(n, "") for n in names}

    def bb_names(self):
        return list(self.names)

    def crash_files(self, _t):
        return dict(self.crash)

    def probe_log(self):
        return self.probe

    def collect(self, _t, out):
        self.calls.append("collect")
        (out / "probe.log").write_text(self.probe)
        return ["probe.log"], []

    def front_app(self):
        self.calls.append("front_app")
        if self.payload_logged:
            self.log("[GoldHEN] <payloader> accepted a new payload")
        return self.front

    def clear_commands(self):
        self.calls.append("clear")

    def push(self, arm, _log):
        self.calls.append("push " + arm.name)
        if self.push_out == "ok":
            self.disk.update(arm.sha)
        return self.push_out, "last words"

    def off_put(self):
        self.calls.append("off_put")
        self.names.append(B.OFF_NAME)

    def off_remove(self):
        self.calls.append("off_remove")
        self.names.remove(B.OFF_NAME)

    def launch(self, title):
        self.calls.append("launch")
        self.n += 1
        self.began, self.left = self.c.t, False
        self.log("<118>[SceShellUI] I/PSM.UI : OnFocusActiveSceneChanged [ContentAreaScene : C] -> [SplashScreen : SplashScreenScene]")
        self.c.sleep(5)
        if self.launch_rc[0] == 0:
            self.log(f"<118>[Syscore App] createApp {title}")
            self.title = title
            if B.OFF_NAME in self.names:
                if self.inert:
                    self.log(f"[bb_probe] inert: /data/bb_probe/vcfg_off present for '{title}' -> skipping hooks")
            elif self.plugin:
                if self.built_log:
                    self.probe += "CLASSIC_BUILD version=%s\n" % self.build[0]
                    self.log(f"5.7 [t:2 f:0] plugin_load enter: title={title} (family=x) version={self.build[0]} engine={self.build[1]} neo=0")
                self.probe += (f"start {title}\nFGSTATE on f=180 n=1\nTHUMB f=1 t=2 luma=5 motion=340 src=x\n"
                               "CADENCE (vblanks on screen) mid 1:60 2:0 3:0 4+:0 | real 1:60 2:0 3:0 4+:0 | refresh 59.9 Hz\n")
        return self.launch_rc

    def kill(self, _t, app):
        self.calls.append(f"kill {app:08x}")
        if self.kill_rc == 0:
            self.title, self.began = "", None
        return self.kill_rc


class Capture:
    def __init__(self, con):
        self.con = con

    def grab(self):
        s = self.con.since()
        if s is None:
            return png("menu", 3), ""
        self.con.tick()
        if self.con.screen:
            got = self.con.screen(s)
        else:
            got = "splash" if self.con.leave is None or s < self.con.leave else moving(s)
        return (got if isinstance(got, bytes) else png(got, 3)), ""


SENDS = ("launch", "kill", "push", "off_put", "off_remove", "clear", "front_app", "state_restore")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.backup = self.d / "app.db"
        self.backup.write_bytes(b"SQLite format 3\0rest")
        self.arms = B.load_arms(self.arms_file("A", "B", "off"))
        real = socket.socket.connect
        self.addCleanup(setattr, socket.socket, "connect", real)

        def deny(*_a):
            raise AssertionError("network access")
        socket.socket.connect = deny

    def arms_file(self, *names, **over):
        arms = []
        for n in names:
            if n == "off":
                arms.append({"name": "off", "plugin": "off"})
                continue
            t = self.d / n
            sha = {}
            for rel, inst in (("build/vcfg/vcfg.prx", "vcfg16.prx"), ("build/classic/vcfg_classic.prx", "vcfg_classic51.prx")):
                (t / rel).parent.mkdir(parents=True, exist_ok=True)
                (t / rel).write_bytes(f"{n} {rel}".encode())
                sha[inst] = hashlib.sha256((t / rel).read_bytes()).hexdigest()
            (t / "VERSION").write_text("x")
            arms.append({"name": n, "dir": n, "sha256": {**sha, **over.get("sha", {})}})
        p = self.d / "arms.json"
        p.write_text(json.dumps({"arms": arms}))
        return p

    def go(self, plan=None, setup=None, capture=True, **opts):
        clock = Clock()
        con = Con(clock, self.arms[0].sha)
        if setup:
            setup(con)
        out = self.d / f"out{len(list(self.d.glob('out*')))}"
        r = B.Runner(con, B.Opts(T, out, self.backup, **opts), plan or self.arms[:1], Capture(con) if capture else None,
                     clock=clock, threaded=False, say=lambda *_: None)
        clock.run = r
        self.rc = r.run()
        self.con, self.r = con, r
        self.res = json.loads((out / "results.json").read_text())
        self.md = (out / "summary.md").read_text()
        return self.res["starts"][-1]

    def stopped(self, text, last):
        """The run ended with `text`, and the last thing sent to the console was `last`."""
        self.assertIn(text, self.res["stop_reason"])
        self.assertIn("needs the yes", self.md)
        sent = [c for c in self.con.calls if c.split()[0] in SENDS]
        self.assertEqual(sent[-1].split()[0] if sent else "", last)
        self.assertLessEqual(self.con.n, 1)
        with self.assertRaises(B.Stop):
            self.r.act("launch", T)


class Verdicts(Base):
    def test_pass(self):
        row = self.go()
        self.assertEqual((self.rc, row["verdict"], self.res["stop_reason"]), (0, "PASS", ""))
        self.assertTrue(10 <= row["first_non_splash_s"] <= 15, row["first_non_splash_s"])
        self.assertAlmostEqual(row["shell_splash_s"], 12, delta=2)
        self.assertEqual((row["fgstate"], row["thumb_motion"]), ("FGSTATE on f=180 n=1", 3.4))
        self.assertIn("mid 1:60", row["cadence"])
        self.assertIn("INCONCLUSIVE", self.res["conclusion"])
        self.assertIn("up to 95%", self.res["conclusion"])
        self.assertEqual(self.con.calls[-1], "kill 60015f0c")
        self.assertTrue((Path(row["logs"]) / "frames.json").is_file())

    def test_static_game(self):
        row = self.go(setup=lambda c: setattr(c, "screen", lambda s: "splash" if s < 12 else "title"))
        self.assertEqual((self.rc, row["verdict"]), (0, "STATIC_GAME"))

    def test_black(self):
        row = self.go(setup=lambda c: setattr(c, "screen", lambda s: "splash" if s < 12 else "black"))
        self.assertEqual((self.rc, row["verdict"]), (3, "BLACK"))
        self.stopped("BLACK", "launch")
        self.assertGreater(self.con.since(), 230)       # watched longer once, a black cut may end
        self.assertIn("0 past the splash, 1 without", self.res["conclusion"])

    def test_no_signal(self):
        for bad in (None, "blue", b"\x89PNG broken"):
            row = self.go(setup=lambda c, bad=bad: setattr(c, "screen", lambda s: "splash" if s < 12 else bad))
            self.assertEqual((self.rc, row["verdict"]), (3, "NO_SIGNAL"))
            self.stopped("NO_SIGNAL", "launch")

    def test_no_signal_reference_image(self):
        f, _ = B.make_frame(0, png("title"))
        self.assertEqual(B.make_frame(0, png("title", 3), f)[0].kind, B.NO_SIGNAL)

    def test_no_capture_is_unknown(self):
        row = self.go(capture=False)
        self.assertEqual((self.rc, row["verdict"]), (0, "UNKNOWN"))
        self.assertAlmostEqual(row["shell_splash_s"], 12, delta=2)

    def test_no_capture_shell_scene_never_ends(self):
        row = self.go(capture=False, setup=lambda c: setattr(c, "leave", None))
        self.assertEqual((self.rc, row["verdict"]), (3, "UNKNOWN"))
        self.stopped("never left its splash scene", "launch")

    def test_static_without_reference_is_unknown(self):
        row = self.go(setup=lambda c: setattr(c, "screen", lambda s: "black" if s < 40 else "title"))
        self.assertEqual((self.rc, row["verdict"]), (3, "UNKNOWN"))
        self.stopped("no splash frame", "launch")

    def test_no_pass_without_a_reference(self):
        def blind(c):
            c.leave = None
            c.log = lambda text, log=c.log: None if "SceneChanged" in text else log(text)
        for screen in (moving, lambda s: "splash", lambda s: "black"):
            row = self.go(plan=self.arms[:2], setup=lambda c: (blind(c), setattr(c, "screen", screen)))
            self.assertIn(row["verdict"], ("UNKNOWN", "BLACK"))
            self.assertEqual((self.rc, self.con.n), (3, 1))

    def test_pass_and_static_need_shellui_to_leave(self):
        for after, text in ((moving, "never left"), (lambda s: "title", "never left")):
            row = self.go(plan=self.arms[:2], setup=lambda c: (setattr(c, "leave", None),
                                                               setattr(c, "screen", lambda s: "splash" if s < 40 else after(s))))
            self.assertEqual((self.rc, row["verdict"]), (3, "UNKNOWN"))
            self.stopped(text, "launch")

    def test_dimmed_splash_or_dialog_over_it(self):
        base = _art["splash"]
        dim = base * 0.45
        dialog = base.copy()
        dialog[60:110, 90:230] = 60
        for a in (dim, dialog, dialog * 0.45):
            def shot(s, a=a):
                b = io.BytesIO()
                Image.fromarray((a + _rng.normal(0, 3, a.shape)).clip(0, 255).astype(np.uint8)).save(b, "PNG")
                return png("splash", 3) if s < 40 else b.getvalue()
            row = self.go(setup=lambda c: setattr(c, "screen", shot))
            self.assertEqual((self.rc, row["verdict"]), (3, "UNKNOWN"))
            self.stopped("close to the splash", "launch")

    def test_toast_over_the_splash(self):
        # a notification near the verdict: watched longer, then STUCK; one in the middle changes nothing
        for lo, hi in ((60, 70), (170, 186)):
            row = self.go(setup=lambda c: setattr(c, "screen", lambda s: png("splash", 3, toast=lo < s < hi)))
            self.assertEqual((self.rc, row["verdict"]), (1, "STUCK"))

    def test_part_splash_is_unknown_and_stops(self):
        row = self.go(setup=lambda c: setattr(c, "screen", lambda s: "splash" if s < 14 or int(s) % 4 < 2 else "title"))
        self.assertEqual((self.rc, row["verdict"]), (3, "UNKNOWN"))

    def test_splash_reference_is_not_a_menu_or_a_notification(self):
        # capture lag shows an animated menu inside the splash scene; a notification covers the splash right after it
        row = self.go(setup=lambda c: setattr(c, "screen", lambda s: "title" if s < 4 else png("splash", 3, toast=s < 8)))
        self.assertEqual((self.rc, row["verdict"]), (1, "STUCK"))

    def test_static_picture_seen_in_the_splash_scene_is_not_clean(self):
        row = self.go(setup=lambda c: setattr(c, "screen", lambda s: "title" if s < 4 or s > 14 else "splash"))
        self.assertEqual((self.rc, row["verdict"]), (3, "UNKNOWN"))

    def test_splash_without_running_witness(self):
        f = [B.make_frame(t, png("splash", 3))[0] for t in range(0, 120, 2)]
        j = B.judge(f, B.Shell(0, None), False, 118, 6.0)
        self.assertEqual((j.verdict, bool(j.stop)), ("UNKNOWN", True))

    def test_frozen_capture(self):
        for name in ("splash", "g1"):
            still = png(name)
            row = self.go(setup=lambda c: setattr(c, "screen", lambda s: still if s > 14 else png("splash", 3)))
            self.assertEqual((self.rc, row["verdict"]), (3, "UNKNOWN"))
            self.stopped("capture may be frozen", "launch")

    def test_shell_scene_over_midnight(self):
        t0 = time.mktime((2026, 12, 15, 23, 59, 58, 0, 0, -1))
        k = ("23:59:59.000 x OnFocusActiveSceneChanged [A : B] -> [SplashScreen : S]\n"
             "00:00:09.500 x OnFocusActiveSceneChanged [SplashScreen : S] -> []\n")
        s = B.shell_scene(k, t0)
        self.assertEqual((s.enter - t0, s.leave - t0), (1.0, 11.5))


class StopRules(Base):
    def test_stuck(self):
        row = self.go(plan=[self.arms[0], self.arms[1]] * 2, setup=lambda c: setattr(c, "screen", lambda s: "splash"))
        self.assertEqual((self.rc, row["verdict"], len(self.res["starts"])), (1, "STUCK", 1))
        self.stopped("STUCK", "launch")             # not closed, not retried
        self.assertEqual(self.con.calls[-1], "collect")
        self.assertEqual(self.res["game_left_open"], "60015f0c")
        self.assertIn("A: 1 stuck", self.res["conclusion"])
        self.assertIn("one event", self.res["conclusion"])

    def test_launch_unknown(self):
        row = self.go(plan=self.arms[:2], setup=lambda c: setattr(c, "launch_rc", (3, 0)))
        self.assertEqual((self.rc, row["verdict"]), (3, "UNKNOWN"))
        self.stopped("outcome unknown", "launch")
        self.assertIn("may still be running", self.md)

    def test_launch_not_confirmed_and_refused(self):
        self.go(setup=lambda c: setattr(c, "launch_rc", (1, 5)))
        self.stopped("not confirmed as running", "launch")
        self.go(setup=lambda c: setattr(c, "launch_rc", (1, 0)))
        self.stopped("refused", "launch")
        self.assertEqual(self.res["game_left_open"], "")

    def test_kill_unknown(self):
        for rc in (3, 1):
            row = self.go(plan=self.arms[:2], setup=lambda c: setattr(c, "kill_rc", rc))
            self.assertEqual((self.rc, row["verdict"]), (3, "UNKNOWN"))      # not a clean start
            self.stopped("close", "kill")
            self.assertEqual(sum(c.startswith("kill") for c in self.con.calls), 1)

    def test_silent(self):
        self.go(setup=lambda c: c.at.update({30: lambda c: setattr(c, "st", {})}))
        self.stopped("silent for 60 s", "launch")
        self.assertTrue(85 <= self.con.since() <= 100, self.con.since())

    def test_short_silence_is_tolerated(self):
        self.go(setup=lambda c: c.at.update({30: lambda c: setattr(c, "st", {}), 70: lambda c: setattr(c, "st", None)}))
        self.assertEqual(self.rc, 0)

    def test_crash_in_klog(self):
        self.go(setup=lambda c: c.at.update({30: lambda c: c.log("App Crash : pid=1 reason=0xb")}))
        self.stopped("crash in the klog", "launch")

    def test_crash_file(self):
        row = self.go(setup=lambda c: c.at.update({30: lambda c: c.crash.update({f"crash-{T}.txt": "new"})}))
        self.stopped("new crash file", "launch")
        self.assertEqual(row["verdict"], "UNKNOWN")

    def test_rotated_crash_file_is_not_new(self):
        self.go(setup=lambda c: c.at.update({30: lambda c: setattr(c, "crash", {f"crash-{T}.prev.txt": "old"})}))
        self.assertEqual(self.rc, 0)

    def test_reboot(self):
        self.go(setup=lambda c: c.at.update({30: lambda c: c.log("---- disconnected")}))
        self.stopped("rebooted", "launch")
        self.go(setup=lambda c: c.at.update({30: lambda c: setattr(c, "st", {"code": "620", "state": "standby"})}))
        self.stopped("rest mode", "launch")
        self.go(setup=lambda c: c.at.update({30: lambda c: setattr(c, "title", "")}))
        self.stopped("no longer running", "launch")

    def test_other_title_and_lost_receiver(self):
        self.go(setup=lambda c: c.at.update({30: lambda c: setattr(c, "title", "CUSA00001")}))
        self.stopped("another title", "launch")
        self.go(setup=lambda c: c.at.update({30: lambda c: setattr(c, "receiver", False)}))
        self.stopped("receiver ended", "launch")

    def test_any_error_stops(self):
        def boom(*_a):
            raise OSError("ftp gone")
        self.go(plan=self.arms[:2], setup=lambda c: setattr(c, "kill", boom))
        self.assertIn("OSError: ftp gone", self.res["stop_reason"])
        self.assertEqual((self.rc, self.con.n), (3, 1))

    def test_no_flag_for_stop_rules(self):
        with contextlib.redirect_stdout(io.StringIO()) as f, self.assertRaises(SystemExit):
            B.main(["-h"])
        opts = set(__import__("re").findall(r"--[a-z-]+", f.getvalue().split("options:")[-1]))
        self.assertEqual(opts, {"--help", "--title", "--out", "--starts", "--max-starts", "--appdb-backup", "--capture",
                                "--no-signal-image", "--watch", "--cooldown", "--interval", "--tolerance", "--dry-run"})


class CoolDown(Base):
    def during(self, what, text, sent="kill"):
        """`what` happens 20 s into the cool-down after start 1 of 2."""
        def setup(c):
            real = c.c.sleep

            def sleep(s):
                if s == 60.0 and c.n == 1:
                    real(20)
                    what(c)
                    s = 40
                real(s)
            c.c.sleep = sleep
        self.go(plan=self.arms[:2], setup=setup)
        self.stopped(text, sent)
        self.assertEqual((self.rc, len(self.res["starts"]), self.res["starts"][0]["verdict"]), (3, 1, "PASS"))

    def test_crash_reboot_or_somebody_else(self):
        self.during(lambda c: c.crash.update({f"crash-{T}.txt": "new"}), "new crash file")
        self.during(lambda c: c.log("App Crash : pid=1 reason=0xb"), "crash in the klog")
        self.during(lambda c: c.log("---- disconnected"), "connection was lost")
        self.during(lambda c: setattr(c, "st", {"code": "620", "state": "standby"}), "rest mode")
        self.during(lambda c: setattr(c, "st", {}), "silent")
        self.during(lambda c: setattr(c, "title", "CUSA00001"), "somebody started")

    def test_ctrl_c_keeps_the_verdict(self):
        def stop(_c):
            raise KeyboardInterrupt
        self.during(stop, "interrupted by the operator")
        self.assertIn("1 past the splash", self.res["conclusion"])

    def test_crash_during_the_next_preflight(self):
        def setup(c):
            real = c.push

            def push(arm, log):
                c.crash[f"crash-{T}.txt"] = "new"
                return real(arm, log)
            c.push = push
        self.go(plan=self.arms[:2], setup=setup)
        self.assertIn("new crash file", self.res["stop_reason"])
        self.assertEqual((self.rc, self.con.n), (3, 1))


class State(Base):
    def test_baseline_is_kept_recorded_and_put_back(self):
        own = f"adapt-{T}.ini"

        def setup(c):
            c.at[20] = lambda c: (c.state.update({own: b"changed", f"safe-{T}.state": b"3"}), c.names.append("sysflex.ok"))
        self.go(plan=self.arms[:2], setup=setup)
        a, b = self.res["starts"]
        self.assertEqual(self.rc, 0)
        self.assertEqual((a["state_restored"], b["state_restored"]), ([], sorted([own, f"safe-{T}.state"])))
        self.assertEqual(a["state"], b["state"])
        self.assertEqual(a["state"], {own: hashlib.sha256(b"a").hexdigest()})
        self.assertEqual((self.r.o.out / "state-baseline" / own).read_bytes(), b"a")
        self.assertEqual((self.r.o.out / "state-before-02" / own).read_bytes(), b"changed")
        self.assertTrue(any("+sysflex.ok" in n for n in b["notes"]))
        self.assertTrue(any("version stamp (none)" in n for n in a["notes"]))
        self.assertIn("put back first", self.md)

    def test_failed_restore_ends_the_run_as_uncertain(self):
        def setup(c):
            c.at[20] = lambda c: c.state.update({f"safe-{T}.state": b"3"})
            c.state_restore = unittest.mock.Mock(side_effect=RuntimeError("no read-back"))
        self.go(plan=self.arms[:2], setup=setup)
        self.assertEqual((self.rc, self.con.n), (3, 1))
        self.assertIn("per-title state", self.res["uncertain"])
        self.assertIn("UNCERTAIN", self.md)

    def test_names(self):
        for n in (f"safe-{T}.state", f"scanout-{T}.early", f"vcfg_ver_{T}", f"camvec-{T}.strike", f"config-{T}.ini", f"cut_blocks_{T}"):
            self.assertTrue(B.is_state(n, T), n)
        for n in (f"route-{T}.txt", f"boot-{T}.txt", f"crash-{T}.txt", "probe.log", "safe-CUSA00001.state", f"adapt-{T}.ini.stage", f"safe-{T}1.x"):
            self.assertFalse(B.is_state(n, T), n)


class Build(Base):
    def test_the_log_confirms_the_build(self):
        row = self.go()
        self.assertEqual(row["build_seen"], {"version": ["x"], "engine": ["classic"], "git": []})
        self.assertIn("the plugin's log", row["confirmed_by"])

    def test_no_build_line_is_not_counted(self):
        row = self.go(setup=lambda c: setattr(c, "built_log", False))
        self.assertEqual((self.rc, row["verdict"], row["arm_confirmed"]), (0, "PASS", False))

    def test_another_version_or_engine_stops(self):
        self.arms[0].engine = "new"
        for build, text in ((("old", "new"), "version old"), (("x", "classic"), "engine classic")):
            row = self.go(plan=self.arms[:2], setup=lambda c: setattr(c, "build", build))
            self.assertEqual((self.rc, self.con.n, row["arm_confirmed"]), (3, 1, False))
            self.assertIn(text, self.res["stop_reason"])

    def test_git_of_a_fresh_trace(self):
        text = "VCFG trace git=2c4fa6846bcd-dirty boot=caf2c814\nversion: x\nengine: classic\ntitle: %s\n" % T

        def setup(c):
            real = c.collect

            def collect(t, out):
                (out / f"trace-{T}.txt").write_bytes(text.encode())   # the console's LF, on Windows too
                return real(t, out)
            c.collect = collect
        for git, rc in (("2c4fa68", 0), ("2c4fa6846bcd" + "0" * 28, 0), ("4567138f", 3)):
            self.arms[0].git = git
            self.go(setup=setup)
            self.assertEqual(self.rc, rc, self.res["stop_reason"])
        self.assertIn("git 2c4fa6846bcd-dirty", self.res["stop_reason"])
        # the same file was there before the launch: it says nothing about this start
        row = self.go(setup=lambda c: (setup(c), c.state.update({f"trace-{T}.txt": text.encode()})))
        self.assertEqual((self.rc, row["build_seen"]["git"]), (0, []))

    def test_stuck_before_the_plugin_logs_anything_counts(self):
        for arm, what in ((0, "plugin"), (2, "inert")):
            row = self.go(plan=[self.arms[arm]], setup=lambda c: (setattr(c, what, False), setattr(c, "screen", lambda s: "splash")))
            self.assertEqual((self.rc, row["verdict"], row["arm_confirmed"]), (1, "STUCK", True))
            self.assertIn("sha256", row["confirmed_by"])
            self.assertIn("1 stuck", self.res["conclusion"])

    def test_stuck_counts_without_logs_but_not_with_another_build(self):
        def gone(*_a):
            raise OSError("ftp gone")
        row = self.go(setup=lambda c: (setattr(c, "collect", gone), setattr(c, "screen", lambda s: "splash")))
        self.assertEqual((self.rc, row["arm_confirmed"]), (1, True))
        self.go(setup=lambda c: (setattr(c, "build", ("old", "classic")), setattr(c, "screen", lambda s: "splash")))
        self.assertEqual(self.rc, 3)
        self.assertIn("contradict", self.res["conclusion"])
        self.assertIn("0 stuck", self.res["conclusion"])


class Preflight(Base):
    def test_receiver_must_be_connected(self):
        self.refused("no connected klog receiver", lambda c: setattr(c, "connected", False))
        self.refused("it is not connected", lambda c: setattr(c, "payload_logged", False), "front_app")

    def test_uncertain_push(self):
        self.go(plan=[self.arms[1]], setup=lambda c: setattr(c, "push_out", "uncertain"))
        self.stopped("plugin set uncertain", "push")
        self.assertEqual((self.rc, self.con.n), (3, 0))
        self.assertIn("UNCERTAIN: the plugin set", self.md)

    def test_ctrl_c_during_the_push_waits_for_it(self):
        def setup(c):
            real = c.push

            def push(arm, log):
                signal.raise_signal(signal.SIGINT)
                return real(arm, log)
            c.push = push
        before = signal.getsignal(signal.SIGINT)
        self.go(plan=[self.arms[1]], setup=setup)
        self.assertIs(signal.getsignal(signal.SIGINT), before)
        self.stopped("interrupted by the operator", "push")
        self.assertEqual((self.con.disk, self.res["uncertain"], self.con.n), (self.arms[1].sha, "", 0))

    def refused(self, text, setup, last=""):
        self.go(setup=setup)
        self.assertEqual((self.rc, self.con.n), (2, 0))
        self.stopped(text, last)

    def test_player_active(self):
        self.refused("somebody plays", lambda c: setattr(c, "title", "CUSA00001"))
        self.refused("somebody plays", lambda c: setattr(c, "front", ("VCTL-APPID", 7)), "front_app")

    def test_idle_not_confirmed(self):
        self.refused("outcome unknown", lambda c: setattr(c, "front", ("NO-ANSWER", 0)), "front_app")
        self.refused("cannot confirm", lambda c: setattr(c, "front", ("", 0)), "front_app")
        self.refused("not awake", lambda c: setattr(c, "st", {}))
        self.refused("klog receiver", lambda c: setattr(c, "receiver", False))

    def test_push_only_when_needed_and_verified(self):
        self.go(plan=[self.arms[0], self.arms[1]])
        self.assertEqual([c for c in self.con.calls if c.startswith("push")], ["push B"])
        self.assertEqual(self.res["starts"][1]["sha256"], self.arms[1].sha)
        self.go(plan=[self.arms[1]], setup=lambda c: setattr(c, "push_out", "failed"))
        self.stopped("push of B failed", "push")
        self.assertEqual(self.rc, 2)

    def test_sha_mismatch_on_console(self):
        def lying(c):
            c.push = lambda arm, _log: ("ok", "")
        self.go(plan=[self.arms[1]], setup=lying)
        self.assertIn("sha256 mismatch", self.res["stop_reason"])
        self.assertEqual(self.con.n, 0)

    def test_sha_mismatch_of_local_file(self):
        with self.assertRaisesRegex(B.Refused, "sha256 mismatch"):
            B.load_arms(self.arms_file("A", sha={"vcfg16.prx": "0" * 64}))

    def test_backup(self):
        os.utime(self.backup, (time.time() - 25 * 3600,) * 2)
        self.refused("25 h old", None)
        self.backup.write_bytes(b"nope")
        self.refused("not an SQLite", None)
        self.assertEqual(B.check_backup(self.d / "A", time.time())[:9], "no app.db")

    def test_capture_must_show_the_idle_console(self):
        with unittest.mock.patch.object(Capture, "grab", lambda s: (png("black"), "")):
            self.refused("no picture of the idle console", None, "clear")


class PluginOff(Base):
    def test_marker_only_during_the_start(self):
        row = self.go(plan=[self.arms[2], self.arms[0]])
        self.assertEqual(self.rc, 0)
        off = self.res["starts"][0]
        self.assertTrue(off["arm_confirmed"])
        self.assertEqual((off["fgstate"], off["plugin"]), ("", "off"))
        self.assertEqual([c.split()[0] for c in self.con.calls if c.startswith(("off", "launch", "kill"))],
                         ["off_put", "launch", "kill", "off_remove", "launch", "kill"])
        self.assertTrue(row["arm_confirmed"])

    def test_foreign_marker_refused(self):
        self.go(plan=[self.arms[2]], setup=lambda c: c.names.append(B.OFF_NAME))
        self.stopped("already exists", "front_app")
        self.assertIn(B.OFF_NAME, self.con.names)
        self.assertEqual(self.res["marker_left"], "")

    def test_marker_left_is_reported_after_a_stop(self):
        self.go(plan=[self.arms[2]], setup=lambda c: setattr(c, "screen", lambda s: "splash"))
        self.stopped("STUCK", "launch")
        self.assertIn("the plugin stays off in every game", self.md)

    def test_unconfirmed_arm_is_not_counted(self):
        for arm, what in ((2, "inert"), (0, "plugin")):
            row = self.go(plan=[self.arms[arm]], setup=lambda c: setattr(c, what, False))
            self.assertEqual(self.rc, 0)
            self.assertEqual((row["verdict"], row["arm_confirmed"]), ("PASS", False))
            self.assertIn("1 not counted", self.res["conclusion"])
            self.assertNotIn("clean start", self.res["conclusion"])


class Cli(Base):
    def main(self, *extra, console=None):
        out = io.StringIO()

        def never():
            raise AssertionError("console opened")
        with contextlib.redirect_stdout(out):
            rc = B.main([str(self.d / "arms.json"), "--title", T, "--out", str(self.d / "run"), "--appdb-backup", str(self.backup),
                         *extra], console=console or never)
        return rc, out.getvalue()

    def test_interleaving_and_max_starts(self):
        self.assertEqual([a.name for a in B.make_plan(self.arms[:2], 2, 4)], ["A", "B", "A", "B"])
        self.assertEqual([a.name for a in B.make_plan(self.arms, 2, 4)], ["A", "B", "off", "A"])

    def test_dry_run(self):
        with unittest.mock.patch.object(B, "env_missing", lambda _s: ([], True)):
            rc, text = self.main("--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("4 start(s) of 6", text)
        self.assertIn("every verdict will be UNKNOWN", text)
        self.assertFalse((self.d / "run").exists())

    def test_bad_input_opens_no_console(self):
        (self.d / "run").mkdir()
        (self.d / "run" / "x").write_text("")
        self.assertEqual(self.main()[0], 2)
        (self.d / "run" / "x").unlink()
        self.assertEqual(self.main("--title", "EVIL")[0], 2)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.main("--max-starts", "99")

    @unittest.skipIf(NO_STAND, "needs stand_queue.py")
    def test_missing_lab_is_refused_with_everything_else(self):
        (self.d / "A" / "VERSION").unlink()
        (self.d / "B" / "build/vcfg/vcfg.prx").unlink()
        self.backup.unlink()
        with unittest.mock.patch.dict(os.environ, {"VCFG_STAND": str(self.d / "nolab")}), \
                unittest.mock.patch("ps4ctl.stand_dir", lambda: self.d / "nolab"):
            for extra in ((), ("--dry-run",)):
                rc, text = self.main(*extra)
                self.assertEqual(rc, 2)
                for part in ("REFUSED", "nolab", "A/VERSION".replace("/", os.sep), "vcfg.prx", "app.db", "get it:"):
                    self.assertIn(part, text)

    def test_console_items_are_listed_together(self):
        class C:
            def missing(self, _t):
                return [("lnc_rel", "launcher"), ("uid", "launcher")]

        def broken():
            raise OSError("no route")
        with unittest.mock.patch.object(B, "env_missing", lambda _s: ([], True)):
            rc, text = self.main("--capture", str(self.d / "nope") + " {out}", console=C)
            self.assertEqual(rc, 2)
            for part in ("3 item(s)", "lnc_rel", "uid", "captured picture"):
                self.assertIn(part, text)
            rc, text = self.main(console=broken)
        self.assertEqual(rc, 2)
        self.assertIn("no route", text)

    @unittest.skipIf(NO_STAND, "needs stand_queue.py")
    def test_stand_files_and_config(self):
        import ps4ctl
        stand = self.d / "stand"
        for f in ("stand_config.py", "deploy/ps4_atomic_ops.py", "deploy/push_plugins.py"):
            (stand / f).parent.mkdir(parents=True, exist_ok=True)
            (stand / f).write_text("HOST = 1" if "push" in f else "import stand_config")
        (stand / "stand.json").write_text('{"host": "<address>", "root": ""}')
        with unittest.mock.patch.multiple(ps4ctl, VCTL_BIN=None, VCTL_SRC=None, VCTL_REC=None), \
                unittest.mock.patch.dict(os.environ):
            os.environ.pop("VCFG_STAND_CONFIG", None)
            items, can_open = B.env_missing(stand)
            text = B.listed(items)
            self.assertFalse(can_open)
            for part in ("klog_live.py", "built-in console address", "stand.json"):
                self.assertIn(part, text)
            (stand / "telemetry").mkdir()
            (stand / "telemetry/klog_live.py").write_text("import stand_config")
            (stand / "deploy/push_plugins.py").write_text("import stand_config")
            (stand / "stand.json").write_text('{"host": "console.invalid", "root": "x"}')
            self.assertEqual(B.env_missing(stand), ([], True))       # so the shipped vctl.bin matches its record, too

    def test_capture_command(self):
        src = self.d / "src.png"
        src.write_bytes(png("title"))
        py = f'"{sys.executable}" -c '
        copy = py + f'"import shutil,sys; shutil.copy(sys.argv[1], sys.argv[2])" "{src}" {{out}}'
        self.assertEqual(B.Capture(copy).grab(), (src.read_bytes(), ""))
        stdout = py + f'"import sys; sys.stdout.buffer.write(open(sys.argv[1],\'rb\').read())" "{src}"'
        self.assertEqual(B.Capture(stdout).grab(), (src.read_bytes(), ""))
        self.assertIn("exit 3", B.Capture(py + '"raise SystemExit(3)" {out}').grab()[1])
        self.assertIsNone(B.Capture(str(self.d / "missing") + " {out}").grab()[0])

    def test_threaded_sampler(self):
        class Grab:
            def grab(self):
                return png("menu"), ""
        s = B.Sampler(Grab(), time, 0.01, self.d / "f", 6.0, None)
        s.start()
        time.sleep(0.5)
        s.stop()
        n = len(s.frames)
        self.assertGreater(n, 2)
        time.sleep(0.1)
        self.assertEqual(len(s.frames), n)


class Receiver(Base):
    def test_klog_connected(self):
        con = B.Console.__new__(B.Console)
        con.p = unittest.mock.Mock(LIVE=self.d, HOST="10.0.0.9")
        self.assertFalse(con.klog_connected())                       # no file
        day1, day2 = self.d / "klog-20261216.log", self.d / "klog-20261217.log"
        day2.write_bytes(b"")
        self.assertFalse(con.klog_connected())                       # empty: the receiver never connected
        day2.write_bytes(b"00:00:01.000 [GoldHEN] a line that says ---- connected to 10.0.0.9:3232\n")
        self.assertFalse(con.klog_connected())
        day1.write_bytes(b"23:00:00.000 ---- connected to 10.0.0.9:3232\n23:00:01.000 x\n")
        self.assertTrue(con.klog_connected())                        # connected before midnight
        day2.write_bytes(b"00:01:00.000 ---- disconnected\r\n")
        self.assertFalse(con.klog_connected())
        day2.write_bytes(b"00:01:00.000 ---- disconnected\n00:01:09.000 ---- connected to 10.0.0.8:3232\n")
        self.assertFalse(con.klog_connected())                       # another console


class Push(Base):
    """The real push step, with a small script in the place of push_plugins.py."""

    def push(self, body):
        (self.d / "deploy").mkdir(exist_ok=True)
        (self.d / "deploy" / "push_plugins.py").write_text(body)
        con = B.Console.__new__(B.Console)
        con.p = unittest.mock.Mock(STAND=self.d)
        return con.push(self.arms[0], self.d / "push.txt")

    def test_outcomes(self):
        for body, want in (("print('done')", "ok"),
                           ("print('rolled back'); raise SystemExit(1)", "failed"),
                           ("print('an application is running'); raise SystemExit(1)", "failed"),
                           ("print('rolling back'); raise SystemExit(1)", "uncertain"),
                           ("print('rolled back, state UNKNOWN'); raise SystemExit(1)", "uncertain"),
                           ("raise OSError('link')", "uncertain"),
                           ("import os; os._exit(9)", "uncertain")):
            self.assertEqual(self.push(body)[0], want, body)

    @unittest.skipIf(os.name == "nt", "a terminal's Ctrl-C is sent to the process group on POSIX")
    def test_ctrl_c_of_the_terminal_does_not_reach_it(self):
        """SIGINT to the whole group of a script that pushes: the push ends by itself, and the script sees the Ctrl-C."""
        (self.d / "deploy").mkdir()
        (self.d / "deploy" / "push_plugins.py").write_text(
            "import pathlib, time\npathlib.Path(__file__).with_name('began').touch()\ntime.sleep(1.5)\nprint('all files switched')\n")
        code = ("import sys, pathlib, types\n"
                f"sys.path.insert(0, {str(ROOT / 'tools' / 'shot')!r})\n"
                "import boot_ab as B\n"
                f"d = pathlib.Path({str(self.d)!r})\n"
                "con = B.Console.__new__(B.Console)\ncon.p = types.SimpleNamespace(STAND=d)\n"
                "with B.hold_interrupt() as hits:\n    out = con.push(B.Arm('A', tree=d), d / 'push.txt')\n"
                "print(out[0], out[1].strip(), len(hits))\n")
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, start_new_session=True)
        end = time.time() + 30
        while not (self.d / "deploy" / "began").exists() and time.time() < end:
            time.sleep(0.05)
        os.killpg(p.pid, signal.SIGINT)
        self.assertEqual(p.communicate(timeout=30)[0].splitlines()[-1], "ok all files switched 1")


class Restore(Base):
    """Console.title_files / state_restore over a fake FTP store."""

    def test_only_the_titles_state_changes(self):
        base = {f"adapt-{T}.ini": b"a", f"safe-{T}.state": b"1"}
        disk = {f"adapt-{T}.ini": b"b", f"netpool-{T}.nopool": b"1", f"route-{T}.txt": b"r", "adapt-CUSA00001.ini": b"o", "sysflex.ok": b""}
        ops = unittest.mock.Mock()
        ops.ftp_download_bytes = lambda _f, p: disk.get(p.rsplit("/", 1)[-1])
        ops.ftp_safe_delete = lambda _f, p, ignore_missing: disk.pop(p.rsplit("/", 1)[-1])
        ops.atomic_upload_bytes = lambda _f, data, _d, n: disk.__setitem__(n, data)
        con = B.Console.__new__(B.Console)
        con.fs = unittest.mock.Mock(o=ops)
        con.bb_names = lambda: list(disk)
        con.state_restore(T, base)
        self.assertEqual(disk, {**base, f"route-{T}.txt": b"r", "adapt-CUSA00001.ini": b"o", "sysflex.ok": b""})
        ops.atomic_upload_bytes = lambda *_a: None
        with self.assertRaisesRegex(RuntimeError, "read back"):
            con.state_restore(T, {**base, f"adapt-{T}.ini": b"z"})
        ops.ftp_download_bytes = lambda *_a: None
        with self.assertRaisesRegex(RuntimeError, "cannot read"):
            con.title_files(T)


class RealWrapper(Base):
    """boot_ab.Console over the real ps4ctl, with the payload sender stubbed."""

    def test_nothing_is_sent_after_an_unanswered_payload(self):
        import ps4ctl
        sent = []

        def fake(verb, *_a):
            sent.append(verb)
            return {"code": "NO-ANSWER", "value": None, "text": ""}
        con = B.Console.__new__(B.Console)
        con.p, con.unknown, con.last_code, con._vctl = ps4ctl, False, "", fake
        with unittest.mock.patch.multiple(ps4ctl, vctl=con.vctl, lnc_rel=lambda: "rel", _uid=lambda: "1",
                                          status=lambda: {"code": "200", "state": "ok"}, live_mark=lambda: 0, klog_mark=lambda: 0), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(con.front_app(), ("NO-ANSWER", 0))      # big_app_id() alone would say 0 = idle
            self.assertEqual(con.launch(T), (3, 0))
            self.assertEqual(con.kill(T, 5), 3)
        self.assertEqual(sent, ["appid"])


if __name__ == "__main__":
    unittest.main()
