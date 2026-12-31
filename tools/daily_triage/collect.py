"""Collect one run: Discord, public GitHub issues and server reports, then group the crashes.

`input/` is what Claude reads: people are U1, U2, ... there. `collection.json` stays outside of it and holds the
real ids that the post step checks against.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path

import triage_logs
from daily_triage import analyse, crashes, reports, unpack, users
from daily_triage.common import Deadline, Settings, TriageError, read_json, replace_file, write_json
from daily_triage.unpack import Budget, NoRoom, NotWritten, UnsafeArchive
from discord_intake import intake

MAX_ATTACHMENTS = 100
DOWNLOAD_SECONDS = 120
UTF16_MARKS = (b"\xff\xfe", b"\xfe\xff")
THREAD_LOOKBACK_DAYS = 180
THREAD_MESSAGES = 80
TEXT_LIMIT = 4000
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
MENTION_ID_RE = re.compile(r"<@!?(\d+)>")
GH_TEAM = {"OWNER", "MEMBER", "COLLABORATOR"}
WAIT_LABELS = ("needs-info", "needs-report")
CLOSE_AFTER = timedelta(days=14)
PEOPLE_ROLES = {"user", "reporter"}


class People:
    """Real ids and names stay out of the prompt; roles are what the analysis needs."""

    def __init__(self, settings: Settings, bot_id: str | None):
        self.settings, self.bot_id, self.names = settings, bot_id, {}

    def label(self, key: str) -> str:
        return self.names.setdefault(key, f"U{len(self.names) + 1}")

    def discord_role(self, author: dict, owner: str | None) -> str:
        if author.get("id") == self.bot_id:
            return "our_bot"
        if author.get("id") in self.settings.maintainer_ids:
            return "maintainer"
        if author.get("bot"):
            return "bot"
        return "reporter" if author.get("id") == owner else "user"

    def clean(self, text: str) -> str:
        text = MENTION_ID_RE.sub(lambda m: f"[{self.label(m.group(1))}]", text or "")
        text = EMAIL_RE.sub("[email]", intake.neutralize_mentions(text))
        text = intake.IPV4_RE.sub("[ip]", text)
        return text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT] + " [cut]"


def is_ours(author: dict, settings: Settings, bot_id: str | None) -> bool:
    return author.get("id") == bot_id or author.get("id") in settings.maintainer_ids


def issue_is_ours(comment: dict, settings: Settings) -> bool:
    login = str((comment.get("author") or {}).get("login", "")).casefold()
    return (bool(comment.get("viewerDidAuthor")) or comment.get("authorAssociation") in GH_TEAM
            or login in settings.maintainer_logins)


class Attachments:
    """Text and zip files of chat messages. Each one becomes a report, or gets a reason why it was not read."""

    def __init__(self, client, folder: Path, budget: Budget, settings: Settings, deadline: Deadline):
        self.client, self.folder, self.budget, self.deadline = client, folder, budget, deadline
        self.max_file = settings.max_file_mb * 1_000_000
        self.bytes_left, self.files_left = settings.max_report_mb * 1_000_000, MAX_ATTACHMENTS
        self.entries: list[dict] = []

    def describe(self, raw: dict, time: str) -> dict:
        out = {"name": str(raw.get("filename", ""))[:80]}
        try:
            entry = self._read(raw, time)
        except (TriageError, UnsafeArchive) as err:
            return {**out, "not_read": str(err)}
        except NoRoom:
            return {**out, "not_read": "the limit of this run is reached"}
        except Exception as err:  # noqa: BLE001 - one hostile file must not hide the message
            return {**out, "not_read": f"could not be read ({type(err).__name__})"}
        self.entries.append(entry)
        return {**out, "path": entry["path"]}

    def _read(self, raw: dict, time: str) -> dict:
        ident, suffix = str(raw.get("id")), Path(str(raw.get("filename", ""))).suffix.lower()
        if suffix not in (".txt", ".log", ".zip"):
            raise TriageError("not a text or zip file")
        if not re.fullmatch(r"\d{1,20}", ident):
            raise TriageError("unexpected data")
        if int(raw.get("size") or 0) > self.max_file:
            raise TriageError("too large")
        if self.files_left <= 0 or self.bytes_left <= 0:
            raise NoRoom
        self.files_left -= 1
        data = self.client.download(str(raw.get("url")), min(self.max_file, self.bytes_left),
                                    self.deadline.left(DOWNLOAD_SECONDS))
        self.bytes_left -= len(data)
        self.folder.mkdir(parents=True, exist_ok=True)
        if suffix == ".zip":
            archive, check = self.folder / f"{ident}.zip", self.folder / ident
            archive.write_bytes(data)
            try:
                texts = unpack.unpack(archive, check, self.budget)
            finally:
                archive.unlink()
        else:
            check = self.folder / f"{ident}.txt"
            check.write_text(data.decode("utf-16" if data[:2] in UTF16_MARKS else "utf-8", "replace"), encoding="utf-8")
            texts = [check]
        return report_entry(check, texts, self.folder.parent, ident=f"attachment-{ident}", kind="attachment", time=time)


def _message(msg: dict, people: People, owner: str | None, attachments: Attachments) -> dict:
    out = {"id": msg["id"], "time": f"{intake.snowflake_time(msg['id']):%Y-%m-%d %H:%M}",
           "author": people.label(msg["author"]["id"]), "role": people.discord_role(msg["author"], owner),
           "text": people.clean(msg.get("content", ""))}
    if msg.get("attachments"):
        out["attachments"] = [attachments.describe(a, out["time"]) for a in msg["attachments"]]
    ref = (msg.get("message_reference") or {}).get("message_id")
    if ref:
        out["reply_to"] = ref
    return out


def _marks(starter: dict | None) -> list[str]:
    return [r["emoji"]["name"] for r in (starter or {}).get("reactions", []) if r.get("me")]


def guild_channels(client, settings: Settings, log) -> tuple[list[dict], list[dict], list[dict]]:
    """(text channels, forums, automatically left out) of the server without the excluded channels.

    Announcement channels have another type. The rules and the community updates channel are ordinary text channels,
    only the server settings name them.
    """
    guild_id = settings.intake.guild_id
    try:
        guild = client.get(f"/guilds/{guild_id}")
        official = {guild.get("rules_channel_id"), guild.get("public_updates_channel_id")}
    except (intake.DiscordError, AttributeError) as err:
        log(f"Discord: the server settings could not be read, rules and updates channels are not left out ({err})")
        official = set()
    found = [c for c in intake.fetch_guild_channels(client, guild_id) if c["id"] not in settings.exclude_ids]
    skipped = [c for c in found if c["id"] in official]
    found = [c for c in found if c["id"] not in official]
    return ([c for c in found if c.get("type") == intake.CHANNEL_TEXT],
            [c for c in found if c.get("type") == intake.CHANNEL_FORUM], skipped)


def _unreadable(err: intake.DiscordError, name: str, log) -> None:
    """A channel that the bot may not read is left out; every other error stays an error."""
    if err.status != 403:
        raise err
    log(f"Discord #{name}: the bot cannot read it, left out")


def collect_threads(client, settings: Settings, state: dict, people: People, attachments: Attachments,
                    texts: list[dict], forums: list[dict], log) -> tuple[list[dict], dict, list[str]]:
    """Threads with a message of somebody else since the last finished run, the longest waiting first.

    All threads of the forums, and the active public threads of the text channels.
    """
    cfg, seen = settings.intake, state["threads"]
    names = {c["id"]: c.get("name", "") for c in texts + forums}
    tags = {t["id"]: t["name"] for f in forums for t in f.get("available_tags") or []}
    since = datetime.now(UTC) - timedelta(days=THREAD_LOOKBACK_DAYS)
    active = intake.threads_of(client.get(f"/guilds/{cfg.guild_id}/threads/active"), "active threads")
    text_ids = {c["id"] for c in texts}
    found = [t for t in active if t.get("parent_id") in text_ids and t.get("type") != intake.PRIVATE_THREAD
             and intake.snowflake_time(t["id"]) >= since]
    for forum in forums:
        try:
            found += intake.fetch_threads(client, cfg, since, forum["id"], active)
        except intake.DiscordError as err:
            if forum["id"] == cfg.forum_id:
                raise
            _unreadable(err, names[forum["id"]], log)
    changed = [t for t in found if int(t.get("last_message_id") or t["id"]) > int(seen.get(t["id"], state["floor"]))]
    changed.sort(key=lambda t: int(t.get("last_message_id") or t["id"]))
    shown, private, skipped = [], {}, []
    for t in changed:
        tid = t["id"]
        if len(shown) >= settings.max_threads:
            skipped.append(tid)
            continue
        try:
            fetched = intake.fetch_messages(client, tid, str(int(tid) - 1))
        except intake.DiscordError as err:
            _unreadable(err, names.get(t.get("parent_id"), ""), log)
            continue
        messages = [m for m in fetched
                    if m["id"] == tid or intake.is_reply_candidate(m) or m["author"]["id"] == people.bot_id]
        last = max([m["id"] for m in messages] + [str(t.get("last_message_id") or tid)], key=int)
        new = [m for m in messages if int(m["id"]) > int(seen.get(tid, state["floor"]))
               and not is_ours(m["author"], settings, people.bot_id) and not m["author"].get("bot")]
        if not new:
            state["threads"][tid] = last
            continue
        owner, starter = t.get("owner_id"), next((m for m in messages if m["id"] == tid), None)
        kept = messages if len(messages) <= THREAD_MESSAGES else messages[:1] + messages[1 - THREAD_MESSAGES:]
        text = " ".join([t.get("name", "")] + [m.get("content", "") for m in messages])
        cusa, versions = intake.detect(text)
        shown.append({
            "target": f"thread:{tid}", "channel": people.clean(names.get(t.get("parent_id"), "")),
            "title": people.clean(t.get("name", "")), "cusa": cusa, "versions": versions,
            "tags": [tags[i] for i in t.get("applied_tags", []) if i in tags], "our_marks": _marks(starter),
            "log_ids": crashes.find_log_ids(text), "new_from": new[0]["id"],
            "messages": [_message(m, people, owner, attachments) for m in kept]})
        private[f"thread:{tid}"] = {
            "owner": owner, "bug_forum": t.get("parent_id") == cfg.forum_id,
            "cusa": cusa, "last": last, "seen_human": new[-1]["id"], "marks": _marks(starter),
            # Without the first message: a report cannot confirm its own fix.
            "owner_messages": [m["id"] for m in messages if m["author"]["id"] == owner and m["id"] != tid]}
    if skipped:
        log(f"Discord: {len(skipped)} threads left for the next run (MAX_THREADS)")
    return shown, private, skipped


def collect_channel(client, settings: Settings, state: dict, people: People, attachments: Attachments, name: str,
                    channel: str, log) -> tuple[list[dict], dict | None]:
    after = state["channels"].get(channel, state["floor"])
    messages = [m for m in intake.fetch_messages(client, channel, after)
                if intake.is_reply_candidate(m) or m["author"]["id"] == people.bot_id]
    taken = messages[:settings.max_channel_messages]
    if len(taken) < len(messages):
        log(f"Discord #{name}: {len(messages) - len(taken)} messages left for the next run (MAX_CHANNEL_MESSAGES)")
    human = [m for m in taken if not is_ours(m["author"], settings, people.bot_id)]
    if not human:
        return [], {"channel": channel, "last": taken[-1]["id"], "seen_human": None} if taken else None
    return ([_message(m, people, None, attachments) for m in taken],
            {"channel": channel, "last": taken[-1]["id"], "seen_human": human[-1]["id"]})


def collect_channels(client, settings: Settings, state: dict, people: People, attachments: Attachments,
                     texts: list[dict], log) -> tuple[dict, dict, list[str]]:
    """(messages for Claude, read positions, channels left over) of the channels with something new.

    The one that was read longest ago comes first, so MAX_CHANNELS cannot leave a channel out for ever.
    """
    def seen(c: dict) -> int:
        return int(state["channels"].get(c["id"], state["floor"]))

    shown, private, skipped, read = {}, {}, [], 0
    for c in sorted((c for c in texts if int(c.get("last_message_id") or 0) > seen(c)), key=seen):
        name = c.get("name", "")
        if read >= settings.max_channels:
            skipped.append(name)
            continue
        try:
            messages, info = collect_channel(client, settings, state, people, attachments, name, c["id"], log)
        except intake.DiscordError as err:
            _unreadable(err, name, log)
            continue
        read += 1
        if info:
            private[f"channel:{c['id']}"] = info
        if messages:
            target = f"channel:{c['id']}"
            shown[target] = {"target": target, "name": people.clean(name), "messages": messages}
    if skipped:
        log(f"Discord: {len(skipped)} channels left for the next run (MAX_CHANNELS)")
    return shown, private, skipped


def _answered_wait(issue: dict, settings: Settings) -> bool:
    """The issue waits for information, and its author has written after our last comment."""
    comments, opener = issue.get("comments") or [], (issue.get("author") or {}).get("login")
    ours = [i for i, c in enumerate(comments) if issue_is_ours(c, settings)]
    return ("needs-info" in {lb["name"].lower() for lb in issue.get("labels") or []} and bool(ours)
            and any((c.get("author") or {}).get("login") == opener for c in comments[ours[-1] + 1:]))


def collect_issues(gh, settings: Settings, state: dict, people: People, log) -> tuple[list[dict], dict, list[int]]:
    """Issues updated since the last finished run where the last word is not ours."""
    listed = gh.list_issues("--state", "all", "--search", f"updated:>={state['issues_from']} sort:updated-asc")
    listed = [i for i in listed if state["issues"].get(str(i["number"])) != i["updatedAt"]]
    listed.sort(key=lambda i: i["updatedAt"])
    shown, private, skipped = [], {}, []
    for item in listed:
        number = str(item["number"])
        if len(shown) >= settings.max_issues:
            skipped.append(item["number"])
            continue
        issue = gh.view_issue(item["number"])
        comments = issue.get("comments") or []
        opener = str((issue.get("author") or {}).get("login", ""))
        last_ours = issue_is_ours(comments[-1], settings) if comments else opener.casefold() in settings.maintainer_logins
        if last_ours:
            state["issues"][number] = item["updatedAt"]
            continue
        text = " ".join([issue["title"], issue.get("body") or ""] + [c.get("body") or "" for c in comments])
        cusa, versions = intake.detect(text)
        shown.append({
            "target": f"issue:{number}", "title": people.clean(issue["title"]), "state": issue["state"],
            "labels": [lb["name"] for lb in issue.get("labels") or []], "cusa": cusa, "versions": versions,
            "log_ids": crashes.find_log_ids(text), "created": issue["createdAt"],
            "author": people.label("gh:" + opener), "text": people.clean(issue.get("body") or ""),
            "role": "maintainer" if opener.casefold() in settings.maintainer_logins else "reporter",
            "comments": [{"time": c["createdAt"], "author": people.label("gh:" + str((c.get("author") or {}).get("login"))),
                          "role": "maintainer" if issue_is_ours(c, settings) else
                          "reporter" if str((c.get("author") or {}).get("login")) == opener else "user",
                          "text": people.clean(c.get("body") or "")} for c in comments[-40:]]})
        private[f"issue:{number}"] = {"cusa": cusa, "updated": item["updatedAt"], "comments": len(comments),
                                      "answered_wait": _answered_wait(issue, settings)}
    if skipped:
        log(f"GitHub: {len(skipped)} issues left for the next run (MAX_ISSUES)")
    return shown, private, skipped


def _from_people(item: dict) -> bool:
    """Our own replies and other bots alone give the analysis nothing to answer."""
    if "messages" in item:
        return any(m["role"] not in ("our_bot", "bot") for m in item["messages"])
    return not item["comments"] or item["comments"][-1]["role"] != "maintainer"


def close_candidates(gh, now: datetime) -> list[int]:
    """Open issues with a waiting label and no activity for 14 days. The post step checks everything else."""
    found: set[int] = set()
    for label in WAIT_LABELS:
        for issue in gh.list_issues("--state", "open", "--label", label):
            if now - intake.parse_ts(issue["updatedAt"]) >= CLOSE_AFTER:
                found.add(issue["number"])
    return sorted(found)


def _bucket(path: Path, version: str, verified: set[str], aliases: dict[str, str]) -> tuple[list[str], list[str]]:
    """Buckets and symptoms of the existing triage tool, one unpacked report at a time."""
    try:
        res = triage_logs.triage_paths([path], cur_ver=version, verified=verified, aliases=aliases)
    except Exception as err:  # noqa: BLE001 - one hostile file must not stop the run
        return [f"triage_logs failed: {type(err).__name__}"], []
    return ([str(k) for k, v in res["buckets"].items() if v],
            [str(k) for k, v in res["symptoms_summary"].items() if v])


def _text(path: Path) -> str:
    """The text with short lines. The file is rewritten too, because triage_logs reads it from the disk."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    text = crashes.clip(raw)
    if text != raw:
        path.write_text(text, encoding="utf-8")
    return text


