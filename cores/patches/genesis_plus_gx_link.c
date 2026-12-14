/* ---- RcadeStation: link cable (cores/patches/genesis_plus_gx.py) ---------
 * Two Game Gears: this file's machine (the emulator under its own names) and a
 * second one built from the same sources under other names (libretro/rcade_gg2,
 * driven through rcade_gg2_*). They take turns a scanline at a time and talk
 * through rcade_ggcable (core/io_ctrl.c). */
#include <stdio.h>

rcade_ggcable_t rcade_ggcable;

extern int rcade_gg2_boot(const uint8_t *rom, size_t size, const void *cfg, size_t cfg_size, int rate);
extern void rcade_gg2_reset(void);
extern void rcade_gg2_set_pad(unsigned int pad);
extern int rcade_gg2_step(int do_skip);
extern int rcade_gg2_audio(int16 *buffer);
extern const uint8_t *rcade_gg2_picture(void);
extern int rcade_gg2_save(uint8_t *d, int fast);
extern int rcade_gg2_load(const uint8_t *d, int fast);
extern uint8_t *rcade_gg2_sram(void);

#define RCADE_LINK_W 160
#define RCADE_LINK_H 144
#define RCADE_LINK_TRAILER 256
#define RCADE_LINK_SLACK 1024       /* room in each machine's part of a state */

/* Set by the page at any time; never part of a state, so each player has their own. */
struct RcadeLinkControl
{
   int32_t view;       /* 0, 1: that machine's screen; 2: both, side by side */
   int32_t sound;      /* bit 0: machine 1, bit 1: machine 2 */
   int32_t unplugged;  /* the other player is gone */
};
static struct RcadeLinkControl rcade_link_ctl;
static int rcade_link_shown = 0;
static size_t rcade_part[2];        /* each machine's part of a state */
static uint8_t *rcade_rom2;
static uint16_t rcade_pic[2][256 * RCADE_LINK_H];
static int16 rcade_sound2[3068];

static size_t rcade_link_size(void)
{
   return rcade_part[0] + rcade_part[1] + 2 * RCADE_LINK_SAVE + RCADE_LINK_TRAILER;
}

static bool rcade_link_save(void *data)
{
   uint8_t *d = (uint8_t *) data;
   memset(d, 0, rcade_link_size());
   if ((size_t) state_save(d) > rcade_part[0])
      return false;
   if (fast_savestates)
      save_sound_buffer();
   if ((size_t) rcade_gg2_save(d + rcade_part[0], fast_savestates) > rcade_part[1])
      return false;
   d += rcade_part[0] + rcade_part[1];
   memcpy(d, sram.sram, RCADE_LINK_SAVE);
   memcpy(d + RCADE_LINK_SAVE, rcade_gg2_sram(), RCADE_LINK_SAVE);
   memcpy(d + 2 * RCADE_LINK_SAVE, &rcade_ggcable, sizeof(rcade_ggcable));
   return true;
}

static bool rcade_link_load(const void *data)
{
   const uint8_t *d = (const uint8_t *) data;
   if (!state_load((uint8_t *) d))
      return false;
   if (fast_savestates)
      restore_sound_buffer();
   if (!rcade_gg2_load(d + rcade_part[0], fast_savestates))
      return false;
   rcade_frame_at = 0;
   d += rcade_part[0] + rcade_part[1];
   memcpy(sram.sram, d, RCADE_LINK_SAVE);
   memcpy(rcade_gg2_sram(), d + RCADE_LINK_SAVE, RCADE_LINK_SAVE);
   memcpy(&rcade_ggcable, d + 2 * RCADE_LINK_SAVE, sizeof(rcade_ggcable));
   return true;
}

