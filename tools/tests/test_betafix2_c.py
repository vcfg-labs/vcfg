#!/usr/bin/env python3
"""BETAFIX2 C: netpool helper unreachable (classic/source/netpool.h np_send, physhm_probe.h ph_d_autostart, main.c
np_loader_notice, vnotify VN_NP_OFF). Host test on the fake world of test_netpool.py (same harness, own scenarios).

C1. the connect to 127.0.0.1:9090 fails (nothing sent): ph_d_autostart flags it at once (g_ph_d_noconn) and main.c's
    frame-120 wait (every NP_HOLD() site) stops on it; one send attempt only; the netpool service is unchanged
    (netpool.h byte-identical to f851d5b, it still ends NP-NO-CREATOR after NP_READY_US in the background).
C2. the send went out but the creator never answers: the wait for its ready file is kept (NP_READY_US), no notice.
C3. the creator .bin is refused before any send: unchanged (waits, NP-NO-CREATOR), no notice.
C4 and C5, the notice in main.c: test_loader_notice.py.
"""
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_netpool as tn  # noqa: E402  (the harness: fake BinLoader, creator, physhm)

NO_LOADER = "g_ph_d_noconn" if "g_ph_d_noconn" in tn.PH_H else "0"

MAIN = r"""
int main(void)
{
    static const World z = { 0 };
    World ok = z; ok.ready_delay = 300000; ok.pool = 32 * MB; ok.va_low = 0x8000;
    {
        static const char tag[] = "....physhm-d.go....";
        for (int i = 0; i < 2048; i++) bin[i] = (uint8_t)(i * 7);
        memcpy(bin + 100, tag, sizeof(tag)); bin_n = 2048;
        uint8_t dg[32]; ph_sha256(bin, (uint32_t)bin_n, dg);
        char hex[65]; for (int i = 0; i < 32; i++) { hex[2 * i] = "0123456789abcdef"[dg[i] >> 4]; hex[2 * i + 1] = "0123456789abcdef"[dg[i] & 15]; }
        hex[64] = 0;
        ph_fmt(sig_text, sizeof(sig_text), "size %d\nsha256 %s\n", bin_n, hex);
    }
    {   /* C1: 9090 closed */
        World w = ok; w.send_fail = 1; reset(w);
        run_until(1100000);
        ASSERT(n_send == 1);
        uint64_t ts = t_sent;
        ASSERT(NO_LOADER == 1);   /* known at the send itself: main.c np_loader_gone() releases the frame-120 wait */
        ASSERT(n_open == 0 && has_line("AUTOSTART SEND FAILED"));
        run_until(ts + 6500000);  /* the service is unchanged (netpool.h = f851d5b): it ends after NP_READY_US */
        ASSERT(st() == NP_FAILED && has_line("NP-NO-CREATOR"));
        printf("C1 9090 closed: refused connect flagged at the send (0 ms), one send; the service ends as before\n");
        int c = n_calls; run_until(60000000); ASSERT(n_calls == c && n_send == 1);
    }
    {   /* C2: sent, the creator never answers: the 6 s wait stays */
        World w = ok; w.ready_delay = 0; reset(w);
        run_until(1100000); ASSERT(n_send == 1);
        uint64_t ts = t_sent;
        run_until(ts + 5500000); ASSERT(st() == NP_PENDING);
        run_until(ts + 6500000); ASSERT(st() == NP_FAILED && has_line("NP-NO-CREATOR") && NO_LOADER == 0);
        printf("C2 sent, no creator: still waits NP_READY_US (6 s), NP-NO-CREATOR, no notice\n");
    }
    {   /* C3: .bin refused before the send: unchanged */
        World w = ok; w.no_bin = 1; reset(w);
        run_until(6900000); ASSERT(st() == NP_PENDING);
        run_until(7200000); ASSERT(st() == NP_FAILED && n_send == 0 && has_line("NP-NO-CREATOR") && NO_LOADER == 0);
        printf("C3 .bin refused: unchanged (wait, NP-NO-CREATOR), no notice\n");
    }
    printf(g_fail ? "betafix2 C: FAILED\n" : "betafix2 C: all passed\n");
    return g_fail;
}
"""


def run_c(text: str, *warn: str) -> None:
    cfg = json.loads((tn.ROOT / "config.json").read_text(encoding="utf-8"))
    out = pathlib.Path(tempfile.mkdtemp(prefix="betafix2_c_"))
    src, bc, llvm = out / "t.c", out / "t.bc", pathlib.Path(cfg["llvm_bin"])
    src.write_text(text, encoding="utf-8")
    subprocess.run([str(llvm / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", *warn, "-fno-builtin", "-emit-llvm", "-c",
                    str(src), "-o", str(bc)], check=True)
    r = subprocess.run([str(llvm / "lli.exe"), "--dlopen=msvcrt.dll", str(bc)], capture_output=True)
    print(r.stdout.decode("utf-8", "replace"), end="")
    if r.returncode != 0:
        print(r.stderr.decode("utf-8", "replace")[-3000:])
        raise SystemExit(f"{pathlib.Path(sys.argv[0]).stem}: exit {r.returncode}")


def host_part() -> None:
    tests = tn.TESTS[:tn.TESTS.index("int main(void)")]
    tests = tests.replace("CV_NP_STATE_HERE", tn.CV_NP_STATE).replace("CV_ADDR_HERE", tn.CV_ADDR)
    run_c(tn.PRELUDE + tn.PH_SHADER_H.replace("#pragma once", "") + tn.PH_CORE + tn.CV_DEFS + tn.NP_CORE + tests +
          MAIN.replace("NO_LOADER", NO_LOADER),
          "-Wall", "-Wextra", "-Werror", "-Wno-format", "-Wno-unused-function", "-Wno-unused-variable")


def main() -> None:
    host_part()
    print("test_betafix2_c: OK")


if __name__ == "__main__":
    main()
