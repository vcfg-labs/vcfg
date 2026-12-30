"""Fetch new server reports by SFTP: `ls -l` and `get` only, never a shell and never a write to the server."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from daily_triage.common import Deadline, Settings, TriageError, replace_file, run_process

MAX_SESSIONS = 4
LIST_CHUNK = 25
GET_CHUNK = 40
LIST_TIMEOUT = 150
GET_TIMEOUT = 300
LIST_ROUNDS = 3
MAX_TRIES = 5
MAX_FORCED_FOLDERS = 20
PROMPT = "sftp> "
TIME_LIMIT = "time limit"

LS_RE = re.compile(r"^(?P<type>[-d])\S{9,}\s+\S+\s+\S+\s+\S+\s+(?P<size>\d+)\s+"
                   r"(?P<mtime>[A-Z][a-z]{2}\s+\d{1,2}\s+[\d:]{4,5})\s+(?P<name>\S+)$")
CUSA_DIR_RE = re.compile(r"CUSA\d{5}", re.ASCII)
CONSOLE_DIR_RE = re.compile(r"[0-9A-Za-z_-]{4,40}", re.ASCII)
REPORT_RE = re.compile(r"(?P<stamp>\d{8}_\d{6})_(?P<kind>manual|crash)_(?P<id>[0-9A-F]{6})\.txt", re.ASCII)
BETA_RE = re.compile(r"(?P<stamp>\d{8}_\d{6})_(?P<console>[0-9A-Za-z-]{1,40})_v(?P<version>[0-9A-Za-z.-]{1,30})_"
                     r"(?P<cusa>[0-9A-Za-z+-]{1,40})_(?P<id>[0-9A-F]{6})\.zip", re.ASCII)
KIND_ORDER = {"crash": 0, "beta": 1, "manual": 2}


@dataclass
class Entry:
    name: str
    is_dir: bool
    size: int
    mtime: str


@dataclass
class ReportFile:
    path: str  # below the root: "CUSA00001/<file>" or "beta/<console>/<file>"
    id: str
    kind: str
    stamp: str
    folder_cusa: str | None
    version: str | None = None
    console: str | None = None

    @property
    def local_name(self) -> str:
        """Unique in one flat folder, short, and valid on Windows: every part passed a strict pattern."""
        if self.kind == "beta":
            return f"{self.console}_{self.stamp}_{self.id}.zip"
        return self.path.replace("/", "_")


def parse_path(path: str) -> ReportFile | None:
    """Only names that the server itself creates are accepted; anything else never reaches a command."""
    parts = path.split("/")
    if len(parts) == 2 and CUSA_DIR_RE.fullmatch(parts[0]):
        m = REPORT_RE.fullmatch(parts[1])
        return ReportFile(path, m["id"], m["kind"], m["stamp"], parts[0]) if m else None
    if len(parts) == 3 and parts[0] == "beta" and CONSOLE_DIR_RE.fullmatch(parts[1]):
        m = BETA_RE.fullmatch(parts[2])
        if m:
            cusa = re.match(r"CUSA\d{5}", m["cusa"])
            return ReportFile(path, m["id"], "beta", m["stamp"], cusa.group(0) if cusa else None,
                              m["version"], m["console"].upper())
    return None


def parse_ls(lines: list[str]) -> list[Entry]:
    out = []
    for line in lines:
        m = LS_RE.match(line.rstrip())
        if m:
            out.append(Entry(m["name"].rsplit("/", 1)[-1], m["type"] == "d", int(m["size"]),
                             " ".join(m["mtime"].split())))
    return out


def split_sections(output: str, complete: bool) -> dict[str, list[str]]:
    """Batch mode echoes every command. After a kill the last section may be cut, so it is dropped."""
    sections: list[tuple[str, list[str]]] = []
    for line in output.splitlines():
        if line.startswith(PROMPT):
            sections.append((line[len(PROMPT):].strip(), []))
        elif sections:
            sections[-1][1].append(line)
    return dict(sections if complete else sections[:-1])


class Sftp:
    def __init__(self, settings: Settings, runner=run_process):
        self.settings, self.runner = settings, runner

    def args(self) -> list[str]:
        s = self.settings
        if not (s.sftp_host and s.sftp_user and s.sftp_key):
            raise TriageError("SFTP_HOST, SFTP_USER and SFTP_KEY are not all set")
        return ["sftp", "-q", "-b", "-", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
                "-o", "ServerAliveInterval=15", "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes",
                "-i", s.sftp_key, "-P", str(s.sftp_port), f"{s.sftp_user}@{s.sftp_host}"]

    def _remote(self, path: str) -> str:
        return f"{self.settings.sftp_root}/{path}" if path else self.settings.sftp_root

    def list_folders(self, folders: list[str], timeout: float) -> tuple[dict[str, list[Entry]], str]:
        """Listings that arrived complete, and an error text when the session did not end well."""
        commands = {f'-ls -l "{self._remote(f)}"': f for f in folders}
        res = self.runner(self.args(), stdin="\n".join(commands) + "\n", timeout=timeout)
        done = split_sections(res.out, res.code == 0)
        listings = {commands[c]: parse_ls(lines) for c, lines in done.items() if c in commands}
        if res.code == 0:
            return listings, ""
        return listings, TIME_LIMIT if res.code is None else describe_failure(res.err)

    def download(self, files: list[ReportFile], target: Path, timeout: float) -> str:
        """Into `<name>.part` inside target (the working folder of sftp). The caller checks sizes and renames."""
        lines = [f'-get "{self._remote(f.path)}" "{f.local_name}.part"' for f in files]
        res = self.runner(self.args(), stdin="\n".join(lines) + "\n", timeout=timeout, cwd=target)
        return "" if res.code == 0 else (TIME_LIMIT if res.code is None else describe_failure(res.err))


def describe_failure(err: str) -> str:
    """ssh names the host, user and key in its errors, so only a fixed text leaves this module."""
    low = err.lower()
    for needle, text in (("host key verification failed", "the host key is not known yet (see README)"),
                         ("permission denied", "the server refused the key"),
                         ("could not resolve", "the host name does not resolve"),
                         ("timed out", "connection timed out"), ("connection refused", "connection refused")):
        if needle in low:
            return text
    return "sftp failed"


def _chunks(items: list, size: int) -> list[list]:
    return [items[i:i + size] for i in range(0, len(items), size)]


def _in_parallel(work, chunks: list[list], deadline: Deadline, limit: float, stopped):
    """work(chunk, seconds) in at most MAX_SESSIONS threads; a chunk that starts after the deadline gives `stopped`."""
    def one(chunk):
        try:
            seconds = deadline.left(limit)
        except TriageError:
            return stopped
        return work(chunk, seconds)

    with ThreadPoolExecutor(MAX_SESSIONS) as pool:
        return list(pool.map(one, chunks))


def list_many(sftp: Sftp, folders: list[str], deadline: Deadline, log) -> dict[str, list[Entry]]:
    """At most MAX_SESSIONS at once. Folders that a stopped session did not reach are asked again."""
    got: dict[str, list[Entry]] = {}
    for round_no in range(LIST_ROUNDS):
        rest = [f for f in folders if f not in got]
        if not rest:
            break
        # Smaller chunks on a retry: a slow folder then blocks fewer neighbours.
        chunks = _chunks(rest, max(LIST_CHUNK >> (2 * round_no), 1))
        results = _in_parallel(sftp.list_folders, chunks, deadline, LIST_TIMEOUT, ({}, TIME_LIMIT))
        for listing, _ in results:
            got.update(listing)
        errors = sorted({e for _, e in results if e})
        if errors:
            log(f"SFTP listing round {round_no + 1}: {', '.join(errors)}; {len(folders) - len(got)} folders left")
            if TIME_LIMIT not in errors and not got:
                raise TriageError(f"SFTP: {errors[0]}")
    return got


def _known(state: dict) -> dict[str, list[str]]:
    return state.setdefault("index", {})


def _remember(state: dict, folder: str, entries: list[Entry]) -> None:
    index, pending, floor = _known(state), state.setdefault("pending", {}), state["floor"]
    for e in entries:
        rep = None if e.is_dir else parse_path(f"{folder}/{e.name}")
        if rep is None or rep.path in index.get(rep.id, []):
            continue
        index.setdefault(rep.id, []).append(rep.path)
        state.setdefault("sizes", {})[rep.path] = e.size
        if rep.stamp >= floor:
            pending[rep.path] = {"size": e.size, "tries": 0}
            state["newest"] = max(state.get("newest", ""), rep.stamp)


def refresh_index(sftp: Sftp, state: dict, first_run_days: int, deadline: Deadline, log,
                  now: datetime | None = None) -> list[str]:
    """List changed folders only, note new files as pending. Returns the folders that could not be listed."""
    now = now or datetime.now(UTC)
    state.setdefault("floor", f"{now - timedelta(days=first_run_days):%Y%m%d_%H%M%S}")
    folders = state.setdefault("folders", {})
    top = list_many(sftp, ["", "beta"], deadline, log)
    if not top.get(""):
        raise TriageError("SFTP: the report folder could not be listed")
    current = {e.name: e.mtime for e in top[""] if e.is_dir and CUSA_DIR_RE.fullmatch(e.name)}
    current.update({f"beta/{e.name}": e.mtime for e in top.get("beta", [])
                    if e.is_dir and CONSOLE_DIR_RE.fullmatch(e.name)})
    # mtimes have a resolution of one minute, so a folder is listed once more on the run after a change:
    # a file that landed in the same minute, after the listing, would be missed otherwise.
    todo = [f for f, m in current.items()
            if folders.get(f, {}).get("mtime") != m or not folders[f].get("settled")]
    skipped_old = [f for f in todo if f not in folders and _older_than(current[f], state["floor"], now)]
    for f in skipped_old:
        folders[f] = {"mtime": current[f], "settled": True}
    todo = [f for f in todo if f not in set(skipped_old)]
    log(f"SFTP: {len(current)} folders, {len(todo)} to list")
    listing = list_many(sftp, todo, deadline, log)
    for f, entries in listing.items():
        if not entries:
            continue  # an error looks the same as an empty folder: ask again on the next run
        _remember(state, f, entries)
        folders[f] = {"mtime": current[f], "settled": folders.get(f, {}).get("mtime") == current[f]}
    return [f for f in todo if f not in listing] + ([] if top.get("beta") else ["beta"])


def _older_than(mtime: str, floor: str, now: datetime) -> bool:
    """True only when the folder surely did not change since the floor (two days of tolerance, any time zone)."""
    month, day, rest = mtime.split()
    try:
        year = now.year if ":" in rest else int(rest)
        when = datetime.strptime(f"{year} {month} {day}", "%Y %b %d").replace(tzinfo=UTC)
    except ValueError:
        return False
    if when > now + timedelta(days=2):
        when = when.replace(year=year - 1)
    return when < datetime.strptime(floor, "%Y%m%d_%H%M%S").replace(tzinfo=UTC) - timedelta(days=2)


def find_quoted(sftp: Sftp, state: dict, quoted: dict[str, set[str]], deadline: Deadline, log) -> dict[str, list[str]]:
    """Log id -> remote paths. An unknown id is looked up in the CUSA folders named in the same thread."""
    index = _known(state)
    folders = sorted({c for i, cusas in quoted.items() if i not in index for c in cusas
                      if c in state.get("folders", {})})
    if folders:
        for f, entries in list_many(sftp, folders[:MAX_FORCED_FOLDERS], deadline, log).items():
            _remember(state, f, entries)
    return {i: index[i] for i in quoted if i in index}


def download_reports(sftp: Sftp, state: dict, wanted: set[str], target: Path, settings: Settings,
                     deadline: Deadline, log) -> tuple[list[ReportFile], list[dict]]:
    """Quoted ids first, then crashes, beta archives and manual logs, newest first. Returns files and skipped items.

    Nothing leaves `pending` here except files that failed MAX_TRIES times: commit() does that after the analysis.
    """
    target.mkdir(parents=True, exist_ok=True)
    pending, sizes = state.setdefault("pending", {}), state.setdefault("sizes", {})
    files = [f for f in map(parse_path, {*pending, *wanted}) if f]
    files.sort(key=lambda f: (f.stamp, f.path), reverse=True)
    files.sort(key=lambda f: (f.path not in wanted, KIND_ORDER[f.kind]))
    chosen, skipped, total = [], [], 0
    for f in files:
        size = sizes.get(f.path, 0)
        reason = None
        if size > settings.max_file_mb * 1_000_000:
            reason = "larger than MAX_FILE_MB"
        elif len(chosen) >= settings.max_report_files:
            reason = "MAX_REPORT_FILES reached"
        elif total + size > settings.max_report_mb * 1_000_000:
            reason = "MAX_REPORT_MB reached"
        if reason:
            skipped.append({"file": f.path, "reason": reason})
            continue
        chosen.append(f)
        total += size
    done: list[ReportFile] = []
    chunks = _chunks(chosen, GET_CHUNK)
    errors = _in_parallel(lambda c, t: sftp.download(c, target, t), chunks, deadline, GET_TIMEOUT, TIME_LIMIT)
    broken = {f.path for chunk, error in zip(chunks, errors, strict=True) if error for f in chunk}
    if broken:
        log(f"SFTP download: {', '.join(sorted({e for e in errors if e}))}")
    for f in chosen:
        part = target / f"{f.local_name}.part"
        if part.is_file() and part.stat().st_size == sizes.get(f.path):
            try:
                replace_file(part, target / f.local_name)
            except OSError as err:
                postpone(state, f.path, f"could not be written ({type(err).__name__})", skipped)
                continue
            done.append(f)
            continue
        part.unlink(missing_ok=True)
        if f.path in broken:  # the session ended early; that says nothing about this file
            skipped.append({"file": f.path, "reason": "connection ended, tried again on the next run"})
            continue
        postpone(state, f.path, "download failed", skipped)
    return done, skipped


def postpone(state: dict, path: str, reason: str, skipped: list[dict]) -> None:
    """The file stays pending for the next run, but not for ever."""
    entry = state["pending"].get(path, {"tries": 0})
    entry["tries"] += 1
    if entry["tries"] >= MAX_TRIES:
        state["pending"].pop(path, None)
        reason += f" {MAX_TRIES} times, given up"
    skipped.append({"file": path, "reason": reason})


def commit(state: dict, paths: list[str]) -> None:
    for path in paths:
        state.get("pending", {}).pop(path, None)


def advance(state: dict, newest: str | None) -> int:
    """After a finished run, the next one reads only reports from `newest` on (the server's own clock).

    Older reports that this run left unread are dropped, so no run works through an old backlog. Returns their count.
    """
    if not newest or newest <= state.get("floor", ""):
        return 0
    state["floor"] = newest
    pending = state.get("pending", {})
    old = [p for p in pending if (f := parse_path(p)) is None or f.stamp < newest]
    for p in old:
        pending.pop(p)
    return len(old)
