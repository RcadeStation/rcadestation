"""The CRC32 of each cartridge game's contents, for the library's completeness
(completeness.py): a release is owned when a game's file is one of its known
dumps, whatever either is called. Release lists rename games between editions
("1080 TenEighty Snowboarding" is now "1080 Snowboarding"), and a library named
after an older edition would otherwise show games it has as missing.

The CRCs are worked out in the background, a system at a time, and kept with
the file's size and date (a changed file is read again). A .zip's own record
of its file's CRC is used as it is, so most cartridge libraries cost a look at
each zip's index; a loose file, or one that needs its bytes put right first, is
read once:
- copier and emulator headers the release lists leave out: iNES/FDS (16
  bytes), SNES copier (512), Lynx (64), Atari 7800 (128);
- N64 dumps in the other byte orders (.v64, .n64): the lists have the big-endian .z64.
Discs, archives other than .zip, and folder games are left to the names.
"""
from __future__ import annotations

import logging
import posixpath
import threading
import zipfile
import zlib
from contextlib import nullcontext as _nothing

from . import db

log = logging.getLogger("rcade.filecrc")

# (cartridge files only: a disc's tracks are named, not one file's CRC)
_ROM_EXTS = {"nes", "fds", "unf", "unif", "sfc", "smc", "fig", "swc", "bs", "gb", "gbc", "gba", "sgb", "n64", "z64", "v64",
             "nds", "dsi", "md", "gen", "smd", "bin", "32x", "sms", "gg", "sg", "sc", "pce", "sgx", "ws", "wsc", "ngp", "ngc",
             "npc", "a26", "a52", "a78", "lnx", "lyx", "j64", "jag", "col", "cv", "int", "vb", "vboy", "min", "pok", "rom",
             "mx1", "mx2", "o2", "chf", "vec", "tic", "sv", "gw",
             # home computers' disk, tape and cartridge images (their lists record those)
             "d64", "d71", "d81", "g64", "t64", "tap", "prg", "crt", "p00", "dsk", "cdt", "tzx", "z80", "sna", "adf", "dms",
             "atr", "xex", "xfd", "cas", "st", "msa", "do", "po", "nib", "2mg", "woz", "d88", "fdi", "hdm", "dim", "mgt", "trd", "scl"}
# (arcade sets: a game's zip shares files with its parent and other games: names only)
_SKIP_SYSTEMS = {"arcade"}
_MAX = 256 << 20          # (bigger files: not cartridges)
_busy: set[str] = set()
_lock = threading.Lock()
_one_at_a_time = threading.Lock()      # (one system's files read at a time: the share isn't flooded)


def init_tables(c) -> None:
    c.execute("CREATE TABLE IF NOT EXISTS game_crc (game_id INTEGER PRIMARY KEY, size INTEGER, mtime REAL, crcs TEXT)")


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _variants(data: bytes, name: str) -> list[int]:
    """CRCs of a file's contents as the release lists may record them: as it is,
    without a header, and (N64) in big-endian byte order."""
    out = [zlib.crc32(data)]
    ext = _ext(name)
    head = 0
    if data[:4] in (b"NES\x1a", b"FDS\x1a"):
        head = 16
    elif data[:4] == b"LYNX":
        head = 64
    elif data[1:10] == b"ATARI7800":
        head = 128
    elif ext in ("sfc", "smc", "fig", "swc") and len(data) % 1024 == 512:
        head = 512
    if head:
        out.append(zlib.crc32(data[head:]))
    if ext in ("n64", "v64", "z64") and len(data) >= 4:
        first = data[:4]
        if first == b"\x37\x80\x40\x12":        # .v64: 16-bit words swapped
            b = bytearray(data)
            b[0::2], b[1::2] = data[1::2], data[0::2]
            out.append(zlib.crc32(bytes(b)))
        elif first == b"\x40\x12\x37\x80":      # .n64: 32-bit words little-endian
            b = bytearray(data)
            b[0::4], b[1::4], b[2::4], b[3::4] = data[3::4], data[2::4], data[1::4], data[0::4]
            out.append(zlib.crc32(bytes(b)))
    return out


def _needs_bytes(name: str) -> bool:
    """Could the file's CRC differ from the list's (a header, a byte order)? Then it's read."""
    return _ext(name) in ("nes", "fds", "sfc", "smc", "fig", "swc", "lnx", "lyx", "a78", "n64", "v64", "z64")


def _crcs_of(src, path: str, name: str) -> list[int]:
    ext = _ext(name)
    with src.open(path) as fh:
        if ext == "zip":
            z = zipfile.ZipFile(fh)
            roms = [i for i in z.infolist() if not i.is_dir() and _ext(i.filename) in _ROM_EXTS and i.file_size <= _MAX]
            out: list[int] = []
            for i in roms[:8]:      # (a game: one file, now and then a few disks)
                if _needs_bytes(i.filename):
                    out += _variants(z.read(i), i.filename)
                else:
                    out.append(i.CRC)
            return out
        if ext in _ROM_EXTS:
            return _variants(fh.read(_MAX + 1)[:_MAX], name)
    return []


def _fill(system_id: str) -> None:
    from .api_library import _folder_src, _full
    try:
        rows = db.q("SELECT g.id, g.folder_id, g.rel_path, g.file_name, g.size, g.mtime, c.size AS csize, c.mtime AS cmtime"
                    " FROM games g LEFT JOIN game_crc c ON c.game_id=g.id WHERE g.system_id=?", (system_id,))
        todo = [r for r in rows if (r["csize"], r["cmtime"]) != (r["size"], r["mtime"])
                and (r["size"] or 0) <= _MAX and _ext(r["file_name"] or "") in _ROM_EXTS | {"zip"}]
        done = 0
        with _one_at_a_time if todo else _nothing():
            for r in todo:
                try:
                    folder, src = _folder_src(r)
                    crcs = _crcs_of(src, _full(folder, r["rel_path"]), r["file_name"] or r["rel_path"])
                except Exception as e:        # (a file that can't be read: tried again after it changes)
                    log.debug("crc of game %s: %s", r["id"], e)
                    crcs = []
                db.run("INSERT OR REPLACE INTO game_crc(game_id, size, mtime, crcs) VALUES(?,?,?,?)",
                       (r["id"], r["size"], r["mtime"], ",".join(f"{c:08x}" for c in crcs)))
                done += 1
        if done:
            log.info("file checksums: %d %s game(s) read", done, system_id)
    finally:
        with _lock:
            _busy.discard(system_id)


def library_crcs(system_id: str) -> set[str]:
    """The CRCs (8 hex digits) of the system's games' contents known so far; the rest
    are worked out in the background (the next look counts them)."""
    if system_id in _SKIP_SYSTEMS:
        return set()
    with _lock:
        if system_id not in _busy:
            _busy.add(system_id)
            threading.Thread(target=_fill, args=(system_id,), daemon=True, name=f"crc-{system_id}").start()
    out: set[str] = set()
    for r in db.q("SELECT c.crcs FROM game_crc c JOIN games g ON g.id=c.game_id AND g.size=c.size AND g.mtime=c.mtime"
                  " WHERE g.system_id=?", (system_id,)):
        if r["crcs"]:
            out.update(r["crcs"].split(","))
    return out
