#!/usr/bin/env python3
"""Exact save states, game saves and a fixed clock for Beetle NeoPop
(Neo Geo Pocket / Color, RcadeStation rollback netplay).

1. A few pieces of the machine were left out of its states, so a rewound game
   ran on differently from a straight one (and two players' games drifted):
   the sound CPU's interrupt line (Z80 iline), the link port's RTS line and
   receive buffer (COMMStatus, SC0BUF), a flash command half way through
   (memory_flash_command), the CPU's junk register (rErr), the clock's latched
   time, and the sound DAC's previous levels. They go into a section "RCX1"
   (sound: two more fields in "SND"); states without it load as before.

2. The state's size grew when a game first wrote its save (a flash section
   appears), and the frontend copies exactly the size it was told at the
   start: the save fell off the end of every later state. States now have one
   size for the whole game, with room for the save; the rest is zeros.
   Loading a state also undoes flash writes the state doesn't have (before,
   a state without any kept them), and re-applies the core's header fixes
   that copying the cartridge back over itself wiped.

3. Game saves. The core wrote its flash save to a file of its own when the
   game closed, and offered the frontend no save memory, so the site never
   kept a Neo Geo Pocket save. The save (the core's own .ngf layout: a header
   and the changed blocks) is now the save memory: what the frontend loads
   into it before the first frame is put into the cartridge, and it follows
   every write the game makes.

4. The clock read the computer's clock every time. In a sync game (the player
   page writes /rcade_netplay or /rcade_link before the core boots) it follows
   emulated time from the time the game started, kept in the state, so every
   machine reads the same time, after a rewind too.

5. Link cable: two Neo Geo Pockets in one core, joined by the cable. See the
   second half of this file.

Usage: python3 mednafen_ngp.py /path/to/beetle-ngp-libretro
"""
import sys
from pathlib import Path

top = Path(sys.argv[1])
TAG = "RcadeStation: exact states"
if TAG in (top / "mednafen/ngp/mem.c").read_text():
    sys.exit(f"already patched: {top} (cores/build.sh patches a clean checkout)")


