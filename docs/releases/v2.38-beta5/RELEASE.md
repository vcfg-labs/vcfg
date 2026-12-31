# VCFG v2.38-beta5 (test version): FG for games without free memory, cleaner picture, Uncharted 4 runs

**Test version.** The stable release is still v2.37.

## IMPORTANT: install it by hand
**This update does not come by itself.**
1. Download `VCFG_v2.38-beta5.pkg` below and copy it to a USB stick.
2. On the PS4: GoldHEN > Debug Settings > Package Installer. Choose the file.
3. The console says "already installed"? Choose **Yes**. If that does not work: delete the VCFG app on the home screen and install the file again. Your settings stay.
4. **Open the VCFG app once** and wait until you see your games. Done. Now start your games as always.
5. **Turn on BinLoader in GoldHEN.** Newer versions call it **Payload Server**: Settings > GoldHEN > Server Settings. VCFG gets memory through it. If it is off, VCFG now shows a window. It says off, but the switch is on? Turn it off and on again.

## In short
- **120 Hz: a game that is light enough now runs at real 120 FPS** by itself, without frame generation.
- **Cleaner picture** in The Crew 2, The Last of Us Part II, Uncharted 4, Resident Evil 2 and 4, Elden Ring and Sekiro.
- **Uncharted 4 runs with FG. Horizon Zero Dawn no longer crashes when a video starts.**
- New counter, new tab **05 CHECK-UP**, a window when BinLoader (Payload Server) is off, a New Year look.
- **We need your logs:** FG now tries games that had no room for it before, the list is below.

## Experimental: FG for games that leave no free memory
Some games take all video memory at the start, so FG found no room for its picture and stayed off. Beta5 tries new ways: inside the game's own display memory, and in memory the game reserved but does not use. After a crash it turns itself off for that game.

**Please turn FG on in these games and send us the log, whether it works or not:**

Most likely to work:
- CUSA07022 Fortnite
- CUSA08308 Detroit: Become Human
- CUSA12779 Little Nightmares II
- CUSA12824 Hogwarts Legacy
- CUSA13055 Little Nightmares II
- CUSA13152 The Sinking City
- CUSA14650 The Ascent (PS4 Pro)
- CUSA14655 Dragon Ball Z: Kakarot
- CUSA14835 Dragon Ball Z: Kakarot
- CUSA14925 Bus Simulator 21
- CUSA18886 Sackboy: A Big Adventure (PS4 Pro)
- CUSA19608 Police Simulator: Patrol Officers
- CUSA23978 Life is Strange Remastered
- CUSA24853 Kena: Bridge of Spirits
- CUSA24899 Stray
- CUSA26613 Grand Theft Auto III - The Definitive Edition
- CUSA26615 Grand Theft Auto: Vice City - The Definitive Edition
- CUSA26619 Grand Theft Auto: San Andreas - The Definitive Edition
- CUSA27090 Observer: System Redux
- CUSA30959 Fobia - St. Dinfna Hotel
- CUSA33346 Stray Souls
- CUSA35016 Sonic Racing: CrossWorlds
- CUSA36847 Lies of P
- CUSA37321 Atomic Heart
- CUSA37522 Persona 3 Reload

Probably not yet, we want the logs anyway:
- CUSA08025 Borderlands 3
- CUSA12529 Star Wars Jedi: Fallen Order

Is the picture broken in such a game? Turn FG off there.

## Cleaner picture: the game's own motion vectors
- New: The Crew 2, The Last of Us Part II, Uncharted 4, Resident Evil 2 and Resident Evil 4.
- Elden Ring: much cleaner when the camera moves up and down. Sekiro: the same repair, cleaner too.
- After the update VCFG searches once more. Just play and turn the camera: usually it takes seconds, not minutes. The message "vectors confirmed and saved" tells you when it is done.
- Water, rain or fire no longer switch working vectors off.

## More frames
- **120 Hz: a game that is light enough now runs at real 120 FPS**, all frames its own, without frame generation. You need a 100 / 120 Hz display: set 120 Hz and FPS lock 120. If the game runs too fast, set 60.
- Force FG at 60 Hz: a game that runs at 35 to 57 fps keeps its own frames, and VCFG fills the gaps up to 60.
- Several cases are repaired in which our own waiting cost frames. If a game still falls from 30 to 20 with FG on, please send the log.

## Fewer crashes, fewer false alarms
- Uncharted 4 now runs with frame generation.
- Horizon Zero Dawn no longer crashes when a video starts. Our counter had taken the last memory of the game.
- PS4 Pro: no more freeze or black screen right after the start where our picture had no room.
- Closing a game early, or a failed try of a smaller render size, no longer switches FG or 120 Hz off for that game.

## App and menu
- New counter: the game's own frames, its resolution and what it is enlarged to.
- New tab **05 CHECK-UP**: how the last start of a game went, and what to change.
- Notifications can be switched off. TURN OFF keeps your settings.
- New names: "FG version" is now "FG mode" (L3 = Quality, 2.37 = Performance), "Render scale" is "Upscaling".

## Known
- The Last of Us Part II: in the heaviest scenes some generated frames are left out, because the game itself fills the GPU. "Upscaling" does not work in this game: leave it off.
- The Crew 2: route arrows and labels look doubled while driving.
- FG rests where a game itself falls below 25 fps.
- Resident Evil 2: where it runs faster than about 40 fps by itself, FG stays off. Force FG turns it on.
- Ghost of Tsushima: the game can crash with Upscaling. If it does, leave Upscaling off.
- Death Stranding: the game can crash after some time with frame generation. A repair is planned for the next beta.

## Tested
PS4 Slim, 25 starts of 18 games, and PS4 Pro, 3 games played and 1 to its menu: no crash. 120 Hz only on the Slim.

## Support
We pay for the subscriptions and servers behind VCFG ourselves. Donations are open and voluntary: <https://boosty.to/melnikow/donate>. VCFG is free and stays free for everyone.

## Contributors
**[@pavivin](https://github.com/pavivin)** and **[@Melnikoff07](https://github.com/Melnikoff07)** wrote the changes in this beta. [All contributors](https://github.com/vcfg-labs/vcfg/blob/main/CONTRIBUTORS.md)

SHA-256 of the PKG: `{{PKG_SHA256}}`
