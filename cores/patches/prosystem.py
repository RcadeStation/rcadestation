#!/usr/bin/env python3
"""Exact save states for ProSystem (Atari 7800; RcadeStation rollback netplay).

The RIOT chip (the 6532: its interval timer and I/O port directions) keeps
all its state in static variables that save states leave out. After a
rollback the timer carries on from frames that were undone, so the two
players' games drift. The same goes for the cycles one frame carries into
the next (prosystem_cycles). The state grows by 16 bytes at its end for the RIOT;
states of the old size still load (without them), so existing saves work.

Usage: python3 prosystem.py /path/to/prosystem-libretro
"""
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "core"
TAG = "RcadeStation: netplay-exact"


def edit(rel, old, new):
    p = root / rel
    s = p.read_text()
    if new in s:
        return
    if old not in s:
        sys.exit(f"patch point not found in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


# the frame-to-frame cycle carry in ProSystem.c becomes visible to Riot.c
edit("ProSystem.c", "static uint32_t prosystem_cycles = 0;", f"uint32_t prosystem_cycles = 0;   /* {TAG}: saved with the RIOT block */")

# RIOT state in and out, 16 bytes
p = root / "Riot.c"
s = p.read_text()
if TAG not in s:
    s += f"""
/* {TAG}: the RIOT's state, for save states (16 bytes) */
extern uint32_t prosystem_cycles;
void riot_SaveState(uint8_t *b)
{{
   b[0] = riot_timing; b[1] = riot_intervals; b[2] = riot_dra; b[3] = riot_drb; b[4] = riot_elapsed;
   b[5] = riot_timer & 0xff; b[6] = riot_timer >> 8;
   b[7] = riot_clocks & 0xff; b[8] = riot_clocks >> 8;
   b[9] = riot_currentTime & 0xff; b[10] = (riot_currentTime >> 8) & 0xff;
   b[11] = (riot_currentTime >> 16) & 0xff; b[12] = (riot_currentTime >> 24) & 0xff;
   b[13] = prosystem_cycles & 0xff; b[14] = (prosystem_cycles >> 8) & 0xff;   /* the frame's cycle carry */
   b[15] = 0x5a;   /* marker: this block is present */
}}

void riot_LoadState(const uint8_t *b)
{{
   if (b[15] != 0x5a)
      return;
   riot_timing = b[0]; riot_intervals = b[1]; riot_dra = b[2]; riot_drb = b[3]; riot_elapsed = b[4];
   riot_timer = b[5] | (b[6] << 8);
   riot_clocks = b[7] | (b[8] << 8);
   riot_currentTime = (int)((uint32_t)b[9] | ((uint32_t)b[10] << 8) | ((uint32_t)b[11] << 16) | ((uint32_t)b[12] << 24));
   prosystem_cycles = b[13] | (b[14] << 8);
}}
"""
    p.write_text(s)

L = "libretro.c"
edit(L, "#define SAVE_STATE_SIZE                49221\n#define FAST_SAVE_STATE_SIZE           83968\n",
     f"/* {TAG}: +16 bytes at the end for the RIOT (older sizes still load) */\n"
     "#define OLD_SAVE_STATE_SIZE            49221\n#define OLD_FAST_SAVE_STATE_SIZE       83968\n"
     "#define SAVE_STATE_SIZE                (49221 + 16)\n#define FAST_SAVE_STATE_SIZE           (83968 + 16)\n"
     "void riot_SaveState(uint8_t *b);\nvoid riot_LoadState(const uint8_t *b);\n")
edit(L, """   if ((fast_savestates && size != FAST_SAVE_STATE_SIZE) || (!fast_savestates && size != SAVE_STATE_SIZE))
      return false;

   return prosystem_Save((char*)data, fast_savestates);""",
     """   if ((fast_savestates && size != FAST_SAVE_STATE_SIZE) || (!fast_savestates && size != SAVE_STATE_SIZE))
      return false;

   memset(data, 0, size);
   if (!prosystem_Save((char*)data, fast_savestates))
      return false;
   riot_SaveState((uint8_t*)data + size - 16);
   return true;""")

p = root / L
s = p.read_text()
i = s.index("bool retro_unserialize(const void *data, size_t size)")
j = s.index("\n}\n", i) + 3
new_unser = """bool retro_unserialize(const void *data, size_t size)
{
   /* """ + TAG + """: new states end with the RIOT; older ones don't */
   bool with_riot;
   fast_savestates = get_fast_savestates();
   if (fast_savestates)
      with_riot = size == FAST_SAVE_STATE_SIZE;
   else
      with_riot = size == SAVE_STATE_SIZE;
   if (!with_riot && size != (fast_savestates ? OLD_FAST_SAVE_STATE_SIZE : OLD_SAVE_STATE_SIZE))
      return false;
   if (!prosystem_Load((const char*)data, fast_savestates))
      return false;
   if (with_riot)
      riot_LoadState((const uint8_t*)data + size - 16);
   return true;
}
"""
if TAG + ": new states" not in s:
    s = s[:i] + new_unser + s[j:]
    p.write_text(s)

print("patched", root)
