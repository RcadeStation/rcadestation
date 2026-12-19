#!/usr/bin/env python3
"""cap32, the Amstrad CPC core (RcadeStation).

Part 1: fill_pathname's signature. cap32 carries an older libretro-common whose
fill_pathname returns void; RetroArch's (linked into the same WebAssembly
module) returns size_t. wasm-ld keeps one definition and turns calls made with
the other signature into traps ("function signature mismatch: fill_pathname"),
so every disk image crashed retro_load_game ("RuntimeError: unreachable") as
the disk list named it. The stock EmulatorJS build has the same trap. Here
cap32's copy is declared and defined the way RetroArch's is.

Usage: python3 cap32.py /path/to/libretro-cap32
"""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def edit(rel, old, new):
    p = root / rel
    s = p.read_text(encoding="latin-1")
    if new in s:
        return
    n = s.count(old)
    if n != 1:
        sys.exit(f"cap32.py: patch point in {rel} found {n}x, expected 1: {old[:70]!r}")
    p.write_text(s.replace(old, new), encoding="latin-1")


# ---- part 1: fill_pathname returns size_t, as RetroArch's does
edit("libretro-common/include/file/file_path.h",
     "void fill_pathname(char *out_path, const char *in_path,",
     "size_t fill_pathname(char *out_path, const char *in_path,   /* RcadeStation: RetroArch's signature */")
edit("libretro-common/file/file_path.c",
     """void fill_pathname(char *out_path, const char *in_path,
      const char *replace, size_t size)
{""",
     """size_t fill_pathname(char *out_path, const char *in_path,   /* RcadeStation: RetroArch's signature */
      const char *replace, size_t size)
{""")
edit("libretro-common/file/file_path.c",
     """   fill_pathname_noext(out_path, tmp_path, replace, size);
}""",
     """   fill_pathname_noext(out_path, tmp_path, replace, size);
   return strlen(out_path);
}""")
