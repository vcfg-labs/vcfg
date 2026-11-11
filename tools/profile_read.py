#!/usr/bin/env python3
"""Read a one-run game profile (/data/bb_probe/profile-<CUSA>-<ver>.bin, format v1: REPORT_NOTIFY.txt).

  python tools/profile_read.py PROFILE.bin                 human summary (header, state, stats, rounds, chunks, targets)
  python tools/profile_read.py PROFILE.bin --text          + every TEXT line (scan log, gvw notes, notifications)
  python tools/profile_read.py PROFILE.bin --replay [R]    walk round R (default: the most complete) with the host build
                                                           of classic/source/pm4scan.c: draws, passes, ranked targets
  python tools/profile_read.py PROFILE.bin --replay R --pieces BUDGET   + a gv_scan scan in pieces (jump resume) over
                                                           that frame with a model budget (us; 0.1 us per dword read)
  python tools/profile_read.py PROFILE.bin --dump DIR      write every chunk as DIR/<kind>_<addr>.bin
The profile holds game command buffers: keep it private (it may hold console / account ids in the text lines).
"""
import argparse
import json
import pathlib
import struct
import subprocess
import sys

MAGIC = b"VCFGPRF1"
R_TEXT, R_SUBMITS, R_CHUNK, R_END = 1, 2, 3, 4
KIND = {0: "dcb", 1: "ib", 2: "table", 3: "target"}
ROOT = pathlib.Path(__file__).resolve().parents[1]


def parse(path: pathlib.Path) -> dict:
    b = path.read_bytes()
    if b[:8] != MAGIC:
        raise SystemExit(f"{path}: not a profile v1 (magic {b[:8]!r})")
    p, out = 8, {"text": [], "submits": [], "chunks": [], "end": None, "truncated": False}
    while p + 8 <= len(b):
        typ, ln = struct.unpack_from("<II", b, p)
        p += 8
        if p + ln > len(b):
            out["truncated"] = True
            break
        pay = b[p:p + ln]
        p += ln
        if typ in (R_TEXT, R_END):
            t = struct.unpack_from("<Q", pay)[0]
            s = pay[8:].rstrip(b"\0").decode("utf-8", "replace")
            if typ == R_TEXT:
                out["text"].append((t, s))
            else:
                out["end"] = (t, s)
        elif typ == R_SUBMITS:
            rnd, fr, n, cut = struct.unpack_from("<IIII", pay)
            ents = [struct.unpack_from("<QIHH", pay, 16 + 16 * i) for i in range(n)]
            out["submits"].append({"round": rnd, "frame": fr, "cut": cut, "entries": ents})
        elif typ == R_CHUNK:
            a, kind, fr, rnd, call, entry, ndw = struct.unpack_from("<QIIIHHI", pay)
            data = pay[28:28 + ndw * 4]
            flags = struct.unpack_from("<I", pay, 28 + ndw * 4)[0]
            out["chunks"].append({"addr": a, "kind": kind, "frame": fr, "round": rnd, "call": call, "entry": entry,
                                  "ndw": ndw, "data": data, "flags": flags})
    return out


def summary(pr: dict, show_text: bool) -> None:
    for t, s in pr["text"]:
        if s.startswith(("OPEN", "HEADER", "STATE", "STATS", "ROUND", "CAPTURE", "TARGET")) or show_text:
            print(f"{t / 1e6:9.2f} {s}")
    for sb in pr["submits"]:
        calls = len({e[2] for e in sb["entries"]})
        dw = sum(e[1] for e in sb["entries"]) // 4
        print(f"round {sb['round']}: frame {sb['frame']}, {len(sb['entries'])} entries in {calls} submit calls, "
              f"{dw} dw (entries not recorded: {sb['cut']})")
    by = {}
    for c in pr["chunks"]:
        k = (c["round"], KIND.get(c["kind"], "?"))
        n, dw, ch = by.get(k, (0, 0, 0))
        by[k] = (n + 1, dw + c["ndw"], ch + (c["flags"] & 1))
    for (rnd, kind), (n, dw, ch) in sorted(by.items()):
        print(f"round {rnd} {kind:6s}: {n} chunks, {dw} dw, changed while copied {ch}")
    keys = ("dcb", "ib", "table")
    for rnd in sorted({c["round"] for c in pr["chunks"]}):
        dcb = [c for c in pr["chunks"] if c["round"] == rnd and c["kind"] == 0]
        frames = sorted({c["frame"] for c in dcb})
        if frames:
            print(f"round {rnd}: DCB entries copied from frames {frames[0]}..{frames[-1]} ({len(frames)} frames)")
    print("end:", pr["end"][1] if pr["end"] else "(no END record: the game was closed before the capture ended)",
          "| truncated file" if pr["truncated"] else "")
    _ = keys


def best_round(pr: dict) -> int:
    score = {}
    for c in pr["chunks"]:
        if c["kind"] == 0 and not (c["flags"] & 1):
            score[c["round"]] = score.get(c["round"], 0) + 1
    return max(score, key=score.get) if score else 0


