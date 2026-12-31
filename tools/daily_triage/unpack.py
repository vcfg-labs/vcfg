"""Unpack untrusted beta archives: plain text files only, no path tricks, hard size limits."""

from __future__ import annotations

import re
import stat
import zipfile
from pathlib import Path

ALLOWED = {".txt", ".log", ".ini", ".json", ".jsonl", ".md", ".csv"}
MAX_FILES = 400
MAX_FILE_BYTES = 20_000_000
MAX_TOTAL_BYTES = 100_000_000
MAX_RATIO = 200
MAX_RUN_BYTES = 500_000_000
MAX_NAME = 80  # Windows allows 260 characters for a whole path
CHUNK = 65536
RESERVED_RE = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", re.IGNORECASE)
PART_RE = re.compile(r"[A-Za-z0-9_.+=@()\[\] -]{1,120}", re.ASCII)


class UnsafeArchive(Exception):
    """The archive itself is bad: it is not tried again."""


class NoRoom(Exception):
    """The unpack budget of this run is used up. The archive is fine and waits for the next run."""


class NotWritten(Exception):
    """This computer could not write a file (path too long, disk full, file locked)."""


class Budget:
    """Unpacked bytes that are left for all archives of one run."""

    def __init__(self, left: int = MAX_RUN_BYTES):
        self.left = left


def safe_name(name: str) -> str:
    """The member path, or UnsafeArchive. One bad name rejects the whole archive: ours never contain one."""
    parts = name.split("/")
    for part in parts:
        if (not PART_RE.fullmatch(part) or part in (".", "..") or part != part.strip() or part.endswith(".")
                or RESERVED_RE.fullmatch(part)):
            raise UnsafeArchive("unsafe file name")
    return "__".join(parts)


def _short(name: str, number: int) -> str:
    suffix = Path(name).suffix
    return name if len(name) <= MAX_NAME else f"{name[:MAX_NAME - len(suffix) - 5]}~{number}{suffix}"


def _write(path: Path, src, take) -> None:
    try:
        dst = path.open("xb")
    except OSError as err:
        raise NotWritten(type(err).__name__) from None
    with dst:
        while block := src.read(CHUNK):
            take(len(block))
            try:
                dst.write(block)
            except OSError as err:
                raise NotWritten(type(err).__name__) from None


def unpack(archive: Path, target: Path, budget: Budget) -> list[Path]:
    """Flat extraction into a new folder. Sizes are counted on the real bytes, not on the archive's own claims."""
    try:
        target.mkdir(parents=True)
    except OSError as err:
        raise NotWritten(type(err).__name__) from None
    out: list[Path] = []
    total = size = 0

    def take(count: int) -> None:
        nonlocal total, size
        size, total, budget.left = size + count, total + count, budget.left - count
        if size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
            raise UnsafeArchive("unpacked data too large")
        if budget.left < 0:
            raise NoRoom

    try:
        with zipfile.ZipFile(archive) as zf:
            members = [m for m in zf.infolist() if not m.is_dir()]
            if len(members) > MAX_FILES:
                raise UnsafeArchive("too many files")
            seen: set[str] = set()
            for number, m in enumerate(members):
                name = safe_name(m.orig_filename)
                if name.casefold() in seen:
                    raise UnsafeArchive("duplicate file name")
                seen.add(name.casefold())
                mode = m.external_attr >> 16
                if mode and stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                    raise UnsafeArchive("not a regular file")
                if m.flag_bits & 0x1:
                    raise UnsafeArchive("encrypted")
                if m.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise UnsafeArchive("unusual compression")
                if m.file_size > MAX_FILE_BYTES or m.file_size > max(m.compress_size, 1024) * MAX_RATIO:
                    raise UnsafeArchive("file too large")
                if Path(name).suffix.lower() not in ALLOWED:
                    continue
                size = 0
                path = target / _short(name, number)
                with zf.open(m) as src:
                    out.append(path)
                    _write(path, src, take)
    except (UnsafeArchive, NoRoom, NotWritten):
        _discard(out, target)
        raise
    except Exception:  # noqa: BLE001 - zipfile and its decoders raise many types for bad data
        _discard(out, target)
        raise UnsafeArchive("damaged archive") from None
    return out


def _discard(files: list[Path], target: Path) -> None:
    for path in files:
        path.unlink(missing_ok=True)
    target.rmdir()
