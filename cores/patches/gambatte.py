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

Usage: python3 gambatte.py /path/to/gambatte-libretro
"""
import re
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "libgambatte"
TAG = "RcadeStation: netplay-exact"


def edit(rel, old, new):
    p = root / rel
    s = p.read_bytes().decode().replace("\r\n", "\n")
    if new in s:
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

print("patched", root.parent)
