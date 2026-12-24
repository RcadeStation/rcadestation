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

top = Path(sys.argv[1])
root = top / "core"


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
  /* RCX2: what a CPU held while waiting for the Sega CD bus (/DTACK), the
   * instruction it goes back to when the wait ends */
  save_param("RCX2", 4);
  save_param(&m68k.ir, sizeof(m68k.ir));
  save_param(&m68k.prev_pc, sizeof(m68k.prev_pc));
  save_param(m68k.prev_dr, sizeof(m68k.prev_dr));
  save_param(m68k.prev_ar, sizeof(m68k.prev_ar));
  save_param(&s68k.ir, sizeof(s68k.ir));
  save_param(&s68k.prev_pc, sizeof(s68k.prev_pc));
  save_param(s68k.prev_dr, sizeof(s68k.prev_dr));
  save_param(s68k.prev_ar, sizeof(s68k.prev_ar));
  /* the CD controller's interrupt line: a load works it out again from the
   * status registers, which isn't always what it was */
  save_param(&cdc.irq, sizeof(cdc.irq));
  save_param(&cdc.ar_mask, sizeof(cdc.ar_mask));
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
  if (bufferptr + 4 > STATE_SIZE || memcmp(&state[bufferptr], "RCX2", 4))
    return bufferptr;               /* an RCX1-only state */
  bufferptr += 4;
  load_param(&m68k.ir, sizeof(m68k.ir));
  load_param(&m68k.prev_pc, sizeof(m68k.prev_pc));
  load_param(m68k.prev_dr, sizeof(m68k.prev_dr));
  load_param(m68k.prev_ar, sizeof(m68k.prev_ar));
  load_param(&s68k.ir, sizeof(s68k.ir));
  load_param(&s68k.prev_pc, sizeof(s68k.prev_pc));
  load_param(s68k.prev_dr, sizeof(s68k.prev_dr));
  load_param(s68k.prev_ar, sizeof(s68k.prev_ar));
  load_param(&cdc.irq, sizeof(cdc.irq));
  load_param(&cdc.ar_mask, sizeof(cdc.ar_mask));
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


# ---------------------------------------------------------------- link cable
# Gear-to-Gear: two Game Gears joined by a cable, the same design as the Game Boy
# ones (cores/patches/gambatte.py, mgba.py): both machines run inside this one
# core on every player's machine, so a link game is an ordinary rollback game
# (only buttons travel). Player 1's machine is the game the page loads; /rcade_link
# line 1 is the second machine's game. The page reaches the rest through
# retro_get_memory_data/size (_rcade_memory_ptr):
#     0x100        the second machine's save memory
#     0x200, 0x201 the two machines' finished pictures (RGB565, 256 pixels a line, 160x144)
#     0x210        LinkControl {view 0/1/2, sound bits, unplugged}: never in states
#     0x220, 0x221 sizes only: each machine's part of a state
#     0x222, 0x223 sizes only: where each machine's save memory sits in a state
#
# Genesis Plus GX keeps its whole machine in global variables, so the second Game
# Gear is the emulator compiled a second time with every global renamed (rcade2_*,
# libretro/rcade_gg2/): two complete machines, no copying between them. The frame
# loop of both stops after every scanline in a link game, and the two take turns a
# line (64 microseconds) at a time; both always finish their frame in the same
# retro_run, so states are taken between frames.
#
# The cable (ports $01-$05): serial mode as on the real unit (8 bits + start and
# stop bit at 4800-300 baud; a byte arrives when its last bit would have, with the
# NMI if asked for), and parallel mode with the cable's crossed wires. Bytes are
# always under way for over 30 lines, so which machine runs first in a line never
# changes what the other sees.
LINK = "RcadeStation: link cable"   # (RCADE_LINK: cores/build.sh marks the core report "link": true)

