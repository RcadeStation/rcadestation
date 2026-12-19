#!/usr/bin/env python3
"""PUAE (Amiga) in the browser: no sleeping inside the core.

libretro-common's retro_timers.h turns retro_sleep() into emscripten_sleep()
on Emscripten. That needs every function between the core's run call and the
sleep to be instrumented by Asyncify, which RcadeStation's lean builds don't do
(cores/build.sh LEAN: only RetroArch's audio write may sleep), so a sleep from
inside the core would unwind a stack that can't be rewound. A sleep inside a
browser frame never helps anyway: nothing else runs on this thread while the
core waits, and the emulated Amiga's main loop never sleeps (sleep_millis_main
returns at once); only the CD, hard disk and floppy helpers call it, polling
work that on other systems runs on a thread.

So on Emscripten retro_sleep() does nothing, and retro_timers.h no longer
includes emscripten.h, whose FILE clashes with libretro-common's RFILE in
sources/src/misc.c with current Emscripten (the stock EmulatorJS vice core's
copy of this header does the same).

Second: stubs whose types differ from their headers. wasm-ld can't call a
function with another signature, so it puts a trap ("RuntimeError:
unreachable") in place of every such call: the game never started, as soon
as compute_vsynctime() told the (stubbed) sound board and x86 bridge the
sound rate. The stubs now have the headers' types: x86_update_sound and
update_sndboard_sound take a float, inprec_realtime takes nothing, and the
input-recording debug hooks take the opcode too.

Usage: python3 puae.py /path/to/libretro-uae
"""
import sys
from pathlib import Path

root = Path(sys.argv[1])
p = root / "libretro-common/include/retro_timers.h"
s = p.read_text()
edits = [
    ("#elif defined(EMSCRIPTEN)\n#include <emscripten/emscripten.h>\n",
     "#elif defined(EMSCRIPTEN)\n/* RcadeStation: no emscripten.h, see retro_sleep below */\n"),
    ("#elif defined(EMSCRIPTEN)\n#define retro_sleep(msec) (emscripten_sleep(msec))\n",
     "#elif defined(EMSCRIPTEN)\n/* RcadeStation: never sleep inside the core in a browser (cores/patches/puae.py) */\n"
     "#define retro_sleep(msec) ((void)(msec))\n"),
]
for old, new in edits:
    if s.count(old) != 1:
        sys.exit(f"puae.py: expected text not found once in {p}: {old!r}")
    s = s.replace(old, new)
p.write_text(s)

# stubs with the types their headers declare (wasm-ld traps on a mismatch)
stubs = {
    "sources/src/misc.c": [
        ("void x86_update_sound(double clk) {}", "void x86_update_sound(float clk) {}"),
        ("bool inprec_realtime (bool stopstart) { return false; }", "bool inprec_realtime (void) { return false; }"),
    ],
    "sources/src/sndboard.c": [
        ("void update_sndboard_sound (double clk) {}", "void update_sndboard_sound (float clk) {}"),
    ],
    "retrodep/stubs/inputrecord.c": [
        ("void inprec_recorddebug_cpu (int mode)\n", "void inprec_recorddebug_cpu (int mode, uae_u16 data)\n"),
        ("void inprec_playdebug_cpu (int mode)\n", "void inprec_playdebug_cpu (int mode, uae_u16 data)\n"),
    ],
}
for rel, pairs in stubs.items():
    f = root / rel
    t = f.read_text(errors="surrogateescape")
    for old, new in pairs:
        if t.count(old) != 1:
            sys.exit(f"puae.py: expected text not found once in {f}: {old!r}")
        t = t.replace(old, new)
    f.write_text(t, errors="surrogateescape")
print("patched puae: no sleeping inside the core; stubs match their headers")
