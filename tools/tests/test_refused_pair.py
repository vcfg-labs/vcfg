#!/usr/bin/env python3
"""A pair that VideoOut refuses does not take the game's frame with it (main.c), and a PS4 Pro gets no 1280x720 generated frame.

2.38-beta4 on a Pro, 28.12: the picture of 1280x720 beside buffers of 1920x1080 was registered and every flip on it was refused (0x8029001c). The refused call
carried the lists of the game's frame, the game got the error and stood. The rig runs the real part of the hook with every 50th pair refused; that a refused
call leaves nothing on the GPU is what the console has to say.
"""
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cadence_rig as rig  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN = (ROOT / "classic/source/main.c").read_text(encoding="utf-8")


def test_the_games_frame_goes_out_by_itself() -> None:
    i = MAIN.index("int32_t rc = gnm_submit_and_flip_raw(has_wl, workload, ncount, d2, s2,")
    body = MAIN[i:MAIN.index("if (fr > 0 && cv_built && second_flip) free60_shown();", i)]
    full, off, undo, again = (body.index(x) for x in ("canvas_submit_error(rc == (int32_t)0x80290012 ? 0 : rc)", "if (rc != 0) second_flip = third_flip = fourth_flip = mid_again = 0;",
                                                     "if (rc != 0) fg_sent_undo(done_was, seq_was);", "handle, index, flipMode, flipArg);"))
    assert full < off < undo < again, "the pair is given up first, then the game's frame goes"
    assert "if (rc != 0 && rc != (int32_t)0x80290012 && (cv_built || flip_idx != index)) {" in body, "not behind a full queue, and not when nothing of ours was in it"
    assert "own_n, own_d, own_s, own_c, own_cs, handle, index, flipMode, flipArg);" in body, "the lists as the game gave them"
    head = MAIN[MAIN.rindex("static int32_t flip_inner_ex(", 0, i):i]
    first = head.index("void **own_c = ccb; uint32_t *own_cs = ccbSz;")
    assert first < head.index("dcb = upf.d;") and first < head.index("ccb = upf.c;"), "kept before anything stands in for them"


def test_no_frame_is_lost() -> None:
    exe = rig.build()
    for hz in (60, 120):
        e = rig.run(exe, hz, [(8000.0, 12000.0)] * 1500, inject=120, fg_from=120, mult=2, nmid=1, drop=50, tries=1, limit_us=33366.7).end
        assert (e["given"], e["lost"], e["orphan"], e["twice"], e["blank"]) == (3, 0, 0, 0, 0) and e["fault"] == 27, (hz, e)   # 27 pairs: the game never hears of it, and nothing is run twice. 3 frames before them had nothing of ours in: the game's own affair
        print(hz, "Hz: every 50th pair refused, no frame of the game lost")


def test_no_720_on_a_pro() -> None:
    assert "static int cv_720_can(void) { return g_is_neo <= 0; }" in MAIN
    for fn, what in (("static int np_720_flag(void)", "return on && cv_720_can();"), ("static int mem_tier_720(void)", "|| !cv_720_can()) return 0;")):
        i = MAIN.index(fn + "\n{")
        assert what in MAIN[i:MAIN.index("\n}\n", i)], fn
    assert "int rp720 = !np_720_flag() && mem_on(MEM_RES_PLAN) && cv_720_can();" in MAIN
    sets = [m.start() for m in re.finditer(r"\bg_cv_720 = 1;", MAIN)]
    assert len(sets) == MAIN.count("g_cv_720 = 1") and sets, "a new way to the small picture has to ask cv_720_can too"
    print(len(sets), "places switch the small picture on")


if __name__ == "__main__":
    test_the_games_frame_goes_out_by_itself()
    test_no_frame_is_lost()
    test_no_720_on_a_pro()
    print("test_refused_pair: OK")
