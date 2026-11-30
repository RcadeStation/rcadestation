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
   the frames run so far, the same on every machine.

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

edit("gba/cart/gpio.c", "#include <mgba-util/memory.h>\n",
     "#include <mgba-util/memory.h>\n"
     f"\nextern bool rcade_mgba_netplay;\t// {TAG} (libretro.c)\n")
edit("gba/cart/gpio.c", "\t} else {\n\t\tt = time(0);\n\t}\n\thw->rtc.lastLatch = t;\n",
     "\t} else if (rcade_mgba_netplay) {\n"
     f"\t\t// {TAG}: 2001-01-01 plus emulated seconds (280896 cycles a frame at 16.78 MHz)\n"
     "\t\tt = 978307200 + (time_t) ((int64_t) hw->p->video.frameCounter * 280896 / 16777216);\n"
     "\t} else {\n\t\tt = time(0);\n\t}\n\thw->rtc.lastLatch = t;\n")

edit("platform/libretro/libretro.c", "bool retro_load_game(const struct retro_game_info* game) {\n\tstruct VFile* rom;\n",
     f"bool rcade_mgba_netplay = false;\t// {TAG}: a sync game (see gba/cart/gpio.c)\n\n"
     "bool retro_load_game(const struct retro_game_info* game) {\n\tstruct VFile* rom;\n"
     "\t{ FILE* rf = fopen(\"/rcade_netplay\", \"rb\"); rcade_mgba_netplay = rf != NULL; if (rf) fclose(rf); }\n")

print("patched", root.parent)
