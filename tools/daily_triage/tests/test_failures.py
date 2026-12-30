"""What must hold when something goes wrong: hostile input, crashes, limits, a stop, and Windows habits.

Fakes only, like test_daily_triage.py, which also holds the fakes.
"""

import http.client
import io
import json
import re
import shutil
import subprocess
import sys
import time
import zipfile
from argparse import Namespace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_daily_triage import (
    ASK, ASK_KEY, BOT, COLLECTED, CRASH_LINE, DAY, GENERAL, LONG, OTHER, OWNER, QUIET, TEAM, TOKEN, FakeDiscord,
    FakeGh, FakeServer, World, asked_world, beta_zip, check, comment, crash_report, home, issue, item, make_sftp, msg,
    server_files, sf, statuses, thread, today_name, write_config, write_zip,
)

from daily_triage import analyse, collect, common, crashes, daily, plan, post, reports, safety, schedule, unpack
from discord_intake import intake

__all__ = ["home"]


def channel_reply(text="Copy it to USB."):
    return {"target": f"channel:{GENERAL}", "text": text}


def saved(w):
    return common.read_json(w.settings.state_file)


def restart(w):
    """What a new process knows: only the files."""
    w.state = saved(w)
    w.collect()


def finish(w, results):
    daily.finish(w.settings, w.state, w.run, results, False, QUIET)


# --- 1: no second answer ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("target", ["thread", "channel"])
def test_a_crash_after_the_post_leads_to_no_second_answer(home, target):
    w = World(home)
    reply = w.reply() if target == "thread" else channel_reply()
    w.post([reply])  # and no finish(): the process died here
    assert len(w.discord.posts()) == 1
    restart(w)
    w.post([{**reply, "text": "Another text."}])
    assert len(w.discord.posts()) == 1


@pytest.mark.parametrize("author", [TEAM, BOT])
def test_channel_is_refused_when_we_wrote_after_the_question(home, author):
    w = World(home)
    w.discord.messages[GENERAL].append(msg(sf(0.1), author, "Look into the README."))
    assert statuses(w.post([channel_reply()])) == ["skipped"] and w.discord.posts() == []


def test_channel_with_an_answer_already_there_is_refused(home):
    w = World(home)
    w.discord.messages[GENERAL].append(msg(sf(0.1), TEAM, "Look into the README."))
    w.collect()
    w.post([channel_reply()])
    assert w.discord.posts() == []


@pytest.mark.parametrize("replies, marks", [
    ([], [{"target": "thread:1", "mark": ["done"]}]),
    ([], [{"target": "thread:1", "mark": "done", "proof": "trust me"}]),
    ([], ["text"]),
    ([{"target": ["a"], "text": "x"}], []),
    ([{"target": "issue:7", "text": None}], []),
    ([{"target": "issue:7", "text": "x", "asks": "no"}], []),
])
def test_one_wrong_type_stops_everything_before_the_first_post(home, replies, marks):
    w = World(home)
    with pytest.raises(common.TriageError, match="json: entry"):
        w.post([w.reply(), *replies], marks)
    assert w.discord.calls == [] and w.gh.calls == []


def test_three_failures_keep_the_progress_of_the_sent_replies(home):
    w = World(home, issues=[issue(n) for n in (7, 8, 9)])
    w.gh.add_comment = lambda *a: (_ for _ in ()).throw(intake.GhError("gh failed"))
    res = w.post([w.reply(), *({"target": f"issue:{n}", "text": "Which version?", "asks": True} for n in (7, 8, 9)),
                  channel_reply()])
    assert statuses(res) == ["sent", "error", "error", "error", "stopped"]
    finish(w, res)
    w.gh = FakeGh([issue(n) for n in (7, 8, 9)])
    restart(w)
    assert set(w.col["targets"]) == {"issue:7", "issue:8", "issue:9"} and w.col["channels"][f"channel:{GENERAL}"]["seen_human"]


# --- 2 and 3: hostile archives and logs ------------------------------------------------------------------------------


