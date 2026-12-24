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


# ---------------------------------------------------------------- no WebAssembly SIMD
# Upstream builds with -msimd128. A browser without WebAssembly SIMD (Safari before 16.4,
# Chrome before 91) then can't load the core at all. Without it, Chrome measured the same speed
# (MediEvil II 4.05 vs 4.04 ms a frame, 2026-12-15), so PlayStation also runs on those older
# browsers. Saturn and N64 keep SIMD, which they need for speed (systems.py simd=True).
_mk = root / "Makefile.libretro"
_mk.write_text(_mk.read_text().replace("CFLAGS += -msimd128 -ftree-vectorize\n", "CFLAGS += -ftree-vectorize\n"))
if "-msimd128" in _mk.read_text():
    sys.exit("Makefile.libretro: -msimd128 is still set somewhere")

# ---------------------------------------------------------------- a quicker interpreter
# Browsers can't use PCSX's recompiler, so every PlayStation game runs on the
# interpreter, and most of a frame is spent there. Three changes, each running
# the same instructions in the same order with the same results (native picture
# and sound hashes identical over 3000 frames of six games); in Chrome MediEvil
# II went from 5.1 to 4.0 ms a frame.
#
# 1. The event check after every branch shifted through up to 20 pending-event
#    bits one at a time; it now jumps straight to each set bit (the same events,
#    in the same order).
edit("libpcsxcore/psxevents.c", """	for (irq = 0, irq_bits = regs->interrupt; irq_bits != 0; irq++, irq_bits >>= 1) {
		if (!(irq_bits & 1))
			continue;
		if ((s32)(cycle - regs->event_cycles[irq]) >= 0) {""", """	/* RcadeStation: straight to each pending event (the same ones, in the same order) */
	for (irq_bits = regs->interrupt; irq_bits != 0; irq_bits &= irq_bits - 1) {
		irq = __builtin_ctz(irq_bits);
		if ((s32)(cycle - regs->event_cycles[irq]) >= 0) {""")

# 2. Each instruction was fetched through a function pointer, an indirect call
#    WebAssembly never inlines; without instruction-cache emulation (the usual
#    case) the plain fetch is now called directly.
edit("libpcsxcore/psxinterpreter.c", """static inline void execI_(u8 **memRLUT, psxRegisters *regs) {
	u32 pc = regs->pc;

	addCycle(regs);
	dloadStep(regs);

	regs->pc += 4;
	regs->code = fetch(regs, memRLUT, pc);""", """static inline void execI_(u8 **memRLUT, psxRegisters *regs) {
	u32 pc = regs->pc;

	addCycle(regs);
	dloadStep(regs);

	regs->pc += 4;
	/* RcadeStation: the usual fetch called directly, so it can be inlined */
	regs->code = likely(fetch == fetchNoCache) ? fetchNoCache(regs, memRLUT, pc) : fetch(regs, memRLUT, pc);""")

# 3. The opcode tables (psxBSC, and psxSPC for the register operations) become
#    switches over the same handlers, written out below from the tables
#    themselves. Natively this is a little slower (indirect calls are cheap
#    there); in WebAssembly it is the bigger part of the gain. Entries that
#    settings or the coprocessor enable bits swap at run time call whatever the
#    table holds unless it still holds the usual handler. The normal step and
#    the branch delay slot use the switch; the debugger's step keeps the tables.
#    (Last in this file: it returns early when already applied.)
import re

