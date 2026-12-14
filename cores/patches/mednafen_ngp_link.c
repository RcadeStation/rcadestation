/* ---- RcadeStation: link cable (cores/patches/mednafen_ngp.py) ------------
 * Two Neo Geo Pockets: this file's machine (the emulator under its own names)
 * and a second one built from the same sources under other names
 * (rcade_ngp2/, driven through rcade_ngp2_*). They take turns a scanline at a
 * time and talk through rcade_ngpcable (mednafen/ngp/system.c). */

#define RCADE_LINK_W 160
#define RCADE_LINK_H 152
#define RCADE_LINK_TRAILER 4096

rcade_ngpcable_t rcade_ngpcable;
int rcade_ngp_unplugged = 0;

extern int rcade_ngp2_boot(const uint8_t *rom, size_t size, int depth, int language, int rtc_sync, uint64 rtc_base);
extern void rcade_ngp2_reset(void);
extern void rcade_ngp2_frame_start(uint8 pad);
extern int rcade_ngp2_line(void);
extern int rcade_ngp2_sound(int16_t *buf, int max_frames);
extern const uint16_t *rcade_ngp2_picture(void);
extern size_t rcade_ngp2_state_size(void);
extern bool rcade_ngp2_save(uint8_t *d, size_t n);
extern bool rcade_ngp2_load(const uint8_t *d, size_t n);
extern uint8_t *rcade_ngp2_sram(void);
extern void rcade_ngp2_saves(int apply);   /* 1: the save memory into the cartridge (a reset); 0: keep it up to date */
extern int rcade_ngp_side;
extern int rcade_line_end;
extern uint32_t setting_ngp_language;

/* Set by the page at any time; never part of a state, so each player has their own. */
struct RcadeLinkControl
{
   int32_t view;       /* 0, 1: that machine's screen; 2: both, side by side */
   int32_t sound;      /* bit 0: machine 1, bit 1: machine 2 */
   int32_t unplugged;  /* the other player is gone */
};
static struct RcadeLinkControl rcade_link_ctl;
static int rcade_link_shown = -1;
static size_t rcade_part[2];        /* each machine's part of a state */
static uint8_t *rcade_rom2;
static uint16_t rcade_pic[2][256 * RCADE_LINK_H];
static int16_t rcade_sound[2][0x4000];

static size_t rcade_link_size(void)
{
   return rcade_part[0] + rcade_part[1] + 2 * RCADE_SAVE_SIZE + RCADE_LINK_TRAILER;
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
   MDFNSS_LoadSM(&st, 0, 0);
   return true;
}

static bool rcade_link_save(void *data)
{
   uint8_t *d = (uint8_t *) data;
   if (!rcade_ms_save(d, rcade_part[0]) || !rcade_ngp2_save(d + rcade_part[0], rcade_part[1]))
      return false;
   d += rcade_part[0] + rcade_part[1];
   memcpy(d, rcade_save, RCADE_SAVE_SIZE);
   memcpy(d + RCADE_SAVE_SIZE, rcade_ngp2_sram(), RCADE_SAVE_SIZE);
   memset(d + 2 * RCADE_SAVE_SIZE, 0, RCADE_LINK_TRAILER);
   memcpy(d + 2 * RCADE_SAVE_SIZE, &rcade_ngpcable, sizeof(rcade_ngpcable));
   return true;
}

static bool rcade_link_load(const void *data)
{
   const uint8_t *d = (const uint8_t *) data;
   if (!rcade_ms_load(d, rcade_part[0]) || !rcade_ngp2_load(d + rcade_part[0], rcade_part[1]))
      return false;
   d += rcade_part[0] + rcade_part[1];
   memcpy(&rcade_ngpcable, d + 2 * RCADE_SAVE_SIZE, sizeof(rcade_ngpcable));
   /* each machine's save memory from the flash its state brought (the copies above are for the page) */
   rcade_save_pending = 0;
   rcade_save_make();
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
         *size = RCADE_SAVE_SIZE;
         return rcade_ngp2_sram();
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
         *size = rcade_part[0] + rcade_part[1] + RCADE_SAVE_SIZE;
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
   g.max_height   = RCADE_LINK_H;
   g.aspect_ratio = (float) (MEDNAFEN_CORE_GEOMETRY_ASPECT_RATIO * (rcade_link_shown == 2 ? 2 : 1));
   environ_cb(RETRO_ENVIRONMENT_SET_GEOMETRY, &g);
}

