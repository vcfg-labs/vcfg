#!/usr/bin/env python3
"""Self-test of the assumed-figure flag in pytests.py (no Docker)."""
import json
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pytests  # noqa: E402


def test_assumed_traces():
    with tempfile.TemporaryDirectory() as d:
        root = pathlib.Path(d)
        (root / "tools" / "tests").mkdir(parents=True)
        (root / "tools" / "tests" / "real_traces.json").write_text(json.dumps(
            [{"trace_key": "A_json", "assumed": True, "note": "n"}, {"trace_key": "B_plain", "note": "x"}]))
        lst = root / "assumed.txt"
        lst.write_text("# c\nC_listed  # why\n")
        got = pytests.assumed_traces(root, str(lst))
        assert set(got) == {"A_json", "C_listed"} and got["C_listed"] == "why", got
        assert pytests.assumed_traces(root, None).keys() == {"A_json"}
    shipped = pytests.assumed_traces(HERE.parents[1], str(HERE / "l0" / "assumed_traces.txt"))
    assert "CUSA11456_0x13cc00000_cfg_s2_r1" in shipped


if __name__ == "__main__":
    test_assumed_traces()
    print("test_pytests: ok")
