# RcadeStation desktop app

Plays your RcadeStation library natively on a Windows or Linux PC.

The app is one window showing **your own RcadeStation server** (the same site
as in a browser). When you press Play, the site hands the game to the app,
which runs it in a native emulator:

| Systems | Emulator |
| --- | --- |
| PlayStation 2 | PCSX2 |
| PlayStation 3 | RPCS3 |
| GameCube, Wii | Dolphin |
| Wii U | Cemu |
| Dreamcast | Flycast (RetroArch core) |
| Xbox | xemu |
| Every browser system (NES … PSP) | RetroArch, with the same cores as the browser |

The browser systems run natively too unless you switch that off in Settings
(Ctrl+, in the app). Their battery saves sync both ways with the server's save
history, so you can play the same game in a browser and on the PC.

Nothing is bundled: the app uses an emulator already on the PC (yours, the
distribution's or Flathub's), or downloads the project's own official build
the first time it's needed. BIOS and firmware come from the server's BIOS
folder (your own dumps), as in the browser.

## How it fits together

- `ui/bridge.js` runs before each server page and defines
  `window.rcadeDesktop` (see `frontend/src/lib/desktop.js` for the site's
  side). Only the configured server's origin is granted the bridge commands
  (`grant_server` in `src-tauri/src/lib.rs`).
- The app signs in with a token the site asks its server for
  (`POST /api/desktop/token`), sent as `Authorization: Bearer`.
- `src-tauri/src/play.rs`: fetch `/api/games/{id}/play`, download the game
  into the cache (least recently played cleared past the size limit), BIOS,
  battery save; run the emulator; send play time and the save back. A save
  that couldn't be sent (server offline) goes up before the next game starts.
- `src-tauri/src/emulators.rs`: where each emulator comes from and how it's
  found.
- `rcadestation://play?server=…&game=…` links (any browser) open the app and
  start the game.
- `rcadestation --play <server> <game id>` plays a game without the window
  (Steam shortcuts, scripts).

## Building

Needs Rust (rustup) and the Tauri CLI (`cargo install tauri-cli --version "^2"`).

Linux (needs webkit2gtk-4.1 and its development files):

    cd desktop/src-tauri
    cargo tauri build --bundles deb,rpm,appimage

Windows, cross-compiled from Linux (needs clang/lld/llvm and `cargo install cargo-xwin`;
NSIS's `makensis` for the installer; on Arch without root, Debian's `nsis` and `nsis-common`
packages unpacked into `~/.local/opt/nsis` work, with `NSISDIR` pointing at its `usr/share/nsis`):

    rustup target add x86_64-pc-windows-msvc
    cargo tauri build --runner cargo-xwin --target x86_64-pc-windows-msvc            # installer (NSIS)
    cargo tauri build --runner cargo-xwin --target x86_64-pc-windows-msvc --no-bundle  # just rcadestation.exe

## Distribution plan

- GitHub releases: Windows installer + portable zip, AppImage, .deb, .rpm.

Then `desktop/package.sh` collects them into `dist/` (versioned names) and `dist/release/`
(fixed names). Attach the `dist/release/` files to each GitHub release: the site's
"Get the desktop app" page (/desktop) links to `releases/download/v<server version>/<name>`, so users
get a direct download for their system. A server can also hand the app out itself: copy the
versioned files into its `data/desktop/` folder and the page links to those instead.
- Flathub (`io.github.RcadeStation.RcadeStation`): reaches every distribution;
  emulators from Flathub can be used through `flatpak run`.
- AUR (`rcadestation-desktop` and `-bin`).
- Then the distributions' own repositories (Debian/Ubuntu, Fedora), which want
  their Rust crates packaged or vendored.
