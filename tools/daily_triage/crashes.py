"""Parse crash and manual reports and group crashes by signal, thread, module+offset and CUSA."""

from __future__ import annotations

import re
from collections import Counter

from discord_intake import intake

# Logs come from strangers: numbers have a strict form and length, and clip() keeps lines short, because several
# patterns here need quadratic time in the length of a line.
MAX_LINE = 4_000
MAX_TEXT = 8_000_000
CRASH_RE = re.compile(
    r"=== CRASH (?P<signal>[A-Z0-9_]{1,40}) \(sig=(?P<sig>\d{1,9}) code=(?P<code>-?\d{1,12})\) "
    r"at (?P<at>\d{1,12}(?:\.\d{1,9})?)s \| (?P<fields>[^\n]*?)\| tid=(?P<tid>\d{1,20}) '(?P<thread>[^'\n]*)' ===")
RIP_RE = re.compile(r"uc\[28\] \(\+0x0e0\) = 0x(?P<rip>[0-9a-fA-F]{1,16})(?:[ \t]+->[ \t]+(?P<where>\S+?\+0x[0-9a-fA-F]+))?")
RIP_QUERY_RE = re.compile(r"VM_QUERY\(RIP\):\s*va=0x(?P<va>[0-9a-fA-F]{1,16})\.\.\S+[^\n]*?name='(?P<name>[^'\n]*)'")
FG_BUFFERS_RE = re.compile(r"mbuf_state=(\d{1,9}) gpu_state=(\d{1,9})")
FG_SAFE_RE = re.compile(r"safe=(\d{1,9}/\d{1,9})")
REASON_RES = (
    re.compile(r'"apply_reason":"([A-Z0-9_ ]{2,40})"'),
    re.compile(r"INERT: ([A-Z0-9][A-Z0-9 ()]{2,40}?)(?=[\"'\n])"),
    re.compile(r"refused(?: at frame \d+)? \(([A-Z0-9 ]{2,40})\)"),
)
HEADER_RE = re.compile(r"^# Title: (?P<cusa>\S+) \| Kind: (?P<kind>\w+) \| Version: (?P<version>\S+)", re.MULTILINE)
CONSOLE_RE = re.compile(r"\bCONSOLE ([0-9A-Fa-f]{8})\b")
NEO_RE = re.compile(r"\bconsole: neo=([01])\b")
FIRMWARE_RE = re.compile(r"^firmware: ([\d.]{3,20})", re.MULTILINE)
LOG_ID_RE = re.compile(r"(?<![\w#&/])#([0-9A-Fa-f]{6})(?!\w)"
                       r"|\b(?:logs?|reports?|crash|archive)(?: +(?:id|number|no\.?))? *[:=]? *([0-9A-Fa-f]{6})\b",
                       re.IGNORECASE)


def find_log_ids(text: str) -> list[str]:
    """Upper-case 6-hex log ids that a user quotes. Without '#' an id needs a digit: 'crash facade' is a word."""
    out = []
    for m in LOG_ID_RE.finditer(text or ""):
        value = (m.group(1) or m.group(2)).upper()
        if m.group(1) or re.search(r"\d", value):
            out.append(value)
    return list(dict.fromkeys(out))


def _place(section: str) -> str:
    rip = RIP_RE.search(section)
    if rip and rip.group("where"):
        return rip.group("where")
    query = RIP_QUERY_RE.search(section)
    if not query:
        return "unknown"
    name = query.group("name") or "unnamed memory"
    offset = int(rip.group("rip"), 16) - int(query.group("va"), 16) if rip else -1
    # Memory without a file moves from boot to boot, so its offset would split one crash into many groups.
    if name.startswith("anon:"):
        return "anonymous memory"
    if offset < 0 or name == "unnamed memory":
        return name
    return f"{name}+0x{offset:x}"


