**Test version.** The stable release is still v2.37.

## What is new since 2.38-beta2
- **No X needed in the menu**: the refresh rate and Render scale apply by themselves about a second after you stop on a value. 100 and 120 Hz still ask if you want to keep them, and the console goes back to 60 Hz without an answer.
- **FG path per game**: choose AUTO, NEW or CLASSIC for each game in the VCFG app, tab **01 GAMES**.
- **Sharpening and anti-aliasing without frame generation**: VCFG app, **03 OVERLAY > With FG off > SHARPEN**.
- **More games can get generated frames**: games that send 24 to 192 command buffers per frame, and games whose only usable memory lies behind their own display buffers.
- **Render scale on a PS4 Pro** only uses sizes the console accepts. If the console refuses a size, VCFG does not try it again.
- **100 and 120 Hz** stay on only when the display really runs at that rate.
- **Memory**: the work memory can go back to the game during long loading, a PS4 Pro game that was refused for a too small display reserve gets a larger one on the next start, and when the game's memory request is refused, VCFG gives back its own memory step by step, only as much as is needed.
- **Clearer notices**: Payload Server is called by its current GoldHEN name, the advice fits the screen, and a notice tells you when another frame generation plugin is on in the same game.
- **Other plugins**: VCFG keeps the hook of another plugin that uses an absolute jump (CUSA00419).
- **VCFG app**: up to 1024 games in the list, smaller icons in large libraries.
- **The menu's buttons**: two short presses now tell you that they have to be held.
- **Less CPU** used by the plugin.

## Please test these games
Frame generation could not start before in CUSA57220, CUSA28261, CUSA33151, CUSA08600, CUSA09665, CUSA04295, CUSA04294, CUSA00496 and CUSA00003, because they send too many command buffers. Now it can. **Look for flicker, a doubled HUD or slowdowns, and send a log and a photo, also when everything is fine**: our logs cannot see a wrong picture. To switch only this off, put a file named `flip64` with `0` in it into `/data/bb_probe/` and restart the game.

## If a game crashes or freezes
**Just restart the game. Do not turn FG off in the menu.** On the next start VCFG switches the test features off for that game. If you turn FG off by hand, we lose the report that shows what broke.

## Tested
@@TESTED@@

## Known issues
- x3 / x4 do not fit into every game's memory.
- Render scale needs a restart in most games.
- Render scale on a PS4 Pro: the sizes in the menu are different now for 1440p and 1800p games. Please check your choice.
- The FPS lock in 1440p games on a PS4 Pro is not tested yet. If such a game crashes, please send the log.
- Games with more than 22 command buffers per frame have no sharpening, and no frame generation together with upscaling.
- 4K with L3 on PS4 Pro is not possible yet.
- Keep only one VCFG plugin; do not combine it with other frame-rate or scaler plugins.

## Install
- Install the PKG over the old version, your settings stay. The PS4 does not install a lower version over a higher one: to go back, delete the VCFG app from the console first, then install the 2.37 PKG and install the plugin from the app again.
- Turn on Payload Server (BinLoader in older versions) in GoldHEN, Settings > GoldHEN > Server Settings: it helps games with little free memory.
- Logs help us: VCFG app, tab **06 BETA**.
