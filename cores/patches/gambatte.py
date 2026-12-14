#!/usr/bin/env python3
"""Exact save states for Gambatte (RcadeStation rollback netplay).

1. retro_run() decides when to repeat a frame instead of running one from two
   counters kept as function statics (samples_count, frames_count). A rollback
   doesn't rewind them, so after one the two players' machines repeat frames
   at different times and drift apart. They become file statics and go into
   netplay save states (the RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY context
   only, so ordinary save states keep their format and size).

2. The cartridge clock (MBC3 RTC, HuC3: Pokemon Gold/Silver/Crystal...) reads
   the computer's clock. In a sync game (the player page writes the file
   /rcade_netplay before the core boots) it follows emulated time instead: a
   fixed start plus the frames run so far, the same on every machine.

3. Link cable: two Game Boys in one core, joined by the cable. See the second
   half of this file. Only active when the page wrote /rcade_link before the
   core boots; a normal game runs and saves exactly as without it.

Usage: python3 gambatte.py /path/to/gambatte-libretro
"""
import re
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "libgambatte"
if "RCADE_LINK" in (root / "src/gambatte.cpp").read_text():
    print("already patched", root.parent)
    sys.exit(0)
TAG = "RcadeStation: netplay-exact"


def edit(rel, old, new):
    p = root / rel
    s = p.read_bytes().decode().replace("\r\n", "\n")
    if new and new in s:
        return
    if old not in s:
        sys.exit(f"patch point not found in {rel}: {old[:60]!r}")
    p.write_bytes(s.replace(old, new, 1).encode())


LR = "libretro/libretro.cpp"
edit(LR, '#include "bootloader.h"\n', f'''#include "bootloader.h"
#include <ctime>

/* {TAG}: frame bookkeeping kept across retro_run() calls, saved in netplay
 * states, and the emulated clock a sync game's cartridge RTC follows */
static uint64_t rcade_samples_count = 0, rcade_frames_count = 0;
static bool rcade_netplay = false;
uint64_t gambatte_rcade_time(void)
{{
   if (!rcade_netplay)
      return (uint64_t)std::time(0);
   /* 2001-01-01 plus emulated seconds (the DMG runs 59.7275 frames a second) */
   return 978307200ULL + rcade_frames_count * 10000ULL / 597275ULL;
}}
static bool rcade_netplay_state(void);
''')
edit(LR, "   static uint64_t samples_count = 0;\n   static uint64_t frames_count = 0;\n",
     f"   uint64_t &samples_count = rcade_samples_count;   /* {TAG} */\n   uint64_t &frames_count = rcade_frames_count;\n")
edit(LR, "size_t retro_serialize_size(void)\n{\n   return gb.stateSize();\n}\n",
     f"""static bool rcade_netplay_state(void)   /* {TAG} */
{{
   int ctx = 0;
   return environ_cb && environ_cb(RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT, &ctx)
      && ctx == RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY;
}}

size_t retro_serialize_size(void)
{{
   return gb.stateSize() + (rcade_netplay_state() ? 2 * sizeof(uint64_t) : 0);
}}
""")
edit(LR, "   gb.saveState(data);\n   return true;\n",
     "   gb.saveState(data);\n"
     "   if (rcade_netplay_state()) {\n"
     "      uint64_t c[2] = { rcade_samples_count, rcade_frames_count };\n"
     "      memcpy((uint8_t*)data + gb.stateSize(), c, sizeof c);\n"
     "   }\n   return true;\n")
edit(LR, "   gb.loadState(data);\n   return true;\n",
     "   gb.loadState(data);\n"
     "   if (rcade_netplay_state()) {\n"
     "      uint64_t c[2];\n"
     "      memcpy(c, (const uint8_t*)data + gb.stateSize(), sizeof c);\n"
     "      rcade_samples_count = c[0]; rcade_frames_count = c[1];\n"
     "   }\n   return true;\n")
edit(LR, "bool retro_load_game(const struct retro_game_info *info)\n{\n",
     "bool retro_load_game(const struct retro_game_info *info)\n{\n"
     f"   {{ FILE *rf = fopen(\"/rcade_netplay\", \"rb\"); rcade_netplay = rf != NULL; if (rf) fclose(rf); }}   /* {TAG} */\n"
     "   rcade_samples_count = rcade_frames_count = 0;\n")

