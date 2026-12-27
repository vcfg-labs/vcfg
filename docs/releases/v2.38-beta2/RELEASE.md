# VCFG v2.38-beta2 (test version): 120 Hz output, neural path, Render scale, Unlock FPS

**BIG UPDATE!!! Test version.** The stable release is still v2.37.

## What is new since 2.37-beta21
- **120 Hz output**: on a 1080p 120 Hz display, a 30-60 fps game gets one to three generated frames per real one (x2, x3, x4, Auto). 60 Hz works as before.
- **The neural path (L3) is standard** where it can run; other games use the 2.37 engine.
- **Render scale**: the game draws smaller, VCFG upscales to full size, leaving GPU room for more real frames.
- **Unlock FPS / FPS lock**: 30-limited games can run free, with or without FG.
- **Generation stays on** down to 25 real frames, unless the game alone would show more.
- **Fewer restarts**: generation can be switched on in the running game once it has worked there.
- **Less CPU** used by the plugin's threads.
- **Generation recovers by itself** after a frame is lost on the GPU.
- **All in-game menu rows are in the VCFG app**, for every game.
- **Button presses**: our menu no longer takes them from games that read the pad in packets.
- **Less input lag at 60 Hz** in even scenes on the classic path.
- **A black screen after a new Render scale or Unlock FPS setting** is noticed and not repeated.
- **PS4 Pro**: the new engine returns after HDR is switched off.

About 120 Hz: this is a PS4 on its normal system software, no Linux and no PS VR, just HDMI into a monitor. As far as we know, nobody has shown this before. If you have seen it earlier, tell us and we will correct this.

## If a game crashes or freezes
**Just restart the game. Do not turn FG off in the menu.** On the next start VCFG switches the test features off for that game. If you turn FG off by hand, we lose the report that shows what broke.

## Tested
- PS4 Slim: Little Nightmares, Elden Ring at 120 Hz; Sekiro, Red Dead Redemption 2 at 60 Hz: no missed frames, no crashes.
- PS4 Pro: Cyberpunk 2077, UFC 3, Assassin's Creed III, God of War, Bloodborne, Gang Beasts: no crashes.

## Known issues
- x3 / x4 do not fit into every game's memory.
- Render scale needs a restart in most games.
- The very first fast turn in a game can show a double image.
- 4K with L3 on PS4 Pro is not possible yet.
- Some games leave no free memory and still run without FG.
- Keep only one VCFG plugin; do not combine it with other frame-rate or scaler plugins.

## Install
- Install the PKG over the old version, your settings stay. To go back, install the 2.37 PKG.
- Turn on BinLoader in GoldHEN (Settings > GoldHEN > Server Settings): it helps games with little free memory.
- Logs help us: VCFG app, tab **06 BETA**.

## Support
We pay for the subscriptions and servers behind VCFG ourselves. Donations are open and voluntary: <https://boosty.to/melnikow/donate>. VCFG is free and stays free for everyone.

## Contributors

Code and findings from these people are in this beta. Thank you!

**[@pavivin](https://github.com/pavivin)**
- 120 Hz: lower latency at x2, no extra frame left in the queue after a late one
- 60 Hz: a hitch no longer leaves an extra frame in the queue
- A long hitch no longer leaves the game at 20 fps
- Generation recovers after a frame is lost on the GPU
- Button presses stay with games that read the pad in packets
- PS4 Pro: the new engine returns after HDR is switched off, a logo on black is no longer taken for a black frame, test runs
- Memory fixes, and the port of the pull requests below into this beta

**[@cicerolp](https://github.com/cicerolp)**
- Advisor reads the settled session and reports NO GPU HEADROOM ([#32](https://github.com/vcfg-labs/vcfg/pull/32))
- Sharpness and Enhance AA step down while real frames are late ([#33](https://github.com/vcfg-labs/vcfg/pull/33))
- The generated frame is shown on time when the real frame's work runs long ([#34](https://github.com/vcfg-labs/vcfg/pull/34))
- Big brightness changes are treated as fades ([#35](https://github.com/vcfg-labs/vcfg/pull/35))
- Found the starved frame-pacing monitor on CUSA02299, which led to our general rule ([#31](https://github.com/vcfg-labs/vcfg/pull/31))

**[@dsxmello](https://github.com/dsxmello)**
- GPU-synchronized flips for CUSA06381 ([#36](https://github.com/vcfg-labs/vcfg/pull/36))

**[@hug0cruise](https://github.com/hug0cruise)**
- CUSA01967 stability: memory given back when it runs out, submit guard, kept boot log, triage tools ([#38](https://github.com/vcfg-labs/vcfg/pull/38))

[All contributors](https://github.com/vcfg-labs/vcfg/blob/main/CONTRIBUTORS.md)
