#!/usr/bin/env python3
"""last-<TITLE>.txt (classic/source/last_run.h): what the last start of a game did, for the app's CHECK-UP.

A. the text: one "key=value" per line, every key once, the lines nobody has measured are left out, it always fits the buffer
B. the numbers: the middle of the seconds, sorted, counts (a menu at 60 and a hitch do not move the rate), the share of generated pictures is
   that of the last minute, all_pct that of the whole start
C. what counts as play and when a write is due: 20 s of play, then every 60 s, 3 s after the frames have stopped, 60 s after the start of a
   program that shows no play
D. the reason: every text opt_fg can give has a word the app knows
E. the file: a temporary name, then a rename; the old text is gone, no temporary file stays; only real titles
F. the source: written by the io thread, plugin_unload and the restart of the menu, by nothing else; no stdio; nothing in plugin_load; no field
   of it in the session summary, not in the log bundle the app sends by itself
"""
import pathlib
import re
import subprocess
import tempfile

import host_cc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "classic" / "source"

DRIVER = r'''
#include <stdlib.h>
#include "vcfg_session.h"
#include "opt_status.h"
#define LR_CORE_ONLY
#include "last_run.h"

static LrRing r;
static char b[LR_MAX];
static void sec(uint32_t frames, uint32_t made, uint32_t shown)
{
    LrSec s = { 1000000u, frames, made, shown * 10u, made ? 7940u : 0u, frames * 61200u, frames, made * 9100u, made };
    lr_add(&r, &s);
}
static void show(const char *tag, const LrNow *x, int clean)
{
    int n = lr_format(b, sizeof(b), &r, x, clean);
    printf("## %s %d\n%s", tag, n, n ? b : "");
}
int main(int argc, char **argv)
{
    LrNow x = { "2.38-beta5", "canvas", "gpu", "quality", "quality", "1080", "game", "on", "off", 0xab12cd34u, 60, 2, 0, 0, 1920, 1080, 60, 1, 0, 0, 312 };
    for (int i = 0; i < 90; i++) sec(30, 30, 60);
    show("works", &x, 0);
    for (int i = 0; i < 12; i++) sec(60, 0, 60);      /* a menu of the game at its own 60 */
    sec(3, 0, 3);
    show("menu", &x, 1);
    x.picture = "display_block";
    show("picture", &x, 1);
    x.picture = "";
    memset(&r, 0, sizeof(r));
    for (int i = 0; i < 70; i++) sec(27, i < 10 ? 27 : 1, 30);
    show("copies", &x, 0);
    memset(&r, 0, sizeof(r));
    lr_settings(&r, 120u);
    for (int i = 0; i < 50; i++) sec(60, 60, 120);
    lr_settings(&r, 60u);                             /* the output goes to 60 Hz: the minute begins anew, the whole start does not */
    for (int i = 0; i < 25; i++) { sec(30, 30, 60); lr_settings(&r, 60u); }
    show("changed", &x, 0);
    x.next = 1; x.why = "memory";
    memset(&r, 0, sizeof(r));
    for (int i = 0; i < 25; i++) sec(30, 0, 30);
    show("none", &x, 0);
    memset(&r, 0, sizeof(r));
    LrNow e = { "2.38", "off", "", "performance", "", "", "", "", "", 1u, 0, 0, -1, -1, 0, 0, 60, 0, 0, 0, -1 };
    show("empty", &e, 0);
    LrNow w = { "012345678901234567890123456789012", "classic", "native60", "performance", "performance", "1080", "searching", "testing", "testing", 0xffffffffu, 2147483647,
                2147483647, 2147483647, 1, 2147483647, 2147483647, 2147483647, 4, 1, 1, 2147483647, 1 };
    for (int i = 0; i < 60; i++) { LrSec s = { 1u, 0xffffffffu, 0xffffffffu, 0xffffffffu, 0xffffffffu, 0xffffffffu, 1u, 0xffffffffu, 1u }; lr_add(&r, &s); }
    show("widest", &w, 1);
    printf("## small %d\n", lr_format(b, 200, &r, &w, 1));
    for (int half = 0; half < 2; half++) {             /* free60.h: the gaps alone are filled, 56 + 4; a start that is done with that for more than half of the minute is none of them */
        memset(&r, 0, sizeof(r));
        for (int i = 0; i < 60; i++) { LrSec s = { 1000000u, 56u, 4u, 600u, 0u, 0u, 0u, 0u, 0u, half ? i > 31 : 1u }; if (half && !s.fill) s.made = 0u; lr_add(&r, &s); }
        show(half ? "rested" : "filled", &x, 0);
    }

    printf("## plays %d %d %d %d %d %d\n", lr_plays(1000000u, 30, 30, 0, 0), lr_plays(1000000u, 30, 30, 0, 1), lr_plays(1000000u, 5, 0, 0, 0),
           lr_plays(1000000u, 30, 30, 20, 0), lr_plays(1000000u, 30, 0, 0, 0), lr_plays(0u, 30, 0, 0, 0));
    /* the schedule: a start that loads for 30 s, plays 200 s, then goes to the background; and one without any play */
    memset(&r, 0, sizeof(r));
    printf("## due");
    for (uint32_t t = 1; t <= 260; t++) {
        const int frames = t < 230;
        if (t > 30 && frames) sec(30, 30, 60);
        if (lr_due(&r, t * 1000000ull, t * 1000000ull, frames)) { printf(" %u:%u", t, r.n); lr_wrote(&r); }
    }
    memset(&r, 0, sizeof(r));
    printf("\n## idle");
    for (uint32_t t = 1; t <= 400; t++) if (lr_due(&r, t * 1000000ull, t * 1000000ull, 0)) { printf(" %u:%u", t, r.n); lr_wrote(&r); }
    printf("\n");
    char line[128];
    while (fgets(line, sizeof(line), stdin)) { line[strcspn(line, "\r\n")] = 0; printf("## why %s|%s\n", line, lr_why_word(line)); }
    int f[4];
    f[0] = lr_file(argv[1], "CUSA00001", "a=1\n", 4);
    f[1] = lr_file(argv[1], "CUSA00001", "b=2\n", 4);
    f[2] = lr_file(argv[1], "UNKNOWN", "c=3\n", 4);
    f[3] = lr_file(argv[1], "CUSA00002", "", 0);
    printf("## file %d %d %d %d\n", f[0], f[1], f[2], f[3]);
    (void)argc;
    return 0;
}
'''
# opt_status.h opt_fg and the plugin's inert texts -> the word
WHY = {
    "flip count": "counts", "60 fps game, set 120 Hz first": "native60", "60 fps game: set 120 Hz": "native60", "60 fps game": "native60",
    "not needed, the game makes 60": "native60", "not needed, the game makes 120": "native60", "not needed, the game makes 100": "native60", "looking at the game's own rate": "starting", "paused, the game does better alone": "better",
    "crashed again: RETRY in the app": "crashed", "crashed before, play on a minute": "crashed",
    "failed twice, restart to try again": "crashed", "restart the game to use it": "restart", "starts in about 10 seconds": "starting", "looking at the game's rate": "starting", "starting": "starting",
    "stopped, restart the game": "stopped", "crisis": "memory", "native: memory crisis": "memory", "low memory, restart the game": "memory", "paused, own fps under 25": "slow",
    "paused, no GPU time for a picture": "gpu", "paused, the game alone shows more": "alone", "paused, the GPU is full here": "gpu", "paused, frames come too late here": "late",
    "off till restart: the game stalled": "stall",
    "safe canvas lowmem": "memory", "safe no display mem": "memory", "no mbuf (3)": "memory", "safe canvas hdr pq": "hdr", "hdr/fmt": "format", "fmt 0x88740000": "hdr",
    "res 3840x2160": "size", "canvas res": "size", "safe pro res hdr": "hdr", "safe canvas format": "format", "safe pro classic strike": "paused", "safe mode": "paused",
    "no gnm flip": "no_frames", "INERT: SAFE CANVAS GPU BUSY": "gpu", "safe vcfg conflict": "two_vcfg", "safe register failed": "unable", "pro_try gpu_timeout": "paused",
    "waiting for buffers": "", "": "", "something new": "",
}
PLAIN = re.findall(r'\{ "([^"]+)", "[^"]+" \}', (SRC / "opt_status.h").read_text(encoding="utf-8").split("opt_fg_plain(const char *why)")[1].split("opt_row_detail(")[0])
WORDS_OF_THE_APP = ROOT / "launcher" / "src" / "checkup.h"


