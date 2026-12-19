#!/usr/bin/env python3
"""Exact save states for Opera (3DO) (RcadeStation rollback netplay).

The 3DO's clock hands out CPU cycles to the sound chip, the video line counter
and the timers through three accumulators, and the timers' rate comes from a
delay the game sets. None of these were in the save state: after a load the
core kept its own, so sound, video lines and timers fired at other moments
than on the machine that saved, and the two players' games drifted apart
within a few frames. Also saved: CLIO's timer workaround (TIMER_VAL, flagtime),
which a load reset to zero, and the video field (odd/even), which every frame
flips and the video line counter reports to the game.

They're saved now ("CLCK", after the other chips). A state saved before this
(without it) still loads, so players' existing 3DO save states keep working.

Smaller states for rollback: a 3DO state holds RAM at the largest size any
memory option allows (22 MB) and both BIOS ROMs (2 MB), 25 MB in all; saved
for each frame, that made rollback slow. In the rollback-netplay context the
state holds the RAM the console is set up with (6 MB for a stock 3DO, with
room for the high-resolution mode) and no ROMs (they never change). Other
states (save slots, the initial sync) are unchanged.

Usage: python3 opera.py /path/to/opera-libretro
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


# the clock's state, in its own file (the struct is private there)
edit("libopera/opera_clock.c", """void
opera_clock_push_cycles(const uint32_t clks_)""", f"""/* {TAG}: what the save state needs of the clock. The CPU frequency
   stays with the core options; the rates derived from it are recalculated. */
typedef struct {{ int32_t dsp_acc, vdl_acc, timer_acc; uint32_t timer_delay; int32_t timer_val, flagtime, field; }} rcade_clock_state_t;
extern int TIMER_VAL, flagtime;   /* CLIO's timer workaround (opera_clio.c): a load used to zero it */
extern int rcade_3do_field;       /* the video field (odd/even), opera_3do.c */

uint32_t
opera_clock_state_size(void)
{{
  return opera_state_save_size(sizeof(rcade_clock_state_t));
}}

uint32_t
opera_clock_state_save(void *buf_)
{{
  rcade_clock_state_t s = {{ g_CLOCK.dsp_acc, g_CLOCK.vdl_acc, g_CLOCK.timer_acc, g_CLOCK.timer_delay, TIMER_VAL, flagtime, rcade_3do_field }};
  return opera_state_save(buf_,"CLCK",&s,sizeof(s));
}}

uint32_t
opera_clock_state_load(const void *buf_)
{{
  rcade_clock_state_t s;
  uint32_t n = opera_state_load(&s,"CLCK",buf_,sizeof(s));
  g_CLOCK.dsp_acc     = s.dsp_acc;
  g_CLOCK.vdl_acc     = s.vdl_acc;
  g_CLOCK.timer_acc   = s.timer_acc;
  g_CLOCK.timer_delay = s.timer_delay;
  TIMER_VAL           = s.timer_val;
  flagtime            = s.flagtime;
  rcade_3do_field     = s.field;
  recalculate_cycles_per();
  return n;
}}

void
opera_clock_push_cycles(const uint32_t clks_)""")

edit("libopera/opera_clock.c", """#include "opera_vdlp.h"
""", """#include "opera_vdlp.h"
#include "opera_state.h"
""")

# recalculate_cycles_per() is defined further down: declare it first
edit("libopera/opera_clock.c", """typedef struct opera_clock_s opera_clock_t;""", """static void recalculate_cycles_per(void);

typedef struct opera_clock_s opera_clock_t;""")

edit("libopera/opera_clock.h", """void     opera_clock_push_cycles(const uint32_t clks);""",
     """void     opera_clock_push_cycles(const uint32_t clks);
