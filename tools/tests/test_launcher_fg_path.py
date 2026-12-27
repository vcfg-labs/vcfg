#!/usr/bin/env python3
"""FG path per game (01 GAMES, TRIANGLE): the game's own choice wins, a game without one follows 06 BETA. The real launcher on the host.

 1. files of an older version: every game follows the value of 06 BETA, and nothing new is written;
 2. the row goes SAME, AUTO, NEW, CLASSIC 2.36 and back, and shows which value counts;
 3. the own choice is in config-<CUSA>.ini, also AUTO under another value of 06 BETA, and survives a restart, an install and the menu in the game;
 4. a new value clears the PS4 Pro strikes of that game only; the same value keeps them;
 5. a bad value follows 06 BETA; a wipe forgets the choice.
"""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_launcher_advisor_uninstall import LauncherHarness, Sandbox  # noqa: E402

DOWN, RIGHT, LEFT, TRIANGLE = 0x40, 0x20, 0x80, 0x1000
T, OTHER = "CUSA06548", "CUSA91234"
ROW = 18


def main() -> None:
    h = LauncherHarness()
    try:
        check(h)
    finally:
        h.close()
    print("test_launcher_fg_path: OK")


def check(h: LauncherHarness) -> None:
    def key(sb, b):
        h.lib.harness_key(ctypes.byref(sb.app), b)

    def save(sb):
        h.lib.harness_save_settings(ctypes.byref(sb.app))
        return conf(sb, T), conf(sb, OTHER)

    def load(sb):
        h.lib.harness_load_settings(ctypes.byref(sb.app))

    def conf(sb, t):
        lines = (sb.cfgdir / f"config-{t}.ini").read_text(encoding="utf-8").splitlines()
        v = [x for x in lines if x.startswith("fg_path=")]
        assert len(v) == 1, (t, v)
        return int(v[0][8:])

    def start(sb, glob):
        sb.select_game(OTHER)
        g = sb.select_game(T, experimental=False)
        sb.write_cfg("vcfg_launcher.ini", f"fg_path={glob}\n")
        for t in (T, OTHER):
            sb.write_cfg(f"config-{t}.ini", f"framegen=1\nfg_ver=1\nfg_path={glob}\n")
        load(sb)
        sb.app.tab, sb.app.detail = 0, 0
        key(sb, TRIANGLE)
        for _ in range(20):
            if sb.app.row == ROW:
                return g
            key(sb, DOWN)
        raise AssertionError("the FG path row is not reached")

    def shown(sb):
        return h.draw_screen(sb.app, 0, detail=1, dev_expand=0)

    with Sandbox(h) as sb:                                                    # 1
        g = start(sb, 1)
        store = sb.cfgdir / "vcfg_fgpaths.ini"
        assert g.fgp_sel == 0 and save(sb) == (1, 1) and not store.exists()
        sb.app.fg_path = 2
        assert save(sb) == (2, 2)
        print("1 no own value: 06 BETA counts")

        for want, text in ((0, "AUTO"), (1, "NEW"), (2, "CLASSIC 2.36")):      # 2, 3
            key(sb, RIGHT)
            assert save(sb) == (want, 2), want
            s = shown(sb)
            assert "FG path" in s and text in s and "06 BETA: " not in s, text
            load(sb)
            assert g.fgp_sel == want + 1, "lost after a restart"
        key(sb, RIGHT)
        assert g.fgp_sel == 0 and "06 BETA: CLASSIC 2.36" in shown(sb)
        assert save(sb) == (2, 2) and not store.exists()
        key(sb, LEFT)
        assert g.fgp_sel == 3
        key(sb, LEFT)
        assert save(sb) == (1, 2) and store.read_text(encoding="utf-8") == f"{T}=2\n"
        sb.write_cfg(f"config-{T}.ini", "framegen = 1\nfg_ver = 1\nfg_path = 1\n")    # saved by the menu in the game
        load(sb)
        assert save(sb) == (1, 2)
        h.lib.harness_do_install(ctypes.byref(sb.app))
        load(sb)
        assert g.fgp_sel == 2 and save(sb) == (1, 2)
        print("2, 3 the own value wins, is shown and is kept")

        strikes = [f"{k}-{t}.strike" for t in (T, OTHER) for k in ("pro_try", "pro_cls")]    # 4
        for n in strikes:
            sb.write_cfg(n, "1\n")
        save(sb)
        assert all((sb.cfgdir / n).exists() for n in strikes), "a save without a change clears strikes"
        key(sb, RIGHT)
        assert save(sb) == (2, 2)
        assert [(sb.cfgdir / n).exists() for n in strikes] == [False, False, True, True]
        print("4 a new value clears the strikes of its game only")

        for bad in ("7", "-1", "x"):                                          # 5
            store.write_text(f"{T}={bad}\n", encoding="utf-8")
            load(sb)
            assert g.fgp_sel == 0, bad
        g.fgp_sel = 2
        save(sb)
        h.lib.harness_do_clean(ctypes.byref(sb.app))
        assert not store.exists() and g.fgp_sel == 0
        print("5 a bad value is ignored, a wipe forgets the choice")


if __name__ == "__main__":
    main()