@cache
def _triage_data() -> tuple[str, set[str], dict[str, str]]:
    return triage_logs.load_current_version(), *triage_logs.load_verified_families()


def report_entry(check: Path, texts: list[Path], base: Path, *, ident: str, kind: str, time: str,
                 folder_cusa: str | None = None, version: str | None = None, console: str | None = None) -> dict:
    parts = [crashes.summarise_report(_text(p)) for p in texts]
    buckets, symptoms = _bucket(check, *_triage_data())
    for part, path in zip(parts, texts, strict=True):
        cusa = re.search(r"CUSA\d{5}", path.name)
        part["cusa"] = part["cusa"] or (cusa.group(0) if cusa else None) or folder_cusa
    return {
        "id": ident, "kind": kind, "time": time, "cusa": folder_cusa,
        "version": version or next((p["version"] for p in parts if p["version"]), None),
        "consoles": sorted({c for p in parts for c in p["consoles"]} | ({console} if console else set())),
        "path": check.relative_to(base).as_posix(), "triage_buckets": buckets, "triage_symptoms": symptoms,
        "parts": parts}


def read_reports(files: list[reports.ReportFile], raw: Path, logs: Path, budget: Budget,
                 log) -> tuple[list[dict], list[dict]]:
    """(entries, skipped). One entry per report; every path is relative to input/."""
    logs.mkdir(parents=True, exist_ok=True)
    _triage_data()  # a problem with our own files is not the fault of the first report
    out, skipped = [], []
    for f in files:
        source = raw / f.local_name
        try:
            if f.kind == "beta":
                check = logs / f.local_name.removesuffix(".zip")
                texts = unpack.unpack(source, check, budget)
            else:
                check = logs / f.local_name
                replace_file(source, check)
                texts = [check]
            out.append(report_entry(check, texts, logs.parent, ident=f.id, kind=f.kind, time=f.stamp,
                                    folder_cusa=f.folder_cusa, version=f.version, console=f.console))
        except NoRoom:
            skipped.append({"file": f.path, "reason": "the unpack limit of this run is reached"})
        except (NotWritten, OSError) as err:
            reason = str(err) if isinstance(err, NotWritten) else type(err).__name__
            skipped.append({"file": f.path, "reason": f"could not be written or read on this computer ({reason})"})
        except UnsafeArchive as err:
            skipped.append({"file": f.path, "reason": f"archive refused: {err}"})
        except Exception as err:  # noqa: BLE001 - one hostile file must not block all other reports
            skipped.append({"file": f.path, "reason": f"could not be read: {type(err).__name__}"})
    if skipped:
        log(f"reports: {len(skipped)} not read")
    return out, skipped