static void *rcade_link_memory(unsigned id, size_t *size)
{
   *size = 0;
   if (!rcade_link)
      return NULL;
   switch (id)
   {
      case 0x100:
         *size = RCADE_LINK_SAVE;
         return rcade_gg2_sram();
      case 0x200:
      case 0x201:
         *size = sizeof(rcade_pic[0]);
         return rcade_pic[id & 1];
      case 0x210:
         *size = sizeof(rcade_link_ctl);
         return &rcade_link_ctl;
      case 0x220:
      case 0x221:
         *size = rcade_part[id & 1];
         return NULL;
      case 0x222:
         *size = rcade_part[0] + rcade_part[1];
         return NULL;
      case 0x223:
         *size = rcade_part[0] + rcade_part[1] + RCADE_LINK_SAVE;
         return NULL;
   }
   return NULL;
}

static void rcade_link_geometry(void)
{
   struct retro_game_geometry g;
   rcade_link_shown = rcade_link_ctl.view;
   g.base_width   = rcade_link_shown == 2 ? 2 * RCADE_LINK_W : RCADE_LINK_W;
   g.base_height  = RCADE_LINK_H;
   g.max_width    = 720;
   g.max_height   = 576;
   g.aspect_ratio = (float) (vaspect_ratio * (rcade_link_shown == 2 ? 2 : 1));
   environ_cb(RETRO_ENVIRONMENT_SET_GEOMETRY, &g);
}

/* /rcade_link line 1: the second machine's game. Not there: an ordinary game. */
static bool rcade_link_boot(void)
{
   static uint8_t probe[STATE_SIZE];
   char path[1024] = "";
   FILE *f = fopen("/rcade_link", "rb");
   long n;
   size_t len;

   if (!f)
      return true;
   if (!fgets(path, sizeof(path), f))
      path[0] = 0;
   fclose(f);
   len = strlen(path);
   while (len && (path[len - 1] == '\n' || path[len - 1] == '\r'))
      path[--len] = 0;
   if (system_hw != SYSTEM_GG)
   {
      if (log_cb) log_cb(RETRO_LOG_ERROR, "[rcade] link cable: not a Game Gear game\n");
      return false;
   }

   f = fopen(path, "rb");
   if (!f)
      return false;
   fseek(f, 0, SEEK_END);
   n = ftell(f);
   fseek(f, 0, SEEK_SET);
   free(rcade_rom2);
   rcade_rom2 = (n > 0 && n <= 0x400000) ? (uint8_t *) malloc(n) : NULL;
   if (!rcade_rom2 || fread(rcade_rom2, 1, n, f) != (size_t) n)
   {
      fclose(f);
      return false;
   }
   fclose(f);

   /* both machines the same way, whatever the player picked */
   config.overscan = 0;
   config.gg_extra = 0;
   config.ntsc = 0;
   config.render = 0;
   config.overclock = 100;
#ifdef HAVE_OVERCLOCK
   update_overclock();
#endif
   update_viewport();

   if (!rcade_gg2_boot(rcade_rom2, (size_t) n, &config, sizeof(config), snd.sample_rate))
   {
      if (log_cb) log_cb(RETRO_LOG_ERROR, "[rcade] link cable: the second game isn't a Game Gear game\n");
      return false;
   }
   rcade_link = 1;
   rcade_gg_side = 0;
   rcade_line_yield = 1;
   rcade_frame_at = 0;
   memset(&rcade_ggcable, 0, sizeof(rcade_ggcable));
   rcade_ggcable.on = 1;
   memset(sram.sram, 0xFF, sizeof(sram.sram));
   memset(rcade_gg2_sram(), 0xFF, RCADE_LINK_SAVE);

   /* each machine's part of a state: its own size (fixed for a game), with room to spare */
   rcade_part[0] = state_save(probe) + RCADE_LINK_SLACK;
   rcade_part[1] = rcade_gg2_save(probe, 0) + RCADE_LINK_SLACK;

   rcade_link_ctl.view = 0;
   rcade_link_ctl.sound = 1;
   rcade_link_ctl.unplugged = 0;
   rcade_link_shown = -1;
   return true;
}

static void rcade_link_reset(void)
{
   rcade_gg2_reset();
   rcade_frame_at = 0;
   memset(&rcade_ggcable, 0, sizeof(rcade_ggcable));
   rcade_ggcable.on = 1;
}

