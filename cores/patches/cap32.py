#!/usr/bin/env python3
"""cap32, the Amstrad CPC core (RcadeStation).

Part 1: fill_pathname's signature. cap32 carries an older libretro-common whose
fill_pathname returns void; RetroArch's (linked into the same WebAssembly
module) returns size_t. wasm-ld keeps one definition and turns calls made with
the other signature into traps ("function signature mismatch: fill_pathname"),
so every disk image crashed retro_load_game ("RuntimeError: unreachable") as
the disk list named it. The stock EmulatorJS build has the same trap. Here
cap32's copy is declared and defined the way RetroArch's is.

Part 2: the keyboard in netplay, and part 3: a state with everything the
CPC snapshot format leaves out (see below).

Usage: python3 cap32.py /path/to/libretro-cap32
"""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def edit(rel, old, new):
    p = root / rel
    s = p.read_text(encoding="latin-1")
    if new in s:
        return
    n = s.count(old)
    if n != 1:
        sys.exit(f"cap32.py: patch point in {rel} found {n}x, expected 1: {old[:70]!r}")
    p.write_text(s.replace(old, new), encoding="latin-1")


# ---- part 1: fill_pathname returns size_t, as RetroArch's does
edit("libretro-common/include/file/file_path.h",
     "void fill_pathname(char *out_path, const char *in_path,",
     "size_t fill_pathname(char *out_path, const char *in_path,   /* RcadeStation: RetroArch's signature */")
edit("libretro-common/file/file_path.c",
     """void fill_pathname(char *out_path, const char *in_path,
      const char *replace, size_t size)
{""",
     """size_t fill_pathname(char *out_path, const char *in_path,   /* RcadeStation: RetroArch's signature */
      const char *replace, size_t size)
{""")
edit("libretro-common/file/file_path.c",
     """   fill_pathname_noext(out_path, tmp_path, replace, size);
}""",
     """   fill_pathname_noext(out_path, tmp_path, replace, size);
   return strlen(out_path);
}""")


