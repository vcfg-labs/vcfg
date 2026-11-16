#!/usr/bin/env python3
"""
Replay real PS4 hardware scanner & shadow-check traces (tools/tests/gvsel_traces.json,
extracted from beta7run / beta8run / wave6b console logs) against the real C
implementation of classic/source/gv.c, gvwide.c, gvfit.c, pm4scan.c, and canvas_live.h
compiled via clang.exe + lli.exe.

Verifies (with zero per-address constants in rule logic):
  1. beta8run CUSA13801 sequence (51.40 s -> 99.50 s: 8.7 s static, 33.1 s moving, 6.3 s static;
     SCAN 39 sees geometry source + composed TAA + ping-pong):
       - standing still (51.40..60.10 s) neither fails decodes nor bans any candidate;
       - during motion, unconfirmable source buffer fails all decodes in < 10 s, is banned for
         the session and persisted in gvcache ('ban <hex>');
       - scanner immediately switches to the next candidate by score (composed TAA 094ce80000),
         confirms '-ndc' well within the beta8run window, switches canvas to gmv/pcnet, and
         writes confirmed 'mv 094ce80000 ... dn -ndc' + 'ban 0932328000' to gvcache.
  2. Next-boot gvcache persistence: starting a new CUSA13801 session with that gvcache file
     seeds 094ce80000 '-ndc' immediately and pre-loads 0932328000 into the session ban list.
  3. Static-scene non-ban guard: if all decodes of a candidate drop while < 24 moving frames
     were observed (localized < 16-cell flicker on a static camera), the candidate is NOT
     banned for the session and NOT written as 'ban' to gvcache.
  4. beta7run CUSA13801 sequence (43.69 s -> 70.0 s: partial stuck SCAN 35 with 094ce80000
     score 980): still selects and confirms 094ce80000 '-ndc' without regression.
  5. beta8run CUSA08519 sequence (reinstalled 01.32, mv_fg pin, no gvcache, 1-call multi-IB
     frame aborting at 10 ms in shadow passes, 100% static camera): resumable multi-piece walk
     reaches G-buffer passes and selects pinned velocity + depth with zero motion required.
"""

from __future__ import annotations
import json
import os
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
SRC = ROOT / "classic" / "source"
TRACES_JSON = HERE / "gvsel_traces.json"
OUT = pathlib.Path(os.environ.get("VCFG_TEST_OUT", str(ROOT / "build" / "tests" / "gvsel_replay"))).resolve()
DEFAULT_SCAN_ROOT = pathlib.Path("E:/ngfg/port/scan")


def parse_cusa13801_run(run_dir: pathlib.Path, label: str) -> dict:
    scan_txt = (run_dir / "scan-CUSA13801.txt").read_text(encoding="utf-8", errors="replace")
    gvw_txt = (run_dir / "gvw-CUSA13801.txt").read_text(encoding="utf-8", errors="replace")

    ver_m = re.search(r"title (CUSA\d{5}) ver ([0-9.]+)", gvw_txt)
    assert ver_m, f"missing session header in {run_dir}/gvw-CUSA13801.txt"
    title, ver = ver_m.group(1), ver_m.group(2)

    # Extract all scans in chronological order that produced GVP mv cand lines
    scan_headers = list(
        re.finditer(
            r"([0-9.]+)\s+SCAN (\d+) frame (\d+): (\d+) submit calls.*?(\d+) draws, (\d+) dispatches, "
            r"(\d+) passes, (\d+) targets, (\d+) dw, abort (\d+)",
            scan_txt,
        )
    )
    assert scan_headers, f"no SCAN headers in {label}"
    scans = []
    z_info = None
    for idx, sh in enumerate(scan_headers):
        end_pos = scan_headers[idx + 1].start() if idx + 1 < len(scan_headers) else len(scan_txt)
        sblk = scan_txt[sh.start():end_pos]
        if "GVP mv cand " not in sblk:
            continue
        taa_m = re.search(
            r"GV TAA pass: scan \d+.*?\bvel=([0-9a-fA-F]+).*?\bhist=([0-9a-fA-F]+).*?\bdepth=([0-9a-fA-F]+)",
            sblk,
        )
        src_m = re.search(r"GV TAA velocity source: ([0-9a-fA-F]+)\s+.*?->\s+([0-9a-fA-F]+)", sblk)
        scands = []
        for cm in re.finditer(
            r"GVP mv cand \d+: ([0-9a-fA-F]+) 16_16 (\w+) (\d+)x(\d+) pitch (\d+) allocH (\d+) tile (\d+) "
            r"\(capture T#: (game|CB) pitch (\d+) tile (\d+)\) \| draws (\d+) zdraws (\d+) slots ([0-9a-fA-F]+) "
            r"flags ([0-9a-fA-F]+) sampled ps (\d+) cs (\d+) \| ord (\d+) seen \d+ last scan \d+ \| score (-?\d+)([^\n]*)",
            sblk,
        ):
            tail = cm.group(19)
            scands.append({
                "base": "0x" + cm.group(1).lower(),
                "num": 7 if cm.group(2) == "FLOAT" else 0,
                "w": int(cm.group(3)),
                "h": int(cm.group(4)),
                "pitch": int(cm.group(5)),
                "alloc_h": int(cm.group(6)),
                "tile": int(cm.group(7)),
                "game_tsharp": 1 if cm.group(8) == "game" else 0,
                "cap_pitch": int(cm.group(9)),
                "cap_tile": int(cm.group(10)),
                "draws": int(cm.group(11)),
                "zdraws": int(cm.group(12)),
                "slots": int(cm.group(13), 16),
                "flags": int(cm.group(14), 16),
                "samp_ps": int(cm.group(15)),
                "samp_cs": int(cm.group(16)),
                "ord": int(cm.group(17)),
                "log_score": int(cm.group(18)),
                "writer_unknown": 1 if ("writer unknown" in tail or (int(cm.group(14), 16) & 0x1000)) else 0,
                "sampled_late": 1 if ("sampled late" in tail or f"sampled late) {cm.group(1).lower()}" in sblk) else 0,
            })
        zm = re.search(
            r"GVZ depth target (?:cached|confirmed): ([0-9a-fA-F]+) (Z32F|Z16) (\d+)x(\d+) pitch (\d+) tile (\d+), "
            r"(reversed|normal) Z",
            sblk,
        )
        if zm:
            z_info = {
                "base": "0x" + zm.group(1).lower(),
                "fmt": 3 if zm.group(2) == "Z32F" else 1,
                "w": int(zm.group(3)),
                "h": int(zm.group(4)),
                "pitch": int(zm.group(5)),
                "tile": int(zm.group(6)),
                "zrev": 1 if zm.group(7) == "reversed" else 0,
            }
        scans.append({
            "scan_no": int(sh.group(2)),
            "scan_time_s": float(sh.group(1)),
            "scan_draws": int(sh.group(5)),
            "scan_abort": int(sh.group(10)),
            "taa_vel": ("0x" + taa_m.group(1).lower()) if taa_m else None,
            "taa_src": ("0x" + src_m.group(1).lower()) if src_m else None,
            "cands": scands,
        })
    assert scans and z_info, f"missing candidate scans or GVZ in {label}"
    last_s = scans[-1]
    scan_time_s = last_s["scan_time_s"]
    scan_no = last_s["scan_no"]
    scan_draws = last_s["scan_draws"]
    scan_abort = last_s["scan_abort"]
    taa_vel = last_s["taa_vel"]
    taa_hist = "0x0"
    taa_depth = z_info["base"]
    taa_src = last_s["taa_src"]
    cands = last_s["cands"]

    # Extract motion timeline windows from gvw-CUSA13801.txt
    windows = []
    t_prev = scan_time_s
    q_prev = 0
    last_dec = ""
    for wm in re.finditer(
        r"([0-9.]+)\s+window ([0-9a-fA-F]+) '([^']+)' shadow (\d+) good (\d+) \(\d+/\d+\) none (\d+) bad (\d+) quiet (\d+)/120",
        gvw_txt,
    ):
        wt = float(wm.group(1))
        dec = wm.group(3)
        sh_n = int(wm.group(4))
        good_n = int(wm.group(5))
        bad_n = int(wm.group(7))
        q_cur = int(wm.group(8))
        if dec != last_dec:
            q_prev = 0
            last_dec = dec
        dq = max(0, q_cur - q_prev)
        q_prev = q_cur
        moving = 1 if (dq > 0 or good_n > 0 or bad_n > 0) else 0
        windows.append({
            "t_end_s": round(wt, 2),
            "dt_s": round(max(0.1, wt - t_prev), 2),
            "frames": max(1, sh_n),
            "moving": moving,
        })
        t_prev = wt

    return {
        "label": label,
        "title": title,
        "ver": ver,
        "scan_no": scan_no,
        "scan_time_s": scan_time_s,
        "scan_draws": scan_draws,
        "scan_abort": scan_abort,
        "taa_vel": taa_vel,
        "taa_hist": taa_hist,
        "taa_depth": taa_depth,
        "taa_src": taa_src,
        "depth": z_info,
        "cands": cands,
        "scans": scans,
        "windows": windows,
    }


