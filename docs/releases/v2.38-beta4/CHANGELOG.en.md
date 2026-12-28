**Test version.** The stable release is still v2.37.

## IMPORTANT: install it by hand
**This update does not come by itself. If you use 2.38-beta3, please install beta4 now.**
1. Download `VCFG_v2.38-beta4.pkg` from this page and copy it to a USB stick.
2. On the PS4: GoldHEN > Debug Settings > Package Installer. Choose the file.
3. The console says "already installed"? Choose **Yes**. If that does not work: delete the VCFG app on the home screen and install the file again. Your settings stay.
4. **Open the VCFG app once** and wait until you see your games. Done. Now start your games as always.

## Why beta4
**The beta3 package was not complete: some files were missing.** If beta3 was your first VCFG, or you pressed TURN OFF or WIPE ALL before it, frame generation worked worse: no search for game vectors and no extra memory. In the first logs this was so on 11 of 17 consoles. If you just installed beta3 over beta2, you still had the files.

## Fixed since 2.38-beta3
- **The missing files are back**, and VCFG now puts them back by itself when they are gone.
- **Some games crashed a few seconds after frame generation started.** We saw it in the logs of 43 games. VCFG now recognises such a game and leaves frame generation off there. The menu says "not yet: this game would crash". The counter, the menu and 120 Hz still work. Real support for these games is in work.
- **`plugins.ini` was full of games you do not have.** VCFG now writes only the games on your console. The old lines go away when you open the VCFG app. Lines of other plugins stay.
- **PS4 Pro**: a crash in games that switch between a 4K menu and 1080p play. We could not test this one on a Pro yet.

## Good to know
- **New game installed? Open the VCFG app once.** Until then there is no frame generation in that game. The same after you connect an external drive.
- Uncharted 4 still crashes with frame generation on. We found the reason, and the repair comes with the next beta. Until then switch frame generation off for this one game: VCFG app, tab **01 GAMES**, press X on the game.
- Everything else is as in [2.38-beta3](https://github.com/vcfg-labs/vcfg/releases/tag/v2.38-beta3), with the same known issues.

## If a game crashes
**Just start the game again. Do not turn FG off** (the only exception: Uncharted 4), or we lose the report that shows what broke. Logs help us: VCFG app, tab **06 BETA**. Do not press TURN OFF or WIPE ALL before you send them: both delete the logs.

## Tested
On a PS4 Slim: this package installed over an older VCFG, the missing files came back, and frame generation and the search for game vectors ran. Five games ran with this code, without a crash.
