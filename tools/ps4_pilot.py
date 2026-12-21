#!/usr/bin/env python3
"""ps4_pilot.py — Full system-wide PS4 Remote Pilot & Live HDMI Vision Tool for VCFG debugging.

Capabilities:
  - System-wide Virtual DualShock 4 over UDP :6969 (vpad_daemon.bin): works on XMB, VCFG00001 launcher,
    system dialogs, Quick Menu, and inside ANY game with zero hooks in the game process!
  - Live 1080p HDMI frame grab & cadence/motion analyzer via DirectShow ("USB Video").
  - True PS4 hardware HDMI mode query (AVSTAT: 60 / 100 / 120 Hz, encoding, bit depth) + UDP :987 title discovery
    + live /data/bb_probe/probe.log tailing.

Examples:
  python tools/ps4_pilot.py boot --snap scratch/s0.jpg
  python tools/ps4_pilot.py status
  python tools/ps4_pilot.py press right cross wait:2500 --snap scratch/launcher.jpg
  python tools/ps4_pilot.py press l3+r3:3200 --snap scratch/overlay.jpg
  python tools/ps4_pilot.py press ps wait:800 --snap scratch/xmb.jpg
  python tools/ps4_pilot.py cadence --seconds 2
"""
from __future__ import annotations

import argparse
import ftplib
import io
import os
import pathlib
import socket
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
VPAD_BIN = ROOT / "build" / "vpad_daemon" / "vpad_daemon.bin"
VPAD_BUILD_PS1 = ROOT / "tools" / "vpad_daemon" / "build.ps1"

import json

def _default_host() -> str:
    env = os.environ.get("PS4_HOST", "").strip()
    if env:
        return env
    for cfg_p in (ROOT / "config.json", HERE / "shot" / "config.json"):
        if cfg_p.is_file():
            try:
                data = json.loads(cfg_p.read_text(encoding="utf-8"))
                h = str(data.get("console_host") or data.get("ps4_host") or "").strip()
                if h:
                    return h
            except Exception:
                pass
    return ""


HOST = _default_host()


def _require_host() -> str:
    if not HOST:
        raise RuntimeError("PS4 host not configured: pass --host, set PS4_HOST, or set console_host in config.json")
    return HOST
BINLOADER_PORT = 9090
VPAD_PORT = 6969
FTP_PORT = 2121
DSHOW_DEV = 'video=USB Video'

BTN = {
    "share":    0x000001,
    "l3":       0x000002,
    "r3":       0x000004,
    "options":  0x000008,
    "up":       0x000010,
    "right":    0x000020,
    "down":     0x000040,
    "left":     0x000080,
    "l2":       0x000100,
    "r2":       0x000200,
    "l1":       0x000400,
    "r1":       0x000800,
    "triangle": 0x001000,
    "circle":   0x002000,
    "cross":    0x004000,
    "x":        0x004000,
    "o":        0x002000,
    "square":   0x008000,
    "ps":       0x010000,
    "home":     0x010000,
    "touch":    0x100000,
    "touchpad": 0x100000,
}

STICK_DIR = {
    "n":  (128, 128),
    "u":  (128, 0),
    "d":  (128, 255),
    "l":  (0,   128),
    "r":  (255, 128),
    "ul": (0,   0),
    "ur": (255, 0),
    "dl": (0,   255),
    "dr": (255, 255),
}


def ddp_status(timeout: float = 2.0) -> dict:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(b"SRCH * HTTP/1.1\r\ndevice-discovery-protocol-version:00020020\r\n\r\n", (_require_host(), 987))
        data, _ = s.recvfrom(2048)
    except OSError as e:
        return {"awake": False, "raw": str(e)}
    finally:
        s.close()
    txt = data.decode("utf-8", errors="replace")
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    info = {"awake": bool(lines and "200 Ok" in lines[0]), "status_line": lines[0] if lines else "", "title": ""}
    for ln in lines[1:]:
        k, _, v = ln.partition(":")
        kl = k.strip().lower()
        if kl == "running-app-titleid":
            info["title"] = v.strip()
        elif kl == "running-app-name":
            info["app_name"] = v.strip()
        elif kl == "system-version":
            info["fw"] = v.strip()
    return info


