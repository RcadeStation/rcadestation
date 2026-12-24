#!/usr/bin/env python3
"""flycast, the Dreamcast core (RcadeStation desktop app).

The memory card (VMU) file is the game's save: the app uploads it to the server
when the game saves. Flycast writes the card with fseek/fwrite and never
flushes, so the last block a game wrote could still sit in the C library's
buffer when the app read the file. Here every write to the card file is
flushed at once.

Usage: python3 flycast.py /path/to/flycast
"""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def edit(rel, old, new):
    p = root / rel
    s = p.read_text(encoding="utf-8")
    if new in s:
        return
    if s.count(old) != 1:
        sys.exit(f"flycast.py: {rel}: expected one match for {old[:60]!r}, found {s.count(old)}")
    p.write_text(s.replace(old, new), encoding="utf-8")


edit("core/hw/maple/maple_devs.cpp",
     """		if (std::fwrite(flash_data, sizeof(flash_data), 1, file) != 1) {
			ERROR_LOG(MAPLE, "Failed to write the VMU %s to disk", logical_port);
			return false;
		}
		fullSaveNeeded = false;""",
     """		if (std::fwrite(flash_data, sizeof(flash_data), 1, file) != 1) {
			ERROR_LOG(MAPLE, "Failed to write the VMU %s to disk", logical_port);
			return false;
		}
		std::fflush(file); // (RcadeStation: on disk now, the app syncs this file)
		fullSaveNeeded = false;""")

edit("core/hw/maple/maple_devs.cpp",
     """							else if (std::fseek(file, write_adr, SEEK_SET) != 0
									|| std::fwrite(&flash_data[write_adr], write_len, 1, file) != 1)
							{
								ERROR_LOG(MAPLE, "Failed to save VMU %s: I/O error", logical_port);
								return MDRE_FileError; // I/O error
							}""",
     """							else if (std::fseek(file, write_adr, SEEK_SET) != 0
									|| std::fwrite(&flash_data[write_adr], write_len, 1, file) != 1)
							{
								ERROR_LOG(MAPLE, "Failed to save VMU %s: I/O error", logical_port);
								return MDRE_FileError; // I/O error
							}
							std::fflush(file); // (RcadeStation: on disk now, the app syncs this file)""")