static unsigned int rcade_link_pad(unsigned port)
{
   static const struct { unsigned id, bit; } map[] = {
      { RETRO_DEVICE_ID_JOYPAD_B, INPUT_B }, { RETRO_DEVICE_ID_JOYPAD_A, INPUT_C },
      { RETRO_DEVICE_ID_JOYPAD_START, INPUT_START }, { RETRO_DEVICE_ID_JOYPAD_UP, INPUT_UP },
      { RETRO_DEVICE_ID_JOYPAD_DOWN, INPUT_DOWN }, { RETRO_DEVICE_ID_JOYPAD_LEFT, INPUT_LEFT },
      { RETRO_DEVICE_ID_JOYPAD_RIGHT, INPUT_RIGHT } };
   unsigned int pad = 0, i;
   for (i = 0; i < sizeof(map) / sizeof(*map); i++)
      if (input_state_cb(port, RETRO_DEVICE_JOYPAD, 0, map[i].id))
         pad |= map[i].bit;
   return pad;
}

static void rcade_link_run(void)
{
   static uint16_t both[2 * RCADE_LINK_W * RCADE_LINK_H];
   int do_skip = 0, run1 = 1, run2 = 1, result = -1, n1, n2, which, k, y;
   bool updated = false;

   environ_cb(RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE, &updated);   /* a link game keeps the options it started with */
   if (environ_cb(RETRO_ENVIRONMENT_GET_AUDIO_VIDEO_ENABLE, &result))
      do_skip = !(result & 1);

   input_poll_cb();
   rcade_gg2_set_pad(rcade_link_pad(1));    /* (machine 1 reads player 1's pad itself, osd_input_update) */

   /* a scanline each, in turn */
   while (run1 || run2)
   {
      if (run1)
      {
         rcade_gg_line_start();
         system_frame_sms(do_skip);
         run1 = rcade_frame_at != 0;
      }
      if (run2)
         run2 = rcade_gg2_step(do_skip) != 0;
   }
   rcade_ggcable.base += (long long) lines_per_frame * MCYCLES_PER_LINE;

   /* pictures */
   if (!do_skip)
   {
      const uint16_t *p1 = (const uint16_t *) bitmap.data, *p2 = (const uint16_t *) rcade_gg2_picture();
      for (y = 0; y < RCADE_LINK_H; y++)
      {
         memcpy(rcade_pic[0] + y * 256, p1 + y * 720, RCADE_LINK_W * 2);
         memcpy(rcade_pic[1] + y * 256, p2 + y * 720, RCADE_LINK_W * 2);
      }
   }
   if (rcade_link_ctl.view != rcade_link_shown)
      rcade_link_geometry();
   if (do_skip)
      video_cb(NULL, rcade_link_shown == 2 ? 2 * RCADE_LINK_W : RCADE_LINK_W, RCADE_LINK_H, 512);
   else if (rcade_link_shown == 2)
   {
      for (y = 0; y < RCADE_LINK_H; y++)
      {
         memcpy(both + y * 2 * RCADE_LINK_W, rcade_pic[0] + y * 256, RCADE_LINK_W * 2);
         memcpy(both + y * 2 * RCADE_LINK_W + RCADE_LINK_W, rcade_pic[1] + y * 256, RCADE_LINK_W * 2);
      }
      video_cb(both, 2 * RCADE_LINK_W, RCADE_LINK_H, 2 * RCADE_LINK_W * 2);
   }
   else
      video_cb(rcade_pic[rcade_link_shown & 1], RCADE_LINK_W, RCADE_LINK_H, 512);

   /* sound: one machine, or both at half volume each */
   n1 = audio_update(soundbuffer);
   n2 = rcade_gg2_audio(rcade_sound2);
   which = rcade_link_ctl.sound & 3;
   if (n2 < n1 && which != 1)
      n1 = n2;
   for (k = 0; k < 2 * n1; k++)
   {
      if (which == 3)
         soundbuffer[k] = (int16) (((int) soundbuffer[k] + rcade_sound2[k]) / 2);
      else if (which == 2)
         soundbuffer[k] = rcade_sound2[k];
      else if (which == 0)
         soundbuffer[k] = 0;
   }
   audio_cb(soundbuffer, n1);
}
