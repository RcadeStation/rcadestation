"""Sound Test ripper: make a game's soundtrack from the game itself, as chip instructions (VGM).

"Rip to Sound Test" on a game starts one job. MAME runs the game headless with a Lua script
(ripper/rip_*.lua) that asks the sound hardware for one sound command at a time and logs every
write to the sound chips. Every command is tried briefly (the sweep); the ones that play music
are captured for up to 10 minutes and turned into VGM files (ripper/build_vgm.py), which are
published at once as "Track 1", "Track 2"... A MusicBrainz lookup then suggests real names,
which a curator approves in Sound Test.

Only boards with a profile can be ripped (PROFILES): each family of hardware needs to know where
its sound commands go. Jobs run one at a time; nothing is ripped unless someone asks.

Neo-Geo: the game boots and sets up its own sound driver; its first real sound command is swapped
for ours (rip_neogeo.lua). Drivers differ in what they need around that, so a quick calibration
tries both ways on a few commands first. Songs are the first block of neighbouring commands that
play music (above it, unused commands of some drivers play leftover data).
"""
from __future__ import annotations

import gzip
import hashlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import multiprocessing
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import db, ripcd, soundtest, tracknames
from .auth import require_user
from .config import DATA_DIR
from .ripper import build_vgm

log = logging.getLogger("rcade.soundrip")
router = APIRouter(prefix="/api/soundtest")
HERE = Path(__file__).parent / "ripper"
MAME = shutil.which("mame") or "/usr/games/mame"
UA = "RcadeStation/0.1 (+https://github.com/rcadestation/rcadestation)"

# Board families we know how to rip. sets: MAME/FBNeo set names (the zip's name), or source: every
# game of that MAME driver (its source file, as -listsource names it); parent: the set clones need next to them (else MAME's clone list);
# bios: a zip from the server's BIOS folder the board needs; chip: what the logs hold (build_vgm);
# pick: how songs are told from sound effects; calibrate: ways to talk to the driver, tried first.
PROFILES = {
    "segaorun": {"name": "Sega Out Run hardware", "lua": "rip_segaorun.lua", "parent": "outrun",
                 "sets": {"outrun", "outrunra", "outrundx", "outrundxj", "outrundxa", "outruneh", "outrunb"},
                 "system": "Arcade Machine", "env": {"RIP_WDOG": "140060"}, "chip": "ym2151", "pick": "playing"},
    "shangon": {"name": "Sega Out Run hardware", "lua": "rip_segaorun.lua", "parent": "shangon",
                "sets": {"shangon", "shangon1", "shangon2", "shangon3", "shangonle", "shangonrb", "shangonrb2"},
                "system": "Arcade Machine", "env": {"RIP_WDOG": "143000", "RIP_HOLD": "0.02"},   # it starts a tune right at power-on
                "chip": "ym2151", "pick": "playing"},
    "neogeo": {"name": "SNK Neo-Geo", "lua": "rip_neogeo.lua", "bios": "neogeo.zip",
               "source": {"snk/neogeo.cpp", "neogeo/neogeo.cpp"},     # MAME moved it (0.276 → 0.289)
               "system": "SNK Neo-Geo", "chip": "ym2610", "pick": "block", "boot_s": 100,
               "cmds": [0x02] + list(range(0x10, 0x100)),     # 00-0F drive the driver itself (01 would stop it)
               # SNK's drivers want their own init code repeated (07); others, Metal Slug's, a reset (03)
               "calibrate": [{}, {"RIP_SWAP": "03"}], "dump": ".pcma",
               "logo": 0x02, "first_cmd": 0x10},                                 # the Neo-Geo logo tune: on every game, not the game's own
    "cps1": {"name": "Capcom CPS1", "lua": "rip_cps1.lua", "source": {"capcom/cps1.cpp"},
             "chips": {"YM2151 OPM", "OKI MSM6295 ADPCM"},     # not the QSound boards (Dino, Punisher, Wof…)
             "system": "Capcom CPS1", "chip": "ym2151_oki", "pick": "blocks",
             "cmds": list(range(0x00, 0xF0)),          # F0 stops everything, FF is "no command"
             "dump": ".oki",
             # two drivers: the first takes a code at 0x800180; the later one (Mega Man) a code and a
             # second byte at 0x800188. Music sits at 00-1F on some games, 40-5F on others
             # (the later driver's idle writes 0, which is a song on the first: so the first driver wins
             # whenever it plays)
             "calibrate": [{}, {"RIP_MODE": "2"}], "calibrate_first": True, "probe": list(range(0x00, 0x10)) + list(range(0x40, 0x50))},
    # the 68000's commands go through the 315-5195 mapper: the game's first command (9-22 s in) is
    # swapped for ours as the sound CPU reads it (rip_segas16b.lua), so a run boots that long
    "segas16b": {"name": "Sega System 16B", "lua": "rip_segas16b.lua", "source": {"sega/segas16b.cpp"},
                 "chips": {"YM2151 OPM", "NEC uPD7759"},
                 "system": "Sega System 16B", "chip": "ym2151_upd", "pick": "all", "boot_s": 120,
                 # songs and jingles use 4-8 FM channels, the drivers' FM sound effects 1-3 (Wonder Boy
                 # III has dozens, next to its songs in the table)
                 "cmds": list(range(0x00, 0x100)), "min_chans": 4},
    # home consoles: MAME runs the cartridge (-cart). Mega Drive: a look at the attract mode finds where the
    # game asks its sound driver for songs: a byte of Z80 RAM (SMPS Z80: Sonic 2) or of the 68000's own RAM
    # (SMPS 68k: Shinobi III, Gunstar Heroes, Phantasy Star IV) (rip_megadrive.lua)
    "megadrive": {"name": "Sega Mega Drive", "lua": "rip_megadrive.lua", "systems": {"md", "megadrive"},
                  "cart": {"(Europe)": "megadriv", "(Japan)": "megadrij", "": "genesis"},
                  "exts": (".md", ".bin", ".gen", ".smd"),
                  "system": "Sega Mega Drive", "chip": "md", "pick": "blocks", "min_chans": 3, "boot_s": 30,
                  "first_s": 5.0,         # a song may open on DAC drums alone (Sonic 2's Metropolis Zone: 3.4 s)
                  "cmds": list(range(0x01, 0x100)), "discover": 90,
                  # the DAC's drum samples come byte by byte (~7,500 writes a second), but Shinobi III's
                  # stages loop every 127-148 s and a loop is found from two rounds
                  "capture_s": 360, "baseline": True, "loop_blocks": True,
                  "probe": list(range(0x81, 0x89)) + list(range(0x01, 0x09))},
    # Super Nintendo: a song is an SPC file, a snapshot of the sound chip just before its first note
    # (rip_snes.lua). The attract mode shows which of the four APU ports the game asks for songs on;
    # the game's own request there is swapped for ours. MAME needs the sound CPU's boot ROM (snes.zip)
    "snes": {"name": "Super Nintendo", "lua": "rip_snes.lua", "systems": {"snes", "sfc"}, "bios": "snes.zip",
             "cart": {"(Europe)": "snespal", "": "snes"}, "exts": (".sfc", ".smc", ".swc", ".fig"),
             "system": "Super Nintendo", "chip": "spc", "baseline": True, "pick": "blocks", "min_chans": 3, "first_s": 6.0,
             "cmds": list(range(0x01, 0x100)), "discover": 60, "capture_s": 330, "loop_blocks": True},
    # Master System and Game Gear: the music driver runs in the Z80's frame interrupt and takes the song
    # number in a byte of RAM, found by trying the bytes the game sets just before music starts
    # (rip_sms.lua). The Mark III runs every cartridge without a BIOS (the BIOS's own jingle would get
    # in the way)
    "sms": {"name": "Sega Master System", "lua": "rip_sms.lua", "systems": {"sms", "mark3"},
            "cart": {"": "sg1000m3"}, "cart_sys": {"mark3": "sg1000m3 -sgexp fm"}, "exts": (".sms",),
            "system": "Sega Master System", "chip": "sn", "baseline": True, "pick": "blocks", "min_chans": 3, "first_s": 3.0,
            "cmds": list(range(0x01, 0x100)), "discover": 60, "capture_s": 330, "loop_blocks": True},
    # NES: the same, on the 6502's RAM; the CPU parks on a JMP to itself in the cartridge (rip_nes.lua)
    "nes": {"name": "Nintendo Entertainment System", "lua": "rip_nes.lua", "systems": {"nes", "famicom"},
            "cart": {"": "nes"}, "exts": (".nes",),
            # (a silent title screen, Super Mario Bros. and 3: Start begins a game, and its music)
            # (retry_env: the world stands still while a song plays, should the first rip fail: Super
            # Mario Bros. 3 runs whole in its NMI)
            "env": {"RIP_PRESS": ":ctrl1:joypad:JOYPAD|P1 Start", "RIP_PRESS_FROM": "10"},
            "retry_env": {"RIP_FREEZE": "1"},
            "system": "Nintendo Entertainment System", "chip": "nes", "baseline": True, "pick": "blocks", "min_chans": 3, "first_s": 3.0,
            "cmds": list(range(0x01, 0x100)), "discover": 60, "capture_s": 330, "loop_blocks": True},
    # PC Engine / TurboGrafx-16 HuCards: the same, on the 8 KB of RAM (rip_pce.lua)
    "pce": {"name": "PC Engine", "lua": "rip_pce.lua", "systems": {"pce", "tg16"},
            "cart": {"(USA)": "tg16", "": "pce"}, "cart_sys": {"tg16": "tg16", "pce": "pce"}, "exts": (".pce",),
            "system": "PC Engine", "chip": "pce", "baseline": True, "pick": "blocks", "min_chans": 3, "first_s": 3.0,
            "cmds": list(range(0x01, 0x100)), "discover": 60, "capture_s": 330, "loop_blocks": True},
    # SG-1000: the Master System's PSG and layout. ColecoVision: the same PSG on other ports, RAM at 6000
    # and its BIOS (rip_sms.lua's RIP_COLECO); its cartridge sits at 8000, where the CPU parks
    "sg1000": {"name": "Sega SG-1000", "lua": "rip_sms.lua", "systems": {"sg1000"}, "ti_psg": True,
               "cart": {"": "sg1000"}, "exts": (".sg", ".bin"),
               "env": {"RIP_PRESS": ":ctrl1:mspad:JOYPAD|P1 Button 1;:ctrl1:mspad:JOYPAD|P1 Button 2"},
               "system": "Sega SG-1000", "chip": "sn", "baseline": True, "pick": "blocks", "min_chans": 3, "first_s": 3.0,
               "cmds": list(range(0x01, 0x100)), "discover": 60, "capture_s": 330, "loop_blocks": True},
    # ColecoVision: the games play their music through the BIOS's sound routines, so the rip calls those
    # itself, through MAME's debugger (rip_coleco.lua); a tune is a few of the song table's voices
    "coleco": {"name": "ColecoVision", "lua": "rip_coleco.lua", "systems": {"coleco"}, "os7": True, "ti_psg": True,
               "cart": {"": "coleco -debug -debugger none"}, "exts": (".col", ".rom", ".bin"),
               # (the skill number on the BIOS's game-select screen, then fire)
               "env": {"RIP_PRESS": ":STD_KEYPAD1|1 (pad 1);:STD_JOY1|P1 Button 1"},
               "bios_zip": {"coleco.zip": {"313_10031-4005_73108a.u2": "coleco.rom"}},
               # (a ColecoVision soundtrack is small: a title tune, a game tune and a few jingles)
               "system": "ColecoVision", "chip": "sn", "baseline": True, "pick": "blocks", "min_chans": 1, "min_songs": 1, "first_s": 3.0,
               "cmds": list(range(0x01, 0x100)), "discover": 75, "capture_s": 330, "loop_blocks": False},
    # Famicom Disk System: the NES ripper with the disk unit's wavetable channel (rip_nes.lua's RIP_FDS); the
    # disk goes in MAME's floppy slot. Only the songs on the side the game boots from
    "fds": {"name": "Famicom Disk System", "lua": "rip_nes.lua", "systems": {"fds"},
            "cart": {"": "fds"}, "exts": (".fds",),
            # (a title screen with no music starts on Start: Super Mario Bros. 2)
            "env": {"RIP_FDS": "1", "RIP_PRESS": ":ctrl1:joypad:JOYPAD|P1 Start", "RIP_PRESS_FROM": "20"},
            "bios_zip": {"fds.zip": {"rp2c33a-01a.bin": "disksys.rom"}},
            "system": "Famicom Disk System", "chip": "nes", "baseline": True, "pick": "blocks", "min_chans": 3, "first_s": 3.0,
            "cmds": list(range(0x01, 0x100)), "discover": 75, "capture_s": 330, "loop_blocks": True},
    # Game Boy (and Color): the DMG's APU (rip_gb.lua); the request byte in WRAM or HRAM, the driver in an
    # interrupt. MAME runs the boot ROM first (the user's dmg_boot.bin); a Color-only cartridge runs on the
    # Color, whose boot ROM MAME takes in two parts of the user's cgb_boot.bin
    "gb": {"name": "Game Boy", "lua": "rip_gb.lua", "systems": {"gb", "gbc"},
           "cart": {"": "gameboy"}, "exts": (".gb", ".gbc"),
           "bios_zip": {"gameboy.zip": {"dmg_boot.bin": "dmg_boot.bin"}},
           "cgb_only": ("gbcolor", {"gbcolor.zip": {"gbc_boot.1": "cgb_boot.bin@0:100", "gbc_boot.2": "cgb_boot.bin@200:900"}}),
           # (a silent title screen: Start begins a game, and its music)
           "env": {"RIP_PRESS": ":INPUTS|Start", "RIP_PRESS_FROM": "10"}, "cand_after": 0.5, "mailbox_zero": True,
           "system": "Game Boy", "chip": "gb", "baseline": True, "pick": "blocks", "min_chans": 3, "first_s": 3.0,
           "cmds": list(range(0x01, 0x100)), "discover": 60, "capture_s": 330, "loop_blocks": True},
    "gg": {"name": "Sega Game Gear", "lua": "rip_sms.lua", "systems": {"gg"},
           "cart": {"(Japan)": "gamegeaj", "": "gamegear"}, "exts": (".gg",), "env": {"RIP_GG": "1"},
           "system": "Sega Game Gear", "chip": "sn", "baseline": True, "pick": "blocks", "min_chans": 3, "first_s": 3.0,
           "cmds": list(range(0x01, 0x100)), "discover": 60, "capture_s": 330, "loop_blocks": True},
}
SWEEP_S = 12          # how long each command is tried
CAPTURE_S = 600       # longest capture of one song
MIN_YM_NOTES = 20     # notes in the sweep that make a command "music"
EXCERPT_S = 180       # a song that never loops (an ambience layer that never repeats) is cut here


_mame_lists: dict | None = None


def _mame_info() -> dict:
    """MAME's driver (source file) and parent of every set, asked once."""
    global _mame_lists
    if _mame_lists is None:
        src, par = {}, {}
        try:
            for line in subprocess.run([MAME, "-listsource"], capture_output=True, text=True, timeout=120).stdout.splitlines():
                p = line.split()
                if len(p) == 2:
                    src[p[0]] = p[1]
            for line in subprocess.run([MAME, "-listclones"], capture_output=True, text=True, timeout=120).stdout.splitlines()[1:]:
                p = line.split()
                if len(p) == 2:
                    par[p[0]] = p[1]
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("MAME lists: %s", e)
            return {"source": {}, "parent": {}}
        _mame_lists = {"source": src, "parent": par}
    return _mame_lists


