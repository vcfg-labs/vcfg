#!/usr/bin/env python3
"""05 CHECK-UP of the app (launcher/src/checkup.h, main.c "clean-up and installation", old_recipes, notify_*).

1. the sentence and the suggestion for each kind of start; a suggestion needs its number, never repeats a setting that has been changed, and there is one at most
2. CROSS does the one thing, writes it into the game's file and takes it back in the same place
3. RETRY is offered only when something is given up in this game, the text says what, and after it nothing of that is left
4. clean-up: nothing of a game that is on the console but recordings of an older version of it; nothing of a game that seems to be gone when a listing failed or a
   drive is away; nothing outside the list of names; what is deleted is what the list showed
5. old manual settings: every combination goes back to automatic, the FPS lock and the settings of 01 GAMES stay, a second start changes nothing, a key set by hand later stays
6. notifications: ON by default, OFF writes the word the plugin reads, "all" of a tester stays
7. the installation line; the last-file goes into the report and the pack of the player, and into nothing that is sent by itself
8. every text ends inside the screen (the real fonts)
"""
import ctypes
import itertools
import os
import pathlib
import re
import sys

import test_launcher_advisor_uninstall as T
from test_other_fg import OTHER_FG_PRX
from test_launcher_advisor_uninstall import (ACT_NONE, ACT_SUGGEST, CUS_FG, CUS_HZ, CUS_NONE, CUS_PERF, CUS_SCALE, CUS_UNLOCK, TAB_CHECK, TAB_OVERLAY, App, LauncherHarness, Sandbox)

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "launcher" / "src"
CID = "CUSA06548"
CROSS, TRIANGLE, CIRCLE, L2, R3, LEFT, RIGHT = 0x4000, 0x1000, 0x2000, 0x100, 0x04, 0x80, 0x20
CUK_GOOD, CUK_FULL, CUK_IDLE = 1, 2, 3   # checkup.h
CUP_START, CUP_POOL, CUP_CLASSIC, CUP_SMALL, CUP_PART, CUP_SCALE, CUP_UNLOCK, CUP_PAD, CUP_LATE, CUP_CRASH = (1 << i for i in range(10))
WORKS = dict(version="2.38-beta5", boot="ab12cd34", engine="canvas", fg="1", mode="quality", ran="quality", hz="60", mult="2", own_fps="30.0", shown_fps="60.0", real_pct="99",
             all_pct="97", gpu_ms="5.9", room_ms="6.0", tier="0", rung="1080", vectors="own", lat_ms="61.0", size="1920x1080", hdr="0", lock="60", upscaling="off/off", unlock="0/off",
             mem_free_mb="312", last_s="60", play_s="184", end="unknown")


def last(**kw) -> str:
    d = {**WORKS, **{k: str(v) for k, v in kw.items()}}
    if d["fg"] == "0":
        for k in ("ran", "mult", "gpu_ms", "room_ms", "tier", "rung", "vectors"):
            d.pop(k, None)
    return "".join(f"{k}={v}\n" for k, v in d.items() if v != "None")


class Game:
    """One game in a fresh folder, with the files given, judged as the app does before it draws."""

    def __init__(self, h: LauncherHarness, sb: Sandbox, cid: str = CID, cfg: str = "framegen=1\nfg_ver=1\ntarget_hz=60\nlock_rule=1\nfps_lock=60\n", **files) -> None:
        self.h, self.sb = h, sb
        sb.app.ngames = 0
        sb.select_game(cid, experimental=False)
        sb.write_cfg("vcfg_launcher.ini", "recipes=1\n")
        sb.write_cfg(f"config-{cid}.ini", cfg)
        for n, t in files.items():
            if t is not None:
                sb.write_cfg(n.replace("__", ".").replace("_T", f"-{cid}"), t.encode())   # bytes: the console has no \\r\\n
        self.load()

    def load(self) -> None:
        self.h.lib.harness_load_settings(ctypes.byref(self.sb.app))
        self.judge()

    def judge(self) -> None:
        self.h.lib.harness_judge(ctypes.byref(self.sb.app))

    @property
    def g(self):
        return self.sb.app.games[self.sb.app.sel]

    @property
    def say(self) -> str:
        return self.g.cu.out.say.decode()

    @property
    def sug(self) -> int:
        return self.g.cu.out.sug

    def key(self, b: int) -> int:
        self.sb.app.tab = TAB_CHECK
        return self.h.lib.harness_key(ctypes.byref(self.sb.app), b)

    def cfg(self) -> str:
        return (self.sb.cfgdir / f"config-{self.g.id.decode()}.ini").read_text(encoding="utf-8")


