#!/usr/bin/env python3
"""The PKG holds every file the app copies to /data/bb_probe.

launcher/src/main.c copies the names of k_bb_kit from /app0/bb_probe. There are two build scripts, launcher/build_pkg.ps1 (Windows) and
tools/docker-build/build_inner.sh (Docker, the releases). The second one did not know the folder, and the PKG of 2.38-beta3 went out without it:
"MISSING IN PACKAGE" eleven times in the app's log, no memory pool and no game vectors for a new player.
 1. every name of k_bb_kit is a file of launcher/assets/bb_probe that is not empty, and no other file lies there;
 2. both scripts make the folder, copy the files, list them in the package project and name the folder in its root directory;
 3. the part of the Docker script that stages and lists the files, run by bash on a copy of the assets, lists every name; with one file taken away
    it stops with an error.

--names <main.c>: prints the names (the Docker build uses it).
"""
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile


def names(main_c: str) -> "list[str]":
    t = pathlib.Path(main_c).read_text(encoding="utf-8", errors="replace")
    body = re.search(r"k_bb_kit\[\] = \{(.*?)\};", t, re.S)[1]
    return re.findall(r'"([^"]+)"', body)


if len(sys.argv) == 3 and sys.argv[1] == "--names":
    print("\n".join(names(sys.argv[2])))
    sys.exit(0)

ROOT = pathlib.Path(__file__).resolve().parents[2]
KIT = names(str(ROOT / "launcher/src/main.c"))
ASSETS = ROOT / "launcher/assets/bb_probe"
assert len(KIT) >= 11 and len(set(KIT)) == len(KIT), KIT
have = {p.name: p.stat().st_size for p in ASSETS.iterdir()}
assert set(have) == set(KIT), (sorted(set(KIT) - set(have)), sorted(set(have) - set(KIT)))
assert all(have.values()), [k for k, v in have.items() if not v]

PS1 = (ROOT / "launcher/build_pkg.ps1").read_text(encoding="utf-8-sig")
SH = (ROOT / "tools/docker-build/build_inner.sh").read_text(encoding="utf-8").replace("\r\n", "\n")
for name, text, parts in (
    ("build_pkg.ps1", PS1, (r'"\$stage\\bb_probe"', r'Copy-Item "\$PSScriptRoot\\assets\\bb_probe\\\*" "\$stage\\bb_probe\\"', r'"bb_probe/\$\(\$_\.Name\)"', r'<dir targ_name="bb_probe" />')),
    ("build_inner.sh", SH, (r'mkdir -p [^\n]*"\$ST/bb_probe"', r'cp "\$L"/assets/bb_probe/\* "\$ST/bb_probe/"', r'FILES\+=\("bb_probe/', r'<dir targ_name="bb_probe" />')),
):
    for part in parts:
        assert re.search(part, text), f"{name}: {part} is missing"

bash = shutil.which("bash")
if bash:
    lsort = re.search(r"^lsort\(\).*$", SH, re.M)[0]
    stage = SH[SH.index('cp "$L"/assets/bb_probe/*'):SH.index('SAMPLE=$TC/samples')]
    lists = SH[SH.index("FILES=(eboot.bin"):SH.index('FX=""; for f in')]
    with tempfile.TemporaryDirectory() as d:
        w = pathlib.Path(d)
        (w / "r/tools/tests").mkdir(parents=True)
        shutil.copy(__file__, w / "r/tools/tests/test_pkg_kit.py")
        for case, gone in (("complete", None), ("one file missing", KIT[0])):
            shutil.rmtree(w / "r/launcher", ignore_errors=True)
            shutil.rmtree(w / "st", ignore_errors=True)
            shutil.copytree(ROOT / "launcher/assets", w / "r/launcher/assets")
            (w / "r/launcher/src").mkdir()
            shutil.copy(ROOT / "launcher/src/main.c", w / "r/launcher/src/main.c")
            for sub in ("bb_probe", "assets/fonts"):
                (w / "st" / sub).mkdir(parents=True)
            shutil.copy(ROOT / "launcher/assets/icon0.png", w / "st/assets/fonts/x.ttf")
            if gone:
                (w / "r/launcher/assets/bb_probe" / gone).unlink()
            script = "set -euo pipefail\n" + f'R="{(w / "r").as_posix()}"; L=$R/launcher; ST="{(w / "st").as_posix()}"; PY="{pathlib.Path(sys.executable).as_posix()}"\n' + \
                lsort + "\n" + stage + lists + 'printf "%s\\n" "${FILES[@]}"\n'
            (w / "s.sh").write_text(script, encoding="utf-8", newline="\n")
            r = subprocess.run([bash, (w / "s.sh").as_posix()], capture_output=True, text=True, timeout=60)
            if gone:
                assert r.returncode and gone in r.stderr, (case, r.returncode, r.stdout, r.stderr)
            else:
                assert r.returncode == 0, (case, r.stderr)
                got = [x for x in r.stdout.split() if x.startswith("bb_probe/")]
                assert sorted(got) == sorted("bb_probe/" + k for k in KIT), got
    print(f"test_pkg_kit: PASS, {len(KIT)} files, the Docker script lists them all and stops when one is missing")
else:
    print(f"test_pkg_kit: PASS, {len(KIT)} files (no bash here: the script itself was not run)")