_ip = root / "libpcsxcore/psxinterpreter.c"
_s = _ip.read_text()
if "rcade_bsc" not in _s:
    def _table(name):
        m = re.search(r"static void \(INT_ATTR \*" + name + r"\[64\]\)\(psxRegisters \*regs_, u32 code\) = \{(.*?)\};", _s, re.S)
        if not m:
            sys.exit(f"pcsx_rearmed.py: the {name} table changed shape")
        names = [x.strip() for x in m.group(1).replace("\n", " ").split(",") if x.strip()]
        if len(names) != 64:
            sys.exit(f"pcsx_rearmed.py: {name} has {len(names)} entries, not 64")
        return names

    _bsc, _spc = _table("psxBSC"), _table("psxSPC")
    _var_b = {int(x, 0) for x in re.findall(r"psxBSC\[(0x[0-9a-f]+|\d+)\] *=", _s)}
    _var_s = {int(x, 0) for x in re.findall(r"psxSPC\[(0x[0-9a-f]+|\d+)\] *=", _s)}
    _ALT_B = {18: ["psxCOP2_stall"], 50: ["gteLWC2_stall"], 58: ["gteSWC2_stall"]}

    def _cases(names, var, tab, alt):
        out = []
        for i, h in enumerate(names):
            if i not in var:
                out.append(f"\tcase {i}: {'rcade_spc' if h == 'psxSPECIAL' else h}(regs, code); return;")
            else:
                chk = " else ".join(f"if ({tab}[{i}] == {a}) {a}(regs, code);" for a in [h] + alt(i, h))
                out.append(f"\tcase {i}: {chk} else {tab}[{i}](regs, code); return;")
        return "\n".join(out)

    _fwd = "static void (INT_ATTR *psxSPC[64])(psxRegisters *regs_, u32 code);\n"
    if _s.count(_fwd) != 1:
        sys.exit("pcsx_rearmed.py: psxSPC declaration not found")
    _s = _s.replace(_fwd, _fwd + "static inline void rcade_bsc(psxRegisters *regs, u32 code);   /* RcadeStation: below */\n", 1)
    _sw = f"""
/* RcadeStation: the tables above as switches (cores/patches/pcsx_rearmed.py) */
static inline void rcade_spc(psxRegisters *regs, u32 code) {{
\tswitch (code & 0x3f) {{
{_cases(_spc, _var_s, "psxSPC", lambda i, h: [h + "_stall"] if i in (16, 18, 24, 25, 26, 27) else [])}
\t}}
}}

static inline void rcade_bsc(psxRegisters *regs, u32 code) {{
\tif (!code)\t/* NOP (sll r0,r0,0), most delay slots: writes nothing (a pending load to r0 holds 0) */
\t\treturn;
\tswitch (code >> 26) {{
{_cases(_bsc, _var_b, "psxBSC", lambda i, h: _ALT_B.get(i, []))}
\t}}
}}
"""
    _anchor = "static inline void execI_(u8 **memRLUT, psxRegisters *regs) {"
    _step = "\tregs->code = likely(fetch == fetchNoCache) ? fetchNoCache(regs, memRLUT, pc) : fetch(regs, memRLUT, pc);\n\tpsxBSC[regs->code >> 26](regs, regs->code);"
    _slot = "\tpsxBSC[code >> 26](regs, code);"
    if _s.count(_anchor) != 1 or _s.count(_step) != 1 or _s.count(_slot) != 2:
        sys.exit("pcsx_rearmed.py: the interpreter's step or delay slot changed shape")
    _s = _s.replace(_anchor, _sw + "\n" + _anchor, 1)
    _s = _s.replace(_step, _step.replace("psxBSC[regs->code >> 26](regs, regs->code);", "rcade_bsc(regs, regs->code);"))
    _s = _s.replace(_slot, "\trcade_bsc(regs, code);")
    _ip.write_text(_s)

# The instruction cache costs about 16% of the interpreter's time (Chrome, MediEvil II: 4.07 -> 3.41 ms
# a frame without it). The frontend turns it off by default (prefs.js SYSTEM_CORE_DEFAULTS), and
# only the Formula One games need it (the core's own f1 list: the in-race code runs from a stale
# cache), so those keep it whatever the option says.
edit("libpcsxcore/psxinterpreter.c", "\tif (!Config.icache_emulation || psxCpu != &psxInt) {",
     "\tif (!(Config.icache_emulation || Config.hacks.f1) || psxCpu != &psxInt) {\t// RcadeStation: F1 games need the cache")

# The event check after every branch looked at every pending event each time (timers, CD, DMA,
# SPU), about 13% of the interpreter's time on the test tablet. It now looks only once the soonest
# of them is due: rcade_next_event, lowered wherever an event is set (set_event_raw_abs, the one
# way events are set) and found again after the events due have run. The same events run at the
# same branches. (A variable of its own: next_interupt is the dynarec's, and the HLE BIOS's idle
# skip goes by it.) After a reset or a state load the soonest isn't known: the next check looks.
edit("libpcsxcore/psxevents.h", "#define set_event_raw_abs(e, abs) { \\\n\tu32 abs_ = abs; \\\n",
     "extern u32 rcade_next_event;\t/* RcadeStation: the soonest pending event's cycle */\n"
     "#define set_event_raw_abs(e, abs) { \\\n\tu32 abs_ = abs; \\\n"
     "\tif ((s32)(rcade_next_event - abs_) > 0) rcade_next_event = abs_; \\\n")
