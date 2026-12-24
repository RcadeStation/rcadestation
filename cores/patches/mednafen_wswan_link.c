/* ---- RcadeStation: link cable (cores/patches/mednafen_wswan.py) ----------
 * Two WonderSwans: this file's machine (the emulator under its own names)
 * and a second one built from the same sources under other names
 * (rcade_ws2/, driven through rcade_ws2_*). They take turns a scanline at a
 * time and talk through rcade_wscable (mednafen/wswan/wswan-memory.c). */
#include <stdio.h>

#define RCADE_LINK_W 224
#define RCADE_LINK_H 144
#define RCADE_LINK_PITCH 256
#define RCADE_LINK_TRAILER 4096
/* Two WonderSwans booted together are exact twins: they send the same bytes
 * at the same moments, and a game that chooses who leads by who answers
 * first never chooses (Puyo Puyo Tsuu kept both in its menu, the two-player
 * mode never lit). Real ones are never switched on at the same instant:
 * the first one gets a head start (lines; odd, so its bytes don't line up
 * with the other's either), as the Lynx cable does (handy.py). */
#define RCADE_HEAD_START 3001

rcade_wscable_t rcade_wscable;
int rcade_ws_unplugged = 0;

extern int rcade_ws2_boot(const uint8_t *rom, size_t size, int depth, uint32 mono_start, uint32 mono_end, uint32 rate, uint64 clock);
extern uint64 rcade_ws_clock;   /* (mednafen/wswan/rtc.c) */
extern void rcade_ws2_reset(void);
extern void rcade_ws2_frame_start(uint16 pad);
extern int rcade_ws2_line(int skip);
extern int32 rcade_ws2_sound(int16_t **buf, int32 *size);
extern void rcade_ws2_sound_rate(uint32 rate);
extern const uint16_t *rcade_ws2_picture(void);
extern size_t rcade_ws2_state_size(void);
extern bool rcade_ws2_save(uint8_t *d, size_t n);
extern bool rcade_ws2_load(const uint8_t *d, size_t n);
extern uint8_t *rcade_ws2_sram(size_t *n);

/* Set by the page at any time; never part of a state, so each player has their own. */
struct RcadeLinkControl
{
   int32_t view;       /* 0, 1: that machine's screen; 2: both, side by side */
   int32_t sound;      /* bit 0: machine 1, bit 1: machine 2 */
   int32_t unplugged;  /* the other player is gone */
};
static struct RcadeLinkControl rcade_link_ctl;
static int32_t rcade_link_geom[3] = { RCADE_LINK_W, RCADE_LINK_H, RCADE_LINK_PITCH };   /* 0x211: picture size, row length */
static int rcade_link_shown = -1;
static size_t rcade_part[2];        /* each machine's part of a state */
static size_t rcade_sram_n[2];      /* each machine's save memory (cartridge EEPROM or SRAM) */
static uint8_t *rcade_rom2;
static uint16_t rcade_pic[2][RCADE_LINK_PITCH * RCADE_LINK_H];
static int16_t *rcade_snd2;
static int32 rcade_snd2_size;

static void rcade_head_start(void)
{
   int n;
   for (n = 0; n < RCADE_HEAD_START; n++)
   {
      if (wsExecuteLine(surf, true))
      {
         /* a frame's end: its sound out (not heard; the buffers hold one frame) */
         WSwan_SoundFlush(&audio_samples_buf, &audio_samples_buf_size);
         v30mz_timestamp = 0;
      }
      rcade_wscable.now++;
   }
   WSwan_SoundFlush(&audio_samples_buf, &audio_samples_buf_size);
   v30mz_timestamp = 0;
}

static uint8_t *rcade_sram1(size_t *n)
{
   *n = eeprom_size ? eeprom_size : SRAMSize;
   return eeprom_size ? (uint8_t *) wsEEPROM : wsSRAM;
}

static size_t rcade_link_size(void)
{
   return rcade_part[0] + rcade_part[1] + rcade_sram_n[0] + rcade_sram_n[1] + RCADE_LINK_TRAILER;
}

/* this machine's Mednafen state in exactly n bytes (zeros after) */
static bool rcade_ms_save(uint8_t *d, size_t n)
{
   StateMem st;
   bool ok;
   st.data = (uint8_t *) malloc(n);
   st.loc = 0;
   st.len = 0;
   st.malloced = n;
   st.initial_malloc = 0;
   if (!st.data)
      return false;
   ok = MDFNSS_SaveSM(&st, 0, 0, NULL, NULL, NULL) && st.len <= n;
   if (ok)
   {
      memcpy(d, st.data, st.len);
      memset(d + st.len, 0, n - st.len);
   }
   free(st.data);
   return ok;
}

static bool rcade_ms_load(const uint8_t *d, size_t n)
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