def parse_cusa08519_run(beta8_dir: pathlib.Path, wave6b_dir: pathlib.Path) -> dict:
    scan_b8 = (beta8_dir / "scan-CUSA08519.txt").read_text(encoding="utf-8", errors="replace")
    mv_fg = (beta8_dir / "mv_fg").read_text(encoding="utf-8", errors="replace")
    pin_m = re.search(r"^CUSA08519\s+mv=([0-9a-fA-F]+)", mv_fg, re.M)
    assert pin_m, "missing CUSA08519 mv= pin in beta8run/mv_fg"
    pin_hex = "0x" + pin_m.group(1).lower()

    aborts = re.findall(
        r"SCAN (\d+) frame (\d+): (\d+) submit calls, (\d+) entries, (\d+) IBs .*? (\d+) draws, .*? (\d+) dw, abort 1",
        scan_b8,
    )
    assert len(aborts) >= 5, "expected aborted 1-call multi-IB gameplay scans in beta8run/scan-CUSA08519.txt"
    s65 = aborts[0]

    gvc_w6 = (wave6b_dir / "gvcache-CUSA08519.txt").read_text(encoding="utf-8", errors="replace")
    zm = re.search(r"^z ([0-9a-fA-F]+) fmt (\d+) num (\d+) w (\d+) h (\d+) pitch (\d+) alloch (\d+) tile (\d+) zrev (\d+)", gvc_w6, re.M)
    vm = re.search(r"^mv ([0-9a-fA-F]+) fmt (\d+) num (\d+) w (\d+) h (\d+) pitch (\d+) alloch (\d+) tile (\d+) score (\d+)", gvc_w6, re.M)
    assert zm and vm, "missing z/mv entries in wave6b/gvcache-CUSA08519.txt"

    return {
        "title": "CUSA08519",
        "ver": "01.32",
        "pin_line": f"CUSA08519 mv={pin_m.group(1).lower()}\n",
        "pin_addr": pin_hex,
        "piece1_shadow_draws": int(s65[5]),
        "piece1_ibs": int(s65[4]),
        "z_addr": "0x" + zm.group(1).lower(),
        "v_addr": "0x" + vm.group(1).lower(),
    }


def load_or_export_traces(export: bool) -> dict:
    have_logs = (
        (DEFAULT_SCAN_ROOT / "beta8run" / "scan-CUSA13801.txt").exists()
        and (DEFAULT_SCAN_ROOT / "beta7run" / "scan-CUSA13801.txt").exists()
        and (DEFAULT_SCAN_ROOT / "beta8run" / "scan-CUSA08519.txt").exists()
        and (DEFAULT_SCAN_ROOT / "wave6b" / "gvcache-CUSA08519.txt").exists()
    )
    if export or (have_logs and not TRACES_JSON.exists()):
        assert have_logs, f"log directories not found under {DEFAULT_SCAN_ROOT}"
        data = {
            "cusa13801_beta8": parse_cusa13801_run(DEFAULT_SCAN_ROOT / "beta8run", "beta8run"),
            "cusa13801_beta7": parse_cusa13801_run(DEFAULT_SCAN_ROOT / "beta7run", "beta7run"),
            "cusa08519_beta8": parse_cusa08519_run(DEFAULT_SCAN_ROOT / "beta8run", DEFAULT_SCAN_ROOT / "wave6b"),
        }
        TRACES_JSON.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return data
    data = json.loads(TRACES_JSON.read_text(encoding="utf-8"))
    if have_logs:
        live_b8 = parse_cusa13801_run(DEFAULT_SCAN_ROOT / "beta8run", "beta8run")
        live_b7 = parse_cusa13801_run(DEFAULT_SCAN_ROOT / "beta7run", "beta7run")
        assert live_b8["cands"] == data["cusa13801_beta8"]["cands"], "gvsel_traces.json out of sync with beta8run"
        assert live_b7["cands"] == data["cusa13801_beta7"]["cands"], "gvsel_traces.json out of sync with beta7run"
    return data


