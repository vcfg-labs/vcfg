"""The local memory of users: console ids from quoted logs, their newest archives, setup answers."""

import json
import stat
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_daily_triage import (
    LONG, OWNER, QUIET, FakeDiscord, FakeServer, World, beta_zip, crash_report, home, make_sftp, msg, server_files, sf,
    thread,
)

from daily_triage import collect, common, daily, users

__all__ = ["home"]
CONSOLE = "AB12CD34"


def beta(hours: float, ident: str) -> tuple[str, bytes]:
    stamp = f"{datetime.now(UTC) + timedelta(hours=hours):%Y%m%d_%H%M%S}"
    return (f"beta/ab12cd34/{stamp}_ab12cd34_v2.38-beta2_CUSA00002+1_{ident}.zip",
            beta_zip({"boot-CUSA00002.txt": crash_report(cusa="CUSA00002")}))


def collect_thread(home, server, sftp_state, text):
    """One forum thread of OWNER with `text`; the first pass is not there, so the ids in the text are used."""
    settings, tid = common.load_settings(), sf(1)
    discord = FakeDiscord([thread(tid, tid, name="Help")], {tid: [msg(tid, OWNER, text)]})
    run = settings.runs / f"{datetime.now(UTC) + timedelta(seconds=len(list(settings.runs.glob('*')))):%Y%m%dT%H%M%SZ}"
    out = collect.run_collect(settings, {}, sftp_state, run, client=discord, gh=None, sftp=make_sftp(home, server),
                              deadline=LONG, save_sftp=QUIET, log=QUIET)
    return out, run, common.read_json(settings.users_file, {})


def test_a_quoted_log_links_its_author_to_the_console(home):
    out, _, memory = collect_thread(home, FakeServer(server_files()), {}, "it crashes, log #2BBB22")
    user = memory[OWNER]
    assert user["vcfg_ids"] == [CONSOLE] and user["games"] == ["CUSA00002"]
    assert [x["id"] for x in user["log_ids"]] == ["2BBB22"] and user["log_ids"][0]["cusa"] == "CUSA00002"
    assert out["people"] == {"U1": OWNER}


def test_a_known_user_gets_the_newest_archives_of_the_console_on_a_later_run(home):
    server, sftp_state = FakeServer(server_files()), {}
    collect_thread(home, server, sftp_state, "it crashes, log #2BBB22")
    server.files.update(dict([beta(1, "3CCC33"), beta(2, "4DDD44"), beta(-48, "5EEE55")]))
    server.mtimes["beta/ab12cd34"] = "Dec 28 10:00"
    _, run, _ = collect_thread(home, server, sftp_state, "still crashes after a reboot")
    ids = [e["id"] for e in json.loads((run / "input" / "reports.json").read_text(encoding="utf-8"))]
    assert {"4DDD44", "3CCC33"} <= set(ids) and not {"2BBB22", "5EEE55"} & set(ids)

    shown = (run / "input" / "users.json").read_text(encoding="utf-8")
    assert OWNER not in shown and CONSOLE.casefold() not in shown.casefold()
    data = json.loads(shown)
    assert list(data) == ["U1"] and data["U1"]["known_log_ids"] == ["2BBB22"] and data["U1"]["has_vcfg_id"] is True


def setup_world(home, answer):
    w = World(home)
    label = next(k for k, v in w.col["people"].items() if v == OWNER)
    common.write_json(w.run / "output" / "users.json", answer(label))
    return w, label


def test_stated_setup_is_kept_after_a_finished_run_only(home):
    w, label = setup_world(home, lambda u: {u: {"loader": "GoldHEN BinLoader", "goldhen": "2.4b18", "entry": None}})
    daily.finish(w.settings, w.state, w.run, [], True, QUIET)
    assert not w.settings.users_file.exists()
    daily.finish(w.settings, w.state, w.run, [], False, QUIET)
    setup = common.read_json(w.settings.users_file)[OWNER]["setup"]
    assert (setup["loader"], setup["goldhen"], setup["entry"]) == ("GoldHEN BinLoader", "2.4b18", None)


def test_bad_setup_answers_are_dropped_with_a_log_line(home):
    w, label = setup_world(home, lambda u: {
        "U99": {"entry": "browser"}, u: {"goldhen": "2.4b18 " * 4}, "U2": {"entry": "usb"},
        "U3": {"loader": ["x"]}})
    lines = []
    daily.finish(w.settings, w.state, w.run, [], False, lines.append)
    assert not w.settings.users_file.exists() and len(lines) == 4
    assert all("output users.json" in line for line in lines) and not any(OWNER in line for line in lines)

    (w.run / "output" / "users.json").write_text("not json", encoding="utf-8")
    daily.finish(w.settings, w.state, w.run, [], False, lines.append)
    assert not w.settings.users_file.exists() and "not readable JSON" in lines[-1]


def test_old_setup_and_old_users_are_forgotten(home):
    now = datetime.now(UTC)
    old, recent = users.stamp(now - timedelta(days=31)), users.stamp(now - timedelta(days=29))
    base = {"vcfg_ids": [], "log_ids": [], "games": []}
    path = common.load_settings().users_file
    common.write_json(path, {
        "1": {**base, "seen": recent, "setup": {"loader": None, "goldhen": "2.4b18", "entry": "bluray", "time": old}},
        "2": {**base, "seen": recent, "setup": {"loader": None, "goldhen": "2.4b18", "entry": "bluray", "time": recent}},
        "3": {**base, "seen": users.stamp(now - timedelta(days=181))}})
    memory = users.load(path, now)
    assert sorted(memory) == ["1", "2"] and "setup" not in memory["1"] and memory["2"]["setup"]["entry"] == "bluray"


@pytest.mark.skipif(common.IS_WINDOWS, reason="POSIX file modes")
def test_users_file_is_private(home):
    path = common.load_settings().users_file
    users.save(path, {"1": {"vcfg_ids": [], "log_ids": [], "games": [], "seen": users.stamp(datetime.now(UTC))}},
               datetime.now(UTC))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
