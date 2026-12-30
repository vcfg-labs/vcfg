"""Daily or every-N-hours timer: systemd user units on Linux, Task Scheduler (install_windows.ps1) on Windows."""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

from daily_triage.common import APP, IS_WINDOWS, REPO_ROOT, Settings, TriageError, run_process, write_json

SCRIPT = REPO_ROOT / "tools" / "daily_triage" / "daily.py"
WINDOWS_SCRIPT = SCRIPT.with_name("install_windows.ps1")
TIME_RE = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
PASSED_ON = ("VCFG_DAILY_CONFIG_DIR", "VCFG_DAILY_DATA_DIR", "CLAUDE_CONFIG_DIR")
ENV_NAME = "timer-env.json"
PROGRAMS = ("git", "gh", "claude", "sftp")


def limit_minutes(settings: Settings) -> int:
    """Collecting and posting get an hour on top of the analysis."""
    return settings.claude_timeout_min + 60


def _quote(value: str) -> str:
    """systemd: quotes and backslashes are escaped, and % starts a specifier."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def timer_env(environ: dict[str, str]) -> dict[str, str]:
    """What the timer needs from the terminal of the installation: its own PATH is often shorter. No secrets."""
    return {k: environ[k] for k in ("PATH", *PASSED_ON) if environ.get(k)}


def _check_when(at: str, every: int | None) -> None:
    if every is not None and not 1 <= every <= 23:
        raise TriageError("--every-hours must be from 1 to 23")
    if not TIME_RE.fullmatch(at):
        raise TriageError("the time must look like 09:30")


def systemd_units(at: str, minutes: int, environ: dict[str, str], every: int | None = None) -> dict[str, str]:
    _check_when(at, every)
    calendar = f"00/{every}:30:00" if every else f"{at}:00"
    often = f"every {every} hours" if every else "once a day"
    lines = "\n".join(f"Environment={_quote(f'{k}={v}')}" for k, v in timer_env(environ).items())
    exec_args = " ".join(_quote(a.replace("$", "$$")) for a in (sys.executable, str(SCRIPT), "run", "--scheduled"))
    return {
        f"{APP}.service": f"""[Unit]
Description=VCFG daily triage
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
{lines}
ExecStart={exec_args}
TimeoutStartSec={minutes + 10}min
Nice=10
""",
        f"{APP}.timer": f"""[Unit]
Description=VCFG daily triage, {often}

[Timer]
OnCalendar=*-*-* {calendar}
Persistent=true
RandomizedDelaySec=5min

[Install]
WantedBy=timers.target
""",
    }


def unit_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or "~/.config").expanduser() / "systemd" / "user"


def windowless(python: str) -> str:
    """pythonw.exe next to python.exe: the same program without a console window."""
    other = Path(python).with_name("pythonw.exe")
    return str(other) if other.is_file() else python


def windows_args(at: str, minutes: int, remove: bool, env_file: Path | None = None,
                 every: int | None = None) -> list[str]:
    _check_when(at, every)
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(WINDOWS_SCRIPT)]
    if remove:
        return args + ["-Remove"]
    when = ["-EveryHours", str(every)] if every else ["-At", at]
    return args + when + ["-Minutes", str(minutes + 10), "-Python", windowless(sys.executable), "-EnvFile", str(env_file)]


def _run(args: list[str], check: bool = True) -> None:
    res = run_process(args, timeout=60)
    if check and res.code != 0:
        raise TriageError(f"{args[0]} failed: {' '.join(res.err.split())[:300]}")


def install(settings: Settings, at: str, show_only: bool, log, every: int | None = None) -> None:
    minutes = limit_minutes(settings)
    missing = [p for p in PROGRAMS if not shutil.which(p)]
    if missing and not show_only:
        raise TriageError(f"not in PATH: {', '.join(missing)}. Install them, open a new terminal and try again")
    if IS_WINDOWS:
        env_file = settings.data / ENV_NAME
        args = windows_args(at, minutes, remove=False, env_file=env_file, every=every)
        if show_only:
            print(" ".join(args))
            return
        write_json(env_file, timer_env(dict(os.environ)))
        _run(args)
    else:
        units = systemd_units(at, minutes, dict(os.environ), every)
        if show_only:
            print("\n".join(f"# {unit_dir() / name}\n{text}" for name, text in units.items()))
            return
        unit_dir().mkdir(parents=True, exist_ok=True)
        for name, text in units.items():
            (unit_dir() / name).write_text(text, encoding="utf-8")
        _run(["systemctl", "--user", "daemon-reload"])
        _run(["systemctl", "--user", "enable", "--now", f"{APP}.timer"])
    log(f"timer installed: {f'every {every} hours' if every else f'every day at {at}'}")


def uninstall(log) -> None:
    if IS_WINDOWS:
        _run(windows_args("00:00", 0, remove=True))
    else:
        _run(["systemctl", "--user", "disable", "--now", f"{APP}.timer"], check=False)
        for name in (f"{APP}.service", f"{APP}.timer"):
            (unit_dir() / name).unlink(missing_ok=True)
        _run(["systemctl", "--user", "daemon-reload"])
    log("timer removed")