_set_chips: dict[str, set] = {}


def _chips(setname: str) -> set:
    """The sound chips MAME lists for a set (asked once per set)."""
    if setname not in _set_chips:
        try:
            xml = subprocess.run([MAME, "-listxml", setname], capture_output=True, text=True, timeout=60).stdout
        except (OSError, subprocess.SubprocessError):
            return set()
        _set_chips[setname] = set(re.findall(r'<chip type="audio"[^>]*name="([^"]*)"', xml))
    return _set_chips[setname]


def _profile_for(g: dict) -> tuple[str, dict] | None:
    for key, p in PROFILES.items():
        if g["system_id"] in p.get("systems", ()):
            return key, p
    if g["system_id"] != "arcade":
        return None
    setname = Path(g["file_name"]).stem.lower()
    for key, p in PROFILES.items():
        if setname in p.get("sets", ()):
            return key, p
    for key, p in PROFILES.items():
        if p.get("source") and setname != Path(p.get("bios", "")).stem and _mame_info()["source"].get(setname) in p["source"]:
            if p.get("chips") and not p["chips"] <= _chips(setname):
                continue
            return key, p
    return None


def support(g: dict) -> dict:
    if ripcd.is_cd(g):
        return ripcd.support(g)
    if not Path(MAME).exists():
        return {"ok": False, "why": "This server has no MAME to rip with."}
    pr = _profile_for(g)
    if not pr:
        if g["system_id"] == "arcade":
            return {"ok": False, "why": "This game's arcade board can't be ripped yet."}
        return {"ok": False, "why": "Ripping this system isn't supported yet."}
    bios = pr[1].get("bios")
    if bios and not (DATA_DIR / "bios" / bios).exists():
        return {"ok": False, "why": f"Ripping {pr[1]['name']} games needs {bios} in the server's BIOS folder."}
    for files in (pr[1].get("bios_zip") or {}).values():
        for mine in files.values():
            fn = mine.partition("@")[0]
            if not (DATA_DIR / "bios" / fn).exists():
                return {"ok": False, "why": f"Ripping {pr[1]['name']} games needs {fn} in the server's BIOS folder."}
    return {"ok": True, "board": pr[1]["name"]}


# ------------------------------------------------------------------ jobs
_jobs: dict[int, dict] = {}
_queue: list[int] = []
_lock = threading.Lock()
_worker: threading.Thread | None = None


def _set(gid: int, **kw):
    with _lock:
        _jobs.setdefault(gid, {}).update(kw, at=int(time.time()))


def status(gid: int) -> dict | None:
    with _lock:
        j = _jobs.get(gid)
        if not j:
            return None
        j = dict(j)
        if j.get("state") == "queued":
            j["ahead"] = _queue.index(gid) if gid in _queue else 0
    if j.get("state") in ("queued", "running"):
        j["eta_s"] = next((a["eta_s"] for a in active() if a["gid"] == gid), None)
    return j


TYPICAL_S = 420    # a whole rip on a 12-thread server, for a first guess before progress says more


def _eta(j: dict) -> int | None:
    """Rough seconds left: from progress so far once there's some, else the typical run."""
    if j.get("state") == "queued":
        return None
    el, pct = time.time() - j.get("started", time.time()), j.get("pct") or 0
    if pct < 8 or el < 20:
        return max(30, int(TYPICAL_S - el))
    return max(10, int(el * (100 - pct) / pct))


def active() -> list[dict]:
    """Rips queued or running, for Sound Test's list."""
    with _lock:
        jobs = [(gid, dict(j)) for gid, j in _jobs.items() if j.get("state") in ("queued", "running")]
    out = []
    for gid, j in jobs:
        g = db.q1("SELECT id, title, system_id, cover FROM games WHERE id=?", (gid,))
        if not g:
            continue
        ahead = _queue.index(gid) if gid in _queue else 0
        eta = _eta(j)
        if j["state"] == "queued":   # waits for the running rip, then the ones ahead of it
            run = next((x for _, x in jobs if x.get("state") == "running"), None)
            eta = (_eta(run) if run else 0) + TYPICAL_S * (ahead + 1)
        out.append({"gid": gid, "title": g["title"], "system_id": g["system_id"], "cover": g["cover"],
                    "state": j["state"], "step": j.get("step", ""), "pct": j.get("pct") or 0, "eta_s": eta})
    return out


def start(gid: int, by: str) -> dict:
    global _worker
    with _lock:
        j = _jobs.get(gid)
        if j and j.get("state") not in ("done", "error"):
            return dict(j)
        _jobs[gid] = {"state": "queued", "step": "Waiting for its turn", "by": by, "at": int(time.time())}
        _queue.append(gid)
        if not _worker or not _worker.is_alive():
            _worker = threading.Thread(target=_work, daemon=True, name="soundrip")
            _worker.start()
        return dict(_jobs[gid])


def _work():
    while True:
        with _lock:
            if not _queue:
                return
            gid = _queue.pop(0)
        try:
            _rip(gid)
        except Exception as e:  # a job never takes the server down
            log.exception("rip of game %s failed", gid)
            _set(gid, state="error", step=str(e)[:300])


# ------------------------------------------------------------------ the rip
# The YM2413's built-in instruments, which MAME's FM Sound Unit wants as a ROM file (ym2413_instruments.bin):
# not Yamaha's own dump but ymfm's measured recreation (David Viens and Hubert Lamontagne, 2015; ymfm,
# BSD-3-Clause, Aaron Giles), the table Sound Test's player already plays YM2413 music with. MAME warns
# about the checksum and runs; the rip records the game's register writes either way.
YM2413_INSTRUMENTS = bytes.fromhex(
    "71611e17ef7f0017"
    "13411a0df8f72313"
    "13019900f2c41123"
    "31610e0798647027"
    "22211e06bf760028"
    "31221605e0710f18"
    "21611d07828f1007"
    "23212d14ff7f0007"
    "41611b0664651017"
    "61610b1885ff8107"
    "13018311fae41004"
    "17812307f8f82212"
    "61500c05f2f52942"
    "01015403c3920302"
    "41418903f1e51113"
    "0101180fdff86a6d"
    "01010000c8d8a748"
    "05010000f8aa5955")


def _ym2413_instruments(roms: Path) -> None:
    import zipfile
    with zipfile.ZipFile(roms / "ym2413.zip", "w") as z:
        z.writestr("ym2413_instruments.bin", YM2413_INSTRUMENTS)


def _mame(work: Path, setname: str, lua: Path, cmd: int, out: Path, max_s: int, extra: dict | None = None, boot_s: int = 40) -> None:
    """setname: the arcade set, or "<system driver> <cartridge file>" for a console."""
    env = dict(os.environ, RIP_CMD=f"{cmd:02x}", RIP_OUT=str(out), RIP_MAX=str(max_s), HOME=str(work), **(extra or {}))
    # every run starts from a blank machine: the runs go in parallel, and a backup RAM (Neo-Geo) saved
    # by one would change how the next boots
    run = Path(tempfile.mkdtemp(dir=work, prefix="run-"))
    try:
        if " -cart " in setname:            # a console: the driver (and its slot options), the cartridge
            head, cart_f = setname.split(" -cart ", 1)
            machine = [*head.split(), "-flop" if cart_f.lower().endswith(".fds") else "-cart", cart_f]
        else:
            machine = [setname]
        if (extra or {}).get("RIP_CALLPC") or (extra or {}).get("RIP_TRACE"):
            machine += ["-debug", "-debugger", "none"]      # (breakpoints, a trace: rip_nes.lua's call mode)
        subprocess.run(["nice", "-n", "10", MAME, *machine, "-rompath", str(work / "roms"), "-noplugins", "-video", "none", "-sound", "none",
                        "-nothrottle", "-skip_gameinfo", "-nomouse", "-seconds_to_run", str(max_s + boot_s),
                        "-nvram_directory", str(run / "nvram"), "-cfg_directory", str(run / "cfg"),
                        "-diff_directory", str(run / "diff"), "-autoboot_script", str(lua)],
                       cwd=run, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=max_s * 3 + 300)
    finally:
        shutil.rmtree(run, ignore_errors=True)


def _sweep_score(log_path: Path, chip: str = "ym2151") -> dict:
    """Notes after the command, when the first and last started, and a fingerprint of the first notes
    (to spot commands that play the same thing)."""
    notes, first, last, tC, sig, chans, psg_vol, latch, spc_dsp = 0, None, 0.0, None, [], set(), {}, 0, {}
    rhythm = []         # (channel, frame) of the first notes: the same tune at another pitch or speed setting matches
    frames = set()      # (frame, note) of the first 400 notes: to see a command only carrying on the game's tune
    pitches, tone = [], [0, 0, 0, 0]    # (channel, tone) of the first notes, whenever they come: the same tune at another tempo matches
    nesreg, gbreg = {}, {}
    pce_sel, pce_on, pce_f, pce_at = 0, [False] * 8, [0] * 8, [0] * 8
    fm_key, fm_f = [False] * 9, [0] * 9     # the Mark III FM unit's YM2413
    if not log_path.exists():
        return {"notes": 0, "first": None, "last": 0.0, "sig": "", "chans": 0}
    for line in log_path.open():
        p = line.split()
        if len(p) != 4:
            continue
        if p[1] == "C":
            try:
                tC = float(p[0])
            except ValueError:
                pass
            continue
        if tC is None or p[1] == "E":
            continue
        try:
            k, a, d = p[1], int(p[2], 16), int(p[3], 16)
        except ValueError:      # a torn line
            continue
        # (CPS1: the YM2151's notes only; a command that only plays OKI samples is a voice or a crowd)
        if chip == "pce":
            if k != "H":
                continue
            if a == 0:
                pce_sel = d & 7
                continue
            if a == 2:
                pce_f[pce_sel] = (pce_f[pce_sel] & 0xF00) | d
                continue
            if a == 4:
                was = pce_on[pce_sel]
                pce_on[pce_sel] = bool(d & 0x80) and not d & 0x40 and bool(d & 0x1F)
                hit = pce_on[pce_sel] and not was
            elif a == 3:
                pce_f[pce_sel] = (pce_f[pce_sel] & 0xFF) | (d & 0xF) << 8
                hit = pce_on[pce_sel] and pce_f[pce_sel] and abs(pce_f[pce_sel] - pce_at[pce_sel]) > 0.02 * max(pce_at[pce_sel], 1)
            else:
                continue
            if not hit:
                continue
            pce_at[pce_sel] = pce_f[pce_sel]
            t = float(p[0]) - tC
            notes += 1
            chans.add(pce_sel)
            if len(rhythm) < 120:
                rhythm.append((pce_sel, round(t * 60)))
                pitches.append((pce_sel, pce_f[pce_sel]))
            if len(sig) < 200:
                sig.append((pce_sel, pce_f[pce_sel]))
            if len(frames) < 400:
                frames.add((round(float(p[0]) * 60), pce_sel, pce_f[pce_sel]))
            last = t
            if first is None:
                first = t
            continue
        if chip == "gb":
            if k != "B":
                continue
            gbreg[a] = d
            if a not in (0x04, 0x09, 0x0E, 0x13) or not d & 0x80:
                continue
            ch = {0x04: 0, 0x09: 1, 0x0E: 2, 0x13: 3}[a]
            if not build_vgm._gb_audible(gbreg, ch):
                continue
            f = gbreg.get(0x12, 0) if ch == 3 else (d & 7) << 8 | gbreg.get(a - 1, 0)
            t = float(p[0]) - tC
            notes += 1
            chans.add(ch)
            if len(rhythm) < 120:
                rhythm.append((ch, round(t * 60)))
                pitches.append((ch, f))
            if len(sig) < 200:
                sig.append((ch, f))
            if len(frames) < 400:
                frames.add((round(float(p[0]) * 60), ch, f))
            last = t
            if first is None:
                first = t
            continue
        if chip == "nes":
            if k == "N":
                nesreg[a] = d
            if k == "N" and a == 0x83:      # the FDS channel: a new pitch while it runs
                f = (d & 0xF) << 8 | nesreg.get(0x82, 0)
                if d & 0x80 or not f or f == nesreg.get("fds"):
                    continue
                nesreg["fds"] = f
                a, d = 0x14, f >> 8         # (counted as channel 5)
            elif k != "N" or a not in (3, 7, 0xB, 0xF):
                continue
            t = float(p[0]) - tC
            notes += 1
            chans.add(a >> 2)
            if len(rhythm) < 120:
                rhythm.append((a >> 2, round(t * 60)))
                pitches.append((a >> 2, (d & 7) << 8 | nesreg.get(a - 1, 0)))
            if len(sig) < 200:
                sig.append((a, d))
            if len(frames) < 400:
                frames.add((round(float(p[0]) * 60), a, d))
            last = t
            if first is None:
                first = t
            continue
        if chip == "spc":
            if k != "D":
                continue
            spc_dsp[a] = d
            if a != 0x4C or not d:
                continue
            t = float(p[0]) - tC
            # (a voice with no volume is silent: Final Fantasy III's driver keys notes at volume 0
            # when the game asked for its song at volume 0)
            d &= sum(1 << v for v in range(8) if spc_dsp.get(v << 4, 0) or spc_dsp.get(v << 4 | 1, 0))
            if not d:
                continue
            for v in range(8):
                if d >> v & 1:
                    notes += 1
                    chans.add(v)
                    if len(sig) < 200:
                        sig.append((v, spc_dsp.get(v << 4 | 3, 0), spc_dsp.get(v << 4 | 2, 0), spc_dsp.get(v << 4 | 4, 0)))
                    if len(frames) < 400:
                        frames.add((round(float(p[0]) * 60), v, spc_dsp.get(v << 4 | 3, 0), spc_dsp.get(v << 4 | 2, 0)))
            last = t
            if first is None:
                first = t
            continue
        if chip in ("md", "sn"):
            if k == "P" and d & 0x80 and not d & 0x10 and (d >> 5 & 3) < 3:
                tone[d >> 5 & 3] = (tone[d >> 5 & 3] & 0x3F0) | (d & 0x0F)
            elif k == "P" and not d & 0x80 and latch < 3:
                tone[latch] = (tone[latch] & 0x0F) | (d & 0x3F) << 4
            if k == "P" and chip == "sn" and len(frames) < 400 and (d & 0x80 and not d & 0x10 and (d >> 5 & 3) < 3 or not d & 0x80 and latch < 3):
                # a melody that never falls silent only changes pitch: those changes too, to see the game's
                # tune going on under a command (Golden Axe Warrior)
                ch = d >> 5 & 3 if d & 0x80 else latch
                if psg_vol.get(ch, 15) != 15:
                    frames.add((round(float(p[0]) * 60), "T", ch, tone[ch]))
            if k == "F":            # the FM unit: a channel keyed on, or a rhythm hit
                ch, note = None, False
                if 0x10 <= a <= 0x18:
                    fm_f[a - 0x10] = d
                elif 0x20 <= a <= 0x28:
                    on = bool(d & 0x10)
                    note, ch = on and not fm_key[a - 0x20], a - 0x20
                    fm_key[a - 0x20] = on
                elif a == 0x0E and d & 0x20 and d & 0x1F:
                    note, ch = True, 9
                if note:
                    chans.add(20 + ch)
                    if len(rhythm) < 120:
                        rhythm.append((20 + ch, round((float(p[0]) - tC) * 60)))
                        pitches.append((20 + ch, (d & 0x0F) << 8 | fm_f[ch] if ch < 9 else d & 0x1F))
            elif k == "P":          # an SN76489 channel's volume coming up from silence
                if d & 0x80:
                    latch = d >> 5 & 3
                    if d & 0x10:
                        if psg_vol.get(latch, 15) == 15 and d & 0x0F != 0x0F:
                            chans.add(8 + latch)
                            note = True
                            if len(rhythm) < 120:
                                rhythm.append((latch, round((float(p[0]) - tC) * 60)))
                                pitches.append((latch, tone[latch] if latch < 3 else 0))
                        else:
                            note = False
                        psg_vol[latch] = d & 0x0F
                    else:
                        note = False
                else:
                    note = False
            else:
                note = build_vgm.is_note_md(k, a, d)
        else:
            note = (k == "Y" and a == 0x08 and d & 0x78) if chip.startswith("ym2151") else build_vgm.is_note_2610(k, a, d)
        if note:
            t = float(p[0]) - tC
            notes += 1
            # (not the PSG's noise channel: sound effects play there, over the game's tune going on)
            if len(frames) < 400 and not (k == "P" and d & 0x80 and d >> 5 & 3 == 3):
                frames.add((round(float(p[0]) * 60), k, a, d))
            last = t
            if first is None:
                first = t
            if len(sig) < 200:
                sig.append((k, a, d))
            if k == "Y" and a == 0x08:
                chans.add(d & 7)
            elif k == "A" and a == 0x28:
                chans.add(d & 7)
    if rhythm:
        r0 = rhythm[0][1]
        rhythm = [(c, f - r0) for c, f in rhythm]
    return {"notes": notes, "first": first, "last": last, "sig": hashlib.sha1(repr(sig).encode()).hexdigest() if sig else "",
            "chans": len(chans), "rsig": hashlib.sha1(repr(rhythm).encode()).hexdigest() if rhythm else "",
            "frames": frames, "psig": hashlib.sha1(repr(pitches).encode()).hexdigest() if pitches else ""}


