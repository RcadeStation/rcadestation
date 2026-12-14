/* RcadeStation link cable: the second Game Gear (cores/patches/genesis_plus_gx.py).
 *
 * This file and libretro/rcade_gg2/m2_*.c are built with names.h first, which
 * renames every global of the emulator (rcade2_*): together they are a second,
 * complete machine. Here are the few things the emulator expects from its
 * frontend (libretro/libretro.c gives them to the first machine), and the
 * functions the first machine's frontend drives this one with (rcade_gg2_*,
 * names names.h leaves alone). */
#include "names.h"
#include <libretro.h>
#include "shared.h"
#include "md_ntsc.h"
#include "sms_ntsc.h"

/* ---- what the emulator expects from its frontend */
t_config config;
char GG_ROM[256], AR_ROM[256], SK_ROM[256], SK_UPMEM[256], GG_BIOS[256], MD_BIOS[256];
char CD_BIOS_EU[256], CD_BIOS_US[256], CD_BIOS_JP[256], MS_BIOS_US[256], MS_BIOS_EU[256], MS_BIOS_JP[256];
sms_ntsc_t *sms_ntsc = NULL;
md_ntsc_t *md_ntsc = NULL;
uint8_t cart_size = 0;
retro_log_printf_t log_cb = NULL;

extern int8 fast_savestates;     /* (core/state.c; no header has it) */

static const uint8_t *rcade_rom;
static size_t rcade_rom_size;
static uint16 rcade_pad;
static uint16_t rcade_pixels[720 * 576];

#define RCADE_ROM_NAME "rcade-link-2.gg"

/* the second machine's game, given from memory; no BIOS, no add-ons */
int load_archive(char *filename, unsigned char *buffer, int maxsize, char *extension)
{
  size_t n = rcade_rom_size;
  if (strcmp(filename, RCADE_ROM_NAME) || !rcade_rom)
    return 0;
  if (extension)
    strcpy(extension, ".gg");   /* (the last three characters of a file name) */
  if (n > (size_t) maxsize)
    n = maxsize;
  memcpy(buffer, rcade_rom, n);
  return (int) n;
}

void osd_input_update(void)
{
  input.pad[0] = rcade_pad;
}

void ROMCheatUpdate(void)
{
}

/* ---- driven by the first machine's frontend */
int rcade_gg2_boot(const uint8_t *rom, size_t size, const void *cfg, size_t cfg_size, int rate)
{
  char name[] = RCADE_ROM_NAME;
  if (cfg_size != sizeof(config))
    return 0;
  memcpy(&config, cfg, sizeof(config));
  memset(&bitmap, 0, sizeof(bitmap));
  bitmap.width  = 720;
  bitmap.height = 576;
  bitmap.pitch  = 720 * 2;
  bitmap.data   = (uint8_t *) rcade_pixels;
  rcade_rom = rom;
  rcade_rom_size = size;
  system_hw = 0;
  if (load_rom(name) <= 0 || system_hw != SYSTEM_GG)
    return 0;
  audio_init(rate, 0);
  system_init();
  system_reset();
  rcade_gg_side = 1;
  rcade_line_yield = 1;
  rcade_frame_at = 0;
  return 1;
}

void rcade_gg2_reset(void)
{
  gen_reset(0);
  rcade_frame_at = 0;
}

void rcade_gg2_set_pad(unsigned int pad)
{
  rcade_pad = pad;
}

/* one line of the frame; 0 once the frame is done */
int rcade_gg2_step(int do_skip)
{
  rcade_gg_line_start();
  system_frame_sms(do_skip);
  return rcade_frame_at;
}

int rcade_gg2_audio(int16 *buffer)
{
  return audio_update(buffer);
}

const uint8_t *rcade_gg2_picture(void)
{
  return bitmap.data;
}

int rcade_gg2_save(uint8_t *d, int fast)
{
  int n;
  fast_savestates = fast;
  n = state_save(d);
  if (fast)
    save_sound_buffer();
  return n;
}

int rcade_gg2_load(const uint8_t *d, int fast)
{
  int n;
  fast_savestates = fast;
  n = state_load((uint8_t *) d);
  if (fast)
    restore_sound_buffer();
  rcade_frame_at = 0;
  return n;
}

uint8_t *rcade_gg2_sram(void)
{
  return sram.sram;
}