def udp_cmd(cmd: str, timeout: float = 1.5) -> str | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto((cmd.strip() + "\n").encode("utf-8"), (_require_host(), VPAD_PORT))
        data, _ = s.recvfrom(2048)
        return data.decode("utf-8", errors="replace").strip()
    except OSError:
        return None
    finally:
        s.close()


def ftp_read_text(remote_path: str, tail: int = 4000) -> str:
    f = ftplib.FTP()
    f.connect(_require_host(), FTP_PORT, timeout=8)
    f.login()
    b = io.BytesIO()
    try:
        f.retrbinary(f"RETR {remote_path}", b.write)
        s = b.getvalue().decode("utf-8", errors="replace")
        return s[-tail:] if tail and len(s) > tail else s
    except Exception as e:
        return f"<ERR {remote_path}: {e}>"
    finally:
        try:
            f.quit()
        except Exception:
            pass


def grab_hdmi(out_path: str | pathlib.Path) -> pathlib.Path:
    out = pathlib.Path(out_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "dshow", "-video_size", "1920x1080", "-framerate", "60", "-vcodec", "mjpeg",
        "-i", DSHOW_DEV, "-frames:v", "1", "-q:v", "2", str(out),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f"ffmpeg HDMI grab failed (rc={r.returncode}): {r.stderr.strip()}")
    return out


def ensure_daemon(mode: str = "bind", force_push: bool = False) -> str:
    pong = None if force_push else udp_cmd("PING", timeout=0.6)
    if not pong or not pong.startswith("OK PONG"):
        if not VPAD_BIN.exists():
            subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(VPAD_BUILD_PS1)], check=True)
        payload = VPAD_BIN.read_bytes()
        if len(payload) < 16:
            raise RuntimeError(f"Refusing to send empty/tiny payload ({len(payload)} B) to :{BINLOADER_PORT}")
        host = _require_host()
        print(f"[pilot] Pushing vpad_daemon.bin ({len(payload)} B) to {host}:{BINLOADER_PORT}...")
        try:
            with socket.create_connection((host, BINLOADER_PORT), timeout=10) as s:
                s.sendall(payload)
                try:
                    s.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
        except ConnectionRefusedError as exc:
            raise RuntimeError(
                f"GoldHEN BinLoader (:{BINLOADER_PORT}) refused connection — toggle 'Enable BinLoader Server' "
                f"(OFF -> ON) in GoldHEN -> Server Settings on the PS4."
            ) from exc
        for _ in range(20):
            time.sleep(0.2)
            pong = udp_cmd("PING", timeout=0.5)
            if pong and pong.startswith("OK PONG"):
                break
        if not pong or not pong.startswith("OK PONG"):
            log_txt = ftp_read_text("/data/bb_probe/vpad_daemon.txt", 2000)
            raise RuntimeError(f"vpad_daemon did not answer on UDP :{VPAD_PORT}. Log:\n{log_txt}")
        print(f"[pilot] Daemon online: {pong}")

    if "active=1" not in pong or mode in ("merge", "pulse"):
        open_cmd = "OPEN merge" if mode == "merge" else ("OPEN pulse" if mode == "pulse" else "OPEN")
        orc = udp_cmd(open_cmd, timeout=3.0)
        print(f"[pilot] {open_cmd} -> {orc}")
        time.sleep(0.25)
        pong = udp_cmd("PING", timeout=1.0) or ""
    return pong


