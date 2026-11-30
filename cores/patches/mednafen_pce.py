#!/usr/bin/env python3
"""Exact save states for Beetle PCE (RcadeStation rollback netplay).

PCE_TimestampBase is a running cycle total that, per the source itself, is
"only used with the debugger". How a frame happens to be split leaves it a few
cycles apart on two machines that are otherwise identical, and since it is in
the save state, every desync check would fail. Leave it out of the state.
Mednafen matches state fields by name, so older states still load.

Usage: python3 mednafen_pce.py /path/to/beetle-pce-libretro
"""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / "mednafen/pce/pce.cpp"
s = p.read_text()
old = "\t\tSFVAR(PCE_TimestampBase),\n"
if old in s:
    p.write_text(s.replace(old, "\t\t/* SFVAR(PCE_TimestampBase): debugger-only, left out for exact states (RcadeStation) */\n", 1))
elif "debugger-only, left out" not in s:
    sys.exit("patch point not found in mednafen/pce/pce.cpp")
print("patched", p)
