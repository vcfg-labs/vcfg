#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Discord forum threads (or #general with --general) -> GitHub issues intake (dry-run by default)."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

API = "https://discord.com/api/v10"
USER_AGENT = "DiscordBot (vcfg-intake, 1.0)"
CONFIG_FILE = Path("~/.config/vcfg-intake/env").expanduser()
STATE_FILE = Path("~/.local/state/vcfg-intake/state.json").expanduser()
DISCORD_EPOCH_MS = 1420070400000
MAX_RETRY_AFTER = 30
MAX_ATTEMPTS = 5
BODY_LIMIT = 60000
REPO = "vcfg-labs/vcfg"
MESSAGE_TYPE_DEFAULT = 0
MESSAGE_TYPE_REPLY = 19
CHANNEL_TEXT = 0
CHANNEL_FORUM = 15
PRIVATE_THREAD = 12
STARTER_DELETED = "(starter message deleted)"
SKIP_STATUSES = ("done", "not_bug")
REACTION_IN_PROGRESS = "\U0001F6E0\uFE0F"
REACTION_DONE = "\u2705"
REACTION_NOT_BUG = "\U0001F4AC"
DISCORD_ARCHIVED_THREAD = 50083

CUSA_RE = re.compile(r"CUSA\d{5}")
VERSION_RE = re.compile(
    r"(?<![\w.])(?:v\d+\.\d+(?:\.\d+)?(?:-[A-Za-z]+\d*)?"
    r"|\d+\.\d+(?:\.\d+)?-(?:beta|rc|alpha)\d*)(?![\w.])",
    re.IGNORECASE,
)
MENTION_RE = re.compile(r"<@[!&]?\d+>|@everyone|@here")
BARE_AT_RE = re.compile(r"(?<![\w<])@(?=\w)")
ZWSP = "\u200b"
COLLECTED_RE = re.compile(r"(Automatically collected from [^\n]*?) by [^\n]*?(?:\.(?=\s|$)|$)", re.MULTILINE)
IPV4_RE = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
KEYWORD_ID_RE = re.compile(
    r"(\b(?:console|network|id|psn|account)(?:\s+(?:id|name|number))?"
    r"(?:[\s:=-]+|(?:is|was|are)\b){0,4}#?)"
    r"(?=[0-9a-f]*\d)[0-9a-f]{6,}\b",
    re.IGNORECASE,
)
LONG_ID_RE = re.compile(r"\b[0-9a-fA-F]{16,}\b")
CONSOLE_ID_RE = re.compile(r"\bVCFG\s*ID\s*:?\s*([0-9A-Fa-f]{8})\b", re.IGNORECASE)
LOOKUP_CMD = "python3 tools/telemetry_server/lookup.py --cid {cid}"
# Strict checks for values written into a lookup command (fullmatch, ASCII digits only).
LOOKUP_CID_RE = re.compile(r"[0-9A-Fa-f]{8}", re.ASCII)
LOOKUP_CUSA_RE = re.compile(r"CUSA\d{5}", re.ASCII)
# Lines of copied/summarised text that could pass for the generated lookup section are replaced.
LOOKUP_LIKE_RE = re.compile(r"lookup\.py|--cid\b|telemetry\s*vps|console\s*lookup", re.IGNORECASE)
LOOKUP_LIKE_NOTE = "[line removed: looked like a console lookup command]"
FENCE_RE = re.compile(r"(`{3,}|~{3,})")
HEADING_RE = re.compile(r"^( {0,3})(#{1,6})(?=\s|$)", re.MULTILINE)
ISSUE_REF_RE = re.compile(r"(?<!&)(#|\bGH-)(?=\d)", re.IGNORECASE)
# A URL is left whole by ISSUE_REF_RE, so a fragment like page#3 keeps working.
URL_RE = re.compile(r"https?://[^\s<>()\[\]`'\"]+", re.IGNORECASE)
# Per-run caps for --general (issues created, comments added, actions per message author).
MAX_ISSUES_PER_RUN = 10
MAX_COMMENTS_PER_RUN = 30
MAX_ACTIONS_PER_AUTHOR = 3
# Only type tags become labels; status tags and anything else are ignored.
TYPE_LABELS = {"crash": "crash", "visual artifacts": "visual-artifacts", "overlay": "overlay",
               "launcher": "launcher"}
BASE_LABELS = ["source:discord", "needs-triage"]
SKIP_TAG = "read first"
GAMES_FILE = Path("~/.config/vcfg-intake/games.json").expanduser()
GENERAL_LABELS = ["source:discord-general", "needs-triage"]
GENERAL_MATCH_LABELS = {"source:discord", "source:discord-general"}
CATEGORIES = ("chat", "question", "bug", "beta_regression", "feedback")
ACTION_CATEGORIES = ("bug", "beta_regression")
GROUP_GAP = timedelta(minutes=10)
CLAUDE_BATCH = 30
CLAUDE_TIMEOUT = 900
GAME_PLACEHOLDER_RE = re.compile(r"\bGAME(\d+)\b")
CLASSIFY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["groups"],
    "properties": {"groups": {"type": "array", "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "category", "games", "summary"],
        "properties": {
            "id": {"type": "string"},
            "category": {"type": "string", "enum": list(CATEGORIES)},
            "games": {"type": "array", "items": {"type": "string"}},
            "summary": {"type": "string"},
        },
    }}},
}
CLASSIFY_PROMPT = """You triage messages from the #general chat of the VCFG Discord server.
VCFG is a PS4 homebrew tool that applies per-game configs (resolution, FPS, patches) to PS4 games.
Below is a JSON list of message groups. Each group has an "id", its "messages" and optional "context"
(older messages that the group replies to; use them only to understand the group).
Authors are anonymized as U1, U2, ... Attachments are file names only.

For EVERY group return exactly one object with:
- "id": the group id, unchanged.
- "category": one of
  "chat" (small talk, thanks, off-topic),
  "question" (how-to or support question, no defect reported),
  "bug" (something in VCFG does not work, crashes, glitches),
  "beta_regression" (a bug that the author says appeared in a beta / new version and worked before),
  "feedback" (feature request, opinion, suggestion).
- "games": the game names the group is about, exactly as written in the messages, in order of first mention.
  Include CUSA ids as written if given. Empty list if none.
- "summary": 1-3 sentences in English describing the problem or point. Do NOT include user names, nicknames,
  U1/U2 labels. Refer to games only as GAME1, GAME2, ... matching the order of "games"; the game names
  and CUSA ids are filled in afterwards, so do not write them yourself.

Groups:
"""


class IntakeError(Exception):
    exit_code = 1


class ConfigError(IntakeError):
    exit_code = 2


class DiscordError(IntakeError):
    def __init__(self, message: str, status: int | None = None, code: int | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


class GhError(IntakeError):
    pass


class ClaudeError(IntakeError):
    pass


@dataclass
class Config:
    token: str = field(repr=False)
    forum_id: str
    guild_id: str
    repo: str
    general_id: str | None = None


def parse_config_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    # Windows has no such mode bits (Python reports every file as world-readable there); its ACLs guard the profile.
    if os.name != "nt" and path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ConfigError(f"{path} is group/world-accessible; run: chmod 600 {path}")
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key] = value
    return values


def load_config(environ: dict[str, str] | None = None, path: Path = CONFIG_FILE) -> Config:
    merged = {**parse_config_file(path), **(os.environ if environ is None else environ)}
    token = merged.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise ConfigError("DISCORD_BOT_TOKEN is not set")
    if re.search(r"\s", token):
        raise ConfigError("DISCORD_BOT_TOKEN contains whitespace")
    ids = {}
    for key in ("DISCORD_FORUM_CHANNEL_ID", "DISCORD_GUILD_ID"):
        value = merged.get(key, "").strip()
        if not value.isdigit():
            raise ConfigError(f"{key} is missing or not numeric")
        ids[key] = value
    repo = merged.get("GH_REPO", "").strip() or REPO
    if repo.casefold() != REPO.casefold():
        raise ConfigError(f"GH_REPO must be {REPO}; other repositories are refused")
    repo = REPO
    general = merged.get("DISCORD_GENERAL_CHANNEL_ID", "").strip()
    if general and not general.isdigit():
        raise ConfigError("DISCORD_GENERAL_CHANNEL_ID is not numeric")
    return Config(token, ids["DISCORD_FORUM_CHANNEL_ID"], ids["DISCORD_GUILD_ID"], repo, general or None)


