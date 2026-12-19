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
# Amstrad CPC: cap32 built with the patch (2026-12-18) but not certified yet.
NOT_READY = {"saturn", "c64", "amiga", "nds", "cpc"}


# Systems that use rollback netplay but don't get the RcadeStation Certified
# star. (Arcade is certified: boards verified exact, arcade_rollback.txt, run
# in sync; other boards stream from the host instead.)
NOT_CERTIFIED: set[str] = set()


# (Japan's own machines, the Mark III say, go by their western system: base_id)
def certified(core: str, system_id: str) -> bool:
    from .systems import base_id
    return base_id(system_id) not in NOT_CERTIFIED and rollback_core(core, system_id)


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
# (Pocket and Pocket Color together, cores/patches/mednafen_ngp.py).
LINK_SYSTEMS = {"gb": "gb", "gbc": "gb", "gba": "gba", "gg": "gg", "ngp": "ngp", "ngpc": "ngp"}
LINK_NAMES = {"gb": "Game Boy and Game Boy Color", "gba": "Game Boy Advance", "gg": "Game Gear",
              "ngp": "Neo Geo Pocket and Neo Geo Pocket Color"}


def link_family(system_id: str) -> str | None:
    """Which cable this system's games plug into ("gb", "gba", "gg", "ngp"), if the installed
    core can run two machines joined by one (cores/patches/gambatte.py, mgba.py,
    genesis_plus_gx.py, mednafen_ngp.py)."""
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