edit("io_ctrl.h", "#endif /* _IO_CTRL_H_ */", r"""/* RcadeStation link cable (cores/patches/genesis_plus_gx.py): what is on the
   cable between the two Game Gears of a link game (libretro/libretro.c) */
typedef struct
{
  int on;                         /* a link game */
  int pad_;
  long long base;                 /* master cycles before the current frame */
  struct
  {
    long long due[4];             /* when each byte on its way arrives */
    unsigned char data[4];
    unsigned int head, tail;
    long long last;               /* the last byte sent is out by then */
  } tx[2];                        /* from each machine */
  unsigned char par[2][2];        /* each machine's port $01 and $02 */
} rcade_ggcable_t;
extern rcade_ggcable_t rcade_ggcable;
extern int rcade_gg_side;         /* which machine this copy of the emulator is */
extern int rcade_line_yield;      /* system_frame_sms stops after each line */
extern int rcade_frame_at;        /* ... and where it stopped (0: between frames) */
extern void rcade_gg_line_start(void);

#endif /* _IO_CTRL_H_ */""")

edit("io_ctrl.c", """void io_gg_write(unsigned int offset, unsigned int data)
{
  switch (offset)
  {
    case 1: /* Parallel data register */
      io_reg[1] = data;
      return;

    case 2: /* Data direction register and NMI enable */
      io_reg[2] = data;
      return;

    case 3: /* Transmit data buffer */
      io_reg[3] = data;
      return;

    case 5: /* Serial control (bits 0-2 are read-only) */
      io_reg[5] = data & 0xF8;
      return;
""", """/* RcadeStation link cable (cores/patches/genesis_plus_gx.py) */
int rcade_gg_side = 0;

static long long rcade_gg_now(void)
{
  return rcade_ggcable.base + Z80.cycles;
}

/* this machine's last byte is out; bytes from the other one that have arrived */
static void rcade_gg_poll(void)
{
  int me = rcade_gg_side, peer = me ^ 1;
  long long now = rcade_gg_now();
  int nmi = 0;

  if ((io_reg[5] & 0x01) && (rcade_ggcable.tx[me].last <= now))
    io_reg[5] &= ~0x01;

  while ((rcade_ggcable.tx[peer].tail != rcade_ggcable.tx[peer].head) && (rcade_ggcable.tx[peer].due[rcade_ggcable.tx[peer].tail & 3] <= now))
  {
    unsigned char d = rcade_ggcable.tx[peer].data[rcade_ggcable.tx[peer].tail & 3];
    rcade_ggcable.tx[peer].tail++;
    if ((io_reg[5] & 0x30) == 0x30)
    {
      io_reg[4] = d;
      io_reg[5] |= 0x02;
      if (io_reg[5] & 0x08)
        nmi = 1;
    }
  }

  if (nmi)
  {
    z80_set_nmi_line(ASSERT_LINE);
    z80_set_nmi_line(CLEAR_LINE);
  }
}

void rcade_gg_line_start(void)
{
  if (!rcade_ggcable.on)
    return;
  rcade_ggcable.par[rcade_gg_side][0] = io_reg[1];
  rcade_ggcable.par[rcade_gg_side][1] = io_reg[2];
  rcade_gg_poll();
}

/* parallel mode: an input pin reads the other machine's wire, high when nothing drives it */
static unsigned int rcade_gg_parallel(void)
{
  static const unsigned char wire[7] = { 2, 3, 0, 1, 5, 4, 6 };
  unsigned int peer = rcade_gg_side ^ 1, v = io_reg[1] & 0x80, i;
  unsigned int pd = rcade_ggcable.par[peer][0], pdir = rcade_ggcable.par[peer][1];
  for (i = 0; i < 7; i++)
  {
    if (io_reg[2] & (1 << i))
      v |= (((pdir >> wire[i]) & 1) ? 1 : ((pd >> wire[i]) & 1)) << i;
    else
      v |= io_reg[1] & (1 << i);
  }
  return v;
}

static void rcade_gg_send(unsigned int data)
{
  static const int baud[4] = { 4800, 2400, 1200, 300 };
  int me = rcade_gg_side;
  long long now = rcade_gg_now(), from = rcade_ggcable.tx[me].last > now ? rcade_ggcable.tx[me].last : now;
  long long due = from + ((long long) system_clock * 10) / baud[io_reg[5] >> 6];
  if (rcade_ggcable.tx[me].head - rcade_ggcable.tx[me].tail >= 4)
    rcade_ggcable.tx[me].tail++;
  rcade_ggcable.tx[me].due[rcade_ggcable.tx[me].head & 3] = due;
  rcade_ggcable.tx[me].data[rcade_ggcable.tx[me].head & 3] = data;
  rcade_ggcable.tx[me].head++;
  rcade_ggcable.tx[me].last = due;
  io_reg[5] |= 0x01;
}

void io_gg_write(unsigned int offset, unsigned int data)
{
  switch (offset)
  {
    case 1: /* Parallel data register */
      io_reg[1] = data;
      if (rcade_ggcable.on)
        rcade_ggcable.par[rcade_gg_side][0] = data;
      return;

    case 2: /* Data direction register and NMI enable */
      io_reg[2] = data;
      if (rcade_ggcable.on)
        rcade_ggcable.par[rcade_gg_side][1] = data;
      return;

    case 3: /* Transmit data buffer */
      io_reg[3] = data;
      if (rcade_ggcable.on && ((io_reg[5] & 0x30) == 0x30))
      {
        rcade_gg_poll();
        rcade_gg_send(data);
      }
      return;

    case 5: /* Serial control (bits 0-2 are read-only) */
      if (rcade_ggcable.on)
      {
        rcade_gg_poll();
        io_reg[5] = (io_reg[5] & 0x07) | (data & 0xF8);
        return;
      }
      io_reg[5] = data & 0xF8;
      return;
""")

