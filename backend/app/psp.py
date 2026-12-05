"""PSP disc IDs (e.g. "ULUS10105"), read from a game's ISO, CSO or PBP file.

A PSP game keeps its saves in memory-stick folders named after its disc ID
(SAVEDATA/ULUS10105DATA00, ...), so the player can tell which of the
emulator's save folders belong to the game it is running."""
import re
import struct
import zlib

SECTOR = 2048
_ID = re.compile(rb"([A-Z]{4})-?(\d{5})")


class _Image:
    """Reads 2048-byte sectors from a plain ISO or a CSO (compressed ISO)."""

    def __init__(self, f):
        self.f = f
        f.seek(0)
        head = f.read(24)
        self.cso = head[:4] == b"CISO"
        if self.cso:
            _magic, _hsize, total, self.block, _ver, self.align = struct.unpack("<4sIQIBB", head[:22])
            n = (total + self.block - 1) // self.block
            f.seek(24)
            self.index = struct.unpack(f"<{n + 1}I", f.read(4 * (n + 1)))

    def sector(self, lba: int) -> bytes:
        if not self.cso:
            self.f.seek(lba * SECTOR)
            return self.f.read(SECTOR)
        pos = lba * SECTOR
        b = pos // self.block
        start, end = self.index[b], self.index[b + 1]
        plain = start & 0x80000000
        off = (start & 0x7FFFFFFF) << self.align
        size = ((end & 0x7FFFFFFF) << self.align) - off
        self.f.seek(off)
        raw = self.f.read(size)
        data = raw if plain else zlib.decompress(raw, -15)
        o = pos % self.block
        return data[o:o + SECTOR]

    def read(self, lba: int, length: int) -> bytes:
        out = b""
        while len(out) < length:
            out += self.sector(lba)
            lba += 1
        return out[:length]


def _find(img: _Image, extent: int, size: int, name: bytes):
    """A file or folder's (extent, size) in an ISO 9660 directory."""
    data = img.read(extent, size)
    i = 0
    while i < len(data):
        n = data[i]
        if n == 0:   # records don't cross sectors: skip to the next one
            i = (i // SECTOR + 1) * SECTOR
            continue
        ident = data[i + 33:i + 33 + data[i + 32]].split(b";")[0].upper()
        if ident == name:
            return struct.unpack_from("<I", data, i + 2)[0], struct.unpack_from("<I", data, i + 10)[0]
        i += n
    return None


def disc_id_from(f) -> str | None:
    f.seek(0)
    head = f.read(16)
    if head[:4] == b"\0PBP":   # EBOOT.PBP (PSN games): PARAM.SFO is its first section
        sfo_at, next_at = struct.unpack_from("<II", head, 8)
        f.seek(sfo_at)
        m = _ID.search(f.read(max(0, min(next_at - sfo_at, 4096))))
        return (m.group(1) + m.group(2)).decode() if m else None
    img = _Image(f)
    pvd = img.sector(16)
    if pvd[1:6] != b"CD001":
        return None
    root = pvd[156:190]
    extent, size = struct.unpack_from("<I", root, 2)[0], struct.unpack_from("<I", root, 10)[0]
    umd = _find(img, extent, size, b"UMD_DATA.BIN")
    if umd:   # "ULUS-10105|..."
        m = _ID.match(img.read(umd[0], min(umd[1], 64)))
        if m:
            return (m.group(1) + m.group(2)).decode()
    game = _find(img, extent, size, b"PSP_GAME")
    sfo = game and _find(img, game[0], game[1], b"PARAM.SFO")
    if sfo:
        m = _ID.search(img.read(sfo[0], min(sfo[1], 4096)))
        if m:
            return (m.group(1) + m.group(2)).decode()
    return None


_cache: dict[tuple, str | None] = {}


def disc_id(src, rel: str, key) -> str | None:
    """Cached per file: key identifies it (path and size, so a replaced file is read again)."""
    if key not in _cache:
        try:
            with src.open(rel) as f:
                _cache[key] = disc_id_from(f)
        except Exception:
            _cache[key] = None
    return _cache[key]