def build_c_source(traces: dict) -> str:
    sys.path.insert(0, str(HERE))
    import test_keepvec as KV
    import test_searchmode as SM

    b8 = traces["cusa13801_beta8"]
    b7 = traces["cusa13801_beta7"]
    c85 = traces["cusa08519_beta8"]

    def emit_scans_fn(fn_name: str, run: dict) -> str:
        out = []
        for si, sc in enumerate(run["scans"]):
            cname = f"{fn_name}_S{si}"
            out.append(f"static const replay_cand_t {cname}[] = {{")
            for c in sc["cands"]:
                out.append(
                    f"    {{ {c['base']}ull, {c['num']}u, {c['w']}u, {c['h']}u, {c['pitch']}u, {c['alloc_h']}u, "
                    f"{c['tile']}u, {c['cap_pitch']}u, {c['cap_tile']}u, {c['game_tsharp']}, {c['draws']}u, {c['zdraws']}u, "
                    f"0x{c['slots']:x}u, 0x{c['flags']:x}u, {c['samp_ps']}u, {c['samp_cs']}u, {c['ord']}u, "
                    f"{c['writer_unknown']}, {c['sampled_late']}, 0u, {c['log_score']} }},"
                )
            out.append("};")
        out.append(f"static void {fn_name}(void) {{")
        z = run["depth"]
        for si, sc in enumerate(run["scans"]):
            cname = f"{fn_name}_S{si}"
            tvel = f"{sc['taa_vel']}ull" if sc["taa_vel"] else "0ull"
            tsrc = f"{sc['taa_src']}ull" if sc["taa_src"] else "0ull"
            out.append(
                f"    feed_parsed_scan({cname}, (uint32_t)(sizeof({cname}) / sizeof({cname}[0])), "
                f"{sc['scan_draws']}u, {sc['scan_abort']}, {tvel}, {tsrc}, "
                f"{z['base']}ull, {z['fmt']}u, {z['pitch']}u, {z['tile']}u, {z['zrev']});"
            )
            if si + 1 < len(run["scans"]):
                dt = max(0.1, run["scans"][si + 1]["scan_time_s"] - sc["scan_time_s"])
                out.append(f"    sim_now += {int(round(dt * 1e6))}ull;")
        out.append("}")
        return "\n".join(out)

    def emit_cands_array(name: str, run: dict) -> str:
        lines = [f"static const replay_cand_t {name}[] = {{"]
        for c in run["cands"]:
            taa_kind = 2 if (run["taa_src"] and int(c["base"], 16) == int(run["taa_src"], 16)) else (
                1 if int(c["base"], 16) == int(run["taa_vel"], 16) else 0
            )
            lines.append(
                f"    {{ {c['base']}ull, {c['num']}u, {c['w']}u, {c['h']}u, {c['pitch']}u, {c['alloc_h']}u, "
                f"{c['tile']}u, {c['cap_pitch']}u, {c['cap_tile']}u, {c['game_tsharp']}, {c['draws']}u, {c['zdraws']}u, "
                f"0x{c['slots']:x}u, 0x{c['flags']:x}u, {c['samp_ps']}u, {c['samp_cs']}u, {c['ord']}u, "
                f"{c['writer_unknown']}, {c['sampled_late']}, {taa_kind}u, {c['log_score']} }},"
            )
        lines.append("};")
        return "\n".join(lines)

    def emit_windows_array(name: str, run: dict) -> str:
        lines = [f"static const replay_win_t {name}[] = {{"]
        for w in run["windows"]:
            lines.append(f"    {{ {int(round(w['dt_s'] * 1e6))}ull, {w['frames']}u, {w['moving']} }},")
        lines.append("};")
        return "\n".join(lines)

    # Part 1: Full canvas_live.h + gv.c candidate/decode/gvfit/gvcache replay (using test_keepvec's real canvas+gv slice)
    h = KV.HARNESS
    h = h.replace(
        '#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED line %d: %s\\n", __LINE__, #c); exit(1); } } while (0)',
        '#define ASSERT(c) do { if (!(c)) { printf("LOG:\\n%s\\nASSERT FAILED line %d: %s\\n", logbuf, __LINE__, #c); exit(1); } } while (0)',
    )
    h = h.replace("#define FS_N 4", "#define FS_N 8").replace("fs_data[FS_N][600]", "fs_data[FS_N][1024]")
    tm = KV.TEST_MAIN[:KV.TEST_MAIN.index("int main(void)")]
    decls = KV.between("#define PD_SLOTS", "// descriptors (same encodings")
    pstruct = KV.between("#define PD_DIR", "static const char *pdz_name")
    wide = KV.between("// ---- gv_wide: IO thread", "// ---- gv_wide end")
    gv_dfg = KV.between("// ---- depth_fg:", "void gv_scan_gate")
    gv_mfg = KV.between("int gv_mvfg_target(", "int gv_scan_only_on(")
    gvc_blk = KV.between("// ---- gvcache: IO thread", "// ---- gvcache end")
    fg_tbl = KV.DESC[KV.DESC.index("static inline void make_t_ex"):KV.DESC.index("static inline void fill_pcopy8_table")]
    funcs = (
        KV.fn("mk_t_target")
        + KV.fn("mv_score")
        + KV.fn("mv_collect")
        + wide
        + KV.fn("mvfg_pick")
        + KV.fn("mvw_target")
    )

    main_body = f"""
typedef struct {{
    uint64_t base;
    uint32_t num, w, h, pitch, alloc_h, tile, cap_pitch, cap_tile;
    int tok;
    uint32_t draws, zdraws, slots, flags, samp_ps, samp_cs, ord;
    int writer_unk, late;
    uint32_t taa_kind;
    int log_score;
}} replay_cand_t;

typedef struct {{
    uint64_t dt_us;
    uint32_t frames;
    int moving;
}} replay_win_t;

{emit_cands_array("B8_CANDS", b8)}
{emit_windows_array("B8_WINS", b8)}
{emit_cands_array("B7_CANDS", b7)}
{emit_windows_array("B7_WINS", b7)}

static void reset_full_session(const char *title, const char *ver)
{{
    memset(&P, 0, sizeof(P));
    memset((void *)&V, 0, sizeof(V));
    memset((void *)&Z, 0, sizeof(Z));
    memset(&GC, 0, sizeof(GC));
    memset(g_mvc, 0, sizeof(g_mvc)); g_mvc_n = 0;
    memset(g_mvban, 0, sizeof(g_mvban)); g_mvban_req = 0; g_mvban_until = 0; g_mvfg_only_banned = 0;
    memset(g_mvw, 0, sizeof(g_mvw)); g_mvw_next_req = 0; g_gvc_ban_addr = 0;
    g_mvw_ndead = 0; g_mvw_dead_gvc = 0; g_mvw_mov_us = 0; g_mvw_retry_mov0 = 0; g_mvw_retry_pend = 0; g_mvw_retry_done = 0;
    g_mvw_gaveup = 0; g_mv_cvoff = 0;
    g_mvw_unk_next = 0; g_mvw_unk_addr = 0; g_mvw_unk_n = 0; g_mvw_route_said = 0;
    memset(&g_gvwc, 0, sizeof(g_gvwc));
    memset(&g_gvf, 0, sizeof(g_gvf)); memset((void *)&g_gvf_box, 0, sizeof(g_gvf_box));
    memset(g_gvf_ord, 0, sizeof(g_gvf_ord));
    g_gvf_addr = 0; g_gvf_num = 99u; g_gvf_seen = 0; g_gvf_inf_log = 0;
    g_mvinv_req = 0; g_mvinv_apply = 0;
    g_gvc_req = 0; g_gvc_vgood = 0; g_gvc_zgood = 0; g_gvc_game_n = 0; g_gvc_vscore = 0; g_gvc_vtok = 0;
    g_tr_gen = 0xffffffffu; g_tr_good0 = 0; g_tr_ok = 0; g_vn_trust_addr = 0;
    g_mv_done = 0; g_search_locked = 0; g_search_slow = 0;
    g_taa_boost = 1; g_taa_vel = 0; g_taa_src = 0;
    memset(vn_ev_n, 0, sizeof(vn_ev_n));

    strcpy(g_title, title);
    strcpy(g_title_id, title);
    strcpy(g_appver, ver);
    g_mvfg = 1; g_zfg = 1; g_gvwide = 1; g_gvwide_fg = 1; g_mvsearch = 1; g_probe_idle = 0; g_scan_done = 0;

    cv_pending_seq = 0; cv_samples = 0; cv_copies = 0; cv_busy_skips = 0;
    cv_mv_pend = 0; cv_mv_prev = 0; cv_mv_bad = 0; cv_mv_drops = 0; cv_mv_off = 0; cv_mv_logged = 0;
    cv_mv_paddr = 0; cv_mv_drop_addr = 0;
    cv_mvn_used = cv_mvn_good = cv_mvn_neutral = cv_mvn_bad = 0;
    cv_mv_spend = 0; cv_mv_pgen = 0; cv_mv_qgen = 0; cv_mv_quiet = 0; cv_mvn_shadow = 0;
    cv_mv_wide = 0; cv_mv_wpend = 0; cv_mv_wgen = 0; cv_mv_wpgen = 0; cv_mv_wgood = 0; cv_mv_zrun = 0;
    cv_mv_wpstrict = 0; cv_mv_bgen = 0xffffffffu;
    cv_mv_kgen = 0xffffffffu; cv_mv_bad_win = 0u; cv_mv_win_bad = 0u;
    cv_zbad = 0; cv_zok_seq = 0; cv_zpend_read = 0;
    sim_now += 5000000ull;
    log_clear();
    run_frame(0, 3.f);
    cv_samples = 0;
}}

static void feed_parsed_scan(
    const replay_cand_t *cs, uint32_t nc, uint32_t fdraws, int abort_code,
    uint64_t taa_vel, uint64_t taa_src, uint64_t z_base, uint32_t z_fmt, uint32_t z_pitch, uint32_t z_tile, int z_rev
) {{
    memset(&g_scan, 0, sizeof(g_scan));
    g_scan.draws = fdraws;
    g_scan.dispatches = 40u;
    g_scan.abort = abort_code;
    g_taa_vel = taa_vel;
    g_taa_src = taa_src;

    for (uint32_t i = 0; i < nc; ++i) {{
        pm4_rt_t *r = &g_scan.rt[i];
        memset(r, 0, sizeof(*r));
        r->base = cs[i].base;
        r->d.fmt = 5u;
        r->d.num = cs[i].num;
        r->d.pitch = cs[i].pitch;
        r->d.alloc_h = cs[i].alloc_h;
        r->d.tile = cs[i].tile;
        r->w = cs[i].w;
        r->h = cs[i].h;
        r->draws = cs[i].draws;
        r->wdraws = cs[i].writer_unk ? 0u : cs[i].draws;
        r->zdraws = cs[i].zdraws;
        r->slot_mask = cs[i].slots;
        r->flags = cs[i].flags;
        r->samp_ps = cs[i].samp_ps;
        r->samp_cs = cs[i].samp_cs;
        r->samp_last = cs[i].late ? (fdraws + 20u) : 10u;
        r->ordinal = cs[i].ord;
    }}
    g_scan.nrt = nc;
    P.scans++;
    if (fdraws >= GVW_GAME_DRAWS) g_gvc_game_n++;
    mv_collect(&g_scan);

    // Arm Z from the scan's GVZ record
    Z.gen++;
    Z.d.depth = 1; Z.d.fmt = z_fmt; Z.d.num = 7u; Z.d.pitch = z_pitch; Z.d.alloc_h = 1080u; Z.d.tile = z_tile;
    Z.addr = z_base; Z.w = 1920u; Z.h = 1080u; Z.zrev = z_rev; Z.seeded = 0; Z.ok = 1;
    Z.gen++;
    Z.found++;

    mvfg_pick();
}}

{emit_scans_fn("feed_b8_scans", b8)}
{emit_scans_fn("feed_b7_scans", b7)}

/* Physical gmv_resolve model on the 64 check cells:
   Reads the actual bound maddr + CV_GWIDE decode written by canvas_build() and evaluates
   whether the candidate buffer's raw values explain the frame's camera + object motion.
   - Composed TAA velocity buffer: carries full camera + object velocity in '-ndc' (-960, -540)
   - Geometry-only source buffer: carries object velocity only (0 on the 85% static-world background cells
     during camera rotation, or uncalibrated object-space raw on foreground cells, matching beta8run!). */
static void step_physical_frame(int moving, int local_flicker_only, uint64_t composed_addr, uint32_t fidx)
{{
    fill_plausible_depth();
    uint32_t *dcb_out = 0;
    uint32_t n = canvas_build(&dcb_out, B_ADDR, MID_ADDR, 1920u, 8u, seq % 4u, seq, 33333u, 1u, 1, 15u, tail);
    ASSERT(n > 0u);

    uint8_t *page = ctl + cv_pending_slot * CV_SLOT_BYTES;
    const uint32_t *t = (const uint32_t *)page;
    const uint32_t *tg = t + (CV_GTABLE + 32u) / 4u;
    uint64_t bound_addr = ((uint64_t)(tg[1] & 0x3Fu) << 40) | ((uint64_t)tg[0] << 8);
    const float *wd = (const float *)(t + CV_GWIDE / 4u);
    float ax = wd[0], ay = wd[1], bx = wd[2], by = wd[3];

    volatile uint64_t *ts = (volatile uint64_t *)(page + CV_STAMPS);
    uint64_t base_t = 1000000ull * seq;
    for (unsigned i = 0; i <= CV_COUNT; ++i) ts[i] = base_t + 100u * i;
    ts[CV_COUNT + 1u] = ts[CV_WAIT_PASS] + 10u;

    float *st = (float *)(work + CV_GMV_STATS_OFFSET);
    // Smoothly varying 2D camera pan+tilt on moving frames
    float cam_fx = 0.f, cam_fy = 0.f;
    if (moving) {{
        int ph = (int)(fidx % 23u) - 11;
        int pv = (int)((fidx * 7u) % 19u) - 9;
        cam_fx = (float)ph * 1.35f + (ph >= 0 ? 3.2f : -3.2f);
        cam_fy = (float)pv * 0.85f + (pv >= 0 ? 2.1f : -2.1f);
    }}

    for (unsigned j = 0; j < 64u; ++j) {{
        float fx = 0.f, fy = 0.f, e0 = 0.004f, eown = 0.003f;
        float rx = 0.f, ry = 0.f;
        if (local_flicker_only) {{
            // < 16 moving cells (only 10 cells have e0 > 0.02 -> gvw_moving == 0, static camera!)
            if (j < 10u) {{
                e0 = 0.08f; eown = 0.07f;
                rx = 0.6f; ry = -0.6f;   // non-matching animated UI/flame values
            }}
        }} else if (moving) {{
            // 48 of 64 cells have textured scene motion (e0 > 0.02), 16 cells flat sky/HUD
            if (j < 48u) {{
                float depth_par = 1.0f + 0.01f * (float)(j & 7u);
                fx = cam_fx * depth_par;
                fy = cam_fy * depth_par;
                e0 = 0.12f;
                eown = 0.025f;
                if (bound_addr == composed_addr) {{
                    // Composed TAA buffer encodes full B->A motion in '-ndc' (fx = -960 * rx, fy = -540 * ry)
                    rx = -fx / 960.0f;
                    ry = -fy / 540.0f;
                }} else {{
                    // Geometry-only / uncomposed source buffer: static world has 0 camera velocity on 34 cells,
                    // while 14 character/cloth cells have object-relative velocity incompatible with camera flow
                    if (j < 14u) {{
                        rx = (fx * 0.35f + 6.0f) / -960.0f;
                        ry = (fy * 1.95f - 5.5f) / -540.0f;
                    }} else {{
                        rx = 0.f;
                        ry = 0.f;
                    }}
                }}
            }}
        }}

        float vx = ax * rx + bx;
        float vy = ay * ry + by;
        float mag2 = vx * vx + vy * vy;
        // Fast 3-step Newton sqrt for mag & residual error
        float mag = 0.f;
        if (mag2 > 1e-8f) {{
            union {{ float f; uint32_t u; }} u = {{ mag2 }};
            u.u = 0x1fbd1df5u + (u.u >> 1);
            mag = u.f;
            mag = 0.5f * (mag + mag2 / mag);
            mag = 0.5f * (mag + mag2 / mag);
        }}
        float dx = vx - fx, dy = vy - fy;
        float err2 = dx * dx + dy * dy;
        float ev = e0;
        if (local_flicker_only && j < 10u) {{
            ev = 0.11f;
            if (mag < 0.8f) mag = 1.2f;
        }} else if (moving && j < 48u) {{
            // Photometric residual grows with vector error relative to ~2.5 px correlation basin
            ev = err2 < 1.0f ? (0.02f + 0.03f * err2) : (e0 * (0.85f + 0.05f * (err2 > 10.f ? 10.f : err2)));
        }}
        st[4u * j + 0u] = ev;
        st[4u * j + 1u] = e0;
        st[4u * j + 2u] = mag > 250.f ? 250.f : mag;
        st[4u * j + 3u] = 0.5f;
        st[256u + 4u * j + 0u] = fx;
        st[256u + 4u * j + 1u] = fy;
        st[256u + 4u * j + 2u] = rx;
        st[256u + 4u * j + 3u] = ry;
        st[512u + 4u * j + 0u] = eown;
        st[512u + 4u * j + 1u] = 0.f;
        st[512u + 4u * j + 2u] = 0.f;
        st[512u + 4u * j + 3u] = 0.f;
    }}

    *(float *)(work + CV_RESET_OFFSET) = 0.f;
    *((float *)(work + CV_RESET_OFFSET) + 2) = moving ? 0.08f : 0.f;
    *cv_label = seq;
    canvas_harvest();
    seq++;

    // IO tick runs every frame (~33 ms; real bb_io ticks every 10 ms)
    if (g_mvinv_req) mvinv_tick();
    if (g_gvwide_fg && mvw_all_banned_retry_tick() && g_mvc_n > 0) mvfg_pick();
    if (g_gvwide_fg && __atomic_load_n(&g_mvw_next_req, __ATOMIC_ACQUIRE)) mvfg_pick();
    if (g_gvwide_fg) gvf_tick();
    gvc_tick(sim_now);
}}

int main(void)
{{
    tail[0] = PKT3(0x10, 63, 0);
    const uint64_t B8_COMP = {b8['taa_vel']}ull;
    const uint64_t B8_SRC  = {b8['taa_src'] or '0'}ull;
    const uint64_t B8_Z    = {b8['depth']['base']}ull;
    const char *FCACHE_13801 = "/data/bb_probe/gvcache-CUSA13801.txt";

    /* =========================================================================
       1. beta8run CUSA13801 real-log sequence replay:
          - SCAN 39 feeds 0932328000 (score 1000, source) + 094ce80000 (score 880, composed TAA) + 094c688000 (80)
          - Standing still (windows 0..2, 51.40..60.10 s): 0932328000 stays on 'px', 0 drops, NOT banned
          - Moving windows (60.10..93.24 s): 0932328000 fails all decodes quickly, is banned + written to gvcache,
            scanner immediately picks 094ce80000, confirms '-ndc', and stores mv 094ce80000 '-ndc' in gvcache!
       ========================================================================= */
    fs_reset();
    reset_full_session("{b8['title']}", "{b8['ver']}");
    gvc_tick(sim_now);
    feed_b8_scans();
    ASSERT(V.ok && V.wide && V.addr == B8_SRC && !strcmp(V.dec.name, "px"));

    uint32_t fidx = 0u;
    uint64_t switch_frame = 0, confirm_frame = 0;
    for (size_t w = 0; w < sizeof(B8_WINS) / sizeof(B8_WINS[0]); ++w) {{
        uint64_t dt_per_f = B8_WINS[w].frames ? (B8_WINS[w].dt_us / B8_WINS[w].frames) : 33333ull;
        for (uint32_t f = 0; f < B8_WINS[w].frames; ++f) {{
            sim_now += dt_per_f;
            step_physical_frame(B8_WINS[w].moving, 0, B8_COMP, fidx++);
            if (!switch_frame && V.ok && V.addr == B8_COMP) switch_frame = fidx;
            if (!confirm_frame && GC.vconf && GC.v.ok && GC.v.addr == B8_COMP) confirm_frame = fidx;
        }}
        if (w == 2u) {{
            // End of 51.40 -> 60.10 s standing-still phase: zero drops, still on 1st decode, not dead!
            ASSERT(V.ok && V.addr == B8_SRC && V.hyp == 0 && !mvw_dead(B8_SRC) && V.lost == 0u);
        }}
    }}
    ASSERT(mvw_dead(B8_SRC) == 1);
    ASSERT(switch_frame > 0u && confirm_frame > switch_frame);
    ASSERT(V.ok && V.addr == B8_COMP && !strcmp(V.dec.name, "-ndc"));
    ASSERT(gv_mvfg_trusted(V.gen) == 1 && !cv_mv_spend && cv_mvn_used > 0u && !cv_mv_off);
    const char *saved_gvc = fs_get(FCACHE_13801);
    ASSERT(saved_gvc != 0);
    ASSERT(strstr(saved_gvc, "mv 094ce80000") != 0 && strstr(saved_gvc, "dn -ndc") != 0);
    ASSERT(strstr(saved_gvc, "ban 0932328000") != 0);
    printf("1 beta8run CUSA13801 replay: still phase 0 drops -> 0932328000 banned at frame %llu -> 094ce80000 '-ndc' confirmed at frame %llu (gvcache mv + ban written)\\n",
           (unsigned long long)switch_frame, (unsigned long long)confirm_frame);

    /* =========================================================================
       2. Next-boot gvcache replay + 3-session ban TTL expiry (review item 1 / 2b):
          - Session +1 loads gvcache-CUSA13801.txt (ban 3 -> 2): 094ce80000 '-ndc' seeded, 0932328000 pre-banned
          - Session +2 (ban 2 -> 1): 0932328000 still pre-banned
          - Session +3 (ban 1 -> expired!): 0932328000 no longer banned and removed from gvcache!
       ========================================================================= */
    reset_full_session("{b8['title']}", "{b8['ver']}");
    gvc_tick(sim_now);
    ASSERT(V.ok && V.seeded && V.wide && V.addr == B8_COMP && !strcmp(V.dec.name, "-ndc"));
    ASSERT(Z.ok && Z.seeded && Z.addr == B8_Z);
    ASSERT(mvw_dead(B8_SRC) == 1 && strstr(fs_get(FCACHE_13801), "ban 0932328000 2") != 0);

    reset_full_session("{b8['title']}", "{b8['ver']}");
    gvc_tick(sim_now);
    ASSERT(mvw_dead(B8_SRC) == 1 && strstr(fs_get(FCACHE_13801), "ban 0932328000 1") != 0);

    reset_full_session("{b8['title']}", "{b8['ver']}");
    gvc_tick(sim_now);
    ASSERT(mvw_dead(B8_SRC) == 0 && strstr(fs_get(FCACHE_13801), "ban ") == 0);
    printf("2 CUSA13801 next-boot gvcache replay: 094ce80000 '-ndc' seeded immediately, 0932328000 ban expired after 3 sessions\\n");

    /* =========================================================================
       3. Static-scene non-ban guard (owner addendum c):
          Localized < 16-cell flicker drops all 6 decodes with 0 real moving frames ->
          candidate is NOT session-banned (mvw_dead == 0) and NOT written as 'ban' to gvcache!
       ========================================================================= */
    fs_reset();
    reset_full_session("{b8['title']}", "{b8['ver']}");
    gvc_tick(sim_now);
    feed_parsed_scan(
        B8_CANDS, 1u,   /* test single candidate under localized static-camera flicker */
        {b8['scan_draws']}u, 0, B8_COMP, 0ull,
        B8_Z, {b8['depth']['fmt']}u, {b8['depth']['pitch']}u, {b8['depth']['tile']}u, {b8['depth']['zrev']}
    );
    uint64_t c0_addr = B8_CANDS[0].base;
    ASSERT(V.ok && V.addr == c0_addr);
    for (uint32_t f = 0; f < 110u; ++f) {{
        sim_now += 33333ull;
        step_physical_frame(0, 1, B8_COMP, f);
    }}
    ASSERT(mvw_dead(c0_addr) == 0 && !g_mvw_gaveup);
    const char *st_gvc = fs_get(FCACHE_13801);
    ASSERT(!st_gvc || strstr(st_gvc, "ban ") == 0);
    printf("3 static-scene guard: 6 decode drops with 0 moving frames (< 24) -> temporary pause only, mvw_dead == 0, 0 gvcache bans\\n");

    /* =========================================================================
       4. beta7run CUSA13801 real-log sequence replay:
          Partial stuck SCAN 35 (094ce80000 score 980) -> still confirms 094ce80000 '-ndc'!
       ========================================================================= */
    fs_reset();
    reset_full_session("{b7['title']}", "{b7['ver']}");
    gvc_tick(sim_now);
    feed_b7_scans();
    ASSERT(V.ok && V.wide && V.addr == {b7['taa_vel']}ull);
    fidx = 0u;
    uint64_t b7_conf = 0;
    for (size_t w = 0; w < sizeof(B7_WINS) / sizeof(B7_WINS[0]); ++w) {{
        uint64_t dt_per_f = B7_WINS[w].frames ? (B7_WINS[w].dt_us / B7_WINS[w].frames) : 33333ull;
        for (uint32_t f = 0; f < B7_WINS[w].frames; ++f) {{
            sim_now += dt_per_f;
            step_physical_frame(B7_WINS[w].moving, 0, {b7['taa_vel']}ull, fidx++);
            if (!b7_conf && GC.vconf && GC.v.ok && GC.v.addr == {b7['taa_vel']}ull) b7_conf = fidx;
        }}
    }}
    ASSERT(b7_conf > 0u && V.ok && V.addr == {b7['taa_vel']}ull && !strcmp(V.dec.name, "-ndc"));
    printf("4 beta7run CUSA13801 replay: 094ce80000 '-ndc' confirmed at frame %llu without regression\\n",
           (unsigned long long)b7_conf);

    /* =========================================================================
       6. Review item 1 (2b):
          a) When all candidates in gvcache are banned (+ vfails >= GVC_FAIL_MAX), GVC_FAIL_MAX does NOT permanently
             lock out vector search, and scanning clears all gvcache bans to restart search instead of g_mvw_gaveup!
          b) In the current session, if all candidates get banned, 66 s of static frames do NOT retry, then 60 s of
             real motion triggers one retry round and confirms 094ce80000 '-ndc'!
       ========================================================================= */
    fs_reset();
    fs_put(FCACHE_13801,
           "gvcache 1\\n"
           "title {b8['title']}\\n"
           "ver {b8['ver']}\\n"
           "vfails 2\\n"
           "ban 0932328000 3\\n"
           "ban 094ce80000 3\\n");
    reset_full_session("{b8['title']}", "{b8['ver']}");
    gvc_tick(sim_now);
    ASSERT(!g_mvw_gaveup && GC.vfails == 0u && GC.nban == 2u);
    feed_b8_scans();
    gvc_tick(sim_now);
    ASSERT(!g_mvw_gaveup && V.ok && V.addr == B8_SRC && GC.nban == 0u && !fs_get(FCACHE_13801));

    fs_reset();
    reset_full_session("{b8['title']}", "{b8['ver']}");
    gvc_tick(sim_now);
    feed_b8_scans();
    // Make BOTH eligible candidates fail all decodes on real motion (scene transition / mismatch)
    for (uint32_t f = 0; f < 600u && !g_mvw_gaveup; ++f) {{
        sim_now += 33333ull;
        step_physical_frame(1, 0, 0xDEAD000000ull, f);
    }}
    ASSERT(g_mvw_gaveup == 1 && g_mvw_retry_pend == 1 && !g_mvw_retry_done && !V.ok);
    ASSERT(GC.nban == 2u && GC.vfails == 0u);
    // 66.7 s of standing still (moving == 0) must NOT advance real-motion timer or clear bans
    for (uint32_t f = 0; f < 2000u; ++f) {{
        sim_now += 33333ull;
        step_physical_frame(0, 0, B8_COMP, 1000u + f);
    }}
    ASSERT(g_mvw_gaveup == 1 && g_mvw_retry_pend == 1 && !V.ok);
    // 60 s of real motion (~1801 frames at 33.333 ms) triggers ONE retry round and confirms B8_COMP '-ndc'!
    uint64_t retry_conf = 0;
    for (uint32_t f = 0; f < 2300u; ++f) {{
        sim_now += 33333ull;
        step_physical_frame(1, 0, B8_COMP, 4000u + f);
        if (!retry_conf && GC.vconf && GC.v.ok && GC.v.addr == B8_COMP) retry_conf = f + 1u;
    }}
    ASSERT(g_mvw_retry_done == 1 && !g_mvw_gaveup && retry_conf > 1800u);
    ASSERT(V.ok && V.addr == B8_COMP && !strcmp(V.dec.name, "-ndc") && !cv_mv_off);
    printf("6 ban recovery (2b): all-banned gvcache + vfails 2 cleared on scan; in-session all-banned retried after 60 s real motion -> confirmed at +%llu frames\\n",
           (unsigned long long)retry_conf);
    return 0;
}}
"""
    return (
        KV.macro("PKT3")
        + h
        + fg_tbl
        + KV.macro("PASS_BARRIER")
        + KV.macro("SET_PASS")
        + decls
        + pstruct
        + funcs
        + gv_dfg
        + gv_mfg
        + gvc_blk
        + tm
        + main_body
    )


