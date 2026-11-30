#!/usr/bin/env python3
"""Exact save states for Genesis Plus GX (RcadeStation rollback netplay).

Rollback restores a snapshot and runs the same frames again, so loading a state
must give back *exactly* the machine that was saved. Genesis Plus GX leaves a
few pieces of timing out of its states (harmless for ordinary save states):

  * YM2612 busy-flag timer (the sound driver polls it)
  * 68000 bus-refresh timer and idle-loop detection (main and Sega CD CPU)
  * VDP FIFO / DMA timing, HV latch
  * the controllers' protocol counters (6-button pad, multitaps)
  * the Z80's last fetched byte (open bus)

After a load these came back reset, which shifted CPU timing by a few cycles
and made the two players' games drift apart for a moment after each rollback.
This adds them as a tagged block ("RCX1") at the end of the state. Emulation
is unchanged; states without the block (older ones) load as before.

Usage: python3 genesis_plus_gx.py /path/to/Genesis-Plus-GX
"""
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "core"


def edit(path, old, new):
    p = root / path
    s = p.read_text()
    if new in s:
        return
    if s.count(old) != 1:
        sys.exit(f"patch point not found (or not unique) in {path}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


def append(path, marker, text):
    p = root / path
    s = p.read_text()
    if marker not in s:
        p.write_text(s + text)


append("sound/sound.c", "rcade_sound_save", """
/* ---- RcadeStation: exact save states (see cores/patches/genesis_plus_gx.py) */
int rcade_sound_save(uint8 *state)
{
  int bufferptr = 0;
  save_param(&fm_cycles_busy, sizeof(fm_cycles_busy));
  return bufferptr;
}

int rcade_sound_load(uint8 *state)
{
  int bufferptr = 0;
  load_param(&fm_cycles_busy, sizeof(fm_cycles_busy));
  return bufferptr;
}
""")

append("vdp_ctrl.c", "rcade_vdp_save", """
/* ---- RcadeStation: exact save states (see cores/patches/genesis_plus_gx.py) */
int rcade_vdp_save(uint8 *state)
{
  int bufferptr = 0;
  save_param(fifo_cycles, sizeof(fifo_cycles));
  save_param(&dma_endCycles, sizeof(dma_endCycles));
  save_param(&hvc_latch, sizeof(hvc_latch));
  save_param(&vint_cycle, sizeof(vint_cycle));
  save_param(&fifo_byte_access, sizeof(fifo_byte_access));
  return bufferptr;
}

int rcade_vdp_load(uint8 *state)
{
  int bufferptr = 0;
  load_param(fifo_cycles, sizeof(fifo_cycles));
  load_param(&dma_endCycles, sizeof(dma_endCycles));
  load_param(&hvc_latch, sizeof(hvc_latch));
  load_param(&vint_cycle, sizeof(vint_cycle));
  load_param(&fifo_byte_access, sizeof(fifo_byte_access));
  return bufferptr;
}
""")

append("input_hw/gamepad.c", "rcade_gamepad_save", """
/* ---- RcadeStation: exact save states (see cores/patches/genesis_plus_gx.py) */
int rcade_gamepad_save(uint8 *state)
{
  int bufferptr = 0;
  save_param(gamepad, sizeof(gamepad));
  save_param(flipflop, sizeof(flipflop));
  save_param(&latch, sizeof(latch));
  return bufferptr;
}

int rcade_gamepad_load(uint8 *state)
{
  int bufferptr = 0;
  load_param(gamepad, sizeof(gamepad));
  load_param(flipflop, sizeof(flipflop));
  load_param(&latch, sizeof(latch));
  return bufferptr;
}
""")

edit("state.c", """int state_load(unsigned char *state)
{""", """extern int rcade_sound_save(uint8 *state), rcade_sound_load(uint8 *state);
extern int rcade_vdp_save(uint8 *state), rcade_vdp_load(uint8 *state);
extern int rcade_gamepad_save(uint8 *state), rcade_gamepad_load(uint8 *state);

/* RcadeStation: timing the regular state leaves out, so that loading a state
 * gives back exactly the machine that was saved (rollback netplay) */
static int rcade_exact_save(uint8 *state)
{
  int bufferptr = 0;
  save_param("RCX1", 4);
  save_param(&m68k.refresh_cycles, sizeof(m68k.refresh_cycles));
  save_param(&m68k.poll, sizeof(m68k.poll));
  save_param(&s68k.refresh_cycles, sizeof(s68k.refresh_cycles));
  save_param(&s68k.poll, sizeof(s68k.poll));
  save_param(&z80_last_fetch, sizeof(z80_last_fetch));
  bufferptr += rcade_sound_save(&state[bufferptr]);
  bufferptr += rcade_vdp_save(&state[bufferptr]);
  bufferptr += rcade_gamepad_save(&state[bufferptr]);
  return bufferptr;
}

static int rcade_exact_load(uint8 *state)
{
  int bufferptr = 0;
  if (memcmp(state, "RCX1", 4))
    return 0;                       /* a state without the block: keep the reset values */
  bufferptr += 4;
  load_param(&m68k.refresh_cycles, sizeof(m68k.refresh_cycles));
  load_param(&m68k.poll, sizeof(m68k.poll));
  load_param(&s68k.refresh_cycles, sizeof(s68k.refresh_cycles));
  load_param(&s68k.poll, sizeof(s68k.poll));
  load_param(&z80_last_fetch, sizeof(z80_last_fetch));
  bufferptr += rcade_sound_load(&state[bufferptr]);
  bufferptr += rcade_vdp_load(&state[bufferptr]);
  bufferptr += rcade_gamepad_load(&state[bufferptr]);
  return bufferptr;
}

int state_load(unsigned char *state)
{""")

edit("state.c", """    bufferptr += sms_cart_context_load(&state[bufferptr]);
    sms_cart_switch(~io_reg[0x0E]);
  }

  return bufferptr;
}""", """    bufferptr += sms_cart_context_load(&state[bufferptr]);
    sms_cart_switch(~io_reg[0x0E]);
  }

  /* RcadeStation: exact-timing block, when the state has one */
  if (bufferptr + 4 <= STATE_SIZE)
    bufferptr += rcade_exact_load(&state[bufferptr]);

  return bufferptr;
}""")

edit("state.c", """  /* return total size */
  return bufferptr;
}""", """  /* RcadeStation: exact-timing block */
  bufferptr += rcade_exact_save(&state[bufferptr]);

  /* return total size */
  return bufferptr;
}""")
print("patched", root)