def _pick_music(prof: dict, sc: dict[int, dict]) -> list[int]:
    """The commands that play songs, from the sweep scores."""
    if prof.get("pick") not in ("block", "blocks", "all"):
        # still playing at the end of the sweep: songs loop, sound effects stop
        return [c for c, s in sorted(sc.items()) if s["notes"] >= MIN_YM_NOTES and s["last"] >= SWEEP_S - 3]
    logo = sc.get(prof["logo"], {}).get("sig") if "logo" in prof else None   # a tune every game of the board has
    act, seen = [], set()
    for c, s in sorted(sc.items()):
        if c < prof.get("first_cmd", 0) or s["notes"] < MIN_YM_NOTES or s["first"] is None or s["first"] > prof.get("first_s", 2.0):
            continue
        if s.get("chans", 8) < prof.get("min_chans", 0):     # a sound effect on one or two FM channels
            continue
        if s["sig"] == logo or s["sig"] in seen:
            continue
        seen.add(s["sig"])
        act.append(c)
    if prof["pick"] == "all":       # the filters above tell songs from sound effects well enough
        return act
    # songs sit next to each other in the driver's table
    blocks, cur = [], []
    for c in act:
        if cur and c - cur[-1] > 4:
            blocks.append(cur); cur = []
        cur.append(c)
    if cur:
        blocks.append(cur)
    if prof["pick"] == "blocks":
        # every block of 2 or more (Street Fighter II keeps its fast versions in a second block)
        return [c for b in blocks if len(b) >= 2 for c in b] or max(blocks, key=len, default=[])
    # the first block of 3 or more (Neo-Geo: above it some drivers play leftover data), unless it is
    # far sparser than the busiest block: Last Blade 2's stage ambiences (birds, wind: 20-60 notes in
    # a sweep) sit just below its songs (100-250)
    def density(b):
        n = sorted(sc[c]["notes"] for c in b)
        return n[len(n) // 2]
    big = [b for b in blocks if len(b) >= 3]
    best = max((density(b) for b in big), default=0)
    return next((b for b in big if density(b) >= best * 0.4), max(blocks, key=len, default=[]))


_MAME_VER = None


def _mame_version() -> str:
    """MAME's version, for a rip's details ("0.276")."""
    global _MAME_VER
    if _MAME_VER is None:
        try:
            _MAME_VER = subprocess.run([MAME, "-version"], capture_output=True, text=True, timeout=30).stdout.split()[0]
        except Exception:
            _MAME_VER = ""
    return _MAME_VER


def _file_sums(path: Path) -> dict:
    """CRC32 and SHA-1 of the cartridge as ripped: the same as a ROM database's, to tell which dump it was."""
    import hashlib, zlib
    crc, sha = 0, hashlib.sha1()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            crc = zlib.crc32(b, crc); sha.update(b)
    return {"crc32": f"{crc:08x}", "sha1": sha.hexdigest(), "size": path.stat().st_size}


def _bios_zips(zips: dict, roms: Path) -> None:
    """MAME's zips of the user's BIOS files: {zip: {MAME's name: the user's file, or "file@start:end" (hex)
    for a part of it}}."""
    import zipfile
    for zname, files in zips.items():
        with zipfile.ZipFile(roms / zname, "w") as z:
            for inner, mine in files.items():
                fn, _, part = mine.partition("@")
                if not (DATA_DIR / "bios" / fn).exists():
                    raise RuntimeError(f"This system needs its BIOS ({fn}) in the BIOS folder")
                data = (DATA_DIR / "bios" / fn).read_bytes()
                if part:
                    a, b = (int(x, 16) for x in part.split(":"))
                    data = data[a:b]
                z.writestr(inner, data)


def _copy_rom(g: dict, prof: dict, roms: Path) -> Path | None:
    """The game's files into roms/; for a console, returns the cartridge file (taken out of its zip)."""
    from .api_library import _folder_src, _full
    folder, src = _folder_src(g)
    rel = _full(folder, g["rel_path"])
    if prof.get("cart"):
        if prof.get("bios"):
            shutil.copy(DATA_DIR / "bios" / prof["bios"], roms / prof["bios"])
        _bios_zips(prof.get("bios_zip") or {}, roms)
        name = Path(g["file_name"]).name
        with src.open(rel) as fi, (roms / "game.dl").open("wb") as fo:
            shutil.copyfileobj(fi, fo)
        if name.lower().endswith(".zip"):
            import zipfile
            with zipfile.ZipFile(roms / "game.dl") as z:
                inner = next((i for i in z.infolist() if i.filename.lower().endswith(prof["exts"])), None)
                # (a zip holding one file named otherwise, Super Metroid.bin for the Super Famicom:
                # it's the cartridge, as the player takes it; MAME is given the system's own extension)
                files = [i for i in z.infolist() if not i.is_dir() and not i.filename.lower().endswith((".txt", ".nfo", ".diz", ".jpg", ".png"))]
                ext = None
                if not inner and len(files) == 1:
                    inner, ext = files[0], prof["exts"][0]
                if not inner:
                    raise RuntimeError("No cartridge image in the game's zip")
                name = Path(inner.filename).name
                with z.open(inner) as fi, (roms / ("cart" + (ext or Path(name).suffix.lower()))).open("wb") as fo:
                    shutil.copyfileobj(fi, fo)
            (roms / "game.dl").unlink()
        else:
            suf = Path(name).suffix.lower()
            (roms / "game.dl").rename(roms / ("cart" + (suf if suf in prof["exts"] else prof["exts"][0])))
        return next(roms.glob("cart.*"))
    names = [(rel, Path(g["file_name"]).name)]
    setname = Path(g["file_name"]).stem.lower()
    parent = prof.get("parent") or _mame_info()["parent"].get(setname)
    if parent and setname != parent:
        names.append((str(Path(rel).with_name(parent + ".zip")), parent + ".zip"))
    if prof.get("bios"):
        shutil.copy(DATA_DIR / "bios" / prof["bios"], roms / prof["bios"])
    for r, name in names:
        try:
            with src.open(r) as fi, (roms / name.lower()).open("wb") as fo:
                shutil.copyfileobj(fi, fo)
        except FileNotFoundError:
            if r == rel:
                raise


def _build_song(spec: dict) -> dict | None:
    """One song's VGM from its capture log (runs in a worker process). Without "out": what it would be
    (length, loop, whether it's kept as an excerpt, a key to spot duplicates); with "out": the file."""
    L = Path(spec["dir"])
    c, chip = spec["cmd"], spec["chip"]
    lp = L / f"c{c:02x}.log"
    pcm = Path(str(lp) + ".pcm")
    if not lp.exists() or (chip == "ym2151" and not pcm.exists()):
        return None
    if chip == "spc" and not (L / f"c{c:02x}.spcraw").exists():
        return None
    ev, tC, tE = build_vgm.load(lp)
    if tC is None or tE is None:
        return None
    rom = pcm.read_bytes() if chip == "ym2151" else None
    meta = (spec.get("title", ""), spec["game"], spec["system"], spec["year"])

    def make(max_s=None):
        if chip == "ym2610":
            rom_a = (L / "dump.log.pcma").read_bytes()
            rom_b = (L / "dump.log.pcmb").read_bytes() if (L / "dump.log.pcmb").exists() else rom_a   # shared on later boards
            return build_vgm.vgm_2610(ev, tC, tE, rom_a, rom_b, *meta, max_s=max_s)
        if chip == "ym2151_oki":
            return build_vgm.vgm_cps1(ev, tC, tE, (L / "dump.log.oki").read_bytes(), *meta, max_s=max_s)
        if chip == "ym2151_upd":
            return build_vgm.vgm_s16b(ev, tC, tE, *meta, max_s=max_s)
        if chip == "md":
            return build_vgm.vgm_md(ev, tC, tE, *meta, max_s=max_s)
        if chip == "sn":
            return build_vgm.vgm_sn(ev, tC, tE, *meta, max_s=max_s, ti=spec.get("ti_psg", False))
        if chip == "pce":
            return build_vgm.vgm_pce(ev, tC, tE, *meta, max_s=max_s)
        if chip == "gb":
            return build_vgm.vgm_gb(ev, tC, tE, *meta, max_s=max_s)
        if chip == "nes":
            dmc = L / f"c{c:02x}.log.dmc"
            return build_vgm.vgm_nes(ev, tC, tE, dmc.read_bytes() if dmc.exists() else b"", *meta, max_s=max_s)
        if chip == "spc":
            return build_vgm.spc_song(ev, tC, tE, (L / f"c{c:02x}.spcraw").read_bytes(), *meta, max_s=max_s)
        return build_vgm.vgm(ev, tC, tE, rom, *meta)

    if "out" in spec:
        f, _ = make(spec.get("cut"))
        if chip == "spc":
            Path(spec["out"]).write_bytes(f)
        else:
            with gzip.open(spec["out"], "wb") as fo:
                fo.write(f)
        return {"cmd": c}
    f, info = make()
    if f is None:
        return None
    cut = None
    if info["loop_s"] is None and tE - tC >= spec["cap_s"] - 1:
        if not spec["keep_endless"]:
            return {"cmd": c, "left_out": True}
        # among a driver's songs: music with a part that never repeats (random ambience on top)
        cut = EXCERPT_S
        f, info = make(cut)
    # duplicates: the same writes from the first note on (before it some drivers send the same long
    # setup for every song: Sonic 3D Blast), leaving out the DAC's sample bytes
    song = [e[1:] for e in ev if e[0] >= tC and not (e[1] == "A" and e[2] == 0x2A)]
    starts = [i for i, x in enumerate(song) if (chip == "md" and build_vgm.is_note_md(*x)) or (chip == "spc" and x[1] == 0x4C and x[2])]
    if chip in ("md", "sn"):
        starts = sorted(starts + [i for i, _, _ in build_vgm._psg_notes(song)])
    if chip == "nes":
        starts = [i for i, _, _ in build_vgm._nes_notes(song)]
    if chip == "pce":
        starts = [i for i, _, _ in build_vgm._pce_notes(song)]
    if chip == "gb":
        starts = [i for i, _, _ in build_vgm._gb_notes(song)]
    key = hashlib.sha1(repr(song[starts[0] if starts else 0:][:3000]).encode()).hexdigest()
    seq: dict = {}
    if chip in ("sn", "nes", "pce", "gb"):
        # the same tune at another pitch (a transpose setting next to the songs): which channel plays when
        notes = (build_vgm._nes_notes(song) if chip == "nes" else build_vgm._pce_notes(song) if chip == "pce"
                 else build_vgm._gb_notes(song) if chip == "gb"
                 else sorted(build_vgm._psg_tones(song) + build_vgm._opll_notes(song)))
        tt = [e[0] for e in ev if e[0] >= tC and not (e[1] == "A" and e[2] == 0x2A)]
        if notes:
            t0 = tt[notes[0][0]]
            ch = [n[1][1] if chip in ("nes", "pce", "gb") else n[1] for n in notes[:400]]
            pt = [n[1][2] if chip in ("nes", "pce", "gb") else n[2] for n in notes[:400]]
            rkey = hashlib.sha1(repr([(c, round((tt[n[0]] - t0) * 60)) for c, n in zip(ch, notes)]).encode()).hexdigest()
            pkey = hashlib.sha1(repr(list(zip(ch, pt))).encode()).hexdigest()
            # (or at another tempo: the same notes in the same order)
            key = rkey + " " + pkey
            # each channel's pitches, to spot the same tune started further in (see _later_start)
            for n in notes[:4000]:
                seq.setdefault(n[1][1] if chip in ("nes", "pce", "gb") else n[1], []).append(n[1][2] if chip in ("nes", "pce", "gb") else n[2])
    return {"cmd": c, "info": info, "cut": cut, "key": key, "seq": seq}


def _later_start(t: dict, kept: list) -> bool:
    """The same tune as a longer one, started further in: its busiest channel's first 32 notes sit
    in that channel of a kept song, past its start (Super Mario Bros. 2 by the wrong byte: a song's
    position, so every command played one tune from later and later on)."""
    seq = t.get("seq") or {}
    if not seq:
        return False
    ch = max(seq, key=lambda k: len(seq[k]))
    # (all of it, up to 200 notes: a song sharing a phrase with another isn't it; Super Mario
    # Bros. 3's 05 and 0b share 32 notes with others and are songs of their own)
    head = seq[ch][:200]
    if len(head) < 32:
        return False
    n = len(head)
    for k in kept:
        other = (k.get("seq") or {}).get(ch) or []
        if k["info"]["length_s"] <= t["info"]["length_s"] - 1:
            continue
        for i in range(1, len(other) - n + 1):
            if other[i:i + n] == head:
                return True
    return False


def _bra_self(cart: Path) -> int | None:
    """A BRA.S * (60 FE) in the cartridge's code, to park the 68000 on."""
    d = cart.read_bytes()
    if cart.suffix.lower() == ".smd":
        return None
    i = d.find(b"\x60\xFE", 0x200)
    while i >= 0 and i % 2:
        i = d.find(b"\x60\xFE", i + 1)
    return i if i >= 0 else None


def _ram_requests(lines: list[str]) -> list[tuple[int, list[int], float]]:
    """68000 RAM bytes that look like a sound driver's queue: something posts a number, and other code
    (the driver taking it) clears it within a frame. Best first: the most different numbers posted.
    Returns (address, numbers seen, time of the first)."""
    out = []
    for line in lines:
        p = line.split()
        evs = []
        for x in p[3:]:
            try:
                f, rest = x.split(":")
                v, pc = rest.split("@")
                evs.append((int(f), int(v, 16), int(pc, 16)))
            except ValueError:
                continue
        req = []
        for i, (fr, v, pc) in enumerate(evs):
            if v in (0, 0x80):
                continue
            nxt = next(((f2, v2, pc2) for f2, v2, pc2 in evs[i + 1:] if f2 <= fr + 1), None)
            if nxt and nxt[1] in (0, 0x80) and nxt[2] != pc:
                req.append((fr, v))
        vals = list(dict.fromkeys(v for _, v in req))
        if req:
            out.append((len(vals), len(req), int(p[1], 16), vals, req[0][0] / 60))
    out.sort(key=lambda r: (-r[0], -r[1]))
    return [(a, vals, t) for _, _, a, vals, t in out]


def _discover_md(gid: int, work: Path, machine: str, lua: Path, L: Path, prof: dict, workers: int) -> dict:
    """Mega Drive: where the game asks its sound driver for songs, from a look at the attract mode, then a
    few numbers tried at each likely place. A driver on the Z80 takes them in a byte of its RAM; one on
    the 68000 (SMPS 68k) in a byte of the 68000's RAM. Returns the rip settings."""
    _mame(work, machine, lua, 0, L / "disc.log", prof["discover"], {"RIP_DISCOVER": "1"}, 0)
    writes, keys, ram, kts, changes = {}, {"z": 0, "m": 0}, [], [], {}
    if (L / "disc.log").exists():
        for line in (L / "disc.log").open():
            p = line.split()
            if len(p) < 3:
                continue
            if p[0] == "I":
                ram.append(line)
            elif len(p) == 4 and p[1] == "K":
                keys[p[2]] = keys.get(p[2], 0) + 1
                kts.append(float(p[0]))
            elif len(p) == 4 and p[1] == "W":
                writes.setdefault(int(p[2], 16), []).append((float(p[0]), int(p[3], 16)))
            elif len(p) == 4 and p[1] == "V":
                changes.setdefault(int(p[2], 16), []).append((float(p[0]), int(p[3], 16)))
    if not keys["z"] and not keys["m"] and not writes and not ram:
        raise RuntimeError("MAME couldn't run this game")
    if not writes:
        # every frame writes Z80 RAM (Sonic & Knuckles): each byte's changes instead, without the bytes
        # that change all the time or only once (the driver being uploaded)
        # (requests sit above the driver's code: SMPS 1Bxx-1Cxx, GEMS 1Bxx, Konami 1Exx)
        writes = {a: ws for a, ws in changes.items() if 2 <= len(ws) < 24 and a >= 0x1000}
    probe = prof["probe"]
    kt = sorted(kts)

    def quiet(t0: float) -> float | None:
        """The first moment from t0 (within 15 s) with no note for a second before it: commands sent while
        the game's own tune plays would seem to play it too."""
        import bisect
        t = max(t0, 1.0)
        while t < min(prof["discover"] - 2, t0 + 15):
            i = bisect.bisect_left(kt, t - 1.0)
            if i >= len(kt) or kt[i] > t + 0.3:
                return t
            t += 0.25
        return None

    if keys["m"] > keys["z"]:
        # the 68000 plays the music: its RAM queue, and somewhere in the cartridge to park on
        park = _bra_self(Path(machine.split(" -cart ", 1)[1]))
        if park is None:
            raise RuntimeError("This game's music runs on the main CPU, and there's nowhere safe to pause it")
        cands = _ram_requests(ram)[:5]
        # as soon as the driver has taken the game's first request and nothing plays (before the title
        # tune), else a frame before that first request (Phantasy Star IV's tune starts right away)
        jobs = [(("r", a, 0.0), quiet(t + 0.3) or max(0.1, t - 1 / 60), c) for a, vals, t in cands
                for c in list(dict.fromkeys(vals[:6] + probe[:6]))]
        extra = lambda k: {"RIP_RAMQ": f"{k[1]:x}", "RIP_PARK": f"{park:x}"}
    else:
        # a song queue in Z80 RAM: written now and then, a few different numbers, not a counter
        cands = []
        for a, ws in writes.items():
            vals = {d for _, d in ws if d}
            if len(vals) >= 2 and len(ws) <= 400:
                cands.append((len(ws), a, min(t for t, d in ws if d)))
        cands = sorted(cands)[:6]
        # (Sonic 2: 4 s, before its title); at a moment with no note playing (Rocket Knight Adventures'
        # title tune would carry on under every command)
        jobs = [(("q", a, 0.0), quiet(max(4.0, t + 3.0)) or max(4.0, t + 3.0), c) for _, a, t in cands for c in probe]
        # drivers that take several bytes per request (GEMS's command ring, Konami's flag + command): each
        # byte of the game's first few requests, swapped for ours as it is written
        busy = {a for a, ws in writes.items() if len(ws) > 50}            # flags toggled all the time
        frames = {}
        for a, ws in writes.items():
            if a in busy:
                continue
            for t, d in ws:
                frames.setdefault(int(t * 60), []).append((t, a, d))
        swaps = []
        for f in sorted(frames)[:4]:
            for t, a, d in frames[f]:
                if len(swaps) < 16:
                    swaps.append((a, t, d))
        for a, t, d in swaps:
            vals = list(dict.fromkeys([d ^ 1, (d + 2) & 0xFF, (d + 5) & 0xFF, 0x01, 0x05, 0x81, 0x85]))
            jobs += [(("s", a, t), t + 5, c) for c in vals]

        def extra(k):
            kind, a, t = k
            return {"RIP_QUEUE": f"{a:x}"} if kind == "q" else {"RIP_SWAP": f"{a:x}", "RIP_SWAPAT": f"{t:.6f}"}
    if not jobs:
        raise RuntimeError("Couldn't find where this game asks its sound driver for songs")

    def one(job):
        k, at, c = job
        p = L / f"q{k[0]}{k[1]:06x}_{int(k[2] * 1000)}_{c:02x}.log"
        _mame(work, machine, lua, c, p, 6, {**extra(k), "RIP_AT": f"{at:.1f}"}, int(at) + 5)
        sc = _sweep_score(p, "md")
        p.unlink(missing_ok=True)
        return k, at, sc["notes"], sc["sig"]

    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(one, jobs))
    # a place where different numbers play different things (a queue nobody reads plays on whatever
    # the game was playing: the same notes every time)
    score = {}
    for a, at, n, sig in res:
        sigs, tot, _ = score.get(a, (set(), 0, at))
        if n >= MIN_YM_NOTES:
            sigs = sigs | {sig}
        score[a] = (sigs, tot + n, at)
    a, (sigs, _, at) = max(score.items(), key=lambda kv: (len(kv[1][0]), kv[1][1]))
    log.info("rip %s: song queue candidates %s -> %s %x", gid,
             {f"{k[0]}{k[1]:x}@{k[2]:.2f}": (len(v[0]), v[1]) for k, v in sorted(score.items(), key=lambda kv: -len(kv[1][0]))[:8]},
             a[0], a[1])
    if len(sigs) < 2:
        raise RuntimeError("Couldn't find where this game asks its sound driver for songs")
    # (a swapped request has no "no command" run to compare with: without the swap the game's own song plays)
    return {**extra(a), "RIP_AT": f"{at:.1f}", "boot": int(at) + 5, **({"nobase": "1"} if a[0] == "s" else {})}


