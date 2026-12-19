#!/usr/bin/env python3
"""Let the idle-loop skip work in games that start the GPU or DSP with SINGLE_GO.

The emulator skips the GPU's and DSP's wait loops (a loop polling memory until
another chip changes it) instead of running them instruction by instruction:
"virtualjaguar_risc_idle_skip", proven bit-exact by its authors. The skip stays
off while the chip is single-stepping, which it took to mean G_CTRL / D_CTRL bit
3 (SINGLE_STEP) or bit 4 (SINGLE_GO) set. But bit 4 is a strobe: it only does
something in builds with GPU_SINGLE_STEPPING / DSP_SINGLE_STEPPING (not ours),
and nothing clears it, so a game that starts its GPU with $11 (GO + SINGLE_GO)
keeps it set for good, and the skip never runs. Total Carnage does: its GPU spent
95% of its instructions (a billion in 40 s) in a four-instruction wait loop.

Now only bit 3 turns the skip off, unless a single-stepping build is made.

Usage: python3 virtualjaguar.py /path/to/virtualjaguar-libretro
"""
import sys
from pathlib import Path

top = Path(sys.argv[1])
TAG = "RcadeStation: SINGLE_GO is a strobe"


def edit(rel, old, new):
    p = top / rel
    s = p.read_text()
    if TAG in s and new in s:
        return
    if s.count(old) != 1:
        sys.exit(f"virtualjaguar.py: {rel}: expected one match, found {s.count(old)}")
    p.write_text(s.replace(old, new))


edit("src/tom/gpu.c", """                 && !vjs.gpuPipelineTiming
                 && !(gpu_control & 0x18);""", """                 && !vjs.gpuPipelineTiming
#ifdef GPU_SINGLE_STEPPING
                 && !(gpu_control & 0x18);
#else
                 && !(gpu_control & 0x08);	/* """ + TAG + """: bit 4 does nothing here */
#endif""")

edit("src/jerry/dsp_exec_untimed.h", """	              && !vjs.gpuPipelineTiming
	              && !(dsp_control & 0x18);""", """	              && !vjs.gpuPipelineTiming
#ifdef DSP_SINGLE_STEPPING
	              && !(dsp_control & 0x18);
#else
	              && !(dsp_control & 0x08);	/* """ + TAG + """: bit 4 does nothing here */
#endif""")
print("patched", top)
