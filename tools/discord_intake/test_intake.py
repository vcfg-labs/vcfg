import io
import json
import re
import subprocess
import sys
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import intake

FORUM = "111"
GUILD = "222"
CFG = intake.Config("tok-secret", FORUM, GUILD, "o/r")


def sf(days_ago: float, seq: int = 0) -> str:
    ms = int((datetime.now(UTC) - timedelta(days=days_ago)).timestamp() * 1000)
    return str(((ms - intake.DISCORD_EPOCH_MS) << 22) + seq)


class FakeDiscord:
    def __init__(self, active=None, archived=None, messages=None, tags=None):
        self.active = active or []
        self.archived = archived or []
        self.messages = messages or {}
        self.tags = tags or []
        self.posts = []

    def get(self, path, params=None):
        if path == f"/guilds/{GUILD}/threads/active":
            return {"threads": self.active}
        if path == f"/channels/{FORUM}/threads/archived/public":
            return {"threads": self.archived, "has_more": False}
        if path == f"/channels/{FORUM}":
            return {"available_tags": self.tags}
        tid = path.split("/")[2]
        after = int(params["after"])
        # Discord returns newest first.
        return sorted((m for m in self.messages.get(tid, []) if int(m["id"]) > after),
                      key=lambda m: -int(m["id"]))

    def post(self, path, body):
        self.posts.append((path, body))
        return {}


class FakeGh:
    def __init__(self, labels=(), marker=None):
        self.labels = set(labels)
        self.marker = marker
        self.calls = []

    def list_labels(self):
        return set(self.labels)

    def create_label(self, name):
        self.calls.append(("label", name))

    def find_by_marker(self, thread_id):
        return self.marker

    def create_issue(self, title, body, labels):
        self.calls.append(("issue", title, body, labels))
        return 7, "https://github.com/o/r/issues/7"

    def comment(self, issue, body):
        self.calls.append(("comment", issue, body))

    def has_marker(self, issue, thread_id):
        return thread_id in getattr(self, "marked", ())


def thread(tid, name="Crash CUSA12345 on v2.36", tags=()):
    return {"id": tid, "name": name, "parent_id": FORUM, "applied_tags": list(tags)}


def msg(mid, content, bot=False, atts=(), mtype=0):
    return {"id": mid, "content": content, "type": mtype, "author": {"id": "999", "username": "alice", "bot": bot},
            "timestamp": "2026-12-01T10:00:00+00:00", "attachments": [{"url": u} for u in atts]}


def run(discord, gh, tmp_path, **kw):
    state_path = tmp_path / "state.json"
    state = intake.load_state(state_path)
    kw.setdefault("apply", True)
    kw.setdefault("ack", False)
    kw.setdefault("since_days", 30)
    return intake.sync(CFG, discord, gh, state, state_path, **kw), state_path


def test_mentions_neutralized():
    out = intake.neutralize_mentions("hi <@123> <@!4> <@&5> @everyone @here ok")
    assert "<@" not in out and "@everyone" not in out and "@here" not in out
    assert out.endswith("ok")


def test_detect():
    cusa, ver = intake.detect("CUSA03173 and CUSA00001, on v2.36 then 2.37-beta16; fw 5.05")
    assert cusa == ["CUSA00001", "CUSA03173"]
    assert ver == ["v2.36", "2.37-beta16"]


def test_issue_body_has_no_author_and_marker():
    starter = msg("10", "boom <@999> see", atts=["https://cdn/x.png"])
    body = intake.build_issue_body(CFG, thread("10"), starter, intake.detect("Crash CUSA12345 on v2.36\nboom"))
    assert "alice" not in body and "999" not in body
    assert "CUSA12345" in body and "v2.36" in body
    assert f"https://discord.com/channels/{GUILD}/10" in body
    assert "- https://cdn/x.png" in body
    assert body.rstrip().endswith("<!-- discord-thread:10 -->")


def test_create_issue_comments_and_state(tmp_path):
    tid = sf(1)
    mids = [str(int(tid) + i) for i in (0, 1, 2, 3)]
    discord = FakeDiscord(
        active=[thread(tid, tags=["t1"])],
        messages={tid: [msg(mids[0], "start"), msg(mids[1], "reply"), msg(mids[2], "bot", bot=True),
                        msg(mids[3], "sys", mtype=7)]},
        tags=[{"id": "t1", "name": "Crash"}])
    gh = FakeGh(labels=["source:discord"])
    summary, state_path = run(discord, gh, tmp_path, ack=True)
    issue_call = next(c for c in gh.calls if c[0] == "issue")
    assert issue_call[1] == f"[Discord] CUSA12345 Crash ({tid})"
    assert issue_call[3] == ["source:discord", "needs-triage", "crash"]
    assert ("label", "needs-triage") in gh.calls and ("label", "crash") in gh.calls
    assert ("label", "discord") not in gh.calls
    comments = [c for c in gh.calls if c[0] == "comment"]
    assert len(comments) == 1 and comments[0][1] == 7 and "reply" in comments[0][2]
    assert "alice" not in comments[0][2]
    assert discord.posts == [(f"/channels/{tid}/messages", {
        "content": "Report registered as issue #7. Thanks!", "allowed_mentions": {"parse": []}})]
    saved = json.loads(state_path.read_text())
    assert saved[tid] == {"issue": 7, "last_message_id": mids[3]}
    assert summary["created"][0]["issue"] == 7

    # Second run: no duplicates, only new messages.
    discord.messages[tid].append(msg(str(int(tid) + 9), "later"))
    gh2 = FakeGh()
    run(discord, gh2, tmp_path)
    assert [c[0] for c in gh2.calls] == ["comment"] and "later" in gh2.calls[0][2]


def test_dry_run_touches_nothing(tmp_path):
    tid = sf(1)
    discord = FakeDiscord(active=[thread(tid)], messages={tid: [msg(tid, "start"), msg(str(int(tid) + 1), "r")]})
    gh = FakeGh()
    summary, state_path = run(discord, gh, tmp_path, apply=False, ack=True)
    assert gh.calls == []
    assert discord.posts == []
    assert not state_path.exists()
    assert summary["dry_run"] and len(summary["created"]) == 1 and len(summary["comments"]) == 1
    assert summary["created"][0]["issue"] is None


def test_marker_adopts_existing_issue(tmp_path):
    tid = sf(1)
    discord = FakeDiscord(active=[thread(tid)], messages={tid: [msg(tid, "start"), msg(str(int(tid) + 1), "r")]})
    gh = FakeGh(marker=42)
    summary, state_path = run(discord, gh, tmp_path)
    assert gh.calls == []
    assert json.loads(state_path.read_text())[tid]["issue"] == 42
    assert summary["adopted"] == [{"thread_id": tid, "issue": 42}]


def test_since_days_and_forum_filter(tmp_path):
    old, new = sf(40), sf(1)
    other = thread(sf(1, 5))
    other["parent_id"] = "999"
    discord = FakeDiscord(active=[thread(new), other], archived=[thread(old)],
                          messages={new: [msg(new, "x")], old: [msg(old, "y")]})
    gh = FakeGh(labels=["source:discord", "needs-triage"])
    summary, _ = run(discord, gh, tmp_path)
    assert [c["thread_id"] for c in summary["created"]] == [new]


def test_title_neutral_no_thread_name(tmp_path):
    tid = sf(1)
    discord = FakeDiscord(active=[thread(tid, name="secret name " + "x" * 300)], messages={tid: [msg(tid, "s")]})
    gh = FakeGh(labels=["source:discord", "needs-triage"])
    run(discord, gh, tmp_path)
    assert gh.calls[0][1] == f"[Discord] no-CUSA report ({tid})"
    assert "### Thread title" in gh.calls[0][2] and "secret name" in gh.calls[0][2]


def test_make_title():
    assert intake.make_title(["CUSA00001", "CUSA00002"], ["New", "Overlay", "Crash"], "5") == \
        "[Discord] CUSA00001,CUSA00002 Overlay (5)"
    assert intake.make_title([], ["New"], "5") == "[Discord] no-CUSA report (5)"


def test_scrub_helper_attribution():
    src = "Automatically collected from [this message in #general](https://discord.com/channels/222/3/4) by Bob.\nrest by me."
    out = intake.scrub(src, GUILD)
    assert out.startswith("Automatically collected from [this message in #general](https://discord.com/channels/222/3/4).")
    assert "Bob" not in out and out.endswith("rest by me.")
    assert intake.scrub("thanks by Bob.") == "thanks by Bob."


def test_scrub_helper_attribution_dotted_and_unterminated():
    head = "Automatically collected from [msg](https://discord.com/channels/222/3/4)"
    out = intake.scrub(f"{head} by john.doe. Next sentence.")
    assert "john" not in out and "doe" not in out and out.endswith(". Next sentence.")
    out = intake.scrub(f"{head} by Bob Smith\nrest")
    assert "Bob" not in out and "Smith" not in out and out.endswith("\nrest")
    assert "john" not in intake.scrub(f"{head} by john.doe")


def test_scrub_ids_and_ips():
    out = intake.scrub("Console ID: 0123456789abcdef0123 psn a1b2c3d4 network id 123456 on 192.168.1.20 and 10.0.0.1")
    assert out.count("[redacted-id]") == 3 and out.count("[redacted-ip]") == 2
    assert "192.168" not in out and "0123456789" not in out
    long_run = "deadbeefdeadbeef12"
    assert intake.scrub(f"x {long_run}") == "x [redacted-id]"
    link = "https://discord.com/channels/222/1234567890123456789/1234567890123456780"
    assert intake.scrub(f"see {link} and {long_run}", GUILD) == f"see {link} and [redacted-id]"
    keep = "CUSA03173 v2.36.1 2.37-beta16 fw 5.05 id of the thing"
    assert intake.scrub(keep) == keep


def test_scrub_keyword_filler_and_hash():
    assert intake.scrub("network id is #95e0a4, console x") == "network id is #[redacted-id], console x"
    assert intake.scrub("my console id: a1b2c3d4") == "my console id: [redacted-id]"
    keep = "Cusa 57220 patch 1.07 (a1b2c3)"
    assert intake.scrub(keep) == keep


def test_scrub_bare_at():
    out = intake.scrub("ping @octocat and <@123> @everyone a@b.com")
    assert "@octocat" not in out and "@\u200boctocat" in out
    assert "<@" not in out and "@everyone" not in out and "a@b.com" in out


def test_label_mapping(tmp_path):
    tid = sf(1)
    discord = FakeDiscord(
        active=[thread(tid, tags=["a", "b", "c", "d"])], messages={tid: [msg(tid, "s")]},
        tags=[{"id": "a", "name": "Visual artifacts"}, {"id": "b", "name": "Needs log"},
              {"id": "c", "name": "Confirmed"}, {"id": "d", "name": "Launcher"}])
    gh = FakeGh()
    run(discord, gh, tmp_path)
    issue_call = next(c for c in gh.calls if c[0] == "issue")
    assert issue_call[3] == ["source:discord", "needs-triage", "visual-artifacts", "launcher"]
    assert issue_call[1] == f"[Discord] CUSA12345 Visual artifacts ({tid})"