def parse_step_tokens(tokens: list[str]) -> list[tuple[int, int, int, int, int, int, int, int]]:
    """Convert human step tokens into (ms, btn, lx, ly, rx, ry, l2, r2) tuples (with automatic 140 ms neutral gaps)."""
    seq: list[tuple[int, int, int, int, int, int, int, int]] = []
    for tok in tokens:
        parts = tok.strip().lower().split(":")
        head = parts[0]
        if head == "wait":
            ms = int(parts[1]) if len(parts) > 1 else 250
            seq.append((ms, 0, 128, 128, 128, 128, 0, 0))
            continue
        if head in ("ls", "rs", "move"):
            if head == "move":
                # move:<ls>:<rs>:<ms>[:btn1+btn2]
                ls_xy = STICK_DIR[parts[1]]
                rs_xy = STICK_DIR[parts[2]]
                ms = int(parts[3])
                bmask = 0
                if len(parts) > 4 and parts[4]:
                    for b in parts[4].split("+"):
                        bmask |= BTN[b]
            else:
                d = STICK_DIR[parts[1]]
                ms = int(parts[2]) if len(parts) > 2 else 400
                ls_xy = d if head == "ls" else (128, 128)
                rs_xy = d if head == "rs" else (128, 128)
                bmask = 0
                if len(parts) > 3 and parts[3]:
                    for b in parts[3].split("+"):
                        bmask |= BTN[b]
            l2 = 255 if (bmask & BTN["l2"]) else 0
            r2 = 255 if (bmask & BTN["r2"]) else 0
            seq.append((ms, bmask, ls_xy[0], ls_xy[1], rs_xy[0], rs_xy[1], l2, r2))
            seq.append((90, 0, 128, 128, 128, 128, 0, 0))
            continue

        # Button or combo: e.g. cross, l3+r3:3200, right*3, down*5:100
        repeat = 1
        if "*" in head:
            head, rep_s = head.split("*", 1)
            repeat = max(1, int(rep_s))
        hold_ms = int(parts[1]) if len(parts) > 1 else 110
        gap_ms = int(parts[2]) if len(parts) > 2 else 150
        bmask = 0
        for b in head.split("+"):
            if b not in BTN:
                raise ValueError(f"Unknown button '{b}' in step '{tok}'")
            bmask |= BTN[b]
        l2 = 255 if (bmask & BTN["l2"]) else 0
        r2 = 255 if (bmask & BTN["r2"]) else 0
        for _ in range(repeat):
            seq.append((hold_ms, bmask, 128, 128, 128, 128, l2, r2))
            if gap_ms > 0:
                seq.append((gap_ms, 0, 128, 128, 128, 128, 0, 0))
    return seq


def run_sequence(steps: list[tuple[int, int, int, int, int, int, int, int]]) -> None:
    ensure_daemon()
    # Chunk into batches of <= 24 steps per UDP packet so packet stays < 900 bytes
    CHUNK = 24
    for i in range(0, len(steps), CHUNK):
        sub = steps[i:i + CHUNK]
        items = [f"{ms},{btn:x},{lx},{ly},{rx},{ry},{l2},{r2}" for (ms, btn, lx, ly, rx, ry, l2, r2) in sub]
        cmd = f"SEQ {len(sub)} " + " ".join(items)
        ans = udp_cmd(cmd, timeout=2.0)
        if not ans or not ans.startswith("OK SEQ"):
            raise RuntimeError(f"SEQ failed: {ans}")
        dur_ms = sum(x[0] for x in sub)
        time.sleep(dur_ms / 1000.0 + 0.06)


def measure_hdmi_cadence(seconds: float = 2.0) -> dict:
    """Capture N frames at 60 fps from USB Video and measure unique frames/s, black/no-signal detection, and mean luma."""
    import numpy as np
    nframes = max(15, int(round(seconds * 60)))
    W, H = 320, 180
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-f", "dshow", "-video_size", "1920x1080", "-framerate", "60", "-vcodec", "mjpeg",
        "-i", DSHOW_DEV, "-frames:v", str(nframes),
        "-vf", f"scale={W}:{H}", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
    ]
    r = subprocess.run(cmd, capture_output=True, timeout=max(15, int(seconds * 4) + 10))
    fb = W * H * 3
    got = len(r.stdout) // fb
    if got < 4:
        return {"frames": got, "error": r.stderr.decode("utf-8", "replace").strip()}
    arr = np.frombuffer(r.stdout[:got * fb], dtype=np.uint8).reshape(got, H, W, 3)
    diffs = np.abs(arr[1:].astype(np.int16) - arr[:-1].astype(np.int16)).mean(axis=(1, 2, 3))
    unique = int((diffs > 0.45).sum()) + 1
    mean_rgb = arr.mean(axis=(0, 1, 2)).tolist()
    std_luma = float(arr.astype(np.float32).std())
    return {
        "captured_frames": got,
        "unique_frames": unique,
        "est_unique_fps": round(unique * 60.0 / got, 1),
        "mean_frame_diff": round(float(diffs.mean()), 3),
        "mean_rgb": [round(x, 1) for x in mean_rgb],
        "std_luma": round(std_luma, 2),
        "signal_looks_active": bool(std_luma > 4.0 and max(mean_rgb) > 8.0),
    }