# ---- part 2: the keyboard in netplay
# The keyboard reaches cap32 as RetroArch events (keyboard_cb), whenever the
# browser delivers them, so typed keys never travelled with the netplay inputs:
# one player's "1" at Gauntlet's menu changed only their own machine. In a sync
# game (the page sets rcade_kbd.sync) a key event only marks the key in
# rcade_kbd.local, the CPC keys this player holds (a 16-byte matrix image, as
# keyboard_matrix: row = key >> 4, bit = key & 7). The page sends those 16 bytes
# as the record's eight axis words (inputs 16-23, which cap32 never reads as
# axes), and at the start of each frame every machine rebuilds the key matrix
# from the frame's inputs of all four players: their keys, then the two
# joysticks, from scratch, so a re-run frame after a rollback presses exactly
# what the first run did. While autorun types (kbdauto), it drives the matrix.
# The page reaches the struct through retro_get_memory_data(RCADE_KBD_ID).
edit("libretro/retro_events.c", """unsigned int last_input[PORTS_NUMBER] = {0,0};""",
     """unsigned int last_input[PORTS_NUMBER] = {0,0};

/* RcadeStation: the keyboard in netplay (cores/patches/cap32.py, part 2) */
struct rcade_kbd_t { int32_t sync; uint8_t local[16]; };
struct rcade_kbd_t rcade_kbd = { 0 };
#ifdef __EMSCRIPTEN__
extern void *rcade_input_ptr(void) __attribute__((weak));
extern unsigned rcade_frame(void) __attribute__((weak));
#else
/* the desktop app's engine hands these over (desktop/src-tauri/src/engine/step.rs): a weak
 * symbol in a library finds nothing of the app's (and none at all on Windows) */
static void *(*rcade_input_ptr)(void);
static unsigned (*rcade_frame)(void);
RETRO_API void retro_rcade_step_hooks(void *(*input_ptr)(void), unsigned (*frame)(void))
{
   rcade_input_ptr = input_ptr;
   rcade_frame = frame;
}
#endif
#define RCADE_Q 64
#define RCADE_USERS 4
#define RCADE_KEYS 24
static void rcade_kbd_local(unsigned keycode, bool down)
{
   uint8_t k = get_cpckey(keycode);
   if (k == CPC_KEY_NULL || (k >> 4) >= 16)
      return;
   if (down)
      rcade_kbd.local[k >> 4] |= bit_values[k & 7];
   else
      rcade_kbd.local[k >> 4] &= (uint8_t) ~bit_values[k & 7];
}
bool ev_joysticks(void);
static void _process_joy(int playerID);
void rcade_kbd_frame(void)
{
   const int16_t *in;
   int u, r;
   if (!rcade_kbd.sync || !rcade_input_ptr || !rcade_frame || process_events != ev_joysticks)
      return;
   in = (const int16_t *) rcade_input_ptr() + (rcade_frame() % RCADE_Q) * RCADE_USERS * RCADE_KEYS;
   memset(keyboard_matrix, 0xff, 16);
   for (u = 0; u < RCADE_USERS; u++)
      for (r = 0; r < 8; r++) {
         uint16_t w = (uint16_t) in[u * RCADE_KEYS + 16 + r];
         keyboard_matrix[r * 2] &= (uint8_t) ~(w & 0xff);
         keyboard_matrix[r * 2 + 1] &= (uint8_t) ~(w >> 8);
      }
   /* the joysticks press their keys again on top (_process_joy only acts on
    * changes, so it forgets what it held); ev_joysticks after the frame then
    * finds nothing new */
   last_input[0] = last_input[1] = 0;
   _process_joy(ID_PLAYER2);
   if (!(amstrad_devices[0] == RETRO_DEVICE_AMSTRAD_KEYBOARD &&
         retro_computer_cfg.padcfg[ID_PLAYER1] != PADCFG_AUTO))
      _process_joy(ID_PLAYER1);
}""")
# cap32's pad shortcuts (combo key + a button: its on-screen keyboard, typing
# RUN"DISK, |CPM...) are off in a sync game: the on-screen keyboard's state
# can't be shared, and every player has the keyboard, synced.
edit("libretro/retro_events.c", """   if(!ev_events())
      _process_joy(ID_PLAYER1);""", """   if(rcade_kbd.sync || !ev_events())   /* RcadeStation: no shortcuts in a sync game (part 2) */
      _process_joy(ID_PLAYER1);""")
edit("libretro/retro_events.c", """static void keyboard_cb(bool down, unsigned keycode, uint32_t character, uint16_t mod)
{""", """static void keyboard_cb(bool down, unsigned keycode, uint32_t character, uint16_t mod)
{
   if (rcade_kbd.sync) {            /* RcadeStation: netplay sends it (part 2) */
      rcade_kbd_local(keycode, down);
      return;
   }""")
# cap32 reads its inputs after emulating a frame (retro_PollEvent follows
# retro_loop), so a key typed before frame f first counts in frame f+1. The
# rebuild runs before the frame instead: frame f's keys count in frame f, as
# a key typed the ordinary way just before it does.
edit("libretro/libretro-core.c", """   retro_loop();

   retro_PollEvent();""", """   { extern void rcade_kbd_frame(void); rcade_kbd_frame(); }   /* RcadeStation: part 2 */
   retro_loop();

   retro_PollEvent();""")
edit("libretro/libretro-core.c", """void *retro_get_memory_data(unsigned id)
{""", """#define RCADE_KBD_ID 0x300
void *retro_get_memory_data(unsigned id)
{
   { struct rcade_kbd_t { int32_t sync; uint8_t local[16]; }; extern struct rcade_kbd_t rcade_kbd;   /* RcadeStation: part 2 */
     if (id == RCADE_KBD_ID) return &rcade_kbd; }""")
edit("libretro/libretro-core.c", """size_t retro_get_memory_size(unsigned id)
{""", """size_t retro_get_memory_size(unsigned id)
{
   if (id == RCADE_KBD_ID) return 4 + 16;   /* RcadeStation: part 2 */""")


