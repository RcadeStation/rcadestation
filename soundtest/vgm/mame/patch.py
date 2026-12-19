#!/usr/bin/env python3
"""Sound Test's changes to MAME's sound cores (BSD-3-Clause), applied by build.sh to the files it
fetches at a pinned commit. Each change only records what every channel outputs (st_vo…) so the
scopes can draw and mute channels one by one; the cores' own mixing is left as it is.
Usage: patch.py <dir with the MAME files>"""
import sys, os

D = sys.argv[1]
def edit(name, *pairs):
    p = os.path.join(D, name); s = open(p).read()
    for old, new in pairs:
        if s.count(old) != 1: sys.exit(f"patch.py: {name}: expected one match for {old[:60]!r}")
        s = s.replace(old, new)
    open(p, "w").write(s)

# Namco C352: 32 voices, front + rear outputs
edit("c352.h", ("\tc352_voice_t m_c352_v[32];", "\tc352_voice_t m_c352_v[32];\n\tint st_vo[32][2] = {};   // Sound Test: per-voice L/R"))
edit("c352.cpp", ("\t\t\t// Left\n", "\t\t\tst_vo[j][0] = ((((v.flags & C352_FLG_PHASEFL) ? -s : s) * v.curr_vol[0]) >> 8) + ((((v.flags & C352_FLG_PHASERL) ? -s : s) * v.curr_vol[2]) >> 8);   // Sound Test\n"
                  "\t\t\tst_vo[j][1] = ((((v.flags & C352_FLG_PHASEFR) ? -s : s) * v.curr_vol[1]) >> 8) + ((((v.flags & C352_FLG_PHASEFR) ? -s : s) * v.curr_vol[3]) >> 8);\n\t\t\t// Left\n"))

# Konami K054539: 8 channels (the reverb is the rest of the mix)
edit("k054539.h", ("\tdouble m_gain[8];", "\tdouble m_gain[8];\n\tdouble st_vo[8][2] = {};   // Sound Test: per-channel L/R"))
edit("k054539.cpp", ("\t\tdouble lval, rval;\n", "\t\tdouble lval, rval;\n\t\tfor (auto &v : st_vo) v[0] = v[1] = 0;   // Sound Test\n"),
     ("\t\t\t\tlval += cur_val * lvol;\n", "\t\t\t\tst_vo[ch][0] = cur_val * lvol; st_vo[ch][1] = cur_val * rvol;   // Sound Test\n\t\t\t\tlval += cur_val * lvol;\n"))

# Yamaha GEW (MultiPCM): up to 28 slots
edit("gew.h", ("\tstd::unique_ptr<slot_t[]> m_slots;", "\tstd::unique_ptr<slot_t[]> m_slots;\n\tint32_t st_vo[48][2] = {};   // Sound Test: per-slot L/R"))
edit("gew.cpp", ("\t\tint32_t send = 0;\n", "\t\tint32_t send = 0;\n\t\tfor (auto &v : st_vo) v[0] = v[1] = 0;   // Sound Test\n"),
     ("\t\t\t\tsmpl += (m_left_pan_table[vol] * sample) >> TL_SHIFT;\n\t\t\t\tsmpr += (m_right_pan_table[vol] * sample) >> TL_SHIFT;\n",
      "\t\t\t\tst_vo[sl][0] = (m_left_pan_table[vol] * sample) >> TL_SHIFT;   // Sound Test\n\t\t\t\tst_vo[sl][1] = (m_right_pan_table[vol] * sample) >> TL_SHIFT;\n"
      "\t\t\t\tsmpl += st_vo[sl][0];\n\t\t\t\tsmpr += st_vo[sl][1];\n"))

# Ensoniq ES5503: 32 oscillators, through the same FIFO as the mix
edit("es5503.h", ("\tint32_t m_mix[16];", "\tint32_t m_mix[16];\n\tint32_t st_omix[32] = {}, st_olast[32] = {}; u8 st_ochan[32] = {}; std::vector<int32_t> st_ofifo;   // Sound Test: per oscillator"))
edit("es5503.cpp",
     ("\t\t\t\tm_mix[chan] += data * m_volume[osc.vol] * ((onum == (m_oscsenabled - 1)) ? 3 : 1);\n",
      "\t\t\t\tconst int32_t st_v = data * m_volume[osc.vol] * ((onum == (m_oscsenabled - 1)) ? 3 : 1);   // Sound Test\n\t\t\t\tm_mix[chan] += st_v; st_omix[onum] += st_v; st_ochan[onum] = chan;\n"),
     ("\tstd::fill_n(&m_mix[0], m_output_channels, 0);\n", "\tstd::fill_n(&m_mix[0], m_output_channels, 0);\n\tstd::copy_n(st_omix, 32, &st_ofifo[tail * 32]); std::fill_n(st_omix, 32, 0);   // Sound Test\n"),
     ("\t\t\tstd::copy_n(&m_fifo[m_fifo_head * m_output_channels], m_output_channels, &m_last[0]);\n",
      "\t\t\tstd::copy_n(&m_fifo[m_fifo_head * m_output_channels], m_output_channels, &m_last[0]);\n\t\t\tstd::copy_n(&st_ofifo[m_fifo_head * 32], 32, st_olast);   // Sound Test\n"),
     ("\tm_fifo.resize(FIFO_FRAMES * m_output_channels);\n", "\tm_fifo.resize(FIFO_FRAMES * m_output_channels);\n\tst_ofifo.assign(FIFO_FRAMES * 32, 0);   // Sound Test\n"))

# Yamaha YMF271 (OPX): 12 groups of 4 slots (slot n is in group n % 12)
edit("ymf271.h", ("\topx_slot m_slots[NUM_SLOTS];", "\topx_slot m_slots[NUM_SLOTS];\n\tint32_t st_vo[12][2] = {};   // Sound Test: per-group L/R"))
edit("ymf271.cpp", ("\t\tint32_t acc[8] = { 0, 0, 0, 0, 0, 0, 0, 0 };\n", "\t\tint32_t acc[8] = { 0, 0, 0, 0, 0, 0, 0, 0 };\n\t\tfor (auto &v : st_vo) v[0] = v[1] = 0;   // Sound Test\n"),
     ("\t\t\t\tacc[0] += pan(out, s.ch_level[0]);\n",
      "\t\t\t\tst_vo[n % 12][0] += pan(out, s.ch_level[0]) + pan(out, s.ch_level[2]);   // Sound Test\n\t\t\t\tst_vo[n % 12][1] += pan(out, s.ch_level[1]) + pan(out, s.ch_level[3]);\n\t\t\t\tacc[0] += pan(out, s.ch_level[0]);\n"))
print("patch.py: MAME cores patched")