def _discover_snes(gid: int, work: Path, machine: str, lua: Path, L: Path, prof: dict, workers: int) -> dict:
    """Where the game asks for songs, from its attract mode (rip_snes.lua's discovery): music starts
    (3+ voices keyed within 1.5 s, still playing 3-6 s later) and what the main CPU did just before.
    Two kinds of candidates, each swapped for a few values; the one where different values play
    different music wins:
      - a work RAM byte that was read just before its value went out through an APU port (the game's
        song number: Super Mario World's $1DFB, Chrono Trigger's $1E01). The game's own code then
        sends our song, uploading its data too (Square's drivers)
      - a write to a port that seldom changes (a song number straight to the driver)"""
    _mame(work, machine, lua, 0, L / "disc.log", prof["discover"], {"RIP_DISCOVER": "1"}, 5)
    if not (L / "disc.log").exists():
        # (a cartridge with an extra chip whose own ROM MAME needs: Super Mario Kart's DSP-1)
        raise RuntimeError("MAME couldn't run this game (some cartridges need their extra chip's ROM)")
    W, K, M, R = [], [], {}, []
    for line in (L / "disc.log").read_text(errors="replace").splitlines():
        p = line.split()
        if len(p) < 3 or (p[1] != "K" and len(p) != 4):
            continue
        try:
            t = float(p[0])
            if p[1] == "W":
                W.append((t, int(p[2]), int(p[3], 16)))
            elif p[1] == "K":
                K.append((t, int(p[2], 16)))
            elif p[1] == "M":
                M.setdefault(int(p[2], 16), []).append((t, int(p[3], 16)))
            elif p[1] == "R":
                R.append((t, int(p[2], 16), int(p[3], 16)))
        except ValueError:
            pass
    # music starts: the first note after a second of silence, 3+ voices within 8 s, notes still
    # coming 8-12 s later (Final Fantasy III's opening organ plays a note every 3 s)
    onsets = []
    for i, (tk, _) in enumerate(K):
        if i and tk - K[i - 1][0] < 1.0:
            continue
        vs = set()
        for tj, m in K[i:]:
            if tj > tk + 8:
                break
            vs |= {v for v in range(8) if m >> v & 1}
        if len(vs) >= 3 and any(tk + 8 < tj <= tk + 12 for tj, _ in K):
            onsets.append(tk)
    onsets = onsets[:3]

    cands = []                  # (time to swap from, kind, where, the game's value)
    seen = set()
    for t, a, v in R:
        # (Square's games load the song for a few seconds; upload counters change all the time)
        o = next((o for o in onsets if o - 6 <= t <= o), None)
        if o is None or (a, v) in seen or sum(1 for tm, _ in M.get(a, ()) if tm <= o) > 8:
            continue
        seen.add((a, v))
        # when the game set it (the swap replaces that write)
        st = max((tm for tm, vm in M.get(a, []) if vm == v and tm <= t), default=t - 1.0)
        cands.append((max(0.05, st), "w", a, v))
        if t - st > 0.5:
            # set long before this read (the game asking for that song again): swap what it reads
            # (from halfway between the set and the read: the read can land a frame or two away from
            # where it was in discovery — MAME starts each run with different random RAM)
            cands.append((round(st + (t - st) / 2, 6), "r", a, v))
    # a byte set to the value just before it went out (2 ms: Final Fantasy III's $1301 is read and
    # sent after more than 32 other reads). Weaker: after the read ones (Chrono Trigger sets dozens
    # of bytes as it starts a song, which crowded out its $1E01)
    read_c, cands = sorted(cands), []
    for tp, pt, pv in W:
        o = next((o for o in onsets if o - 6 <= tp <= o), None)
        if o is None or pv in (0, 0xFF):
            continue
        for a, ws in M.items():
            if (a, pv) in seen or sum(1 for tm, _ in ws if tm <= o) > 8:
                continue
            st = next((tm for tm, vm in ws if vm == pv and tp - 0.002 <= tm <= tp), None)
            if st is not None:
                seen.add((a, pv))
                cands.append((max(0.05, st), "w", a, pv))
    cands = (read_c + sorted(cands))[:16]
    per = {pt: [e for e in W if e[1] == pt] for pt in range(4)}
    pc = []
    for pt, es in per.items():
        if not es or len(es) > 60:          # an upload port, or a handshake counter
            continue
        pc += [e for e in es if e[0] > 0.1][:8]
    near = set()
    for o in onsets:                        # the last two writes before each music start
        near |= set(sorted((e for e in pc if o - 3 < e[0] < o), reverse=True)[:2])
    cands += [(t, "p", pt, d) for t, pt, d in sorted(near)[:6]]
    if not cands:
        raise RuntimeError("Couldn't find where this game asks its sound driver for songs")
    def values(k):
        # other values the game itself put there (its other songs: Chrono Trigger's 18, 40), then guesses
        own = [v for _, v in M.get(k[2], ())] if k[1] in ("w", "r") else [d for _, pt, d in W if pt == k[2]]
        own = [v for v in dict.fromkeys(own) if v not in (0, 0xFF, k[3])][:4]
        return list(dict.fromkeys(x for x in own + [k[3] ^ 1, (k[3] + 1) & 0xFF, (k[3] + 2) & 0xFF, 0x01, 0x02, 0x05, 0x10]
                                  if x != k[3] and x))[:8]
    jobs = [(k, c) for k in cands for c in values(k)]

    def env_of(k):
        t, kind, a, v = k
        if kind in ("w", "r"):
            return {"RIP_WRAM": f"{a:x}", "RIP_WVAL": f"{v:x}", "RIP_SWAPAT": f"{t:.6f}", "RIP_OWN": f"{v:x}",
                    **({"RIP_WREAD": "1"} if kind == "r" else {})}
        return {"RIP_SWAP": str(a), "RIP_SWAPAT": f"{t:.6f}", "RIP_OWN": f"{v:x}"}

    def one(job):
        k, c = job
        p = L / f"q{k[1]}{k[2]:x}_{int(k[0] * 1e6)}_{c:02x}.log"
        # 12 s: Square's games take a few seconds to load a song
        _mame(work, machine, lua, c, p, 12, env_of(k), int(k[0]) + 5)
        sc = _sweep_score(p, "spc")
        p.unlink(missing_ok=True)
        # music: 3+ voices, still going near the end (sound effects are short)
        return k, sc["notes"] >= MIN_YM_NOTES and sc["chans"] >= 3 and sc["last"] >= 9.0, sc["sig"]

    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(one, jobs))
    score: dict = {}
    for k, ok, sig in res:
        if ok:
            score.setdefault(k, set()).add(sig)
    log.info("rip %s: request candidates %s", gid,
             {f"{k[1]}{k[2]:x}={k[3]:02x}@{k[0]:.2f}": len(v) for k, v in sorted(score.items(), key=lambda kv: -len(kv[1]))[:8]})
    ranked = sorted(score, key=lambda k: (len(score[k]), k[1] in ("w", "r"), -k[0]), reverse=True)
    if not ranked or len(score[ranked[0]]) < 2:
        raise RuntimeError("Couldn't find where this game asks its sound driver for songs")
    # (the runners-up, should the winner turn out to play one tune under every command: a byte the game
    # sets at boot can seem to choose songs in a short test, MAME 0.276 on Chrono Trigger)
    opts = [{**env_of(k), "boot": int(k[0]) + 5} for k in ranked[:3] if len(score[k]) >= 2]
    return {**opts[0], "alts": opts[1:]}