# the cartridge clocks read gambatte_rcade_time() instead of std::time(0)
for rel in ["src/mem/rtc.cpp", "src/mem/huc3.cpp", "src/initstate.cpp"]:
    p = root / rel
    s = p.read_bytes().decode().replace("\r\n", "\n")
    if "gambatte_rcade_time" in s or "std::time(0)" not in s:
        continue
    s = s.replace("std::time(0)", "gambatte_rcade_time()")
    first = s.index("#include")
    end = s.index("\n", s.rindex("#include")) + 1
    s = s[:end] + f"#include <stdint.h>\nuint64_t gambatte_rcade_time(void);   /* {TAG} (libretro.cpp) */\n" + s[end:]
    p.write_bytes(s.encode())

# 3. GB::saveState() fills a SaveState struct on the stack that nothing clears;
#    a cartridge without banks leaves its bank fields unset, so they are saved
#    as whatever was on the stack. Start from zeros.
edit("src/gambatte.cpp", "void GB::saveState(void *data) {\n   SaveState state;\n",
     f"void GB::saveState(void *data) {{\n   SaveState state;\n   std::memset(&state, 0, sizeof state);   /* {TAG}: no stack leftovers */\n")
edit("src/gambatte.cpp", "#include \"gambatte.h\"\n", "#include \"gambatte.h\"\n#include <cstring>\n")


# ---------------------------------------------------------------- link cable
# Both Game Boys run inside this one core, on every player's machine, so a link
# game is an ordinary rollback game: only buttons travel, and the cable itself
# has no lag. Player 1's machine is the game the page loads; the page writes
# /rcade_link before boot:
#     line 1: path of the second machine's game
#     line 2: clock both cartridges start from (unix seconds)
# The page reaches the rest through retro_get_memory_data/size (_rcade_memory_ptr):
#     0x100 + id   the second machine's save RAM (0), clock (1) and RAM (2)
#     0x200, 0x201 the two machines' finished pictures (RGB565, 256 pixels a line)
#     0x210        LinkControl: what this player sees and hears (never in states)
# Upstream's own (unused here) cable code for network sockets is the base; it is
# renamed from HAVE_NETWORK to RCADE_LINK inside libgambatte and corrected.
LINK = "RcadeStation: link cable"
for rel in ["src/gambatte.cpp", "src/gambatte-memory.h", "src/gambatte-memory.cpp", "src/cpu.h", "src/cpu.cpp", "include/gambatte.h"]:
    p = root / rel
    p.write_bytes(p.read_bytes().decode().replace("\r\n", "\n").replace("HAVE_NETWORK", "RCADE_LINK").encode())
edit("../Makefile.libretro", "DEFINES := -D__LIBRETRO__ ", "DEFINES := -DRCADE_LINK -D__LIBRETRO__ ")

MEM = "src/gambatte-memory.cpp"
# the byte being shifted in lives in the link state (libretro.cpp): the core's
# own save states keep their size, or players' existing ones would be refused
edit(MEM, """#ifdef RCADE_LINK
	state.mem.serialize_value = serialize_value_;
	state.mem.serialize_is_fastcgb = serialize_is_fastcgb_;
#endif
""", "")
edit(MEM, """#ifdef HAVE_NETWOWRK
	serialize_value_ = state.mem.serialize_value;
	serialize_is_fastcgb_ = state.mem.serialize_is_fastcgb;
#endif
""", f"""	if (!serial_io_) {{   /* {LINK}: nothing plugged in, so ones come in */
		serialize_value_ = 0xFF;
		serialize_is_fastcgb_ = ioamhram_[0x102] & isCgb() * 2;
	}}
""")
# a state saved in the middle of a byte: SB must hold the bits that arrived so
# far, since loading works out the bits left from the time left
edit(MEM, "	nontrivial_ff_read(0x26, cc);\n\n	state.mem.divLastUpdate",
     f"	nontrivial_ff_read(0x26, cc);\n	if (serial_io_)   /* {LINK} */\n		shiftSerial(cc);\n\n	state.mem.divLastUpdate")
