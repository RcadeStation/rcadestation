<p align="center"><img src="frontend/public/logo-full.png" width="160" alt="RcadeStation"></p>

<h1 align="center">RcadeStation</h1>

<p align="center"><b>Your own retro game library, in the browser, with friends.</b><br>
Self-hosted. Point it at your own game folders (local or on a network share) and play from any browser, with a controller, alone or online with lag-free rollback netplay.</p>

<p align="center"><i>Public beta (0.6.0-beta). Feedback and bug reports welcome.</i><br>
<a href="https://discord.gg/5yS9CZftSW"><b>Join the RcadeStation Discord</b></a> for help, news and people to play with.</p>

<p align="center"><img src="docs/screenshots/home.webp" width="900" alt="The home page: a daily pick with why it was chosen, live rooms and discovery shelves"></p>

## Highlights

- **Lag-free online multiplayer.** Every player runs the game on their own machine; inputs are exchanged and late ones are fixed with *rollback*, so playing together feels like playing alone. Systems marked ★ are **RcadeStation Certified**: their cores are patched and tested so both machines stay frame-for-frame identical.
- **Live translation for Japanese games (beta).** Press F6 in a Japanese game and its text turns into English in the game's own text box, letters and colours, under your CRT shader: dialogue, menus, names, text that types out or scrolls. It reads the screen, so it works on every system, and each line is translated once and kept for everyone on your server. Bring a free DeepL key or your own model (Ollama).
- **Sound Test.** A chip-music jukebox for your games' soundtracks: the music plays on emulation of the console's own sound chips, with a live scope for every channel, radio stations, playlists and a queue. Rip a soundtrack straight from a game you own (arcade, Mega Drive, Super Nintendo, Master System and more), and track names are suggested from MusicBrainz and Wikipedia.
- **Desktop app (beta) for Windows and Linux.** The same site in an app that plays the heavier consoles natively on your PC: GameCube, Wii, PlayStation 2 and Dreamcast in its own engine, Xbox, PlayStation 3, Wii U and Nintendo Switch through xemu, RPCS3, Cemu and Eden, which it installs and sets up for you. Games stream from your server and start while they download, and saves sync like everywhere else. [More below](#desktop-app-beta).
- **Couch Mode.** Couch gaming with your friends, like in the 80s and 90s: one of you plays, then hands the controller to the next. Friends queue up and take turns on the same game (timed, or hand off when you're ready), the game travels from player to player as a save, and everyone else can watch live and chat, with the chat shown in the player's game.
- **Controller guide.** The console's original controller drawn next to the one in your hands: press a button and it lights up on both, so you always know which button is which. Doubles as a button tester, and pops up the first time you play each system.
- **Watch anyone's game.** Spectate from the player list on a glossy black CRT that reflects the game on its bezel (a port of the Mega Bezel reflection shader), and chat with the player while they play.
- **TV mode (beta).** A couch-friendly crossbar interface, driven entirely by a controller: categories by maker, search with an on-screen keyboard, triggers jump letter to letter.
- **Phones and tablets.** Install RcadeStation as an app on your phone or tablet: games fill the screen, touch pads sit beside the picture in landscape, the back gesture steps through the game menu, and the heaviest systems start on lighter settings.
- **CRT and LCD looks.** TV and monitor consoles start on **CRT – Easymode**; **CRT – Hyllian** (a one-pass port of libretro's crt-hyllian with its Sony Wega color LUT), zFast and others are a click away, per system or for everything. Handhelds get LCD shaders, including a Game Boy dot-matrix screen, and can play inside a picture of the console ([handheld borders](#handheld-console-borders)).
- **How long to beat.** Every game card shows *Main story*, *Main + extra* and *Completionist* times from RetroAchievements' tracked play sessions and IGDB, with a link to HowLongToBeat.
- **Controls your way.** Remap any console button per system, and give a console button several controller buttons at once (A **and** Y as Genesis B).
- **Your folders, your names.** Add an SMB share or a mounted folder and tell RcadeStation which folder is which system. Nothing has to be renamed. Box art, screenshots and details come from the open libretro databases: no API keys.
- **A library you can explore.** A daily pick with a reason it suits you, discovery shelves, favorites by system, Boxes / Icons / Details views, genre bubbles, and for arcade: **Arcade Legends** (Pac-Man, Galaga, Street Fighter II…), series and decades.
- **Library completeness.** Each system shows how much of its official home-region library you have, and what's missing.
- **Contributors.** People you trust can add a missing game by uploading their own dump; it's only accepted if it matches No-Intro's checksum for that exact release.
- **Accounts and ranks.** Per-player saves with automatic backups and a save history (restore any earlier save, and a warning when two devices change the same save), save states with screenshots, play time and settings. Admins, curators and contributors, with rank names and colors you choose. The player list groups everyone by rank, and admins change a rank right from a player's card.
- **Hardcore-safe.** No cheats, no memory editors, no code patching. Built with [RetroAchievements](https://retroachievements.org) hardcore mode in mind.

<table>
<tr>
<td><img src="docs/screenshots/system-page.webp" alt="Super Nintendo page with collection progress, console facts and the player list grouped by rank"></td>
<td><img src="docs/screenshots/arcade-legends.webp" alt="Arcade page showing Arcade Legends, the most famous cabinets first"></td>
</tr>
<tr>
<td><img src="docs/screenshots/translation-ja.webp" alt="Dragon Quest VI (Super Famicom) as it was released in Japan: a party around a campfire, and the line お！ふたりとも もう起きてたか！ in the text box"></td>
<td><img src="docs/screenshots/translation-en.webp" alt="The same moment with live translation on: the text box now reads &quot;Oh! You two are already awake!&quot; in the game's own font"></td>
</tr>
<tr>
<td><img src="docs/screenshots/watch.webp" alt="Watching a friend play Super Mario Bros. 3 on a glossy black CRT that reflects the game, with chat, the systems list and the player list"></td>
<td><img src="docs/screenshots/lobby-modes.webp" alt="Create a lobby: Multiplayer, Link cable, LAN Play and Couch Mode, with Ghost race coming soon"></td>
</tr>
<tr>
<td colspan="2"><img src="docs/screenshots/link-cable-players.webp" alt="Link Cable Support: two Game Boys joined by a link cable, Pokémon Red and Pokémon Blue, two players online about to trade Pikachu for Charmander"></td>
</tr>
<tr>
<td><img src="docs/screenshots/crt-hyllian.webp" alt="Castlevania: Bloodlines title screen through the CRT – Hyllian shader, at 4:3"></td>
<td><img src="docs/screenshots/gameboy-dmg.webp" alt="Link's Awakening on the Game Boy dot-matrix LCD shader"></td>
</tr>
<tr>
<td><img src="docs/screenshots/controller-guide.webp" alt="Controller guide: pressing A and right on an Xbox controller lights up B and right on the Super Nintendo controller it plays as"></td>
<td><img src="docs/screenshots/tv-mode.webp" alt="TV mode crossbar"></td>
</tr>
<tr>
<td><img src="docs/screenshots/sound-test.webp" alt="Sound Test playing Alisia Dragoon's Stage 1-1 (Mega Drive), with a live scope for each of the YM2612's six FM channels, its PCM channel and the PSG"></td>
<td><img src="docs/screenshots/sound-test-discover.webp" alt="Sound Test's Discover page: soundtracks by the same composers, Hiroshi Kawaguchi and Izuho Numata, and the server's most played"></td>
</tr>
<tr>
<td><img src="docs/screenshots/details-view.webp" alt="Details view with stats per game"></td>
<td><img src="docs/screenshots/time-to-beat.webp" alt="A game card with Main story, Main + extra and Completionist times"></td>
</tr>
</table>

## Systems

| Status | Systems |
|---|---|
| ★ **Certified**: lag-free online multiplayer, watch mode | NES / Famicom, Famicom Disk System, SNES / Super Famicom, Nintendo 64, Game Boy, Game Boy Color, Game Boy Advance, Virtual Boy, SG-1000, Master System / Mark III, Genesis / Mega Drive, Sega CD / Mega-CD, 32X, Game Gear, PlayStation, PC Engine / TurboGrafx-16, PC Engine CD / TurboGrafx-CD, SuperGrafx, PC-FX, 3DO, Neo Geo Pocket / Color, WonderSwan / Color, Atari 2600, 5200 and 7800, Atari Lynx, Atari Jaguar, ColecoVision |
| ★ **Arcade** (FinalBurn Neo) | Certified rollback multiplayer on about 3,000 romsets: Capcom CPS-1 / CPS-2, Konami, Neo Geo and more than a dozen other boards, each verified to stay exactly in sync; other boards play online by streaming |
| **Playable** (single player and streamed multiplayer; not yet certified) | Saturn, Nintendo DS (DeSmuME), Commodore 64 / 128 / VIC-20 / Plus/4 / PET / Amiga, ZX Spectrum, ZX81, Amstrad CPC, PSP (needs HTTPS and a fast PC) |

| **Desktop app** (beta, Windows and Linux) | GameCube, Wii, PlayStation 2, Dreamcast (online in lockstep), Xbox, PlayStation 3, Wii U, Nintendo Switch; LAN Play for PSP, Xbox, GameCube, PS2, PS3, Wii U, Dreamcast and Switch |

Japan's own versions of the NES, SNES, Master System, Genesis and Sega CD (Famicom, Super Famicom, Mark III, Mega Drive, Mega-CD) are systems of their own, so their games can have folders of their own; they play on the same emulators.

Every playable system is listed from the start, even before you have games for it: its page shows what's missing, and people with the contributor rank can add games they own (an admin can turn this off in **Settings → Site**).

Some systems need BIOS files dumped from your own hardware. **RcadeStation includes no games or BIOS files and never downloads them.**

## Install

### Docker Compose (ZimaOS, CasaOS, Unraid, TrueNAS, any Docker host)

```yaml
services:
  rcadestation:
    image: ghcr.io/rcadestation/rcadestation:latest
    container_name: rcadestation
    restart: unless-stopped
    ports:
      - "8686:8080"
    volumes:
      - ./data:/data                      # database, art, saves, states, BIOS, cores
      # - /path/to/roms:/roms:ro          # optional; SMB shares can be added in the web setup instead

  # optional: one-click updates from the app (see "Updating" below)
  rcadestation-updater:
    image: ghcr.io/rcadestation/rcadestation:latest
    container_name: rcadestation-updater
    restart: unless-stopped
    command: ["python", "-m", "app.updater"]
    environment:
      - RCADE_TARGET=rcadestation
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - ./data:/data:ro
    healthcheck:
      disable: true
```

```sh
docker compose up -d
```

Open `http://<your-server>:8686` and follow the setup wizard:

1. Create the admin account.
2. Add where your games are: an SMB share (server, share, optional sub-folder, user and password) or a folder mounted at `/roms`.
3. Match folders to systems. Each one is pre-filled from the folder name; change or untick anything that's wrong.
4. BIOS: point at the folder with your BIOS dumps (recognized by name and copied in), or upload them.
5. Scan. Games appear as soon as the scan finishes; artwork keeps loading in the background.

The image includes the RcadeStation-patched cores; they're installed into `data/cores` on first start.

### Updating

When a new version is released, admins see **Update available** in the app with the release notes. **Install update** downloads the new image and restarts RcadeStation on it, keeping everything; the page reloads when it's back (games pause for about a minute). **Later** hides the notice until the next version. Settings → Site has the same controls and a switch for the automatic check.

One-click install needs the small `rcadestation-updater` helper from the compose file above. It has access to Docker, so it publishes no ports, only answers RcadeStation (with a secret kept in the data folder) and can only update the RcadeStation container; if the new version doesn't start, it restores the old one. Prefer to do it yourself? Leave the helper out and run `docker compose pull && docker compose up -d`.

### Release schedule

Updates come out **once a week, on Saturdays**, as one bigger release instead of lots of small ones. Each week the bug reports and ideas from the Discord's **#bug-reports** and **#feature-ideas** channels and from GitHub Issues are reviewed and tested, then either included in that week's release or not. Every release is checked by a person before it goes out, so now and then one slips a day or a week. Urgent fixes (lost saves, security) don't wait for Saturday.

Version numbers: the weekly releases count up the last number (0.3.1, 0.3.2…). A big new feature bumps the middle one (0.4.0).

### Nightly boot tests (optional)

The repository's full [`docker-compose.yml`](docker-compose.yml) (not the shorter one above) also has an optional `rcadestation-boottest` service: headless Chromium (about 1 GB) that boots one game per system every night and shows the results, with a picture from each game, in Settings → Boot tests. Start it with `docker compose --profile boottest up -d`. It publishes no ports and only reads the data folder (for its shared secret). In the browser it plays as a read-only visitor that can't change anything, so tests never touch saves or play statistics.

The update check is the only request RcadeStation makes on its own (to `api.github.com`, every few hours); you can turn it off in Settings → Site.

### Build from source

```sh
git clone https://github.com/RcadeStation/rcadestation
cd rcadestation
docker compose up -d --build
```

A source build uses the standard EmulatorJS cores unless you add the patched ones: download `rcade-cores.tar.gz` from a release and unpack it into `cores/dist/bundle/` before building (or build them yourself, see `cores/build.sh`).

## HTTPS and remote access

Browsers limit some features on plain `http://` pages that aren't `localhost`:

| Feature | http on your LAN | https |
|---|---|---|
| Library, accounts, most systems, multiplayer | ✓ | ✓ |
| Controllers (Gamepad API) | Chrome/Edge ✓ (Firefox requires https) | ✓ |
| PSP (needs threads / SharedArrayBuffer) | ✗ | ✓ |

The simplest way to get HTTPS is a reverse proxy (Caddy, Nginx Proxy Manager, Traefik) or a **Cloudflare Tunnel** pointing a hostname at `http://<server>:8686`. RcadeStation already sends the cross-origin isolation headers threaded cores need.

**Opening it to the internet?** Keep sign-ups closed (the default) or invite people you know, use strong passwords, and use a read-only account for your SMB share. Sign-in attempts are rate-limited.

### Sound and controllers

Browsers block audio until you interact with the page with a mouse, keyboard or touch; a controller press doesn't count. If a game starts silent, click once or press a key. On a dedicated TV PC you can start Chrome with `--autoplay-policy=no-user-gesture-required`.

Controller: press **Guide/Home** (or hold **Select + Start**, or press Esc) in a game for the RcadeStation menu: save states, shaders, core options, disc swap, fast forward and more.

## Online multiplayer

Host a room from **Multiplayer**, pick a game and invite people from the player list (or share the room). On ★ systems everyone runs the game locally with rollback; other systems stream the host's game. Peers connect directly (WebRTC); for players behind strict NATs, add a TURN server in **Settings → Site**.

**Couch Mode** (in **Multiplayer → Create**) starts a couch session instead: people join a queue and take turns playing the same game, with timed turns or hand-off-when-ready, and either a fixed order or whoever grabs the controller next. The game moves between players as a save state plus the in-game save, checkpointed every 2 minutes, so a closed tab loses little. Turns never touch anyone's own saves.

## Desktop app (beta)

Download it from your server's **Desktop app** page (Windows installer or zip; Linux AppImage, .deb or .rpm). It signs in to your server, shows the same library and updates itself. Big games start while they download; at home the app fetches them straight from the server on your network, and what a game reads as it starts is fetched up front for the next player. On Windows the installer offers WinFsp, a free driver the emulator programs stream games through.

- **Its own engine** plays GameCube, Wii, PlayStation 2 and Dreamcast (Dolphin, LRPS2 and Flycast cores) and every system the browser plays. Online, the heavy consoles run in **lockstep**: both players' PCs run the game and swap controller inputs a few frames ahead, with a check that they stay identical.
- **Emulators of their own** for Xbox (xemu), PlayStation 3 (RPCS3), Wii U (Cemu) and Nintendo Switch (Eden): the app installs them, keeps them up to date, sets up your controllers and syncs their saves with your server. Online, the host's game streams to the others.
- **LAN Play** links everyone's own console over the server, as if the consoles shared one network: PSP ad hoc, Xbox System Link, GameCube and PS2 LAN modes, PS3 online through RPCN, Wii U online through Pretendo, and Switch local wireless through an Eden room the server runs. Dreamcast games go online through DCNet. Each player sees their own screen, like a LAN party. No ports to forward.
- **BIOS and keys** come from your own hardware only, uploaded by an admin in **Settings → BIOS**: the Xbox's BIOS (for its boot animation too), the PS2 BIOS, the Switch's `prod.keys`. Nothing is downloaded for you.

Tested so far: lockstep on all four engine consoles between two PCs; PS2 LAN (Star Wars Battlefront II) and Xbox System Link games between two PCs; PSP ad hoc; Switch rooms between two copies of Eden. Still waiting for a human test: GameCube LAN racing, Switch local-wireless games, Dreamcast online. DS wireless doesn't work yet (players join, then the game reports an error).

## Live translation

An admin picks a translation service in **Settings → Site → Translation**: [DeepL](https://www.deepl.com/pro-api) (its free API plan covers 500,000 characters a month), or any OpenAI-compatible model, including one you run yourself with Ollama. Then press **F6** in a Japanese game, or choose **Translate to English** in the game menu. **Replace** draws the English over the Japanese; **Subtitles** keeps the Japanese and shows the English in a bar under the picture. Text is read from the picture by the server (Famicom and Disk System games learn their own letters as you play), and every line is translated once and kept for everyone. **Report a translation problem** in the game menu sends the screen in.

## RetroAchievements

Link your account in **Settings → RetroAchievements** with your username and Web API key (retroachievements.org → Settings → Keys). Each game's page then shows its achievement set and your progress, matched by ROM hash (cartridge systems for now). Unlocking achievements in RcadeStation will come once the integration is approved by the RetroAchievements team.

## Time to beat

Game cards show how long a game takes, from official APIs only, each game looked up once and cached:

- **RetroAchievements** (Main story, Completionist): median times from players' tracked sessions. Uses the viewer's linked account, or a site-wide account an admin sets in **Settings → Site** so everyone gets times. A free RetroAchievements account works.
- **IGDB** (fills Main + extra and gaps, only when its numbers look trustworthy): create a free app at [dev.twitch.tv/console/apps](https://dev.twitch.tv/console/apps) (OAuth redirect `http://localhost`, confidential client) and paste its Client ID and Secret in **Settings → Site**.

Every card also links to HowLongToBeat's search for the game. Without either key, only that link is shown.

## Handheld console borders

Game Boy, Game Boy Color, Game Boy Advance, Game Gear, Neo Geo Pocket Color, WonderSwan / Color, Lynx, Virtual Boy and PSP games can play inside a picture of the console, at a whole-number scale that keeps LCD shaders sharp. The pictures carry the console makers' logos, so **RcadeStation doesn't include them**. Instead, **Settings → Systems → Download console borders** fetches them onto your server from libretro's GitHub (the same pictures RetroArch uses, pinned and checksum-checked). They're on by default once they're there; players can turn them off per system in the in-game Display menu (or F3). You can also put the files in `data/media/overlays/handheld/` yourself:

| File | Where it comes from |
|---|---|
| `dmg-border-square-4x.png`, `color-border-square-4x.png`, `gba-border-square-4x.png`, `gg-border-square-4x.png`, `ngpc-border-square-4x.png` | libretro [slang-shaders](https://github.com/libretro/slang-shaders), `handheld/console-border/resources/` |
| `Bandai-WonderSwan-{Horizontal,Vertical}-Bezel-16x9-2560x1440.webp`, `Bandai-WonderSwan-Color-{Horizontal,Vertical}-Bezel-16x9-2560x1440.webp`, `Atari-Lynx-Horizontal-Bezel-16x9-2560x1440.webp`, `Nintendo-Virtual-Boy-Bezel-16x9-2560x1440.webp` | libretro [overlay-borders](https://github.com/libretro/overlay-borders), Nosh01 1440 Plain set, converted to WebP under these names |
| `psp border.png` | libretro slang-shaders, as above |
| `dsi-border.webp` (DS) | not on libretro's GitHub: add your own DS border (a 2240x2320 picture with the screens' hole) if you have one |
| `psp-border-clean.webp` | slang-shaders' PSP console border (same folder as above), converted to WebP under this name |

Without a picture, the game simply plays full size.

## Known issues and roadmap

- Saturn, DS and N64 are still too heavy for older tablets (Galaxy Tab S4 class): they play, but below full speed. Saturn doesn't play online with rollback yet (it streams).
- Amiga games in .ipf form don't start; use .adf.
- PSP needs HTTPS and a fast PC, and heavier games can still be too slow in a browser.
- MS-DOS and PlayStation 2 are in the works: they're listed grayed out, but their games can't be played yet. EmulatorJS 4.2.3's DOSBox Pure core can't start games, and the 4.3.0-pre core runs most games but crashes on some (Quake); no browser PS2 emulator is stable enough yet.
- Disc games (PlayStation, Sega CD…) can't be uploaded by contributors yet.

See **[ROADMAP.md](ROADMAP.md)** for what's planned: nightly core tests, faster cores, an Android TV app, offline play, and earning RetroAchievements in hardcore mode.

## Support RcadeStation

RcadeStation is free and open source, made in spare time. If you enjoy it, you can help keep it going on **[Ko-fi](https://ko-fi.com/rcadestation)** ♥

Questions, setup help, or just want to find people to play with? Join the **[RcadeStation Discord](https://discord.gg/5yS9CZftSW)**.

See [CONTRIBUTING.md](CONTRIBUTING.md) to help, and [SECURITY.md](SECURITY.md) to report a security problem.

## Development

```sh
# backend
cd backend && python -m venv .venv && .venv/bin/pip install -r requirements.txt
RCADE_DATA=./data .venv/bin/uvicorn app.main:app --reload --port 8080

# frontend (proxies /api to :8080)
cd frontend && npm install && npm run dev
```

EmulatorJS is not committed. The Dockerfile downloads the pinned release (`EJS_VERSION`). For local frontend work, extract it to `backend/emulatorjs/`.

### Layout

```
backend/app/
  main.py         app, auth endpoints, static files, isolation headers
  systems.py      system catalog: cores, extensions, BIOS, folder-name hints
  storage.py      local folder + SMB (smbprotocol, no mounts or privileges)
  scanner.py      folder walk, cue/m3u/multi-disc grouping
  scraper.py      libretro-thumbnails + libretro-database matching
  api_library.py  browsing, ROM streaming, saves, states, play time
  saves.py        in-game save history, pruning and two-device conflicts
  api_admin.py    setup wizard + admin endpoints
  api_contrib.py  ranks and contributor uploads (verified against No-Intro)
  beat.py         time to beat (RetroAchievements medians, IGDB via igdb.py)
  psp.py          PSP disc IDs, to find a game's memory-stick saves
  lobby.py        live connection: presence, lobbies, chat, watch
  cores.py        which systems have RcadeStation-patched (rollback) cores
  arcade_meta.py  arcade genre / series / Arcade Legends from FBNeo's driver list
  boottest.py     nightly boot tests: schedule, test games, results (runner: tools/boottest)
cores/            patches + build scripts for the rollback-ready cores
frontend/src/
  App.svelte      shell + routing
  lib/gamepad.js  spatial controller navigation
  player/         in-game page: EmulatorJS bridge, overlay menu, rollback netcode (sync.js)
  components/TvShell.svelte   TV mode (crossbar)
```

## How it's made

RcadeStation's code is written with AI help, with [Claude Code](https://claude.com/claude-code) as a coding partner. What goes in is decided by a person, and every release is play-tested by a person before it ships. The RcadeStation logo is not AI-generated: it was made by hand in 2019.

## Credits and licenses

- **CRT – Hyllian**: a single-pass port of Hyllian's crt-hyllian (libretro, MIT) with its Sony Wega 29FA310 color LUT. See `frontend/public/shaders/crt-hyllian/README.md`.
- **Game Boy dot matrix shader**: a single-pass port of Harlequin's "Gameboy Classic Shader" (libretro glsl-shaders, GPL-3+), with its background texture. See `frontend/public/shaders/gameboy/README.md`.

RcadeStation is released under the **GPL-3.0**.

- [EmulatorJS](https://github.com/EmulatorJS/EmulatorJS) (GPL-3.0) and the [libretro](https://github.com/libretro) cores it ships; each core keeps its own license.
- Patched cores in `cores/` keep their own licenses: FCEUmm, Genesis Plus GX, Beetle PCE/PC-FX/NGP/WonderSwan/VB, Gambatte, mGBA, PCSX ReARMed, Mupen64Plus-Next, DeSmuME, Yabause, Virtual Jaguar, VICE, PUAE, PPSSPP, Stella 2014, ProSystem, a5200 and Gearcoleco are GPL; Handy is under a zlib-style license; **FinalBurn Neo, Snes9x, PicoDrive and Opera (3DO, from FreeDO) are free for non-commercial use only**. RcadeStation's changes to them are listed in `cores/patches/`.
- Arcade genres, series and boards come from FinalBurn Neo's own driver list (`backend/app/fbneo_meta.json`, made by `cores/tools/fbneo_meta.py`).
- The watch page's CRT (`frontend/src/lib/megabezel.js`) is a WebGL2 port of the generated bezel, frame and screen reflections of [HyperspaceMadness's Mega Bezel Reflection Shader](https://github.com/HyperspaceMadness/Mega_Bezel) (GPL-3.0), from libretro's [slang-shaders](https://github.com/libretro/slang-shaders/tree/master/bezel/Mega_Bezel), with its default settings; its corner mask comes from cgwg's crt-geom (GPL).
- Artwork from [libretro-thumbnails](https://github.com/libretro-thumbnails), metadata from [libretro-database](https://github.com/libretro/libretro-database); genres where libretro-database has none, and the names games had in other regions, from [Wikidata](https://www.wikidata.org) (CC0).
- System icons: [retroarch-assets](https://github.com/libretro/retroarch-assets) XMB "monochrome" set by the libretro team (CC BY 4.0).
- Hardware photos: Wikimedia Commons, mostly by Evan Amos (public domain). Per-image credits are below and in `frontend/public/systems/credits.json`.
- Fonts: Outfit and Orbitron (SIL Open Font License).
- Kana reference shapes for live translation (`frontend/src/player/kana_ref.json`): from Num Kadoma's [Misaki font](https://littlelimit.net/misaki.htm) (free software: "unlimited permission is granted to use, copy, and distribute it, with or without modification, either commercially and noncommercially").
- Reading game text from its picture for live translation (`backend/app/ocr.py`, `screenocr.py`): [RapidOCR](https://github.com/RapidAI/RapidOCR) with [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)'s PP-OCRv5 and PP-OCRv6 text detection and recognition models, both Apache-2.0, running on the server's processor.

<details><summary>Hardware photo credits</summary>

| System | File | Author | License |
|---|---|---|---|
| `32x` | [Sega-Genesis-Model2-32X.png](https://commons.wikimedia.org/wiki/File:Sega-Genesis-Model2-32X.png) | Evan-Amos | Public domain |
| `3do` | [3DO-FZ1-Console-Set.png](https://commons.wikimedia.org/wiki/File:3DO-FZ1-Console-Set.png) | Evan-Amos | CC BY-SA 3.0 |
| `a2600` | [Atari-2600-Wood-4Sw-Set.png](https://commons.wikimedia.org/wiki/File:Atari-2600-Wood-4Sw-Set.png) | Evan-Amos | Public domain |
| `a5200` | [Atari-5200-4-Port-wController-L.jpg](https://commons.wikimedia.org/wiki/File:Atari-5200-4-Port-wController-L.jpg) | Evan-Amos | Public domain |
| `a7800` | [Atari-7800-Console-Set.png](https://commons.wikimedia.org/wiki/File:Atari-7800-Console-Set.png) | Evan-Amos | CC BY-SA 3.0 |
| `amiga` | [Amiga500 system.jpg](https://commons.wikimedia.org/wiki/File:Amiga500_system.jpg) | Bill Bertram | CC BY-SA 2.5 |
| `arcade` | [FunspotMuseum3.JPG](https://commons.wikimedia.org/wiki/File:FunspotMuseum3.JPG) | Found5dollar | CC BY-SA 3.0 |
| `c128` | [Commodore-128.jpg](https://commons.wikimedia.org/wiki/File:Commodore-128.jpg) | Evan-Amos | CC BY-SA 3.0 |
| `c64` | [Commodore-64-Computer-FL.png](https://commons.wikimedia.org/wiki/File:Commodore-64-Computer-FL.png) | Evan-Amos | Public domain |
| `coleco` | [ColecoVision-wController-L.png](https://commons.wikimedia.org/wiki/File:ColecoVision-wController-L.png) | OliverGalvin | CC0 |
| `cpc` | [Amstrad CPC464.jpg](https://commons.wikimedia.org/wiki/File:Amstrad_CPC464.jpg) | Bill Bertram | CC BY-SA 2.5 |
| `dos` | [DeskPro 386S.jpg](https://commons.wikimedia.org/wiki/File:DeskPro_386S.jpg) | MBlairMartin | CC BY-SA 4.0 |
| `fds` | [Nintendo-Famicom-Disk-System.png](https://commons.wikimedia.org/wiki/File:Nintendo-Famicom-Disk-System.png) | Evan-Amos | Public domain |
| `gb` | [Game-Boy-FL.png](https://commons.wikimedia.org/wiki/File:Game-Boy-FL.png) | Transfrom JPEG version and remove white background. Original by Evan-Amos. | Public domain |
| `gba` | [Nintendo-Game-Boy-Advance-Purple-FL.png](https://commons.wikimedia.org/wiki/File:Nintendo-Game-Boy-Advance-Purple-FL.png) | Evan-Amos | Public domain |
| `gbc` | [Game-Boy-Color-Purple.png](https://commons.wikimedia.org/wiki/File:Game-Boy-Color-Purple.png) | Evan-Amos | Public domain |
| `gg` | [Game-Gear-Handheld.jpg](https://commons.wikimedia.org/wiki/File:Game-Gear-Handheld.jpg) | Evan-Amos | Public domain |
| `jaguar` | [Atari-Jaguar-Console-Set.png](https://commons.wikimedia.org/wiki/File:Atari-Jaguar-Console-Set.png) | Evan-Amos | CC BY-SA 3.0 |
| `lynx` | [Atari-Lynx-I-Handheld.png](https://commons.wikimedia.org/wiki/File:Atari-Lynx-I-Handheld.png) | Evan-Amos | Public domain |
| `md` | [Sega-Genesis-Mk2-6button.png](https://commons.wikimedia.org/wiki/File:Sega-Genesis-Mk2-6button.png) | Original by Evan-AmosDerivative version by ReneeWrites | CC BY 4.0 |
| `n64` | [N64-Console-Set.png](https://commons.wikimedia.org/wiki/File:N64-Console-Set.png) | Evan-Amos | Public domain |
| `nds` | [Nintendo-DS-Fat-Blue.png](https://commons.wikimedia.org/wiki/File:Nintendo-DS-Fat-Blue.png) | Evan-Amos | Public domain |
| `nes` | [NES-Console-Set.png](https://commons.wikimedia.org/wiki/File:NES-Console-Set.png) | Evan-Amos | Public domain |
| `ngp` | [Neo-Geo-Pocket-Anthra-Left.png](https://commons.wikimedia.org/wiki/File:Neo-Geo-Pocket-Anthra-Left.png) | Evan-Amos | CC0 |
| `ngpc` | [Neo-Geo-Pocket-Color-Blue-Left.png](https://commons.wikimedia.org/wiki/File:Neo-Geo-Pocket-Color-Blue-Left.png) | Evan-Amos | CC0 |
| `pce` | [TurboGrafx16-Console-Set.png](https://commons.wikimedia.org/wiki/File:TurboGrafx16-Console-Set.png) | Evan-Amos | Public domain |
| `pcecd` | [NEC-TurboGrafx-16-CD-FL.png](https://commons.wikimedia.org/wiki/File:NEC-TurboGrafx-16-CD-FL.png) | Evan-Amos | Public domain |
| `pcfx` | [NEC-PC-FX-FR.jpg](https://commons.wikimedia.org/wiki/File:NEC-PC-FX-FR.jpg) | Evan-Amos | Public domain |
| `pet` | [Commodore 2001 Series-IMG 0448b.jpg](https://commons.wikimedia.org/wiki/File:Commodore_2001_Series-IMG_0448b.jpg) | Rama & Musée Bolo | CC BY-SA 2.0 fr |
| `plus4` | [Commodore Plus-4.jpg](https://commons.wikimedia.org/wiki/File:Commodore_Plus-4.jpg) | Jumbo1435 | CC BY-SA 3.0 |
| `psp` | [Psp-1000.jpg](https://commons.wikimedia.org/wiki/File:Psp-1000.jpg) | Evan-Amos | Public domain |
| `psx` | [PSX-Console-wController.png](https://commons.wikimedia.org/wiki/File:PSX-Console-wController.png) | Evan-Amos | Public domain |
| `saturn` | [Sega-Saturn-Console-Set-Mk1.png](https://commons.wikimedia.org/wiki/File:Sega-Saturn-Console-Set-Mk1.png) | Evan-Amos | Public domain |
| `segacd` | [Sega-CD-Model2-Set.png](https://commons.wikimedia.org/wiki/File:Sega-CD-Model2-Set.png) | Evan-Amos | Public domain |
| `sg1000` | [Sega-SG-1000-Console-Set.jpg](https://commons.wikimedia.org/wiki/File:Sega-SG-1000-Console-Set.jpg) | Evan-Amos | Public domain |
| `sgx` | [NEC-PC-Engine-SuperGrafx-Console.jpg](https://commons.wikimedia.org/wiki/File:NEC-PC-Engine-SuperGrafx-Console.jpg) | Evan-Amos | CC BY-SA 3.0 |
| `sms` | [Sega-Master-System-Set.png](https://commons.wikimedia.org/wiki/File:Sega-Master-System-Set.png) | Evan-Amos | Public domain |
| `snes` | [SNES-Mod1-Console-Set.jpg](https://commons.wikimedia.org/wiki/File:SNES-Mod1-Console-Set.jpg) | Evan-Amos | Public domain |
| `vb` | [Virtual-Boy-Set.png](https://commons.wikimedia.org/wiki/File:Virtual-Boy-Set.png) | Evan-Amos | Public domain |
| `vic20` | [Commodore-VIC-20-FL.png](https://commons.wikimedia.org/wiki/File:Commodore-VIC-20-FL.png) | OliverGalvin | CC0 |
| `ws` | [WonderSwan-Black-Left.png](https://commons.wikimedia.org/wiki/File:WonderSwan-Black-Left.png) | Evan-Amos | CC0 |
| `wsc` | [WonderSwan-Color-Blue-Left.png](https://commons.wikimedia.org/wiki/File:WonderSwan-Color-Blue-Left.png) | Evan-Amos | CC0 |
| `zx81` | [Sinclair-ZX81.png](https://commons.wikimedia.org/wiki/File:Sinclair-ZX81.png) | Evan-Amos | CC BY-SA 3.0 |
| `zxs` | [ZXSpectrum48k.jpg](https://commons.wikimedia.org/wiki/File:ZXSpectrum48k.jpg) | Bill Bertram | CC BY-SA 2.5 |

Photos were cut out from their backgrounds and resized; otherwise unmodified.
</details>

Only use games and BIOS files you own.
