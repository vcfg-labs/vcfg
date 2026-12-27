# VCFG v2.37 — new engine next to CLASSIC, Force FG, recovery after out-of-memory crashes, plugin updates from the launcher

A big update: a new frame-generation engine next to the classic 2.36 one, Force FG for native 60 FPS games, automatic recovery after out-of-memory crashes, and in-app plugin updates.

### Modes
- **Two engines: NEW and CLASSIC.** `FG PATH` in the launcher: AUTO (picks per game) / NEW / CLASSIC (the 2.36 engine).
- **Force FG** (menu row, shown when FG is on): keeps generation on for native 60 FPS games (game runs at 30, FG makes 60). Per game; safety checks can still turn FG off.

### Image quality
- The new engine can use the game's own motion vectors, checked before a generated frame is shown: fewer broken frames (CUSA18723, CUSA13323).

### Stability
- **Out-of-memory recovery**, on by default: the next launch uses a lighter memory mode. If it crashes again, FG is turned off for that game and retried later. To disable, put `0` on the first line of `/data/bb_probe/oom_adapt`.
- Optional, off by default: an empty file `/data/bb_probe/valve_flex` lets FG start on some base PS4 games just short of memory. Little real-console testing.

### Titles
- Base PS4 / Slim, AUTO uses CLASSIC for CUSA18723 / CUSA18742 / CUSA28863, CUSA08519 / CUSA03041 / CUSA08532 / CUSA08568, CUSA17419 / CUSA17416 / CUSA18007, CUSA16490, CUSA16596. NEW is still selectable.
- CUSA04865 (Pro): GPU fault fixed; false GPU-load triggers no longer turn FG off.
- CUSA11454 (Pro, 1440p): FG starts on first launch.
- CUSA13801 (Pro): starts in CLASSIC.
- CUSA07820: audio fix off by default, it crashed the game at start.
- CUSA08519: an invalid frame-rate call from the game is ignored instead of crashing.

### Launcher
- **Plugin updates:** checked on open, nothing installed without confirmation; previous version restorable on `06 BETA`. This channel also carries betas: for stable only, decline them or set AUTO-CHECK to NEVER there.
- **VCFG ID** in the header: anonymous number to include in a problem report.
- Manual reports are filed under the last started game, with private lines removed and IP addresses hidden.
- With auto-send on, the launcher can send one size-limited log bundle for a problem game on request.

### Known issues
- CUSA28561, CUSA24705: crashes reported. If the game crashes, turn FG off for it.
- CUSA05532: render-thread crash, under investigation.
- CUSA03745: FG not possible (3360x1890 unsupported).
- CUSA10237, CUSA19035, CUSA20133, CUSA15090, CUSA18097, CUSA12771: FG stays off, no free video memory.
- Base PS4: FG uses the GPU and can lower the base frame rate in heavy scenes.
- Keep only one VCFG plugin; do not combine it with other frame-rate or scaler plugins.

### Upgrade
Install `VCFG_v2.37.pkg`, start VCFG from the home screen, then fully restart the game.

SHA-256 `VCFG_v2.37.pkg`: `{{PKG_SHA256}}`

### Contributors

No new pull request code in this release. It builds on the work of [@cicerolp](https://github.com/cicerolp) that shipped in [v2.36](https://github.com/vcfg-labs/vcfg/releases/tag/v2.36).