edit(MEM, "void Memory::updateSerial(unsigned long const cc) {\n", "void Memory::shiftSerial(unsigned long const cc) {\n")
edit(MEM, """#ifdef RCADE_LINK
	checkSerial(cc);
#endif
}
""", """}

void Memory::updateSerial(unsigned long const cc) {
	shiftSerial(cc);
	checkSerial(cc);
}
""")
edit("src/gambatte-memory.h", "	void updateSerial(unsigned long cc);\n", "	void updateSerial(unsigned long cc);\n	void shiftSerial(unsigned long cc);\n")
edit(MEM, """		updateSerial(cc);
		serialCnt_ = 8;

""", "		updateSerial(cc);\n\n")
# Both bytes change places when the clocking side's byte is done, and the other
# side is done at that same moment, as on the real cable (what TGB Dual does).
# Swapping them when it starts left the other side still busy with its byte
# when the next one came, and Pokémon's party lists arrived a few bytes off.
# Until it ends serialize_value_ is the byte going out (it is in link states).
edit(MEM, """			unsigned char receivedByte = 0xFF;
			if (serial_io_ != 0)
				receivedByte = serial_io_->send(ioamhram_[0x101], (data & isCgb() * 2));
			startSerialTransfer(cc, receivedByte, (data & isCgb() * 2));
""", f"""			startSerialTransfer(cc, ioamhram_[0x101], (data & isCgb() * 2));   /* {LINK} */
""")
edit(MEM, """			bool fire = ((ioamhram_[0x102] & 0x80) == 0x80);
			ioamhram_[0x101] = ((ioamhram_[0x101] << serialCnt_) |
					    (serialize_value_ >> (8 - serialCnt_))) & 0xFF;
""", f"""			bool fire = ((ioamhram_[0x102] & 0x80) == 0x80);
			if (serial_io_ && (ioamhram_[0x102] & 1))   /* {LINK}: our clock: swap now */
				ioamhram_[0x101] = serial_io_->send(serialize_value_, serialize_is_fastcgb_);
			else
			ioamhram_[0x101] = ((ioamhram_[0x101] << serialCnt_) |
					    (serialize_value_ >> (8 - serialCnt_))) & 0xFF;
""")
edit(MEM, "void Memory::shiftSerial(unsigned long const cc) {\n", f"""/* {LINK}: the other side clocked a byte over: ours goes back (-1: not listening) */
int Memory::linkReceive(unsigned char data) {{
	if ((ioamhram_[0x102] & 0x81) != 0x80)
		return -1;
	unsigned char const out = ioamhram_[0x101];
	ioamhram_[0x101] = data;
	ioamhram_[0x102] &= 0x7F;
	serialCnt_ = 8;
	intreq_.setEventTime<intevent_serial>(disabled_time);
	intreq_.flagIrq(8);
	return out;
}}

void Memory::shiftSerial(unsigned long const cc) {{
""")
edit(MEM, f"""			startSerialTransfer(cc, ioamhram_[0x101], (data & isCgb() * 2));   /* {LINK} */
      }}
#else
""", f"""			startSerialTransfer(cc, ioamhram_[0x101], (data & isCgb() * 2));   /* {LINK} */
      }}
		else if (!serial_io_ || !(data & 0x80)) {{   /* {LINK}: called off. Waiting for
			 * the other side's clock (0x80) leaves a byte on its way alone */
			serialCnt_ = 8;
			intreq_.setEventTime<intevent_serial>(disabled_time);
		}}
#else
""")