def error_code(err: urllib.error.HTTPError) -> int | None:
    try:
        code = json.load(err).get("code")
    except (ValueError, TypeError, AttributeError):
        return None
    return code if isinstance(code, int) else None


class DiscordClient:
    def __init__(self, token: str):
        self._token = token

    def request(self, method: str, path: str, params: dict | None = None, body: dict | None = None):
        url = API + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        for attempt in range(MAX_ATTEMPTS):
            req = urllib.request.Request(url, data=data, method=method, headers={
                "Authorization": "Bot " + self._token,
                "User-Agent": USER_AGENT,
                "Content-Type": "application/json",
            })
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    raw = resp.read()
                    return json.loads(raw) if raw else None
            except ValueError:
                raise DiscordError(f"Discord returned invalid JSON on {method} {path}") from None
            except urllib.error.HTTPError as err:
                if err.code == 429 and attempt < MAX_ATTEMPTS - 1:
                    try:
                        delay = float(json.load(err).get("retry_after", 1))
                    except (ValueError, TypeError, AttributeError):
                        raise DiscordError("Discord rate limit response could not be read") from None
                    if delay > MAX_RETRY_AFTER:
                        raise DiscordError("Discord rate limit is too long; retry later") from None
                    time.sleep(max(delay, 0.25))
                    continue
                # Never include the request, headers or traceback.
                raise DiscordError(f"Discord API error HTTP {err.code} on {method} {path}",
                                   err.code, error_code(err)) from None
            except (urllib.error.URLError, TimeoutError, OSError):
                raise DiscordError(f"Discord request failed on {method} {path}") from None
        raise DiscordError("Discord rate limit retry budget exhausted")

    def get(self, path: str, params: dict | None = None):
        return self.request("GET", path, params)

    def post(self, path: str, body: dict):
        return self.request("POST", path, body=body)

    def put(self, path: str):
        return self.request("PUT", path)

    def delete(self, path: str):
        return self.request("DELETE", path)


class Gh:
    def __init__(self, repo: str):
        self.repo = repo

    def _run(self, args: list[str]) -> str:
        try:
            proc = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120, check=False)
        except (OSError, subprocess.TimeoutExpired) as err:
            raise GhError(f"gh failed to run: {type(err).__name__}") from None
        if proc.returncode != 0:
            lines = proc.stderr.strip().splitlines()
            raise GhError(f"gh {' '.join(args[:2])} failed: {lines[0] if lines else proc.returncode}")
        return proc.stdout

    def _json(self, args: list[str]):
        try:
            return json.loads(self._run(args))
        except ValueError:
            raise GhError(f"gh {' '.join(args[:2])} returned invalid JSON") from None

    def _with_body(self, args: list[str], body: str) -> str:
        with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8") as fh:
            fh.write(body[:BODY_LIMIT])
            fh.flush()
            return self._run([*args, "--body-file", fh.name])

    def list_labels(self) -> set[str]:
        out = self._json(["label", "list", "-R", self.repo, "--json", "name", "--limit", "1000"])
        return {item["name"].lower() for item in out}

    def create_label(self, name: str) -> None:
        self._run(["label", "create", name, "-R", self.repo, "--color", "ededed"])

    def _find_marker(self, term: str, marker: str) -> int | None:
        out = self._json(["issue", "list", "-R", self.repo, "--search", f"{term} in:body",
                          "--state", "all", "--json", "number,body", "--limit", "5"])
        for item in out:
            if marker in (item.get("body") or ""):
                return int(item["number"])
        return None

    def find_by_marker(self, thread_id: str) -> int | None:
        return self._find_marker(f"discord-thread:{thread_id}", marker_for(thread_id))

    def find_general_issue(self, msg_id: str) -> int | None:
        return self._find_marker(f"discord-msg:{msg_id}", general_marker(msg_id))

    def find_open_cusa_issue(self, cusa: str) -> int | None:
        """Oldest open Discord-sourced issue with this CUSA in its title."""
        out = self._json(["issue", "list", "-R", self.repo, "--state", "open", "--search", f"{cusa} in:title",
                          "--json", "number,title,labels", "--limit", "100"])
        hits = [int(item["number"]) for item in out
                if cusa in (item.get("title") or "")
                and {str(lb.get("name", "")).lower() for lb in item.get("labels") or []} & GENERAL_MATCH_LABELS]
        return min(hits) if hits else None

    def create_issue(self, title: str, body: str, labels: list[str]) -> tuple[int, str]:
        args = ["issue", "create", "-R", self.repo, "--title", title]
        for label in labels:
            args += ["--label", label]
        lines = self._with_body(args, body).strip().splitlines()
        url = lines[-1] if lines else ""
        match = re.search(r"/issues/(\d+)$", url)
        if not match:
            raise GhError("could not parse issue number from gh output")
        return int(match.group(1)), url

    def issue_states(self, numbers: list[int]) -> dict[int, str]:
        out = self._json(["issue", "list", "-R", self.repo, "--state", "all",
                          "--limit", "1000", "--json", "number,state"])
        states = {int(item["number"]): str(item["state"]).upper() for item in out}
        for number in numbers:
            if number in states:
                continue
            try:
                view = self._json(["issue", "view", str(number), "-R", self.repo, "--json", "state"])
                states[number] = str(view["state"]).upper()
            except (GhError, KeyError, TypeError):
                continue
        return states

    def comment(self, issue: int, body: str) -> None:
        self._with_body(["issue", "comment", str(issue), "-R", self.repo], body)

    def has_marker(self, issue: int, thread_id: str) -> bool:
        return self.issue_has_marker(issue, marker_for(thread_id))

    def issue_has_marker(self, issue: int, marker: str) -> bool:
        view = self._json(["api", f"repos/{self.repo}/issues/{issue}"])
        if not isinstance(view, dict):
            raise GhError("gh api returned unexpected JSON for the issue")
        if marker in (view.get("body") or ""):
            return True
        # --paginate concatenates pages, so emit one JSON string per comment instead of arrays.
        out = self._run(["api", "--paginate", f"repos/{self.repo}/issues/{issue}/comments?per_page=100",
                         "--jq", ".[] | .body // \"\" | @json"])
        try:
            return any(marker in json.loads(line) for line in out.splitlines() if line.strip())
        except ValueError:
            raise GhError("gh api returned invalid JSON for comments") from None


def marker_for(thread_id: str) -> str:
    return f"<!-- discord-thread:{thread_id} -->"


def general_marker(msg_id: str) -> str:
    return f"<!-- discord-msg:{msg_id} -->"


def neutralize_mentions(text: str) -> str:
    return MENTION_RE.sub("[mention removed]", text)


def _valid_ip(match: re.Match) -> str:
    ok = all(int(p) <= 255 for p in match.group(0).split("."))
    return "[redacted-ip]" if ok else match.group(0)


def defang_markdown(text: str) -> str:
    """Copied text cannot pass for the generated lookup section: such lines go, fences and headings stay literal."""
    text = re.sub(r"^.*$", lambda m: LOOKUP_LIKE_NOTE if LOOKUP_LIKE_RE.search(m.group(0)) else m.group(0),
                  text, flags=re.MULTILINE)
    text = FENCE_RE.sub(lambda m: ZWSP.join(m.group(0)), text)
    return HEADING_RE.sub(lambda m: m.group(1) + "\\" + m.group(2), text)


