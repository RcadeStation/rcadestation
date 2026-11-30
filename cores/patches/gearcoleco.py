#!/usr/bin/env python3
"""Exact rollback for Gearcoleco (RcadeStation netplay).

The libretro wrapper only tells the core about buttons that changed since the
previous frame, remembering that frame in its own variables. A rollback puts
the core's button state back but not the wrapper's memory, so a press or
release can be lost on one machine and the two games drift apart. Report
every button every frame instead: first the released ones, then the pressed
ones (the keypad combines codes, so releases must come first). The result
then depends only on this frame's inputs.

Usage: python3 gearcoleco.py /path/to/Gearcoleco
"""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / "platforms" / "libretro" / "libretro.cpp"
s = p.read_text()
TAG = "RcadeStation: level-triggered input"

old = """    for (int j = 0; j < MAX_PADS; j++)
    {
        for (int i = 0; i < JOYPAD_BUTTONS; i++)
        {
            if (joypad[j][i] != joypre[j][i])
            {
                if (joypad[j][i] == 1)
                    core->KeyPressed(static_cast<GC_Controllers>(j), keymap[i]);
                else
                    core->KeyReleased(static_cast<GC_Controllers>(j), keymap[i]);
            }
        }

        for (int i = 0; i < 4; i++)
        {
            if (joypad_ext[j][i] != joypre_ext[j][i])
            {
                if (joypad_ext[j][i] == 1)
                    core->KeyPressed(static_cast<GC_Controllers>(j), keymap[i + JOYPAD_BUTTONS]);
                else
                    core->KeyReleased(static_cast<GC_Controllers>(j), keymap[i + JOYPAD_BUTTONS]);
            }
        }
    }
"""
new = f"""    /* {TAG}: every button, every frame (releases first) */
    for (int pass = 0; pass < 2; pass++)
    for (int j = 0; j < MAX_PADS; j++)
    {{
        for (int i = 0; i < JOYPAD_BUTTONS; i++)
        {{
            if (pass == 0 && joypad[j][i] != 1)
                core->KeyReleased(static_cast<GC_Controllers>(j), keymap[i]);
            else if (pass == 1 && joypad[j][i] == 1)
                core->KeyPressed(static_cast<GC_Controllers>(j), keymap[i]);
        }}

        for (int i = 0; i < 4; i++)
        {{
            if (pass == 0 && joypad_ext[j][i] != 1)
                core->KeyReleased(static_cast<GC_Controllers>(j), keymap[i + JOYPAD_BUTTONS]);
            else if (pass == 1 && joypad_ext[j][i] == 1)
                core->KeyPressed(static_cast<GC_Controllers>(j), keymap[i + JOYPAD_BUTTONS]);
        }}
    }}
"""
if TAG not in s:
    if old not in s:
        sys.exit("patch point not found in platforms/libretro/libretro.cpp")
    s = s.replace(old, new, 1)
    p.write_text(s)
print("patched", p)
