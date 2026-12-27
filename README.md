# VCFG

**Current release: [v2.36](https://github.com/vcfg-labs/vcfg/releases/tag/v2.36) (1 November 2026).** For install and update details, use the release notes for the PKG you actually installed.

VCFG (vibe coded frame generator): optical-flow frame generation for games on PS4 consoles running the
GoldHEN homebrew enabler, as a GoldHEN plugin. The plugin hooks the game's frame
submission, builds a motion field between the previous and the current game frame on the GPU, synthesises an
in-between image and presents it before the real frame: a 30 fps game is shown at 60 Hz.

**Status: experimental.** Compatibility depends on the CUSA ID, game update, console model and output mode.
See [compatibility and known issues](docs/COMPATIBILITY.md) before enabling FG for a title.

## New in 2.38-beta1 (test version)

- **120 Hz output.** On a display that takes 1920x1080 at 120 Hz, VCFG shows a game of 30 to 60 fps with one, two or three generated frames per real one (x2, x3, x4, or Auto). 60 Hz works as before.
- **A neural path (L3) is the standard** where it can run. Everywhere else the game runs the 2.37 engine by itself, and the menu says so.
- **Render scale:** Quality, Balanced, Performance, Ultra Perf. The game draws a smaller picture and VCFG makes the full size, so the GPU has room for more real frames.
- **Unlock FPS and FPS lock.** A game that limits itself to 30 can run free, with frame generation or without it. The lock goes in steps of 5.
- **Generation stays on** while the game makes at least 25 real frames with it, unless the game alone would show more. Before, a few lost frames were enough to switch it off.
- **Fewer restarts:** frame generation can be switched on from the menu in the running game once it has worked in that title.
- A freeze is fixed: our menu input shared a CPU core with the game's own and could stop both.

About 120 Hz: this is a PS4 on its normal system software, no Linux and no PS VR. Just HDMI into a monitor, and the game runs at 1080p 120 Hz. As far as we know, nobody has shown this before. The game still draws its own 30 to 60 frames, VCFG adds the rest. If you have seen it done earlier, tell us and we will correct this.

Not finished: x3 and x4 do not fit into every title's memory; a new Render scale needs a restart in most games; in the first start of a title the first fast turn can show a double image; on a PS4 Pro 4K with the neural path is untested.

Thanks to **pavivin** for the PS4 Pro tests and for the fixes in the frame queue, the 60 and 120 Hz pacing and the Linux build.

## New in v2.36

- **Quality** keeps the existing quality path. **Fast** reduces the present queue and uses timer pacing for lower latency; **Sharp** applies stronger sharpening to the real frame before generation.
- Reduced repeating-texture shimmer and thin-object flicker, improved contour and screen-edge warping, and support for 3200×1800 and non-16:9 frames in the warp pass.
- Audio, memory and crash fixes for multiple CUSA families; menus show effective option states (ACTIVE / READY / INERT / LIMITED).
- Linux/macOS builds via [Docker](tools/docker-build/README.md).

Install **VCFG_v2.36.pkg** from [the release](https://github.com/vcfg-labs/vcfg/releases/tag/v2.36).
Existing `config-<TITLE>.ini` settings remain valid; per-title `adapt-*` data resets on first run.
Keep only one VCFG plugin active. Disable VCFG for **CUSA10237**, **CUSA19035**, **CUSA20133**, **CUSA15090**, **CUSA18097** and **CUSA12771**, which are currently unsupported (the launcher keeps them off; they do not have enough display memory for frame generation: the DirectMemory pool is full at plugin load).
See the release notes for the full change list and limitations.

Русское описание: [README_RU.md](README_RU.md).

*Independent hobby project. Not affiliated with, endorsed or sponsored by Sony Interactive Entertainment or any game
publisher. "PS4" is a trademark of its owner and is used here only to say which hardware the code runs on. Games are
referred to by their title IDs. No game code or assets are included.*

## How it works

1. **Observe and admit.** Inspect game buffers, pixel format, command submissions and available DirectMemory before enabling generation.
2. **Generate.** GPU motion estimation and warping synthesize an intermediate image from consecutive game frames. Memory and presentation paths depend on the engine and title profile.
3. **Present.** Quality, Fast and Sharp choose different pacing or sharpening behavior. When a runtime safety gate rejects a frame, it falls back to native presentation.

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Layout

| Path | What |
|---|---|
| `launcher/` | the VCFG app (PKG): game cards with console titles and icons, per-game settings, plugin install |
| `plugin/` | new engine (A20/A22 runtime) for CUSA07439: `source/a20_copy_impl.h`, shaders in `shaders/` |
| `classic/` | classic engine (v1.16 line) for the other titles and EXPERIMENTAL games; `classic/build.sh` |
| `overlay/` | in-game menu and FPS counter: CPU renderer (`vov.c`, baked fonts), compositor `osd8.ll`, PC preview |
| `discovery/` | passive plugin: logs how any game presents frames (no GPU commands, no allocations) |
| `tools/` | `console.py` (FTP install / logs with backups), `analyze.py`, `elf_arrays.py` |

## Build

Requirements: Windows PowerShell, Git Bash, [OpenOrbis toolchain](https://github.com/OpenOrbis/OpenOrbis-PS4-Toolchain),
GoldHEN Plugins SDK, LLVM (clang, ld.lld), Python 3 (Pillow for `overlay/bake_fonts.py`), an LLVM `llc` with the
AMDGPU target for shaders.

```powershell
copy config.example.json config.json                                   # paths and console IP
powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1          # new engine -> build/vcfg/vcfg.prx
powershell -NoProfile -ExecutionPolicy Bypass -File classic/build.ps1  # classic engine -> build/classic/vcfg_classic.prx
powershell -NoProfile -ExecutionPolicy Bypass -File launcher/build_pkg.ps1 -Version 2.36   # -> build/launcher/VCFG_v2.36.pkg
python -I overlay/preview.py build/preview/vov                         # overlay preview PNGs (after building the DLL, see the script)
```

The new engine keeps generated shader arrays in `plugin/source/*.h`; after changing IR in `plugin/shaders`,
regenerate the arrays (`plugin/build_shader.py`) and replace only that shader's block. The classic engine
regenerates `classic/source/shaders.h` on every build.

## Install

1. Download `VCFG_vX.pkg` from [Releases](https://github.com/vcfg-labs/vcfg/releases) and install it with the
   GoldHEN Package Installer (e.g. from `/data/pkg`).
2. Enable **GoldHEN → Settings → Plugins**. Start **VCFG** from the home screen. On start it copies the plugins to
   `/data/GoldHEN/plugins/`, backs up `plugins.ini` and maps eligible games (your other plugins are kept).
3. Pick a game (cross toggles FG, triangle opens its settings, square launches it). Other games appear as
   EXPERIMENTAL and are off until you switch them on.
4. Start the game, wait ~20 s, hold **L3+R3 for 3 s** for the in-game menu (the buttons can be changed in the app: OVERLAY tab, "Menu hotkey"; takes effect at the next game start). What you change is saved for that game when you close the menu, or 3 s after the last change; triangle saves at once. The menu is there with FG off too: switched on again, FG comes with the next start of the game. Rows that need a new start offer it: Cross applies the row and asks first, because progress the game has not saved is lost; Cross again within 8 seconds restarts the game, Circle leaves it for later. While the menu is on the screen the game does not see your buttons; where that is not possible, the last line of the menu says so.
   Rows that cannot act under the other settings are hidden (Below 30 FPS needs Quality or Sharp, in the app too). An
   option that can be inert shows what it does now (ACTIVE, READY, INERT or LIMITED) and the header gives the reason of
   the selected row; `probe.log` gets an `options effective:` line at start, at each change and when a state changes.
   **Force FG** (shown only with FG on; `force_fg = 0|1` in `/data/bb_probe/config-<TITLE>.ini`, default 0) keeps
   frame generation on in a game that runs a stable native 60. On a 60 Hz output the game is paced to 30 (a lower
   FPS lock stays) and FG generates up to 60; at 120 Hz the game keeps its own rate (60 + 60). The FG row then says `forced on 60 fps game` and `probe.log` gets one
   `FORCEFG: native 60 seen ..., FG kept on (force_fg=1)` line. Safety exits still win (no FG buffers, low memory,
   crash counter, the GPU budget governor). The app keeps the key when it saves the game's settings.
   **Experimental keys** (no menu row, default 0 = off; set `key = 1` by hand in
   `/data/bb_probe/config-<TITLE>.ini`). A beta build turns all three on by default; `key = 0` in that file still
   turns one off. If a game crashes or freezes with them on, just restart it: VCFG turns them off for that game by
   itself (see **Beta builds** below), nothing to switch off in the menu. `probe.log`: `beta defaults ini:` line.
   - `post_budget`: while real frames come late in FG Quality, Enhance AA and Sharpness step down by themselves and
     come back when the lateness stops (`post budget:` lines in `probe.log`). Never in canvas mode.
   - `late_tail`: in FG modes on 2-buffer games, the history copy (and, with Sharpness / Enhance AA on both frames,
     the real frame's half of them) moves from the generated frame's GPU work into the real frame's own flip, so the
     generated frame flips earlier (`late tail:` line in `probe.log`, `real dcb` / `fb` on the `TAIL` line).
   - `fade_hi`: a frame whose overall brightness changes by more than 8 % is blended as a fade even while the camera
     moves (a dark fade with noisy motion vectors is no longer warped with them). `fade_hi:` line in `probe.log`,
     `fade_hi frames` on the `FRAMES` lines.
   The app keeps these keys (`= 1` and `= 0`) and `force_fg` when it saves the game's settings.
5. **Overlay only / sharpen only** (with FG off): in the app, **03 OVERLAY → With FG off** switches between
   `NO PLUGIN` (default, the game runs without VCFG), `SHARPEN` (below) and `OVERLAY ONLY` (`overlay_only = 0|1` in
   `vcfg_launcher.ini`, default 0). With `OVERLAY ONLY`, a game whose FG is off and whose overlay is on keeps the
   classic plugin mapped (also for new-engine games); the app writes `overlay_only = 1` to
   `/data/bb_probe/config-<TITLE>.ini`. The plugin then sets up no frame generation: no FG buffers, no early memory
   reserve, no flip-rate change. It only draws the counter and the menu (~0.9 MB). FG switched on in the in-game menu
   comes with the next start of the game; the menu offers that restart (Cross, and Cross again). `probe.log` gets an `overlay_only:` line
   at start. The game card shows `OVERLAY ONLY`.
   The third value, `SHARPEN` (`post_only = 1`, default 0), includes `OVERLAY ONLY` and also keeps the plugin for a game
   whose FG is off and whose Sharpness or Anti-aliasing is on: the game's own frame is sharpened in place, with no generated
   frames, no FG buffers and the game's own flip rate. The launcher and the in-game menu show the Sharpness and Anti-aliasing rows only then,
   and the menu changes them live. A frame that cannot be
   sharpened goes out untouched, with one `post_only` line in the log. `/data/bb_probe/post_only` with `0` switches it off for
   every game; a beta start that crashed switches it off for that game.

**Disable / clean reset:** in **04 PLUGIN**, Square twice (**TURN OFF**) and R2 twice (**WIPE ALL**) both remove
VCFG plugin files, VCFG `plugins.ini` entries/backups, and VCFG settings, adaptation and profiles. They keep logs in
`/data/bb_probe/` and leave third-party plugins alone. A red **VCFG IS TURNED OFF** banner remains until you press
Cross (**INSTALL**) in **04 PLUGIN**. Fully restart the game after changing plugin state. Save a report before cleaning
if you need a single file to share.

## Install and test (developers)

```powershell
python -I tools/console.py set CUSA07439 build/vcfg/vcfg.prx
python -I tools/console.py logs
```

## Bug reports

In the app: tab **04 PLUGIN** → triangle (**debug log on**) → start the game and reproduce → back in the app,
circle (**save report**). Attach `vcfg_report.txt` (USB stick, or `/data/vcfg_report.txt` over FTP) to an
[issue](https://github.com/vcfg-labs/vcfg/issues/new?template=bug_report.md). The report holds the app version,
`plugins.ini`, firmware and game versions, settings, plugin files, an automatic summary per game and the plugin logs of
the last two game starts. A small flight recorder (`/data/bb_probe/trace-<TITLE>.txt`: first and last 80 log lines of
each game start) is always on, so even a report saved with the debug log off shows where a game start stopped.

**Beta builds (`-beta` in the version):** a beta turns its test features on by default. If a game crashes or
freezes, just restart the game. VCFG then turns the beta experiments off for that game by itself (`probe.log`:
`BETA EXPERIMENTS OFF after crash #1`) and keeps them off until the next VCFG version. You do not need to turn
anything off in the menu. A freeze counts when the game showed no new frame for 10 seconds before you closed it. A
game that stops during its first seconds counts on the second such start in a row, so one quit at the title screen
does not turn anything off.

## Contributing

The most useful contribution right now is a reproducible current-version report with `vcfg_report.txt`.
See [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md), [docs/ROADMAP.md](docs/ROADMAP.md).

## Rules that keep consoles and saves safe

- Never text-replace inside `shaders.h` / `warp720.h` / `post_cb.h`: regenerate from IR. A global rename once
  corrupted 75 machine words and silently broke motion search.
- Never overwrite a PRX a game may have loaded; always a new file name. No hot unload.
- Never free memory or unregister surfaces before GPU, command and scanout retirement are all proven.

## Configuration keys & HFR/L3 files (`config-<TITLE>.ini`, `/data/bb_probe/`)

- `target_hz` (`60` / `100` / `120`): HDMI output refresh rate target (applied in game only; in the menu it switches by itself when the row has rested for a second, Cross switches at once; `100`/`120` Hz require confirmation within 15 s or revert automatically to `60` Hz).
- `fps_lock` (`20` to `60` in steps of 5): menu row **FPS lock**, the most frames per second the game makes itself. `60` (default) does not hold a 30 or 60 fps game. Frame generation works with every value and its frames come on top. While it runs the game never makes more than the output rate divided by the multiplier (30 at `60` Hz with `x2`, 40 at `120` Hz with `x3`), so that every pair fits the display; the row then says so. Below `60` it also works in a game that runs 60 by itself: at a `60` Hz output such a game gets generated frames then (30 + 30). It never makes a game faster. Values that divide the refresh rate look the most even (`30` and `20` at `60` Hz, also `40` at `120` Hz). Files saved by older versions carry a `30` that nobody had to choose: without the key `lock_rule = 1`, which the menu and the app write now, a `30` is read as `60`. If you want 30, set it once more.
- `fg_mult` (`2` / `3` / `4`): frame generation multiplier (`x2`, `x3`, `x4`). `x3` requires `100`/`120` Hz; `x4` requires `120` Hz. `x3`/`x4` run on L3 neural canvas (classic engine caps at `x2`; on `2.37` tier, `x3`/`x4` fall back to L3 canvas).
- `fg_ver` (`1` = L3, the default; `2` = 2.37): which frame generation makes the frames. `0` (the former Auto) means L3. Where L3 cannot run (memory, picture format), the game runs 2.37 by itself and the menu says so.
- `cv_gv` (`0` / `1`): enable or disable game motion vector search/use in canvas mode.
- `render_mode` (`0` / `1` / `2` / `3`): menu row **Render scale** on a base PS4: the game itself renders at `1600x900` / `1440x810` / `1280x720` and the picture is scaled to 1080p, for games that do not reach their frame rate. `0` (default) is off. Left / Right picks the size: Unreal Engine 4 and some other games take it by themselves a second later (Cross: at once), for the rest the menu offers to restart the game. The plugin may need a few starts to find the place in the game (keep playing for about a minute each time), and says when a game cannot do it.
- `uncap_auto` (`0` / `1`): menu row **Unlock FPS** on a base PS4, for games that limit themselves to 30 fps there but not on a PS4 Pro. `0` (default) is off. Switch it on and restart the game with Cross: the first start only measures the game (play until it has shown its usual frame rate for half a minute; it needs a `100`/`120` Hz output, `x2` and an FPS lock above 30), the next ones try up to three places in the game (play for a few minutes each time, menus do not count; while the game stands at 30, frame generation pauses for 3 seconds about once a minute, to see whether the limit or a full GPU is the reason); the row says when it works, or that a game cannot do it. The game stays at the size of a base console, so heavy scenes still run below 60. Unreal Engine 4 games keep the limit in a variable of the engine: there the row works in the running game, without a restart, on and off. The same goes for games that ask the video output itself for 30 pictures a second: there it works at once, on a PS4 Pro too, and also with frame generation off (without it, 40 to 50 fps on a 60 Hz output do not run evenly; the FPS lock or `120` Hz with `x2` help). Should a game run too fast afterwards, switch the row off again. Progress is kept in `/data/bb_probe/uncap-<TITLE>.txt`; deleting the file starts over.
- `upscaler` (`1` / `0`): menu row **Upscaler**, in every game; the line above the menu says what it does there, or why it cannot act (it needs a **Render scale** that works). `1` = **Sharp** (default): a better filter, more detail in text, leaves and stone. `0` = **Soft**: the picture without it. It acts in the running game. In games that draw less with **Render scale** and enlarge their own picture, **Sharp** brings back the detail of the finished frame, in real and generated frames alike: where the game's scaler is a plain one it is undone (needs 16 MB of free game memory), otherwise the frame is sharpened, more for a smaller scene (2 MB). Without the memory the row says so.
- `/data/bb_probe/hz_confirmed.ini`: atomically written per-display/mode confirmation record preventing repeated 15 s confirmation prompts on verified `100`/`120` Hz modes.
- `/data/bb_probe/hz_live`: binary marker (`VoHzLiveFile`: the previous `60` Hz mode and the display's EDID crc) written while the output runs above `60` Hz. The console itself returns to `60` Hz when the game leaves the screen, so a marker left after a session is normal. The launcher, or the plugin in a game with `target_hz` = `60`, then reads the output mode: at `60` Hz it removes the marker, above `60` Hz it switches back to `60` Hz, and when the mode cannot be read it switches nothing and keeps the marker.
