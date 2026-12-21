#!/usr/bin/env python3
"""Proof that the E1 test of test_lowmem_valve.py (test_own_alloc_multithread_and_shave_tail, Case B) catches the real
round-1 defect: the current test runs against the sources of 80ea9f2, where free_dm_block of main.c raised only the
global own-alloc counter while the release hook of debug_hooks.h asked per thread, so the release of our own block cut
the game's shaved tail. No product source of either tree is changed; everything happens in a temporary directory.

What the current test needs to reach that assert on the old tree (harness drift, not the defect):
 1. classic/source/own_alloc.h: the test reads it and puts it into its harness. 80ea9f2 has no such file (the same three
    functions were in debug_hooks.h, before the part the test extracts); the current file is copied.
 2. main() of the harness calls the E1 test only: in the committed order the old tree stops earlier, in 9b of
    test_runtime_streaming_and_batchmap_guards, whose simulator tells our requests from the game's per thread too.
 3. -Wno-unused-variable (the harness defines cv_ctl and g_hw_flip_rate_applied for newer sources) and
    -Wno-unused-function (2.), because it compiles with -Werror: passed through clang's CCC_OVERRIDE_OPTIONS.
The current sources run the same E1-only file with the same flags, and the committed test as it is.

Exit 0 only when the old tree fails at the E1 assert and both runs with the current sources pass.
"""
import io
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
OLD = "80ea9f2"
TEST = "tools/tests/test_lowmem_valve.py"
E1_TEST = "test_own_alloc_multithread_and_shave_tail"
E1_START = "/* 3) E1 live shave-tail regression (Case B"   # in the generated C, up to the end of the function
FLAGS = "#+-Wno-unused-variable +-Wno-unused-function"
E1_ASSERT = "g_shaves[0].orig_len == 0xFF8000u"            # the game's tail is still whole


def e1_only(text: str) -> str:
    """the test file with only the E1 call left in the main() of its C harness"""
    i = text.rindex("int main(void)\n{\n")
    body, n = re.subn(r"^    (?!" + E1_TEST + r"\b)test_\w+\(\);\n", "", text[i:], flags=re.M)
    assert n and body.count(E1_TEST + "();") == 1, "test_lowmem_valve.py: main() of the harness changed"
    return text[:i] + body


def run(tree: pathlib.Path, test: str, **env: str) -> tuple:
    """(exit code, last ASSERT FAILED line or '', 1 when that assert is the E1 one)"""
    (tree / "tools" / "tests").mkdir(parents=True, exist_ok=True)
    (tree / TEST).write_text(test, encoding="utf-8", newline="\n")
    shutil.copy(ROOT / "config.json", tree / "config.json")
    r = subprocess.run([sys.executable, TEST], cwd=tree, env={**os.environ, "PYTHONUTF8": "1", **env},
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    fails = re.findall(r"^ASSERT FAILED at line (\d+): .*$", r.stdout, re.M)
    line = [x for x in r.stdout.splitlines() if x.startswith("ASSERT FAILED")][-1:] or [""]
    at_e1 = 0
    if fails:
        c = (tree / "build" / "tests" / "test_lowmem_valve.c").read_text(encoding="utf-8")
        s = c.index(E1_START)
        lo, hi = c.count("\n", 0, s) + 1, c.count("\n", 0, c.index("\n}\n", s)) + 1
        at_e1 = int(lo <= int(fails[-1]) <= hi and E1_ASSERT in line[0])
    elif r.returncode:
        print((r.stdout + r.stderr)[-3000:])
    return r.returncode, line[0], at_e1


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="prove_e1_") as tmp:
        old, new = pathlib.Path(tmp) / "old", pathlib.Path(tmp) / "new"
        tar = subprocess.run(["git", "-C", str(ROOT), "archive", OLD, "classic", "tools/tests"], capture_output=True,
                             check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(tar)) as t:
            t.extractall(old, filter="data")
        shutil.copytree(ROOT / "classic" / "source", new / "classic" / "source")
        shutil.copy(ROOT / "classic" / "source" / "own_alloc.h", old / "classic" / "source")
        test = (ROOT / TEST).read_text(encoding="utf-8")
        rc_old, line_old, at_e1 = run(old, e1_only(test), CCC_OVERRIDE_OPTIONS=FLAGS)
        print(f"{OLD}, E1 test only: exit {rc_old}, {line_old or 'no ASSERT FAILED line'}")
        rc_e1, line_e1, _ = run(new, e1_only(test), CCC_OVERRIDE_OPTIONS=FLAGS)
        print(f"HEAD, E1 test only: exit {rc_e1}, {line_e1 or 'no ASSERT FAILED line'}")
        rc_all, line_all, _ = run(new, test)
        print(f"HEAD, committed test: exit {rc_all}, {line_all or 'no ASSERT FAILED line'}")
        rc_new = rc_e1 or rc_all
    if rc_old and at_e1 and not rc_new:
        print(f"PROVEN: fails on {OLD}, passes on HEAD")
        return 0
    print(f"NOT PROVEN: {OLD} must fail at the E1 assert ({'yes' if rc_old and at_e1 else 'no'}), "
          f"HEAD must pass ({'yes' if not rc_new else 'no'})")
    return 1


if __name__ == "__main__":
    sys.exit(main())