edit("io_ctrl.c", """    case 1: /* Parallel data register (not connected) */
      return ((io_reg[1] & ~(io_reg[2] & 0x7F)) | (io_reg[2] & 0x7F));
""", """    case 1: /* Parallel data register (not connected) */
      if (rcade_ggcable.on)
        return rcade_gg_parallel();
      return ((io_reg[1] & ~(io_reg[2] & 0x7F)) | (io_reg[2] & 0x7F));
""")
edit("io_ctrl.c", """    case 4: /* Receive data buffer */
      return io_reg[4];

    case 5: /* Serial control */
      return io_reg[5];
""", """    case 4: /* Receive data buffer */
      if (rcade_ggcable.on)
      {
        rcade_gg_poll();
        io_reg[5] &= ~0x02;
      }
      return io_reg[4];

    case 5: /* Serial control */
      if (rcade_ggcable.on)
        rcade_gg_poll();
      return io_reg[5];
""")

# the Master System / Game Gear frame, a line at a time when asked
p = root / "system.c"
s = p.read_text()
if "rcade_frame_at" not in s:
    a = s.index("void system_frame_sms(int do_skip)\n{")
    f = s[a:]
    def sub(old, new):
        global f
        if f.count(old) < 1:
            sys.exit(f"patch point not found in system.c (system_frame_sms): {old[:60]!r}")
        f = f.replace(old, new, 1)
    Y = lambda n: f"  if (rcade_line_yield) {{ rcade_frame_at = {n}; return; }}\n  rcade_at{n}:;\n"
    sub("""void system_frame_sms(int do_skip)
{
  /* line counter */
  int start, end, line;

  /* reset frame cycle count */""", f"""int rcade_line_yield = 0;   /* {LINK}: stop after each line (libretro/libretro.c) */
int rcade_frame_at = 0;     /* where the frame stopped: 0 = between frames */

void system_frame_sms(int do_skip_now)
{{
  /* line counter (static: in a link game the frame runs a line at a time) */
  static int start, end, line, do_skip;

  switch (rcade_frame_at)
  {{
    case 1: goto rcade_at1;
    case 2: goto rcade_at2;
    case 3: goto rcade_at3;
    case 4: goto rcade_at4;
  }}
  do_skip = do_skip_now;

  /* reset frame cycle count */""")
    sub("""  end   = bitmap.viewport.h + bitmap.viewport.y;

  /* Vertical Blanking */
  do
  {""", """  end   = bitmap.viewport.h + bitmap.viewport.y;
""" + Y(1) + """
  /* Vertical Blanking */
  do
  {""")
    sub("""    /* update VDP cycle count */
    mcycles_vdp += MCYCLES_PER_LINE;
  }
  while (++line < (lines_per_frame - 1));""", """    /* update VDP cycle count */
    mcycles_vdp += MCYCLES_PER_LINE;
  """ + Y(2).replace("\n  ", "\n    ") + """  }
  while (++line < (lines_per_frame - 1));""")
    sub("""  /* update VDP cycle count */
  mcycles_vdp += MCYCLES_PER_LINE;

  /* latch Vertical Scroll register */""", """  /* update VDP cycle count */
  mcycles_vdp += MCYCLES_PER_LINE;
""" + Y(3) + """
  /* latch Vertical Scroll register */""")
    sub("""    /* update VDP cycle count */
    mcycles_vdp += MCYCLES_PER_LINE;
  }
  while (++line < bitmap.viewport.h);""", """    /* update VDP cycle count */
    mcycles_vdp += MCYCLES_PER_LINE;
  """ + Y(4).replace("\n  ", "\n    ") + """  }
  while (++line < bitmap.viewport.h);""")
    sub("""  input_end_frame(mcycles_vdp);
  Z80.cycles -= mcycles_vdp;
}""", """  input_end_frame(mcycles_vdp);
  Z80.cycles -= mcycles_vdp;
  rcade_frame_at = 0;
}""")
    p.write_text(s[:a] + f)