# exact emulated time: the two machines take turns on it. Counting sound samples
# or calls instead gives slightly different turns after a state was loaded.
edit("src/gambatte-memory.h", "	unsigned long stop(unsigned long cycleCounter);\n", f"""	unsigned long stop(unsigned long cycleCounter);
	/* {LINK}: 4 MHz cycles run since linkElapsed() was last called */
	unsigned long linkTime_, linkMark_;
	void linkMark(unsigned long cc) {{ linkMark_ = cc; }}
	void linkCount(unsigned long cc) {{ linkTime_ += (cc - linkMark_) >> (unsigned)isDoubleSpeed(); linkMark_ = cc; }}
	unsigned long linkElapsed() {{ unsigned long t = linkTime_; linkTime_ = 0; return t; }}
	unsigned char linkByte() const {{ return serialize_value_; }}
	bool linkFast() const {{ return serialize_is_fastcgb_; }}
	void setLinkByte(unsigned char b, bool fast) {{ serialize_value_ = b; serialize_is_fastcgb_ = fast; }}
	int linkReceive(unsigned char data);
""")
edit(MEM, "  serialize_value_(0xFF)\n", "  linkTime_(0), linkMark_(0)\n, serialize_value_(0xFF)\n")
edit(MEM, "      lcd_.speedChange(cc);\n", f"      linkCount(cc);   /* {LINK}: at the speed until now */\n      lcd_.speedChange(cc);\n")
edit("src/cpu.cpp", "	process(cycles);\n", f"	mem_.linkMark(cycleCounter_);   /* {LINK} */\n	process(cycles);\n	mem_.linkCount(cycleCounter_);\n")
edit("include/gambatte.h", "	void setSerialIO(SerialIO *serial_io);\n", f"""	void setSerialIO(SerialIO *serial_io);
	/* {LINK} */
	unsigned long linkElapsed();
	unsigned char linkByte() const;
	bool linkFast() const;
	void setLinkByte(unsigned char b, bool fast);
	int linkReceive(unsigned char data);
""")
edit("src/gambatte.cpp", "void *GB::savedata_ptr()", """#ifdef RCADE_LINK
unsigned long GB::linkElapsed() { return p_->cpu.mem_.linkElapsed(); }
unsigned char GB::linkByte() const { return p_->cpu.mem_.linkByte(); }
bool GB::linkFast() const { return p_->cpu.mem_.linkFast(); }
void GB::setLinkByte(unsigned char b, bool fast) { p_->cpu.mem_.setLinkByte(b, fast); }
int GB::linkReceive(unsigned char data) { return p_->cpu.mem_.linkReceive(data); }
#endif

void *GB::savedata_ptr()""")

# Loading a state left the sprite fetcher's scratch fields as the machine had
# them, unless the beam was inside the picture. A frame here can end anywhere on
# the screen (two machines are never both at their vblank), so load all of it.
edit("src/video/ppu.cpp", "static void loadSpriteList(PPUPriv &p, SaveState const &ss) {\n", f"""static void loadSpriteList(PPUPriv &p, SaveState const &ss) {{
	for (unsigned i = 0; i < 10; ++i) {{   /* {LINK} */
		p.spriteList[i].spx    = 0xFF;
		p.spriteList[i].line   = 0;
		p.spriteList[i].oampos = 0;
		p.spriteList[i].attrib = ss.ppu.spAttribList[i] & 0xFF;
		p.spwordList[i] = (ss.ppu.spByte1List[i] * 0x100 + ss.ppu.spByte0List[i]) & 0xFFFF;
	}}
	p.spriteList[10].spx = 0xFF;
	p.nextSprite    = std::min<unsigned>(ss.ppu.nextSprite, 10);
	p.currentSprite = std::min<unsigned>(ss.ppu.currentSprite, 10);
""")

# --- the libretro side
edit(LR, "static gambatte::GB gb;\n", f"""/* {LINK}: the second Game Boy. The code below works on the machine
 * rcade_gb points at: player 1's, except while the second one is set up. */
static gambatte::GB rcade_gb1, rcade_gb2;
static gambatte::GB *rcade_gb = &rcade_gb1;
static bool rcade_link = false;
static uint64_t rcade_link_base = 0;       /* both cartridge clocks start here */
static uint64_t rcade_link_frames = 0;
""")
edit(LR, "static bool rcade_netplay = false;\n", "static bool rcade_netplay = false;\nstatic uint64_t rcade_link_time(void);\nstatic bool rcade_link_on(void);\n")
edit(LR, "{\n   if (!rcade_netplay)\n", "{\n   if (rcade_link_on())\n      return rcade_link_time();\n   if (!rcade_netplay)\n")

