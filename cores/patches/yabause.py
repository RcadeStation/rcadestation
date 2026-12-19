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

