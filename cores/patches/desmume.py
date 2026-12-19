#!/usr/bin/env python3
"""DeSmuME (RcadeStation): the ARM interpreters dispatch through switches.

The interpreter runs every ARM instruction through a 4096-entry table of handler
pointers (arm_instructions_set) and every Thumb instruction through a 1024-entry
one. In WebAssembly each of those is a call_indirect the engine can't inline,
and on the DS's two CPUs it is a large part of a frame. The tables are constant,
so here each becomes a switch over the same index, generated from the same
tabdef list in the same order: case n calls the handler at entry n, and the
compiler can inline the handlers. Behaviour is unchanged. The JIT (not built for
the browser) keeps the tables.

Usage: python3 desmume.py /path/to/desmume
"""
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
SRC = root / "desmume/src"


def edit(rel, old, new):
    p = SRC / rel
    s = p.read_text(encoding="latin-1")
    if new in s:
        return
    n = s.count(old)
    if n != 1:
        sys.exit(f"desmume.py: patch point in {rel} found {n}x, expected 1: {old[:70]!r}")
    p.write_text(s.replace(old, new), encoding="latin-1")


def handlers(tabdef, size):
    names = re.findall(r"TABDECL\((\w+)\)", (SRC / tabdef).read_text(encoding="latin-1"))
    if len(names) != size:
        sys.exit(f"desmume.py: {tabdef} has {len(names)} entries, not {size}")
    return names


def switch(fn, names, index):
    groups = {}
    for i, h in enumerate(names):
        groups.setdefault(h, []).append(i)
    lines = [f"/* RcadeStation: the table above as a switch (cores/patches/desmume.py) */",
             f"template<int PROCNUM> u32 {fn}(const u32 i)", "{", f"\tswitch ({index})", "\t{"]
    for h, idx in groups.items():
        for k in range(0, len(idx), 8):
            lines.append("\t" + " ".join(f"case {i}:" for i in idx[k:k + 8]))
        lines.append(f"\t\treturn {h}<PROCNUM>(i);")
    lines += ["\t}", "\treturn 0;", "}", f"template u32 {fn}<0>(const u32 i);", f"template u32 {fn}<1>(const u32 i);", ""]
    return "\n".join(lines)


ARM_END = """const OpFunc arm_instructions_set[2][4096] = {{
#define TABDECL(x) x<0>
#include "instruction_tabdef.inc"
#undef TABDECL
},{
#define TABDECL(x) x<1>
#include "instruction_tabdef.inc"
#undef TABDECL
}};
"""
edit("arm_instructions.cpp", ARM_END,
     ARM_END + "\n" + switch("rcade_arm_exec", handlers("instruction_tabdef.inc", 4096), "INSTRUCTION_INDEX(i)"))

THUMB_END = ARM_END.replace("arm_instructions_set[2][4096]", "thumb_instructions_set[2][1024]") \
                   .replace("instruction_tabdef.inc", "thumb_tabdef.inc")
edit("thumb_instructions.cpp", THUMB_END,
     THUMB_END + "\n" + switch("rcade_thumb_exec", handlers("thumb_tabdef.inc", 1024), "i >> 6"))

edit("instructions.h", "extern const char* thumb_instruction_names[1024];\n",
     "extern const char* thumb_instruction_names[1024];\n"
     "// RcadeStation: the same tables as switches (cores/patches/desmume.py)\n"
     "template<int PROCNUM> u32 rcade_arm_exec(const u32 i);\n"
     "template<int PROCNUM> u32 rcade_thumb_exec(const u32 i);\n")

edit("armcpu.cpp",
     "\t\t\tcExecute = arm_instructions_set[PROCNUM][INSTRUCTION_INDEX(ARMPROC.instruction)](ARMPROC.instruction);\n",
     "\t\t\tcExecute = rcade_arm_exec<PROCNUM>(ARMPROC.instruction);   // RcadeStation: was arm_instructions_set[PROCNUM][...]\n")
edit("armcpu.cpp",
     "\tcExecute = thumb_instructions_set[PROCNUM][ARMPROC.instruction>>6](ARMPROC.instruction);\n",
     "\tcExecute = rcade_thumb_exec<PROCNUM>(ARMPROC.instruction);   // RcadeStation: was thumb_instructions_set[PROCNUM][...]\n")

print("patched", root)
