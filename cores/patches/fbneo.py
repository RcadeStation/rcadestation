#!/usr/bin/env python3
"""Exact save states for FBNeo (RcadeStation rollback netplay).

FBNeo's sound chips turn their own sample rate into the host's with a
resampler, and the resampler carries a little over from frame to frame: a
fractional position and a count of chip samples already rendered ahead. That
carry is not in the save state. After a rollback the chip is therefore run for
a slightly different number of steps than on the other player's machine, and
its registers (envelopes, ADPCM positions, timers seen by the sound CPU) drift
apart, so every desync check fails.

This adds the carry to the state, but only in netplay states (ACB_NET_OPT,
which FBNeo uses when the frontend reports the rollback-netplay savestate
context). Ordinary save states keep their format, so existing ones still load.

  * the older chips (burn_ym*.cpp and friends) keep it in file statics: each
    chip's Scan function saves them;
  * MSM6295 keeps it per chip, in the unsaved part of its struct;
  * chips built on the shared Stream resampler (stream.h) register their
    streams, and the libretro state code saves every registered stream.

Usage: python3 fbneo.py /path/to/FBNeo
"""
import re
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "src"
TAG = "RcadeStation: netplay-exact resampler state"


def edit(rel, old, new, count=1):
    p = root / rel
    s = p.read_text(encoding="latin-1")
    if TAG in s and new in s:
        return
    if s.count(old) < 1:
        sys.exit(f"patch point not found in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, count), encoding="latin-1")


def scan_vars(rel, func, lines):
    """Insert `lines` (C statements) at the top of the chip's Scan function."""
    p = root / rel
    s = p.read_text(encoding="latin-1")
    if TAG in s:
        return
    m = re.search(r"^(void|INT32) " + func + r"\(INT32\s*(nAction)?\s*(,[^)]*)?\)\s*\n\{\n", s, re.M)
    if not m:
        sys.exit(f"{func} not found in {rel}")
    head = f"{m.group(1)} {func}(INT32 nAction{m.group(3) or ''})\n{{\n"
    body = (f"\tif (nAction & ACB_NET_OPT) {{\t// {TAG}\n"
            + "".join(f"\t\t{l}\n" for l in lines) + "\t}\n")
    p.write_text(s[:m.start()] + head + body + s[m.end():], encoding="latin-1")


SV = lambda *names: [f"SCAN_VAR({n});" for n in names]

CHIPS = {
    "burn/snd/burn_md2612.cpp":  ("BurnMD2612Scan",  SV("nMD2612Position", "nFractionalPosition")),
    "burn/snd/burn_y8950.cpp":   ("BurnY8950Scan",   SV("nY8950Position", "nFractionalPosition")),
    "burn/snd/burn_ym2151.cpp":  ("BurnYM2151Scan",  SV("nYM2151Position", "nFractionalPosition")),
    "burn/snd/burn_ym2203.cpp":  ("BurnYM2203Scan",  SV("nYM2203Position", "nAY8910Position", "nFractionalPosition")),
    "burn/snd/burn_ym2413.cpp":  ("BurnYM2413Scan",  SV("nBurnPosition", "nFractionalPosition")),
    "burn/snd/burn_ym2608.cpp":  ("BurnYM2608Scan",  SV("nYM2608Position", "nAY8910Position", "nFractionalPosition")),
    "burn/snd/burn_ym2610.cpp":  ("BurnYM2610Scan",  SV("nYM2610Position", "nAY8910Position", "nFractionalPosition")),
    "burn/snd/burn_ym2612.cpp":  ("BurnYM2612Scan",  SV("nYM2612Position", "nFractionalPosition")),
    "burn/snd/burn_ym3526.cpp":  ("BurnYM3526Scan",  SV("nYM3526Position", "nFractionalPosition")),
    "burn/snd/burn_ym3812.cpp":  ("BurnYM3812Scan",  SV("nYM3812Position", "nFractionalPosition")),
    "burn/snd/burn_ymf262.cpp":  ("BurnYMF262Scan",  SV("nYMF262Position", "nFractionalPosition")),
    "burn/snd/burn_ymf271.cpp":  ("BurnYMF271Scan",  SV("nYMF271Position", "nFractionalPosition")),
    "burn/snd/burn_ymf278b.cpp": ("BurnYMF278BScan", SV("nYMF278BPosition", "nFractionalPosition")),
    "burn/snd/es5506.cpp":       ("ES5506Scan",      SV("nPosition", "nFractionalPosition")),
    "burn/snd/i5000.cpp":        ("i5000sndScan",    SV("nPosition", "nFractionalPosition")),
    "burn/snd/k054539.cpp":      ("K054539Scan",     SV("nPosition", "nFractionalPosition")),
    "burn/snd/rf5c68.cpp":       ("RF5C68PCMScan",   SV("nPosition", "nFractionalPosition")),
    "burn/snd/t6w28.cpp":        ("t6w28Scan",       SV("nPosition", "nFractionalPosition")),
    "burn/snd/namco_snd.cpp":    ("NamcoSoundScan",  SV("nPosition")),
    "burn/snd/samples.cpp":      ("BurnSampleScan",  SV("nPosition")),
    "burn/snd/sn76496.cpp":      ("SN76496Scan",     SV("nPosition")),
    "burn/drv/capcom/qs_c.cpp":  ("QscScan",         SV("nPos", "nDelta", "interpolate_buffer")),
    "burn/snd/msm6295.cpp":      ("MSM6295Scan", [
        "for (INT32 c = 0; c <= nLastMSM6295Chip; c++) SCAN_VAR(MSM6295[c].nFractionalPosition);",
        "SCAN_VAR(nPreviousSample); SCAN_VAR(nCurrentSample);"]),
}
for rel, (func, lines) in CHIPS.items():
    scan_vars(rel, func, lines)

# --- the shared Stream resampler: every live stream registers itself ---
edit("burn/snd/stream.h", "struct Stream {\n",
     f"// {TAG}: live streams, saved in netplay states (burn_sound.cpp)\n"
     "struct Stream;\nvoid rcade_stream_register(Stream *s, int add);\n\n"
     "struct Stream {\n"
     "\tvoid rcade_scan() {\n"
     "\t\tSCAN_VAR(nFractionalPosition); SCAN_VAR(nPosition);\n"
     "\t\tSCAN_VAR(bRateChange); SCAN_VAR(nNewRate);\n"
     "\t}\n")
edit("burn/snd/stream.h", "\t\tstream_init(update_stream);\n\t}\n",
     "\t\tstream_init(update_stream);\n\t\trcade_stream_register(this, 1);\n\t}\n")
edit("burn/snd/stream.h", "\t\tnSampleSize = nFractionalPosition = 0;\n\t\tstream_exit();\n",
     "\t\tnSampleSize = nFractionalPosition = 0;\n\t\trcade_stream_register(this, 0);\n\t\tstream_exit();\n")

p = root / "burn/burn_sound.cpp"
s = p.read_text(encoding="latin-1")
if TAG not in s:
    s += f"""
// {TAG}
#include "stream.h"
static Stream *rcade_streams[64];
static INT32 rcade_nstreams = 0;

void rcade_stream_register(Stream *s, int add)
{{
	INT32 i;
	for (i = 0; i < rcade_nstreams; i++)
		if (rcade_streams[i] == s) break;
	if (add) {{
		if (i == rcade_nstreams && rcade_nstreams < 64) rcade_streams[rcade_nstreams++] = s;
	}} else if (i < rcade_nstreams) {{
		for (; i + 1 < rcade_nstreams; i++) rcade_streams[i] = rcade_streams[i + 1];
		rcade_nstreams--;
	}}
}}

void rcade_streams_scan(INT32 nAction)
{{
	if (~nAction & ACB_NET_OPT) return;
	for (INT32 i = 0; i < rcade_nstreams; i++) rcade_streams[i]->rcade_scan();
}}
"""
    p.write_text(s, encoding="latin-1")

edit("burner/libretro/retro_memory.cpp", "\tBurnAreaScan(nAction, 0);\n",
     "\tBurnAreaScan(nAction, 0);\n"
     "\t{ extern void rcade_streams_scan(INT32); rcade_streams_scan(nAction); }\n"
     f"\t{{ extern void rcade_rand_scan(INT32); rcade_rand_scan(nAction); }}\t// {TAG}\n")

# --- netplay from the first frame ---
# FBNeo normally learns it is in a netplay game from the first netplay save
# state, after the game has booted: by then the Neo Geo's clock chip, the
# random seed and the high-score table were taken from this machine's clock and
# files, so two players start out different. The player page writes the file
# /rcade_netplay before the core boots in a sync game; seeing it, the core
# starts in netplay mode (fixed clock and seed, no high-score loading).
edit("burner/libretro/libretro.cpp",
     "bool retro_load_game(const struct retro_game_info *info)\n{\n\tif (!info)\n\t\treturn false;\n",
     "bool retro_load_game(const struct retro_game_info *info)\n{\n\tif (!info)\n\t\treturn false;\n"
     f"\t{{ FILE *rf = fopen(\"/rcade_netplay\", \"rb\"); if (rf) {{ fclose(rf); kNetGame = 1; }} }}\t// {TAG}\n")
edit("burner/libretro/retro_common.cpp",
     "\t\t\tif (strcmp(var.value, \"enabled\") == 0)\n\t\t\t\tEnableHiscores = true;\n",
     f"\t\t\tif (strcmp(var.value, \"enabled\") == 0)\n\t\t\t\tEnableHiscores = !kNetGame;\t// {TAG}\n")

# a personal memory card (Neo Geo) would differ between players: none in netplay
edit("burner/libretro/libretro.cpp",
     "\t\tif (bIsNeogeoCartGame && nMemcardMode != 0)\n",
     f"\t\tif (bIsNeogeoCartGame && nMemcardMode != 0 && !kNetGame)\t// {TAG}\n")

# --- what runahead saves, rollback needs too ---
# A few parts are saved only for single-instance runahead (ACB_RUNAHEAD): it
# loads a state into the same running machine, which is exactly what a
# rollback does. Without them a rewind kept the newer contents: the serial
# EEPROM's memory (CPS2 and many other boards write their settings into it,
# CPS2 games at boot), and the libretro diagnostic-buttons hold counter.
edit("burn/devices/eeprom.cpp",
     "\t\tif (nAction & ACB_RUNAHEAD) {\n\t\t\t// we _must_ scan eeprom data",
     f"\t\tif (nAction & (ACB_RUNAHEAD | ACB_NET_OPT)) {{\t// {TAG}: a rollback loads into the running machine too\n\t\t\t// we _must_ scan eeprom data")
edit("burner/libretro/retro_memory.cpp",
     "\tif (nAction & ACB_RUNAHEAD)\n\t\tSCAN_VAR(nDiagInputHoldCounter);",
     f"\tif (nAction & (ACB_RUNAHEAD | ACB_NET_OPT))\t// {TAG}\n\t\tSCAN_VAR(nDiagInputHoldCounter);")

# --- MAME-style chip fields that only netplay states carry ---
# Chips ported from MAME register their state with state_save_register_*; on
# load a postload function rewrites the chip's registers to rebuild what was
# not saved. A few rebuilt values also depend on fields that are neither saved
# nor rebuilt, so a rollback rebuilt them from the newer timeline's leftovers.
# The FM chips (YM2203/2608/2610) are the case found: an operator's key-scale
# rate and the channel's key code feed the envelope rates the postload
# recomputes, and 1943 and the Neo Geo drifted within seconds. Such fields are
# registered as netplay-only entries: scanned (before the postload runs) only
# in netplay states, so ordinary save states keep their format.
edit("burn/burn.cpp",
     "struct BurnStateEntry { BurnStateEntry* pNext; BurnStateEntry* pPrev; char szName[256]; void* pValue; UINT32 nSize; };\n",
     "struct BurnStateEntry { BurnStateEntry* pNext; BurnStateEntry* pPrev; char szName[256]; void* pValue; UINT32 nSize; INT32 rcade_net; };\n"
     f"static INT32 rcade_net_next = 0;\t// {TAG}\n")
edit("burn/burn.cpp",
     "\tmemset(pNewEntry, 0, sizeof(BurnStateEntry));\n",
     f"\tmemset(pNewEntry, 0, sizeof(BurnStateEntry));\n\tpNewEntry->rcade_net = rcade_net_next;\t// {TAG}\n")
edit("burn/burn.cpp",
     "\t\t\tdo {\n\t\t\t   \tba.Data\t\t= pCurrentEntry->pValue;\n",
     f"\t\t\tdo {{\n\t\t\t\tif (pCurrentEntry->rcade_net && ~nAction & ACB_NET_OPT) continue;\t// {TAG}\n\t\t\t   \tba.Data\t\t= pCurrentEntry->pValue;\n")
edit("burn/burn.cpp",
     "// wrapper functions\n",
     "// wrapper functions\n\n"
     f"// {TAG}: an entry scanned only in netplay states\n"
     "extern \"C\" void state_save_register_rcade_net(const char* module, INT32 instance, const char* name, void* val, UINT32 size)\n"
     "{\n\trcade_net_next = 1;\n\tBurnStateRegister(module, instance, name, val, size);\n\trcade_net_next = 0;\n}\n")
edit("burn/snd/fm.c",
     "static void FMsave_state_channel(const char *name,int num,FM_CH *CH,int num_ch)\n{\n",
     f"void state_save_register_rcade_net(const char* module, INT32 instance, const char* name, void* val, UINT32 size);\t// {TAG}\n"
     "static void FMsave_state_channel(const char *name,int num,FM_CH *CH,int num_ch)\n{\n")
edit("burn/snd/fm.c",
     "\t\t\tstate_save_register_UINT32(state_name, num, \"key\"        , &SLOT->key, 1);\n",
     "\t\t\tstate_save_register_UINT32(state_name, num, \"key\"        , &SLOT->key, 1);\n"
     f"\t\t\tstate_save_register_rcade_net(state_name, num, \"ksr\", &SLOT->ksr, sizeof SLOT->ksr);\t// {TAG}\n"
     "\t\t\tstate_save_register_rcade_net(state_name, num, \"Incr\", &SLOT->Incr, sizeof SLOT->Incr);\n")
edit("burn/snd/fm.c",
     "\t\tstate_save_register_UINT32(state_name, num, \"phasestep\"   , &CH->fc , 1);\n",
     "\t\tstate_save_register_UINT32(state_name, num, \"phasestep\"   , &CH->fc , 1);\n"
     f"\t\tstate_save_register_rcade_net(state_name, num, \"kcode\", &CH->kcode, sizeof CH->kcode);\t// {TAG}\n"
     "\t\tstate_save_register_rcade_net(state_name, num, \"block_fnum\", &CH->block_fnum, sizeof CH->block_fnum);\n")

# The YM2608 and YM2610 (Neo Geo) states also leave out the envelope and LFO
# clocks that the YM2203's state has, and the 3-slot mode's block/fnum.
for chip in ("F2608", "F2610"):
    edit("burn/snd/fm.c",
         f"\t\tstate_save_register_UINT8 (statename, num, \"slot3kc\" , {chip}->OPN.SL3.kcode, 3);\n",
         f"\t\tstate_save_register_UINT8 (statename, num, \"slot3kc\" , {chip}->OPN.SL3.kcode, 3);\n"
         + "".join(f"\t\tstate_save_register_rcade_net(statename, num, \"{n}\", &{chip}->OPN.{n}, sizeof {chip}->OPN.{n});\t// {TAG}\n"
                   for n in ("SL3.block_fnum", "eg_cnt", "eg_timer", "eg_timer_add", "eg_timer_overflow", "lfo_cnt", "lfo_inc")))

# The LFO's current output is kept in two globals shared by all OPN chips: a
# rollback kept the newer timeline's value until the LFO next stepped.
edit("burn/snd/fm.c",
     "\tstate_save_register_UINT8 (state_name, num, \"index\"   , &ST->index   , 1);\n",
     "\tstate_save_register_UINT8 (state_name, num, \"index\"   , &ST->index   , 1);\n"
     f"\tstate_save_register_rcade_net(state_name, num, \"LFO_AM\", &LFO_AM, sizeof LFO_AM);\t// {TAG}\n"
     "\tstate_save_register_rcade_net(state_name, num, \"LFO_PM\", &LFO_PM, sizeof LFO_PM);\n")

# Upstream bug: after a load, the FM register rewrite runs r < 0xb6, so register
# 0xb6 (the third channel of each bank: L/R pan, AMS, PMS) is never restored
# and that channel keeps the newer timeline's vibrato depth. The YM2203 has no
# 0xb4-0xb6 registers; the YM2608 and YM2610 do.
for chip in ("F2608", "F2610"):
    edit("burn/snd/fm.c",
         f"\t\tfor(r=0xb0;r<0xb6;r++)\n\t\t\tif((r&3) != 3)\n\t\t\t{{\n\t\t\t\tOPNWriteReg(&{chip}->OPN,r,{chip}->REGS[r]);",
         f"\t\tfor(r=0xb0;r<0xb7;r++)\t// {TAG}: was r<0xb6, skipping 0xb6\n\t\t\tif((r&3) != 3)\n\t\t\t{{\n\t\t\t\tOPNWriteReg(&{chip}->OPN,r,{chip}->REGS[r]);")

# The YM2612 in fm.c (some Sega arcade boards) has the same two gaps.
edit("burn/snd/fm.c",
     "\t\tstate_save_register_UINT8  (statename, num, \"slot3kc\" , FM2612[num].OPN.SL3.kcode, 3);\n",
     "\t\tstate_save_register_UINT8  (statename, num, \"slot3kc\" , FM2612[num].OPN.SL3.kcode, 3);\n"
     + "".join(f"\t\tstate_save_register_rcade_net(statename, num, \"{n}\", &FM2612[num].OPN.{n}, sizeof FM2612[num].OPN.{n});\t// {TAG}\n"
               for n in ("SL3.block_fnum", "eg_cnt", "eg_timer", "eg_timer_add", "eg_timer_overflow", "lfo_cnt", "lfo_inc")))
edit("burn/snd/fm.c",
     "\t\tfor(r=0xb0;r<0xb6;r++)\n\t\t\tif((r&3) != 3)\n\t\t\t{\n\t\t\t\tOPNWriteReg(&FM2612[num].OPN,r,FM2612[num].REGS[r]);",
     f"\t\tfor(r=0xb0;r<0xb7;r++)\t// {TAG}: was r<0xb6, skipping 0xb6\n\t\t\tif((r&3) != 3)\n\t\t\t{{\n\t\t\t\tOPNWriteReg(&FM2612[num].OPN,r,FM2612[num].REGS[r]);")

# --- driver data a rewind needs ---
# Taito Misc (Rastan, Rainbow Islands, Volfied, ...) carries leftover CPU cycles
# from frame to frame in nCyclesExtra but never saved them (the only one of the
# ~100 drivers with that carry).
edit("burn/drv/taito/d_taitomisc.cpp",
     "\tif (nAction & ACB_DRIVER_DATA) {\n\t\tSekScan(nAction);\n\t\tZetScan(nAction);\n",
     "\tif (nAction & ACB_DRIVER_DATA) {\n\t\tSekScan(nAction);\n\t\tZetScan(nAction);\n"
     f"\t\tif (nAction & ACB_NET_OPT) SCAN_VAR(nCyclesExtra);\t// {TAG}\n")

# Upstream typo: the SSG-EG release step tested the chip type with `=`, so the
# first SSG-EG note to release turned any YM2203/2608/2610 into a "YM2612" for
# good (other envelope rate tables from then on). The type is not saved, so
# after a rollback the two machines disagreed (Data East's 1980s boards). The
# test was always true, so the release step itself is kept as it sounded; only
# the accidental change of chip type goes.
edit("burn/snd/fm.c",
     "if ((SLOT->ssg&0x08) && ((OPN->type = TYPE_YM2612) || (OPN->type = TYPE_YM2608)))\n",
     f"if (SLOT->ssg&0x08)\t// {TAG}: was && ((OPN->type = TYPE_YM2612) || (OPN->type = TYPE_YM2608)), assignments\n")

# VLM5030 speech (Konami's Track & Field, Yie Ar Kung-Fu, Jail Break; Nintendo's
# Punch-Out!!): after a load it re-derives the current filter from the old and
# target frames by a formula that does not match what was being played, and
# the next frame it had read (new_*) is not saved at all. Netplay states keep
# the exact values, read after that re-derivation so they win.
edit("burn/snd/vlm5030.cpp",
     "\t\t\tvlm5030_restore_state(i);\n",
     "\t\t\tvlm5030_restore_state(i);\n"
     f"\t\t\tif (nAction & ACB_NET_OPT) {{\t// {TAG}\n"
     "\t\t\t\tSCAN_VAR(chip->new_energy); SCAN_VAR(chip->new_pitch); SCAN_VAR(chip->new_k);\n"
     "\t\t\t\tSCAN_VAR(chip->current_energy); SCAN_VAR(chip->current_pitch); SCAN_VAR(chip->current_k);\n"
     "\t\t\t\tSCAN_VAR(chip->current_position); SCAN_VAR(chip->fill_buffer_hack);\n"
     "\t\t\t\tScanVar(chip->output, chip->samples_per_frame * sizeof(INT16), \"vlm5030 output\");\n"
     "\t\t\t}\n")

# --- rand() ---
# A few drivers and chips call the C library's rand(): the VLM5030's noise,
# the vector games' colours, Galaxian/Exidy/Battle Cross/Donkey Kong/Pac-Man
# reads, ... Its state is in neither machine's save state, and other code in
# the page shares it. Those calls now use one generator of FBNeo's own, reset
# to a fixed seed when a game starts (as an unseeded rand() was) and saved in
# netplay states.
edit("burn/burn.cpp",
     "\tBurnRandomInit();\n\tBurnSoundDCFilterReset();\n",
     f"\tBurnRandomInit();\n\t{{ extern void rcade_rand_reset(); rcade_rand_reset(); }}\t// {TAG}\n\tBurnSoundDCFilterReset();\n")
edit("burn/burn.cpp",
     "void BurnRandomInit()\n",
     f"// {TAG}: the drivers' rand(), with a state that netplay saves\n"
     "static UINT64 rcade_rand_state = 1;\n"
     "extern \"C\" int rcade_rand(void) { rcade_rand_state = rcade_rand_state * 6364136223846793005ULL + 1442695040888963407ULL; return (int)((rcade_rand_state >> 33) & 0x7fffffff); }\n"
     "void rcade_rand_reset() { rcade_rand_state = 1; }\n"
     "void rcade_rand_scan(INT32 nAction) { if (nAction & ACB_NET_OPT) ScanVar(&rcade_rand_state, sizeof(rcade_rand_state), \"rcade_rand\"); }\n\n"
     "void BurnRandomInit()\n")
for rel in ["burn/devices/atarirle.cpp", "burn/devices/avgdvg.cpp", "burn/drv/galaxian/d_galaxian.cpp",
            "burn/drv/pre90s/d_battlex.cpp", "burn/drv/pre90s/d_darkmist.cpp", "burn/drv/pre90s/d_exidy.cpp",
            "burn/drv/pre90s/d_pacman.cpp", "burn/drv/pre90s/d_dkong.cpp", "burn/drv/pst90s/d_blackt96.cpp",
            "burn/drv/pst90s/d_gaiden.cpp", "burn/drv/pst90s/d_macrossp.cpp", "burn/drv/pst90s/d_metro.cpp",
            "burn/drv/pst90s/d_tecmo16.cpp", "burn/drv/taito/d_crbaloon.cpp", "burn/snd/vlm5030.cpp"]:
    q = root / rel
    t = q.read_text(encoding="latin-1")
    if "rcade_rand" in t:
        continue
    t2 = re.sub(r"(?<![_A-Za-z0-9>.])rand\(\)", "rcade_rand()", t)
    if t2 == t:
        sys.exit(f"no rand() in {rel}")
    q.write_text(f"extern \"C\" int rcade_rand(void);\t// {TAG}\n" + t2, encoding="latin-1")

# Galaxian-board stars (Scramble, Super Cobra, ...): the blink timer's start
# frame was not saved, so after a rollback the stars blinked on another frame.
edit("burn/drv/galaxian/gal_run.cpp",
     "\t\tSCAN_VAR(GalStarsLastFrame);\n",
     "\t\tSCAN_VAR(GalStarsLastFrame);\n"
     f"\t\tif (nAction & ACB_NET_OPT) {{ extern INT32 GalBlinkTimerStartFrame; SCAN_VAR(GalBlinkTimerStartFrame); }}\t// {TAG}\n")

# Biquad filters keep sample history. The K054539's echo filters (Konami GX)
# and the MSM5205's (Rygar and many more) are not in the state: netplay states
# save them. (Saving every filter was tried: the uPD7759's then differed on
# Sega boards, so only these two.)
edit("burn/snd/k054539.cpp",
     "\t\tSCAN_VAR(info->cur_limit);\n",
     "\t\tSCAN_VAR(info->cur_limit);\n"
     f"\t\tif (nAction & ACB_NET_OPT) {{ info->biquad[0].scan(); info->biquad[1].scan(); }}\t// {TAG}\n")
edit("burn/snd/msm5205.cpp",
     "\t\t\tSCAN_VAR(voice->clock);\n",
     "\t\t\tSCAN_VAR(voice->clock);\n"
     f"\t\t\tif (nAction & ACB_NET_OPT) voice->biquad.scan();\t// {TAG}\n")

print("patched", root.parent)
