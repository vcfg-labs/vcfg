"""Local memory of the people we help: console ids, log ids, games and setup answers.

Keyed by the real person id of collect.People: a Discord id or "gh:<login>". Claude sees it only under the anonymous
labels of a run, without console ids.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

from daily_triage.analyse import MAX_OUTPUT_BYTES
from daily_triage.common import TriageError, read_json, write_json

SETUP_DAYS = 30
FORGET_DAYS = 180
KEEP = {"vcfg_ids": 5, "log_ids": 10, "games": 10}
SETUP_RES = {
    "loader": re.compile(r"[\w .()+/-]{1,40}", re.ASCII),
    "goldhen": re.compile(r"[0-9A-Za-z. -]{1,20}", re.ASCII),
    "entry": re.compile(r"browser|bluray"),
}


def stamp(now: datetime) -> str:
    return f"{now:%Y-%m-%dT%H:%M:%SZ}"


def _fresh(users: dict, now: datetime) -> dict:
    """Without people not seen for FORGET_DAYS and without setup answers older than SETUP_DAYS."""
    forget, old = stamp(now - timedelta(days=FORGET_DAYS)), stamp(now - timedelta(days=SETUP_DAYS))
    out = {}
    for key, user in users.items():
        if user["seen"] < forget:
            continue
        if "setup" in user and user["setup"]["time"] < old:
            user = {k: v for k, v in user.items() if k != "setup"}
        out[key] = user
    return out


def load(path: Path, now: datetime) -> dict:
    return _fresh(read_json(path, {}), now)


def save(path: Path, users: dict, now: datetime) -> None:
    write_json(path, _fresh(users, now))


def _person(users: dict, key: str, now: datetime) -> dict:
    user = users.setdefault(key, {"vcfg_ids": [], "log_ids": [], "games": []})
    user["seen"] = stamp(now)
    return user


def touch(users: dict, key: str, now: datetime) -> None:
    if key in users:
        _person(users, key, now)


def _keep(old: list, new: list, size: int, key=lambda x: x) -> list:
    """Newest last; a value that comes again moves to the end."""
    fresh = {key(n) for n in new}
    return ([o for o in old if key(o) not in fresh] + new)[-size:]


def link(users: dict, key: str, entry: dict, now: datetime) -> None:
    """The person `key` quoted the log id of this report entry."""
    user = _person(users, key, now)
    cusa = entry["cusa"] or next((p["cusa"] for p in entry["parts"] if p["cusa"]), None)
    user["vcfg_ids"] = _keep(user["vcfg_ids"], entry["consoles"], KEEP["vcfg_ids"])
    user["log_ids"] = _keep(user["log_ids"], [{"id": entry["id"], "cusa": cusa, "time": entry["time"]}],
                            KEEP["log_ids"], key=lambda x: x["id"])
    user["games"] = _keep(user["games"], [cusa] if cusa else [], KEEP["games"])


def last_log(user: dict) -> str:
    return max((x["time"] for x in user["log_ids"]), default="")


def for_claude(users: dict, people: dict[str, str]) -> dict:
    """Run label -> what we know of that person. No real id and no console id."""
    return {label: {"known_log_ids": [x["id"] for x in user["log_ids"]], "games": user["games"],
                    "setup": user.get("setup"), "has_vcfg_id": bool(user["vcfg_ids"])}
            for label, key in people.items() if (user := users.get(key))}


def _valid(given) -> bool:
    return isinstance(given, dict) and all(
        k in SETUP_RES and (v is None or isinstance(v, str) and SETUP_RES[k].fullmatch(v)) for k, v in given.items())


def stated_setup(path: Path, people: dict[str, str], log) -> dict[str, dict]:
    """Real id -> the setup answers in the optional output users.json. A bad entry is left out, never an error."""
    if not path.exists():
        return {}
    if path.is_symlink() or path.stat().st_size > MAX_OUTPUT_BYTES:
        log("output users.json: refused (a link or too large)")
        return {}
    try:
        data = read_json(path)
    except TriageError as err:
        log(f"output users.json: {err}")
        return {}
    if not isinstance(data, dict):
        log("output users.json: not an object")
        return {}
    out = {}
    for label, given in data.items():
        if label not in people or not _valid(given):
            log(f"output users.json: entry {label if label in people else '(unknown person)'} left out, invalid")
            continue
        stated = {k: v for k, v in given.items() if v is not None}
        if stated:
            out[people[label]] = stated
    return out


def remember_setup(users: dict, stated: dict[str, dict], now: datetime) -> None:
    for key, given in stated.items():
        user = _person(users, key, now)
        user["setup"] = {"loader": None, "goldhen": None, "entry": None, **user.get("setup", {}), **given,
                         "time": stamp(now)}