def test_sentences_and_suggestions(h: LauncherHarness) -> None:
    HZ = {"hz_confirmed__ini": "1a2b3c4d:120\n"}
    game = "framegen=1\nfg_ver=%d\ntarget_hz=%d\nlock_rule=1\nfps_lock=%d\nrender_mode=%d\nuncap_auto=%d\n"
    c = lambda ver=1, hz=60, lock=60, ups=0, unlock=0: game % (ver, hz, lock, ups, unlock)
    cases = [
        # last-file, the game's settings, other files, the start of the sentence, the suggestion
        ("works", last(), c(), {}, "Works: the game makes 30, you see 60.", CUS_NONE),
        ("full", last(own_fps=26.6, shown_fps=53.3), c(), {}, "The GPU is full: the game makes 27, you see 53.", CUS_PERF),
        ("one below the line", last(own_fps=27.9, shown_fps=55.8), c(), {}, "The GPU is full: the game makes 28", CUS_PERF),
        ("on the line", last(own_fps=28.0, shown_fps=56.0), c(), {}, "Works: the game makes 28", CUS_NONE),
        ("few pictures of their own", last(real_pct=79), c(), {}, "The GPU is full", CUS_PERF),
        ("few, and the GPU waits", last(real_pct=79, room_ms=16.2), c(), {}, "Works: the game makes 30, you see 60.", CUS_NONE),
        ("few at 120 Hz, and the GPU waits", last(real_pct=79, room_ms=9.0, hz=120), c(hz=120), {}, "Works", CUS_NONE),
        ("enough of them", last(real_pct=80), c(), {}, "Works", CUS_NONE),
        # Performance changes nothing where the game's own vectors make the frames, at x3 / x4, on a Pro and on the classic path
        ("full, game vectors", last(own_fps=26, vectors="game"), c(), {}, "The GPU is full", CUS_SCALE),
        ("full, still searching", last(own_fps=26, vectors="searching", play_s=599), c(), {}, "The GPU is full", CUS_NONE),
        ("full, searching for ever", last(own_fps=26, vectors="searching", play_s=600), c(), {}, "The GPU is full", CUS_PERF),
        ("full, camera", last(own_fps=26, vectors="camera"), c(), {}, "The GPU is full", CUS_SCALE),
        ("full, x3", last(own_fps=26, mult=3), c(), {}, "The GPU is full", CUS_SCALE),
        ("full, Pro", last(own_fps=26, pro=1), c(), {}, "The GPU is full", CUS_SCALE),
        ("full, classic", last(own_fps=26, engine="classic", ran="performance"), c(), {}, "The GPU is full", CUS_SCALE),
        ("full on Performance", last(own_fps=26, mode="performance", ran="performance"), c(2), {}, "The GPU is full", CUS_SCALE),
        ("full, Upscaling on", last(own_fps=26, mode="performance", ran="performance", upscaling="quality/on"), c(2, ups=1), {}, "The GPU is full", CUS_NONE),
        ("full, Upscaling not possible", last(own_fps=26, mode="performance", ran="performance"), c(2), {"rmode_T__txt": "01.00 tried none 1 end\n"}, "The GPU is full", CUS_NONE),
        # not the GPU: the player's lock, a finished picture that waits long, a game faster than the pairs
        ("lock 25", last(own_fps=25, shown_fps=50, lock=25), c(lock=25), {}, "Works: the game makes 25, you see 50.", CUS_NONE),
        ("the game's own 25", last(own_fps=25, shown_fps=50, room_ms=9.0), c(), {}, "Works: the game makes 25", CUS_NONE),
        ("a probe that has lost count", last(own_fps=25, shown_fps=50, room_ms=104.0), c(), {}, "The GPU is full", CUS_PERF),
        ("45 at 60 Hz", last(own_fps=45, shown_fps=52, real_pct=20), c(), {}, "The game makes 45 by itself", CUS_NONE),
        ("45 at 60 Hz, 120 is there", last(own_fps=45, shown_fps=52, real_pct=20), c(), HZ, "The game makes 45 by itself", CUS_HZ),
        ("45 at 60 Hz, the gaps are filled", last(own_fps=45, shown_fps=60, real_pct=33, fill=1), c(), {}, "Works: the game makes 45, you see 60.", CUS_NONE),
        ("45, filled, 120 is there", last(own_fps=45, shown_fps=60, real_pct=33, fill=1), c(), HZ, "Works: the game makes 45, you see 60.", CUS_HZ),
        ("26, filled", last(own_fps=26, shown_fps=50, real_pct=90, fill=1), c(), {}, "The GPU is full", CUS_PERF),
        ("50, better alone", last(fg=0, why="better", own_fps=50, shown_fps=50, real_pct=0), c(), {}, "This game makes 50 by itself. Generated frames would cost it more than they add.", CUS_NONE),
        ("32 at 60 Hz, every frame has its picture", last(own_fps=32, shown_fps=63), c(), HZ, "Works: the game makes 32, you see 63.", CUS_NONE),
        # changed since: the numbers are not those of the next start
        ("mode changed since", last(own_fps=26), c(2), {}, "The GPU is full", CUS_NONE),
        ("lock changed since", last(own_fps=26), c(lock=30), {}, "The GPU is full", CUS_NONE),
        ("Upscaling changed since", last(own_fps=26, vectors="game"), c(ups=2), {}, "The GPU is full", CUS_NONE),
        # 60
        ("60 at 60 Hz", last(fg=0, why="native60", own_fps=59.9, shown_fps=59.9, real_pct=0), c(), {}, "This game already makes 60. On a 120 Hz TV VCFG can show 120.", CUS_NONE),
        ("60, 120 is there", last(fg=0, why="native60", own_fps=59.9, shown_fps=59.9, real_pct=0), c(), HZ, "This game already makes 60.", CUS_HZ),
        ("60, 100 is there", last(fg=0, why="native60", own_fps=59.9, shown_fps=59.9, real_pct=0), c(), {"hz_confirmed__ini": "1a2b3c4d:100\n"}, "This game already makes 60.", CUS_NONE),
        ("60, 120 is set", last(fg=0, why="native60", own_fps=59.9, shown_fps=59.9, real_pct=0), c(hz=120), HZ, "This game already makes 60.", CUS_NONE),
        ("60 -> 120", last(own_fps=59.8, shown_fps=119.7, hz=120), c(hz=120), HZ, "Works: the game makes 60, you see 120.", CUS_NONE),
        # Unlock FPS: 30 at 120 Hz x2 with time to spare
        ("30 at 120 Hz, spare", last(hz=120, room_ms=9.0), c(hz=120), {}, "Works: the game makes 30, you see 60.", CUS_UNLOCK),
        ("30 at 120 Hz, no spare", last(hz=120, room_ms=7.9), c(hz=120), {}, "Works", CUS_NONE),
        ("30 at 60 Hz, spare", last(room_ms=9.0), c(), {}, "Works", CUS_NONE),   # the pairs hold it there
        ("30 at 120 Hz x4", last(hz=120, room_ms=9.0, mult=4, shown_fps=120), c(hz=120), {}, "Works", CUS_NONE),
        ("looked at before", last(hz=120, room_ms=9.0), c(hz=120), {"uncap_T__txt": "01.00 none 1 end\n"}, "Works", CUS_NONE),
        ("on a Pro", last(hz=120, room_ms=9.0, pro=1), c(hz=120), {}, "Works", CUS_NONE),
        # no frames, and why
        ("hdr", last(fg=0, why="hdr", hdr=1), c(), {}, "HDR is on. VCFG needs it off.", CUS_NONE),
        ("memory", last(fg=0, why="memory"), c(), {}, "This game leaves no memory for generated frames.", CUS_NONE),
        ("memory, the next start", last(fg=0, why="memory", next=1), c(), {}, "One more start is needed: close the game and start it again.", CUS_NONE),
        ("gpu", last(fg=0, why="gpu", own_fps=24), c(), {}, "The GPU is full: the game makes 24, and VCFG added nothing.", CUS_NONE),
        ("late, a VideoOut title", last(fg=0, why="late", own_fps=30, all_pct=0), c(), {}, "Generated frames come too late for this game, so VCFG adds none.", CUS_NONE),
        ("late at the end only", last(fg=0, why="late", own_fps=30, all_pct=80), c(), {}, "At the end, generated frames came too late for this game.", CUS_NONE),
        ("held for half a second each", last(fg=0, why="stall", own_fps=30, all_pct=0), c(), {}, "Each generated frame stopped this game for half a second, so VCFG makes none.", CUS_NONE),
        ("that, and off", last(fg=0, why="stall", own_fps=30), c().replace("framegen=1", "framegen=0"), {}, "Frame generation is off: you switched it off", CUS_NONE),
        ("late, and off", last(fg=0, why="late", own_fps=30), c().replace("framegen=1", "framegen=0"), {}, "Frame generation is off: you switched it off", CUS_NONE),
        ("slow, nobody has measured the GPU", last(own_fps=24, shown_fps=48, room_ms=None, engine="classic"), c(), {}, "The game is slow here: it makes 24, you see 48.", CUS_NONE),
        ("only a title screen", last(fg=0, why="noplay", own_fps=None, shown_fps=None, real_pct=None, last_s=0, play_s=0), c(), {}, "The last start showed only a menu or a still picture.", CUS_NONE),
        ("a menu of 60, slow in play, the next start is another way", last(fg=0, why="native60", next=1, own_fps=30, shown_fps=30), c(), {}, "Close the game and start it again.", CUS_NONE),
        ("the same without a next start", last(fg=0, why="native60", own_fps=30, shown_fps=30), c(), {}, "This game already makes 60.", CUS_NONE),
        ("the same, FG off since", last(fg=0, why="native60", next=1, own_fps=30, shown_fps=30), c().replace("framegen=1", "framegen=0"), {}, "Frame generation is off: you switched it off", CUS_FG),
        ("better alone, no rate known", last(fg=0, why="better", own_fps=None, shown_fps=None, real_pct=None, last_s=8), c(), {}, "This game does better without generated frames.", CUS_NONE),
        ("60 already, and a restart", last(fg=0, why="restart", next=1, own_fps=59.9, shown_fps=59.9), c(), {}, "This game already makes 60.", CUS_NONE),
        ("off then, on now", last(fg=0, why="off"), c(), {}, "Frame generation was off in the last start. It is on now.", CUS_NONE),
        ("a word of a later plugin", last(fg=0, why="tomorrow"), c(), {}, "No frames were generated, and VCFG does not know why.", CUS_NONE),
        ("off", last(), c().replace("framegen=1", "framegen=0"), {}, "Frame generation is off: you switched it off for this game.", CUS_FG),
        ("off, and it could not run", last(fg=0, why="memory"), c().replace("framegen=1", "framegen=0"), {}, "Frame generation is off: you switched it off", CUS_NONE),
        ("off, 60 by itself", last(fg=0, why="native60", own_fps=60), c().replace("framegen=1", "framegen=0"), {}, "Frame generation is off: you switched it off", CUS_NONE),
        ("off, 60 by itself, now 120 Hz", last(fg=0, why="native60", own_fps=60), c(hz=120).replace("framegen=1", "framegen=0"), {}, "Frame generation is off: you switched it off", CUS_FG),
        ("off, the next start would try", last(fg=0, why="memory", next=1), c().replace("framegen=1", "framegen=0"), {}, "Frame generation is off: you switched it off", CUS_FG),
        # nothing to go by
        ("no file", None, c(), {}, "Play this game for a minute, then look here.", CUS_NONE),
        ("not a last-file", "garbage\n=\nversion\n", c(), {}, "Play this game for a minute, then look here.", CUS_NONE),
        ("a setting changed at the end", last(last_s=8, own_fps=22), c(), {}, "A setting was changed at the end of the last start.", CUS_NONE),
        ("short", last(last_s=12, play_s=12, own_fps=22), c(), {}, "The last start was too short to say anything.", CUS_NONE),
        ("a later start", last(own_fps=22), c(), {"trace_T__txt": "VCFG trace git=1 boot=00000001\nversion: 2.38\n"}, "The last start was too short to say anything.", CUS_NONE),
        ("the same start", last(), c(), {"trace_T__txt": "VCFG trace git=1 boot=ab12cd34\nversion: 2.38\n"}, "Works", CUS_NONE),
        ("crashed", last(own_fps=22), c(), {"crash_T__txt": "=== CRASH SIGSEGV (sig=11 code=1) at 700.1s | flips=9 ===\n  CFG_STATE: fg=1 mode=8\n"}, "The game crashed after 12 minutes.", CUS_NONE),
    ]
    seen = set()
    for name, lf, cfg, files, say, sug in cases:
        with Sandbox(h) as sb:
            g = Game(h, sb, cfg=cfg, last_T__txt=lf, **files)
            assert g.say.startswith(say) and g.sug == sug, (name, g.say, g.sug, g.g.cu.out.note)
            assert len(g.g.cu.out.say) < 127 and len(g.g.cu.out.note) < 127 and len(g.g.cu.out.small) < 175, name
            drawn = h.draw_screen(sb.app, TAB_CHECK)
            calm = g.g.cu.out.kind in (CUK_GOOD, CUK_FULL) or g.g.cu.out.kind == CUK_IDLE and not g.g.cu.out.note   # else the note says what to do
            assert ("NOTHING TO CHANGE" in drawn) == (sug == CUS_NONE and "RETRY" not in drawn and calm) and ("DO IT" in drawn) == (sug != CUS_NONE), (name, drawn)
            seen.add(sug)
    assert seen == {CUS_NONE, CUS_FG, CUS_PERF, CUS_SCALE, CUS_HZ, CUS_UNLOCK}
    with Sandbox(h) as sb:   # the title of the first engine writes no last-file
        g = Game(h, sb, cid="CUSA07439")
        assert "first engine" in g.say and g.sug == CUS_NONE, g.say
    with Sandbox(h) as sb:   # an old crash report that a later good start has outlived says nothing about this game now
        g = Game(h, sb, last_T__txt=last(), crash_T__txt="=== CRASH SIGSEGV (sig=11 code=1) at 700.1s | flips=9 ===\n", trace_T__txt="VCFG trace git=1 boot=ab12cd34\nversion: 2.38\n   9.00 LADDER step 1 (canvas_full): x\n")
        old = sb.cfgdir / f"crash-{CID}.txt"
        for age, crashed in ((0, 1), (5, 1), (3600, 0)):
            t = (sb.cfgdir / f"trace-{CID}.txt").stat().st_mtime - age
            os.utime(old, (t, t))
            g.load()
            assert g.g.cu.in_.crash == g.g.dev.has_crash == crashed and g.say.startswith("The game crashed" if crashed else "Works"), (age, g.say)
    with Sandbox(h) as sb:   # nothing to add when it works; what the start did before is said when it does not
        assert Game(h, sb, last_T__txt=last()).g.cu.out.note == b""
        assert Game(h, sb, last_T__txt=last(fg=0, why="other", all_pct=41)).g.cu.out.note.startswith(b"Send the logs")
        assert Game(h, sb, last_T__txt=last(fg=0, why="path", all_pct=41)).g.cu.out.note == b"Earlier in that start 41 of 100 frames had a generated one."
        assert Game(h, sb, last_T__txt=last(all_pct=41)).g.cu.out.note.startswith(b"Only 41 of 100 frames")
        for room in (6, 16):   # full or not: the counter says 60, so what is missing is said
            assert Game(h, sb, last_T__txt=last(real_pct=36, room_ms=room)).g.cu.out.note.startswith(b"36 of 100 frames got a generated one")
    with Sandbox(h) as sb:   # Performance in the place of Quality is explained, but not to a player who has chosen the classic path
        fast = last(engine="classic", ran="performance")
        assert Game(h, sb, last_T__txt=fast).g.cu.out.note.startswith(b"Quality cannot run in this game")
        sb.write_cfg("vcfg_fgpaths.ini", f"{CID}=3\n")
        assert Game(h, sb, last_T__txt=fast).g.cu.out.note == b""
    NO = "AUTOSTART SEND FAILED rc -2 at connect (98) errno 61\nAUTOSTART HINT: nothing listens on 127.0.0.1:9090\n"   # BinLoader (Payload Server) was off in the start that found no memory
    for what, files, say, note in (
            ("off, no memory", {"netpool_T__txt": NO, "last_T__txt": last(fg=0, why="memory")}, "BinLoader was off: no memory", "Then start the game again."),
            ("off, no memory, given up", {"netpool_T__txt": NO, "last_T__txt": last(fg=0, why="memory"), "netpool_T__nopool": "x\n"}, "BinLoader was off: no memory", "Then press R3 here."),
            ("off, one more start", {"netpool_T__txt": NO, "last_T__txt": last(fg=0, why="memory", next=1)}, "BinLoader was off: no memory", "Then start the game again."),
            ("off, 720p", {"netpool_T__txt": NO, "last_T__txt": last(rung="720")}, "Works", "BinLoader (Payload Server) was off. Turn it on in GoldHEN."),
            ("off, and it works", {"netpool_T__txt": NO, "last_T__txt": last()}, "Works", ""),
            ("on, no memory", {"netpool_T__txt": "AUTOSTART SENT 28680 bytes\n", "last_T__txt": last(fg=0, why="memory")}, "This game leaves no memory", "It runs as it does without VCFG.")):
        with Sandbox(h) as sb:
            g = Game(h, sb, **files)
            assert g.say.startswith(say) and g.g.cu.out.note.decode().endswith(note), (what, g.say, g.g.cu.out.note)
    with Sandbox(h) as sb:   # an old file of the pool says nothing about a later start
        g = Game(h, sb, netpool_T__txt=NO, last_T__txt=last(fg=0, why="memory"))
        os.utime(sb.cfgdir / f"netpool-{g.g.id.decode()}.txt", (1000, 1000))
        g.load()
        assert g.say.startswith("This game leaves no memory"), g.say
    with Sandbox(h) as sb:   # 720p is said, and that it is normal
        g = Game(h, sb, last_T__txt=last(rung="720"))
        assert g.sug == CUS_NONE and g.g.cu.out.note == b"Generated frames are 720p: the game is short of memory. That is normal."
    print(f"1 {len(cases) + 2} starts")