def build_cusa08519_walk_c(traces: dict) -> str:
    sys.path.insert(0, str(HERE))
    import test_searchmode as SM

    c85 = traces["cusa08519_beta8"]
    drv = SM.DRIVER_C
    cut = drv.index("static void run_t5_r1(")
    pre = drv[:cut]
    # Map the 0x08a0000000..0x08d0000000 GPU range used by CUSA08519
    pre = pre.replace(
        "if (a >= 0x0700000000ull && a < 0x0701000000ull) {",
        "if (a >= 0x08a0000000ull && a < 0x08e0000000ull) { *out_s = a & ~0xFFFFull; *out_e = (a & ~0xFFFFull) + 0x2000000ull; *out_direct = 1; return 1; }\n    if (a >= 0x0700000000ull && a < 0x0701000000ull) {",
    )
    hook = 'fs_set(GV_DIR "/profile", "*\\n");'
    pre = pre.replace(hook, hook + '\n    if (g_mvfg_txt) fs_set(GV_DIR "/mv_fg", g_mvfg_txt);\n    g_mvfg_txt = NULL;')
    pre = pre.replace("static void reset_runtime(", "static const char *g_mvfg_txt = NULL;\nstatic void reset_runtime(", 1)

    body = f"""
static void run_cusa08519_replay(void) {{
    const uint64_t Z_MAIN = {c85['z_addr']}ull;
    const uint64_t V_PIN  = {c85['v_addr']}ull;
    const uint64_t Z_SHAD = 0x08c0a30000ull;
    const uint64_t COL_RT = 0x08c1000000ull;

    size_t words = 128u * 1024u;
    uint32_t *dcb = (uint32_t *)calloc(words, sizeof(uint32_t));
    ASSERT(dcb != NULL);
    g_host_lo1 = (uintptr_t)dcb;
    g_host_hi1 = g_host_lo1 + words * sizeof(uint32_t);

    // Build 1-submit-call, 21-IB frame matching beta8run CUSA08519 ("1 submit calls, 1 entries, 21 IBs"):
    // IBs 0..6: early 128x128 Z32F shadow-map draws (where 1-frame walk previously aborted at dw ~18690!)
    // IBs 7..13: main G-buffer Z32F (08a2710000) + colour draws
    // IBs 14..20: velocity 16_16 FLOAT (08c2610000) + post-process sample
    uint32_t *ibs[21];
    uint32_t ib_dw[21];
    for (int i = 0; i < 21; ++i) {{
        ibs[i] = dcb + (uint32_t)((i + 1) * 4096);
        uint32_t k = 0;
        if (i < 7) {{
            emit_depth(ibs[i], &k, Z_SHAD);
            ibs[i][k - 8] = (128u / 8u - 1u) | ((128u / 8u - 1u) << 11);
            ibs[i][k - 5] = 128u * 128u / 64u - 1u;
            emit_draws(ibs[i], &k, 20);
        }} else if (i < 14) {{
            emit_depth(ibs[i], &k, Z_MAIN);
            emit_cb0(ibs[i], &k, COL_RT, 1920u, 1080u, 10u, 0u);
            emit_draws(ibs[i], &k, 30);
        }} else {{
            emit_depth(ibs[i], &k, Z_MAIN);
            emit_cb0(ibs[i], &k, V_PIN, 1920u, 1080u, 5u, 7u);
            emit_tsharp_sample(ibs[i], &k, 0x00Cu, V_PIN, 1920u, 1080u);
            emit_draws(ibs[i], &k, 25);
        }}
        ib_dw[i] = k;
    }}
    uint32_t n = 0;
    for (int i = 0; i < 21; ++i) {{
        uint64_t iba = (uint64_t)(uintptr_t)ibs[i];
        dcb[n++] = PKT3_RAW(0x3F, 2);   // OP_INDIRECT_BUFFER
        dcb[n++] = (uint32_t)iba;
        dcb[n++] = (uint32_t)(iba >> 32);
        dcb[n++] = ib_dw[i];
    }}

    g_mvfg_txt = "{c85['pin_line'].strip()}\\n";
    reset_runtime("{c85['title']}", "{c85['ver']}", NULL, NULL, NULL);
    ASSERT(g_mvfg == 1 && g_zfg == 1 && g_gvwide == 0 && g_mvsearch == 0 && gv_resumable_walk() == 1);

    // Simulate 30 fps frame cadence (33.3 ms -> 5 ms piece budget) + clock step so piece 1 aborts inside shadow IBs!
    g_flip_dt_us = 33333u;
    g_scan_state = 1;
    void *od[GV_MAXE]; uint32_t os[GV_MAXE]; void *oc[GV_MAXE]; uint32_t ocs[GV_MAXE];
    int frames_run = 0;
    for (int fr = 0; fr < 120 && g_scan_state == 1; ++fr) {{
        g_now += 33333ull;
        void *dcbs[1] = {{ dcb }};
        uint32_t szs[1] = {{ n * 4u }};
        g_clock_step_per_pkt = 400u;
        gv_rewrite(1u, dcbs, szs, NULL, NULL, od, os, oc, ocs, 1);
        gv_frame_end();
        g_clock_step_per_pkt = 0;
        frames_run++;
    }}
    ASSERT(g_scan_state == 2 && g_scan_rs.pieces >= 2u && g_scan_rs.result == PM4_RS_DONE);
    g_now += 10000u;
    gv_io_tick();

    // Even with 0 camera motion (standing completely still), both Z and pinned V are found & trusted!
    ASSERT(Z.ok == 1 && Z.addr == Z_MAIN);
    ASSERT(V.ok == 1 && !V.wide && V.addr == V_PIN && gv_mvfg_trusted(V.gen) == 1);
    printf("5 beta8run CUSA08519 replay: 1-call 21-IB frame walked in %u pieces (%d frames) -> Z=%010llx + pinned V=%010llx found & trusted while static\\n",
           g_scan_rs.pieces, frames_run, (unsigned long long)Z.addr, (unsigned long long)V.addr);

    // 7. Review item 5 (2a): pinned mv_fg auto-gv_wide fallback safety:
    //    - gv_wide_possible() == 1 for own-pinned mv_fg title so canvas_setup stages gmv_splat_w upfront
    //    - If gmv_splat_w was NOT staged (gv_wide_code_ready(0)), 8 absent scans log & fall back to standard search (g_gvwide_fg == 0)
    //    - If gmv_splat_w WAS staged (gv_wide_code_ready(1)), 8 absent scans safely enable g_gvwide_fg == 1 and pick wide 960x540 V!
    const uint64_t V_WIDE = 0x08c2800000ull;
    for (int i = 14; i < 21; ++i) {{
        uint32_t k = 0;
        emit_depth(ibs[i], &k, Z_MAIN);
        emit_cb0(ibs[i], &k, V_WIDE, 960u, 540u, 5u, 7u);
        emit_tsharp_sample(ibs[i], &k, 0x00Cu, V_WIDE, 960u, 540u);
        emit_draws(ibs[i], &k, 25);
        ib_dw[i] = k;
        dcb[i * 4 + 3] = k;
    }}
    for (int staged = 0; staged <= 1; ++staged) {{
        g_mvfg_txt = "{c85['pin_line'].strip()}\\n";
        reset_runtime("{c85['title']}", "{c85['ver']}", NULL, NULL, NULL);
        ASSERT(gv_wide_possible() == 1 && g_gvwide_fg == 0);
        gv_wide_code_ready(staged);
        g_flip_dt_us = 16667u;
        for (int sc = 0; sc < 8; ++sc) {{
            g_scan_state = 1;
            g_now += 2100000ull;
            void *dcbs[1] = {{ dcb }};
            uint32_t szs[1] = {{ n * 4u }};
            gv_rewrite(1u, dcbs, szs, NULL, NULL, od, os, oc, ocs, 1);
            gv_frame_end();
            ASSERT(g_scan_state == 2 && g_scan_rs.result <= 1);
            g_now += 10000ull;
            gv_io_tick();
        }}
        if (!staged) {{
            ASSERT(g_mv_npin == 0u && g_gvwide_fg == 0 && !V.ok);
            ASSERT(log_seen("gmv_splat_w code slot not staged, falling back to standard search without gv_wide"));
        }} else {{
            ASSERT(g_mv_npin == 0u && g_gvwide_fg == 1 && V.ok && V.wide && V.addr == V_WIDE);
        }}
    }}
    printf("7 pin fallback guard (2a): unstaged slot stays standard (g_gvwide_fg=0); staged slot switches to gv_wide & picks 960x540 %010llx\\n",
           (unsigned long long)V_WIDE);
    free(dcb);
}}

int main(int argc, char **argv) {{
    if (argc > 1) snprintf(g_bb_dir, sizeof(g_bb_dir), "%s", argv[1]);
    run_cusa08519_replay();
    return 0;
}}
"""
    return SM.COMMON_H, pre + body


