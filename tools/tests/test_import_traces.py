#!/usr/bin/env python3
"""Unit tests for tools/import_traces.py (field trace importer). No config.json or compiler needed:
the replay is a fake callable."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import import_traces  # noqa: E402


def alloc(i, ret="0x0"):
    return {"op": "alloc", "id": i, "flips": 0, "len": "0x200000", "orig_ret": ret}


def trace(key, n_alloc=3, reg=True, tid=None, extra_events=0):
    ev = [alloc(i + 1) for i in range(n_alloc + extra_events)]
    if reg:
        ev.append({"op": "reg_buffers", "flips": 0, "start": 0, "num": 3, "w": 1920, "h": 1080, "pitch": 1920, "fmt": "0x80000000"})
    return {"trace_key": key, "title_id": tid or key.split("_")[0], "log_version": "2.37", "dm_size": key.split("_")[1],
            "pre_occupied_low": "0x200000", "events": ev}


ok = lambda t: True  # noqa: E731
bad = lambda t: False  # noqa: E731


class Classify(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(import_traces.classify(trace("CUSA00001_0x120000000"), [], ok), ("import", "ok"))

    def test_duplicate_in_existing(self):
        ex = [trace("CUSA00001_0x120000000")]
        self.assertEqual(import_traces.classify(trace("CUSA00001_0x120000000"), ex, ok), ("drop", "duplicate"))

    def test_duplicate_of_variant_key(self):
        ex = [trace("CUSA00001_0x120000000_cfg_s0")]
        self.assertEqual(import_traces.classify(trace("CUSA00001_0x120000000"), ex, ok), ("drop", "duplicate"))

    def test_similar_key_is_not_duplicate(self):
        ex = [trace("CUSA00001_0x1200000000")]
        self.assertEqual(import_traces.classify(trace("CUSA00001_0x120000000"), ex, ok)[0], "import")

    def test_duplicate_wins_over_thin_and_replay_not_called(self):
        calls = []
        ex = [trace("CUSA00001_0x120000000")]
        r = import_traces.classify(trace("CUSA00001_0x120000000", n_alloc=1), ex, lambda t: calls.append(1) or True)
        self.assertEqual(r, ("drop", "duplicate"))
        self.assertEqual(calls, [])

    def test_thin_few_allocs(self):
        self.assertEqual(import_traces.classify(trace("CUSA00002_0x120000000", n_alloc=2), [], ok), ("drop", "thin"))

    def test_thin_counts_only_successful_allocs(self):
        t = trace("CUSA00002_0x120000000", n_alloc=2)
        t["events"].insert(0, alloc(9, ret="0x8002000c"))
        self.assertEqual(import_traces.classify(t, [], ok), ("drop", "thin"))

    def test_thin_no_reg_buffers(self):
        self.assertEqual(import_traces.classify(trace("CUSA00002_0x120000000", n_alloc=5, reg=False), [], ok), ("drop", "thin"))

    def test_thin_does_not_replay(self):
        calls = []
        import_traces.classify(trace("CUSA00002_0x120000000", n_alloc=1), [], lambda t: calls.append(1) or True)
        self.assertEqual(calls, [])

    def test_replay_failed(self):
        self.assertEqual(import_traces.classify(trace("CUSA00003_0x120000000"), [], bad), ("drop", "replay_failed"))

    def test_replay_raising_counts_as_failed(self):
        def boom(t):
            raise RuntimeError("x")
        self.assertEqual(import_traces.classify(trace("CUSA00003_0x120000000"), [], boom), ("drop", "replay_failed"))


class Plan(unittest.TestCase):
    def test_richest_candidate_per_key_wins_deterministically(self):
        a = trace("CUSA00001_0x120000000", n_alloc=3)
        b = trace("CUSA00001_0x120000000", n_alloc=3, extra_events=4)
        self.assertEqual(import_traces.pick_richest([a, b]), [b])
        self.assertEqual(import_traces.pick_richest([b, a]), [b])

    def test_newer_shorter_does_not_replace_existing(self):
        rich = trace("CUSA00001_0x120000000", n_alloc=8)
        short = trace("CUSA00001_0x120000000", n_alloc=3)
        rows = import_traces.plan([short], [rich], ok)
        self.assertEqual([(r["verdict"], r["reason"]) for r in rows], [("drop", "duplicate")])
        self.assertFalse(r_richer(rows[0]))
        rows = import_traces.plan([rich], [short], ok)
        self.assertTrue(r_richer(rows[0]))  # reported only
        merged = import_traces.merge([short], rows)
        self.assertEqual(merged, [short])

    def test_merge_appends_new_and_keeps_existing_unchanged(self):
        ex = [trace("CUSA00009_0x120000000", n_alloc=4), trace("CUSA00001_0x120000000", n_alloc=4)]
        before = json.dumps(ex)
        new = trace("CUSA00005_0x120000000")
        rows = import_traces.plan([new], ex, ok)
        merged = import_traces.merge(ex, rows)
        self.assertEqual(json.dumps(merged[:2]), before)
        self.assertEqual(merged[2:], [new])


def r_richer(row):
    return bool(row.get("richer_than_existing"))


class Files(unittest.TestCase):
    def test_dry_run_writes_nothing_and_apply_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            tp = d / "real_traces.json"
            ob = d / "open.json"
            tp.write_text(json.dumps([trace("CUSA00009_0x120000000", n_alloc=4)], indent=2) + "\n")
            ob.write_text("[]\n")
            snap = tp.read_bytes()
            cands = [trace("CUSA00005_0x120000000"), trace("CUSA00006_0x120000000", n_alloc=1)]
            res = import_traces.run_import(cands, tp, ob, ok, apply=False, report=None)
            self.assertEqual(tp.read_bytes(), snap)
            self.assertEqual(res["counts"]["ok"], 1)
            self.assertEqual(res["counts"]["thin"], 1)
            res = import_traces.run_import(cands, tp, ob, ok, apply=True, report=d / "r.md")
            keys = [t["trace_key"] for t in json.loads(tp.read_text())]
            self.assertEqual(keys, ["CUSA00009_0x120000000", "CUSA00005_0x120000000"])
            self.assertTrue(tp.read_text().startswith(snap.decode()[:-3]))
            after = tp.read_bytes()
            res2 = import_traces.run_import(cands, tp, ob, ok, apply=True, report=None)
            self.assertEqual(res2["counts"]["ok"], 0)
            self.assertEqual(tp.read_bytes(), after)

    def test_dry_run_with_report_writes_only_the_report(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            tp = d / "t.json"
            ob = d / "o.json"
            tp.write_text("[]\n")
            ob.write_text("[]\n")
            import_traces.run_import([trace("CUSA00005_0x120000000")], tp, ob, ok, apply=False, report=d / "r.md")
            self.assertEqual(tp.read_text(), "[]\n")
            self.assertTrue((d / "r.md").exists())

    def test_report_lists_thin_ids_and_uses_ids_only(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            tp = d / "t.json"
            ob = d / "o.json"
            tp.write_text("[]\n")
            ob.write_text("[]\n")
            import_traces.run_import([trace("CUSA00006_0x120000000", n_alloc=1, reg=False)], tp, ob, ok, apply=False, report=d / "r.md")
            md = (d / "r.md").read_text()
            self.assertIn("CUSA00006_0x120000000", md)
            self.assertIn("thin", md)
            self.assertIn("needs a better log", md)


if __name__ == "__main__":
    unittest.main()