def test_cross_does_it_and_takes_it_back(h: LauncherHarness) -> None:
    full = last(own_fps=26.0, shown_fps=52.0)
    fast = last(fg=0, why="native60", own_fps=59.9, shown_fps=59.9, real_pct=0)
    base = "framegen=1\nfg_ver=1\ntarget_hz=60\nlock_rule=1\nfps_lock=60\nrender_mode=0\nuncap_auto=0\n"
    for want, lf, cfg, key, new, old, files in (
            (CUS_FG, last(), base.replace("framegen=1", "framegen=0"), "framegen", 1, 0, {}), (CUS_PERF, full, base, "fg_ver", 2, 1, {}),
            (CUS_SCALE, last(own_fps=26, vectors="game"), base, "render_mode", 1, 0, {}), (CUS_HZ, fast, base, "target_hz", 120, 60, {"hz_confirmed__ini": "00000001:120\n"}),
            (CUS_UNLOCK, last(hz=120, room_ms=9.0), base.replace("target_hz=60", "target_hz=120"), "uncap_auto", 1, 0, {})):
        with Sandbox(h) as sb:
            g = Game(h, sb, cfg=cfg, last_T__txt=lf, **files)
            assert g.sug == want
            others = {l for l in g.cfg().splitlines() if not l.startswith(key)}
            for value, done in ((new, want), (old, 0), (new, want)):
                assert g.key(CROSS) == ACT_SUGGEST
                h.lib.harness_do_suggest(ctypes.byref(sb.app))
                assert f"{key}={value}" in g.cfg().splitlines() and g.g.cu.done == done, (want, g.cfg())
                assert others <= set(g.cfg().splitlines()), (want, others - set(g.cfg().splitlines()))
                drawn = h.draw_screen(sb.app, TAB_CHECK)
                assert ("TAKE BACK" in drawn) == bool(done), drawn
            if want == CUS_PERF:   # changed on 01 GAMES meanwhile: there is nothing to take back
                g.g.s.fg_ver = 1
                g.judge()
                assert not g.g.cu.done and g.sug == CUS_PERF
            if want == CUS_FG:
                assert CID in (sb.goldhen / "plugins.ini").read_text(encoding="utf-8")
    with Sandbox(h) as sb:   # the plugin was there for its menu only: taken back means that again, not a game without the plugin
        g = Game(h, sb, cfg=base.replace("framegen=1", "framegen=0"), last_T__txt=last())
        g.g.menu_off = was = 1
        for _ in range(2):
            h.lib.harness_do_suggest(ctypes.byref(sb.app))
            assert "framegen=1" in g.cfg() and not g.g.menu_off
            h.lib.harness_do_suggest(ctypes.byref(sb.app))
            assert "framegen=0" in g.cfg() and g.g.menu_off == was, (g.g.menu_off, g.cfg())
    with Sandbox(h) as sb:   # nothing is offered: the button does nothing
        g = Game(h, sb, last_T__txt=last())
        assert g.key(CROSS) == ACT_NONE and g.key(R3) == ACT_NONE
        before = g.cfg()
        h.lib.harness_do_suggest(ctypes.byref(sb.app))
        assert g.cfg() == before
    with Sandbox(h) as sb:   # L2, left and right: the other games, round and round
        sb.app.sel, sb.app.tab, n = 0, TAB_CHECK, sb.app.ngames
        for b, want in ((L2, 1), (RIGHT, 2), (LEFT, 1), (LEFT, 0), (LEFT, n - 1), (L2, 0)):
            h.lib.harness_key(ctypes.byref(sb.app), b)
            assert sb.app.sel == want, (b, sb.app.sel)
    print("2 CROSS and back")


