#!/usr/bin/env python3
"""Exact save states for Handy, the Atari Lynx core (RcadeStation rollback netplay).

Handy's states leave out values the running game can see:

- Mikie's display line counter, line DMA counter and DMA address. The line
  counter drives the IODAT rest signal the CPU reads, so after a rollback a
  re-run read a different value from the one the other player's machine read.
- Mikie's place in the picture it is drawing (a pointer, kept as an offset):
  after a load it went on from where the undone frames left it, drawing lines
  in the wrong place and, a few frames on, past the end of the buffer.
- Mikie's audio attenuation and pan registers, and the UART receive queue.
- Suzy's math unit sign flags (signed multiplies give a different result).

In rollback netplay (and only there) the picture being drawn is kept too:
Mikie draws the first lines of the next frame before a frame ends, so after
a rollback the re-run frame showed lines of the frames that were undone.

They are written after everything else, behind a tag ("RCX1"), so states
saved before this patch still load (the extra values just keep their current
values), and a state from this core is the old one with a tail.

Usage: python3 handy.py /path/to/libretro-handy
"""
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "lynx"
TAG = "RcadeStation: netplay-exact"


def edit(rel, old, new):
    p = root / rel
    s = p.read_text()
    if new in s:
        return
    if s.count(old) != 1:
        sys.exit(f"patch point not found once in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


RW = """      /* {tag} */
      template <class F> bool RcadeState(LSS_FILE *fp, F io)
      {{
{body}
         return 1;
      }}
"""

mikie = [("mLynxLine", "sizeof(ULONG)", 1), ("mLynxLineDMACounter", "sizeof(ULONG)", 1),
         ("mLynxAddr", "sizeof(ULONG)", 1), ("mAUDIO_ATTEN", "sizeof(UBYTE)", 4), ("&mPAN", "sizeof(ULONG)", 1),
         ("mUART_Rx_input_queue", "sizeof(int)", "UART_MAX_RX_QUEUE"), ("&mUART_Rx_input_ptr", "sizeof(unsigned int)", 1),
         ("&mUART_Rx_output_ptr", "sizeof(unsigned int)", 1), ("&mUART_Rx_waiting", "sizeof(int)", 1),
         ("&mUART_Rx_framing_error", "sizeof(int)", 1), ("&mUART_Rx_overun_error", "sizeof(int)", 1)]
susie = [("&mMATHAB_sign", "sizeof(int)", 1), ("&mMATHCD_sign", "sizeof(int)", 1), ("&mMATHEFGH_sign", "sizeof(int)", 1)]

# PaintSprites kept ten working values in function statics: shared by the two
# Lynxes of a link, and not in states, though some carry over from one sprite
# (or quadrant) to the next. A Lynx's own members now, in its state (RCX1).
PS_VARS = [("pixel_height", "int"), ("pixel_width", "int"), ("pixel", "int"), ("hoff", "int"), ("voff", "int"),
           ("hloop", "int"), ("vloop", "int"), ("onscreen", "int"), ("vquadoff", "int"), ("hquadoff", "int")]
edit("susie.cpp", """            static int pixel_height=0;
            static int pixel_width=0;
            static int pixel=0;
            static int hoff=0,voff=0;
            static int hloop=0,vloop=0;
            static bool onscreen=0;
            static int vquadoff=0;
            static int hquadoff=0;
""", "".join(f"#define {n} mRcPS_{n}\t/* {TAG}: was a static */\n" for n, _ in PS_VARS))
edit("susie.h", "      bool\tContextLoad(LSS_FILE *fp);\n",
     "      bool\tContextLoad(LSS_FILE *fp);\n" + "".join(f"      int mRcPS_{n};\n" for n, _ in PS_VARS))
susie2 = [(f"&mRcPS_{n}", "sizeof(int)", 1) for n, _ in PS_VARS]   # RCX2: older states end before them


def body(fields):
    return "\n".join(f"         if(!io({name if name.startswith('&') or n != 1 else '&' + name}, {size}, {n}, fp)) return 0;"
                     for name, size, n in fields)


DRAW = """
         int32_t at = mpDisplayCurrent && mpDisplayBits ? (int32_t)(mpDisplayCurrent - mpDisplayBits) : -1;
         if(!io(&at, sizeof(int32_t), 1, fp)) return 0;
         mpDisplayCurrent = at >= 0 && mpDisplayBits ? mpDisplayBits + at : NULL;"""
edit("mikie.h", "      bool\tContextLoad(LSS_FILE *fp);\n",
     "      bool\tContextLoad(LSS_FILE *fp);\n" + RW.format(tag=TAG, body=body(mikie) + DRAW))
edit("susie.h", "      bool\tContextLoad(LSS_FILE *fp);\n",
     "      bool\tContextLoad(LSS_FILE *fp);\n" + RW.format(tag=TAG, body=body(susie)))
edit("susie.h", "      template <class F> bool RcadeState(LSS_FILE *fp, F io)\n",
     RW.format(tag=TAG, body=body(susie2)).replace("RcadeState(", "RcadeState2(") + "      template <class F> bool RcadeState(LSS_FILE *fp, F io)\n")

# The CPU keeps its flags as separate ints that hold the bit's value (mZ = 2,
# mN = 0x80...) or 1, depending on the instruction that set them; a state packs
# them into the status byte and unpacks them as bits, so a loaded CPU was not
# the same as the one saved, and neither were the last opcode and operand.
# Seen as a picture drawn differently after a rewind in Warbirds over the link
# cable. They follow RCX1 behind their own tag (RCX2).
cpu = [("&mOpcode", "sizeof(int)", 1), ("&mOperand", "sizeof(int)", 1), ("&mN", "sizeof(int)", 1),
       ("&mV", "sizeof(int)", 1), ("&mB", "sizeof(int)", 1), ("&mD", "sizeof(int)", 1), ("&mI", "sizeof(int)", 1),
       ("&mZ", "sizeof(int)", 1), ("&mC", "sizeof(int)", 1)]
edit("c65c02.h", "      inline void Update(void)\n", RW.format(tag=TAG, body=body(cpu)) + "\n      inline void Update(void)\n")

edit("system.cpp", "   if(!mEEPROM->ContextSave(fp)) status=0;\n",
     "   if(!mEEPROM->ContextSave(fp)) status=0;\n"
     f"   /* {TAG}: what the parts above leave out */\n"
     "   if(!lss_printf(fp, \"RCX1\")) status=0;\n"
     "   if(!mMikie->RcadeState(fp, [](void *p, int s, int n, LSS_FILE *f) { return lss_write(p, s, n, f); })) status=0;\n"
     "   if(!mSusie->RcadeState(fp, [](void *p, int s, int n, LSS_FILE *f) { return lss_write(p, s, n, f); })) status=0;\n"
     "   if(!lss_printf(fp, \"RCX2\")) status=0;\n"
     "   if(!mCpu->RcadeState(fp, [](void *p, int s, int n, LSS_FILE *f) { return lss_write(p, s, n, f); })) status=0;\n"
     "   if(!mSusie->RcadeState2(fp, [](void *p, int s, int n, LSS_FILE *f) { return lss_write(p, s, n, f); })) status=0;\n")

edit("system.cpp", "      if(!mEEPROM->ContextLoad(fp)) status=0;\n",
     "      if(!mEEPROM->ContextLoad(fp)) status=0;\n"
     f"      /* {TAG}: the tail, when the state has one */\n"
     "      if(status && fp->index + 4 <= fp->index_limit && !memcmp(fp->memptr + fp->index, \"RCX1\", 4)) {\n"
     "         fp->index += 4;\n"
     "         if(!mMikie->RcadeState(fp, [](void *p, int s, int n, LSS_FILE *f) { return lss_read(p, s, n, f); })) status=0;\n"
     "         if(!mSusie->RcadeState(fp, [](void *p, int s, int n, LSS_FILE *f) { return lss_read(p, s, n, f); })) status=0;\n"
     "         if(status && fp->index + 4 <= fp->index_limit && !memcmp(fp->memptr + fp->index, \"RCX2\", 4)) {\n"
     "            fp->index += 4;\n"
     "            if(!mCpu->RcadeState(fp, [](void *p, int s, int n, LSS_FILE *f) { return lss_read(p, s, n, f); })) status=0;\n"
     "            if(!mSusie->RcadeState2(fp, [](void *p, int s, int n, LSS_FILE *f) { return lss_read(p, s, n, f); })) status=0;\n"
     "         }\n"
     "      }\n")

LR = root.parent / "libretro" / "libretro.cpp"
lr = LR.read_text()
def edit_lr(old, new):
    global lr
    if new in lr:
        return
    if lr.count(old) != 1:
        sys.exit(f"patch point not found once in libretro.cpp: {old[:60]!r}")
    lr = lr.replace(old, new, 1)

edit_lr("size_t retro_serialize_size(void)\n{\n",
        f"""static size_t rcade_picture_size(void)   /* {TAG}: the picture, in rollback netplay states only */
{{
   int ctx = 0;
   if (!environ_cb || !environ_cb(RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT, &ctx)
         || ctx != RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY)
      return 0;
   return RETRO_LYNX_WIDTH * RETRO_LYNX_WIDTH * RETRO_PIX_BYTES;
}}

size_t retro_serialize_size(void)
{{
""")
edit_lr("   return lynx->ContextSize();\n", "   return lynx->ContextSize() + rcade_picture_size();\n")
edit_lr("""   fp.nul_stream  = 0;

   return lynx->ContextSave(&fp);""", """   fp.nul_stream  = 0;

   size_t pic = rcade_picture_size();
   fp.index_limit = size - pic;
   if (!lynx->ContextSave(&fp))
      return false;
   if (pic)
      memcpy((uint8_t*)data + size - pic, framebuffer, pic);
   return true;""")
edit_lr("""   fp.nul_stream  = 0;

   return lynx->ContextLoad(&fp);""", """   fp.nul_stream  = 0;

   size_t pic = rcade_picture_size();
   if (pic && size >= pic + 4)
   {
      fp.index_limit = size - pic;
      memcpy(framebuffer, (const uint8_t*)data + size - pic, pic);
   }
   return lynx->ContextLoad(&fp);""")

# ---- Link cable (ComLynx): two Lynxes in one core (RCADE_LINK) --------------
# The page writes /rcade_link before the core boots (line 1: the second
# machine's game, as for the other handhelds); without it a game runs as
# before. Handy keeps a machine in its objects except ~20 globals (the clock,
# the interrupt lines, the audio buffer): each Lynx gets its own copy, swapped
# in before it runs. The two take turns ~1000 cycles at a time (a ComLynx byte
# takes ~2800), and a byte one sends reaches the other at the start of its next
# turn, so every player's copy of the pair runs identically. Both are in every
# state. Player 1 plays the first Lynx, player 2 the second; the page picks
# which screen and sound each player gets (memory 0x210: view, sound, unplugged).
edit("system.h", "UBYTE   gAudioBuffer[HANDY_AUDIO_BUFFER_SIZE];\n",
     f"UBYTE   rcade_audio[2][HANDY_AUDIO_BUFFER_SIZE];\t/* {TAG}: one per Lynx (link cable) */\nUBYTE   *gAudioBuffer=rcade_audio[0];\n")
edit("system.h", "extern UBYTE    gAudioBuffer[HANDY_AUDIO_BUFFER_SIZE];\n",
     "extern UBYTE    *gAudioBuffer;\nextern UBYTE    rcade_audio[2][HANDY_AUDIO_BUFFER_SIZE];\n")
# one Lynx's last sound levels (were statics, shared by both)
edit("mikie.cpp", "void CMikie::ComLynxCable(int status)\n",
     f"int rcade_last_lsample = 0, rcade_last_rsample = 0;\t/* {TAG}: per Lynx (link cable) */\n\nvoid CMikie::ComLynxCable(int status)\n")
edit("mikie.cpp", "   static int last_lsample = 0;\n   static int last_rsample = 0;\n",
     "#define last_lsample rcade_last_lsample\n#define last_rsample rcade_last_rsample\n")
# the address strobe's last level was a static shared by every cartridge; it is
# always the previous mStrobe (a member, in the state)
edit("cart.cpp", "   static int last_strobe=0;\n\n   mStrobe=strobe;\n",
     "   ULONG last_strobe=mStrobe;\t/* " + TAG + ": was a static, shared by both Lynxes of a link */\n\n   mStrobe=strobe;\n")
edit("cart.cpp", "   last_strobe=mStrobe;\n}\n", "}\n")

# A new Lynx started with whatever memory held in the sprite engine's line
# decoder and the serial receive queue (Reset never set them), and the queue
# kept bytes already read: harmless to the game, but states differ, and the
# fingerprints netplay compares with them.
edit("susie.cpp", """   mRamPointer=mSystem.GetRamPointer();
""", f"""   mRamPointer=mSystem.GetRamPointer();

   /* {TAG}: the line decoder, set at last */
   mLineType=0; mLineShiftRegCount=0; mLineShiftReg=0; mLineRepeatCount=0; mLinePixel=0;
   mLinePacketBitsLeft=0; mCollision=0; mLineBaseAddress=0; mLineCollisionAddress=0;
{''.join('   mRcPS_' + n + '=0;' for n, _ in PS_VARS)}
""")
edit("mikie.cpp", """   mUART_Rx_input_ptr=0;
   mUART_Rx_output_ptr=0;
   mUART_Rx_waiting=0;
""", f"""   mUART_Rx_input_ptr=0;
   mUART_Rx_output_ptr=0;
   mUART_Rx_waiting=0;
   memset(mUART_Rx_input_queue, 0, sizeof(mUART_Rx_input_queue));	/* {TAG} */
""")
edit("mikie.cpp", """                  mUART_RX_DATA=mUART_Rx_input_queue[mUART_Rx_output_ptr];
""", f"""                  mUART_RX_DATA=mUART_Rx_input_queue[mUART_Rx_output_ptr];
                  mUART_Rx_input_queue[mUART_Rx_output_ptr]=0;	/* {TAG}: read */
""")

edit_lr("   soundBuffer   = (int16_t *)&gAudioBuffer;\n", "   soundBuffer   = (int16_t *)gAudioBuffer;\n")
edit_lr("static CSystem *lynx = NULL;\n", """static CSystem *lynx = NULL;
static int rcade_link = 0;   /* RCADE_LINK: two Lynxes joined by a cable (see the end of this file) */
static void rcade_link_run(void);
static size_t rcade_link_size(void);
static bool rcade_link_save(uint8_t *d, size_t n);
static bool rcade_link_load(const uint8_t *d, size_t n);
static bool rcade_link_boot(const char *bios_file, bool bios_found);
static void rcade_link_reset(void);
static void *rcade_link_pic(int m);
static size_t rcade_link_pic_size(void);
static void *rcade_link_control(void);
""")
edit_lr("""   if(!video_out_enabled)
      return (UBYTE*)framebuffer;
""", """   if(!video_out_enabled)
      return (UBYTE*)framebuffer;
   if (rcade_link)   /* the link shows its pictures itself */
   {
      frame_available = true;
      return (UBYTE*)framebuffer;
   }
""")
edit_lr("""      check_variables();

   input_poll_cb();
   if (libretro_supports_input_bitmasks)""", """      check_variables();

   if (rcade_link)
   {
      rcade_link_run();
      return;
   }

   input_poll_cb();
   if (libretro_supports_input_bitmasks)""")
edit_lr("""size_t retro_serialize_size(void)
{
   if(!lynx)
      return 0;
""", """size_t retro_serialize_size(void)
{
   if(!lynx)
      return 0;
   if (rcade_link)
      return rcade_link_size();
""")
edit_lr("""   if(!lynx)
      return false;

   fp.memptr      = (UBYTE *)data;
   fp.index       = 0;
   fp.index_limit = size;
   fp.nul_stream  = 0;

   size_t pic = rcade_picture_size();
   fp.index_limit = size - pic;""", """   if(!lynx)
      return false;
   if (rcade_link)
      return rcade_link_save((uint8_t *)data, size);

   fp.memptr      = (UBYTE *)data;
   fp.index       = 0;
   fp.index_limit = size;
   fp.nul_stream  = 0;

   size_t pic = rcade_picture_size();
   fp.index_limit = size - pic;""")
edit_lr("""   if(!lynx)
      return false;

   fp.memptr      = (UBYTE *)data;
   fp.index       = 0;
   fp.index_limit = size;
   fp.nul_stream  = 0;

   size_t pic = rcade_picture_size();
   if (pic && size >= pic + 4)""", """   if(!lynx)
      return false;
   if (rcade_link)
      return rcade_link_load((const uint8_t *)data, size);

   fp.memptr      = (UBYTE *)data;
   fp.index       = 0;
   fp.index_limit = size;
   fp.nul_stream  = 0;

   size_t pic = rcade_picture_size();
   if (pic && size >= pic + 4)""")
edit_lr("""   gSkipFrame        = 0;
   initialized       = true;
   video_out_enabled = true;

   return true;
}""", """   gSkipFrame        = 0;
   initialized       = true;
   video_out_enabled = true;

   return rcade_link_boot(bios_file, bios_found);
}""")
edit_lr("""void retro_reset(void)
{
   if(lynx)""", """void retro_reset(void)
{
   if (rcade_link) { rcade_link_reset(); return; }
   if(lynx)""")
edit_lr("""void *retro_get_memory_data(unsigned type)
{
""", """void *retro_get_memory_data(unsigned type)
{
   if (type == 0x210)
      return rcade_link_control();
   /* each Lynx's picture, for the other player's corner screen (LinkScreen.svelte),
    * and its size: 160x102, or 102x160 for a game held upright; rows of 160 */
   if (type == 0x200 || type == 0x201)
      return rcade_link ? rcade_link_pic(type & 1) : NULL;
   if (type == 0x211)
   {
      static int32_t geom[3];
      geom[0] = lynx_width; geom[1] = lynx_height; geom[2] = RETRO_LYNX_WIDTH;
      return rcade_link ? geom : NULL;
   }
""")
edit_lr("""size_t retro_get_memory_size(unsigned type)
{
""", """size_t retro_get_memory_size(unsigned type)
{
   if (type == 0x210)
      return rcade_link ? 3 * sizeof(int32_t) : 0;
   if (type == 0x200 || type == 0x201)
      return rcade_link ? rcade_link_pic_size() : 0;
   if (type == 0x211)
      return rcade_link ? 3 * sizeof(int32_t) : 0;
""")

lr = lr.rstrip("\n") + "\n" + r"""
/* ---- RcadeStation link cable (RCADE_LINK, cores/patches/handy.py) ----------- */
#define RCADE_SLICE 1000          /* cycles a Lynx runs before the other's turn */
#define RCADE_PENDING 64
#define RCADE_HEAD_START (HANDY_SYSTEM_FREQ / 3)   /* a third of a second */
#define RCADE_PIC (RETRO_LYNX_WIDTH * RETRO_LYNX_WIDTH * 4)

struct RcadeLynxGlobals
{
   ULONG SystemCycleCount, LastRunCycleCount, NextTimerEvent, CPUWakeupTime, IRQEntryCycle, CPUBootAddress,
         BreakpointHit, SingleStepMode, SingleStepModeSprites, SystemIRQ, SystemNMI, SystemCPUSleep,
         SystemCPUSleep_Saved, SystemHalt, ThrottleMaxPercentage, ThrottleLastTimerCount,
         ThrottleNextCycleCheckpoint, TimerCount, AudioEnabled, AudioBufferPointer, AudioLastUpdateCycle;
   UBYTE SkipFrame;
   UBYTE *AudioBuffer;
   uint8_t *fb;
   bool frame;
   int last_l, last_r;
};
extern int rcade_last_lsample, rcade_last_rsample;
static struct RcadeLynxGlobals rcade_g[2];
static CSystem *rcade_mach[2];
static int rcade_cur = 0;
static uint8_t *rcade_rom2;
static uint8_t *rcade_fb2;
static uint8_t *rcade_side;   /* both pictures, side by side */
static int16_t rcade_snd[2][HANDY_AUDIO_BUFFER_SIZE / 2];
static int rcade_snd_n[2];
static int16_t rcade_mix[HANDY_AUDIO_BUFFER_SIZE / 2];
/* bytes on the cable for each Lynx, delivered at the start of its next turn (in the state) */
static int32_t rcade_pending[2][RCADE_PENDING];
static int32_t rcade_npending[2];
static size_t rcade_part[2];
static struct { int32_t view, sound, unplugged; } rcade_ctl = { 0, 1, 0 };   /* the page's; never in a state */

static void rcade_g_save(int m)
{
   struct RcadeLynxGlobals *g = &rcade_g[m];
   g->SystemCycleCount = gSystemCycleCount; g->LastRunCycleCount = gLastRunCycleCount;
   g->NextTimerEvent = gNextTimerEvent; g->CPUWakeupTime = gCPUWakeupTime; g->IRQEntryCycle = gIRQEntryCycle;
   g->CPUBootAddress = gCPUBootAddress; g->BreakpointHit = gBreakpointHit; g->SingleStepMode = gSingleStepMode;
   g->SingleStepModeSprites = gSingleStepModeSprites; g->SystemIRQ = gSystemIRQ; g->SystemNMI = gSystemNMI;
   g->SystemCPUSleep = gSystemCPUSleep; g->SystemCPUSleep_Saved = gSystemCPUSleep_Saved; g->SystemHalt = gSystemHalt;
   g->ThrottleMaxPercentage = gThrottleMaxPercentage; g->ThrottleLastTimerCount = gThrottleLastTimerCount;
   g->ThrottleNextCycleCheckpoint = gThrottleNextCycleCheckpoint; g->TimerCount = gTimerCount;
   g->AudioEnabled = gAudioEnabled; g->AudioBufferPointer = gAudioBufferPointer;
   g->AudioLastUpdateCycle = gAudioLastUpdateCycle; g->SkipFrame = gSkipFrame; g->AudioBuffer = gAudioBuffer;
   g->fb = framebuffer; g->frame = frame_available; g->last_l = rcade_last_lsample; g->last_r = rcade_last_rsample;
}

static void rcade_g_load(int m)
{
   struct RcadeLynxGlobals *g = &rcade_g[m];
   gSystemCycleCount = g->SystemCycleCount; gLastRunCycleCount = g->LastRunCycleCount;
   gNextTimerEvent = g->NextTimerEvent; gCPUWakeupTime = g->CPUWakeupTime; gIRQEntryCycle = g->IRQEntryCycle;
   gCPUBootAddress = g->CPUBootAddress; gBreakpointHit = g->BreakpointHit; gSingleStepMode = g->SingleStepMode;
   gSingleStepModeSprites = g->SingleStepModeSprites; gSystemIRQ = g->SystemIRQ; gSystemNMI = g->SystemNMI;
   gSystemCPUSleep = g->SystemCPUSleep; gSystemCPUSleep_Saved = g->SystemCPUSleep_Saved; gSystemHalt = g->SystemHalt;
   gThrottleMaxPercentage = g->ThrottleMaxPercentage; gThrottleLastTimerCount = g->ThrottleLastTimerCount;
   gThrottleNextCycleCheckpoint = g->ThrottleNextCycleCheckpoint; gTimerCount = g->TimerCount;
   gAudioEnabled = g->AudioEnabled; gAudioBufferPointer = g->AudioBufferPointer;
   gAudioLastUpdateCycle = g->AudioLastUpdateCycle; gSkipFrame = g->SkipFrame; gAudioBuffer = g->AudioBuffer;
   framebuffer = g->fb; frame_available = g->frame; rcade_last_lsample = g->last_l; rcade_last_rsample = g->last_r;
   lynx = rcade_mach[m];
   rcade_cur = m;
}

static void rcade_switch(int m)
{
   if (m == rcade_cur)
      return;
   rcade_g_save(rcade_cur);
   rcade_g_load(m);
}

static void rcade_tx(int data, ULONG objref)   /* a byte one Lynx put on the cable */
{
   int other = objref ? 0 : 1;
   if (rcade_ctl.unplugged || rcade_npending[other] >= RCADE_PENDING)
      return;
   rcade_pending[other][rcade_npending[other]++] = data;
}

static void *rcade_link_control(void)
{
   return rcade_link ? &rcade_ctl : NULL;
}

/* this Lynx's state (it must be the current one) */
static bool rcade_one_save(uint8_t *d, size_t n)
{
   LSS_FILE fp;
   fp.memptr = d; fp.index = 0; fp.index_limit = n; fp.nul_stream = 0;
   memset(d, 0, n);
   return lynx->ContextSave(&fp);
}

static bool rcade_one_load(const uint8_t *d, size_t n)
{
   LSS_FILE fp;
   fp.memptr = (UBYTE *)d; fp.index = 0; fp.index_limit = n; fp.nul_stream = 0;
   return lynx->ContextLoad(&fp);
}

#define RCADE_TRAILER (sizeof(rcade_pending) + sizeof(rcade_npending) + 4 * sizeof(int32_t))

static size_t rcade_link_size(void)
{
   return 4 + rcade_part[0] + rcade_part[1] + RCADE_TRAILER + 2 * (size_t)RCADE_PIC;
}

static bool rcade_link_save(uint8_t *d, size_t n)
{
   int keep = rcade_cur, m;
   uint8_t *p = d + 4;
   int32_t lev[4];
   if (n < rcade_link_size())
      return false;
   memcpy(d, "RLK1", 4);
   for (m = 0; m < 2; m++)
   {
      rcade_switch(m);
      if (!rcade_one_save(p, rcade_part[m]))
      {
         rcade_switch(keep);
         return false;
      }
      p += rcade_part[m];
   }
   rcade_switch(keep);
   rcade_g_save(rcade_cur);
   memcpy(p, rcade_pending, sizeof(rcade_pending)); p += sizeof(rcade_pending);
   memcpy(p, rcade_npending, sizeof(rcade_npending)); p += sizeof(rcade_npending);
   lev[0] = rcade_g[0].last_l; lev[1] = rcade_g[0].last_r; lev[2] = rcade_g[1].last_l; lev[3] = rcade_g[1].last_r;
   memcpy(p, lev, sizeof(lev)); p += sizeof(lev);
   memcpy(p, rcade_g[0].fb, RCADE_PIC); p += RCADE_PIC;
   memcpy(p, rcade_g[1].fb, RCADE_PIC);
   return true;
}

static bool rcade_link_load(const uint8_t *d, size_t n)
{
   int keep = rcade_cur, m;
   const uint8_t *p = d + 4;
   int32_t lev[4];
   if (n < rcade_link_size() || memcmp(d, "RLK1", 4))
      return false;
   for (m = 0; m < 2; m++)
   {
      rcade_switch(m);
      if (!rcade_one_load(p, rcade_part[m]))
      {
         rcade_switch(keep);
         return false;
      }
      p += rcade_part[m];
   }
   rcade_switch(keep);
   rcade_g_save(rcade_cur);
   memcpy(rcade_pending, p, sizeof(rcade_pending)); p += sizeof(rcade_pending);
   memcpy(rcade_npending, p, sizeof(rcade_npending)); p += sizeof(rcade_npending);
   memcpy(lev, p, sizeof(lev)); p += sizeof(lev);
   rcade_g[0].last_l = lev[0]; rcade_g[0].last_r = lev[1]; rcade_g[1].last_l = lev[2]; rcade_g[1].last_r = lev[3];
   memcpy(rcade_g[0].fb, p, RCADE_PIC); p += RCADE_PIC;
   memcpy(rcade_g[1].fb, p, RCADE_PIC);
   rcade_g_load(rcade_cur);
   return true;
}

static void rcade_head_start(void)
{
   rcade_switch(0);
   ULONG start = gSystemCycleCount;
   video_out_enabled = false;
   while (gSystemCycleCount - start < RCADE_HEAD_START)
      lynx->Update();
   video_out_enabled = true;
   gAudioBufferPointer = 0;
}

static bool rcade_link_boot(const char *bios_file, bool bios_found)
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
   rcade_rom2 = (n > 0 && n <= 0x200000) ? (uint8_t *)malloc(n) : NULL;
   if (!rcade_rom2 || fread(rcade_rom2, 1, n, f) != (size_t)n)
   {
      fclose(f);
      return false;
   }
   fclose(f);

   rcade_fb2 = (uint8_t *)calloc(1, RCADE_PIC);
   rcade_side = (uint8_t *)calloc(1, 2 * RCADE_PIC);
   if (!rcade_fb2 || !rcade_side)
      return false;
   lcd_ghosting_deinit();   /* (its history is one Lynx's) */
   rcade_mach[0] = lynx;
   rcade_cur = 0;
   rcade_g_save(0);

   /* the second Lynx, with globals of its own from the start */
   gAudioBuffer = rcade_audio[1];
   framebuffer = rcade_fb2;
   frame_available = false;
   rcade_last_lsample = rcade_last_rsample = 0;
   lynx = new CSystem(NULL, rcade_rom2, (ULONG)n, bios_file, !bios_found, "");
   rcade_mach[1] = lynx;
   gAudioEnabled = true;
   gSkipFrame = 0;
   rcade_cur = 1;
   video_out_enabled = false;
   lynx_rotate();
   video_out_enabled = true;
   rcade_g_save(1);
   rcade_g_load(0);

   for (int m = 0; m < 2; m++)
   {
      rcade_mach[m]->ComLynxTxCallback(rcade_tx, (ULONG)m);
      rcade_mach[m]->ComLynxCable(1);
   }
   memset(rcade_pending, 0, sizeof(rcade_pending));
   memset(rcade_npending, 0, sizeof(rcade_npending));
   rcade_link = 1;
   for (int m = 0; m < 2; m++)
   {
      rcade_switch(m);
      rcade_part[m] = lynx->ContextSize();
   }
   /* Two Lynxes booted together are exact twins: at the title they send
    * the same bytes at the same moment, which collide on the shared wire,
    * and games that choose who leads by who answers first never choose
    * (Checkered Flag froze one Lynx in its menu). Real ones are never
    * switched on at the same instant: the first one gets a head start. */
   rcade_head_start();
   rcade_ctl.view = 0; rcade_ctl.sound = 1; rcade_ctl.unplugged = 0;
   return true;
}

/* Reset in link mode: both Lynxes, the wire emptied, the same head start
 * as at power-on. */
static void rcade_link_reset(void)
{
   int m;
   for (m = 0; m < 2; m++)
   {
      rcade_switch(m);
      lynx->SaveEEPROM();
      lynx->Reset();
      gAudioBufferPointer = 0;
   }
   memset(rcade_pending, 0, sizeof(rcade_pending));
   memset(rcade_npending, 0, sizeof(rcade_npending));
   rcade_head_start();
}

static void *rcade_link_pic(int m) { return rcade_g[m].fb; }
static size_t rcade_link_pic_size(void) { return RCADE_PIC; }

static ULONG rcade_buttons(unsigned port)
{
   ULONG res = 0;
   unsigned i;
   for (i = 0; i < sizeof(btn_map_no_rot) / sizeof(map); ++i)
      res |= input_state_cb(port, RETRO_DEVICE_JOYPAD, 0, btn_map[i].retro) ? btn_map[i].lynx : 0;
   return res;
}

static void rcade_link_run(void)
{
   ULONG base[2], t;
   int m, i, w = lynx_width, h = lynx_height;
   unsigned bpp = RETRO_PIX_BYTES;

   input_poll_cb();
   for (m = 0; m < 2; m++)
   {
      rcade_switch(m);
      lynx->SetButtonData(rcade_buttons(m));
      gLastRunCycleCount = gSystemCycleCount;
      base[m] = gSystemCycleCount;
      frame_available = false;
   }
   if (rcade_ctl.unplugged)
   {
      memset(rcade_pending, 0, sizeof(rcade_pending));
      rcade_npending[0] = rcade_npending[1] = 0;
   }
   for (t = RCADE_SLICE; ; t += RCADE_SLICE)
   {
      if (t > retro_cycles_per_frame)
         t = retro_cycles_per_frame;
      for (m = 0; m < 2; m++)
      {
         rcade_switch(m);
         for (i = 0; i < rcade_npending[m]; i++)
            lynx->ComLynxRxData(rcade_pending[m][i]);
         memset(rcade_pending[m], 0, sizeof(rcade_pending[m]));   /* (delivered bytes must not linger in states) */
         rcade_npending[m] = 0;
         while (gSystemCycleCount - base[m] < t)
            lynx->Update();
      }
      if (t >= retro_cycles_per_frame)
         break;
   }
   for (m = 0; m < 2; m++)
   {
      rcade_switch(m);
      lynx->FetchAudioSamples();
      rcade_snd_n[m] = (int)gAudioBufferPointer;
      if (rcade_snd_n[m] > (int)(HANDY_AUDIO_BUFFER_SIZE / 2))
         rcade_snd_n[m] = HANDY_AUDIO_BUFFER_SIZE / 2;
      memcpy(rcade_snd[m], gAudioBuffer, rcade_snd_n[m] * sizeof(int16_t));
      gAudioBufferPointer = 0;
   }
   rcade_switch(0);

   /* the picture: one Lynx's, or both side by side */
   if (rcade_ctl.view == 2)
   {
      for (i = 0; i < h; i++)
         for (m = 0; m < 2; m++)
            memcpy(rcade_side + (size_t)i * 2 * w * bpp + (size_t)m * w * bpp,
                   rcade_g[m].fb + (size_t)i * RETRO_LYNX_WIDTH * bpp, (size_t)w * bpp);
      video_cb(rcade_side, 2 * w, h, 2 * w * bpp);
   }
   else
      video_cb(rcade_g[rcade_ctl.view == 1 ? 1 : 0].fb, w, h, RETRO_LYNX_WIDTH * bpp);

   /* the sound: one Lynx's or both */
   {
      int n = rcade_snd_n[0] > rcade_snd_n[1] ? rcade_snd_n[0] : rcade_snd_n[1];
      for (i = 0; i < n; i++)
      {
         int v = 0;
         if ((rcade_ctl.sound & 1) && i < rcade_snd_n[0]) v += rcade_snd[0][i];
         if ((rcade_ctl.sound & 2) && i < rcade_snd_n[1]) v += rcade_snd[1][i];
         rcade_mix[i] = v > 32767 ? 32767 : v < -32768 ? -32768 : v;
      }
      audio_batch_cb(rcade_mix, n >> 1);
   }
}
"""
LR.write_text(lr)

print("patched", root)
