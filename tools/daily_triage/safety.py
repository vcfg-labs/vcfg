"""Checks for every text before it becomes public. A failed check blocks the text; nothing is rewritten."""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from functools import cache
from pathlib import Path

from daily_triage.collect import EMAIL_RE
from daily_triage.common import REPO_ROOT, Settings, TriageError, run_process
from discord_intake import intake

DISCORD_LIMIT = 1500
GITHUB_LIMIT = 3000

IPV6_RE = re.compile(r"(?<![\w:])(?:[0-9a-f]{1,4}:){3,7}[0-9a-f]{0,4}(?![\w:])|(?<![\w:])(?:[0-9a-f]{1,4}:)*:"
                     r"(?::?[0-9a-f]{1,4}){2,}(?![\w:])", re.IGNORECASE)
SECRET_RE = re.compile(
    r"[MNO][\w-]{22,}\.[\w-]{5,}\.[\w-]{25,}"  # Discord bot token
    r"|gh[pousr]_\w{20,}|github_pat_\w{20,}|sk-[\w-]{20,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|xox[abprs]-[\w-]{10,}"
    r"|-----BEGIN|ssh-(?:rsa|ed25519) |/api/webhooks/"
    r"|\b(?:password|passwd|token|secret|api[_ -]?key)\s*[:=]\s*\S{6,}", re.IGNORECASE)
LOCAL_PATH_RE = re.compile(
    r"(?<![\w.])(?:/(?:home|Users|root|tmp|var|etc|opt|srv|usr|run|media|proc)(?:/|\b)|/mnt/(?!usb)|~/)"
    r"|(?<!\w)[A-Za-z]:[\\/](?!/)|\\\\\w|%\w+%\\|\bfile://", re.IGNORECASE)
SOURCE_RE = re.compile(r"\b[\w/.-]+\.(?:c|h|cc|cpp|hpp|py|s|asm|sh|ps1)(?::\d+)?\b(?!/)", re.IGNORECASE)
# Every dotted word is a domain name unless it ends like a file that users really have. New top level domains
# appear all the time, so there is no list of them here.
DOMAIN_RE = re.compile(
    r"(?<![^\W_])(?:[^\W_](?:[\w-]*[^\W_])?\.)+(?!(?:bin|prx|sprx|elf|self|sfo|pkg|ini|cfg|txt|log|zip|json|png|jpg|mp4)"
    r"(?![^\W_]))(?:xn--[a-z0-9-]+|[^\W\d_]{2,})(?![^\W_])", re.IGNORECASE)
WWW_RE = re.compile(r"(?<![^\W_])www\.", re.IGNORECASE)
MARKDOWN_LINK_RE = re.compile(r"\]\(\s*<?([^)\s>]*)|^\s*\[[^\]\n]+\]:\s*<?(\S+)|\b(?:href|src)\s*=\s*(\S*)",
                              re.IGNORECASE | re.MULTILINE)
CODE_BLOCK_RE = re.compile(r"```|~~~|^(?: {4}|\t)\s*(?![\s*\d-])", re.MULTILINE)
SPLIT_SECRET_RE = re.compile(r"gh[pousr]_[A-Za-z0-9]{20}|github_pat_\w{20}|sk-(?:ant|proj)-|AKIA[0-9A-Z]{16}"
                             r"|AIza[\w-]{30}|xox[abprs]-\w{4,}-|-----BEGIN|/api/webhooks/")
BOT_TOKEN_RE = re.compile(r"(?=([MNO][\w-]{23,27})\.[\w-]{5,7}\.[\w-]{25})")
# These are published as they are, so users may see their sentences.
PUBLIC_FILES = re.compile(r"README(?:_RU)?\.md|docs/COMPATIBILITY\w*(?:\.\w+)*\.md|docs/FAQ\w*\.md"
                          r"|\.claude/commands/daily-triage\.md")
SHARED_WORDS, SHARED_CHARS = 12, 25
REPO_REF_RE = re.compile(r"(?<![\w/.-])([\w.-]+/[\w.-]+)#\d+")
COMMIT_RE = re.compile(r"(?<![\w/])[0-9a-f]{40}(?!\w)", re.IGNORECASE)
CONSOLE_ID_RE = re.compile(r"(?<![\w#])(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{8}(?!\w)", re.IGNORECASE)
AT_RE = re.compile(r"@\S")
ANY_URL_RE = re.compile(r"(?:[a-z][a-z0-9+.-]*:)?//[^\s<>()\[\]`'\"]+", re.IGNORECASE)
LINK_TRICK_RE = re.compile(r"\.\.|@|\\|%(?:2e|2f|5c|40|00)", re.IGNORECASE)


