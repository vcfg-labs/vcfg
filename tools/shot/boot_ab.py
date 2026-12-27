#!/usr/bin/env python3
"""Unattended start-up A/B test: does a game stay on the system launch splash with a given plugin build?

  python tools/shot/boot_ab.py arms.json --title CUSA18723 --starts 2 --out D:/runs/boot1 \
      --appdb-backup D:/backup/app.db --capture "ffmpeg -loglevel error -f v4l2 -i /dev/video0 -frames:v 5 -update 1 -y {out}"
  add --dry-run to print the plan: no network, no capture, nothing written.

arms.json (a relative "dir" is relative to this file):
  {"arms": [
    {"name": "4567138f", "dir": "stage-4567138f", "dev": true, "git": "4567138f", "engine": "classic",
     "sha256": {"vcfg16.prx": "<64 hex>", "vcfg_classic51.prx": "<64 hex>"}},
    {"name": "off", "plugin": "off"}]}
"dir" is a tree push_plugins.py takes: VERSION, build/vcfg/vcfg.prx, build/classic[-dev]/vcfg_classic.prx.
"git" and "engine" ("classic" or "new") are optional. A plugin log that names another version, commit or engine stops the run.

"Plugin off" = the plugin's own marker /data/bb_probe/vcfg_off: both engines then return from plugin_load before any hook
or allocation. plugins.ini and the .prx files stay as they are. GoldHEN still loads the (inert) module, so this arm tests
"the plugin does nothing", not "no module". The marker exists only during the off starts. One that was there before is
somebody else's: the run refuses.

What can see the splash: only the HDMI capture. CADENCE, THUMB and `ps4ctl.py shot` see the game's own VideoOut buffers.
The klog has ShellUI's focus scene ("[SplashScreen] -> [AppScreen]"); it says which scene ShellUI thinks is in front, not
what is on the screen, and nobody has seen it during a stuck start. It is therefore recorded, it times the splash
reference frame, and a splash scene that never ends stops the run, but without --capture every verdict is UNKNOWN.

Verdicts: PASS (moving picture, not the splash), STATIC_GAME (static, not the splash), STUCK, BLACK, NO_SIGNAL, UNKNOWN.
With --capture the run goes on only after PASS, or STATIC_GAME once ShellUI has left its splash scene.
Bit-identical frames are UNKNOWN, because a frozen capture looks like that. A lossless capture of a really static splash looks
like that too: the run stops either way, and the saved frames must then be looked at.

The plugin keeps per-title state in /data/bb_probe (safe-*, adapt-*, *.strike, *.early ...) and wipes part of it when its
version string changes. What the first start found is saved to <out>/state-baseline and put back before every later start, for
the files with this title id in their name only. Logs and the route are left alone. Files without a title id are only compared.

The stop rules are fixed and have no flag. After a stop nothing is sent or changed any more, only logs are read: a game
may still run and our vcfg_off marker may still exist; summary.md then says so. A further run needs the console owner's yes.

Exit: 0 all planned starts done, 1 STUCK (with the arm confirmed), 2 refused before the first start, 3 stopped by another rule.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import ftplib
import hashlib
import importlib.util
import io
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

try:
    import numpy as np
    from PIL import Image
except ImportError:      # env_missing() names them together with everything else that is missing
    np = Image = None

HERE = Path(__file__).resolve().parent
L3 = HERE.parent / "pipeline" / "l3"
for _d in (str(HERE), str(L3)):
    if _d not in sys.path:
        sys.path.insert(0, _d)
import state as gstate   # noqa: E402  (pure text parsing, no stand)

BB = "/data/bb_probe"
OFF_NAME = "vcfg_off"
SILENT_S = 60.0          # stop rule: no discovery answer for this long
TAIL_S = 20.0            # the verdict is made on the last TAIL_S seconds of the watch
TAIL_MIN = 4             # ... and needs this many frames
EXTEND_S = 60.0          # one extension when the tail is part splash, part something else
SPLASH_WINDOW_S = 30.0   # the reference frame is taken this soon after ShellUI entered its splash scene
BACKUP_MAX_H = 24.0
HARD_MAX_STARTS = 12
CAPTURE_TIMEOUT_S = 15.0
CELLS = (96, 54)
PICTURE, BLACK, NO_SIGNAL = "picture", "black", "no_signal"
TITLE_RE = re.compile(r"CUSA\d{5}\Z")
SHA_RE = re.compile(r"[0-9a-f]{64}\Z")
SCENE_RE = re.compile(r"^(\d\d):(\d\d):(\d\d\.\d+) .*OnFocusActiveSceneChanged \[([^\]:]*)[^\]]*\] -> \[([^\]:]*)", re.M)
# names with the title id that are logs, dumps or the owner's route, not state that steers the next start
NOT_STATE = ("boot-", "trace-", "crash-", "shot-", "route-", "scan-", "mem-", "voutrace-", "sysflex-", "physhm-", "dump_", "bench_")
STOP_RULES = ("a STUCK start", "a BLACK, NO_SIGNAL or UNKNOWN verdict from the capture, or a static picture before ShellUI left the splash",
              "an unknown or unconfirmed outcome of a launch, close, push or marker change",
              f"no answer from the console for {SILENT_S:.0f} s", "a crash (klog line, crash file or coredump), also in the cool-down",
              "a reboot, rest mode, a lost klog connection, or the game gone", "another title running, another build in the log than the pushed one, or any error")


class Refused(Exception):
    """Wrong input: nothing was sent."""


class Stop(Exception):
    """A stop rule fired: the run ends here."""


@contextlib.contextmanager
def hold_interrupt(say=print):
    """Ctrl-C only sets a flag (the yielded list) while several files on the console change together."""
    hits: list[int] = []
    if threading.current_thread() is not threading.main_thread():
        yield hits
        return

    def note(*_a):
        hits.append(1)
        say("Ctrl-C noted: the run ends as soon as the files on the console are consistent")
    sigs = [signal.SIGINT] + ([signal.SIGBREAK] if hasattr(signal, "SIGBREAK") else [])
    old = {sig: signal.signal(sig, note) for sig in sigs}
    try:
        yield hits
    finally:
        for sig, h in old.items():
            signal.signal(sig, h if h is not None else signal.default_int_handler)


# ---------------------------------------------------------------- arms and plan

@dataclass
class Arm:
    name: str
    off: bool = False
    tree: Path | None = None
    dev: bool = False
    sha: dict = field(default_factory=dict)      # installed file name -> sha256
    version: str = ""
    git: str = ""
    engine: str = ""

    @property
    def label(self) -> str:
        return "plugin off" if self.off else " ".join(f"{n}={s[:12]}" for n, s in self.sha.items() if n != "vcfg_alt_16.prx")


def load_arms(path: Path) -> list[Arm]:
    """The arms, with the local files checked against the expected sha256. Refused names every problem, one per line."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))["arms"]
        if not isinstance(raw, list) or not all(isinstance(a, dict) for a in raw) or not raw:
            raise ValueError('"arms" must be a list of objects, and not empty')
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Refused(f"{path}: cannot read the arms ({type(e).__name__}: {e})") from None
    arms, bad = [], []
    for a in raw:
        name = str(a.get("name", ""))
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", name) or name in [x.name for x in arms]:
            bad.append(f"arm name {name!r}: 1-40 of A-Z a-z 0-9 . _ -, each name once")
            continue
        if a.get("plugin") == "off":
            arms.append(Arm(name, off=True))
            continue
        arm = Arm(name, tree=path.parent / str(a.get("dir", "")), dev=bool(a.get("dev")), git=str(a.get("git", "")).lower(),
                  engine=str(a.get("engine", "")))
        arms.append(arm)
        if not a.get("dir"):
            bad.append(f"arm {name}: needs \"dir\" or \"plugin\": \"off\"")
            continue
        if arm.git and not re.fullmatch(r"[0-9a-f]{7,40}", arm.git):
            bad.append(f"arm {name}: \"git\" must be 7-40 hex digits")
        if arm.engine not in ("", "classic", "new"):
            bad.append(f"arm {name}: \"engine\" must be classic or new")
        want = {k: str(v).lower() for k, v in a.get("sha256", {}).items()}
        if set(want) != {"vcfg16.prx", "vcfg_classic51.prx"} or not all(map(SHA_RE.match, want.values())):
            bad.append(f"arm {name}: \"sha256\" must give vcfg16.prx and vcfg_classic51.prx, 64 hex digits each")
            want = {}
        files = {"vcfg16.prx": arm.tree / "build/vcfg/vcfg.prx",
                 "vcfg_classic51.prx": arm.tree / ("build/classic-dev" if arm.dev else "build/classic") / "vcfg_classic.prx"}
        for n, p in files.items():
            if not p.is_file():
                bad.append(f"arm {name}: no file {p}")
                continue
            got = hashlib.sha256(p.read_bytes()).hexdigest()
            if want and got != want[n]:
                bad.append(f"arm {name}: sha256 mismatch of {p}: expected {want[n]}, the file is {got}")
        if (arm.tree / "VERSION").is_file():
            arm.version = (arm.tree / "VERSION").read_text(encoding="utf-8").strip()
        else:
            bad.append(f"arm {name}: no file {arm.tree / 'VERSION'} (push_plugins.py needs it)")
        if want:
            arm.sha = {**want, "vcfg_alt_16.prx": want["vcfg_classic51.prx"]}      # push_plugins.py installs the classic build twice
    if bad:
        raise Refused("\n".join(bad))
    return arms