def scrub(text: str, guild_id: str | None = None) -> str:
    text = defang_markdown(text)
    text = COLLECTED_RE.sub(r"\1.", text)
    text = neutralize_mentions(text)
    text = text.replace("<!--", "<!" + ZWSP + "--").replace("-->", "--" + ZWSP + ">")
    text = BARE_AT_RE.sub("@" + ZWSP, text)
    text = IPV4_RE.sub(_valid_ip, text)
    text = KEYWORD_ID_RE.sub(lambda m: m.group(1) + "[redacted-id]", text)
    own_link = re.compile(
        r"https://discord\.com/channels/" + (re.escape(guild_id) if guild_id else r"\d+") + r"/\d+(?:/\d+)?")
    out, pos = [], 0
    for link in own_link.finditer(text):
        out.append(LONG_ID_RE.sub("[redacted-id]", text[pos:link.start()]))
        out.append(link.group(0))
        pos = link.end()
    out.append(LONG_ID_RE.sub("[redacted-id]", text[pos:]))
    # Like @mentions: #12, owner/repo#12 and GH-12 must not create cross-references. Applied outside URLs
    # only, the way LONG_ID_RE skips own links, so https://host/page#3 is not broken.
    text, out, pos = "".join(out), [], 0
    for url in URL_RE.finditer(text):
        out.append(ISSUE_REF_RE.sub(lambda m: m.group(1) + ZWSP, text[pos:url.start()]))
        out.append(url.group(0))
        pos = url.end()
    out.append(ISSUE_REF_RE.sub(lambda m: m.group(1) + ZWSP, text[pos:]))
    return "".join(out)


def snowflake_time(snowflake: str) -> datetime:
    return datetime.fromtimestamp(((int(snowflake) >> 22) + DISCORD_EPOCH_MS) / 1000, tz=UTC)


def snowflake_at(when: datetime) -> str:
    return str(max(int(when.timestamp() * 1000) - DISCORD_EPOCH_MS, 0) << 22)


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def label_name(name: str) -> str:
    return re.sub(r"[,\s]+", " ", name).strip().lower()[:50]


def type_tags(tag_names: list[str]) -> list[tuple[str, str]]:
    """(display name, label) of type tags, in applied order."""
    out = []
    for name in tag_names:
        label = TYPE_LABELS.get(label_name(name).replace("-", " "))
        if label and all(label != o[1] for o in out):
            out.append((name.strip(), label))
    return out


def make_title(cusa: list[str], tag_names: list[str], thread_id: str) -> str:
    types = type_tags(tag_names)
    return f"[Discord] {','.join(cusa) or 'no-CUSA'} {types[0][0] if types else 'report'} ({thread_id})"


def detect(text: str) -> tuple[list[str], list[str]]:
    cusa = sorted(set(CUSA_RE.findall(text)))
    versions = list(dict.fromkeys(m.group(0) for m in VERSION_RE.finditer(text)))
    return cusa, versions


def extract_console_ids(*texts: str) -> list[str]:
    """Upper-case console ids ("VCFG ID: A1B2C3D4") from raw texts, deduped, in order."""
    return list(dict.fromkeys(m.group(1).upper() for t in texts for m in CONSOLE_ID_RE.finditer(t or "")))


def console_lookup_section(ids: list[str], cusa: list[str]) -> str:
    """Built outside scrub(), so the ids survive its redaction backstops. Empty when there are no ids."""
    if not ids:
        return ""
    # Only strictly validated values go into a command; anything else gets a plain note, never echoed.
    good_ids = [i for i in ids if isinstance(i, str) and LOOKUP_CID_RE.fullmatch(i)]
    good_cusa = [c for c in cusa if isinstance(c, str) and LOOKUP_CUSA_RE.fullmatch(c)]
    bad = (len(ids) - len(good_ids)) + (len(cusa) - len(good_cusa))
    lines = [LOOKUP_CMD.format(cid=cid) + (f" --cusa {c}" if c else "")
             for cid in good_ids for c in (good_cusa or [None])] if not bad else []
    parts = ["### Console lookup", ""]
    if lines:
        parts += ["Run on the telemetry VPS.", "", "```", *lines, "```"]
    if bad:
        parts.append("A console id or CUSA id was not valid; no lookup command was written.")
    return "\n".join(parts)


def known_console_ids(state: dict, issue: int) -> set[str]:
    """Console ids already posted to this issue, from forum thread entries and the #general state."""
    known = {i for k, e in state.items() if k.isdigit() and e.get("issue") == issue for i in e.get("console_ids", [])}
    known.update(state.get("general", {}).get("console_ids", {}).get(str(issue), []))
    return known


def attachment_lines(msg: dict) -> list[str]:
    return [f"- {a['url']}" for a in msg.get("attachments", []) if a.get("url")]


def build_issue_body(cfg: Config, thread: dict, starter: dict | None,
                     detected: tuple[list[str], list[str]], *, prefix: str = "",
                     console_ids: list[str] | None = None) -> str:
    cusa, versions = detected
    content = scrub((starter or {}).get("content", ""), cfg.guild_id).strip()
    atts = attachment_lines(starter or {})
    empty_note = "(starter message empty)" if starter else STARTER_DELETED
    link = f"https://discord.com/channels/{cfg.guild_id}/{thread['id']}"
    parts = [
        "| Field | Value |",
        "| --- | --- |",
        f"| CUSA | {', '.join(cusa) or 'not detected'} |",
        f"| VCFG version | {', '.join(versions) or 'not detected'} |",
        f"| Discord thread | {link} |",
        "",
        "### Thread title",
        "",
        scrub(thread["name"], cfg.guild_id).strip() or "(empty)",
        "",
        "### Report",
        "",
        content or empty_note,
    ]
    if atts:
        parts += ["", "### Attachments", "", *atts]
    section = console_lookup_section(console_ids or [], cusa)
    # Kept out of the truncated part so a long report cannot cut the lookup.
    tail = ("\n\n" + section if section else "") + "\n\n" + marker_for(thread["id"])
    return prefix + "\n".join(parts)[:BODY_LIMIT - len(tail) - len(prefix)] + tail


def build_comment_body(msg: dict, guild_id: str | None = None, console_section: str = "") -> str:
    content = scrub(msg.get("content", ""), guild_id).strip()
    parts = [f"**{msg.get('timestamp', '')}**"]
    if content:
        parts += ["", content]
    atts = attachment_lines(msg)
    if atts:
        parts += ["", "Attachments:", *atts]
    if console_section:
        parts += ["", console_section]
    return "\n".join(parts)