def test_retry_only_when_something_is_given_up(h: LauncherHarness) -> None:
    notes = {
        "safe_T__state": ("2\n", CUP_START), "late60_T__strike": ("late60 2\n", CUP_START), "pro_try_T__strike": ("x\n", CUP_START),
        "pro_cls_T__strike": ("x\n", CUP_START), "state_T__ini": ("boot_pending=1\nfail_count=1\n", CUP_START), "adapt_T__ini": ("framegen = 0\n", CUP_START), "netpool_T__nopool": ("x\n", CUP_POOL),
        "classic_T__auto": ("CANVAS LOWMEM\n", CUP_CLASSIC), "scanout_T__lost": ("x\n", CUP_SMALL), "ownpool_T__low": ("x\n", CUP_SMALL), "canvres_T__lost": ("x\n", CUP_SMALL),
        "camvec_T__strike": ("camvec 2\n", CUP_PART), "memstrike_T__ini": ("sysflex_off = 1\n", CUP_PART), "betaexp_T__ini": ("off = 1\n", CUP_PART),
        "rmode_T__txt": ("01.00 none 1 end\n", CUP_SCALE), "uncap_T__txt": ("01.00 none 1 end\n", CUP_UNLOCK), "pad_T__txt": ("01.00 none 1 end\n", CUP_PAD),
        "safe_T__state ": ("1\n", CUP_LATE)}
    texts = set()
    for name, (text, bit) in notes.items():
        name = name.strip()
        with Sandbox(h) as sb:
            fn = name.replace("_T__", f"-{CID}.")
            g = Game(h, sb, last_T__txt=last(), **{name: text})
            assert g.g.cu.in_.paused == bit, (name, g.g.cu.in_.paused)
            drawn = h.draw_screen(sb.app, TAB_CHECK)
            assert drawn.count("RETRY") == 2 and "NOTHING TO CHANGE" not in drawn and g.key(R3) != ACT_NONE, (name, drawn)   # its line and the footer
            texts.add(drawn.splitlines()[drawn.splitlines().index("RETRY: VCFG TRIES AGAIN AT THE NEXT START") + 1])
            h.lib.harness_do_retry(ctypes.byref(sb.app))
            assert not g.g.cu.in_.paused and not (sb.cfgdir / fn).exists(), (name, g.g.cu.in_.paused)
            assert "RETRY" not in h.draw_screen(sb.app, TAB_CHECK).replace("RETRY: OLD FAILURE", ""), name
            assert (sb.cfgdir / f"last-{CID}.txt").exists() and "framegen=1" in g.cfg()
    assert len(texts) == 9, texts
    crash = "=== CRASH SIGBUS (sig=10 code=1) at 9.1s | flips=9 ===\n"
    with Sandbox(h) as sb:   # a crash report alone is nothing that is paused
        g = Game(h, sb, last_T__txt=last(), crash_T__txt=crash)
        assert not g.g.cu.in_.paused and "RETRY" not in h.draw_screen(sb.app, TAB_CHECK) and g.key(R3) == ACT_NONE
    with Sandbox(h) as sb:   # what works is not given up, but behind a crash it may be the reason: RETRY forgets it, as in beta 4
        g = Game(h, sb, last_T__txt=last(), rmode_T__txt="01.00 ok 3 pick 1 end\n", adapt_T__ini="framegen = 1\n")
        assert not g.g.cu.in_.paused and g.key(R3) == ACT_NONE
    with Sandbox(h) as sb:
        g = Game(h, sb, last_T__txt=last(), crash_T__txt=crash, rmode_T__txt="01.00 ok 3 pick 1 end\n", adapt_T__ini="framegen = 1\n")
        assert g.g.cu.in_.paused == CUP_CRASH and "It forgets what VCFG has found out" in h.draw_screen(sb.app, TAB_CHECK) and g.key(R3) != ACT_NONE
        h.lib.harness_do_retry(ctypes.byref(sb.app))
        assert not g.g.cu.in_.paused and not (sb.cfgdir / f"rmode-{CID}.txt").exists() and "framegen=1" in g.cfg()
    with Sandbox(h) as sb:   # a start that was only closed early holds nothing back: no pause, no "failed to start"
        g = Game(h, sb, last_T__txt=last(), early_T__strike="x\n", late60_T__strike="late60 1\n", camvec_T__strike="camvec 1\n", pro_try_T__strike="armed: canvas\n")
        assert not g.g.cu.in_.paused and "RETRY" not in h.draw_screen(sb.app, TAB_CHECK)
    hold = crash + "  BUILD: version=%s engine=classic\n  HOLD: the flip thread tid=7 was held 3 us last | stopped under a hold of ours: %d\n"
    V = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    for name in ("crash_T__txt", "crash_T__prev__txt"):   # the plugin reads the same place (submit_hold.h sh_stop_read): 2 = the FPS lock is off
        for version, kind, bit in ((V, 2, CUP_PART), (V, 1, 0), (V, 0, 0), ("2.37", 2, 0)):
            with Sandbox(h) as sb:
                g = Game(h, sb, last_T__txt=last(), **{name: hold % (version, kind)})
                assert g.g.cu.in_.paused == bit, (name, version, kind, g.g.cu.in_.paused)
                h.lib.harness_do_retry(ctypes.byref(sb.app))
                left = (sb.cfgdir / f"crash-{CID}.prev.txt").read_text(encoding="utf-8")
                assert left == hold % (version, 0 if version == V else kind) and not g.g.cu.in_.paused, left   # the report stays, the next start holds again
    print(f"3 {len(notes)} notes, {len(texts)} texts")


