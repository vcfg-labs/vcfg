"""The next-beta plan: Claude proposes items, this module checks the evidence and keeps the history."""

from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

from daily_triage.common import REPO_ROOT, TriageError
from discord_intake import intake

STATUSES = {"fixed": "fixed", "likely_helped": "likely helped", "not_fixed": "not fixed", "needs_info": "needs info"}
ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{2,60}")
WHERE_RE = re.compile(r"([\w./-]+):(\d+)")
MIN_QUOTE = 15
SHOW_FIXED_DAYS = 14
MAX_ITEMS = 500
PRIORITIES = ("high", "medium", "low")
TEXT_FIELDS = {"title": 200, "cause": 1500, "proposed_fix": 1500, "version": 40}


def _flat(text: str) -> str:
    return " ".join(str(text).split()).casefold()


def proof(evidence, collection: dict, cusa: list[str]) -> str | None:
    """Text of a real proof that a problem is fixed, or None.

    Two things count: a message of the person who reported it, or the notes of a published full release.
    Whether the message says "fixed" is Claude's reading; that it exists and who wrote it is checked here.
    """
    if not isinstance(evidence, dict):
        return None
    if evidence.get("kind") == "user_confirmed":
        target, message = str(evidence.get("target")), evidence.get("message_id")
        if message in collection["targets"].get(target, {}).get("owner_messages", []):
            return f"the reporter confirmed it ({target}, message {message})"
    if evidence.get("kind") == "release":
        quote = _flat(evidence.get("quote", ""))
        for release in collection["releases"]:
            if release["tag"] != evidence.get("tag") or release["prerelease"] or len(quote) < MIN_QUOTE:
                continue
            for line in release["body"].splitlines():
                named = set(intake.CUSA_RE.findall(line))
                if quote in _flat(line) and (not named or named & set(cusa)):
                    return f"release {release['tag']}: {' '.join(line.split())[:200]}"
    return None


def check_where(where: str) -> bool:
    """file:line exists in this checkout."""
    m = WHERE_RE.fullmatch(where)
    if not m:
        return False
    path = (REPO_ROOT / m.group(1)).resolve()
    if not path.is_relative_to(REPO_ROOT) or not path.is_file():
        return False
    with path.open("rb") as fh:
        return 0 < int(m.group(2)) <= sum(1 for _ in fh)


def _strings(value, limit: int, count: int = 30) -> list[str]:
    return [" ".join(v.split())[:limit] for v in value if isinstance(v, str)][:count] if isinstance(value, list) else []


def _clean(raw: dict, old: dict | None, collection: dict, today: str) -> dict:
    item = {k: " ".join(str(raw.get(k) or "").split())[:n] for k, n in TEXT_FIELDS.items()}
    item["id"] = raw["id"]
    item["cusa"] = [c for c in _strings(raw.get("cusa"), 9) if re.fullmatch(r"CUSA\d{5}", c)]
    item["evidence"] = _strings(raw.get("evidence"), 400)
    item["sources"] = _strings(raw.get("sources"), 60)
    where = _strings(raw.get("where"), 200)
    item["where"] = [w for w in where if check_where(w)]
    notes = [f"location not found in the code: {w}" for w in where if w not in item["where"]]
    item["priority"] = raw.get("priority") if raw.get("priority") in PRIORITIES else "medium"
    status = raw.get("status")
    if not isinstance(status, str) or status not in STATUSES:
        notes.append("unknown status")
        status = "needs_info"
    proven = proof(raw.get("proof"), collection, item["cusa"])
    if status == "fixed" and not proven and old and old["status"] == "fixed":
        proven = old["proof"]
    if status == "fixed" and not proven:
        notes.append("called fixed without proof")
        status = "likely_helped"
    if status != "needs_info" and not proven and not item["evidence"]:
        notes.append("no evidence given")
        status = "needs_info"
    item.update(status=status, proof=proven if status == "fixed" else None, notes=notes, updated=today,
                first_seen=old["first_seen"] if old else today)
    was_fixed = bool(old) and old["status"] == "fixed"
    if status == "fixed":
        item["fixed_on"] = old["fixed_on"] if was_fixed else today
        item["change"] = "fixed" if not was_fixed else "same"
    else:
        item["change"] = "new" if not old else "came back" if was_fixed else "same"
    return item


def merge(proposed, previous: dict, collection: dict, today: date) -> dict:
    """Every old item stays: one that Claude left out is carried over as it was."""
    if not isinstance(proposed, dict) or not isinstance(proposed.get("items"), list):
        raise TriageError("plan.json has no item list")
    old = {i["id"]: i for i in previous.get("items", [])}
    out: dict[str, dict] = {}
    for raw in proposed["items"][:MAX_ITEMS]:
        if not isinstance(raw, dict) or not ID_RE.fullmatch(str(raw.get("id", ""))) or raw["id"] in out:
            continue
        out[raw["id"]] = _clean(raw, old.get(raw["id"]), collection, today.isoformat())
    for key, item in old.items():
        out.setdefault(key, {**item, "change": "same"})
    return {"date": today.isoformat(), "items": list(out.values())}


def render(plan: dict) -> str:
    today = date.fromisoformat(plan["date"])
    # Plans from before the field have no priority.
    items = sorted(plan["items"], key=lambda i: PRIORITIES.index(i.get("priority", "medium")))
    open_items = [i for i in items if i["status"] != "fixed"]
    fixed = [i for i in items if i["status"] == "fixed"
             and today - date.fromisoformat(i["fixed_on"]) <= timedelta(days=SHOW_FIXED_DAYS)]
    lines = [f"# Next beta plan, {plan['date']}", ""]
    for title, group in (("New", [i for i in open_items if i["change"] == "new"]),
                         ("Still open", [i for i in open_items if i["change"] != "new"]),
                         (f"Fixed in the last {SHOW_FIXED_DAYS} days", fixed)):
        lines += [f"## {title} ({len(group)})", ""]
        for i in group:
            lines.append(f"### {i['title'] or i['id']} [{', '.join(i['cusa']) or 'no CUSA'}]")
            status = STATUSES[i["status"]] + (f" in {i['version']}" if i["version"] and i["status"] == "fixed" else "")
            lines.append(f"- Status: {status}" + (" (came back)" if i["change"] == "came back" else ""))
            lines += [f"- {label}: {value}" for label, value in (
                ("Priority", i.get("priority", "medium")),
                ("Proof", i["proof"]), ("Evidence", "; ".join(i["evidence"])), ("Cause", i["cause"]),
                ("Where", ", ".join(i["where"])), ("Proposed fix", i["proposed_fix"]),
                ("Sources", ", ".join(i["sources"])), ("Check", "; ".join(i["notes"])),
                ("First seen", i["first_seen"])) if value]
            lines.append("")
    return "\n".join(lines)


def write_plan(path: Path, plan: dict) -> None:
    path.write_text(render(plan), encoding="utf-8")