edit("libpcsxcore/psxevents.c", "static irq_func * const irq_funcs[] = {",
     "u32 rcade_next_event;\t/* RcadeStation: see psxevents.h */\n\nstatic irq_func * const irq_funcs[] = {")
edit("libpcsxcore/psxevents.c", """	/* RcadeStation: straight to each pending event (the same ones, in the same order) */
	for (irq_bits = regs->interrupt; irq_bits != 0; irq_bits &= irq_bits - 1) {
		irq = __builtin_ctz(irq_bits);
		if ((s32)(cycle - regs->event_cycles[irq]) >= 0) {
			// note: irq_funcs() also modify regs->interrupt
			regs->interrupt &= ~(1u << irq);
			irq_funcs[irq]();
		}
	}
""", """	/* RcadeStation: only once the soonest pending event is due */
	if ((s32)(cycle - rcade_next_event) >= 0) {
		s32 soonest = 0x7fffffff;
	/* RcadeStation: straight to each pending event (the same ones, in the same order) */
	for (irq_bits = regs->interrupt; irq_bits != 0; irq_bits &= irq_bits - 1) {
		irq = __builtin_ctz(irq_bits);
		if ((s32)(cycle - regs->event_cycles[irq]) >= 0) {
			// note: irq_funcs() also modify regs->interrupt
			regs->interrupt &= ~(1u << irq);
			irq_funcs[irq]();
		}
	}
		/* the soonest of those pending now (one set while these ran, or already due, included) */
		for (irq_bits = regs->interrupt; irq_bits != 0; irq_bits &= irq_bits - 1) {
			s32 d = (s32)(regs->event_cycles[__builtin_ctz(irq_bits)] - regs->cycle);
			if (d < soonest)
				soonest = d;
		}
		rcade_next_event = regs->cycle + soonest;
	}
""")
edit("libpcsxcore/psxevents.c", "\tpsxRegs.interrupt &= (1 << PSXINT_COUNT) - 1;\n",
     "\tpsxRegs.interrupt &= (1 << PSXINT_COUNT) - 1;\n\trcade_next_event = psxRegs.cycle;\t/* RcadeStation: look at them all next */\n")
edit("libpcsxcore/r3000a.c", "\tmemset(&psxRegs, 0, sizeof(psxRegs));\n",
     "\tmemset(&psxRegs, 0, sizeof(psxRegs));\n\trcade_next_event = psxRegs.cycle;\t/* RcadeStation: psxevents.h */\n")

# Every instruction moved the pending load into its register and cleared it, even with none
# pending (most instructions): an empty slot is register 0 holding 0, so that changed nothing.
edit("libpcsxcore/psxinterpreter.c", """	int sel = regs->dloadSel;
	regs->GPR.r[regs->dloadReg[sel]] = regs->dloadVal[sel];
	regs->dloadVal[sel] = regs->dloadReg[sel] = 0;
	regs->dloadSel ^= 1;""", """	int sel = regs->dloadSel;
	if (regs->dloadReg[sel]) {	/* RcadeStation: none pending: nothing to move */
		regs->GPR.r[regs->dloadReg[sel]] = regs->dloadVal[sel];
		regs->dloadVal[sel] = regs->dloadReg[sel] = 0;
	}
	regs->dloadSel ^= 1;""")

# Upstream fix from two days after our source (notaz, 6637a60, libretro/pcsx_rearmed#904): a
# read command in CD-audio mode was treated as "play", so games that read data with CD-audio
# mode left on never got their data: Vandal Hearts II stopped on the Konami logo (Discord
# bug #10). Drop this once the source is updated past it.
edit("libpcsxcore/cdrom.c", "\t\tdo_CdlPlay:\n\t\tcase CdlPlay:\n", "\t\tcase CdlPlay:\n")
edit("libpcsxcore/cdrom.c", """			if (cdr.Mode & MODE_CDDA)
				// Read* acts as play for cdda tracks in cdda mode
				goto do_CdlPlay;
			if (cdr_stat.Type != CDRT_DATA) {""", """			if (cdr_stat.Type != CDRT_DATA && !(cdr.Mode & MODE_CDDA)) {""")