# ---- the second machine: every core source again, under other names
G2 = top / "libretro" / "rcade_gg2"
G2.mkdir(exist_ok=True)
NAMES = Path(__file__).with_name("genesis_plus_gx_names.txt").read_text().split()
GLUE = """config load_archive log_cb md_ntsc sms_ntsc osd_input_update ROMCheatUpdate cart_size AR_ROM
CD_BIOS_EU CD_BIOS_JP CD_BIOS_US GG_BIOS GG_ROM MD_BIOS MS_BIOS_EU MS_BIOS_JP MS_BIOS_US SK_ROM SK_UPMEM""".split()
h = ["/* RcadeStation link cable: the second Game Gear's names (cores/patches/genesis_plus_gx.py) */",
     "#ifndef RCADE_GG2_NAMES", "#define RCADE_GG2_NAMES",
     "/* it only ever holds a Game Gear cartridge (and a BIOS at 4 MB) */",
     "#undef MAXROMSIZE", "#define MAXROMSIZE 0x480000"]
h += [f"#define {n} rcade2_{n}" for n in sorted(set(NAMES + GLUE))]
h += ["#endif", ""]
(G2 / "names.h").write_text("\n".join(h))
dirs = ["core", "core/z80", "core/m68k", "core/ntsc", "core/sound", "core/sound/minimp3", "core/input_hw",
        "core/cd_hw", "core/cart_hw", "core/cart_hw/svp"]
for d in dirs:
    for c in sorted((top / d).glob("*.c")):
        rel = c.relative_to(top).as_posix()
        (G2 / ("m2_" + rel.replace("/", "_"))).write_text(f'#include "names.h"\n#include "../../{rel}"\n')
(G2 / "bridge.c").write_text(Path(__file__).with_name("genesis_plus_gx_bridge.c").read_text())
mk = top / "libretro" / "Makefile.common"
m = mk.read_text()
if "rcade_gg2" not in m:
    m = m.replace("SOURCES_C += $(LIBRETRO_DIR)/libretro.c\n",
                  "SOURCES_C += $(LIBRETRO_DIR)/libretro.c\n"
                  f"# {LINK}: the second Game Gear (cores/patches/genesis_plus_gx.py)\n"
                  "SOURCES_C += $(wildcard $(LIBRETRO_DIR)/rcade_gg2/*.c)\n", 1)
    if "rcade_gg2" not in m:
        sys.exit("patch point not found in libretro/Makefile.common")
    mk.write_text(m)