# ---- part 3: a state that brings back everything
# cap32's state is a CPC snapshot (.SNA): the registers of the chips and the
# RAM. It leaves out what the emulator keeps beside the chips: where the
# emulated monitor is in its sweep (which decides where a frame ends, so when
# inputs are read), the line being drawn, the sound generators' counters, the
# floppy controller in the middle of a command (only its motor is in the
# snapshot) and the drive heads, and autorun typing RUN"GAME. A rollback or a
# guest joining from the host's state came back with the old values: the
# picture shifted for a frame or (Match Day) 80 frames, and a rollback while
# autorun typed or a disk loaded sent the machines apart.
# An extra block follows the snapshot, with a mark ("RCX1" and its length)
# so states without it still load. Each file saves its own variables; a
# pointer is kept as an offset or as which of the possible targets it was, so
# the state is the same on every machine and in every copy of the core. What a
# player sets for themselves (the palette, the sound format) is not in it.
def append(rel, mark, text):
    p = root / rel
    s = p.read_text(encoding="latin-1")
    if mark in s:
        return
    p.write_text(s.rstrip("\n") + "\n" + text, encoding="latin-1")


RCX = """
#ifndef RCX
#define RCX(v) do { if (p) { if (save) memcpy(p + n, &(v), sizeof(v)); else memcpy(&(v), p + n, sizeof(v)); } n += sizeof(v); } while (0)
/* A struct holding NP pointers in a row from field PF on, saved in its 32-bit (browser)
 * layout on every build, so the desktop app's 64-bit core and the browser's write the same
 * bytes: WOFF = where the pointers start there, WSIZE = its size there. The pointers go in as
 * 0 (the caller saves what they point at as numbers and sets them again after a load); the
 * fields after them only need 4-byte alignment, so they keep their order and spacing. */
#include <stddef.h>
#define RCXP(v, T, PF, NP, WOFF, WSIZE) do { \
   size_t rt_ = offsetof(T, PF) + (NP) * sizeof(void *), rl_ = (WSIZE) - (WOFF) - 4 * (NP); \
   if (p) { \
      if (save) { memset(p + n, 0, (WSIZE)); memcpy(p + n, &(v), (WOFF)); memcpy(p + n + (WOFF) + 4 * (NP), (uint8_t *)&(v) + rt_, rl_); } \
      else { memcpy(&(v), p + n, (WOFF)); memcpy((uint8_t *)&(v) + rt_, p + n + (WOFF) + 4 * (NP), rl_); } \
   } \
   n += (WSIZE); } while (0)
#endif
"""

