#!/usr/bin/env python3
"""Exact save states for the Famicom Disk System (FCEUmm; RcadeStation rollback netplay).

The FDS sound unit's timing lives partly outside its save state: the sub-cycle
accumulator that decides when the next sound clock fires (fdso.count), the
envelope timer (fdso.envcount), the two envelope step counters (a static
inside DoEnv) and the render position (FBC). After a rollback they carry on
from frames that were undone, so the modulation clock (CLOC, B88) and the
envelope levels, which games can read back at $4090/$4092, drift apart.
Found by the boot test's rollback check (Bubble Bobble, FDS).

They are added to the state as new chunks. Older states still load (the
chunks are just missing), and plain NES games are unaffected.

Usage: python3 fceumm.py /path/to/libretro-fceumm
"""
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "src"
TAG = "RcadeStation: netplay-exact"


p = root / "fds_apu.c"
s = p.read_text()


def edit(old, new):
    global s
    if s.count(old) != 1:
        sys.exit(f"patch point in fds_apu.c found {s.count(old)}x, expected 1: {old[:70]!r}")
    s = s.replace(old, new, 1)


if TAG in s:
    sys.exit(0)        # already patched
# the envelope step counters and the render position move up, so the state can reach them
edit("\nstatic int32 FBC = 0;\n", "\n")
edit("\t\t\tstatic int counto[2] = { 0, 0 };\n\n", "")
edit("static FDSSOUND fdso;\n",
     f"static FDSSOUND fdso;\nstatic int counto[2] = {{ 0, 0 }};   /* {TAG}: was a static inside DoEnv */\nstatic int32 FBC = 0;\n")
edit('\tAddExState(&b17latch76, 4, 1, "B76");\n',
     '\tAddExState(&b17latch76, 4, 1, "B76");\n'
     f'\t/* {TAG}: the sound unit\'s timing */\n'
     '\tAddExState(&fdso.count, 8, 1, "FCNT");\n'
     '\tAddExState(&fdso.envcount, 8, 1, "FENV");\n'
     '\tAddExState(&counto[0], 4, 1, "FCO0");\n'
     '\tAddExState(&counto[1], 4, 1, "FCO1");\n'
     '\tAddExState(&FBC, 4, 1, "FFBC");\n')
p.write_text(s)
