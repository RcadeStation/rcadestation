#!/usr/bin/env python3
"""Exact save states for Beetle WonderSwan (RcadeStation rollback netplay).

A few values outlive a frame but aren't in the save state: the CPU's
effective-address temporaries and the sound unit's last output levels and
HyperVoice sample. After a rollback they still hold the values from frames
that were undone, so the re-run can come out differently from the other
player's machine. Save them too. Mednafen matches state fields by name, so
older states still load (the new fields just keep their current values).

Usage: python3 mednafen_wswan.py /path/to/beetle-wswan-libretro
"""
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "mednafen" / "wswan"
TAG = "RcadeStation: netplay-exact"


def edit(rel, old, new):
    p = root / rel
    s = p.read_text()
    if new in s:
        return
    if old not in s:
        sys.exit(f"patch point not found in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


edit("v30mz.c", '      SFVARN(PSW, "PSW"),\n      SFEND',
     '      SFVARN(PSW, "PSW"),\n'
     f'      /* {TAG} */\n'
     '      SFVARN(EA, "EA"),\n      SFVARN(EO, "EO"),\n      SFVARN(E16, "E16"),\n      SFEND')

edit("sound.c", "      SFVAR(nreg),\n      SFEND",
     "      SFVAR(nreg),\n"
     f"      /* {TAG} */\n"
     '      SFVAR(HyperVoice),\n      SFVAR(last_v_val),\n'
     '      SFARRAY32N(&last_hv_val[0], 2, "last_hv_val"),\n'
     '      SFARRAY32N(&sample_cache[0][0], 8, "sample_cache"),\n'
     '      SFARRAY32N(&last_val[0][0], 8, "last_val"),\n'
     "      SFEND")

print("patched", root)
