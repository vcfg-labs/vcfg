#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Daily triage: collect, analyse, plan and post. Posts nothing until POSTING=on and a first dry run is done."""

from __future__ import annotations

import argparse
import copy
import os
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from daily_triage import analyse, collect, plan, post, reports, safety, schedule, users  # noqa: E402
from daily_triage.common import (  # noqa: E402
    BLOCKLIST_NAME, CONFIG_NAME, REPO_ROOT, RUN_ID_RE, STOP_NAME, Busy, Deadline, Log, PublicDiscord, PublicGh, RunLock,
    Settings, TriageError, config_dir, data_dir, load_settings, new_run_id, posting_blocker, read_json, redact,
    run_process, stop_files, write_json, write_text,
)
from discord_intake import intake  # noqa: E402

COLLECT_MINUTES = 40
MAX_RUN_AGE = timedelta(hours=24)
MAX_RETRIES = 3
PARTLY_FAILED = 3
TRY_AGAIN = {"retry", "error"}
HANDLED = {"sent", "done before", "skipped", "blocked"}
TROUBLE = {"stopped", "error", "failed"}


def clients(settings: Settings) -> tuple:
    """(discord, gh, sftp); None for a source without settings."""
    client = PublicDiscord(settings.intake.token) if settings.intake else None
    gh = PublicGh(settings.public_repo) if shutil.which("gh") else None
    sftp = reports.Sftp(settings) if settings.sftp_host else None
    return client, gh, sftp


def sftp_file(settings: Settings) -> Path:
    return settings.data / "sftp.json"


def do_collect(settings: Settings, state: dict, log, sources: tuple, deadline: Deadline) -> Path:
    client, gh, sftp = sources
    run = settings.runs / new_run_id()
    # Only the start points are saved now. The read positions move in finish(), after everything was handled.
    collect.init_chat(state, settings, datetime.now(UTC))
    write_json(settings.state_file, state)
    out = collect.run_collect(settings, copy.deepcopy(state), read_json(sftp_file(settings), {}), run, client=client,
                              gh=gh, sftp=sftp, deadline=deadline, log=log,
                              save_sftp=lambda s: write_json(sftp_file(settings), s))
    chat_failed = {e.split(":")[0] for e in out["errors"]} >= {"Discord", "GitHub"}
    if not out["new_chat"] and chat_failed:
        raise TriageError("nothing was collected: " + "; ".join(out["errors"]))
    log(f"collected {len(out['targets'])} threads and issues, {out['reports']} reports: {run}")
    return run


def skip_analysis(run: Path) -> None:
    """Empty answers instead of an analysis, so that the post step still moves the positions and closes issues."""
    write_json(run / "output" / "replies.json", {"replies": []})
    write_json(run / "output" / "marks.json", {"marks": []})
    write_text(run / "output" / "report.md", "Nothing new in chat or issues, so there was no analysis.\n")


def update_plan(settings: Settings, run: Path, log) -> None:
    proposed = read_json(run / "output" / "plan.json")
    merged = plan.merge(proposed, read_json(settings.plan_file, {"items": []}), read_json(run / "collection.json"),
                        datetime.now(UTC).date())
    write_json(settings.plan_file, merged)
    for folder in (run, settings.data):
        plan.write_plan(folder / "plan.md", merged)
    log(f"plan: {len(merged['items'])} items, {settings.data / 'plan.md'}")