def edit(path, old, new):
    p = top / path
    s = p.read_text()
    if new in s:
        return
    if s.count(old) != 1:
        sys.exit(f"patch point not found (or not unique) in {path}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


# ---- 1. what states left out
edit("mednafen/ngp/mem.c", "static uint8_t SC0BUF; /* Serial channel 0 buffer. */",
     f"uint8_t SC0BUF; /* Serial channel 0 buffer. */\t/* {TAG}: saved (libretro.c RCX1) */")
edit("mednafen/ngp/sound.cpp", '      SFVARN(CurrentDACRight, "CurrentDACRight"),\n',
     '      SFVARN(CurrentDACRight, "CurrentDACRight"),\n'
     f'      SFVARN(LastDACLeft, "LastDACLeft"),\t/* {TAG} */\n'
     '      SFVARN(LastDACRight, "LastDACRight"),\n')

# ---- 4. the clock
edit("mednafen/ngp/rtc.c", "static uint8 rtc_latch[7];", f"""uint8 rtc_latch[7];\t/* {TAG}: saved (libretro.c RCX1) */

/* A sync game's clock: emulated time from when the game started, the same on
   every machine (libretro.c sets these up; base and ticks are in the state). */
int rcade_rtc_sync = 0;
uint64 rcade_rtc_base = 0;     /* unix seconds */
uint64 rcade_rtc_ticks = 0;    /* CPU ticks since (interrupt.c) */
#define RCADE_RTC_HZ 6144000""")
edit("mednafen/ngp/rtc.c", """   time(&long_time);
   localTime = localtime(&long_time);""", """   time(&long_time);
   if (rcade_rtc_sync)
   {
      long_time = (time_t) (rcade_rtc_base + rcade_rtc_ticks / RCADE_RTC_HZ);
      localTime = gmtime(&long_time);   /* (each browser's time zone would differ) */
   }
   else
      localTime = localtime(&long_time);""")
edit("mednafen/ngp/interrupt.c", "   timer_hint += cputicks;\n",
     f"   timer_hint += cputicks;\n   {{ extern uint64 rcade_rtc_ticks; rcade_rtc_ticks += cputicks; }}\t/* {TAG}: the clock */\n")

# ---- 2. loading undoes flash writes the state doesn't have
edit("mednafen/ngp/rom.c", "static void rom_hack(void)", f"void rom_hack(void)\t/* {TAG}: flash.c calls it too */")
edit("mednafen/ngp/flash.c", "static uint16_t block_count;", f"""static uint16_t block_count;
int rcade_flash_dirty = 0;   /* {TAG}: the save memory needs making again (libretro.c) */
void rom_hack(void);

/* the cartridge as it came, with the core's header fixes (every flash write
   is a block, so none: it already is) */
void rcade_flash_clear(void)
{{
   if (!block_count)
      return;
   memcpy(ngpc_rom.data, ngpc_rom.orig_data, ngpc_rom.length);
   rom_hack();
   block_count = 0;
   rcade_flash_dirty = 1;
}}""")
edit("mednafen/ngp/flash.c", """void flash_write(uint32_t start_address, uint16_t length)
{
   uint16_t i;
""", """void flash_write(uint32_t start_address, uint16_t length)
{
   uint16_t i;

   rcade_flash_dirty = 1;
""")
edit("mednafen/ngp/system.c", """   if(!FlashLength) // No flash data to save, OR no flash data to load.
   {
      if(flashdata)
         free(flashdata);
      return 1;
   }""", f"""   if(!FlashLength) // No flash data to save, OR no flash data to load.
   {{
      if(flashdata)
         free(flashdata);
      if(load)
      {{
         extern void rcade_flash_clear(void);
         rcade_flash_clear();   /* {TAG}: none in the state, so none in the cartridge */
      }}
      return 1;
   }}""")
edit("mednafen/ngp/system.c", """   if(load)
   {
      memcpy(ngpc_rom.data, ngpc_rom.orig_data, ngpc_rom.length);
      do_flash_read(flashdata);
   }""", f"""   if(load)
   {{
      extern void rcade_flash_clear(void);
      rcade_flash_clear();   /* {TAG}: (and the header fixes back) */
      do_flash_read(flashdata);
   }}""")

# ---- 3. the save memory (in flash.c, so a second machine has its own: see the link cable)
FL = top / "mednafen/ngp/flash.c"
fl = FL.read_text()
if "rcade_save_make" not in fl:
    FL.write_text(fl + """
/* ---- {TAG}: the save memory (libretro.c) ---- */
""".replace("{TAG}", TAG) + r"""#define RCADE_SAVE_SIZE 0x10000     /* the save memory: a .ngf (header and changed blocks), zeros after */
uint8_t rcade_save[RCADE_SAVE_SIZE];
int rcade_save_pending = 0;     /* the frontend's save goes in before the first frame */

/* the save memory from the cartridge's flash */
void rcade_save_make(void)
{
   int32_t n = 0;
   uint8_t *img = make_flash_commit(&n);
   rcade_flash_dirty = 0;
   if (!img)
   {
      memset(rcade_save, 0, sizeof(rcade_save));
      return;
   }
   if (n > 0 && (size_t) n <= sizeof(rcade_save))
   {
      memcpy(rcade_save, img, n);
      memset(rcade_save + n, 0, sizeof(rcade_save) - n);
   }
   /* (bigger than the save memory: left as it was) */
   free(img);
}

/* a .ngf the frontend put in the save memory: sound enough to load? */
static bool rcade_save_valid(const uint8_t *d)
{
   uint32_t total, at = 8, i, blocks;
   if (d[0] != 0x53 || d[1] != 0)
      return false;
   blocks = d[2] | (d[3] << 8);
   total = d[4] | (d[5] << 8) | (d[6] << 16) | ((uint32_t) d[7] << 24);
   if (!blocks || blocks > 256 || total > RCADE_SAVE_SIZE)
      return false;
   for (i = 0; i < blocks; i++)
   {
      uint32_t len;
      if (at + 8 > total)
         return false;
      len = d[at + 4] | (d[at + 5] << 8);
      at += 8 + len;
   }
   return at == total;
}

/* before the first frame: the save the frontend loaded */
void rcade_save_apply(void)
{
   rcade_save_pending = 0;
   if (!rcade_save_valid(rcade_save))
   {
      rcade_save_make();
      return;
   }
   rcade_flash_clear();
   do_flash_read(rcade_save);
   rcade_save_make();
}

""")

# ---- libretro.c: the new state section, one state size, the save memory, the clock
LR = "libretro.c"
edit(LR, "static int32 z80_runtime;\n", f"""static int32 z80_runtime;

/* ---- {TAG} (cores/patches/mednafen_ngp.py) ---- */
#include <stdio.h>
#include <time.h>
extern int iline;
extern uint8 COMMStatus;
extern uint8_t SC0BUF;
extern bool memory_flash_command;
extern uint32 rErr;
extern uint8 rtc_latch[7];
extern int rcade_rtc_sync;
extern uint64 rcade_rtc_base, rcade_rtc_ticks;
extern int rcade_flash_dirty;
#define RCADE_SAVE_SIZE 0x10000     /* the save memory (mednafen/ngp/flash.c) */
#define RCADE_STATE_ROOM (RCADE_SAVE_SIZE + 1024)
extern uint8_t rcade_save[RCADE_SAVE_SIZE];
extern int rcade_save_pending;
extern void rcade_save_make(void);
extern void rcade_save_apply(void);
static size_t rcade_state_size = 0; /* one size for the whole game */

/* the clock: a sync game's starts at the time on /rcade_link line 2, or now */
static void rcade_rtc_setup(void)
{{
   char line[1024];
   FILE *f = fopen("/rcade_link", "rb");
   rcade_rtc_sync = 0;
   rcade_rtc_base = 0;
   rcade_rtc_ticks = 0;
   if (f)
   {{
      rcade_rtc_sync = 1;
      if (fgets(line, sizeof(line), f) && fgets(line, sizeof(line), f))
         rcade_rtc_base = strtoull(line, NULL, 10);
      fclose(f);
   }}
   f = fopen("/rcade_netplay", "rb");
   if (f)
   {{
      rcade_rtc_sync = 1;
      fclose(f);
   }}
   if (rcade_rtc_sync && !rcade_rtc_base)
      rcade_rtc_base = (uint64) time(NULL);
}}
""")
edit(LR, """   MDFNSS_StateAction(sm, load, data_only, StateRegs, "MAIN", false);
   MDFNSS_StateAction(sm, load, data_only, TLCS_StateRegs, "TLCS", false);""", f"""   SFORMAT RCX_StateRegs[] =   /* {TAG}: what the sections below leave out */
   {{
      SFVARN(iline, "iline"),
      SFVARN(COMMStatus, "COMMStatus"),
      SFVARN(SC0BUF, "SC0BUF"),
      SFVARN_BOOL(memory_flash_command, "memory_flash_command"),
      SFVARN(rErr, "rErr"),
      SFARRAYN(rtc_latch, 7, "rtc_latch"),
      SFVARN(rcade_rtc_base, "rtc_base"),
      SFVARN(rcade_rtc_ticks, "rtc_ticks"),
      SFEND
   }};

   MDFNSS_StateAction(sm, load, data_only, StateRegs, "MAIN", false);
   MDFNSS_StateAction(sm, load, data_only, TLCS_StateRegs, "TLCS", false);
   MDFNSS_StateAction(sm, load, data_only, RCX_StateRegs, "RCX1", false);""")

# the state's size: what it takes now, and room for the biggest save
edit(LR, """size_t retro_serialize_size(void)
{
   StateMem st;
""", """size_t retro_serialize_size(void)
{
   StateMem st;

   if (rcade_state_size)
      return rcade_state_size;
""")
edit(LR, """   if (!MDFNSS_SaveSM(&st, 0, 0, NULL, NULL, NULL))
      return 0;

   free(st.data);

   return st.len;
}""", """   if (!MDFNSS_SaveSM(&st, 0, 0, NULL, NULL, NULL))
      return 0;

   free(st.data);

   return st.len + RCADE_STATE_ROOM;   /* (retro_load_game keeps this one) */
}""")
edit(LR, """   ret = MDFNSS_SaveSM(&st, 0, 0, NULL, NULL, NULL);

   memcpy(data, st.data, size);
   free(st.data);

   return ret;""", """   ret = MDFNSS_SaveSM(&st, 0, 0, NULL, NULL, NULL);

   if (st.len > size)   /* (never cut a state short: the save is at its end) */
      ret = false;
   else
   {
      memcpy(data, st.data, st.len);
      memset((uint8_t *) data + st.len, 0, size - st.len);
   }
   free(st.data);

   return ret;""")
edit(LR, """   st.data           = (uint8_t*)data;
   st.loc            = 0;
   st.len            = size;
   st.malloced       = 0;
   st.initial_malloc = 0;

   MDFNSS_LoadSM(&st, 0, 0);

   return true;""", """   st.data           = (uint8_t*)data;
   st.loc            = 0;
   st.len            = size;
   st.malloced       = 0;
   st.initial_malloc = 0;

   /* the state's own length (in its header), not the zeros after it */
   if (size >= 24)
   {
      uint32_t used = ((const uint8_t *) data)[20] | (((const uint8_t *) data)[21] << 8)
         | (((const uint8_t *) data)[22] << 16) | ((uint32_t) ((const uint8_t *) data)[23] << 24);
      if (used >= 32 && used <= size)
         st.len = used;
   }

   MDFNSS_LoadSM(&st, 0, 0);
   rcade_save_pending = 0;   /* the state has its own save */
   rcade_save_make();

   return true;""")
edit(LR, """void *retro_get_memory_data(unsigned type)
{
   if(type == RETRO_MEMORY_SYSTEM_RAM)
      return CPUExRAM;""", """void *retro_get_memory_data(unsigned type)
{
   if(type == RETRO_MEMORY_SAVE_RAM)
      return rcade_save;
   if(type == RETRO_MEMORY_SYSTEM_RAM)
      return CPUExRAM;""")
edit(LR, """size_t retro_get_memory_size(unsigned type)
{
   if(type == RETRO_MEMORY_SYSTEM_RAM)
      return 16384;""", """size_t retro_get_memory_size(unsigned type)
{
   if(type == RETRO_MEMORY_SAVE_RAM)
      return sizeof(rcade_save);
   if(type == RETRO_MEMORY_SYSTEM_RAM)
      return 16384;""")
edit(LR, """   if (Load(info->path, (const uint8_t*)info->data, info->size) <= 0)
      return false;
""", """   rcade_rtc_setup();
   rcade_state_size = 0;
   if (Load(info->path, (const uint8_t*)info->data, info->size) <= 0)
      return false;
   rcade_save_make();
   rcade_save_pending = 1;
""")
edit(LR, """   update_video = false;

   return true;
}""", """   update_video = false;

   rcade_state_size = retro_serialize_size();
   return true;
}""")
edit(LR, """   input_poll_cb();

   update_input();

   spec.surface            = surf;""", """   input_poll_cb();

   update_input();

   if (rcade_save_pending)
      rcade_save_apply();

   spec.surface            = surf;""")
edit(LR, """   for (total = 0; total < spec.SoundBufSize; )
      total += audio_batch_cb(sound_buf + total*2, spec.SoundBufSize - total);
""", """   for (total = 0; total < spec.SoundBufSize; )
      total += audio_batch_cb(sound_buf + total*2, spec.SoundBufSize - total);

   if (rcade_flash_dirty)
      rcade_save_make();   /* the save memory follows what the game wrote */
""")

# ---------------------------------------------------------------- link cable
# The same design as the Game Boy, GBA and Game Gear cables (gambatte.py,
# mgba.py, genesis_plus_gx.py): both Neo Geo Pockets run inside this one core,
# on every player's machine, so a link game is an ordinary rollback game whose
# "controller 2" drives the second machine. Only active when the page wrote
# /rcade_link before the core boots; a normal game runs as without it.
#
# The emulator keeps its whole machine in globals, so the second one is every
# source compiled again with every global renamed (rcade_ngp2/: a names list,
# one wrapper per source, and a bridge that is to it what libretro.c is to the
# first). The machines take turns a scanline at a time.
#
# The cable: the core emulates the BIOS's link calls itself (biosHLE.c) and
# NeoPop left them three hooks, system_comms_write / _read / _poll (the last,
# each scanline the port can receive: a new byte goes into the receive register
# with one interrupt, and stays for the BIOS's read). A byte written arrives at the other machine 6 scanlines later (19200 baud), at most
# one every 6 scanlines, and never on the scanline it was sent, so which
# machine goes first in a turn changes nothing either sees.
LINK = "RcadeStation: link cable"   # (RCADE_LINK: cores/build.sh marks the core report "link": true)

# The BIOS's reads (COMGETDATA, COMGETBUFDATA) put the byte in SC0BUF with a
# receive interrupt too: NeoPop's, for a cable it never polled. Now only for a
# byte the scanline has not announced yet, so each byte has one interrupt, as
# on the real machine (two, and King of Fighters R-2's member select fell a
# byte behind and the two games parted).
# COMINIT starts the port over, and what it had received is gone: NeoPop's did
# nothing, and a game that sent while the other was busy elsewhere (King of
# Fighters R-2, between its menus) left it bytes to find, out of step.
edit("mednafen/ngp/biosHLE.c", """      case 0xFF2BBD:
         // Nothing to do.
         rCodeB(0x30) = 0;	//RA3 = COM_BUF_OK""", f"""      case 0xFF2BBD:
         rcade_ngp_flush();	/* {LINK} */
         rCodeB(0x30) = 0;	//RA3 = COM_BUF_OK""")
# COMRECIVESTATUS says how many bytes wait, and COMGETBUFDATA reads as many as
# asked for (RB3) and there are: NeoPop's said 1 and read one, and Puyo Pop's
# 16-byte packets took 16 frames, the match never starting.
edit("mednafen/ngp/biosHLE.c", """         // Receive Buffer Count
         rCodeW(0x30) = system_comms_read(NULL);""", f"""         // Receive Buffer Count ({LINK}: all of them)
         rCodeW(0x30) = rcade_ngp_count();""")
edit("mednafen/ngp/biosHLE.c", """            /* Comms. Read interrupt */
            storeB(0x50, data);
            TestIntHDMA(12, 0x19);
            return;
         }""", f"""            /* Comms. Read interrupt ({LINK}: once a byte, and every byte asked for) */
            if (rcade_ngp_fresh)
            {{
               storeB(0x50, data);
               TestIntHDMA(12, 0x19);
            }}
         }}""")
edit("mednafen/ngp/biosHLE.c", """               //Comms. Read interrupt
               storeB(0x50, data);
               TestIntHDMA(12, 0x19);""", f"""               //Comms. Read interrupt ({LINK}: once a byte)
               if (rcade_ngp_fresh)
               {{
                  storeB(0x50, data);
                  TestIntHDMA(12, 0x19);
               }}""")

edit("mednafen/ngp/system.h", "/*! Reads a byte from the other system. If no data is available or no",
     f"""/* {LINK} (cores/patches/mednafen_ngp.py): the bytes each machine sent */
#define RCADE_NGP_Q 256
typedef struct
{{
   int32_t on;
   uint32_t now[2];                  /* scanlines each machine has run */
   struct
   {{
      uint32_t due[RCADE_NGP_Q];     /* the scanline of the other machine's it arrives on */
      uint8_t data[RCADE_NGP_Q];
      uint32_t head, tail, last;
      uint32_t seen;                 /* bytes the other machine's receive interrupt has announced */
   }} q[2];
}} rcade_ngpcable_t;
extern rcade_ngpcable_t rcade_ngpcable;   /* (libretro.c: one cable for both machines) */
extern int rcade_ngp_unplugged;
extern int rcade_ngp_side;
extern int rcade_ngp_fresh;
void rcade_ngp_flush(void);
int rcade_ngp_count(void);

/*! Reads a byte from the other system. If no data is available or no""")
edit("mednafen/ngp/system.c", """bool system_comms_read(uint8_t* buffer) { return 0; }
bool system_comms_poll(uint8_t* buffer) { return 0; }
void system_comms_write(uint8_t data) { }""", f"""/* {LINK}: which machine this is (0, or 1: the second) */
int rcade_ngp_side = 0;
#define RCADE_NGP_BYTE_LINES 6     /* a byte on the wire at 19200 baud */
int rcade_ngp_fresh;               /* the byte just taken had no receive interrupt yet */

/* the next byte the other machine sent, if it has arrived: taken (the BIOS's
   read) or only looked at */
static bool rcade_ngp_take(uint8_t *buffer, int consume)
{{
   rcade_ngpcable_t *c = &rcade_ngpcable;
   uint32_t at;
   if (!c->on || rcade_ngp_unplugged)
      return 0;
   at = c->q[rcade_ngp_side ^ 1].head;
   if (at == c->q[rcade_ngp_side ^ 1].tail || c->q[rcade_ngp_side ^ 1].due[at % RCADE_NGP_Q] > c->now[rcade_ngp_side])
      return 0;
   if (buffer)
      *buffer = c->q[rcade_ngp_side ^ 1].data[at % RCADE_NGP_Q];
   if (consume)
   {{
      rcade_ngp_fresh = (int32_t) (at - c->q[rcade_ngp_side ^ 1].seen) >= 0;
      c->q[rcade_ngp_side ^ 1].head++;
      if ((int32_t) (c->q[rcade_ngp_side ^ 1].seen - c->q[rcade_ngp_side ^ 1].head) < 0)
         c->q[rcade_ngp_side ^ 1].seen = c->q[rcade_ngp_side ^ 1].head;
   }}
   return 1;
}}

/* Each scanline the port can receive: a byte that has arrived and not been
   announced yet goes into SC0BUF with one receive interrupt, as on the real
   machine, and stays in the BIOS's buffer for its read (COMGETDATA). (NeoPop
   announced the same byte every scanline until it was read, which King of
   Fighters R-2 took for new bytes; taking it instead lost the bytes a game
   read late.) */
static bool rcade_ngp_announce(uint8_t *buffer)
{{
   rcade_ngpcable_t *c = &rcade_ngpcable;
   uint32_t at;
   if (!c->on || rcade_ngp_unplugged)
      return 0;
   at = c->q[rcade_ngp_side ^ 1].seen;
   if ((int32_t) (at - c->q[rcade_ngp_side ^ 1].head) < 0)
      at = c->q[rcade_ngp_side ^ 1].head;
   if (at == c->q[rcade_ngp_side ^ 1].tail || c->q[rcade_ngp_side ^ 1].due[at % RCADE_NGP_Q] > c->now[rcade_ngp_side])
      return 0;
   *buffer = c->q[rcade_ngp_side ^ 1].data[at % RCADE_NGP_Q];
   c->q[rcade_ngp_side ^ 1].seen = at + 1;
   return 1;
}}

/* COMRECIVESTATUS: how many bytes have arrived (NeoPop's said 1 at most) */
int rcade_ngp_count(void)
{{
   rcade_ngpcable_t *c = &rcade_ngpcable;
   uint32_t at;
   int n = 0;
   if (!c->on || rcade_ngp_unplugged)
      return 0;
   for (at = c->q[rcade_ngp_side ^ 1].head; at != c->q[rcade_ngp_side ^ 1].tail
        && c->q[rcade_ngp_side ^ 1].due[at % RCADE_NGP_Q] <= c->now[rcade_ngp_side]; at++)
      n++;
   return n;
}}

/* COMINIT: the port starts over, and the bytes it had received are gone */
void rcade_ngp_flush(void)
{{
   rcade_ngpcable_t *c = &rcade_ngpcable;
   if (!c->on)
      return;
   while (c->q[rcade_ngp_side ^ 1].head != c->q[rcade_ngp_side ^ 1].tail
          && c->q[rcade_ngp_side ^ 1].due[c->q[rcade_ngp_side ^ 1].head % RCADE_NGP_Q] <= c->now[rcade_ngp_side])
      c->q[rcade_ngp_side ^ 1].head++;
   if ((int32_t) (c->q[rcade_ngp_side ^ 1].seen - c->q[rcade_ngp_side ^ 1].head) < 0)
      c->q[rcade_ngp_side ^ 1].seen = c->q[rcade_ngp_side ^ 1].head;
}}

bool system_comms_read(uint8_t* buffer) {{ return rcade_ngp_take(buffer, buffer != NULL); }}
bool system_comms_poll(uint8_t* buffer) {{ return rcade_ngp_announce(buffer); }}
void system_comms_write(uint8_t data)
{{
   rcade_ngpcable_t *c = &rcade_ngpcable;
   uint32_t due;
   if (!c->on || rcade_ngp_unplugged || c->q[rcade_ngp_side].tail - c->q[rcade_ngp_side].head >= RCADE_NGP_Q)
      return;
   due = c->now[rcade_ngp_side] + RCADE_NGP_BYTE_LINES;
   if (c->q[rcade_ngp_side].tail != c->q[rcade_ngp_side].head && due < c->q[rcade_ngp_side].last + RCADE_NGP_BYTE_LINES)
      due = c->q[rcade_ngp_side].last + RCADE_NGP_BYTE_LINES;
   c->q[rcade_ngp_side].due[c->q[rcade_ngp_side].tail % RCADE_NGP_Q] = due;
   c->q[rcade_ngp_side].data[c->q[rcade_ngp_side].tail % RCADE_NGP_Q] = data;
   c->q[rcade_ngp_side].tail++;
   c->q[rcade_ngp_side].last = due;
}}""")
edit("mednafen/ngp/interrupt.c", "bool updateTimers(void *data, int cputicks)\n",
     f"int rcade_line_end = 0;   /* {LINK}: a scanline ended (libretro.c runs the two machines a line each) */\n\nbool updateTimers(void *data, int cputicks)\n")
edit("mednafen/ngp/interrupt.c", "      timer_hint -= TIMER_HINT_RATE;	/* Start of next scanline */\n",
     "      timer_hint -= TIMER_HINT_RATE;	/* Start of next scanline */\n      rcade_line_end = 1;\n")

# ---- libretro.c
edit(LR, "static size_t rcade_state_size = 0; /* one size for the whole game */\n",
     f"""static size_t rcade_state_size = 0; /* one size for the whole game */

/* {LINK} (rcade_ngp2/, the code before retro_run) */
static int rcade_link = 0;
static bool rcade_link_boot(void);
static void rcade_link_reset(void);
static void rcade_link_run(void);
static size_t rcade_link_size(void);
static bool rcade_link_save(void *data);
static bool rcade_link_load(const void *data);
static void *rcade_link_memory(unsigned id, size_t *size);
""")
s_lr = (top / LR).read_text()
if "rcade_link_run(void)\n{" not in s_lr:
    code = Path(__file__).with_name("mednafen_ngp_link.c").read_text()
    if s_lr.count("void retro_run(void)\n{") != 1:
        sys.exit("patch point not found in libretro.c: retro_run")
    (top / LR).write_text(s_lr.replace("void retro_run(void)\n{", code + "\nvoid retro_run(void)\n{", 1))
edit(LR, """   if (rcade_save_pending)
      rcade_save_apply();
""", """   if (rcade_save_pending)
      rcade_save_apply();

   if (rcade_link)
   {
      rcade_link_run();
      return;
   }
""")
edit(LR, "void retro_reset(void)\n{\n   neopop_reset();\n}", """void retro_reset(void)
{
   neopop_reset();
   rcade_save_pending = 1;   /* the save memory into the cartridge (the page may have put a save in) */
   if (rcade_link)
      rcade_link_reset();
}""")
edit(LR, """size_t retro_serialize_size(void)
{
   StateMem st;
""", """size_t retro_serialize_size(void)
{
   StateMem st;

   if (rcade_link)
      return rcade_link_size();
""")
edit(LR, """bool retro_serialize(void *data, size_t size)
{
   StateMem st;
   bool ret          = false;
   uint8_t *_dat     = (uint8_t*)malloc(size);
""", """bool retro_serialize(void *data, size_t size)
{
   StateMem st;
   bool ret          = false;
   uint8_t *_dat;

   if (rcade_link)
      return size >= rcade_link_size() && rcade_link_save(data);
   _dat = (uint8_t*)malloc(size);
""")
edit(LR, """bool retro_unserialize(const void *data, size_t size)
{
   StateMem st;
""", """bool retro_unserialize(const void *data, size_t size)
{
   StateMem st;

   if (rcade_link)
      return size >= rcade_link_size() && rcade_link_load(data);
""")
edit(LR, """void *retro_get_memory_data(unsigned type)
{
   if(type == RETRO_MEMORY_SAVE_RAM)""", """void *retro_get_memory_data(unsigned type)
{
   size_t n;
   if (type >= 0x100)
      return rcade_link_memory(type, &n);
   if(type == RETRO_MEMORY_SAVE_RAM)""")
edit(LR, """size_t retro_get_memory_size(unsigned type)
{
   if(type == RETRO_MEMORY_SAVE_RAM)""", """size_t retro_get_memory_size(unsigned type)
{
   size_t n = 0;
   if (type >= 0x100)
   {
      rcade_link_memory(type, &n);
      return n;
   }
   if(type == RETRO_MEMORY_SAVE_RAM)""")
edit(LR, """   rcade_state_size = retro_serialize_size();
   return true;
}""", """   rcade_link = 0;
   rcade_state_size = retro_serialize_size();
   if (!rcade_link_boot())   /* (a second game on /rcade_link: two machines) */
      return false;
   return true;
}""")
edit(LR, "   info->geometry.max_width    = MEDNAFEN_CORE_GEOMETRY_MAX_W;\n",
     "   info->geometry.max_width    = rcade_link ? 2 * MEDNAFEN_CORE_GEOMETRY_MAX_W : MEDNAFEN_CORE_GEOMETRY_MAX_W;   /* (link: side by side) */\n")

# ---- the second machine: the emulator's sources again, under other names
G2 = top / "rcade_ngp2"
NAMES_FILE = Path(__file__).with_name("mednafen_ngp_names.txt")
SRC2 = sorted([p.relative_to(top).as_posix() for d in ("mednafen/ngp", "mednafen/ngp/TLCS-900h") for p in (top / d).glob("*.c*")]
              + ["mednafen/hw_cpu/z80-fuse/z80.c", "mednafen/hw_cpu/z80-fuse/z80_ops.c",   # (the other .c there are parts of z80_ops.c)
                 "mednafen/sound/Blip_Buffer.cpp", "mednafen/sound/Stereo_Buffer.cpp", "mednafen/state.c", "mednafen/settings.c"])
GLUE = "NGPGfx system_colour neopop_reset StateAction MDFN_MakeFName".split()
PRE_C = ["stdio.h", "stdlib.h", "string.h", "stddef.h", "stdint.h", "math.h", "time.h", "errno.h", "boolean.h"]
PRE_CXX = PRE_C + ["new", "algorithm", "limits.h", "assert.h"]
if not NAMES_FILE.exists():
    print("no", NAMES_FILE.name, "yet: the second machine left out (build once, then make the list)")
else:
    G2.mkdir(exist_ok=True)
    names = sorted(set(NAMES_FILE.read_text().split() + GLUE))
    (G2 / "names.h").write_text("\n".join(
        ["/* RcadeStation link cable: the second Neo Geo Pocket's names (cores/patches/mednafen_ngp.py) */",
         "#ifndef RCADE_NGP2_NAMES", "#define RCADE_NGP2_NAMES"] + [f"#define {n} rcade2_{n}" for n in names] + ["#endif", ""]))
    for rel in SRC2:
        cxx = rel.endswith(".cpp")
        pre = "".join(f"#include <{h}>\n" for h in (PRE_CXX if cxx else PRE_C))
        (G2 / ("m2_" + rel.replace("/", "_").replace("-", "_"))).write_text(f'{pre}#include "names.h"\n#include "../{rel}"\n')
    # the bridge, with libretro.c's own neopop_reset and StateAction (so the two machines' states match)
    lr = (top / LR).read_text()
    def func(head):
        a = lr.index(head)
        return lr[a:lr.index("\n}\n", a) + 3]
    bridge = Path(__file__).with_name("mednafen_ngp_bridge.c").read_text()
    bridge = bridge.replace("/* RCADE_FROM_LIBRETRO_C: neopop_reset and StateAction, copied from libretro.c by the patch */",
                            func("void neopop_reset(void)\n{") + "\n" + func("void StateAction(StateMem *sm, int load, int data_only)\n{"))
    (G2 / "m2_bridge.c").write_text(bridge)
    mk = top / "Makefile.common"
    m = mk.read_text()
    if "rcade_ngp2" not in m:
        anchor = "SOURCES_C += $(MEDNAFEN_DIR)/settings.c\n"
        if m.count(anchor) != 1:
            sys.exit("patch point not found in Makefile.common")
        m = m.replace(anchor, anchor + f"# {LINK}: the second Neo Geo Pocket (cores/patches/mednafen_ngp.py)\n"
                      "SOURCES_C += $(wildcard $(CORE_DIR)/rcade_ngp2/*.c)\n"
                      "SOURCES_CXX += $(wildcard $(CORE_DIR)/rcade_ngp2/*.cpp)\n", 1)
        mk.write_text(m)

print("patched", top)