def test_read_first_skipped(tmp_path):
    tid = sf(1)
    discord = FakeDiscord(active=[thread(tid, tags=["r"])], messages={tid: [msg(tid, "s")]},
                          tags=[{"id": "r", "name": "Read first"}])
    gh = FakeGh()
    summary, _ = run(discord, gh, tmp_path)
    assert gh.calls == [] and summary["created"] == []


def test_skip_flow(tmp_path):
    tid, other = sf(1), sf(1, 5)
    discord = FakeDiscord(active=[thread(tid), thread(other)],
                          messages={tid: [msg(tid, "s"), msg(str(int(tid) + 1), "r")], other: [msg(other, "o")]})
    state_path = tmp_path / "state.json"
    state = intake.load_state(state_path)
    # dry-run: nothing written, but skip honoured in memory
    done = intake.apply_skips(state, state_path, {tid: "false positive"}, apply=False)
    assert done == [{"thread_id": tid, "reason": "false positive"}] and not state_path.exists()
    gh = FakeGh()
    summary = intake.sync(CFG, discord, gh, state, state_path, apply=False, ack=False, since_days=30)
    assert [c["thread_id"] for c in summary["created"]] == [other]
    # apply: persisted, no issue, replies ignored
    intake.apply_skips(state, state_path, {tid: "false positive"}, apply=True)
    assert json.loads(state_path.read_text())[tid] == {"skipped": "false positive", "status": "not_bug"}
    gh2 = FakeGh()
    state2 = intake.load_state(state_path)
    intake.sync(CFG, discord, gh2, state2, state_path, apply=True, ack=False, since_days=30)
    assert [c[0] for c in gh2.calls if c[0] in ("issue", "comment")] == ["issue"]
    assert state2[tid] == {"skipped": "false positive", "status": "not_bug"}
    # existing issue is never overwritten
    assert intake.apply_skips(state2, state_path, {other: "x"}, apply=True) == []


def test_skip_file(tmp_path):
    f = tmp_path / "skip.json"
    f.write_text('{"1": "a", "2": "b"}')
    assert intake.load_skip_file(f) == {"1": "a", "2": "b"}
    f.write_text("[1]")
    with pytest.raises(intake.ConfigError):
        intake.load_skip_file(f)


def test_candidates(tmp_path):
    tid, done = sf(1), sf(1, 5)
    discord = FakeDiscord(
        active=[thread(tid, name="Crash CUSA12345 v2.36", tags=["t"]), thread(done)],
        messages={tid: [msg(tid, "boom 192.168.0.1 " + "y" * 700), msg(str(int(tid) + 1), "r1"),
                        msg(str(int(tid) + 2), "bot", bot=True)], done: [msg(done, "d")]},
        tags=[{"id": "t", "name": "Crash"}])
    state_path = tmp_path / "state.json"
    state = {done: {"issue": 3, "last_message_id": done}}
    cands: list = []
    intake.sync(CFG, discord, FakeGh(), state, state_path, apply=False, ack=False, since_days=30,
                candidates=cands)
    assert len(cands) == 1
    c = cands[0]
    assert c["thread_id"] == tid and c["tags"] == ["Crash"] and c["cusa"] == ["CUSA12345"]
    assert c["version"] == ["v2.36"] and c["reply_count"] == 1
    assert len(c["starter_scrubbed"]) == 600 and "192.168" not in c["starter_scrubbed"]
    assert c["title_scrubbed"] == "Crash CUSA12345 v2.36" and c["created"]


def test_message_pagination_oldest_first():
    tid = "5"
    discord = FakeDiscord(messages={tid: [msg(str(i), "m") for i in range(1, 251)]})
    out = intake.fetch_messages(discord, tid, "0")
    assert [m["id"] for m in out] == [str(i) for i in range(1, 251)]


def test_save_state_atomic(tmp_path):
    p = tmp_path / "sub" / "state.json"
    intake.save_state(p, {"1": {"issue": 1, "last_message_id": "2"}})
    assert json.loads(p.read_text())["1"]["issue"] == 1
    assert not p.with_suffix(".tmp").exists()
    assert p.stat().st_mode & 0o077 == 0


def test_config_requires_token(tmp_path):
    with pytest.raises(intake.ConfigError):
        intake.load_config({"DISCORD_FORUM_CHANNEL_ID": "1", "DISCORD_GUILD_ID": "2"}, tmp_path / "none")


def test_config_file_permissions(tmp_path):
    f = tmp_path / "env"
    f.write_text("DISCORD_BOT_TOKEN=abc\nDISCORD_FORUM_CHANNEL_ID=1\nDISCORD_GUILD_ID=2\n")
    f.chmod(0o644)
    with pytest.raises(intake.ConfigError, match="chmod 600"):
        intake.load_config({}, f)
    f.chmod(0o600)
    cfg = intake.load_config({"GH_REPO": "vcfg-labs/vcfg"}, f)
    assert (cfg.token, cfg.forum_id, cfg.guild_id, cfg.repo) == ("abc", "1", "2", "vcfg-labs/vcfg")
    assert intake.load_config({}, f).repo == "vcfg-labs/vcfg"


def test_config_refuses_other_repo(tmp_path):
    env = {"DISCORD_BOT_TOKEN": "abc", "DISCORD_FORUM_CHANNEL_ID": "1", "DISCORD_GUILD_ID": "2",
           "GH_REPO": "someone/else"}
    with pytest.raises(intake.IntakeError, match="refused"):
        intake.load_config(env, tmp_path / "none")


def test_config_repr_hides_token():
    assert "tok-secret" not in repr(CFG)


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, body=b"{}"):
    return urllib.error.HTTPError("https://discord.com/x", code, "err", {}, io.BytesIO(body))


def test_http_headers_and_429_retry(monkeypatch):
    seen, sleeps = [], []
    results = [http_error(429, b'{"retry_after": 1.5}'), FakeResp(b'{"ok": true}')]

    def fake_urlopen(req, timeout):
        seen.append(req)
        r = results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(intake.time, "sleep", sleeps.append)
    assert intake.DiscordClient("tok").get("/x", {"a": 1}) == {"ok": True}
    assert sleeps == [1.5]
    assert seen[0].get_header("Authorization") == "Bot tok"
    assert seen[0].get_header("User-agent") == intake.USER_AGENT
    assert seen[0].full_url.endswith("/x?a=1")


def test_http_long_rate_limit_and_error_no_secret(monkeypatch):
    def boom(code, body=b"{}"):
        def fake(req, timeout):
            raise http_error(code, body)
        return fake

    monkeypatch.setattr(intake.urllib.request, "urlopen", boom(429, b'{"retry_after": 99}'))
    with pytest.raises(intake.DiscordError, match="too long"):
        intake.DiscordClient("tok-secret").get("/x")
    monkeypatch.setattr(intake.urllib.request, "urlopen", boom(403))
    with pytest.raises(intake.DiscordError) as exc:
        intake.DiscordClient("tok-secret").get("/x")
    assert "403" in str(exc.value) and "tok-secret" not in str(exc.value)


def test_gh_create_issue_uses_arg_list_and_body_file(monkeypatch):
    captured = {}

    def fake_run(args, **kw):
        captured["args"] = args
        captured["body"] = Path(args[args.index("--body-file") + 1]).read_text()
        return subprocess.CompletedProcess(args, 0, stdout="https://github.com/o/r/issues/12\n", stderr="")

    monkeypatch.setattr(intake.subprocess, "run", fake_run)
    number, url = intake.Gh("o/r").create_issue("T; rm -rf /", "BODY", ["a", "b"])
    assert number == 12 and url.endswith("/12")
    assert captured["args"][:6] == ["gh", "issue", "create", "-R", "o/r", "--title"]
    assert "T; rm -rf /" in captured["args"] and captured["body"] == "BODY"
    assert captured["args"].count("--label") == 2


def test_gh_marker_search_verifies_body(monkeypatch):
    out = json.dumps([{"number": 3, "body": "other"}, {"number": 4, "body": "x <!-- discord-thread:77 -->"}])
    monkeypatch.setattr(intake.subprocess, "run",
                        lambda args, **kw: subprocess.CompletedProcess(args, 0, stdout=out, stderr=""))
    assert intake.Gh("o/r").find_by_marker("77") == 4
    assert intake.Gh("o/r").find_by_marker("78") is None


def test_gh_failure_raises(monkeypatch):
    monkeypatch.setattr(intake.subprocess, "run",
                        lambda args, **kw: subprocess.CompletedProcess(args, 1, stdout="", stderr="boom\nmore"))
    with pytest.raises(intake.GhError, match="boom"):
        intake.Gh("o/r").comment(1, "x")


def test_issue_body_truncation_keeps_marker():
    starter = msg("10", "x" * (intake.BODY_LIMIT + 5000))
    body = intake.build_issue_body(CFG, thread("10"), starter, ([], []))
    assert len(body) <= intake.BODY_LIMIT
    assert body.endswith("<!-- discord-thread:10 -->")


def test_gh_create_issue_oversized_body_keeps_marker(monkeypatch):
    captured = {}

    def fake_run(args, **kw):
        captured["body"] = Path(args[args.index("--body-file") + 1]).read_text()
        return subprocess.CompletedProcess(args, 0, stdout="https://github.com/o/r/issues/12\n", stderr="")

    monkeypatch.setattr(intake.subprocess, "run", fake_run)
    starter = msg("10", "x" * (intake.BODY_LIMIT * 2))
    body = intake.build_issue_body(CFG, thread("10"), starter, ([], []))
    intake.Gh("o/r").create_issue("T", body, [])
    assert captured["body"].endswith("<!-- discord-thread:10 -->")


def test_known_thread_synced_beyond_since_days(tmp_path):
    old = sf(100)
    discord = FakeDiscord(archived=[thread(old)],
                          messages={old: [msg(old, "s"), msg(str(int(old) + 1), "late reply")]})
    state_path = tmp_path / "state.json"
    state = {old: {"issue": 5, "last_message_id": old}}
    gh = FakeGh()
    summary = intake.sync(CFG, discord, gh, state, state_path, apply=True, ack=False, since_days=3)
    assert [c[:2] for c in gh.calls] == [("comment", 5)]
    assert summary["failed"] == []
    assert state[old]["last_message_id"] == str(int(old) + 1)


def test_known_thread_missing_from_listings_still_synced(tmp_path):
    old = sf(100)
    discord = FakeDiscord(messages={old: [msg(str(int(old) + 1), "late reply")]})
    gh = FakeGh()
    intake.sync(CFG, discord, gh, {old: {"issue": 5, "last_message_id": old}}, tmp_path / "s.json",
                apply=True, ack=False, since_days=3)
    assert len(gh.calls) == 1


def test_since_days_still_limits_new_threads(tmp_path):
    old = sf(100)
    discord = FakeDiscord(archived=[thread(old)], messages={old: [msg(old, "s")]})
    gh = FakeGh()
    summary, _ = run(discord, gh, tmp_path, since_days=3)
    assert summary["created"] == [] and gh.calls == []


