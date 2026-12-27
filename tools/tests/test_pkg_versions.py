#!/usr/bin/env python3
"""launcher/pkg_versions.txt: the number in param.sfo rises with every public PKG, and the Docker build takes it from there."""
import pathlib
import re
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
LIST = ROOT / "launcher" / "pkg_versions.txt"
ROWS = [line.split() for line in LIST.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]


def build_number(version: str) -> subprocess.CompletedProcess:
    """The SFOVER lines of build_inner.sh, as they are."""
    sh = (ROOT / "tools" / "docker-build" / "build_inner.sh").read_text(encoding="utf-8").splitlines()
    i = next(k for k, line in enumerate(sh) if line.startswith("SFOVER="))
    script = "\n".join(["set -euo pipefail", "PKGVER=$1", *sh[i:i + 2], 'echo "$SFOVER"'])
    return subprocess.run(["bash", "-c", script, "-", version], cwd=ROOT, capture_output=True, text=True)


class PkgVersions(unittest.TestCase):
    def test_numbers_rise(self) -> None:
        self.assertTrue(all(len(r) == 2 and re.fullmatch(r"\d\.\d\d", r[1]) for r in ROWS), ROWS)
        self.assertEqual(len({r[0] for r in ROWS}), len(ROWS))
        nums = [r[1] for r in ROWS[1:]]   # 2.38-beta1 and 2.38-beta2 went out with the same number
        self.assertEqual(nums, sorted(set(nums)))

    def test_version_file_is_listed(self) -> None:
        self.assertIn((ROOT / "VERSION").read_text(encoding="utf-8").strip(), [r[0] for r in ROWS])

    def test_docker_build(self) -> None:
        for version, number in ROWS:
            self.assertEqual(build_number(version).stdout.strip(), number)
        self.assertEqual(build_number(ROWS[-1][0] + "-mytest").stdout.strip(), ROWS[-1][1])
        for version in ("9.99", "9.99.1", "9.99-beta1", "9.99-rc1"):
            r = build_number(version)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("pkg_versions.txt", r.stderr)

    def test_powershell_build_reads_the_list(self) -> None:
        ps = (ROOT / "launcher" / "build_pkg.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("pkg_versions.txt", ps)
        self.assertNotIn("'2.37'", ps)


if __name__ == "__main__":
    unittest.main()