edit(LR, "void retro_get_system_info(struct retro_system_info *info)\n{\n", r"""/* ---- RcadeStation: link cable ------------------------------------------- */
#include "../src/serial_io.h"

static bool rcade_link_on(void) { return rcade_link; }
static uint64_t rcade_link_time(void)
{
   return rcade_link_base + rcade_link_frames * 10000ULL / 597275ULL;
}

/* Set by the page at any time; never part of a state, so each player has their own. */
struct LinkControl
{
   int32_t view;       /* 0, 1: that machine's screen; 2: both, side by side */
   int32_t sound;      /* bit 0: machine 1, bit 1: machine 2 */
   int32_t unplugged;  /* the other player is gone: the cable hangs loose */
};
static LinkControl rcade_link_ctl;
static int rcade_link_shown = 0;           /* the view the frontend knows about */

#define LINK_FRAME 70224   /* cycles in a frame */
#define LINK_TURN  76      /* the machines take turns this long (a byte takes 4096, or 128 at the fast CGB rate) */
#define LINK_PITCH 256

class LinkEnd : public gambatte::SerialIO, public gambatte::InputGetter
{
   public:
      gambatte::GB *machine;
      LinkEnd *peer;
      unsigned port, buttons;
      long ahead;               /* cycles run past the current turn's end */
      gambatte::video_pixel_t draw[LINK_PITCH * VIDEO_HEIGHT], done[LINK_PITCH * VIDEO_HEIGHT];
      gambatte::uint_least32_t sound[SOUND_SAMPLES_PER_FRAME * 2 + 4096];
      unsigned sounds;

      unsigned operator()() { return buttons; }

      const unsigned char *io() const { return (const unsigned char*)machine->oamram_ptr() + 0x100; }

      /* this side's clock finished a byte: both bytes change places, at once on
       * both machines (the other one is at most a turn away in time) */
      unsigned char send(unsigned char data, bool)
      {
         int back = rcade_link_ctl.unplugged ? -1 : peer->machine->linkReceive(data);
         return back < 0 ? 0xFF : (unsigned char)back;      /* -1: nobody is listening */
      }
      /* the other side's clock hands its bytes over itself (send) */
      bool check(unsigned char, unsigned char &, bool &) { return false; }

      void reset()
      {
         ahead = 0;
         sounds = 0;
         machine->linkElapsed();
      }
      void poll()
      {
         static const unsigned char map[8][2] = {
            { RETRO_DEVICE_ID_JOYPAD_A, A }, { RETRO_DEVICE_ID_JOYPAD_B, B },
            { RETRO_DEVICE_ID_JOYPAD_SELECT, SELECT }, { RETRO_DEVICE_ID_JOYPAD_START, START },
            { RETRO_DEVICE_ID_JOYPAD_RIGHT, RIGHT }, { RETRO_DEVICE_ID_JOYPAD_LEFT, LEFT },
            { RETRO_DEVICE_ID_JOYPAD_UP, UP }, { RETRO_DEVICE_ID_JOYPAD_DOWN, DOWN } };
         buttons = 0;
         for (int i = 0; i < 8; i++)
            if (input_state_cb(port, RETRO_DEVICE_JOYPAD, 0, map[i][0]))
               buttons |= map[i][1];
         if ((buttons & (LEFT | RIGHT)) == (LEFT | RIGHT)) buttons &= ~(LEFT | RIGHT);
         if ((buttons & (UP | DOWN)) == (UP | DOWN))       buttons &= ~(UP | DOWN);
      }
      /* one turn. runFor() may come back early (a picture is finished). */
      void turn()
      {
         long left = LINK_TURN - ahead;
         while (left > 0)
         {
            unsigned samples = (left + 1) / 2;
            size_t room = sizeof(sound) / sizeof(sound[0]);
            if (sounds + 2064 + samples > room)
               sounds = 0;      /* can't happen in a frame's time; never overrun */
            if (machine->runFor(draw, LINK_PITCH, sound + sounds, room - sounds, samples) != -1)
               memcpy(done, draw, sizeof(done));
            sounds += samples;
            left   -= (long)machine->linkElapsed();
         }
         ahead = -left;
      }
};
static LinkEnd rcade_ends[2];

static void rcade_link_geometry(void)
{
   struct retro_game_geometry g;
   rcade_link_shown = rcade_link_ctl.view;
   g.base_width   = rcade_link_shown == 2 ? 2 * GB_SCREEN_WIDTH : GB_SCREEN_WIDTH;
   g.base_height  = VIDEO_HEIGHT;
   g.max_width    = 2 * GB_SCREEN_WIDTH;
   g.max_height   = VIDEO_HEIGHT;
   g.aspect_ratio = (float)g.base_width / (float)VIDEO_HEIGHT;
   environ_cb(RETRO_ENVIRONMENT_SET_GEOMETRY, &g);
}

static void check_variables(bool startup);
static char internal_game_name[17];

static void rcade_link_run(void)
{
   static gambatte::video_pixel_t both[2 * LINK_PITCH * VIDEO_HEIGHT];
   static gambatte::uint_least32_t mix[SOUND_SAMPLES_PER_FRAME * 2 + 4096];
   int i;

   input_poll_cb();
   for (i = 0; i < 2; i++)
   {
      rcade_ends[i].poll();
      rcade_ends[i].sounds = 0;
   }
   for (int t = 0; t < LINK_FRAME; t += LINK_TURN)
   {
      rcade_ends[0].turn();
      rcade_ends[1].turn();
   }
   rcade_link_frames++;

   /* picture */
   if (rcade_link_ctl.view != rcade_link_shown)
      rcade_link_geometry();
   if (rcade_link_shown == 2)
   {
      for (int y = 0; y < VIDEO_HEIGHT; y++)
         for (i = 0; i < 2; i++)
            memcpy(both + y * 2 * LINK_PITCH + i * GB_SCREEN_WIDTH, rcade_ends[i].done + y * LINK_PITCH,
                   GB_SCREEN_WIDTH * sizeof(both[0]));
      video_cb(both, 2 * GB_SCREEN_WIDTH, VIDEO_HEIGHT, 2 * LINK_PITCH * sizeof(both[0]));
   }
   else
   {
      memcpy(video_buf, rcade_ends[rcade_link_shown & 1].done, sizeof(rcade_ends[0].done));
      if (blend_frames)
         blend_frames();
      video_cb(video_buf, VIDEO_WIDTH, VIDEO_HEIGHT, VIDEO_PITCH * sizeof(gambatte::video_pixel_t));
   }

   /* sound: one machine, or both at half volume each */
   const gambatte::uint_least32_t *snd = mix;
   unsigned n;
   if ((rcade_link_ctl.sound & 3) == 3)
   {
      const int16_t *a = (const int16_t*)rcade_ends[0].sound, *b = (const int16_t*)rcade_ends[1].sound;
      int16_t *m = (int16_t*)mix;
      n = std::min(rcade_ends[0].sounds, rcade_ends[1].sounds);
      for (unsigned k = 0; k < 2 * n; k++)
         m[k] = (a[k] + b[k]) / 2;
   }
   else if (rcade_link_ctl.sound & 3)
   {
      i   = (rcade_link_ctl.sound & 2) ? 1 : 0;
      snd = rcade_ends[i].sound;
      n   = rcade_ends[i].sounds;
   }
   else
   {
      n = SOUND_SAMPLES_PER_FRAME;
      memset(mix, 0, n * sizeof(mix[0]));
   }
   while (n)
   {
      unsigned part = std::min(n, (unsigned)SOUND_SAMPLES_PER_RUN);
      if (use_cc_resampler)
         CC_renderaudio((audio_frame_t*)snd, part);
      else
      {
         blipper_renderaudio((const int16_t*)snd, part);
         audio_out_buffer_read_blipper(blipper_read_avail(resampler_l));
      }
      snd += part;
      n   -= part;
   }
   audio_upload_samples();

   bool updated = false;
   if (environ_cb(RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE, &updated) && updated)
   {
      check_variables(false);
      rcade_gb = &rcade_gb2;
      check_variables(false);
      rcade_gb = &rcade_gb1;
   }
}

/* states: both machines, then what is on the cable between them */
#define LINK_TRAILER 64
static size_t rcade_link_size(void) { return rcade_gb1.stateSize() + rcade_gb2.stateSize() + LINK_TRAILER; }
static void rcade_link_save(uint8_t *d)
{
   rcade_gb1.saveState(d);
   d += rcade_gb1.stateSize();
   rcade_gb2.saveState(d);
   d += rcade_gb2.stateSize();
   memset(d, 0, LINK_TRAILER);
   memcpy(d, &rcade_link_base, 8);
   memcpy(d + 8, &rcade_link_frames, 8);
   for (int i = 0; i < 2; i++)
   {
      LinkEnd &e = rcade_ends[i];
      int32_t ahead = e.ahead;
      uint8_t *p = d + 16 + i * 16;
      memcpy(p, &ahead, 4);
      p[7] = e.machine->linkByte();
      p[8] = e.machine->linkFast();
   }
}
static void rcade_link_load(const uint8_t *d)
{
   const uint8_t *t = d + rcade_gb1.stateSize() + rcade_gb2.stateSize();
   memcpy(&rcade_link_base, t, 8);
   memcpy(&rcade_link_frames, t + 8, 8);
   for (int i = 0; i < 2; i++)
   {
      LinkEnd &e = rcade_ends[i];
      int32_t ahead;
      const uint8_t *p = t + 16 + i * 16;
      memcpy(&ahead, p, 4);
      e.ahead = ahead;
      e.machine->setLinkByte(p[7], p[8] != 0);   /* before the state: loading counts the bits left with it */
   }
   rcade_gb1.loadState(d);
   rcade_gb2.loadState(d + rcade_gb1.stateSize());
}

static void rcade_link_reset(void)
{
   rcade_link_frames = 0;
   rcade_ends[0].reset();
   rcade_ends[1].reset();
   /* Two real Game Boys are never switched on at the same moment. Started in step,
    * the same game's code keeps both frames in step, and games that settle who
    * drives the cable by trying once a frame (Pokémon's Cable Club) collide every
    * time until they give up. Half a frame apart, as in life. */
   rcade_ends[1].ahead = -(LINK_FRAME / 2);
}

/* /rcade_link (see cores/patches/gambatte.py): the second machine and its game */
static bool rcade_link_boot(unsigned flags)
{
   char path[1024] = "", clock[64] = "";
   std::vector<char> rom;
   FILE *f = fopen("/rcade_link", "rb");
   if (!f)
      return false;
   if (!fgets(path, sizeof(path), f)) path[0] = 0;
   if (!fgets(clock, sizeof(clock), f)) clock[0] = 0;
   fclose(f);
   path[strcspn(path, "\r\n")] = 0;
   f = fopen(path, "rb");
   if (!f)
   {
      gambatte_log(RETRO_LOG_ERROR, "Link cable: no game at %s\n", path);
      return false;
   }
   fseek(f, 0, SEEK_END);
   long size = ftell(f);
   fseek(f, 0, SEEK_SET);
   rom.resize(size > 0 ? size : 0);
   bool ok = size >= 0x150 && fread(&rom[0], 1, size, f) == (size_t)size;
   fclose(f);
   if (!ok)
      return false;

   rcade_link_base = strtoull(clock, NULL, 10);
   if (!rcade_link_base)
      rcade_link_base = (uint64_t)std::time(0);
   rcade_link_ctl.view = 0;
   rcade_link_ctl.sound = 1;
   rcade_link_ctl.unplugged = 0;
   for (int i = 0; i < 2; i++)
   {
      LinkEnd &e = rcade_ends[i];
      e.machine = i ? &rcade_gb2 : &rcade_gb1;
      e.peer    = &rcade_ends[1 - i];
      e.port    = i;
      e.buttons = 0;
      memset(e.draw, 0xFF, sizeof(e.draw));
      memset(e.done, 0xFF, sizeof(e.done));
   }

   /* the second machine gets the same options; palettes follow its own game's name */
   char name1[sizeof(internal_game_name)];
   memcpy(name1, internal_game_name, sizeof(name1));
   memset(internal_game_name, 0, sizeof(internal_game_name));
   memcpy(internal_game_name, &rom[0x134], sizeof(internal_game_name) - 1);
   rcade_gb2.setBootloaderGetter(get_bootloader_from_file);
   rcade_gb = &rcade_gb2;
   ok = rcade_gb2.load(&rom[0], rom.size(), flags) == 0;
   if (ok)
      check_variables(true);
   memcpy(internal_game_name, name1, sizeof(name1));
   rcade_gb = &rcade_gb1;
   if (!ok)
      return false;

   rcade_link = true;
   for (int i = 0; i < 2; i++)
   {
      rcade_ends[i].machine->setInputGetter(&rcade_ends[i]);
      rcade_ends[i].machine->setSerialIO(&rcade_ends[i]);
   }
   rcade_link_reset();
   /* the first machine started before the clock was set */
   rcade_gb1.reset();
   rcade_gb2.reset();
   gambatte_log(RETRO_LOG_INFO, "Link cable: second game %s\n", path);
   return true;
}

void retro_get_system_info(struct retro_system_info *info)
{
""")
p = root / LR
p.write_text(p.read_text().replace("\nstatic char internal_game_name[17];\n", "\n", 2).replace(
    "static void check_variables(bool startup);\n", "static void check_variables(bool startup);\nstatic char internal_game_name[17];\n", 1))
