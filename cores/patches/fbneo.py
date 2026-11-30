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
     f"\tBurnAreaScan(nAction, 0);\n\t{{ extern void rcade_streams_scan(INT32); rcade_streams_scan(nAction); }}\t// {TAG}\n")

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

print("patched", root.parent)
