#!/usr/bin/env python3
"""A game's own rows in the app (01 GAMES, TRIANGLE): FPS lock, Upscaling, Upscale filter, Unlock FPS, HUD protection, Game vectors, Force FG, FG path.

They were only in the menu in the game (owner, 2026-12-25). The real app.c and main.c run on the host, driven by the pad and by files:
 1. every row is reached with the pad, in the order of the menu in the game, shows the file's value and writes the plugin's key and value;
 2. a save writes only the rows moved in the app: what the running game wrote meanwhile stays, and nothing is written for a game without a file;
 3. Upscale filter needs Upscaling, Game vectors FG mode Quality, HUD protection / Game vectors / Force FG frame generation; the defaults and the new engine have none;
 4. with FG off FPS lock, Upscaling and Unlock FPS keep the plugin mapped, through a save and a load; off on the card it is not mapped;
 5. each key is there once, and the plugin's parser has it with that range;
 6. the rows show what the file has after a reset, an install, the advisor and a wipe; FG switched off in the game's own menu keeps the plugin whatever a row does;
 7. the help text of each row fits its five lines whole, a card's label its place beside the number, and nothing the player reads has the old names.
"""
from __future__ import annotations

import ctypes
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_launcher_advisor_uninstall import LauncherHarness, Sandbox, _real_widths  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
UP, RIGHT, DOWN, LEFT, TRIANGLE, CIRCLE, CROSS = 0x10, 0x20, 0x40, 0x80, 0x1000, 0x2000, 0x4000
T = "CUSA06548"
ORDER = [0, 7, 8, 9, 4, 16, 15, 11, 17, 18, 12, 14, 13]      # all rows of a game with FG on, FG mode Quality and Upscaling


def key(h, sb, *b):
    for x in b:
        h.lib.harness_key(ctypes.byref(sb.app), x)


def go(h, sb, row):
    for _ in range(20):
        if sb.app.row == row:
            return
        key(h, sb, DOWN)
    raise AssertionError(f"row {row} is not reached")


def walk(h, sb):
    """the rows DOWN passes, from the first one back to it"""
    go(h, sb, 0)
    seen = [0]
    for _ in range(20):
        key(h, sb, DOWN)
        if sb.app.row == 0:
            return seen
        seen.append(sb.app.row)
    raise AssertionError(seen)


def opened(h, sb, text):
    g = sb.select_game(T, experimental=False)
    if text is not None:
        sb.write_cfg(f"config-{T}.ini", text)
    h.lib.harness_load_settings(ctypes.byref(sb.app))
    sb.app.tab, sb.app.detail = 0, 0
    key(h, sb, TRIANGLE)
    assert sb.app.detail == 1
    return g


def saved(h, sb):
    h.lib.harness_save_settings(ctypes.byref(sb.app))
    return (sb.cfgdir / f"config-{T}.ini").read_text(encoding="utf-8").splitlines()


def mapped(h, sb):
    p = h.lib.harness_ini_update(ctypes.byref(sb.app), b"", 1)
    s = ctypes.string_at(p).decode()
    h.lib.harness_free(p)
    m = re.search(r"\[%s\]\n([^\[]*)" % T, s)
    return bool(m and "vcfg" in m[1])


def main() -> None:
    h = LauncherHarness()
    try:
        check(h)
    finally:
        h.close()
    print("test_launcher_game_rows: OK")


def bin_off_window(h, sb):
    """BinLoader is off: the window takes every button, CROSS or CIRCLE closes it and does nothing else"""
    g = opened(h, sb, None)
    key(h, sb, CIRCLE)
    sb.app.tab = 0
    for closes in (CROSS, CIRCLE):
        sb.app.bin_off, fg = 1, g.s.fg
        key(h, sb, TRIANGLE, RIGHT, DOWN)
        assert sb.app.bin_off == 1 and sb.app.detail == 0 and g.s.fg == fg
        assert h.lib.harness_key(ctypes.byref(sb.app), 0x08) != 0 and sb.app.bin_off == 1, "OPTIONS saves and leaves as ever"
        key(h, sb, closes)
        assert sb.app.bin_off == 0 and sb.app.detail == 0 and g.s.fg == fg
    main_c = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8").replace("\r\n", "\n")
    fn = main_c[main_c.index("static int payload_port_state(void)"):]
    fn = re.sub(r"//[^\n]*", "", fn[:fn.index("\n}\n")])
    assert "connect(" not in fn and "listen(" not in fn and fn.index("bind(") < fn.index("net_close_sock(s)"), "a connection without a payload ends GoldHEN's server"
    app_c = (ROOT / "launcher" / "src" / "app.c").read_text(encoding="utf-8").replace("\r\n", "\n")
    win = app_c[app_c.index("static void draw_bin_off("):]
    win = win[:win.index("\n}\n")]
    lines = [t.replace('\\"', '"') for t in re.findall(r'"((?:[1-3]\. |Then )(?:[^"\\]|\\.)*)"', win)]
    assert len(lines) == 4 and "Payload Server" in lines[1] and "BinLoader" in lines[1]
    assert max(_real_widths(*(("Inter-Medium.ttf", 37, 0, t) for t in lines))) <= 1240 - 88
    says = re.findall(r'"(BinLoader \(Payload Server\)[^"]+)"', main_c)
    assert len(says) == 3 and max(_real_widths(*(("JetBrainsMono-Medium.ttf", 25, 0, t) for t in says))) <= 1920 - 2 * 77 and max(map(len, says)) < 120, says
    print("8 BinLoader is off: the window, its texts, no connection to the port")