/* a state: machine 1, machine 2, their save memories (for the page, linkSave.js), the cable */
static bool rcade_link_save(void *data)
{
   uint8_t *d = (uint8_t *) data;
   size_t n;
   if (!rcade_ms_save(d, rcade_part[0]) || !rcade_ws2_save(d + rcade_part[0], rcade_part[1]))
      return false;
   d += rcade_part[0] + rcade_part[1];
   if (rcade_sram_n[0])
      memcpy(d, rcade_sram1(&n), rcade_sram_n[0]);
   if (rcade_sram_n[1])
      memcpy(d + rcade_sram_n[0], rcade_ws2_sram(&n), rcade_sram_n[1]);
   d += rcade_sram_n[0] + rcade_sram_n[1];
   memset(d, 0, RCADE_LINK_TRAILER);
   memcpy(d, &rcade_wscable, sizeof(rcade_wscable));
   return true;
}

static bool rcade_link_load(const void *data)
{
   const uint8_t *d = (const uint8_t *) data;
   if (!rcade_ms_load(d, rcade_part[0]) || !rcade_ws2_load(d + rcade_part[0], rcade_part[1]))
      return false;
   d += rcade_part[0] + rcade_part[1] + rcade_sram_n[0] + rcade_sram_n[1];
   memcpy(&rcade_wscable, d, sizeof(rcade_wscable));   /* (the saves came back with each machine's state) */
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
         *size = rcade_sram_n[1];
         return rcade_sram_n[1] ? rcade_ws2_sram(size) : NULL;
      case 0x200:
      case 0x201:
         *size = sizeof(rcade_pic[0]);
         return rcade_pic[id & 1];
      case 0x210:
         *size = sizeof(rcade_link_ctl);
         return &rcade_link_ctl;
      case 0x211:
         *size = sizeof(rcade_link_geom);
         return rcade_link_geom;
      case 0x220:
      case 0x221:
         *size = rcade_part[id & 1];
         return NULL;
      case 0x222:
         *size = rcade_part[0] + rcade_part[1];
         return NULL;
      case 0x223:
         *size = rcade_part[0] + rcade_part[1] + rcade_sram_n[0];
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
   g.max_width    = 2 * RCADE_LINK_W;
   g.max_height   = RCADE_LINK_W;   /* (as the core's own: room for an upright picture) */
   g.aspect_ratio = (float) ((14.0 / 9.0) * (rcade_link_shown == 2 ? 2 : 1));
   environ_cb(RETRO_ENVIRONMENT_SET_GEOMETRY, &g);
}

/* /rcade_link line 1: the second machine's game. Not there: an ordinary game. */
static bool rcade_link_boot(void)
{
   char path[1024] = "", line2[64] = "";
   FILE *f = fopen("/rcade_link", "rb");
   long n;
   size_t len;

   if (!f)
      return true;
   if (!fgets(path, sizeof(path), f))
      path[0] = 0;
   if (!fgets(line2, sizeof(line2), f))
      line2[0] = 0;
   fclose(f);
   len = strlen(path);
   while (len && (path[len - 1] == '\n' || path[len - 1] == '\r'))
      path[--len] = 0;

   f = fopen(path, "rb");
   if (!f)
      return false;
   fseek(f, 0, SEEK_END);
   n = ftell(f);
   fseek(f, 0, SEEK_SET);
   free(rcade_rom2);
   rcade_rom2 = (n >= 65536 && n <= 0x1000000) ? (uint8_t *) malloc(n) : NULL;
   if (!rcade_rom2 || fread(rcade_rom2, 1, n, f) != (size_t) n)
   {
      fclose(f);
      return false;
   }
   fclose(f);

   /* both clocks from the page's start time (line 2, unix seconds), the same in every browser */
   rcade_ws_clock = (uint64) strtoull(line2, NULL, 10);
   if (rcade_ws_clock)
      WSwan_RTCReset();
   if (!rcade_ws2_boot(rcade_rom2, (size_t) n, RETRO_PIX_DEPTH, mono_pal_start, mono_pal_end, RETRO_SAMPLE_RATE, rcade_ws_clock))
   {
      if (log_cb) log_cb(RETRO_LOG_ERROR, "[rcade] link cable: the second game didn't start\n");
      return false;
   }
   rcade_part[0] = retro_serialize_size() + 1024;   /* (before rcade_link: this machine's own, and a little room) */
   rcade_part[1] = rcade_ws2_state_size();
   rcade_sram1(&rcade_sram_n[0]);
   rcade_ws2_sram(&rcade_sram_n[1]);
   if (!rcade_snd2)
   {
      rcade_snd2_size = 0x4000;
      rcade_snd2 = (int16_t *) malloc(rcade_snd2_size * sizeof(int16_t));
   }

   rcade_link = 1;
   rcade_ws_side = 0;
   memset(&rcade_wscable, 0, sizeof(rcade_wscable));
   rcade_wscable.on = 1;

   rcade_head_start();

   rcade_link_ctl.view = 0;
   rcade_link_ctl.sound = 1;
   rcade_link_ctl.unplugged = 0;
   rcade_link_shown = -1;
   return true;
}

static void rcade_link_reset(void)
{
   rcade_ws2_reset();
   memset(&rcade_wscable, 0, sizeof(rcade_wscable));
   rcade_wscable.on = 1;
   rcade_head_start();
}

