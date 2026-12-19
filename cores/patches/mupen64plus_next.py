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

3. One frame per retro_run, without the emulation fiber (browser build only,
   RCADE_N64_FRAMES). Mupen64Plus runs the console in its own libco fiber and
   switches back to the frontend at every vertical interrupt. In the browser a
   fiber switch is Asyncify, which instruments every function that might be on
   the way to one: the interpreter loop, every instruction that makes a pointer
   call, GLideN64 and the RSP. Here the VI handler instead ends the frame where
   the fiber used to stop (after new_vi, before the rest of the handler), the
   interpreter loop returns after the current instruction (stop flag 2), and the
   next retro_run first runs the rest of that handler and then the loop again.
   The machine at a frame boundary is the same as the parked fiber's, so save
   states (netplay ones included) are taken and loaded at the same point as
   before, and older states still load. gen_interrupt waits while the handler's
   rest is pending, so the VI is never handled twice. Loads now happen right
   away instead of at the next interrupt. With no fiber left the core builds with
   lean Asyncify like the others (libco is left out: see the note at its edit).
   main_run returns after its first frame, so what the device points to (save
   files, controller structs) is kept in statics.

4. Instruction dispatch through a switch (browser build). The cached
   interpreter called every instruction's handler through a function pointer;
   in wasm the loop now looks the pointer up in a small table and calls the same
   handler directly from a switch, which the compiler can inline.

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
# ---- 3. one frame per retro_run, no fiber (RCADE_N64_FRAMES, browser build) ----
edit("Makefile", "   CPUFLAGS += -DEMSCRIPTEN -DNO_ASM -s USE_ZLIB=1\n",
     "   CPUFLAGS += -DEMSCRIPTEN -DNO_ASM -s USE_ZLIB=1\n"
     "   CPUFLAGS += -DRCADE_N64_FRAMES   # RcadeStation: no emulation fiber (patches/mupen64plus_next.py)\n")

# No libco either: its Emscripten fiber thunk (call a void(void) pointer) has the
# same body as the export the page's main loop is called through, and wasm-opt
# merges the two under the thunk's name, so lean Asyncify's dynCall_* never
# instruments that export and resuming it after a sleep calls a null function.
# Only paths this build never takes still name co_switch / co_create.
edit("libretro-common/libco/libco.c", """#ifdef EMSCRIPTEN
  #include "emscripten_fiber.c"
""", """#if defined(EMSCRIPTEN) && defined(RCADE_N64_FRAMES)
  /* RcadeStation: no fibers in this build (cores/patches/mupen64plus_next.py, part 3) */
  #include <stdlib.h>
  #include <libco.h>
  cothread_t co_active(void) { return (cothread_t)0; }
  cothread_t co_create(unsigned int size, void (*entry)(void)) { (void)size; (void)entry; abort(); return (cothread_t)0; }
  void co_delete(cothread_t cothread) { (void)cothread; }
  void co_switch(cothread_t cothread) { (void)cothread; abort(); }
#elif defined EMSCRIPTEN
  #include "emscripten_fiber.c"
""")

VI = "mupen64plus-core/src/device/rcp/vi/vi_controller.c"
edit(VI, """    /* allow main module to do things on VI event */
    new_vi();
""", """    /* allow main module to do things on VI event */
    new_vi();
#ifdef RCADE_N64_FRAMES
    /* RcadeStation: the frame ends here, where the emulation fiber used to stop;
     * the next retro_run runs the rest of this handler (rcade_vi_finish) first */
    rcade_vi_pending = vi;
}

void rcade_vi_finish(void)
{
    struct vi_controller* vi = rcade_vi_pending;
    if (vi == NULL)
        return;
    rcade_vi_pending = NULL;
#endif
""")
edit(VI, "void vi_vertical_interrupt_event(void* opaque)\n{", """#ifdef RCADE_N64_FRAMES
struct vi_controller* rcade_vi_pending = NULL;
#endif

void vi_vertical_interrupt_event(void* opaque)
{""")

