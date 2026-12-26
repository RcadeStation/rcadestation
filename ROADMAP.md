# RcadeStation roadmap

RcadeStation is in **beta**. The plan for the next stretch is simple: make it rock-solid, make slow cores fast, and make it a joy both for long-time emulation fans and for people opening a retro game site for the first time.

This is a living plan, not a promise of dates. Ideas and feedback are welcome in [Issues](https://github.com/RcadeStation/rcadestation/issues).

**Now** = being worked on · **Next** = up after that · **Later** = planned, further out

---

## Now

### Stability and trust
- **Save safety:** ✅ done: every in-game save is backed up as it reaches the server (thinned out over time to hourly, daily and weekly copies), the game page has a save history with Restore and Download, and when two devices change the same save both copies are kept and you choose which one to play. A game open on two devices also warns you, and offers to load the newer save.
- **Nightly boot tests:** ✅ done: every system boots a test game in a headless browser each night (the optional `rcadestation-boottest` container), so a broken core is caught before players find it. Admins see each system's result, a picture from the game and its history in Settings › Boot tests, can pick the test game, and can run the tests at any time.
  - **Safe core updates:** when an upstream core gets new commits, the nightly job rebuilds it with RcadeStation's patches and boot-tests it. The new build replaces the current one only if it passes.
  - **Speed regression check:** each core runs a fixed number of frames as fast as it can on the same machine every night. A build that's noticeably slower than the night before gets flagged. Real-world frame rate and audio stutter come from the core health dashboard below.
- **Core health dashboard (admins):** opt-in reports on frame rate, audio stutter, crashes and boot failures per core and per game, to show where performance work matters most.

### A great mobile experience
- ✅ done (first in 0.3.0, much improved in 0.5.0): a phone layout throughout, including the systems list, game pages, the player list and settings; games that fill the screen with landscape touch pads; **install as an app** (PWA); and lighter default settings for the heaviest systems on phones and tablets. Still being polished on real phones and tablets.

## Next

### Performance
- **Faster slow cores:** first round done in 0.5.0: PlayStation, N64, Jaguar and Saturn do much less work a frame, DS and PC-FX are faster too, WonderSwan, 3DO and Lynx reach full speed on a 2017 tablet, and the Commodore 64 moved to VICE's fast core. Next: recompilers (translating the console's code into WebAssembly as it runs) for Saturn, N64 and DS, which older tablets need.
- **Automatic quality settings:** measure the device on first play and choose sensible frame skip, shader and resolution settings, with a clear note when a game is too heavy for the device.
- **Instant loading:** cache cores and BIOS files in the browser, and start fetching a game's core as soon as its card opens.
- **Stream disc games on demand:** ✅ done for PlayStation, Sega CD, Saturn, PC Engine CD / TurboGrafx CD and PSP: games start in seconds, only the parts of the disc a game reads are fetched first, the rest downloads in the background, and the whole disc is kept on the device for the next launch. (PSP's emulator fetches the pieces itself from its own threads.) Still to come: future disc systems.
- **Device speed check:** ✅ done in 0.5.0: Settings › Core health › This device plays each system's test game and shows how hard the device works to keep up, with its graphics chip, and says when its browser lacks WebAssembly features some cores use (SIMD, threads). Every run is kept to compare.
- **Saturn, smooth and then certified:** Saturn needs 10–17 ms a frame in a browser on a fast desktop (a frame lasts 16.7 ms), so busy scenes run the sound dry, and rollback multiplayer doesn't fit yet (Saturn lobbies stream from the host).
  1. **Sound first:** ✅ done in 0.5.0: CD music from CHD discs decodes correctly, a deeper sound buffer, and no stray music clips at boot.
  2. **Smooth play:** In progress: a faster interpreter for the two SH-2 processors, a leaner WebAssembly build and faster layer compositing took Alien Trilogy from about 15.5 to 7.5 ms a frame on a desktop PC (the goal there was under 8), and from 28 to 21 ms on a 2017 tablet. Drawing on extra threads was tried: a third less work on desktops, but nothing on the tablet, where frameskip already leaves the SH-2 processors as two thirds of the frame. Next: translating SH-2 code into WebAssembly as it runs (a recompiler), which slower phones and tablets need.
  3. **Silver certification first (idea):** a second tier for systems too heavy for rollback: exact emulation, watch mode and hardcore-safe settings, with online multiplayer still streamed from the host. Watching only needs single-player speed: spectators play confirmed frames and never re-run them, and a watched Silver game keeps one state a second instead of one before every frame. DS, Amiga and C64 could earn it too.
  4. **Certified multiplayer, if step 2 gets there:** rollback re-runs several frames at once, so it needs about 2–3 ms a frame, plus smaller (4.4 MB today) and exact save states. Until then, host-streamed multiplayer stays.

### Easier for newcomers
- **Controller guide overlay:** ✅ first version done: the original console's controller drawn beside the game menu, with a tag on every button showing which button on your controller (or keyboard) presses it, from your own bindings. Buttons light up as you press them. A full-size guide in the menu doubles as a button tester, and it pops up once the first time you play each system. Drawings for NES, SNES, Genesis, Game Boy, GBA, N64 and PS1 (and the systems that share their layouts); the rest get a list. Still to come: a one-line "how to play".
- **What each button does in this game:** the controller guide shows the game's own actions ("Light Punch", "Jump") instead of generic button names, and still follows your own bindings. Arcade first, then the most-played console games, then labels suggested by players and approved by curators. Games without labels keep the generic names.
- **First-visit onboarding:** "Which consoles did you grow up with?" fills the home page with games from those systems.

### Community
- **Discord integration:** optional webhook posts to your server, like new lobbies with a join link, weekly challenges and new additions.
- **Discord Rich Presence:** shows "Playing RcadeStation" on your Discord profile, with the game and system, its cover art, an elapsed-time counter and a "Join lobby" button when you host netplay. Browsers can't reach the Discord app on your computer, so a small optional tray app does it. You sign it in once, and it follows what your RcadeStation server already knows you're playing, so it works in any browser with no extension.
- **Friends and notifications:** follow players and get a nudge when a friend opens a lobby.
- **Share a clip:** save the last 30 seconds of gameplay to share, as a replay (see *Replays you can take over* below) with video export as an option.
- **Supporters:** GitHub Sponsors / Ko-fi / Patreon with perks: roadmap votes, early builds, a Discord role, the credits.
- **Hardware partners:** official support for gear people use with RcadeStation (controllers, home servers, mini PCs, handhelds), starting with test hardware and a one-page media kit.
- **Dev streams:** reported issues fixed live and new features built on stream.

### Self-hosting
- **Setup check page:** a green tick for each item: HTTPS, TURN server, BIOS files, RetroAchievements and IGDB keys.
- **First-time setup guide and FAQ** for every integration.
- **One-click backup and restore** of the database and saves, and a notice when a new release is out.
- **Convert disc images to CHD:** an option to turn bin/cue, ISO and similar disc images into single, smaller CHD files automatically (PlayStation, Saturn, Sega CD, PC Engine CD and more). PSP needs CHD support built into its core first: today our PSP core crashes on CHD.

## Later

### For enthusiasts
- **Multi-pass shaders:** unlocks CRT-Royale, Guest-Advanced, Mega Bezel and other multi-pass presets.
- **Run-ahead:** lower input latency on capable systems, with a latency and frame-time stats overlay.
- **ROM patches:** apply IPS/BPS patches at load time (fan translations, bug fixes, quality-of-life hacks) without touching the original game file.
- **Live translation for Japanese games:** ✅ beta in 0.5.0, on every system: press F6 in a Japanese game and its text appears in English in the game's own text box, letters and colours, without patching the game file. Famicom and Disk System games are read exactly from the console's graphics data (each game's letters are learned as you play); every other system is read from the picture by the server. Nothing in the game's memory changes, so netplay, rewind and save states keep working, and no patched copy of the game is ever made. Every line is translated once per server and kept, so the next player sees it instantly. Still to come:
  - **More translation services:** DeepL (its free API plan covers 500,000 characters a month) and any OpenAI-compatible model (Ollama, LM Studio or a paid API) are in. Microsoft Azure Translator and a small model that runs in the player's browser with no setup could follow.
  - **Corrections:** players flag bad lines and curators correct them, so a game's translation gets better over time. Until a curator reviews a game, its text is marked as machine translation, and where a fan translation exists the game page points to it.
  - **Read aloud:** an optional speech mode using the browser's built-in voices.
  - **Shared translations between servers (after 0.5.0, opt-in on both sides):** a server can use lines other RcadeStation servers have already translated, and can offer its own. A shared line simply appears faster: players see the same live translation, and the admin pays no translation service for it. Only finished translations are shared, never user data, play history or which games anyone plays. Each line is stored as a fingerprint of the Japanese text (with the game's fingerprint) next to its English, so the Japanese script itself is never published. Servers download the whole collection now and then rather than asking about each game, so the collection's host never learns what is being played. Contributions carry no account or server name. A starter collection from the project's own testing is a separate optional download, not part of the server image. Bad or offensive lines can be reported and removed, and a server can stop sharing or using shared lines at any time.
- **Room lighting follows the game:** the colors at the edges of the screen drive your room lights, like Philips Ambilight. Home Assistant comes first, since it already reaches Zigbee, Hue and most other smart bulbs. WLED light strips and Hue directly could follow.
- **3D view for NES games (alpha, first version working):** press F4 in a NES or Famicom Disk game to see it as a diorama. The game runs as usual, while the browser rebuilds each frame in 3D from the NES graphics chip's own data, with light, shadows and a camera you can turn. It works with every game without a hand-made profile: the view watches the game and learns which tiles are solid ground (characters stand on them) and which are scenery (characters walk in front of them). It's purely visual, so netplay and achievements are unaffected. Our own work, not based on any commercial 3D emulator. Still to come:
  - **A longer view:** show the level beyond the edges of the NES picture, from the parts held in the console's memory and the parts already passed (single player only, so nobody gets an advantage).
  - **Profiles and an editor:** click a tile to set its depth by hand, and share the result with other players.
  - **More systems:** Genesis and SNES next, once the NES version is solid. The goal is a 3D view that holds its own against dedicated 3D emulators; it's an alpha with a lot of work ahead.
- **"Where was I?" when you resume:** opening a save shows a short recap: the last screenshots from your previous session, time played, and progress read from the game (area, level, party). For RPGs it can go further: community-made progress maps turn a game's story flags into "you just beat X; next, head to Y", with hints that stay spoiler-free unless you ask for more.
- **Game-aware overlays:** read a game's memory (as RetroAchievements does) to show live extras: an RPG party and quest panel, a map tracker, boss health bars, a time-on-this-level counter. Made per game by the community.
- **Instant replays and shareable runs:** rollback cores replay exactly, so a session can be stored as just its inputs (a few kilobytes): an instant replay button, runs shared as a link, and jumping to any moment.
- **Ghost racing:** play while a friend's recorded run plays frame-synced beside you, to see exactly where you're ahead or behind. Builds on replays; pairs with the weekly challenge.
- **Widescreen done right:** true widescreen only for games on a curated list that look clean that way (SNES Mode 7 games like F-Zero and Super Mario Kart first), and for everything else an ambient fill instead of black bars (a blurred, color-matched extension of the picture). The current 16:9 option only stretches the picture.
- **MSU-1 soundtracks for SNES:** admins add fan-made CD-quality soundtrack packs; snes9x plays them in place of the original music.
- **3D arcade lobby:** an optional walk-through arcade where cabinets play each game's attract screen; step up to one to play.
- Hardcore achievements: features that change or reveal the game are turned off in hardcore mode, and anything else is checked against RetroAchievements' rules first.
- **Hidden gems, every day:** a home-page row that is always there: well-reviewed games few people played, from IGDB's ratings and how many people rated them (a high score from a small crowd), for the systems you have. Today's "Hidden gems" row only shows unplayed games in genres you play, and only on some days. Curated lists such as Racketboy's per-system Hidden Gems are linked with credit, not copied.
- **Theme music on game cards:** like a streaming service playing a show's intro, a game's card fades in its title music after a moment and fades it out when the card closes or the game starts. Games with a Sound Test soundtrack play their Title song from it, which costs almost nothing. Every other game boots quietly in the background, runs ahead to its title screen and plays its own music. Where that music starts is remembered for each game, so the next card opens straight onto it. The background copy never touches saves, achievements or netplay. It's off on slower phones and tablets, and players can turn it off or down.
- **Weekly challenge:** a featured game with the same starting point for everyone and a score or time leaderboard.

### Play together, in new ways
- **Link cable over the internet:** ✅ done in 0.4.0: trade and battle in Pokémon, or play head-to-head Tetris, with a friend in another browser, as if a link cable connected you. Game Boy / Color, Game Boy Advance, Game Gear and Neo Geo Pocket. Still to come: the GBA wireless adapter (Pokémon's Union Room).
- **Couch Mode:** ✅ first version done: couch gaming like in the 80s and 90s, online. Friends take turns on the same game: each player gets a turn (a set time, or until they hand off), then the save goes to the next person in the queue. Anyone can follow the run live in watch mode.
- **Watchers mess with the game:** people watching your session vote to trigger effects in your game, like low gravity, a swapped palette, extra enemies or reversed controls. The effects are memory edits, built on the game memory maps RetroAchievements already has. It's opt-in for the player, with an off switch at any time.
- **Replays you can take over:** a session is recorded as button presses (a few KB instead of a video) and plays back in the browser at the original quality. Press **"Take over from here"** while watching to keep playing from that exact frame. The same recordings give:
  - **Clips:** "share the last 30 seconds" as a tiny replay instead of a video.
  - **Challenge links:** "beat this boss from here", where everyone starts at the same moment, with a timer and a leaderboard (this also powers the weekly challenge).
  - **Attract mode:** when TV mode is left idle, it plays real replays from your players, like an arcade cabinet's demo loop.
- **Ghost race:** race a friend's recorded run (a replay, see above) in a small window beside your game. For lighter systems (NES, SNES, Game Boy, Genesis), where running two games at once stays smooth.

### Matchmaking (idea, on the back burner)
- **Quick match for fighting games and other head-to-head classics:** pick a game, press "Find a match", and get paired with someone waiting for the same game, ideally someone with a good connection to you. Could grow into casual and ranked queues with simple win/loss ratings. Worth doing once there are enough players online at once to make the queues work.

### More systems
- **PlayStation 2 (experimental):** a test of the Play! emulator's browser build on a handful of games. If enough run at full speed in Chrome on a fast PC, PS2 arrives as an experimental system that needs HTTPS, using disc streaming for its large games.
- **Dreamcast**, if a browser core proves fast and stable enough.
- **ScummVM:** classic point-and-click adventures (LucasArts, Sierra, Revolution and more), starting with freeware games such as Beneath a Steel Sky and Flight of the Amazon Queen. Each game is a folder of files rather than one file, so the library learns to treat a folder as a game.

### RcadeStation for Android and Android TV
- **Android TV / Android app:** asks for your server's address and login, remote- and controller-friendly, using the system's Chrome engine.
- **Native cores on Android:** the emulators run as native code instead of in a browser engine, for much better speed on TV boxes and phones. Netplay and watching stay compatible with browser players.
- Publishing on **Google Play**. No games are included; the app connects to your own RcadeStation server.

### RcadeStation desktop app (Windows, Linux, Steam Deck, then macOS)
- ✅ **Released as a beta in 0.6.0** for Windows and Linux: its own engine for every browser system plus PlayStation 2, GameCube, Wii and Dreamcast; xemu, RPCS3, Cemu and Eden for Xbox, PlayStation 3, Wii U and Nintendo Switch; streaming, saves synced, LAN Play, Discord Rich Presence. Still to do: DS wireless in LAN Play, Steam Deck and macOS, Flathub and AUR packages.
- **Play on this PC:** a small app you sign in to your own server with once. A "Play on this PC" button on a game page hands the game to the app, which runs the emulator natively on your own computer and graphics card, so the game runs at full native speed, with no streaming and no extra load on the server. Saves sync back to your server and appear in the same save history as browser play.
- **Bigger systems:** native play makes room for systems a browser can't run well: PlayStation 2 first, then GameCube / Wii, then PlayStation 3, using the established open-source emulators (PCSX2, Dolphin, RPCS3). BIOS and firmware come from your own console, as always.
- **Large games:** games are downloaded once and kept on the PC, with the oldest cleared out when space runs low. On your home network the app can read them straight from the server instead.
- The same app shows what you're playing on Discord (see *Discord Rich Presence*). Phones and tablets keep playing in the browser.

### Offline play (admin opt-in)
- Keep a few of your games available offline for flights and long trips. Offline copies are stored encrypted and only play inside RcadeStation, never as a downloadable file. They expire after a set time unless renewed online, admins can see and revoke them, and saves sync back when you reconnect.

### RetroAchievements: earn achievements while you play
- A full achievements runtime: unlocks, progress, Rich Presence, leaderboards, and offline unlocks that sync later.
- A **hardcore mode** that meets RetroAchievements' compliance rules (no loading save states, rewind, slow motion or cheats).
- RetroAchievements requires an emulator to be public for six months before it can apply for hardcore approval, so the application is planned for **mid-2027**. Until then, game pages show achievement sets and your progress.

### Someday (ideas parking lot)
Ideas we like that make most sense once RcadeStation has a bigger audience:
- **Play your real cartridges:** plug a USB cartridge reader (GBxCart, Retrode, Sanni) into your computer to copy your own cartridges, and to import the saves from them, right in the browser.
- **Tap a card to play:** NFC cards printed with box art. Tap one with your phone to start the game on the TV.
- **Where you left off:** coming back after a while shows your last screenshot, total play time and where you are in the game ("Water Temple, 6h in"), using RetroAchievements' Rich Presence descriptions.

---

## Already done

**0.6.0-beta:** The desktop app (beta) for Windows and Linux: every system natively, plus PlayStation 2 and 3, GameCube, Wii, Wii U, Dreamcast, Xbox and Nintendo Switch; big games start while they download; LAN Play (each player on their own console, over the server); lockstep online play for the app's heavy consoles; Discord Rich Presence; Couch Mode; library completeness for every system with a release list; Sound Test albums for games not in the library.

**0.5.0-beta:** Live translation for Japanese games (beta); Famicom, Super Famicom, Mark III, Mega Drive and Mega-CD as systems of their own; rollback multiplayer for Lynx, WonderSwan, 32X, Sega CD, PC-FX, 3DO and Jaguar, and arcade certified; faster cores on phones, tablets and older computers; a device benchmark; library folders watched for new games; search by the names games had elsewhere; Wikidata genres; Game Boy greens shader; Pokémon trades over the link cable fixed.

**0.4.0-beta:** Link cable over the internet for Game Boy / Color, Game Boy Advance, Game Gear and Neo Geo Pocket; 436 more arcade games (all of Neo Geo) play in sync online instead of streaming; no more crackling sound in online games; 3D view for NES games (beta); each system's own controller in the controller guide; 8BitDo SN30 Pro and M30; Core health charts.

**0.3.1-beta:** Rewind and a shorter game menu; arcade stick for touch controls (arcade and fighting games); console borders in one click; single-track .bin uploads; nightly boot tests and safe core updates (both optional); exact Famicom Disk System states; the controller selection stays on your game.

**0.3.0-beta:** Couch Mode (then called "Pass the controller": take turns on one game, like on the couch); controller guide; save safety (versioned saves, restore, two-device conflicts); phone layout, touch controls and install as an app; disc games stream instead of downloading first (PlayStation, Sega CD, Saturn, PC Engine CD, PSP); multi-disc sets; Library builders boards; a glossy CRT for watch mode; older browsers (Chrome 70+); every system listed from the start so contributors can fill it; new systems: ZX Spectrum, ZX81, Amstrad CPC, Commodore 128 and PET; MS-DOS and PS2 listed as in the works; Bluetooth Xbox pad fixes.

**0.2.0-beta:** Browser play for 38 systems; online multiplayer with rollback netcode on certified systems; watch mode with chat; TV mode (beta); CRT – Hyllian, CRT – Easymode and LCD shaders; time to beat; collection tracking with contributor uploads; ranks; RetroAchievements progress. See the [releases](https://github.com/RcadeStation/rcadestation/releases) for details.
