# RcadeStation roadmap

RcadeStation is in **beta**. The plan for the next stretch is simple: make it rock-solid, make slow cores fast, and make it a joy both for long-time emulation fans and for people opening a retro game site for the first time.

This is a living plan, not a promise of dates. Ideas and feedback are welcome in [Issues](https://github.com/RcadeStation/rcadestation/issues).

**Now** = being worked on · **Next** = up after that · **Later** = planned, further out

---

## Now

### Stability and trust
- **Save safety:** ✅ done: every in-game save is backed up as it reaches the server (thinned out over time to hourly, daily and weekly copies), the game page has a save history with Restore and Download, and when two devices change the same save both copies are kept and you choose which one to play. A game open on two devices also warns you, and offers to load the newer save.
- **Nightly boot tests:** every core boots a test game in a headless browser each night, so a broken core is caught before players find it.
  - **Safe core updates:** when an upstream core gets new commits, the nightly job rebuilds it with RcadeStation's patches and boot-tests it. The new build replaces the current one only if it passes.
  - **Speed regression check:** each core runs a fixed number of frames as fast as it can on the same machine every night. A build that's noticeably slower than the night before gets flagged. Real-world frame rate and audio stutter come from the core health dashboard below.
- **Core health dashboard (admins):** opt-in reports on frame rate, audio stutter, crashes and boot failures per core and per game, to show where performance work matters most.

### A great mobile experience
- A fully responsive layout for phones and tablets, including the systems list, game pages, the player list and settings.
- Better on-screen touch controls, and **install as an app** (PWA) for a full-screen, app-like experience.

## Next

### Performance
- **Faster slow cores:** profiling and tuning the cores that struggle in the browser, starting with the heaviest systems.
- **Automatic quality settings:** measure the device on first play and choose sensible frame skip, shader and resolution settings, with a clear note when a game is too heavy for the device.
- **Instant loading:** cache cores and BIOS files in the browser, and start fetching a game's core as soon as its card opens.
- **Stream disc games on demand:** ✅ done for PlayStation, Sega CD, Saturn, PC Engine CD / TurboGrafx CD and PSP: games start in seconds, only the parts of the disc a game reads are fetched first, the rest downloads in the background, and the whole disc is kept on the device for the next launch. (PSP's emulator fetches the pieces itself from its own threads.) Still to come: future disc systems.
- **Device speed check:** a built-in test showing what a browser or device supports (graphics acceleration, WebAssembly features, threads).

### Easier for newcomers
- **Phone as a controller:** scan a QR code on the TV and your phone becomes a gamepad. No controller needed, and friends can join by scanning too.
- **Controller guide overlay:** ✅ first version done: the original console's controller drawn beside the game menu, with a tag on every button showing which button on your controller (or keyboard) presses it, from your own bindings. Buttons light up as you press them. A full-size guide in the menu doubles as a button tester, and it pops up once the first time you play each system. Drawings for NES, SNES, Genesis, Game Boy, GBA, N64 and PS1 (and the systems that share their layouts); the rest get a list. Still to come: real per-game button names for arcade games, and a one-line "how to play".
- **First-visit onboarding:** "Which consoles did you grow up with?" fills the home page with games from those systems.

### Community
- **Discord integration:** optional webhook posts to your server, like new lobbies with a join link, weekly challenges and new additions.
- **Discord Rich Presence:** shows "Playing RcadeStation" on your Discord profile, with the game and system, its cover art, an elapsed-time counter and a "Join lobby" button when you host netplay. Browsers can't reach the Discord app on your computer, so a small optional tray app does it. You sign it in once, and it follows what your RcadeStation server already knows you're playing, so it works in any browser with no extension.
- **Friends and notifications:** follow players and get a nudge when a friend opens a lobby.
- **Share a clip:** save the last 30 seconds of gameplay to share, as a replay (see *Replays you can take over* below) with video export as an option.

### Self-hosting
- **Setup check page:** a green tick for each item: HTTPS, TURN server, BIOS files, RetroAchievements and IGDB keys.
- **First-time setup guide and FAQ** for every integration.
- **One-click backup and restore** of the database and saves, and a notice when a new release is out.

## Later

### For enthusiasts
- **Multi-pass shaders:** unlocks CRT-Royale, Guest-Advanced, Mega Bezel and other multi-pass presets.
- **Run-ahead:** lower input latency on capable systems, with a latency and frame-time stats overlay.
- **ROM patches:** apply IPS/BPS patches at load time (fan translations, bug fixes, quality-of-life hacks) without touching the original game file.
- **Room lighting follows the game:** the colors at the edges of the screen drive your room lights, like Philips Ambilight. Home Assistant comes first, since it already reaches Zigbee, Hue and most other smart bulbs. WLED light strips and Hue directly could follow.
- **Weekly challenge:** a featured game with the same starting point for everyone and a score or time leaderboard.

### Play together, in new ways
- **Link cable over the internet:** trade and battle in Pokémon, or play head-to-head Tetris, with a friend in another browser, as if a Game Boy link cable connected you. The link-cable data travels over the same connection netplay uses, through RcadeStation's patched cores. Game Boy and Game Boy Color first, Game Boy Advance after.
- **Pass the controller:** ✅ first version done: the community beats a game together in relay. Each player gets a turn (a set time or one level), then the save goes to the next person in the queue. Anyone can follow the run live in watch mode.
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

### RcadeStation for Android and Android TV
- **Android TV / Android app:** asks for your server's address and login, remote- and controller-friendly, using the system's Chrome engine.
- **Native cores on Android:** the emulators run as native code instead of in a browser engine, for much better speed on TV boxes and phones. Netplay and watching stay compatible with browser players.
- Publishing on **Google Play**. No games are included; the app connects to your own RcadeStation server.

### Offline play (admin opt-in)
- Keep a few of your games available offline for flights and long trips. Offline copies are stored encrypted and only play inside RcadeStation, never as a downloadable file. They expire after a set time unless renewed online, admins can see and revoke them, and saves sync back when you reconnect.

### RetroAchievements: earn achievements while you play
- A full achievements runtime: unlocks, progress, Rich Presence, leaderboards, and offline unlocks that sync later.
- A **hardcore mode** that meets RetroAchievements' compliance rules (no loading save states, rewind, slow motion or cheats).
- RetroAchievements requires an emulator to be public for six months before it can apply for hardcore approval, so the application is planned for **mid-2027**. Until then, game pages show achievement sets and your progress.

### Someday (ideas parking lot)
Ideas we like that make most sense once RcadeStation has a bigger audience:
- **Play your real cartridges:** plug a USB cartridge reader (GBxCart, Retrode, Sanni) into your computer to copy your own cartridges, and to import the saves from them, right in the browser.
- **Tap a card to play:** NFC cards printed with box art. Tap one with your phone to start the game on the TV, with the phone as the controller.
- **Where you left off:** coming back after a while shows your last screenshot, total play time and where you are in the game ("Water Temple, 6h in"), using RetroAchievements' Rich Presence descriptions.

---

## Already done

**0.3.0-beta:** Pass the controller (relay playthroughs); controller guide; save safety (versioned saves, restore, two-device conflicts); phone layout, touch controls and install as an app; disc games stream instead of downloading first (PlayStation, Sega CD, Saturn, PC Engine CD, PSP); multi-disc sets; Library builders boards; a glossy CRT for watch mode; older browsers (Chrome 70+); every system listed from the start so contributors can fill it; new systems: ZX Spectrum, ZX81, Amstrad CPC, Commodore 128 and PET; MS-DOS and PS2 listed as in the works; Bluetooth Xbox pad fixes.

**0.2.0-beta:** Browser play for 38 systems; online multiplayer with rollback netcode on certified systems; watch mode with chat; TV mode (beta); CRT – Hyllian, CRT – Easymode and LCD shaders; time to beat; collection tracking with contributor uploads; ranks; RetroAchievements progress. See the [releases](https://github.com/RcadeStation/rcadestation/releases) for details.
