[Русский](CHANGELOG.ru.md)

# VCFG v2.36

A big update: three distinct frame-generation modes, image-quality fixes, many title fixes and a lot of contributions from @cicerolp.

### Modes
- **Quality / Fast / Sharp are now really different.**
  - **Fast** = lower input lag: a shallower present queue and timer pacing (on a 3-buffer title the estimated latency drops from ~76 ms to ~45 ms in trace replays), and it holds 60 Hz output below 30 FPS. Not used for the CUSA01439 family. Opt out per game with an empty file `/data/bb_probe/no_pace_timer_<TITLE>`.
  - **Sharp** = clearly sharper: stronger sharpening profile (sharpness slider + 35, or 50 when the slider is 0), applied to the real frame before generation so static areas stay stable.
  - **Quality** is unchanged.

### Image quality
- Less "rebuilding" shimmer on buildings, windows, poles and fences at high speed: the motion search no longer jumps between neighbouring periods of repeating textures as often (CUSA00411: flicker on buildings −4…8 %, false splits −43 %). Reduced, not gone.
- Smaller hole around a character's head on a bright sky (CUSA08519). Smaller, not gone.
- Thin objects (trees, poles, wires) flicker less during fast pans.
- Fast second-layer contours warp correctly again; screen-edge warp seam smoothed.
- 3200x1800 and non-16:9 frames in the warp pass.

### Performance
- Static-pixel skips, cheaper accumulation and faster motion passes (bit-identical on test dumps).
- Optional, off by default: CPU-reduction options; `shallow_queue` and below-30 mode can also be enabled in Quality/Sharp.
- FG Fast rotates generated-frame buffers in least-recently-flipped order.

### Titles
- CUSA04529 family (CUSA00341, CUSA00917, CUSA07820, CUSA10249) on base PS4 / Slim: no more missing sound.
- CUSA36848 added to the CUSA36842 family.
- CUSA02299: boots with frame generation, no flicker, 10-bit frames keep their low bits.
- CUSA18723 / CUSA18742 / CUSA28863: second generated-frame buffer in FG Fast.
- Crash and memory fixes: CUSA06782, CUSA13323 Pro, CUSA02636, CUSA44372, CUSA10454, CUSA01967, CUSA12555, CUSA26967, CUSA31580, CUSA07408, CUSA00552, CUSA32836, CUSA34386, CUSA16734, CUSA24653, CUSA18534, CUSA07820, CUSA44732, CUSA00411 (third-party mod menu zeroing the SetFlipRate stub).
- Frame pacing follows the measured refresh period.

### Launcher and menus
- Menus and the launcher show only what applies and what each option is doing now (ACTIVE / READY / INERT / LIMITED).
- Crash & Log Advisor: fewer false verdicts.
- Linux/macOS Docker build in `tools/docker-build`.

### Known issues
- CUSA10237 is not supported yet (it runs at 60 FPS natively and crashes with VCFG on base PS4): turn VCFG off for it in the launcher.
- Running several VCFG .prx at once or together with other frame-rate / scaler plugins causes crashes — keep one VCFG plugin.

### Upgrade
- Install `VCFG_v2.36.pkg`. Old `config-<TITLE>.ini` files keep working; per-game `adapt-*` files are reset on the first run.

SHA-256 `VCFG_v2.36.pkg`: `3bc58acd83a41378d8f9f5d803894aed448e443de990ceff9391640cb42b1f0c`