LR = top / "libretro" / "libretro.c"
def edit_lr(old, new):
    s = LR.read_text()
    if new in s:
        return
    if s.count(old) != 1:
        sys.exit(f"patch point not found (or not unique) in libretro.c: {old[:60]!r}")
    LR.write_text(s.replace(old, new, 1))

edit_lr("retro_log_printf_t log_cb;\n", """retro_log_printf_t log_cb;

/* RcadeStation link cable (cores/patches/genesis_plus_gx.py) */
static int rcade_link = 0;
static size_t rcade_link_size(void);
static bool rcade_link_save(void *d);
static bool rcade_link_load(const void *d);
static void *rcade_link_memory(unsigned id, size_t *size);
static bool rcade_link_boot(void);
static void rcade_link_reset(void);
static void rcade_link_run(void);
#define RCADE_LINK_SAVE 0x8000      /* a Game Gear cartridge's battery RAM, at most */
""")
edit_lr("size_t retro_serialize_size(void) { return STATE_SIZE; }",
        "size_t retro_serialize_size(void) { return rcade_link ? rcade_link_size() : STATE_SIZE; }")
edit_lr("""bool retro_serialize(void *data, size_t size)
{ 
   fast_savestates = get_fast_savestates();
""", """bool retro_serialize(void *data, size_t size)
{ 
   fast_savestates = get_fast_savestates();
   if (rcade_link)
      return size == rcade_link_size() && rcade_link_save(data);
""")
edit_lr("""bool retro_unserialize(const void *data, size_t size)
{
   fast_savestates = get_fast_savestates();
""", """bool retro_unserialize(const void *data, size_t size)
{
   fast_savestates = get_fast_savestates();
   if (rcade_link)
      return size == rcade_link_size() && rcade_link_load(data);
""")
edit_lr("""   init_frameskip();

   return true;
""", """   init_frameskip();

   rcade_link = 0;
   if (!rcade_link_boot())
      goto error;

   return true;
""")
edit_lr("""void *retro_get_memory_data(unsigned id)
{
   switch (id)""", """void *retro_get_memory_data(unsigned id)
{
   if (id >= 0x100)
   {
      size_t n = 0;
      return rcade_link_memory(id, &n);
   }
   switch (id)""")
edit_lr("""size_t retro_get_memory_size(unsigned id)
{
   int i;

   switch (id)""", """size_t retro_get_memory_size(unsigned id)
{
   int i;

   if (id >= 0x100)
   {
      size_t n = 0;
      rcade_link_memory(id, &n);
      return n;
   }
   if (rcade_link && id == RETRO_MEMORY_SAVE_RAM)
      return RCADE_LINK_SAVE;   /* both machines' whole battery RAM, always the same size */

   switch (id)""")
edit_lr("""   gen_reset(0);
}

extern int8 audio_hard_disable;""", """   gen_reset(0);
   if (rcade_link)
      rcade_link_reset();
}

extern int8 audio_hard_disable;""")
edit_lr("""   is_running = true;
""", """   is_running = true;

   if (rcade_link)
   {
      rcade_link_run();
      return;
   }
""")
# Sega CD backup RAM (8K internal + the 512K RAM cartridge) is save memory,
# not part of a state: a rollback undid the frames that wrote to it but not
# the writes, so the replay read back data the other machine never wrote.
# Rollback-netplay states carry both after the regular state; ordinary save
# states are unchanged (loading one never rolls back a player's saves).
edit_lr("size_t retro_serialize_size(void) { return rcade_link ? rcade_link_size() : STATE_SIZE; }",
        """/* RcadeStation: netplay-exact */
#define RCADE_BRAM_EXTRA (0x2000 + 0x80000)
static int rcade_rollback_ctx(void)
{
   int ctx = 0;
   return system_hw == SYSTEM_MCD && environ_cb
       && environ_cb(RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT, &ctx)
       && ctx == RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY;
}
static size_t rcade_state_size(void) { return STATE_SIZE + (rcade_rollback_ctx() ? RCADE_BRAM_EXTRA : 0); }
size_t retro_serialize_size(void) { return rcade_link ? rcade_link_size() : rcade_state_size(); }""")
edit_lr("""   if (size != STATE_SIZE)
      return FALSE;

   state_save(data);""", """   if (size != rcade_state_size())
      return FALSE;

   state_save(data);
   if (size > STATE_SIZE)   /* RcadeStation: backup RAM, rollback states only */
   {
      memcpy((uint8_t*)data + STATE_SIZE, scd.bram, 0x2000);
      memcpy((uint8_t*)data + STATE_SIZE + 0x2000, scd.cartridge.area, 0x80000);
   }""")
