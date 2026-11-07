"""ms of the pcnet passes on the base PS4 from the generated asm, calibrated on console_run11 (1a8055bb, CUSA08519).

ALU:  wave-instructions = sum over basic blocks of (VALU count x trips) x waves; t_alu = x * 4 cycles / 72 SIMDs /
      800 MHz / EFF, EFF = 0.62 (fitted: screen_gather, pc_out, pc_l1, pc_l5, pc_nbr of run11 / e19909a logs).
MEM (only for lane-per-cell full-res reads, the old pc_cell / pc_feat mapping: 64 lanes 4 px apart in one row, every
      texel its own cache line, nothing reused from L1/L2): bytes = full-res fetches x LINE, LINE = 32 B effective,
      t_mem = bytes / 100 GB/s (retain_b: 16.6 MB in 0.163 ms). t = t_alu + t_mem.
Usage: costmodel.py GEN_DIR [old]   ('old' = the lane-per-cell layout of 1a8055bb)"""
import re, sys
from pathlib import Path

EFF, LINE, BW = .62, 32, 100e9
MEASURED = {'pc_cell': 2.38, 'pc_feat': 13.3, 'pc_out': 1.17, 'pc_nbr': .104, 'pc_l1': .131, 'pc_l5': .175,
            'pc_resolve': .077, 'pc_splat': .025, 'pc_d1': .059, 'pc_d2': .144, 'pc_d3': .103, 'pc_l5a': .078,
            'pc_pool': .043, 'pc_vcopy': .069}
LOOPS = {'px': None, 'pxc': None, 'pxz': None}


def blocks(asm):
    out, lab = {}, 'entry'
    for line in asm.splitlines():
        m = re.match(r'^(?:\.LBB\d+_\d+:|; %bb\.\d+:)\s*;?\s*%?(\S*)', line)
        if m:
            lab = m.group(1) or lab
            continue
        st = line.strip()
        if st.startswith('v_'):
            out.setdefault(lab, [0, 0])[0] += 1
        elif st.startswith(('image_', 'buffer_load')):
            out.setdefault(lab, [0, 0])[1] += 1
    return out


def lanes(name, old):
    full = 1920 * 1080
    if name in ('pc_out',):
        return full, False
    if name in ('pc_cell', 'pc_feat'):
        return (480 * 270, True) if old else (480 * 270 * 4, False)
    if name in ('pc_pool', 'pc_d1', 'pc_d2', 'pc_d3'):
        return 240 * 135, False
    return 480 * 270, False


def trips(name, lab, old, cb):
    if lab in ('px', 'pxc', 'pxz'):
        if old:
            return 16
        return 2 if (cb and name == 'pc_feat') else 4
    return 1


def main():
    gen = Path(sys.argv[1])
    old = 'old' in sys.argv[2:]
    cb = 'cb' in sys.argv[2:]
    tot = 0
    for name in MEASURED:
        b = blocks((gen / 'ir' / f'{name}.s').read_text())
        n, incoherent = lanes(name, old)
        waves = (n + 63) // 64
        valu = sum(v * trips(name, lab, old, cb) for lab, (v, _) in b.items())
        fet = sum(fc * trips(name, lab, old, cb) for lab, (_, fc) in b.items())
        t_alu = waves * valu * 4 / 72 / 800e6 / EFF * 1e3
        t_mem = n * fet * LINE / BW * 1e3 if incoherent else 0
        t = t_alu + t_mem
        tot += t
        print(f'{name:10s} waves {waves:6d} VALU/wave {valu:6d} fetch/lane {fet:4d}  alu {t_alu:6.3f}  mem {t_mem:6.3f}'
              f'  model {t:6.3f} ms' + (f'   run11 {MEASURED[name]:.3f}' if old else ''))
    print(f'pc_* total {tot:.2f} ms')


if __name__ == '__main__':
    main()