def finish(settings: Settings, state: dict, run: Path, results: list[dict], dry_run: bool, log) -> None:
    """Move the read positions and keep the setup answers. A dry run does neither: chat waits for the first real run."""
    collection = read_json(run / "collection.json")
    if dry_run:
        state["dry_run_done"] = True
        write_json(settings.state_file, state)
        return
    stopped = any(r["action"] == "stop" for r in results)
    chat, cursors, tries = state["chat"], collection["cursors"], state.setdefault("retries", {})
    targets = {**collection["targets"], **collection["channels"]}
    replies = [r for r in results if r["action"] == "reply" and r["target"] in targets]
    again = set()
    for r in replies:
        if r["status"] in TRY_AGAIN:
            tries[r["target"]] = tries.get(r["target"], 0) + 1
            if tries[r["target"]] < MAX_RETRIES:
                again.add(r["target"])
            else:
                log(f"reply {r['target']}: given up after {MAX_RETRIES} runs")
    handled = set(targets) - again
    if stopped:
        log("posting stopped early: what was not handled is collected again on the next run")
        handled &= {r["target"] for r in replies if r["status"] in HANDLED or r["status"] in TRY_AGAIN}
    for target in handled:
        tries.pop(target, None)
        post.advance(chat, *post.position(target, targets[target]))
    if not stopped:
        for group, prefix in (("threads", "thread"), ("issues", "issue")):
            for key, value in cursors[group].items():
                if f"{prefix}:{key}" not in again:
                    post.advance(chat, group, key, value)
        if not any(e.startswith("GitHub") for e in collection["errors"]):
            issues = {t: i for t, i in collection["targets"].items() if t.startswith("issue:")}
            waiting = [issues[t]["updated"] for t in again if t in issues]
            if waiting:
                start = min(waiting)
            elif collection["skipped"].get("issues"):
                start = max((i["updated"] for i in issues.values()), default=chat["issues_from"])
            else:
                start = f"{datetime.strptime(collection['run'], '%Y%m%dT%H%M%SZ'):%Y-%m-%dT%H:%M:%SZ}"
            chat["issues_from"] = max(chat["issues_from"], start)
            chat["issues"] = {n: u for n, u in chat["issues"].items() if u >= chat["issues_from"]}
    write_json(settings.state_file, state)
    stated = users.stated_setup(run / "output" / "users.json", collection.get("people", {}), log)
    if stated:
        now = datetime.now(UTC)
        memory = users.load(settings.users_file, now)
        users.remember_setup(memory, stated, now)
        users.save(settings.users_file, memory, now)


def trouble(collection: dict, results: list[dict]) -> list[str]:
    """What must be seen first in the report and makes the exit code non-zero."""
    return [f"not collected: {e}" for e in collection["errors"]] + [
        f"{r['action']} {r['target']}: {r['detail'] or r['status']}" for r in results if r["status"] in TROUBLE]


def write_notice(data: Path, title: str, text: str) -> None:
    """Replaces the newest report: the one of an earlier day must not look like the result of today."""
    write_text(data / "report.md", f"# Daily triage {datetime.now(UTC):%Y-%m-%d %H:%M} UTC: {title}\n\n{text}\n\n"
                                   "Reports of earlier runs are in the folder `runs`, details are in `daily.log`.\n")


def write_report(settings: Settings, run: Path, results: list[dict], dry_run: bool) -> Path:
    collection = read_json(run / "collection.json")
    code = run_process(["git", "-C", str(REPO_ROOT), "log", "-1", "--format=%h of %cs"], timeout=30).out.strip()
    bad = trouble(collection, results)
    day = datetime.strptime(run.name, "%Y%m%dT%H%M%SZ")
    lines = [f"# Daily triage {day:%Y-%m-%d %H:%M} UTC{': FAILED IN PART' if bad else ''}", ""]
    if bad:
        lines += ["**Something did not work in this run:**", "", *(f"- {b}" for b in bad), ""]
    lines += ["Dry run: nothing was posted." if dry_run else "Live run.",
             f"Code that was read: commit {code}. Update the checkout when this is old.", "",
             (run / "output" / "report.md").read_text(encoding="utf-8", errors="replace"), "", "## Posting", ""]
    for r in results:
        lines.append(f"- {r['action']} {r['target']}: {r['status']}" + (f" ({r['detail']})" if r["detail"] else ""))
        lines += [f"  > {line}" for line in r["text"].splitlines()]
    lines += ["", "## Not handled in this run", ""]
    for name, items in collection["skipped"].items():
        lines += [f"- {name}: {i['file']}: {i['reason']}" if isinstance(i, dict) else f"- {name}: {i}" for i in items]
    path = run / "report.md"
    for target in (path, settings.data / "report.md"):
        write_text(target, "\n".join(lines) + "\n")
    return path


