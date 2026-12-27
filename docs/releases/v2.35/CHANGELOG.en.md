[Русский](CHANGELOG.ru.md)

# VCFG v2.35

### What's Improved
- **Cleaner Frame Borders:** Replaced the sharp 1-pixel cutoff at the screen edges with a smooth 8-pixel transition, removing visible border seams when panning the camera or running forward (`CUSA08519`, `CUSA05571`, `CUSA10249`, `CUSA13323`).
- **Fixed v2.34 Background Bleed Regression:** Moving characters and objects no longer pull or smear onto newly uncovered textured backgrounds (ground, grass, foliage) behind them, while keeping subtitles, crosshairs, and HUD elements crisp (`CUSA08519`, `CUSA05571`).
- **Less Character Contour Flickering on Sky & Clouds:** Stabilized the boundary around the character's head, hair, hands, and weapons when rotating the camera against clouds or smooth sky, cutting visible contour flickering by **~70%** on console (`CUSA08519`, `CUSA05571`, `CUSA10249`, `CUSA13323`).

### Verification in Brief
- **45 console test triplets (`CUSA08519`, `CUSA05571`, `CUSA00557`):** **0 regressions** (border quality improved in `45 / 45` captures; average gain `+0.06 dB` in motion areas, up to `+0.47 dB` on `CUSA08519`, and `+15.59 dB` on trailing-edge disocclusion tests).
- **27 additional Full HD scenes with fine repeating textures (`CUSA00557`):** **0 regressions** (`+1.20 dB` gain in affected areas, `0` degraded spots).
- **106 real console boot & memory traces:** `106 / 106` passed.

### Known Issues (In Progress for Upcoming Releases)
- **Input Lag:** Console tests and user telemetry confirmed that game motion vectors add **0 ms** of delay; the noticeable latency comes from the display presentation queue holding up to 4 frames in flight (`~68–80 ms` at `60 Hz`). Reducing queue depth safely without frame drops is in progress for `v2.36+`.
- **Residual Contour Flicker:** About **1/3 (~30%)** of contour flickering remains under fast cloud cross-motion and will be addressed in future updates.
- **Out of memory in some games:** in some titles the game can run out of video memory with frame generation on and crash in heavy scenes or after a level load (for example `CUSA39420`, `CUSA10213`, `CUSA02962`, `CUSA04841`). v2.35 does not change memory handling; a fix is planned for v2.36. If a game crashes, please send the log from the VCFG app.
- **`CUSA10249` on PS4 Pro:** the v2.34 sound fix can crash the game at startup or switch frame generation off on PS4 Pro. Base PS4 / Slim are not affected. If this happens on a Pro, turn frame generation off for this title in the VCFG app; a Pro-specific fix is planned for v2.36.

### How to Update
- Install `VCFG_v2.35.pkg` over your existing installation and open the VCFG app once — the launcher will automatically update the plugins.