def summarise(entries: list[dict]) -> dict:
    """Counters over all reports plus the crash groups."""
    flat = [{**p, "id": e["id"], "version": p["version"] or e["version"],
             "consoles": sorted({*p["consoles"], *e["consoles"]})} for e in entries for p in e["parts"]]
    return {
        "reports": len(entries), "kinds": dict(Counter(e["kind"] for e in entries)),
        "versions": dict(Counter(e["version"] or "unknown" for e in entries).most_common()),
        "cusa": dict(Counter(p["cusa"] for p in flat if p["cusa"]).most_common(60)),
        "consoles": len({c for e in entries for c in e["consoles"]}),
        "models": dict(Counter(p["model"] for p in flat if p["model"])),
        "fg_states": dict(Counter(p["fg_state"] for p in flat if p["fg_state"]).most_common(30)),
        "reasons": dict(Counter(r for p in flat for r in p["reasons"]).most_common(30)),
        "triage_buckets": dict(Counter(b for e in entries for b in e["triage_buckets"])),
        "crash_groups": crashes.group_crashes(flat),
    }


def init_chat(state: dict, settings: Settings, now: datetime) -> dict:
    start = now - timedelta(days=settings.first_run_days)
    chat = state.setdefault("chat", {})
    chat.setdefault("floor", intake.snowflake_at(start))
    chat.setdefault("issues_from", f"{start:%Y-%m-%dT%H:%M:%SZ}")
    for key in ("threads", "channels", "issues"):
        chat.setdefault(key, {})
    return chat


