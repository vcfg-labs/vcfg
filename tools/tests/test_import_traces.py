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

    def test_variant_key_is_a_different_configuration_not_a_duplicate(self):
        ex = [trace("CUSA00001_0x120000000_shave2")]
        self.assertEqual(import_traces.classify(trace("CUSA00001_0x120000000"), ex, ok), ("import", "ok"))

    def test_similar_key_is_not_duplicate(self):
        ex = [trace("CUSA00001_0x1200000000")]
        self.assertEqual(import_traces.classify(trace("CUSA00001_0x120000000"), ex, ok)[0], "import")

    def test_duplicate_wins_over_thin_and_replay_not_called(self):
        calls = []
        ex = [trace("CUSA00001_0x120000000")]
        r = import_traces.classify(trace("CUSA00001_0x120000000", n_alloc=1), ex, lambda t: calls.append(1) or True)
        self.assertEqual(r, ("drop", "duplicate"))
        self.assertEqual(calls, [])

    def test_passive_boot_dropped_without_replay(self):
        calls = []
        t = trace("CUSA00004_0x120000000")
        t["passive"] = True
        self.assertEqual(import_traces.classify(t, [], lambda x: calls.append(1) or True), ("drop", "passive"))
        self.assertEqual(calls, [])

    def test_duplicate_wins_over_passive(self):
        t = trace("CUSA00004_0x120000000")
        t["passive"] = True
        self.assertEqual(import_traces.classify(t, [t], ok), ("drop", "duplicate"))

    def test_held_out_key(self):
        t = trace("CUSA00004_0x120000000")
        held = {"CUSA00004_0x120000000": "cause"}
        self.assertEqual(import_traces.classify(t, [], ok, held_out=held), ("drop", "held_out"))
        self.assertEqual(import_traces.classify(trace("CUSA00005_0x120000000"), [], ok, held_out=held), ("import", "ok"))

    def test_held_out_list_entries_have_a_reason(self):
        for k, why in import_traces.HELD_OUT.items():
            self.assertRegex(k, r"^CUSA\d{5}_0x[0-9a-f]+")
            self.assertGreater(len(why), 20, k)

    def test_starved_alloc_traces_are_duplicates_not_held_out(self):
        # CUSA16972 is a gate trace, CUSA32709 an open-bug trace: both files count as already imported.
        existing = (json.loads(import_traces.TRACES_PATH.read_text(encoding="utf-8")) +
                    json.loads(import_traces.OPEN_BUGS_PATH.read_text(encoding="utf-8")))
        for k in ("CUSA16972_0x164a00000", "CUSA32709_0x13ca00000"):
            self.assertNotIn(k, import_traces.HELD_OUT)
            self.assertEqual(import_traces.classify(trace(k), existing, ok), ("drop", "duplicate"), k)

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

    def test_non_passive_boot_preferred_over_richer_passive_one(self):
        a = trace("CUSA00001_0x120000000", n_alloc=3)
        b = trace("CUSA00001_0x120000000", n_alloc=3, extra_events=4)
        b["passive"] = True
        self.assertEqual(import_traces.pick_richest([a, b]), [a])

    def test_passive_flag_never_written_to_the_file(self):
        t = trace("CUSA00004_0x120000000")
        t["passive"] = False
        rows = import_traces.plan([t], [], ok)
        merged = import_traces.merge([], rows)
        self.assertNotIn("passive", merged[0])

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


def boot_section(tid, passive):
    state = (f"safe mode: title {tid} is in passive state=2 -> no early memory, hooks only observe"
             if passive else f"safe mode: title {tid} in state=0 -> universal early pipeline active")
    lines = [f"==== boot stages (/data/bb_probe/boot-{tid}.txt, 100 bytes) ====",
             f"    1.000 [t:1 f:0] plugin_load enter: title={tid} (family={tid}) version=2.36 engine=classic neo=0 dm=0x128000000 shave_mode=0 reg_mode=0 pace_order=0 post_mid=0",
             f"    1.001 [t:1 f:0] {state}"]
    ph = 0x200000
    for i in range(3):
        lines.append(f"    2.00{i} [t:1 f:0] game AllocateDirectMemory(len=0x1000000 align=0x200000 type=0 range=0x0..0x128000000) = 0x00000000 phys=0x{ph:x} caller=1")
        ph += 0x1000000
    return "\n".join(lines) + "\n"


class Extraction(unittest.TestCase):
    def test_passive_is_decided_per_boot_section_not_per_log(self):
        import triage_logs
        log = boot_section("CUSA00001", True) + "\n==== flight recorder (x) ====\nx\n\n" + boot_section("CUSA00002", False)
        trs = triage_logs.extract_all_boot_traces(log, mark_passive=True)
        flags = {t["title_id"]: t["passive"] for t in trs}
        self.assertEqual(flags, {"CUSA00001": True, "CUSA00002": False})

    def test_default_extraction_format_unchanged(self):
        import triage_logs
        trs = triage_logs.extract_all_boot_traces(boot_section("CUSA00001", True))
        self.assertEqual(len(trs), 1)
        self.assertNotIn("passive", trs[0])