append("cap32/crtc.c", "rcade_crtc_state", """
/* ---- RcadeStation: the display's state beside the snapshot (cores/patches/cap32.py part 3) */""" + RCX + """
/* the layout RCXP writes (see RCX above): the browser's, checked there; the parts after the
 * pointers keep their spacing everywhere */
#if UINTPTR_MAX == 0xffffffffu
_Static_assert(offsetof(t_CRTC, CharInstMR) == 116 && sizeof(t_CRTC) == 160, "t_CRTC layout changed: update RCXP");
#endif
_Static_assert(offsetof(t_CRTC, reg_select) == offsetof(t_CRTC, CharInstMR) + 2 * sizeof(void *)
               && offsetof(t_CRTC, interrupt_sl) - offsetof(t_CRTC, reg_select) == 32, "t_CRTC layout changed: update RCXP");
size_t rcade_crtc_state(uint8_t *p, int save)
{
   size_t n = 0;
   void (*mr)(void) = CRTC.CharInstMR, (*sl)(void) = CRTC.CharInstSL;
   int32_t imr = 0, isl = 0, ipr = -1, imm = -1, rw = -1, ro = -1, rs = -1, rp = -1, k;
   unsigned int palette[34];
   t_CRTC c = CRTC;
   t_GateArray ga = GateArray;
   if (save) {
      imr = mr == (void(*)(void))CharMR1 ? 1 : mr == (void(*)(void))CharMR2 ? 2 : 0;
      isl = sl == (void(*)(void))CharSL1 ? 1 : sl == (void(*)(void))CharSL2 ? 2 : 0;
      ipr = PreRender == CPC.scr_prerendernorm ? 0 : PreRender == CPC.scr_prerenderbord ? 1 : PreRender == CPC.scr_prerendersync ? 2 : -1;
      for (k = 0; k < 4; k++) if (ModeMap == ModeMaps[k]) imm = k;
      if (RendWid) rw = (int32_t)(RendWid - HorzPix);
      if (RendOut) ro = (int32_t)(RendOut - RendBuff);
      if (RendStart) rs = (int32_t)((uint8_t*)RendStart - RendBuff);
      if (RendPos) rp = (int32_t)((uint8_t*)RendPos - RendBuff);
      c.CharInstMR = c.CharInstSL = NULL;
   }
   RCXP(c, t_CRTC, CharInstMR, 2, 116, 160); RCX(imr); RCX(isl); RCX(ipr); RCX(imm); RCX(rw); RCX(ro); RCX(rs); RCX(rp);
   RCX(ga); RCX(VDU);
   RCX(flags1); RCX(new_dt); RCX(LastPreRend); RCX(MinVSync); RCX(MaxVSync);
   RCX(iMonHSPeakPos); RCX(iMonHSStartPos); RCX(iMonHSEndPos); RCX(iMonHSPeakToStart);
   RCX(iMonHSStartToPeak); RCX(iMonHSEndToPeak); RCX(iMonHSPeakToEnd);
   RCX(HorzPos); RCX(MonHSYNC); RCX(MonFreeSync); RCX(HSyncDuration); RCX(MinHSync); RCX(MaxHSync);
   RCX(HadP); RCX(PosShift); RCX(HorzChar); RCX(HorzMax); RCX(HorzPix); RCX(RendBuff); RCX(PrData);
   if (p && !save) {
      CRTC = c;
      CRTC.CharInstMR = imr == 1 ? (void(*)(void))CharMR1 : imr == 2 ? (void(*)(void))CharMR2 : NULL;
      CRTC.CharInstSL = isl == 1 ? (void(*)(void))CharSL1 : isl == 2 ? (void(*)(void))CharSL2 : NULL;
      memcpy(palette, GateArray.palette, sizeof(palette));   /* the colours are the player's own setting */
      GateArray = ga;
      memcpy(GateArray.palette, palette, sizeof(palette));
      if (ipr == 0) PreRender = CPC.scr_prerendernorm;
      else if (ipr == 1) PreRender = CPC.scr_prerenderbord;
      else if (ipr == 2) PreRender = CPC.scr_prerendersync;
      if (imm >= 0) ModeMap = ModeMaps[imm];
      RendWid = rw >= 0 ? HorzPix + rw : NULL;
      RendOut = ro >= 0 ? RendBuff + ro : NULL;
      RendStart = rs >= 0 ? (uint32_t *)(RendBuff + rs) : NULL;
      RendPos = rp >= 0 ? (uint32_t *)(RendBuff + rp) : NULL;
   }
   return n;
}
""")