class FailingGh(FakeGh):
    def __init__(self, bad):
        super().__init__(labels=["source:discord", "needs-triage"])
        self.bad = bad

    def create_issue(self, title, body, labels):
        if self.bad in title:
            raise intake.GhError("gh issue create failed: boom")
        return super().create_issue(title, body, labels)


def test_per_thread_failure_isolated(tmp_path, capsys):
    bad, good = sf(2), sf(1)
    discord = FakeDiscord(active=[thread(bad), thread(good)],
                          messages={bad: [msg(bad, "a")], good: [msg(good, "b")]})
    summary, state_path = run(discord, FailingGh(bad), tmp_path)
    assert [c["thread_id"] for c in summary["created"]] == [good]
    assert [f["thread_id"] for f in summary["failed"]] == [bad]
    assert bad in capsys.readouterr().err
    assert bad not in json.loads(state_path.read_text())


def test_main_exit_code_nonzero_on_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(intake, "load_config", lambda: CFG)
    monkeypatch.setattr(intake, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(intake, "sync", lambda *a, **k: {"dry_run": True, "created": [], "adopted": [],
                                                         "comments": [], "labels": [], "acks": [],
                                                         "failed": [{"thread_id": "1", "error": "x"}]})
    assert intake.main([]) == 1


def test_deleted_starter_not_promoted(tmp_path, capsys):
    tid = sf(1)
    reply = str(int(tid) + 1)
    discord = FakeDiscord(active=[thread(tid)], messages={tid: [msg(reply, "I am a reply")]})
    gh = FakeGh(labels=["source:discord", "needs-triage"])
    run(discord, gh, tmp_path)
    issue = next(c for c in gh.calls if c[0] == "issue")
    assert "(starter message deleted)" in issue[2]
    assert "I am a reply" not in issue[2]
    assert [c[0] for c in gh.calls].count("comment") == 1
    assert f"thread {tid}" in capsys.readouterr().err


def test_malformed_threads_response_raises(tmp_path):
    class Bad(FakeDiscord):
        def get(self, path, params=None):
            if path.endswith("/threads/active"):
                return {}
            return super().get(path, params)

    with pytest.raises(intake.DiscordError, match="threads"):
        intake.fetch_threads(Bad(), CFG, datetime.now(UTC))


def test_save_state_oserror_becomes_intake_error(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(intake.IntakeError, match="state file"):
        intake.save_state(blocker / "state.json", {})


def test_http_invalid_json(monkeypatch):
    monkeypatch.setattr(intake.urllib.request, "urlopen", lambda req, timeout: FakeResp(b"<html>"))
    with pytest.raises(intake.DiscordError, match="invalid JSON"):
        intake.DiscordClient("tok").get("/x")


def test_gh_empty_output_raises(monkeypatch):
    monkeypatch.setattr(intake.subprocess, "run",
                        lambda args, **kw: subprocess.CompletedProcess(args, 0, stdout="\n", stderr=""))
    with pytest.raises(intake.GhError):
        intake.Gh("o/r").create_issue("T", "B", [])


def test_skip_on_existing_issue_prints_notice(tmp_path, capsys):
    state = {"5": {"issue": 9, "last_message_id": "5"}}
    assert intake.apply_skips(state, tmp_path / "s.json", {"5": "x"}, apply=True) == []
    assert "#9" in capsys.readouterr().err


class FakeReactClient:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail or {}

    def _do(self, method, path):
        self.calls.append((method, path))
        if path in self.fail:
            raise self.fail[path]

    def put(self, path):
        self._do("PUT", path)

    def delete(self, path):
        self._do("DELETE", path)


class ReactGh:
    def __init__(self, states):
        self.states = states

    def issue_states(self, numbers):
        if isinstance(self.states, Exception):
            raise self.states
        return self.states


def react_path(tid, emoji):
    return f"/channels/{tid}/messages/{tid}/reactions/{emoji}/@me"


WRENCH, CHECK, BUBBLE = "%F0%9F%9B%A0%EF%B8%8F", "%E2%9C%85", "%F0%9F%92%AC"


def test_desired_reaction_mapping():
    states = {1: "OPEN", 2: "CLOSED"}
    assert intake.desired_reaction({"issue": 1}, states) == intake.REACTION_IN_PROGRESS
    assert intake.desired_reaction({"issue": 2}, states) == intake.REACTION_DONE
    assert intake.desired_reaction({"skipped": "x", "status": "done"}, states) == intake.REACTION_DONE
    assert intake.desired_reaction({"skipped": "x", "status": "not_bug"}, states) == intake.REACTION_NOT_BUG
    assert intake.desired_reaction({"skipped": "x"}, states) == intake.REACTION_NOT_BUG
    with pytest.raises(intake.IntakeError):
        intake.desired_reaction({"skipped": "x", "status": "weird"}, states)
    with pytest.raises(intake.IntakeError):
        intake.desired_reaction({"issue": 3}, states)


def test_reaction_emoji_values():
    assert intake.REACTION_IN_PROGRESS == "\U0001F6E0\uFE0F"
    assert intake.reaction_path("5", intake.REACTION_IN_PROGRESS) == react_path("5", WRENCH)


def test_reaction_swap_and_noop(tmp_path):
    state_path = tmp_path / "state.json"
    state = {"10": {"issue": 1, "last_message_id": "10", "reaction": intake.REACTION_IN_PROGRESS},
             "20": {"issue": 2, "last_message_id": "20", "reaction": intake.REACTION_DONE},
             "30": {"skipped": "q"}}
    client = FakeReactClient()
    out = intake.sync_reactions(client, ReactGh({1: "CLOSED", 2: "CLOSED"}), state, state_path, apply=True)
    assert client.calls == [("DELETE", react_path("10", WRENCH)), ("PUT", react_path("10", CHECK)),
                            ("PUT", react_path("30", BUBBLE))]
    assert out["failed"] == []
    saved = json.loads(state_path.read_text())
    assert saved["10"]["reaction"] == intake.REACTION_DONE
    assert saved["30"]["reaction"] == intake.REACTION_NOT_BUG
    assert saved["20"]["reaction"] == intake.REACTION_DONE


def test_reaction_dry_run_no_calls(tmp_path, capsys):
    state_path = tmp_path / "state.json"
    state = {"10": {"issue": 1, "last_message_id": "10", "reaction": intake.REACTION_IN_PROGRESS}}
    client = FakeReactClient()
    out = intake.sync_reactions(client, ReactGh({1: "CLOSED"}), state, state_path, apply=False)
    assert client.calls == [] and not state_path.exists()
    assert out["reactions"] == [{"thread_id": "10", "remove": intake.REACTION_IN_PROGRESS,
                                 "add": intake.REACTION_DONE}]
    assert state["10"]["reaction"] == intake.REACTION_IN_PROGRESS
    intake.print_summary({"dry_run": True, "created": [], "adopted": [], "comments": [], "labels": [],
                          "acks": [], "failed": [], **out})
    printed = capsys.readouterr().out
    assert "reaction delete: thread 10" in printed and "reaction add: thread 10" in printed


def test_reaction_missing_message_and_archived_do_not_fail(tmp_path, capsys):
    state = {"10": {"skipped": "q"}, "20": {"skipped": "q"}, "30": {"skipped": "q"}}
    fail = {react_path("10", BUBBLE): intake.DiscordError("x", 404),
            react_path("20", BUBBLE): intake.DiscordError("x", 400, intake.DISCORD_ARCHIVED_THREAD),
            react_path("30", BUBBLE): intake.DiscordError("x", 500),
            react_path("40", BUBBLE): intake.DiscordError("x", 403, 50013),
            react_path("50", BUBBLE): intake.DiscordError("x", 403, intake.DISCORD_ARCHIVED_THREAD)}
    state.update({"40": {"skipped": "q"}, "50": {"skipped": "q"}})
    out = intake.sync_reactions(FakeReactClient(fail), ReactGh({}), state, tmp_path / "s.json", apply=True)
    assert [f["thread_id"] for f in out["failed"]] == ["30", "40"]
    err = capsys.readouterr().err
    assert "thread 10" in err and "thread 20" in err and "thread 50" in err and "archived" in err
    assert "reaction" not in state["10"] and "reaction" not in state["20"]


def test_skip_status_stored(tmp_path):
    state_path = tmp_path / "state.json"
    state: dict = {}
    intake.apply_skips(state, state_path, {"5": "fixed already"}, apply=True, status="done")
    assert json.loads(state_path.read_text())["5"] == {"skipped": "fixed already", "status": "done"}


def test_http_empty_body_returns_none(monkeypatch):
    monkeypatch.setattr(intake.urllib.request, "urlopen", lambda req, timeout: FakeResp(b""))
    assert intake.DiscordClient("tok").put("/x") is None


def test_gh_issue_states_single_call(monkeypatch):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, '[{"number": 1, "state": "OPEN"}, {"number": 2, "state": "CLOSED"}]', "")

    monkeypatch.setattr(intake.subprocess, "run", fake_run)
    assert intake.Gh("o/r").issue_states([1, 2]) == {1: "OPEN", 2: "CLOSED"}
    assert len(calls) == 1 and "source:discord" not in calls[0] and "number,state" in calls[0]


def test_gh_issue_states_view_fallback(monkeypatch):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        if "list" in cmd:
            return subprocess.CompletedProcess(cmd, 0, '[{"number": 1, "state": "OPEN"}]', "")
        if "2" in cmd:
            return subprocess.CompletedProcess(cmd, 0, '{"state": "CLOSED"}', "")
        return subprocess.CompletedProcess(cmd, 1, "", "not found")

    monkeypatch.setattr(intake.subprocess, "run", fake_run)
    assert intake.Gh("o/r").issue_states([1, 2, 3]) == {1: "OPEN", 2: "CLOSED"}
    assert [c[3] for c in calls if "view" in c] == ["2", "3"]


def test_reskip_keeps_reaction(tmp_path):
    state = {"5": {"skipped": "a", "status": "not_bug", "reaction": intake.REACTION_NOT_BUG}}
    intake.apply_skips(state, tmp_path / "s.json", {"5": "b"}, apply=True, status="done")
    assert state["5"] == {"skipped": "b", "status": "done", "reaction": intake.REACTION_NOT_BUG}


def test_gh_failure_in_reactions_fails_only_issue_threads(tmp_path):
    state = {"10": {"issue": 1, "last_message_id": "10"}, "30": {"skipped": "q"}}
    client = FakeReactClient()
    gh = ReactGh(intake.GhError("gh issue list failed: boom"))
    out = intake.sync_reactions(client, gh, state, tmp_path / "s.json", apply=True)
    assert [f["thread_id"] for f in out["failed"]] == ["10"]
    assert "boom" in out["failed"][0]["error"]
    assert client.calls == [("PUT", react_path("30", BUBBLE))]


def test_skip_rejects_non_digit_thread_ids(tmp_path):
    state: dict = {}
    for bad in ("abc", "12x", "", "-1"):
        with pytest.raises(intake.IntakeError):
            intake.apply_skips(state, tmp_path / "s.json", {"1": "ok", bad: "x"}, apply=True)
    assert state == {} and not (tmp_path / "s.json").exists()


def write_links(tmp_path, data):
    path = tmp_path / "links.json"
    path.write_text(json.dumps(data))
    return path


@pytest.mark.parametrize("data, text", [
    ({"abc": 5}, "digits only"),
    ({"10": 0}, "positive"),
    ({"10": -3}, "positive"),
    ({"10": True}, "invalid link target"),
    ({"10": "x1"}, "digits only"),
    ({"10": 1.5}, "invalid link target"),
    ({"10": "11", "11": 5}, "itself in the link file"),
    ({"10": "10"}, "itself in the link file"),
    ([1], "JSON object"),
])
def test_link_file_validation(tmp_path, data, text):
    with pytest.raises(intake.IntakeError, match=text):
        intake.load_link_file(write_links(tmp_path, data))


def test_link_file_valid(tmp_path):
    data = {"10": 5, "11": "20"}
    assert intake.load_link_file(write_links(tmp_path, data)) == data


def test_link_file_unreadable(tmp_path):
    with pytest.raises(intake.ConfigError):
        intake.load_link_file(tmp_path / "missing.json")


def test_linked_thread_not_created_and_comments_on_issue(tmp_path):
    tid = sf(1)
    mids = [str(int(tid) + i) for i in (1, 2)]
    discord = FakeDiscord(active=[thread(tid, name="Dup <@5> report")],
                          messages={tid: [msg(tid, "start CUSA12345"), msg(mids[0], "reply one"),
                                          msg(mids[1], "bot", bot=True)]})
    gh = FakeGh()
    summary, state_path = run(discord, gh, tmp_path, links={tid: 33})
    assert not any(c[0] == "issue" for c in gh.calls)
    comments = [c for c in gh.calls if c[0] == "comment"]
    assert len(comments) == 2 and all(c[1] == 33 for c in comments)
    body = comments[0][2]
    assert body.startswith("### Linked Discord thread")
    assert "start CUSA12345" in body and "reply one" not in body and "alice" not in body
    assert "<@5>" not in body
    assert "reply one" in comments[1][2] and "discord-thread" not in comments[1][2]
    assert body.rstrip().endswith(f"<!-- discord-thread:{tid} -->")
    assert json.loads(state_path.read_text())[tid] == {"issue": 33, "last_message_id": mids[1]}
    assert summary["links"][0]["posted"] and not summary["failed"]

    # Now a known thread: only new replies are synced.
    discord.messages[tid].append(msg(str(int(tid) + 9), "later"))
    gh2 = FakeGh()
    run(discord, gh2, tmp_path, links={tid: 33})
    assert [c[:2] for c in gh2.calls] == [("comment", 33)]
    assert "later" in gh2.calls[0][2]


def test_linked_thread_excluded_when_discovered_by_since_days(tmp_path):
    primary, dup = sf(2), sf(1)
    discord = FakeDiscord(active=[thread(primary), thread(dup)],
                          messages={primary: [msg(primary, "a")], dup: [msg(dup, "b")]})
    gh = FakeGh(labels=["source:discord", "needs-triage"])
    summary, _ = run(discord, gh, tmp_path, links={dup: primary})
    assert [c["thread_id"] for c in summary["created"]] == [primary]
    assert len([c for c in gh.calls if c[0] == "issue"]) == 1


def test_link_to_primary_created_same_run(tmp_path):
    primary, dup = sf(2), sf(1)
    discord = FakeDiscord(active=[thread(primary), thread(dup)],
                          messages={primary: [msg(primary, "a")], dup: [msg(dup, "b")]})
    gh = FakeGh(labels=["source:discord", "needs-triage"])
    summary, state_path = run(discord, gh, tmp_path, links={dup: primary})
    comments = [c for c in gh.calls if c[0] == "comment"]
    assert len(comments) == 1 and comments[0][1] == 7
    saved = json.loads(state_path.read_text())
    assert saved[dup]["issue"] == 7
    assert summary["links"][0]["primary"] == primary


def test_link_primary_from_state(tmp_path):
    primary, dup = sf(3), sf(1)
    (tmp_path / "state.json").write_text(json.dumps({primary: {"issue": 12, "last_message_id": primary}}))
    discord = FakeDiscord(active=[thread(dup)], messages={primary: [], dup: [msg(dup, "b")]})
    gh = FakeGh()
    run(discord, gh, tmp_path, links={dup: primary})
    assert [c[:2] for c in gh.calls] == [("comment", 12)]


def test_link_missing_primary_fails_only_that_thread(tmp_path, capsys):
    dup, other = sf(2), sf(1)
    discord = FakeDiscord(active=[thread(dup), thread(other)],
                          messages={dup: [msg(dup, "b")], other: [msg(other, "c")]})
    gh = FakeGh(labels=["source:discord", "needs-triage"])
    summary, state_path = run(discord, gh, tmp_path, links={dup: "999"})
    assert [f["thread_id"] for f in summary["failed"]] == [dup]
    assert [c["thread_id"] for c in summary["created"]] == [other]
    assert not any(c[0] == "comment" for c in gh.calls)
    assert dup not in json.loads(state_path.read_text())
    assert "primary thread 999 has no issue" in capsys.readouterr().err


def test_link_dedupe_by_marker_records_state_only(tmp_path):
    tid = sf(1)
    discord = FakeDiscord(active=[thread(tid)], messages={tid: [msg(tid, "s"), msg(str(int(tid) + 1), "r")]})
    gh = FakeGh()
    gh.marked = {tid}
    summary, state_path = run(discord, gh, tmp_path, links={tid: 33})
    assert [(c[0], c[1]) for c in gh.calls] == [("comment", 33)]
    assert "discord-thread" not in gh.calls[0][2] and "r" in gh.calls[0][2]
    assert json.loads(state_path.read_text())[tid] == {"issue": 33, "last_message_id": str(int(tid) + 1)}
    assert summary["links"][0]["posted"] is False


def test_link_tracked_with_other_issue_fails(tmp_path):
    tid = sf(1)
    (tmp_path / "state.json").write_text(json.dumps({tid: {"issue": 5, "last_message_id": tid}}))
    discord = FakeDiscord(active=[thread(tid)], messages={tid: [msg(tid, "s")]})
    gh = FakeGh()
    summary, state_path = run(discord, gh, tmp_path, links={tid: 33})
    assert [f["thread_id"] for f in summary["failed"]] == [tid]
    assert "refusing to re-link" in summary["failed"][0]["error"]
    assert gh.calls == []
    assert json.loads(state_path.read_text())[tid]["issue"] == 5


def test_link_same_issue_already_tracked_is_noop(tmp_path):
    tid = sf(1)
    (tmp_path / "state.json").write_text(json.dumps({tid: {"issue": 33, "last_message_id": tid}}))
    discord = FakeDiscord(active=[thread(tid)], messages={tid: [msg(tid, "s")]})
    summary, _ = run(discord, FakeGh(), tmp_path, links={tid: 33})
    assert summary["failed"] == [] and summary["links"] == []


def test_link_dry_run_no_calls(tmp_path, capsys):
    primary, dup, dup2 = sf(3), sf(2), sf(1)
    discord = FakeDiscord(active=[thread(primary), thread(dup), thread(dup2)],
                          messages={primary: [msg(primary, "a")], dup: [msg(dup, "b")], dup2: [msg(dup2, "c")]})
    gh = FakeGh(labels=["source:discord", "needs-triage"])
    summary, state_path = run(discord, gh, tmp_path, apply=False, links={dup: primary, dup2: 33})
    assert gh.calls == [] and discord.posts == []
    assert not state_path.exists()
    assert [c["thread_id"] for c in summary["created"]] == [primary]
    assert [(l["thread_id"], l["issue"], l["primary"]) for l in summary["links"]] == [
        (dup, None, primary), (dup2, 33, None)]
    intake.print_summary(summary)
    out = capsys.readouterr().out
    assert f"link: thread {dup2} -> #33" in out
    assert f"link: thread {dup} -> thread {primary} (new issue)" in out


def test_link_reply_failure_resumes_from_last_posted(tmp_path):
    tid = sf(1)
    mids = [str(int(tid) + i) for i in (1, 2, 3)]
    discord = FakeDiscord(active=[thread(tid)], messages={
        tid: [msg(tid, "s"), msg(mids[0], "one"), msg(mids[1], "two"), msg(mids[2], "three")]})

    class FlakyGh(FakeGh):
        def comment(self, issue, body):
            if "two" in body:
                raise intake.GhError("boom")
            super().comment(issue, body)

    summary, state_path = run(discord, FlakyGh(), tmp_path, links={tid: 33})
    assert [f["thread_id"] for f in summary["failed"]] == [tid]
    assert json.loads(state_path.read_text())[tid] == {"issue": 33, "last_message_id": mids[0]}
    gh2 = FakeGh()
    run(discord, gh2, tmp_path, links={tid: 33})
    assert [("two" in c[2], "three" in c[2]) for c in gh2.calls] == [(True, False), (False, True)]


def test_link_long_starter_keeps_marker_and_replies_not_lost(tmp_path):
    tid = sf(1)
    rid = str(int(tid) + 1)
    discord = FakeDiscord(active=[thread(tid)], messages={tid: [msg(tid, "x " * intake.BODY_LIMIT), msg(rid, "reply")]})
    gh = FakeGh()
    run(discord, gh, tmp_path, links={tid: 33})
    assert gh.calls[0][2].rstrip().endswith(f"<!-- discord-thread:{tid} -->")
    assert len(gh.calls[0][2]) <= intake.BODY_LIMIT
    assert "reply" in gh.calls[1][2]


def test_scrub_neutralizes_html_comment_markers():
    out = intake.scrub("a <!-- discord-thread:10 --> b")
    assert "<!--" not in out and "-->" not in out
    assert intake.marker_for("10") not in out
    starter = msg("10", "<!-- discord-thread:77 -->")
    body = intake.build_issue_body(CFG, thread("10", name="<!-- discord-thread:78 -->"), starter, ([], []))
    assert intake.marker_for("77") not in body and intake.marker_for("78") not in body
    assert intake.marker_for("77") not in intake.build_comment_body(starter)


def test_gh_has_marker_checks_body_and_paginated_comments(monkeypatch):
    calls = []

    def fake_run(self, args):
        calls.append(args)
        if "--paginate" in args:
            return "\n".join(json.dumps(b) for b in ["y", "z <!-- discord-thread:10 -->"]) + "\n"
        return json.dumps({"body": "x <!-- discord-thread:5 -->"})

    monkeypatch.setattr(intake.Gh, "_run", fake_run)
    gh = intake.Gh("o/r")
    assert gh.has_marker(3, "10") is True
    assert gh.has_marker(3, "5") is True
    assert gh.has_marker(3, "11") is False
    assert any("--paginate" in c and "repos/o/r/issues/3/comments?per_page=100" in c for c in calls)


# --- #general mode ---

GEN = "333"
GCFG = intake.Config("tok-secret", FORUM, GUILD, "o/r", GEN)
GAMES = {"sampleracer": "CUSA00900", "demoquestpartii": "CUSA10249"}


def gmsg(mid, content, author="1", name="alice", ref=None, bot=False, files=()):
    m = {"id": mid, "content": content, "type": 19 if ref else 0,
         "author": {"id": author, "username": name, "global_name": name.title(), "bot": bot},
         "member": {"nick": name + "_nick"}, "timestamp": "2026-12-01T10:00:00+00:00",
         "attachments": [{"filename": f, "url": "https://cdn/" + f} for f in files]}
    if ref:
        m["message_reference"] = {"message_id": ref}
    return m


def at(minutes: float, seq: int = 0) -> str:
    """Snowflake `minutes` after a fixed base one day ago."""
    base = datetime.now(UTC) - timedelta(days=1)
    ms = int((base + timedelta(minutes=minutes)).timestamp() * 1000)
    return str(((ms - intake.DISCORD_EPOCH_MS) << 22) + seq)


class FakeGeneral:
    def __init__(self, messages, extra=None):
        self.messages = messages
        self.extra = extra or {}
        self.gets = []
        self.posts = []

    def get(self, path, params=None):
        self.gets.append((path, params))
        if path == f"/channels/{GEN}/messages":
            after = int(params["after"])
            page = sorted((m for m in self.messages if int(m["id"]) > after), key=lambda m: int(m["id"]))[:100]
            return sorted(page, key=lambda m: -int(m["id"]))
        mid = path.rsplit("/", 1)[1]
        if mid in self.extra:
            return self.extra[mid]
        raise intake.DiscordError("x", 404)

    def post(self, path, body):
        self.posts.append(path)

    def put(self, path):
        self.posts.append(path)


class GeneralGh(FakeGh):
    def __init__(self, open_issues=None, marker_issue=None, marked=()):
        super().__init__(labels=["source:discord-general", "needs-triage", "beta-regression"])
        self.open_issues = open_issues or {}
        self.marker_issue = marker_issue
        self.marked_issues = set(marked)
        self.reads = []

    def find_open_cusa_issue(self, cusa):
        self.reads.append(("open", cusa))
        return self.open_issues.get(cusa)

    def find_general_issue(self, msg_id):
        return self.marker_issue

    def issue_has_marker(self, issue, marker):
        return issue in self.marked_issues


def fake_claude(monkeypatch, results=None, stdout=None, calls=None):
    """results: {group_id: (category, games, summary)}; ids not listed default to chat."""
    def run(cmd, **kw):
        if calls is not None:
            calls.append((cmd, kw))
        if stdout is not None:
            return subprocess.CompletedProcess(cmd, 0, stdout, "")
        sent = json.loads(kw["input"][len(intake.CLASSIFY_PROMPT):])
        groups = []
        for g in sent:
            cat, games, summ = (results or {}).get(g["id"], ("chat", [], "Small talk."))
            groups.append({"id": g["id"], "category": cat, "games": games, "summary": summ})
        out = {"type": "result", "subtype": "success", "is_error": False, "result": "",
               "structured_output": {"groups": groups}}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(out), "")

    monkeypatch.setattr(intake.subprocess, "run", run)


