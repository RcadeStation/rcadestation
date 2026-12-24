#!/usr/bin/env python3
"""Exact save states for Beetle PC-FX (RcadeStation rollback netplay).

Each frame starts the CPU clock at a small base (0-11 cycles, what the last
frame ran over), and every chip remembers that base as the last time it was
brought up to date. The base wasn't in the save state: after a load the core
kept its own, recomputed the chips' next events from it, and so the replayed
frame ran on a different timing grid than the other player's machine.

Save the base ("RcadeTS", a field of the MAIN section, so older states still
load: a missing field keeps its value) and, on load, put the CPU and every
chip back on it before the next events are worked out.

Also saved: whether the frame being drawn is interlaced (the VCE).

Usage: python3 mednafen_pcfx.py /path/to/beetle-pcfx-libretro
"""
import sys
from pathlib import Path

top = Path(sys.argv[1])
TAG = "RcadeStation: netplay-exact"


def edit(rel, old, new):
    p = top / rel
    s = p.read_text()
    if new in s:
        return
    if s.count(old) != 1:
        sys.exit(f"patch point not found (or not unique) in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


edit("libretro.cpp", """   const v810_timestamp_t timestamp = PCFX_V810.v810_timestamp;

   SFORMAT StateRegs[] =""", f"""   const v810_timestamp_t timestamp = PCFX_V810.v810_timestamp;
   v810_timestamp_t rcade_ts = timestamp;   /* {TAG}: the frame's clock base */

   SFORMAT StateRegs[] =""")

edit("libretro.cpp", """      SFARRAY(ExBackupRAM, BRAMDisabled ? 0 : 0x8000), //SFPTR8
""", f"""      SFARRAY(ExBackupRAM, BRAMDisabled ? 0 : 0x8000), //SFPTR8
      SFVARN(rcade_ts, "RcadeTS"),   /* {TAG} */
""")

edit("libretro.cpp", """   int ret = MDFNSS_StateAction(sm, load, data_only, StateRegs, "MAIN", false);
""", f"""   int ret = MDFNSS_StateAction(sm, load, data_only, StateRegs, "MAIN", false);

   /* {TAG}: back on the saved clock base before the CPU section works out
    * its next event from it */
   if (load)
      PCFX_V810.v810_timestamp = rcade_ts;
""")

edit("libretro.cpp", """      ForceEventUpdates(timestamp);
""", f"""      /* {TAG}: every chip last updated at the saved base, then the next
       * events from there (was: from the clock the core had before loading) */
      KING_ResetTS(rcade_ts);
      FXTIMER_ResetTS(rcade_ts);
      FXINPUT_ResetTS(rcade_ts);
      SoundBox_ResetTS(rcade_ts);
      ForceEventUpdates(rcade_ts);
""")

# whether the frame being drawn is interlaced: it decides how the odd/even
# field flips at the next one, and wasn't saved
edit("mednafen/pcfx/king.cpp", """  SFVARN(fx_vce.picture_mode, "picture_mode"),
""", f"""  SFVARN(fx_vce.picture_mode, "picture_mode"),
  SFVARN(fx_vce.frame_interlaced, "RcadeFrameInterlaced"),   /* {TAG} */
""")

print("patched", top)


# ---- RcadeStation: the sound resampler's filter in WebAssembly SIMD
# OwlResampler filters the chips' sound down to the output rate with a
# 420-tap FIR (quality 0, what phones and tablets get): about 4.8 ms of every
# frame on a Galaxy Tab S4, a quarter of PC-FX's time there. The browser build
# had no SIMD, so DoMAC ran its four running sums one value at a time. With
# -msimd128 (cores/build.sh, CFL) the four sums are the four lanes of one
# vector: the same multiplies and adds in the same order, so the sound is the
# same to the bit. Only the browser build is affected (__wasm_simd128__).
OWL = "mednafen/sound/OwlResampler.cpp"
edit(OWL, """ *accum_output = (acc[0] + acc[2]) + (acc[1] + acc[3]);
}
""", """ *accum_output = (acc[0] + acc[2]) + (acc[1] + acc[3]);
}

#if defined(__wasm_simd128__)
#include <wasm_simd128.h>
/* RcadeStation: DoMAC's four running sums, one per SIMD lane (same order, same result) */
static INLINE void DoMAC_WasmSIMD(float *wave, float *coeffs, int32 count, int32 *accum_output)
{
 v128_t acc = wasm_f32x4_splat(0.0f);

 for(int c = 0; c < count; c += 4)
  acc = wasm_f32x4_add(acc, wasm_f32x4_mul(wasm_v128_load(wave + c), wasm_v128_load(coeffs + c)));

 *accum_output = (wasm_f32x4_extract_lane(acc, 0) + wasm_f32x4_extract_lane(acc, 2)) + (wasm_f32x4_extract_lane(acc, 1) + wasm_f32x4_extract_lane(acc, 3));
}
#endif
""")
edit(OWL, """      if (!handled)
         DoMAC(wave, coeffs, coeff_count, I32Out);;""", """#if defined(__wasm_simd128__)
      if (!handled)
      {
         DoMAC_WasmSIMD(wave, coeffs, coeff_count, I32Out);   /* RcadeStation */
         handled = true;
      }
#endif
      if (!handled)
         DoMAC(wave, coeffs, coeff_count, I32Out);;""")

# CD audio timer: loading a state turned a saved 0 into 1 ("<= 0 → 1"). The run loop keeps
# it at 0 while CD audio is stopped, so after every rollback the CD's next event moved by a
# cycle, and the replay drifted from the other player's machine. Load it as saved (the run
# loop handles 0 and below itself); only a value from older states is still fixed up.
edit("mednafen/cdrom/scsicd.cpp", """  if(cdda.CDDADiv <= 0)
   cdda.CDDADiv = 1;
""", """  if(cdda.CDDADiv < 0 && load < 0x0935)   /* """ + TAG + """: as saved */
   cdda.CDDADiv = 1;
""")