def replay_file(pr: dict, rnd: int, out: pathlib.Path) -> int:
    """chunks of round rnd (+ IB / table chunks of any round when missing) and the DCB entry order -> replay blob"""
    # DCB entries of the round, one per (call, entry); a copy the game rewrote meanwhile (CHANGED) is left out
    pick = {}
    for c in pr["chunks"]:
        if c["kind"] == 0 and c["round"] == rnd and not (c["flags"] & 1):
            pick.setdefault((c["call"], c["entry"]), c)
    ents = [pick[k] for k in sorted(pick)]
    # memory: IBs / tables of any round (the round's own first), then the picked DCB entries on top
    mem = {}
    for c in sorted(pr["chunks"], key=lambda c: c["round"] != rnd):
        if c["kind"] in (1, 2) and c["addr"] not in mem:
            mem[c["addr"]] = c["data"]
    for c in ents:
        mem[c["addr"]] = c["data"]
    # 64 KB aligned regions for VirtualAlloc
    rng = sorted(((a & ~0xFFFF, (a + len(d) + 0xFFFF) & ~0xFFFF) for a, d in mem.items()))
    reg = []
    for s, e in rng:
        if reg and s <= reg[-1][1]:
            reg[-1][1] = max(reg[-1][1], e)
        else:
            reg.append([s, e])
    blob = bytearray(struct.pack("<I", len(reg)))
    for s, e in reg:
        blob += struct.pack("<QQ", s, e - s)
    blob += struct.pack("<I", len(mem))
    for a, d in mem.items():
        blob += struct.pack("<QI", a, len(d) // 4) + d
    blob += struct.pack("<I", len(ents))
    for c in ents:
        blob += struct.pack("<QIHH", c["addr"], c["ndw"], c["call"], c["entry"])
    out.write_bytes(bytes(blob))
    return len(ents)


REPLAY_C = r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include "pm4scan.c"
extern void *malloc(size_t);
extern void exit(int);
__declspec(dllimport) void *__stdcall VirtualAlloc(void *, size_t, unsigned long, unsigned long);
static uint64_t rs_[4096][2]; static uint32_t nreg = 0;
static int readable(const void *p, size_t n, void *u)
{
    (void)u; uint64_t a = (uint64_t)(uintptr_t)p;
    for (uint32_t i = 0; i < nreg; i++) if (a >= rs_[i][0] && a + n <= rs_[i][0] + rs_[i][1]) return 1;
    return 0;
}
static uint64_t clk = 0; static pm4_frame_t *cf = 0;
static uint64_t mclock(void *u) { (void)u; return clk++ + (cf ? cf->dwords / 10u : 0u); }
static uint8_t *blob; static size_t bp = 0;
static uint32_t u32(void) { uint32_t v; memcpy(&v, blob + bp, 4); bp += 4; return v; }
static uint64_t u64(void) { uint64_t v; memcpy(&v, blob + bp, 8); bp += 8; return v; }
static uint64_t ea[8192]; static uint32_t en[8192]; static uint16_t ec[8192], ee[8192]; static uint32_t ne = 0;
static void walk(pm4_frame_t *f)
{
    pm4_frame_begin(f);
    int prev = -1;
    for (uint32_t i = 0; i < ne && !f->abort; i++) {
        if ((int)ec[i] != prev) { pm4_call_begin(f); prev = ec[i]; }
        pm4_walk_entry(f, (const uint32_t *)(uintptr_t)ea[i], en[i], (int32_t)ee[i]);
    }
}
static void table(pm4_frame_t *f)
{
    pm4_rank(f, 1920, 1080);
    printf("frame: %u calls, %u entries, %u IBs (%u unreadable), %u draws, %u dispatches, %u passes, %u targets, %u dw, "
           "tables %u, bad packets %u, abort %d\n", f->calls, f->entries, f->ibs, f->ib_unreadable, f->draws, f->dispatches,
           f->passes, f->nrt, f->dwords, f->tables_read, f->badpkt, f->abort);
    for (uint32_t i = 0; i < f->nrt; i++) {
        const pm4_rt_t *r = &f->rt[i];
        printf("  %010llx %-6s %-5s %4ux%-4u pitch %4u allocH %4u tile %2u | draws %4u w %4u z %4u | flags %04x | samp ps %u "
               "cs %u first %u last %u samp@%u..%u | ord %u score %d\n", (unsigned long long)r->base,
               pm4_fmt_name(r->d.depth, r->d.fmt), pm4_num_name(r->d.num), r->w, r->h, r->d.pitch, r->d.alloc_h, r->d.tile,
               r->draws, r->wdraws, r->zdraws, r->flags, r->samp_ps, r->samp_cs, r->first_draw, r->last_draw,
               r->samp_draw, r->samp_last, r->ordinal, r->score);
    }
}
int main(int argc, char **argv)
{
    FILE *fp = fopen(argv[1], "rb");
    if (!fp) { printf("no replay file\n"); return 1; }
    blob = (uint8_t *)malloc(1u << 30);
    size_t n = fread(blob, 1, 1u << 30, fp); fclose(fp); (void)n;
    uint32_t budget = argc > 2 ? (uint32_t)atoi(argv[2]) : 0u;
    nreg = u32();
    for (uint32_t i = 0; i < nreg; i++) {
        rs_[i][0] = u64(); rs_[i][1] = u64();
        if (!VirtualAlloc((void *)(uintptr_t)rs_[i][0], (size_t)rs_[i][1], 0x3000, 0x04)) {
            printf("VirtualAlloc %llx +%llx failed (address in use on this PC)\n", (unsigned long long)rs_[i][0],
                   (unsigned long long)rs_[i][1]);
            return 2;
        }
    }
    uint32_t nm = u32();
    for (uint32_t i = 0; i < nm; i++) { uint64_t a = u64(); uint32_t nd = u32(); memcpy((void *)(uintptr_t)a, blob + bp, nd * 4u); bp += nd * 4u; }
    ne = u32();
    for (uint32_t i = 0; i < ne && i < 8192u; i++) { ea[i] = u64(); en[i] = u32(); uint32_t ce = u32(); ec[i] = (uint16_t)ce; ee[i] = (uint16_t)(ce >> 16); }
    static pm4_frame_t f, acc;
    f.mode = PM4_FULL; f.readable = readable; f.clock = mclock; f.max_dwords = 1u << 26; f.budget_fine = 1; cf = &f;
    walk(&f);
    printf("whole walk:\n");
    table(&f);
    if (budget) {   /* the same frame in pieces (gv_scan policy: jump resume, 64 pieces) */
        pm4_resume_t rs; memset(&rs, 0, sizeof(rs));
        pm4_resume_policy(&rs, 64, 5); pm4_resume_policy_x(&rs, 1, 1, 1); pm4_resume_policy_j(&rs, 1);
        static const char *res[] = { "ONE", "DONE", "LIMIT", "STUCK", "CHANGED", "OTHER" };
        int pieces = 0;
        memset(f.ctx, 0, sizeof(f.ctx)); memset(f.sh, 0, sizeof(f.sh));   /* as a fresh scan */
        for (;;) {
            f.budget_us = budget; pm4_resume_arm(&rs, &f); rs.wait = 0;
            walk(&f); pieces++;
            printf("  piece %d: jumped %u at dw %u (call %u entry %u), +%u draws, %u dw, %u us (model), abort %d\n", pieces,
                   f.jumped, f.jump_dw, f.rs_jcall, f.rs_jentry, f.draws - f.rs_d0, f.dwords, f.us, f.abort);
            if (pm4_resume_step(&rs, &f, &acc)) break;
            rs.wait = 0;
            if (pieces > 200) break;
        }
        printf("pieces: %s after %d pieces, coverage %u/%u draws\n", rs.result >= 0 && rs.result <= 5 ? res[rs.result] : "?",
               pieces, rs.covered, rs.total);
        table(&acc);
    }
    return 0;
}
"""


def replay(pr: dict, rnd: int, budget: int) -> str:
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    llvm = pathlib.Path(cfg["llvm_bin"])
    out = ROOT / "build" / "profile_replay"
    out.mkdir(parents=True, exist_ok=True)
    n = replay_file(pr, rnd, out / "replay.bin")
    if not n:
        raise SystemExit(f"round {rnd}: no DCB entries")
    src, bc = out / "replay.c", out / "replay.bc"
    src.write_text(REPLAY_C.replace("atoi(argv[2])", "strtoul(argv[2], 0, 10)").replace(
        "extern void exit(int);", "extern void exit(int);\nextern unsigned long strtoul(const char *, char **, int);"),
        encoding="utf-8")
    subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O1", "-fno-builtin", "-w",
                    "-I", str(ROOT / "classic" / "source"), "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True)
    r = subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", "--dlopen=kernel32.dll", str(bc),
                        str(out / "replay.bin"), str(budget)], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"replay: exit {r.returncode}\n{r.stdout[-4000:]}\n{r.stderr[-2000:]}")
    return r.stdout


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("profile")
    ap.add_argument("--text", action="store_true")
    ap.add_argument("--replay", nargs="?", const=-1, type=int)
    ap.add_argument("--pieces", type=int, default=0)
    ap.add_argument("--dump")
    a = ap.parse_args()
    pr = parse(pathlib.Path(a.profile))
    summary(pr, a.text)
    if a.dump:
        d = pathlib.Path(a.dump)
        d.mkdir(parents=True, exist_ok=True)
        for c in pr["chunks"]:
            (d / f"r{c['round']}_{KIND.get(c['kind'], '?')}_{c['addr']:010x}.bin").write_bytes(c["data"])
    if a.replay is not None:
        rnd = best_round(pr) if a.replay < 0 else a.replay
        print(f"--- replay of round {rnd}")
        sys.stdout.write(replay(pr, rnd, a.pieces))


if __name__ == "__main__":
    main()
