/* RcadeStation link cable: the second Neo Geo Pocket (cores/patches/mednafen_ngp.py).
 * The whole emulator is compiled again under other names (names.h); this file
 * is what libretro.c is to the first machine, driven through rcade_ngp2_*. */
#include "names.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../mednafen/ngp/neopop.h"
#include "../mednafen/general.h"
#include "../mednafen/video.h"
#include "../mednafen/state.h"
#include "../mednafen/state_helpers.h"
#include "../mednafen/settings.h"
#include "../mednafen/ngp/TLCS-900h/TLCS900h_interpret.h"
#include "../mednafen/ngp/TLCS-900h/TLCS900h_registers.h"
#include "../mednafen/ngp/Z80_interface.h"
#include "../mednafen/ngp/interrupt.h"
#include "../mednafen/ngp/mem.h"
#include "../mednafen/ngp/rom.h"
#include "../mednafen/ngp/gfx.h"
#include "../mednafen/ngp/sound.h"
#include "../mednafen/ngp/dma.h"
#include "../mednafen/ngp/bios.h"
#include "../mednafen/ngp/flash.h"
#include "../mednafen/ngp/system.h"

#define RCADE_SAVE_SIZE 0x10000
#define RCADE_STATE_ROOM (RCADE_SAVE_SIZE + 1024)

extern uint8 CPUExRAM[16384];
extern int32_t ngpc_soundTS;
extern int iline;
extern uint8 COMMStatus;
extern uint8_t SC0BUF;
extern bool memory_flash_command;
extern uint32 rErr;
extern uint8 rtc_latch[7];
extern int rcade_rtc_sync;
extern uint64 rcade_rtc_base, rcade_rtc_ticks;
extern int rcade_flash_dirty;
extern uint8_t rcade_save[RCADE_SAVE_SIZE];
extern int rcade_save_pending;
extern void rcade_save_make(void);
extern void rcade_save_apply(void);
extern int rcade_ngp_side;
extern int rcade_line_end;
extern uint32_t setting_ngp_language;

ngpgfx_t *NGPGfx;
COLOURMODE system_colour = COLOURMODE_AUTO;

static int32 z80_runtime;
static uint8 rcade_pad;
static MDFN_Surface rcade_surf;
static uint16_t rcade_pixels[160 * 152 * 2];
static size_t rcade_size;

/* (no files of its own: its save is the save memory) */
void MDFN_MakeFName(uint8_t type, char *s, size_t len, int id1, const char *cd1)
{
   if (len)
      s[0] = 0;
}

/* RCADE_FROM_LIBRETRO_C: neopop_reset and StateAction, copied from libretro.c by the patch */

static bool rcade_ms_save(uint8_t *d, size_t n)
{
   StateMem st;
   bool ok;
   st.data = (uint8_t *) malloc(n ? n : 1);
   st.loc = 0;
   st.len = 0;
   st.malloced = n ? n : 1;
   st.initial_malloc = 0;
   if (!st.data)
      return false;
   ok = MDFNSS_SaveSM(&st, 0, 0, NULL, NULL, NULL) && (!d || st.len <= n);
   if (ok && d)
   {
      memcpy(d, st.data, st.len);
      memset(d + st.len, 0, n - st.len);
   }
   if (!d)
      rcade_size = st.len + RCADE_STATE_ROOM;
   free(st.data);
   return ok;
}

int rcade_ngp2_boot(const uint8_t *rom, size_t size, int depth, int language, int rtc_sync, uint64 rtc_base)
{
   if (!(ngpc_rom.orig_data = (uint8 *) malloc(size)))
      return 0;
   memcpy(ngpc_rom.orig_data, rom, size);
   ngpc_rom.length = size;
   setting_ngp_language = language;
   rcade_rtc_sync = rtc_sync;
   rcade_rtc_base = rtc_base;
   rcade_rtc_ticks = 0;

   rom_loaded(ngpc_rom.orig_data, ngpc_rom.length);
   NGPGfx = (ngpgfx_t *) calloc(1, sizeof(*NGPGfx));
   NGPGfx->layer_enable = 1 | 2 | 4;
   MDFNNGPCSOUND_Init();
   SetFRM();
   bios_install();
   z80_runtime = 0;
   neopop_reset();

   rcade_surf.pixels = rcade_pixels;
   rcade_surf.width = 160;
   rcade_surf.height = 152;
   rcade_surf.pitch = 160;
   rcade_surf.depth = depth;
   ngpgfx_set_pixel_format(NGPGfx, depth);
   MDFNNGPC_SetSoundRate();

   rcade_ngp_side = 1;
   rcade_save_make();
   rcade_save_pending = 1;
   rcade_ms_save(NULL, 0);   /* its state's size, for the whole game */
   return 1;
}

void rcade_ngp2_reset(void)
{
   neopop_reset();
   rcade_save_pending = 1;   /* (the page may have put a save in) */
}

/* 1: the save memory goes into the cartridge before the next frame; 0: before
   a frame, that; after one, the save memory follows what the game wrote */
void rcade_ngp2_saves(int reset)
{
   if (reset)
      rcade_save_pending = 1;
   else if (rcade_save_pending)
      rcade_save_apply();
   else if (rcade_flash_dirty)
      rcade_save_make();
}

void rcade_ngp2_frame_start(uint8 pad)
{
   rcade_pad = pad;
   storeB(0x6F82, rcade_pad);
   ngpc_soundTS = 0;
}

int rcade_ngp2_line(void)
{
   int done = 0;
   rcade_line_end = 0;
   do
   {
      int32 t = (uint8) TLCS900h_interpret();
      done |= updateTimers(&rcade_surf, t);
      z80_runtime += t;
      while (z80_runtime > 0)
      {
         int r = Z80_RunOP();
         if (r < 0)
         {
            z80_runtime = 0;
            break;
         }
         z80_runtime -= r << 1;
      }
   } while (!rcade_line_end && !done);
   return done;
}

int rcade_ngp2_sound(int16_t *buf, int max_frames)
{
   return MDFNNGPCSOUND_Flush(buf, max_frames);
}

const uint16_t *rcade_ngp2_picture(void)
{
   return rcade_pixels;
}

size_t rcade_ngp2_state_size(void)
{
   return rcade_size;
}

bool rcade_ngp2_save(uint8_t *d, size_t n)
{
   return rcade_ms_save(d, n);
}

bool rcade_ngp2_load(const uint8_t *d, size_t n)
{
   StateMem st;
   uint32_t used = d[20] | (d[21] << 8) | (d[22] << 16) | ((uint32_t) d[23] << 24);
   st.data = (uint8_t *) d;
   st.loc = 0;
   st.len = (used >= 32 && used <= n) ? used : n;
   st.malloced = 0;
   st.initial_malloc = 0;
   MDFNSS_LoadSM(&st, 0, 0);
   rcade_save_pending = 0;
   rcade_save_make();
   return true;
}

uint8_t *rcade_ngp2_sram(void)
{
   return rcade_save;
}