class RankedFallback(unittest.TestCase):
    def test_richer_boot_failing_replay_does_not_hide_one_that_passes(self):
        rich = trace("CUSA00001_0x120000000", n_alloc=3, extra_events=5)
        poor = trace("CUSA00001_0x120000000", n_alloc=3)
        passes = lambda t: len(t["events"]) < len(rich["events"])  # noqa: E731
        for order in ([rich, poor], [poor, rich]):
            rows = import_traces.plan(order, [], passes)
            self.assertEqual([(r["verdict"], r["reason"]) for r in rows], [("import", "ok")])
            self.assertEqual(rows[0]["trace"], poor)
            self.assertEqual(rows[0]["also_failed"], [len(rich["events"])])

    def test_all_boots_failing_gives_one_replay_failed_row_for_the_top_ranked(self):
        rich = trace("CUSA00001_0x120000000", n_alloc=3, extra_events=5)
        poor = trace("CUSA00001_0x120000000", n_alloc=3)
        rows = import_traces.plan([poor, rich], [], bad)
        self.assertEqual([(r["verdict"], r["reason"]) for r in rows], [("drop", "replay_failed")])
        self.assertEqual(rows[0]["trace"], rich)

    def test_replay_runs_in_rank_order_and_stops_at_first_pass(self):
        a = trace("CUSA00001_0x120000000", n_alloc=3, extra_events=5)
        b = trace("CUSA00001_0x120000000", n_alloc=3, extra_events=2)
        c = trace("CUSA00001_0x120000000", n_alloc=3)
        seen = []
        import_traces.plan([c, a, b], [], lambda t: seen.append(len(t["events"])) or len(t["events"]) == len(b["events"]))
        self.assertEqual(seen, [len(a["events"]), len(b["events"])])

    def test_report_lists_failed_higher_ranked_boots(self):
        rich = trace("CUSA00001_0x120000000", n_alloc=3, extra_events=5)
        poor = trace("CUSA00001_0x120000000", n_alloc=3)
        rows = import_traces.plan([rich, poor], [], lambda t: t is poor)
        md = import_traces.make_report(rows, 0, 1, 0, 1, False, {})
        self.assertIn("also failed replay", md)


class OpenBugsAndMultiBoot(unittest.TestCase):
    def test_duplicate_found_in_open_bugs_file(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            tp, ob = d / "real_traces.json", d / "open.json"
            tp.write_text("[]\n")
            ob.write_text(json.dumps([trace("CUSA00007_0x120000000")]) + "\n")
            res = import_traces.run_import([trace("CUSA00007_0x120000000")], tp, ob, ok, apply=True, report=None)
            self.assertEqual(res["counts"]["duplicate"], 1)
            self.assertEqual(json.loads(tp.read_text()), [])

    def test_one_title_passive_and_active_boot_in_one_log_imports_the_active_one(self):
        import triage_logs
        log = boot_section("CUSA00001", True) + "\n==== flight recorder (x) ====\nx\n\n" + boot_section("CUSA00001", False)
        cands = triage_logs.extract_all_boot_traces(log, mark_passive=True)
        self.assertEqual(sorted(bool(c["passive"]) for c in cands), [False, True])
        rows = import_traces.plan(cands, [], ok)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["trace"]["passive"])


class MainErrors(unittest.TestCase):
    def test_missing_input_path_is_an_error_not_zero_candidates(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(SystemExit) as cm:
            import_traces.main([str(Path(d) / "no-such-logs")])
        self.assertNotIn(cm.exception.code, (0, None))


class CalibrateUpdate(unittest.TestCase):
    def test_update_keeps_hand_written_cause_for_keys_that_still_mismatch(self):
        sys.path.insert(0, str(REPO_ROOT / "tools" / "tests"))
        import dm_model_calibrate as cal
        old = {"A#1": "hand written cause", "B#2": "gone now"}
        new = {"A#1": "generic tool text", "C#3": "generic tool text"}
        self.assertEqual(cal.merge_result_causes(old, new),
                         {"A#1": "hand written cause", "C#3": "generic tool text"})


def r_richer(row):
    return bool(row.get("richer_than_existing"))


class Files(unittest.TestCase):
    def test_dry_run_writes_nothing_and_apply_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            tp = d / "real_traces.json"
            ob = d / "open.json"
            tp.write_text(json.dumps([trace("CUSA00009_0x120000000", n_alloc=4)], indent=2) + "\n", newline="\n")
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
