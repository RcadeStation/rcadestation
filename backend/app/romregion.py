"""A cartridge's region from its own header, for a file whose name doesn't say
("Chrono Trigger.zip" dumped from a Super Famicom cart). Only "Japan" is told
apart: it is what turns on live translation and keeps a Japanese release beside
the English one in the library."""
from __future__ import annotations

import io
import logging
import zipfile

log = logging.getLogger("rcade.romregion")

SYSTEMS = {"snes", "gb", "gbc", "gba", "n64", "md"}     # (and Japan's own versions of them: reads())
MAX_ZIP = 96 << 20             # a zip read whole when the source can't seek


def _snes(d: bytes) -> str | None:
    if len(d) % 1024 == 512:   # a copier's header
        d = d[512:]
    for base in (0x7FC0, 0xFFC0, 0x40FFC0):     # LoROM, HiROM, ExHiROM
        h = d[base:base + 0x20]
        if len(h) < 0x20:
            continue
        chk, comp = h[0x1E] | h[0x1F] << 8, h[0x1C] | h[0x1D] << 8
        if chk ^ comp == 0xFFFF and all(32 <= b < 127 or b >= 0xA0 for b in h[:21] if b):
            return "Japan" if h[0x19] == 0 else ""
    return None


def _gb(d: bytes) -> str | None:
    if len(d) < 0x150 or d[0x104:0x108] != b"\xce\xed\x66\x66":     # the logo's first bytes
        return None
    return "Japan" if d[0x14A] == 0 else ""


def _gba(d: bytes) -> str | None:
    if len(d) < 0xC0 or d[0xB2] != 0x96:
        return None
    return "Japan" if d[0xAF:0xB0] == b"J" else ""


def _n64(d: bytes) -> str | None:
    if len(d) < 0x40:
        return None
    if d[:4] == b"\x37\x80\x40\x12":            # byte-swapped
        d = bytes(b for i in range(0, 0x40, 2) for b in (d[i + 1], d[i]))
    elif d[:4] == b"\x40\x12\x37\x80":          # little-endian
        d = bytes(b for i in range(0, 0x40, 4) for b in d[i:i + 4][::-1])
    elif d[:4] != b"\x80\x37\x12\x40":
        return None
    return "Japan" if d[0x3E:0x3F] == b"J" else ""


def _md(d: bytes) -> str | None:
    if len(d) < 0x200 or b"SEGA" not in d[0x100:0x110]:
        return None
    r = d[0x1F0:0x1F3].decode("latin-1").strip(" \x00")
    return "Japan" if r in ("J", "1") else ""


PARSE = {"snes": _snes, "gb": _gb, "gbc": _gb, "gba": _gba, "n64": _n64, "md": _md}
NEED = {"snes": 0x410000, "gb": 0x150, "gbc": 0x150, "gba": 0xC0, "n64": 0x40, "md": 0x200}


def reads(system_id: str) -> bool:
    """Can a cartridge's region be read from its header on this system? (A Super Famicom
    cartridge is read as the SNES one it is.)"""
    from .systems import base_id
    return base_id(system_id) in PARSE


def header_region(system_id: str, src, path: str) -> str | None:
    """"Japan", "" (another region), or None (couldn't tell: not a cartridge we know,
    a 7z, unreadable)."""
    from .systems import base_id
    system_id = base_id(system_id)
    if system_id not in PARSE:
        return None
    need = NEED[system_id]
    try:
        with src.open(path) as f:
            if path.lower().endswith(".zip"):
                try:
                    z = zipfile.ZipFile(f)
                except Exception:
                    f.seek(0)
                    z = zipfile.ZipFile(io.BytesIO(f.read(MAX_ZIP)))
                names = [n for n in z.namelist() if not n.endswith("/")]
                if not names:
                    return None
                with z.open(max(names, key=lambda n: z.getinfo(n).file_size)) as m:
                    data = m.read(need)
            elif path.lower().endswith(".7z"):
                return None
            else:
                data = f.read(need)
        return PARSE[system_id](data)
    except Exception:
        log.warning("couldn't read the header of %s", path, exc_info=True)
        return None
