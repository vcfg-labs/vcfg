#!/usr/bin/env python3
"""The default cadence, pinned: for every (refresh, multiplier) the plugin offers, which refresh each flip of a pair is
shown on and which phase the generated frame was made for. The table comes from the real pacing code on the virtual
console of cadence_rig.py; any change of the pacing shows up as a diff of fixtures/cadence_default.txt.

  python test_cadence_table.py                      compare with the pinned table
  python test_cadence_table.py --print [ROOT]       print the table of this tree (or of the tree at ROOT)
  python test_cadence_table.py --update             write it (only together with a change that means to move it)

Row: <pairs of 120> x N=<refreshes from real to real> | mid<k> @<refresh after the real before> t=<made for>
due=<the phase of that refresh> | real @N.
"""
import collections
import difflib
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig   # noqa: E402

PINNED = pathlib.Path(__file__).resolve().parent / "fixtures" / "cadence_default.txt"
FRAMES, WINDOW = 600, 120
# (CPU us, GPU us after the submit). "own" titles limit themselves to 30 fps, "paced" ones are held by our pacer.
# The GPU share is what the console shows: our frame is finished before the game hands over the next one (busy skips 0).
FAST, SLOW, NATIVE60 = (10000, 3000), (41300, 8000), (8000, 4000)
OWN30 = dict(limit_us=33366.7)
SCENES = [
    ("60 Hz x2, game limits itself to 30", 60, FAST, dict(mult=2, nmid=1, **OWN30)),
    ("60 Hz x2, game held by our pacer", 60, FAST, dict(mult=2, nmid=1)),
    ("60 Hz x2, VideoOut path", 60, FAST, dict(mult=2, nmid=1, vout=1, **OWN30)),
    ("60 Hz x2, classic 2.36", 60, FAST, dict(mult=2, nmid=3, canvas=0, **OWN30)),
    ("60 Hz x2, classic 2.36, held by our pacer", 60, FAST, dict(mult=2, nmid=3, canvas=0)),
    ("60 Hz x2, 41.3 ms game", 60, SLOW, dict(mult=2, nmid=1)),
    ("120 Hz x2, game limits itself to 30", 120, FAST, dict(mult=2, nmid=4, **OWN30)),
    ("120 Hz x2, game held by our pacer", 120, FAST, dict(mult=2, nmid=4)),
    ("120 Hz x2, classic 2.36", 120, FAST, dict(mult=2, nmid=3, canvas=0, **OWN30)),
    ("120 Hz x2, classic 2.36, held by our pacer", 120, FAST, dict(mult=2, nmid=3, canvas=0)),
    ("120 Hz x3, game limits itself to 30", 120, FAST, dict(mult=3, nmid=3, **OWN30)),
    ("120 Hz x3, game held by our pacer", 120, FAST, dict(mult=3, nmid=3)),
    ("120 Hz x3, VideoOut path, game limits itself to 30", 120, FAST, dict(mult=3, nmid=3, vout=1, **OWN30)),
    ("120 Hz x4, game limits itself to 30", 120, FAST, dict(mult=4, nmid=4, c3=6650, **OWN30)),
    ("120 Hz x4, game held by our pacer", 120, FAST, dict(mult=4, nmid=4, c3=6650)),
    ("120 Hz x4, VideoOut path, game limits itself to 30", 120, FAST, dict(mult=4, nmid=4, c3=6650, vout=1, **OWN30)),
    ("120 Hz x4, 41.3 ms game", 120, SLOW, dict(mult=4, nmid=4, c3=6650)),
    ("60 -> 120, native 60 game", 120, NATIVE60, dict(mult=2, nmid=4, c1=3500, native60=1, limit_us=16683.3)),
    ("60 -> 120, VideoOut path", 120, NATIVE60, dict(mult=2, nmid=4, c1=3500, native60=1, vout=1, limit_us=16683.3)),
    ("120 Hz x3, native 60 game", 120, NATIVE60, dict(mult=3, nmid=4, c1=3500, native60=1, limit_us=16683.3)),
    ("120 Hz x4, native 60 game", 120, NATIVE60, dict(mult=4, nmid=4, c1=3500, native60=1, limit_us=16683.3)),
    ("120 Hz x4, VideoOut path, native 60 game", 120, NATIVE60, dict(mult=4, nmid=4, c1=3500, native60=1, vout=1, limit_us=16683.3)),
    ("100 Hz x2, game limits itself to 30", 100, FAST, dict(mult=2, nmid=3, **OWN30)),
    ("100 Hz x2, 2.36 tier, game limits itself to 30", 100, FAST, dict(mult=2, nmid=3, c236=1, c1=3000, **OWN30)),
    ("100 Hz x3, game limits itself to 30", 100, FAST, dict(mult=3, nmid=3, **OWN30)),
    ("50 -> 100, native 50 game", 100, NATIVE60, dict(mult=2, nmid=3, c1=3500, native60=1, limit_us=20000.0)),
    ("100 Hz x3, native 50 game", 100, NATIVE60, dict(mult=3, nmid=3, c1=3500, native60=1, limit_us=20000.0)),
]