uint32_t opera_clock_state_size(void);   /* RcadeStation */
uint32_t opera_clock_state_save(void *buf);
uint32_t opera_clock_state_load(const void *buf);""")

# the 3DO state: the clock after the other chips
edit("libopera/opera_3do.c", """  size += opera_xbus_state_size();

  return size;""", f"""  size += opera_xbus_state_size();
  size += opera_clock_state_size();   /* {TAG} */

  return size;""")

edit("libopera/opera_3do.c", """  data += opera_xbus_state_save(data);

  return (data - start);""", """  data += opera_xbus_state_save(data);
  data += opera_clock_state_save(data);

  return (data - start);""")

edit("libopera/opera_3do.c", """  if(size_ != opera_3do_state_size_v1())
    return 0;
""", f"""  /* {TAG}: a state from before the clock was saved has no "CLCK" */
  if(size_ != opera_3do_state_size_v1() &&
     size_ != opera_3do_state_size_v1() - opera_clock_state_size())
    return 0;
""")

edit("libopera/opera_3do.c", """  data += opera_xbus_state_load(data);

  return (data - start);""", """  data += opera_xbus_state_load(data);
  if(size_ == opera_3do_state_size_v1())
    data += opera_clock_state_load(data);

  return (data - start);""")

edit("libopera/opera_3do.c", """  uint32_t scanlines;
  static int field = 0;
""", f"""  uint32_t scanlines;
  int field = rcade_3do_field;   /* {TAG}: saved with the clock */
""")

edit("libopera/opera_3do.c", """    } while(line < scanlines);

  field = !field;""", """    } while(line < scanlines);

  rcade_3do_field = !field;""")

edit("libopera/opera_3do.c", """void
opera_3do_process_frame(void)""", f"""int rcade_3do_field = 0;   /* {TAG} */

void
opera_3do_process_frame(void)""")


# ---- smaller rollback states
edit("libretro.c", """size_t
retro_serialize_size(void)
{
  return opera_3do_state_size();
}""", f"""/* {TAG}: 1 while a rollback-netplay state is sized, saved or loaded */
int rcade_small_state = 0;

static int
rcade_rollback_ctx(void)
{{
  int ctx = 0;
  return retro_environment_cb
    && retro_environment_cb(RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT,&ctx)
    && ctx == RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY;
}}

