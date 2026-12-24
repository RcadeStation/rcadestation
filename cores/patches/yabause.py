#!/usr/bin/env python3
"""CD audio from CHD discs plays from the right place (Yabause, Saturn).

In a CHD made from a bin/cue, an audio track's 2-second lead-in (its pregap,
PGTYPE "V...") is stored in the track's data and counted in its FRAMES. The
sector lookup counted it a second time, and also took it off the disc-wide
sector number instead of the in-track one, so each track began 150 sectors
(2 s) early per track before it: by track 22 of Albert Odyssey the music
started 40 s early, inside another song. Players heard stray clips of other
tracks before the right music took over. bin/cue discs were never affected.

The lookup now works from where each track really starts: a track whose
pregap is stored reads it from the CHD; one whose pregap isn't (no "V") reads
silence there, and its table of contents counts the pregap once.

Usage: python3 yabause.py /path/to/yabause
"""
import re
import sys
from pathlib import Path

top = Path(sys.argv[1])
TAG = "RcadeStation: CHD pregaps"
SRC = "yabause/src/cd-libretro.c"


def edit(rel, old, new):
    p = top / rel
    s = p.read_text()
    if new in s:
        return
    if s.count(old) != 1:
        sys.exit(f"patch point not found (or not unique) in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


# the track table remembers whether a pregap's sectors are in the CHD
edit(SRC, """   u32 logframeofs;
   int isZip;""", f"""   u32 logframeofs;
   u32 rcade_pgstored;   /* {TAG}: the pregap's sectors are in the CHD */
   int isZip;""")

edit(SRC, """    trk[num_tracks].pregap = pregap;
    trk[num_tracks].postgap = postgap;
""", f"""    trk[num_tracks].pregap = pregap;
    trk[num_tracks].postgap = postgap;
    trk[num_tracks].rcade_pgstored = pg_type[0] == 'V';   /* {TAG} */
""")

# table of contents: a stored pregap is part of FRAMES, an unstored one comes on top
edit(SRC, """    trk[num_tracks].fad_end = trk[num_tracks].fad_start + (frame - 1) - pregap;""",
     f"""    trk[num_tracks].fad_end = trk[num_tracks].fad_start + (frame - 1)
       - (trk[num_tracks].rcade_pgstored ? pregap : 0);   /* {TAG} */""")

edit(SRC, """    logofs += trk[i].pregap;
    logofs += trk[i].postgap;
    logofs += trk[i].frames;""", f"""    if (!trk[i].rcade_pgstored) logofs += trk[i].pregap;   /* {TAG}: stored ones are in frames */
    logofs += trk[i].postgap;
    logofs += trk[i].frames;""")

edit(SRC, """      if (loglba < disc.session[i].track[j+1].logframeofs) {
        if ((loglba > disc.session[i].track[j].pregap)) {
          loglba -= disc.session[i].track[j].pregap;
        }
        physlba = disc.session[i].track[j].physframeofs + (loglba - disc.session[i].track[j].logframeofs);
        chdlba = physlba - disc.session[i].track[j].physframeofs + disc.session[i].track[j].chdframeofs;
        track = &disc.session[i].track[j];
        break;
      }""", f"""      if (loglba < disc.session[i].track[j+1].logframeofs) {{
        /* {TAG}: count from where this track starts */
        track_info_struct *t = &disc.session[i].track[j];
        u32 o = loglba - t->logframeofs;
        if (!t->rcade_pgstored) {{
          if (o < t->pregap) {{ memset(buffer, 0, t->sector_size); return 1; }}   /* silence */
          o -= t->pregap;
        }}
        if (o >= t->frames) {{ memset(buffer, 0, t->sector_size); return 1; }}     /* postgap */
        physlba = t->physframeofs + o;
        chdlba = t->chdframeofs + o;
        track = t;
        break;
      }}""")


# ---------------------------------------------------------------- faster SH-2 interpreter
# In the browser each SH-2 instruction cost two calls through function pointers
# (fetch, then the opcode's handler). WebAssembly makes those calls dear, and the
# dispatch loop alone was ~30% of a frame in Alien Trilogy. Now:
#  - an instruction in high work RAM (where games run) is read directly;
#  - the handler is picked by a switch over a byte index, so the compiler calls
#    it directly and can inline it, instead of a pointer call per instruction;
#  - that switch is built into the main loop, the branch delay slot and the
#    idle-loop code (always_inline), so an instruction costs one call, not two:
#    on a Galaxy Tab S4, Alien Trilogy went from 24.8 to 21.4 ms a frame.
# Same handlers, same order, same results: only the way they are reached changed.
FAST = "RcadeStation: fast SH-2 dispatch"
SH2INT = "yabause/src/sh2int.c"
_s = (top / SH2INT).read_text()
_dec = _s[_s.index("static opcodefunc decode("):_s.index("int SH2InterpreterInit(")]
# every handler decode() names, the SH-2-only ones too ("model == SHMT_SH1 ? &SH2undecoded : &SH2dt")
_handlers = sorted(set(re.findall(r"&(SH2\w+)", _dec)))
_cases = "\n".join(f"      case {i}: {h}(sh); return;" for i, h in enumerate(_handlers))
_table = ", ".join(_handlers)

edit(SH2INT, """static void FASTCALL SH2delay(SH2_struct * sh, u32 addr)
{""", f"""/* {FAST} */
static __inline__ __attribute__((always_inline)) void rcade_exec_op(SH2_struct *sh, u16 ins);
static u8 rcade_opidx[0x10000];
static int rcade_opidx_ready;

static void FASTCALL SH2delay(SH2_struct * sh, u32 addr)
{{""")

# the delay slot after a branch runs through the same switch
edit(SH2INT, """      sh->instruction = ((fetchfunc *)sh->fetchlist)[(addr >> 20) & 0x0FF](sh, addr);
   }

   // Execute it
   ((opcodefunc *)sh->opcodes)[sh->instruction](sh);
   sh->regs.PC -= 2;""", f"""      sh->instruction = ((fetchfunc *)sh->fetchlist)[(addr >> 20) & 0x0FF](sh, addr);
   }}

   // Execute it ({FAST})
   if (rcade_opidx_ready && sh->model != SHMT_SH1)
      rcade_exec_op(sh, sh->instruction);
   else
      ((opcodefunc *)sh->opcodes)[sh->instruction](sh);
   sh->regs.PC -= 2;""")

edit(SH2INT, """int SH2InterpreterInit(enum SHMODELTYPE model, SH2_struct *msh, SH2_struct *ssh)
{""", f"""/* {FAST}: every handler decode() can return, in a fixed order */
static const opcodefunc rcade_ops[] = {{ {_table} }};

static __inline__ __attribute__((always_inline)) void rcade_exec_op(SH2_struct *sh, u16 ins)
{{
   switch (rcade_opidx[ins])
   {{
{_cases}
      default: ((opcodefunc *)sh->opcodes)[ins](sh); return;
   }}
}}

static void rcade_build_opidx(SH2_struct *sh)
{{
   int i, k;
   for (i = 0; i < 0x10000; i++)
   {{
      rcade_opidx[i] = 0xFF;   /* not in the list: called through the table as before */
      for (k = 0; k < (int)(sizeof(rcade_ops) / sizeof(rcade_ops[0])); k++)
         if ((void *)rcade_ops[k] == sh->opcodes[i]) {{ rcade_opidx[i] = (u8)k; break; }}
   }}
   rcade_opidx_ready = 1;
}}

int SH2InterpreterInit(enum SHMODELTYPE model, SH2_struct *msh, SH2_struct *ssh)
{{""")

edit(SH2INT, """	if (ssh)
	{
		for(i = 0;i < 0x10000;i++)
			ssh->opcodes[i] = msh->opcodes[i];
	}
""", f"""	if (ssh)
	{{
		for(i = 0;i < 0x10000;i++)
			ssh->opcodes[i] = msh->opcodes[i];
	}}

   if (model != SHMT_SH1)   /* {FAST} */
      rcade_build_opidx(msh);
""")

edit(SH2INT, """   while(context->cycles < cycles)
   {
      int cycles_before = context->cycles;
      int cycles_diff = 0;
      // Fetch Instruction

      if (yabsys.sh2_cache_enabled)""", f"""   /* {FAST}: the usual case, no cache emulation and not the CD block's SH-1 */
   if (!yabsys.sh2_cache_enabled && context->model != SHMT_SH1 && rcade_opidx_ready)
   {{
      fetchfunc *fetch = (fetchfunc *)context->fetchlist;
      while (context->cycles < cycles)
      {{
         const u32 pc = context->regs.PC;
         u16 ins;
         if (((pc >> 20) & 0xF0) == 0x60)   /* high work RAM, as FetchHWram reads it */
            ins = T2ReadWord(HighWram, pc & 0xFFFFF);
         else
            ins = fetch[(pc >> 20) & 0x0FF](context, pc);
         context->instruction = ins;
         rcade_exec_op(context, ins);
      }}
      return;
   }}

   while(context->cycles < cycles)
   {{
      int cycles_before = context->cycles;
      int cycles_diff = 0;
      // Fetch Instruction

      if (yabsys.sh2_cache_enabled)""")


# ---- RcadeStation: faster layer priority in the software compositor
# TitanDigPixel() picks, for every screen pixel, the two layers on top: it
# scanned priority 7 down to 1 and, for each, the six layers (sprite first),
# 42 compares per pixel (about 1.4 ms a frame in Chrome on Alien Trilogy, a
# seventh of the frame). Each layer's priority is now read once and the top
# two kept as keys (priority * 8 + layer): the same two layers in the same
# order, since a higher priority wins and, at equal priority, the higher layer
# number did (the scan went from the sprite layer down), so the pictures are
# identical (checked frame by frame against the old code).
TITAN = "yabause/src/titan/titan.c"
edit(TITAN, """   //sort the pixels from highest to lowest priority
   for (priority = 7; priority > 0; priority--)
   {
      int which_layer;

      for (which_layer = TITAN_SPRITE; which_layer >= 0; which_layer--)
      {
         if (tt_context.vdp2framebuffer[which_layer][pos].priority == priority)
         {
            pixel_stack[pixel_stack_pos] = tt_context.vdp2framebuffer[which_layer][pos];
            pixel_stack_pos++;

            if (pixel_stack_pos == 2)
               goto finished;//backscreen is unnecessary in this case
         }
      }
   }

   pixel_stack[pixel_stack_pos] = tt_context.backscreen[pos];

finished:
""", """   /* RcadeStation: the two layers on top, each priority read once (cores/patches/yabause.py) */
   {
      int k0 = -1, k1 = -1, which_layer;
      (void)priority;
      for (which_layer = TITAN_SPRITE; which_layer >= 0; which_layer--)
      {
         const unsigned p = tt_context.vdp2framebuffer[which_layer][pos].priority;
         if (p - 1u < 7u)   /* 1..7; 0 is not shown */
         {
            const int key = (int)(p * 8u) + which_layer;
            if (key > k0) { k1 = k0; k0 = key; }
            else if (key > k1) k1 = key;
         }
      }
      if (k0 >= 0)
         pixel_stack[pixel_stack_pos++] = tt_context.vdp2framebuffer[k0 & 7][pos];
      if (k1 >= 0)
         pixel_stack[pixel_stack_pos++] = tt_context.vdp2framebuffer[k1 & 7][pos];
      if (pixel_stack_pos < 2)
         pixel_stack[pixel_stack_pos] = tt_context.backscreen[pos];
   }
""")

# ...and its blend and transparency tests called directly: they were function
# pointers (tt_context.blend / .trans), one or two indirect calls per pixel,
# which the compiler can't inline. The pointers are still set (and still say
# whether a mode was chosen); the pixel code switches on the same mode.
edit(TITAN, """static u32 TitanDigPixel(int pos, int y)
{""", """static int rcade_blend_mode = TITAN_BLEND_TOP;   /* as TitanSetBlendingMode() last chose */

static INLINE u32 rcade_blend(u32 top, u32 bottom)
{
   if (rcade_blend_mode == TITAN_BLEND_BOTTOM)
      return TitanBlendPixelsBottom(top, bottom);
   if (rcade_blend_mode == TITAN_BLEND_ADD)
      return TitanBlendPixelsAdd(top, bottom);
   return TitanBlendPixelsTop(top, bottom);
}

static INLINE int rcade_trans(u32 pixel)
{
   if (rcade_blend_mode == TITAN_BLEND_BOTTOM || rcade_blend_mode == TITAN_BLEND_ADD)
      return TitanTransBit(pixel) != 0;
   return TitanTransAlpha(pixel);
}

static u32 TitanDigPixel(int pos, int y)
{""")
edit(TITAN, """      pixel_stack[0].pixel = tt_context.blend(pixel_stack[0].pixel, tt_context.linescreen[pixel_stack[0].linescreen][y]);""",
     """      pixel_stack[0].pixel = rcade_blend(pixel_stack[0].pixel, tt_context.linescreen[pixel_stack[0].linescreen][y]);""")
for _ in range(2):
    edit(TITAN, """      if (tt_context.trans(pixel_stack[0].pixel))
      {
         u32 bottom = pixel_stack[1].pixel;
         pixel_stack[0].pixel = tt_context.blend(pixel_stack[0].pixel, bottom);
      }

      //sprite""" if _ == 0 else """   else
   {
      if (tt_context.trans(pixel_stack[0].pixel))
      {
         u32 bottom = pixel_stack[1].pixel;
         pixel_stack[0].pixel = tt_context.blend(pixel_stack[0].pixel, bottom);
      }
   }""", """      if (rcade_trans(pixel_stack[0].pixel))
      {
         u32 bottom = pixel_stack[1].pixel;
         pixel_stack[0].pixel = rcade_blend(pixel_stack[0].pixel, bottom);
      }

      //sprite""" if _ == 0 else """   else
   {
      if (rcade_trans(pixel_stack[0].pixel))
      {
         u32 bottom = pixel_stack[1].pixel;
         pixel_stack[0].pixel = rcade_blend(pixel_stack[0].pixel, bottom);
      }
   }""")
edit(TITAN, """void TitanSetBlendingMode(int blend_mode)
{""", """void TitanSetBlendingMode(int blend_mode)
{
   rcade_blend_mode = (blend_mode == TITAN_BLEND_BOTTOM || blend_mode == TITAN_BLEND_ADD) ? blend_mode : TITAN_BLEND_TOP;""")


# ---- RcadeStation: the idle-loop code runs on the fast path too
# Each time an SH-2 starts a slice (about 2,600 times a frame), sh2idle.c first
# runs instructions itself, looking for a loop that only waits (to skip it):
# up to the next conditional branch, then the loop body twice while it checks
# each instruction. It fetched and ran each of those through two function
# pointers. In Alien Trilogy that was a third of all instructions, and the
# check found an idle loop about once in 2,000 tries. It now uses the same
# fetch (work RAM read directly) and dispatch switch as the main loop, so the
# same handlers run in the same order and nothing the game sees changes
# (pictures and sound hash identically frame by frame). Branch delay slots
# (SH2delay) read work RAM directly as well.
IDLE = "yabause/src/sh2idle.c"
edit(SH2INT, """FASTCALL void SH2InterpreterExec(SH2_struct *context, u32 cycles)
{
   SH2HandleInterrupts(context);""", f"""/* {FAST}: for the idle-loop code in sh2idle.c (no cache emulation, not the SH-1) */
void FASTCALL rcade_sh2_run(SH2_struct *sh)
{{
   if (rcade_opidx_ready && sh->model != SHMT_SH1)
      rcade_exec_op(sh, sh->instruction);
   else
      ((opcodefunc *)sh->opcodes)[sh->instruction](sh);
}}

FASTCALL void SH2InterpreterExec(SH2_struct *context, u32 cycles)
{{
   SH2HandleInterrupts(context);""")

edit(SH2INT, """   else
   {
      sh->instruction = ((fetchfunc *)sh->fetchlist)[(addr >> 20) & 0x0FF](sh, addr);
   }

   // Execute it (""", f"""   else if (((addr >> 20) & 0xF0) == 0x60 && sh->model != SHMT_SH1)
   {{
      sh->instruction = T2ReadWord(HighWram, addr & 0xFFFFF);   /* {FAST}: as FetchHWram */
   }}
   else
   {{
      sh->instruction = ((fetchfunc *)sh->fetchlist)[(addr >> 20) & 0x0FF](sh, addr);
   }}

   // Execute it (""")

_p = top / IDLE
_s = _p.read_text()
if "rcade_sh2_fetch" not in _s:
    _cut = _s.index("/* Code markers")   # below it is commented-out code
    _head, _tail = _s[:_cut], _s[_cut:]
    _head, _nf = re.subn(r"\(\(fetchfunc \*\)context->fetchlist\)\[[^\]]*\]\(context, ", "rcade_sh2_fetch(context, ", _head)
    _head, _no = re.subn(r"\(\(opcodefunc \*\)context->opcodes\)\[context->instruction\]\(context\)", "rcade_sh2_run(context)", _head)
    if (_nf, _no) != (9, 10):
        sys.exit(f"sh2idle.c: expected 9 fetches and 10 calls, found {_nf} and {_no}")
    _head = _head.replace('#include "memory.h"\n', f'''#include "memory.h"

/* {FAST}: SH2idleCheck and SH2idleParse run only without cache emulation (see
   SH2InterpreterExec), so high work RAM is read as FetchHWram reads it */
static INLINE u16 rcade_sh2_fetch(SH2_struct *sh, u32 pc)
{{
   if (((pc >> 20) & 0xF0) == 0x60 && sh->model != SHMT_SH1)
      return T2ReadWord(HighWram, pc & 0xFFFFF);
   return ((fetchfunc *)sh->fetchlist)[(pc >> 20) & 0x0FF](sh, pc);
}}
void FASTCALL rcade_sh2_run(SH2_struct *sh);   /* sh2int.c: the main loop's dispatch */
''', 1)
    if "static INLINE u16 rcade_sh2_fetch(SH2_struct *sh, u32 pc)" not in _head:
        sys.exit("sh2idle.c: include point not found")
    _p.write_text(_head + _tail)


# ---- RcadeStation: SH-2 loads and stores to work RAM without pointer calls
# Every load and store an SH-2 instruction makes went through the CPU's
# memory-function pointer and then a table of 4,096 function pointers, even
# for high work RAM (0x06000000-0x07FFFFFF), where it ends in one array read
# or write. Each such access is now made directly, but only when the CPU uses
# the usual no-cache functions, which send those addresses to the same array
# read or write (the cache emulation and the CD block's SH-1 keep their own
# paths; the 0xA0000000 mirror still goes the long way). Same memory, same
# order: nothing the game sees changes.
_p = top / SH2INT
_s = _p.read_text()
if "rcade_mm_ReadLong" not in _s:
    _helpers = [f'#include "sh7034.h"\n\n/* {FAST}: work RAM loads and stores (see patches/yabause.py) */\n'
                "#define RCADE_HWRAM(sh, a, f) (((a) & 0xCE000000) == 0x06000000 && (sh)->f == f##Nocache)\n"]
    for _sz, _t in (("Byte", "u8"), ("Word", "u16"), ("Long", "u32")):
        _helpers.append(f"static INLINE {_t} rcade_mm_Read{_sz}(SH2_struct *sh, u32 addr)\n{{\n"
                        f"   if (RCADE_HWRAM(sh, addr, MappedMemoryRead{_sz})) return T2Read{_sz}(HighWram, addr & 0xFFFFF);\n"
                        f"   return sh->MappedMemoryRead{_sz}(sh, addr);\n}}\n"
                        f"static INLINE void rcade_mm_Write{_sz}(SH2_struct *sh, u32 addr, {_t} val)\n{{\n"
                        f"   if (RCADE_HWRAM(sh, addr, MappedMemoryWrite{_sz})) {{ T2Write{_sz}(HighWram, addr & 0xFFFFF, val); return; }}\n"
                        f"   sh->MappedMemoryWrite{_sz}(sh, addr, val);\n}}\n")
    _s, _n = re.subn(r"\bsh->MappedMemory(Read|Write)(Byte|Word|Long)\(sh, ?", r"rcade_mm_\1\2(sh, ", _s)
    if _n != 65:
        sys.exit(f"sh2int.c: expected 65 SH-2 loads and stores, found {_n}")
    if _s.count('#include "sh7034.h"\n') != 1:   # after the renaming: the helpers call the pointers
        sys.exit("sh2int.c: include point not found")
    _s = _s.replace('#include "sh7034.h"\n', "".join(_helpers), 1)
    _p.write_text(_s)


# ---- RcadeStation: div1 and rotcl, each status bit read and written once
# Software division on the SH-2 is a run of "rotcl Rx; div1 Ry,Rz" steps: in
# Alien Trilogy they are 18% of all instructions. Both handlers read and wrote
# the status register's bit fields (Q, M, T) several times, and each such write
# is a load, mask and store in the browser. They now read each bit once and
# write it once. The arithmetic is the same: div1 subtracts when the old Q
# equals M and adds otherwise; the new Q is the shifted-out bit XOR the carry
# (or borrow) XOR M, which is what the nested cases worked out; T = (Q == M).
# Rm is still read after Rn is shifted (div1 Rn,Rn).
def _replace_func(rel, header, must_contain, body):
    p = top / rel
    s = p.read_text()
    if body in s:
        return
    a = s.find(header)
    if a < 0 or s.count(header) != 1:
        sys.exit(f"{rel}: {header!r} not found")
    b = s.index("\n}\n", a) + 3
    if must_contain not in s[a:b]:
        sys.exit(f"{rel}: {header!r} has changed upstream")
    p.write_text(s[:a] + body + s[b:])

_replace_func(SH2INT, "static void FASTCALL SH2div1(SH2_struct * sh)\n{", "old_q = sh->regs.SR.part.Q;", """static void FASTCALL SH2div1(SH2_struct * sh)
{
   /* RcadeStation: each status bit read and written once (see patches/yabause.py) */
   s32 m = INSTRUCTION_C(sh->instruction);
   s32 n = INSTRUCTION_B(sh->instruction);
   const u32 M = sh->regs.SR.part.M;
   const u32 old_q = sh->regs.SR.part.Q;
   const u32 rn = sh->regs.R[n];
   const u32 tmp0 = (rn << 1) | (u32)sh->regs.SR.part.T;
   u32 q = rn >> 31, rm, res, c;

   sh->regs.R[n] = tmp0;
   rm = sh->regs.R[m];   /* after the shift, as before (div1 Rn,Rn) */
   if (old_q == M)
   {
      res = tmp0 - rm;
      c = (res > tmp0);
   }
   else
   {
      res = tmp0 + rm;
      c = (res < tmp0);
   }
   sh->regs.R[n] = res;
   q ^= c ^ M;
   sh->regs.SR.part.Q = q;
   sh->regs.SR.part.T = (q == M);
   sh->regs.PC += 2;
   sh->cycles++;
}
""")

_replace_func(SH2INT, "static void FASTCALL SH2rotcl(SH2_struct * sh)\n{", "sh->regs.R[n]&=0xFFFFFFFE;", """static void FASTCALL SH2rotcl(SH2_struct * sh)
{
   /* RcadeStation: T read and written once (see patches/yabause.py) */
   s32 n = INSTRUCTION_B(sh->instruction);
   const u32 rn = sh->regs.R[n];

   sh->regs.R[n] = (rn << 1) | (u32)sh->regs.SR.part.T;
   sh->regs.SR.part.T = rn >> 31;
   sh->regs.PC += 2;
   sh->cycles++;
}
""")


# Part 4, the Saturn's clock in online play (2026-12-23). The SMPC clock read the PC's own
# time every time the game asked, so two machines in a lockstep game (the app's sync.js) told
# the game different times: a guest that loaded the host's state already held other seconds in
# work RAM within a minute. Yabause's "clocksync" mode tells the time from the emulated frames
# instead (the boot time, kept in states, plus frames x 1001/60000 s), but its frame count only
# moved while a movie was recording and wasn't in states. Now clocksync is always on, an own
# count moves every frame, and the SMPC block (version 4) keeps it; older states still load.
SMPCC, SMPCH, YABC, LRC = "yabause/src/smpc.c", "yabause/src/smpc.h", "yabause/src/yabause.c", "yabause/src/libretro/libretro.c"
edit(SMPCH, """int SmpcInit(u8 regionid, int clocksync, u32 basetime);""",
     """int SmpcInit(u8 regionid, int clocksync, u32 basetime);
/* (RcadeStation) emulated frames since boot, for the clock (clocksync): kept in states */
extern u32 rcade_rtc_frames;""")
edit(SMPCC, """int SmpcInit(u8 regionid, int clocksync, u32 basetime) {""",
     """u32 rcade_rtc_frames = 0;   /* (RcadeStation) see smpc.h */

int SmpcInit(u8 regionid, int clocksync, u32 basetime) {
   rcade_rtc_frames = 0;""")
edit(SMPCC, """      tmp = SmpcInternalVars->basetime + ((u64)framecounter * 1001 / 60000);""",
     """      tmp = SmpcInternalVars->basetime + ((u64)rcade_rtc_frames * 1001 / 60000);""")
edit(SMPCC, """   offset = MemStateWriteHeader(stream, "SMPC", 3);""",
     """   offset = MemStateWriteHeader(stream, "SMPC", 4);""")
edit(SMPCC, """   // Write internal variables
   MemStateWrite((void *)SmpcInternalVars, sizeof(SmpcInternal), 1, stream);
""", """   // Write internal variables
   MemStateWrite((void *)SmpcInternalVars, sizeof(SmpcInternal), 1, stream);
   MemStateWrite((void *)&rcade_rtc_frames, sizeof(u32), 1, stream);   /* (version 4) */
""")
edit(SMPCC, """   else
      MemStateRead((void *)SmpcInternalVars, sizeof(SmpcInternal), 1, stream);

   // Read ID's of currently emulated peripherals(fix me)""", """   else
      MemStateRead((void *)SmpcInternalVars, sizeof(SmpcInternal), 1, stream);
   if (version >= 4)
      MemStateRead((void *)&rcade_rtc_frames, sizeof(u32), 1, stream);

   // Read ID's of currently emulated peripherals(fix me)""")
edit(YABC, """   DoMovie();
""", """   DoMovie();
   rcade_rtc_frames++;   /* (RcadeStation) the clock's frames: smpc.c */
""")
edit(LRC, """   yinit.clocksync            = 0;""", """   yinit.clocksync            = 1;   /* (RcadeStation) the clock from emulated frames: smpc.c */""")

# Part 5, online play (2026-12-23): the interlace field (vdp2_is_odd_frame, toggled each frame
# and copied into TVSTAT's ODD bit) was not in states, so after loading the same state each
# machine went on with the field it had: a Linux and a Windows player in lockstep had TVSTAT
# differ by that bit (a fingerprint mismatch at every check, repaired, again), and games that
# read the field ran differently. The field is taken back from the loaded TVSTAT, which every
# frame sets from it (old states too).
edit(SMPCC.replace("smpc.c", "vdp2.c"), """   // Read internal variables
   MemStateRead((void *)&Vdp2Internal, sizeof(Vdp2Internal_struct), 1, stream);

   return size;""", """   // Read internal variables
   MemStateRead((void *)&Vdp2Internal, sizeof(Vdp2Internal_struct), 1, stream);

   vdp2_is_odd_frame = (Vdp2Regs->TVSTAT >> 1) & 1;   /* (RcadeStation) see cores/patches/yabause.py part 5 */

   return size;""")

# Part 6, online play (2026-12-23): the sound CPU's state. Without IMPROVED_SAVESTATES (not set
# in this build) the SCSP section kept only the 68000's D/A registers, SR and PC: not its stack
# pointers (user/supervisor), interrupt level, stopped state or prefetch, nor savedcycles (the
# cycles left over from the last M68KExec). Loading the same state on two machines (or after a
# different number of frames on one) went on from different 68000s, and the sound program soon
# wrote different values into sound and work RAM: an online drift that a repair could not cure
# (headless: one frame more before loading the same state split it within 60 frames). SCSP
# section version 3 adds savedcycles and, for Musashi (the core here), the CPU's state: the
# plain unsigned fields at the start of m68ki_cpu (no pointers, the same on every platform).
SCSPC, MUSC = "yabause/src/scsp.c", "yabause/src/m68kmusashi.c"
edit(SCSPC, """  offset = MemStateWriteHeader(stream, "SCSP", 2);""", """  offset = MemStateWriteHeader(stream, "SCSP", 3);""")
edit(SCSPC, """  temp = M68K->GetPC ();
  MemStateWrite((void *)&temp, 4, 1, stream);
#endif
""", """  temp = M68K->GetPC ();
  MemStateWrite((void *)&temp, 4, 1, stream);
#endif
  /* (RcadeStation, version 3) see cores/patches/yabause.py part 6 */
  MemStateWrite((void *)&savedcycles, 4, 1, stream);
  M68K->SaveState(stream);
""")
edit(SCSPC, """  MemStateRead((void *)&temp, 4, 1, stream);
  M68K->SetPC (temp);
#endif
""", """  MemStateRead((void *)&temp, 4, 1, stream);
  M68K->SetPC (temp);
#endif
  if (version > 2)   /* (RcadeStation) see cores/patches/yabause.py part 6 */
    {
      MemStateRead((void *)&savedcycles, 4, 1, stream);
      M68K->LoadState(stream);
    }
""")
edit(MUSC, """static void M68KMusashiSaveState(void ** stream) {
}

static void M68KMusashiLoadState(const void * stream) {
}""", """/* (RcadeStation) the CPU's registers and pins: m68ki_cpu up to its cycle tables, all plain
 * unsigned fields (see cores/patches/yabause.py part 6) */
#include <stddef.h>
#define RCADE_M68K_STATE offsetof(m68ki_cpu_core, cyc_bcc_notake_b)
void MemStateWrite(void * ptr, size_t size, size_t nmemb, void ** stream);
void MemStateRead(void * ptr, size_t size, size_t nmemb, const void * stream);

static void M68KMusashiSaveState(void ** stream) {
   MemStateWrite((void *)&m68ki_cpu, RCADE_M68K_STATE, 1, stream);
   MemStateWrite((void *)&m68ki_remaining_cycles, sizeof(m68ki_remaining_cycles), 1, stream);
}

static void M68KMusashiLoadState(const void * stream) {
   MemStateRead((void *)&m68ki_cpu, RCADE_M68K_STATE, 1, stream);
   MemStateRead((void *)&m68ki_remaining_cycles, sizeof(m68ki_remaining_cycles), 1, stream);
}""")

# Part 7, online play (2026-12-23): the CD block's timers. Its state kept _periodictiming only
# rounded and none of _periodiccycles/_statuscycles (the running counts toward the next periodic
# CD report and its interrupt), so after a load each machine reported on its own beat, the master
# SH-2 read the CD registers at another moment and took another branch (headless: the same state,
# loaded after a different number of frames, split at the master SH-2 14 frames later). CS2
# section version 3 adds the timers exactly and the other fields the old state left out.
CS2C = "yabause/src/cs2.c"
edit(CS2C, """   offset = MemStateWriteHeader(stream, "CS2 ", 2);""", """   offset = MemStateWriteHeader(stream, "CS2 ", 3);""")
RCADE_CS2_FIELDS = """      MemStateRW((void *)&Cs2Area->_statuscycles, 4, 1, stream);
      MemStateRW((void *)&Cs2Area->_statustiming, 4, 1, stream);
      MemStateRW((void *)&Cs2Area->_periodiccycles, 4, 1, stream);
      MemStateRW((void *)&Cs2Area->_periodictiming, 4, 1, stream);
      MemStateRW((void *)&Cs2Area->maxrepeat, sizeof(Cs2Area->maxrepeat), 1, stream);
      MemStateRW((void *)&Cs2Area->curdirsize, 4, 1, stream);
      MemStateRW((void *)&Cs2Area->curdirfidoffset, 4, 1, stream);
      MemStateRW((void *)&Cs2Area->numfiles, 4, 1, stream);
      MemStateRW((void *)&Cs2Area->playtype, sizeof(Cs2Area->playtype), 1, stream);
      MemStateRW((void *)Cs2Area->transscodeq, 1, sizeof(Cs2Area->transscodeq), stream);
      MemStateRW((void *)Cs2Area->transscoderw, 1, sizeof(Cs2Area->transscoderw), stream);
      MemStateRW((void *)&Cs2Area->workblock, sizeof(Cs2Area->workblock), 1, stream);
"""
edit(CS2C, """   MemStateWrite((void *)Cs2Area->mpegstm, sizeof(mpegstm_struct), 2, stream);

   return MemStateFinishHeader(stream, offset);""", """   MemStateWrite((void *)Cs2Area->mpegstm, sizeof(mpegstm_struct), 2, stream);

   {  /* (RcadeStation, version 3) see cores/patches/yabause.py part 7 */
""" + RCADE_CS2_FIELDS.replace("MemStateRW", "MemStateWrite") + """   }

   return MemStateFinishHeader(stream, offset);""")
edit(CS2C, """   MemStateRead((void *)Cs2Area->mpegstm, sizeof(mpegstm_struct), 2, stream);

   return size;""", """   MemStateRead((void *)Cs2Area->mpegstm, sizeof(mpegstm_struct), 2, stream);

   if (version > 2)
   {  /* (RcadeStation) see cores/patches/yabause.py part 7 */
""" + RCADE_CS2_FIELDS.replace("MemStateRW", "MemStateRead") + """   }

   return size;""")

# Part 8, online play (2026-12-23): the frame loop's leftovers. OTHR kept UsecFrac only rounded and
# neither SH2CycleFrac (the SH-2 cycles' odd remainder) nor saved_centicycles (hundredths of a
# 68000 cycle carried from line to line); the SCSP kept neither scsptiming1/2 (its line and
# sample counts) nor the sound buffer's place. After a load each machine carried its own leftovers
# and the 68000 ran a cycle earlier on one of them (headless, 20 frames on). OTHR version 2 and
# SCSP version 3 (part 6) take them exactly.
MEMC = "yabause/src/memory.c"
edit(MEMC, """   offset = MemStateWriteHeader(stream, "OTHR", 1);""", """   offset = MemStateWriteHeader(stream, "OTHR", 2);""")
edit(MEMC, """   MemStateWrite((void *)&yabsys.IsPal, sizeof(int), 1, stream);
""", """   MemStateWrite((void *)&yabsys.IsPal, sizeof(int), 1, stream);
   {  /* (RcadeStation, version 2) see cores/patches/yabause.py part 8 */
      extern int saved_centicycles;
      MemStateWrite((void *)&yabsys.SH2CycleFrac, sizeof(u32), 1, stream);
      MemStateWrite((void *)&yabsys.UsecFrac, sizeof(u32), 1, stream);
      MemStateWrite((void *)&saved_centicycles, sizeof(int), 1, stream);
   }
""")
edit(MEMC, """   yabsys.UsecFrac = (temp32 << YABSYS_TIMING_BITS) * temp / 10;
""", """   yabsys.UsecFrac = (temp32 << YABSYS_TIMING_BITS) * temp / 10;
   if (version > 1)
   {  /* (RcadeStation) see cores/patches/yabause.py part 8 */
      extern int saved_centicycles;
      MemStateRead((void *)&yabsys.SH2CycleFrac, sizeof(u32), 1, stream);
      MemStateRead((void *)&yabsys.UsecFrac, sizeof(u32), 1, stream);
      MemStateRead((void *)&saved_centicycles, sizeof(int), 1, stream);
   }
""")
edit(SCSPC, """  MemStateWrite((void *)&savedcycles, 4, 1, stream);
  M68K->SaveState(stream);
""", """  MemStateWrite((void *)&savedcycles, 4, 1, stream);
  M68K->SaveState(stream);
  MemStateWrite((void *)&ScspInternalVars->scsptiming1, 4, 1, stream);   /* (part 8) */
  MemStateWrite((void *)&ScspInternalVars->scsptiming2, 4, 1, stream);
  MemStateWrite((void *)&scspsoundgenpos, 4, 1, stream);
  MemStateWrite((void *)&scspsoundoutleft, 4, 1, stream);
""")
edit(SCSPC, """      MemStateRead((void *)&savedcycles, 4, 1, stream);
      M68K->LoadState(stream);
""", """      MemStateRead((void *)&savedcycles, 4, 1, stream);
      M68K->LoadState(stream);
      MemStateRead((void *)&ScspInternalVars->scsptiming1, 4, 1, stream);   /* (part 8) */
      MemStateRead((void *)&ScspInternalVars->scsptiming2, 4, 1, stream);
      MemStateRead((void *)&scspsoundgenpos, 4, 1, stream);
      MemStateRead((void *)&scspsoundoutleft, 4, 1, stream);
""")

# Part 9, online play (2026-12-23): a netplay state leaves out the screen's picture (zeros in its
# place). The engine fingerprints the whole state of this core (it shows no system RAM), and the
# picture of a machine that just loaded a state is the one it drew before, so a fingerprint
# taken then would differ for nothing.
edit(LRC, """   ScspMuteAudio(SCSP_MUTE_SYSTEM);
   int error = YabSaveStateBuffer (&buffer, &out_size);""", """   ScspMuteAudio(SCSP_MUTE_SYSTEM);
   {  /* (RcadeStation) see cores/patches/yabause.py part 9 */
      extern int rcade_netplay_state;
      int context = 0;
      rcade_netplay_state = environ_cb(RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT, &context) && context == 3;
   }
   int error = YabSaveStateBuffer (&buffer, &out_size);""")
edit(MEMC, """   memcpy(buf, dispbuffer, totalsize);""", """   if (rcade_netplay_state)   /* (RcadeStation) see cores/patches/yabause.py part 9 */
      memset(buf, 0, totalsize);
   else
      memcpy(buf, dispbuffer, totalsize);""")
edit(MEMC, """int YabSaveStateStream(void ** stream)""", """int rcade_netplay_state = 0;   /* (RcadeStation) a netplay state: see cores/patches/yabause.py part 9 */

int YabSaveStateStream(void ** stream)""")