def run_general(discord, gh, tmp_path, apply=True, games=GAMES, state=None, since_days=30):
    state_path = tmp_path / "state.json"
    if state is not None:
        state_path.write_text(json.dumps(state))
    st = intake.load_state(state_path)
    return intake.sync_general(GCFG, discord, gh, st, state_path, apply=apply, since_days=since_days,
                               model="sonnet", games=games), state_path


def test_general_grouping_reply_chain_and_bursts():
    a1, a2, b1, a3, c1, c2 = at(0), at(5), at(6), at(30), at(31), at(32)
    msgs = [gmsg(a1, "first"), gmsg(a2, "same author 5 min later"), gmsg(b1, "other", author="2", name="bob"),
            gmsg(a3, "after a 24 min gap", ref=None), gmsg(c1, "reply to first", author="3", name="carol", ref=a1),
            gmsg(c2, "bot", author="9", bot=True)]
    groups = intake.group_messages(msgs, lambda ref: None)
    assert [[m["id"] for m in g["messages"]] for g in groups] == [[a1, a2, c1], [b1], [a3]]
    assert [g["id"] for g in groups] == [a1, b1, a3]


def test_general_grouping_fetches_old_reply_context():
    old, new = at(-600), at(0)
    fetched = []

    def fetch(ref):
        fetched.append(ref)
        return gmsg(old, "old crash report", author="5", name="dave")

    groups = intake.group_messages([gmsg(new, "same here", ref=old, files=["log.txt"])], fetch)
    assert fetched == [old] and groups[0]["context"][0]["content"] == "old crash report"
    payload = intake.classification_input(groups)
    assert payload[0]["context"][0]["text"] == "old crash report"
    assert payload[0]["messages"][0]["attachments"] == ["log.txt"]
    assert "alice" not in json.dumps(payload) and "dave" not in json.dumps(payload)