def test_clean_up(h: LauncherHarness) -> None:
    HERE, GONE, AWAY = "CUSA06548", "CUSA11111", "CUSA22222"
    settings = ["config-%s.ini", "gvcache-%s.txt", "rmode-%s.txt", "uncap-%s.txt", "canvres-%s.txt", "fgok-%s", "last-%s.txt", "adapt-%s.ini", "crash-%s.txt", "gvw-%s.txt", "safe-%s.state"]
    old = ["evpack-%s-01.00-a.bin", "evpack-%s-01.00-b.old.bin", "profile-%s-01.00.bin", "profile-%s-01.00.old.bin"]
    logs = ["evpack-%s-01.05-a.bin", "evpack-%s-01.05-a.old.bin", "evpack-%s-unknown-a.bin", "evpack-%s.done", "profile-%s-01.05.bin", "profile-%s-01.10.bin", "scan-%s.txt", "scan-%s.old.txt",
            "trace-%s.txt", "trace-%s.prev.txt", "boot-%s.txt", "boot-%s.prev.txt", "crash-%s.prev.txt", "gvw-%s.old.txt"]
    general = ["probe.log", "probe.prev.log", "vcfg_launcher.ini", "vcfg_fgpaths.ini", "hz_confirmed.ini", "notify", "netpool", "sessions/session-1.json", "trace-CUSA1111.txt", "boot-CUSA111111.txt",
               "mytrace-CUSA11111.txt", "evpack-UNKNOWN-01.00-a.bin", "scan_1.txt", "remote.txt"]

    def fill(sb) -> None:
        for t in (HERE, GONE, AWAY):
            for n in settings + old + logs:
                sb.write_cfg(n % t, "x" * 3000)
        for n in general:
            sb.write_cfg(n, "recipes=1\n")

    def names(sb) -> set:
        return {p.relative_to(sb.cfgdir).as_posix() for p in sb.cfgdir.rglob("*") if p.is_file()}

    def look(sb, seen: dict, ok: int = 1, version: bytes = b"01.05"):
        a = sb.app
        a.ngames = 0
        sb.select_game(HERE, experimental=False)
        a.games[0].version = version
        h.lib.harness_seen_reset(ok)
        for t, at in seen.items():
            h.lib.harness_seen_add(t.encode())
            h.lib.harness_seen_at(t.encode(), at)
        h.lib.harness_clean_old(ctypes.byref(a), 0)
        return a

    try:
        with Sandbox(h) as sb:
            fill(sb)
            all_files = names(sb)
            a = look(sb, {HERE: 1 | 2, AWAY: 1 | 4})   # AWAY is on an external drive that is here
            want = {n % HERE for n in old} | {n % GONE for n in old + logs}
            assert a.clean_state == 1 and a.clean_files == len(want) and a.nclean == 2, (a.clean_state, a.clean_files, len(want), a.nclean)
            assert [(r.id.decode(), r.gone, r.files) for r in a.clean[:2]] == [(GONE, 1, len(old + logs)), (HERE, 0, len(old))]
            assert a.clean_kb == (len(want) * 3000 + 1023) // 1024 and names(sb) == all_files, "looking has changed something"
            drawn = h.draw_screen(a, TAB_CHECK, 0, 1)
            assert GONE in drawn and HERE in drawn and AWAY not in drawn and "CLEAN UP" in drawn, drawn
            h.lib.harness_clean_old(ctypes.byref(a), 1)
            assert all_files - names(sb) == want and not names(sb) - all_files, (all_files - names(sb)) ^ want
            assert a.clean_msg == b"%d files deleted, 0.0 MB free again." % len(want), a.clean_msg
            h.lib.harness_clean_old(ctypes.byref(a), 0)
            assert not a.clean_files and "files deleted" in h.draw_screen(a, TAB_CHECK, 0, 1)
            a.clean_open = 1
            a.tab = TAB_CHECK
            assert h.lib.harness_key(ctypes.byref(a), CROSS) == ACT_NONE   # nothing left to do
            assert h.lib.harness_key(ctypes.byref(a), CIRCLE) == ACT_NONE and not a.clean_open
        old_here = {n % HERE for n in old}
        for why, seen, ok, ver, want in (
                ("a listing failed", {HERE: 1, AWAY: 1}, 0, b"01.05", old_here),
                ("a drive is away", {HERE: 1, AWAY: 4}, 1, b"01.05", old_here),
                ("all three are here", {HERE: 1, AWAY: 1, GONE: 2}, 1, b"01.05", old_here),
                ("no version is known", {HERE: 1, AWAY: 1, GONE: 1}, 1, b"", set()),
                ("the version of the recordings", {HERE: 1, AWAY: 1, GONE: 1}, 1, b"01.00", set())):
            with Sandbox(h) as sb:
                fill(sb)
                before = names(sb)
                a = look(sb, seen, ok, ver)
                assert a.clean_files == len(want), (why, a.clean_files)
                assert (a.clean_state == 1) == (ok == 1 and 4 not in seen.values()), why
                h.lib.harness_clean_old(ctypes.byref(a), 1)
                assert before - names(sb) == want, (why, before - names(sb))
        with Sandbox(h) as sb:   # a game whose config file keeps it in the list is gone all the same (no version), and while VCFG is off nothing is deleted
            fill(sb)
            a = look(sb, {AWAY: 1}, version=b"")
            assert a.clean_files == 2 * len(old + logs), a.clean_files
            sb.write_cfg("vcfg_off", "1\n")
            before = names(sb)
            h.lib.harness_clean_old(ctypes.byref(a), 1)
            assert names(sb) == before
    finally:
        h.lib.harness_seen_reset(0)
    print("4 clean-up")


