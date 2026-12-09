#!/usr/bin/env python3
"""Source-level checks for launcher session-summary upload (docs/telemetry/session-v1.md, Flow step 2)."""

from __future__ import annotations

from pathlib import Path
import re
import sys

MAIN_C = Path(__file__).resolve().parents[2] / "launcher" / "src" / "main.c"


def func_body(src: str, name: str) -> str:
    m = re.search(r"^static void %s\(App \*a\)\n\{\n(.*?)^\}\n" % name, src, re.S | re.M)
    assert m, name + " not found"
    return m.group(1)


def main() -> int:
    src = MAIN_C.read_text()
    crash = func_body(src, "check_auto_send_crashes")
    sess = func_body(src, "send_pending_sessions")

    gate = "if (!a->net_telemetry || !a->telemetry_host[0]) return;"
    assert gate in crash, "crash gate changed"
    assert sess.lstrip().split("\n", 1)[1].lstrip().startswith(gate) or gate in sess.split("opendir")[0], \
        "session gate differs from crash gate"

    assert '#define SESSION_MAX_SEND 50' in src and "tried < SESSION_MAX_SEND" in sess, "cap 50"
    assert '#define SESSION_MAX_BYTES 8192' in src and "n > SESSION_MAX_BYTES" in sess, "8 KB limit"
    assert '"\\"end\\":\\"running\\""' in sess and "SESSION_LIVE_SECS" in sess and "#define SESSION_LIVE_SECS 60" in src, "live skip"
    assert '"session"' in sess and "net_send_payload(" in sess and "application/json" in sess, "kind/send"

    # delete only: on rc == 0 (200), on a definite 400/413 refusal, or an empty / oversize file
    rm = [m.start() for m in re.finditer(r"remove\(p\)", sess)]
    assert len(rm) == 3, "expected exactly 3 remove calls"
    assert "n == 0 || n > SESSION_MAX_BYTES" in sess[: rm[0]], "first remove must be the empty/oversize branch"
    assert re.search(r"if \(rc == 0\) \{ remove\(p\); sent\+\+;", sess), "delete not tied to rc == 0"
    assert re.search(r"if \(rc != -10\) \{ kept\+\+; break; \}", sess), "no stop on network failure"
    refuse = sess[sess.index("rc != -10"):]
    assert re.search(r"g_net_last_status == 400 \|\| g_net_last_status == 413\) \{[^}]*remove\(p\);", refuse), \
        "400/413 must drop the file"
    assert "#define SESSION_MAX_REFUSED 3" in src and "++refused >= SESSION_MAX_REFUSED) break;" in refuse, \
        "stop after 3 non-200 answers"
    # net_send_payload exposes the parsed HTTP status, reset per call
    send = src[src.index("static int net_send_payload("):]
    send = send[: send.index("\n}\n")]
    assert "g_net_last_status = 0;" in send and "g_net_last_status = (resp[9] - '0') * 100" in send, "status parse"
    assert "session_send: sent %d, kept %d, skipped %d, dropped %d" in sess, "summary log"
    assert "qsort(" in sess, "oldest first"

    # called at launcher start right after crash auto-send
    assert re.search(r"check_auto_send_crashes\(a\);\n\s*send_pending_sessions\(a\);\n\s*\n\s*if \(video_init\(\)\)", src), "call site"
    print("test_launcher_session_send: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