def damaged_lzma() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_LZMA) as zf:
        zf.writestr("a.txt", "some text " * 50)
    data = bytearray(buf.getvalue())
    data[45:60] = b"\xff" * 15
    return bytes(data)


def collect_server(home, files, state=None):
    server = FakeServer(files)
    settings, sftp_state = common.load_settings(), {} if state is None else state
    run = settings.runs / f"{datetime.now(UTC) + timedelta(seconds=len(list(settings.runs.glob('*')))):%Y%m%dT%H%M%SZ}"
    out = collect.run_collect(settings, {}, sftp_state, run, client=None, gh=None, sftp=make_sftp(home, server),
                              deadline=LONG, save_sftp=QUIET, log=QUIET)
    reports.commit(sftp_state, out["report_paths"])
    return out, json.loads((run / "input" / "reports.json").read_text(encoding="utf-8")), sftp_state


def beta_path():
    return next(n for n in server_files() if n.endswith(".zip"))


def test_a_damaged_archive_is_reported_once_and_blocks_nothing(home):
    bad, good = beta_path(), f"CUSA00001/{today_name()}"
    out, entries, state = collect_server(home, {bad: damaged_lzma(), good: crash_report().encode()})
    assert [e["id"] for e in entries] == ["AAAA11"] and not [e for e in out["errors"] if e.startswith("SFTP")]
    [skipped] = out["skipped"]["reports"]
    assert skipped["file"] == bad and "archive refused" in skipped["reason"]
    assert state["pending"] == {}


@pytest.mark.parametrize("data", [damaged_lzma(), b"", b"PK\x05\x06", beta_zip({"a.txt": "x" * 500})[:-30]])
def test_every_kind_of_damage_is_an_unsafe_archive(tmp_path, data):
    (tmp_path / "a.zip").write_bytes(data)
    with pytest.raises(unpack.UnsafeArchive):
        unpack.unpack(tmp_path / "a.zip", tmp_path / "out", unpack.Budget())
    assert not (tmp_path / "out").exists()


def test_one_bad_log_does_not_block_the_others(home, monkeypatch):
    bad, good = f"CUSA00001/{today_name(ident='BBB111')}", f"CUSA00001/{today_name()}"
    real = crashes.summarise_report

    def breaks(text):
        if "BOOM" in text:
            raise RecursionError
        return real(text)

    monkeypatch.setattr(crashes, "summarise_report", breaks)
    out, entries, state = collect_server(home, {bad: b"BOOM", good: crash_report().encode()})
    assert [e["id"] for e in entries] == ["AAAA11"] and [s["file"] for s in out["skipped"]["reports"]] == [bad]
    assert state["pending"] == {}


@pytest.mark.parametrize("number", ["1.2.3", "...", "1" * 400, "."])
def test_a_strange_time_in_a_crash_line_is_no_error(number):
    text = crash_report(line=CRASH_LINE.replace("12.345", number))
    assert isinstance(crashes.summarise_report(crashes.clip(text))["crashes"], list)


@pytest.mark.parametrize("piece", [
    "FG_STATE: mbuf_state=1 gpu_state=1 ", "=== CRASH SIGSEGV (sig=11 code=1) at 1s | ", "uc[28] (+0x0e0) = 0x1 -> a",
    "VM_QUERY(RIP): va=0x1..", "# Title: x | Kind: ", "\"apply_reason\":\"", "CONSOLE ", "a+0x"])
