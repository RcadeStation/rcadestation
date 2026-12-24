/* RcadeStation link cable: the second WonderSwan (cores/patches/mednafen_wswan.py).
 * The whole emulator is compiled again under other names (names.h); this file
 * is what libretro.c is to the first machine, driven through rcade_ws2_*. */
#include "names.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <retro_math.h>
#include <sys/types.h>
#include "../mednafen/git.h"
#include "../mednafen/settings.h"
#include "../mednafen/state.h"
#include "../mednafen/mempatcher.h"
#include "../mednafen/wswan/wswan.h"
#include "../mednafen/wswan/gfx.h"
#include "../mednafen/wswan/interrupt.h"
#include "../mednafen/wswan/wswan-memory.h"
#include "../mednafen/wswan/start.inc"
#include "../mednafen/wswan/sound.h"
#include "../mednafen/wswan/v30mz.h"
#include "../mednafen/wswan/rtc.h"
#include "../mednafen/wswan/eeprom.h"

/* what libretro.c defines for the emulator */
int wsc = 1;
uint32 rom_size;
uint16 WSButtonStatus;
uint16_t retro_60hz_counter = 0;   /* (saved with the clock; the cable core keeps machine 1's cycle) */
static uint32 SRAMSize;   /* (libretro.c: Load sets it) */

static MDFN_Surface rcade_surf;
static uint16_t rcade_pixels[224 * 144 * 2];
static size_t rcade_size;

/* RCADE_FROM_LIBRETRO_C: Reset, Load and StateAction, copied from libretro.c by the patch */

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
      rcade_size = st.len + 1024;   /* (a little room, as the first machine's: one size for the whole game) */
   free(st.data);
   return ok;
}

extern uint64 rcade_ws_clock;   /* (its own: names.h) */

int rcade_ws2_boot(const uint8_t *rom, size_t size, int depth, uint32 mono_start, uint32 mono_end, uint32 rate, uint64 clock)
{
   rcade_ws_clock = clock;
   if (Load(rom, size) <= 0)
      return 0;
   rcade_surf.pixels = rcade_pixels;
   rcade_surf.width = 224;
   rcade_surf.height = 144;
   rcade_surf.pitch = 224;
   rcade_surf.depth = depth;
   WSwan_SetPixelFormat(depth, mono_start, mono_end);
   WSwan_SetSoundRate(rate);
   rcade_ws_side = 1;
   rcade_ms_save(NULL, 0);
   return 1;
}

void rcade_ws2_reset(void)
{
   Reset();
}

void rcade_ws2_frame_start(uint16 pad)
{
   WSButtonStatus = pad;
}

int rcade_ws2_line(int skip)
{
   return wsExecuteLine(&rcade_surf, skip);
}

int32 rcade_ws2_sound(int16_t **buf, int32 *size)
{
   int32 n = WSwan_SoundFlush(buf, size);
   v30mz_timestamp = 0;
   return n;
}

void rcade_ws2_sound_rate(uint32 rate)
{
   WSwan_SetSoundRate(rate);
}

const uint16_t *rcade_ws2_picture(void)
{
   return rcade_pixels;
}

size_t rcade_ws2_state_size(void)
{
   return rcade_size;
}

bool rcade_ws2_save(uint8_t *d, size_t n)
{
   return rcade_ms_save(d, n);
}

bool rcade_ws2_load(const uint8_t *d, size_t n)
{
   StateMem st;
   uint32_t used = d[20] | (d[21] << 8) | (d[22] << 16) | ((uint32_t) d[23] << 24);
   st.data = (uint8_t *) d;
   st.loc = 0;
   st.len = (used >= 32 && used <= n) ? used : n;
   st.malloced = 0;
   st.initial_malloc = 0;
   return MDFNSS_LoadSM(&st, 0, 0) != 0;
}

uint8_t *rcade_ws2_sram(size_t *n)
{
   *n = eeprom_size ? eeprom_size : SRAMSize;
   return eeprom_size ? (uint8_t *) wsEEPROM : wsSRAM;
}