def scene(exe, hz, load, kw):
    r = rig.run(exe, hz, [load] * FRAMES, **kw)
    return r, rig.pairs(r, FRAMES - 4 - WINDOW, FRAMES - 4)


def table(root=rig.ROOT) -> str:
    exe = rig.build(root)
    out = []
    for name, hz, load, kw in SCENES:
        r, ps = scene(exe, hz, load, kw)
        m = rig.metrics(r, FRAMES - 4 - 3 * WINDOW, FRAMES - 4)
        em, nvb, rate = r.game[-1][3:]
        out.append(f"[{name}] multiplier x{em}, pair {nvb}, flip rate {rate}, game {m['fps']:.1f} fps, "
                   f"pictures {m['pics']:.1f}/s, error rms {m['rms']:.2f} ms, queue peak {r.end['qpeak']}")
        rows = collections.Counter(rig.pattern_rows([p])[0][9:] for p in ps)
        out += [f"  {n:3d} x {row}" for row, n in sorted(rows.items(), key=lambda kv: (-kv[1], kv[0]))]
    return "\n".join(out) + "\n"


class TestCadenceTable(unittest.TestCase):
    def test_default_cadence_is_the_pinned_one(self) -> None:
        old, new = PINNED.read_text(encoding="utf-8").replace("\r\n", "\n"), table()
        if old != new:
            self.fail("the cadence moved:\n" + "".join(difflib.unified_diff(
                old.splitlines(True), new.splitlines(True), "pinned", "this tree", n=1)))

    def test_the_rig_shows_what_the_console_logged(self) -> None:
        """CADENCE lines of base consoles at 120 / 100 Hz: how many refreshes the real frame stayed on screen."""
        exe = rig.build()

        def real_holds(hz, load, kw):
            r, _ = scene(exe, hz, load, kw)
            vb = [(k, v) for _, k, v, _ in r.shown][-400:]
            c = collections.Counter(b[1] - a[1] for a, b in zip(vb, vb[1:]) if a[0] == 0)
            mids = {b[1] - a[1] for a, b in zip(vb, vb[1:]) if a[0]}
            return c, mids
        c, mids = real_holds(120, FAST, dict(mult=3, nmid=3, **OWN30))      # CUSA13801 x3: mid 1:120 | real 2:60
        self.assertEqual((set(c), mids), ({2}, {1}))
        c, mids = real_holds(120, FAST, dict(mult=4, nmid=4, c3=6650))      # CUSA08519 x4: mid 1:180 | real 1:60
        self.assertEqual((set(c), mids), ({1}, {1}))
        c, mids = real_holds(120, SLOW, dict(mult=4, nmid=4, c3=6650))      # own 41.3 ms, x4: mid 1:144 | real 1:2 2:44 3:2
        self.assertEqual((c.most_common(1)[0][0], mids), (2, {1}))
        c, mids = real_holds(100, FAST, dict(mult=3, nmid=3, **OWN30))      # 100 Hz x3: real 1:40 2:21
        self.assertEqual(mids, {1})
        self.assertAlmostEqual(c[1] / c[2], 2.0, delta=0.15)


if __name__ == "__main__":
    if "--update" in sys.argv:
        PINNED.write_text(table(), encoding="utf-8", newline="\n")
        print("written", PINNED)
    elif "--print" in sys.argv:
        i = sys.argv.index("--print")
        sys.stdout.write(table(pathlib.Path(sys.argv[i + 1]) if len(sys.argv) > i + 1 else rig.ROOT))
    else:
        unittest.main()