def load_blocklist(path: Path) -> list[str]:
    """One name per line, '#' starts a comment. A missing file is an empty list here; live posting refuses it."""
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise TriageError(f"{path} is not UTF-8: save it again with the encoding UTF-8") from None
    lines = (line.split("#", 1)[0].strip() for line in text.splitlines())
    return [line for line in lines if line]


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _squash(text: str) -> str:
    return re.sub(r"[\W_]+", "", _fold(text))


def has_blocked_name(text: str, names: list[str]) -> bool:
    """Whole words for every name; names of six letters and more also when split up, like 'n a m e'."""
    folded, squashed = _fold(text), _squash(text)
    for name in names:
        if re.search(rf"(?<!\w){re.escape(_fold(name))}(?!\w)", folded):
            return True
        short = _squash(name)
        if len(short) >= 6 and short in squashed:
            return True
    return False


def url_allowed(url: str, settings: Settings) -> bool:
    if LINK_TRICK_RE.search(url):
        return False
    prefixes = [f"https://github.com/{settings.public_repo}", *settings.allowed_links]
    if settings.intake:
        prefixes.append(f"https://discord.com/channels/{settings.intake.guild_id}")
    url = url.rstrip(".,;:!?*_")
    return any(url == p.rstrip("/") or url.startswith(p.rstrip("/") + "/") for p in prefixes)


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", _fold(text))


@cache
def private_text() -> str:
    """The words of all tracked text files, one file per line. About 35 MB; binary files are left out."""
    listed = run_process(["git", "-C", str(REPO_ROOT), "ls-files", "-z"], timeout=60)
    if listed.code != 0:
        raise TriageError("git could not list the files of the repository")
    out = []
    for name in listed.out.split("\0"):
        path = REPO_ROOT / name
        if name and path.is_file() and not PUBLIC_FILES.fullmatch(name):
            data = path.read_bytes()
            if b"\0" not in data[:8192]:
                out.append(" ".join(_words(data.decode("utf-8", "replace"))))
    return "\n".join(out)


def copied(text: str, private: str) -> bool:
    """A long run of words, or one long identifier, that is also in our files."""
    words = _words(text)
    runs = {" ".join(words[i:i + SHARED_WORDS]) for i in range(len(words) - SHARED_WORDS + 1)}
    return any(r in private for r in runs | {w for w in words if len(w) >= SHARED_CHARS})


def _split_secret(text: str, settings: Settings) -> bool:
    """A secret with spaces or line breaks inside. Only exact forms: joined prose would match loose ones."""
    joined = "".join(text.split())
    if SPLIT_SECRET_RE.search(joined) or any(len(v) >= 8 and v.casefold() in joined.casefold()
                                             for v in settings.secrets()):
        return True
    for m in BOT_TOKEN_RE.finditer(joined):  # the first part of a bot token is its numeric id in base64
        try:
            if base64.urlsafe_b64decode(m[1] + "=" * (-len(m[1]) % 4)).isdigit():
                return True
        except binascii.Error:
            continue
    return False


def problems(text, settings: Settings, names: list[str], limit: int, private: str = "") -> list[str]:
    """Reasons to block the text. They never repeat the found value: the reasons go into the log."""
    if not isinstance(text, str) or not text.strip():
        return ["empty text"]
    out = []
    if len(text) > limit:
        out.append(f"longer than {limit} characters")
    if any(unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs") and c not in "\n\t" for c in text):
        out.append("hidden or control characters")
    if "<!--" in text or "-->" in text:
        out.append("HTML comment")
    if CODE_BLOCK_RE.search(text):
        out.append("code block")
    links = ANY_URL_RE.findall(text) + ["".join(m) for m in MARKDOWN_LINK_RE.findall(text)]
    if WWW_RE.search(text) or any(not url_allowed(u, settings) for u in links):
        out.append("link that is not allowed")
    bare = ANY_URL_RE.sub(" ", text)
    checks = (
        ("mention", intake.MENTION_RE.search(text) or re.search(r"<[@#]|<id:", text) or AT_RE.search(bare)),
        ("email", EMAIL_RE.search(bare)), ("IP address", intake.IPV4_RE.search(bare) or IPV6_RE.search(bare)),
        ("secret", SECRET_RE.search(text) or _split_secret(text, settings)), ("local path", LOCAL_PATH_RE.search(bare)),
        ("source file name", SOURCE_RE.search(bare)), ("domain name", DOMAIN_RE.search(bare)),
        ("commit hash", COMMIT_RE.search(text)), ("console id", CONSOLE_ID_RE.search(bare)),
        ("private repository", re.search(r"\bvcfg-dev\b", text, re.IGNORECASE)
         or str(REPO_ROOT).casefold() in text.casefold()),
        ("other repository", any(r.casefold() != settings.public_repo.casefold() for r in REPO_REF_RE.findall(text))),
        ("value from the config", any(v.casefold() in text.casefold() for v in settings.secrets())),
        ("text from the private repository", copied(text, private)),
        ("name from the blocklist", has_blocked_name(text, names)),
    )
    return out + [name for name, hit in checks if hit]
