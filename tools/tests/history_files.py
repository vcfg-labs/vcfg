"""Old versions of source files that tests compare the current code with.

fixtures/history.tar.xz holds them as <revision>/<path>. The revisions are short ids of the development history before
it moved to this repository, so `git show` cannot find them here. The files themselves are unchanged. Three trees
(3217df0, 2bf78a3, 52676e5) hold only what test_taa compiles.
"""
import functools
import io
import pathlib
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