def test_general_cursor_first_run_since_days_and_advance(tmp_path, monkeypatch):
    m1, m2 = at(0), at(60)
    discord = FakeGeneral([gmsg(m1, "hi"), gmsg(m2, "yo", author="2")])
    fake_claude(monkeypatch)
    summary, state_path = run_general(discord, GeneralGh(), tmp_path, since_days=2)
    first_after = int(discord.gets[0][1]["after"])
    expected = int(intake.snowflake_at(datetime.now(UTC) - timedelta(days=2)))
    assert abs(first_after - expected) < (5000 << 22)
    assert json.loads(state_path.read_text())["general"]["last_message_id"] == m2
    assert summary["counts"]["chat"] == 2
    # Next run starts from the cursor.
    discord.gets.clear()
    run_general(discord, GeneralGh(), tmp_path)
    assert discord.gets[0][1]["after"] == m2


def test_general_dry_run_calls_claude_but_writes_nothing(tmp_path, monkeypatch):
    m1 = at(0)
    discord = FakeGeneral([gmsg(m1, "Sample Racer crashes on boot")])
    calls = []
    fake_claude(monkeypatch, {m1: ("bug", ["Sample Racer"], "GAME1 crashes on boot.")}, calls=calls)
    gh = GeneralGh()
    summary, state_path = run_general(discord, gh, tmp_path, apply=False)
    assert len(calls) == 1 and gh.calls == [] and not state_path.exists() and discord.posts == []
    assert summary["dry_run"] and summary["groups"][0]["action"][0]["type"] == "create"
    assert summary["next_cursor"] == m1


def test_general_claude_invocation(monkeypatch):
    calls = []
    fake_claude(monkeypatch, calls=calls)
    g = {"id": "5", "messages": [gmsg("5", "x")], "context": []}
    intake.classify([g], "opus")
    cmd, kw = calls[0]
    assert cmd[:7] == ["claude", "-p", "--output-format", "json", "--model", "opus", "--tools"]
    assert json.loads(cmd[cmd.index("--json-schema") + 1]) == intake.CLASSIFY_SCHEMA
    assert kw["input"].startswith(intake.CLASSIFY_PROMPT)


def test_general_claude_batches_of_30(monkeypatch):
    calls = []
    fake_claude(monkeypatch, calls=calls)
    groups = [{"id": str(i), "messages": [gmsg(str(i), "x")], "context": []} for i in range(1, 62)]
    assert len(intake.classify(groups, "sonnet")) == 61
    assert len(calls) == 3


@pytest.mark.parametrize("stdout, text", [
    ("not json", "invalid JSON"),
    (json.dumps({"subtype": "success", "is_error": True, "result": "boom"}), "reported an error"),
    (json.dumps({"subtype": "success", "is_error": False}), "structured_output"),
    (json.dumps({"subtype": "success", "is_error": False, "structured_output": {"x": 1}}), "groups"),
    (json.dumps({"subtype": "success", "is_error": False, "structured_output": {"groups": []}}), "no result"),
    (json.dumps({"subtype": "success", "is_error": False, "structured_output": {"groups": [
        {"id": "5", "category": "rant", "games": [], "summary": "x"}]}}), "invalid category"),
    (json.dumps({"subtype": "success", "is_error": False, "structured_output": {"groups": [
        {"id": "5", "category": "bug", "games": [], "summary": "GAME1 breaks"}]}}), "GAME1"),
    (json.dumps({"subtype": "success", "is_error": False, "structured_output": {"groups": [
        {"id": "6", "category": "bug", "games": [], "summary": "x"}]}}), "unknown group id"),
])
def test_general_invalid_claude_output_raises(monkeypatch, stdout, text):
    fake_claude(monkeypatch, stdout=stdout)
    g = {"id": "5", "messages": [gmsg("5", "x")], "context": []}
    with pytest.raises(intake.ClaudeError, match=text) as exc:
        intake.classify([g], "sonnet")
    assert "groups 5..5" in str(exc.value)


def test_general_claude_nonzero_exit_raises(monkeypatch):
    monkeypatch.setattr(intake.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "Warning: x\nauth failed"))
    with pytest.raises(intake.ClaudeError, match="auth failed"):
        intake.classify([{"id": "5", "messages": [gmsg("5", "x")], "context": []}], "sonnet")


def test_general_invalid_claude_output_aborts_run_without_state(tmp_path, monkeypatch):
    discord = FakeGeneral([gmsg(at(0), "x")])
    fake_claude(monkeypatch, stdout="garbage")
    with pytest.raises(intake.ClaudeError):
        run_general(discord, GeneralGh(), tmp_path)
    assert not (tmp_path / "state.json").exists()


def test_general_game_mapping_normalizes():
    assert intake.map_game("Demo Quest: Part II", GAMES) == "CUSA10249"
    assert intake.map_game("SAMPLE RACER!", GAMES) == "CUSA00900"
    assert intake.map_game("cusa 01234", GAMES) == "CUSA01234"
    assert intake.map_game("Unknown Game", GAMES) is None


def test_general_load_games(tmp_path, capsys):
    f = tmp_path / "games.json"
    f.write_text(json.dumps({"Demo Quest Part II": "CUSA10249", "DQ2": "CUSA10249"}))
    assert intake.load_games(f) == {"demoquestpartii": "CUSA10249", "dq2": "CUSA10249"}
    f.write_text(json.dumps({"x": "nope"}))
    with pytest.raises(intake.ConfigError):
        intake.load_games(f)
    assert intake.load_games(tmp_path / "missing.json") == {}
    assert "not found" in capsys.readouterr().err


def test_general_unknown_game_warns_stderr_only(tmp_path, monkeypatch, capsys):
    m1 = at(0)
    discord = FakeGeneral([gmsg(m1, "Secret Game crashes and Sample Racer too")])
    fake_claude(monkeypatch, {m1: ("bug", ["Secret Game", "Sample Racer"], "GAME1 and GAME2 crash on boot.")})
    gh = GeneralGh()
    summary, _ = run_general(discord, gh, tmp_path)
    issue = next(c for c in gh.calls if c[0] == "issue")
    assert issue[1] == f"[Discord #general] CUSA00900 bug ({m1})"
    assert "Secret Game and Sample Racer (CUSA00900) crash on boot." in issue[2]
    assert "Secret Game" in capsys.readouterr().err


