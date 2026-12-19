#!/usr/bin/env python3
"""Exact save states for Handy, the Atari Lynx core (RcadeStation rollback netplay).

Handy's states leave out values the running game can see:

- Mikie's display line counter, line DMA counter and DMA address. The line
  counter drives the IODAT rest signal the CPU reads, so after a rollback a
  re-run read a different value from the one the other player's machine read.
- Mikie's place in the picture it is drawing (a pointer, kept as an offset):
  after a load it went on from where the undone frames left it, drawing lines
  in the wrong place and, a few frames on, past the end of the buffer.
- Mikie's audio attenuation and pan registers, and the UART receive queue.
- Suzy's math unit sign flags (signed multiplies give a different result).

In rollback netplay (and only there) the picture being drawn is kept too:
Mikie draws the first lines of the next frame before a frame ends, so after
a rollback the re-run frame showed lines of the frames that were undone.

They are written after everything else, behind a tag ("RCX1"), so states
saved before this patch still load (the extra values just keep their current
values), and a state from this core is the old one with a tail.

Usage: python3 handy.py /path/to/libretro-handy
"""
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "lynx"
TAG = "RcadeStation: netplay-exact"


def edit(rel, old, new):
    p = root / rel
    s = p.read_text()
    if new in s:
        return
    if s.count(old) != 1:
        sys.exit(f"patch point not found once in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


RW = """      /* {tag} */
      template <class F> bool RcadeState(LSS_FILE *fp, F io)
      {{
{body}
         return 1;
      }}
"""

mikie = [("mLynxLine", "sizeof(ULONG)", 1), ("mLynxLineDMACounter", "sizeof(ULONG)", 1),
         ("mLynxAddr", "sizeof(ULONG)", 1), ("mAUDIO_ATTEN", "sizeof(UBYTE)", 4), ("&mPAN", "sizeof(ULONG)", 1),
         ("mUART_Rx_input_queue", "sizeof(int)", "UART_MAX_RX_QUEUE"), ("&mUART_Rx_input_ptr", "sizeof(unsigned int)", 1),
         ("&mUART_Rx_output_ptr", "sizeof(unsigned int)", 1), ("&mUART_Rx_waiting", "sizeof(int)", 1),
         ("&mUART_Rx_framing_error", "sizeof(int)", 1), ("&mUART_Rx_overun_error", "sizeof(int)", 1)]
susie = [("&mMATHAB_sign", "sizeof(int)", 1), ("&mMATHCD_sign", "sizeof(int)", 1), ("&mMATHEFGH_sign", "sizeof(int)", 1)]


def body(fields):
    return "\n".join(f"         if(!io({name if name.startswith('&') or n != 1 else '&' + name}, {size}, {n}, fp)) return 0;"
                     for name, size, n in fields)


DRAW = """
         int32_t at = mpDisplayCurrent && mpDisplayBits ? (int32_t)(mpDisplayCurrent - mpDisplayBits) : -1;
         if(!io(&at, sizeof(int32_t), 1, fp)) return 0;
         mpDisplayCurrent = at >= 0 && mpDisplayBits ? mpDisplayBits + at : NULL;"""
edit("mikie.h", "      bool\tContextLoad(LSS_FILE *fp);\n",
     "      bool\tContextLoad(LSS_FILE *fp);\n" + RW.format(tag=TAG, body=body(mikie) + DRAW))
edit("susie.h", "      bool\tContextLoad(LSS_FILE *fp);\n",
     "      bool\tContextLoad(LSS_FILE *fp);\n" + RW.format(tag=TAG, body=body(susie)))

edit("system.cpp", "   if(!mEEPROM->ContextSave(fp)) status=0;\n",
     "   if(!mEEPROM->ContextSave(fp)) status=0;\n"
     f"   /* {TAG}: what the parts above leave out */\n"
     "   if(!lss_printf(fp, \"RCX1\")) status=0;\n"
     "   if(!mMikie->RcadeState(fp, [](void *p, int s, int n, LSS_FILE *f) { return lss_write(p, s, n, f); })) status=0;\n"
     "   if(!mSusie->RcadeState(fp, [](void *p, int s, int n, LSS_FILE *f) { return lss_write(p, s, n, f); })) status=0;\n")

edit("system.cpp", "      if(!mEEPROM->ContextLoad(fp)) status=0;\n",
     "      if(!mEEPROM->ContextLoad(fp)) status=0;\n"
     f"      /* {TAG}: the tail, when the state has one */\n"
     "      if(status && fp->index + 4 <= fp->index_limit && !memcmp(fp->memptr + fp->index, \"RCX1\", 4)) {\n"
     "         fp->index += 4;\n"
     "         if(!mMikie->RcadeState(fp, [](void *p, int s, int n, LSS_FILE *f) { return lss_read(p, s, n, f); })) status=0;\n"
     "         if(!mSusie->RcadeState(fp, [](void *p, int s, int n, LSS_FILE *f) { return lss_read(p, s, n, f); })) status=0;\n"
     "      }\n")

LR = root.parent / "libretro" / "libretro.cpp"
lr = LR.read_text()
def edit_lr(old, new):
    global lr
    if new in lr:
        return
    if lr.count(old) != 1:
        sys.exit(f"patch point not found once in libretro.cpp: {old[:60]!r}")
    lr = lr.replace(old, new, 1)

edit_lr("size_t retro_serialize_size(void)\n{\n",
        f"""static size_t rcade_picture_size(void)   /* {TAG}: the picture, in rollback netplay states only */
{{
   int ctx = 0;
   if (!environ_cb || !environ_cb(RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT, &ctx)
         || ctx != RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY)
      return 0;
   return RETRO_LYNX_WIDTH * RETRO_LYNX_WIDTH * RETRO_PIX_BYTES;
}}

size_t retro_serialize_size(void)
{{
""")
edit_lr("   return lynx->ContextSize();\n", "   return lynx->ContextSize() + rcade_picture_size();\n")
edit_lr("""   fp.nul_stream  = 0;

   return lynx->ContextSave(&fp);""", """   fp.nul_stream  = 0;

   size_t pic = rcade_picture_size();
   fp.index_limit = size - pic;
   if (!lynx->ContextSave(&fp))
      return false;
   if (pic)
      memcpy((uint8_t*)data + size - pic, framebuffer, pic);
   return true;""")
edit_lr("""   fp.nul_stream  = 0;

   return lynx->ContextLoad(&fp);""", """   fp.nul_stream  = 0;

   size_t pic = rcade_picture_size();
   if (pic && size >= pic + 4)
   {
      fp.index_limit = size - pic;
      memcpy(framebuffer, (const uint8_t*)data + size - pic, pic);
   }
   return lynx->ContextLoad(&fp);""")
LR.write_text(lr)

print("patched", root)