def parse_crashes(text: str) -> list[dict]:
    """One entry per crash. The same line stands in the header and in the dump; the one with the dump wins."""
    marks = list(CRASH_RE.finditer(text))
    found: dict[tuple, dict] = {}
    for i, m in enumerate(marks):
        section = text[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        fields = dict(re.findall(r"(\w+)=(-?\d{1,18})(?!\d)", m.group("fields")))
        crash = {
            "signal": m.group("signal"), "code": int(m.group("code")), "at_s": float(m.group("at")),
            "tid": m.group("tid"), "thread": m.group("thread"), "flips": int(fields.get("flips", 0)),
            "alloc_fail": int(fields.get("alloc_fail", 0)), "place": _place(section),
        }
        key = (crash["signal"], crash["code"], m.group("at"), crash["tid"])
        if key not in found or found[key]["place"] == "unknown":
            found[key] = crash
    return list(found.values())


def clip(text: str) -> str:
    """Start and end of a huge text, and no long lines: a longer line is broken, not cut."""
    if len(text) > MAX_TEXT:
        text = f"{text[:MAX_TEXT // 2]}\n[cut]\n{text[-MAX_TEXT // 2:]}"
    return re.sub(rf"([^\n]{{{MAX_LINE}}})(?=[^\n])", r"\1\n", text)


def _fg_state(text: str) -> str | None:
    for line in text.splitlines():
        start = line.find("FG_STATE:")
        buffers = FG_BUFFERS_RE.search(line, start) if start >= 0 else None
        safe = FG_SAFE_RE.search(line, buffers.end()) if buffers else None
        if safe:
            return f"mbuf={buffers.group(1)} gpu={buffers.group(2)} safe={safe.group(1)}"
    return None


def summarise_report(text: str) -> dict:
    """`text` went through clip()."""
    head = HEADER_RE.search(text)
    neo = NEO_RE.search(text)
    firmware = FIRMWARE_RE.search(text)
    return {
        "cusa": head.group("cusa") if head and re.fullmatch(r"CUSA\d{5}", head.group("cusa")) else None,
        "version": head.group("version") if head else None,
        "crashes": parse_crashes(text),
        "fg_state": _fg_state(text),
        "reasons": sorted({r.strip() for rx in REASON_RES for r in rx.findall(text)}),
        "consoles": sorted({c.upper() for c in CONSOLE_RE.findall(text)} | set(intake.extract_console_ids(text))),
        "model": {"0": "base", "1": "pro"}[neo.group(1)] if neo else None,
        "firmware": firmware.group(1) if firmware else None,
    }


def thread_family(name: str) -> str:
    """'Background 2' and 'Background 3' are workers of one pool."""
    return re.sub(r"\d+$", "N", name)


def group_crashes(reports: list[dict]) -> list[dict]:
    """reports: items with id, cusa, version and the summarise_report fields. Largest group first."""
    groups: dict[tuple, dict] = {}
    seen: set[tuple] = set()
    for rep in reports:
        for crash in rep.get("crashes", []):
            # A later report of the same console carries the dump of an earlier crash again.
            event = (rep.get("cusa"), crash["signal"], crash["code"], crash["at_s"], crash["tid"], crash["flips"])
            if event in seen:
                continue
            seen.add(event)
            key = (crash["signal"], thread_family(crash["thread"]), crash["place"], rep.get("cusa") or "no-CUSA")
            g = groups.setdefault(key, {
                "signal": key[0], "thread": key[1], "place": key[2], "cusa": key[3], "count": 0, "log_ids": [],
                "versions": Counter(), "consoles": set(), "models": Counter(), "fg_states": Counter(),
                "reasons": Counter(), "flips": [], "alloc_fail_seen": False})
            g["count"] += 1
            if rep["id"] not in g["log_ids"]:
                g["log_ids"].append(rep["id"])
            g["versions"][rep.get("version") or "unknown"] += 1
            g["consoles"].update(rep.get("consoles", []))
            for name, value in (("models", rep.get("model")), ("fg_states", rep.get("fg_state"))):
                if value:
                    g[name][value] += 1
            g["reasons"].update(rep.get("reasons", []))
            g["flips"].append(crash["flips"])
            g["alloc_fail_seen"] |= crash["alloc_fail"] > 0
    out = []
    for g in groups.values():
        flips = g.pop("flips")
        out.append({**g, "consoles": sorted(g["consoles"]), "flips_min": min(flips), "flips_max": max(flips),
                    **{k: dict(g[k].most_common()) for k in ("versions", "models", "fg_states", "reasons")}})
    return sorted(out, key=lambda g: (-g["count"], g["cusa"], g["place"]))
