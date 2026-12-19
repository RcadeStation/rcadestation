#!/usr/bin/env python3
"""Exact save states for mGBA (RcadeStation rollback netplay).

1. The GB-style sound channels are updated lazily: they are only brought up to
   the present when something touches them. A save state stores them as they
   happen to be, so two machines in the very same emulated moment can save
   different bytes (and their desync check fails). Bring them up to date
   before saving; that is exactly what the next access would do anyway.

2. The cartridge clock (Pokemon Ruby/Sapphire/Emerald...) reads the computer's
   clock. In a sync game (the player page writes the file /rcade_netplay
   before the core boots) it follows emulated time instead: a fixed start plus
   the frames run so far, the same on every machine. mGBA always gives the
   cartridge its own clock source (core->rtc), so that source is switched to
   its "fake epoch" mode, which counts emulated time from a set start.

3. The sound channels' present output levels (ch1-ch4 .sample in gb/audio.c)
   and channel 1's sweep countdown (ch1.sweep.step) are not saved, and loading
   leaves them as they were, so the sound after a rewind differs (and so do
   later saves). They go into the state's reserved words, marked RCX1 (states
   without the mark load as before).

4. The serial port's transfer timer is saved even when idle (its last, stale
   time), but loading only restores it when a transfer is running, so the
   next save after a rewind differs. Restore the stale time too. Loading RCNT
   also keeps its low bits (the cable's lines) from before, and SIODATA8 /
   SIOMLT_SEND is written back through the serial mode from before loading,
   which can refuse it. Load both as saved. SIOMLT_SEND (= SIODATA8) isn't in
   mGBA's table of registers to save at all, so save it too: without that it
   loaded back as 0, and a game that writes its next word to send and then
   crosses a frame boundary (every frame in a sync game) sent 0 instead.
   Pokemon Ruby/Sapphire/Emerald's Cable Club never saw a partner.

5. A saved BIOS prefetch of 0 (a game that hasn't called the BIOS yet) was not
   loaded back, so the value from before loading stayed. Always load it.

6. Link cable: two Game Boy Advances in one core, joined by the cable. See the
   second half of this file. Only active when the page wrote /rcade_link before
   the core boots; a normal game runs and saves exactly as without it.

Usage: python3 mgba.py /path/to/mgba
"""
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "src"
TAG = "RcadeStation: netplay-exact"