def do_post(settings: Settings, state: dict, run: Path, dry_run: bool, log, sources: tuple) -> bool:
    """Any reason not to post turns a live run into a dry one. Returns whether everything worked."""
    reason = None if dry_run else posting_blocker(settings, state)
    if reason:
        log(f"dry run: {reason}")
        dry_run = True
    if not dry_run:
        started = datetime.strptime(run.name, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        if datetime.now(UTC) - started > MAX_RUN_AGE:
            raise TriageError("this run is older than 24 hours; collect again before posting")
    client, gh, _ = sources
    results = post.post_run(run, settings, state, client=client, gh=gh, dry_run=dry_run, log=log)
    finish(settings, state, run, results, dry_run, log)
    log(f"report: {write_report(settings, run, results, dry_run)}")
    bad = trouble(read_json(run / "collection.json"), results)
    if bad:
        log(f"FAILED IN PART: {len(bad)} problems, see the top of the report")
    return not bad


def clean_old_runs(settings: Settings) -> None:
    limit = datetime.now(UTC) - timedelta(days=max(settings.keep_days, 2))
    for run in settings.runs.iterdir():
        if RUN_ID_RE.fullmatch(run.name) and not run.is_symlink():
            if datetime.strptime(run.name, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC) < limit:
                shutil.rmtree(run)


def cmd_run(settings: Settings, args, log, sources: tuple | None = None) -> bool:
    state = read_json(settings.state_file, {})
    if args.scheduled and stop_files(settings.cfg_dir):
        log("the STOP file is present, nothing to do")
        write_notice(settings.data, "PAUSED", "The STOP file is present. `daily.py resume` removes it.")
        return True
    if getattr(args, "since_hours", None):
        collect.restart_chat(state, args.since_hours, datetime.now(UTC))
        log(f"chat: read from {args.since_hours} hours ago on")
    sources = sources or clients(settings)
    deadline = Deadline(schedule.limit_minutes(settings))
    run = do_collect(settings, state, log, sources, Deadline(COLLECT_MINUTES))
    if read_json(run / "collection.json")["new_chat"]:
        analyse.run_analysis(run, settings, timeout=deadline.left(settings.claude_timeout_min * 60), log=log)
        update_plan(settings, run, log)
    else:
        log("nothing new in chat, no analysis")
        skip_analysis(run)
    good = do_post(settings, state, run, args.dry_run, log, sources)
    clean_old_runs(settings)
    return good


def run_folder(settings: Settings, name: str) -> Path:
    path = settings.runs / name
    if not RUN_ID_RE.fullmatch(name) or not path.is_dir():
        raise TriageError("no such run; `status` lists them")
    return path


# --- doctor ----------------------------------------------------------------------------------------------------


def _check_discord(settings: Settings, client) -> str:
    if client is None:
        raise TriageError("DISCORD_BOT_TOKEN is not set")
    me = client.get("/users/@me")["id"]
    try:
        client.get(f"/channels/{settings.intake.forum_id}")
    except intake.DiscordError as err:
        raise TriageError(f"the bot cannot read the forum channel (HTTP {err.status})") from None
    notes: list[str] = []
    texts, forums, skipped = collect.guild_channels(client, settings, notes.append)
    # Without this intent Discord returns messages with empty text and no error.
    people = []
    for channel in [c for c in texts if c.get("last_message_id")][:10]:
        try:
            messages = client.get(f"/channels/{channel['id']}/messages", {"limit": 50})
        except intake.DiscordError as err:
            if err.status != 403:
                raise
            continue
        people += [m for m in messages
                   if not m["author"].get("bot") and m["author"]["id"] != me and m.get("type") in (0, 19)]
    if people and not any(m.get("content") for m in people):
        raise TriageError("messages have no text: switch on Message Content Intent for the bot")
    notes += [f"left out automatically: {', '.join('#' + c.get('name', '') for c in skipped)}"] if skipped else []
    return "; ".join([f"token is fine; {len(texts)} text and {len(forums)} forum channels to read", *notes])


def _check_sftp(settings: Settings, sftp) -> str:
    if sftp is None:
        raise TriageError("SFTP_HOST is not set")
    if not Path(settings.sftp_key).is_file():
        raise TriageError("the SFTP_KEY file does not exist")
    listing, error = sftp.list_folders([""], 60)
    if error or not listing.get(""):
        raise TriageError(error or "the report folder is empty or missing")
    return f"{len(listing[''])} entries in the report folder"


def _check_gh(settings: Settings, gh) -> str:
    if gh is None:
        raise TriageError("gh is not installed")
    gh.login()
    missing = {"needs-info"} - gh.list_labels()
    if missing:
        raise TriageError("the public repository has no label needs-info")
    return "logged in, the public repository can be read"


def _check_claude(settings: Settings, _) -> str:
    if os.environ.get("ANTHROPIC_API_KEY"):
        raise TriageError("ANTHROPIC_API_KEY is set; the triage uses only the subscription login and ignores it, "
                          "unset it to avoid confusion")
    binary = analyse.claude_binary()
    env = analyse.clean_env(dict(os.environ))
    analyse.check_flags(binary, env)
    if run_process([binary, "auth", "status"], timeout=60, env=env, cwd=analyse.REPO_ROOT).code != 0:
        raise TriageError("not logged in: start `claude` once and log in")
    return "installed and logged in"


def _check_config(settings: Settings, _) -> str:
    if not (settings.cfg_dir / CONFIG_NAME).is_file():
        raise TriageError(f"{settings.cfg_dir / CONFIG_NAME} does not exist")
    if not settings.maintainer_ids or not settings.maintainer_logins:
        raise TriageError("MAINTAINER_DISCORD_IDS and MAINTAINER_GITHUB_LOGINS must be set")
    names = safety.load_blocklist(settings.blocklist_file)
    if not settings.blocklist_file.is_file():
        raise TriageError(f"{BLOCKLIST_NAME} is missing next to the config")
    return f"read; {len(names)} names in the blocklist"


def _check_repo(settings: Settings, _) -> str:
    analyse.repo_state()
    return "git can read the repository"


def cmd_doctor(settings: Settings, log, sources: tuple | None = None) -> bool:
    client, gh, sftp = sources or clients(settings)
    good = True
    for name, check, thing in (("config", _check_config, None), ("discord", _check_discord, client),
                               ("sftp", _check_sftp, sftp), ("gh", _check_gh, gh), ("claude", _check_claude, None),
                               ("repo", _check_repo, None)):
        try:
            log(f"OK    {name}: {check(settings, thing)}")
        except (intake.IntakeError, KeyError, TypeError) as err:
            good = False
            log(f"FAIL  {name}: {err if isinstance(err, intake.IntakeError) else type(err).__name__}")
    reason = posting_blocker(settings, read_json(settings.state_file, {}))
    log(f"posting: {f'off, {reason}' if reason else 'ON'}")
    return good


def cmd_status(settings: Settings) -> None:
    state = read_json(settings.state_file, {})
    reason = posting_blocker(settings, state)
    print(f"config: {settings.cfg_dir}\ndata: {settings.data}\nposting: {f'off, {reason}' if reason else 'ON'}")
    for run in sorted(settings.runs.glob("*"))[-10:] if settings.runs.is_dir() else []:
        result = read_json(run / "post_result.json")
        print(f"{run.name}: {'not finished' if result is None else 'dry run' if result['dry_run'] else 'live'}")


def cmd_stop(log) -> None:
    """Works without a readable config: this is the emergency switch."""
    config_dir().mkdir(parents=True, exist_ok=True)
    (config_dir() / STOP_NAME).touch()
    log("stopped: nothing is posted until `daily.py resume`")


def cmd_resume(log) -> None:
    for path in stop_files(config_dir()):
        path.unlink()
    log("the STOP file is gone; `doctor` shows whether posting is on")


def build_parser() -> argparse.ArgumentParser:
    dry = argparse.ArgumentParser(add_help=False)
    dry.add_argument("--dry-run", action="store_true", help="post nothing, whatever the config says")
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", parents=[dry], help="collect, analyse, update the plan and post")
    run.add_argument("--scheduled", action="store_true", help=argparse.SUPPRESS)
    run.add_argument("--since-hours", type=int, metavar="N",
                     help="read Discord and GitHub from N hours ago on and forget the saved read positions")
    run.add_argument("--env", type=Path, help=argparse.SUPPRESS)
    sub.add_parser("collect", help="only collect; posts nothing")
    for name, parents, text in (("analyse", [], "analyse a collected run and update the plan; posts nothing"),
                                ("post", [dry], "post an analysed run")):
        sub.add_parser(name, parents=parents, help=text).add_argument("--run", required=True, help="run name")
    sub.add_parser("stop", help="post nothing from now on, also in a run that is going on")
    sub.add_parser("resume", help="undo stop")
    sub.add_parser("doctor", help="check config, Discord, SFTP, gh and claude")
    sub.add_parser("status", help="show folders, posting state and the last runs")
    inst = sub.add_parser("install", help="install the timer")
    when = inst.add_mutually_exclusive_group()
    when.add_argument("--time", default="09:30", help="once a day at this local time, HH:MM")
    when.add_argument("--every-hours", type=int, metavar="N", help="every N hours (1-23) instead of once a day")
    inst.add_argument("--print", action="store_true", help="only show what would be installed")
    sub.add_parser("uninstall", help="remove the timer")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    log, settings, good = Log(), None, True
    try:
        if args.command in ("stop", "resume"):
            (cmd_stop if args.command == "stop" else cmd_resume)(log)
            return 0
        if getattr(args, "env", None):
            os.environ.update({k: v for k, v in read_json(args.env, {}).items() if k in ("PATH", *schedule.PASSED_ON)})
        settings = load_settings()
        log = Log(settings)
        if args.command == "status":
            cmd_status(settings)
        elif args.command == "doctor":
            return 0 if cmd_doctor(settings, log) else 1
        elif args.command == "install":
            schedule.install(settings, args.time, args.print, log, args.every_hours)
        elif args.command == "uninstall":
            schedule.uninstall(log)
        else:
            with RunLock(settings.data / "run.lock"):
                if args.command == "run":
                    good = cmd_run(settings, args, log)
                elif args.command == "collect":
                    do_collect(settings, read_json(settings.state_file, {}), log, clients(settings),
                               Deadline(COLLECT_MINUTES))
                elif args.command == "analyse":
                    run = run_folder(settings, args.run)
                    analyse.run_analysis(run, settings, timeout=settings.claude_timeout_min * 60, log=log)
                    update_plan(settings, run, log)
                else:
                    good = do_post(settings, read_json(settings.state_file, {}), run_folder(settings, args.run),
                                   args.dry_run, log, clients(settings))
        return 0 if good else PARTLY_FAILED
    except Busy as err:  # the other run writes the report
        log(f"ERROR: {err}")
        return err.exit_code
    except intake.IntakeError as err:
        text, code = str(err), err.exit_code
    except Exception as err:  # noqa: BLE001 - a traceback could hold chat text or secrets
        where = err.__traceback__
        while where and where.tb_next:
            where = where.tb_next
        place = f"{Path(where.tb_frame.f_code.co_filename).name}:{where.tb_lineno}" if where else "?"
        text, code = f"unexpected {type(err).__name__} at {place}", 1
    log(f"ERROR: {text}")
    if args.command == "run" and not data_dir().resolve().is_relative_to(REPO_ROOT):
        try:
            write_notice(data_dir(), "FAILED", f"The run failed: {redact(text, settings)}")
        except OSError as err:
            log(f"ERROR: the report could not be written ({type(err).__name__})")
    return code


if __name__ == "__main__":
    sys.exit(main())