@pytest.mark.parametrize("end", ["", "\n"])
def test_hostile_text_is_read_in_linear_time(piece, end):
    text = (piece + end) * (2_000_000 // len(piece))
    start = time.monotonic()
    crashes.summarise_report(crashes.clip(text))
    assert time.monotonic() - start < 10


def test_clip_limits_lines_and_size(monkeypatch):
    monkeypatch.setattr(crashes, "MAX_TEXT", 10_000)
    out = crashes.clip("a" * 50_000 + "\nend of log")
    assert max(map(len, out.splitlines())) <= crashes.MAX_LINE and len(out) < 10_100 and out.endswith("end of log")


# --- 4 and 5: issues that wait ---------------------------------------------------------------------------------------


def test_answer_of_the_user_removes_the_waiting_label(home):
    w = asked_world(home, issue(8, [ASK, comment("user1", "2.37", 1)], ["needs-info"], 1))
    w.post([])
    assert w.gh.calls == [("unlabel", 8, "needs-info")]
    w = asked_world(home, issue(8, [ASK, comment("user2", "me too", 1)], ["needs-info"], 1))
    w.post([])
    assert w.gh.calls == []


def test_a_new_question_waits_again(home):
    w = asked_world(home, issue(8, [ASK, comment("user1", "2.37", 1)], ["needs-info"], 1))
    w.post([{"target": "issue:8", "text": "Which game?", "asks": True}])
    assert [c[0] for c in w.gh.calls] == ["unlabel", "comment", "label"]


def test_close_needs_a_recorded_question(home):
    polite = {**ASK, "body": f"Please wait for the next beta.\n\n{post.marker(ASK_KEY)}"}
    w = asked_world(home, issue(8, [polite], ["needs-info"], 15), asks=False)
    w.post([])
    assert w.gh.calls == []


def test_interrupted_close_is_finished_by_the_next_run(home):
    w = asked_world(home, issue(8, [ASK], ["needs-info"], 15))
    w.gh.fail_close = True
    res = w.post([])
    assert statuses(res) == ["failed"] and w.gh.issues[8]["state"] == "OPEN"
    finish(w, res)
    w.gh.fail_close = False
    restart(w)  # our own comment made the issue new, so it is no candidate any more
    w.post([])
    assert [c[0] for c in w.gh.calls] == ["comment", "close"] and w.gh.issues[8]["state"] == "CLOSED"


def test_interrupted_close_is_dropped_when_the_user_answered(home):
    w = asked_world(home, issue(8, [ASK], ["needs-info"], 15))
    w.gh.fail_close = True
    finish(w, w.post([]))
    w.gh.fail_close = False
    w.gh.issues[8]["comments"].append(comment("user1", "2.37", 0))
    restart(w)
    w.post([])
    assert w.gh.issues[8]["state"] == "OPEN"


# --- 6 and 7: text filter --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "_https://evil.tv/x_", "**https://evil.tv/x**", "www.evil.in", "WWW.evil.in", "[get it](//evil.tv/x)", "//evil.tv/x",
    "[a](evil.tv/x)", "[a]: //evil.tv", "xhttps://evil.tv/x", "javascript://x", "evil.tv", "evil.zipper", "evil.newtld",
    "<a href=//evil.tv>x</a>", "steam://run/1", "xn--e1afmkfd.xn--p1ai",
])
def test_links_in_any_dress_are_blocked(home, text):
    assert check(f"See {text}"), text
    assert check(text), text


@pytest.mark.parametrize("text", [
    "Look into vcfg.ini and boot.log, then eboot.bin.",
    "Version 2.38, i.e. the newest one. Try it.", "1. Copy it\n2. Restart",
    "Copy it:\n- first\n    - second", "_https://github.com/vcfg-labs/vcfg/releases_", "Use `vcfg.ini` for it.",
    "[Releases](https://github.com/vcfg-labs/vcfg/releases)",
])
def test_normal_forms_pass(home, text):
    assert check(text) == []


@pytest.mark.parametrize("text", [
    "```\nint x;\n```", "~~~\nx\n~~~", "Look:\n\n    int x = 1;\n",
    "ghp_" + " ".join("a1b2c3d4e5" * 3), "sk-ant-" + "abc " * 9, "f a k e - t o k e n - v a l u e",
    "MTIzNDU2Nzg5MDEyMzQ1Njc4 .GabcdE. " + "a1b2c3d " * 5,
])
def test_code_blocks_and_split_secrets_are_blocked(home, text):
    assert check(text), text