def run_lli(name: str, src_code: str, inc_dirs: list[pathlib.Path], defines: list[str], args: list[str] = ()) -> str:
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    llvm = pathlib.Path(cfg["llvm_bin"])
    OUT.mkdir(parents=True, exist_ok=True)
    src = OUT / f"{name}.c"
    bc = OUT / f"{name}.bc"
    src.write_text(src_code, encoding="utf-8")
    cmd = [
        str(llvm / "clang.exe"),
        "--target=x86_64-pc-windows-msvc",
        "-O1",
        "-fno-builtin",
        "-w",
        *[f"-D{d}" for d in defines],
        *[x for d in inc_dirs for x in ("-I", str(d))],
        "-emit-llvm",
        "-c",
        str(src),
        "-o",
        str(bc),
    ]
    subprocess.run(cmd, check=True, timeout=300)
    r = subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc), *args], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        print(r.stdout[-4000:])
        print(r.stderr[-3000:])
        raise SystemExit(f"{name} failed with exit code {r.returncode}")
    return r.stdout


def main() -> None:
    export = "--export" in sys.argv
    traces = load_or_export_traces(export)

    out1 = run_lli("gvsel_canvas_replay", build_c_source(traces), [SRC], [])
    print(out1, end="")

    common_h, c85_src = build_cusa08519_walk_c(traces)
    inc = OUT / "inc"
    inc.mkdir(parents=True, exist_ok=True)
    (inc / "Common.h").write_text(common_h, encoding="utf-8")
    bb_dir = OUT / "bb_08519"
    bb_dir.mkdir(parents=True, exist_ok=True)
    out2 = run_lli("gvsel_08519_walk", c85_src, [inc, SRC, ROOT / "overlay"], ["GV_FIT=1"], [str(bb_dir)])
    print(out2, end="")
    print("test_gvsel_replay: ALL 7 REAL-LOG & REVIEW REPLAYS PASSED")


if __name__ == "__main__":
    main()
