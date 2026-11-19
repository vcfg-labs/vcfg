#!/usr/bin/env python3
"""Convert live shot captures (shot-<TITLE>-<n>-{a,g,b}.raw + .json) or bench triplets into PNGs.

Per triple writes:
  <stem>-a.png, <stem>-g.png, <stem>-b.png   de-tiled sRGB PNGs (8-bit, or 16-bit with --png16)
  <stem>-strip.png                           3-up horizontal strip [ A | G | B ]
  <stem>-heat.png                            |G - (A + B) / 2| heat map (turbo colour map)

Also runs an automatic detile self-check whenever two consecutive frames in a folder have
a tiled B[i-1] (tile_idx=10) and a linear A[i] (tile_idx=8, from retain_b history).

Usage:
  python tools/shot/shot_convert.py <shot_dir_or_json> [--out DIR] [--strip-scale 1.0] [--heat-max 0.25] [--swap-rb]
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def turbo(x: np.ndarray) -> np.ndarray:
    """Map x in [0, 1] -> uint8 RGB using the polynomial fit of the turbo colour map (same as tools/depth_view.py)."""
    x = np.clip(x, 0.0, 1.0).astype(np.float32)
    r = 0.13572138 + x * (4.61539260 + x * (-42.66032258 + x * (132.13108234 + x * (-152.94239396 + x * 59.28637943))))
    g = 0.09140261 + x * (2.19418839 + x * (4.84296658 + x * (-14.18503333 + x * (4.27729857 + x * 2.82956604))))
    b = 0.10667330 + x * (12.64194608 + x * (-60.58204836 + x * (110.36276771 + x * (-89.90310912 + x * 27.34824973))))
    return (np.stack([r, g, b], -1).clip(0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)


def _display_2dthin_map(height_al: int, pitch: int, variant: str = "liverpool") -> np.ndarray:
    """Precompute linear (y, x) -> tiled uint32 element index for PS4 Liverpool kTileModeDisplay_2dThin (32 bpp).

    Liverpool (Base PS4, 8 pipes P8_32x32_8x16, 16 banks, bw=1, bh=1, aspect=2):
      - Micro-tile: 8x8 pixels (256 B), ADDR_DISPLAYABLE 32 bpp: bits = (x0, x1, y0, x2, y1, y2)
      - Macro-tile: 128x64 pixels (16x8 micro-tiles = 128 micro-tiles = 32 KiB)
      - Pipe (3 bits) + Bank (4 bits) = 7-bit bijection over every 128x64 macro-tile.
    """
    if pitch % 128 != 0 or height_al % 64 != 0:
        raise ValueError(f"kTileModeDisplay_2dThin requires pitch%128==0 and height_al%64==0 (got {pitch}x{height_al})")
    y = np.arange(height_al, dtype=np.int32)[:, None]
    x = np.arange(pitch, dtype=np.int32)[None, :]

    elem = (
        (x & 1)
        | (x & 2)
        | ((y & 1) << 2)
        | ((x & 4) << 1)
        | ((y & 2) << 3)
        | ((y & 4) << 3)
    )

    if variant == "liverpool_b":
        p0 = ((y >> 3) & 1) ^ ((x >> 4) & 1) ^ ((x >> 5) & 1)
        p1 = ((x >> 3) & 1) ^ ((y >> 4) & 1)
        p2 = ((x >> 4) & 1) ^ ((y >> 5) & 1)
    else:
        p0 = ((y >> 3) & 1) ^ ((x >> 4) & 1) ^ ((x >> 5) & 1)
        p1 = ((x >> 3) & 1) ^ ((y >> 5) & 1)
        p2 = ((x >> 5) & 1) ^ ((y >> 4) & 1)
    pipe = p0 | (p1 << 1) | (p2 << 2)

    xb = x >> 6
    yb = y >> 3
    b0 = ((yb >> 2) & 1) ^ (xb & 1)
    b1 = ((yb >> 1) & 1) ^ ((yb >> 2) & 1) ^ ((xb >> 1) & 1)
    b2 = (yb & 1) ^ ((xb >> 2) & 1)
    b3 = xb & 1
    bank = b0 | (b1 << 1) | (b2 << 2) | (b3 << 3)

    mt_pitch = pitch >> 7
    mt_idx = (y >> 6) * mt_pitch + (x >> 7)
    return (mt_idx << 13) | (bank << 9) | (pipe << 6) | elem


def detile_u32(raw_bytes: bytes, width: int, height: int, pitch: int, tiling_mode: int, tile_idx: int,
               variant: str = "liverpool") -> np.ndarray:
    """De-tile a 32-bpp surface into a linear (height, width) uint32 array."""
    is_linear = (tiling_mode == 1) or (tile_idx == 8)
    u32 = np.frombuffer(raw_bytes, dtype="<u4")
    if is_linear:
        need = height * pitch
        if u32.size < need:
            raise ValueError(f"linear surface too small: {len(raw_bytes)} < {need * 4}")
        return u32[:need].reshape(height, pitch)[:, :width].copy()
    if tile_idx == 10 or tiling_mode == 0:
        h_al = (height + 63) & ~63
        need = h_al * pitch
        if u32.size < need:
            raise ValueError(f"tiled surface too small: {len(raw_bytes)} < {need * 4}")
        idx = _display_2dthin_map(h_al, pitch, variant=variant)
        return u32[idx][:height, :width].copy()
    raise ValueError(f"unsupported tiling_mode={tiling_mode} tile_idx={tile_idx}")


def tile_u32(linear_u32: np.ndarray, pitch: int, tiling_mode: int, tile_idx: int,
             variant: str = "liverpool") -> bytes:
    """Inverse of detile_u32 (used by synthetic host tests)."""
    h, w = linear_u32.shape
    is_linear = (tiling_mode == 1) or (tile_idx == 8)
    if is_linear:
        out = np.zeros((h, pitch), dtype="<u4")
        out[:, :w] = linear_u32
        return out.tobytes()
    if tile_idx == 10 or tiling_mode == 0:
        h_al = (h + 63) & ~63
        padded = np.zeros((h_al, pitch), dtype="<u4")
        padded[:h, :w] = linear_u32
        idx = _display_2dthin_map(h_al, pitch, variant=variant)
        tiled = np.empty(h_al * pitch, dtype="<u4")
        tiled[idx] = padded
        return tiled.tobytes()
    raise ValueError(f"unsupported tiling_mode={tiling_mode} tile_idx={tile_idx}")


def decode_pixels_float(u32: np.ndarray, fmt: int, dfmt: int = 0, swap_rb: bool = False) -> np.ndarray:
    """Decode linear (H, W) uint32 scanout pixels to float32 RGB in [0, 1].

    PS4 VideoOut formats:
      0x80002200 (A8B8G8R8_SRGB, dfmt=10): byte0=R, byte1=G, byte2=B, byte3=A
      0x80000000 (A8R8G8B8_SRGB, dfmt=10): byte0=B, byte1=G, byte2=R, byte3=A
      0x88000000 (A2R10G10B10_SRGB, dfmt=9): [9:0]=B, [19:10]=G, [29:20]=R, [31:30]=A
      0x88002200 (A2B10G10R10_SRGB, dfmt=9): [9:0]=R, [19:10]=G, [29:20]=B, [31:30]=A
    """
    fam = (fmt >> 24) & 0xFF
    is_10bit = (fam == 0x88) or (dfmt == 9 and fam != 0x80)
    if is_10bit:
        c0 = (u32 & 0x3FF).astype(np.float32) * (1.0 / 1023.0)
        c1 = ((u32 >> 10) & 0x3FF).astype(np.float32) * (1.0 / 1023.0)
        c2 = ((u32 >> 20) & 0x3FF).astype(np.float32) * (1.0 / 1023.0)
    else:
        c0 = (u32 & 0xFF).astype(np.float32) * (1.0 / 255.0)
        c1 = ((u32 >> 8) & 0xFF).astype(np.float32) * (1.0 / 255.0)
        c2 = ((u32 >> 16) & 0xFF).astype(np.float32) * (1.0 / 255.0)
    rgb_order = (fmt & 0xFFFF) == 0x2200
    if swap_rb:
        rgb_order = not rgb_order
    return np.stack([c0, c1, c2] if rgb_order else [c2, c1, c0], axis=-1)


def decode_ycocg420_float(raw_bytes: bytes, width: int, height: int) -> np.ndarray:
    """Decode pc-lite Y (WxH u8) + CoCg (W/2 x H/2 x 2 u8) history into float32 RGB in [0, 1]."""
    y_sz = width * height
    cw, ch = width // 2, height // 2
    c_sz = cw * ch * 2
    if len(raw_bytes) < y_sz + c_sz:
        raise ValueError(f"ycocg420 surface too small: {len(raw_bytes)} < {y_sz + c_sz}")
    y = np.frombuffer(raw_bytes, dtype=np.uint8, count=y_sz).reshape(height, width).astype(np.float32) / 255.0
    cc = np.frombuffer(raw_bytes, dtype=np.uint8, count=c_sz, offset=y_sz).reshape(ch, cw, 2).astype(np.float32)
    co = np.repeat(np.repeat((cc[..., 0] - 128.0) / 255.0, 2, axis=0), 2, axis=1)
    cg = np.repeat(np.repeat((cc[..., 1] - 128.0) / 255.0, 2, axis=0), 2, axis=1)
    t = y - cg
    r = np.clip(t + co, 0.0, 1.0)
    g = np.clip(y + cg, 0.0, 1.0)
    b = np.clip(t - co, 0.0, 1.0)
    return np.stack([r, g, b], axis=-1)


def decode_bench_rgba16le_float(raw_bytes: bytes, width: int, height: int, fmt: int, swap_rb: bool = False) -> np.ndarray:
    """Decode bench capture rgba16le plane (H x W x 4 uint16) to float32 RGB in [0, 1]."""
    a = np.frombuffer(raw_bytes, dtype="<u2").reshape(height, width, 4)[..., :3].astype(np.float32) * (1.0 / 65535.0)
    rgb_order = (fmt & 0xFFFF) == 0x2200
    if swap_rb:
        rgb_order = not rgb_order
    return a if rgb_order else a[..., ::-1]


def to_u8(rgb: np.ndarray) -> np.ndarray:
    return (np.clip(rgb, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)


def resize_float_rgb(rgb: np.ndarray, width: int, height: int) -> np.ndarray:
    if rgb.shape[0] == height and rgb.shape[1] == width:
        return rgb
    im = Image.fromarray(to_u8(rgb), mode="RGB").resize((width, height), Image.Resampling.BILINEAR)
    return np.asarray(im, dtype=np.float32) / 255.0


def load_shot_plane(meta: dict, part: str, path: Path, swap_rb: bool = False, variant: str = "liverpool") -> np.ndarray:
    raw = path.read_bytes()
    if meta.get("encoding") == "rgba16le":
        return decode_bench_rgba16le_float(raw, int(meta["width"]), int(meta["height"]), int(meta["format"]), swap_rb=swap_rb)
    p = meta["planes"][part]
    if p.get("layout") == "ycocg420":
        return decode_ycocg420_float(raw, int(p["width"]), int(p["height"]))
    u32 = detile_u32(raw, int(p["width"]), int(p["height"]), int(p["pitch"]),
                     int(p["tiling_mode"]), int(p["tile_idx"]), variant=variant)
    return decode_pixels_float(u32, int(meta["format"]), int(meta.get("dfmt", 0)), swap_rb=swap_rb)


def make_strip(a: np.ndarray, g: np.ndarray, b: np.ndarray, scale: float = 1.0) -> np.ndarray:
    h, w, _ = b.shape
    a_r = resize_float_rgb(a, w, h)
    g_r = resize_float_rgb(g, w, h)
    div = np.zeros((h, 2, 3), dtype=np.uint8)
    strip = np.concatenate([to_u8(a_r), div, to_u8(g_r), div, to_u8(b)], axis=1)
    if scale != 1.0:
        nh = max(1, int(round(strip.shape[0] * scale)))
        nw = max(1, int(round(strip.shape[1] * scale)))
        strip = np.asarray(Image.fromarray(strip, mode="RGB").resize((nw, nh), Image.Resampling.BILINEAR))
    return strip


def make_heatmap(a: np.ndarray, g: np.ndarray, b: np.ndarray, heat_max: float = 0.25) -> tuple:
    """Compute |G - (A + B) / 2| heat map (uint8 RGB) and error statistics dict (in /255 units)."""
    h, w, _ = b.shape
    a_r = resize_float_rgb(a, w, h)
    g_r = resize_float_rgb(g, w, h)
    mid_avg = 0.5 * (a_r + b)
    diff = np.abs(g_r - mid_avg).mean(axis=-1)
    stats = {
        "mean_255": float(diff.mean() * 255.0),
        "p95_255": float(np.percentile(diff, 95) * 255.0),
        "p99_255": float(np.percentile(diff, 99) * 255.0),
        "max_255": float(diff.max() * 255.0),
    }
    heat = turbo(diff / max(heat_max, 1e-6))
    return heat, stats


def convert_triple(json_path: Path, out_dir: Path, strip_scale: float = 1.0, heat_max: float = 0.25,
                   swap_rb: bool = False, variant: str = "liverpool") -> dict:
    meta = json.loads(json_path.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = json_path.stem
    is_bench = meta.get("encoding") == "rgba16le"
    if is_bench:
        paths = {"a": json_path.with_name(f"{stem}_a.rgba"),
                 "g": json_path.with_name(f"{stem}_mid.rgba"),
                 "b": json_path.with_name(f"{stem}_b.rgba")}
    else:
        paths = {part: json_path.with_name(f"{stem}-{part}.raw") for part in ("a", "g", "b")}
    imgs = {part: load_shot_plane(meta, part, paths[part], swap_rb=swap_rb, variant=variant) for part in ("a", "g", "b")}

    written = {}
    for part in ("a", "g", "b"):
        p = out_dir / f"{stem}-{part}.png"
        Image.fromarray(to_u8(imgs[part]), mode="RGB").save(p)
        written[part] = str(p)

    strip = make_strip(imgs["a"], imgs["g"], imgs["b"], scale=strip_scale)
    sp = out_dir / f"{stem}-strip.png"
    Image.fromarray(strip, mode="RGB").save(sp)
    written["strip"] = str(sp)

    heat, stats = make_heatmap(imgs["a"], imgs["g"], imgs["b"], heat_max=heat_max)
    hp = out_dir / f"{stem}-heat.png"
    Image.fromarray(heat, mode="RGB").save(hp)
    written["heat"] = str(hp)

    return {"stem": stem, "meta": meta, "stats": stats, "written": written, "imgs": imgs}


def convert_path(target: Path, out_dir: Path = None, strip_scale: float = 1.0, heat_max: float = 0.25,
                 swap_rb: bool = False, variant: str = "liverpool") -> list:
    if target.is_file():
        jsons = [target]
        out = out_dir or target.parent / "png"
    else:
        jsons = sorted(target.glob("shot-*.json"))
        if not jsons:
            jsons = sorted(target.glob("bench_[0-9][0-9][0-9][0-9].json"))
        out = out_dir or target / "png"
    if not jsons:
        raise FileNotFoundError(f"no shot-*.json or bench_*.json found in {target}")

    results = []
    for jp in jsons:
        r = convert_triple(jp, out, strip_scale=strip_scale, heat_max=heat_max, swap_rb=swap_rb, variant=variant)
        st = r["stats"]
        m = r["meta"]
        print(f"{r['stem']}: pass={m.get('out_pass', 'bench')} tier={m.get('gov_tier', '-')} "
              f"pc={m.get('pcmode', '-')} mv={m.get('mvmode', '-')} sh={m.get('shadow', '-')} "
              f"|G-(A+B)/2| mean={st['mean_255']:.2f} p95={st['p95_255']:.2f} p99={st['p99_255']:.2f} max={st['max_255']:.1f}/255")
        results.append(r)

    # Automatic detile self-check: if B[i-1] was tiled and A[i] was linear (history), they must match pixel-for-pixel.
    for i in range(1, len(results)):
        prev_m, cur_m = results[i - 1]["meta"], results[i]["meta"]
        if (prev_m.get("planes") and cur_m.get("planes")
                and cur_m.get("seq") == prev_m.get("seq", -2) + 1
                and cur_m.get("cold", 1) == 0
                and prev_m["planes"]["b"].get("tile_idx") == 10
                and cur_m["planes"]["a"].get("tile_idx") == 8
                and cur_m["planes"]["a"].get("layout") == "rgba"):
            diff = np.abs(results[i - 1]["imgs"]["b"] - results[i]["imgs"]["a"])
            mae = float(diff.mean() * 255.0)
            mx = float(diff.max() * 255.0)
            verdict = "EXACT MATCH" if mx <= 1.0 else "MISMATCH (check tiling/pipe/bank)"
            print(f"DETILE-CHECK {results[i - 1]['stem']}-b (tiled) vs {results[i]['stem']}-a (linear): "
                  f"MAE={mae:.4f} max={mx:.2f}/255 -> {verdict}")

    summary = [{k: v for k, v in r.items() if k != "imgs"} for r in results]
    (out / "shot_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", type=Path, help="directory with shot-*.json or a single json file")
    ap.add_argument("--out", type=Path, default=None, help="output PNG directory (default: <target>/png)")
    ap.add_argument("--strip-scale", type=float, default=1.0, help="scale factor for 3-up strip (default 1.0)")
    ap.add_argument("--heat-max", type=float, default=0.25, help="full-scale diff for heatmap (default 0.25 = 64/255)")
    ap.add_argument("--swap-rb", action="store_true", help="invert R/B channel order")
    ap.add_argument("--tile-variant", default="liverpool", choices=("liverpool", "liverpool_b"),
                    help="Liverpool P8 pipe variant (default: liverpool)")
    a = ap.parse_args()
    convert_path(a.target, out_dir=a.out, strip_scale=a.strip_scale, heat_max=a.heat_max,
                 swap_rb=a.swap_rb, variant=a.tile_variant)
    return 0


if __name__ == "__main__":
    sys.exit(main())