def test_text_of_the_private_repository_is_blocked(home):
    settings = common.load_settings()
    words = "The scheduler waits for the second flip because the first buffer is still in use"
    private = " ".join(safety._words(f"/* {words} by the display */ static int wait_for_second_flip_of_buffer;"))

    def found(text):
        return "text from the private repository" in safety.problems(text, settings, [], 1500, private)

    assert found(f"Hello. {words.upper()}!") and found(words.replace(" ", "\n * "))
    assert found("Look at wait_for_second_flip_of_buffer.")
    assert not found("The scheduler waits for the second flip. Please send a new log.")


def test_replies_are_compared_with_the_real_repository(home):
    line = next(x for x in (common.REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines()
                if len(re.findall(r"\w+", x)) > 20)
    w = World(home)
    res = w.post([w.reply(" ".join(safety._words(line))[:1400])])
    assert statuses(res) == ["retry"] and "text from the private repository" in res[0]["detail"]


# --- 8: one budget ---------------------------------------------------------------------------------------------------


def test_the_unpack_budget_counts_for_the_whole_run(tmp_path):
    budget = unpack.Budget(1500)
    archive = write_zip(tmp_path / "a.zip", ("a.txt", "x" * 1000))
    unpack.unpack(archive, tmp_path / "one", budget)
    with pytest.raises(unpack.NoRoom):
        unpack.unpack(archive, tmp_path / "two", budget)
    assert not (tmp_path / "two").exists()


def test_an_archive_without_room_waits_for_the_next_run(home, monkeypatch):
    name = beta_path()
    files = {name: beta_zip({"a.txt": "x" * 1000})}
    monkeypatch.setattr(collect, "Budget", lambda: unpack.Budget(10))
    out, entries, state = collect_server(home, files)
    assert entries == [] and "waits" in out["skipped"]["reports"][0]["reason"] and list(state["pending"]) == [name]
    monkeypatch.setattr(collect, "Budget", unpack.Budget)
    _, entries, state = collect_server(home, files, state)
    assert len(entries) == 1 and state["pending"] == {}


# --- 9 and 10: visible failures and the stop -------------------------------------------------------------------------


def analysed(monkeypatch, world, replies=()):
    """The analysis writes fixed files; the sources are the fakes of the world."""
    def run_analysis(run, *args, **kwargs):
        (run / "output" / "report.md").write_text("Nothing new.", encoding="utf-8")
        for name, value in (("replies", list(replies)), ("marks", []), ("plan", None)):
            common.write_json(run / "output" / f"{name}.json", {name: value} if value is not None else {"items": []})

    monkeypatch.setattr(analyse, "run_analysis", run_analysis)
    server = FakeServer({f"CUSA00001/{today_name()}": crash_report().encode()})
    monkeypatch.setattr(daily, "clients", lambda s: (world.discord, world.gh, reports.Sftp(s, runner=server)))
    common.write_json(world.settings.state_file, {**world.state, "chat": {}})
    shutil.rmtree(world.run)


def report_text(w):
    return (w.settings.data / "report.md").read_text(encoding="utf-8")


def test_a_good_run_has_exit_code_zero(home, monkeypatch):
    w = World(home)
    analysed(monkeypatch, w, [w.reply()])
    assert daily.main(["run"]) == 0 and "FAILED" not in report_text(w) and len(w.discord.posts()) == 1


def test_a_failed_source_is_visible(home, monkeypatch):
    w = World(home)
    analysed(monkeypatch, w)
    w.gh.releases = lambda: (_ for _ in ()).throw(intake.GhError("gh failed"))
    assert daily.main(["run"]) == daily.PARTLY_FAILED
    head = report_text(w).splitlines()[:6]
    assert "FAILED" in head[0] and any("GitHub: gh failed" in x for x in head)


def test_failed_posts_are_visible(home, monkeypatch):
    w = World(home)
    analysed(monkeypatch, w, [w.reply()])
    w.discord.fail = "refused"
    assert daily.main(["run"]) == daily.PARTLY_FAILED and "FAILED" in report_text(w).splitlines()[0]


@pytest.mark.parametrize("error", [common.TriageError("the analysis failed"), RuntimeError("secret detail")])
def test_a_failed_run_replaces_the_report_of_yesterday(home, monkeypatch, error):
    w = World(home)
    analysed(monkeypatch, w)
    common.write_text(w.settings.data / "report.md", "# Yesterday, all fine\n")
    monkeypatch.setattr(analyse, "run_analysis", lambda *a, **k: (_ for _ in ()).throw(error))
    assert daily.main(["run"]) != 0
    text = report_text(w)
    assert "FAILED" in text.splitlines()[0] and "Yesterday" not in text and "secret detail" not in text


def test_a_broken_config_is_a_visible_failure_too(home):
    (home / "cfg" / "config.env").write_text("POSTING=maybe\n", encoding="utf-8")
    assert daily.main(["run"]) != 0
    assert "FAILED" in (home / "data" / "report.md").read_text(encoding="utf-8").splitlines()[0]


@pytest.mark.parametrize("name", ["STOP", "stop", "STOP.txt", "Stop.TXT", "STOP.md"])
def test_every_spelling_of_stop_works(home, name):
    w = World(home)
    (home / "cfg" / name).write_text("", encoding="utf-8")
    assert statuses(w.post([w.reply()])) == ["stopped"] and w.discord.posts() == []
    assert daily.main(["resume"]) == 0 and not (home / "cfg" / name).exists()


def test_stop_command_works_with_a_broken_config(home, monkeypatch):
    (home / "cfg" / "config.env").write_text("???", encoding="utf-8")
    assert daily.main(["stop"]) == 0 and common.stop_files(home / "cfg")
    write_config(home / "cfg")
    monkeypatch.setattr(daily, "clients", lambda s: pytest.fail("a paused run reads nothing"))
    assert daily.main(["run", "--scheduled"]) == 0
    assert "PAUSED" in (home / "data" / "report.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["config.env", "blocklist.txt"])
def test_a_doubled_ending_is_named(home, name):
    (home / "cfg" / name).rename(home / "cfg" / f"{name}.txt")
    with pytest.raises(intake.ConfigError, match=re.escape(f"{name}.txt")):
        common.load_settings()


@pytest.mark.parametrize("name", ["config.env", "blocklist.txt"])
def test_a_file_in_another_encoding_is_named(home, name):
    path = home / "cfg" / name
    path.write_bytes(path.read_text(encoding="utf-8").encode() + "# \u0438\u043c\u044f\n".encode("cp1251"))
    with pytest.raises(intake.IntakeError, match=re.escape(name)):
        safety.load_blocklist(common.load_settings().blocklist_file)


def test_a_byte_order_mark_from_notepad_is_accepted(home):
    for name in ("config.env", "blocklist.txt"):
        path = home / "cfg" / name
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    settings = common.load_settings()
    assert settings.posting and settings.intake.token == TOKEN
    assert "Bob" in safety.load_blocklist(settings.blocklist_file)


# --- 11: maintainers -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["MAINTAINER_DISCORD_IDS", "MAINTAINER_GITHUB_LOGINS"])
def test_no_live_posting_without_the_maintainers(home, key):
    w = World(home)
    write_config(home / "cfg", **{key: ""})
    assert statuses(w.post([w.reply()])) == ["stopped"] and w.discord.posts() == []


# --- 12: attachments -------------------------------------------------------------------------------------------------


def attachment(ident, name, size=100):
    return {"id": ident, "filename": name, "size": size, "url": f"https://cdn.discordapp.com/attachments/1/{ident}/{name}"}


def test_attached_logs_are_read_and_the_rest_is_named(home):
    files = [attachment("11", "crash.txt"), attachment("12", "logs.zip"), attachment("13", "photo.png"),
             attachment("14", "huge.txt", 10**9), attachment("15", "bad.zip"), attachment("../16", "x.txt")]
    settings = common.load_settings()
    tid, last = sf(1), sf(0.5)
    discord = FakeDiscord([thread(tid, last)], {tid: [msg(tid, OWNER, "crash", attachments=files), msg(last, OWNER, "?")]})
    discord.files = {files[0]["url"]: crash_report().encode("utf-16"),
                     files[1]["url"]: beta_zip({"boot.txt": crash_report()}),
                     files[4]["url"]: b"PK nonsense"}
    run = settings.runs / common.new_run_id()
    collect.run_collect(settings, {}, {}, run, client=discord, gh=None, sftp=None, deadline=LONG, save_sftp=QUIET,
                        log=QUIET)
    shown = json.loads((run / "input" / "threads.json").read_text())[0]["messages"][0]["attachments"]
    assert [("path" in a, "not_read" in a) for a in shown] == [(True, False)] * 2 + [(False, True)] * 4
    assert discord.downloads == [files[i]["url"] for i in (0, 1, 4)]
    assert all((run / "input" / a["path"]).exists() for a in shown[:2])
    entries = json.loads((run / "input" / "reports.json").read_text())
    assert {e["kind"] for e in entries} == {"attachment"} and entries[0]["parts"][0]["crashes"][0]["signal"] == "SIGSEGV"


@pytest.mark.parametrize("url", [
    "http://cdn.discordapp.com/a", "https://cdn.discordapp.com.evil.example/a", "https://evil.example/cdn.discordapp.com",
    "https://cdn.discordapp.com@evil.example/a", "https://cdn.discordapp.com:8443/a", "file:///etc/passwd", "None",
])
def test_only_the_file_hosts_of_discord_are_asked(monkeypatch, url):
    monkeypatch.setattr(common.urllib.request, "build_opener", lambda *a: pytest.fail("a request was made"))
    with pytest.raises(common.TriageError, match="address"):
        common.PublicDiscord("fake").download(url, 10, 5)


def test_download_has_a_limit_and_no_token(monkeypatch):
    asked = []

    class Opener:
        def open(self, request, timeout):
            asked.append(request)
            return io.BytesIO(b"x" * 100)

    monkeypatch.setattr(common.urllib.request, "build_opener", lambda *a: Opener())
    client, url = common.PublicDiscord("fake"), "https://cdn.discordapp.com/a"
    assert len(client.download(url, 100, 5)) == 100
    with pytest.raises(common.TriageError, match="too large"):
        client.download(url, 99, 5)
    assert "fake" not in str(asked[0].header_items())
    Opener.open = lambda *a, **k: (_ for _ in ()).throw(http.client.IncompleteRead(b""))
    with pytest.raises(common.TriageError, match="download failed"):
        client.download(url, 99, 5)


# --- 13 to 15: Windows and doctor ------------------------------------------------------------------------------------


def test_a_locked_file_is_tried_again(tmp_path, monkeypatch):
    real, left = common.os.replace, [2]

    def locked(source, target):
        if left[0]:
            left[0] -= 1
            raise PermissionError
        real(source, target)

    monkeypatch.setattr(common.os, "replace", locked)
    common.write_json(tmp_path / "a.json", {"a": 1})
    assert common.read_json(tmp_path / "a.json") == {"a": 1}
    left[0] = 10**6
    monkeypatch.setattr(common, "REPLACE_SECONDS", 0.3)
    with pytest.raises((OSError, intake.IntakeError)):
        common.write_json(tmp_path / "a.json", {"a": 2})


def test_a_file_error_in_one_source_leaves_the_others(home):
    w = World(home)
    w.discord.get = lambda *a, **k: (_ for _ in ()).throw(PermissionError("locked"))
    w.collect()
    assert "issue:7" in w.col["targets"] and [e for e in w.col["errors"] if e.startswith("Discord")]


def test_windows_task_has_no_window_and_waits_for_the_network(tmp_path):
    text = schedule.WINDOWS_SCRIPT.read_text(encoding="utf-8")
    for part in ("-RunOnlyIfNetworkAvailable", "-RestartCount", "-RestartInterval", "--env"):
        assert part in text
    python = tmp_path / "python.exe"
    assert schedule.windowless(str(python)) == str(python)
    (tmp_path / "pythonw.exe").touch()
    assert schedule.windowless(str(python)).endswith("pythonw.exe")


def test_children_get_no_window(monkeypatch):
    seen = {}
    real = subprocess.Popen

    def popen(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **{**kwargs, "creationflags": 0})

    monkeypatch.setattr(common, "NO_WINDOW", 0x08000000)
    monkeypatch.setattr(common.subprocess, "Popen", popen)
    common.run_process([sys.executable, "-c", ""], timeout=30)
    assert seen["creationflags"] & 0x08000000


def test_timer_environment_has_paths_and_no_token():
    kept = {"PATH": "/bin", "VCFG_DAILY_DATA_DIR": "/d", "CLAUDE_CONFIG_DIR": "/c"}
    assert schedule.timer_env({**kept, "DISCORD_BOT_TOKEN": "x"}) == kept


def test_saved_environment_reaches_the_scheduled_run(home, monkeypatch, tmp_path):
    for key in ("PATH", "VCFG_DAILY_DATA_DIR"):
        monkeypatch.setenv(key, common.os.environ[key])  # restored after the test
    common.write_json(tmp_path / "e.json", {"PATH": "/only/here", "VCFG_DAILY_DATA_DIR": str(tmp_path / "other"),
                                            "DISCORD_BOT_TOKEN": "x"})
    seen = {}
    monkeypatch.setattr(daily, "cmd_run", lambda s, *a: seen.update(data=s.data, path=common.os.environ["PATH"]) or True)
    assert daily.main(["run", "--scheduled", "--env", str(tmp_path / "e.json")]) == 0
    assert seen == {"data": tmp_path / "other", "path": "/only/here"} and "DISCORD_BOT_TOKEN" not in common.os.environ


def test_install_refuses_when_a_program_is_not_in_path(home, monkeypatch):
    monkeypatch.setattr(schedule.shutil, "which", lambda name: None if name == "gh" else "/bin/x")
    monkeypatch.setattr(schedule, "run_process", lambda *a, **k: pytest.fail("nothing may be installed"))
    with pytest.raises(common.TriageError, match="gh"):
        schedule.install(common.load_settings(), "09:30", False, QUIET)


def test_doctor_shows_the_error_of_git(home, monkeypatch, capsys):
    monkeypatch.setattr(analyse, "run_process", lambda *a, **k: common.Result(
        128, "", "fatal: detected dubious ownership in repository at 'x'\nTo add an exception"))
    settings = common.load_settings()
    assert daily.cmd_doctor(settings, common.Log(settings), (FakeDiscord(), None, None)) is False
    assert re.search(r"FAIL  repo: .*dubious ownership", capsys.readouterr().out)


# --- smaller ones ----------------------------------------------------------------------------------------------------


def test_marks_over_the_limit_and_failed_marks_wait_for_the_next_run(home):
    w = World(home)
    mark = [{"target": f"thread:{w.tid}", "mark": "in_progress"}]
    w.settings.max_marks = 0
    finish(w, w.post([], mark))
    w.settings.max_marks = 5
    works, w.discord.put = w.discord.put, lambda path: (_ for _ in ()).throw(intake.DiscordError("no", 500))
    restart(w)
    finish(w, w.post([], []))
    assert w.discord.calls == []
    w.discord.put = works
    restart(w)
    w.post([], [])
    assert [c[0] for c in w.discord.calls] == ["PUT"] and saved(w)["marks_todo"] == {}


def test_the_first_report_is_no_confirmation(home):
    w = World(home)
    w.post([], [{"target": f"thread:{w.tid}", "mark": "done", "proof": {"kind": "user_confirmed", "message_id": w.tid}}])
    assert w.discord.calls[0][1] == intake.reaction_path(w.tid, intake.REACTION_IN_PROGRESS)


def test_an_older_run_does_not_move_the_positions_back(home):
    w = World(home)
    old_run, old_col = w.run, w.col
    w.discord.messages[w.tid].append(msg(sf(0.1), OWNER, "one more"))
    w.discord.messages[GENERAL].append(msg(sf(0.1), OTHER, "one more"))
    w.gh.issues[7]["updatedAt"] = "2999-01-01T00:00:00Z"
    w.collect()
    finish(w, w.post([]))
    before = json.loads(json.dumps(w.state["chat"]))
    w.run, w.col = old_run, old_col
    finish(w, w.post([]))
    assert w.state["chat"] == before


def test_long_names_get_short_and_a_failed_write_is_not_settled(home, monkeypatch, tmp_path):
    archive = write_zip(tmp_path / "a.zip", ("a" * 100 + "/" + "b" * 100 + ".txt", "x"))
    names = [p.name for p in unpack.unpack(archive, tmp_path / "out", unpack.Budget())]
    assert len(names[0]) <= unpack.MAX_NAME and names[0].endswith(".txt")
    name = beta_path()
    assert len(reports.parse_path(name).local_name) < len(name)
    monkeypatch.setattr(unpack, "_write", lambda *a: (_ for _ in ()).throw(unpack.NotWritten("FileNotFoundError")))
    state = None
    for n in range(reports.MAX_TRIES):
        out, entries, state = collect_server(home, {name: beta_zip({"a.txt": "x"})}, state)
        assert entries == [] and (name in state["pending"]) is (n < reports.MAX_TRIES - 1)
    assert "given up" in out["skipped"]["reports"][0]["reason"]


def test_plan_is_sorted_by_priority():
    merged = plan.merge({"items": [item(id="aa-low", priority="low"), item(id="bb-none"), item(id="cc-odd", priority=["x"]),
                                   item(id="dd-high", title="Boss crash", priority="high")]}, {}, COLLECTED, DAY)
    assert {i["id"]: i["priority"] for i in merged["items"]} == {
        "aa-low": "low", "bb-none": "medium", "cc-odd": "medium", "dd-high": "high"}
    text = plan.render(merged)
    assert text.index("Boss crash") < text.index("Arena crash")


@pytest.mark.parametrize("command", ["collect", "analyse"])
def test_dry_run_is_only_offered_where_it_means_something(command):
    with pytest.raises(SystemExit):
        daily.build_parser().parse_args([command, "--dry-run", *(["--run", "x"] if command == "analyse" else [])])


def test_a_second_run_does_not_touch_the_report(home):
    settings = common.load_settings()
    common.write_text(settings.data / "report.md", "written by the other run\n")
    with common.RunLock(settings.data / "run.lock"):
        assert daily.main(["run"]) != 0
    assert (settings.data / "report.md").read_text(encoding="utf-8") == "written by the other run\n"


def test_a_source_that_is_not_configured_is_a_failure_in_part(home, monkeypatch):
    w = World(home)
    analysed(monkeypatch, w)
    sources = (None, w.gh, None)
    assert daily.cmd_run(w.settings, Namespace(scheduled=False, dry_run=True), QUIET, sources) is False


# --- a maintainer handles it -----------------------------------------------------------------------------------------


def test_thread_where_a_maintainer_wrote_lately_gets_no_reply(home):
    w = World(home, extra=[msg(sf(0.8), TEAM, "Please send the log id.")])
    res = w.post([w.reply()])
    assert statuses(res) == ["skipped"] and w.discord.posts() == []


def test_since_hours_restarts_the_read_positions():
    now = datetime.now(UTC)
    state = {"chat": {"floor": "1", "issues_from": "2026-01-01T00:00:00Z", "threads": {"5": "9"}, "channels": {},
                      "issues": {}}}
    collect.restart_chat(state, 24, now)
    chat = state["chat"]
    assert chat["threads"] == {} and chat["issues_from"] == f"{now - timedelta(hours=24):%Y-%m-%dT%H:%M:%SZ}"
    assert abs(intake.snowflake_time(chat["floor"]) - (now - timedelta(hours=24))) < timedelta(seconds=1)