def main() -> None:
    global HOST
    ap = argparse.ArgumentParser(description="System-wide PS4 Remote Pilot + Live HDMI Vision")
    ap.add_argument("--host", type=str, default=HOST, help="PS4 IP address (env PS4_HOST or tools/shot/config.json)")
    sub = ap.add_subparsers(dest="sub", required=True)

    p_boot = sub.add_parser("boot", help="Deploy/connect vpad_daemon and open Virtual DS4")
    p_boot.add_argument("--mode", choices=["bind", "merge", "pulse"], default="bind")
    p_boot.add_argument("--force", action="store_true", help="Re-upload vpad_daemon.bin even if running")
    p_boot.add_argument("--snap", type=str, default="", help="Optional HDMI screenshot path")

    p_st = sub.add_parser("status", help="Show DDP :987 status, vpad PING, AVSTAT HDMI mode, and probe.log tail")
    p_st.add_argument("--log-chars", type=int, default=1800)
    p_st.add_argument("--snap", type=str, default="")

    p_sn = sub.add_parser("snap", help="Capture a 1920x1080 JPEG from the HDMI capture card")
    p_sn.add_argument("out", type=str)

    p_pr = sub.add_parser("press", help="Send timed Virtual DS4 button/stick steps anywhere (XMB, apps, games)")
    p_pr.add_argument("steps", nargs="+", help="Steps e.g. right cross wait:2000 l3+r3:3200 ps")
    p_pr.add_argument("--snap", type=str, default="", help="Capture HDMI screenshot after sequence finishes")
    p_pr.add_argument("--settle-ms", type=int, default=280)

    p_cd = sub.add_parser("cadence", help="Measure live HDMI capture frame cadence & signal health")
    p_cd.add_argument("--seconds", type=float, default=2.0)

    p_raw = sub.add_parser("raw", help="Send a raw UDP command to vpad_daemon (:6969)")
    p_raw.add_argument("cmd", type=str)

    args = ap.parse_args()
    HOST = args.host

    if args.sub == "boot":
        pong = ensure_daemon(mode=args.mode, force_push=args.force)
        av = udp_cmd("AVSTAT")
        print("[pilot] DDP:", ddp_status())
        print("[pilot] PONG:", pong)
        print("[pilot] AVSTAT:", av)
        if args.snap:
            out = grab_hdmi(args.snap)
            print(f"[pilot] Saved HDMI snapshot: {out} ({out.stat().st_size} B)")

    elif args.sub == "status":
        print("[pilot] DDP:", ddp_status())
        print("[pilot] PONG:", udp_cmd("PING", timeout=0.8))
        print("[pilot] AVSTAT:", udp_cmd("AVSTAT", timeout=0.8))
        if args.log_chars > 0:
            print("=== /data/bb_probe/probe.log (tail) ===")
            print(ftp_read_text("/data/bb_probe/probe.log", args.log_chars))
        if args.snap:
            out = grab_hdmi(args.snap)
            print(f"[pilot] Saved HDMI snapshot: {out} ({out.stat().st_size} B)")

    elif args.sub == "snap":
        out = grab_hdmi(args.out)
        print(f"[pilot] Saved HDMI snapshot: {out} ({out.stat().st_size} B)")

    elif args.sub == "press":
        seq = parse_step_tokens(args.steps)
        run_sequence(seq)
        if args.settle_ms > 0:
            time.sleep(args.settle_ms / 1000.0)
        print(f"[pilot] Executed {len(args.steps)} token(s) ({sum(x[0] for x in seq)} ms)")
        if args.snap:
            out = grab_hdmi(args.snap)
            print(f"[pilot] Saved HDMI snapshot: {out} ({out.stat().st_size} B)")

    elif args.sub == "cadence":
        import json
        print(json.dumps(measure_hdmi_cadence(args.seconds), indent=2))

    elif args.sub == "raw":
        print(udp_cmd(args.cmd, timeout=3.0))


if __name__ == "__main__":
    main()
