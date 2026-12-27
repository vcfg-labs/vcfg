# VCFG 2.38-beta2

**BIG UPDATE!!! Test version.** The stable release is still v2.37.

## What is new since 2.37-beta21
- **120 Hz output**: on a display that takes 1080p at 120 Hz, a game of 30 to 60 fps gets one, two or three generated frames per real one (x2, x3, x4, Auto). 60 Hz works as before.
- **The neural path (L3) is the standard** where it can run. Other games use the 2.37 engine by themselves.
- **Render scale**: the game draws a smaller picture, VCFG scales it up to the full size, and the GPU has room for more real frames.
- **Unlock FPS / FPS lock**: a game that limits itself to 30 can run free, with or without frame generation.
- **Generation stays on** down to 25 real frames, unless the game alone would show more.
- **Fewer restarts**: generation can be switched on in the running game once it has worked there.
- **Less CPU**: the plugin's own threads need less processor time.
- **Generation comes back by itself** when one frame gets lost on the GPU.
- **All rows of the in-game menu are in the VCFG app**, for every game.
- **Button presses**: our menu no longer takes them away from games that read the pad in packets.
- **Less input lag at 60 Hz** in even scenes of games on the classic path.
- **A black screen after a new Render scale or Unlock FPS setting** is noticed and not repeated.
- **PS4 Pro**: the new engine returns after HDR is switched off.

## If a game crashes or freezes
**Just restart the game. Do not turn FG off in the menu.** On the next start VCFG switches the test features off for that game by itself. If you turn FG off by hand, we lose the report that shows what broke.

## Tested
- PS4 Slim: Little Nightmares and Elden Ring at 120 Hz, Sekiro and Red Dead Redemption 2 at 60 Hz: no missed frames, no crashes.
- PS4 Pro: Cyberpunk 2077, UFC 3, Assassin's Creed III, God of War, Bloodborne, Gang Beasts: no crashes.

## Known issues
- x3 / x4 do not fit into every game's memory.
- Render scale needs a restart in most games.
- The very first fast turn in a game can show a double image.
- 4K with L3 on a PS4 Pro is not possible yet.
- Some games leave no free memory and still run without FG.
- Keep only one VCFG plugin. Do not combine it with other frame-rate or scaler plugins.

## Install
- Install the PKG over the old version, your settings stay. To go back, install the 2.37 PKG.
- Turn on BinLoader in GoldHEN (Settings > GoldHEN > Server Settings): it helps games with little free memory.
- Logs help us: VCFG app, tab **06 BETA**.

## Support
We pay for the subscriptions and servers behind VCFG ourselves. Donations are open now, and they are voluntary: <https://boosty.to/melnikow/donate>. VCFG is free and stays free for everyone.