def check(h: LauncherHarness) -> None:
    full = "framegen=1\nfg_ver=1\nrender_mode=2\nuncap_auto=1\nupscaler=0\nhud_protect=0\ncv_gv=0\nforce_fg=1\nfps_lock=40\nlock_rule=1\n"
    with Sandbox(h) as sb:                                                    # 1
        g = opened(h, sb, full)
        o = g.opt
        assert (o.rscale, o.uncap, o.ups, o.hud, o.gv, o.force, g.dev.fps_lock, o.changed) == (2, 1, 0, 0, 0, 1, 5, 0)
        assert walk(h, sb) == ORDER, walk(h, sb)
        back = [0]
        for _ in range(len(ORDER) - 1):
            key(h, sb, UP)
            back.append(sb.app.row)
        assert back[1:] == ORDER[:0:-1], back
        for row, k, was, press, want in ((11, "fps_lock", 40, RIGHT, 45), (11, "fps_lock", 45, LEFT, 40), (12, "render_mode", 2, RIGHT, 3), (12, "render_mode", 3, RIGHT, 4),
                                         (12, "render_mode", 4, LEFT, 3), (13, "upscaler", 0, RIGHT, 1), (14, "uncap_auto", 1, RIGHT, 0), (15, "hud_protect", 0, LEFT, 1),
                                         (16, "cv_gv", 0, RIGHT, 1), (17, "force_fg", 1, RIGHT, 0)):
            assert f"{k}={was}" in saved(h, sb), (row, k, was)
            go(h, sb, row)
            key(h, sb, press)
            L = saved(h, sb)
            assert L.count(f"{k}={want}") == 1 and sum(x.split("=")[0] == k for x in L) == 1, (row, k, want, L)
            assert g.opt.changed == 0
        drawn = h.draw_screen(sb.app, 0, detail=1)
        for w in ("FG mode", "QUALITY", "Upscaling", "PERFORMANCE", "Upscale filter", "SHARP", "Unlock FPS", "HUD protection", "Game vectors", "Force FG", "FPS lock", "40 FPS"):
            assert w in drawn, (w, drawn[:1500])
    print("1 seven rows: reached with the pad, drawn, written with the plugin's keys")

    with Sandbox(h) as sb:                                                    # 2
        g = opened(h, sb, "framegen=1\nrender_mode=1\nuncap_auto=0\nfps_lock=50\nlock_rule=1\n")
        go(h, sb, 14)
        key(h, sb, RIGHT)
        sb.write_cfg(f"config-{T}.ini", "framegen=1\nrender_mode=3\nuncap_auto=0\nupscaler=0\nhud_protect=2\nfps_lock=35\nlock_rule=1\nforce_fg=1\n")   # the running game
        L = saved(h, sb)
        for x in ("uncap_auto=1", "render_mode=3", "upscaler=0", "hud_protect=2", "fps_lock=35", "force_fg=1"):
            assert L.count(x) == 1, (x, L)
        assert "uncap_auto=0" not in L
    with Sandbox(h) as sb:
        opened(h, sb, None)
        L = saved(h, sb)
        assert not any(x.startswith(("render_mode", "uncap_auto", "upscaler", "hud_protect", "cv_gv", "force_fg")) for x in L), L
        assert "fps_lock=60" in L
    print("2 only a row moved in the app is written")

    with Sandbox(h) as sb:                                                    # 3
        g = opened(h, sb, "framegen=1\n")
        assert walk(h, sb) == [r for r in ORDER if r != 13]
        g.s.fg_ver = 2
        assert walk(h, sb) == [r for r in ORDER if r not in (13, 16)]
        g.s.fg = 0
        assert walk(h, sb) == [0, 8, 4, 11, 12, 14]
        g.opt.rscale = 1
        assert walk(h, sb) == [0, 8, 4, 11, 12, 14, 13]
        key(h, sb, CIRCLE)
        sb.app.tab, sb.app.row = 1, 0
        assert walk(h, sb) == [0, 7, 8, 9, 4, 10], "the defaults are as they were"
    print("3 a row is there when it can do something, the defaults are as they were")

    with Sandbox(h) as sb:                                                    # 4
        for row, back in ((14, RIGHT), (12, LEFT), (11, LEFT)):
            g = opened(h, sb, "framegen=0\n")
            assert not mapped(h, sb) and "PLUGIN NOT LOADED" in h.draw_screen(sb.app, 0, detail=1)
            go(h, sb, row)
            key(h, sb, RIGHT)
            assert mapped(h, sb) and g.menu_off and "FG OFF, PLUGIN ON" in h.draw_screen(sb.app, 0, detail=1), row
            assert "framegen=0" in saved(h, sb)
            h.lib.harness_load_settings(ctypes.byref(sb.app))
            assert mapped(h, sb), (row, "lost by a load")
            sb.app.detail, sb.app.row = 1, row
            key(h, sb, back)
            assert not mapped(h, sb), (row, "back to the default: no plugin")
        g = opened(h, sb, "framegen=1\nuncap_auto=1\n")
        go(h, sb, 0)
        key(h, sb, RIGHT)
        assert not g.s.fg and mapped(h, sb), "FG off in the list: Unlock FPS below it goes on"
        g = opened(h, sb, "framegen=1\nuncap_auto=1\n")
        key(h, sb, CIRCLE)
        key(h, sb, CROSS)
        assert not g.s.fg and not mapped(h, sb), "off on the card: no plugin"
        assert "FG OFF/NO PLUGIN" in h.draw_screen(sb.app, 0, detail=0)
    with Sandbox(h) as sb:                                                    # 120 FPS: only at 100 / 120 Hz, kept over a time at 60 Hz, and no reason of its own to load the plugin
        g = opened(h, sb, "framegen=1\ntarget_hz=120\nfps_lock=60\nlock_rule=1\n")
        go(h, sb, 11)
        key(h, sb, RIGHT)
        assert "fps_lock=120" in saved(h, sb) and "120 FPS" in h.draw_screen(sb.app, 0, detail=1)
        h.lib.harness_load_settings(ctypes.byref(sb.app))
        sb.app.detail, sb.app.row = 1, 11
        assert g.dev.fps_lock == 9 and "fps_lock=120" in saved(h, sb), "read back, and a save of something else keeps it"
        key(h, sb, RIGHT)
        assert "fps_lock=20" in saved(h, sb)
        key(h, sb, LEFT, LEFT)
        assert "fps_lock=60" in saved(h, sb)
        g = opened(h, sb, "framegen=0\ntarget_hz=120\nfps_lock=120\nlock_rule=1\n")
        assert mapped(h, sb) and "120 FPS" in h.draw_screen(sb.app, 0, detail=1)
        go(h, sb, 8)
        key(h, sb, RIGHT)                                                      # 120 -> 60 Hz
        assert g.s.target_hz == 60 and not mapped(h, sb), "at 60 Hz it is 60: nothing to load the plugin for"
        L = saved(h, sb) if (sb.cfgdir / f"config-{T}.ini").exists() else ["fps_lock=120"]
        assert "fps_lock=120" in L and "120 FPS" not in h.draw_screen(sb.app, 0, detail=1), L
        go(h, sb, 11)
        key(h, sb, RIGHT)
        assert g.dev.fps_lock == 1, "from the 60 it shows to 20"
    print("4 FG off: the rows that work without it keep the plugin, the card switches all off")

    lock = lambda g: (60, 20, 25, 30, 35, 40, 45, 50, 55)[g.dev.fps_lock]  # noqa: E731                 # 6
    for name in ("harness_do_retry", "harness_do_install"):
        with Sandbox(h) as sb:
            g = opened(h, sb, full)
            getattr(h.lib, name)(ctypes.byref(sb.app))
            L = saved(h, sb)
            assert "fps_lock=40" in L and lock(g) == 40, (name, lock(g), L)
            sb.app.tab, sb.app.detail = 0, 1
            go(h, sb, 11)
            key(h, sb, RIGHT)
            assert "fps_lock=45" in saved(h, sb), (name, "one step from what the row showed")
    with Sandbox(h) as sb:
        g = opened(h, sb, full)
        h.lib.harness_do_clean(ctypes.byref(sb.app))
        o = g.opt
        assert (o.rscale, o.uncap, o.ups, o.hud, o.gv, o.force, o.changed, lock(g), g.menu_off) == (0, 0, 1, 1, 1, 0, 0, 60, 0), "the files are gone, so are their values"
    saved_by_game = re.search(r'#define MENU_SAVED "([^"]+)"', (ROOT / "launcher/src/main.c").read_text(encoding="utf-8"))[1]
    for text in (f"framegen=0\n{saved_by_game}\n", "framegen=0\nmenu_off=1\n"):       # as the game left it; as the app has rewritten it
        with Sandbox(h) as sb:
            for row, on, off in ((14, RIGHT, LEFT), (12, RIGHT, LEFT), (11, RIGHT, LEFT)):
                g = opened(h, sb, text)
                assert mapped(h, sb), text
                go(h, sb, row)
                key(h, sb, on)
                key(h, sb, off)
                assert not g.opt.uncap and not g.opt.rscale and lock(g) == 60
                assert mapped(h, sb) and "menu_off=1" in saved(h, sb), (row, "the game's own menu needs the plugin to come back")
                h.lib.harness_load_settings(ctypes.byref(sb.app))
                assert mapped(h, sb), row
    print("6 the rows show the file after RETRY, an install, a wipe; the menu in the game keeps the plugin")

    main_c = (ROOT / "classic" / "source" / "main.c").read_text(encoding="utf-8")      # 5
    for k in ("render_mode", "uncap_auto", "upscaler", "hud_protect", "cv_gv", "force_fg", "fps_lock"):
        assert f'strcmp(key, "{k}") == 0' in main_c, k
    assert "c->render_mode = (val >= 1 && val <= 4) ? val : 0;" in main_c
    names = re.search(r"opt_render_name\(int m\) \{ return (.*?);", (ROOT / "classic/source/opt_status.h").read_text(encoding="utf-8"))[1]
    app_c = (ROOT / "launcher" / "src" / "app.c").read_text(encoding="utf-8")
    body = app_c[app_c.index("static const char *rscale_name(int v)"):]
    ours = re.findall(r'"([^"]+)"', body[:body.index("};")])
    theirs = re.findall(r'"([^"]+)"', names)
    assert [x.upper() for x in theirs[-1:] + theirs[:-1]] == ours, (theirs, ours)
    print("5 the keys and the names are the plugin's")

    guide = app_c[app_c.index("static const char *settings_row_guide("):app_c.index("static void draw_detail(")]                # 7
    texts = re.findall(r'"([A-Z][^"]+)"', guide)
    m = re.search(r"draw_wrapped\(c, &f->mono, M, c->h - FOOT - 156, 34, left - 60, (\d), guide, th.dim, 0\);", app_c)
    assert len(texts) == 19 and m and "int y = top + 58, left = 520;" in app_c, len(texts)
    one, thirty = _real_widths(("JetBrainsMono-Medium.ttf", 25, 0, "0"), ("JetBrainsMono-Medium.ttf", 25, 0, "0" * 30))
    assert thirty == 30 * one                                                  # one width for every letter

    def wrapped(t, room):                                                      # draw_wrapped
        lines = [""]
        for w in t.split(" "):
            if lines[-1] and (len(lines[-1]) + 1 + len(w)) * one > room:
                lines.append(w)
            else:
                lines[-1] = (lines[-1] + " " + w).strip()
        return lines
    for t in texts:
        lines = wrapped(t, 520 - 60)
        assert len(lines) <= int(m[1]), (len(lines), lines)
        assert 1080 - 72 - 156 + 34 * (len(lines) - 1) <= 1080 - 72 - 16, "in the footer"
    assert "#define FOOT 72" in app_c
    assert 'cat(lab, g->s.fg_ver == 2 ? "PERF" : "QUALITY");' in app_c and '{ cat(lab, "/"); cat(lab, hz_name(g->s.target_hz)); }' in app_c
    for hz in ("", "/100 HZ", "/120 HZ"):
        num, *lab = _real_widths(("InterDisplay-Medium.ttf", 80, -3, "120" if hz else "60"), *(("JetBrainsMono-Medium.ttf", 25, 1, w + hz) for w in ("QUALITY", "PERF")))
        assert max(lab) + 8 <= 403 - 2 * 22 - num, (hz, lab, num)
    num, *lab = _real_widths(("InterDisplay-Medium.ttf", 80, -3, "120"), *(("JetBrainsMono-Medium.ttf", 25, 1, w) for w in ("120 HZ IN GAME", "100 HZ IN GAME")))
    assert max(lab) + 8 <= 403 - 2 * 22 - num, ("FG off, 120 FPS", lab, num)
    for f in ("app.c", "main.c", "checkup.h"):   # checkup.h: its sentences are measured by test_checkup.py
        for ln in (ROOT / "launcher" / "src" / f).read_text(encoding="utf-8").splitlines():
            for w in re.findall(r'"((?:[^"\\\\]|\\\\.)*)"', re.split(r"(?:^|\s)// ", ln)[0]):
                assert not re.search(r"\bL3\b(?! ?\+ ?R3| R3)|\b2\.37\b|render scale|\bupscaler\b(?!$)|fg version", w, re.I), (f, w)
    print("7 the texts fit, no old names")
    with Sandbox(h) as sb:
        bin_off_window(h, sb)


if __name__ == "__main__":
    main()