def test_old_recipes(h: LauncherHarness) -> None:
    P = "/data/GoldHEN/plugins/"
    pipe = {"shave_mode": (0, 1, 2), "reg_mode": (0, 1, 2), "pace_order": (0, 1, 2, 3), "post_mid": (0, 1, 2), "tile_idx": (-1, 10, 14), "present_copy": (0, 1, 2)}
    keep = "framegen=1\noverlay=3\nfg_ver=2\ntarget_hz=120\nfg_mult=3\nrender_mode=2\nuncap_auto=1\nhud_protect=0\nmenu_opacity=60\nforce_fg=1\nmy_key=7\n"
    combos = list(itertools.product(*pipe.values()))
    ids = [f"CUSA{30000 + i:05d}" for i in range(len(combos))]
    kept_keys = {l.split("=")[0]: l for l in keep.splitlines()}

    def fresh(sb, titles):
        sb.app = App()
        h.lib.harness_init_app(ctypes.byref(sb.app))
        sb.app.ngames = 0
        for t in titles:
            sb.select_game(t, experimental=True)
        return sb.app

    with Sandbox(h) as sb:
        h.lib.harness_recipes_reset()
        eng, buf = [], []
        for i, (t, c) in enumerate(zip(ids, combos)):   # every combination of the five places, with each engine, buffer mode and FPS lock in turn
            lock = (20, 25, 30, 45, 60)[i % 5]
            sb.write_cfg(f"config-{t}.ini", keep + f"fps_lock={lock}\nlock_rule=1\nmanual_mode=1\ntwo_buffer=1\n" + "".join(f"{k}={v}\n" for k, v in zip(pipe, c)))
            if i % 4:
                eng.append(f"{t}={i % 4}\n")
            if i % 3:
                buf.append(f"{t}={i % 3}\n")
            sb.write_cfg(f"tile_{t}", "10\n")
        absent = "CUSA40000"   # not in the list at this start
        sb.write_cfg(f"config-{absent}.ini", keep + "fps_lock=45\nlock_rule=1\nmanual_mode=1\nshave_mode=2\npost_mid=3\nreg_mode=1\n")   # 3 was kept in AUTO as well
        auto = "CUSA40001"     # never was on manual settings
        sb.write_cfg(f"config-{auto}.ini", keep + "fps_lock=40\nlock_rule=1\nmanual_mode=0\npost_mid=3\n")
        eng += [f"{absent}=2\n", "CUSA07439=1\n", "CUSA40002=3\n"]
        sb.write_cfg("vcfg_engines.ini", "".join(eng))
        sb.write_cfg("vcfg_buffers.ini", "".join(buf) + f"{absent}=1\n")
        sb.write_cfg("vcfg_launcher.ini", "fg=1\n")
        a = fresh(sb, [*ids, auto, "CUSA07439"])
        h.lib.harness_set_log(str(sb.root / "app.log").encode())
        h.lib.harness_startup(ctypes.byref(a))
        assert a.old_recipes == len(ids), (a.old_recipes, len(ids))
        h.lib.harness_set_log(None)
        assert f"{len(ids)} GAMES ON OLD MANUAL SETTINGS: AUTOMATIC AGAIN" in (sb.root / "app.log").read_text(encoding="utf-8")
        assert f"{len(ids)} games were on old manual settings and are automatic again." in h.draw_screen(a, TAB_CHECK)
        for i, t in enumerate(ids + [auto]):
            text = (sb.cfgdir / f"config-{t}.ini").read_text(encoding="utf-8")
            ini = dict(l.split("=", 1) for l in text.splitlines())
            assert len(ini) == len(text.splitlines()), (t, text)
            want = dict(manual_mode="0", shave_mode="0", reg_mode="0", pace_order="0", post_mid="3" if t == auto else "0", tile_idx="-1", present_copy="0",
                        fps_lock="40" if t == auto else str((20, 25, 30, 45, 60)[i % 5]))
            assert {k: ini[k] for k in want} == want, (t, text)
            assert {k: f"{k}={ini[k]}" for k in kept_keys} == kept_keys, (t, text)
            assert not (sb.cfgdir / f"tile_{t}").exists()
        text = (sb.cfgdir / f"config-{absent}.ini").read_text(encoding="utf-8")
        assert text == keep + "fps_lock=45\nlock_rule=1\npost_mid=3\n", text
        # the title of the first engine that was on the classic file stays there; nothing else is left of the two lists
        assert (sb.cfgdir / "vcfg_engines.ini").read_text(encoding="utf-8") == "CUSA07439=1\n" and not (sb.cfgdir / "vcfg_buffers.ini").exists()
        ini = (sb.goldhen / "plugins.ini").read_text(encoding="utf-8")
        assert f"[CUSA07439]\n{P}vcfg_classic51.prx" in ini and f"{P}vcfg_alt_16.prx" not in ini.split(f"[{ids[0]}]")[1] and f"{P}vcfg16.prx" not in ini, ini[:300]

        # the second start changes nothing; a key that a tester writes after that stays, whatever the app saves
        hand = keep + "fps_lock=30\nlock_rule=1\nmanual_mode=1\nshave_mode=1\nreg_mode=2\npace_order=3\ntile_idx=14\n"
        sb.write_cfg(f"config-{ids[0]}.ini", hand)
        state = {p.name: p.read_bytes() for p in sb.cfgdir.iterdir() if p.is_file() and p.name != "plugin_reason"}
        a = fresh(sb, [*ids, auto, "CUSA07439"])
        h.lib.harness_recipes_reset()
        h.lib.harness_startup(ctypes.byref(a))
        now = {p.name: p.read_bytes() for p in sb.cfgdir.iterdir() if p.is_file() and p.name != "plugin_reason"}
        assert a.old_recipes == 0 and now == state, (a.old_recipes, [k for k in now.keys() | state.keys() if now.get(k) != state.get(k)])
        assert "old manual settings" not in h.draw_screen(a, TAB_CHECK)
        a.games[0].s.overlay = 5
        h.lib.harness_save_settings(ctypes.byref(a))
        text = (sb.cfgdir / f"config-{ids[0]}.ini").read_text(encoding="utf-8").splitlines()
        for l in ("overlay=5", "manual_mode=1", "shave_mode=1", "reg_mode=2", "pace_order=3", "tile_idx=14", "fps_lock=30"):
            assert text.count(l) == 1, (l, text)

    for sel in (1, 2):   # the first-engine title on CLASSIC or on ALT, its copy: on the classic file it stays, at this start and at the next
        with Sandbox(h) as sb:
            h.lib.harness_recipes_reset()
            sb.write_cfg("vcfg_engines.ini", f"CUSA07439={sel}\n")
            for _ in range(2):
                a = fresh(sb, ["CUSA07439"])
                h.lib.harness_startup(ctypes.byref(a))
                h.lib.harness_recipes_reset()
                assert (sb.cfgdir / "vcfg_engines.ini").read_text(encoding="utf-8") == "CUSA07439=1\n", sel
                assert f"[CUSA07439]\n{P}vcfg_classic51.prx" in (sb.goldhen / "plugins.ini").read_text(encoding="utf-8"), sel

    with Sandbox(h) as sb:   # turned off: nothing is touched, and the start after it does it
        h.lib.harness_recipes_reset()
        t = "CUSA30000"
        sb.write_cfg(f"config-{t}.ini", keep + "manual_mode=1\nshave_mode=1\n")
        sb.write_cfg("vcfg_off", "1\n")
        a = fresh(sb, [t])
        h.lib.harness_startup(ctypes.byref(a))
        assert "manual_mode=1" in (sb.cfgdir / f"config-{t}.ini").read_text(encoding="utf-8") and not a.old_recipes
        (sb.cfgdir / "vcfg_off").unlink()
        a = fresh(sb, [t])
        h.lib.harness_startup(ctypes.byref(a))
        assert "manual_mode=0" in (sb.cfgdir / f"config-{t}.ini").read_text(encoding="utf-8") and a.old_recipes == 1
        assert "1 game was on old manual settings and is automatic again." in h.draw_screen(a, TAB_CHECK)
    print(f"5 {len(ids)} old recipes")


