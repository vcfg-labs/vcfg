"""Settings, paths, lock, log and process helpers shared by the daily triage steps."""

from __future__ import annotations

import http.client
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from discord_intake import intake

REPO_ROOT = Path(__file__).resolve().parents[2]
APP = "vcfg-daily-triage"
CONFIG_NAME = "config.env"
STOP_NAME = "STOP"
BLOCKLIST_NAME = "blocklist.txt"
RUN_ID_RE = re.compile(r"\d{8}T\d{6}Z")
IS_WINDOWS = os.name == "nt"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # the timer has no console, so every child would open one
REPLACE_SECONDS = 5.0
CDN_HOSTS = {"cdn.discordapp.com", "media.discordapp.net"}


class TriageError(intake.IntakeError):
    """An error whose text is safe to show: it never holds a secret."""


class Busy(TriageError):
    """Another run holds the lock."""


def _app_dir(name: str, windows_base: str, posix_default: str) -> Path:
    if os.environ.get(name):
        return Path(os.environ[name]).expanduser()
    if IS_WINDOWS:
        return Path(os.environ.get(windows_base) or Path.home()) / APP
    return Path(posix_default).expanduser() / APP


def config_dir() -> Path:
    return _app_dir("VCFG_DAILY_CONFIG_DIR", "APPDATA", "~/.config")


def data_dir() -> Path:
    return _app_dir("VCFG_DAILY_DATA_DIR", "LOCALAPPDATA", "~/.local/share")


@dataclass
class Settings:
    intake: intake.Config | None
    exclude_ids: frozenset[str] = frozenset()
    public_repo: str = "vcfg-labs/vcfg"
    sftp_host: str = field(default="", repr=False)
    sftp_user: str = field(default="", repr=False)
    sftp_key: str = field(default="", repr=False)
    sftp_port: int = 22
    sftp_root: str = "reports"
    posting: bool = False
    maintainer_ids: frozenset[str] = frozenset()
    maintainer_logins: frozenset[str] = frozenset()
    allowed_links: tuple[str, ...] = ()
    claude_model: str = "opus"
    claude_max_usd: float = 8.0
    claude_timeout_min: int = 60
    first_run_days: int = 3
    max_threads: int = 60
    max_issues: int = 40
    max_channel_messages: int = 400
    max_channels: int = 30
    max_report_files: int = 600
    max_report_mb: int = 200
    max_file_mb: int = 20
    max_replies: int = 25
    max_marks: int = 50
    max_closes: int = 10
    keep_days: int = 30
    cfg_dir: Path = field(default_factory=config_dir)
    data: Path = field(default_factory=data_dir)

    @property
    def blocklist_file(self) -> Path:
        return self.cfg_dir / BLOCKLIST_NAME

    @property
    def state_file(self) -> Path:
        return self.data / "state.json"

    @property
    def users_file(self) -> Path:
        return self.data / "users.json"

    @property
    def runs(self) -> Path:
        return self.data / "runs"

    @property
    def plan_file(self) -> Path:
        return self.data / "plan.json"

    def secrets(self) -> list[str]:
        """Exact values that must never appear in a log line or in a post."""
        return [v for v in ((self.intake.token if self.intake else ""), self.sftp_host, self.sftp_key) if v]


INT_KEYS = {
    "SFTP_PORT": "sftp_port", "CLAUDE_TIMEOUT_MIN": "claude_timeout_min", "FIRST_RUN_DAYS": "first_run_days",
    "MAX_THREADS": "max_threads", "MAX_ISSUES": "max_issues", "MAX_CHANNEL_MESSAGES": "max_channel_messages",
    "MAX_CHANNELS": "max_channels",
    "MAX_REPORT_FILES": "max_report_files", "MAX_REPORT_MB": "max_report_mb", "MAX_FILE_MB": "max_file_mb",
    "MAX_REPLIES": "max_replies", "MAX_MARKS": "max_marks", "MAX_CLOSES": "max_closes", "KEEP_DAYS": "keep_days",
}
REPO_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def _list(raw: str) -> list[str]:
    return [p for p in re.split(r"[,\s]+", raw) if p]


