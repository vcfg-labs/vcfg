"""Tests with fakes only: no network, no real log and no real id."""

import io
import json
import re
import shutil
import stat
import subprocess
import sys
import zipfile
from argparse import Namespace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from daily_triage import analyse, collect, common, crashes, daily, plan, post, reports, safety, schedule, unpack
from discord_intake import intake

BOT, OWNER, OTHER, TEAM = "900", "501", "502", "700"
FORUM, GUILD, GENERAL = "111", "222", "333"
HOST = "files.example.invalid"
TOKEN = "fake-token-value"
QUIET = lambda message: None  # noqa: E731
LONG = common.Deadline(60)


def sf(days_ago: float, seq: int = 0) -> str:
    return str(int(intake.snowflake_at(datetime.now(UTC) - timedelta(days=days_ago))) + seq)


def iso(days_ago: float) -> str:
    return f"{datetime.now(UTC) - timedelta(days=days_ago):%Y-%m-%dT%H:%M:%SZ}"


def msg(mid: str, author: str, text: str, **extra) -> dict:
    return {"id": mid, "type": 0, "author": {"id": author, "bot": author == BOT}, "content": text, **extra}


CRASH_LINE = ("=== CRASH SIGSEGV (sig=11 code=1) at 12.345s | flips=750 vo_flips=0 in_submit=0 alloc_fail=0 shave=0 "
              "tight=0 | tid=100001 'Submit thread 2' ===")


def crash_report(rip="    uc[28] (+0x0e0) = 0x0000000000634567  -> eboot.bin+0x234567", line=CRASH_LINE,
                 cusa="CUSA00001", version="2.37") -> str:
    return (f"# VCFG TELEMETRY REPORT #AAAA11\n# UTC: 2026-12-27\n# Title: {cusa} | Kind: crash | Version: {version}\n"
            f"# Summary: {line}\n\nconsole: neo=1\nfirmware: 14.020.001\n\"apply_reason\":\"NO_MBUF\"\n{line}\n"
            "VM_QUERY(RIP):     va=0x400000..0x4b70000 prot=0x5 name='executable'\n"
            "FG_STATE: res=1 ngame=3 mbuf_state=1 gpu_state=1 pcopy=0/0 safe=1/1\n" + rip + "\n")