edit(LR, "#include <algorithm>\n", "#include <algorithm>\n#include <vector>\n")
edit(LR, "   rom_path = info->path ? info->path : \"\";\n", "   rcade_link = false;\n   rom_path = info->path ? info->path : \"\";\n")
edit(LR, "   audio_resampler_init(true);\n\n   unsigned sramlen", f"""   audio_resampler_init(true);
   {{   /* {LINK} */
      FILE *lf = fopen("/rcade_link", "rb");
      if (lf)
      {{
         fclose(lf);
         if (!rcade_link_boot(flags))
            return false;
      }}
   }}

   unsigned sramlen""")
edit(LR, "   rom_loaded = false;\n}\n\nunsigned retro_get_region()", """   rom_loaded = false;
   if (rcade_link)
   {
      rcade_link = false;
      rcade_gb1.setInputGetter(&gb_input);
      rcade_gb1.setSerialIO(NULL);
   }
}

unsigned retro_get_region()""")
edit(LR, "   info->geometry.max_width    = VIDEO_WIDTH;\n", "   info->geometry.max_width    = rcade_link ? 2 * VIDEO_WIDTH : VIDEO_WIDTH;\n")
edit(LR, "void retro_run()\n{\n", "void retro_run()\n{\n   if (rcade_link)\n   {\n      rcade_link_run();\n      return;\n   }\n")
edit(LR, "void retro_reset()\n{\n", """static void rcade_reset_one(void);
void retro_reset()
{
   rcade_reset_one();
   if (rcade_link)
   {
      rcade_gb = &rcade_gb2;
      rcade_reset_one();
      rcade_gb = &rcade_gb1;
      rcade_link_reset();
   }
}

static void rcade_reset_one(void)
{
""")
edit(LR, "size_t retro_serialize_size(void)\n{\n", "size_t retro_serialize_size(void)\n{\n   if (rcade_link)\n      return rcade_link_size();\n")
edit(LR, "   gb.saveState(data);\n", "   if (rcade_link)\n   {\n      rcade_link_save((uint8_t*)data);\n      return true;\n   }\n   gb.saveState(data);\n")
edit(LR, "   gb.loadState(data);\n", "   if (rcade_link)\n   {\n      rcade_link_load((const uint8_t*)data);\n      return true;\n   }\n   gb.loadState(data);\n")
edit(LR, "void *retro_get_memory_data(unsigned id)\n{\n", """static void *rcade_memory_data(unsigned id);
static size_t rcade_memory_size(unsigned id);
void *retro_get_memory_data(unsigned id)
{
   if (!rom_loaded || !rcade_link || id < 0x100)
      return rcade_memory_data(id);
   if (id == 0x200 || id == 0x201)
      return rcade_ends[id & 1].done;
   if (id == 0x210)
      return &rcade_link_ctl;
   rcade_gb = &rcade_gb2;
   void *p = rcade_memory_data(id - 0x100);
   rcade_gb = &rcade_gb1;
   return p;
}

size_t retro_get_memory_size(unsigned id)
{
   if (!rom_loaded || !rcade_link || id < 0x100)
      return rcade_memory_size(id);
   if (id == 0x200 || id == 0x201)
      return sizeof(rcade_ends[0].done);
   if (id == 0x210)
      return sizeof(rcade_link_ctl);
   if (id == 0x220 || id == 0x221)     /* a state is both machines', one after the other: how long each is */
      return (id & 1 ? rcade_gb2 : rcade_gb1).stateSize();
   rcade_gb = &rcade_gb2;
   size_t n = rcade_memory_size(id - 0x100);
   rcade_gb = &rcade_gb1;
   return n;
}

static void *rcade_memory_data(unsigned id)
{
""")
edit(LR, "\nsize_t retro_get_memory_size(unsigned id)\n{\n   if (rom_loaded) switch", "\nstatic size_t rcade_memory_size(unsigned id)\n{\n   if (rom_loaded) switch")

# everything written for the one machine now works on the selected one
p = root / LR
p.write_text(re.sub(r"\bgb\.(?=\w+\()", "rcade_gb->", p.read_text()))

print("patched", root.parent)
