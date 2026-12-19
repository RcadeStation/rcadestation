#!/usr/bin/env python3
"""Exact save states for PicoDrive's 32X (RcadeStation rollback netplay).

The SH-2s' poll detector keeps a small ring of recent writes to shared
memory. Loading a state zeroed the ring's entries but kept its read/write
positions, so zeroed entries looked like real writes: after a rollback an
SH-2 could read a stale 0 from the ring instead of memory, and the re-run
came out differently from the other player's machine. A load now empties
the ring the way a reset does. (Sync games load a state every frame, on
every machine, so the ring starts each frame the same everywhere.)

Between frames each SH-2 still holds the overshoot of its last time slice
(cycles_timeslice, icount). They aren't saved, and a load reschedules the
SH-2 watchdog timers from "now" worked out with them, so after a rollback
"now" came from the undone frames and the timer fired at another cycle.
A load now clears them first, and the time of the next 32X event (a static
the undone frames moved) is worked out again from the loaded event times.

A load also rescheduled the SH-2 watchdog timers from their counters,
rounding, though the state carries the exact event times: a state loaded
and saved again moved the timer by a few cycles. The loaded times are kept.

Two more things a load left as the undone frames had them: the CPUs'
"this loop isn't polling" flags (68000 and both SH-2s; they decide whether
idle loops are skipped) the VDP FIFO's slot position and timing tables, and a display switched
on or off partway through a line (pictures only).
A load now clears the flags and works the FIFO tables out again from the
loaded registers.

When no FM channel was playing, the YM2612 copied its envelope counters
back from the render context of the last channel that did play: after a
rollback, values from the undone frames. The render context now starts from
the chip's own counters, so a silent stretch leaves them as they are. The
register shadow (it sets the DAC's left/right) rides in the extra chunk too.

The YM2612's timers, busy flag and status decay were saved as 68000 cycles
converted from Z80 cycles and back, which rounds: a state saved, loaded and
saved again was no longer the same state, so a rolled-back frame (one more
round trip than the frame it replaces) came out differently. The exact Z80
cycle values now ride in a chunk of their own after the rounded ones (older
cores skip chunks they don't know, and older states just lack it).

Usage: python3 picodrive.py /path/to/picodrive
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
    if s.count(old) != 1:
        sys.exit(f"patch point not found once in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


edit("pico/32x/memory.c",
     "  ssh2.poll_addr = ssh2.poll_cycles = ssh2.poll_cnt = 0;\n  memset(sh2_poll_fifo, 0, sizeof(sh2_poll_fifo));\n",
     "  ssh2.poll_addr = ssh2.poll_cycles = ssh2.poll_cnt = 0;\n"
     f"  /* {TAG}: an empty ring, as after a reset (zeroed entries looked like writes) */\n"
     "  memset(sh2_poll_rd, 0, sizeof(sh2_poll_rd));\n"
     "  memset(sh2_poll_wr, 0, sizeof(sh2_poll_wr));\n"
     "  memset(sh2_poll_fifo, -1, sizeof(sh2_poll_fifo));\n")

edit("pico/32x/32x.c", "  p32x_update_irls(NULL, Pico.t.m68c_aim);\n  sh2_peripheral_state_loaded();\n",
     f"  /* {TAG}: no time slice left over from before the load */\n"
     "  sh2s[0].cycles_timeslice = sh2s[1].cycles_timeslice = 0;\n"
     "  sh2s[0].icount = sh2s[1].icount = 0;\n"
     "  p32x_update_irls(NULL, Pico.t.m68c_aim);\n  sh2_peripheral_state_loaded();\n")

edit("pico/32x/32x.c", "  sh2s[0].icount = sh2s[1].icount = 0;\n",
     "  sh2s[0].icount = sh2s[1].icount = 0;\n"
     "  sh2s[0].no_polling = sh2s[1].no_polling = 0;\n"
     "  { int i; event_time_next = 0;\n"
     "    for (i = 0; i < P32X_EVENT_COUNT; i++)\n"
     "      if (p32x_event_times[i] && (!event_time_next || CYCLES_GT(event_time_next, p32x_event_times[i])))\n"
     "        event_time_next = p32x_event_times[i]; }\n")
edit("pico/state.c", "  if (PicoIn.AHW & PAHW_32X)\n    Pico32xStateLoaded(0);\n",
     f"  SekNotPolling = 0;   /* {TAG}: not as the undone frames left it */\n"
     "  if (PicoIn.AHW & PAHW_32X)\n    Pico32xStateLoaded(0);\n")
edit("pico/videoport.c", "      memcpy(VdpSATCache+2*i, buf + offsetof(struct VdpFIFO, fifo_slot) + 4*i, sizeof(u32));\n    return;\n",
     "      memcpy(VdpSATCache+2*i, buf + offsetof(struct VdpFIFO, fifo_slot) + 4*i, sizeof(u32));\n"
     f"    /* {TAG}: the slot and tables from the loaded registers, not the undone frames */\n"
     "    vf->fifo_maxslot = 0;\n"
     "    linedisabled = lineenabled = -1; lineoffset = 0;\n"
     "    PicoVideoFIFOMode(pv->reg[1]&0x40, pv->reg[12]&1);\n"
     "    return;\n")

edit("pico/32x/sh2soc.c", "  timer_last_cycle[0] = timer_last_cycle[1] = Pico.t.m68c_aim;\n  p32x_timer_recalc(&msh2);\n  p32x_timer_recalc(&ssh2);\n",
     "  unsigned int keep[2] = { p32x_event_times[P32X_EVENT_MTIMER], p32x_event_times[P32X_EVENT_STIMER] };\n"
     "  timer_last_cycle[0] = timer_last_cycle[1] = Pico.t.m68c_aim;\n  p32x_timer_recalc(&msh2);\n  p32x_timer_recalc(&ssh2);\n"
     f"  /* {TAG}: the state's exact event times, not recalculated (rounded) ones */\n"
     "  if (keep[0] && p32x_event_times[P32X_EVENT_MTIMER] && CYCLES_GT(keep[0], Pico.t.m68c_aim))\n"
     "    p32x_event_times[P32X_EVENT_MTIMER] = keep[0];\n"
     "  if (keep[1] && p32x_event_times[P32X_EVENT_STIMER] && CYCLES_GT(keep[1], Pico.t.m68c_aim))\n"
     "    p32x_event_times[P32X_EVENT_STIMER] = keep[1];\n")

edit("pico/sound/ym2612.c", "\tcrct.lfo_inc = ym2612.OPN.lfo_inc;\n}\n",
     "\tcrct.lfo_inc = ym2612.OPN.lfo_inc;\n"
     f"\t/* {TAG}: what chan_render_finish() copies back when no channel plays */\n"
     "\tcrct.eg_cnt = ym2612.OPN.eg_cnt;\n"
     "\tcrct.eg_timer = ym2612.OPN.eg_timer;\n"
     "\tcrct.pack = (crct.pack & 0xffff) | ((UINT32)ym2612.OPN.lfo_ampm << 16);\n}\n")

RCX = ("Pico.t.timer_a_next_oflow", "Pico.t.timer_a_step", "Pico.t.timer_b_next_oflow",
       "Pico.t.timer_b_step", "Pico.t.ym2612_busy", "Pico.t.ym2612_decay", "Pico.snd.len_e_cnt")
edit("pico/state.c", "      CHECKED_WRITE(CHUNK_FM_TIMERS, len, buf2);\n",
     "      CHECKED_WRITE(CHUNK_FM_TIMERS, len, buf2);\n"
     f"      {{ /* {TAG}: the timers' exact Z80 cycles (the chunk above rounds them) */\n"
     f"        int rcx[{len(RCX)} + 0x200/4] = {{ {', '.join(RCX)} }};\n"
     f"        memcpy(&rcx[{len(RCX)}], ym2612.REGS, 0x200);\n"
     "        CHECKED_WRITE(CHUNK_RCADE_YM, sizeof(rcx), rcx);\n      }\n")
edit("pico/state.c", "      case CHUNK_FM_TIMERS: CHECKED_READ(len, buf); ym2612_unpack_timers(buf, len); break;\n",
     "      case CHUNK_FM_TIMERS: CHECKED_READ(len, buf); ym2612_unpack_timers(buf, len); break;\n"
     f"      case CHUNK_RCADE_YM: {{ /* {TAG} */\n"
     f"        int rcx[{len(RCX)} + 0x200/4];\n"
     "        if (len != sizeof(rcx)) { areaSeek(file, len, SEEK_CUR); break; }\n"
     "        CHECKED_READ(len, rcx);\n"
     + "".join(f"        {f} = rcx[{i}];\n" for i, f in enumerate(RCX)) +
     f"        memcpy(ym2612.REGS, &rcx[{len(RCX)}], 0x200);\n" +
     "        break;\n      }\n")
edit("pico/state.c", "  CHUNK_DEFAULT_COUNT,\n",
     "  CHUNK_DEFAULT_COUNT,\n"
     f"  CHUNK_RCADE_YM = 120, /* {TAG}: exact YM2612 timer cycles */\n")


# ---------------------------------------------------------------- quicker SH-2 memory reads
# The browser build has no SH-2 dynarec, so each SH-2 runs the interpreter, and every
# instruction called p32x_sh2_read16 (pico/32x/memory.c) just to fetch its opcode: a third of
# the interpreter's time. The reads of plain memory (ROM, SDRAM, the SH-2s' own RAM) are now
# done inline, exactly as those functions do them (same values, sign-extended the same way);
# anything else still goes to its handler. Same emulation: picture and sound hashes match.
edit("cpu/sh2/mame/sh2pico.c", """#define RB(sh2, a) p32x_sh2_read8(a, sh2)
#define RW(sh2, a) p32x_sh2_read16(a, sh2)
#define RL(sh2, a) p32x_sh2_read32(a, sh2)
""", """/* RcadeStation: reads of plain memory inline (cores/patches/picodrive.py) */
#include <pico/pico_int.h>
#include <pico/memory.h>
static __inline u32 rcade_rb(SH2 *sh2, u32 a)
{
	const sh2_memmap *m = (const sh2_memmap *)sh2->read8_map + (a >> SH2_READ_SHIFT);
	uptr p = m->addr;
	if (!map_flag_set(p))
		return *(s8 *)((p << 1) + MEM_BE2(a & m->mask));
	return p32x_sh2_read8(a, sh2);
}
static __inline u32 rcade_rw(SH2 *sh2, u32 a)
{
	const sh2_memmap *m = (const sh2_memmap *)sh2->read16_map + (a >> SH2_READ_SHIFT);
	uptr p = m->addr;
	if (!map_flag_set(p))
		return *(s16 *)((p << 1) + (a & m->mask));
	return p32x_sh2_read16(a, sh2);
}
static __inline u32 rcade_rl(SH2 *sh2, u32 a)
{
	const sh2_memmap *m = (const sh2_memmap *)sh2->read32_map + (a >> SH2_READ_SHIFT);
	uptr p = m->addr;
	if (!map_flag_set(p))
		return CPU_BE2(*(u32 *)((p << 1) + (a & m->mask)));
	return p32x_sh2_read32(a, sh2);
}
#define RB(sh2, a) rcade_rb(sh2, a)
#define RW(sh2, a) rcade_rw(sh2, a)
#define RL(sh2, a) rcade_rl(sh2, a)
""")

print("patched", root)
