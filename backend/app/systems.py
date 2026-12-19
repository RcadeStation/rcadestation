"""Catalog of systems RcadeStation can run.

Each system maps to an EmulatorJS (libretro) core. `thumbs` is the libretro
playlist name, used for libretro-thumbnails and libretro-database lookups.
`aliases` are lowercase fragments used to auto-suggest which system a folder
holds. Users never have to rename folders; this is only a suggestion.

`bios` lists files the core looks for. `name` is the filename the core expects,
`alts` are other common names for the same dump. Files are only ever taken from
the user's own BIOS folder.

`variant_of`: Japan's own version of a western system (the Super Famicom of the
Super Nintendo), with its own name and ROM folders but the same core, files and
libretro database. Anything keyed by system id (RetroAchievements consoles,
button layouts, netplay certification...) falls back to the western system's
entry (base_id) unless the variant has one of its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict


@dataclass
class Bios:
    name: str
    alts: list[str] = field(default_factory=list)
    required: bool = False
    note: str = ""


@dataclass
class System:
    id: str
    name: str
    short: str
    maker: str
    year: int
    core: str
    exts: list[str]
    thumbs: str
    aliases: list[str]
    bios: list[Bios] = field(default_factory=list)
    threads: bool = False          # core needs SharedArrayBuffer (HTTPS + COOP/COEP)
    simd: bool = False             # core's WebAssembly uses SIMD: Safari 16.4+, Chrome 91+, Firefox 89+
    disc: bool = False             # disc-based, supports cue/m3u bundling
    available: bool = True
    note: str = ""
    experimental: bool = False     # playable, but too slow in browsers for most games: kept off menus and home shelves
    shelved: bool = False          # being worked on: listed grayed out with the note (even with no games), never playable
    variant_of: str = ""           # Japan's own version of this western system (see above)

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


DISC = ["cue", "chd", "iso", "pbp", "m3u", "ccd", "img", "bin", "toc"]

SYSTEMS: list[System] = [
    # ---- Nintendo
    # Japan's own machines (Famicom, Super Famicom, Mark III, Mega Drive, Mega-CD) are
    # systems of their own, like the PC Engine and the TurboGrafx-16: their own names
    # and ROM folders, the western system's core underneath (variant_of). A folder
    # named for both (libretro's "Sega - Mega Drive - Genesis") is the western one.
    System("nes", "Nintendo Entertainment System", "NES", "Nintendo", 1983, "fceumm",
           ["nes", "unf", "unif", "zip", "7z"], "Nintendo - Nintendo Entertainment System",
           ["nintendo entertainment system", "nes"]),
    System("famicom", "Famicom", "Famicom", "Nintendo", 1983, "fceumm",
           ["nes", "unf", "unif", "zip", "7z"], "Nintendo - Nintendo Entertainment System",
           ["famicom", "family computer"], variant_of="nes"),
    System("fds", "Famicom Disk System", "FDS", "Nintendo", 1986, "fceumm",
           ["fds", "zip"], "Nintendo - Family Computer Disk System",
           ["disk system", "famicom disk system", "family computer disk system", "fds"],
           [Bios("disksys.rom", required=True)]),
    System("snes", "Super Nintendo", "SNES", "Nintendo", 1990, "snes9x",
           ["sfc", "smc", "fig", "swc", "bs", "zip", "7z"], "Nintendo - Super Nintendo Entertainment System",
           ["super nintendo entertainment system", "super nintendo", "snes"]),
    System("sfc", "Super Famicom", "Super Famicom", "Nintendo", 1990, "snes9x",
           ["sfc", "smc", "fig", "swc", "bs", "zip", "7z"], "Nintendo - Super Nintendo Entertainment System",
           ["super famicom", "sfc"], variant_of="snes"),
    System("n64", "Nintendo 64", "N64", "Nintendo", 1996, "mupen64plus_next",
           ["n64", "z64", "v64", "zip", "7z"], "Nintendo - Nintendo 64",
           ["nintendo 64", "n64"], simd=True),
    System("gb", "Game Boy", "GB", "Nintendo", 1989, "gambatte",
           ["gb", "zip", "7z"], "Nintendo - Game Boy",
           ["game boy", "gameboy", "gb"]),
    System("gbc", "Game Boy Color", "GBC", "Nintendo", 1998, "gambatte",
           ["gbc", "gb", "zip", "7z"], "Nintendo - Game Boy Color",
           ["game boy color", "gameboy color", "gbc"]),
    System("gba", "Game Boy Advance", "GBA", "Nintendo", 2001, "mgba",
           ["gba", "zip", "7z"], "Nintendo - Game Boy Advance",
           ["game boy advance", "gameboy advance", "gba"],
           [Bios("gba_bios.bin", note="Optional; enables the boot logo")]),
    # DeSmuME, not melonDS: in the browser (no JIT) melonDS needs nearly a
    # whole frame's time per frame, so any hiccup slows the game and breaks
    # the sound up; DeSmuME holds 60 fps with room to spare
    System("nds", "Nintendo DS", "NDS", "Nintendo", 2004, "desmume",
           ["nds", "zip", "7z"], "Nintendo - Nintendo DS",
           ["nintendo ds", "nds"],
           [Bios("bios7.bin", note="Optional"), Bios("bios9.bin", note="Optional"), Bios("firmware.bin", note="Optional")]),
    System("vb", "Virtual Boy", "VB", "Nintendo", 1995, "beetle_vb",
           ["vb", "vboy", "zip"], "Nintendo - Virtual Boy",
           ["virtual boy", "virtualboy"]),
    # ---- Sega
    System("sg1000", "SG-1000", "SG-1000", "Sega", 1983, "genesis_plus_gx",
           ["sg", "zip"], "Sega - SG-1000", ["sg-1000", "sg1000"]),
    System("sms", "Master System", "SMS", "Sega", 1985, "genesis_plus_gx",
           ["sms", "zip", "7z"], "Sega - Master System - Mark III",
           ["master system", "sms"],
           [Bios("bios_U.sms"), Bios("bios_E.sms"), Bios("bios_J.sms")]),
    # (its games run as a Japanese console, so the FM sound unit plays: frontend lib/prefs.js)
    System("mark3", "Sega Mark III", "Mark III", "Sega", 1985, "genesis_plus_gx",
           ["sms", "zip", "7z"], "Sega - Master System - Mark III",
           ["mark iii", "mark 3", "mark3"],
           [Bios("bios_J.sms")], variant_of="sms"),
    System("md", "Genesis", "Genesis", "Sega", 1988, "genesis_plus_gx",
           ["md", "gen", "smd", "bin", "zip", "7z"], "Sega - Mega Drive - Genesis",
           ["genesis", "mega drive genesis", "genesis mega drive"]),
    System("megadrive", "Mega Drive", "Mega Drive", "Sega", 1988, "genesis_plus_gx",
           ["md", "gen", "smd", "bin", "zip", "7z"], "Sega - Mega Drive - Genesis",
           ["mega drive", "megadrive"], variant_of="md"),
    System("gg", "Game Gear", "GG", "Sega", 1990, "genesis_plus_gx",
           ["gg", "zip", "7z"], "Sega - Game Gear", ["game gear", "gamegear"]),
    System("segacd", "Sega CD", "Sega CD", "Sega", 1991, "genesis_plus_gx",
           ["cue", "chd", "iso", "m3u"], "Sega - Mega-CD - Sega CD",
           ["sega cd", "segacd", "mega cd sega cd", "sega cd mega cd"],
           [Bios("bios_CD_U.bin", required=True), Bios("bios_CD_E.bin"), Bios("bios_CD_J.bin")],
           disc=True),
    System("megacd", "Mega-CD", "Mega-CD", "Sega", 1991, "genesis_plus_gx",
           ["cue", "chd", "iso", "m3u"], "Sega - Mega-CD - Sega CD",
           ["mega cd", "mega-cd", "megacd"],
           [Bios("bios_CD_J.bin", required=True), Bios("bios_CD_U.bin"), Bios("bios_CD_E.bin")],
           disc=True, variant_of="segacd"),
    System("32x", "32X", "32X", "Sega", 1994, "picodrive",
           ["32x", "zip", "7z"], "Sega - 32X", ["32x"]),
    System("saturn", "Saturn", "Saturn", "Sega", 1994, "yabause",
           ["cue", "chd", "iso", "m3u"], "Sega - Saturn", ["saturn"],
           [Bios("saturn_bios.bin", ["sega_101.bin", "mpr-17933.bin"], required=True)],
           disc=True, simd=True, note="Demanding in a browser; a fast CPU is recommended."),
    # ---- Sony
    System("psx", "PlayStation", "PS1", "Sony", 1994, "pcsx_rearmed",
           ["cue", "chd", "pbp", "m3u", "iso", "ccd"], "Sony - PlayStation",
           ["playstation", "psx", "ps1"],
           [Bios("scph5501.bin", ["SCPH5501.BIN", "scph1001.bin", "SCPH1001.BIN", "scph7001.bin"]),
            Bios("scph5500.bin", ["SCPH5500.BIN"]), Bios("scph5502.bin", ["SCPH5502.BIN"])],
           disc=True),
    System("psp", "PlayStation Portable", "PSP", "Sony", 2004, "ppsspp",
           ["iso", "cso", "pbp", "chd"], "Sony - PlayStation Portable",
           ["playstation portable", "psp"], threads=True, simd=True,
           note="Needs HTTPS (e.g. a Cloudflare tunnel) for multithreading."),
    System("ps2", "PlayStation 2", "PS2", "Sony", 2000, "",
           ["iso", "chd", "cso"], "Sony - PlayStation 2", ["playstation 2", "ps2"],
           available=False, shelved=True, note="No browser PS2 emulator is stable enough yet."),
    # ---- NEC
    # PC Engine (Japan) and TurboGrafx (North America) are listed separately:
    # different names, cases and HuCards, and different game libraries.
    System("pce", "PC Engine", "PCE", "NEC", 1987, "mednafen_pce",
           ["pce", "zip", "7z"], "NEC - PC Engine - TurboGrafx 16",
           ["pc engine", "pce"]),
    System("tg16", "TurboGrafx-16", "TG-16", "NEC", 1989, "mednafen_pce",
           ["pce", "zip", "7z"], "NEC - PC Engine - TurboGrafx 16",
           ["turbografx 16", "turbografx-16", "tg16", "tg-16"]),
    System("pcecd", "PC Engine CD", "PCE-CD", "NEC", 1988, "mednafen_pce",
           ["cue", "chd", "m3u"], "NEC - PC Engine CD - TurboGrafx-CD",
           ["pc engine cd"],
           [Bios("syscard3.pce", required=True), Bios("syscard2.pce"), Bios("syscard1.pce"), Bios("gexpress.pce")],
           disc=True),
    System("tgcd", "TurboGrafx-CD", "TG-CD", "NEC", 1989, "mednafen_pce",
           ["cue", "chd", "m3u"], "NEC - PC Engine CD - TurboGrafx-CD",
           ["turbografx cd", "turbografx-cd", "tgcd", "tg-cd"],
           [Bios("syscard3.pce", required=True), Bios("syscard2.pce"), Bios("syscard1.pce"), Bios("gexpress.pce")],
           disc=True),
    System("sgx", "PC Engine SuperGrafx", "SuperGrafx", "NEC", 1989, "mednafen_pce",
           ["sgx", "pce", "zip"], "NEC - PC Engine SuperGrafx", ["supergrafx", "super grafx"]),
    System("pcfx", "PC-FX", "PC-FX", "NEC", 1994, "mednafen_pcfx",
           ["cue", "chd", "m3u"], "NEC - PC-FX", ["pc-fx", "pcfx"],
           [Bios("pcfx.rom", required=True)], disc=True, simd=True),
    # ---- SNK / Bandai
    System("ngp", "Neo Geo Pocket", "NGP", "SNK", 1998, "mednafen_ngp",
           ["ngp", "zip"], "SNK - Neo Geo Pocket", ["neo geo pocket"]),
    System("ngpc", "Neo Geo Pocket Color", "NGPC", "SNK", 1999, "mednafen_ngp",
           ["ngc", "ngpc", "zip"], "SNK - Neo Geo Pocket Color", ["neo geo pocket color"]),
    System("ws", "WonderSwan", "WS", "Bandai", 1999, "mednafen_wswan",
           ["ws", "zip"], "Bandai - WonderSwan", ["wonderswan"]),
    System("wsc", "WonderSwan Color", "WSC", "Bandai", 2000, "mednafen_wswan",
           ["wsc", "zip"], "Bandai - WonderSwan Color", ["wonderswan color"]),
    # ---- Atari
    System("a2600", "Atari 2600", "2600", "Atari", 1977, "stella2014",
           ["a26", "bin", "zip"], "Atari - 2600", ["2600"]),
    System("a5200", "Atari 5200", "5200", "Atari", 1982, "a5200",
           ["a52", "bin", "zip"], "Atari - 5200", ["5200"],
           [Bios("5200.rom", required=True)]),
    System("a7800", "Atari 7800", "7800", "Atari", 1986, "prosystem",
           ["a78", "bin", "zip"], "Atari - 7800", ["7800"],
           [Bios("7800 BIOS (U).rom")]),
    System("lynx", "Atari Lynx", "Lynx", "Atari", 1989, "handy",
           ["lnx", "zip"], "Atari - Lynx", ["lynx"],
           [Bios("lynxboot.img", required=True)]),
    System("jaguar", "Atari Jaguar", "Jaguar", "Atari", 1993, "virtualjaguar",
           ["j64", "jag", "zip"], "Atari - Jaguar", ["jaguar"]),
    # ---- Others
    System("coleco", "ColecoVision", "Coleco", "Coleco", 1982, "gearcoleco",
           ["col", "zip"], "Coleco - ColecoVision", ["colecovision", "coleco"],
           [Bios("colecovision.rom", ["bios.col", "coleco.rom"], required=True)]),
    System("3do", "3DO", "3DO", "Panasonic", 1993, "opera",
           ["iso", "chd", "cue"], "The 3DO Company - 3DO", ["3do"],
           [Bios("panafz10.bin", required=True)], disc=True),
    System("arcade", "Arcade (FinalBurn Neo)", "Arcade", "Arcade", 1978, "fbneo",
           ["zip", "7z"], "FBNeo - Arcade Games", ["arcade", "fbneo", "finalburn", "mame", "neo geo", "neogeo"],
           [Bios("neogeo.zip", note="Needed for Neo Geo games; also found in the arcade folder")]),
    System("c64", "Commodore 64", "C64", "Commodore", 1982, "vice_x64",
           ["d64", "t64", "prg", "crt", "tap", "zip"], "Commodore - 64", ["commodore 64", "c64"]),
    System("vic20", "Commodore VIC-20", "VIC-20", "Commodore", 1980, "vice_xvic",
           ["prg", "crt", "d64", "tap", "zip", "20", "40", "60", "70", "a0", "b0"], "Commodore - VIC-20", ["vic-20", "vic20"]),
    System("plus4", "Commodore Plus/4", "Plus/4", "Commodore", 1984, "vice_xplus4",
           ["prg", "d64", "tap", "zip"], "Commodore - Plus-4", ["plus-4", "plus4", "plus/4"]),
    System("amiga", "Commodore Amiga", "Amiga", "Commodore", 1985, "puae",
           ["adf", "hdf", "lha", "ipf", "m3u", "zip"], "Commodore - Amiga", ["amiga"],
           [Bios("kick34005.A500", required=True), Bios("kick40068.A1200"), Bios("kick40063.A600")]),
    System("c128", "Commodore 128", "C128", "Commodore", 1985, "vice_x128",
           ["d64", "d71", "d81", "g64", "t64", "tap", "prg", "p00", "crt", "zip", "m3u"], "Commodore - 128",
           ["commodore 128", "c128"]),
    System("pet", "Commodore PET", "PET", "Commodore", 1977, "vice_xpet",
           ["prg", "p00", "d64", "d80", "d82", "t64", "tap", "zip"], "Commodore - PET",
           ["commodore pet", "cbm pet", "pet 2001"]),
    # ---- Sinclair
    System("zxs", "ZX Spectrum", "Spectrum", "Sinclair", 1982, "fuse",
           ["tzx", "tap", "z80", "rzx", "sna", "zip"], "Sinclair - ZX Spectrum",
           ["zx spectrum", "zxspectrum", "spectrum"]),
    System("zx81", "ZX81", "ZX81", "Sinclair", 1981, "81",
           ["p", "tzx", "t81", "zip"], "Sinclair - ZX 81", ["zx81", "zx 81"]),
    # ---- Amstrad
    System("cpc", "Amstrad CPC", "CPC", "Amstrad", 1984, "cap32",
           ["dsk", "sna", "cdt", "tap", "voc", "cpr", "m3u", "zip"], "Amstrad - CPC",
           ["amstrad cpc", "amstrad", "cpc 464", "cpc 6128", "cpc464", "cpc6128"]),
    # ---- PC
    System("dos", "MS-DOS PC", "DOS", "PC", 1981, "dosbox_pure",
           ["zip", "dosz", "exe", "com", "bat", "iso", "cue", "img", "ima", "vhd", "m3u"], "DOS",
           ["ms-dos", "msdos", "dos", "pc dos", "ibm pc"], threads=True,
           available=False, shelved=True,
           note="EmulatorJS's DOSBox Pure core isn't stable enough yet."),
]

BY_ID: dict[str, System] = {s.id: s for s in SYSTEMS}


def base_id(sid: str) -> str:
    """The western system a Japanese one is a version of (sfc -> snes); any other id as it is."""
    s = BY_ID.get(sid)
    return s.variant_of if s and s.variant_of else sid


def by_system(table: dict, sid: str, default=None):
    """table's entry for a system, else its western system's (variant_of)."""
    if sid in table:
        return table[sid]
    return table.get(base_id(sid), default)


def family(sid: str) -> set[str]:
    """A system and its other versions: {"sms", "mark3"} for either."""
    b = base_id(sid)
    return {b} | {s.id for s in SYSTEMS if s.variant_of == b}

# Arcade BIOS sets that must never show up as games.
ARCADE_BIOS_SETS = {
    "neogeo", "neocdz", "pgm", "decocass", "isgsm", "skns", "cchip", "bubsys",
    "nmk004", "ym2608", "midssio", "namcoc69", "namcoc70", "namcoc75", "coleco",
    "msx", "spectrum", "spec128", "fdsbios", "ngp", "sms", "gamegear", "megadriv",
}


# Folder names containing these are never auto-matched (systems we can't run
# that would otherwise hit a shorter alias, e.g. "PlayStation 3" -> "playstation").
NOT_SUPPORTED = ["playstation 3", "ps3", "playstation vita", "ps vita", "e-cards", "e cards",
                 "wii u", "switch", "3ds", "gamecube", "dreamcast"]


def _norm(s: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", s.lower()).strip() + " "


def suggest_system(folder_name: str) -> str | None:
    """Best-guess system id for a folder name, or None. Longest alias wins."""
    n = _norm(folder_name)
    if any(_norm(x) in n for x in NOT_SUPPORTED):
        return None
    best, best_len = None, 0
    for s in SYSTEMS:
        for a in s.aliases:
            a = _norm(a)
            if a in n and len(a) > best_len:
                best, best_len = s.id, len(a)
    return best