def test_notifications(h: LauncherHarness) -> None:
    f = "notify"
    for start, on, off_text, on_text in ((None, 1, "off\n", None), ("off\n", 0, "off\n", None), ("all\n", 1, "off all\n", "all\n"), ("OFF ALL", 0, "OFF ALL", "all\n")):
        with Sandbox(h) as sb:
            g = Game(h, sb)
            if start is not None:
                sb.write_cfg(f, start)
            g.load()
            read = lambda: (sb.cfgdir / f).read_text(encoding="utf-8") if (sb.cfgdir / f).exists() else None
            assert sb.app.notify == on, (start, sb.app.notify)
            h.lib.harness_save_settings(ctypes.byref(sb.app))
            assert read() == start, "a save that changes nothing has written the file"
            sb.app.tab, sb.app.row = TAB_OVERLAY, 5
            for _ in range(2 if on else 1):   # to OFF and back to ON, or just to ON
                h.lib.harness_key(ctypes.byref(sb.app), RIGHT)
                assert sb.app.dirty
                h.lib.harness_save_settings(ctypes.byref(sb.app))
                assert read() == (on_text if sb.app.notify else off_text), (start, sb.app.notify, read())
            assert sb.app.notify == 1 and "Notifications" in h.draw_screen(sb.app, TAB_OVERLAY)
    vn = (ROOT / "classic" / "source" / "vnotify.c").read_text(encoding="utf-8")
    assert '"/data/bb_probe/notify"' in vn and 'strstr(b, "off") != NULL' in vn   # the word and the file are the plugin's
    first = (ROOT / "plugin" / "source" / "a20_copy_impl.h").read_text(encoding="utf-8")
    code = re.sub(r"//[^\n]*", "", first)
    assert code.count("NotifyStatic(") == 1 and "static void a20_note(" in code and code.count("a20_note(") == 3 and '"/data/bb_probe/notify"' in code   # the first engine has one way to the screen too
    app = "".join((SRC / n).read_text(encoding="utf-8") for n in ("main.c", "app.c"))
    assert "NotifyStatic" not in app and "sceKernelSendNotificationRequest" not in app   # the app itself has never sent one
    print("6 notifications")


