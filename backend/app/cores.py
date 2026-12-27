"""Which systems can use input-sync (rollback) netplay: those whose core was
rebuilt with RcadeStation's patch (cores/build.sh) and installed in CORES_DIR."""
import json
import os
from functools import lru_cache
from pathlib import Path

from .config import CORES_DIR


# Systems whose core is patched but which did not pass the two-player tests
# yet. (Sega CD passed once its backup RAM rode along in rollback states.)
# Saturn: too slow for rollback in a browser (2026-12-14, a fast desktop:
# 10-17 ms a frame with netplay snapshots, against 16.7 ms for a frame), so
# its lobbies stream from the host. Its patched core is still used for play
# (CD music from CHD discs decodes correctly with it).
# C64, Amiga, DS: rebuilt only for speed (lean asyncify, cores/build.sh LEAN) at the
# commits of the stock EmulatorJS builds; their rollback was never tested, so
# their lobbies keep streaming from the host as they did with the stock cores.
# (Amstrad CPC left this list 2026-12-19: synced keyboard, exact states, and the
# two-browser test of Gauntlet with both joysticks passed.)
# VIC-20 and Plus/4 joined 2026-12-27 (0.6.1-beta): their builds carry the rollback
# patch, but neither was ever tested online, and VIC-20's second state load freezes
# the page. Their lobbies stream from the host until they are.
NOT_READY = {"saturn", "c64", "amiga", "nds", "vic20", "plus4"}


# Systems that use rollback netplay but don't get the RcadeStation Certified
# star. (Arcade is certified: boards verified exact, arcade_rollback.txt, run
# in sync; other boards stream from the host instead.)
NOT_CERTIFIED: set[str] = set()


# (Japan's own machines, the Mark III say, go by their western system: base_id)
def certified(core: str, system_id: str) -> bool:
    from .systems import base_id
    return base_id(system_id) not in NOT_CERTIFIED and rollback_core(core, system_id)


# Cores whose states are the same in the desktop app's native build and the browser's, and that
# run the same from them: checked by loading one build's state in both and comparing after 240
# frames (scratchpad lrhost + pwrun/state_dump.py), and by playing online app against browser.
# The others still save some memory as raw C structures (an address is 8 bytes in the app, 4 in
# the browser) or run a little differently: app and browser players can't share their online
# games, and their save states say which engine made them (see lobby.py, Player.svelte).
STATE_PORTABLE = {"fceumm", "snes9x", "gambatte", "mgba", "mednafen_ngp", "mednafen_wswan", "stella2014",
                  "prosystem", "a5200", "gearcoleco", "handy", "beetle_vb", "fbneo",
                  # (2026-12-21: same states after a cross-load and 240 frames, both ways)
                  "genesis_plus_gx", "mednafen_pce", "mednafen_pcfx",
                  # (2026-12-22: CPC, since its patch saves two pointer-holding structs in the
                  # browser's layout: same states both ways after 240 frames, and online app
                  # against browser with keys typed on both sides, either one hosting, with no
                  # drift in ~3000 frames; a deliberately poked machine was caught and repaired)
                  "cap32",
                  # (2026-12-22: Jaguar, online app against browser with either one hosting,
                  # ~3500 frames each with no drift; a deliberately corrupted RAM was caught)
                  "virtualjaguar"}


def state_portable(core: str) -> bool:
    return core in STATE_PORTABLE


# Cores whose states have the same layout in the app and the browser, so a save state (or a
# pass-the-controller turn) made in one loads in the other, but that don't run frame for frame
# the same from it (a few bytes drift: PicoDrive's FM envelope counters, PCSX's and VICE's
# timing), so online play, the link cable and watching still don't mix the two. Checked
# 2026-12-22: a state from either build loads in both and saves back the same layout (PicoDrive
# byte for byte; PCSX but for its build-info header; VICE but for what every load tidies).
STATE_LOADABLE = {"picodrive", "pcsx_rearmed", "vice_x64"}


def state_shared(core: str) -> bool:
    """A save state made by the app's engine loads in the browser's and back."""
    return core in STATE_PORTABLE or core in STATE_LOADABLE


# Cores whose native builds don't yet stay in step with each other online (app against app):
# the app plays their online games with the browser's core (the player's native_sync), so
# everyone in such a game runs the same one. Checked 2026-12-22 with two Linux apps: 3DO (Opera)
# drifted at every check (~1 a second); VIC-20 froze after ~500 frames and Plus/4 never left
# the first sync (VICE in the engine's step mode). N64 and Jaguar ran ~3500 frames with none.
NATIVE_SYNC_TODO: set[str] = {"opera", "vice_xvic", "vice_xplus4"}


