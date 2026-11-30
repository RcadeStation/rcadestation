"""Build an uncompressed ZIP of small in-memory files (BIOS bundles).

Sizes and CRCs go in the local headers, which every unzip library reads.
"""
from __future__ import annotations

import struct
import time
import zlib
from typing import Iterator


def _dos_time(ts: float) -> tuple[int, int]:
    t = time.localtime(ts)
    return ((t.tm_hour << 11) | (t.tm_min << 5) | (t.tm_sec // 2),
            ((max(t.tm_year, 1980) - 1980) << 9) | (t.tm_mon << 5) | t.tm_mday)


class Member:
    def __init__(self, name: str, data: bytes):
        self.name = name.encode("utf-8")
        self.data = data
        self.size = len(data)


def total_size(members: list[Member]) -> int:
    n = sum(30 + 46 + 2 * len(m.name) + m.size for m in members)
    return n + 22


def stream(members: list[Member]) -> Iterator[bytes]:
    if total_size(members) >= 0xFFFFFFFF:
        raise ValueError("bundle too large (over 4 GB)")
    tm, dt = _dos_time(time.time())
    offset, central = 0, []
    flags = 0x0800  # UTF-8 names
    for m in members:
        crc = zlib.crc32(m.data)
        local = struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, flags, 0, tm, dt, crc, m.size, m.size, len(m.name), 0) + m.name
        yield local
        yield m.data
        central.append(struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, flags, 0, tm, dt, crc,
                                   m.size, m.size, len(m.name), 0, 0, 0, 0, 0, offset) + m.name)
        offset += len(local) + m.size
    cd = b"".join(central)
    yield cd
    yield struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(members), len(members), len(cd), offset, 0)