def _jr_self(cart: Path, base: int = 0) -> int | None:
    """A "JR $" (18 FE) in the cartridge's first 16 KB (always mapped), to park the Z80 on."""
    d = cart.read_bytes()[:0x4000]
    i = d.find(b"\x18\xfe", 0x100 if not base else 0)
    return base + i if i >= 0 else None


def _discover_sms(gid: int, work: Path, machine: str, lua: Path, L: Path, prof: dict, workers: int) -> dict:
    """Master System / Game Gear / NES: the attract mode's music starts (the first note after a second of quiet,
    3+ channels within 8 s, notes still coming 8-12 s later) and the RAM bytes the game set in the second
    before each; each byte is swapped for a few values, and the one where different values play
    different music wins."""
    _mame(work, machine, lua, 0, L / "disc.log", prof["discover"], {"RIP_DISCOVER": "1", **(prof.get("env") or {})}, 5)
    if not (L / "disc.log").exists():
        raise RuntimeError("MAME couldn't run this game")
    M, K, R, S = {}, [], 0.0, None
    for line in (L / "disc.log").read_text(errors="replace").splitlines():
        p = line.split()
        try:
            if len(p) == 4 and p[1] == "R":         # (FDS: the game's own code running; the counts start again)
                R = float(p[0]); M = {}
            elif len(p) == 4 and p[1] == "M":
                M.setdefault(int(p[2], 16), []).append((float(p[0]), int(p[3], 16)))
            elif len(p) == 4 and p[1] == "S":         # (Game Boy: the stack, deepest and top seen at frame time)
                S = (int(p[2], 16), int(p[3], 16))
            elif len(p) >= 3 and p[1] == "K":
                K.append((float(p[0]), int(p[2], 16)))
        except ValueError:
            pass
    if not K:
        raise RuntimeError("MAME couldn't run this game, or it plays no music on its own")
    chip = prof["chip"]
    onsets = []
    for i, (tk, _) in enumerate(K):
        if (i and tk - K[i - 1][0] < 1.0) or tk < R:
            continue
        near = [c for tj, c in K[i:i + 400] if tj <= tk + 8]
        # (or a busy 8 s: Sonic the Hedgehog's title tune is over before then)
        if len(set(near)) >= 3 and (len(near) >= 30 or any(tk + 8 < tj <= tk + 12 for tj, _ in K)):
            onsets.append(tk)
    found = {}
    # (after: a jingle that runs straight into the music: Super Mario Land's start sound, then the
    # level's tune asked for 0.25 s later)
    after = prof.get("cand_after", 0.0)
    for o in onsets[:3]:
        for a, ws in M.items():
            if chip == "nes" and 0x100 <= a < 0x200:       # (the 6502's stack)
                continue
            if S is not None and S[0] - 0x20 <= a <= S[1] + 0x10:
                continue
            before = [x for x in ws if x[0] <= o]
            if not before or len(before) > 8:
                continue
            for i, (t, v) in enumerate(ws):
                if v and o - 1.0 <= t <= o + after and (a, v) not in found:
                    nxt = ws[i + 1][0] - t if i + 1 < len(ws) else 99.0
                    # cleared soon (a mailbox) first, and first of those one the driver takes on its next
                    # frame, a few ms on (not a byte the game's own code rewrites within microseconds)
                    # (and set a few ms before the first note: the driver's channel state is written right at it)
                    # (after the onset: set right at one of the notes then)
                    at_note = (not o - t > 0.005) if t <= o else any(abs(tk - t) <= 0.005 for tk, _ in K if tk < t + 0.01)
                    key = (nxt > 0.1, not 0.002 < nxt, at_note, len(before), t)
                    if prof.get("mailbox_zero"):
                        # (a request the driver clears back to 0 on taking it, first: a level's start
                        # changes hundreds of bytes in the same second, Super Mario Land's DFE8 among them)
                        key = (not (nxt <= 0.1 and i + 1 < len(ws) and ws[i + 1][1] == 0),) + key
                    found[(a, v)] = key
    # (80: a game that clears its RAM a byte at a time at boot leaves dozens of bytes set once just
    # before the music, ahead of the request byte the game has set before: Wonder Boy on the SG-1000)
    if os.environ.get("RIP_TEST_ADDR"):        # (testing only: one address, to try a ripper change on a known byte)
        found = {k: v for k, v in found.items() if k[0] == int(os.environ["RIP_TEST_ADDR"], 16)}
    cands = sorted(found.items(), key=lambda kv: kv[1])[:80]
    if not cands and chip not in ("nes", "gb"):      # (those still have the routine to look for: _calls)
        raise RuntimeError("Couldn't find where this game asks its sound driver for songs")
    park = _jr_self(Path(machine.split(" -cart ", 1)[1]), prof.get("park_base", 0)) if chip in ("sn", "gb") else None     # (rip_nes.lua finds its own)

    def values(a, v):
        if v & (v - 1) == 0:
            # one bit set: a request where each bit is a song (The Legend of Zelda's 600, Super Mario
            # Bros.' FB): the other bits
            return [1 << b for b in range(8) if 1 << b != v][:7]
        own = [x for _, x in M.get(a, ()) if x not in (0, v)]
        return list(dict.fromkeys(x for x in own + [v ^ 1, (v + 1) & 0xFF, (v + 2) & 0xFF, 0x81, 0x85, 0x01] if x and x != v))[:7]

    def env_of(a, v, t):
        return {**(prof.get("env") or {}), "RIP_RAM": f"{a:x}", "RIP_RVAL": f"{v:x}", "RIP_SWAPAT": f"{t:.6f}", "RIP_OWN": f"{v:x}",
                **({"RIP_PARK": f"{park:x}"} if park is not None else {})}

    jobs = [((a, v, k[-1]), c) for (a, v), k in cands for c in values(a, v)]

    def one(job):
        (a, v, t), c = job
        p = L / f"q{a:x}_{v:02x}_{c:02x}.log"
        _mame(work, machine, lua, c, p, 12, env_of(a, v, t), int(t) + 5)
        sc = _sweep_score(p, chip)
        p.unlink(missing_ok=True)
        Path(str(p) + ".dmc").unlink(missing_ok=True)
        return (a, v, t), sc["notes"] >= MIN_YM_NOTES and sc["chans"] >= 3 and sc["last"] >= 9.0, (sc["rsig"], sc["psig"])

    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(one, jobs))
    # different songs differ in rhythm AND in their notes: a byte that only sets the tempo (Golden Axe
    # Warrior) or the pitch of the same tune changes one of them
    both: dict = {}
    for k, ok, sig in res:
        if ok:
            both.setdefault(k, []).append(sig)
    score = {k: set(range(min(len({r for r, _ in v}), len({p for _, p in v})))) for k, v in both.items()}
    log.info("rip %s: request candidates %s", gid,
             {f"{k[0]:x}={k[1]:02x}@{k[2]:.2f}": len(v) for k, v in sorted(score.items(), key=lambda kv: -len(kv[1]))[:8]})
    # ties: the byte the game changes least (a request is set now and then; a channel's state, which
    # also changes the notes when swapped, changes all the time: the Mark III's Phantasy Star with FM)
    # and first of all, among bytes that pick 3+ different tunes, one the driver takes and clears or changes
    # at once (a request mailbox: Wonder Boy's C000), not a channel's state, which scrambles the tune
    # differently for every value (Wonder Boy's C027)
    def mailbox(k):
        return not found.get((k[0], k[1]), (True,))[0]
    ranked = sorted(score, key=lambda k: (min(len(score[k]), 3), mailbox(k), len(score[k]), -len(M.get(k[0], ())), -k[2]), reverse=True)
    opts = []
    if ranked and len(score[ranked[0]]) >= 2:
        # runners-up: the bytes the game changes least first (a request byte, not a channel's state)
        rest = sorted((k for k in ranked[1:] if len(score[k]) >= 2), key=lambda k: (len(M.get(k[0], ())), -len(score[k])))
        # (a byte where each bit is a song: only those 8 values, not their mixtures)
        # (when the game itself put 2+ different single bits there: Metroid's 642 takes other numbers too)
        def bits_only(k):
            own = {x for _, x in M.get(k[0], ()) if x}
            return len(own) >= 2 and all(x & (x - 1) == 0 for x in own)
        opts = [({**env_of(*k), "boot": int(k[2]) + 5, **({"cmds": [1 << b for b in range(8)]} if bits_only(k) else {})},
                 len(score[k])) for k in [ranked[0], *rest[:4]]]
        # bytes where each bit is a song cost 8 commands to try, not 255: all of those that picked
        # 3+ tunes go on the list too (The Legend of Zelda's 600, behind bytes that scored higher)
        shown = {(o["RIP_RAM"], o["RIP_RVAL"]) for o, _ in opts}
        opts += [({**env_of(*k), "boot": int(k[2]) + 5, "cmds": [1 << b for b in range(8)]}, len(score[k])) for k in ranked
                 if k[1] & (k[1] - 1) == 0 and len(score[k]) >= 3 and (f"{k[0]:x}", f"{k[1]:x}") not in shown][:12]
    if chip in ("nes", "gb") and not os.environ.get("RIP_TEST_ADDR"):
        # games that ask by calling a routine with the song in A (Castlevania's C187, Mega Man 2,
        # Kirby's Dream Land): their songs from the routine; the better of the two ways first
        calls = _calls(gid, work, machine, lua, L, prof, workers, onsets[:2], {"RIP_PARK": f"{park:x}"} if park is not None else {})
        opts = sorted(opts + calls, key=lambda o: -o[1])
    if not opts:
        raise RuntimeError("Couldn't find where this game asks its sound driver for songs")
    # (the costly ones: 6 at most; the 8-command ones besides)
    full = [o for o, _ in opts if "cmds" not in o][:6]
    opts = [o for o, _ in opts if "cmds" in o or o in full]
    return {**opts[0], "alts": opts[1:]}


def _calls(gid: int, work: Path, machine: str, lua: Path, L: Path, prof: dict, workers: int, onsets: list, more: dict) -> list:
    """[(env, tunes)]: the routines the game calls in the second before its music starts, each with the
    song it passed in A swapped for others; one where different values play different music is
    how this game asks for songs (rip_nes.lua's call mode)."""
    import collections
    pairs = {}
    for o in onsets:
        tf = L / f"trace{o:.0f}.log"
        _mame(work, machine, lua, 0, L / "tdisc.log", int(o) + 2,
              {"RIP_DISCOVER": "1", **(prof.get("env") or {}), "RIP_TRACE": str(tf), "RIP_T0": f"{max(0.0, o - 0.6):.3f}", "RIP_T1": f"{o + 0.02:.3f}"}, 5)
        if not tf.exists():
            continue
        n, vals = collections.Counter(), collections.defaultdict(list)
        with open(tf, errors="replace") as f:
            for line in f:
                # (the 6502's jsr; the Game Boy's call, conditional ones too)
                mt = re.match(r"([0-9A-F]{2}) ([0-9A-F]{4}): (?:jsr|call) (?:\w+,\s*)?\$([0-9a-fA-F]{4})$", line.strip())
                if mt:
                    n[mt[3].lower()] += 1
                    vals[mt[3].lower()].append(int(mt[1], 16))
        tf.unlink(missing_ok=True)
        for t, k in n.items():
            if k <= 40:              # (not the frame's own routines, called every frame)
                for v in list(dict.fromkeys(reversed(vals[t])))[:3]:
                    pairs.setdefault((int(t, 16), v), o)
    if not pairs:
        return []

    def env_of(t, v, o):
        return {**(prof.get("env") or {}), **more, "RIP_CALLPC": f"{t:x}", "RIP_CALLV": f"{v:x}", "RIP_SWAPAT": f"{max(0.0, o - 1.0):.6f}"}

    def one(job):
        (t, v), c = job
        o = pairs[(t, v)]
        p = L / f"c{t:x}_{v:02x}_{c:02x}.log"
        _mame(work, machine, lua, c, p, 12, env_of(t, v, o), int(o) + 5)
        sc = _sweep_score(p, prof["chip"]) if p.exists() else None
        p.unlink(missing_ok=True)
        Path(str(p) + ".dmc").unlink(missing_ok=True)
        return (t, v), bool(sc) and sc["notes"] >= MIN_YM_NOTES and sc["chans"] >= 3 and sc["last"] >= 9.0, sc and (sc["rsig"], sc["psig"])

    jobs = [(k, (k[1] + d) & 0xFF) for k in pairs for d in (1, 2, 3, -1, -2, 5)]
    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(one, jobs))
    both: dict = {}
    for k, ok, sig in res:
        if ok:
            both.setdefault(k, []).append(sig)
    score = {k: min(len({r for r, _ in v}), len({p for _, p in v})) for k, v in both.items()}
    log.info("rip %s: call candidates %s", gid, {f"{k[0]:x}({k[1]:02x})": v for k, v in sorted(score.items(), key=lambda kv: -kv[1])[:8]})
    best = sorted((k for k in score if score[k] >= 2), key=lambda k: -score[k])[:3]
    return [({**env_of(*k, pairs[k]), "boot": int(pairs[k]) + 5}, score[k]) for k in best]


def _discover_os7(gid: int, work: Path, machine: str, lua: Path, L: Path, prof: dict, workers: int) -> dict:
    """ColecoVision: the song table the game hands the BIOS, and the voices it starts together. A tune is a
    run of song numbers started together, as the attract mode (and a game's start) shows; the other
    numbers are tried one by one."""
    _mame(work, machine, lua, 0, L / "disc.log", prof["discover"], {"RIP_DISCOVER": "1", **(prof.get("env") or {})}, 5)
    T, Y = {}, []
    for line in (L / "disc.log").read_text(errors="replace").splitlines() if (L / "disc.log").exists() else []:
        p = line.split()
        try:
            if len(p) == 5 and p[1] == "T":
                T[int(p[2], 16)] = int(p[4], 16)
            elif len(p) == 3 and p[1] == "Y":
                Y.append((float(p[0]), int(p[2], 16)))
        except ValueError:
            pass
    if not T or not Y:
        raise RuntimeError("This game doesn't play its music through the ColecoVision BIOS")
    seen: dict = {}
    for t, b in Y:
        seen.setdefault(t, []).append(b)
    groups, taken = [], set()
    for t in sorted(seen):
        g = sorted(set(b for b in seen[t] if b in T))
        if g and not taken & set(g):
            groups.append(g); taken |= set(g)
    # the rest one number at a time (nothing tells which voices make a tune; a lone voice that isn't
    # music, a sound effect, is dropped with the other non-songs)
    groups += [[n] for n in sorted(T) if n not in taken]
    # (a run started together but not in a row: its numbers in a row only)
    groups = [g for g in groups if g == list(range(g[0], g[-1] + 1))] + [[n] for g in groups if g != list(range(g[0], g[-1] + 1)) for n in g]
    groups.sort(key=lambda g: g[0])
    t0 = Y[0][0]
    own = next(i for i, g in enumerate(groups, 1) if Y[0][1] in g)
    log.info("rip %s: %d song numbers, %d tunes; first call at %.2f s", gid, len(T), len(groups), t0)
    return {**(prof.get("env") or {}), "RIP_GROUPS": ",".join(f"{g[0]:x}-{g[-1]:x}" for g in groups),
            "RIP_AREAS": f"{min(T.values()):x}-{max(T.values()) + 9:x}",      # (a voice area is 10 bytes)
            "RIP_SWAPAT": f"{t0:.6f}", "RIP_OWN": f"{own:x}", "boot": int(t0) + 5, "cmds": list(range(1, len(groups) + 1))}