def load_state(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ConfigError(f"state file {path} is unreadable; fix or remove it") from None


def save_state(path: Path, state: dict, replace=os.replace) -> None:
    tmp = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        replace(tmp, path)
    except OSError as err:
        raise IntakeError(f"cannot write state file {path}: {type(err).__name__}") from None


def threads_of(page, what: str) -> list[dict]:
    if not isinstance(page, dict) or not isinstance(page.get("threads"), list):
        raise DiscordError(f"Discord {what} response has no 'threads' list")
    return page["threads"]


def fetch_guild_channels(client, guild_id: str) -> list[dict]:
    """All channels of the server, also those that the bot cannot read."""
    out = client.get(f"/guilds/{guild_id}/channels")
    if not isinstance(out, list):
        raise DiscordError("Discord channel list is not a list")
    return out


def fetch_threads(client, cfg: Config, since: datetime, forum_id: str | None = None,
                  active: list[dict] | None = None) -> list[dict]:
    """Threads of one forum, by default the configured one. `active` saves the request when it is known already."""
    forum_id = forum_id or cfg.forum_id
    threads: dict[str, dict] = {}
    if active is None:
        active = threads_of(client.get(f"/guilds/{cfg.guild_id}/threads/active"), "active threads")
    for t in active:
        if t.get("parent_id") == forum_id:
            threads[t["id"]] = t
    params: dict = {"limit": 100}
    while True:
        page = client.get(f"/channels/{forum_id}/threads/archived/public", params)
        batch = threads_of(page, "archived threads")
        for t in batch:
            threads.setdefault(t["id"], t)
        if not batch or not page.get("has_more"):
            break
        last = batch[-1].get("thread_metadata", {}).get("archive_timestamp")
        if not last or parse_ts(last) < since:
            break
        params = {"limit": 100, "before": last}
    recent = [t for t in threads.values() if snowflake_time(t["id"]) >= since]
    return sorted(recent, key=lambda t: int(t["id"]))


def fetch_messages(client, thread_id: str, after: str) -> list[dict]:
    out: list[dict] = []
    while True:
        page = client.get(f"/channels/{thread_id}/messages", {"after": after, "limit": 100})
        if not isinstance(page, list):
            raise DiscordError(f"Discord messages response for thread {thread_id} is not a list")
        if not page:
            break
        page = sorted(page, key=lambda m: int(m["id"]))
        out.extend(page)
        after = page[-1]["id"]
        if len(page) < 100:
            break
    return out


def is_reply_candidate(msg: dict) -> bool:
    if msg.get("author", {}).get("bot") or msg.get("type", MESSAGE_TYPE_DEFAULT) not in (MESSAGE_TYPE_DEFAULT, MESSAGE_TYPE_REPLY):
        return False
    return bool(msg.get("content", "").strip() or msg.get("attachments"))


def forum_tag_map(client, cfg: Config) -> dict[str, str]:
    channel = client.get(f"/channels/{cfg.forum_id}")
    return {t["id"]: t["name"] for t in channel.get("available_tags", [])}


def apply_skips(state: dict, state_path: Path, skips: dict[str, str], *, apply: bool,
                status: str = "not_bug") -> list[dict]:
    """Mark threads as skipped. Held in memory in dry-run; saved only with apply."""
    done = []
    for tid in skips:
        if not (tid.isascii() and tid.isdigit()):
            raise IntakeError(f"invalid thread id {tid!r}: must be digits only")
    for tid, reason in skips.items():
        if "issue" in state.get(tid, {}):
            print(f"notice: --skip ignored for thread {tid}: it already has issue #{state[tid]['issue']}",
                  file=sys.stderr)
            continue  # never turn an existing issue into a skip
        entry = {"skipped": reason, "status": status}
        if "reaction" in state.get(tid, {}):
            entry["reaction"] = state[tid]["reaction"]
        state[tid] = entry
        done.append({"thread_id": tid, "reason": reason})
    if apply and done:
        save_state(state_path, state)
    return done


def load_skip_file(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ConfigError(f"skip file {path} is unreadable or not JSON") from None
    if not isinstance(data, dict):
        raise ConfigError("skip file must be a JSON object {thread_id: reason}")
    return {str(k): str(v) for k, v in data.items()}


def load_link_file(path: Path) -> dict[str, int | str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ConfigError(f"link file {path} is unreadable or not JSON") from None
    if not isinstance(data, dict):
        raise IntakeError("link file must be a JSON object {thread_id: issue number or primary thread id}")
    for tid, target in data.items():
        if not (tid.isascii() and tid.isdigit()):
            raise IntakeError(f"invalid thread id {tid!r} in link file: must be digits only")
        if isinstance(target, bool) or not isinstance(target, (int, str)):
            raise IntakeError(f"invalid link target for thread {tid}: must be an issue number or a thread id")
        if isinstance(target, int) and target <= 0:
            raise IntakeError(f"invalid link target for thread {tid}: issue number must be positive")
        if isinstance(target, str) and not (target.isascii() and target.isdigit()):
            raise IntakeError(f"invalid link target {target!r} for thread {tid}: must be digits only")
    for tid, target in data.items():
        if isinstance(target, str) and target in data:
            raise IntakeError(f"thread {tid} links to {target}, which is itself in the link file")
    return data


def sync(cfg: Config, client, gh, state: dict, state_path: Path, *, apply: bool, ack: bool,
         since_days: int, candidates: list | None = None, links: dict[str, int | str] | None = None) -> dict:
    links = links or {}
    since = datetime.now(UTC) - timedelta(days=since_days)
    tags = forum_tag_map(client, cfg)
    discovered = fetch_threads(client, cfg, since)
    seen = {t["id"] for t in discovered}
    # Threads that already have an issue are synced whatever their age.
    known = [{"id": tid} for tid, e in state.items() if "issue" in e and tid not in seen]
    work = sorted([t for t in [*discovered, *known] if t["id"] not in links or t["id"] in state],
                  key=lambda t: int(t["id"]))
    summary: dict = {"dry_run": not apply, "created": [], "adopted": [], "comments": [], "labels": [],
                     "links": [], "acks": [], "failed": []}
    known_labels: set[str] | None = None
    pending_ids: dict[int, set[str]] = {}  # ids posted this run (dry-run keeps no state)
    thread_cusa: dict[str, list[str]] = {}

    def ensure_labels(names: list[str]) -> None:
        nonlocal known_labels
        if known_labels is None:
            known_labels = gh.list_labels()
        for name in names:
            if name.lower() in known_labels:
                continue
            if apply:
                gh.create_label(name)
            known_labels.add(name.lower())
            summary["labels"].append(name)

    def remember(tid: str, entry: dict) -> None:
        state[tid] = entry
        save_state(state_path, state)

    def sync_replies(tid: str, number: int, replies: list[dict]) -> None:
        for msg in replies:
            if is_reply_candidate(msg):
                new = [i for i in extract_console_ids(msg.get("content", ""))
                       if i not in known_console_ids(state, number) | pending_ids.get(number, set())]
                section = console_lookup_section(new, thread_cusa.get(tid) or state.get(tid, {}).get("cusa", []))
                if apply:
                    gh.comment(number, build_comment_body(msg, cfg.guild_id, section))
                    if new:
                        remember(tid, {**state[tid], "console_ids": [*state[tid].get("console_ids", []), *new]})
                pending_ids.setdefault(number, set()).update(new)
                summary["comments"].append({"thread_id": tid, "issue": number, "message_id": msg["id"],
                                            "console_ids": new})
            if apply:
                remember(tid, {**state[tid], "last_message_id": msg["id"]})

    def process(thread: dict) -> None:
        tid = thread["id"]
        entry = state.get(tid)
        tag_names = [tags[i] for i in thread.get("applied_tags", []) if i in tags]
        if entry is not None and "skipped" in entry:
            return
        if entry is None and SKIP_TAG in (label_name(n) for n in tag_names):
            return
        if entry is None:
            number = gh.find_by_marker(tid)
            messages = fetch_messages(client, tid, "0")
            if number is not None:
                # Existing comments are unknown, so skip history instead of risking duplicates.
                summary["adopted"].append({"thread_id": tid, "issue": number})
                if apply:
                    remember(tid, {"issue": number, "last_message_id": messages[-1]["id"] if messages else tid})
                return
            starter = next((m for m in messages if m["id"] == tid), None)
            if starter is None:
                print(f"warning: thread {tid}: starter message deleted", file=sys.stderr)
            replies = [m for m in messages if m is not starter]
            raw_starter = (starter or {}).get("content", "")
            detected = detect(thread["name"] + "\n" + raw_starter)
            cusa, versions = detected
            thread_cusa[tid] = cusa
            console_ids = extract_console_ids(thread["name"], raw_starter, *(m.get("content", "") for m in replies))
            if candidates is not None:
                candidates.append({
                    "thread_id": tid, "created": snowflake_time(tid).isoformat(), "tags": tag_names,
                    "cusa": cusa, "version": versions, "console_ids": console_ids,
                    "title_scrubbed": scrub(thread["name"], cfg.guild_id),
                    "starter_scrubbed": scrub(raw_starter, cfg.guild_id)[:600],
                    "reply_count": sum(1 for m in replies if is_reply_candidate(m)),
                })
            labels = BASE_LABELS + [lb for _, lb in type_tags(tag_names)]
            ensure_labels(labels)
            title = make_title(cusa, tag_names, tid)
            created = {"thread_id": tid, "title": title, "labels": labels, "issue": None, "url": None,
                       "console_ids": console_ids}
            if apply:
                number, url = gh.create_issue(
                    title, build_issue_body(cfg, thread, starter, detected, console_ids=console_ids), labels)
                created.update(issue=number, url=url)
                remember(tid, {"issue": number, "last_message_id": starter["id"] if starter else tid,
                               **({"console_ids": console_ids, "cusa": cusa} if console_ids else {})})
            summary["created"].append(created)
            if apply and ack:
                client.post(f"/channels/{tid}/messages", {
                    "content": f"Report registered as issue #{number}. Thanks!",
                    "allowed_mentions": {"parse": []},
                })
            if ack:
                summary["acks"].append({"thread_id": tid, "issue": number})
        else:
            number = entry["issue"]
            replies = fetch_messages(client, tid, entry["last_message_id"])
        sync_replies(tid, number, replies)

    def link(tid: str, target: int | str) -> None:
        pending = {c["thread_id"] for c in (*summary["created"], *summary["adopted"])} if not apply else set()
        if isinstance(target, int):
            number: int | None = target
        else:
            number = state.get(target, {}).get("issue")
            if number is None and target not in pending:
                raise IntakeError(f"primary thread {target} has no issue")
        entry = state.get(tid)
        if entry is not None:
            if "issue" not in entry:
                raise IntakeError("thread is skipped and cannot be linked")
            if entry["issue"] != number:
                raise IntakeError(f"thread already tracked with issue #{entry['issue']}, refusing to re-link")
            return
        item = {"thread_id": tid, "issue": number, "primary": target if isinstance(target, str) else None,
                "posted": False}
        if apply:
            info = by_id.get(tid) or client.get(f"/channels/{tid}")
            if info.get("parent_id") != cfg.forum_id or not isinstance(info.get("name"), str):
                raise IntakeError("thread is not in the configured forum")
            messages = fetch_messages(client, tid, "0")
            starter = next((m for m in messages if m["id"] == tid), None)
            if not gh.has_marker(number, tid):
                if starter is None:
                    print(f"warning: thread {tid}: starter message deleted", file=sys.stderr)
                detected = detect(info["name"] + "\n" + (starter or {}).get("content", ""))
                all_ids = extract_console_ids(info["name"], *(m.get("content", "") for m in messages))
                known = known_console_ids(state, number)
                console_ids = [i for i in all_ids if i not in known]
                gh.comment(number, build_issue_body(cfg, {"id": tid, "name": info["name"]}, starter, detected,
                                                    prefix="### Linked Discord thread\n\n",
                                                    console_ids=console_ids))
                item["posted"] = True
                thread_cusa[tid] = detected[0]
                entry_ids = all_ids
            else:
                thread_cusa[tid] = detect(info["name"] + "\n" + (starter or {}).get("content", ""))[0]
                entry_ids = []
            remember(tid, {"issue": number, "last_message_id": tid,
                           **({"console_ids": entry_ids, "cusa": thread_cusa[tid]} if entry_ids else {})})
            sync_replies(tid, number, [m for m in messages if m is not starter])
        summary["links"].append(item)

    by_id = {t["id"]: t for t in discovered}
    for thread in work:
        try:
            process(thread)
        except Exception as err:  # noqa: BLE001 - isolate one thread from the rest
            detail = str(err) if isinstance(err, IntakeError) else type(err).__name__
            print(f"error: thread {thread['id']}: {detail}", file=sys.stderr)
            summary["failed"].append({"thread_id": thread["id"], "error": detail})
    for tid in sorted(links, key=int):
        try:
            link(tid, links[tid])
        except Exception as err:  # noqa: BLE001 - isolate one thread from the rest
            detail = str(err) if isinstance(err, IntakeError) else type(err).__name__
            print(f"error: thread {tid}: {detail}", file=sys.stderr)
            summary["failed"].append({"thread_id": tid, "error": detail})
    return summary


def desired_reaction(entry: dict, issue_states: dict[int, str]) -> str:
    if "issue" in entry:
        state = issue_states.get(entry["issue"])
        if state == "OPEN":
            return REACTION_IN_PROGRESS
        if state == "CLOSED":
            return REACTION_DONE
        raise IntakeError(f"issue #{entry['issue']} has unknown state {state!r}")
    status = entry.get("status", "not_bug")
    if status == "done":
        return REACTION_DONE
    if status == "not_bug":
        return REACTION_NOT_BUG
    raise IntakeError(f"unknown skip status {status!r}")


def reaction_path(thread_id: str, emoji: str) -> str:
    return f"/channels/{thread_id}/messages/{thread_id}/reactions/{urllib.parse.quote(emoji, safe='')}/@me"


def sync_reactions(client, gh, state: dict, state_path: Path, *, apply: bool) -> dict:
    summary: dict = {"reactions": [], "failed": []}
    issue_states: dict[int, str] = {}
    gh_error: IntakeError | None = None
    # Only digit keys are forum threads; "general" holds the #general cursor.
    tids = sorted((k for k in state if k.isdigit()), key=int)
    numbers = sorted({state[t]["issue"] for t in tids if "issue" in state[t]})
    if numbers:
        try:
            issue_states = gh.issue_states(numbers)
        except IntakeError as err:
            gh_error = err
    for tid in tids:
        entry = state[tid]
        try:
            if gh_error is not None and "issue" in entry:
                raise gh_error
            desired = desired_reaction(entry, issue_states)
            current = entry.get("reaction")
            if desired == current:
                continue
            summary["reactions"].append({"thread_id": tid, "remove": current, "add": desired})
            if not apply:
                continue
            try:
                if current:
                    try:
                        client.delete(reaction_path(tid, current))
                    except DiscordError as err:
                        if err.status != 404:
                            raise
                client.put(reaction_path(tid, desired))
            except DiscordError as err:
                if err.status == 404:
                    print(f"warning: thread {tid}: starter message not found, reaction skipped", file=sys.stderr)
                elif err.code == DISCORD_ARCHIVED_THREAD:
                    print(f"warning: thread {tid}: thread is archived, reaction skipped", file=sys.stderr)
                else:
                    raise
                continue
            state[tid] = {**entry, "reaction": desired}
            save_state(state_path, state)
        except Exception as err:  # noqa: BLE001 - isolate one thread from the rest
            detail = str(err) if isinstance(err, IntakeError) else type(err).__name__
            print(f"error: thread {tid}: {detail}", file=sys.stderr)
            summary["failed"].append({"thread_id": tid, "error": detail})
    return summary


def normalize_game(name: str) -> str:
    return re.sub(r"[\W_]+", "", name.casefold())


def load_games(path: Path = GAMES_FILE) -> dict[str, str]:
    """Local {name or alias: CUSA} table, kept outside the repo."""
    if not path.exists():
        print(f"warning: {path} not found; every game maps to no-CUSA", file=sys.stderr)
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ConfigError(f"games file {path} is unreadable or not JSON") from None
    if not isinstance(data, dict):
        raise ConfigError("games file must be a JSON object {name: CUSA id}")
    table = {}
    for name, cusa in data.items():
        if not isinstance(cusa, str) or not CUSA_RE.fullmatch(cusa.strip()) or not normalize_game(name):
            raise ConfigError(f"games file entry {name!r}: value must look like CUSA12345")
        table[normalize_game(name)] = cusa.strip()
    return table


def map_game(name: str, games: dict[str, str]) -> str | None:
    key = normalize_game(name)
    if CUSA_RE.fullmatch(key.upper()):
        return key.upper()
    return games.get(key)


def group_messages(messages: list[dict], fetch_ref, skip: set[str] = frozenset()) -> list[dict]:
    """Union reply chains and same-author bursts (gap <= GROUP_GAP); a group's id is its oldest message id."""
    by_id = {m["id"]: m for m in messages}
    kept = sorted((m for m in messages if m["id"] not in skip and is_reply_candidate(m)), key=lambda m: int(m["id"]))
    parent = {m["id"]: m["id"] for m in kept}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb, key=int)] = min(ra, rb, key=int)

    context: dict[str, dict] = {}
    prev = None
    for m in kept:
        ref = (m.get("message_reference") or {}).get("message_id")
        if ref in parent:
            union(ref, m["id"])
        elif ref:
            # Referenced message is older than the cursor, already processed, or a bot message: context only.
            src = by_id.get(ref) or fetch_ref(ref)
            if src:
                context[m["id"]] = src
        if (prev is not None and prev.get("author", {}).get("id") == m.get("author", {}).get("id")
                and snowflake_time(m["id"]) - snowflake_time(prev["id"]) <= GROUP_GAP):
            union(prev["id"], m["id"])
        prev = m
    groups: dict[str, dict] = {}
    for m in kept:
        root = find(m["id"])
        g = groups.setdefault(root, {"id": root, "messages": [], "context": []})
        g["messages"].append(m)
        src = context.get(m["id"])
        if src and all(src["id"] != c["id"] for c in g["context"]):
            g["context"].append(src)
    return sorted(groups.values(), key=lambda g: int(g["id"]))


def classification_input(groups: list[dict]) -> list[dict]:
    aliases: dict[str, str] = {}

    def item(m: dict) -> dict:
        who = aliases.setdefault(str(m.get("author", {}).get("id", "?")), f"U{len(aliases) + 1}")
        return {"author": who, "text": neutralize_mentions(m.get("content", "")),
                "attachments": [a["filename"] for a in m.get("attachments", []) if a.get("filename")]}

    return [{"id": g["id"], "context": [item(c) for c in g["context"]], "messages": [item(m) for m in g["messages"]]}
            for g in groups]


def claude_command(model: str) -> list[str]:
    return ["claude", "-p", "--output-format", "json", "--model", model, "--tools", "",
            "--no-session-persistence", "--json-schema", json.dumps(CLASSIFY_SCHEMA)]


def run_claude(prompt: str, model: str, context: str):
    try:
        # Empty cwd so no project CLAUDE.md or files leak into the classification session.
        with tempfile.TemporaryDirectory() as cwd:
            proc = subprocess.run(claude_command(model), input=prompt, capture_output=True, text=True,
                                  timeout=CLAUDE_TIMEOUT, check=False, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired) as err:
        raise ClaudeError(f"{context}: claude failed to run: {type(err).__name__}") from None
    if proc.returncode != 0:
        lines = [ln for ln in proc.stderr.strip().splitlines() if ln.strip()]
        raise ClaudeError(f"{context}: claude exited {proc.returncode}: {lines[-1] if lines else 'no stderr'}")
    try:
        outer = json.loads(proc.stdout)
    except ValueError:
        raise ClaudeError(f"{context}: claude returned invalid JSON: {proc.stdout[:200]!r}") from None
    if not isinstance(outer, dict) or outer.get("is_error") or outer.get("subtype") != "success":
        detail = str(outer.get("result"))[:200] if isinstance(outer, dict) else type(outer).__name__
        raise ClaudeError(f"{context}: claude reported an error: {detail}")
    if "structured_output" not in outer:
        raise ClaudeError(f"{context}: claude output has no structured_output")
    return outer["structured_output"]


def validate_classification(data, groups: list[dict], context: str) -> dict[str, dict]:
    ids = [g["id"] for g in groups]
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        raise ClaudeError(f"{context}: output has no 'groups' list")
    out: dict[str, dict] = {}
    for item in data["groups"]:
        if not isinstance(item, dict) or set(item) != {"id", "category", "games", "summary"}:
            raise ClaudeError(f"{context}: malformed group entry {str(item)[:200]!r}")
        gid = item["id"]
        if gid not in ids:
            raise ClaudeError(f"{context}: unknown group id {gid!r}")
        if gid in out:
            raise ClaudeError(f"{context}: duplicate group id {gid}")
        if item["category"] not in CATEGORIES:
            raise ClaudeError(f"{context}: group {gid}: invalid category {item['category']!r}")
        games = item["games"]
        if not isinstance(games, list) or not all(isinstance(n, str) and n.strip() for n in games):
            raise ClaudeError(f"{context}: group {gid}: games must be a list of non-empty strings")
        summary = item["summary"]
        if not isinstance(summary, str) or not summary.strip():
            raise ClaudeError(f"{context}: group {gid}: empty summary")
        for n in GAME_PLACEHOLDER_RE.findall(summary):
            if not 1 <= int(n) <= len(games):
                raise ClaudeError(f"{context}: group {gid}: summary uses GAME{n} but games has {len(games)} entries")
        out[gid] = item
    missing = [i for i in ids if i not in out]
    if missing:
        raise ClaudeError(f"{context}: no result for group ids {', '.join(missing)}")
    return out


def classify(groups: list[dict], model: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(groups), CLAUDE_BATCH):
        batch = groups[i:i + CLAUDE_BATCH]
        context = f"claude batch of groups {batch[0]['id']}..{batch[-1]['id']}"
        prompt = CLASSIFY_PROMPT + json.dumps(classification_input(batch), ensure_ascii=False, indent=1)
        out.update(validate_classification(run_claude(prompt, model, context), batch, context))
    return out


def author_names(group: dict) -> set[str]:
    names = set()
    for m in [*group["messages"], *group["context"]]:
        users = [m.get("author") or {}, *(m.get("mentions") or [])]
        names.update(u.get(k) for u in users for k in ("username", "global_name"))
        names.add((m.get("member") or {}).get("nick"))
    return {n.strip() for n in names if isinstance(n, str) and len(n.strip()) >= 3}


def word_re(text: str) -> re.Pattern:
    return re.compile(r"(?<!\w)" + re.escape(text) + r"(?!\w)", re.IGNORECASE)


def known_game_re(key: str) -> re.Pattern:
    """Whole-name, case-insensitive match of a games.json key; spaces/punctuation between letters are optional,
    the same normalisation as normalize_game()."""
    return re.compile(r"(?<!\w)" + r"[\W_]*".join(re.escape(ch) for ch in key) + r"(?!\w)", re.IGNORECASE)


_CUSA_SUFFIX = r"(?!\s*\(CUSA\d)"


def game_label(name: str, cusa: str | None) -> str:
    """'Name (CUSAxxxxx)' when the CUSA is known, the bare name when not; a game written as a CUSA id stays the id."""
    name = name.strip()
    if cusa is None:
        return name
    return cusa if CUSA_RE.fullmatch(name.replace(" ", "").upper()) else f"{name} ({cusa})"


def replace_known_games(text: str, games: dict[str, str]) -> str:
    """Backstop for game names the model wrote but did not list: any games.json name gets its CUSA id appended."""
    for key in sorted((k for k in games if len(k) >= 3), key=len, reverse=True):
        text = re.sub(known_game_re(key).pattern + _CUSA_SUFFIX,
                      lambda m, c=games[key]: f"{m.group(0)} ({c})", text, flags=re.IGNORECASE)
    return text


def render_summary(item: dict, group: dict, games: dict[str, str], guild_id: str) -> tuple[list[str], str]:
    mapped = []
    for name in item["games"]:
        cusa = map_game(name, games)
        if cusa is None:
            print(f"warning: group {group['id']}: unknown game {name!r}; add it to {GAMES_FILE}", file=sys.stderr)
        mapped.append(cusa)
    labels = [game_label(n, c) for n, c in zip(item["games"], mapped)]
    text = GAME_PLACEHOLDER_RE.sub(lambda m: labels[int(m.group(1)) - 1], item["summary"].strip())
    # Backstop: a listed name the model wrote out directly still gets its CUSA id.
    for name, cusa in zip(item["games"], mapped):
        if cusa and len(name.strip()) >= 3 and not CUSA_RE.fullmatch(name.strip().replace(" ", "").upper()):
            text = re.sub(word_re(name.strip()).pattern + _CUSA_SUFFIX,
                          lambda m, c=cusa: f"{m.group(0)} ({c})", text, flags=re.IGNORECASE)
    text = replace_known_games(text, games)
    for nick in sorted(author_names(group), key=len, reverse=True):
        text = word_re(nick).sub("a user", text)
    return sorted({c for c in mapped if c}), scrub(text, guild_id)


def general_title(cusa: list[str], category: str, msg_id: str) -> str:
    return f"[Discord #general] {','.join(cusa) or 'no-CUSA'} {category.replace('_', '-')} ({msg_id})"


def general_body(cfg: Config, msg_id: str, category: str, cusa: list[str], summary: str,
                 console_ids: list[str] | None = None) -> str:
    link = f"https://discord.com/channels/{cfg.guild_id}/{cfg.general_id}/{msg_id}"
    section = console_lookup_section(console_ids or [], cusa)
    head = "\n".join([
        "| Field | Value |",
        "| --- | --- |",
        "| Source | Discord #general |",
        f"| Category | {category.replace('_', '-')} |",
        f"| CUSA | {', '.join(cusa) or 'not detected'} |",
        f"| Discord message | {link} |",
        "",
        "### Summary",
        "",
        summary,
    ])
    # Only the summary part is cut, so the lookup section and the dedupe marker always survive BODY_LIMIT.
    tail = ("\n\n" + section if section else "") + "\n\n" + general_marker(msg_id)
    return head[:BODY_LIMIT - len(tail)] + tail


def sync_general(cfg: Config, client, gh, state: dict, state_path: Path, *, apply: bool, since_days: int,
                 model: str, games: dict[str, str], max_issues: int = MAX_ISSUES_PER_RUN,
                 max_comments: int = MAX_COMMENTS_PER_RUN, max_per_author: int = MAX_ACTIONS_PER_AUTHOR) -> dict:
    """#general -> classify with local Claude -> comment/create for bug categories. Never writes to Discord.

    A group whose actions would pass a per-run cap is skipped whole (nothing written) and the cursor is held
    before it, so a later run picks it up. Once a run-wide cap blocks a group, all later action groups are skipped.
    A cap only defers a group when something was already counted against it in this run: a group that is the
    first for the comment cap (or the first of its author) is never deferred but cut to that cap, its extra
    comments are dropped for good (summary["dropped"]) and the cursor moves past it. So no group is held forever
    by a cap; the oldest deferred group is the first action group of the next run. A cap of 0 still defers
    everything it covers (a pause)."""
    cid = cfg.general_id
    gstate = state.get("general", {})
    cursor = gstate.get("last_message_id") or snowflake_at(datetime.now(UTC) - timedelta(days=since_days))
    done: dict[str, int] = dict(gstate.get("messages", {}))
    posted_ids: dict[str, list[str]] = {k: list(v) for k, v in gstate.get("console_ids", {}).items()}
    refs: dict[str, dict | None] = {}

    def fetch_ref(ref: str) -> dict | None:
        if ref not in refs:
            try:
                refs[ref] = client.get(f"/channels/{cid}/messages/{ref}")
            except DiscordError as err:
                if err.status not in (403, 404):
                    raise
                refs[ref] = None
        return refs[ref]

    messages = fetch_messages(client, cid, cursor)
    groups = group_messages(messages, fetch_ref, set(done))
    results = classify(groups, model) if groups else {}
    summary: dict = {"dry_run": not apply, "mode": "general", "cursor": cursor, "next_cursor": cursor,
                     "counts": {c: 0 for c in CATEGORIES}, "groups": [], "labels": [], "failed": [], "skipped": [], "dropped": []}
    known_labels: set[str] | None = None
    open_issues: dict[str, int | None] = {}
    used = {"issues": 0, "comments": 0}
    per_author: dict[str, int] = {}
    capped = False

    def ensure_labels(names: list[str]) -> None:
        nonlocal known_labels
        if known_labels is None:
            known_labels = gh.list_labels()
        for name in names:
            if name.lower() in known_labels:
                continue
            if apply:
                gh.create_label(name)
            known_labels.add(name.lower())
            summary["labels"].append(name)

    def open_issue(cusa: str) -> int | None:
        if cusa not in open_issues:
            open_issues[cusa] = gh.find_open_cusa_issue(cusa)
        return open_issues[cusa]

    def new_ids(number: int, ids: list[str]) -> list[str]:
        known = known_console_ids(state, number) | set(posted_ids.get(str(number), []))
        return [i for i in ids if i not in known]

    def cap_check(author: str, n_issues: int, n_comments: int) -> tuple[str | None, int]:
        """(defer reason, comments allowed). A group first against a cap is cut to it instead of deferred,
        because a fresh run could never fit it either; n_issues is 0 or 1, so the issue cap never cuts."""
        nonlocal capped
        if capped:
            return "run cap reached earlier in this run", 0
        if used["issues"] + n_issues > max_issues:
            capped = True
            return f"issue cap ({max_issues} per run) reached", 0
        keep = n_comments
        mine = per_author.get(author, 0)
        if mine == 0 and max_per_author > 0:
            keep = min(keep, max(0, max_per_author - n_issues))
        if used["comments"] + keep > max_comments:
            if used["comments"] == 0 and max_comments > 0:
                keep = max_comments
            else:
                capped = True
                return f"comment cap ({max_comments} per run) reached", 0
        if mine + n_issues + keep > max_per_author:
            return f"per-author cap ({max_per_author} actions per run) reached", 0
        return None, keep

    def act(group: dict, category: str, cusa: list[str], text: str, entry: dict, ids: list[str]) -> None:
        gid = group["id"]
        marker = general_marker(gid)
        issues: list[int] = []
        # Plan with reads only, then check the caps before anything is written.
        targets = [(c, open_issue(c)) for c in cusa]
        remaining = [c for c, number in targets if number is None]
        found = gh.find_general_issue(gid) if remaining or not cusa else None
        n_comments = sum(1 for _, number in targets if number is not None)
        n_issues = 1 if (remaining or not cusa) and found is None else 0
        author = str((group["messages"][0].get("author") or {}).get("id", "?"))
        reason, keep = cap_check(author, n_issues, n_comments)
        if reason:
            entry["skipped"] = reason
            summary["skipped"].append({"id": gid, "reason": reason})
            return
        used["issues"] += n_issues
        used["comments"] += keep
        per_author[author] = per_author.get(author, 0) + n_issues + keep
        commented = [(c, number) for c, number in targets if number is not None]
        if keep < len(commented):
            # Over a cap on its own: the extra comments are dropped for good, the group still counts as done.
            entry["dropped"] = [c for c, _ in commented[keep:]]
            summary["dropped"].append({"id": gid, "cusa": entry["dropped"],
                                       "reason": f"group needs {len(commented)} comments, cut to {keep} by the caps"})
        for c, number in commented[:keep]:
            fresh = new_ids(number, ids)
            body = general_body(cfg, gid, category, [c], text, fresh)
            entry["action"].append({"type": "comment", "issue": number, "cusa": c})
            if apply and gh.issue_has_marker(number, marker):
                fresh = []  # comment already there, so its ids are not new
            elif apply:
                gh.comment(number, body)
            posted_ids[str(number)] = [*posted_ids.get(str(number), []), *fresh]
            issues.append(number)
        if remaining or not cusa:
            labels = GENERAL_LABELS + (["beta-regression"] if category == "beta_regression" else [])
            ensure_labels(labels)
            title = general_title(remaining, category, gid)
            action = {"type": "create", "title": title, "labels": labels, "issue": None}
            if found is not None:
                action.update(type="adopt", issue=found)
            elif apply:
                action["issue"], _ = gh.create_issue(
                    title, general_body(cfg, gid, category, remaining, text, ids), labels)
            if action["issue"] is not None:
                if action["type"] == "create":
                    posted_ids[str(action["issue"])] = list(ids)
                issues.append(action["issue"])
                # Search lags behind creation; later groups in this run must comment, not duplicate.
                open_issues.update({c: action["issue"] for c in remaining})
            entry["action"].append(action)
        if apply:
            done.update({m["id"]: issues[0] for m in group["messages"]})
            state["general"] = {**state.get("general", {}), "messages": done, "console_ids": posted_ids}
            save_state(state_path, state)

    for group in groups:
        item = results[group["id"]]
        category = item["category"]
        cusa, text = render_summary(item, group, games, cfg.guild_id)
        summary["counts"][category] += 1
        ids = extract_console_ids(*(m.get("content", "") for m in group["messages"]))
        entry = {"id": group["id"], "category": category, "cusa": cusa, "summary": text, "action": [],
                 "console_ids": ids}
        summary["groups"].append(entry)
        if category not in ACTION_CATEGORIES:
            continue
        try:
            act(group, category, cusa, text, entry, ids)
        except Exception as err:  # noqa: BLE001 - isolate one group from the rest
            detail = str(err) if isinstance(err, IntakeError) else type(err).__name__
            print(f"error: #general group {group['id']}: {detail}", file=sys.stderr)
            summary["failed"].append({"thread_id": group["id"], "error": detail})
    if messages:
        held = [int(f["thread_id"]) for f in summary["failed"]] + [int(k["id"]) for k in summary["skipped"]]
        if held:
            # Re-read from just before the oldest failed or capped group; done messages are skipped via state.
            summary["next_cursor"] = str(min(held) - 1)
        else:
            summary["next_cursor"] = max((m["id"] for m in messages), key=int)
    if apply and summary["next_cursor"] != cursor:
        state["general"] = {**state.get("general", {}), "messages": done, "console_ids": posted_ids,
                            "last_message_id": summary["next_cursor"]}
        save_state(state_path, state)
    return summary


def print_general_summary(summary: dict) -> None:
    print("DRY-RUN (use --apply to perform)" if summary["dry_run"] else "APPLIED")
    for name in summary["labels"]:
        print(f"label create: {name}")
    for g in summary["groups"]:
        for a in g["action"]:
            if a["type"] == "comment":
                print(f"comment: group {g['id']} ({g['category']}) {a['cusa']} -> issue #{a['issue']}")
            else:
                print(f"issue {a['type']}: group {g['id']} -> {a['title']!r} labels={a['labels']}"
                      + (f" -> #{a['issue']}" if a["issue"] else ""))
    print("counts: " + " ".join(f"{k}={v}" for k, v in summary["counts"].items()))
    print(f"cursor: {summary['cursor']} -> {summary['next_cursor']}")
    for item in summary.get("skipped", []):
        print(f"skipped (cap): group {item['id']} ({item['reason']}); left for the next run")
    for item in summary.get("dropped", []):
        print(f"dropped (cap): group {item['id']} comments for {', '.join(item['cusa'])} ({item['reason']})")
    for item in summary["failed"]:
        print(f"failed: group {item['thread_id']} ({item['error']})")


def print_summary(summary: dict) -> None:
    print("DRY-RUN (use --apply to perform)" if summary["dry_run"] else "APPLIED")
    for name in summary["labels"]:
        print(f"label create: {name}")
    for item in summary["created"]:
        print(f"issue create: thread {item['thread_id']} -> {item['title']!r} labels={item['labels']}"
              + (f" -> #{item['issue']}" if item["issue"] else ""))
    for item in summary["adopted"]:
        print(f"issue adopt: thread {item['thread_id']} -> #{item['issue']} (found by marker)")
    for item in summary["comments"]:
        print(f"comment: thread {item['thread_id']} message {item['message_id']} -> issue #{item['issue']}")
    for item in summary.get("links", []):
        dest = f"#{item['issue']}" if item["issue"] else f"thread {item['primary']} (new issue)"
        print(f"link: thread {item['thread_id']} -> {dest}"
              + (" (already linked, state only)" if not summary["dry_run"] and not item["posted"] else ""))
    for item in summary["acks"]:
        print(f"ack: thread {item['thread_id']}")
    for item in summary.get("skipped", []):
        print(f"skip: thread {item['thread_id']} ({item['reason']})")
    for item in summary.get("reactions", []):
        if item["remove"]:
            print(f"reaction delete: thread {item['thread_id']} {item['remove']}")
        print(f"reaction add: thread {item['thread_id']} {item['add']}")
    for item in summary["failed"]:
        print(f"failed: thread {item['thread_id']} ({item['error']})")
    if not any(summary.get(k) for k in ("created", "adopted", "comments", "links", "skipped", "reactions", "failed")):
        print("nothing to do")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="perform actions (default is dry-run)")
    ap.add_argument("--ack", action="store_true", help="post the issue number back in the thread (needs --apply)")
    ap.add_argument("--since-days", type=int, default=30, help="discover new threads from the last N days (default 30); threads with an issue always sync")
    ap.add_argument("--json", action="store_true", help="print a machine-readable summary")
    ap.add_argument("--skip", help="comma-separated thread ids to mark as skipped (needs --reason)")
    ap.add_argument("--reason", help="reason stored with --skip")
    ap.add_argument("--skip-file", type=Path, help="JSON {thread_id: reason} of threads to skip")
    ap.add_argument("--skip-status", choices=SKIP_STATUSES, default="not_bug",
                    help="status stored with --skip/--skip-file: done or not_bug (default)")
    ap.add_argument("--link-file", type=Path,
                    help="JSON {thread_id: issue number or primary thread id}: track threads under one issue")
    ap.add_argument("--react", action="store_true",
                    help="set status reactions on each tracked thread's starter message (public; dry-run prints plan)")
    ap.add_argument("--candidates", type=Path, help="write JSON of unprocessed threads for review")
    ap.add_argument("--general", action="store_true",
                    help="read the #general text channel instead of the forum; classify with local Claude")
    ap.add_argument("--claude-model", default="sonnet", help="model for --general classification (default sonnet)")
    ap.add_argument("--max-issues", type=int, default=MAX_ISSUES_PER_RUN,
                    help=f"--general: most issues created per run (default {MAX_ISSUES_PER_RUN})")
    ap.add_argument("--max-comments", type=int, default=MAX_COMMENTS_PER_RUN,
                    help=f"--general: most comments added per run (default {MAX_COMMENTS_PER_RUN})")
    ap.add_argument("--max-per-author", type=int, default=MAX_ACTIONS_PER_AUTHOR,
                    help=f"--general: most issues+comments per message author per run (default {MAX_ACTIONS_PER_AUTHOR})")
    args = ap.parse_args(argv)
    if min(args.max_issues, args.max_comments, args.max_per_author) < 0:
        ap.error("--max-issues, --max-comments and --max-per-author must be >= 0")
    if args.general and (args.ack or args.skip or args.skip_file or args.link_file or args.react or args.candidates):
        ap.error("--general cannot be combined with --ack, --skip, --skip-file, --link-file, --react or --candidates")
    if args.ack and not args.apply:
        ap.error("--ack requires --apply")
    if args.since_days < 0:
        ap.error("--since-days must be >= 0")
    if args.skip and not args.reason:
        ap.error("--skip requires --reason")
    candidates: list | None = [] if args.candidates else None
    if args.general:
        try:
            cfg = load_config()
            if not cfg.general_id:
                raise ConfigError("DISCORD_GENERAL_CHANNEL_ID is not set (required with --general)")
            summary = sync_general(cfg, DiscordClient(cfg.token), Gh(cfg.repo), load_state(STATE_FILE), STATE_FILE,
                                   apply=args.apply, since_days=args.since_days, model=args.claude_model,
                                   games=load_games(), max_issues=args.max_issues, max_comments=args.max_comments,
                                   max_per_author=args.max_per_author)
        except IntakeError as err:
            print(f"error: {err}", file=sys.stderr)
            return err.exit_code
        if args.json:
            print(json.dumps(summary, indent=2))
        else:
            print_general_summary(summary)
        return 1 if summary["failed"] else 0
    try:
        cfg = load_config()
        state = load_state(STATE_FILE)
        links = load_link_file(args.link_file) if args.link_file else {}
        skips = load_skip_file(args.skip_file) if args.skip_file else {}
        if args.skip:
            skips.update({t.strip(): args.reason for t in args.skip.split(",") if t.strip()})
        skipped = apply_skips(state, STATE_FILE, skips, apply=args.apply, status=args.skip_status)
        summary = sync(cfg, DiscordClient(cfg.token), Gh(cfg.repo), state, STATE_FILE,
                       apply=args.apply, ack=args.ack, since_days=args.since_days, candidates=candidates,
                       links=links)
        summary["skipped"] = skipped
        if args.react:
            reacted = sync_reactions(DiscordClient(cfg.token), Gh(cfg.repo), state, STATE_FILE, apply=args.apply)
            summary["reactions"] = reacted["reactions"]
            summary["failed"] += reacted["failed"]
        if candidates is not None:
            try:
                args.candidates.write_text(json.dumps(candidates, indent=2, ensure_ascii=False), encoding="utf-8")
            except OSError as err:
                raise IntakeError(f"cannot write candidates file {args.candidates}: {type(err).__name__}") from None
    except IntakeError as err:
        print(f"error: {err}", file=sys.stderr)
        return err.exit_code
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print_summary(summary)
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