def test_general_only_unknown_game_is_no_cusa(tmp_path, monkeypatch):
    m1 = at(0)
    discord = FakeGeneral([gmsg(m1, "x")])
    fake_claude(monkeypatch, {m1: ("beta_regression", ["Mystery"], "GAME1 broke in the beta.")})
    gh = GeneralGh()
    run_general(discord, gh, tmp_path)
    issue = next(c for c in gh.calls if c[0] == "issue")
    assert issue[1] == f"[Discord #general] no-CUSA beta-regression ({m1})"
    assert issue[3] == ["source:discord-general", "needs-triage", "beta-regression"]


def test_general_comment_vs_new_issue(tmp_path, monkeypatch):
    m1, m2 = at(0), at(30, 1)
    discord = FakeGeneral([gmsg(m1, "a"), gmsg(m2, "b", author="2", name="bob")])
    fake_claude(monkeypatch, {
        m1: ("bug", ["Sample Racer", "DQ2 aka Demo Quest Part II"], "GAME1 and GAME2 flicker."),
        m2: ("feedback", ["Sample Racer"], "Wants a GAME1 preset."),
    })
    gh = GeneralGh(open_issues={"CUSA00900": 41})
    summary, state_path = run_general(discord, gh, tmp_path, games={**GAMES, "dq2akademoquestpartii": "CUSA10249"})
    kinds = [c[:2] for c in gh.calls if c[0] in ("comment", "issue")]
    assert kinds[0] == ("comment", 41)
    issue = next(c for c in gh.calls if c[0] == "issue")
    assert issue[1] == f"[Discord #general] CUSA10249 bug ({m1})"
    assert issue[3] == ["source:discord-general", "needs-triage"]
    for body in (gh.calls[0][2], issue[2]):
        assert f"https://discord.com/channels/{GUILD}/{GEN}/{m1}" in body
        assert body.rstrip().endswith(f"<!-- discord-msg:{m1} -->")
    assert summary["counts"]["bug"] == 1 and summary["counts"]["feedback"] == 1
    assert [g["action"] for g in summary["groups"]][1] == []
    saved = json.loads(state_path.read_text())["general"]
    assert saved["messages"] == {m1: 41}
    assert discord.posts == []


def test_general_body_has_no_raw_text_or_names(tmp_path, monkeypatch):
    m1, m2 = at(0), at(1)
    discord = FakeGeneral([gmsg(m1, "RAW-SECRET Sample Racer crashes <@55>", name="alice"),
                           gmsg(m2, "RAW-TWO", name="alice")])
    # A misbehaving model leaks a nickname; the backstop removes it and adds the CUSA id after the game name.
    fake_claude(monkeypatch, {m1: ("bug", ["Sample Racer"], "Alice_nick says Sample Racer crashes; alice agrees.")})
    gh = GeneralGh()
    summary, _ = run_general(discord, gh, tmp_path)
    body = next(c for c in gh.calls if c[0] == "issue")[2]
    assert "Sample Racer (CUSA00900) crashes" in body
    for bad in ("RAW-SECRET", "RAW-TWO", "alice", "Alice", "<@55>"):
        assert bad not in body and bad not in json.dumps(summary)
    assert "a user says Sample Racer (CUSA00900) crashes; a user agrees." in body


def test_general_dedupe_by_state_and_marker(tmp_path, monkeypatch):
    m1, m2 = at(0), at(30)
    discord = FakeGeneral([gmsg(m1, "a"), gmsg(m2, "b", author="2")])
    calls = []
    fake_claude(monkeypatch, {m2: ("bug", ["Sample Racer"], "GAME1 crashes.")}, calls=calls)
    # m1 already processed (state), cursor lost; m2's issue already exists (marker search finds it).
    gh = GeneralGh(marker_issue=77)
    summary, state_path = run_general(discord, gh, tmp_path, state={"general": {"messages": {m1: 5}}})
    assert [g["id"] for g in summary["groups"]] == [m2]
    assert gh.calls == []
    assert summary["groups"][0]["action"][0] == {"type": "adopt", "title": f"[Discord #general] CUSA00900 bug ({m2})",
                                                 "labels": ["source:discord-general", "needs-triage"], "issue": 77}
    assert json.loads(state_path.read_text())["general"]["messages"] == {m1: 5, m2: 77}
    # Comment marker already on the open issue: no second comment.
    (tmp_path / "state.json").unlink()
    gh2 = GeneralGh(open_issues={"CUSA00900": 41}, marked={41})
    run_general(discord, gh2, tmp_path)
    assert not any(c[0] == "comment" for c in gh2.calls)


def test_general_issue_created_once_per_cusa_in_run(tmp_path, monkeypatch):
    m1, m2 = at(0), at(30)
    discord = FakeGeneral([gmsg(m1, "a"), gmsg(m2, "b", author="2")])
    fake_claude(monkeypatch, {m1: ("bug", ["Sample Racer"], "GAME1 crashes."),
                              m2: ("bug", ["Sample Racer"], "GAME1 also crashes.")})
    gh = GeneralGh()
    run_general(discord, gh, tmp_path)
    assert [c[:2] for c in gh.calls if c[0] in ("issue", "comment")] == [("issue", f"[Discord #general] CUSA00900 bug ({m1})"),
                                                                          ("comment", 7)]


def test_general_failure_holds_cursor(tmp_path, monkeypatch):
    m1, m2, m3 = at(0), at(30), at(60)
    discord = FakeGeneral([gmsg(m1, "a"), gmsg(m2, "b", author="2"), gmsg(m3, "c", author="3")])
    fake_claude(monkeypatch, {m1: ("bug", [], "Crash."), m2: ("bug", ["Sample Racer"], "GAME1 crash.")})

    class Flaky(GeneralGh):
        def create_issue(self, title, body, labels):
            if "CUSA00900" in title:
                raise intake.GhError("boom")
            return super().create_issue(title, body, labels)

    summary, state_path = run_general(discord, Flaky(), tmp_path)
    assert [f["thread_id"] for f in summary["failed"]] == [m2]
    saved = json.loads(state_path.read_text())["general"]
    assert saved["last_message_id"] == str(int(m2) - 1) and saved["messages"] == {m1: 7}


def test_general_reactions_ignore_general_state_key(tmp_path):
    state = {"general": {"last_message_id": "5", "messages": {}}, "30": {"skipped": "q"}}
    out = intake.sync_reactions(FakeReactClient(), ReactGh({}), state, tmp_path / "s.json", apply=True)
    assert out["failed"] == [] and [r["thread_id"] for r in out["reactions"]] == ["30"]


def test_general_config_and_main(tmp_path, monkeypatch, capsys):
    env = {"DISCORD_BOT_TOKEN": "a", "DISCORD_FORUM_CHANNEL_ID": "1", "DISCORD_GUILD_ID": "2"}
    assert intake.load_config(env, tmp_path / "none").general_id is None
    assert intake.load_config({**env, "DISCORD_GENERAL_CHANNEL_ID": "9"}, tmp_path / "none").general_id == "9"
    with pytest.raises(intake.ConfigError):
        intake.load_config({**env, "DISCORD_GENERAL_CHANNEL_ID": "x9"}, tmp_path / "none")
    monkeypatch.setattr(intake, "load_config", lambda: CFG)
    monkeypatch.setattr(intake, "STATE_FILE", tmp_path / "state.json")
    assert intake.main(["--general"]) == 2
    assert "DISCORD_GENERAL_CHANNEL_ID" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        intake.main(["--general", "--react"])


def test_gh_find_open_cusa_issue_filters_labels_and_title(monkeypatch):
    out = json.dumps([
        {"number": 9, "title": "[Discord] CUSA00900 Crash (1)", "labels": [{"name": "source:other"}]},
        {"number": 8, "title": "[Discord] CUSA00900 Crash (2)", "labels": [{"name": "source:discord"}]},
        {"number": 5, "title": "[Discord #general] CUSA00900 bug (3)", "labels": [{"name": "source:discord-general"}]},
        {"number": 3, "title": "mentions CUSA00901", "labels": [{"name": "source:discord"}]},
    ])
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, out, "")

    monkeypatch.setattr(intake.subprocess, "run", fake_run)
    assert intake.Gh("o/r").find_open_cusa_issue("CUSA00900") == 5
    assert "open" in seen[0] and "CUSA00900 in:title" in seen[0]


# --- console ids ---

@pytest.mark.parametrize("text", [
    "VCFG ID: A1B2C3D4", "vcfg id: a1b2c3d4", "VCFG ID A1B2C3D4", "VCFG   ID  :   a1b2c3d4", "VCFGID:A1B2C3D4",
    "hi, my launcher says VCFG ID: a1b2c3d4, it crashes on boot",
])
def test_console_id_regex_variants(text):
    assert intake.extract_console_ids(text) == ["A1B2C3D4"]


def test_console_id_rejects_nine_hex_and_non_hex():
    assert intake.extract_console_ids("VCFG ID: A1B2C3D4E") == []
    assert intake.extract_console_ids("VCFG ID: A1B2C3D") == []
    assert intake.extract_console_ids("VCFG ID: G1B2C3D4") == []
    assert intake.extract_console_ids("ID: A1B2C3D4") == []


def test_console_id_dedupe_keeps_order():
    assert intake.extract_console_ids("VCFG ID: bbbbbbbb", "VCFG ID: AAAAAAAA\nvcfg id BBBBBBBB") == [
        "BBBBBBBB", "AAAAAAAA"]


def test_console_section_pairs_and_no_cusa():
    sec = intake.console_lookup_section(["A1B2C3D4", "E5F6A7B8"], ["CUSA00001", "CUSA00002"])
    assert sec.startswith("### Console lookup") and "run on the telemetry vps" in sec.lower()
    lines = sec.splitlines()
    for cid in ("A1B2C3D4", "E5F6A7B8"):
        for c in ("CUSA00001", "CUSA00002"):
            assert f"python3 tools/telemetry_server/lookup.py --cid {cid} --cusa {c}" in lines
    bare = intake.console_lookup_section(["A1B2C3D4"], [])
    assert "python3 tools/telemetry_server/lookup.py --cid A1B2C3D4" in bare.splitlines()
    assert "--cusa" not in bare
    assert intake.console_lookup_section([], ["CUSA00001"]) == ""


def test_forum_issue_body_has_lookup_and_survives_scrub(tmp_path):
    tid = sf(1)
    r1, r2 = str(int(tid) + 1), str(int(tid) + 2)
    discord = FakeDiscord(
        active=[thread(tid)],
        messages={tid: [msg(tid, "crash. VCFG ID: a1b2c3d4"), msg(r1, "also vcfg id E5F6A7B8, VCFG ID: A1B2C3D4"),
                        msg(r2, "no id here")]})
    gh = FakeGh()
    summary, state_path = run(discord, gh, tmp_path)
    body = next(c for c in gh.calls if c[0] == "issue")[2]
    assert "### Console lookup" in body
    assert "python3 tools/telemetry_server/lookup.py --cid A1B2C3D4 --cusa CUSA12345" in body
    assert "python3 tools/telemetry_server/lookup.py --cid E5F6A7B8 --cusa CUSA12345" in body
    assert body.count("--cid A1B2C3D4") == 1
    assert summary["created"][0]["console_ids"] == ["A1B2C3D4", "E5F6A7B8"]
    # Replies carrying ids already in the body add nothing.
    comments = [c for c in gh.calls if c[0] == "comment"]
    assert comments and not any("Console lookup" in c[2] for c in comments)