append("cap32/psg.c", "rcade_psg_state", """
/* ---- RcadeStation: the sound generators' state beside the snapshot (cores/patches/cap32.py part 3) */""" + RCX + """
static void (* const rcade_env_cases[])(void) = { Case_EnvType_0_3__9, Case_EnvType_4_7__15, Case_EnvType_8,
   Case_EnvType_10, Case_EnvType_11, Case_EnvType_12, Case_EnvType_13, Case_EnvType_14 };
size_t rcade_psg_state(uint8_t *p, int save)
{
   size_t n = 0;
   int32_t env = -1, k;
   t_PSG g = PSG;
   if (save) {
      for (k = 0; k < 8; k++) if (Case_EnvType == rcade_env_cases[k]) env = k;
      g.Synthesizer = NULL;
   }
   RCX(g); RCX(env); RCX(LoopCount); RCX(LoopCountInit);
   RCX(Ton_EnA); RCX(Ton_EnB); RCX(Ton_EnC); RCX(Noise_EnA); RCX(Noise_EnB); RCX(Noise_EnC);
   RCX(Envelope_EnA); RCX(Envelope_EnB); RCX(Envelope_EnC);
   RCX(Ton_Counter_A); RCX(Ton_Counter_B); RCX(Ton_Counter_C); RCX(Noise_Counter); RCX(Noise);
   RCX(Envelope_Counter); RCX(Ton_A); RCX(Ton_B); RCX(Ton_C); RCX(Left_Chan); RCX(Right_Chan); RCX(LevelTape);
   if (p && !save) {
      void (*synth)(void) = PSG.Synthesizer;   /* the sound format is the player's own */
      PSG = g;
      PSG.Synthesizer = synth;
      if (env >= 0) Case_EnvType = rcade_env_cases[env];
   }
   return n;
}
""")

append("cap32/fdc.c", "rcade_fdc_state", """
/* ---- RcadeStation: the floppy controller and drive heads beside the snapshot (cores/patches/cap32.py part 3) */""" + RCX + """
#if UINTPTR_MAX == 0xffffffffu
_Static_assert(offsetof(t_FDC, cmd_handler) == 40 && sizeof(t_FDC) == 72, "t_FDC layout changed: update RCXP");
#endif
_Static_assert(offsetof(t_FDC, command) == offsetof(t_FDC, cmd_handler) + 3 * sizeof(void *)
               && offsetof(t_FDC, result) - offsetof(t_FDC, command) == 12, "t_FDC layout changed: update RCXP");
size_t rcade_fdc_state(uint8_t *p, int save)
{
   size_t n = 0;
   int32_t cmd = -1, drv = -1, trk = -1, side = -1, bk = -1, bo = 0, eo = 0, k, s;
   t_FDC f = FDC;
   t_drive *d[2] = { &driveA, &driveB };
   uint32_t heads[2][4];
   if (save) {
      for (k = 0; k < (int32_t)(sizeof(fdc_cmd_table) / sizeof(fdc_cmd_table[0])); k++)
         if (FDC.cmd_handler == fdc_cmd_table[k].cmd_handler) { cmd = k; break; }
      drv = active_drive == &driveA ? 0 : active_drive == &driveB ? 1 : -1;
      if (drv >= 0 && active_track)
         for (k = 0; k < DSK_TRACKMAX && trk < 0; k++)
            for (s = 0; s < DSK_SIDEMAX; s++)
               if (active_track == &d[drv]->track[k][s]) { trk = k; side = s; break; }
      /* the data pointers: into a track's data (any drive, track and side:
       * bk = 1 + its number), or the format buffer (bk = 0) */
      if (FDC.buffer_ptr) {
         unsigned char *base = NULL;
         int32_t t, dv;
         for (dv = 0; dv < 2 && bk < 0; dv++)
            for (t = 0; t < DSK_TRACKMAX && bk < 0; t++)
               for (s = 0; s < DSK_SIDEMAX; s++) {
                  t_track *tr = &d[dv]->track[t][s];
                  if (tr->data && FDC.buffer_ptr >= tr->data && FDC.buffer_ptr <= tr->data + tr->size) {
                     bk = 1 + (dv * DSK_TRACKMAX + t) * DSK_SIDEMAX + s; base = tr->data; break;
                  }
               }
         if (bk < 0 && pbGPBuffer && FDC.buffer_ptr >= pbGPBuffer && FDC.buffer_ptr <= pbGPBuffer + 128 * 1024) { bk = 0; base = pbGPBuffer; }
         if (base) { bo = (int32_t)(FDC.buffer_ptr - base); eo = (int32_t)(FDC.buffer_endptr - base); }
      }
      f.cmd_handler = NULL; f.buffer_ptr = f.buffer_endptr = NULL;
      for (k = 0; k < 2; k++) {
         heads[k][0] = d[k]->current_track; heads[k][1] = d[k]->current_side;
         heads[k][2] = d[k]->current_sector; heads[k][3] = d[k]->flipped;
      }
   }
   RCXP(f, t_FDC, cmd_handler, 3, 40, 72); RCX(cmd); RCX(drv); RCX(trk); RCX(side); RCX(bk); RCX(bo); RCX(eo); RCX(heads);
   RCX(read_status_delay);
   if (p && !save) {
      FDC = f;
      FDC.cmd_handler = cmd >= 0 ? fdc_cmd_table[cmd].cmd_handler : NULL;
      active_drive = drv == 0 ? &driveA : drv == 1 ? &driveB : NULL;
      active_track = drv >= 0 && trk >= 0 ? &d[drv]->track[trk][side] : NULL;
      FDC.buffer_ptr = FDC.buffer_endptr = NULL;
      if (bk == 0 && pbGPBuffer) { FDC.buffer_ptr = pbGPBuffer + bo; FDC.buffer_endptr = pbGPBuffer + eo; }
      else if (bk > 0) {
         int32_t i = bk - 1, ss = i % DSK_SIDEMAX, t = (i / DSK_SIDEMAX) % DSK_TRACKMAX, dv = i / (DSK_SIDEMAX * DSK_TRACKMAX);
         t_track *tr = dv < 2 ? &d[dv]->track[t][ss] : NULL;
         if (tr && tr->data) { FDC.buffer_ptr = tr->data + bo; FDC.buffer_endptr = tr->data + eo; }
      }
      for (k = 0; k < 2; k++) {
         d[k]->current_track = heads[k][0]; d[k]->current_side = heads[k][1];
         d[k]->current_sector = heads[k][2]; d[k]->flipped = heads[k][3];
      }
   }
   return n;
}
""")