def stop_files(cfg_dir: Path) -> list[Path]:
    """STOP in any case and with any ending: Windows hides the .txt that Notepad adds."""
    if not cfg_dir.is_dir():
        return []
    return [p for p in cfg_dir.iterdir() if p.name.casefold().split(".")[0] == STOP_NAME.casefold()]


def _refuse_hidden_ending(cfg_dir: Path) -> None:
    for name in (CONFIG_NAME, BLOCKLIST_NAME):
        wrong = cfg_dir / f"{name}.txt"
        if wrong.exists() and not (cfg_dir / name).exists():
            raise intake.ConfigError(f"{wrong} has one .txt too many: rename it to {name}")


def load_settings(environ: dict[str, str] | None = None) -> Settings:
    """Config file first, process environment on top (the same order as the intake)."""
    cfg_dir, data = config_dir(), data_dir()
    if data.resolve().is_relative_to(REPO_ROOT) or cfg_dir.resolve().is_relative_to(REPO_ROOT):
        raise intake.ConfigError("the config and data folders must be outside the repository")
    environ = dict(os.environ) if environ is None else environ
    _refuse_hidden_ending(cfg_dir)
    try:
        raw = {**intake.parse_config_file(cfg_dir / CONFIG_NAME), **environ}
    except UnicodeDecodeError:
        raise intake.ConfigError(f"{cfg_dir / CONFIG_NAME} is not UTF-8: save it again with the encoding UTF-8") from None

    def get(key: str) -> str:
        return raw.get(key, "").strip()

    # The intake validates the token and ids. GH_REPO is its private target and is not used here.
    icfg = None
    if get("DISCORD_BOT_TOKEN"):
        discord = {k: v for k, v in raw.items() if k.startswith("DISCORD_")}
        icfg = intake.load_config(environ=discord, path=cfg_dir / "does-not-exist")
    out = Settings(intake=icfg, cfg_dir=cfg_dir, data=data)
    out.exclude_ids = frozenset(_list(get("DISCORD_EXCLUDE_CHANNEL_IDS")))
    if not all(i.isdigit() for i in out.exclude_ids):
        raise intake.ConfigError("DISCORD_EXCLUDE_CHANNEL_IDS must be numeric ids")
    out.public_repo = get("PUBLIC_REPO") or out.public_repo
    if not REPO_RE.fullmatch(out.public_repo) or out.public_repo.casefold().endswith("/vcfg-dev"):
        raise intake.ConfigError("PUBLIC_REPO must be owner/name of the public repository")
    out.sftp_host, out.sftp_user, out.sftp_key = get("SFTP_HOST"), get("SFTP_USER"), get("SFTP_KEY")
    for key, value in (("SFTP_HOST", out.sftp_host), ("SFTP_USER", out.sftp_user)):
        if value and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", value):
            raise intake.ConfigError(f"{key} has characters that are not allowed")
    if out.sftp_key:
        out.sftp_key = str(Path(out.sftp_key).expanduser())
    out.sftp_root = get("SFTP_ROOT").rstrip("/") or out.sftp_root
    if not re.fullmatch(r"/?[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*", out.sftp_root):
        raise intake.ConfigError("SFTP_ROOT is not a plain path")
    posting = get("POSTING").lower() or "off"
    if posting not in ("on", "off"):
        raise intake.ConfigError("POSTING must be on or off")
    out.posting = posting == "on"
    out.maintainer_ids = frozenset(_list(get("MAINTAINER_DISCORD_IDS")))
    out.maintainer_logins = frozenset(x.casefold() for x in _list(get("MAINTAINER_GITHUB_LOGINS")))
    out.allowed_links = tuple(_list(get("ALLOWED_LINKS")))
    out.claude_model = get("CLAUDE_MODEL") or out.claude_model
    if not re.fullmatch(r"[A-Za-z0-9_.:-]+", out.claude_model):
        raise intake.ConfigError("CLAUDE_MODEL is not a model name")
    for key, attr in INT_KEYS.items():
        if get(key):
            if not get(key).isdigit():
                raise intake.ConfigError(f"{key} must be a whole number")
            setattr(out, attr, int(get(key)))
    if get("CLAUDE_MAX_USD"):
        try:
            out.claude_max_usd = float(get("CLAUDE_MAX_USD"))
        except ValueError:
            raise intake.ConfigError("CLAUDE_MAX_USD must be a number") from None
    return out


