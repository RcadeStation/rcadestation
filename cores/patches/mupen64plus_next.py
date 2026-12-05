#!/usr/bin/env python3
"""Rollback-netplay additions for Mupen64Plus-Next (RcadeStation).

1. Smaller netplay states. A Mupen64Plus save state is 16 MB, and half of it is
   the two TLB lookup tables (LUT_r / LUT_w, 4 MB each). Those tables are only
   a cache of the 32 TLB entries, which the state also holds. Rollback saves a
   state before every frame and the page hashes one every second, so in the
   rollback-netplay savestate context (RetroArch's GET_SAVESTATE_CONTEXT, set by
   RcadeStation's step mode) the tables are left out and rebuilt from the
   entries on load. Ordinary save states keep the full format, so existing
   ones still load and new ones still work in other Mupen64Plus builds.

   Netplay loads happen right away, with no switch to the emulation fiber.
   Mupen64Plus normally queues a load as a "job" and switches to its
   emulation fiber (libco on Asyncify) until the next interrupt picks it up.
   The page calls save/load straight from JavaScript (state transfer,
   rollback), and a fiber switch inside such a call unwinds through the
   JavaScript caller: the result is lost and Asyncify can be left mid-unwind.
   Between frames the emulation fiber is always parked at the same spot (the
   VI handler, where saves are taken too), so a netplay state is loaded
   directly there, and the rest of the VI handler then continues exactly as it
   did on the machine that saved it.

   The saved event queue is a 1 KB stack buffer of which only the events
   and a terminator are written; the rest is whatever the stack held, so two
   identical machines saved different bytes. It is cleared first.

   The interrupt event queue is reloaded in the order it was saved. The stock
   loader re-sorts the events against the cycle count at load time, which can
   order two events differently from the running machine (the timer compare
   and the count wrap-around swapped places after a rollback in Perfect Dark).

   Netplay states also carry the RSP audio microcode's working state (audio
   list buffer, mixer envelopes and gains, ADPCM tables, MP3 buffer). Real
   hardware keeps it in the RSP's memory, which states hold, but the HLE
   plugin keeps it in its own struct; after a rollback the next audio task
   could start from values of frames that were undone. They also carry the
   RSP's "task locked" flag and the CPU's "interrupt unsafe" flags, which
   the stock loader always clears; a rollback to a frame boundary where an
   audio task was still running then finished it differently (a 3-frame
   difference in Perfect Dark's audio buffers).

   The audio output code swapped the sample bytes in place, in the console's
   RAM, before handing them to the frontend. Whether and when that ran
   depended on audio playback rather than on the game, so two players' RAM
   differed (left/right swapped in a few audio buffers, seen in Perfect Dark);
   in any game that reads its audio buffers back it could change the game.
   The swap now goes to a separate buffer (for every game, not only sync ones).

2. Deterministic settings in sync games. GLideN64 can copy what the graphics
   card drew back into the console's RAM (colour "Async" by default, depth
   "Software"). Those copies depend on the GPU, on timing, and on GLideN64's
   own frame buffer bookkeeping, which save states don't hold, so two players'
   RAM would drift apart. In a sync game (the player page writes the file
   /rcade_netplay before the core boots) both copies and FBInfo are turned
   off, after GLideN64's per-game settings file, which can turn them on.

Usage: python3 mupen64plus_next.py /path/to/mupen64plus-libretro-nx
"""
import sys
from pathlib import Path

root = Path(sys.argv[1])
TAG = "RcadeStation"


def edit(rel, old, new, count=1):
    p = root / rel
    s = p.read_text(encoding="latin-1")
    if new in s:
        return
    n = s.count(old)
    if n != count:
        sys.exit(f"patch point in {rel} found {n}x, expected {count}: {old[:70]!r}")
    p.write_text(s.replace(old, new), encoding="latin-1")


LUT_BYTES = "0x800000"   # LUT_r + LUT_w

# ---- savestates.c: leave the TLB tables out of netplay states -------------
SS = "mupen64plus-core/src/main/savestates.c"
edit(SS, '#include "savestates.h"\n',
     '#include "savestates.h"\n'
     f'/* {TAG}: nonzero while saving/loading a rollback-netplay state (libretro.c) */\n'
     'extern int rcade_n64_netctx;\n')
edit(SS, "    save_eventqueue_infos(&dev->r4300.cp0, queue);\n",
     "    memset(queue, 0, sizeof(queue));   /* RcadeStation: no stale stack bytes in states */\n"
     "    save_eventqueue_infos(&dev->r4300.cp0, queue);\n")
edit(SS, "    save->size = 16788288 + sizeof(queue) + 4 + 4096;\n",
     f"    save->size = 16788288 + sizeof(queue) + 4 + 4096 - (rcade_n64_netctx ? {LUT_BYTES} : 0);\n")
