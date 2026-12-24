"""A PS3 package (.pkg) read as the folder RPCS3 would install it to (dev_hdd0/game/<title id>):
the desktop app streams a digital game file by file instead of downloading and installing
the whole package first.

A package's files sit one after another in its data area, encrypted with AES-128 in
counter mode (the counter starts at the header's nonce, one step per 16 bytes), so any
piece of any file can be read and decrypted on its own. The keys are the public package
keys RPCS3 itself carries (rpcs3/Crypto/key_vault.h); the game's own content stays
encrypted inside the files (EBOOT.BIN, EDATs) and RPCS3 opens it with the game's licence.
"""
from __future__ import annotations

import io
import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

KEYS = {
    "ps3": bytes.fromhex("2e7b71d7c9c9a14ea3221f188828b8f8"),
    "idu": bytes.fromhex("5db911e6b7e50a7d321538fd7c66f17b"),
}
RELEASE, PS3 = 0x8000, 0x0001
FOLDER_TYPES = {0x04, 0x12}
# files RPCS3 writes out exactly as they are in the package (an SDAT, 0x09, is decrypted while
# installing: a package with one goes the old way, installed whole)
PLAIN_TYPES = {0x01, 0x02, 0x03, 0x05, 0x06, 0x0E, 0x10, 0x11, 0x13, 0x14, 0x15, 0x16, 0x18, 0x19}
MASK = (1 << 128) - 1


def _header(read) -> dict | None:
    h = read(0, 0x80)
    if len(h) < 0x80 or h[:4] != b"\x7fPKG":
        return None
    ptype, plat, _mo, _mc, _ms, count, _size, doff, dsize = struct.unpack(">HHIIIIQQQ", h[4:0x30])
    cid = h[0x30:0x60].split(b"\0")[0].decode("ascii", "replace")
    return {"type": ptype, "platform": plat, "count": count, "data_offset": doff, "data_size": dsize,
            "cid": cid, "klic": h[0x70:0x80].hex()}


def _decrypt(key: bytes, klic: int, offset: int, data: bytes) -> bytes:
    """`data` read from `offset` inside the data area (any offset, any length)."""
    skip = offset % 16
    ctr = ((klic + offset // 16) & MASK).to_bytes(16, "big")
    d = Cipher(algorithms.AES(key), modes.CTR(ctr)).decryptor()
    return d.update(b"\0" * skip + data)[skip:]


def read_package(read) -> dict | None:
    """The package's game folder: {"cid", "tid", "key", "klic", "data_offset",
    "files": [(path, size, offset in the package)...]} with paths below the title id
    ("NPUB31136/USRDIR/EBOOT.BIN"), sorted. None if it isn't a PS3 game package this can stream."""
    h = _header(read)
    if not h or h["type"] != RELEASE or h["platform"] != PS3 or not 0 < h["count"] < 200_000:
        return None
    tid = h["cid"][7:16]
    if len(tid) != 9 or not tid.isalnum():
        return None
    klic = int(h["klic"], 16)
    raw = read(h["data_offset"], h["count"] * 32)
    for name, key in KEYS.items():
        ents = _decrypt(key, klic, 0, raw)
        files, ok = [], True
        for i in range(h["count"]):
            no, ns, fo, fs, ty, pad = struct.unpack(">IIQQII", ents[i * 32:i * 32 + 32])
            if pad or ns == 0 or ns > 4096 or no + ns > h["data_size"] or fo + fs > h["data_size"]:
                ok = False
                break
            path = _decrypt(key, klic, no, read(h["data_offset"] + no, ns)).split(b"\0")[0]
            try:
                path = path.decode("utf-8")
            except UnicodeDecodeError:
                ok = False
                break
            parts = path.split("/")
            if path.startswith("/") or any(p in ("", ".", "..") for p in parts):
                ok = False
                break
            t = ty & 0xFF
            if t in FOLDER_TYPES:
                continue
            if ty & 0x10000000 or t not in PLAIN_TYPES:
                return None          # (PSP content, an SDAT, or a type this doesn't know)
            files.append((f"{tid}/{path}", fs, h["data_offset"] + fo))
        if ok:
            if not any(p == f"{tid}/USRDIR/EBOOT.BIN" for p, _s, _o in files):
                return None          # (an update or extra content, not a game)
            files.sort()
            return {"cid": h["cid"], "tid": tid, "key": name, "klic": h["klic"],
                    "data_offset": h["data_offset"], "files": files}
    return None


class Reader(io.RawIOBase):
    """A package opened for reading, decrypted as it is read: seek to a file's offset in the
    package (read_package) and read its plain bytes."""

    def __init__(self, fh, meta: dict):
        self.fh, self.pos = fh, 0
        self.key, self.klic, self.base = KEYS[meta["key"]], int(meta["klic"], 16), meta["data_offset"]

    def readable(self):
        return True

    def seekable(self):
        return True

    def seek(self, pos, whence=0):
        self.pos = pos if whence == 0 else self.pos + pos if whence == 1 else self.fh.seek(0, 2) + pos
        return self.pos

    def tell(self):
        return self.pos

    def read(self, n=-1):
        self.fh.seek(self.pos)
        data = self.fh.read() if n is None or n < 0 else self.fh.read(n)
        if not data:
            return b""
        start = self.pos
        self.pos += len(data)
        if start + len(data) <= self.base:
            return data
        head = max(0, self.base - start)          # (the header, before the data area, is plain)
        return data[:head] + _decrypt(self.key, self.klic, start + head - self.base, data[head:])

    def close(self):
        try:
            self.fh.close()
        finally:
            super().close()


class Source:
    """A library source whose package (at `rel`) opens decrypted (api_library's folder-game reads)."""

    def __init__(self, src, rel: str, meta: dict):
        self.src, self.rel, self.meta = src, rel, meta

    def open(self, rel):
        fh = self.src.open(rel)
        return Reader(fh, self.meta) if rel == self.rel else fh

    def __getattr__(self, name):
        return getattr(self.src, name)