def restart_chat(state: dict, hours: int, now: datetime) -> None:
    """Read Discord and GitHub from `hours` ago on, for example before the first real run after dry runs."""
    start = now - timedelta(hours=hours)
    chat = state.setdefault("chat", {})
    chat["floor"], chat["issues_from"] = intake.snowflake_at(start), f"{start:%Y-%m-%dT%H:%M:%SZ}"
    for key in ("threads", "channels", "issues"):
        chat[key] = {}


def said(threads: list[dict], channels: dict[str, dict], issues: list[dict],
         issues_from: str) -> list[tuple[str, str, bool]]:
    """(author label, text, new in this run) of what people wrote, without the team and bots."""
    out = []
    for t in threads:
        first = t["messages"][0] if t["messages"] else None
        if first and t["target"] == f"thread:{first['id']}" and first["role"] in PEOPLE_ROLES:
            out.append((first["author"], t["title"], int(first["id"]) >= int(t["new_from"])))
        out += [(m["author"], m["text"], int(m["id"]) >= int(t["new_from"]))
                for m in t["messages"] if m["role"] in PEOPLE_ROLES]
    out += [(m["author"], m["text"], True) for c in channels.values() for m in c["messages"]
            if m["role"] in PEOPLE_ROLES]
    for i in issues:
        posts = [{"author": i["author"], "role": i["role"], "text": f"{i['title']}\n{i['text']}", "time": i["created"]},
                 *i["comments"]]
        out += [(p["author"], p["text"], p["time"] >= issues_from) for p in posts if p["role"] in PEOPLE_ROLES]
    return out