def parse(out: str) -> dict:
    d = {}
    for part in out.replace("\r\n", "\n").split("## ")[1:]:
        head, _, body = part.partition("\n")
        name, _, rest = head.partition(" ")
        if name == "why":
            t, _, w = rest.partition("|")
            d.setdefault("why", {})[t] = w
        else:
            d[name] = (rest, body)
    return d


def fields(body: str) -> dict:
    ks = [l.partition("=")[0] for l in body.splitlines()]
    assert all(re.fullmatch(r"[a-z0-9_]+=[^=\s]*", l) for l in body.splitlines()), body
    assert len(ks) == len(set(ks)), ks
    return dict(l.split("=", 1) for l in body.splitlines())


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="vcfg_last_") as td:
        t = pathlib.Path(td)
        (t / "d").mkdir()
        (t / "a.c").write_text(DRIVER, encoding="utf-8")
        exe = t / "a.exe"
        subprocess.run(host_cc.cmd("-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-const-variable", "-Wno-unused-parameter", "-Wno-missing-field-initializers",
                                   "-I", str(SRC), "-I", str(ROOT / "overlay"), str(t / "a.c"), "-o", str(exe), posix=True), check=True)
        out = subprocess.run([str(exe), str(t / "d")], input="".join(w + "\n" for w in [*WHY, *PLAIN] if w), capture_output=True, text=True, check=True).stdout
        left = {p.name: p.read_bytes() for p in (t / "d").iterdir()}
    d = parse(out)

    w = fields(d["works"][1])
    assert w == {"version": "2.38-beta5", "boot": "ab12cd34", "engine": "canvas", "fg": "1", "mode": "quality", "ran": "quality", "hz": "60", "mult": "2",
                 "own_fps": "30.0", "shown_fps": "60.0", "real_pct": "100", "all_pct": "100", "gpu_ms": "7.9", "room_ms": "9.1", "tier": "0", "rung": "1080",
                 "vectors": "game", "lat_ms": "61.2", "size": "1920x1080", "hdr": "0", "lock": "60", "upscaling": "quality/on", "unlock": "0/off", "mem_free_mb": "312",
                 "last_s": "60", "play_s": "90", "end": "unknown"}, w
    print("A works:", len(d["works"][1]), "bytes")
    m = fields(d["menu"][1])
    assert fields(d["picture"][1])["picture"] == "display_block" and "picture" not in m and "picture" not in w, "said only when it lies in memory of the title"
    assert (m["own_fps"], m["shown_fps"], m["play_s"], m["end"]) == ("30.0", "60.0", "103", "clean") and int(m["real_pct"]) < 100, m
    c = fields(d["copies"][1])
    assert c["fg"] == "0" and c["why"] == "gpu" and int(c["real_pct"]) == 4 and int(c["all_pct"]) == 17, c
    g = fields(d["changed"][1])
    assert (g["own_fps"], g["shown_fps"], g["last_s"], g["play_s"]) == ("30.0", "60.0", "25", "75"), g
    n = fields(d["none"][1])
    assert (n["fg"], n["why"], n["next"], n["real_pct"], n["shown_fps"]) == ("0", "memory", "1", "0", "30.0"), n
    assert not {"gpu_ms", "room_ms", "mult", "tier", "rung", "vectors", "ran"} & set(n), n   # nothing generated: nothing of that kind to say
    z, y = fields(d["filled"][1]), fields(d["rested"][1])
    assert (z["fg"], z["fill"], z["own_fps"], z["shown_fps"], z["real_pct"]) == ("1", "1", "56.0", "60.0", "7") and "fill" not in y and y["fg"] == "0" and "fill" not in w, (z, y)
    e = fields(d["empty"][1])
    assert not {"own_fps", "shown_fps", "real_pct", "hz", "size", "hdr", "mem_free_mb", "lat_ms", "why", "tier"} & set(e) and e["play_s"] == "0", e
    f = fields(d["widest"][1])
    assert int(d["widest"][0]) < 700 and f["end"] == "clean" and f["pro"] == "1" and "pro" not in w, d["widest"][0]
    assert d["small"][0] == "0"
    print("A, B text and numbers; the widest is", d["widest"][0], "bytes")

    assert d["plays"][0] == "1 0 0 0 1 0", d["plays"]
    assert d["due"][0] == "50:20 110:80 170:140 233:199", d["due"]
    assert d["idle"][0] == "60:0", d["idle"]
    print("C due at (second:play)", d["due"][0], "| no play:", d["idle"][0])

    assert all(d["why"].get(k) == v for k, v in WHY.items() if k), {k: (d["why"].get(k), v) for k, v in WHY.items() if k and d["why"].get(k) != v}
    head = (SRC / "last_run.h").read_text(encoding="utf-8")
    words = set(re.findall(r'\{ "[^"]+", "([a-z0-9_]+)" \}', head)) | set(re.findall(r'return "([a-z0-9_]+)"', head[head.index("static const char *lr_why("):head.index("static const char *lr_rm_got")]))
    # every reason opt_fg has in its text is in the table above, so a new one shows up here
    opt = (SRC / "opt_status.h").read_text(encoding="utf-8")
    fg = opt[opt.index("static inline OptStat opt_fg("):opt.index("static inline int opt_fg_running")]
    for s in re.findall(r'"((?:[^"\\]|\\.)*)"', fg):
        if s in ("", "flip count", "60fps native", "60 -> 120 fps", "50 -> 100 fps", "forced on 60 fps game", "60 fps game held for pairs", "720p frames, low memory"):   # OPT_ACTIVE: lr_why does not look at those
            continue
        assert s in WHY, s
    # and every refusal the menu has words for (opt_fg_plain) has a word here
    plain = opt[opt.index("static inline const char *opt_fg_plain("):opt.index("static inline const char *opt_new_words(")]
    keys = re.findall(r'\{ "([^"]+)", "[^"]+" \}', plain)
    miss = [x for x in keys if not d["why"].get(x)]
    assert len(keys) > 20 and not miss, miss
    if WORDS_OF_THE_APP.exists():
        app = WORDS_OF_THE_APP.read_text(encoding="utf-8")
        miss = sorted(x for x in words - {"other"} if f'"{x}"' not in app)   # "other" is its last sentence
        assert not miss, ("the app has no sentence for", miss)
    print("D", len(WHY), "reasons ->", len(words), "words")

    assert d["file"][0] == "0 0 -1 -1" and left == {"last-CUSA00001.txt": b"b=2\n"}, (d["file"], left)
    print("E file")

    main_c = (SRC / "main.c").read_text(encoding="utf-8")
    code = re.sub(r"//[^\n]*|/\*.*?\*/", "", head, flags=re.S)
    assert not re.search(r"\b(fopen|fprintf|fwrite|fputs|remove|rename)\s*\(", code), "stdio in last_run.h"
    calls = [(m.group(1), main_c.rfind("\nstatic ", 0, m.start()), m.start()) for m in re.finditer(r"\b(lr_io_tick|lr_exit|lr_now|lr_write)\s*\(", main_c)]
    assert [x[0] for x in calls] == ["lr_io_tick", "lr_exit"], calls
    assert main_c[calls[0][1]:].startswith("\nstatic void *io_thread("), "lr_io_tick is called outside the io thread"
    unload = main_c.index("plugin_unload(s32 argc")
    load = main_c.index("plugin_load(s32 argc")
    assert unload < calls[1][2] < main_c.index("hz_revert();", unload), "the output rate is written before it is taken back"
    assert not re.search(r"\blr_\w+\s*\(", main_c[load:unload])
    users = {p.name for p in SRC.glob("*.[ch]") if re.search(r"\blr_(now|write|exit|io_tick)\s*\(", re.sub(r"//[^\n]*", "", p.read_text(encoding="utf-8", errors="replace")))
             and p.stat().st_size < 4_000_000}
    assert users == {"main.c", "last_run.h", "menu_restart.h"}, users
    assert "last_run" not in (ROOT / "overlay" / "vcfg_session.h").read_text(encoding="utf-8")
    app_c = (ROOT / "launcher" / "src" / "main.c").read_text(encoding="utf-8")
    auto = app_c[app_c.index("static void bundle_build("):app_c.index("static void bundle_ask(")] + app_c[app_c.index("static void check_auto_send_crashes("):app_c.index("#define SESSION_DIR")]
    assert "last-" not in auto, "the app sends it by itself"
    print("F source")
    print("test_last_run: ALL PASS")


if __name__ == "__main__":
    main()