size_t
retro_serialize_size(void)
{{
  rcade_small_state = rcade_rollback_ctx();
  return opera_3do_state_size();
}}""")

edit("libretro.c", """  size = opera_3do_state_save(data_,size_);""", """  rcade_small_state = rcade_rollback_ctx();
  size = opera_3do_state_save(data_,size_);""")

# unserialize calls retro_serialize (a backup) first, which sets the flag
edit("libretro.c", """      size = opera_3do_state_load(data_,size_);
      if(size != size_)""", """      rcade_small_state = rcade_rollback_ctx();
      size = opera_3do_state_load(data_,size_);
      if(size != size_)""")

edit("libopera/opera_mem.c", """  size += opera_state_save_size(MAX_HIRES_RAM_SIZE);
  size += opera_state_save_size(ROM1_SIZE);
  size += opera_state_save_size(ROM2_SIZE);""", f"""  if(rcade_small_state)   /* {TAG}: the RAM in use, no ROMs */
    return size + opera_state_save_size(HIRES_RAM_SIZE) + opera_state_save_size(NVRAM_SIZE);
  size += opera_state_save_size(MAX_HIRES_RAM_SIZE);
  size += opera_state_save_size(ROM1_SIZE);
  size += opera_state_save_size(ROM2_SIZE);""")

edit("libopera/opera_mem.c", """  data += opera_state_save(data,"RAM",DRAM,MAX_HIRES_RAM_SIZE);
  data += opera_state_save(data,"ROM1",ROM1,ROM1_SIZE);
  data += opera_state_save(data,"ROM2",ROM2,ROM2_SIZE);""", """  if(rcade_small_state)
    data += opera_state_save(data,"RAM",DRAM,HIRES_RAM_SIZE);
  else
    {
      data += opera_state_save(data,"RAM",DRAM,MAX_HIRES_RAM_SIZE);
      data += opera_state_save(data,"ROM1",ROM1,ROM1_SIZE);
      data += opera_state_save(data,"ROM2",ROM2,ROM2_SIZE);
    }""")

edit("libopera/opera_mem.c", """  data += opera_state_load(DRAM,"RAM",data,MAX_HIRES_RAM_SIZE);
  data += opera_state_load(ROM1,"ROM1",data,ROM1_SIZE);
  data += opera_state_load(ROM2,"ROM2",data,ROM2_SIZE);""", """  if(rcade_small_state)
    data += opera_state_load(DRAM,"RAM",data,HIRES_RAM_SIZE);
  else
    {
      data += opera_state_load(DRAM,"RAM",data,MAX_HIRES_RAM_SIZE);
      data += opera_state_load(ROM1,"ROM1",data,ROM1_SIZE);
      data += opera_state_load(ROM2,"ROM2",data,ROM2_SIZE);
    }""")

edit("libopera/opera_mem.c", """static opera_mem_cfg_t g_MEM_CFG = DRAM_VRAM_UNSET;""", """static opera_mem_cfg_t g_MEM_CFG = DRAM_VRAM_UNSET;
extern int rcade_small_state;   /* RcadeStation: libretro.c */""")


# ---- CHD discs in the browser build
# RetroArch is built without CHD support for this core (apply_patch.py, noCHD),
# and its own file streams share names with the core's copy: linked statically,
# RetroArch's won and no CHD disc opened. The core's Makefile renames its copy
# for the Switch ("Static CHD workaround"); do the same for Emscripten.
_RENAMES = " ".join(f"-D{n}={n}_core" for n in (
    "intfstream_internal", "intfstream_internal_t", "intfstream_init", "intfstream_resize", "intfstream_open",
    "intfstream_read", "intfstream_write", "intfstream_gets", "intfstream_getc", "intfstream_seek",
    "intfstream_rewind", "intfstream_tell", "intfstream_putc", "intfstream_close", "intfstream_get_size",
    "intfstream_flush", "intfstream_open_file", "intfstream_open_memory", "intfstream_open_chd_track"))
edit("Makefile", """else ifeq ($(platform), emscripten)
   TARGET := $(TARGET_NAME)_libretro_$(platform).bc
   HAVE_CHD = 1
   STATIC_LINKING = 1""", f"""else ifeq ($(platform), emscripten)
   TARGET := $(TARGET_NAME)_libretro_$(platform).bc
   HAVE_CHD = 1
   STATIC_LINKING = 1
   # {TAG.replace("netplay-exact", "static CHD workaround")}
   CFLAGS += {_RENAMES}
   RCADE_CORE_STREAMS = 1""")

# ...and compile the core's own (renamed) stream code, as for the Switch
edit("Makefile.common", """ifeq ($(HAVE_LIBNX), 1)
	SOURCES_C += \\
		$(LIBRETRO_COMM_DIR)/streams/interface_stream.c \\""", """ifneq ($(HAVE_LIBNX)$(RCADE_CORE_STREAMS),)
	SOURCES_C += \\
		$(LIBRETRO_COMM_DIR)/streams/interface_stream.c \\""")


# ---- NVRAM file on reset / unload
# Linked statically, the core's calls reach RetroArch's libretro-common, whose
# fill_pathname_basedir() returns size_t; the core's older header says void.
# wasm-ld can't call a function with another signature and puts a trap in place
# of the call, so the NVRAM save in retro_reset() and retro_unload_game()
# (opera_lr_nvram.c) stopped the game with "RuntimeError: unreachable".
edit("libretro-common/include/file/file_path.h",
     "void fill_pathname_basedir(char *out_path, const char *in_path, size_t size);",
     "size_t fill_pathname_basedir(char *out_path, const char *in_path, size_t size);   /* RcadeStation: RetroArch's type */")