/* /rcade_link line 1: the second machine's game. Not there: an ordinary game. */
static bool rcade_link_boot(void)
{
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

   if (!rcade_ngp2_boot(rcade_rom2, (size_t) n, RETRO_PIX_DEPTH, (int) setting_ngp_language, rcade_rtc_sync, rcade_rtc_base))
   {
      if (log_cb) log_cb(RETRO_LOG_ERROR, "[rcade] link cable: the second game didn't start\n");
      return false;
   }
   rcade_link = 1;
   rcade_ngp_side = 0;
   memset(&rcade_ngpcable, 0, sizeof(rcade_ngpcable));
   rcade_ngpcable.on = 1;

   rcade_part[0] = rcade_state_size;   /* (one size for the whole game, room for the save) */
   rcade_part[1] = rcade_ngp2_state_size();

   rcade_link_ctl.view = 0;
   rcade_link_ctl.sound = 1;
   rcade_link_ctl.unplugged = 0;
   rcade_link_shown = -1;
   return true;
}

static void rcade_link_reset(void)
{
   rcade_ngp2_reset();
   memset(&rcade_ngpcable, 0, sizeof(rcade_ngpcable));
   rcade_ngpcable.on = 1;
}

static uint8 rcade_link_pad(unsigned port)
{
   static const unsigned map[] = {
      RETRO_DEVICE_ID_JOYPAD_UP, RETRO_DEVICE_ID_JOYPAD_DOWN, RETRO_DEVICE_ID_JOYPAD_LEFT,
      RETRO_DEVICE_ID_JOYPAD_RIGHT, RETRO_DEVICE_ID_JOYPAD_B, RETRO_DEVICE_ID_JOYPAD_A,
      RETRO_DEVICE_ID_JOYPAD_START };
   uint8 pad = 0;
   unsigned i;
   for (i = 0; i < sizeof(map) / sizeof(*map); i++)
      if (input_state_cb(port, RETRO_DEVICE_JOYPAD, 0, map[i]))
         pad |= 1 << i;
   return pad;
}

/* this machine, up to the end of its next scanline: 1 when that ends its frame */
static int rcade_line(void)
{
   int done = 0;
   rcade_line_end = 0;
   do
   {
      int32 t = (uint8) TLCS900h_interpret();
      done |= updateTimers(surf, t);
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

static void rcade_link_run(void)
{
   static uint16_t both[2 * RCADE_LINK_W * RCADE_LINK_H];
   int run1 = 1, run2 = 1, n1, n2, which, k, y;
   bool updated = false;

   environ_cb(RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE, &updated);   /* a link game keeps the options it started with */

   /* (input_poll_cb and machine 1's pad: retro_run) */
   rcade_ngp_unplugged = rcade_link_ctl.unplugged;
   rcade_ngp2_saves(0);
   storeB(0x6F82, input_buf);
   ngpc_soundTS = 0;
   rcade_ngp2_frame_start(rcade_link_pad(1));

   /* a scanline each, in turn */
   while (run1 || run2)
   {
      if (run1)
      {
         run1 = !rcade_line();
         rcade_ngpcable.now[0]++;
      }
      if (run2)
      {
         run2 = !rcade_ngp2_line();
         rcade_ngpcable.now[1]++;
      }
   }

   /* pictures */
   for (y = 0; y < RCADE_LINK_H; y++)
   {
      memcpy(rcade_pic[0] + y * 256, surf->pixels + y * FB_WIDTH, RCADE_LINK_W * 2);
      memcpy(rcade_pic[1] + y * 256, rcade_ngp2_picture() + y * FB_WIDTH, RCADE_LINK_W * 2);
   }
   if (rcade_link_ctl.view != rcade_link_shown)
      rcade_link_geometry();
   if (rcade_link_shown == 2)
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
   n1 = MDFNNGPCSOUND_Flush(rcade_sound[0], 0x2000);
   n2 = rcade_ngp2_sound(rcade_sound[1], 0x2000);
   which = rcade_link_ctl.sound & 3;
   if (n2 < n1 && which != 1)
      n1 = n2;
   for (k = 0; k < 2 * n1; k++)
   {
      if (which == 3)
         rcade_sound[0][k] = (int16_t) (((int) rcade_sound[0][k] + rcade_sound[1][k]) / 2);
      else if (which == 2)
         rcade_sound[0][k] = rcade_sound[1][k];
      else if (which == 0)
         rcade_sound[0][k] = 0;
   }
   for (k = 0; k < n1; )
      k += audio_batch_cb(rcade_sound[0] + k * 2, n1 - k);

   if (rcade_flash_dirty)
      rcade_save_make();
   rcade_ngp2_saves(0);
}