append("cap32/kbdauto.c", "rcade_kbdauto_state", """
/* ---- RcadeStation: autorun's typing beside the snapshot (cores/patches/cap32.py part 3) */""" + RCX + """
size_t rcade_kbdauto_state(uint8_t *p, int save)
{
   size_t n = 0;
   RCX(kbd_feedbuf); RCX(kbd_feedbuf_pos); RCX(kbd_mode); RCX(old); RCX(wait_loop);
   return n;
}
""")

append("libretro/retro_events.c", "rcade_events_state", """
/* ---- RcadeStation: input handling's state beside the snapshot (cores/patches/cap32.py part 3) */""" + RCX + """
size_t rcade_events_state(uint8_t *p, int save)
{
   size_t n = 0;
   int32_t pe = 0, pk = 0;
   if (save) {
      pe = process_events == ev_autorun ? 1 : process_events == ev_joysticks ? 0 : 2;
      pk = process_ev_key == _ev_key ? 1 : 0;
   }
   RCX(pe); RCX(pk); RCX(autorun_delay); RCX(wait_computer); RCX(last_input); RCX(keyboard_matrix);
   if (p && !save) {
      process_events = pe == 1 ? ev_autorun : pe == 0 ? ev_joysticks : ev_events;
      process_ev_key = pk ? _ev_key : _ev_key_null;
   }
   return n;
}
""")

append("libretro/retro_ui.c", "rcade_ui_state", """
/* ---- RcadeStation: the status bar beside the snapshot (cores/patches/cap32.py part 3) */""" + RCX + """
size_t rcade_ui_state(uint8_t *p, int save)
{
   size_t n = 0;
   uint8_t bar = (ui_status & INTERNAL_UI_STATUSBAR) ? 1 : 0;   /* only the status bar: the rest is the player's own */
   RCX(statusbar_timer); RCX(statusbar_height); RCX(bar);
   if (p && !save) {
      if (bar) ui_status |= INTERNAL_UI_STATUSBAR;
      else ui_status &= (unsigned char) ~INTERNAL_UI_STATUSBAR;
   }
   return n;
}
""")

