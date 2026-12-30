"""Post replies and marks. All limits live here, in code: what Claude wrote is only a proposal.

Order for every text: static checks, a fresh look at the target, a saved "sending" note, the post, a saved "sent"
note together with the read position of the target. After a crash between the last two, the next run looks for the
text at the target before anything else.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from daily_triage import safety
from daily_triage.collect import CLOSE_AFTER, WAIT_LABELS, is_ours, issue_is_ours
from daily_triage.common import Settings, TriageError, posting_blocker, read_json, write_json
from daily_triage.plan import proof
from discord_intake import intake

MARKS = {"done": intake.REACTION_DONE, "in_progress": intake.REACTION_IN_PROGRESS}
CLOSE_TEXT = ("No answer for 14 days, so we close this issue for now. "
              "Feel free to reopen it if it happens again, and please add a fresh log then.")
KEEP_OPEN_LABELS = {"confirmed", "enhancement", "tester-wanted", "help wanted", "fixed-in-beta"}
MAX_FAILURES = 3
MAX_TRIES = 3
NO_PERMISSION = {50001, 50013}  # Discord: missing access, missing permissions
KEEP_OUTBOX = 1000
# A person of the team (not a bot) who wrote in a thread this recently is handling it: the triage keeps out.
MAINTAINER_DAYS = 7


class Denied(str):
    """Discord does not let the bot write at the target. It is not a fault of the run."""


class Stop(Exception):
    """No more posts in this run."""


def marker(key: str) -> str:
    return f"<!-- vcfg-daily:{key.replace(' ', '')} -->"


def position(target: str, info: dict) -> tuple[str, str, str]:
    """(group, key, value) of the read position that a handled target leaves in state["chat"]."""
    kind, ident = target.split(":", 1)
    if kind == "channel":
        return "channels", info["channel"], info["last"]
    return ("threads", ident, info["last"]) if kind == "thread" else ("issues", ident, info["updated"])


def advance(chat: dict, group: str, key: str, value: str) -> None:
    """Positions only move forward: `post --run` can be used on an older run."""
    order = str if group == "issues" else int
    old = chat.setdefault(group, {}).get(key)
    if old is None or order(value) > order(old):
        chat[group][key] = value


def _items(data, name: str, types: dict[str, tuple]) -> list[dict]:
    """The list in replies.json or marks.json. One wrong type refuses the whole file, before the first post."""
    items = data.get(name) if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise TriageError(f"{name}.json has no list \"{name}\"")
    for number, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise TriageError(f"{name}.json: entry {number} is not an object")
        for key, allowed in types.items():
            if not isinstance(item.get(key), allowed):
                raise TriageError(f"{name}.json: entry {number} has a wrong \"{key}\"")
    return items


class Poster:
    def __init__(self, settings: Settings, state: dict, collection: dict, *, client, gh, dry_run: bool, log,
                 now: datetime | None = None):
        self.settings, self.state, self.col = settings, state, collection
        self.client, self.gh, self.dry, self.log = client, gh, dry_run, log
        self.now = now or datetime.now(UTC)
        self.names = safety.load_blocklist(settings.blocklist_file)
        self.outbox: dict[str, dict] = state.setdefault("outbox", {})
        self.results: list[dict] = []
        self.failures = 0
        self.private: str | None = None

    # --- bookkeeping -------------------------------------------------------------------------------------------

    def save(self) -> None:
        write_json(self.settings.state_file, self.state)

    def note(self, target: str, action: str, status: str, detail: str = "", text: str = "") -> None:
        self.results.append({"target": target, "action": action, "status": status, "detail": detail, "text": text})
        self.log(f"{action} {target}: {status}{f' ({detail})' if detail else ''}")

    def gate(self) -> None:
        """The kill switch works in the middle of a run too."""
        if self.dry:
            return
        reason = posting_blocker(self.settings, self.state)
        if reason:
            raise Stop(reason)

    def failed(self) -> None:
        """Call it after the note about the error, so that the note is in the report."""
        self.failures += 1
        if self.failures >= MAX_FAILURES:
            raise Stop("too many errors in a row")

    def settle(self, key: str) -> None:
        """The text is at the target. The read position moves in the same write: no later run answers it again."""
        entry = self.outbox[key]
        entry["status"] = "closing" if key.startswith("close:") else "sent"
        if entry.get("position"):
            advance(self.state.setdefault("chat", {}), *entry["position"])
        self.save()

    def send(self, key: str, target: str, text: str, action, asks: bool = False) -> str | None:
        """Write-ahead: 'sending' is on disk before the post. Returns the error, or None after a success."""
        self.gate()
        info = self.col["targets"].get(target) or self.col["channels"].get(target)
        self.outbox[key] = {"target": target, "text": text, "status": "sending", "time": self.now.isoformat(),
                            "asks": asks, "after": (info or {}).get("last"),
                            "position": position(target, info) if info and not key.startswith("close:") else None}
        self.save()
        try:
            action()
        except intake.DiscordError as err:
            if err.status is not None and 400 <= err.status < 500:  # refused, so surely not posted
                del self.outbox[key]
                self.save()
            if err.status == 403 and err.code in NO_PERMISSION:
                return Denied(f"the bot may not write there (Discord code {err.code})")
            return str(err)
        except intake.GhError as err:
            return str(err)
        self.settle(key)
        self.failures = 0
        return None

    # --- after a crash -----------------------------------------------------------------------------------------

    def reconcile(self) -> set[str]:
        """Settle every open note. Returns targets that could not be checked; nothing is posted there."""
        unclear: set[str] = set()
        for key, entry in list(self.outbox.items()):
            if entry["status"] == "sent":
                continue
            try:
                if entry["status"] == "sending":
                    if not self._was_posted(key, entry):
                        del self.outbox[key]
                        continue
                    self.settle(key)
                    if entry.get("asks") and entry["target"].startswith("issue:"):
                        self._label_waiting(entry["target"])
                if entry["status"] == "closing":
                    self._finish_close(key)
                    self.note(entry["target"], "close", "closed", "finished what an earlier run began")
            except (intake.IntakeError, KeyError, TypeError, ValueError) as err:
                unclear.add(entry["target"])
                self.note(entry["target"], "check", "failed", f"an earlier post could not be checked "
                                                              f"({type(err).__name__})")
        self.save()
        return unclear

    def _was_posted(self, key: str, entry: dict) -> bool:
        kind, ident = entry["target"].split(":", 1)
        if kind == "issue":
            return any(marker(key) in (c.get("body") or "") for c in self.gh.view_issue(int(ident))["comments"])
        me = self.client.get("/users/@me")["id"]
        return any(m["author"]["id"] == me and m.get("content", "").split() == entry["text"].split()
                   for m in intake.fetch_messages(self.client, ident, entry["after"] or "0"))

    def _finish_close(self, key: str) -> None:
        """The comment is there. The note stays open until the issue is closed or somebody wrote after us."""
        number = int(self.outbox[key]["target"].split(":")[1])
        issue = self.gh.view_issue(number)
        if issue["state"] == "OPEN" and marker(key) in (issue["comments"][-1].get("body") or ""):
            self.gh.close_issue(number)
        self.outbox[key]["status"] = "sent"
        self.save()

    # --- replies -----------------------------------------------------------------------------------------------

    def replies(self, items: list[dict], unclear: set[str]) -> None:
        if items and self.private is None:
            self.private = safety.private_text()
        seen: set[str] = set()
        sent = 0
        for item in items:
            target = item["target"]
            if target not in self.col["targets"] and target not in self.col["channels"]:
                self.note("unknown", "reply", "blocked", "the target is not in this run")
                continue
            if target in seen:
                self.note(target, "reply", "blocked", "second reply for one target")
                continue
            seen.add(target)
            text = item["text"]
            limit = safety.GITHUB_LIMIT if target.startswith("issue:") else safety.DISCORD_LIMIT
            found = safety.problems(text, self.settings, self.names, limit, self.private)
            if found:
                self.note(target, "reply", "retry", "blocked text: " + ", ".join(found))
                continue
            text = text.strip()
            key = f"{self.col['run']}:{target}"
            if self.outbox.get(key, {}).get("status") == "sent":
                self.note(target, "reply", "done before")
                continue
            if target in unclear:
                self.note(target, "reply", "retry", "an earlier post could not be checked")
                continue
            if sent >= self.settings.max_replies:
                self.note(target, "reply", "retry", "MAX_REPLIES reached")
                continue
            try:
                refusal = self.refusal(target)
            except (intake.IntakeError, KeyError, TypeError, ValueError) as err:
                self.note(target, "reply", "error", f"the target could not be read ({type(err).__name__})")
                continue
            if refusal:
                self.note(target, "reply", *refusal)
                continue
            if self.dry:
                self.note(target, "reply", "would post", text=text)
                sent += 1
                continue
            asks = item.get("asks") is True
            error = self.send(key, target, text, lambda t=target, x=text, k=key: self._post(t, x, k), asks)
            if isinstance(error, Denied):
                self.note(target, "reply", "skipped", error)  # handled: tried again only after new messages
                continue
            if error:
                self.note(target, "reply", "error", error)
                self.failed()
                continue
            sent += 1
            self.note(target, "reply", "sent", text=text)
            if target.startswith("issue:") and asks:
                self._label_waiting(target)

    def _post(self, target: str, text: str, key: str) -> None:
        kind, ident = target.split(":", 1)
        if kind == "issue":
            self.gh.add_comment(int(ident), f"{text}\n\n{marker(key)}")
            return
        self.client.post(f"/channels/{ident}/messages",
                         {"content": text, "allowed_mentions": {"parse": [], "replied_user": False}, "flags": 4})

    def _label_waiting(self, target: str) -> None:
        try:
            self.gh.add_label(int(target.split(":")[1]), "needs-info")
        except intake.GhError as err:
            self.note(target, "label", "failed", str(err))

    def answered(self) -> None:
        """An issue whose author answered no longer waits. This runs before the replies: a new question waits again."""
        for target, info in self.col["targets"].items():
            if not info.get("answered_wait"):
                continue
            if self.dry:
                self.note(target, "label", "would remove", "needs-info: the user answered")
                continue
            self.gate()
            try:
                self.gh.remove_label(int(target.split(":")[1]), "needs-info")
            except intake.GhError as err:
                self.note(target, "label", "failed", str(err))
                self.failed()
                continue
            self.note(target, "label", "removed", "needs-info: the user answered")

    def refusal(self, target: str) -> tuple[str, str] | None:
        """(status, reason) when the target, read again right now, must not get a reply."""
        kind, ident = target.split(":", 1)
        if kind == "channel":
            return self._channel_refusal(target)
        return self._thread_refusal(ident) if kind == "thread" else self._issue_refusal(int(ident))

    def _thread_refusal(self, tid: str) -> tuple[str, str] | None:
        info = self.col["targets"][f"thread:{tid}"]
        if (self.client.get(f"/channels/{tid}").get("thread_metadata") or {}).get("locked"):
            return "skipped", "the thread is locked"
        messages = intake.fetch_messages(self.client, tid, str(int(tid) - 1))
        bot = self.col["bot_id"]
        ours = [int(m["id"]) for m in messages if is_ours(m["author"], self.settings, bot)]
        people = [m for m in messages if intake.is_reply_candidate(m) and not is_ours(m["author"], self.settings, bot)]
        if any(int(m["id"]) > int(info["seen_human"]) for m in people):
            return "retry", "new messages since the collection"
        since = datetime.now(UTC) - timedelta(days=MAINTAINER_DAYS)
        if any(m["author"].get("id") in self.settings.maintainer_ids and not m["author"].get("bot")
               and intake.snowflake_time(m["id"]) > since for m in messages):
            return "skipped", f"a maintainer wrote there in the last {MAINTAINER_DAYS} days and is handling it"
        reporter_left = info["owner"] is None or not any(m["author"]["id"] == info["owner"] for m in people)
        asking = people if reporter_left else [m for m in people if m["author"]["id"] == info["owner"]]
        if not asking or (ours and int(asking[-1]["id"]) < max(ours)):
            return "skipped", "the user has not answered our last message yet"
        return None

    def _channel_refusal(self, target: str) -> tuple[str, str] | None:
        info = self.col["channels"][target]
        if not info["seen_human"]:
            return "skipped", "no new messages of users"
        later = intake.fetch_messages(self.client, info["channel"], info["seen_human"])
        if any(is_ours(m["author"], self.settings, self.col["bot_id"]) for m in later):
            return "skipped", "we or a maintainer wrote there after the last question"
        return None

    def _issue_refusal(self, number: int) -> tuple[str, str] | None:
        issue = self.gh.view_issue(number)
        comments = issue["comments"]
        if len(comments) != self.col["targets"][f"issue:{number}"]["comments"]:
            return "retry", "new comments since the collection"
        opener = issue["author"]["login"]
        ours = [i for i, c in enumerate(comments) if issue_is_ours(c, self.settings)]
        opener_is_ours = opener.casefold() in self.settings.maintainer_logins
        answers = [i for i, c in enumerate(comments) if i not in ours
                   and (opener_is_ours or c["author"]["login"] == opener)]
        if (ours and (not answers or answers[-1] < ours[-1])) or (opener_is_ours and not answers):
            return "skipped", "the user has not answered our last comment yet"
        return None

    # --- marks -------------------------------------------------------------------------------------------------

    def queue_marks(self, items: list[dict]) -> dict[str, dict]:
        """Check the proposed marks and save them. What an error, a limit or a stop leaves over waits for the next run."""
        todo = {} if self.dry else self.state.setdefault("marks_todo", {})
        seen: set[str] = set()
        for item in items:
            target, mark = item["target"], item["mark"]
            if not target.startswith("thread:") or target not in self.col["targets"]:
                self.note("unknown", "mark", "blocked", "not a thread of this run")
                continue
            if target in seen or mark not in MARKS:
                self.note(target, "mark", "blocked", "second or unknown mark")
                continue
            seen.add(target)
            if not self.col["targets"][target].get("bug_forum", True):
                self.note(target, "mark", "blocked", "not a thread of the bug-reports forum")
                continue
            evidence, why = item.get("proof"), ""
            if evidence and evidence.get("kind") == "user_confirmed":
                evidence = {**evidence, "target": target}  # a confirmation in another thread proves nothing here
            if mark == "done" and not proof(evidence, self.col, self.col["targets"][target]["cusa"]):
                mark, why = "in_progress", "done without proof"
            todo[target] = {"mark": mark, "why": why, "tries": 0}
        if not self.dry:
            self.save()
        return todo

    def marks(self, todo: dict[str, dict]) -> None:
        changed = 0
        for target, entry in list(todo.items()):
            if changed >= self.settings.max_marks:
                self.note(target, "mark", "waits", "MAX_MARKS reached")
                continue
            self.gate()
            try:
                changed += self._set_mark(target, entry["mark"], entry["why"])
            except (intake.DiscordError, KeyError, TypeError) as err:
                entry["tries"] += 1
                given_up = entry["tries"] >= MAX_TRIES
                if given_up:
                    del todo[target]
                self.save()
                self.note(target, "mark", "failed", (str(err) if isinstance(err, intake.DiscordError) else "bad data")
                          + (", given up" if given_up else ", tried again on the next run"))
                self.failed()
                continue
            del todo[target]
            if not self.dry:
                self.save()

    def _set_mark(self, target: str, mark: str, why: str) -> int:
        tid = target.split(":")[1]
        starter = self.client.get(f"/channels/{tid}/messages/{tid}")
        have = {r["emoji"]["name"] for r in starter.get("reactions", []) if r.get("me")}
        if MARKS[mark] in have:
            return 0
        if mark == "in_progress" and have & {intake.REACTION_DONE, intake.REACTION_NOT_BUG}:
            self.note(target, "mark", "skipped", "the thread has a final mark already")
            return 0
        if self.dry:
            self.note(target, "mark", "would set", f"{mark}{f', {why}' if why else ''}")
            return 1
        self.client.put(intake.reaction_path(tid, MARKS[mark]))
        if mark == "done" and intake.REACTION_IN_PROGRESS in have:
            self.client.delete(intake.reaction_path(tid, intake.REACTION_IN_PROGRESS))
        self.note(target, "mark", "set", f"{mark}{f', {why}' if why else ''}")
        return 1

    # --- issues without an answer --------------------------------------------------------------------------------

    def closes(self, unclear: set[str]) -> None:
        """The 14 day rule. Claude has no part in it: candidates come from labels and dates."""
        closed = 0
        for number in self.col["close"]:
            target = f"issue:{number}"
            if closed >= self.settings.max_closes:
                self.note(target, "close", "skipped", "MAX_CLOSES reached")
                continue
            if target in unclear:
                continue
            try:
                reason = self.close_refusal(self.gh.view_issue(number))
            except (intake.IntakeError, KeyError, TypeError, ValueError) as err:
                self.note(target, "close", "failed", type(err).__name__)
                continue
            if reason:
                self.note(target, "close", "skipped", reason)
                continue
            closed += 1
            if self.dry:
                self.note(target, "close", "would close", text=CLOSE_TEXT)
                continue
            key = f"close:{number}:{self.col['run']}"
            error = self.send(key, target, CLOSE_TEXT,
                              lambda n=number, k=key: self.gh.add_comment(n, f"{CLOSE_TEXT}\n\n{marker(k)}"))
            if not error:
                try:
                    self._finish_close(key)
                except (intake.GhError, KeyError, TypeError) as err:
                    error = f"commented but not closed, the next run closes it ({type(err).__name__})"
            self.note(target, "close", "failed" if error else "closed", error or "")
            if error:
                self.failed()

    def close_refusal(self, issue: dict) -> str | None:
        labels = {lb["name"].lower() for lb in issue["labels"]}
        comments = issue["comments"]
        if issue["state"] != "OPEN":
            return "not open"
        if not labels & set(WAIT_LABELS):
            return "no waiting label"
        if labels & KEEP_OPEN_LABELS:
            return "a label keeps it open"
        if issue["author"]["login"].casefold() in self.settings.maintainer_logins:
            return "our own issue"
        if not comments or not issue_is_ours(comments[-1], self.settings):
            return "the last comment is not ours"
        body = comments[-1].get("body") or ""
        if "vcfg-daily:close:" in body:
            return "closed once and reopened"
        if not any(e.get("asks") and marker(k) in body for k, e in self.outbox.items()):
            return "our last comment is not a question of this tool"
        if self.now - intake.parse_ts(comments[-1]["createdAt"]) < CLOSE_AFTER:
            return "asked less than 14 days ago"
        return None


def post_run(run: Path, settings: Settings, state: dict, *, client, gh, dry_run: bool, log,
             now: datetime | None = None) -> list[dict]:
    """Post the output of one run. The result list is saved in the run folder, also after an early stop."""
    collection = read_json(run / "collection.json")
    replies = read_json(run / "output" / "replies.json")
    marks = read_json(run / "output" / "marks.json")
    if collection is None or replies is None or marks is None:
        raise TriageError("the run is not complete: collection.json, replies.json or marks.json is missing")
    replies = _items(replies, "replies", {"target": (str,), "text": (str,), "asks": (bool, type(None))})
    marks = _items(marks, "marks", {"target": (str,), "mark": (str,), "proof": (dict, type(None))})
    poster = Poster(settings, state, collection, client=client, gh=gh, dry_run=dry_run, log=log, now=now)
    try:
        poster.gate()
        unclear = set() if dry_run else poster.reconcile()
        todo = poster.queue_marks(marks)
        poster.answered()
        poster.replies(replies, unclear)
        poster.marks(todo)
        poster.closes(unclear)
    except Stop as stop:
        poster.note("all", "stop", "stopped", str(stop))
    finally:
        write_json(run / "post_result.json", {"dry_run": dry_run, "results": poster.results})
    if not dry_run:
        for key in [k for k, e in poster.outbox.items() if e["status"] == "sent"][:-KEEP_OUTBOX]:
            del poster.outbox[key]
        poster.save()
    return poster.results