INT = "mupen64plus-core/src/device/r4300/interrupt.c"
edit(INT, """void gen_interrupt(struct r4300_core* r4300)
{
    uint32_t* cp0_regs = r4300_cp0_regs(&r4300->cp0);
    unsigned int* cp0_next_interrupt = r4300_cp0_next_interrupt(&r4300->cp0);
    int* cp0_cycle_count = r4300_cp0_cycle_count(&r4300->cp0);
""", """#ifdef RCADE_N64_FRAMES
extern struct vi_controller* rcade_vi_pending;
#endif
void gen_interrupt(struct r4300_core* r4300)
{
    uint32_t* cp0_regs = r4300_cp0_regs(&r4300->cp0);
    unsigned int* cp0_next_interrupt = r4300_cp0_next_interrupt(&r4300->cp0);
    int* cp0_cycle_count = r4300_cp0_cycle_count(&r4300->cp0);

#ifdef RCADE_N64_FRAMES
    /* RcadeStation: a VI handler is half done (the frame ended in it): the VI is
     * still first in the queue and must not be handled again */
    if (rcade_vi_pending)
        return;
#endif
""")

R43 = "mupen64plus-core/src/device/r4300/r4300_core.c"
edit(R43, """    *r4300_stop(r4300) = 0;
    g_rom_pause = 0;
""", """    *r4300_stop(r4300) = 0;
    g_rom_pause = 0;
#ifdef RCADE_N64_FRAMES
    /* RcadeStation: only the cached interpreter returns after a frame */
    if (r4300->emumode == EMUMODE_PURE_INTERPRETER)
        r4300->emumode = EMUMODE_INTERPRETER;
#endif
""")
edit(R43, """        run_cached_interpreter(r4300);

        free_blocks(&r4300->cached_interp);""", """        run_cached_interpreter(r4300);
#ifdef RCADE_N64_FRAMES
        if (*r4300_stop(r4300) == 2)
            return;   /* end of a frame: the next retro_run goes on (rcade_n64_frame) */
#endif

        free_blocks(&r4300->cached_interp);""")

MAIN = "mupen64plus-core/src/main/main.c"
edit(MAIN, "/* TODO: make a GameShark module and move that there */\n", """#ifdef RCADE_N64_FRAMES
/* RcadeStation: main_run returns after the first frame, so whatever the device
 * keeps a pointer to has to outlive it */
#include "device/r4300/cached_interp.h"
#define RCADE_KEEP static
int rcade_n64_finishing = 0;
#else
#define RCADE_KEEP
#endif

/* TODO: make a GameShark module and move that there */
""")
edit(MAIN, """    netplay_check_sync(&g_dev.r4300.cp0);
    retro_return();
}""", """    netplay_check_sync(&g_dev.r4300.cp0);
#ifdef RCADE_N64_FRAMES
    *r4300_stop(&g_dev.r4300) = 2;   /* end the frame after this instruction */
#else
    retro_return();
#endif
}""")
for decl in ["struct file_storage eep;", "struct file_storage fla;", "struct file_storage sra;",
             "struct dd_disk dd_disk;", "struct audio_out_backend_interface audio_out_backend_libretro;",
             "int control_ids[GAME_CONTROLLERS_COUNT];",
             "struct controller_input_compat cin_compats[GAME_CONTROLLERS_COUNT];",
             "struct file_storage mpk_storages[GAME_CONTROLLERS_COUNT];",
             "void* joybus_devices[PIF_CHANNELS_COUNT];",
             "const struct joybus_device_interface* ijoybus_devices[PIF_CHANNELS_COUNT];"]:
    edit(MAIN, "\n    " + decl + "\n", "\n    RCADE_KEEP " + decl + "\n")
edit(MAIN, """    struct file_storage mpk;

    void* gbcam_backend;
    const struct video_capture_backend_interface* igbcam_backend;
""", """    RCADE_KEEP struct file_storage mpk;

    RCADE_KEEP void* gbcam_backend;
    RCADE_KEEP const struct video_capture_backend_interface* igbcam_backend;
""")
edit(MAIN, """    emumode = r4300_emumode;
    randomize_interrupt = 0; // We don't want this right now""", """#ifdef RCADE_N64_FRAMES
    if (rcade_n64_finishing)
        goto rcade_finish;   /* the emulation stopped: the teardown below */
#endif
    emumode = r4300_emumode;
    randomize_interrupt = 0; // We don't want this right now""")
edit(MAIN, """    run_device(&g_dev);

    /* release gb_carts */""", """    run_device(&g_dev);
#ifdef RCADE_N64_FRAMES
    if (*r4300_stop(&g_dev.r4300) == 2)
        return M64ERR_SUCCESS;   /* a frame is done; rcade_n64_frame runs the next */
rcade_finish:
#endif

    /* release gb_carts */""")
edit(MAIN, """    if(!(current_rdp_type == RDP_PLUGIN_GLIDEN64 && EnableThreadedRenderer))
    {
        co_switch(retro_thread);
    }

    return M64ERR_SUCCESS;""", """#ifndef RCADE_N64_FRAMES
    if(!(current_rdp_type == RDP_PLUGIN_GLIDEN64 && EnableThreadedRenderer))
    {
        co_switch(retro_thread);
    }
#endif

    return M64ERR_SUCCESS;""")
