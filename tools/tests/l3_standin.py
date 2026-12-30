"""Small stand-ins for the console-log readers of the test stand (tools/pipeline/l3: state.py, gameplay.py), which is not public.

tools/shot/boot_ab.py and tools/shot/run_cycle.py import them, so without them their tests would not even start. A stand-in
reads just the lines the fake consoles of test_boot_ab and test_ps4ctl_shot write; where the real modules are there they are
used, and nothing here is.
"""
import collections
import re
import sys
import types
from pathlib import Path

CRASH, UNKNOWN, MENU, GAMEPLAY = "crash", "unknown", "menu", "gameplay"
Evidence = collections.namedtuple("Evidence", "cusa klog probe running status_ok", defaults=("", "", "", True))


def crash_lines(klog: str, cusa: str) -> list[str]:
    return [ln for ln in klog.splitlines() if "App Crash" in ln]


def thumbs(probe: str) -> list[int]:
    return [int(x) for x in re.findall(r"THUMB .*?motion=(\d+)", probe)]


def classify(ev) -> tuple[str, str]:
    bad = crash_lines(ev.klog, ev.cusa)
    if bad or (ev.status_ok and not ev.running):
        return CRASH, bad[0] if bad else "not running"
    return UNKNOWN, ""


def gameplay_state(live: str) -> str:
    hit = re.search(r"AUTOPILOT: (gameplay|giveup)|REMOTE: route played to the end", live)
    return "" if not hit else hit.group(1) or "gameplay"


def install(root: Path) -> bool:
    """Put the stand-ins in place of the missing modules and say so; False: the real ones are there."""
    l3 = root / "tools" / "pipeline" / "l3"
    if (l3 / "state.py").is_file() and (l3 / "gameplay.py").is_file():
        return False
    state, gameplay = types.ModuleType("state"), types.ModuleType("gameplay")
    vars(state).update(CRASH=CRASH, UNKNOWN=UNKNOWN, MENU=MENU, GAMEPLAY=GAMEPLAY, Evidence=Evidence, crash_lines=crash_lines, thumbs=thumbs, classify=classify)
    gameplay.state = gameplay_state
    sys.modules.update(state=state, gameplay=gameplay)
    print("SKIPPED: the real readers of the console's log, needs tools/pipeline/l3 (not public); small stand-ins read the lines of this test", flush=True)
    return True
