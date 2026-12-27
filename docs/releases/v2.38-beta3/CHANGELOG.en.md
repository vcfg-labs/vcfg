**Test version.** The stable release is still v2.37.

## What is new since 2.38-beta2
- **No X needed in the menu**: the refresh rate and Render scale apply by themselves about a second after you stop on a value. 100 and 120 Hz still ask if you want to keep them, and the console goes back to 60 Hz without an answer.
- **FG path per game**: choose AUTO, NEW or CLASSIC for each game in the VCFG app, tab **01 GAMES**.
- **Sharpening and anti-aliasing without frame generation**: VCFG app, **03 OVERLAY > With FG off > SHARPEN**.
- **More games can get generated frames**: games that send 24 to 192 command buffers per frame, and games whose only usable memory lies behind their own display buffers.
- **Render scale on a PS4 Pro** only uses sizes the console accepts. In beta2 it could crash a game at its start. If the console refuses a size, VCFG does not try it again.
- **100 and 120 Hz** stay on only when the display really runs at that rate.
- **Memory**: the work memory can go back to the game during long loading, a PS4 Pro game that was refused for a too small display reserve gets a larger one on the next start, and when the game's memory request is refused, VCFG gives back its own memory step by step, only as much as is needed.
- **Clearer notices**: Payload Server is called by its current GoldHEN name, the advice fits the screen, and a notice tells you when another frame generation plugin is on in the same game.
- **Other plugins**: VCFG keeps the hook of another plugin that uses an absolute jump (Grand Theft Auto V CUSA00419).
- **VCFG app**: up to 1024 games in the list, smaller icons in large libraries.
- **The menu's buttons**: two short presses now tell you that they have to be held.

## Please test these games
Frame generation could not start before in EA Sports FC 27 (CUSA57220), GRID Legends (CUSA28261), Assassin's Creed Mirage (CUSA33151), The Crew 2 (CUSA08600, CUSA09665), Watch Dogs 2 (CUSA04295, CUSA04294), Far Cry 4 (CUSA00496) and DRIVECLUB (CUSA00003), because they send too many command buffers. Now it can. **Look for flicker, a doubled HUD or slowdowns, and send a log and a photo, also when everything is fine**: our logs cannot see a wrong picture. To switch only this off, put a file named `flip64` with `0` in it into `/data/bb_probe/` and restart the game.

## If a game crashes or freezes
**Just restart the game. Do not turn FG off in the menu.** On the next start VCFG switches the test features off for that game. If you turn FG off by hand, we lose the report that shows what broke.

## Tested
- PS4 Slim (Sekiro: Shadows Die Twice CUSA13801, The Last of Us Part II CUSA10249, Elden Ring CUSA18723, Red Dead Redemption 2 CUSA08519): 26 starts, no crash. PS4 Pro (Sekiro: Shadows Die Twice CUSA13801, Bloodborne CUSA03173): short runs, no crash.
- Latency: no measurable difference from beta2.
- Many command buffers: only a test build with extra, empty command buffers on a PS4 Slim. Up to 192 buffers every frame was generated; above 192 frame generation and the on-screen counter stop, and frame generation comes back when the number drops. **We have not run a real game of this kind.**
- Memory during loading: worked in Sekiro: Shadows Die Twice (CUSA13801) on a PS4 Slim. The case where the game keeps that memory did not come up.
- 100 and 120 Hz on a PS4 Slim (Sekiro: Shadows Die Twice CUSA13801): 7 runs, no crash.
- Render scale on a PS4 Pro (Minecraft CUSA00265): all four sizes worked, one start each, main menu only.
- Not run on a console in this build: the FPS lock in 1440p games, 100 and 120 Hz on a PS4 Pro, a size refused by the console, a game whose only usable memory lies behind its display buffers, and giving memory back step by step.

## Known issues
- Uncharted 4 on a PS4 or PS4 Slim (CUSA00341, CUSA00918): some starts with frame generation on crashed a few seconds after the first picture in beta2. We do not know the cause yet and could not test the game. If it happens, please send the log.
- Crashes in Shadow of the Colossus (CUSA08809, CUSA08034) are not explained yet either.
- x3 / x4 do not fit into every game's memory.
- Render scale needs a restart in most games.
- Render scale on a PS4 Pro: the sizes in the menu are different now for 1440p and 1800p games. Please check your choice. The first time you use it in a game, play until a 3D scene is on the screen so VCFG can note the game's size, then restart the game once more: the size changes only after that.
- In 1440p games on a PS4 Pro the FPS lock may crash the game right after its start (seen in The Last of Us Part II CUSA10249, cause not proven).
- Games with more than 22 command buffers per frame have no sharpening, and no frame generation together with upscaling.
- 4K with L3 on PS4 Pro is not possible yet.
- Keep only one VCFG plugin; do not combine it with other frame-rate or scaler plugins.

## Install
- This changed since beta2: if the installer says "Package already installed", delete the VCFG app from the home screen, then install the PKG and start VCFG once. Your settings are stored outside the app. Do the same to go back to 2.37.
- Turn on Payload Server (BinLoader in older versions) in GoldHEN, Settings > GoldHEN > Server Settings: it helps games with little free memory.
- Logs help us: VCFG app, tab **06 BETA**.