edit(MAIN, """void main_stop(void)
{""", """#ifdef RCADE_N64_FRAMES
extern void rcade_vi_finish(void);
/* RcadeStation: one frame, from where the last one ended */
void rcade_n64_frame(void)
{
    struct r4300_core* r4300 = &g_dev.r4300;
    if (*r4300_stop(r4300) != 2)
        return;   /* not started, or stopped */
    *r4300_stop(r4300) = 0;
    rcade_vi_finish();   /* the rest of the last VI handler, as after a fiber switch */
    run_cached_interpreter(r4300);
}
/* RcadeStation: the emulation was stopped (M64CMD_STOP): the teardown that ran
 * when the fiber's run loop ended */
void rcade_n64_finish(void)
{
    if (!g_EmulatorRunning)
        return;
    free_blocks(&g_dev.r4300.cached_interp);
    rcade_n64_finishing = 1;
    main_run();
    rcade_n64_finishing = 0;
}
#endif

void main_stop(void)
{""")

edit(LR, """        retro_thread = co_active();
        game_thread = co_create(65536 * sizeof(void*) * 16, (void (*)(void))EmuThreadFunction);
    }
""", """#ifndef RCADE_N64_FRAMES   /* RcadeStation: no emulation fiber (rcade_n64_frame) */
        retro_thread = co_active();
        game_thread = co_create(65536 * sizeof(void*) * 16, (void (*)(void))EmuThreadFunction);
#endif
    }
""")
edit(LR, """           CoreDoCommand(M64CMD_STOP, 0, NULL);
           co_switch(game_thread); /* Let the core thread finish */""", """           CoreDoCommand(M64CMD_STOP, 0, NULL);
#ifdef RCADE_N64_FRAMES
           if (rcade_n64_started)
              rcade_n64_finish();
#else
           co_switch(game_thread); /* Let the core thread finish */
#endif""")
edit(LR, """          EnableThreadedRenderer = !strcmp(var.value, "True") ? 1 : 0;
       }""", """          EnableThreadedRenderer = !strcmp(var.value, "True") ? 1 : 0;
       }
#ifdef RCADE_N64_FRAMES
       EnableThreadedRenderer = 0;   /* RcadeStation: it needs the emulation fiber */
#endif""")
edit(LR, """       glsm_ctl(GLSM_CTL_STATE_BIND, NULL);
    }

    co_switch(game_thread);
""", """       glsm_ctl(GLSM_CTL_STATE_BIND, NULL);
    }

#ifdef RCADE_N64_FRAMES
    if (!rcade_n64_started)
    {
       rcade_n64_started = 1;
#ifdef EMSCRIPTEN
       EmuThreadFunction();   /* starts the console and runs its first frame */
#else
       EmuThreadFunction(NULL);
#endif
    }
    else
       rcade_n64_frame();
#else
    co_switch(game_thread);
#endif
""")
edit(LR, """      return ok != 0;
   }

   retro_savestate_complete = false;
   retro_savestate_result = 0;

   savestates_set_job(savestates_job_load, savestates_type_m64p, data);""", """      return ok != 0;
   }
#ifdef RCADE_N64_FRAMES
   /* RcadeStation: between frames the console is where the fiber used to wait
    * for a load job, so the state is loaded right here */
   {
      int ok;
      if (!rcade_n64_started)
         return false;
      if (current_rdp_type == RDP_PLUGIN_GLIDEN64)
         glsm_ctl(GLSM_CTL_STATE_BIND, NULL);
      ok = savestates_load_m64p(&g_dev, data);
      if (current_rdp_type == RDP_PLUGIN_GLIDEN64)
         glsm_ctl(GLSM_CTL_STATE_UNBIND, NULL);
      return ok != 0;
   }
#endif

   retro_savestate_complete = false;
   retro_savestate_result = 0;

   savestates_set_job(savestates_job_load, savestates_type_m64p, data);""")
edit(LR, "int rcade_n64_netctx = 0;          /* saving/loading a rollback-netplay state */\n",
     """int rcade_n64_netctx = 0;          /* saving/loading a rollback-netplay state */
#ifdef RCADE_N64_FRAMES
static int rcade_n64_started = 0;  /* the console has run its first frame */
void rcade_n64_frame(void);
void rcade_n64_finish(void);
#endif
""")

