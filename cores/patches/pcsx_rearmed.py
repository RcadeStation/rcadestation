#!/usr/bin/env python3
"""Exact save states for PCSX ReARMed (RcadeStation rollback netplay).

1. Every save state stores save_counter, a count of how many states this
   machine has saved (a diagnostic). Rollback snapshots make that number
   different on every machine, so desync checks would always fail. Store 0
   (which loading already treats as "not set").

2. Only part of the CPU state is saved, and a frame can end anywhere: the
   interpreter's cycle fraction (subCycle), a pending delayed load (dloadSel,
   dloadReg, dloadVal) and branchSeen are lost on load, so a machine that
   rolled back runs slightly differently. They go into the misc block that
   PCSX already keeps in an unused part of the hardware registers (saved with
   them); older states read zeros there, which is the reset value.

Usage: python3 pcsx_rearmed.py /path/to/pcsx_rearmed
"""
import sys
from pathlib import Path

root = Path(sys.argv[1])
TAG = "RcadeStation: netplay-exact"


def edit(rel, old, new):
    p = root / rel
    s = p.read_text()
    if new in s:
        return
    if old not in s:
        sys.exit(f"patch point not found in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


edit("libpcsxcore/misc.c", "\tmisc->save_counter = ++save_counter;\n",
     f"\tmisc->save_counter = 0;\t// {TAG}: was ++save_counter, differs per machine\n")

edit("libpcsxcore/misc.c", "\tu32 save_counter;\n};\n",
     f"\tu32 save_counter;\n\t// {TAG}: interpreter state a frame can end in\n"
     "\tu32 rcade_subCycle;\n\tu32 rcade_dloadVal[2];\n"
     "\tu8 rcade_dloadSel, rcade_dloadReg[2], rcade_branchSeen;\n};\n")
edit("libpcsxcore/misc.c", "\tmisc->CdromFrontendId = CdromFrontendId;\n\tmisc->save_counter = 0;",
     "\tmisc->CdromFrontendId = CdromFrontendId;\n"
     "\tmisc->rcade_subCycle = psxRegs.subCycle;\n"
     "\tmisc->rcade_dloadVal[0] = psxRegs.dloadVal[0]; misc->rcade_dloadVal[1] = psxRegs.dloadVal[1];\n"
     "\tmisc->rcade_dloadSel = psxRegs.dloadSel; misc->rcade_dloadReg[0] = psxRegs.dloadReg[0];\n"
     "\tmisc->rcade_dloadReg[1] = psxRegs.dloadReg[1]; misc->rcade_branchSeen = psxRegs.branchSeen;\n"
     "\tmisc->save_counter = 0;")
edit("libpcsxcore/misc.c", "\t\tif (misc->save_counter)\n\t\t\tsave_counter = misc->save_counter;\n",
     "\t\tif (misc->save_counter)\n\t\t\tsave_counter = misc->save_counter;\n"
     f"\t\t// {TAG}\n"
     "\t\tpsxRegs.subCycle = misc->rcade_subCycle;\n"
     "\t\tpsxRegs.dloadVal[0] = misc->rcade_dloadVal[0]; psxRegs.dloadVal[1] = misc->rcade_dloadVal[1];\n"
     "\t\tpsxRegs.dloadSel = misc->rcade_dloadSel; psxRegs.dloadReg[0] = misc->rcade_dloadReg[0];\n"
     "\t\tpsxRegs.dloadReg[1] = misc->rcade_dloadReg[1]; psxRegs.branchSeen = misc->rcade_branchSeen;\n")

print("patched", root)