def make_plan(arms: list[Arm], starts: int, max_starts: int) -> list[Arm]:
    """Interleaved: A B A B. Cut at max_starts."""
    return [a for _ in range(starts) for a in arms][:max_starts]


def check_backup(path: Path, now: float) -> str:
    """'' when `path` is an app.db (or a folder holding one) saved under 24 h ago, else the reason."""
    p = path
    if path.is_dir():
        found = sorted(path.rglob("*app.db"), key=lambda x: x.stat().st_mtime)
        if not found:
            return f"no app.db in {path}"
        p = found[-1]
    if not p.is_file():
        return f"no app.db backup {p}"
    with open(p, "rb") as f:
        if f.read(16) != b"SQLite format 3\0":
            return f"{p} is not an SQLite file"
    age = (now - p.stat().st_mtime) / 3600
    return "" if age < BACKUP_MAX_H else f"the app.db backup {p} is {age:.0f} h old (limit {BACKUP_MAX_H:.0f} h)"


# ---------------------------------------------------------------- capture and splash detector

@dataclass
class Frame:
    t: float
    kind: str
    cells: np.ndarray | None = None
    file: str = ""
    note: str = ""
    digest: str = ""           # of the decoded pixels


def same(a: Frame, b: Frame, tol: float, share: float = 0.01) -> bool:
    """The same picture: at most `share` of the averaged cells differ by more than `tol` (0-255) in any colour channel."""
    return differing(a, b, tol) <= share


def differing(a: Frame, b: Frame, tol: float) -> float:
    if a.cells is None or b.cells is None:
        return 1.0
    return float((np.abs(a.cells - b.cells).max(axis=2) > tol).mean())