def posting_blocker(settings: Settings, state: dict) -> str | None:
    """Why this run may not post, or None. Asked again before every single post."""
    if stop_files(settings.cfg_dir):
        return "the STOP file is present"
    try:
        current = load_settings()
    except intake.IntakeError as err:
        return f"the config cannot be read ({err})"
    if not current.posting:
        return "POSTING is off in the config"
    if not current.maintainer_ids or not current.maintainer_logins:
        return "MAINTAINER_DISCORD_IDS or MAINTAINER_GITHUB_LOGINS is empty"
    if not state.get("dry_run_done"):
        return "the first run on a computer is always a dry run"
    if not settings.blocklist_file.is_file():
        return f"{BLOCKLIST_NAME} is missing (create it, it may be empty)"
    return None


def redact(text: str, settings: Settings | None) -> str:
    for value in settings.secrets() if settings else ():
        text = text.replace(value, "[hidden]")
    return text


class Log:
    """Prints and appends to the log file; every line is redacted."""

    MAX_BYTES = 2_000_000

    def __init__(self, settings: Settings | None = None):
        self.settings = settings
        self.path = settings.data / "daily.log" if settings else None

    def __call__(self, message: str) -> None:
        line = f"{datetime.now(UTC):%Y-%m-%d %H:%M:%SZ} {redact(message, self.settings)}"
        if sys.stdout is not None:  # pythonw has no console
            enc = getattr(sys.stdout, "encoding", None) or "utf-8"
            print(line.encode(enc, "replace").decode(enc), flush=True)
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and self.path.stat().st_size > self.MAX_BYTES:
            try:
                os.replace(self.path, self.path.with_suffix(".old.log"))
            except PermissionError:  # open in a viewer on Windows: the file grows until the next line
                pass
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")


class RunLock:
    """One run at a time. The system drops the lock when the process ends, also after a crash."""

    def __init__(self, path: Path):
        self.path, self._fh = path, None

    def __enter__(self) -> RunLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("a+b")
        try:
            if IS_WINDOWS:
                import msvcrt
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._fh.close()
            raise Busy("another daily triage run is still working") from None
        return self

    def __exit__(self, *exc) -> None:
        if IS_WINDOWS:
            import msvcrt
            self._fh.seek(0)
            msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
        self._fh.close()


def _kill_tree(proc: subprocess.Popen) -> None:
    if IS_WINDOWS:  # a .cmd shim leaves its child alive when only the shim is killed
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False,
                       creationflags=NO_WINDOW)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.kill()


@dataclass
class Result:
    code: int | None  # None: stopped by the time limit
    out: str
    err: str


def run_process(args: list[str], *, stdin: str = "", timeout: float, cwd: Path | None = None,
                env: dict[str, str] | None = None) -> Result:
    """UTF-8 on every system, never a shell; a timeout kills the process tree and keeps the partial output."""
    try:
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                cwd=cwd, env=env, start_new_session=not IS_WINDOWS, creationflags=NO_WINDOW)
    except OSError as err:
        raise TriageError(f"{Path(args[0]).name} could not start: {type(err).__name__}") from None
    code: int | None
    try:
        out, err_out = proc.communicate(stdin.encode("utf-8"), timeout=timeout)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        out, err_out = proc.communicate()
        code = None
    except BaseException:
        _kill_tree(proc)
        raise
    return Result(code, out.decode("utf-8", "replace"), err_out.decode("utf-8", "replace"))