edit_lr("""   if (size != STATE_SIZE)
      return FALSE;

   if (!state_load((uint8_t*)data))
      return FALSE;""", """   if (size != STATE_SIZE && size != STATE_SIZE + RCADE_BRAM_EXTRA)
      return FALSE;

   if (!state_load((uint8_t*)data))
      return FALSE;
   if (size > STATE_SIZE && system_hw == SYSTEM_MCD)   /* RcadeStation: backup RAM */
   {
      memcpy(scd.bram, (const uint8_t*)data + STATE_SIZE, 0x2000);
      memcpy(scd.cartridge.area, (const uint8_t*)data + STATE_SIZE + 0x2000, 0x80000);
   }""")

# the link code itself (cores/patches/genesis_plus_gx_link.c), before retro_reset
edit_lr("void retro_reset(void)\n{", Path(__file__).with_name("genesis_plus_gx_link.c").read_text() + "\nvoid retro_reset(void)\n{")
print("patched", top)

# --- one state layout for the browser and the desktop app ---
# Two structs went into states as raw memory, addresses included: the YM2612's (each operator's
# detune table, each channel's output connections) and the Z80's registers (interrupt daisy
# chain and callback). An address is 4 bytes in the browser's WebAssembly and 8 in the app's
# 64-bit builds, so the app's states had a different layout and the browser couldn't load them
# (and a native program's addresses change from run to run besides). Both builds now save
# these structs in the browser's original layout with the addresses as 0: the browser's states
# keep their layout (older ones still load), and the app's are the same bytes. Loading already
# rebuilt every address (a saved detune index, setup_connection, the Z80's own callback).
edit("sound/ym2612.c", """/* emulated chip */
static YM2612 ym2612;
""", """/* emulated chip */
static YM2612 ym2612;

/* RcadeStation: the chip in states, the same layout in every build (addresses as 4-byte 0s) */
typedef struct { UINT32 DT; UINT8 KSR; UINT32 ar, d1r, d2r, rr; UINT8 ksr; UINT32 mul; UINT32 phase; INT32 Incr;
  UINT8 state; UINT32 tl; INT32 volume; UINT32 sl; UINT32 vol_out; UINT8 eg_sh_ar, eg_sel_ar, eg_sh_d1r, eg_sel_d1r,
  eg_sh_d2r, eg_sel_d2r, eg_sh_rr, eg_sel_rr, ssg, ssgn, key; UINT32 AMmask; } RC_FM_SLOT;
typedef struct { RC_FM_SLOT SLOT[4]; UINT8 ALGO; UINT8 FB; INT32 op1_out[2]; UINT32 connect1, connect3, connect2, connect4;
  UINT32 mem_connect; INT32 mem_value; INT32 pms; UINT8 ams; UINT32 fc; UINT8 kcode; UINT32 block_fnum; } RC_FM_CH;
typedef struct { RC_FM_CH CH[6]; UINT8 dacen; INT32 dacout; FM_OPN OPN; } RC_YM2612;
#ifdef EMSCRIPTEN
_Static_assert(sizeof(RC_YM2612) == sizeof(YM2612), "the browser's state layout");
#endif
#define RC_SLOT_FIELDS X(KSR) X(ar) X(d1r) X(d2r) X(rr) X(ksr) X(mul) X(phase) X(Incr) X(state) X(tl) X(volume) X(sl) \\
  X(vol_out) X(eg_sh_ar) X(eg_sel_ar) X(eg_sh_d1r) X(eg_sel_d1r) X(eg_sh_d2r) X(eg_sel_d2r) X(eg_sh_rr) X(eg_sel_rr) X(ssg) X(ssgn) X(key) X(AMmask)
#define RC_CH_FIELDS X(ALGO) X(FB) X(op1_out[0]) X(op1_out[1]) X(mem_value) X(pms) X(ams) X(fc) X(kcode) X(block_fnum)
static void rcade_ym_out(RC_YM2612 *d)
{
  int c, s;
  memset(d, 0, sizeof(*d));
  for (c = 0; c < 6; c++)
  {
    for (s = 0; s < 4; s++)
    {
#define X(f) d->CH[c].SLOT[s].f = ym2612.CH[c].SLOT[s].f;
      RC_SLOT_FIELDS
#undef X
    }
#define X(f) d->CH[c].f = ym2612.CH[c].f;
    RC_CH_FIELDS
#undef X
  }
  d->dacen = ym2612.dacen; d->dacout = ym2612.dacout;
  memcpy(&d->OPN, &ym2612.OPN, sizeof(FM_OPN));
}
static void rcade_ym_in(const RC_YM2612 *d)
{
  int c, s;
  for (c = 0; c < 6; c++)
  {
    for (s = 0; s < 4; s++)
    {
#define X(f) ym2612.CH[c].SLOT[s].f = d->CH[c].SLOT[s].f;
      RC_SLOT_FIELDS
#undef X
    }
#define X(f) ym2612.CH[c].f = d->CH[c].f;
    RC_CH_FIELDS
#undef X
  }
  ym2612.dacen = d->dacen; ym2612.dacout = d->dacout;
  memcpy(&ym2612.OPN, &d->OPN, sizeof(FM_OPN));
}
""")
edit("sound/ym2612.c", """  /* save YM2612 context */
  save_param(&ym2612, sizeof(ym2612));
""", """  /* save YM2612 context */
  {  /* RcadeStation: the same layout in every build (see RC_YM2612) */
    static RC_YM2612 rc;
    rcade_ym_out(&rc);
    save_param(&rc, sizeof(rc));
  }
""")
edit("sound/ym2612.c", """  /* restore YM2612 context */
  load_param(&ym2612, sizeof(ym2612));
""", """  /* restore YM2612 context */
  {  /* RcadeStation: the same layout in every build (see RC_YM2612) */
    static RC_YM2612 rc;
    load_param(&rc, sizeof(rc));
    rcade_ym_in(&rc);
  }
""")
# The Z80: everything before `daisy` lays out the same everywhere; then two addresses.
edit("state.c", """#include "shared.h"
""", """#include "shared.h"
#include <stddef.h>
#ifdef EMSCRIPTEN
_Static_assert(sizeof(Z80_Regs) == offsetof(Z80_Regs, cycles) + 4 + 8, "the browser's Z80 state layout");
#endif
""")
edit("state.c", """  /* Z80 */ 
  save_param(&Z80, sizeof(Z80_Regs));
""", """  /* Z80 */ 
  {  /* RcadeStation: the browser's layout in every build, the two addresses as 4-byte 0s */
    unsigned char rc[offsetof(Z80_Regs, cycles) + 4 + 8];
    memset(rc, 0, sizeof(rc));
    memcpy(rc, &Z80, offsetof(Z80_Regs, cycles) + 4);
    save_param(rc, sizeof(rc));
  }
""")
edit("state.c", """  load_param(&Z80, sizeof(Z80_Regs));
  Z80.irq_callback = z80_irq_callback;
""", """  {  /* RcadeStation: the browser's layout in every build (this run's own daisy chain) */
    unsigned char rc[offsetof(Z80_Regs, cycles) + 4 + 8];
    load_param(rc, sizeof(rc));
    memcpy(&Z80, rc, offsetof(Z80_Regs, cycles) + 4);
  }
  Z80.irq_callback = z80_irq_callback;
""")
