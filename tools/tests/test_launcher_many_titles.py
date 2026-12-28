#!/usr/bin/env python3
"""A library of 1,000 games (public issue #54): the real launcher lists, maps, saves and draws all of them, with bounded icon memory."""
from __future__ import annotations

import ctypes
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_launcher_advisor_uninstall import LauncherHarness, Sandbox  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
N = 1000
IDS = [f"CUSA{90000 + i}" for i in range(N)]


def main() -> None:
    h = LauncherHarness()
    try:
        check(h)
    finally:
        h.close()
    print("test_launcher_many_titles: OK")


def check(h: LauncherHarness) -> None:
    with Sandbox(h) as sb:
        app = ctypes.byref(sb.app)
        slots = len(sb.app.games)
        assert slots >= N, slots
        sb.app.ngames = 0   # as after a scan that found none of the supported games
        for t in IDS:
            meta = sb.root / "user" / "appmeta" / t
            meta.mkdir(parents=True)
            (meta / "icon0.png").write_bytes(b"x")
            g = sb.select_game(t)
            g.installed = 0
            h.lib.harness_load_meta(ctypes.byref(g))
        games = sb.app.games[:N]
        assert all(g.installed for g in games), "an icon left out must not hide the game"
        held = sum(g.iw * g.ih * 4 for g in games if g.icon)
        shown = sum(bool(g.icon) for g in games)
        assert held <= 200 << 20 and shown == 512 and not games[-1].icon, (held, shown)
        print(f"1 {N} titles: {shown} icons, {held >> 20} MB, the others have the placeholder")

        for i in (0, N - 1):
            sb.app.sel = i
            for detail in (0, 1):
                assert sb.app.games[i].id.decode() in h.draw_screen(sb.app, 0, detail=detail), (i, detail)
        print("2 the first and the last game are drawn, with and without an icon")

        p = h.lib.harness_ini_update(app, b"", 1)
        ini = ctypes.string_at(p).decode()
        h.lib.harness_free(p)
        for t in IDS:
            assert len(re.findall(r"^\[%s\]" % t, ini, re.M)) == 1, t
        p = h.lib.harness_ini_update(app, ini.encode(), 1)
        assert ctypes.string_at(p).decode() == ini, "a second install changes plugins.ini"
        h.lib.harness_free(p)
        cap = re.search(r'bfile\(&r, "plugins.ini", INI, (\d+)u << 10\)', (ROOT / "launcher/src/main.c").read_text(encoding="utf-8"))
        assert len(ini) * slots / len(IDS) < int(cap[1]) << 10, "the bug report cuts plugins.ini"
        print(f"3 every title has one section in plugins.ini ({len(ini)} bytes)")

        last = sb.app.games[N - 1]
        last.fgp_sel, last.dev.fps_lock, last.opt.changed = 2, 3, 1
        h.lib.harness_save_settings(app)
        last.fgp_sel = last.dev.fps_lock = 0
        h.lib.harness_load_settings(app)
        last = sb.app.games[N - 1]
        assert (last.fgp_sel, last.dev.fps_lock) == (2, 3), (last.fgp_sel, last.dev.fps_lock)
        print("4 the choices of the last title survive a save and a load")


if __name__ == "__main__":
    main()
