#!/usr/bin/env python3
"""Exact save states for Beetle WonderSwan (RcadeStation rollback netplay).

A few values outlive a frame but aren't in the save state (also the 60Hz
mode's frame cycle, see the end): the CPU's
effective-address temporaries and the sound unit's last output levels and
HyperVoice sample. After a rollback they still hold the values from frames
that were undone, so the re-run can come out differently from the other
player's machine. Save them too. Mednafen matches state fields by name, so
older states still load (the new fields just keep their current values).

Usage: python3 mednafen_wswan.py /path/to/beetle-wswan-libretro
"""
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "mednafen" / "wswan"
TAG = "RcadeStation: netplay-exact"


def edit(rel, old, new):
    p = root / rel
    s = p.read_text()
    if new in s:
        return
    if old not in s:
        sys.exit(f"patch point not found in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


edit("v30mz.c", '      SFVARN(PSW, "PSW"),\n      SFEND',
     '      SFVARN(PSW, "PSW"),\n'
     f'      /* {TAG} */\n'
     '      SFVARN(EA, "EA"),\n      SFVARN(EO, "EO"),\n      SFVARN(E16, "E16"),\n      SFEND')

edit("sound.c", "      SFVAR(nreg),\n      SFEND",
     "      SFVAR(nreg),\n"
     f"      /* {TAG} */\n"
     '      SFVAR(HyperVoice),\n      SFVAR(last_v_val),\n'
     '      SFARRAY32N(&last_hv_val[0], 2, "last_hv_val"),\n'
     '      SFARRAY32N(&sample_cache[0][0], 8, "sample_cache"),\n'
     '      SFARRAY32N(&last_val[0][0], 8, "last_val"),\n'
     "      SFEND")

# 60Hz mode (on by default) runs an extra 75 Hz frame on every 5th call;
# where a machine is in that 4/5 cycle wasn't saved, so two machines that
# joined at different moments ran different numbers of frames per step.
# Kept with the RTC fields (Mednafen fails a load whose section is missing,
# but a missing field just keeps its value, so older states still load).
edit("../../libretro.c", "static uint16_t retro_60hz_counter         = 0;",
     f"/* {TAG}: saved with the RTC state */\nuint16_t retro_60hz_counter                = 0;")
edit("rtc.c", "int WSwan_RTCStateAction(StateMem *sm, int load, int data_only)\n{",
     f"extern uint16_t retro_60hz_counter;   /* {TAG} */\n\n"
     "int WSwan_RTCStateAction(StateMem *sm, int load, int data_only)\n{")
edit("rtc.c", '      { &(Data), (uint32_t)sizeof(Data), MDFNSTATE_RLSB, "Data" },\n',
     '      { &(Data), (uint32_t)sizeof(Data), MDFNSTATE_RLSB, "Data" },\n'
     f'      /* {TAG} */\n'
     '      { &(retro_60hz_counter), (uint32_t)sizeof(retro_60hz_counter), MDFNSTATE_RLSB, "RcadeHz60Ctr" },\n')

print("patched", root)