append("cap32/cap32.c", "rcade_cpc_state", """
/* ---- RcadeStation: the rest of the machine beside the snapshot (cores/patches/cap32.py part 3) */""" + RCX + """
extern uint32_t *retro_getScreenPtr(void);
extern int iCycleCount, iWSAdjust;
size_t rcade_crtc_state(uint8_t *p, int save);
size_t rcade_psg_state(uint8_t *p, int save);
size_t rcade_fdc_state(uint8_t *p, int save);
size_t rcade_kbdauto_state(uint8_t *p, int save);
size_t rcade_events_state(uint8_t *p, int save);
size_t rcade_ui_state(uint8_t *p, int save);
#define RCADE_RCX_MARK 0x31584352u   /* "RCX1" */
/* p = NULL: the block's size. Saving writes it; loading takes it only if the mark and length match. */
size_t rcade_extra_state(uint8_t *p, int save)
{
   size_t n = 8;
   int32_t sb = 0, sp = 0, sbp = -1;
   uint32_t head[2] = { RCADE_RCX_MARK, 0 };
   if (p && !save) {
      memcpy(head, p, 8);
      if (head[0] != RCADE_RCX_MARK || head[1] != rcade_extra_state(NULL, 0))
         return 0;
   }
   if (save) {
      uint32_t *scr = retro_getScreenPtr();
      sb = (int32_t)(CPC.scr_base - scr); sp = (int32_t)(CPC.scr_pos - scr);
      if (CPC.snd_bufferptr && pbSndBuffer) sbp = (int32_t)(CPC.snd_bufferptr - pbSndBuffer);
   }
   RCX(sb); RCX(sp); RCX(sbp); RCX(CPC.cycle_count); RCX(CPC.keyboard_line); RCX(CPC.tape_motor);
   RCX(PPI); RCX(iCycleCount); RCX(iWSAdjust);
   n += rcade_crtc_state(p ? p + n : NULL, save);
   n += rcade_psg_state(p ? p + n : NULL, save);
   n += rcade_fdc_state(p ? p + n : NULL, save);
   n += rcade_kbdauto_state(p ? p + n : NULL, save);
   n += rcade_events_state(p ? p + n : NULL, save);
   n += rcade_ui_state(p ? p + n : NULL, save);
   if (p && save) { head[1] = (uint32_t)n; memcpy(p, head, 8); }
   if (p && !save) {
      uint32_t *scr = retro_getScreenPtr();
      CPC.scr_base = scr + sb; CPC.scr_pos = scr + sp;
      if (sbp >= 0 && pbSndBuffer) CPC.snd_bufferptr = pbSndBuffer + sbp;
   }
   return n;
}
""")

edit("libretro/libretro-core.c", """size_t retro_serialize_size(void)
{
   int dwSnapSize = sizeof(t_SNA_header);
   dwSnapSize += get_ram_size();
   return dwSnapSize;
}""", """extern size_t rcade_extra_state(uint8_t *p, int save);   /* RcadeStation: part 3 */
size_t retro_serialize_size(void)
{
   int dwSnapSize = sizeof(t_SNA_header);
   dwSnapSize += get_ram_size();
   return dwSnapSize + rcade_extra_state(NULL, 1);
}""")
edit("libretro/libretro-core.c", """   error = snapshot_save_mem((uint8_t *) data, size);
   if(!error)
      return true;""", """   error = snapshot_save_mem((uint8_t *) data, size);
   if(!error) {
      size_t sna = sizeof(t_SNA_header) + get_ram_size();   /* RcadeStation: part 3 */
      if (size >= sna + rcade_extra_state(NULL, 1))
         rcade_extra_state((uint8_t *) data + sna, 1);
      return true;
   }""")
edit("libretro/libretro-core.c", """   return !snapshot_load_mem((uint8_t *) data, size);""",
     """   size_t sna = sizeof(t_SNA_header) + get_ram_size();   /* RcadeStation: part 3 */
   if (snapshot_load_mem((uint8_t *) data, size))
      return false;
   if (size >= sna + 8)
      rcade_extra_state((uint8_t *) data + sna, 0);
   return true;""")