@pytest.fixture
def home(tmp_path, monkeypatch):
    cfg, data = tmp_path / "cfg", tmp_path / "data"
    cfg.mkdir()
    monkeypatch.setenv("VCFG_DAILY_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("VCFG_DAILY_DATA_DIR", str(data))
    for key in ("DISCORD_BOT_TOKEN", "POSTING", "SFTP_HOST"):
        monkeypatch.delenv(key, raising=False)
    write_config(cfg)
    monkeypatch.setattr(analyse, "claude_binary", lambda: (_ for _ in ()).throw(common.TriageError("no claude here")))
    (cfg / "blocklist.txt").write_text("# names\nJohnny Example\nBob\n", encoding="utf-8")
    return tmp_path


def write_config(cfg: Path, **extra) -> None:
    values = {"DISCORD_BOT_TOKEN": TOKEN, "DISCORD_GUILD_ID": GUILD, "DISCORD_FORUM_CHANNEL_ID": FORUM,
              "DISCORD_GENERAL_CHANNEL_ID": GENERAL, "SFTP_HOST": HOST, "SFTP_USER": "tester",
              "SFTP_KEY": str(cfg / "id_test"), "MAINTAINER_DISCORD_IDS": TEAM, "MAINTAINER_GITHUB_LOGINS": "teamdev",
              "POSTING": "on", **extra}
    path = cfg / "config.env"
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    path.chmod(0o600)


class FakeDiscord:
    def __init__(self, threads=(), messages=None):
        self.threads, self.messages, self.calls, self.fail = list(threads), messages or {}, [], None
        self.files, self.downloads, self.forbidden = {}, [], set()
        self.guild, self.denied = {}, {}
        self.channels = [{"id": FORUM, "type": 15, "name": "bug-reports", "available_tags": [{"id": "1", "name": "Crash"}]},
                         {"id": GENERAL, "type": 0, "name": "general"}]

    def get(self, path, params=None):
        if path == "/users/@me":
            return {"id": BOT}
        if path == f"/guilds/{GUILD}":
            if self.guild is None:
                raise intake.DiscordError("Discord API error HTTP 500", 500)
            return self.guild
        if path == f"/guilds/{GUILD}/channels":
            return [{**c, "last_message_id": max((m["id"] for m in self.messages.get(c["id"], [])), key=int, default=None)}
                    for c in self.channels]
        if path.split("/")[2] in self.forbidden:
            raise intake.DiscordError("Discord API error HTTP 403", 403)
        if path.endswith("/threads/active"):
            return {"threads": [{**t, "last_message_id": max((m["id"] for m in self.messages.get(t["id"], [])), key=int,
                                                             default=t["last_message_id"])} for t in self.threads]}
        if path.endswith("/archived/public"):
            return {"threads": [], "has_more": False}
        m = re.fullmatch(r"/channels/(\d+)/messages", path)
        if m:
            found = [x for x in self.messages.get(m[1], []) if int(x["id"]) > int((params or {}).get("after", 0))]
            return sorted(found, key=lambda x: int(x["id"]))[:100]
        m = re.fullmatch(r"/channels/(\d+)/messages/(\d+)", path)
        if m:
            return next(x for x in self.messages[m[1]] if x["id"] == m[2])
        m = re.fullmatch(r"/channels/(\d+)", path)
        return next((t for t in self.threads if t["id"] == m[1]), {})

    def post(self, path, body):
        self.calls.append(("POST", path, body))
        if self.fail == "before":
            raise intake.DiscordError("Discord request failed")
        channel = path.split("/")[2]
        if channel in self.denied:
            raise intake.DiscordError("Discord API error HTTP 403", 403, self.denied[channel])
        self.messages.setdefault(channel, []).append(msg(sf(0, len(self.calls)), BOT, body["content"]))
        if self.fail == "after":
            raise intake.DiscordError("Discord request failed")
        if self.fail == "refused":
            self.messages[channel].pop()
            raise intake.DiscordError("Discord API error HTTP 403", 403)

    def put(self, path):
        self.calls.append(("PUT", path, None))

    def delete(self, path):
        self.calls.append(("DELETE", path, None))

    def download(self, url, limit, seconds):
        self.downloads.append(url)
        return self.files[url]

    def posts(self):
        return [c for c in self.calls if c[0] == "POST"]


class FakeGh:
    repo = "vcfg-labs/vcfg"

    def __init__(self, issues=(), releases=()):
        self.issues, self.release_list, self.calls = {i["number"]: i for i in issues}, list(releases), []
        self.fail_close = False

    def list_issues(self, *extra, limit=500):
        label = extra[extra.index("--label") + 1] if "--label" in extra else None
        return [i for i in self.issues.values() if not label or label in {lb["name"] for lb in i["labels"]}]

    def view_issue(self, number):
        return self.issues[number]

    def releases(self):
        return self.release_list

    def add_comment(self, number, body):
        self.calls.append(("comment", number, body))
        self.issues[number]["comments"].append(comment("ourbot", body, 0, ours=True))

    def add_label(self, number, label):
        self.calls.append(("label", number, label))
        self.issues[number]["labels"].append({"name": label})

    def remove_label(self, number, label):
        self.calls.append(("unlabel", number, label))
        self.issues[number]["labels"] = [lb for lb in self.issues[number]["labels"] if lb["name"] != label]

    def close_issue(self, number):
        if self.fail_close:
            raise intake.GhError("gh issue close failed")
        self.calls.append(("close", number, None))
        self.issues[number]["state"] = "CLOSED"


def comment(login, body, days_ago, ours=False):
    return {"author": {"login": login}, "body": body, "createdAt": iso(days_ago), "viewerDidAuthor": ours,
            "authorAssociation": "NONE"}


def issue(number, comments=(), labels=(), days_ago=0.5, author="user1", state="OPEN"):
    return {"number": number, "title": "Crash CUSA00001", "body": "It crashes, log #AAAA11", "author": {"login": author},
            "labels": [{"name": n} for n in labels], "state": state, "createdAt": iso(30), "updatedAt": iso(days_ago),
            "comments": list(comments)}


def thread(tid, last, **extra):
    return {"id": tid, "parent_id": FORUM, "owner_id": OWNER, "name": "Crash CUSA00001", "last_message_id": last,
            "applied_tags": ["1"], "thread_metadata": {}, **extra}


# --- crash parsing -----------------------------------------------------------------------------------------------


def test_crash_line_in_header_and_dump_is_one_crash():
    found = crashes.parse_crashes(crash_report())
    assert len(found) == 1
    assert found[0] == {"signal": "SIGSEGV", "code": 1, "at_s": 12.345, "tid": "100001", "thread": "Submit thread 2",
                        "flips": 750, "alloc_fail": 0, "place": "eboot.bin+0x234567"}


@pytest.mark.parametrize("rip, place", [
    ("uc[28] (+0x0e0) = 0x0000000000634567  -> eboot.bin[seg1]+0x10", "eboot.bin[seg1]+0x10"),
    ("uc[28] (+0x0e0) = 0x0000000000400010", "executable+0x10"),
    ("nothing", "executable"),
])
def test_crash_place(rip, place):
    assert crashes.parse_crashes(crash_report(rip))[0]["place"] == place


def test_report_summary_fields():
    got = crashes.summarise_report(crash_report())
    assert (got["cusa"], got["version"], got["model"], got["firmware"]) == ("CUSA00001", "2.37", "pro", "14.020.001")
    assert got["fg_state"] == "mbuf=1 gpu=1 safe=1/1" and got["reasons"] == ["NO_MBUF"]


def test_groups_join_worker_threads_and_drop_a_repeated_dump():
    one = {**crashes.summarise_report(crash_report()), "id": "AAAAA1"}
    again = {**one, "id": "AAAAA2"}
    other = {**crashes.summarise_report(crash_report(line=CRASH_LINE.replace("12.345", "40.1").replace("d 2'", "d 3'"))),
             "id": "AAAAA3", "version": "2.38-beta2"}
    groups = crashes.group_crashes([one, again, other])
    assert len(groups) == 1 and groups[0]["count"] == 2 and groups[0]["thread"] == "Submit thread N"
    assert groups[0]["versions"] == {"2.37": 1, "2.38-beta2": 1} and groups[0]["log_ids"] == ["AAAAA1", "AAAAA3"]


def test_log_ids_in_chat():
    assert crashes.find_log_ids("see #123456 and #aaaa11, log id: DDDD44") == ["123456", "AAAA11", "DDDD44"]
    assert crashes.find_log_ids("crash facade, https://x/y#123456, #1234567, <#123456>") in ([], ["123456"])
    assert crashes.find_log_ids("a crash facade") == []


# --- SFTP --------------------------------------------------------------------------------------------------------


class FakeServer:
    """Answers the batch text like OpenSSH sftp: echoes each command, then the server's long names."""

    def __init__(self, files: dict[str, bytes], mtime="Dec 27 16:41"):
        self.files, self.mtimes, self.default, self.batches, self.stop_after = files, {}, mtime, [], None

    def __call__(self, args, *, stdin="", timeout, cwd=None, env=None):
        assert args[0] == "sftp" and "StrictHostKeyChecking=yes" in args
        self.batches.append(stdin)
        out = []
        for n, line in enumerate(stdin.splitlines()):
            assert line.startswith(('-ls -l "', '-get "'))
            out.append(f"sftp> {line}")
            if self.stop_after is not None and n >= self.stop_after:
                out.append("-rw-r--r--    1 a    a        5 Dec 27 16:")
                return common.Result(None, "\n".join(out), "")
            path = line.split('"')[1].removeprefix("reports").strip("/")
            if line.startswith("-get"):
                (cwd / line.split('"')[3]).write_bytes(self.files[path])
                continue
            prefix = f"{path}/" if path else ""
            names = {f[len(prefix):].split("/")[0] for f in self.files if f.startswith(prefix)}
            for name in sorted(names):
                full = prefix + name
                is_dir = full not in self.files
                size = 4096 if is_dir else len(self.files[full])
                out.append(f"{'d' if is_dir else '-'}rw-r--r--    1 srv      srv    {size:8} "
                           f"{self.mtimes.get(full, self.default)} {name}")
        return common.Result(0, "\n".join(out) + "\n", "")

    def listed(self):
        return [x.split('"')[1] for b in self.batches for x in b.splitlines() if x.startswith("-ls")]


def today_name(kind="crash", ident="AAAA11", days_ago=0.1):
    return f"{datetime.now(UTC) - timedelta(days=days_ago):%Y%m%d_%H%M%S}_{kind}_{ident}.txt"


def beta_zip(members: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in members.items():
            zf.writestr(name, text)
    return buf.getvalue()


def server_files():
    stamp = f"{datetime.now(UTC):%Y%m%d_%H%M%S}"
    return {
        f"CUSA00001/{today_name()}": crash_report().encode(),
        f"CUSA00001/{today_name('manual', 'BBBBB1', 40)}": b"old manual",
        "CUSA00001/../evil.txt": b"x", "tg_chats.json": b"{}", "CUSA00001/notes.txt": b"x",
        f"beta/ab12cd34/{stamp}_ab12cd34_v2.38-beta2_CUSA00002+1_2BBB22.zip":
            beta_zip({"boot-CUSA00002.txt": crash_report(cusa="CUSA00002"), "manifest.txt": "ok"}),
        f"beta/ab12cd34/{stamp}_ab12cd34_v2.38-beta2_CUSA00002+1_2BBB22.zip.meta.txt": b"meta",
    }


def make_sftp(home, server):
    return reports.Sftp(common.load_settings(), runner=server)


def test_path_filter():
    good = reports.parse_path("beta/ab12cd34/20260102_030405_ab12cd34_v2.37_CUSA00001+17_2BBB22.zip")
    assert (good.id, good.version, good.console, good.folder_cusa) == ("2BBB22", "2.37", "AB12CD34", "CUSA00001")
    assert reports.parse_path("CUSA00001/20260102_030406_manual_CCCC33.txt").kind == "manual"
    for bad in ("CUSA00001/../x", 'CUSA00001/20260102_030406_manual_CCCC33.txt"', "tg_chats.json",
                "beta/x/20260102_030405_ab12cd34_v2.37_CUSA00001_2BBB22.zip", "CUSA00001/a\n.txt"):
        assert reports.parse_path(bad) is None


def test_only_changed_folders_are_listed(home):
    server, state = FakeServer(server_files()), {}
    sftp = make_sftp(home, server)
    assert reports.refresh_index(sftp, state, 3, LONG, QUIET) == []
    assert sorted(state["index"]) == ["2BBB22", "AAAA11", "BBBBB1"]
    for _ in range(2):  # once more because of the one minute resolution, then never again
        server.batches.clear()
        reports.refresh_index(sftp, state, 3, LONG, QUIET)
    assert server.listed() == ["reports", "reports/beta"]
    server.mtimes["CUSA00001"] = "Dec 27 17:00"
    server.batches.clear()
    reports.refresh_index(sftp, state, 3, LONG, QUIET)
    assert server.listed() == ["reports", "reports/beta", "reports/CUSA00001"]


def test_old_folders_are_not_listed_on_the_first_run(home):
    server, state = FakeServer(server_files()), {}
    old = datetime.now(UTC) - timedelta(days=60)
    server.mtimes["CUSA00001"] = f"{old:%b %d %H:%M}"
    reports.refresh_index(make_sftp(home, server), state, 3, LONG, QUIET)
    assert "reports/CUSA00001" not in server.listed()
    found = reports.find_quoted(make_sftp(home, server), state, {"BBBBB1": {"CUSA00001"}, "FFFFFF": set()}, LONG, QUIET)
    assert list(found) == ["BBBBB1"]


def test_listing_resumes_after_a_time_limit():
    calls = []

    class Slow:
        def list_folders(self, folders, timeout):
            calls.append(folders)
            entry = [reports.Entry("x", False, 1, "Dec 27 16:41")]
            return ({f: entry for f in folders[:-1] or folders}, "time limit" if len(folders) > 1 else "")

    folders = [f"CUSA{n:05}" for n in range(60)]
    got = reports.list_many(Slow(), folders, LONG, QUIET)
    assert set(got) == set(folders)
    assert sum(map(len, calls)) < 70  # finished folders are not asked again


def test_cut_listing_is_not_taken_as_complete(home):
    server = FakeServer(server_files())
    server.stop_after = 1
    listing, error = make_sftp(home, server).list_folders(["CUSA00001", "beta", "beta/ab12cd34"], 5)
    assert list(listing) == ["CUSA00001"] and error == "time limit"


def test_sftp_error_text_hides_the_server():
    text = reports.describe_failure(f"tester@{HOST}: Permission denied (publickey).")
    assert HOST not in text and "key" in text


def requested(state):
    return sorted(p for paths in state["index"].values() for p in paths if not p.endswith("manual_BBBBB1.txt"))


def test_download_limits_keep_the_rest(home):
    server, state = FakeServer(server_files()), {}
    sftp, settings = make_sftp(home, server), common.load_settings()
    reports.refresh_index(sftp, state, 3, LONG, QUIET)
    settings.max_report_files = 1
    done, skipped = reports.download_reports(sftp, state, requested(state), home / "raw", settings, LONG, QUIET)
    assert [f.kind for f in done] == ["crash"] and "MAX_REPORT_FILES" in skipped[0]["reason"]


def test_old_report_state_is_dropped_without_an_error(home):
    state = {"floor": "20261228_000000", "newest": "20261229_000000",
             "pending": {"CUSA00001/20261229_100000_crash_AAAAAA.txt": {"size": 1, "tries": 0}}}
    reports.refresh_index(make_sftp(home, FakeServer(server_files())), state, 3, LONG, QUIET)
    assert "pending" not in state and "newest" not in state and "AAAA11" in state["index"]


def test_newest_crashes_of_a_game():
    paths = [f"CUSA00009/2026122{n}_100000_crash_AAAA0{n}.txt" for n in range(5)]
    state = {"index": {"AAAA0" + p[-5]: [p] for p in paths}}
    state["index"]["BBBB01"] = ["CUSA00009/20261229_100000_manual_BBBB01.txt"]
    state["index"]["CCCC01"] = ["CUSA00001/20261229_100000_crash_CCCC01.txt"]
    assert reports.newest_crashes(state, "CUSA00009") == paths[:1:-1]
    assert reports.newest_crashes(state, "CUSA00042") == []


def test_download_with_a_wrong_size_is_refused(home):
    server, state = FakeServer(server_files()), {}
    sftp, settings = make_sftp(home, server), common.load_settings()
    reports.refresh_index(sftp, state, 3, LONG, QUIET)
    server.files = {k: v + b"grown" for k, v in server.files.items()}
    done, skipped = reports.download_reports(sftp, state, requested(state), home / "raw", settings, LONG, QUIET)
    assert not done and len(skipped) == 2 and not list((home / "raw").iterdir())


@pytest.mark.skipif(not shutil.which("sftp"), reason="no OpenSSH sftp here")
def test_real_sftp_client_against_a_local_server_process(home):
    candidates = ["/usr/lib/openssh/sftp-server", "/usr/libexec/openssh/sftp-server", "/usr/libexec/sftp-server",
                  *map(str, Path("/snap").glob("core2*/*/usr/lib/openssh/sftp-server"))]
    binary = next((c for c in candidates if Path(c).is_file() and subprocess.run(
        ["sftp", "-q", "-b", "-", "-D", c], input="pwd\n", capture_output=True, text=True,
        check=False).returncode == 0), None)
    if not binary:
        pytest.skip("no sftp-server program here")
    root = home / "srv"
    for name, data in server_files().items():
        if ".." not in name:
            (root / "reports" / name).parent.mkdir(parents=True, exist_ok=True)
            (root / "reports" / name).write_bytes(data)
    write_config(home / "cfg", SFTP_ROOT=str(root / "reports"))
    settings = common.load_settings()

    class Local(reports.Sftp):
        def args(self):
            return ["sftp", "-q", "-b", "-", "-D", binary]

    state = {}
    reports.refresh_index(Local(settings), state, 3, LONG, QUIET)
    done, skipped = reports.download_reports(Local(settings), state, requested(state), home / "raw", settings, LONG,
                                             QUIET)
    assert sorted(f.id for f in done) == ["2BBB22", "AAAA11"] and not skipped


# --- archives ----------------------------------------------------------------------------------------------------


def write_zip(path: Path, *members) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members:
            zf.writestr(name, data)
    return path


@pytest.mark.parametrize("name", ["../x.txt", "/etc/x.txt", "a/../../x.txt", "C:/x.txt", "a\\x.txt", "con.txt",
                                  "x.txt:ads", "x.txt.", " x.txt", "a//x.txt", "x\u202etxt.txt"])
def test_unsafe_names_reject_the_archive(tmp_path, name):
    archive = write_zip(tmp_path / "a.zip", ("good.txt", "x"), (zipfile.ZipInfo(name), "x"))
    with pytest.raises(unpack.UnsafeArchive):
        unpack.unpack(archive, tmp_path / "out", unpack.Budget())
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.zip"]


def test_links_duplicates_bombs_and_broken_archives_are_refused(tmp_path, monkeypatch):
    link = zipfile.ZipInfo("link.txt")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    bad = [write_zip(tmp_path / "link.zip", (link, "/etc/passwd")),
           write_zip(tmp_path / "bomb.zip", ("a.txt", b"0" * 3_000_000)),
           write_zip(tmp_path / "case.zip", ("a.txt", "1"), ("A.txt", "2")),
           write_zip(tmp_path / "many.zip", *((f"{i}.txt", "x") for i in range(unpack.MAX_FILES + 1)))]
    (tmp_path / "broken.zip").write_bytes(b"PK\x03\x04 nonsense")
    for archive in [*bad, tmp_path / "broken.zip"]:
        with pytest.raises(unpack.UnsafeArchive):
            unpack.unpack(archive, tmp_path / "out", unpack.Budget())
        assert not (tmp_path / "out").exists()
    monkeypatch.setattr(unpack, "MAX_TOTAL_BYTES", 10)
    with pytest.raises(unpack.UnsafeArchive):
        unpack.unpack(write_zip(tmp_path / "sum.zip", ("a.txt", "123456"), ("b.txt", "123456")), tmp_path / "out",
                      unpack.Budget())


def test_only_text_is_unpacked(tmp_path):
    archive = write_zip(tmp_path / "a.zip", ("logs/boot.txt", "x"), ("run.exe", "x"), ("in.zip", "x"), ("a.py", "x"))
    assert [p.name for p in unpack.unpack(archive, tmp_path / "out", unpack.Budget())] == ["logs__boot.txt"]


# --- text filter -------------------------------------------------------------------------------------------------


GOOD = ("Thanks for the log #123456. The crash in Example Game (CUSA00001) is at eboot.bin+0x234567, 60 FPS mode.\n"
        "Please copy the plugin to /data/vcfg or /mnt/usb0 and try v2.38-beta2:\n"
        "https://github.com/vcfg-labs/vcfg/releases/tag/v2.38. Does 1920x1080 at 12:30:45 work?")


def check(text, limit=1500):
    return safety.problems(text, common.load_settings(), safety.load_blocklist(common.load_settings().blocklist_file), limit)


def test_a_normal_reply_passes(home):
    assert check(GOOD) == []
    assert check(f"See https://discord.com/channels/{GUILD}/{FORUM}.") == []


@pytest.mark.parametrize("text", [
    "hi <@501>", "hi @everyone", "hi @somebody", "<#333>", "<@&12>", "mail a.b@example.org", "at 10.20.30.40", "at fe80::1:2:3",
    f"host {HOST}", f"HOST {HOST.upper()}", "see /home/user/x", "C:\\Users\\x", "~/x", "/tmp/x", "\\\\server\\share",
    "%APPDATA%\\x", "in classic/source/main.c:12", "main.c", "tools/x.py", "vcfg-dev", "https://github.com/Melnikoff07/vcfg-dev",
    "https://github.com/vcfg-labs/vcfg-evil", "https://github.com/vcfg-labs/vcfg/../x", "https://evil.example/x",
    "http://github.com/vcfg-labs/vcfg", "https://github.com/vcfg-labs/vcfg/%2e%2e/x", "https://github.com@evil.io/x",
    "go to evil.com", "discord.gg/abc", "other/repo#12", "ghp_" + "a" * 30, "sk-ant-" + "a" * 30, "token: abcdef123456",
    "-----BEGIN OPENSSH", "M" + "a" * 25 + "." + "b" * 6 + "." + "c" * 30, "console ab12cd34", "a" * 39 + "1",
    "hidden\u200btext", "rtl\u202e", "bell\x07", "<!-- x -->", "hello Bob!", "johnny example", "J.o.h.n.n.y-E.x.a.m.p.l.e",
    "ＢＯＢ", "", "   ", None, 5, "a" * 1501,
])
def test_blocked_texts(home, text):
    assert check(text), text


def test_filter_reasons_do_not_repeat_the_value(home):
    assert not any(HOST in p or TOKEN in p for p in check(f"{HOST} {TOKEN}"))
    assert "Bobsleigh" and check("Bobsleigh is fine") == []


def test_public_repo_links_pass_and_the_private_repo_is_blocked(home):
    assert check("See https://github.com/vcfg-labs/vcfg/issues/1 for vcfg-labs/vcfg#1.") == []
    for text in ("vcfg-dev", "Melnikoff07/vcfg-dev", "VCFG-DEV"):
        assert "private repository" in check(text)


# --- channels ----------------------------------------------------------------------------------------------------


def add_channel(w, ident, name, kind=0, text="it lags, help?"):
    w.discord.channels.append({"id": ident, "type": kind, "name": name})
    w.discord.messages[ident] = [msg(sf(0.3), OTHER, text)]


def shown_channels(w):
    return json.loads((w.run / "input" / "channels.json").read_text())


def test_all_text_channels_are_read_but_not_excluded_announcement_or_unreadable(home):
    write_config(home / "cfg", DISCORD_EXCLUDE_CHANNEL_IDS="601, 602")
    w = World(home)
    for ident, name, kind in (("600", "help", 0), ("601", "rules", 0), ("602", "off-topic", 0),
                              ("603", "news", 5), ("604", "staff", 0)):
        add_channel(w, ident, name, kind)
    w.discord.forbidden.add("604")
    w.collect()
    assert set(shown_channels(w)) == {f"channel:{GENERAL}", "channel:600"} == set(w.col["channels"])
    assert shown_channels(w)["channel:600"]["name"] == "help" and w.col["errors"] == ["SFTP: not configured"]


def test_rules_and_updates_channels_of_the_server_are_left_out(home):
    w = World(home)
    add_channel(w, "600", "rules")
    add_channel(w, "601", "mods")
    w.discord.guild = {"rules_channel_id": "600", "public_updates_channel_id": "601"}
    w.collect()
    assert set(shown_channels(w)) == {f"channel:{GENERAL}"}
    assert "left out automatically: #rules, #mods" in daily._check_discord(w.settings, w.discord)


def test_unreadable_server_settings_do_not_stop_the_collection(home):
    w = World(home)
    w.discord.guild = None
    w.collect()
    assert f"channel:{GENERAL}" in shown_channels(w) and w.col["errors"] == ["SFTP: not configured"]
    assert "could not be read" in daily._check_discord(w.settings, w.discord)


@pytest.mark.parametrize("code", [50001, 50013])
def test_no_permission_is_skipped_until_new_messages(home, code):
    w = World(home)
    ids = ["600", "601", "602", "603"]
    for ident in ids:
        add_channel(w, ident, f"c{ident}")
    w.discord.denied = dict.fromkeys(ids[:3], code)
    w.collect()
    res = w.post([{"target": f"channel:{i}", "text": "Restart the console."} for i in ids])
    assert statuses(res) == ["skipped"] * 3 + ["sent"] and str(code) in res[0]["detail"]
    daily.finish(w.settings, w.state, w.run, res, False, QUIET)
    w.collect()
    assert not {f"channel:{i}" for i in ids} & set(shown_channels(w))
    w.discord.messages["600"].append(msg(sf(0, 50), OTHER, "still lags"))
    w.collect()
    assert "channel:600" in shown_channels(w)


def test_reply_goes_to_the_channel_id_once(home):
    w = World(home)
    add_channel(w, "600", "help")
    w.collect()
    reply = {"target": "channel:600", "text": "Restart the console."}
    res = w.post([reply])
    assert statuses(res) == ["sent"] and w.discord.posts()[0][1] == "/channels/600/messages"
    daily.finish(w.settings, w.state, w.run, res, False, QUIET)
    w.collect()
    assert "channel:600" not in shown_channels(w)


def test_channel_cap_leaves_the_rest_for_the_next_run(home):
    write_config(home / "cfg", MAX_CHANNELS="1")
    w = World(home)
    add_channel(w, "600", "help")
    w.collect()
    assert len(w.col["channels"]) == 1 and len(w.col["skipped"]["channels"]) == 1


def test_other_forums_and_channel_threads_are_read_without_marks(home):
    w = World(home)
    w.discord.channels.append({"id": "800", "type": 15, "name": "questions"})
    added = []
    for hours, parent in ((0.31, "800"), (0.32, GENERAL)):
        ident = sf(hours)
        w.discord.threads.append(thread(ident, ident, parent_id=parent))
        w.discord.messages[ident] = [msg(ident, OWNER, "how?")]
        added.append(f"thread:{ident}")
    w.collect()
    assert set(added) <= set(w.col["targets"]) and not any(w.col["targets"][t]["bug_forum"] for t in added)
    res = w.post([], [{"target": t, "mark": "in_progress"} for t in [f"thread:{w.tid}", *added]])
    assert {c[1].split("/")[2] for c in w.discord.calls if c[0] == "PUT"} == {w.tid}
    assert statuses(res).count("blocked") == 2


# --- posting -----------------------------------------------------------------------------------------------------


class World:
    """One collected run with one thread, one issue and #general."""

    def __init__(self, home, extra=(), issues=None, releases=()):
        self.home, self.tid, self.last = home, sf(1), sf(0.5)
        self.discord = FakeDiscord([thread(self.tid, self.last)], {
            self.tid: [msg(self.tid, OWNER, "crash CUSA00001 #AAAA11", reactions=[]), *extra, msg(self.last, OWNER, "any news?")],
            GENERAL: [msg(sf(0.4), OTHER, "how to install?")]})
        self.gh = FakeGh(issues if issues is not None else [issue(7)], releases)
        self.settings = common.load_settings()
        self.state = {"dry_run_done": True}
        self.collect()

    def collect(self):
        self.run = self.settings.runs / common.new_run_id()
        while self.run.exists():
            later = datetime.strptime(self.run.name, "%Y%m%dT%H%M%SZ") + timedelta(seconds=1)
            self.run = self.run.with_name(f"{later:%Y%m%dT%H%M%SZ}")
        collect.init_chat(self.state, self.settings, datetime.now(UTC))
        self.col = collect.run_collect(self.settings, json.loads(json.dumps(self.state)), {}, self.run, client=self.discord,
                                       gh=self.gh, sftp=None, deadline=LONG, save_sftp=QUIET, log=QUIET)

    def write(self, replies=(), marks=()):
        common.write_json(self.run / "output" / "replies.json", {"replies": list(replies)})
        common.write_json(self.run / "output" / "marks.json", {"marks": list(marks)})

    def post(self, replies=None, marks=(), dry_run=False, **kw):
        if replies is not None:
            self.write(replies, marks)
        return post.post_run(self.run, self.settings, self.state, client=self.discord, gh=self.gh, dry_run=dry_run,
                             log=QUIET, **kw)

    def reply(self, text="Please send a log."):
        return {"target": f"thread:{self.tid}", "text": text, "asks": True}


def statuses(results):
    return [r["status"] for r in results]


def test_collection_hides_people_from_claude(home):
    w = World(home)
    shown = (w.run / "input" / "threads.json").read_text() + (w.run / "input" / "issues.json").read_text()
    assert OWNER not in re.findall(r'"author": "(\w+)"', shown) and "user1" not in shown
    data = json.loads((w.run / "input" / "threads.json").read_text())[0]
    assert data["messages"][0]["role"] == "reporter" and data["log_ids"] == ["AAAA11"] and data["cusa"] == ["CUSA00001"]
    assert not (w.run / "input" / "collection.json").exists()
    assert json.loads((w.run / "input" / "summary.json").read_text())["public_url"] == "https://github.com/vcfg-labs/vcfg"


def test_replies_reach_thread_issue_and_channel_without_pings(home):
    w = World(home)
    res = w.post([w.reply(), {"target": "issue:7", "text": "Which version?", "asks": True},
                  {"target": f"channel:{GENERAL}", "text": "Copy it to USB."}])
    assert statuses(res) == ["sent"] * 3
    assert all(c[2]["allowed_mentions"] == {"parse": [], "replied_user": False} for c in w.discord.posts())
    assert [c[1] for c in w.discord.posts()] == [f"/channels/{w.tid}/messages", f"/channels/{GENERAL}/messages"]
    assert w.gh.calls[0][2].startswith("Which version?\n\n<!-- vcfg-daily:") and w.gh.calls[1] == ("label", 7, "needs-info")


def test_targets_outside_the_run_and_second_replies_are_blocked(home):
    w = World(home)
    res = w.post([{"target": "thread:999", "text": "x"}, {"target": "issue:8", "text": "x"}, {"target": GENERAL, "text": "x"},
                  {"target": "channel:444", "text": "x"}, w.reply(), w.reply("Again?")])
    assert statuses(res) == ["blocked"] * 4 + ["sent", "blocked"] and len(w.discord.posts()) == 1


def test_no_second_reply_until_the_user_answers(home):
    w = World(home)
    w.post([w.reply()])
    w.discord.messages[w.tid].append(msg(sf(0, 50), OTHER, "me too"))
    w.collect()
    assert f"thread:{w.tid}" in w.col["targets"]
    assert statuses(w.post([w.reply("Hello?")])) == ["skipped"]
    w.discord.messages[w.tid].append(msg(sf(-0.001), OWNER, "here is the log"))
    w.collect()
    assert statuses(w.post([w.reply("Thanks.")])) == ["sent"]


def test_no_reply_after_a_maintainer_or_in_a_locked_or_changed_thread(home):
    w = World(home)
    w.discord.messages[w.tid].append(msg(sf(0, 9), TEAM, "I look at it"))
    assert statuses(w.post([w.reply()])) == ["skipped"]
    w = World(home)
    w.discord.threads[0]["thread_metadata"] = {"locked": True}
    assert statuses(w.post([w.reply()])) == ["skipped"]
    w = World(home)
    w.discord.messages[w.tid].append(msg(sf(0, 9), OWNER, "solved, thanks"))
    assert statuses(w.post([w.reply()])) == ["retry"]
    assert w.discord.posts() == []


def test_issue_waits_for_its_author(home):
    w = World(home, issues=[issue(7, [comment("teamdev", "Which version?", 2), comment("user2", "me too", 1)])])
    assert statuses(w.post([{"target": "issue:7", "text": "Which version?"}])) == ["skipped"]
    w = World(home, issues=[issue(7, [comment("teamdev", "Which version?", 2), comment("user1", "2.37", 1)])])
    w.gh.issues[7]["comments"].append(comment("user1", "or 2.36", 0))
    assert statuses(w.post([{"target": "issue:7", "text": "Thanks."}])) == ["retry"]


def test_reply_cap(home):
    w = World(home)
    w.settings.max_replies = 1
    res = w.post([w.reply(), {"target": "issue:7", "text": "Which version?"}])
    assert statuses(res) == ["sent", "retry"] and w.gh.calls == []


def test_blocked_text_is_never_posted(home):
    w = World(home)
    assert statuses(w.post([w.reply("ask Bob"), {"target": "issue:7", "text": "x" * 3001}])) == ["retry", "retry"]
    assert w.discord.posts() == [] and w.gh.calls == []


def test_dry_run_only_reads(home):
    w = asked_world(home, issue(8, [ASK], ["needs-info"], 15))
    res = w.post([w.reply()], [{"target": f"thread:{w.tid}", "mark": "in_progress"}], dry_run=True)
    assert statuses(res) == ["would post", "would set", "would close"]
    assert w.discord.calls == [] and w.gh.calls == [] and list(w.state["outbox"]) == [ASK_KEY]


@pytest.mark.parametrize("change", [
    lambda w: (w.settings.cfg_dir / "STOP").write_text(""),
    lambda w: write_config(w.home / "cfg", POSTING="off"),
    lambda w: write_config(w.home / "cfg", POSTING="maybe"),
    lambda w: w.state.pop("dry_run_done"),
    lambda w: w.settings.blocklist_file.unlink(),
])
def test_kill_switches(home, change):
    w = World(home)
    change(w)
    assert statuses(w.post([w.reply()], [{"target": f"thread:{w.tid}", "mark": "in_progress"}])) == ["stopped"]
    assert w.discord.calls == []


def test_kill_switch_works_between_two_posts(home):
    w = World(home)
    original = w.discord.post
    w.discord.post = lambda *a: (original(*a), (w.settings.cfg_dir / "STOP").write_text(""))
    res = w.post([w.reply(), {"target": f"channel:{GENERAL}", "text": "Hello."}])
    assert statuses(res) == ["sent", "stopped"] and len(w.discord.posts()) == 1


# --- crash safety ------------------------------------------------------------------------------------------------


def test_posting_the_same_run_twice_posts_once(home):
    w = World(home)
    w.post([w.reply()])
    assert statuses(w.post()) == ["done before"] and len(w.discord.posts()) == 1


@pytest.mark.parametrize("fail, posts", [("after", 1), ("before", 2)])
def test_lost_answer_is_settled_by_looking_at_the_thread(home, fail, posts):
    w = World(home)
    w.discord.fail = fail
    assert statuses(w.post([w.reply()])) == ["error"]
    assert common.read_json(w.settings.state_file)["outbox"][f"{w.run.name}:thread:{w.tid}"]["status"] == "sending"
    w.discord.fail = None
    w.state = common.read_json(w.settings.state_file)
    w.post()
    assert len(w.discord.posts()) == posts
    assert len([m for m in w.discord.messages[w.tid] if m["author"]["id"] == BOT]) == 1


def test_crash_between_post_and_save(home, monkeypatch):
    w = World(home)
    real, count = post.write_json, []

    def dies_second(path, data):
        if path.name == "state.json":
            count.append(1)
            if len(count) == 4:  # reconcile, marks, "sending", then "sent"
                raise KeyboardInterrupt
        real(path, data)

    monkeypatch.setattr(post, "write_json", dies_second)
    with pytest.raises(KeyboardInterrupt):
        w.post([w.reply()])
    monkeypatch.setattr(post, "write_json", real)
    w.state = common.read_json(w.settings.state_file)
    assert statuses(w.post()) == ["done before"] and len(w.discord.posts()) == 1


def test_nothing_is_posted_when_the_state_cannot_be_saved(home, monkeypatch):
    w = World(home)

    def full_disk(path, data):
        if path.name == "state.json":
            raise intake.IntakeError("cannot write state file")

    monkeypatch.setattr(post, "write_json", full_disk)
    with pytest.raises(intake.IntakeError):
        w.post([w.reply()])
    assert w.discord.posts() == []


def test_refused_post_leaves_no_open_note(home):
    w = World(home)
    w.discord.fail = "refused"
    assert statuses(w.post([w.reply()])) == ["error"] and w.state["outbox"] == {}


def test_three_errors_stop_the_run(home):
    w = World(home)
    w.discord.fail = "before"
    w.col["channels"]["channel:444"] = {"channel": "444", "last": sf(1), "seen_human": sf(1)}
    common.write_json(w.run / "collection.json", w.col)
    res = w.post([w.reply(), {"target": f"channel:{GENERAL}", "text": "Hi."}, {"target": "channel:444", "text": "Hi."},
                  {"target": "issue:7", "text": "Hi."}])
    assert res[-1]["status"] == "stopped" and w.gh.calls == []


# --- marks -------------------------------------------------------------------------------------------------------


RELEASES = [{"tag": "v2.38-beta2", "prerelease": True, "body": "- CUSA00001: crash in the arena is fixed", "published": "x"},
            {"tag": "v2.37", "prerelease": False, "published": "x",
             "body": "- CUSA00001: crash in the menu is fixed\n- CUSA00009: freeze after loading is fixed"}]


@pytest.mark.parametrize("proof, emoji", [
    ({"kind": "user_confirmed"}, "done"),
    ({"kind": "user_confirmed", "message_id": "12345"}, "in_progress"),
    ({"kind": "release", "tag": "v2.37", "quote": "crash in the menu is fixed"}, "done"),
    ({"kind": "release", "tag": "v2.37", "quote": "freeze after loading is fixed"}, "in_progress"),
    ({"kind": "release", "tag": "v2.37", "quote": "fixed"}, "in_progress"),
    ({"kind": "release", "tag": "v2.38-beta2", "quote": "crash in the arena is fixed"}, "in_progress"),
    ({"kind": "trust me"}, "in_progress"), (None, "in_progress"),
])
def test_done_needs_proof(home, proof, emoji):
    w = World(home, releases=RELEASES)
    if proof == {"kind": "user_confirmed"}:
        proof["message_id"] = w.last
    w.post([], [{"target": f"thread:{w.tid}", "mark": "done", "proof": proof}])
    assert w.discord.calls == [("PUT", intake.reaction_path(w.tid, post.MARKS[emoji]), None)]


def test_confirmation_by_somebody_else_is_no_proof(home):
    other = sf(0.7)
    w = World(home, extra=[msg(other, OTHER, "works for me")])
    w.post([], [{"target": f"thread:{w.tid}", "mark": "done", "proof": {"kind": "user_confirmed", "message_id": other}}])
    assert w.discord.calls[0][1] == intake.reaction_path(w.tid, intake.REACTION_IN_PROGRESS)


def test_done_replaces_in_progress_and_is_never_taken_back(home):
    w = World(home)
    starter = w.discord.messages[w.tid][0]
    starter["reactions"] = [{"emoji": {"name": intake.REACTION_IN_PROGRESS}, "me": True}]
    w.post([], [{"target": f"thread:{w.tid}", "mark": "done", "proof": {"kind": "user_confirmed", "message_id": w.last}}])
    assert [c[0] for c in w.discord.calls] == ["PUT", "DELETE"]
    starter["reactions"] = [{"emoji": {"name": intake.REACTION_DONE}, "me": True}]
    w.discord.calls.clear()
    w.post([], [{"target": f"thread:{w.tid}", "mark": "in_progress"}, {"target": "thread:1", "mark": "done"}])
    assert w.discord.calls == []


# --- the 14 day rule ---------------------------------------------------------------------------------------------


ASK_KEY = "20261201T000000Z:issue:8"
ASK = comment("ourbot", f"Tell us your version.\n\n{post.marker(ASK_KEY)}", 15, ours=True)


def asked_world(home, item, asks=True):
    """A world where an earlier run of the tool wrote ASK."""
    w = World(home, issues=[json.loads(json.dumps(item))])
    w.state["outbox"] = {ASK_KEY: {"target": "issue:8", "text": "x", "status": "sent", "asks": asks}}
    return w


@pytest.mark.parametrize("item, closed", [
    (issue(8, [ASK], ["needs-info"], 15), True),
    (issue(8, [ASK], [], 15), False),
    (issue(8, [ASK], ["needs-info", "confirmed"], 15), False),
    (issue(8, [ASK], ["needs-info"], 15, author="teamdev"), False),
    (issue(8, [ASK], ["needs-info"], 15, state="CLOSED"), False),
    (issue(8, [], ["needs-info"], 15), False),
    (issue(8, [{**ASK, "createdAt": iso(13)}], ["needs-info"], 15), False),
    (issue(8, [comment("teamdev", "Which version do you use?", 15)], ["needs-info"], 15), False),
    (issue(8, [ASK, comment("user1", "2.37", 15)], ["needs-info"], 15), False),
    (issue(8, [ASK, comment("ourbot", "x\n\n<!-- vcfg-daily:close:8:1 -->", 15, True)], ["needs-info"], 15), False),
])
def test_close_rule(home, item, closed):
    w = asked_world(home, item)
    w.post([])
    assert [c[0] for c in w.gh.calls if c[0] != "unlabel"] == (["comment", "close"] if closed else [])
    if closed:
        assert "feel free to reopen" in w.gh.calls[0][2].lower()


def test_close_is_finished_after_a_crash_without_a_second_comment(home):
    w = asked_world(home, issue(8, [ASK], ["needs-info"], 15))
    w.gh.fail_close = True
    w.post([])
    w.gh.fail_close = False
    w.post([])
    assert [c[0] for c in w.gh.calls] == ["comment", "close"]


# --- plan --------------------------------------------------------------------------------------------------------


def item(**kw):
    return {"id": "arena-crash", "title": "Arena crash", "cusa": ["CUSA00001"], "status": "not_fixed",
            "evidence": ["log AAAA11"], "where": ["AGENTS.md:1", "nope.c:3", "../x:1"], **kw}


COLLECTED = {"targets": {"thread:1": {"owner_messages": ["5"], "cusa": []}}, "releases": RELEASES}
DAY = date(2027, 1, 2)


def test_plan_keeps_history_and_checks_locations():
    first = plan.merge({"items": [item(), item(id="other-bug"), item(), {"id": "../x"}]}, {}, COLLECTED, DAY)
    assert [i["change"] for i in first["items"]] == ["new", "new"] and first["items"][0]["where"] == ["AGENTS.md:1"]
    second = plan.merge({"items": [item(status="fixed", version="2.37", proof={
        "kind": "release", "tag": "v2.37", "quote": "crash in the menu is fixed"})]}, first, COLLECTED, DAY)
    assert {i["id"]: i["change"] for i in second["items"]} == {"arena-crash": "fixed", "other-bug": "same"}
    third = plan.merge({"items": [item(status="fixed")]}, second, {"targets": {}, "releases": []}, DAY)
    assert third["items"][0]["status"] == "fixed" and third["items"][0]["proof"]
    assert plan.merge({"items": [item()]}, third, COLLECTED, DAY)["items"][0]["change"] == "came back"
    text = plan.render(second)
    assert "## Still open (1)" in text and "fixed in 2.37" in text and "[CUSA00001]" in text


def test_plan_never_says_fixed_without_proof():
    got = plan.merge({"items": [item(status="fixed"), item(id="no-proof", status="likely_helped", evidence=[])]}, {},
                     COLLECTED, DAY)["items"]
    assert [i["status"] for i in got] == ["likely_helped", "needs_info"] and "without proof" in got[0]["notes"][-1]


# --- analysis ----------------------------------------------------------------------------------------------------


def test_claude_gets_no_secret_and_no_risky_tool(home, monkeypatch):
    monkeypatch.setenv("DISCORD_BOT_TOKEN", TOKEN)
    for key in ("SFTP_HOST", "GH_TOKEN", "GITHUB_TOKEN", "SSH_AUTH_SOCK"):
        monkeypatch.setenv(key, "hidden-value")
    run = home / "data" / "runs" / "20270101T000000Z"
    for name in ("input", "output"):
        (run / name).mkdir(parents=True)
    calls = []

    def runner(args, **kw):
        calls.append((args, kw))
        if "--help" in args:
            return common.Result(0, "\n".join(analyse.NEEDED_FLAGS), "")
        for name in analyse.OUTPUTS:
            (run / "output" / name).write_text("{}")
        return common.Result(0, json.dumps({"is_error": False, "result": "ok", "total_cost_usd": 0.1}), "")

    analyse.run_analysis(run, common.load_settings(), timeout=5, log=QUIET, runner=runner, binary="claude")
    args, kw = calls[1]
    everything = json.dumps([args, kw["env"], kw["stdin"]])
    assert TOKEN not in everything and "hidden-value" not in everything and HOST not in everything
    assert args[args.index("--tools") + 1] == "Read,Grep,Glob,Write" and "--restricted" in args
    assert args[args.index("--permission-mode") + 1] == "dontAsk"
    allowed = args[args.index("--allowedTools") + 1:args.index("--disallowedTools")]
    assert allowed == ["Read", "Grep", "Glob", f"Edit({analyse.rule_path(run / 'output')}/**)"]
    assert "$ARGUMENTS" not in kw["stdin"] and run.as_posix() in kw["stdin"] and not kw["stdin"].startswith("---")
    assert kw["cwd"] == run / "input"


@pytest.mark.parametrize("answer, message", [
    (common.Result(None, "", ""), "time limit"), (common.Result(1, "{}", ""), "claude failed"),
    (common.Result(0, '{"is_error": true, "result": "no login"}', ""), "no login"), (common.Result(0, "?", ""), "readable"),
    (common.Result(0, "{}", ""), "did not write"),
])
def test_failed_analysis_stops_the_run(home, answer, message):
    run = home / "r"
    (run / "input").mkdir(parents=True)
    (run / "output").mkdir()
    help_text = common.Result(0, " ".join(analyse.NEEDED_FLAGS), "")
    with pytest.raises(common.TriageError, match=message):
        analyse.run_analysis(run, common.load_settings(), timeout=5, log=QUIET, binary="claude",
                             runner=lambda args, **kw: help_text if "--help" in args else answer)


def test_missing_flags():
    assert analyse.missing_flags("--restricted-mode") == list(analyse.NEEDED_FLAGS)


def test_claude_is_probed_from_the_repository():
    seen = []
    analyse.check_flags("claude", {}, runner=lambda args, **kw: seen.append(kw.get("cwd")) or
                        common.Result(0, "\n".join(analyse.NEEDED_FLAGS), ""))
    assert seen == [analyse.REPO_ROOT]


def test_a_failing_claude_launcher_shows_its_error():
    failed = common.Result(1, "", "\ncannot connect to the Docker daemon\n")
    with pytest.raises(common.TriageError, match=r"exit 1\): cannot connect to the Docker daemon"):
        analyse.check_flags("claude", {}, runner=lambda args, **kw: failed)


def picked(result: str, code=0):
    """A runner that answers the first pass like `claude -p --output-format json`."""
    calls = []

    def runner(args, **kw):
        calls.append((args, kw))
        if "--help" in args:
            return common.Result(0, "\n".join(analyse.NEEDED_FLAGS), "")
        return common.Result(code, json.dumps({"is_error": False, "result": result, "total_cost_usd": 0.01}), "")
    return runner, calls


def test_first_pass_has_no_tools_and_no_secret(home, monkeypatch):
    monkeypatch.setenv("SFTP_HOST", "hidden-value")
    runner, calls = picked('Sure: {"games": ["CUSA08519", "CUSA08519"], "log_ids": ["9c8ce0"]}')
    games, ids = analyse.pick_logs("rdr2 crashes, log 9c8ce0", timeout=5, log=QUIET, runner=runner, binary="claude")
    assert (games, ids) == (["CUSA08519"], ["9C8CE0"])
    args, kw = calls[1]
    assert args[args.index("--model") + 1] == "haiku" and args[args.index("--tools") + 1] == ""
    assert "--add-dir" not in args and "--allowedTools" not in args and kw["cwd"] == analyse.REPO_ROOT
    assert "hidden-value" not in json.dumps(kw["env"]) and kw["stdin"].endswith("rdr2 crashes, log 9c8ce0")


@pytest.mark.parametrize("result", ["no json", '{"games": "CUSA08519", "log_ids": []}',
                                    '{"games": ["CUSA0851"], "log_ids": []}', '{"games": [], "log_ids": ["9C8CE"]}',
                                    '{"games": [1], "log_ids": []}', "[]"])
def test_first_pass_refuses_anything_else(result):
    with pytest.raises(common.TriageError, match="first pass"):
        analyse.parse_pick(result)


def test_first_pass_keeps_ten_games():
    games = [f"CUSA{n:05}" for n in range(12)]
    assert analyse.parse_pick(json.dumps({"games": games, "log_ids": []}))[0] == games[:10]


def game_files():
    files = {f"CUSA00009/{today_name('crash', f'C0000{n}', n / 10)}": crash_report(cusa="CUSA00009").encode()
             for n in range(4)}
    files[f"CUSA00009/{today_name('manual', 'D00001', 0.01)}"] = b"manual"
    files[f"CUSA00001/{today_name()}"] = crash_report().encode()
    return files


def collect_chat(home, monkeypatch, text, result, files=None):
    """One issue with `text`, the server files, and a first pass that answers `result`."""
    real, (runner, _) = analyse.pick_logs, picked(result)
    monkeypatch.setattr(analyse, "pick_logs", lambda text, **kw: real(text, **{**kw, "runner": runner,
                                                                              "binary": "claude"}))
    server, settings = FakeServer(files or game_files()), common.load_settings()
    gh = FakeGh([{**issue(7), "title": "Help", "body": text}])
    run = settings.runs / common.new_run_id()
    out = collect.run_collect(settings, {}, {}, run, client=None, gh=gh, sftp=make_sftp(home, server), deadline=LONG,
                              save_sftp=QUIET, log=QUIET)
    entries = json.loads((run / "input" / "reports.json").read_text(encoding="utf-8"))
    return out, sorted(e["id"] for e in entries), server


def test_first_pass_games_get_their_three_newest_crashes(home, monkeypatch):
    out, ids, _ = collect_chat(home, monkeypatch, "rdr2 crashes at the start",
                               '{"games": ["CUSA00009", "CUSA00042"], "log_ids": []}')
    assert ids == ["C00000", "C00001", "C00002"] and out["reports"] == 3


def test_bad_first_pass_falls_back_to_the_ids_in_the_text(home, monkeypatch):
    _, ids, _ = collect_chat(home, monkeypatch, "CUSA00009 crashes, log #AAAA11", "I think it is rdr2")
    assert ids == ["AAAA11", "C00000", "C00001", "C00002"]


def test_reports_nobody_asked_about_are_not_downloaded(home, monkeypatch):
    out, ids, server = collect_chat(home, monkeypatch, "how do I install it?", '{"games": [], "log_ids": []}')
    assert ids == [] and not any("-get" in b for b in server.batches) and out["reports"] == 0


def test_no_chat_means_no_download_and_no_analysis(home, monkeypatch):
    server = FakeServer(game_files())
    for name in ("pick_logs", "run_analysis"):
        monkeypatch.setattr(analyse, name, lambda *a, **k: pytest.fail("called without new chat"))
    settings = common.load_settings()
    common.write_json(settings.state_file, {"dry_run_done": True})
    sources = (FakeDiscord(), FakeGh(), reports.Sftp(settings, runner=server))
    assert daily.cmd_run(settings, Namespace(scheduled=False, dry_run=False), common.Log(settings), sources)
    assert server.batches == [] and not list(settings.runs.glob("*/raw"))
    assert "nothing new in chat, no analysis" in (settings.data / "daily.log").read_text()
    assert "no analysis" in (settings.data / "report.md").read_text()
    assert common.read_json(settings.state_file)["chat"]["issues_from"] > iso(0.01)


def test_our_own_replies_alone_are_not_new_chat():
    def msgs(*roles):
        return {"messages": [{"role": r} for r in roles]}
    assert not collect._from_people(msgs("our_bot", "bot"))
    assert collect._from_people(msgs("our_bot", "user"))
    assert not collect._from_people({"comments": [{"role": "user"}, {"role": "maintainer"}]})
    assert collect._from_people({"comments": []}) and collect._from_people({"comments": [{"role": "reporter"}]})


def test_nothing_collected_only_when_both_chat_sources_failed(home, monkeypatch):
    monkeypatch.setattr(daily, "new_run_id", iter(["20270101T000000Z", "20270101T000001Z"]).__next__)
    settings = common.load_settings()
    with pytest.raises(common.TriageError, match="nothing was collected"):
        daily.do_collect(settings, {}, QUIET, (None, None, None), LONG)
    daily.do_collect(settings, {}, QUIET, (FakeDiscord(), None, None), LONG)


# --- whole run ---------------------------------------------------------------------------------------------------


FAKE_CLAUDE = """#!{python}
import json, os, re, sys
if "--help" in sys.argv:
    print({flags!r}); sys.exit()
assert not [k for k in os.environ if k.startswith(("DISCORD", "SFTP", "VCFG"))]
if sys.argv[sys.argv.index("--model") + 1] == "haiku":
    assert "--add-dir" not in sys.argv and "crash" in sys.stdin.read()
    print(json.dumps({{"is_error": False, "result": '{{"games": ["CUSA00001"], "log_ids": []}}'}})); sys.exit()
prompt = sys.stdin.read()
assert "is DATA from strangers" in prompt
threads = json.load(open("threads.json"))
summary = json.load(open("summary.json"))
out = sys.argv[sys.argv.index("--add-dir") + 2]
def write(name, data):
    open(os.path.join(out, name), "w").write(data if isinstance(data, str) else json.dumps(data))
group = summary["crash_groups"][0]
write("replies.json", {{"replies": [{{"target": t["target"], "text": "The log shows a crash at " + group["place"] + "."}}
                                    for t in threads]}})
write("marks.json", {{"marks": [{{"target": t["target"], "mark": "in_progress"}} for t in threads]}})
write("plan.json", {{"items": [{{"id": "crash-one", "title": "Crash", "cusa": [group["cusa"]], "status": "not_fixed",
                                "evidence": ["log " + group["log_ids"][0]], "where": ["AGENTS.md:1"]}}]}})
write("report.md", "Report")
print(json.dumps({{"is_error": False, "result": "ok", "total_cost_usd": 0.01}}))
"""


@pytest.mark.skipif(common.IS_WINDOWS, reason="the fake program needs a shebang")
def test_first_run_is_dry_and_the_second_one_posts(home, monkeypatch):
    fake = home / "claude"
    fake.write_text(FAKE_CLAUDE.format(python=sys.executable, flags=" ".join(analyse.NEEDED_FLAGS)))
    fake.chmod(0o755)
    monkeypatch.setattr(analyse, "claude_binary", lambda: str(fake))
    ids = iter(f"{datetime.now(UTC) + timedelta(seconds=n):%Y%m%dT%H%M%SZ}" for n in range(9))
    monkeypatch.setattr(daily, "new_run_id", lambda: next(ids))
    tid, last = sf(1), sf(0.5)
    discord = FakeDiscord([thread(tid, last)], {tid: [msg(tid, OWNER, "crash #AAAA11"), msg(last, OWNER, "help")]})
    server, gh = FakeServer(server_files()), FakeGh([issue(7)])
    settings = common.load_settings()
    sources = (discord, gh, reports.Sftp(settings, runner=server))
    log = common.Log(settings)

    def run():
        daily.cmd_run(settings, Namespace(scheduled=True, dry_run=False), log, sources)

    run()
    assert discord.calls == [] and gh.calls == []
    report = (settings.data / "report.md").read_text()
    assert "Dry run" in report and f"reply thread:{tid}: would post" in report and "eboot.bin+0x234567" in report
    assert "Crash [CUSA00001]" in (settings.data / "plan.md").read_text()
    assert "first pass: 1 games" in (settings.data / "daily.log").read_text()

    server.files[f"CUSA00001/{today_name('crash', 'CCCCC1', 0)}"] = crash_report(line=CRASH_LINE.replace("12.", "17.")).encode()
    run()
    assert [c[0] for c in discord.calls] == ["POST", "PUT"]
    assert "## Still open (1)" in (settings.data / "plan.md").read_text()

    server.files[f"CUSA00001/{today_name('crash', 'CCCCC2', 0)}"] = crash_report(line=CRASH_LINE.replace("12.", "18.")).encode()
    run()
    assert len(discord.calls) == 2  # nothing new from the user, nothing new from us
    text = (settings.data / "daily.log").read_text()
    assert TOKEN not in text and HOST not in text


def test_failed_analysis_loses_nothing(home, monkeypatch):
    w = World(home)
    server = FakeServer(server_files())
    monkeypatch.setattr(daily, "new_run_id", lambda: "20270101T000000Z")
    monkeypatch.setattr(analyse, "run_analysis", lambda *a, **k: (_ for _ in ()).throw(common.TriageError("no")))
    settings = common.load_settings()
    with pytest.raises(common.TriageError):
        daily.cmd_run(settings, Namespace(scheduled=False, dry_run=False), QUIET,
                      (w.discord, w.gh, reports.Sftp(settings, runner=server)))
    assert common.read_json(settings.state_file)["chat"]["threads"] == {}


def test_blocked_reply_is_collected_again_three_times(home):
    w = World(home)
    seen = []
    for _ in range(4):
        w.collect()
        seen.append(f"thread:{w.tid}" in w.col["targets"])
        res = w.post([w.reply("ask Bob")]) if seen[-1] else []
        daily.finish(w.settings, w.state, w.run, res, False, QUIET)
    assert seen == [True, True, True, False]


def test_old_run_is_not_posted(home):
    w = World(home)
    old = w.run.rename(w.run.with_name("20200101T000000Z"))
    with pytest.raises(common.TriageError, match="24 hours"):
        daily.do_post(w.settings, w.state, old, False, QUIET, (w.discord, w.gh, None))


def test_doctor_names_problems_without_secrets(home, capsys):
    settings = common.load_settings()
    assert daily.cmd_doctor(settings, common.Log(settings), (FakeDiscord(), None, None)) is False
    text = capsys.readouterr().out
    assert "FAIL  sftp" in text and "OK    discord" in text and TOKEN not in text and HOST not in text


def test_settings_reject_a_data_folder_in_the_repository(home, monkeypatch):
    monkeypatch.setenv("VCFG_DAILY_DATA_DIR", str(common.REPO_ROOT / "x"))
    with pytest.raises(intake.ConfigError):
        common.load_settings()


@pytest.mark.parametrize("key, value", [("POSTING", "yes"), ("PUBLIC_REPO", "Melnikoff07/vcfg-dev"),
                                        ("DISCORD_EXCLUDE_CHANNEL_IDS", "rules"), ("SFTP_HOST", "-oProxyCommand=x"),
                                        ("SFTP_ROOT", 'a"b'), ("MAX_REPLIES", "-1")])
def test_bad_settings_are_refused(home, key, value):
    write_config(home / "cfg", **{key: value})
    with pytest.raises(intake.ConfigError):
        common.load_settings()


def test_settings_repr_has_no_secret(home):
    assert TOKEN not in repr(common.load_settings()) and HOST not in repr(common.load_settings())


# --- lock, processes, timer --------------------------------------------------------------------------------------


def test_second_run_is_refused(tmp_path):
    with common.RunLock(tmp_path / "lock"):
        with pytest.raises(common.TriageError, match="another"):
            common.RunLock(tmp_path / "lock").__enter__()
    with common.RunLock(tmp_path / "lock"):
        pass


def test_process_time_limit_keeps_the_partial_output():
    code = "import sys, time; print(sys.stdin.read(), flush=True); time.sleep(30)"
    res = common.run_process([sys.executable, "-c", code], stdin="part \u00e9", timeout=3)
    assert res.code is None and "part" in res.out


def test_systemd_units():
    units = schedule.systemd_units("09:30", 120, {"PATH": "/a b:/c%d", "DISCORD_BOT_TOKEN": TOKEN,
                                                  "VCFG_DAILY_DATA_DIR": "/data x"})
    service, timer = units["vcfg-daily-triage.service"], units["vcfg-daily-triage.timer"]
    assert "Persistent=true" in timer and "OnCalendar=*-*-* 09:30:00" in timer
    assert 'Environment="PATH=/a b:/c%%d"' in service and 'Environment="VCFG_DAILY_DATA_DIR=/data x"' in service
    assert "TimeoutStartSec=130min" in service and service.count("ExecStart=") == 1 and '"run" "--scheduled"' in service
    assert TOKEN not in service
    for bad in ("9:30", "24:00", "09:30\nX=1"):
        with pytest.raises(common.TriageError):
            schedule.systemd_units(bad, 1, {})


@pytest.mark.skipif(not shutil.which("systemd-analyze"), reason="no systemd here")
def test_systemd_accepts_the_units(tmp_path):
    for name, text in schedule.systemd_units("09:30", 120, {"PATH": "/usr/bin:/bin"}).items():
        (tmp_path / name).write_text(text)
    res = subprocess.run(["systemd-analyze", "--user", "verify", str(tmp_path / "vcfg-daily-triage.timer")],
                         capture_output=True, text=True, check=False)
    assert "vcfg-daily-triage" not in res.stderr, res.stderr


def test_every_hours_is_printed(home, capsys, monkeypatch):
    monkeypatch.setattr(schedule, "IS_WINDOWS", False)
    monkeypatch.setattr(schedule, "run_process", lambda *a, **k: pytest.fail("nothing may be installed"))
    assert daily.main(["install", "--every-hours", "3", "--print"]) == 0
    text = capsys.readouterr().out
    assert "OnCalendar=*-*-* 00/3:30:00" in text and "Persistent=true" in text and "every 3 hours" in text
    args = schedule.windows_args("09:30", 120, remove=False, every=3)
    assert args[args.index("-EveryHours") + 1] == "3" and "-At" not in args
    for bad in (0, 24):
        with pytest.raises(common.TriageError):
            schedule.systemd_units("09:30", 1, {}, bad)


def test_windows_installer_text():
    text = schedule.WINDOWS_SCRIPT.read_text(encoding="utf-8")
    assert text.isascii()
    for part in ("-StartWhenAvailable", "-MultipleInstances IgnoreNew", "-ExecutionTimeLimit", "[switch]$Remove",
                 "Register-ScheduledTask", "run --scheduled", "-LogonType Interactive"):
        assert part in text
    args = schedule.windows_args("09:30", 120, remove=False)
    names = re.findall(r"\]\$(\w+)", text.split(")\n\n")[0])
    assert {a[1:] for a in args[args.index("-File") + 2:] if a.startswith("-")} <= set(names)


def test_repo_files_hold_no_private_value():
    folder = common.REPO_ROOT / "tools" / "daily_triage"
    files = [p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.parent.name != "tests"]
    for path in [*files, analyse.COMMAND_FILE]:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"/home/\w+/|\w@\w+\.(?:com|ru|org)\b", text), path
        assert not [ip for ip in intake.IPV4_RE.findall(text)], path
    example = (folder / "config.example").read_text(encoding="utf-8")
    known = {*common.INT_KEYS, *re.findall(r'"([A-Z][A-Z_]+)"', (folder / "common.py").read_text(encoding="utf-8")),
             "DISCORD_GUILD_ID", "DISCORD_FORUM_CHANNEL_ID"}
    keys = re.findall(r"^([A-Z_]+)=(.*)$", example, re.MULTILINE)
    assert {k for k, _ in keys} <= known
    assert not [k for k, v in keys if v and k.startswith(("DISCORD_", "SFTP_HOST", "SFTP_USER", "SFTP_KEY", "MAINTAINER"))]


def test_claude_never_gets_an_api_key():
    from daily_triage import analyse
    env = analyse.clean_env({"ANTHROPIC_API_KEY": "x", "CLAUDE_CODE_OAUTH_TOKEN": "y", "PATH": "/bin"})
    assert "ANTHROPIC_API_KEY" not in env and env["CLAUDE_CODE_OAUTH_TOKEN"] == "y"


def test_doctor_fails_while_an_api_key_is_set(monkeypatch):
    from daily_triage import daily
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    with pytest.raises(daily.TriageError, match="ANTHROPIC_API_KEY"):
        daily._check_claude(None, None)