def edit(rel, old, new):
    p = root / rel
    s = p.read_text()
    if new in s:
        return
    if old not in s:
        sys.exit(f"patch point not found in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


edit("gba/serialize.c", "\tGBAAudioSerialize(&gba->audio, state);\n",
     f"\tGBAudioRun(&gba->audio.psg, mTimingCurrentTime(&gba->timing), 0xF);\t// {TAG}\n"
     "\tGBAAudioSerialize(&gba->audio, state);\n")

edit("gba/audio.c", "\tGBAudioPSGSerialize(&audio->psg, &state->audio.psg, &state->audio.flags);\n",
     "\tGBAudioPSGSerialize(&audio->psg, &state->audio.psg, &state->audio.flags);\n"
     f"\t{{\t// {TAG}: the channels' output levels\n"
     "\t\tuint8_t lv[4] = { (uint8_t) audio->psg.ch1.sample, (uint8_t) audio->psg.ch2.sample, (uint8_t) audio->psg.ch3.sample, (uint8_t) audio->psg.ch4.sample };\n"
     "\t\tuint32_t v;\n\t\tmemcpy(&v, lv, 4);\n"
     "\t\tSTORE_32(0x31584352, 0, &state->reserved[0]);\n\t\tSTORE_32(v, 0, &state->reserved[1]);\n"
     "\t\tSTORE_32(audio->psg.ch1.sweep.step, 0, &state->reserved[2]);\n\t}\n")
edit("gba/audio.c", "\tGBAudioPSGDeserialize(&audio->psg, &state->audio.psg, &state->audio.flags);\n",
     "\tGBAudioPSGDeserialize(&audio->psg, &state->audio.psg, &state->audio.flags);\n"
     f"\t{{\t// {TAG}: the channels' output levels (RCX1 states)\n"
     "\t\tuint32_t mark, v;\n\t\tLOAD_32(mark, 0, &state->reserved[0]);\n"
     "\t\tif (mark == 0x31584352) {\n\t\t\tuint8_t lv[4];\n\t\t\tLOAD_32(v, 0, &state->reserved[1]);\n\t\t\tmemcpy(lv, &v, 4);\n"
     "\t\t\taudio->psg.ch1.sample = (int8_t) lv[0];\n\t\t\taudio->psg.ch2.sample = (int8_t) lv[1];\n"
     "\t\t\taudio->psg.ch3.sample = (int8_t) lv[2];\n\t\t\taudio->psg.ch4.sample = (int8_t) lv[3];\n"
     "\t\t\tLOAD_32(v, 0, &state->reserved[2]);\n\t\t\taudio->psg.ch1.sweep.step = (int) v;\n\t\t}\n\t}\n")

edit("gba/cart/gpio.c", "\tif ((hw->p->memory.io[GBA_REG(SIOCNT)] & 0x0080) && when < 0x20000) {\n\t\tmTimingSchedule(&hw->p->timing, &hw->p->sio.completeEvent, when);\n\t}\n",
     "\tif ((hw->p->memory.io[GBA_REG(SIOCNT)] & 0x0080) && when < 0x20000) {\n\t\tmTimingSchedule(&hw->p->timing, &hw->p->sio.completeEvent, when);\n"
     f"\t}} else {{\t// {TAG}: idle, but saved: keep it as it was\n\t\thw->p->sio.completeEvent.when = when + mTimingCurrentTime(&hw->p->timing);\n\t}}\n")

edit("gba/io.c", "\tGBASIOWriteRCNT(&gba->sio, gba->memory.io[GBA_REG(RCNT)]);\n",
     "\tGBASIOWriteRCNT(&gba->sio, gba->memory.io[GBA_REG(RCNT)]);\n"
     f"\tgba->sio.rcnt = gba->memory.io[GBA_REG(RCNT)];\t// {TAG}: all of it, as saved\n"
     "\tLOAD_16(gba->memory.io[GBA_REG(SIOMLT_SEND)], GBA_REG_SIOMLT_SEND, state->io);\n")

edit("gba/io.c", "\tSTORE_32(gba->memory.dmaTransferRegister, 0, &state->dmaTransferRegister);\n",
     f"\tSTORE_16(gba->memory.io[GBA_REG(SIOMLT_SEND)], GBA_REG_SIOMLT_SEND, state->io);\t// {TAG}: not in the table of registers to save, but loaded back\n"
     "\tSTORE_32(gba->memory.dmaTransferRegister, 0, &state->dmaTransferRegister);\n")

edit("gba/serialize.c", "\tif (state->biosPrefetch) {\n\t\tLOAD_32(gba->memory.biosPrefetch, 0, &state->biosPrefetch);\n\t}\n",
     f"\tLOAD_32(gba->memory.biosPrefetch, 0, &state->biosPrefetch);\t// {TAG}: 0 too\n")

edit("platform/libretro/libretro.c", "\tmCoreInitConfig(core, NULL);\n\tcore->init(core);\n",
     f"\tmCoreInitConfig(core, NULL);\n\tcore->init(core);\n\trcade_rtc(core);\t// {TAG}\n")
edit("platform/libretro/libretro.c", "bool retro_load_game(const struct retro_game_info* game) {\n\tstruct VFile* rom;\n",
     f"bool rcade_mgba_netplay = false;\t// {TAG}: a sync game\n"
     "uint64_t rcade_mgba_link_base = 0;\t// a link game: both cartridge clocks start here (unix seconds)\n"
     "/* a sync game's cartridge clock: emulated time from a fixed start, the same on every machine */\n"
     "static void rcade_rtc(struct mCore* c) {\n"
     "\tif (rcade_mgba_link_base || rcade_mgba_netplay) {\n"
     "\t\tc->rtc.override = RTC_FAKE_EPOCH;\n"
     "\t\tc->rtc.value = (int64_t) (rcade_mgba_link_base ? rcade_mgba_link_base : 978307200ULL) * 1000;   /* or 2001-01-01 */\n"
     "\t}\n}\n\n"
     "bool retro_load_game(const struct retro_game_info* game) {\n\tstruct VFile* rom;\n"
     "\t{ FILE* rf = fopen(\"/rcade_netplay\", \"rb\"); rcade_mgba_netplay = rf != NULL; if (rf) fclose(rf); }\n")



# ---------------------------------------------------------------- link cable
# The same design as the Game Boy one (cores/patches/gambatte.py): both GBAs run
# inside this one core, on every player's machine, so a link game is an ordinary
# rollback game: only buttons travel, and the cable itself has no lag. Player 1's
# machine is the game the page loads; the page writes /rcade_link before boot:
#     line 1: path of the second machine's game
#     line 2: clock both cartridges start from (unix seconds)
# The page reaches the rest through retro_get_memory_data/size (_rcade_memory_ptr):
#     0x100        the second machine's save memory (0x102: its work RAM)
#     0x200, 0x201 the two machines' finished pictures (RGB565, 256 pixels a line, 240x160)
#     0x210        LinkControl {view 0/1/2, sound bits, unplugged}: never in states
#     0x220, 0x221 sizes only: each machine's part of a state
#     0x222, 0x223 sizes only: where each machine's save memory sits in a state
# mGBA's own lockstep driver (gba/sio/lockstep.c) is built for one thread per
# machine and keeps its timing outside save states, so it can't be rewound; the
# small driver below joins the two machines directly instead.
LINK = "RcadeStation: link cable"   # (RCADE_LINK: cores/build.sh marks the core report "link": true)

# GBASIOWriteSIOCNT asks the driver to start before it stores the new SIOCNT; the
# driver needs the new one (which side drives the clock in normal mode)
edit("gba/sio.c", "static void _sioFinish(struct mTiming* timing, void* user, uint32_t cyclesLate);\n",
     "static void _sioFinish(struct mTiming* timing, void* user, uint32_t cyclesLate);\n"
     f"uint16_t rcade_sio_value;\t// {LINK}: the SIOCNT being written (platform/libretro/libretro.c)\n")
p = root / "gba/sio.c"
s = p.read_text()
n = s.count("\t\t\t\t_startTransfer(sio);\n") + s.count("\t\t\t_startTransfer(sio);\n")
s = s.replace("\t\t\t\tsio->rcnt = GBASIORegisterRCNTClearSc(sio->rcnt);\n\t\t\t\t_startTransfer(sio);\n",
              "\t\t\t\tsio->rcnt = GBASIORegisterRCNTClearSc(sio->rcnt);\n\t\t\t\trcade_sio_value = value;\n\t\t\t\t_startTransfer(sio);\n", 1)
s = s.replace("\t\tif (GBASIONormalIsStart(value) && !GBASIONormalIsStart(sio->siocnt)) {\n\t\t\t_startTransfer(sio);\n",
              "\t\tif (GBASIONormalIsStart(value) && !GBASIONormalIsStart(sio->siocnt)) {\n\t\t\trcade_sio_value = value;\n\t\t\t_startTransfer(sio);\n", 1)
if s.count("rcade_sio_value = value;") != 2:
    sys.exit("patch point not found in gba/sio.c: _startTransfer")
p.write_text(s)

LR = "platform/libretro/libretro.c"
edit(LR, "unsigned retro_api_version(void) {\n", r"""/* ---- RcadeStation: link cable (cores/patches/mgba.py) -------------------- */
#include <mgba/internal/arm/arm.h>
#include <mgba/internal/gba/io.h>
#include <mgba/internal/gba/serialize.h>
#include <mgba/internal/gba/sio.h>
#include <mgba-util/memory.h>
#include <time.h>

extern uint16_t rcade_sio_value;
extern uint64_t rcade_mgba_link_base;     /* both cartridge clocks start here; 0: not a link game */
static void rcade_rtc(struct mCore* c);
static bool rcade_link = false;
static bool rcade_link_loading = false;

/* Set by the page at any time; never part of a state, so each player has their own. */
struct RcadeLinkControl {
	int32_t view;       /* 0, 1: that machine's screen; 2: both, side by side */
	int32_t sound;      /* bit 0: machine 1, bit 1: machine 2 */
	int32_t unplugged;  /* the other player is gone: the cable hangs loose */
};
static struct RcadeLinkControl rcade_link_ctl;
static int rcade_link_shown = 0;           /* the view the frontend knows about */

#define LINK_TURN  512                     /* the machines take turns at most this many cycles long (a transfer takes 3140 or more) */
/* Machine 2 was switched on a little later (two real ones never start
 * together): 194 lines, so it is in its vertical blank whenever machine 1
 * finishes a frame. States load there, every frame in a sync game, and loading
 * resets mGBA's picture drawing (its windows, layer switch-on delays): with half
 * a frame (machine 2 at line 46) the rest of machine 2's picture lost them, and
 * Pokemon's overworld was black below the top quarter. */
#define LINK_LAG   (194 * VIDEO_HORIZONTAL_LENGTH)
#define LINK_W     240
#define LINK_H     160
#define LINK_SAVE  GBA_SIZE_FLASH1M        /* each machine's save memory in a state: the most there can be */
#define LINK_TRAILER 128

struct RcadeLinkEnd {
	struct GBASIODriver d;     /* first: the GBA's serial port calls us with &d */
	int id;
	struct RcadeLinkEnd* peer;
	struct mCore* core;
	struct GBA* gba;
	enum GBASIOMode mode;
	struct mTimingEvent turn;  /* ends this machine's turn (see _rcadeLinkFrame) */
	bool sent;                 /* took part in the transfer in flight */
	uint32_t normal;           /* normal mode: what this side shifted out */
	mColor done[VIDEO_WIDTH_MAX * LINK_H];
};
static struct RcadeLinkEnd rcade_ends[2];
static uint16_t rcade_link_multi[4];       /* multiplayer mode: the four words, taken at the start */
static bool rcade_link_both;               /* normal mode: both sides were shifting */
static struct mCore* rcade_core2;
static void* rcade_savedata2;
static void* rcade_rom2;
static size_t rcade_rom2_size;
static mColor* rcade_draw2;
static struct mAudioBuffer rcade_mix;

static bool _rlPlugged(void) {
	return rcade_link && !rcade_link_ctl.unplugged;
}

static bool _rlNormal(enum GBASIOMode mode) {
	return mode == GBA_SIO_NORMAL_8 || mode == GBA_SIO_NORMAL_32;
}

/* SD: every machine on the cable is in multiplayer mode */
static void _rlReady(void) {
	bool ready = !_rlPlugged() || (rcade_ends[0].mode == GBA_SIO_MULTI && rcade_ends[1].mode == GBA_SIO_MULTI);
	int i;
	for (i = 0; i < 2; ++i) {
		struct GBASIO* sio = &rcade_ends[i].gba->sio;
		if (rcade_ends[i].mode == GBA_SIO_MULTI) {
			sio->siocnt = GBASIOMultiplayerSetReady(sio->siocnt, ready);
			sio->rcnt = GBASIORegisterRCNTSetSd(sio->rcnt, ready);
		}
	}
}

static void _rlReset(struct GBASIODriver* driver) {
	struct RcadeLinkEnd* e = (struct RcadeLinkEnd*) driver;
	e->sent = false;
	e->normal = 0;
}

static void _rlSetMode(struct GBASIODriver* driver, enum GBASIOMode mode) {
	struct RcadeLinkEnd* e = (struct RcadeLinkEnd*) driver;
	e->mode = mode;
	if (!rcade_link_loading) {
		_rlReady();
	}
}

static bool _rlHandlesMode(struct GBASIODriver* driver, enum GBASIOMode mode) {
	UNUSED(driver);
	return mode == GBA_SIO_MULTI || _rlNormal(mode);
}

static int _rlConnected(struct GBASIODriver* driver) {
	UNUSED(driver);
	return _rlPlugged() ? 1 : 0;
}

static int _rlDeviceId(struct GBASIODriver* driver) {
	struct RcadeLinkEnd* e = (struct RcadeLinkEnd*) driver;
	return _rlPlugged() ? e->id : 0;
}

/* normal mode: SI is the other side's SO (high, "not ready", with nobody there) */
static uint16_t _rlWriteSIOCNT(struct GBASIODriver* driver, uint16_t value) {
	struct RcadeLinkEnd* e = (struct RcadeLinkEnd*) driver;
	struct RcadeLinkEnd* p = e->peer;
	if (_rlNormal(e->mode)) {
		bool there = _rlPlugged() && _rlNormal(p->mode);
		value = GBASIONormalSetSi(value, there ? GBASIONormalGetIdleSo(p->gba->sio.siocnt) : 1);
		if (there) {
			p->gba->sio.siocnt = GBASIONormalSetSi(p->gba->sio.siocnt, GBASIONormalGetIdleSo(value));
		}
	}
	return value;
}

static uint16_t _rlWriteRCNT(struct GBASIODriver* driver, uint16_t value) {
	UNUSED(driver);
	return value;
}

/* the other machine's transfer ends at the same moment (it is at most a turn away in time) */
static void _rlFollow(struct RcadeLinkEnd* e, struct RcadeLinkEnd* p, int32_t cycles) {
	uint32_t te = (uint32_t) mTimingCurrentTime(&e->gba->timing) + (e->id ? LINK_LAG : 0);
	uint32_t tp = (uint32_t) mTimingCurrentTime(&p->gba->timing) + (p->id ? LINK_LAG : 0);
	int32_t when = cycles + (int32_t) (te - tp);
	if (when < 1) {
		when = 1;
	}
	mTimingDeschedule(&p->gba->timing, &p->gba->sio.completeEvent);
	mTimingSchedule(&p->gba->timing, &p->gba->sio.completeEvent, when);
}

static uint32_t _rlNormalData(struct RcadeLinkEnd* e) {
	uint16_t* io = e->gba->memory.io;
	if (e->mode == GBA_SIO_NORMAL_8) {
		return io[GBA_REG(SIODATA8)] & 0xFF;
	}
	return io[GBA_REG(SIODATA32_LO)] | ((uint32_t) io[GBA_REG(SIODATA32_HI)] << 16);
}

/* false: this side waits for the other one's clock */
static bool _rlStart(struct GBASIODriver* driver) {
	struct RcadeLinkEnd* e = (struct RcadeLinkEnd*) driver;
	struct RcadeLinkEnd* p = e->peer;
	struct GBASIO* sio = &e->gba->sio;
	struct GBASIO* psio = &p->gba->sio;
	if (e->mode == GBA_SIO_MULTI) {
		if (_rlDeviceId(driver)) {
			return false;
		}
		rcade_link_multi[0] = e->gba->memory.io[GBA_REG(SIOMLT_SEND)];
		rcade_link_multi[1] = rcade_link_multi[2] = rcade_link_multi[3] = 0xFFFF;
		e->sent = true;
		p->sent = false;
		if (_rlPlugged() && p->mode == GBA_SIO_MULTI) {
			rcade_link_multi[1] = p->gba->memory.io[GBA_REG(SIOMLT_SEND)];
			psio->siocnt = GBASIOMultiplayerFillBusy(psio->siocnt);
			psio->rcnt = GBASIORegisterRCNTClearSc(psio->rcnt);
			p->sent = true;
			_rlFollow(e, p, GBASIOTransferCycles(GBA_SIO_MULTI, sio->siocnt, 1));
		}
		return true;
	}
	if (!_rlNormal(e->mode) || !GBASIONormalIsSc(rcade_sio_value)) {
		return false;   /* an external clock: the other side drives */
	}
	e->normal = _rlNormalData(e);
	e->sent = true;
	p->sent = false;
	rcade_link_both = false;
	if (_rlPlugged() && p->mode == e->mode && GBASIONormalIsStart(psio->siocnt) && !GBASIONormalIsSc(psio->siocnt)) {
		p->normal = _rlNormalData(p);
		p->sent = true;
		rcade_link_both = true;
		_rlFollow(e, p, GBASIOTransferCycles(e->mode, sio->siocnt, 1));
	}
	return true;
}

static void _rlFinishMultiplayer(struct GBASIODriver* driver, uint16_t data[4]) {
	struct RcadeLinkEnd* e = (struct RcadeLinkEnd*) driver;
	if (e->sent) {
		memcpy(data, rcade_link_multi, sizeof(rcade_link_multi));
	} else {
		memset(data, 0xFF, sizeof(rcade_link_multi));
	}
	e->sent = false;
}

static uint32_t _rlFinishNormal(struct RcadeLinkEnd* e) {
	uint32_t v = e->sent && rcade_link_both ? e->peer->normal : 0xFFFFFFFF;
	e->sent = false;
	return v;
}

static uint8_t _rlFinishNormal8(struct GBASIODriver* driver) {
	return _rlFinishNormal((struct RcadeLinkEnd*) driver);
}

static uint32_t _rlFinishNormal32(struct GBASIODriver* driver) {
	return _rlFinishNormal((struct RcadeLinkEnd*) driver);
}

/* a turn ends: the run loop comes back, and the machine further behind goes next */
static void _rlTurn(struct mTiming* timing, void* context, uint32_t cyclesLate) {
	UNUSED(cyclesLate);
	struct RcadeLinkEnd* e = context;
	e->gba->earlyExit = true;
	mTimingSchedule(timing, &e->turn, LINK_TURN);
}

/* after a power-on or reset of both machines */
static void _rlAfterReset(void) {
	int i;
	memset(rcade_link_multi, 0xFF, sizeof(rcade_link_multi));
	rcade_link_both = false;
	for (i = 0; i < 2; ++i) {
		struct RcadeLinkEnd* e = &rcade_ends[i];
		e->sent = false;
		e->normal = 0;
		e->mode = e->gba->sio.mode;
		mTimingDeschedule(&e->gba->timing, &e->turn);
		mTimingSchedule(&e->gba->timing, &e->turn, LINK_TURN);
	}
	_rlReady();
}

/* One frame of player 1's machine; the second one keeps pace, LINK_LAG
 * behind. Whichever is further behind in time runs next, never by more than a
 * turn, and only emulated time decides: every player's copy does the same. */
static void _rcadeLinkFrame(void) {
	struct GBA* g1 = rcade_ends[0].gba;
	struct GBA* g2 = rcade_ends[1].gba;
	uint32_t frame = g1->video.frameCounter;
	uint32_t start = (uint32_t) mTimingCurrentTime(&g1->timing);
	while (g1->video.frameCounter == frame && (uint32_t) mTimingCurrentTime(&g1->timing) - start < VIDEO_TOTAL_LENGTH + VIDEO_HORIZONTAL_LENGTH) {
		while ((int32_t) ((uint32_t) mTimingCurrentTime(&g1->timing) - (uint32_t) mTimingCurrentTime(&g2->timing) - LINK_LAG) > 0) {
			uint32_t f2 = g2->video.frameCounter;
			ARMRunLoop(g2->cpu);
			if (g2->video.frameCounter != f2) {
				memcpy(rcade_ends[1].done, rcade_draw2, sizeof(rcade_ends[1].done));
			}
		}
		ARMRunLoop(g1->cpu);
	}
	memcpy(rcade_ends[0].done, outputBuffer, sizeof(rcade_ends[0].done));
}

static void _rlGeometry(void) {
	struct retro_game_geometry g;
	rcade_link_shown = rcade_link_ctl.view;
	g.base_width = rcade_link_shown == 2 ? 2 * LINK_W : LINK_W;
	g.base_height = LINK_H;
	g.max_width = 2 * LINK_W;
	g.max_height = LINK_H;
	g.aspect_ratio = (float) g.base_width / (float) LINK_H;
	environCallback(RETRO_ENVIRONMENT_SET_GEOMETRY, &g);
}

static uint16_t _rlKeys(unsigned port) {
	uint16_t keys = 0;
	unsigned i;
	for (i = 0; i < sizeof(keymap) / sizeof(*keymap); ++i) {
		keys |= (!!inputCallback(port, RETRO_DEVICE_JOYPAD, 0, keymap[i])) << i;
	}
	return keys;
}

static void rcade_link_run(void) {
	static mColor both[2 * LINK_W * LINK_H];
	static int16_t a[2 * 4096], b[2 * 4096];
	int i;

	inputPollCallback();
	bool updated = false;
	environCallback(RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE, &updated);   /* a link game keeps the options it started with */
	core->setKeys(core, _rlKeys(0));
	rcade_core2->setKeys(rcade_core2, _rlKeys(1));

	_rcadeLinkFrame();

	/* picture */
	if (rcade_link_ctl.view != rcade_link_shown) {
		_rlGeometry();
	}
	if (rcade_link_shown == 2) {
		int y;
		for (y = 0; y < LINK_H; ++y) {
			for (i = 0; i < 2; ++i) {
				memcpy(both + y * 2 * LINK_W + i * LINK_W, rcade_ends[i].done + y * VIDEO_WIDTH_MAX, LINK_W * sizeof(mColor));
			}
		}
		videoCallback(both, 2 * LINK_W, LINK_H, 2 * LINK_W * sizeof(mColor));
	} else {
		videoCallback(rcade_ends[rcade_link_shown & 1].done, LINK_W, LINK_H, VIDEO_WIDTH_MAX * sizeof(mColor));
	}

	/* sound: one machine, or both at half volume each */
	struct mAudioBuffer* b1 = core->getAudioBuffer(core);
	struct mAudioBuffer* b2 = rcade_core2->getAudioBuffer(rcade_core2);
	int which = rcade_link_ctl.sound & 3;
	size_t n = mAudioBufferAvailable(which == 2 ? b2 : b1);
	if (which == 3 && mAudioBufferAvailable(b2) < n) {
		n = mAudioBufferAvailable(b2);
	}
	if (n > 4096) {
		n = 4096;
	}
	mAudioBufferRead(which == 2 ? b2 : b1, a, n);
	if (which == 3) {
		size_t k;
		mAudioBufferRead(b2, b, n);
		for (k = 0; k < 2 * n; ++k) {
			a[k] = (int16_t) (((int32_t) a[k] + b[k]) / 2);
		}
	} else {
		if (!which) {
			memset(a, 0, n * 2 * sizeof(int16_t));
		}
		mAudioBufferClear(which == 2 ? b1 : b2);
		if (which != 2) {
			mAudioBufferClear(b1);
		}
	}
	mAudioBufferWrite(&rcade_mix, a, n);
	if (mAudioBufferAvailable(&rcade_mix)) {
		unsigned rate = core->audioSampleRate(core);
		size_t room = audioSampleBufferSize / 2, produced;
		if (rate != targetSampleRate) {
			mAudioResamplerSetSource(&audioResampler, &rcade_mix, rate, true);
			mAudioResamplerProcess(&audioResampler);
			produced = mAudioBufferRead(&audioResampleBuffer, audioSampleBuffer, mAudioBufferAvailable(&audioResampleBuffer) < room ? mAudioBufferAvailable(&audioResampleBuffer) : room);
		} else {
			produced = mAudioBufferRead(&rcade_mix, audioSampleBuffer, mAudioBufferAvailable(&rcade_mix) < room ? mAudioBufferAvailable(&rcade_mix) : room);
		}
		if (produced) {
			audioCallback(audioSampleBuffer, produced);
		}
	}
}

/* states: both machines, both save memories, then what is on the cable between them */
static size_t rcade_link_size(void) {
	return core->stateSize(core) + rcade_core2->stateSize(rcade_core2) + 2 * LINK_SAVE + LINK_TRAILER;
}

static void rcade_link_save(uint8_t* d) {
	size_t s1 = core->stateSize(core), s2 = rcade_core2->stateSize(rcade_core2);
	int i;
	core->saveState(core, d);
	rcade_core2->saveState(rcade_core2, d + s1);
	memcpy(d + s1 + s2, savedata, LINK_SAVE);
	memcpy(d + s1 + s2 + LINK_SAVE, rcade_savedata2, LINK_SAVE);
	uint8_t* t = d + s1 + s2 + 2 * LINK_SAVE;
	memset(t, 0, LINK_TRAILER);
	memcpy(t, &rcade_mgba_link_base, 8);
	memcpy(t + 8, rcade_link_multi, 8);
	t[16] = rcade_link_both;
	for (i = 0; i < 2; ++i) {
		struct RcadeLinkEnd* e = &rcade_ends[i];
		struct GBA* g = e->gba;
		uint8_t* p = t + 32 + i * 32;
		int32_t turn = mTimingUntil(&g->timing, &e->turn);
		bool busy = mTimingIsScheduled(&g->timing, &g->sio.completeEvent);
		int32_t done = busy ? mTimingUntil(&g->timing, &g->sio.completeEvent) : 0;
		memcpy(p, &turn, 4);
		p[4] = busy;
		p[5] = e->sent;
		memcpy(p + 8, &done, 4);
		memcpy(p + 12, &e->normal, 4);
	}
}

static bool rcade_link_load(const uint8_t* d) {
	size_t s1 = core->stateSize(core), s2 = rcade_core2->stateSize(rcade_core2);
	int i;
	bool ok;
	rcade_link_loading = true;
	ok = core->loadState(core, d) && rcade_core2->loadState(rcade_core2, d + s1);
	memcpy(savedata, d + s1 + s2, LINK_SAVE);
	memcpy(rcade_savedata2, d + s1 + s2 + LINK_SAVE, LINK_SAVE);
	const uint8_t* t = d + s1 + s2 + 2 * LINK_SAVE;
	memcpy(&rcade_mgba_link_base, t, 8);
	rcade_rtc(core);	/* both cartridge clocks from the loaded base: each browser booted with its own time */
	rcade_rtc(rcade_core2);
	memcpy(rcade_link_multi, t + 8, 8);
	rcade_link_both = t[16];
	for (i = 0; i < 2; ++i) {
		struct RcadeLinkEnd* e = &rcade_ends[i];
		struct GBA* g = e->gba;
		const uint8_t* p = t + 32 + i * 32;
		int32_t turn, done;
		memcpy(&turn, p, 4);
		memcpy(&done, p + 8, 4);
		memcpy(&e->normal, p + 12, 4);
		e->sent = p[5];
		e->mode = g->sio.mode;
		mTimingDeschedule(&g->timing, &e->turn);
		mTimingSchedule(&g->timing, &e->turn, turn > 0 ? turn : 1);
		mTimingDeschedule(&g->timing, &g->sio.completeEvent);
		if (p[4]) {
			mTimingSchedule(&g->timing, &g->sio.completeEvent, done > 0 ? done : 0);
		}
	}
	rcade_link_loading = false;
	return ok;
}

static size_t _rlSaveSize(struct mCore* c) {
	struct GBA* g = c->board;
	return g->memory.savedata.type == GBA_SAVEDATA_AUTODETECT ? GBA_SIZE_FLASH1M : GBASavedataSize(&g->memory.savedata);
}

static void* rcade_link_memory(unsigned id, size_t* size) {
	size_t s1 = core->stateSize(core), s2 = rcade_core2->stateSize(rcade_core2);
	switch (id) {
	case 0x100:
		*size = _rlSaveSize(rcade_core2);
		return rcade_savedata2;
	case 0x102:
		*size = GBA_SIZE_EWRAM;
		return ((struct GBA*) rcade_core2->board)->memory.wram;
	case 0x200:
	case 0x201:
		*size = sizeof(rcade_ends[0].done);
		return rcade_ends[id & 1].done;
	case 0x210:
		*size = sizeof(rcade_link_ctl);
		return &rcade_link_ctl;
	case 0x220:
		*size = s1;
		return NULL;
	case 0x221:
		*size = s2;
		return NULL;
	case 0x222:
		*size = s1 + s2;
		return NULL;
	case 0x223:
		*size = s1 + s2 + LINK_SAVE;
		return NULL;
	}
	*size = 0;
	return NULL;
}

/* /rcade_link line 2: the time both cartridge clocks start from (rcade_rtc) */
static void rcade_link_clock(void) {
	char line[1024] = "";
	FILE* f = fopen("/rcade_link", "rb");
	rcade_mgba_link_base = 0;
	if (!f) {
		return;
	}
	if (fgets(line, sizeof(line), f) && fgets(line, sizeof(line), f)) {
		rcade_mgba_link_base = strtoull(line, NULL, 10);
	}
	fclose(f);
	if (!rcade_mgba_link_base) {
		rcade_mgba_link_base = (uint64_t) time(0);
	}
}

/* /rcade_link (see cores/patches/mgba.py): the second machine and its game */
static bool rcade_link_boot(void) {
	char path[1024] = "", clock[64] = "";
	int i;
	FILE* f = fopen("/rcade_link", "rb");
	if (!f) {
		return false;
	}
	if (!fgets(path, sizeof(path), f)) {
		path[0] = 0;
	}
	if (!fgets(clock, sizeof(clock), f)) {
		clock[0] = 0;
	}
	fclose(f);
	path[strcspn(path, "\r\n")] = 0;
	if (core->platform(core) != mPLATFORM_GBA) {
		if (logCallback) logCallback(RETRO_LOG_ERROR, "Link cable: only Game Boy Advance games\n");
		return false;
	}
	f = fopen(path, "rb");
	if (!f) {
		if (logCallback) logCallback(RETRO_LOG_ERROR, "Link cable: no game at %s\n", path);
		return false;
	}
	fseek(f, 0, SEEK_END);
	long size = ftell(f);
	fseek(f, 0, SEEK_SET);
	if (size <= 0) {
		fclose(f);
		return false;
	}
	rcade_rom2_size = size;
	rcade_rom2 = anonymousMemoryMap(size);
	bool ok = fread(rcade_rom2, 1, size, f) == (size_t) size;
	fclose(f);
	struct VFile* rom = ok ? VFileFromMemory(rcade_rom2, size) : NULL;
	rcade_core2 = rom ? mCoreFindVF(rom) : NULL;
	if (!rcade_core2 || rcade_core2->platform(rcade_core2) != mPLATFORM_GBA) {
		if (logCallback) logCallback(RETRO_LOG_ERROR, "Link cable: %s is not a Game Boy Advance game\n", path);
		if (rcade_core2) {
			rcade_core2->deinit(rcade_core2);
			rcade_core2 = NULL;
		}
		if (rom) {
			rom->close(rom);
		}
		mappedMemoryFree(rcade_rom2, rcade_rom2_size);
		rcade_rom2 = NULL;
		return false;
	}
	mCoreInitConfig(rcade_core2, NULL);
	rcade_core2->init(rcade_core2);
	rcade_rtc(rcade_core2);
	rcade_draw2 = malloc(VIDEO_BUFF_SIZE);
	memset(rcade_draw2, 0xFF, VIDEO_BUFF_SIZE);
	rcade_core2->setVideoBuffer(rcade_core2, rcade_draw2, VIDEO_WIDTH_MAX);
	rcade_savedata2 = anonymousMemoryMap(GBA_SIZE_FLASH1M);
	memset(rcade_savedata2, 0xFF, GBA_SIZE_FLASH1M);

	/* the second machine gets the same options and BIOS */
	struct mCore* first = core;
	core = rcade_core2;
	_reloadSettings();
	core = first;
	rcade_core2->loadROM(rcade_core2, rom);
#ifdef ENABLE_VFS
	{
		const char* sysDir = 0;
		char biosPath[PATH_MAX];
		environCallback(RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY, &sysDir);
		if (rcade_core2->opts.useBios && sysDir) {
			snprintf(biosPath, sizeof(biosPath), "%s%s%s", sysDir, PATH_SEP, "gba_bios.bin");
			struct VFile* bios = VFileOpen(biosPath, O_RDONLY);
			if (bios) {
				rcade_core2->loadBIOS(rcade_core2, bios, 0);
			}
		}
	}
#endif

	rcade_link_ctl.view = 0;
	rcade_link_ctl.sound = 1;
	rcade_link_ctl.unplugged = 0;
	rcade_link_shown = 0;
	mAudioBufferInit(&rcade_mix, 8192, 2);
	for (i = 0; i < 2; ++i) {
		struct RcadeLinkEnd* e = &rcade_ends[i];
		memset(&e->d, 0, sizeof(e->d));
		e->d.reset = _rlReset;
		e->d.setMode = _rlSetMode;
		e->d.handlesMode = _rlHandlesMode;
		e->d.connectedDevices = _rlConnected;
		e->d.deviceId = _rlDeviceId;
		e->d.writeSIOCNT = _rlWriteSIOCNT;
		e->d.writeRCNT = _rlWriteRCNT;
		e->d.start = _rlStart;
		e->d.finishMultiplayer = _rlFinishMultiplayer;
		e->d.finishNormal8 = _rlFinishNormal8;
		e->d.finishNormal32 = _rlFinishNormal32;
		e->id = i;
		e->peer = &rcade_ends[1 - i];
		e->core = i ? rcade_core2 : core;
		e->gba = e->core->board;
		e->mode = -1;
		e->turn.context = e;
		e->turn.name = "RcadeStation link turn";
		e->turn.callback = _rlTurn;
		e->turn.priority = 0xFF;
		memset(e->done, 0xFF, sizeof(e->done));
	}
	rcade_link = true;
	for (i = 0; i < 2; ++i) {
		GBASIOSetDriver(&rcade_ends[i].gba->sio, &rcade_ends[i].d);
	}
	if (logCallback) logCallback(RETRO_LOG_INFO, "Link cable: second game %s\n", path);
	return true;
}

/* with the first machine's deferred setup: power both on */
static void rcade_link_setup(void) {
	struct VFile* save = VFileFromMemory(rcade_savedata2, GBA_SIZE_FLASH1M);
	rcade_core2->reset(rcade_core2);
	if (!rcade_core2->loadSave(rcade_core2, save)) {
		save->close(save);
	}
	_rlAfterReset();
}

static void rcade_link_unload(void) {
	int i;
	if (!rcade_link) {
		return;
	}
	rcade_link = false;
	rcade_mgba_link_base = 0;
	for (i = 0; i < 2; ++i) {
		GBASIOSetDriver(&rcade_ends[i].gba->sio, NULL);
	}
	mCoreConfigDeinit(&rcade_core2->config);
	rcade_core2->deinit(rcade_core2);
	rcade_core2 = NULL;
	mappedMemoryFree(rcade_rom2, rcade_rom2_size);
	rcade_rom2 = NULL;
	mappedMemoryFree(rcade_savedata2, GBA_SIZE_FLASH1M);
	rcade_savedata2 = NULL;
	free(rcade_draw2);
	rcade_draw2 = NULL;
	mAudioBufferDeinit(&rcade_mix);
}

unsigned retro_api_version(void) {
""")

# hooks
edit(LR, "\tif (!core->loadSave(core, save)) {\n\t\tsave->close(save);\n\t}\n\tdeferredSetup = false;\n",
     "\tif (!core->loadSave(core, save)) {\n\t\tsave->close(save);\n\t}\n"
     f"\tif (rcade_link) {{\t// {LINK}\n\t\trcade_link_setup();\n\t}}\n\tdeferredSetup = false;\n")
edit(LR, "static void _setupMaps(struct mCore* core);\n",
     f"static void _setupMaps(struct mCore* core);\nstatic bool rcade_link;\t// {LINK}\nstatic void rcade_link_setup(void);\nstatic void rcade_link_clock(void);\n")
p = root / LR
s = p.read_text()
s = s.replace("\nstatic bool rcade_link = false;\nstatic bool rcade_link_loading", "\nstatic bool rcade_link_loading", 1)
p.write_text(s)
edit(LR, "\tinfo->geometry.max_width = width;\n",
     f"\tinfo->geometry.max_width = rcade_link ? 2 * width : width;\t// {LINK}: side by side\n")
edit(LR, "\tuint16_t keys;\n\tbool skipFrame = false;\n\n\tinputPollCallback();\n",
     f"\tif (rcade_link) {{\t// {LINK}\n\t\trcade_link_run();\n\t\treturn;\n\t}}\n"
     "\tuint16_t keys;\n\tbool skipFrame = false;\n\n\tinputPollCallback();\n")
edit(LR, "void retro_reset(void) {\n\tcore->reset(core);\n\tmRumbleIntegratorReset(&rumble);\n\t_setupMaps(core);\n",
     "void retro_reset(void) {\n\tcore->reset(core);\n\tmRumbleIntegratorReset(&rumble);\n\t_setupMaps(core);\n"
     f"\tif (rcade_link) {{\t// {LINK}\n\t\trcade_core2->reset(rcade_core2);\n\t\t_rlAfterReset();\n\t}}\n")
edit(LR, "\tif (!game) {\n\t\treturn false;\n\t}\n\n\tif (game->data) {\n",
     f"\tif (!game) {{\n\t\treturn false;\n\t}}\n\trcade_link = false;\t// {LINK}: the clock is read as the games load\n\trcade_link_clock();\n\n\tif (game->data) {{\n")
edit(LR, "\t\tif (bios) {\n\t\t\tcore->loadBIOS(core, bios, 0);\n\t\t}\n\t}\n#endif\n\n\treturn true;\n}\n",
     "\t\tif (bios) {\n\t\t\tcore->loadBIOS(core, bios, 0);\n\t\t}\n\t}\n#endif\n\n"
     f"\t{{\t// {LINK}\n\t\tFILE* lf = fopen(\"/rcade_link\", \"rb\");\n\t\tif (lf) {{\n\t\t\tfclose(lf);\n\t\t\tif (!rcade_link_boot()) {{\n\t\t\t\treturn false;\n\t\t\t}}\n\t\t}}\n\t}}\n"
     "\treturn true;\n}\n")
edit(LR, "void retro_unload_game(void) {\n\tif (!core) {\n\t\treturn;\n\t}\n",
     f"void retro_unload_game(void) {{\n\tif (!core) {{\n\t\treturn;\n\t}}\n\trcade_link_unload();\t// {LINK}\n")
edit(LR, "\tstruct VFile* vfm = VFileMemChunk(NULL, 0);\n\tmCoreSaveStateNamed(core, vfm, SAVESTATE_SAVEDATA | SAVESTATE_RTC);\n\tsize_t size = vfm->size(vfm);\n",
     f"\tif (rcade_link) {{\t// {LINK}\n\t\treturn rcade_link_size();\n\t}}\n"
     "\tstruct VFile* vfm = VFileMemChunk(NULL, 0);\n\tmCoreSaveStateNamed(core, vfm, SAVESTATE_SAVEDATA | SAVESTATE_RTC);\n\tsize_t size = vfm->size(vfm);\n")
edit(LR, "\tstruct VFile* vfm = VFileMemChunk(NULL, 0);\n\tmCoreSaveStateNamed(core, vfm, SAVESTATE_SAVEDATA | SAVESTATE_RTC);\n\tif ((ssize_t) size > vfm->size(vfm)) {\n",
     f"\tif (rcade_link) {{\t// {LINK}\n\t\tif (size < rcade_link_size()) {{\n\t\t\treturn false;\n\t\t}}\n\t\trcade_link_save(data);\n\t\treturn true;\n\t}}\n"
     "\tstruct VFile* vfm = VFileMemChunk(NULL, 0);\n\tmCoreSaveStateNamed(core, vfm, SAVESTATE_SAVEDATA | SAVESTATE_RTC);\n\tif ((ssize_t) size > vfm->size(vfm)) {\n")
edit(LR, "\tstruct VFile* vfm = VFileFromConstMemory(data, size);\n\tbool success = mCoreLoadStateNamed(core, vfm, SAVESTATE_RTC);\n",
     f"\tif (rcade_link) {{\t// {LINK}\n\t\treturn size == rcade_link_size() && rcade_link_load(data);\n\t}}\n"
     "\tstruct VFile* vfm = VFileFromConstMemory(data, size);\n\tbool success = mCoreLoadStateNamed(core, vfm, SAVESTATE_RTC);\n")
edit(LR, "void* retro_get_memory_data(unsigned id) {\n\tswitch (id) {\n",
     f"void* retro_get_memory_data(unsigned id) {{\n\tif (rcade_link && id >= 0x100) {{\t// {LINK}\n\t\tsize_t n;\n\t\treturn rcade_link_memory(id, &n);\n\t}}\n\tswitch (id) {{\n")
edit(LR, "size_t retro_get_memory_size(unsigned id) {\n\tswitch (id) {\n",
     f"size_t retro_get_memory_size(unsigned id) {{\n\tif (rcade_link && id >= 0x100) {{\t// {LINK}\n\t\tsize_t n;\n\t\trcade_link_memory(id, &n);\n\t\treturn n;\n\t}}\n\tswitch (id) {{\n")

print("patched", root.parent)