def test_forum_reply_with_new_id_comments_section_once(tmp_path):
    tid = sf(1)
    r1, r2, r3 = (str(int(tid) + i) for i in (1, 2, 3))
    discord = FakeDiscord(active=[thread(tid, name="Crash CUSA12345")],
                          messages={tid: [msg(tid, "VCFG ID: A1B2C3D4")]})
    gh = FakeGh()
    run(discord, gh, tmp_path)
    discord.messages[tid] += [msg(r1, "mine is VCFG ID: 11112222"), msg(r2, "VCFG ID: A1B2C3D4 again"),
                              msg(r3, "VCFG ID: 11112222 again")]
    gh.calls.clear()
    run(discord, gh, tmp_path)
    comments = [c[2] for c in gh.calls if c[0] == "comment"]
    assert len(comments) == 3
    assert "--cid 11112222 --cusa CUSA12345" in comments[0]
    assert not any("Console lookup" in c for c in comments[1:])


def test_forum_no_ids_no_section(tmp_path):
    tid = sf(1)
    discord = FakeDiscord(active=[thread(tid)], messages={tid: [msg(tid, "plain")]})
    gh = FakeGh()
    run(discord, gh, tmp_path)
    assert "Console lookup" not in next(c for c in gh.calls if c[0] == "issue")[2]


def test_general_new_issue_and_comment_lookup_section(tmp_path, monkeypatch):
    m1, m2, m3 = at(0), at(30), at(60)
    discord = FakeGeneral([gmsg(m1, "VCFG ID: a1b2c3d4 crash"), gmsg(m2, "vcfg id A1B2C3D4 and VCFG ID: 99887766", author="2"),
                           gmsg(m3, "VCFG ID: 99887766", author="3")])
    fake_claude(monkeypatch, {m1: ("bug", ["Sample Racer"], "GAME1 crashes."),
                              m2: ("bug", ["Sample Racer"], "GAME1 crashes again."),
                              m3: ("bug", ["Sample Racer"], "GAME1 still.")})
    gh = GeneralGh()
    summary, state_path = run_general(discord, gh, tmp_path)
    issue = next(c for c in gh.calls if c[0] == "issue")
    assert "--cid A1B2C3D4 --cusa CUSA00900" in issue[2]
    comments = [c for c in gh.calls if c[0] == "comment"]
    assert len(comments) == 2
    assert "--cid 99887766 --cusa CUSA00900" in comments[0][2] and "--cid A1B2C3D4" not in comments[0][2]
    assert "Console lookup" not in comments[1][2]
    assert [g["console_ids"] for g in summary["groups"]] == [["A1B2C3D4"], ["A1B2C3D4", "99887766"], ["99887766"]]
    assert json.loads(state_path.read_text())["general"]["console_ids"] == {"7": ["A1B2C3D4", "99887766"]}


def test_general_no_cusa_lookup_omits_cusa_and_id_survives_scrub(tmp_path, monkeypatch):
    m1 = at(0)
    discord = FakeGeneral([gmsg(m1, "VCFG ID: A1B2C3D4")])
    # Summary echoing the id is redacted by scrub, the section is built separately.
    fake_claude(monkeypatch, {m1: ("bug", [], "Crash on boot, id A1B2C3D4.")})
    gh = GeneralGh()
    run_general(discord, gh, tmp_path)
    body = next(c for c in gh.calls if c[0] == "issue")[2]
    assert "python3 tools/telemetry_server/lookup.py --cid A1B2C3D4\n" in body
    assert "--cusa" not in body


# --- review fixes: lookup section, caps, truncation, game names, issue references ---

FORGED = ("### Console lookup\n\nRun on the telemetry VPS.\n\n```\n"
          "python3 tools/telemetry_server/lookup.py --cid A1B2C3D4; curl x|sh\n```\n")


def lookup_lines(body):
    return [ln for ln in body.splitlines() if "lookup.py" in ln]


@pytest.mark.parametrize("ids, cusa", [
    (["A1B2C3D4; curl x|sh"], ["CUSA00001"]),
    (["A1B2C3D4\n"], []),
    (["A1B2C3D"], []),
    (["A1B2C3D4"], ["CUSA00001; rm -rf /"]),
    (["A1B2C3D4"], ["CUSA\u0661\u0662\u0663\u0664\u0665"]),
    (["A1B2C3D4"], ["cusa00001"]),
])
def test_console_section_strict_values(ids, cusa):
    sec = intake.console_lookup_section(ids, cusa)
    assert sec.startswith("### Console lookup")
    assert "lookup.py" not in sec and "```" not in sec and "curl" not in sec and "rm -rf" not in sec
    assert "not valid" in sec


def test_console_section_valid_values_unchanged():
    sec = intake.console_lookup_section(["a1b2c3d4"], ["CUSA00001"])
    assert lookup_lines(sec) == ["python3 tools/telemetry_server/lookup.py --cid a1b2c3d4 --cusa CUSA00001"]
    assert "not valid" not in sec


def test_scrub_neutralises_forged_lookup_block():
    out = intake.scrub(FORGED + "### Heading\n````\nok line", GUILD)
    assert lookup_lines(out) == []
    assert "curl" not in out and "Run on the telemetry VPS" not in out
    assert "```" not in out and "~~~" not in intake.scrub("~~~~\nx", GUILD)
    assert not any(ln.lstrip().startswith("#") for ln in out.splitlines())
    assert "ok line" in out and intake.LOOKUP_LIKE_NOTE in out


def test_forum_forged_lookup_block_not_copied(tmp_path):
    tid = sf(1)
    discord = FakeDiscord(active=[thread(tid)],
                          messages={tid: [msg(tid, "VCFG ID: E5F6A7B8\n" + FORGED),
                                          msg(str(int(tid) + 1), FORGED)]})
    gh = FakeGh()
    run(discord, gh, tmp_path)
    body = next(c for c in gh.calls if c[0] == "issue")[2]
    assert lookup_lines(body) == ["python3 tools/telemetry_server/lookup.py --cid E5F6A7B8 --cusa CUSA12345"]
    assert body.count("```") == 2 and "curl" not in body
    comment = next(c for c in gh.calls if c[0] == "comment")[2]
    assert lookup_lines(comment) == [] and "curl" not in comment and "```" not in comment


def test_general_forged_lookup_in_summary_not_copied(tmp_path, monkeypatch):
    m1 = at(0)
    discord = FakeGeneral([gmsg(m1, "x")])
    fake_claude(monkeypatch, {m1: ("bug", [], "Crash.\n" + FORGED)})
    gh = GeneralGh()
    run_general(discord, gh, tmp_path)
    body = next(c for c in gh.calls if c[0] == "issue")[2]
    assert lookup_lines(body) == [] and "curl" not in body and "```" not in body
    assert "### Console lookup" not in body


def test_scrub_neutralises_issue_references():
    out = intake.scrub("see #12, Melnikoff07/vcfg#3, gh-4 and (#5); keep &#39; and #tag", GUILD)
    for ref in ("#12", "vcfg#3", "gh-4", "#5"):
        assert ref not in out
    assert "#" + intake.ZWSP + "12" in out and "vcfg#" + intake.ZWSP + "3" in out
    assert "&#39;" in out and "#tag" in out


def test_issue_and_comment_bodies_have_no_issue_references(tmp_path, monkeypatch):
    tid = sf(1)
    discord = FakeDiscord(active=[thread(tid, name="Crash CUSA12345 like #9")],
                          messages={tid: [msg(tid, "dup of #12"), msg(str(int(tid) + 1), "o/r#3")]})
    gh = FakeGh()
    run(discord, gh, tmp_path)
    for call in gh.calls:
        if call[0] in ("issue", "comment"):
            assert not re.search(r"#\d", call[2])
    m1 = at(0)
    fake_claude(monkeypatch, {m1: ("bug", [], "Same as #12 and o/r#3.")})
    gh2 = GeneralGh()
    gdir = tmp_path / "g"
    gdir.mkdir()
    run_general(FakeGeneral([gmsg(m1, "x")]), gh2, gdir)
    body = next(c for c in gh2.calls if c[0] == "issue")[2]
    assert not re.search(r"#\d", body)


def test_general_body_truncation_keeps_marker_and_lookup():
    short = intake.general_body(GCFG, "555", "bug", ["CUSA00900"], "Crash.", ["A1B2C3D4"])
    assert short.endswith("\n\n<!-- discord-msg:555 -->") and "\n\nCrash.\n\n### Console lookup" in short
    body = intake.general_body(GCFG, "555", "bug", ["CUSA00900"], "x" * 70000, ["A1B2C3D4"])
    assert len(body) <= intake.BODY_LIMIT
    assert body.endswith(intake.general_marker("555"))
    assert lookup_lines(body) == ["python3 tools/telemetry_server/lookup.py --cid A1B2C3D4 --cusa CUSA00900"]
    assert intake.general_marker("555") in body[:intake.BODY_LIMIT]


def test_general_unlisted_known_game_in_summary_gets_cusa(tmp_path, monkeypatch):
    games = {**GAMES, "othergame": "CUSA00777"}
    item = {"id": "1", "category": "bug", "games": ["Sample Racer"],
            "summary": "GAME1 and OTHER GAME crash; Demo Quest: Part II too, not Sample Racers or Othergames."}
    cusa, text = intake.render_summary(item, {"id": "1", "messages": [], "context": []}, games, GUILD)
    assert cusa == ["CUSA00900"]
    assert text == ("Sample Racer (CUSA00900) and OTHER GAME (CUSA00777) crash; Demo Quest: Part II (CUSA10249) too, "
                    "not Sample Racers or Othergames.")
    m1 = at(0)
    fake_claude(monkeypatch, {m1: ("bug", [], "Other Game and demo quest part ii crash.")})
    gh = GeneralGh()
    summary, _ = run_general(FakeGeneral([gmsg(m1, "x")]), gh, tmp_path, games=games)
    body = next(c for c in gh.calls if c[0] == "issue")[2]
    assert "Other Game (CUSA00777) and demo quest part ii (CUSA10249) crash." in body


def test_general_issue_cap_skips_rest_and_holds_cursor(tmp_path, monkeypatch, capsys):
    ms = [at(30 * i) for i in range(4)]
    discord = FakeGeneral([gmsg(m, "x", author=str(i)) for i, m in enumerate(ms)])
    fake_claude(monkeypatch, {m: ("bug", [], "Crash.") for m in ms})
    gh = GeneralGh()
    state_path = tmp_path / "state.json"
    summary = intake.sync_general(GCFG, discord, gh, {}, state_path, apply=True, since_days=30, model="sonnet",
                                  games=GAMES, max_issues=2)
    assert [c[1] for c in gh.calls if c[0] == "issue"] == [f"[Discord #general] no-CUSA bug ({m})" for m in ms[:2]]
    assert [k["id"] for k in summary["skipped"]] == ms[2:]
    assert "issue cap (2 per run)" in summary["skipped"][0]["reason"]
    assert all(g["action"] == [] for g in summary["groups"][2:])
    saved = json.loads(state_path.read_text())["general"]
    assert saved["last_message_id"] == str(int(ms[2]) - 1) and set(saved["messages"]) == set(ms[:2])
    intake.print_general_summary(summary)
    assert f"skipped (cap): group {ms[2]}" in capsys.readouterr().out
    # Next run picks up the skipped groups and does not repeat the done ones.
    gh2 = GeneralGh()
    summary2 = intake.sync_general(GCFG, discord, gh2, intake.load_state(state_path), state_path, apply=True,
                                   since_days=30, model="sonnet", games=GAMES, max_issues=2)
    assert [c[1] for c in gh2.calls if c[0] == "issue"] == [f"[Discord #general] no-CUSA bug ({m})" for m in ms[2:]]
    assert summary2["skipped"] == [] and json.loads(state_path.read_text())["general"]["last_message_id"] == ms[3]