def rollback_core(core: str, system_id: str | None = None) -> bool:
    from .systems import base_id
    if system_id and base_id(system_id) in NOT_READY:
        return False
    try:
        rep = json.loads((CORES_DIR / "reports" / f"{core}.json").read_text())
    except (OSError, ValueError):
        return False
    return bool(rep.get("rcade")) and (CORES_DIR / f"{core}-legacy-wasm.data").is_file() \
        and (CORES_DIR / f"{core}-wasm.data").is_file()


# Systems that can be joined by a link cable, and which cable: games plug into
# games of the same kind only. Game Boy and Game Boy Color games run on the same
# core and plug into each other (Gold with Red, say); Game Boy Advance games
# have their own cable (cores/patches/mgba.py), and so do Game Gear games
# (Gear-to-Gear, cores/patches/genesis_plus_gx.py) and Neo Geo Pocket games
# (Pocket and Pocket Color together, cores/patches/mednafen_ngp.py), Lynx games
# (ComLynx, cores/patches/handy.py) and WonderSwan games (WonderSwan and
# WonderSwan Color together, cores/patches/mednafen_wswan.py).
LINK_SYSTEMS = {"gb": "gb", "gbc": "gb", "gba": "gba", "gg": "gg", "ngp": "ngp", "ngpc": "ngp", "lynx": "lynx",
                "ws": "ws", "wsc": "ws"}
LINK_NAMES = {"gb": "Game Boy and Game Boy Color", "gba": "Game Boy Advance", "gg": "Game Gear",
              "ngp": "Neo Geo Pocket and Neo Geo Pocket Color", "lynx": "Lynx",
              "ws": "WonderSwan and WonderSwan Color"}


def link_family(system_id: str) -> str | None:
    """Which cable this system's games plug into ("gb", "gba", "gg", "ngp", "lynx", "ws"), if the installed
    core can run two machines joined by one (cores/patches/gambatte.py, mgba.py,
    genesis_plus_gx.py, mednafen_ngp.py, handy.py, mednafen_wswan.py)."""
    from .systems import BY_ID, by_system
    s = BY_ID.get(system_id)
    cable = by_system(LINK_SYSTEMS, system_id)
    if not s or not cable or not rollback_core(s.core, s.id):
        return None
    try:
        ok = bool(json.loads((CORES_DIR / "reports" / f"{s.core}.json").read_text()).get("link"))
    except (OSError, ValueError):
        return None
    return cable if ok else None


def link_system(system_id: str) -> bool:
    return link_family(system_id) is not None


def version() -> str:
    """Changes whenever a patched core is installed or rebuilt. It is part of
    the URL the player loads EmulatorJS from, so no browser or proxy cache can
    hand out an older core (both ends of a rollback game must run the same one)."""
    import hashlib
    h = hashlib.sha1(b"ejs-4.2.3")
    try:
        for f in sorted(CORES_DIR.rglob("*")):
            if f.is_file():
                st = f.stat()
                h.update(f"{f.relative_to(CORES_DIR)}:{st.st_size}:{st.st_mtime_ns}".encode())
    except OSError:
        pass
    return h.hexdigest()[:10]


@lru_cache(maxsize=1)
def _arcade_rollback() -> frozenset[str]:
    """FBNeo romsets on arcade hardware verified exact in rollback netplay
    (arcade_rollback.txt); other arcade boards drift, so they stream instead."""
    p = Path(__file__).with_name("arcade_rollback.txt")
    try:
        return frozenset(l.strip() for l in p.read_text().splitlines() if l.strip() and not l.startswith("#"))
    except OSError:
        return frozenset()


# Desktop-only systems whose games play online in lockstep in the app's own engine: everyone
# runs the game and only inputs travel, as with rollback, but a frame runs only once everyone's
# input for it is in, as their states (38-176 MB) are too big to keep one before every frame
# (frontend/src/player/sync.js "Lockstep", desktop engine/step.rs). Every player needs the app.
# Their own star: "Lockstep Certified" (lag-free over a LAN, a few frames of delay online).
# Checked 2026-12-23 with a headless libretro host: a state loaded in a fresh process ran exactly
# as the machine that saved it for 3600-5400 frames of random inputs (Crazy Taxi, Gauntlet Seven
# Sorrows, Mario Party 4, Wii Sports), given sync.js SYNC_OPTIONS (Flycast's threaded rendering
# off, Dolphin single core) and 60 frames of PCSX2's boot before a load.
LOCKSTEP = {"dc", "gc", "wii", "ps2"}
# Browser systems whose lobbies play in lockstep when every player is in the app (its engine runs
# the native core fast enough), and stream from the host otherwise, as before. Saturn: too slow in
# a browser for rollback (NOT_READY); native yabause, a state loaded in a fresh process ran exactly
# as the machine that saved it (Shinobi Legions, 2026-12-23), auto frame skip off (SYNC_OPTIONS).
APP_LOCKSTEP = {"saturn"}