def test_installation_and_reports(h: LauncherHarness) -> None:
    P = "/data/GoldHEN/plugins/"
    say = lambda a: [a.inst[i].value.decode() for i in range(a.ninst)]
    with Sandbox(h) as sb:
        a = sb.app
        a.ngames = 0
        sb.select_game(CID, experimental=False)
        sb.select_game("CUSA08519", experimental=False)
        try:
            h.lib.harness_seen_reset(1)
            for t in (CID, "CUSA08519"):
                h.lib.harness_seen_add(t.encode())
            sb.write_cfg(f"trace-{CID}.txt", "VCFG trace\n")
            h.lib.harness_startup(ctypes.byref(a))
            assert say(a) == ["Installed right: the plugins are in place, and plugins.ini names 2 games."] and not a.inst_bad, say(a)
            # Payload Server: what the newest netpool file says, not an older one
            NO, YES = "AUTOSTART SEND FAILED rc -2 at connect (98) errno 61\nAUTOSTART HINT: nothing listens on 127.0.0.1:9090 (errno 61 = connection refused)\nNETPOOL RESULT NP-NO-CREATOR (the creator was not sent)\n", "AUTOSTART SENT 28680 bytes\nphyshm_open -> 27\n"
            SLOW = "AUTOSTART SENT 28680 bytes\nNETPOOL RESULT NP-NO-CREATOR (no ready file from the creator; nothing was taken)\n"   # the server was on
            for old, new, off in ((YES, NO, True), (NO, YES, False), (NO, SLOW, False), (NO, "AUTOSTART SEND FAILED rc -2 at connect (98) no answer in 2 s\nAUTOSTART HINT: no connection to 127.0.0.1:9090\n", False)):
                for i, (n, t) in enumerate((("CUSA08519", old), (CID, new))):
                    os.utime(sb.write_cfg(f"netpool-{n}.txt", t), (1000 + i, 1000 + i))
                sb.write_cfg("netpool", "*\n")
                h.lib.harness_inst_check(ctypes.byref(a))
                assert ("BinLoader (Payload Server) was off" in " ".join(say(a))) == off and say(a)[0].startswith("Installed right") and not a.inst_bad, (off, say(a))
            ini = sb.goldhen / "plugins.ini"
            good = ini.read_text(encoding="utf-8")

            def check(text: str | None = None) -> str:
                ini.write_text(good if text is None else text, encoding="utf-8")
                h.lib.harness_do_ini(ctypes.byref(a), 1)   # the start has put our own lines right by then
                h.lib.harness_inst_check(ctypes.byref(a))
                return " ".join(say(a))
            gs = f"{P}{OTHER_FG_PRX}\n"
            assert check(good.replace(f"[{CID}]\n", f"[{CID}]\n{gs}")).startswith("Another frame generation plugin is on in 1 game with VCFG") and a.inst_bad, say(a)
            assert check("[default]\n" + gs + good).startswith("Another frame generation plugin is on for every game"), say(a)
            assert check(good.replace(f"[{CID}]\n", f"[{CID}]\n;{gs}")).startswith("Installed right"), say(a)    # switched off there
            assert check(good + f"[CUSA99999]\n{gs}").startswith("Installed right"), say(a)                       # a game that is not here
            ini.write_text(good.replace("[CUSA08519]", "[CUSA99998]"), encoding="utf-8")
            h.lib.harness_inst_check(ctypes.byref(a))
            assert "does not name every game" in say(a)[0]
            (sb.cfgdir / f"trace-{CID}.txt").unlink()
            assert "No game has run with VCFG yet" in check() and not a.inst_bad, say(a)
            (sb.root / "app0" / "bb_probe" / "netpool").unlink()
            h.lib.harness_sync_bb_kit(ctypes.byref(a))
            assert check().startswith("1 file of VCFG is missing"), say(a)
            (sb.goldhen / "plugins" / "vcfg16.prx").unlink()
            a.plugin_state = h.lib.harness_plugin_state()
            assert check().startswith("The plugins are not in place"), say(a)
            a.turned_off = 1
            assert check() == "VCFG is turned off. 04 PLUGIN, CROSS turns it on."
        finally:
            h.lib.harness_seen_reset(0)
    main_c = (SRC / "main.c").read_text(encoding="utf-8")
    rep = main_c[main_c.index("static int report_build("):main_c.index("static char *report_for_wipe(App *a, size_t *n)\n{")]
    assert 'CFGDIR "/last-%s.txt"' in rep
    assert "last-" not in main_c[main_c.index("static void check_auto_send_crashes("):main_c.index("static void do_telemetry_toggle(")]
    print("7 installation")


def test_texts_fit(h: LauncherHarness) -> None:
    app_c, cu = (SRC / "app.c").read_text(encoding="utf-8"), (SRC / "checkup.h").read_text(encoding="utf-8")
    assert "const int isz = 168, tx = M + 44 + isz + 34, tw = w - (tx - M) - 34;" in app_c, "geometry changed: update this check"
    tw = 1920 - 2 * 77 - (44 + 168 + 34) - 34
    says = [re.sub(r"%d", "120", x).replace("%s", " after 120 minutes") for x in re.findall(r'SAY\(\w+, (?:in->testing == 2 \? )?"([^"]+)"', cu)]
    notes = [re.sub(r"%d", "100", x).replace("%s", "a_plugin_with_a_long_name.prx") for x in re.findall(r'NOTE\("([^"]+)"', cu)]
    assert len(says) > 20 and len(notes) > 12, (len(says), len(notes))
    wid = T._real_widths(*[("InterDisplay-Medium.ttf", 80, -3, x) for x in says])
    for x, w in zip(says, wid):
        assert w <= 1.9 * tw, f"{x!r}: {w} px, more than two lines"
    for x, w in zip(notes, T._real_widths(*[("Inter-Medium.ttf", 37, 0, x) for x in notes])):
        assert w <= 1.9 * tw, f"{x!r}: {w} px"
    table = cu[cu.index("static inline const char *cu_sug_say("):cu.index("static inline void cu_time(")]
    what = re.findall(r'\{ "([^"]+)", "([^"]+)", "([^"]+)" \}', table)
    assert len(what) == 5
    mono = [w[1] for w in what] + re.findall(r'\? "([^"]+\.)"', cu[cu.index("cu_paused_say"):cu.index("typedef struct {\n    LastRun last;")])
    room = 1920 - 2 * 77 - 158
    for x, w in zip(mono, T._real_widths(*[("JetBrainsMono-Medium.ttf", 25, 0, x) for x in mono])):
        assert w <= room, f"{x!r}: {w} px of {room}"
    main_c = (SRC / "main.c").read_text(encoding="utf-8")
    inst = [x.replace("%d", "100").replace("%s", "s") for x in re.findall(r'inst_say\(a, \d, "([^"]+)"', main_c)]
    assert len(inst) >= 8
    for x, w in zip(inst, T._real_widths(*[("JetBrainsMono-Medium.ttf", 25, 0, x) for x in inst])):
        assert w <= 1920 - 2 * 77 and len(x) < 119, f"{x!r}: {w} px"
    print("8 texts:", len(says), "sentences,", len(notes), "notes")


def main() -> int:
    h = LauncherHarness()
    try:
        for f in (test_sentences_and_suggestions, test_cross_does_it_and_takes_it_back, test_retry_only_when_something_is_given_up, test_clean_up, test_old_recipes, test_notifications,
                  test_installation_and_reports, test_texts_fit):
            f(h)
    finally:
        h.close()
    print("test_checkup: ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