edit(SS, """    PUTARRAY(dev->r4300.cp0.tlb.LUT_r, curr, uint32_t, 0x100000);
    PUTARRAY(dev->r4300.cp0.tlb.LUT_w, curr, uint32_t, 0x100000);
""", """    if (!rcade_n64_netctx) {   /* netplay states rebuild them from the TLB entries */
    PUTARRAY(dev->r4300.cp0.tlb.LUT_r, curr, uint32_t, 0x100000);
    PUTARRAY(dev->r4300.cp0.tlb.LUT_w, curr, uint32_t, 0x100000);
    }
""")
edit(SS, "    savestateSize = 16788244;\n",
     f"    savestateSize = 16788244 - (rcade_n64_netctx ? {LUT_BYTES} : 0);\n")
edit(SS, """    COPYARRAY(dev->r4300.cp0.tlb.LUT_r, curr, uint32_t, 0x100000);
    COPYARRAY(dev->r4300.cp0.tlb.LUT_w, curr, uint32_t, 0x100000);
""", """    if (!rcade_n64_netctx) {
    COPYARRAY(dev->r4300.cp0.tlb.LUT_r, curr, uint32_t, 0x100000);
    COPYARRAY(dev->r4300.cp0.tlb.LUT_w, curr, uint32_t, 0x100000);
    }
""")
# after the 32 entries are read (the m64p loader's next step sets the PC)
edit(SS, """    savestates_load_set_pc(&dev->r4300, GETDATA(curr, uint32_t));
""", """    if (rcade_n64_netctx) {   /* rebuild the lookup tables the state left out */
        memset(dev->r4300.cp0.tlb.LUT_r, 0, 0x100000 * sizeof(dev->r4300.cp0.tlb.LUT_r[0]));
        memset(dev->r4300.cp0.tlb.LUT_w, 0, 0x100000 * sizeof(dev->r4300.cp0.tlb.LUT_w[0]));
        for (i = 0; i < 32; i++)
            tlb_map(&dev->r4300.cp0.tlb, i);
    }
    savestates_load_set_pc(&dev->r4300, GETDATA(curr, uint32_t));
""")

# ---- interrupt.c: netplay loads keep the saved event order --------------------
IQ = "mupen64plus-core/src/device/r4300/interrupt.c"
edit(IQ, """void load_eventqueue_infos(struct cp0* cp0, const char *buf)
{
    int len = 0;
    uint32_t* cp0_regs = r4300_cp0_regs(cp0);

    clear_queue(&cp0->q);
""", """extern int rcade_n64_netctx;   /* RcadeStation, see libretro.c */

void load_eventqueue_infos(struct cp0* cp0, const char *buf)
{
    int len = 0;
    uint32_t* cp0_regs = r4300_cp0_regs(cp0);

    clear_queue(&cp0->q);

    if (rcade_n64_netctx)   /* netplay: exactly the saved queue, in its order */
    {
        struct node* tail = NULL;
        while (*((const unsigned int*)&buf[len]) != 0xFFFFFFFF)
        {
            struct node* e = alloc_node(&cp0->q.pool);
            if (e == NULL)
                break;
            e->data.type  = *((const unsigned int*)&buf[len]);
            e->data.count = *((const unsigned int*)&buf[len+4]);
            e->next = NULL;
            if (tail) tail->next = e; else cp0->q.first = e;
            tail = e;
            len += 8;
        }
        if (cp0->q.first)
        {
            *r4300_cp0_next_interrupt(cp0) = cp0->q.first->data.count;
            *r4300_cp0_cycle_count(cp0) = cp0_regs[CP0_COUNT_REG] - cp0->q.first->data.count;
        }
        return;
    }
""")

# ---- rsp-hle plugin.c: its audio state, for netplay states -----------------
HP = "mupen64plus-rsp-hle/src/plugin.c"
edit(HP, "static struct hle_t g_hle;\n", """static struct hle_t g_hle;

/* RcadeStation: the audio-list state real hardware keeps in RSP memory */
#include <stddef.h>
size_t rcade_hle_state_size(void)
{
    return offsetof(struct hle_t, cached_ucodes) - offsetof(struct hle_t, alist_buffer);
}
void rcade_hle_state_save(void *dst)
{
    memcpy(dst, (const char*)&g_hle + offsetof(struct hle_t, alist_buffer), rcade_hle_state_size());
}
void rcade_hle_state_load(const void *src)
{
    memcpy((char*)&g_hle + offsetof(struct hle_t, alist_buffer), src, rcade_hle_state_size());
}
""")