def chat_text(threads: list[dict], channels: dict[str, dict], issues: list[dict], limit: int = 4000) -> str:
    """The new messages for the first pass, at most `limit` characters of each thread, channel or issue."""
    parts = [t["title"] + "\n" + "\n".join(m["text"] for m in t["messages"])[-limit:] for t in threads]
    parts += ["\n".join(m["text"] for m in c["messages"])[-limit:] for c in channels.values()]
    parts += [i["title"] + "\n" + "\n".join([i["text"], *(c["text"] for c in i["comments"])])[-limit:]
              for i in issues]
    return "\n\n---\n\n".join(parts)


def run_collect(settings: Settings, state: dict, sftp_state: dict, run: Path, *, client=None, gh=None, sftp=None,
                deadline: Deadline, save_sftp, log) -> dict:
    """A source that is None is not configured. An error in one source is reported and the others go on."""
    now = datetime.now(UTC)
    chat = init_chat(state, settings, now)
    inp = run / "input"
    inp.mkdir(parents=True)
    (run / "output").mkdir()
    out: dict = {"run": run.name, "targets": {}, "channels": {}, "close": [], "releases": [], "errors": [],
                 "skipped": {}, "reports": 0, "bot_id": None}
    threads: list[dict] = []
    issues: list[dict] = []
    channels: dict[str, dict] = {}

    def source(name: str, step) -> None:
        try:
            step()
        except (intake.IntakeError, OSError, KeyError, TypeError, ValueError) as err:
            text = str(err) if isinstance(err, intake.IntakeError) else f"unexpected data ({type(err).__name__})"
            out["errors"].append(f"{name}: {text}")
            log(f"{name} failed: {text}")

    people, budget = People(settings, None), Budget()
    memory = users.load(settings.users_file, now)
    attachments = Attachments(client, inp / "attachments", budget, settings, deadline)

    def discord() -> None:
        out["bot_id"] = people.bot_id = client.get("/users/@me")["id"]
        texts, forums, _ = guild_channels(client, settings, log)
        shown, private, skipped = collect_threads(client, settings, chat, people, attachments, texts, forums, log)
        threads.extend(shown)
        out["targets"].update(private)
        out["skipped"]["threads"] = skipped
        found, positions, out["skipped"]["channels"] = collect_channels(
            client, settings, chat, people, attachments, texts, log)
        channels.update(found)
        out["channels"].update(positions)

    def github() -> None:
        out["releases"] = gh.releases()
        shown, private, skipped = collect_issues(gh, settings, chat, people, log)
        issues.extend(shown)
        out["targets"].update(private)
        out["skipped"]["issues"] = skipped
        out["close"] = close_candidates(gh, now)

    entries: list[dict] = []

    def server() -> None:
        left = reports.refresh_index(sftp, sftp_state, settings.first_run_days, deadline, log, now)
        save_sftp(sftp_state)
        quoted: dict[str, set[str]] = {}
        games: list[str] = []
        for item in threads + issues:
            games += item["cusa"]
            for i in item["log_ids"]:
                quoted.setdefault(i, set()).update(item["cusa"])
        for channel in channels.values():
            for m in channel["messages"]:
                cusa = intake.CUSA_RE.findall(m["text"])
                games += cusa
                for i in crashes.find_log_ids(m["text"]):
                    quoted.setdefault(i, set()).update(cusa)
        try:
            games, picked = analyse.pick_logs(chat_text(threads, channels, issues), log=log,
                                              timeout=deadline.left(analyse.PICK_TIMEOUT))
            for i in picked:
                quoted.setdefault(i, set())
        except TriageError as err:
            games = list(dict.fromkeys(games))[:analyse.PICK_MAX_GAMES]
            log(f"first pass: {err}; only the log ids and CUSA ids found in the text are used")
        found = reports.find_quoted(sftp, sftp_state, quoted, deadline, log)
        save_sftp(sftp_state)
        wanted = sorted({p for paths in found.values() for p in paths}, key=lambda p: p.rsplit("/", 1)[-1],
                        reverse=True)
        wanted += [p for label in active if (user := memory.get(out["people"][label]))
                   for p in reports.newest_betas(sftp_state, user["vcfg_ids"], users.last_log(user))]
        wanted += [p for game in games for p in reports.newest_crashes(sftp_state, game)]
        files, skipped = reports.download_reports(sftp, sftp_state, wanted, run / "raw", settings, deadline, log)
        done, refused = read_reports(files, run / "raw", inp / "logs", budget, log)
        out["reports"] = len(done)
        entries.extend(done)
        read = {e["id"]: e for e in done}
        for log_id in quotes.keys() & read.keys():
            for label in quotes[log_id]:
                users.link(memory, out["people"][label], read[log_id], now)
        out["skipped"].update(reports=skipped + refused, folders=left, log_ids=sorted(set(quoted) - set(found)))
        log(f"reports: {len(done)} read for {len(found)} log ids and {len(games)} games, "
            f"{len(skipped)} left or failed, {len(left)} folders not listed")

    for name, thing, step in (("Discord", client, discord), ("GitHub", gh, github)):
        if thing is None:
            out["errors"].append(f"{name}: not configured")
        else:
            source(name, step)
    out["new_chat"] = sum(map(_from_people, [*threads, *channels.values(), *issues]))
    spoken = said(threads, channels, issues, chat["issues_from"])
    keys = {label: key for key, label in people.names.items()}
    out["people"] = {label: keys[label] for label, _, _ in spoken}
    active = {label for label, _, new in spoken if new}
    quotes: dict[str, set[str]] = {}
    for label, text, _ in spoken:
        for i in crashes.find_log_ids(text):
            quotes.setdefault(i, set()).add(label)
    if sftp is None:
        out["errors"].append("SFTP: not configured")
    elif out["new_chat"]:
        source("SFTP", server)

    entries.extend(attachments.entries)
    for label in active:
        users.touch(memory, out["people"][label], now)
    if memory:
        users.save(settings.users_file, memory, now)
    skipped = out["skipped"]
    write_json(inp / "threads.json", threads)
    write_json(inp / "channels.json", channels)
    write_json(inp / "issues.json", issues)
    write_json(inp / "reports.json", entries)
    write_json(inp / "summary.json", {**summarise(entries), "date": f"{now:%Y-%m-%d}",
                                      "public_url": f"https://github.com/{settings.public_repo}",
                                      "collect_errors": out["errors"],
                                      "current_version": triage_logs.load_current_version(),
                                      "log_ids_not_found": skipped.get("log_ids", []),
                                      "skipped": {k: len(v) for k, v in skipped.items()}})
    write_json(inp / "releases.json", out["releases"])
    write_json(inp / "users.json", users.for_claude(memory, out["people"]))
    write_json(inp / "previous_plan.json", read_json(settings.plan_file, {"items": []}))
    out["cursors"] = chat
    write_json(run / "collection.json", out)
    return out
