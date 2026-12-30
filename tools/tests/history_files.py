"""Old versions of source files that tests compare the current code with.

fixtures/history.tar.xz holds them as <revision>/<path>, so a test needs neither the whole git history nor a tag. The files
themselves are unchanged. Where a revision comes from:
  4df7ccf7, 75f34357, 8b051ed4, f6ab6109 and v2.36 are commits and a tag of this repository;
  the others are short ids of the development history before it moved here, so `git show` cannot find them.
A revision holds only the files its test reads or compiles. To add some from a commit of this repository:
  python tools/tests/history_files.py <revision> <path>...
"""
import functools
import io
import lzma
import pathlib
import subprocess
import sys
import tarfile

ARCHIVE = pathlib.Path(__file__).resolve().parent / "fixtures" / "history.tar.xz"


@functools.lru_cache(maxsize=1)
def _files() -> dict[str, bytes]:
    with tarfile.open(fileobj=io.BytesIO(ARCHIVE.read_bytes()), mode="r:xz") as t:
        return {m.name: t.extractfile(m).read() for m in t.getmembers() if m.isfile()}


def text(rev: str, path: str) -> str:
    name = f"{rev}/{path}"
    if name not in _files():
        raise FileNotFoundError(f"{name} is not in {ARCHIVE.name}")
    return _files()[name].decode("utf-8")


def extract(rev: str, dest: pathlib.Path) -> None:
    """Write every file of the revision under dest."""
    found = {n: data for n, data in _files().items() if n.startswith(f"{rev}/")}
    if not found:
        raise FileNotFoundError(f"revision {rev} is not in {ARCHIVE.name}")
    for name, data in found.items():
        out = dest / name.split("/", 1)[1]
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)


def add(rev: str, paths: list[str]) -> None:
    files = dict(_files())
    for p in paths:
        files[f"{rev}/{p}"] = subprocess.run(["git", "-C", str(ARCHIVE.parent), "show", f"{rev}:{p}"], capture_output=True, check=True).stdout
    tar = io.BytesIO()
    with tarfile.open(fileobj=tar, mode="w") as t:
        for name in sorted(files):
            m = tarfile.TarInfo(name)
            m.size = len(files[name])
            t.addfile(m, io.BytesIO(files[name]))
    ARCHIVE.write_bytes(lzma.compress(tar.getvalue(), preset=9 | lzma.PRESET_EXTREME))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    add(sys.argv[1], sys.argv[2:])
