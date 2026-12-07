# RcadeStation roadmap

RcadeStation is in **beta**. The plan for the next stretch is simple: make it rock-solid, make slow cores fast, and make it a joy both for long-time emulation fans and for people opening a retro game site for the first time.

This is a living plan, not a promise of dates. Ideas and feedback are welcome in [Issues](https://github.com/RcadeStation/rcadestation/issues).

**Now** = being worked on · **Next** = up after that · **Later** = planned, further out

---

## Now

### Stability and trust
- **Save safety:** ✅ done: every in-game save is backed up as it reaches the server (thinned out over time to hourly, daily and weekly copies), the game page has a save history with Restore and Download, and when two devices change the same save both copies are kept and you choose which one to play. A game open on two devices also warns you, and offers to load the newer save.
- **Nightly boot tests:** every core boots a test game in a headless browser each night, so a broken core is caught before players find it.
- **Core health dashboard (admins):** opt-in reports on frame rate, audio stutter, crashes and boot failures per core and per game, to show where performance work matters most.

### A great mobile experience
- A fully responsive layout for phones and tablets, including the systems list, game pages, the player list and settings.
- Better on-screen touch controls, and **install as an app** (PWA) for a full-screen, app-like experience.

## Next

### Performance
- **Faster slow cores:** profiling and tuning the cores that struggle in the browser, starting with the heaviest systems.
- **Automatic quality settings:** measure the device on first play and choose sensible frame skip, shader and resolution settings, with a clear note when a game is too heavy for the device.
- **Instant loading:** cache cores and BIOS files in the browser, and start fetching a game's core as soon as its card opens.
- **Stream disc games on demand:** ✅ done for PlayStation, Sega CD, Saturn and PC Engine CD / TurboGrafx CD: games start in seconds, only the parts of the disc a game reads are fetched first, the rest downloads in the background, and the whole disc is kept on the device for the next launch. Still to come: PSP (its emulator reads the disc from a background thread, which needs a different approach) and future disc systems.
- **Device speed check:** a built-in test showing what a browser or device supports (graphics acceleration, WebAssembly features, threads).

### Easier for newcomers
- **Phone as a controller:** scan a QR code on the TV and your phone becomes a gamepad. No controller needed, and friends can join by scanning too.
- **Controller guide overlay:** hold a button in-game to see the original console's controller mapped onto yours, plus a one-line "how to play".
- **First-visit onboarding:** "Which consoles did you grow up with?" fills the home page with games from those systems.

### Community
- **Discord integration:** optional webhook posts to your server, like new lobbies with a join link, weekly challenges and new additions.
- **Friends and notifications:** follow players and get a nudge when a friend opens a lobby.
- **Share a clip:** save the last 30 seconds of gameplay as a video to share.

### Self-hosting
- **Setup check page:** a green tick for each item: HTTPS, TURN server, BIOS files, RetroAchievements and IGDB keys.
- **First-time setup guide and FAQ** for every integration.
- **One-click backup and restore** of the database and saves, and a notice when a new release is out.

## Later

### For enthusiasts
- **Multi-pass shaders:** unlocks CRT-Royale, Guest-Advanced, Mega Bezel and other multi-pass presets.
- **Run-ahead:** lower input latency on capable systems, with a latency and frame-time stats overlay.
- **ROM patches:** apply IPS/BPS patches at load time (fan translations, bug fixes, quality-of-life hacks) without touching the original game file.
- **Weekly challenge:** a featured game with the same starting point for everyone and a score or time leaderboard.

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

---

## Already done (0.2.0-beta)

Browser play for 38 systems; online multiplayer with rollback netcode on certified systems; watch mode with chat; TV mode (beta); CRT – Hyllian, CRT – Easymode and LCD shaders; time to beat; collection tracking with contributor uploads; ranks; RetroAchievements progress. See the [releases](https://github.com/RcadeStation/rcadestation/releases) for details.
