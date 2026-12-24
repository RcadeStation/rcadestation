"""PS3 games kept as a plain ISO of the game's folder.

Some PS3 ISOs aren't disc images: they are an ordinary ISO 9660 image (made with a
Windows tool) of a folder copy of the disc (PS3_GAME/, PS3_DISC.SFB...), sometimes
with more next to it (an UPDATE folder of .pkg files). Their first sector has no PS3
region table, so RPCS3 won't boot them ("Invalid file or folder"). The game's folder
inside is a folder game like any other (trees.py): its files are listed here with
where each one sits in the image, and served from those places.

Names come from the Joliet tree when there is one (long names), else ISO 9660's.
"""
from __future__ import annotations

import posixpath
import struct

SECTOR = 2048


def _records(data: bytes, joliet: bool):
    """The entries of a directory's sectors: (name, lba, size, is_dir, more_extents)."""
    i = 0
    while i < len(data):
        n = data[i]
        if n == 0:                      # rest of this sector unused
            i = (i // SECTOR + 1) * SECTOR
            continue
        rec = data[i:i + n]
        i += n
        if len(rec) < 34:
            break
        ln = rec[32]
        raw = rec[33:33 + ln]
        if raw in (b"\0", b"\1"):       # . and ..
            continue
        name = raw.decode("utf-16-be", "replace") if joliet else raw.decode("latin-1")
        name = name.split(";")[0]
        if not joliet and name.endswith("."):
            name = name[:-1]
        flags = rec[25]
        yield name, struct.unpack_from("<I", rec, 2)[0], struct.unpack_from("<I", rec, 10)[0], bool(flags & 2), bool(flags & 0x80)


def files(read) -> list[tuple[str, int, int]] | None:
    """Every file of the image: (path, size, byte offset), or None if it isn't ISO 9660.
    `read(offset, n)` reads the image. A file in several pieces (over 4 GB) counts only
    if its pieces follow each other."""
    head = None
    joliet = False
    for s in range(16, 32):
        vd = read(s * SECTOR, SECTOR)
        if len(vd) < SECTOR or vd[1:6] != b"CD001":
            return None
        if vd[0] == 1 and head is None:
            head = vd
        elif vd[0] == 2 and vd[88:91] in (b"%/@", b"%/C", b"%/E"):
            head, joliet = vd, True
        elif vd[0] == 255:
            break
    if head is None:
        return None
    root = head[156:190]
    out: list[tuple[str, int, int]] = []
    todo = [("", struct.unpack_from("<I", root, 2)[0], struct.unpack_from("<I", root, 10)[0])]
    seen = set()
    while todo:
        path, lba, size = todo.pop()
        if lba in seen or size > 64 << 20:
            continue
        seen.add(lba)
        data = read(lba * SECTOR, size)
        part = None                     # a file still in pieces: [name, offset, size, next lba]
        for name, at, n, is_dir, more in _records(data, joliet):
            full = posixpath.join(path, name) if path else name
            if is_dir:
                todo.append((full, at, n))
                continue
            if part and part[0] == full and part[3] == at:
                part[2] += n
                part[3] = at + (n + SECTOR - 1) // SECTOR
            else:
                if part:
                    out.append((part[0], part[2], part[1]))
                part = [full, at * SECTOR, n, at + (n + SECTOR - 1) // SECTOR]
            if not more:
                out.append((part[0], part[2], part[1]))
                part = None
        if part:
            out.append((part[0], part[2], part[1]))
    return out


def is_plain_iso(read) -> bool:
    """An ISO 9660 image without a PS3 disc's region table (its first sector's region
    count is 0): a copy of a folder, not of a disc."""
    head = read(0, 4)
    vd = read(16 * SECTOR, 8)
    return len(head) == 4 and struct.unpack(">I", head)[0] == 0 and vd[1:6] == b"CD001"


def game(read) -> tuple[str, list[tuple[str, int, int]]] | None:
    """The PS3 game in a plain ISO: (its folder inside the image, its files as
    (path inside that folder, size, offset), in path order), or None."""
    if not is_plain_iso(read):
        return None
    every = files(read)
    if not every:
        return None
    low = {p.lower(): p for p, _n, _o in every}
    roots = sorted({p[:-len("ps3_game/usrdir/eboot.bin")].rstrip("/") for p in low
                    if p.endswith("ps3_game/usrdir/eboot.bin") and (p[:-len("usrdir/eboot.bin")] + "param.sfo") in low},
                   key=len)
    if not roots:
        return None
    root_low = roots[0]
    root = posixpath.dirname(posixpath.dirname(posixpath.dirname(low[root_low + ("/" if root_low else "") + "ps3_game/usrdir/eboot.bin"])))
    pre = root + "/" if root else ""
    mine = sorted((p[len(pre):], n, o) for p, n, o in every if p.startswith(pre))
    return root, mine