def looks_like(a: Frame, splash: Frame) -> bool:
    """The splash under a dim layer, a dialog, or both: in most tiles with detail the cells follow those of the splash."""
    hits = []
    for y in range(0, CELLS[1], CELLS[1] // 3):
        for x in range(0, CELLS[0], CELLS[0] // 4):
            p, q = (f.cells[y:y + CELLS[1] // 3, x:x + CELLS[0] // 4].mean(axis=2).ravel() for f in (a, splash))
            if q.std() > 3:
                hits.append(bool(p.std() > 1 and np.corrcoef(p, q)[0, 1] > 0.9))
    return 2 * sum(hits) > len(hits)


def make_frame(t: float, png: bytes | None, no_signal_ref: Frame | None = None, tol: float = 6.0, note: str = "") -> tuple:
    """(Frame, the decoded image or None). Cells are area averages, so pixel noise of a capture device cancels out."""
    if not png:
        return Frame(t, NO_SIGNAL, note=note or "no image"), None
    try:
        img = Image.open(io.BytesIO(png)).convert("RGB")
    except Exception as e:    # noqa: BLE001 - a half-written PNG raises many types
        return Frame(t, NO_SIGNAL, note=f"unreadable image: {e}"), None
    cells = np.asarray(img.resize(CELLS, Image.Resampling.BOX), dtype=np.float32)
    f = Frame(t, PICTURE, cells, digest=hashlib.sha256(img.tobytes()).hexdigest())
    if no_signal_ref is not None and same(f, no_signal_ref, tol):
        f.kind = NO_SIGNAL
    elif float(np.ptp(cells, axis=(0, 1)).max()) < 2 * tol:
        f.kind = BLACK if cells.mean() < 24.0 else NO_SIGNAL      # limited-range black is 16; a flat colour is the device's own
    return f, img


class Capture:
    """Runs the user's command once per frame. {out} = the PNG path to write; without {out} the PNG is read from stdout."""

    def __init__(self, command: str):
        self.command = command

    def grab(self) -> tuple[bytes | None, str]:
        with tempfile.TemporaryDirectory(prefix="boot_ab_") as d:
            out = Path(d) / "frame.png"
            if os.name == "nt":       # shlex would eat the backslashes; CreateProcess takes the line as it is (no shell)
                argv = self.command.replace("{out}", str(out))
            else:
                argv = [a.replace("{out}", str(out)) for a in shlex.split(self.command)]
            try:
                r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=CAPTURE_TIMEOUT_S)
            except (OSError, subprocess.TimeoutExpired) as e:
                return None, f"capture command: {e}"
            if r.returncode != 0:
                return None, f"capture command exit {r.returncode}: {r.stderr.decode('utf-8', 'replace').strip()[-200:]}"
            data = r.stdout if "{out}" not in self.command else (out.read_bytes() if out.is_file() else b"")
            return (data, "") if data else (None, "capture command wrote no image")


class Sampler:
    """Takes frames during a whole start. A thread, because sys_launch blocks while the splash comes up."""

    def __init__(self, capture, clock, interval: float, folder: Path, tol: float, no_signal_ref: Frame | None, threaded: bool = True):
        self.capture, self.clock, self.interval, self.folder = capture, clock, interval, folder
        self.tol, self.ref, self.threaded = tol, no_signal_ref, threaded
        self.frames: list[Frame] = []
        self._halt = threading.Event()
        self._thread = None

    def tick(self) -> Frame:
        t = self.clock.time()
        png, note = self.capture.grab()
        f, img = make_frame(t, png, self.ref, self.tol, note)
        if img is not None:
            f.file = f"{len(self.frames):04d}.png"
            img.thumbnail((640, 360))
            self.folder.mkdir(parents=True, exist_ok=True)
            img.save(self.folder / f.file)
        self.frames.append(f)
        return f

    def _loop(self):
        while not self._halt.is_set():
            try:
                self.tick()
            except Exception as e:    # noqa: BLE001 - e.g. a full disk: a missing frame, never a dead thread
                self.frames.append(Frame(self.clock.time(), NO_SIGNAL, note=f"{type(e).__name__}: {e}"))
            self._halt.wait(self.interval)

    def start(self):
        if self.threaded:
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def stop(self):
        self._halt.set()
        if self._thread:
            self._thread.join(CAPTURE_TIMEOUT_S + 5)


@dataclass
class Shell:
    """ShellUI's splash scene of one launch, wall-clock seconds; None = not in the klog."""
    enter: float | None = None
    leave: float | None = None


def shell_scene(klog: str, t0: float) -> Shell:
    """First entry into and exit from the splash scene. klog_live.py stamps lines with this PC's local time of day."""
    lt = time.localtime(t0)
    sod0 = lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec + t0 % 1
    s = Shell()
    for h, m, sec, a, b in SCENE_RE.findall(klog):
        t = t0 + (int(h) * 3600 + int(m) * 60 + float(sec) - sod0 + 43200) % 86400 - 43200
        if s.enter is None and b.strip() == "SplashScreen":
            s.enter = t
        elif s.enter is not None and a.strip() == "SplashScreen":
            s.leave = t
            break
    return s


def find_splash(frames: list[Frame], shell: Shell, baseline: Frame | None, tol: float) -> Frame | None:
    """The picture shown longest inside ShellUI's splash scene, so a late menu frame, the fade-in or a notification is not taken."""
    if shell.enter is None:
        return None
    end = min(shell.leave if shell.leave is not None else float("inf"), shell.enter + SPLASH_WINDOW_S)
    inside = [f for f in frames if shell.enter <= f.t < end and f.kind == PICTURE and (baseline is None or not same(f, baseline, tol))]
    best, most = None, 2
    for a in inside:
        n = sum(same(a, b, tol) for b in inside)
        if n >= most:      # equal counts: the later picture, the menu comes first
            best, most = a, n
    return best


@dataclass
class Judgement:
    verdict: str
    why: str
    stop: str = ""             # a reason to end the run
    mixed: bool = False        # watch longer before this counts
    first_other: float | None = None      # wall clock of the first frame after the last splash frame
    splash: Frame | None = None


def judge(frames: list[Frame], shell: Shell, runs: bool, end: float, tol: float, baseline: Frame | None = None) -> Judgement:
    ref = find_splash(frames, shell, baseline, tol)
    first_other = None
    if ref is not None:
        after = [f for f in frames if f.t >= ref.t]
        last = max(i for i, f in enumerate(after) if same(f, ref, tol))
        first_other = after[last + 1].t if last + 1 < len(after) else None
    if shell.enter is not None and shell.leave is not None:
        scene = [f for f in frames if shell.enter <= f.t < shell.leave and f.kind == PICTURE]
    else:
        scene = []
    j = _judge_tail([f for f in frames if f.t >= end - TAIL_S], ref, runs, tol, scene, shell.leave is not None)
    if j.verdict not in ("PASS", "STATIC_GAME") and not j.stop:      # no doubtful picture may lead to the next launch
        j.stop = f"{j.verdict}: {j.why}"
    j.first_other, j.splash = first_other, ref
    return j


def _judge_tail(tail: list[Frame], ref: Frame | None, runs: bool, tol: float, scene: list[Frame], left: bool) -> Judgement:
    """`left`: ShellUI has left its splash scene. Every verdict but PASS and STATIC_GAME stops the run (judge() sees to it)."""
    if len(tail) < TAIL_MIN:
        return Judgement("UNKNOWN", f"only {len(tail)} captured frame(s) in the last {TAIL_S:.0f} s", mixed=True)
    pics = [f for f in tail if f.kind == PICTURE]
    if len(pics) == len(tail) and len({f.digest for f in pics}) == 1:
        return Judgement("UNKNOWN", "the last frames are bit-identical: the capture may be frozen (a lossless capture of a static "
                         "picture looks the same: look at the saved frames)", stop="bit-identical frames, the capture may be frozen")
    hits = [f for f in pics if ref is not None and same(f, ref, tol)]
    if hits and len(hits) == len(tail):
        if runs:
            return Judgement("STUCK", "the picture is still the launch splash while the console says the game runs", stop="STUCK")
        return Judgement("UNKNOWN", "splash still shown, but nothing confirms that the game runs", stop="splash still shown")
    if hits:
        return Judgement("UNKNOWN", f"the splash is in {len(hits)} of the last {len(tail)} frames",
                         stop="splash still shown part of the time", mixed=True)
    for kind, verdict, why in ((NO_SIGNAL, "NO_SIGNAL", "no usable image from the capture command"), (BLACK, "BLACK", "black picture")):
        if 2 * sum(f.kind == kind for f in tail) > len(tail):
            return Judgement(verdict, why, mixed=True)      # a short black or a signal change may end: watched longer once
    if len(pics) < TAIL_MIN:
        return Judgement("UNKNOWN", f"only {len(pics)} usable frame(s) in the last {TAIL_S:.0f} s", mixed=True)
    if not runs:
        return Judgement("UNKNOWN", "nothing confirms that the game runs")
    if ref is None:
        return Judgement("UNKNOWN", "no splash frame was captured to compare the picture with")
    if all(differing(f, ref, tol) < 0.05 or looks_like(f, ref) for f in pics):
        return Judgement("UNKNOWN", "the picture is close to the splash, but not equal to it", stop="picture close to the splash")
    if any(not same(pics[0], f, tol) for f in pics[1:]):
        if not left:
            return Judgement("UNKNOWN", "moving picture, but ShellUI never left its splash scene")
        return Judgement("PASS", "moving picture, not the splash")
    if any(same(pics[0], f, tol) for f in scene):
        return Judgement("UNKNOWN", "static picture that was already there during the splash scene", stop="picture seen during the splash scene")
    return Judgement("STATIC_GAME", "static picture that is not the splash (title screen, menu or dialog)",
                     stop="" if left else "static picture, and ShellUI never left its splash scene")


# ---------------------------------------------------------------- per-title state and build lines

def is_state(name: str, title: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9._-]+", name) and re.search(rf"(?<![A-Za-z0-9]){title}(?![A-Za-z0-9])", name)
                and not name.startswith(NOT_STATE) and not name.endswith((".stage", ".tmp")))


def build_seen(text: str, title: str) -> dict:
    """Versions, engines and git ids that the plugin itself logged for this title."""
    v, e, g = [], [], []
    for a, b in re.findall(rf"plugin_load enter: title={title}\b.*? version=(\S+) engine=(\w+)", text):
        v.append(a)
        e.append(b)
    for a in re.findall(r"CLASSIC_BUILD version=(\S+)", text):
        v.append(a)
        e.append("classic")
    for a, b, c in re.findall(rf"VCFG trace git=(\S+)[^\n]*\nversion: (\S+)\r?\nengine: (\S+)\r?\ntitle: {title}\b", text):
        g.append(a)
        v.append(b)
        e.append(c)
    return {"version": sorted(set(v)), "engine": sorted(set(e)), "git": sorted(set(g))}


# ---------------------------------------------------------------- console

def push_outcome(rc: int, text: str) -> str:
    """"ok", "failed" (the previous set is confirmed) or "uncertain", from push_plugins.py's exit code and its own words."""
    if rc == 0:
        return "ok"
    kept = ("Nothing was changed", "Nothing on the console was changed", "rolled back", "plugin files were not touched", "not built:",
            "the push waits", "an application is running", "no /data/bb_probe/launcher_build")
    return "failed" if rc == 1 and "UNKNOWN" not in text and any(k in text for k in kept) else "uncertain"


def use_own_vctl(ps4ctl) -> None:
    """The payload of this clone, whatever worktree the stand config names. ps4ctl still sends only the recorded sha256."""
    d = HERE.parent / "vctl"
    ps4ctl.VCTL_BIN, ps4ctl.VCTL_SRC, ps4ctl.VCTL_REC = d / "vctl.bin", d / "vctl.c", d / "BUILD.sha256"


def env_missing(stand: Path) -> tuple[list[tuple[str, str]], bool]:
    """What this PC lacks, as (what, how to get it), and whether the console can be opened at all. No network."""
    import ps4ctl
    import stand_queue
    out = [(f"python module {pkg}", f"{sys.executable} -m pip install {pkg}")
           for mod, pkg in (("numpy", "numpy"), ("PIL", "Pillow")) if importlib.util.find_spec(mod) is None]
    if np is None and not out:
        out.append(("a working numpy and Pillow (the import fails)", f"{sys.executable} -m pip install --force-reinstall numpy Pillow"))
    n = len(out)
    lab = "get the vcfg-lab folder from the stand's owner and put it next to this repo, or set VCFG_STAND to its stand folder"
    if not stand.is_dir():
        out.append((f"the stand folder {stand}", lab))
    else:
        for f in ("stand_config.py", "deploy/ps4_atomic_ops.py", "deploy/push_plugins.py", "telemetry/klog_live.py"):
            p = stand / f
            if not p.is_file():
                out.append((f"stand file {p}", lab))
            elif f != "stand_config.py" and "stand_config" not in p.read_text(encoding="utf-8", errors="replace"):
                out.append((f"a current {p}: this one has a built-in console address instead of stand.json's", lab))
        how = "copy stand.example.json to stand.json there, set \"host\" (the console's address) and \"root\" (a folder for the klog files)"
        try:
            host, _ = stand_queue.stand_conf(stand)
            src = Path(os.environ["VCFG_STAND_CONFIG"]).expanduser() if os.environ.get("VCFG_STAND_CONFIG") else stand / "stand.json"
            root = str(json.loads(src.read_text(encoding="utf-8-sig")).get("root", ""))
            if not re.fullmatch(r"[A-Za-z0-9.:-]+", host) or not root or root.startswith("<"):
                out.append((f"a console address and a root folder in {src}", how))
        except (SystemExit, OSError, ValueError, AttributeError, TypeError) as e:
            out.append((f"a usable stand config ({e})", how))
    ok = len(out) == n
    use_own_vctl(ps4ctl)
    if ps4ctl.vctl_bin_verified() is None:
        out.append((f"{ps4ctl.VCTL_BIN} that matches {ps4ctl.VCTL_REC}",
                    "git checkout -- tools/vctl (on Windows with core.autocrlf=false), or build it with tools/vctl/build.ps1 and "
                    "copy build/vctl/vctl.bin there"))
    return out, ok


class Console:
    """The real console: thin calls into ps4ctl, run_cycle, stand_queue and the stand's push tool."""

    def __init__(self):
        import ps4ctl
        import run_cycle
        import stand_queue
        self.p, self.rc, self.q = ps4ctl, run_cycle, stand_queue
        self.unknown = False
        self.last_code = ""
        use_own_vctl(ps4ctl)
        self._vctl = ps4ctl.vctl
        ps4ctl.vctl = self.vctl      # big_app_id() and sys_launch() can hide a NO-ANSWER, and would then send again
        self.fs = stand_queue.Console(stand_queue.stand_ops(ps4ctl.STAND), *stand_queue.stand_conf(ps4ctl.STAND))
        ps4ctl.own_console()

    def vctl(self, *a, **kw) -> dict:
        """ps4ctl.vctl, but after one unanswered payload no other one is sent by this process."""
        if self.unknown:
            return {"code": "NOT-SENT", "value": None, "text": ""}
        self.unknown = True          # also when the call below raises after the payload went out
        r = self._vctl(*a, **kw)
        self.unknown, self.last_code = r["code"] == "NO-ANSWER", r["code"]
        return r

    def _with_ftp(self, fn):
        ftp = self.fs.conn()         # raw-FSELF mode: else GoldHEN decrypts a .prx and its sha256 is another one
        try:
            return fn(ftp)
        finally:
            try:
                ftp.quit()
            except ftplib.all_errors:
                pass

    # read-only
    def status(self) -> dict:
        return self.p.status()

    def klog_alive(self) -> bool:
        return self.p.klog_receiver_alive()

    def klog_mark(self):
        return self.p.klog_mark()

    def klog_since(self, mark) -> str:
        return self.p.klog_since(mark)

    def klog_connected(self) -> bool:
        """The last connection line klog_live.py wrote for this console, also in an older day's file, says "connected".
        A killed receiver leaves no "disconnected" line, so Runner.preflight() asks for new klog lines as well."""
        for p in sorted(self.p.LIVE.glob("klog-????????.log"), reverse=True):
            seen = re.findall(rb"^\S+ ---- (?:connected to (\S+):\d+|disconnected)\r?$", p.read_bytes(), re.M)
            if seen:
                return seen[-1].decode("ascii", "replace") == str(self.p.HOST)
        return False

    def missing(self, title: str) -> list[tuple[str, str]]:
        """Every unmet condition on the console. Discovery and FTP reads only; port 9090 cannot be checked without a payload."""
        out = []
        if not self.klog_alive():
            out.append(("a running klog receiver", f"start exactly one and leave it open: {sys.executable} {self.p.STAND / 'telemetry/klog_live.py'}"))
        elif not self.klog_connected():
            out.append(("a klog receiver connected to this console", "enable the klog server in GoldHEN's settings and check \"host\" in "
                        "stand.json; klog_live.py reconnects by itself"))
        st = self.status()
        if st.get("code") != "200":
            return out + [(f"an awake console ({st.get('state', 'no answer')}); lnc_rel, user id, launcher_build and {OFF_NAME} were not checked",
                           "wake the console, check \"host\" in stand.json and that the PC is in the same network")]
        if st.get("title"):
            out.append((f"an idle console ({st['title']} is running)", "close the game"))
        try:
            names = self.bb_names()
            if OFF_NAME in names:
                out.append((f"a console without {BB}/{OFF_NAME}", "somebody turned the plugin off: ask, then delete the file"))
            if "launcher_build" not in names:
                out.append((f"{BB}/launcher_build", "open the VCFG launcher (2.37-auto4 or later) once"))
            if not self.p.lnc_rel():
                out.append((f"a usable {BB}/lnc_rel", "start any game once from the VCFG launcher (2.37-auto4 or later) with Cross"))
        except ftplib.all_errors as e:
            return out + [(f"FTP access to {BB} ({e})", "enable the FTP server in GoldHEN's settings, install and open the VCFG launcher once")]
        try:
            uid = self.p._uid()
        except ftplib.all_errors:
            uid = ""
        if not uid:
            out.append(("the user id in /data/vcfg_launcher.log", "start any game once from the VCFG launcher"))
        return out

    def installed(self, names) -> dict:
        def read(ftp):
            data = {n: self.fs.o.ftp_download_bytes(ftp, f"{self.q.PLUG}/{n}") for n in names}
            return {n: hashlib.sha256(d).hexdigest() if d else "" for n, d in data.items()}
        return self._with_ftp(read)

    def bb_names(self) -> list[str]:
        ftp = self.p._ftp()          # this listing raises on an FTP error; the stand's returns an empty list
        try:
            return self.p._names(ftp)
        finally:
            ftp.close()

    def crash_files(self, title: str) -> dict:
        """Crash files of the title -> sha256 (a rotated file keeps its hash), and its coredump paths."""
        names = [n for n in self.bb_names() if n.startswith(f"crash-{title}")]
        out = self._with_ftp(lambda ftp: {n: hashlib.sha256(self.fs.o.ftp_download_bytes(ftp, f"{BB}/{n}") or b"").hexdigest()
                                          for n in names})
        out.update({p: p for p in self.q.list_coredumps(self.fs, title)})
        return out

    def probe_log(self) -> str:
        return self.p.probe_log()

    def title_files(self, title: str) -> dict:
        """The title's state files and its boot and trace log: name -> bytes."""
        names = [n for n in self.bb_names() if is_state(n, title) or n in (f"boot-{title}.txt", f"trace-{title}.txt")]
        got = self._with_ftp(lambda ftp: {n: self.fs.o.ftp_download_bytes(ftp, f"{BB}/{n}") for n in names})
        lost = [n for n, b in got.items() if b is None]
        if lost:
            raise RuntimeError(f"cannot read {', '.join(lost)} in {BB}")
        return got

    def collect(self, title: str, out: Path) -> tuple:
        return self.rc.collect(title, out)

    # these send or change something: only through Runner.act()
    def front_app(self) -> tuple[str, int]:
        """(vctl code, app id of the running game): sees a game that the discovery answer does not name."""
        self.last_code = ""
        v = self.p.big_app_id()
        return ("NO-ANSWER" if self.unknown else self.last_code), v

    def clear_commands(self) -> list:
        return self.p.clear_commands()

    def push(self, arm: Arm, log: Path) -> tuple[str, str]:
        """push_plugins.py in its own process group: a Ctrl-C (its rollback does not catch one) or the end of this script
        must not cut a switch in half. Its output goes to a file, since a closed pipe would break it the same way."""
        own = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        argv = [sys.executable, str(self.p.STAND / "deploy" / "push_plugins.py"), str(arm.tree)] + (["--dev"] if arm.dev else [])
        with open(log, "wb") as f:
            rc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                  env={**os.environ, "PYTHONIOENCODING": "utf-8"}, **own).wait()
        text = log.read_text(encoding="utf-8", errors="replace")
        return push_outcome(rc, text), text

    def state_restore(self, title: str, base: dict) -> None:
        """The title's state files become exactly `base`. Raises when the read-back differs."""
        now = {n: b for n, b in self.title_files(title).items() if is_state(n, title)}

        def write(ftp):
            for n in now.keys() - base.keys():
                self.fs.o.ftp_safe_delete(ftp, f"{BB}/{n}", ignore_missing=False)
            for n, data in base.items():
                if now.get(n) != data:
                    self.fs.o.atomic_upload_bytes(ftp, data, BB, n)
        if any(not is_state(n, title) for n in base):
            raise RuntimeError(f"the baseline holds a file that is not state of {title}")
        self._with_ftp(write)
        if {n: b for n, b in self.title_files(title).items() if is_state(n, title)} != base:
            raise RuntimeError("the per-title state does not read back as the baseline")

    def off_put(self) -> None:
        self._with_ftp(lambda ftp: self.fs.o.atomic_upload_bytes(ftp, b"1\n", BB, OFF_NAME))

    def off_remove(self) -> None:
        self._with_ftp(lambda ftp: self.fs.o.ftp_safe_delete(ftp, f"{BB}/{OFF_NAME}", ignore_missing=False))

    def launch(self, title: str) -> tuple[int, int]:
        rc, app = self.p.sys_launch(title)
        return (3 if self.unknown else rc), app

    def kill(self, title: str, app_id: int) -> int:
        rc = self.p.sys_kill(title, app_id)
        return 3 if self.unknown else rc


# ---------------------------------------------------------------- the run

@dataclass
class Opts:
    title: str
    out: Path
    backup: Path
    watch: float = 180.0
    cooldown: float = 60.0
    interval: float = 2.0
    tol: float = 6.0


def last_line(text: str, key: str) -> str:
    return next((ln[ln.index(key):].strip() for ln in reversed(text.splitlines()) if key in ln), "")


class Runner:
    def __init__(self, con, opts: Opts, plan: list[Arm], capture=None, clock=time, no_signal_ref: Frame | None = None,
                 threaded: bool = True, say=print):
        self.con, self.o, self.plan, self.capture, self.clock = con, opts, plan, capture, clock
        self.ref, self.threaded, self.say = no_signal_ref, threaded, say
        self.rows: list[dict] = []
        self.stop_reason = ""
        self.marker = False          # our vcfg_off is (or may be) on the console
        self.open_game = ""
        self.uncertain = ""          # what a push or a restore may have left half done
        self.sampler = None
        self.crashes: dict | None = None      # of the last start, as it was before that start
        self.base_state: dict | None = None
        self.base_names: set = set()
        self.files: dict = {}        # title_files() right before the launch

    def act(self, name: str, *a):
        """The only way to a console call that sends or changes something. Closed for good once a stop rule fired."""
        if self.stop_reason:
            raise Stop(self.stop_reason)
        return getattr(self.con, name)(*a)

    def run(self) -> int:
        self.o.out.mkdir(parents=True, exist_ok=True)
        last = None                  # the last launched (arm, row)
        for i, arm in enumerate(self.plan):
            row = {"n": i + 1, "arm": arm.name, "plugin": "off" if arm.off else "on", "sha256": arm.sha, "verdict": "NOT_STARTED",
                   "why": "", "launched": False, "complete": False, "arm_confirmed": False, "confirmed_by": "",
                   "build_seen": {}, "state": {}, "state_restored": [], "first_non_splash_s": None, "shell_splash_s": None,
                   "fgstate": "", "cadence": "", "thumb_motion": None, "logs": "", "notes": []}
            self.rows.append(row)
            self.say(f"[{i + 1}/{len(self.plan)}] {arm.name} ({arm.label})")
            try:
                self.one(arm, row)
                row["complete"] = True       # what happens from here on is not part of this start
                last = (arm, row)
                self.save()
                if i + 1 < len(self.plan):
                    self.cool_down(i + 1)
            except (Stop, KeyboardInterrupt, Exception) as e:    # noqa: BLE001 - any error ends the run, the console is left alone
                self.stop_reason = (str(e) if isinstance(e, Stop) else "interrupted by the operator" if isinstance(e, KeyboardInterrupt)
                                    else f"error: {type(e).__name__}: {e}")
                if not isinstance(e, (Stop, KeyboardInterrupt)):
                    row["notes"].append(traceback.format_exc(limit=-3))
                self.say("STOP:", self.stop_reason)
                if row["launched"] and not row["complete"]:
                    last = (arm, row)
                    if row["verdict"] == "NOT_STARTED":
                        row["verdict"], row["why"] = "UNKNOWN", self.stop_reason
                    elif row["verdict"] in ("PASS", "STATIC_GAME"):      # a crash or a failed close is not a clean start
                        row["verdict"], row["why"] = "UNKNOWN", f"the picture was {row['verdict']}, then: {self.stop_reason}"
                self.save()
                if last:
                    self.after_stop(*last)
                break
            finally:
                if self.sampler:
                    self.sampler.stop()
                    self.sampler = None
        self.save()
        self.say((self.o.out / "summary.md").read_text(encoding="utf-8"))
        if not self.stop_reason:
            return 0
        if any(r["verdict"] == "STUCK" and r["arm_confirmed"] for r in self.rows):
            return 1
        return 3 if any(r["launched"] for r in self.rows) or self.marker or self.uncertain else 2

    def after_stop(self, arm: Arm, row: dict) -> None:
        """Read-only."""
        try:
            self.logs(arm, row)
        except (Exception, KeyboardInterrupt) as e:    # noqa: BLE001 - e.g. the console is gone; the result is already saved
            row["notes"].append(f"log collection failed: {type(e).__name__}: {e}")
            if row["verdict"] == "STUCK" and "wrong_build" not in row:      # the hang was seen, and preflight checked the files
                row["arm_confirmed"], row["confirmed_by"] = True, "the installed sha256 only (no logs)"

    def preflight(self, arm: Arm, row: dict) -> None:
        bad = check_backup(self.o.backup, self.clock.time())
        if bad:
            raise Stop(bad)
        if not self.con.klog_alive() or not self.con.klog_connected():
            raise Stop("no connected klog receiver (klog_live.py): the launch witness and crashes would not be seen")
        mark = self.con.klog_mark()
        st = self.con.status()
        if st.get("code") != "200":
            raise Stop(f"the console is not awake: {st.get('state', 'no answer')}")
        if st.get("title"):
            raise Stop(f"somebody plays: {st['title']} is running")
        code, app = self.act("front_app")
        if code == "NO-ANSWER":
            raise Stop("app id query: outcome unknown")
        if code != "VCTL-APPID":
            raise Stop(f"cannot confirm that no game runs ({code or 'no usable lnc_rel'})")
        if app:
            raise Stop(f"somebody plays: an application with id {app:08x} is running")
        for _ in range(10):          # GoldHEN logs every payload: a receiver that shows nothing now is not connected
            if any(ln.strip() and " ---- " not in ln for ln in self.con.klog_since(mark).splitlines()):
                break
            self.clock.sleep(1)
        else:
            raise Stop("the klog receiver recorded nothing while the console ran a payload: it is not connected")
        names = self.con.bb_names()
        if OFF_NAME in names:
            raise Stop(f"{BB}/{OFF_NAME} already exists and this run did not make it")
        if not arm.off and self.con.installed(arm.sha) != arm.sha:
            self.push(arm, row)
        plugs = arm.sha or ("vcfg16.prx", "vcfg_classic51.prx", "vcfg_alt_16.prx")
        got = self.con.installed(plugs)
        if not arm.off and got != arm.sha:
            raise Stop(f"sha256 mismatch on the console: expected {arm.sha}, installed {got}")
        row["sha256"] = got
        self.act("clear_commands")
        self.title_state(arm, row, {n for n in names if self.o.title not in n})

    def push(self, arm: Arm, row: dict) -> None:
        with hold_interrupt(self.say) as hits:
            self.uncertain = "the plugin set"
            outcome, text = self.act("push", arm, self.o.out / f"{row['n']:02d}-push.txt")
        said = (text.strip().splitlines() or ["no output"])[-1].strip()[:300]
        if outcome not in ("ok", "failed"):
            raise Stop(f"plugin set uncertain after the push of {arm.name}: {said}")
        self.uncertain = ""
        if hits:
            row["notes"].append(f"Ctrl-C during the push, which was left to finish: {outcome} ({said})")
            raise KeyboardInterrupt
        if outcome == "failed":
            raise Stop(f"push of {arm.name} failed, the console keeps its previous set: {said}")

    def title_state(self, arm: Arm, row: dict, others: set) -> None:
        """Record the title's state files; before every start but the first, put the first start's set back."""
        title = self.o.title
        self.files = self.con.title_files(title)
        state = {n: b for n, b in self.files.items() if is_state(n, title)}
        if self.base_state is None:
            self.base_state, self.base_names = state, others
            self.keep(state, "state-baseline")
        elif state != self.base_state:
            row["state_restored"] = sorted(n for n in state.keys() | self.base_state.keys() if state.get(n) != self.base_state.get(n))
            self.keep(state, f"state-before-{row['n']:02d}")      # the restore deletes or replaces these
            with hold_interrupt(self.say) as hits:
                self.uncertain = f"the per-title state in {BB} (the baseline is in {self.o.out / 'state-baseline'})"
                self.act("state_restore", title, self.base_state)
                self.uncertain = ""
            if hits:
                raise KeyboardInterrupt
        row["state"] = {n: hashlib.sha256(b).hexdigest() for n, b in sorted(self.base_state.items())}
        stamp = self.base_state.get(f"vcfg_ver_{title}", b"").decode("ascii", "replace").strip()
        if not arm.off and stamp != arm.version:
            row["notes"].append(f"this build ({arm.version}) finds the version stamp {stamp or '(none)'} and may wipe per-title state as it loads")
        if others != self.base_names:
            row["notes"].append("files without a title id differ from the first start (not restored): " + ", ".join(
                [f"+{n}" for n in sorted(others - self.base_names)] + [f"-{n}" for n in sorted(self.base_names - others)]))

    def keep(self, files: dict, folder: str) -> None:
        d = self.o.out / folder
        d.mkdir()
        for n, b in files.items():
            (d / n).write_bytes(b)

    def cool_down(self, n: int) -> None:
        try:
            self.clock.sleep(self.o.cooldown)
            since = self.clock.time()
            while not (st := self.con.status()):
                if self.clock.time() - since >= SILENT_S:
                    raise Stop(f"the console is silent for {SILENT_S:.0f} s")
                self.clock.sleep(2)
            if st.get("code") != "200":
                raise Stop(f"the console rebooted or went to rest mode: {st.get('state')}")
            if st.get("title"):
                raise Stop(f"somebody started {st['title']}")
            self.crash_check(self.crashes)
        except Stop as e:
            raise Stop(f"in the cool-down after start {n}: {e}") from None

    def one(self, arm: Arm, row: dict) -> None:
        o, con = self.o, self.con
        self.preflight(arm, row)
        d = o.out / f"{row['n']:02d}-{arm.name}"
        d.mkdir(parents=True)
        row["logs"] = str(d)
        baseline = None
        if self.capture:
            self.sampler = Sampler(self.capture, self.clock, o.interval, d / "frames", o.tol, self.ref, self.threaded)
            baseline = self.sampler.tick()
            if baseline.kind != PICTURE:
                raise Stop(f"the capture shows no picture of the idle console ({baseline.kind} {baseline.note}): "
                           "check the cable, the command, and that HDCP is off")
        mark = con.klog_mark()               # before the check with the old mark, so that no line falls between the two
        if self.crashes is not None:
            self.crash_check(self.crashes)
        self.crashes = con.crash_files(o.title)
        self.base = con.probe_log()
        if arm.off:
            self.marker = True
            self.act("off_put")
        self.kmark = mark
        self.t0 = self.clock.time()
        if self.sampler:
            self.sampler.start()
        row["launched"], self.open_game = True, "unknown"
        self.save()
        rc, app = self.act("launch", o.title)
        row["app_id"] = f"{app:08x}"
        if rc != 0:
            if rc == 1 and not app:
                self.open_game = ""
                row["launched"] = False
                raise Stop("the launch was refused")
            raise Stop("launch: outcome unknown" if rc == 3 else "the launch was answered, but the game is not confirmed as running")
        self.open_game = row["app_id"]
        j = self.watch(row, baseline)
        row["verdict"], row["why"] = j.verdict, j.why
        self.save()
        if j.stop:
            raise Stop(j.stop)
        self.crash_check(self.crashes)
        self.logs(arm, row)
        if row.get("wrong_build"):
            raise Stop(row["wrong_build"])
        rc = self.act("kill", o.title, app)
        if rc != 0:
            raise Stop("close: outcome unknown" if rc == 3 else "the close was refused or is not confirmed")
        for _ in range(2):
            self.clock.sleep(3)
            st = con.status()
            if st.get("code") != "200" or st.get("title"):
                raise Stop(f"the console is not confirmed idle after the close: {st or 'no answer'}")
        self.open_game = ""
        self.crash_check(self.crashes)
        if arm.off:
            self.act("off_remove")
            if OFF_NAME in con.bb_names():
                raise Stop(f"{BB}/{OFF_NAME} is still there after its removal")
            self.marker = False

    def crash_check(self, before: dict) -> None:
        new = sorted(p for p, h in self.con.crash_files(self.o.title).items() if h not in before.values())
        if new:
            raise Stop("new crash file: " + ", ".join(new))
        self.klog_check(self.con.klog_since(self.kmark))

    def klog_check(self, klog: str) -> None:
        bad = gstate.crash_lines(klog, self.o.title)
        if bad:
            raise Stop("crash in the klog: " + bad[0].strip()[:200])
        if "---- disconnected" in klog:
            raise Stop("the klog connection was lost: the console may have rebooted")

    def watch(self, row: dict, baseline: Frame | None) -> Judgement:
        """Discovery and the local klog file only: no FTP and no payload while the picture is judged."""
        o, con = self.o, self.con
        alive = self.clock.time()
        end, extended, named, gone = alive + o.watch, False, False, 0
        while True:
            self.clock.sleep(2)
            st, now = con.status(), self.clock.time()
            klog = con.klog_since(self.kmark)
            self.klog_check(klog)
            if not con.klog_alive():
                raise Stop("the klog receiver ended")
            if st:
                alive = now
                if st.get("code") != "200":
                    raise Stop(f"the console rebooted or went to rest mode: {st.get('state')}")
                title = st.get("title", "")
                if title and title != o.title:
                    raise Stop(f"another title is running: {title}")
                named = named or bool(title)
                gone = gone + 1 if named and not title else 0
                if gone >= 2:
                    raise Stop("the game is no longer running (crash, reboot, or closed by somebody)")
            elif now - alive >= SILENT_S:
                raise Stop(f"the console is silent for {SILENT_S:.0f} s")
            if now < end or not st:
                continue
            shell = shell_scene(klog, self.t0)
            if shell.enter is not None and shell.leave is not None:
                row["shell_splash_s"] = round(shell.leave - shell.enter, 1)
            runs = st.get("title") == o.title or (not named and f"createApp {o.title}" in klog)
            if not self.sampler:
                j = Judgement("UNKNOWN", "no capture command: nothing on the console can see what is on the screen")
                if shell.enter is not None and shell.leave is None:
                    j.why += f"; ShellUI was still in its splash scene after {now - shell.enter:.0f} s"
                    j.stop = "ShellUI never left its splash scene (not confirmed by a picture)"
                return j
            j = judge(list(self.sampler.frames), shell, runs, now, o.tol, baseline)
            if j.mixed and not extended:
                end, extended = now + EXTEND_S, True
                continue
            self.sampler.stop()
            if j.first_other is not None:        # needs a reference frame, so the splash scene was seen
                row["first_non_splash_s"] = round(j.first_other - shell.enter, 1)
            row["splash_frame"] = j.splash.file if j.splash else ""
            return j

    def logs(self, arm: Arm, row: dict) -> None:
        """Read-only: probe.log, the title's files and this start's klog, then the FGSTATE / CADENCE / THUMB columns."""
        d = Path(row["logs"])
        klog = self.con.klog_since(self.kmark)
        (d / "klog.txt").write_text(klog, encoding="utf-8")
        if self.sampler:
            (d / "frames.json").write_text(json.dumps([{"s": round(f.t - self.t0, 1), "kind": f.kind, "file": f.file, "note": f.note}
                                                       for f in list(self.sampler.frames)], indent=0), encoding="utf-8")
        _, failed = self.con.collect(self.o.title, d)
        row["notes"] += [f"not collected: {x}" for x in failed]
        probe = d / "probe.log"
        text = probe.read_bytes().decode("utf-8", "replace") if probe.is_file() else ""
        fresh = text[len(self.base):] if self.base and text.startswith(self.base) else text
        if text and not self.base:
            row["notes"].append("probe.log was not readable before the launch: its lines may belong to an earlier start")
        (d / "probe-this-start.log").write_text(fresh, encoding="utf-8")
        row["fgstate"], row["cadence"] = last_line(fresh, "FGSTATE"), last_line(fresh, "CADENCE").split(" | refresh")[0]
        motion = gstate.thumbs(fresh)
        row["thumb_motion"] = max(motion) / 100 if motion else None
        if not row["complete"]:
            self.confirm(arm, row, klog, fresh, d)
        row["notes"] = list(dict.fromkeys(row["notes"]))      # a stop after the logs were taken collects them again
        self.save()

    def confirm(self, arm: Arm, row: dict, klog: str, fresh: str, d: Path) -> None:
        """Did this arm's build run? By the plugin's own lines; a STUCK start without any counts on the installed sha256."""
        title, new = self.o.title, []
        for n in (f"boot-{title}.txt", f"trace-{title}.txt"):
            data = (d / n).read_bytes() if (d / n).is_file() else b""
            if data and data != self.files.get(n):           # unchanged = left over from an earlier start
                new.append(data.decode("utf-8", "replace"))
        seen = row["build_seen"] = build_seen("\n".join([klog, fresh if self.base else "", *new]), title)
        active = bool(row["fgstate"] or row["cadence"] or seen["version"])
        inert = re.search(rf"inert: \S*{OFF_NAME} present for '{title}'", klog)
        why = by = row["wrong_build"] = ""
        if arm.off:
            if active:
                why = "the plugin was active"
            elif inert:
                by = "the plugin's inert line"
            else:
                why = "no 'inert' line in the klog"
        else:
            wrong = [f"version {v}" for v in seen["version"] if v != arm.version]
            for g in seen["git"]:
                sha = g.split("-")[0]        # 7 or 12 digits, "-dirty" after them
                if arm.git and g != "unknown" and not (sha.startswith(arm.git) or arm.git.startswith(sha)):
                    wrong.append(f"git {g}")
            if arm.engine and seen["engine"] and arm.engine not in seen["engine"]:
                wrong.append("engine " + "/".join(seen["engine"]))
            if wrong:
                why = row["wrong_build"] = f"another build ran than {arm.name} ({arm.version}): {', '.join(wrong)}"
            elif inert:
                why = "the plugin said it is turned off"
            elif seen["version"]:
                by = f"the plugin's log: {'/'.join(seen['version'])} engine {'/'.join(seen['engine'])}" + (f" git {'/'.join(seen['git'])}" if seen["git"] else "")
            else:
                why = "no log line of this start names the plugin's version and engine"
        quiet = not active and not row["wrong_build"] and (arm.off or not inert)
        if not by and row["verdict"] == "STUCK" and quiet:
            by = "the installed sha256" + (f" and {OFF_NAME}" if arm.off else "") + f" only ({why})"
            row["notes"].append(f"counted by {by}: the hang came before the plugin logged anything, or the plugin was not loaded")
        row["arm_confirmed"], row["confirmed_by"] = bool(by), by
        if not by:
            row["notes"].append(f"arm not confirmed ({why}): not counted")

    def save(self) -> None:
        o = self.o
        res = {"title": o.title, "written": datetime.datetime.fromtimestamp(self.clock.time()).isoformat(timespec="seconds"),
               "watch_s": o.watch, "capture": bool(self.capture), "planned": [a.name for a in self.plan],
               "stop_reason": self.stop_reason, "game_left_open": self.open_game,
               "uncertain": self.uncertain,
               "marker_left": f"{BB}/{OFF_NAME}" if self.marker else "", "conclusion": conclude(self.rows), "starts": self.rows}
        for name, text in (("results.json", json.dumps(res, indent=1)), ("summary.md", summary(res))):
            tmp = o.out / (name + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(o.out / name)


# ---------------------------------------------------------------- report

def conclude(rows: list[dict]) -> str:
    """Counts first. An absent hang is never called a pass of the build."""
    parts, clean, stuck, unsure = [], 0, [], ""
    for arm in dict.fromkeys(r["arm"] for r in rows):
        mine = [r for r in rows if r["arm"] == arm and r["launched"]]
        ok = [r for r in mine if r["arm_confirmed"]]
        good = sum(r["verdict"] in ("PASS", "STATIC_GAME") for r in ok)
        bad = sum(r["verdict"] == "STUCK" for r in ok)
        clean += good
        parts.append(f"{arm}: {bad} stuck, {good} past the splash, {len(ok) - bad - good} without a verdict, "
                     f"{len(mine) - len(ok)} not counted (arm not confirmed), of {len(mine)} launch(es)")
        if bad:
            stuck.append(arm)
        elif any(r["verdict"] == "STUCK" for r in mine):
            unsure = f"A hang was seen in a start of {arm}, but the logs contradict that this arm's build ran. "
    text = "; ".join(parts) + ". " + unsure
    if stuck:
        return text + (f"The hang was seen with {stuck[0]}. The run ended there, so this is one event: it shows that the hang can happen "
                       "with this arm, not that the other arms are free of it.")
    text += "INCONCLUSIVE: " + ("no hang counts for an arm." if unsure else "no hang was seen, which does not show that there is none.")
    if clean:
        text += (f" {clean} clean start(s) over all arms still allow a hang in up to {100 * (1 - 0.05 ** (1 / clean)):.0f}% of starts "
                 "(95% confidence).")
    return text


def summary(res: dict) -> str:
    cell = lambda v: "-" if v in (None, "") else str(v).replace("|", "/")    # noqa: E731
    out = [f"# Start-up A/B {res['title']}", "", res["conclusion"], ""]
    if res["stop_reason"]:
        out += [f"**Stopped: {res['stop_reason']}**", "",
                "The console was left alone after the stop. A further run needs the yes of the console's owner.", ""]
        if res["game_left_open"]:
            out += [f"- The game may still be running (app id {res['game_left_open']}): it was not closed."]
        if res["uncertain"]:
            out += [f"- UNCERTAIN: {res['uncertain']} may be half changed. Check it before any game is started."]
        if res["marker_left"]:
            out += [f"- `{res['marker_left']}` may still be on the console: the plugin stays off in every game until it is deleted."]
        out += [""]
    out += ["| # | arm | sha256 | arm confirmed by | verdict | first non-splash, s | ShellUI splash, s | FGSTATE | CADENCE | THUMB motion max | logs |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in res["starts"]:
        sha = "<br>".join(f"{n} {s[:12] or 'absent'}" for n, s in r["sha256"].items())
        if r["plugin"] == "off":
            sha = "plugin off; " + sha
        out.append("| " + " | ".join(map(cell, (r["n"], r["arm"], sha, r["confirmed_by"], f"{r['verdict']}: {r['why']}" if r["why"] else r["verdict"],
                                                r["first_non_splash_s"], r["shell_splash_s"], r["fgstate"], r["cadence"],
                                                r["thumb_motion"], r["logs"]))) + " |")
    notes = [f"- start {r['n']}: {n.strip().splitlines()[-1]}" for r in res["starts"] for n in r["notes"]]
    for r in res["starts"]:
        if r["state"] or r["state_restored"]:
            notes.append(f"- start {r['n']}: per-title state before the launch: {', '.join(f'{n} {h[:8]}' for n, h in r['state'].items()) or 'none'}"
                         + (f"; put back first: {', '.join(r['state_restored'])}" if r["state_restored"] else ""))
    out += ["", "Seconds count from the moment ShellUI shows the splash. Full sha256 values are in results.json."] + notes
    return "\n".join(out) + "\n"


def describe(plan: list[Arm], total: int, o: Opts, capture: str) -> str:
    out = [f"Start-up A/B {o.title}: {len(plan)} start(s) of {total} asked for"]
    out += [f"  {i + 1}. {a.name} ({a.label})" for i, a in enumerate(plan)]
    counts = {a.name: sum(x is a for x in plan) for a in plan}
    if len(plan) < total:
        out += [f"  cut by --max-starts: {counts}"]
    out += ["Per start: app.db backup under 24 h, console idle, push when the installed files differ (push_plugins.py), sha256 of the "
            "installed files,", "  the title's state files as the first start found them (backup in <out>/state-baseline),",
            f"  launch, watch {o.watch:.0f} s, verdict, logs, close, confirm idle, cool-down {o.cooldown:.0f} s.",
            f"About {len(plan) * (o.watch + o.cooldown + 60) / 60:.0f} min.",
            f"Capture: {capture or 'NONE - every verdict will be UNKNOWN'}"]
    if any(a.off for a in plan):
        out += [f"Plugin off: {BB}/{OFF_NAME} is created before and removed after each off start."]
    out += ["The run ends for good at the first of:"] + [f"  - {r}" for r in STOP_RULES]
    out += ["The last installed build stays on the console."]
    return "\n".join(out)


def listed(missing: list[tuple[str, str]]) -> str:
    return f"{len(missing)} item(s) missing\n" + "\n".join(f"  - {what}\n      get it: {how}" for what, how in missing)


def ranged(lo: float, hi: float, kind=float):
    def conv(s: str):
        v = kind(s)
        if not lo <= v <= hi:
            raise argparse.ArgumentTypeError(f"must be {lo} to {hi}")
        return v
    return conv


def main(argv=None, console=Console) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("arms", type=Path)
    ap.add_argument("--title", required=True)
    ap.add_argument("--out", required=True, type=Path, help="a new or empty folder")
    ap.add_argument("--starts", type=ranged(1, HARD_MAX_STARTS, int), default=2, help="per arm (default 2)")
    ap.add_argument("--max-starts", type=ranged(1, HARD_MAX_STARTS, int), default=4, help="of the whole run (default 4)")
    ap.add_argument("--appdb-backup", required=True, type=Path, help="app.db, or a folder with one, saved under 24 h ago")
    ap.add_argument("--capture", default="", help="command that writes one PNG to {out}, or to stdout without {out}")
    ap.add_argument("--no-signal-image", type=Path, help="PNG of what the capture device shows without a signal, if it is not one flat colour")
    ap.add_argument("--watch", type=ranged(60, 900), default=180.0, help="seconds from launch to verdict (default 180)")
    ap.add_argument("--cooldown", type=ranged(30, 900), default=60.0, help="seconds between starts (default 60)")
    ap.add_argument("--interval", type=ranged(0.5, 4), default=2.0, help="seconds between frames (default 2)")
    ap.add_argument("--tolerance", type=ranged(1, 20), default=6.0, help="capture noise per cell, 0-255 (default 6)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    import ps4ctl
    stand = ps4ctl.stand_dir()
    try:
        if not TITLE_RE.match(a.title):
            raise Refused(f"bad title id {a.title!r}")
        o = Opts(a.title, a.out.resolve(), a.appdb_backup, a.watch, a.cooldown, a.interval, a.tolerance)
        ref = None
        if a.no_signal_image and np:
            ref, _ = make_frame(0.0, a.no_signal_image.read_bytes())
            if ref.cells is None:
                raise Refused(f"{a.no_signal_image}: {ref.note}")
        if o.out.exists() and (not o.out.is_dir() or any(o.out.iterdir())):
            raise Refused(f"{o.out} is not empty")
    except (Refused, OSError) as e:
        print("REFUSED:", e)
        return 2
    # everything that is missing in one pass, so that a new stand is not set up one refusal at a time
    missing, can_open = env_missing(stand)
    plan: list[Arm] = []
    try:
        arms = load_arms(a.arms)
        plan = make_plan(arms, a.starts, a.max_starts)
        print(describe(plan, len(arms) * a.starts, o, a.capture))
    except Refused as e:
        missing += [(x, "fix arms.json, or copy the built tree (VERSION and both .prx) again") for x in str(e).splitlines()]
    bad = check_backup(o.backup, time.time())
    if bad:
        missing.append((bad, "copy /system_data/priv/mms/app.db from the console over FTP and give that file"))
    con, capture = None, Capture(a.capture) if a.capture else None
    if not a.dry_run:
        if can_open:
            try:
                con = console()
                missing += con.missing(a.title)
            except (Exception, SystemExit) as e:    # noqa: BLE001 - a busy console, a broken stand: nothing was sent yet
                missing.append((f"access to the console ({type(e).__name__}: {e})", "see the message"))
        if capture and np:
            png, note = capture.grab()
            f, _ = make_frame(0.0, png, ref, o.tol, note)
            if f.kind != PICTURE:
                missing.append((f"a captured picture of the idle console ({f.kind} {f.note})",
                                "check the cable and the command, and turn HDCP off in the console's system settings"))
    if missing:
        print("REFUSED:", listed(missing))
        if not can_open:
            print("The console itself was not checked: the stand files come first.")
        return 2
    if not capture:
        print("NOTE: no --capture, so no start can get a verdict. A tester needs an HDMI capture device and a command that saves one PNG.")
    if a.dry_run:
        print("dry run: nothing was sent, captured or written. The console, the klog receiver and the capture device were not checked.")
        return 0
    return Runner(con, o, plan, capture, no_signal_ref=ref).run()


if __name__ == "__main__":
    sys.exit(main())