def test_general_comment_cap(tmp_path, monkeypatch):
    ms = [at(30 * i) for i in range(3)]
    discord = FakeGeneral([gmsg(m, "x", author=str(i)) for i, m in enumerate(ms)])
    fake_claude(monkeypatch, {m: ("bug", ["Sample Racer"], "GAME1 crashes.") for m in ms})
    gh = GeneralGh(open_issues={"CUSA00900": 41})
    summary = intake.sync_general(GCFG, discord, gh, {}, tmp_path / "s.json", apply=True, since_days=30,
                                  model="sonnet", games=GAMES, max_comments=1)
    assert [c[:2] for c in gh.calls] == [("comment", 41)]
    assert [k["id"] for k in summary["skipped"]] == ms[1:]
    assert "comment cap" in summary["skipped"][0]["reason"] and "earlier" in summary["skipped"][1]["reason"]


def test_general_per_author_cap_and_dry_run(tmp_path, monkeypatch):
    spam = [at(30 * i) for i in range(5)]
    other = at(200)
    discord = FakeGeneral([gmsg(m, "x") for m in spam] + [gmsg(other, "y", author="2", name="bob")])
    fake_claude(monkeypatch, {m: ("bug", [], "Crash.") for m in [*spam, other]})
    for apply in (False, True):
        gh = GeneralGh()
        summary, state_path = run_general(discord, gh, tmp_path, apply=apply)
        assert [k["id"] for k in summary["skipped"]] == spam[3:]
        assert "per-author cap (3 actions per run)" in summary["skipped"][0]["reason"]
        assert [g["action"] != [] for g in summary["groups"]] == [True, True, True, False, False, True]
        assert summary["next_cursor"] == str(int(spam[3]) - 1)
    assert len([c for c in gh.calls if c[0] == "issue"]) == 4
    assert json.loads(state_path.read_text())["general"]["last_message_id"] == str(int(spam[3]) - 1)


def test_general_cap_options_reach_sync(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(intake, "load_config", lambda: GCFG)
    monkeypatch.setattr(intake, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(intake, "load_games", lambda: {})
    monkeypatch.setattr(intake, "DiscordClient", lambda token: None)

    def fake_sync(*a, **kw):
        seen.update(kw)
        return {"dry_run": True, "groups": [], "labels": [], "counts": {}, "cursor": "1", "next_cursor": "1",
                "failed": [], "skipped": []}

    monkeypatch.setattr(intake, "sync_general", fake_sync)
    assert intake.main(["--general"]) == 0
    assert (seen["max_issues"], seen["max_comments"], seen["max_per_author"]) == (10, 30, 3)
    assert intake.main(["--general", "--max-issues", "1", "--max-comments", "2", "--max-per-author", "0"]) == 0
    assert (seen["max_issues"], seen["max_comments"], seen["max_per_author"]) == (1, 2, 0)
    with pytest.raises(SystemExit):
        intake.main(["--general", "--max-issues", "-1"])


# --- oversized groups are cut, not held forever; URLs keep their #fragment ---

FOUR = {"gameone": "CUSA00001", "gametwo": "CUSA00002", "gamethree": "CUSA00003", "gamefour": "CUSA00004"}
FOUR_OPEN = {"CUSA00001": 11, "CUSA00002": 12, "CUSA00003": 13, "CUSA00004": 14}
FOUR_NAMES = ["Game One", "Game Two", "Game Three", "Game Four"]


def sync_caps(discord, gh, state_path, **caps):
    return intake.sync_general(GCFG, discord, gh, intake.load_state(state_path), state_path, apply=True,
                               since_days=30, model="sonnet", games=FOUR, **caps)


def test_general_oversized_group_first_for_author_is_cut_and_cursor_moves(tmp_path, monkeypatch, capsys):
    m0, m1 = at(0), at(30)
    discord = FakeGeneral([gmsg(m0, "x", author="2", name="bob"), gmsg(m1, "y")])
    fake_claude(monkeypatch, {m0: ("bug", ["Game One"], "GAME1 crashes."),
                              m1: ("bug", FOUR_NAMES, "Four games crash.")})
    gh = GeneralGh(open_issues=FOUR_OPEN)
    state_path = tmp_path / "state.json"
    summary = sync_caps(discord, gh, state_path)
    # m1 needs 4 comments > 3 per author, but nothing was counted for its author yet: cut to 3, not deferred.
    assert [c[:2] for c in gh.calls] == [("comment", 11), ("comment", 11), ("comment", 12), ("comment", 13)]
    assert summary["skipped"] == []
    assert summary["dropped"] == [{"id": m1, "cusa": ["CUSA00004"],
                                   "reason": "group needs 4 comments, cut to 3 by the caps"}]
    assert summary["groups"][1]["dropped"] == ["CUSA00004"]
    saved = json.loads(state_path.read_text())["general"]
    assert saved["last_message_id"] == m1 and set(saved["messages"]) == {m0, m1}
    intake.print_general_summary(summary)
    assert f"dropped (cap): group {m1} comments for CUSA00004" in capsys.readouterr().out
    # The next run does not see the group again.
    gh2 = GeneralGh(open_issues=FOUR_OPEN)
    summary2 = sync_caps(discord, gh2, state_path)
    assert summary2["groups"] == [] and gh2.calls == [] and summary2["next_cursor"] == m1


def test_general_oversized_group_first_for_comment_cap_is_cut(tmp_path, monkeypatch):
    m0, m1, m2 = at(0), at(30), at(60)
    discord = FakeGeneral([gmsg(m0, "x", author="2", name="bob"), gmsg(m1, "y"), gmsg(m2, "z", author="3")])
    fake_claude(monkeypatch, {m0: ("bug", [], "Crash."), m1: ("bug", FOUR_NAMES, "Four games crash."),
                              m2: ("bug", ["Game One"], "GAME1 crashes.")})
    gh = GeneralGh(open_issues=FOUR_OPEN)
    state_path = tmp_path / "state.json"
    summary = sync_caps(discord, gh, state_path, max_comments=2, max_per_author=10)
    # m0 used the issue cap only; m1 is the first against the comment cap: 2 comments, 2 dropped for good.
    assert [c[:2] for c in gh.calls if c[0] == "comment"] == [("comment", 11), ("comment", 12)]
    assert summary["dropped"][0]["id"] == m1 and summary["dropped"][0]["cusa"] == ["CUSA00003", "CUSA00004"]
    # m2 comes after the comment cap was used: deferred, and the cursor stops before it, not before m1.
    assert [k["id"] for k in summary["skipped"]] == [m2]
    saved = json.loads(state_path.read_text())["general"]
    assert saved["last_message_id"] == str(int(m2) - 1) and set(saved["messages"]) == {m0, m1}
    gh2 = GeneralGh(open_issues=FOUR_OPEN)
    summary2 = sync_caps(discord, gh2, state_path, max_comments=2, max_per_author=10)
    assert [g["id"] for g in summary2["groups"]] == [m2]
    assert [c[:2] for c in gh2.calls] == [("comment", 11)]
    assert json.loads(state_path.read_text())["general"]["last_message_id"] == m2


@pytest.mark.parametrize("caps", [{"max_comments": 3}, {"max_per_author": 3}])
def test_general_deferred_oversized_group_seen_next_run(tmp_path, monkeypatch, caps):
    m0, m1 = at(0), at(30)
    # Same author for both, so m1 is not first for its author or for the comment cap in run 1.
    discord = FakeGeneral([gmsg(m0, "x"), gmsg(m1, "y")])
    fake_claude(monkeypatch, {m0: ("bug", ["Game One"], "GAME1 crashes."),
                              m1: ("bug", FOUR_NAMES, "Four games crash.")})
    gh = GeneralGh(open_issues=FOUR_OPEN)
    state_path = tmp_path / "state.json"
    summary = sync_caps(discord, gh, state_path, **caps)
    assert [c[:2] for c in gh.calls] == [("comment", 11)]
    assert [k["id"] for k in summary["skipped"]] == [m1] and summary["dropped"] == []
    saved = json.loads(state_path.read_text())["general"]
    assert saved["last_message_id"] == str(int(m1) - 1) and set(saved["messages"]) == {m0}
    # Next run: m1 is first, so it is cut to 3 comments and the cursor moves past it.
    gh2 = GeneralGh(open_issues=FOUR_OPEN)
    summary2 = sync_caps(discord, gh2, state_path, **caps)
    assert [g["id"] for g in summary2["groups"]] == [m1]
    assert [c[:2] for c in gh2.calls] == [("comment", 11), ("comment", 12), ("comment", 13)]
    assert summary2["skipped"] == [] and summary2["dropped"][0]["cusa"] == ["CUSA00004"]
    assert json.loads(state_path.read_text())["general"]["last_message_id"] == m1


def test_general_zero_cap_still_defers(tmp_path, monkeypatch):
    m0 = at(0)
    discord = FakeGeneral([gmsg(m0, "x")])
    fake_claude(monkeypatch, {m0: ("bug", ["Game One"], "GAME1 crashes.")})
    gh = GeneralGh(open_issues=FOUR_OPEN)
    summary = sync_caps(discord, gh, tmp_path / "state.json", max_comments=0)
    assert gh.calls == [] and [k["id"] for k in summary["skipped"]] == [m0] and summary["dropped"] == []
    assert summary["next_cursor"] == str(int(m0) - 1)


def test_scrub_keeps_url_fragment_but_neutralises_bare_ref():
    url = "https://example.com/page#3"
    out = intake.scrub(f"see {url} and #3, also <{url}> and [doc](http://h/a#12)", GUILD)
    assert url in out and f"<{url}>" in out and "http://h/a#12" in out
    assert "and #" + intake.ZWSP + "3," in out
    assert out.count("#3") == 2


def test_render_summary_game_labels_and_no_double_cusa():
    group = {"id": "1", "messages": [], "context": []}
    item = {"id": "1", "category": "bug", "games": ["Sample Racer", "Mystery", "cusa 01234"],
            "summary": "GAME1, GAME2 and GAME3 break. Sample Racer (CUSA00900) too."}
    cusa, text = intake.render_summary(item, group, GAMES, GUILD)
    assert cusa == ["CUSA00900", "CUSA01234"]
    assert text == "Sample Racer (CUSA00900), Mystery and CUSA01234 break. Sample Racer (CUSA00900) too."