def _rip_cd(gid: int, g: dict):
    """A disc's CD audio tracks (ripcd.py)."""
    from .systems import BY_ID
    with tempfile.TemporaryDirectory(dir=DATA_DIR, prefix="rip-") as td:
        _set(gid, state="running", step="Copying the disc", pct=2, started=time.time())
        files, tracks, image = ripcd.rip(gid, g, _set, Path(td))
        _set(gid, step="Adding it to Sound Test", pct=92)
        soundtest.add_pack(gid, files, "RcadeStation ripper", "", status(gid).get("by", ""))
        VERSION = getattr(sys.modules.get(__package__ + ".main"), "VERSION", "")
        started = (status(gid) or {}).get("started") or time.time()
        _set(gid, step="Checking the disc", pct=94)
        rip = {"board": BY_ID[g["system_id"]].name if g["system_id"] in BY_ID else "CD", "set": Path(g["file_name"]).stem,
               "ripped": int(time.time()), "file": Path(g["file_name"]).name, "took_s": int(time.time() - started),
               "format": "CD audio", "ripper": VERSION, "rom": _file_sums(image), "title_file": None, "tracks": tracks}
        soundtest.update_pack_meta(gid, {"rip": rip, "names": {"status": "none"},
                                         "aside": {t["file"]: t["aside"] for t in tracks if t.get("aside")}})
    _set(gid, step="Looking up the track names", pct=96)
    failed = False
    try:
        # (only the music: a cutscene's length would match some album song by chance)
        sug = names_for(g["title"], {**rip, "tracks": [t for t in tracks if not t.get("aside")]}, gid)
    except Exception as e:
        log.warning("track name lookup for %s: %s", gid, e)
        sug, failed = None, True
    if sug:
        soundtest.update_pack_meta(gid, {"names": {"status": "suggested", **sug}})
    elif failed:
        soundtest.update_pack_meta(gid, {"names": {"status": "lookup_failed"}})
    music = sum(1 for t in tracks if not t.get("aside"))
    msg = (f"{music} songs added" + (f", {len(tracks) - music} voice or sound tracks set aside" if music < len(tracks) else "")
           + (" — track names found, waiting for a curator" if sug else ""))
    _set(gid, state="done", step=msg, pct=100, tracks=music)
    log.info("rip %s done: %s", gid, msg)


def _rip(gid: int):
    g = db.q1("SELECT * FROM games WHERE id=?", (gid,))
    if not g:
        raise RuntimeError("That game is no longer in the library")
    if ripcd.is_cd(g):
        return _rip_cd(gid, g)
    pr = _profile_for(g)
    if not pr:
        raise RuntimeError(support(g)["why"])
    _, prof = pr
    try:
        return _rip_next(gid, g, prof)
    except RuntimeError as e:
        # a second way, for the games the first doesn't suit (the NES: the world stood still while
        # a song plays, for Super Mario Bros. 3, which runs whole in its NMI; Metroid rips without)
        if not prof.get("retry_env"):
            raise
        log.info("rip %s: %s; trying again with %s", gid, e, prof["retry_env"])
        _set(gid, step="Trying another way", pct=3)
        return _rip_next(gid, g, {**prof, "env": {**(prof.get("env") or {}), **prof["retry_env"]}})


def _rip_next(gid: int, g: dict, prof: dict):
    """_rip_cart, going on to the discovery's next candidate when one's songs are no soundtrack."""
    start, found = 0, None
    while True:
        try:
            return _rip_cart(gid, g, prof, start, found)
        except _NextCandidate as n:
            log.info("rip %s: %s; the next candidate (%d)", gid, n, n.start)
            start, found = n.start, n.found


class _NextCandidate(Exception):
    """The songs one way of asking gave turned out to be no soundtrack: the next way, with what the
    discovery found kept (it takes minutes)."""
    def __init__(self, start: int, found: dict, why: str):
        super().__init__(why)
        self.start, self.found = start, found