# ---- audio backend: never modify the console's RAM -------------------------
AB = "custom/mupen64plus-core/plugin/audio_libretro/audio_backend_libretro.c"
edit(AB, """   int16_t *raw_data = (int16_t*)buffer;
   size_t frames     = size / 4;
   uint8_t *p        = (uint8_t*)buffer;

   /* Byte swap - handles endianness and channel order from N64 format */
   for (i = 0; i < size; i += 4)
   {
      p[i ] ^= p[i + 2];
      p[i + 2] ^= p[i ];
      p[i ] ^= p[i + 2];
      p[i + 1] ^= p[i + 3];
      p[i + 3] ^= p[i + 1];
      p[i + 1] ^= p[i + 3];
   }
""", """   int16_t *raw_data;
   size_t frames     = size / 4;
   const uint8_t *src = (const uint8_t*)buffer;
   uint8_t *p;
   /* RcadeStation: swap into our own buffer; the stock code swapped the
    * samples in place, in the console's RAM, which changed emulated state */
   static uint8_t *rcade_swap_buf = NULL;
   static size_t rcade_swap_cap = 0;
   if (size > rcade_swap_cap)
   {
      uint8_t *nb = (uint8_t*)realloc(rcade_swap_buf, size);
      if (!nb)
         return;
      rcade_swap_buf = nb;
      rcade_swap_cap = size;
   }
   p = rcade_swap_buf;
   raw_data = (int16_t*)p;

   /* Byte swap - handles endianness and channel order from N64 format */
   for (i = 0; i < size; i += 4)
   {
      p[i    ] = src[i + 2];
      p[i + 1] = src[i + 3];
      p[i + 2] = src[i    ];
      p[i + 3] = src[i + 1];
   }
""")

# ---- libretro.c: the netplay context, and sync-game settings --------------
LR = "libretro/libretro.c"
edit(LR, "retro_input_poll_t poll_cb = NULL;\n", f"""retro_input_poll_t poll_cb = NULL;
/* {TAG} */
int rcade_n64_netctx = 0;          /* saving/loading a rollback-netplay state */
/* netplay state = Mupen64Plus state without the TLB tables, then the HLE audio state */
#define RCADE_N64_BASE (16788288 + 1024 + 4 + 4096 - {LUT_BYTES})
size_t rcade_hle_state_size(void);
void rcade_hle_state_save(void *dst);
void rcade_hle_state_load(const void *src);
static int rcade_n64_ctx(void)
{{
    int c = RETRO_SAVESTATE_CONTEXT_NORMAL;
    return environ_cb && environ_cb(RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT, &c)
        && c == RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY;
}}
""")
edit(LR, """size_t retro_serialize_size (void)
{
    return 16788288 + 1024 + 4 + 4096;
}""", f"""size_t retro_serialize_size (void)
{{
    return rcade_n64_ctx() ? RCADE_N64_BASE + rcade_hle_state_size() + 8 : 16788288 + 1024 + 4 + 4096;
}}""")
edit(LR, """bool retro_unserialize(const void *data, size_t size)
{
   if (initializing)
      return false;
""", """bool retro_unserialize(const void *data, size_t size)
{
   if (initializing)
      return false;
   if (rcade_n64_ctx())   /* RcadeStation: netplay loads happen right here (see patch notes) */
   {
      int ok;
      rcade_n64_netctx = 1;
      ok = savestates_load_m64p(&g_dev, data);
      rcade_n64_netctx = 0;
      if (ok)
      {
         const char *x = (const char*)data + RCADE_N64_BASE;
         rcade_hle_state_load(x);
         x += rcade_hle_state_size();
         memcpy(&g_dev.sp.rsp_task_locked, x, 4);
         memcpy(&g_dev.r4300.cp0.interrupt_unsafe_state, x + 4, 4);
      }
      return ok != 0;
   }
""")
edit(LR, """   return (bool)ejs_save(data);""", """   {
      bool ok;
      rcade_n64_netctx = rcade_n64_ctx();
      ok = (bool)ejs_save(data);
      if (ok && rcade_n64_netctx)
      {
         char *x = (char*)data + RCADE_N64_BASE;
         uint32_t v;
         rcade_hle_state_save(x);
         x += rcade_hle_state_size();
         v = g_dev.sp.rsp_task_locked;                  memcpy(x, &v, 4);
         v = g_dev.r4300.cp0.interrupt_unsafe_state;    memcpy(x + 4, &v, 4);
      }
      rcade_n64_netctx = 0;
      return ok;
   }""")
# ---- GLideN64 settings: no GPU data in the console's RAM in sync games -----
CFG = "custom/GLideN64/mupenplus/Config_mupenplus.cpp"
edit(CFG, """#include <string.h>
#include <algorithm>
""", """#include <string.h>
#include <stdio.h>
#include <algorithm>
""")
edit(CFG, """		LoadCustomSettings(true);
		LoadCustomSettings(false);
	}

	config.validate();
}""", """		LoadCustomSettings(true);
		LoadCustomSettings(false);
	}

	/* RcadeStation: in a sync game (the page writes /rcade_netplay) nothing the
	 * graphics card drew may reach the console's RAM: it differs between GPUs
	 * and depends on GLideN64 state that save states don't hold */
	{
		FILE *rf = fopen("/rcade_netplay", "rb");
		if (rf) {
			fclose(rf);
			config.frameBufferEmulation.copyToRDRAM = 0;
			config.frameBufferEmulation.copyDepthToRDRAM = 0;
			config.frameBufferEmulation.copyAuxToRDRAM = 0;
			config.frameBufferEmulation.fbInfoDisabled = 1;
		}
	}

	config.validate();
}""")
print("patched", root)