# Systems the app runs in an emulator program of its own (xemu, RPCS3, Cemu): online, the
# host's app streams the game to the guests (desktop hoststream.rs), who play on the site's
# guest page in any browser.
STREAM_HOST = {"xbox", "ps3", "wiiu"}


def stream_system(system_id: str) -> bool:
    from .systems import base_id
    return base_id(system_id) in STREAM_HOST


def lockstep_system(system_id: str) -> bool:
    """Online in lockstep in the desktop app (always, or when everyone plays in the app)."""
    from .systems import base_id
    return base_id(system_id) in LOCKSTEP or base_id(system_id) in APP_LOCKSTEP


def app_lockstep_game(game_id: int) -> bool:
    from . import db
    from .systems import base_id
    g = db.q1("SELECT system_id FROM games WHERE id=?", (game_id,))
    return bool(g) and base_id(g["system_id"]) in APP_LOCKSTEP


def lockstep_game(game_id: int) -> bool:
    """Always lockstep online (the app's desktop-only systems)."""
    from . import db
    from .systems import base_id
    g = db.q1("SELECT system_id FROM games WHERE id=?", (game_id,))
    return bool(g) and base_id(g["system_id"]) in LOCKSTEP


def sync_game(game_id: int) -> bool:
    """Everyone runs the game and only inputs travel: rollback, or lockstep in the app."""
    return rollback_game(game_id) or lockstep_game(game_id)


def rollback_game(game_id: int) -> bool:
    """Rollback netplay for this particular game: its system's core is patched,
    and for arcade games, its board is one that runs exactly."""
    from . import db
    from .systems import BY_ID
    g = db.q1("SELECT system_id, file_name FROM games WHERE id=?", (game_id,))
    s = BY_ID.get(g["system_id"]) if g else None
    if not s or not rollback_core(s.core, s.id):
        return False
    if s.id == "arcade":
        stem = str(g["file_name"]).rsplit(".", 1)[0].lower()
        # developers can try more boards (RCADE_DEV=1 and the arcade_rollback_test setting)
        if stem in _arcade_rollback():
            return True
        return bool(os.environ.get("RCADE_DEV")) and stem in (db.get_setting("arcade_rollback_test", []) or [])
    return True


def seed_bundled() -> list[str]:
    """Copy the image's patched cores into CORES_DIR. A core is copied when
    CORES_DIR doesn't have it, or when it came from an older image; cores an
    admin built and installed themselves are left alone. Returns the cores copied."""
    import shutil
    from .config import BUNDLED_CORES_DIR
    try:
        manifest = json.loads((BUNDLED_CORES_DIR / "manifest.json").read_text())
    except (OSError, ValueError):
        return []
    bver = str(manifest.get("version", ""))
    seeded_f = CORES_DIR / ".seeded.json"
    try:
        seeded = json.loads(seeded_f.read_text())
    except (OSError, ValueError):
        seeded = {}
    CORES_DIR.mkdir(parents=True, exist_ok=True)
    (CORES_DIR / "reports").mkdir(exist_ok=True)
    copied = []
    # rollback cores come in two variants; "thread_cores" (PSP) are threads-only
    # builds with RcadeStation's fixes and no rollback
    sets = [(c, [f"{c}-wasm.data", f"{c}-legacy-wasm.data", f"reports/{c}.json"]) for c in manifest.get("cores", [])]
    sets += [(c, [f"{c}-thread-wasm.data", f"reports/{c}.json"]) for c in manifest.get("thread_cores", [])]
    for core, files in sets:
        have = all((CORES_DIR / f).is_file() for f in files)
        if have and seeded.get(core) in (None, bver):
            continue     # built locally (never seeded), or already this version
        if not all((BUNDLED_CORES_DIR / f).is_file() for f in files):
            continue
        for f in files:
            tmp = CORES_DIR / (f + ".tmp")
            shutil.copyfile(BUNDLED_CORES_DIR / f, tmp)
            tmp.replace(CORES_DIR / f)
        seeded[core] = bver
        copied.append(core)
    if copied:
        seeded_f.write_text(json.dumps(seeded, indent=1))
    return copied