def _rip_cart(gid: int, g: dict, prof: dict, start: int = 0, found: dict | None = None):
    lua = HERE / prof["lua"]
    setname = Path(g["file_name"]).stem.lower()
    workers = max(1, min(6, (os.cpu_count() or 2) // 2))
    with tempfile.TemporaryDirectory(dir=DATA_DIR, prefix="rip-") as td:
        work = Path(td)
        (work / "roms").mkdir()
        (work / "logs").mkdir()
        _set(gid, state="running", step="Copying the game", pct=2, started=time.time())
        cart = _copy_rom(g, prof, work / "roms")
        chip, boot = prof.get("chip", "ym2151"), prof.get("boot_s", 40)
        cmds = prof.get("cmds", list(range(256)))
        env = dict(prof.get("env") or {})
        alts, env0 = [], {}
        L = work / "logs"
        if cart:
            # (by system first: a TurboGrafx-16 HuCard needs the US machine, its zip may carry no region)
            drv = ((prof.get("cart_sys") or {}).get(g["system_id"])
                   or next(d for tag, d in prof["cart"].items() if tag in g["file_name"]))
            if prof.get("cgb_only") and cart.read_bytes()[0x143:0x144] == b"\xc0":     # a Color-only cartridge
                drv, zips = prof["cgb_only"]
                _bios_zips(zips, work / "roms")
            setname = f"{drv} -cart {cart}"
            if " -sgexp fm" in drv:
                _ym2413_instruments(work / "roms")
            _set(gid, step="Finding where the game asks for its songs", pct=3)
            env0 = dict(env)
            disc = _discover_os7 if prof.get("os7") else {"spc": _discover_snes, "sn": _discover_sms, "nes": _discover_sms, "pce": _discover_sms, "gb": _discover_sms}.get(chip, _discover_md)
            found = found or disc(gid, work, setname, lua, L, prof, workers)
            env.update({k: (list(v) if isinstance(v, list) else v) for k, v in found.items()})
            boot = int(env.pop("boot"))
            cmds = env.pop("cmds", cmds)
            nobase = env.pop("nobase", None)
            alts = env.pop("alts", [])

        # 0. the sample ROMs, and which way the driver wants to be talked to
        if prof.get("dump"):
            _set(gid, step="Getting to know the sound hardware", pct=3)
            _mame(work, setname, lua, cmds[0], L / "dump.log", 2, {**env, "RIP_DUMP": "1"}, boot)
            if not (L / ("dump.log" + prof["dump"])).exists():
                raise RuntimeError("MAME couldn't run this game (is the ROM set complete for this MAME version?)")
            ways = prof.get("calibrate") or [{}]
            if len(ways) > 1:
                probe = prof.get("probe") or list(range(0x20, 0x30))
                jobs = [(w, c) for w in range(len(ways)) for c in probe]

                def cal_one(job):
                    w, c = job
                    _mame(work, setname, lua, c, L / f"k{w}_{c:02x}.log", 6, {**env, **ways[w]}, boot)
                    return w, _sweep_score(L / f"k{w}_{c:02x}.log", chip)["notes"] >= MIN_YM_NOTES

                with ThreadPoolExecutor(workers) as ex:
                    res = list(ex.map(cal_one, jobs))
                hits = [sum(ok for w, ok in res if w == i) for i in range(len(ways))]
                if prof.get("calibrate_first"):     # the first way that plays (a later one may "play" anything)
                    pick = next((i for i in range(len(ways)) if hits[i] >= 3), max(range(len(ways)), key=lambda i: hits[i]))
                else:
                    pick = max(range(len(ways)), key=lambda i: (hits[i], -i))
                env.update(ways[pick])
                log.info("rip %s: driver calibration %s -> %s", gid, hits, env)

        # 1. sweep: try every sound command briefly
        for attempt in range(start, len(alts) + 1):
          if attempt:
            alt = dict(alts[attempt - 1])
            boot = int(alt.pop("boot"))
            cmds = alt.pop("cmds", prof.get("cmds", list(range(256))))
            nobase = alt.pop("nobase", None)
            env = {**env0, **alt}
            log.info("rip %s: one tune under every command, trying the next candidate %s", gid, env)
          done = 0

          def sweep_one(c: int):
              nonlocal done
              _mame(work, setname, lua, c, L / f"s{c:02x}.log", SWEEP_S, env, boot)
              (L / f"s{c:02x}.log.pcm").unlink(missing_ok=True)
              (L / f"s{c:02x}.log.dmc").unlink(missing_ok=True)
              done += 1
              if done % 8 == 0:
                  _set(gid, step=f"Listening to every sound command ({done}/{len(cmds)})", pct=5 + min(done, len(cmds)) * 35 // len(cmds))

          _set(gid, step="Listening to every sound command", pct=5)
          with ThreadPoolExecutor(workers) as ex:
              list(ex.map(sweep_one, cmds))
          scores = {c: _sweep_score(L / f"s{c:02x}.log", chip) for c in cmds}
          if cart:
              # a silent command among the songs gets two more tries: MAME 0.276 doesn't play a console
              # game the same way every run (Final Fantasy III's song 05 failed to start 1 run in 6-8)
              good = [c for c in cmds if scores[c]["notes"] >= MIN_YM_NOTES]
              for _ in range(2):
                  redo = [c for c in cmds if good and min(good) < c < max(good) and scores[c]["notes"] < MIN_YM_NOTES]
                  if not redo or len(redo) > 48:          # (a few songs missed, not a sparse range)
                      break
                  with ThreadPoolExecutor(workers) as ex:
                      list(ex.map(sweep_one, redo))
                  for c in redo:
                      scores[c] = _sweep_score(L / f"s{c:02x}.log", chip)
                  log.info("rip %s: %d silent commands tried again, %d now play", gid, len(redo),
                           sum(1 for c in redo if scores[c]["notes"] >= MIN_YM_NOTES))
          own = int(env["RIP_OWN"], 16) if env.get("RIP_OWN") else None      # what the game itself asked for
          if prof.get("baseline") and not (cart and nobase):
              # what plays with no command at all (the game's own tune going on): not a song of any command
              _mame(work, setname, lua, 0, L / "base.log", SWEEP_S, {**env, "RIP_NOCMD": "1"}, boot)
              base = _sweep_score(L / "base.log", chip)
              if base["notes"] >= MIN_YM_NOTES:
                  # the same notes at the same moments as with no command, for the most part (a sound effect
                  # on top: Sonic & Knuckles' title tune goes on under every command that isn't a song)
                  def chan(x):
                      return x[2] if x[1] == "T" else x[1]

                  def carries_on(s):
                      f = s.get("frames") or set()
                      if s["sig"] == base["sig"] or (f and len(f & base["frames"]) >= 0.6 * len(f)):
                          return True
                      if not f:
                          return False
                      # channel by channel, over the time both cover: most of the tune's channels playing
                      # just what they play with no command (a sound effect on one or two channels over
                      # the title tune: Bonk's Adventure, Golden Axe Warrior)
                      end = min(max(x[0] for x in f), max(x[0] for x in base["frames"]))
                      chs = {}
                      for x in base["frames"]:
                          if x[0] <= end:
                              chs.setdefault(chan(x), set()).add(x)
                      # (not a channel busy every few frames, vibrato say: within a frame or two, anything
                      # busy lines up with it: Phantasy Star)
                      span = max(1, end - min(x[0] for x in base["frames"]))
                      chs = {c: v for c, v in chs.items() if 5 <= len(v) <= 0.15 * span}
                      if not chs:
                          return False
                      # (by rhythm, a frame or two either way, whatever the pitch: Bonk's Adventure has a
                      # byte that only retunes the title tune)
                      beats = {}
                      for x in f:
                          beats.setdefault(chan(x), set()).add(x[0])

                      def hits(c, v):
                          mine = beats.get(c, set())
                          return sum(1 for x in v if any(x[0] + d in mine for d in (-2, -1, 0, 1, 2)))
                      same = sum(1 for c, v in chs.items() if hits(c, v) >= 0.8 * len(v)
                                 and len(beats.get(c, ())) <= 1.5 * len(v) + 2)
                      # (two whole channels with the tune's rhythm for the sweep's 12 s: the tune, not
                      # another song)
                      return same >= 2 if len(chs) >= 2 else same == 1
                  # (the game's own request, usually the title song, plays in the baseline too: kept, the
                  # command that plays it most exactly, when the request byte isn't the song number)
                  def overlap(s):
                      f = s.get("frames") or set()
                      return len(f & base["frames"]) / max(len(f), len(base["frames"]), 1)
                  gone = [c for c, s in scores.items() if c != own and carries_on(s)]
                  if own is None or own not in scores or scores[own]["notes"] < MIN_YM_NOTES:
                      best = max(gone, key=lambda c: overlap(scores[c]), default=None)
                      own = best if best is not None and overlap(scores[best]) >= 0.9 else own
                  scores = {c: s for c, s in scores.items() if c == own or c not in gone}
                  log.info("rip %s: %d commands only carry on the game's own tune", gid, len(cmds) - len(scores))
          if chip in ("spc", "sn", "nes", "pce", "gb"):
              # one tune, note for note, under more than half the commands: the game's own carrying on
              # (Final Fantasy III's title song, once the request at full volume is ours): not a song
              played = [str(sc["sig"]) for sc in scores.values() if sc["notes"] >= MIN_YM_NOTES]
              top = max(set(played), key=played.count, default=None)
              if top and played.count(top) > len(cmds) // 2:
                  scores = {c: sc for c, sc in scores.items() if c == own or str(sc["sig"]) != top}
                  log.info("rip %s: %d commands only carry on one tune", gid, played.count(top))
          music = _pick_music(prof, scores)
          if not music and attempt < len(alts):
              continue
          if not music and not any((L / f"s{c:02x}.log").exists() and (L / f"s{c:02x}.log").stat().st_size for c in cmds):
              raise RuntimeError("MAME couldn't run this game (is the ROM set complete for this MAME version?)")
          if not music:
              raise RuntimeError("No music found among the game's sound commands")
          # music under (nearly) every command: the game's own tune never stopped, or the wrong byte. A
          # console soundtrack can be big (Final Fantasy III: 84 songs of 255 numbers)
          too_many = len(music) > (len(cmds) // 2 if chip in ("spc", "sn", "nes", "pce", "gb") else 64)
          if too_many and chip in ("spc", "sn", "nes", "pce", "gb") and attempt < len(alts):
              continue          # the wrong byte: try the next
          if too_many:
              raise RuntimeError("The game kept playing its own music, so its songs couldn't be told apart (its board profile needs adjusting)")
          # one tune under every command (the wrong byte): the runner-up, if there is one
          if chip in ("spc", "sn", "nes", "pce", "gb") and attempt < len(alts):
              tunes = {scores[c].get("rsig") or scores[c]["sig"] for c in music}
              played = [str(sc["sig"]) for sc in scores.values() if sc["notes"] >= MIN_YM_NOTES]
              common = max((played.count(x) for x in set(played)), default=0)     # (after the drop above)
              log.info("rip %s: %d tunes among the music, the commonest under %d of %d commands",
                       gid, len(tunes), common, len(cmds))
              if len(tunes) < 3 or common > len(cmds) // 2:
                  continue
          break
        log.info("rip %s: music commands %s", gid, " ".join(f"{c:02x}" for c in music))

        # 2. capture each song until it has looped (or ended)
        cap_done, cap_s = 0, prof.get("capture_s", CAPTURE_S)

        def cap_one(c: int):
            nonlocal cap_done
            _mame(work, setname, lua, c, L / f"c{c:02x}.log", cap_s,
                  {**env, "RIP_SPC": str(L / f"c{c:02x}.spcraw")} if chip == "spc" else env, boot)
            cap_done += 1
            _set(gid, step=f"Recording the songs' chip commands ({cap_done}/{len(music)})", pct=40 + cap_done * 45 // len(music))

        _set(gid, step=f"Recording the songs' chip commands (0/{len(music)})", pct=40)
        with ThreadPoolExecutor(workers) as ex:
            list(ex.map(cap_one, music))

        # 3. build the VGM files, in worker processes: finding loops is heavy Python, and in the server's
        # own process it would hold up every page while it runs (a Mega Drive log has millions of writes)
        _set(gid, step="Finding each song's loop", pct=86)
        base = {"chip": chip, "game": g["title"], "system": prof["system"], "year": (g.get("year") or "")[:4],
                "ti_psg": prof.get("ti_psg", False),
                "cap_s": cap_s, "keep_endless": prof.get("pick") in ("block", "blocks", "all"), "dir": str(L)}
        with ProcessPoolExecutor(min(3, workers), mp_context=multiprocessing.get_context("spawn"),
                                 initializer=os.nice, initargs=(10,)) as ex:
            built = list(ex.map(_build_song, [{**base, "cmd": c} for c in music]))
            tracks, seen = [], set()
            for t in built:
                if t is None:
                    continue
                if t.get("left_out"):
                    log.info("rip %s: %02x never looped or ended (ambience?), left out", gid, t["cmd"])
                    continue
                if t["cut"]:
                    log.info("rip %s: %02x never looped, kept as a %d s excerpt", gid, t["cmd"], EXCERPT_S)
                ks = t["key"].split()
                if chip in ("sn", "nes", "pce", "gb"):
                    # the same tune with a setting changed (pitch, tempo, instrument: Golden Axe Warrior,
                    # Mega Man 2): the same length, loop and number of notes
                    i = t["info"]
                    ks.append(f"{round(i['length_s'])}/{round(i['loop_s'] or 0)}/{round(i['notes'], -1)}")
                if any(k in seen for k in ks):
                    continue
                seen.update(ks)
                tracks.append(t)
            # longest first: a tune started further in is a piece of a longer one already kept
            if chip in ("sn", "nes", "pce", "gb"):
                kept = []
                for t in sorted(tracks, key=lambda t: -t["info"]["length_s"]):
                    if _later_start(t, kept):
                        log.info("rip %s: %02x is another song started further in, left out", gid, t["cmd"])
                    else:
                        kept.append(t)
                tracks = [t for t in tracks if t in kept]
            if prof.get("loop_blocks") and any(t["info"]["loop_s"] for t in tracks):
                # a run of neighbouring commands where nothing loops is the sound effects (Shinobi III's C8-D6
                # use 3+ channels for 4-7 s); jingles sit among the songs, which loop
                groups, cur = [], []
                for t in tracks:
                    if cur and t["cmd"] - cur[-1]["cmd"] > 4:
                        groups.append(cur); cur = []
                    cur.append(t)
                groups.append(cur)
                tracks = [t for g in groups if any(x["info"]["loop_s"] for x in g) for t in g]
            if not tracks:
                raise RuntimeError("The music commands didn't give any songs")
            # (ColecoVision: the game restarts a tune itself when it ends, and the rip keeps the game's
            # calls out, so its songs play once)
            nloop = sum(1 for t in tracks if t["info"]["loop_s"])
            # (or half of it plays on and on without looping or ending, on the 8-bit consoles: Mega Man 2 by the
            # wrong routine, 5 of 9. Tetris's jingles end, so they count; ToeJam & Earl's funk on the Mega
            # Drive rarely loops)
            if cart and not prof.get("os7") and len(tracks) >= 3 and (nloop < 2 or (len(tracks) >= 4 and sum(1 for t in tracks if t["cut"]) >= len(tracks) / 2 and chip in ("nes", "gb", "pce", "sn"))):
                # game music loops: commands that only give short pieces are something else
                if found and attempt < len(alts):
                    raise _NextCandidate(attempt + 1, found, "None of what was found loops like music: this game's sound driver isn't supported yet")
                raise RuntimeError("None of what was found loops like music: this game's sound driver isn't supported yet")
            loops = [round(t["info"]["loop_s"]) for t in tracks if t["info"]["loop_s"]]
            same = max((sum(1 for x in loops if abs(x - y) <= 1) for y in set(loops)), default=0)
            if cart and ((same >= 4 and same >= 0.75 * len(tracks)) or (len(tracks) >= 2 and same == len(tracks))):
                # most "songs" loop at one length: the game's own tune under every command, sound effects
                # over it (Mega Man 2: eight of them at 94 s; Super Mario Bros. by the wrong byte: 23 at
                # 86 s). Not published: a soundtrack of one tune is no soundtrack
                if found and attempt < len(alts):
                    raise _NextCandidate(attempt + 1, found, "The game kept playing its own music under every command: this game's sound driver isn't supported yet")
                raise RuntimeError("The game kept playing its own music under every command: this game's sound driver isn't supported yet")
            if cart and len(tracks) < prof.get("min_songs", 3):
                # a console game has more songs than that: the request found was something else
                # (Thunder Force II, Sonic 3D Blast's old duplicate check, Contra III)
                if found and attempt < len(alts):
                    raise _NextCandidate(attempt + 1, found, f"Only {len(tracks)} song{'s' if len(tracks) > 1 else ''} found: this game's sound driver isn't supported yet")
                raise RuntimeError(f"Only {len(tracks)} song{'s' if len(tracks) > 1 else ''} found: this game's sound driver isn't supported yet")

            # the song the game asked for itself first: its title song, as a soundtrack album starts
            if own is not None:
                tracks.sort(key=lambda t: t["cmd"] != own)
            # 4. publish at once as Track 1, Track 2...
            out = work / "pack"
            out.mkdir()
            for i, t in enumerate(tracks, 1):
                t["file"] = f"{i:02d} Track {i}" + (".spc" if chip == "spc" else ".vgz")
            list(ex.map(_build_song, [{**base, "cmd": t["cmd"], "cut": t["cut"], "title": f"Track {int(t['file'][:2])}",
                                       "out": str(out / t["file"])} for t in tracks]))
            files = [out / t["file"] for t in tracks]
        _set(gid, step="Adding it to Sound Test", pct=92)
        soundtest.add_pack(gid, files, "RcadeStation ripper", "", status(gid).get("by", ""))
        # the app's version (main is loaded in the server; not importing it here keeps tests light)
        VERSION = getattr(sys.modules.get(__package__ + ".main"), "VERSION", "")
        sc = locals().get("scores") or {}
        started = (status(gid) or {}).get("started") or time.time()
        rip = {"board": prof["name"], "set": Path(g["file_name"]).stem if cart else setname, "ripped": int(time.time()),
               # the details under a ripped soundtrack: what it came from, how, and with what
               "file": Path(g["file_name"]).name, "took_s": int(time.time() - started), "tried": len(sc) or None,
               "format": "SPC" if chip == "spc" else "VGM", "ripper": VERSION, "mame": _mame_version(),
               "rom": _file_sums(cart) if cart else None,
               # (where the game takes its song number: the name list checks it's the same numbering)
               "request": env.get("RIP_RAM") or env.get("RIP_RAMQ") or env.get("RIP_QUEUE") or None,
               # the song the game asked for by itself in its attract mode: its title song
               "title_file": tracks[0]["file"] if cart and own is not None and tracks and tracks[0]["cmd"] == own else None,
               "tracks": [{"file": t["file"], "cmd": t["cmd"], "length_s": round(t["info"]["length_s"], 2),
                           "loop_s": t["info"]["loop_s"] and round(t["info"]["loop_s"], 2),
                           "intro_s": t["info"]["intro_s"] and round(t["info"]["intro_s"], 2)} for t in tracks]}
        soundtest.update_pack_meta(gid, {"rip": rip, "names": {"status": "none"}})

    # 5. suggest names (the music is already playable)
    _set(gid, step="Looking up the track names", pct=96)
    failed = False
    try:
        sug = names_for(g["title"], rip, gid)
    except Exception as e:
        log.warning("MusicBrainz lookup for %s: %s", gid, e)
        sug, failed = None, True
    if sug:
        soundtest.update_pack_meta(gid, {"names": {"status": "suggested", **sug}})
    elif failed:
        soundtest.update_pack_meta(gid, {"names": {"status": "lookup_failed"}})
    msg = f"{len(tracks)} songs added" + (" — track names found, waiting for a curator" if sug else "")
    _set(gid, state="done", step=msg, pct=100, tracks=len(tracks))
    log.info("rip %s done: %s", gid, msg)


# ------------------------------------------------------------------ MusicBrainz
_mb_last = 0.0


def _mb(path: str, **params) -> dict:
    """MusicBrainz web service: at most one request a second, as it asks."""
    global _mb_last
    for attempt in range(4):
        wait = 1.1 - (time.time() - _mb_last)
        if wait > 0:
            time.sleep(wait)
        _mb_last = time.time()
        try:
            r = httpx.get(f"https://musicbrainz.org/ws/2/{path}", params={**params, "fmt": "json"},
                          headers={"User-Agent": UA}, timeout=20)
        except httpx.TransportError:
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 503 and attempt < 3:   # busy or over the rate: back off and try again
            time.sleep(2 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


VERSION_NOTE = re.compile(r"\b(extended|arrange[d]?|remix|mix|version|edit|live|long|short|ver|bgm|stereo|mono|loop|fade|inst|instrumental|jingle|sfx|original)\b")


NOT_SONG = re.compile(r"\b(arrange[d]?|remix|voice|s e|sound effects?|se collection|sfx|karaoke|drama)\b")


# words an album's title may put before the game's name ("Game Sound Museum Famicom Edition ND Super
# Mario Bros. 3", "Music of Chrono Trigger", "Discogs: Koji Kondo - Super Mario Bros.")
ALBUM_WORDS = set("""original game sound soundtrack soundtracks ost music musics of from the a museum famicom edition nd
nintendo disk system collection complete vol volume best selection video gsm music s official records
pc engine mega drive genesis master arcade gb gameboy boy nes snes super""".split())


def _names_game(g: str, title: str) -> bool:
    """The album is this game's: its name as whole words, after nothing but album words (not "New
    Super Mario Bros. 2" for Super Mario Bros. 2). An artist's name before " - " doesn't count."""
    t = _norm(title.split(" - ", 1)[1] if " - " in title else title)
    m = re.search(rf"(?:^| ){re.escape(g)}(?: |$)", t)
    if not m:
        m = re.search(rf"(?:^| ){re.escape(g)}(?: |$)", _norm(title))
        t = _norm(title)
    if not m:
        return False
    before = t[:m.start()].split()
    after = t[m.end():].split()
    if after and re.fullmatch(r"\d{1,2}|ii|iii|iv|v|vi|vii|viii|ix|x", after[0]):
        return False                  # a sequel's (Sonic the Hedgehog 2 for Sonic the Hedgehog)
    # (a word of the game's name itself may repeat: "Super" in "Super Mario Bros.")
    return all(w in ALBUM_WORDS for w in before) and not (before and before[-1] == "super" and not g.startswith("super"))


def _album_len(t: dict) -> float:
    """How long a song usually runs on a soundtrack album: the intro, the loop twice, a fade."""
    if t.get("loop_s"):
        return (t["intro_s"] or 0) + 2 * t["loop_s"] + 8
    return t["length_s"]


def _mb_albums(g: str) -> list[dict]:
    """MusicBrainz soundtrack releases named after the game: their songs, with lengths."""
    res = _mb("release/", query=f'release:"{g}" AND secondarytype:soundtrack', limit=15)
    cands = [r for r in res.get("releases", []) if _names_game(g, r.get("title", "")) and r.get("score", 0) >= 60]
    out = []
    for r in cands[:6]:
        rel = _mb(f"release/{r['id']}", inc="recordings")
        album, tagged = [], 0
        for m in rel.get("media", []):
            for t in m.get("tracks", []):
                title = t.get("title", "")
                tag = re.search(r"\(([^)]*)\)\s*$", title)
                tg = _norm(tag.group(1)) if tag else ""
                if tg and tg != g and not VERSION_NOTE.search(tg):
                    continue      # another game's song on a compilation ("Vivacious (Turbo Out Run)")
                clean = title[:tag.start()].strip() if tg == g else title
                tagged += tg == g
                if NOT_SONG.search(_norm(title)):
                    continue      # arranged versions, voice and sound-effect collections
                if t.get("length"):
                    album.append({"title": clean, "length": t["length"] / 1000})
        if album:
            out.append({"source": "MusicBrainz", "release": r.get("title", ""), "release_id": r["id"],
                        "url": f"https://musicbrainz.org/release/{r['id']}", "album": album, "tagged": tagged > 0})
    return out


# ------------------------------------------------------------------ Wikipedia
# Soundtrack articles ("Music of Chrono Trigger") list albums in {{Track listing}} templates, with
# lengths. MediaWiki's API is open to automated use with a descriptive User-Agent; the text is
# CC BY-SA 4.0, so names taken from it carry the article as their source (shown with the names and
# in a downloaded album's About file).
WIKI = "https://en.wikipedia.org/w/api.php"


def _wiki(**params) -> dict:
    r = httpx.get(WIKI, params={**params, "format": "json", "formatversion": "2"}, headers={"User-Agent": UA}, timeout=20)
    r.raise_for_status()
    return r.json()


def _wiki_text(s: str) -> str:
    s = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", s)            # [[link|text]] -> text
    s = re.sub(r"\{\{(?:nihongo|lang|transl)[^|}]*\|([^|}]*)[^}]*\}\}", r"\1", s, flags=re.I)
    s = re.sub(r"\{\{[^}]*\}\}|<[^>]+>|'{2,}", "", s)
    return re.sub(r"\s+", " ", s).strip(" \"")


def _wiki_albums(g: str, game: str) -> list[dict]:
    hits = _wiki(action="query", list="search", srsearch=f'"{game}" soundtrack', srlimit=6).get("query", {}).get("search", [])
    pages = [h["title"] for h in hits if _names_game(g, h["title"])][:3]
    out = []
    for page in pages:
        try:
            text = _wiki(action="parse", page=page, prop="wikitext", redirects=1)["parse"]["wikitext"]
        except Exception:
            continue
        for m in re.finditer(r"\{\{\s*Track listing", text, re.I):
            # the template's body, to its closing braces
            depth, i = 0, m.start()
            while i < len(text) - 1:
                if text.startswith("{{", i):
                    depth += 1; i += 2; continue
                if text.startswith("}}", i):
                    depth -= 1; i += 2
                    if depth == 0:
                        break
                    continue
                i += 1
            body = text[m.start():i]
            head = re.findall(r"^=+\s*(.*?)\s*=+\s*$", text[:m.start()], re.M)
            fields = dict(re.findall(r"^\s*\|\s*(\w+?)\s*=\s*(.*?)\s*$", body, re.M))
            album = []
            for n in range(1, 200):
                title, length = fields.get(f"title{n}"), fields.get(f"length{n}", "")
                if title is None:
                    if n > 1:
                        break
                    continue
                mm = re.match(r"(?:(\d+):)?(\d+):(\d\d)$", length.strip())
                title = _wiki_text(title)
                if not mm or not title or NOT_SONG.search(_norm(title)):
                    continue
                h, mi, se = int(mm.group(1) or 0), int(mm.group(2)), int(mm.group(3))
                album.append({"title": title, "length": h * 3600 + mi * 60 + se})
            if album:
                name = _wiki_text(fields.get("headline", "") or (head[-1] if head else page))
                out.append({"source": "Wikipedia", "release": f"{page}: {name}" if name != page else page,
                            "url": "https://en.wikipedia.org/wiki/" + page.replace(" ", "_"), "album": album,
                            "tagged": False, "licence": "CC BY-SA 4.0"})
    return out


# ------------------------------------------------------------------ Discogs
# Opt-in: Discogs' database search needs a personal access token (discogs.com › Settings › Developers),
# which the server's owner pastes in Settings; without one this source is skipped. Its API terms give
# a personal licence to the data and ask for no tricks around the rate limit (60 a minute signed in):
# one request a second here. Only song titles and lengths are read (no images); names taken from it
# carry the release as their source, "Data provided by Discogs", with a link back.
_dc_last = 0.0


def _dc(path: str, **params) -> dict:
    global _dc_last
    tok = (db.get_setting("discogs_token") or "").strip()
    for attempt in range(3):
        wait = 1.05 - (time.time() - _dc_last)
        if wait > 0:
            time.sleep(wait)
        _dc_last = time.time()
        r = httpx.get(f"https://api.discogs.com/{path}", params=params, timeout=20,
                      headers={"User-Agent": UA, "Authorization": f"Discogs token={tok}"})
        if r.status_code == 429 and attempt < 2:      # over the limit: wait out the minute's window
            time.sleep(20 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()


def _dc_len(d: str) -> float:
    m = re.match(r"(?:(\d+):)?(\d+):(\d\d)$", (d or "").strip())
    return int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else 0


def _discogs_albums(g: str, game: str) -> list[dict]:
    if not (db.get_setting("discogs_token") or "").strip():
        return []
    res = _dc("database/search", q=game, type="release", style="Video Game Music", per_page=15)
    cands = [r for r in res.get("results", []) if _names_game(g, r.get("title", ""))]
    out = []
    for r in cands[:4]:
        rel = _dc(f"releases/{r['id']}")
        album = []
        def add(t):
            title = t.get("title", "")
            if not title or NOT_SONG.search(_norm(title)):
                return
            album.append({"title": title, "length": _dc_len(t.get("duration", ""))})
        for t in rel.get("tracklist", []):
            if t.get("type_") == "index":
                for st in t.get("sub_tracks", []):
                    add(st)
            elif t.get("type_", "track") == "track":
                add(t)
        if album:
            out.append({"source": "Discogs", "release": rel.get("title", r.get("title", "")),
                        "url": rel.get("uri") or f"https://www.discogs.com/release/{r['id']}",
                        "album": album, "tagged": False, "licence": "Data provided by Discogs"})
    return out


FM_CHIPS = {"YM2413", "YM2612", "YM2151", "YM2203", "YM2608", "YM2610", "YM2610B", "YM3812", "YM3526", "Y8950", "YMF262"}
_VER = re.compile(r"\s*[\(\[]([^)\]]*)[\)\]]\s*$")


def _base(title: str) -> tuple[str, str]:
    """"Battle (FM Version)" -> ("battle", "fm version"): the song, and which recording of it."""
    m = _VER.search(title)
    if m and VERSION_NOTE.search(_norm(m.group(1))) or m and re.search(r"\b(fm|psg)\b", _norm(m.group(1))):
        return _norm(title[:m.start()]), _norm(m.group(1))
    return _norm(title), ""


def _pack_chips(gid: int) -> set:
    idx = soundtest.index_for(gid) or {}
    return {c for t in idx.get("tracks", []) for c in t.get("chips", [])}


def names_for(game: str, rip: dict, gid: int) -> dict | None:
    """Names for a rip: the name list's (approved before for this very cartridge: exact) over the
    album match's guesses."""
    known = tracknames.lookup(rip)
    try:
        sug = suggest_names(game, rip["tracks"], _pack_chips(gid), rip.get("title_file"))
    except Exception:
        if not known:
            raise
        sug = None
    if not known:
        return sug
    sug = dict(sug or {"source": "RcadeStation name list"})
    s = dict(sug.get("suggest") or {})
    # (the list's order is the approved one; an album's positions are another scale: not mixed)
    if any("pos" in k for k in known.values()):
        s = {f: {kk: vv for kk, vv in v.items() if kk != "pos"} for f, v in s.items()}
    for f, k in known.items():
        s[f] = {"title": k["title"], "sure": 1.0, **({"pos": k["pos"]} if "pos" in k else {})}
    sug["suggest"] = s
    sug["known"] = len(known)
    return sug


def suggest_names(game: str, tracks: list[dict], chips: set | None = None, title_file: str | None = None) -> dict | None:
    """Real song names for a rip ("Track 1"...): the soundtrack album whose songs best fit the ripped
    songs' lengths, from MusicBrainz, Wikipedia's soundtrack articles and (with a token) Discogs.
    A length only names a song when nothing else could fit it: songs of the same length (a sound driver
    often loops every song on the same bar grid) can't be told apart, so those stay unnamed for a
    curator to pick from the album's list. The song the game played by itself is its title song."""
    g = _norm(re.sub(r"\(.*?\)|\[.*?\]", "", game))
    if not g:
        return None
    albums = []
    plain = re.sub(r"\s*\(.*?\)|\s*\[.*?\]", "", game).strip()
    for fetch in (lambda: _mb_albums(g), lambda: _wiki_albums(g, plain), lambda: _discogs_albums(g, plain)):
        try:
            albums += fetch()
        except Exception as e:      # one source down: the other may still have it
            log.info("track names: %s", e)
    fm = bool((chips or set()) & FM_CHIPS)
    best = None
    for alb in albums:
        album = alb["album"]
        # an album with both an FM and a PSG recording of each song (Phantasy Star): the one this rip plays
        vers = {_base(a["title"])[1] for a in album}
        if any("fm" in v for v in vers) and any("psg" in v for v in vers):
            want = "fm" if fm else "psg"
            album = [a for a in album if want in _base(a["title"])[1] or not re.search(r"\b(fm|psg)\b", _base(a["title"])[1])]
            alb = {**alb, "album": album}
        if not album:
            continue
        # pair each ripped song with the album track closest in length (best pairs first)
        cost = {(i, j): abs(math.log(_album_len(tr) / a["length"]))
                for i, tr in enumerate(tracks) for j, a in enumerate(album) if a["length"] > 0 and _album_len(tr) > 0}
        pairs = sorted((c, i, j) for (i, j), c in cost.items())
        used_i, used_j, match = set(), set(), {}
        for c, i, j in pairs:
            if c > 0.35 or i in used_i or j in used_j:
                continue
            used_i.add(i); used_j.add(j)
            match[i] = (album[j]["title"], c, j)
        # fewer than half the songs fit: another game's album (the US "Final Fantasy III" is Final Fantasy VI)
        if len(match) < 0.5 * len(tracks):
            continue
        latin = sum(1 for a in album if re.search(r"[A-Za-z]", a["title"])) / len(album)
        score = (len(match) / len(tracks) - sum(m[1] for m in match.values()) / (4 * len(tracks))
                 + (0.5 if alb["tagged"] else 0) - 0.005 * len(album) + (0.6 if latin > 0.5 else 0)
                 + (0.2 if re.search(r"original|soundtrack|ost", _norm(alb["release"])) else 0))
        if not best or score > best[0]:
            best = (score, alb, match, cost)
    if not best:
        # no album with lengths that fit (Discogs often lists none): the first one named after the game
        # still gives a curator its song names to pick from by ear
        # (only an album with no lengths at all: one whose lengths didn't fit is another game's)
        alb = next((a for a in albums if a["album"] and not any(t["length"] for t in a["album"])), None)
        if not alb:
            return None
        out = {k: alb[k] for k in ("source", "release", "url", "licence") if k in alb}
        out["suggest"] = {}
        out["album"] = list(dict.fromkeys(a["title"] for a in alb["album"]))
        return out
    _, alb, match, cost = best
    album = alb["album"]
    # only a clear fit names a song: no other album song nearly as close, and no other ripped song
    # nearly as long (it could be either)
    clear = {}
    for i, (t, c, j) in match.items():
        rival = min((cost[i, k] for k in range(len(album)) if (i, k) in cost and k != j
                     and _base(album[k]["title"])[0] != _base(t)[0]), default=9)
        twin = any(k != i and abs(math.log(_album_len(tracks[k]) / _album_len(tracks[i]))) < 0.04
                   for k in range(len(tracks)) if _album_len(tracks[k]) > 0)
        if c <= 0.12 and rival - c >= 0.06 and not twin:
            clear[i] = (t, c, j)
    # the title song: the album's own name for it, else "Title"
    if title_file:
        ti = next((i for i, tr in enumerate(tracks) if tr["file"] == title_file), None)
        tj = next((j for j, a in enumerate(album) if re.search(r"\btitle\b", _norm(a["title"]))), None)
        if ti is not None:
            clear = {i: v for i, v in clear.items() if v[2] != tj}
            clear[ti] = (album[tj]["title"] if tj is not None else "Title", 0.0, tj if tj is not None else -1)
    out = {k: alb[k] for k in ("source", "release", "url") if k in alb}
    if alb.get("release_id"):
        out["release_id"] = alb["release_id"]
    if alb.get("licence"):
        out["licence"] = alb["licence"]
    # (pos: where the song sits on the album, which follows the game: title, stages in order, ending)
    out["suggest"] = {tracks[i]["file"]: {"title": t, "sure": round(1 - min(1, c / 0.35), 2), "pos": j}
                      for i, (t, c, j) in clear.items()}
    # every song on the album, for a curator to pick the rest from by ear
    out["album"] = list(dict.fromkeys(a["title"] for a in album))
    return out


# ------------------------------------------------------------------ API
@router.get("/rips")
def rips_active(user=Depends(require_user)):
    return {"rips": active()}


@router.get("/rip/{gid}")
def rip_status(gid: int, user=Depends(require_user)):
    g = db.q1("SELECT * FROM games WHERE id=?", (gid,))
    if not g:
        raise HTTPException(404, "Game not found")
    has = (soundtest._folder(gid) / "index.json").exists()
    return {"support": support(g), "job": status(gid), "has_soundtrack": has, "can": soundtest._can_manage(user)}


@router.post("/rip/{gid}")
def rip_start(gid: int, user=Depends(require_user)):
    if not soundtest._can_manage(user):
        raise HTTPException(403, "Only curators and admins can rip soundtracks")
    g = db.q1("SELECT * FROM games WHERE id=?", (gid,))
    if not g:
        raise HTTPException(404, "Game not found")
    s = support(g)
    if not s["ok"]:
        raise HTTPException(400, s["why"])
    return start(gid, user.get("username", ""))


class NamesIn(BaseModel):
    titles: dict[str, str]


class AsideIn(BaseModel):
    file: str
    aside: bool


@router.post("/games/{gid}/aside")
def set_aside(gid: int, body: AsideIn, user=Depends(require_user)):
    """A curator's call on one track: not music (set aside, not played), or music after all."""
    if not soundtest._can_manage(user):
        raise HTTPException(403, "Only curators and admins can do that")
    idx = soundtest.index_for(gid)
    if not idx or body.file not in {t["file"] for t in idx["tracks"] + idx.get("aside", [])}:
        raise HTTPException(404, "No such track")
    aside = dict((idx.get("pack") or {}).get("aside") or {})
    if body.aside:
        aside[body.file] = "Set aside by a curator: not music"
    else:
        aside.pop(body.file, None)
    soundtest.update_pack_meta(gid, {"aside": aside})
    return {"ok": True}


@router.post("/games/{gid}/names")
def approve_names(gid: int, body: NamesIn, user=Depends(require_user)):
    """A curator's final track names (from the suggestions or typed in)."""
    if not soundtest._can_manage(user):
        raise HTTPException(403, "Only curators and admins can name tracks")
    idx = soundtest.index_for(gid)
    if not idx:
        raise HTTPException(404, "This game has no soundtrack")
    files = {t["file"] for t in idx["tracks"]}
    titles = {f: re.sub(r"\s+", " ", t).strip()[:120] for f, t in body.titles.items() if f in files and t.strip()}
    meta = (idx.get("pack") or {}).get("names") or {}
    ch = {"titles": titles, "names": {**meta, "status": "approved", "by": user.get("username", ""), "approved": int(time.time())}}
    # a ripped soundtrack takes the album's order (the game's: title, stages, ending); a song the album
    # doesn't have stays after the one it followed
    sug = meta.get("suggest") or {}
    if (idx.get("pack") or {}).get("rip") and sum(1 for t in idx["tracks"] if "pos" in sug.get(t["file"], {})) >= 2:
        key, prev = {}, -1.0
        for t in idx["tracks"]:
            prev = sug[t["file"]]["pos"] if "pos" in sug.get(t["file"], {}) else prev + 0.001
            key[t["file"]] = prev
        ch["order"] = sorted(key, key=key.get)
    soundtest.update_pack_meta(gid, ch)
    # (the name list learns them: the next rip of this cartridge, here or wherever the list goes, is named)
    rip = (idx.get("pack") or {}).get("rip")
    if rip:
        tracknames.learn(rip, titles, ch.get("order") or [t["file"] for t in idx["tracks"]])
    return {"ok": True, "named": len(titles)}


@router.get("/tracknames/export")
def tracknames_export(user=Depends(require_user)):
    """This server's learned names, to contribute to the list RcadeStation ships with."""
    if not user.get("is_admin"):
        raise HTTPException(403, "Admins only")
    return tracknames.export_local()


@router.post("/games/{gid}/names/lookup")
def lookup_names(gid: int, user=Depends(require_user)):
    """Ask MusicBrainz again (it's sometimes too busy to answer)."""
    if not soundtest._can_manage(user):
        raise HTTPException(403, "Only curators and admins can name tracks")
    idx = soundtest.index_for(gid)
    rip = ((idx or {}).get("pack") or {}).get("rip")
    if not rip:
        raise HTTPException(404, "This soundtrack wasn't ripped here")
    g = db.q1("SELECT title FROM games WHERE id=?", (gid,))
    aside = idx["pack"].get("aside") or {}
    try:
        sug = names_for(g["title"], {**rip, "tracks": [t for t in rip["tracks"] if t["file"] not in aside]}, gid)
    except Exception:
        raise HTTPException(503, "MusicBrainz is busy right now, try again in a few minutes")
    if not sug:
        return {"found": False}
    old = idx["pack"].get("names") or {}
    soundtest.update_pack_meta(gid, {"names": {**sug, "status": "approved" if old.get("status") == "approved" else "suggested"}})
    return {"found": True}
