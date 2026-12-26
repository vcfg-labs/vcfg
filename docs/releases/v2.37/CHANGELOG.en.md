[Русский](CHANGELOG.ru.md)

# VCFG v2.37

A big update: a new frame-generation engine next to the classic 2.36 one, Force FG for native 60 FPS games, automatic recovery after out-of-memory crashes, and in-app plugin updates.

### Modes
- **Two engines: NEW and CLASSIC.** AUTO picks one for each game. You can choose it yourself in the launcher with `FG PATH`: AUTO / NEW / CLASSIC. CLASSIC is the 2.36 engine.
- **Force FG** (menu row, shown when FG is on). Native 60 FPS games usually stay without generation. Force FG keeps it on: the game runs at 30 and FG makes 60. It is set per game, and the safety checks can still turn FG off.

### Image quality
- The new engine can use the game's own motion vectors. They are checked before a generated frame is shown, so there are fewer broken generated frames (CUSA18723, CUSA13323).

### Stability
- **Recovery after out-of-memory crashes**, on by default. After such a crash the next launch uses a lighter memory mode. If the game crashes again, FG is turned off for it and retried later. To disable: put `0` on the first line of `/data/bb_probe/oom_adapt`.
- Optional, off by default: an empty file `/data/bb_probe/valve_flex` lets FG start on some base PS4 games that are just short of memory. It has had little testing on real consoles.

### Titles
- On a base PS4 / Slim, AUTO uses CLASSIC for CUSA18723 / CUSA18742 / CUSA28863, CUSA08519 / CUSA03041 / CUSA08532 / CUSA08568, CUSA17419 / CUSA17416 / CUSA18007, CUSA16490 and CUSA16596. You can still choose NEW in `FG PATH`.
- CUSA04865 on PS4 Pro: fixed a GPU fault; false GPU-load triggers no longer turn FG off.
- CUSA11454 on PS4 Pro (1440p): FG starts on the first launch.
- CUSA13801 on PS4 Pro: starts in CLASSIC.
- CUSA07820: the audio fix is off by default because it crashed the game at start.
- CUSA08519: an invalid frame-rate call from the game is ignored instead of crashing it.

### Launcher
- **Plugin updates from the launcher.** It checks for a new version when opened and installs nothing without your confirmation. The previous version can be restored on the `06 BETA` page. This update channel also carries beta versions: if you want stable releases only, decline them or set AUTO-CHECK to NEVER on that page.
- **VCFG ID** in the header: an anonymous number to include in a problem report.
- Manual reports are filed under the game you started last. Reports remove private lines and hide IP addresses.
- With auto-send on, the launcher can send one size-limited log bundle for a problem game on request.

### Known issues
- CUSA28561, CUSA24705: crashes were reported. If the game crashes, turn FG off for it.
- CUSA05532: crash in the render thread, under investigation.
- CUSA03745: FG is not possible, 3360x1890 is not supported.
- CUSA10237, CUSA19035, CUSA20133, CUSA15090, CUSA18097, CUSA12771: FG stays off, no free video memory.
- On a base PS4, FG itself uses the GPU and can lower the base frame rate in heavy scenes.
- Keep only one VCFG plugin, and do not combine it with other frame-rate or scaler plugins.

### Upgrade
- Install `VCFG_v2.37.pkg`, start VCFG from the home screen, then fully restart the game.

SHA-256 `VCFG_v2.37.pkg`: `176d615152219556cea04c73a956edc78ded42d827c629f0f9c8c8b8af6ce506`