/* the second player's pad, laid out as update_input() lays out the first's */
static uint16 rcade_link_pad(unsigned port)
{
   static const unsigned map[2][11] = {
      { RETRO_DEVICE_ID_JOYPAD_UP, RETRO_DEVICE_ID_JOYPAD_RIGHT, RETRO_DEVICE_ID_JOYPAD_DOWN, RETRO_DEVICE_ID_JOYPAD_LEFT,
        RETRO_DEVICE_ID_JOYPAD_R2, RETRO_DEVICE_ID_JOYPAD_R, RETRO_DEVICE_ID_JOYPAD_L2, RETRO_DEVICE_ID_JOYPAD_L,
        RETRO_DEVICE_ID_JOYPAD_START, RETRO_DEVICE_ID_JOYPAD_A, RETRO_DEVICE_ID_JOYPAD_B },
      { RETRO_DEVICE_ID_JOYPAD_Y, RETRO_DEVICE_ID_JOYPAD_X, RETRO_DEVICE_ID_JOYPAD_A, RETRO_DEVICE_ID_JOYPAD_B,
        RETRO_DEVICE_ID_JOYPAD_LEFT, RETRO_DEVICE_ID_JOYPAD_UP, RETRO_DEVICE_ID_JOYPAD_RIGHT, RETRO_DEVICE_ID_JOYPAD_DOWN,
        RETRO_DEVICE_ID_JOYPAD_START, RETRO_DEVICE_ID_JOYPAD_L, RETRO_DEVICE_ID_JOYPAD_R } };
   int joymap = (rotate_joymap == 2) ? rotate_tall : (rotate_joymap ? 1 : 0);
   uint16 pad = 0;
   unsigned i;
   for (i = 0; i < 11; i++)
      if (input_state_cb(port, RETRO_DEVICE_JOYPAD, 0, map[joymap][i]))
         pad |= 1 << i;
   return pad;
}

/* one frame of both machines, a scanline each in turn (Emulate(): machine 1's
   buttons are already in) */
static void rcade_link_lines(MDFN_Surface *s, int skip)
{
   int run1 = 1, run2 = 1;
   rcade_ws_unplugged = rcade_link_ctl.unplugged;
   rcade_ws2_frame_start(rcade_link_pad(1));
   while (run1 || run2)
   {
      if (run1)
         run1 = !wsExecuteLine(s, skip);
      if (run2)
         run2 = !rcade_ws2_line(skip);
      rcade_wscable.now++;
   }
}

/* machine 1's sound in buf (n frames): the one this player hears, or both at half volume each */
static int32 rcade_link_mix(int16_t *buf, int32 n1)
{
   int32 n2 = rcade_ws2_sound(&rcade_snd2, &rcade_snd2_size), k;
   int which = rcade_link_ctl.sound & 3;
   if (n2 < n1 && which != 1)
      n1 = n2;
   for (k = 0; k < 2 * n1; k++)
   {
      if (which == 3)
         buf[k] = (int16_t) (((int) buf[k] + rcade_snd2[k]) / 2);
      else if (which == 2)
         buf[k] = rcade_snd2[k];
      else if (which == 0)
         buf[k] = 0;
   }
   return n1;
}

static void rcade_link_video(int skip)
{
   static uint16_t both[2 * RCADE_LINK_W * RCADE_LINK_H];
   const uint16_t *p2 = rcade_ws2_picture();
   int y;
   if (rcade_link_ctl.view != rcade_link_shown)
      rcade_link_geometry();
   if (skip)
   {
      video_cb(NULL, rcade_link_shown == 2 ? 2 * RCADE_LINK_W : RCADE_LINK_W, RCADE_LINK_H, RCADE_LINK_PITCH * 2);
      return;
   }
   for (y = 0; y < RCADE_LINK_H; y++)
   {
      memcpy(rcade_pic[0] + y * RCADE_LINK_PITCH, (uint16_t *) surf->pixels + y * FB_WIDTH, RCADE_LINK_W * 2);
      memcpy(rcade_pic[1] + y * RCADE_LINK_PITCH, p2 + y * FB_WIDTH, RCADE_LINK_W * 2);
   }
   if (rcade_link_shown == 2)
   {
      for (y = 0; y < RCADE_LINK_H; y++)
      {
         memcpy(both + y * 2 * RCADE_LINK_W, rcade_pic[0] + y * RCADE_LINK_PITCH, RCADE_LINK_W * 2);
         memcpy(both + y * 2 * RCADE_LINK_W + RCADE_LINK_W, rcade_pic[1] + y * RCADE_LINK_PITCH, RCADE_LINK_W * 2);
      }
      video_cb(both, 2 * RCADE_LINK_W, RCADE_LINK_H, 2 * RCADE_LINK_W * 2);
   }
   else
      video_cb(rcade_pic[rcade_link_shown & 1], RCADE_LINK_W, RCADE_LINK_H, RCADE_LINK_PITCH * 2);
}