class PublicGh(intake.Gh):
    """The intake's gh wrapper for the public repo: UTF-8 output, body through stdin (works on Windows)."""

    def _run(self, args: list[str], stdin: str = "") -> str:
        res = run_process(["gh", *args], stdin=stdin, timeout=120)
        if res.code != 0:
            lines = res.err.strip().splitlines()
            raise intake.GhError(f"gh {' '.join(args[:2])} failed: {lines[0] if lines else res.code}")
        return res.out

    def _with_body(self, args: list[str], body: str) -> str:
        return self._run([*args, "--body-file", "-"], stdin=body[:intake.BODY_LIMIT])

    def login(self) -> str:
        return str(self._json(["api", "user"])["login"])

    def list_issues(self, *extra: str, limit: int = 500) -> list[dict]:
        return self._json(["issue", "list", "-R", self.repo, *extra, "--limit", str(limit), "--json",
                           "number,title,author,labels,state,createdAt,updatedAt"])

    def view_issue(self, number: int) -> dict:
        return self._json(["issue", "view", str(number), "-R", self.repo, "--json",
                           "number,title,body,author,labels,state,createdAt,updatedAt,comments"])

    def releases(self) -> list[dict]:
        out = self._json(["api", f"repos/{self.repo}/releases?per_page=30"])
        return [{"tag": r["tag_name"], "prerelease": bool(r["prerelease"]), "body": r.get("body") or "",
                 "published": r.get("published_at")} for r in out if not r.get("draft")]

    def add_comment(self, number: int, body: str) -> None:
        self._with_body(["issue", "comment", str(number), "-R", self.repo], body)

    def add_label(self, number: int, label: str) -> None:
        self._run(["issue", "edit", str(number), "-R", self.repo, "--add-label", label])

    def remove_label(self, number: int, label: str) -> None:
        self._run(["issue", "edit", str(number), "-R", self.repo, "--remove-label", label])

    def close_issue(self, number: int) -> None:
        self._run(["issue", "close", str(number), "-R", self.repo, "--reason", "not planned"])


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs) -> None:
        return None  # urllib then raises the 3xx as an HTTPError


class PublicDiscord(intake.DiscordClient):
    """The intake's client plus downloads of attachments."""

    def download(self, url: str, limit: int, seconds: float) -> bytes:
        """At most `limit` bytes from Discord's own file hosts, without the bot token and without redirects."""
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.netloc not in CDN_HOSTS:
            raise TriageError("not a file address of Discord")
        end, data = time.monotonic() + seconds, bytearray()
        request = urllib.request.Request(url, headers={"User-Agent": intake.USER_AGENT})
        try:
            with urllib.request.build_opener(_NoRedirect).open(request, timeout=min(seconds, 25)) as resp:
                while block := resp.read1(65536):
                    data += block
                    if len(data) > limit:
                        raise TriageError("too large")
                    if time.monotonic() > end:
                        raise TriageError("the download took too long")
        except (OSError, ValueError, http.client.HTTPException):
            raise TriageError("download failed") from None
        return bytes(data)


def replace_file(source: Path, target: Path) -> None:
    """os.replace that waits for a virus scanner or an editor: on Windows an open file cannot be replaced."""
    end = time.monotonic() + REPLACE_SECONDS
    while True:
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(0.2)


def write_json(path: Path, data) -> None:
    intake.save_state(path, data, replace=replace_file)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    replace_file(tmp, path)


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise TriageError(f"{path.name} is not readable JSON") from None


def new_run_id(now: datetime | None = None) -> str:
    return f"{now or datetime.now(UTC):%Y%m%dT%H%M%SZ}"


class Deadline:
    def __init__(self, minutes: float):
        self.end = time.monotonic() + minutes * 60

    def left(self, limit: float) -> float:
        """Seconds a step may take: its own limit or what is left of the run."""
        rest = self.end - time.monotonic()
        if rest <= 5:
            raise TriageError("the time limit of the run is reached")
        return min(limit, rest)