# ---- 4. instruction dispatch through a switch (browser build) ---------------
# The cached interpreter runs each instruction through its handler pointer
# (`(*pc)->ops()`). In wasm that is a call_indirect the engine can't inline, and
# it costs about as much as a simple instruction itself. Here the loop looks the
# pointer up in a small table (a wasm function pointer is an index into the
# module's function table) and switches to a direct call of the same handler,
# which the compiler can inline into the loop. Each case calls the function its
# key was made from, so behaviour is unchanged; a pointer not in the list takes
# the old call.
CI = "mupen64plus-core/src/device/r4300/cached_interp.c"
edit(CI, """void run_cached_interpreter(struct r4300_core* r4300)
{
    while (!*r4300_stop(r4300))
    {
""", """#if defined(RCADE_N64_FRAMES) && defined(__EMSCRIPTEN__)
/* RcadeStation: every handler this file defines (cores/patches/mupen64plus_next.py, part 4) */
#define RCADE_CI_OPS(X) \
    X(ABS_D) X(ABS_S) X(ADD) X(ADD_D) X(ADDI) X(ADDIU) X(ADD_S) X(ADDU) X(AND) \
    X(ANDI) X(BC1F) X(BC1F_IDLE) X(BC1FL) X(BC1FL_IDLE) X(BC1FL_OUT) \
    X(BC1F_OUT) X(BC1T) X(BC1T_IDLE) X(BC1TL) X(BC1TL_IDLE) X(BC1TL_OUT) \
    X(BC1T_OUT) X(BEQ) X(BEQ_IDLE) X(BEQL) X(BEQL_IDLE) X(BEQL_OUT) X(BEQ_OUT) \
    X(BGEZ) X(BGEZAL) X(BGEZAL_IDLE) X(BGEZALL) X(BGEZALL_IDLE) X(BGEZALL_OUT) \
    X(BGEZAL_OUT) X(BGEZ_IDLE) X(BGEZL) X(BGEZL_IDLE) X(BGEZL_OUT) X(BGEZ_OUT) \
    X(BGTZ) X(BGTZ_IDLE) X(BGTZL) X(BGTZL_IDLE) X(BGTZL_OUT) X(BGTZ_OUT) \
    X(BLEZ) X(BLEZ_IDLE) X(BLEZL) X(BLEZL_IDLE) X(BLEZL_OUT) X(BLEZ_OUT) \
    X(BLTZ) X(BLTZAL) X(BLTZAL_IDLE) X(BLTZALL) X(BLTZALL_IDLE) X(BLTZALL_OUT) \
    X(BLTZAL_OUT) X(BLTZ_IDLE) X(BLTZL) X(BLTZL_IDLE) X(BLTZL_OUT) X(BLTZ_OUT) \
    X(BNE) X(BNE_IDLE) X(BNEL) X(BNEL_IDLE) X(BNEL_OUT) X(BNE_OUT) X(BREAK) \
    X(CACHE) X(CEIL_L_D) X(CEIL_L_S) X(CEIL_W_D) X(CEIL_W_S) X(C_EQ_D) \
    X(C_EQ_S) X(CFC1) X(CFC2) X(C_F_D) X(C_F_S) X(C_LE_D) X(C_LE_S) X(C_LT_D) \
    X(C_LT_S) X(C_NGE_D) X(C_NGE_S) X(C_NGL_D) X(C_NGLE_D) X(C_NGLE_S) \
    X(C_NGL_S) X(C_NGT_D) X(C_NGT_S) X(C_OLE_D) X(C_OLE_S) X(C_OLT_D) \
    X(C_OLT_S) X(C_SEQ_D) X(C_SEQ_S) X(C_SF_D) X(C_SF_S) X(CTC1) X(CTC2) \
    X(C_UEQ_D) X(C_UEQ_S) X(C_ULE_D) X(C_ULE_S) X(C_ULT_D) X(C_ULT_S) \
    X(C_UN_D) X(C_UN_S) X(CVT_D_L) X(CVT_D_S) X(CVT_D_W) X(CVT_L_D) X(CVT_L_S) \
    X(CVT_S_D) X(CVT_S_L) X(CVT_S_W) X(CVT_W_D) X(CVT_W_S) X(DADD) X(DADDI) \
    X(DADDIU) X(DADDU) X(DCFC1) X(DCTC1) X(DDIV) X(DDIVU) X(DIV) X(DIV_D) \
    X(DIV_S) X(DIVU) X(DMFC0) X(DMFC1) X(DMFC2) X(DMTC1) X(DMTC2) X(DMULT) \
    X(DMULTU) X(DSLL) X(DSLL32) X(DSLLV) X(DSRA) X(DSRA32) X(DSRAV) X(DSRL) \
    X(DSRL32) X(DSRLV) X(DSUB) X(DSUBU) X(ERET) X(FIN_BLOCK) X(FLOOR_L_D) \
    X(FLOOR_L_S) X(FLOOR_W_D) X(FLOOR_W_S) X(J) X(JAL) X(JAL_IDLE) X(JAL_OUT) \
    X(JALR) X(JALR_IDLE) X(JALR_OUT) X(J_IDLE) X(J_OUT) X(JR) X(JR_IDLE) \
    X(JR_OUT) X(LB) X(LBU) X(LD) X(LDC1) X(LDL) X(LDR) X(LH) X(LHU) X(LL) \
    X(LUI) X(LW) X(LWC1) X(LWL) X(LWR) X(LWU) X(MFC0) X(MFC1) X(MFC2) X(MFHI) \
    X(MFLO) X(MOV_D) X(MOV_S) X(MTC0) X(MTC1) X(MTC2) X(MTHI) X(MTLO) X(MUL_D) \
    X(MUL_S) X(MULT) X(MULTU) X(NEG_D) X(NEG_S) X(NI) X(NOP) X(NOR) \
    X(NOTCOMPILED) X(NOTCOMPILED2) X(OR) X(ORI) X(RESERVED) X(RESERVED_COP2) \
    X(ROUND_L_D) X(ROUND_L_S) X(ROUND_W_D) X(ROUND_W_S) X(SB) X(SC) X(SD) \
    X(SDC1) X(SDL) X(SDR) X(SH) X(SLL) X(SLLV) X(SLT) X(SLTI) X(SLTIU) X(SLTU) \
    X(SQRT_D) X(SQRT_S) X(SRA) X(SRAV) X(SRL) X(SRLV) X(SUB) X(SUB_D) X(SUB_S) \
    X(SUBU) X(SW) X(SWC1) X(SWL) X(SWR) X(SYNC) X(SYSCALL) X(TEQ) X(TEQI) \
    X(TGE) X(TGEI) X(TGEIU) X(TGEU) X(TLBP) X(TLBR) X(TLBWI) X(TLBWR) X(TLT) \
    X(TLTI) X(TLTIU) X(TLTU) X(TNE) X(TNEI) X(TRUNC_L_D) X(TRUNC_L_S) \
    X(TRUNC_W_D) X(TRUNC_W_S) X(XOR) X(XORI)
enum {
    RCADE_CI_NONE = 0,
#define RCADE_CI_ENUM(n) RCADE_CI_##n,
    RCADE_CI_OPS(RCADE_CI_ENUM)
#undef RCADE_CI_ENUM
};
#define RCADE_CI_MAP 16384
static uint16_t rcade_ci_map[RCADE_CI_MAP];
static int rcade_ci_ready = 0;
static void rcade_ci_init(void)
{
#define RCADE_CI_SET(n) \
    if ((uintptr_t)cached_interp_##n < RCADE_CI_MAP && rcade_ci_map[(uintptr_t)cached_interp_##n] == 0) \
        rcade_ci_map[(uintptr_t)cached_interp_##n] = RCADE_CI_##n;
    RCADE_CI_OPS(RCADE_CI_SET)
#undef RCADE_CI_SET
    rcade_ci_ready = 1;
}

void run_cached_interpreter(struct r4300_core* r4300)
{
    if (!rcade_ci_ready)
        rcade_ci_init();
    while (!*r4300_stop(r4300))
    {
        void (*op)(void) = (*r4300_pc_struct(r4300))->ops;
        uintptr_t k = (uintptr_t)op;
        switch (k < RCADE_CI_MAP ? rcade_ci_map[k] : RCADE_CI_NONE)
        {
#define RCADE_CI_CASE(n) case RCADE_CI_##n: cached_interp_##n(); break;
        RCADE_CI_OPS(RCADE_CI_CASE)
#undef RCADE_CI_CASE
        default: op(); break;
        }
    }
}
#else
void run_cached_interpreter(struct r4300_core* r4300)
{
    while (!*r4300_stop(r4300))
    {
""")
edit(CI, """        if (g_DebuggerActive) update_debugger((*r4300_pc_struct(r4300))->addr);
#endif
        (*r4300_pc_struct(r4300))->ops();
    }
}
""", """        if (g_DebuggerActive) update_debugger((*r4300_pc_struct(r4300))->addr);
#endif
        (*r4300_pc_struct(r4300))->ops();
    }
}
#endif
""")

print("patched", root)
