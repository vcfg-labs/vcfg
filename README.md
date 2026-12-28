<!-- Banner: uncomment when docs/img/banner.png is added (see docs/img/README.md).
<p align="center"><img src="docs/img/banner.png" alt="VCFG" width="800"></p>
-->

<h1 align="center">VCFG</h1>

<p align="center"><b>Frame generation for PS4 games: 30 fps to 60, as a GoldHEN plugin.</b></p>

<div align="center">

**English** ·
[简体中文](docs/i18n/README.zh-CN.md) ·
[हिन्दी](docs/i18n/README.hi.md) ·
[Español](docs/i18n/README.es.md) ·
[العربية](docs/i18n/README.ar.md) ·
[Français](docs/i18n/README.fr.md) ·
[বাংলা](docs/i18n/README.bn.md) ·
[Português (Brasil)](docs/i18n/README.pt-BR.md) ·
[Русский](README_RU.md) ·
[Bahasa Indonesia](docs/i18n/README.id.md)

</div>

<div align="center">

[![Latest release](https://img.shields.io/github/v/release/vcfg-labs/vcfg)](https://github.com/vcfg-labs/vcfg/releases/latest)
[![License: MIT](https://img.shields.io/github/license/vcfg-labs/vcfg)](LICENSE)
[![Discord](https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white)](https://discord.gg/bVuF8YxXMT)
[![Beta](https://img.shields.io/badge/beta-on%20Discord-orange?logo=discord&logoColor=white)](https://discord.gg/bVuF8YxXMT)
[![Downloads](https://img.shields.io/github/downloads/vcfg-labs/vcfg/total)](https://github.com/vcfg-labs/vcfg/releases)

</div>

<p align="center">
  <a href="https://boosty.to/melnikow/donate"><img src="docs/img/support-vcfg.svg" alt="Support VCFG" width="300"></a>
</p>

> [!WARNING]
> VCFG is free. There is no official website and no paid version. Do not pay anyone for it.
> Donations are voluntary. The only official donation link is [boosty.to/melnikow/donate](https://boosty.to/melnikow/donate).
> VCFG is experimental. Use it at your own risk. Offline, single-player use is recommended.

<!-- FG off / FG on grid: uncomment when docs/img/compare-1..4.jpg are added (see docs/img/README.md).
<table align="center">
  <tr>
    <td align="center"><img src="docs/img/compare-1.jpg" width="400" alt="FG off vs FG on, example 1"><br><sub>CUSAxxxxx — FG off / FG on</sub></td>
    <td align="center"><img src="docs/img/compare-2.jpg" width="400" alt="FG off vs FG on, example 2"><br><sub>CUSAxxxxx — FG off / FG on</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/img/compare-3.jpg" width="400" alt="FG off vs FG on, example 3"><br><sub>CUSAxxxxx — FG off / FG on</sub></td>
    <td align="center"><img src="docs/img/compare-4.jpg" width="400" alt="FG off vs FG on, example 4"><br><sub>CUSAxxxxx — FG off / FG on</sub></td>
  </tr>
</table>
-->

**Current release: [v2.37](https://github.com/vcfg-labs/vcfg/releases/tag/v2.37).** For install and update details, read the release notes of the version you install.

**Test version: [v2.38-beta4](https://github.com/vcfg-labs/vcfg/releases/tag/v2.38-beta4).** This branch holds the code of the next one, 2.38-beta5.

## What VCFG does

VCFG adds generated frames to PS4 games. A 30 fps game is shown at 60 Hz.

It is a GoldHEN plugin with an app. The app installs the plugin and sets it up for each game.
You can turn frame generation (FG) on or off for each game.

VCFG is experimental. Some games work well, some show artifacts, and some crash.

## Requirements

- A PS4 console: Base (Phat), Slim or Pro.
- GoldHEN on the console, with plugins enabled (**GoldHEN → Settings → Plugins**).
- A way to install a PKG: the GoldHEN Package Installer.

## Install

1. Download `VCFG_vX.pkg` from [Releases](https://github.com/vcfg-labs/vcfg/releases). Install it with the GoldHEN Package Installer, for example from `/data/pkg`.
2. Enable **GoldHEN → Settings → Plugins**.
3. Start **VCFG** from the home screen. When it starts, the app:
   - copies the plugins to `/data/GoldHEN/plugins/`;
   - backs up `plugins.ini`;
   - adds the supported games to `plugins.ini`. Your other plugins are kept.
4. Pick a game in the app:
   - cross turns FG on or off;
   - triangle opens the settings of the game;
   - square starts the game.
5. Start the game and wait about 20 seconds. Then hold **L3+R3 for 3 seconds** to open the in-game menu.

Games marked **EXPERIMENTAL** are off until you switch them on.

You can change the menu buttons in the app: tab **03 OVERLAY**, **Menu hotkey**. The change takes effect at the next game start.

To remove VCFG, see [Turn off or remove VCFG](#turn-off-or-remove-vcfg).

### What the menu shows

- Options that cannot work with your other settings are hidden, in the menu and in the app. For example, **Below 30 FPS** needs **Classic mode** Quality or Sharp (up to 2.38-beta4 this row is called **Mode**).
- Some options show what they do right now: **ACTIVE**, **READY**, **INERT** or **LIMITED**. The header gives the reason for the selected row.
- `probe.log` gets an `options effective:` line at start, at each change and when a state changes.

## New in v2.38 (test version)

New in beta5 (not released yet):

- **New names, same settings**: **FG mode** Quality / Performance was "FG version" L3 / 2.37, **Upscaling** was "Render scale", **Upscale filter** was "Upscaler", **Classic mode** was "Mode". Your saved settings stay.
- **Tab 05 CHECK-UP** in the place of 05 DEV: one sentence on how the last start of a game went, and at most one thing to change. Cross does it, cross again takes it back. If VCFG has given something up in that game after a failure, R3 (**RETRY**) makes it try again. Triangle deletes old recordings and logs.
- **Notifications can be switched off**: 03 OVERLAY > Notifications, for all games, from the next start of a game.
- **TURN OFF only turns VCFG off.** Your settings and logs stay, and cross (**TURN ON**) brings everything back.
- **Fewer crashes**: Uncharted 4 no longer crashes a few seconds after frame generation starts, and several causes of crashes in other games are gone.

New in beta3:

- **No X needed in the menu**: the refresh rate and Render scale apply by themselves about a second after you stop on a value.
- **FG path per game**: AUTO, NEW or CLASSIC for each game in the VCFG app, tab 01 GAMES.
- **Sharpening and anti-aliasing without frame generation**: VCFG app, 03 OVERLAY > With FG off > SHARPEN.
- **More games can get generated frames**: games that send 24 to 192 command buffers per frame, and games whose only usable memory lies behind their own display buffers.

Since beta1:

- **120 Hz output**: on a display that takes 1080p at 120 Hz, a game of 30 to 60 fps gets one, two or three generated frames per real one (x2, x3, x4, Auto). 60 Hz works as before.
- **The neural path (L3, since beta5 FG mode Quality) is the standard** where it can run. Other games use the 2.37 engine by themselves.
- **Render scale** (since beta5 **Upscaling**): the game draws a smaller picture, VCFG makes the full size, and the GPU has room for more real frames.
- **Unlock FPS / FPS lock**: a game that limits itself to 30 can run free, with or without frame generation.
- **Generation stays on** down to 25 real frames, unless the game alone would show more.
- **Fewer restarts**: generation can be switched on in the running game once it has worked there.
- Fixed a freeze caused by our menu reading the gamepad.

About 120 Hz: this is a PS4 on its normal system software, no Linux and no PS VR, just HDMI into a monitor. As far as we know, nobody has shown this before. If you have seen it earlier, tell us and we will correct this.

Not finished: x3 / x4 do not fit into every game's memory; Upscaling needs a restart in most games; the very first fast turn in a game can show a double image; 4K with FG mode Quality on a PS4 Pro is not possible yet.

## New in v2.37

- **Two engines.** The new engine sits next to CLASSIC, the engine from 2.36. `FG PATH` in the app selects AUTO, NEW or CLASSIC for each game.
- **Force FG** is for games that run near 60 FPS by themselves. Since beta5, at 60 Hz the game keeps its own frames and FG fills the ones it misses. A game that holds 60 gets no generated frames. Up to beta4, on a PS4 Pro and where memory is short, the game runs at 30 and FG makes 60.
- **Recovery after out-of-memory crashes.** The next launch uses a lighter memory mode.
- **Plugin updates from the app.** They are installed only after you confirm. You can restore the previous version.

To update, install **VCFG_v2.37.pkg** from [the release](https://github.com/vcfg-labs/vcfg/releases/tag/v2.37), start VCFG from the home screen, then fully restart the game.
If the installer says "Package already installed", delete the VCFG app from the home screen first. Your settings are stored outside the app.
Keep only one VCFG plugin active.

FG stays off for **CUSA10237** and **CUSA19035**. They are not supported at the moment.

The full list of changes and limitations is in the release notes. Older versions: [CHANGELOG.md](CHANGELOG.md).

## Does my game work?

Look at the [compatibility table](docs/COMPATIBILITY_PLAYERS.md). It shows the status and the FPS of each tested game.
The [full compatibility audit](docs/COMPATIBILITY.md) has the details and the known issues.

The result depends on the CUSA ID, the game update, the console model and the output mode.

Your game is not listed? Test it and tell us in Discord or with the [game report form](https://github.com/vcfg-labs/vcfg/issues/new?template=game_report.yml).

## Try the beta

Betas are posted first in [Discord](https://discord.gg/bVuF8YxXMT). Join to get early builds and to chat with testers.

Share your result with the [game report form](https://github.com/vcfg-labs/vcfg/issues/new?template=game_report.yml):
game name or CUSA ID, console, FPS before and after, and any problems.

## Help and community

Ask questions and share test results in [Discord](https://discord.gg/bVuF8YxXMT).

## Report a bug

1. In the app, open tab **04 PLUGIN** and press triangle (**DEBUG LOG**) to switch the debug log on.
2. Start the game and make the problem happen again.
3. Go back to the app and press circle (**REPORT**) to save a report. If the app shows a report ID (`ID: #...`), write it down. Also note the **VCFG ID** from the app header.
4. Open the [bug report form](https://github.com/vcfg-labs/vcfg/issues/new?template=bug.yml) and attach `vcfg_report.txt`. It is on your USB stick, or at `/data/vcfg_report.txt` over FTP. If you can, attach `/data/bb_probe/probe.log` too.

> [!IMPORTANT]
> Do not post PSN IDs, account names or IP addresses in issues.

What the report contains:

- the app version, the firmware version and the game versions;
- `plugins.ini`, your settings and the list of plugin files;
- an automatic summary for each game;
- the plugin logs of the last two game starts.

A small flight recorder is always on. It saves the first and last 80 log lines of each game start in `/data/bb_probe/trace-<TITLE>.txt`.
So a report shows where a game start stopped, even when the debug log was off.

## FAQ and troubleshooting

More short answers: [common questions](docs/FAQ.md).

### The game crashes at start

Turn VCFG off for that game: select the game in the app and press cross to switch FG off. Then start the game again.

If it still crashes with FG off, the cause may be another plugin or patch. Keep only one VCFG plugin active.

Keep VCFG off for **CUSA10237** and **CUSA19035**. They are not supported at the moment.

### The in-game menu does not open

Wait about 20 seconds after the game starts. Then hold **L3+R3 for 3 seconds**.

If you changed **Menu hotkey** in the app (tab **03 OVERLAY**), use your own buttons. The change takes effect at the next game start.

### The app shows "NEEDS UPDATE"

The plugin on the console is older than the app. The app installs and updates the plugin when it starts.

To do it again, press cross (**INSTALL**) in **04 PLUGIN**. Then fully restart the game.

### Where are the logs?

- Report: `/data/vcfg_report.txt`, or your USB stick.
- Plugin log: `/data/bb_probe/probe.log`.
- Flight recorder: `/data/bb_probe/trace-<TITLE>.txt`.

**WIPE ALL** deletes these logs. Up to 2.38-beta4 **TURN OFF** deletes them too, so save a report first.

### Will a 30 fps game run at a steady 60?

VCFG doubles the frame rate of the game. You get a steady 60 only when the game holds a steady 30.
If the game drops to 25, you see about 50. VCFG does not add a variable number of frames to fill up to 60.

### Does it work with 60 fps patches?

Not by default: when a game already runs at 60 fps, VCFG normally does not generate frames.
If the game does not hold 60 and stutters, turn on **Force FG** in the in-game menu. Since 2.38-beta5 the game keeps its own frames and FG fills the missing ones; up to beta4 the game is paced to 30 fps and FG generates up to 60. Safety checks can still turn FG off.

### I only want the FPS counter

In the app, open tab **03 OVERLAY** and set **With FG off** to **OVERLAY ONLY**. VCFG then stays in your games when FG is off for them, shows the counter and generates nothing.

With **NO PLUGIN** (the default), a game with FG off runs without VCFG, so there is no overlay either.
In a game that works with VCFG, you can also switch FG off in the in-game menu (**L3+R3**) and keep the overlay on.

For a simple FPS counter without frame generation, use the one in GoldHEN 2.3 or newer: **Settings → ★ GoldHEN ★ → Game Overlay**. It works without VCFG.

### I only want sharpening or anti-aliasing

In the app, open tab **03 OVERLAY** and set **With FG off** to **SHARPEN**. A game with FG off then gets **Sharpness** and **Anti-aliasing**, with no generated frames and at its own frame rate. The settings can be changed in the in-game menu. A frame that cannot be sharpened is shown unchanged.

### I see smearing around fast objects

Some smearing at the edges of fast motion is a known limit of generated frames.

Try another **Classic mode** (up to 2.38-beta4: **Mode**): Quality, Fast or Sharp. If it is still bad, send a [report](#report-a-bug) and a short video.

### The overlay says FG is on, but the game does not look smoother

Some games stop frame generation after a cutscene or a load, for example when the game sends more work per frame than VCFG can handle.

Send `probe.log` from that session. The log tells us why FG stopped.

### What did VCFG do in the last start of my game?

Play the game for a minute, close it and open tab **05 CHECK-UP** in the app (since 2.38-beta5). It says in one sentence what the last start did, with the numbers.

### Can I switch off the messages in the corner?

Yes, since 2.38-beta5: tab **03 OVERLAY**, **Notifications**, **OFF**. It works for all games from the next start of a game. The in-game menu and the counter stay.

### The app keeps VCFG off for my game

Some games use all of the display memory before VCFG loads. Then frame generation cannot start, and the app keeps VCFG off to protect the game.

In the [compatibility table](docs/COMPATIBILITY_PLAYERS.md), these games have the note "FG off (low memory)".

## Turn off or remove VCFG

In the app, open tab **04 PLUGIN**.

Square twice (**TURN OFF**) takes VCFG out of `plugins.ini`. The plugin files, your settings and the logs stay, and cross (**TURN ON**) brings everything back as it was.

R2 twice (**WIPE ALL**) removes VCFG:

- the VCFG plugin files;
- the VCFG entries in `plugins.ini` and the backups of that file;
- everything in `/data/bb_probe/`: settings, adaptation data, profiles and logs.

When there were logs, WIPE ALL leaves one report of them, `/data/vcfg_report_before_wipe.txt`. Neither button touches your other plugins.

**Up to 2.38-beta4, TURN OFF did the same as WIPE ALL**, and no report was left. Do you need a report to share? Save it first.

After you turn VCFG off or on, fully restart the game. The app shows a red **VCFG IS TURNED OFF** banner until you press cross in **04 PLUGIN**.

## For developers

- [Developer guide](docs/DEVELOPMENT.md): how VCFG works, source layout, build, install and test.
- [How to contribute](docs/CONTRIBUTING.md) and [roadmap](docs/ROADMAP.md).
- [Contributors](CONTRIBUTORS.md): the people whose code is in VCFG.
- [Security policy](SECURITY.md): how to report a security problem.

## Disclaimer

VCFG is an independent hobby project. It is not affiliated with, endorsed or sponsored by Sony Interactive Entertainment or any game publisher.

"PS4" is a trademark of its owner. It is used here only to say which hardware the code runs on.
All game titles and trademarks belong to their owners. Games are referred to by their title IDs. No game code or assets are included.
