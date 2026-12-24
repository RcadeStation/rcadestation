#!/usr/bin/env python3
"""Apply RcadeStation's additions to EmulatorJS's RetroArch fork.

Everything sits behind EmulatorJS's own #ifdef EMULATORJS and is inert until
the page turns step mode on, so single-player behaves exactly like stock.

Step mode (input-sync / rollback netplay):
  * the browser main loop only advances when the page grants frames; all
    granted frames run in one pass (rollback re-simulation)
  * before each frame, that frame's inputs are applied from a ring buffer the
    page writes (RCADE_Q frames x 4 players x 24 buttons/axes)
  * a snapshot of the game is saved before every frame into a ring of
    RCADE_SNAPS states; rcade_rollback(f) restores the one for frame f
Also: serialize/unserialize to page buffers (initial sync, desync repair) and
pointers to emulated memory (desync hashing, RetroAchievements).

Usage: python3 apply_patch.py /path/to/RetroArch
Base: EmulatorJS/RetroArch 31ccb892522a (the fork state behind EmulatorJS 4.2.3)
"""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def edit(path, old, new):
    p = root / path
    s = p.read_text()
    if new in s:
        return  # already applied
    if old not in s:
        sys.exit(f"patch point not found in {path}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


edit("retroarch.c", """#ifdef EMULATORJS
bool EJS_PAUSED = false;
bool EJS_MAINLOOP_PAUSED = false;
bool EJS_PENDING_SCREENSHOT = false;
void ejs_check_save(void);
#endif""", """#ifdef EMULATORJS
bool EJS_PAUSED = false;
bool EJS_MAINLOOP_PAUSED = false;
bool EJS_PENDING_SCREENSHOT = false;
void ejs_check_save(void);
/* ---- RcadeStation step mode (see rcade_* below) ---- */
#define RCADE_Q      64      /* input ring, frames */
#define RCADE_SNAPS  16      /* snapshot ring, frames */
#define RCADE_KEYS   24
#define RCADE_USERS  4
static bool     rcade_step = false;
static int      rcade_granted = 0;
static unsigned rcade_next = 0;          /* number of the next frame to run */
static unsigned rcade_heard = 0;         /* frames before this one have been heard already */
static int16_t  rcade_inputs[RCADE_Q][RCADE_USERS][RCADE_KEYS];
static int16_t  rcade_applied[RCADE_USERS][RCADE_KEYS];
static uint8_t *rcade_snap_buf = NULL;
static size_t   rcade_snap_size = 0;
static unsigned rcade_snap_frame[RCADE_SNAPS];
static bool     rcade_snap_ok[RCADE_SNAPS];
/* Save RAM beside each snapshot: most cores keep it out of their states, so
 * a rollback undid the frames that wrote a save but not the writes, and the
 * re-run read back data the other machines never had. */
static uint8_t *rcade_sram_buf = NULL;
static size_t   rcade_sram_size = 0;
static bool     rcade_in_batch = false;  /* C is mid-batch (only if something slept) */
void simulate_input(int user, int key, int down);
extern unsigned rcade_core_runs;   /* counted in core_run() (runloop.c) */
extern bool rcade_netplay_context;   /* see GET_SAVESTATE_CONTEXT (runloop.c) */
extern bool rcade_mute_audio;        /* re-run frames are silent (runloop.c) */
static void rcade_run_granted(void);
#endif""")

edit("retroarch.c", """   emscripten_frame_count++;

   /* Disable BFI during fast forward, slow-motion,""", """#ifdef EMULATORJS
   if (rcade_step)
   {
      /* let the page's netcode read the controllers and grant frames right
       * now, so they run in this same refresh instead of the next one */
      EM_ASM({ if (Module.rcadeTick) Module.rcadeTick(); });
      rcade_run_granted();
      task_queue_check();
      return;
   }
#endif

   emscripten_frame_count++;

   /* Disable BFI during fast forward, slow-motion,""")

edit("retroarch.c", """double get_current_frame_count(void) {
    return emscripten_frame_count;
}""", """double get_current_frame_count(void) {
    return emscripten_frame_count;
}

/* ---- RcadeStation additions ------------------------------------------- */
static size_t rcade_state_size(void) {
    runloop_state_t *runloop_st = runloop_state_get_ptr();
    size_t n;
    rcade_netplay_context = true;
    n = runloop_st->current_core.retro_serialize_size
        ? runloop_st->current_core.retro_serialize_size() : 0;
    rcade_netplay_context = false;
    return n;
}

static void rcade_apply_inputs(unsigned frame) {
    int u, k;
    int16_t (*in)[RCADE_KEYS] = rcade_inputs[frame % RCADE_Q];
    for (u = 0; u < RCADE_USERS; u++)
        for (k = 0; k < RCADE_KEYS; k++)
            if (in[u][k] != rcade_applied[u][k]) {
                rcade_applied[u][k] = in[u][k];
                simulate_input(u, k, in[u][k]);
            }
}

static int rcade_reload = 0;   /* see rcade_snapshot() */

static void rcade_snapshot(unsigned frame) {
    runloop_state_t *runloop_st = runloop_state_get_ptr();
    unsigned slot = frame % RCADE_SNAPS;
    size_t need = rcade_state_size();
    if (!need || !runloop_st->current_core.retro_serialize)
        return;
    if (need > rcade_snap_size) {          /* (re)allocate the whole ring */
        free(rcade_snap_buf);
        rcade_snap_buf = (uint8_t*)malloc(need * RCADE_SNAPS);
        rcade_snap_size = rcade_snap_buf ? need : 0;
        memset(rcade_snap_ok, 0, sizeof(rcade_snap_ok));
        if (!rcade_snap_buf)
            return;
    }
    rcade_netplay_context = true;
    /* Cores don't always write every byte of their state (Gambatte skips the
     * bank fields of a cartridge without banks): clear the slot, or those bytes
     * keep whatever an older snapshot left there, and differ between machines. */
    memset(rcade_snap_buf + slot * rcade_snap_size, 0, rcade_snap_size);
    rcade_snap_ok[slot] = runloop_st->current_core.retro_serialize(
        rcade_snap_buf + slot * rcade_snap_size, rcade_snap_size);
    /* The snapshots the page fingerprints (before frames 60k+1, see sync.js)
     * are taken in "loaded" form: load the state back and save it again. Some
     * cores tidy a few bookkeeping fields when a state loads (a predicted
     * timing, an unused bank number), so a machine that just rolled back would
     * otherwise save different bytes than one that didn't, while both run the
     * same game. Every machine does this at the same frames, so they stay
     * identical. */
    /* With rcade_reload (cores whose loads aren't a pure function of the saved
     * bytes, like mGBA's sound), every frame continues from the state just
     * loaded back, so a rollback's re-run follows exactly the same path. */
    if (rcade_snap_ok[slot] && (rcade_reload || frame % 60 == 1) && runloop_st->current_core.retro_unserialize
        && runloop_st->current_core.retro_unserialize(rcade_snap_buf + slot * rcade_snap_size, rcade_snap_size)
        /* twice: the second load starts from the first one's result, the
         * same on every machine, whatever the machine held before */
        && (!rcade_reload || runloop_st->current_core.retro_unserialize(rcade_snap_buf + slot * rcade_snap_size, rcade_snap_size))
        && frame % 60 == 1 && (memset(rcade_snap_buf + slot * rcade_snap_size, 0, rcade_snap_size), 1))
        rcade_snap_ok[slot] = runloop_st->current_core.retro_serialize(
            rcade_snap_buf + slot * rcade_snap_size, rcade_snap_size);
    rcade_netplay_context = false;
    rcade_snap_frame[slot] = frame;
    {
        void *sp = runloop_st->current_core.retro_get_memory_data
            ? runloop_st->current_core.retro_get_memory_data(RETRO_MEMORY_SAVE_RAM) : NULL;
        size_t sn = sp && runloop_st->current_core.retro_get_memory_size
            ? runloop_st->current_core.retro_get_memory_size(RETRO_MEMORY_SAVE_RAM) : 0;
        if (sn != rcade_sram_size) {
            free(rcade_sram_buf);
            rcade_sram_buf = sn ? (uint8_t*)malloc(sn * RCADE_SNAPS) : NULL;
            rcade_sram_size = rcade_sram_buf ? sn : 0;
        }
        if (rcade_sram_size)
            memcpy(rcade_sram_buf + slot * rcade_sram_size, sp, rcade_sram_size);
    }
}

/* Run every granted frame now (more than one only after a rollback). */
static void rcade_run_granted(void) {
    int budget = 32;
    rcade_in_batch = true;
    while (rcade_granted > 0 && budget-- > 0) {
        rcade_snapshot(rcade_next);         /* state *before* frame rcade_next */
        rcade_apply_inputs(rcade_next);
        /* One pass of RetroArch's normal loop (it polls input the way the core
         * expects). It can occasionally decide not to run the core; the
         * counter in core_run() tells us, and the frame is retried next time. */
        /* A frame re-run after a rollback is silent: its sound already
         * played (predicted), and playing it again made the audio skip. Every
         * frame run for the first time is heard, also when two come in one
         * refresh: muting all but the newest of a batch lost a frame of sound
         * each time the page ran two, several times a second on a busy page,
         * and the sound ran dry (crackling). The core still makes the sound
         * (dropping it is the frontend's job), so the emulation is the same on
         * every machine. */
        rcade_mute_audio = rcade_next < rcade_heard;
        {
            unsigned before = rcade_core_runs;
            if (runloop_iterate() == -1)
                break;
            if (rcade_core_runs == before)
                break;
        }
        if (rcade_next >= rcade_heard)
            rcade_heard = rcade_next + 1;
        rcade_next++;
        rcade_granted--;
        emscripten_frame_count++;
    }
    rcade_in_batch = false;
    rcade_mute_audio = false;
}

void rcade_step_mode(int on) {
    /* Audio must never wait in step mode: a waiting write sleeps, which (in
     * this asyncify build) suspends the core mid-frame while the page keeps
     * running and changes the frame bookkeeping underneath it. Surplus audio
     * from rollback re-runs is simply dropped. */
    audio_driver_state_t *ast = audio_state_get_ptr();
    if (ast && ast->current_audio && ast->context_audio_data && ast->current_audio->set_nonblock_state)
        ast->current_audio->set_nonblock_state(ast->context_audio_data, on != 0);
#ifdef HAVE_NETWORKING
    /* RetroArch's own netplay is unused; the code that would reset its ping
     * counter is skipped in step mode, so it would show a stale "PING: 0" */
    networking_state_get_ptr()->latest_ping = -1;
#endif
    rcade_step = on != 0;
    rcade_granted = 0;
    memset(rcade_snap_ok, 0, sizeof(rcade_snap_ok));
}

void rcade_grant_frames(int n) { rcade_granted += n; }
void rcade_set_reload(int on) { rcade_reload = on != 0; }
unsigned rcade_frame(void) { return rcade_next; }
int rcade_busy(void) { return rcade_in_batch ? 1 : 0; }
void rcade_set_frame(unsigned f) { if (rcade_in_batch) return; rcade_next = f; rcade_heard = f; rcade_granted = 0; memset(rcade_snap_ok, 0, sizeof(rcade_snap_ok)); }
void *rcade_input_ptr(void) { return rcade_inputs; }

/* Go back to the state from just before frame f; the page then grants
 * (old next - f) frames to re-simulate with corrected inputs. */
int rcade_rollback(unsigned f) {
    runloop_state_t *runloop_st = runloop_state_get_ptr();
    unsigned slot = f % RCADE_SNAPS;
    if (rcade_in_batch)
        return -1;            /* core is suspended mid-frame: try again next tick */
    if (!rcade_snap_ok[slot] || rcade_snap_frame[slot] != f
        || !runloop_st->current_core.retro_unserialize)
        return 0;
    rcade_netplay_context = true;
    if (!runloop_st->current_core.retro_unserialize(
            rcade_snap_buf + slot * rcade_snap_size, rcade_snap_size))
    {
        rcade_netplay_context = false;
        return 0;
    }
    if (rcade_reload)   /* loaded twice, as in rcade_snapshot() */
        runloop_st->current_core.retro_unserialize(rcade_snap_buf + slot * rcade_snap_size, rcade_snap_size);
    rcade_netplay_context = false;
    if (rcade_sram_size && runloop_st->current_core.retro_get_memory_data
        && runloop_st->current_core.retro_get_memory_size
        && runloop_st->current_core.retro_get_memory_size(RETRO_MEMORY_SAVE_RAM) == rcade_sram_size) {
        void *sp = runloop_st->current_core.retro_get_memory_data(RETRO_MEMORY_SAVE_RAM);
        if (sp)   /* the save RAM as it was then (see rcade_sram_buf) */
            memcpy(sp, rcade_sram_buf + slot * rcade_sram_size, rcade_sram_size);
    }
    rcade_next = f;
    rcade_granted = 0;
    return 1;
}

size_t rcade_serialize_size(void) { return rcade_state_size(); }

/* The game's own frame rate (arcade boards differ: Neo Geo 59.19, CPS-2 59.63...) */
double rcade_fps(void) { return video_state_get_ptr()->av_info.timing.fps; }

/* The saved state from just before frame f, if still in the ring
 * (desync checks hash it; the host sends it to repair a desync). */
void *rcade_snapshot_ptr(unsigned f) {
    unsigned slot = f % RCADE_SNAPS;
    return (rcade_snap_ok[slot] && rcade_snap_frame[slot] == f)
        ? rcade_snap_buf + slot * rcade_snap_size : NULL;
}

/* Save/restore the game state straight to/from a buffer the page owns. */
int rcade_serialize(void *data, size_t size) {
    runloop_state_t *runloop_st = runloop_state_get_ptr();
    int ok;
    rcade_netplay_context = true;
    memset(data, 0, size);   /* see rcade_snapshot() */
    ok = runloop_st->current_core.retro_serialize
        && runloop_st->current_core.retro_serialize(data, size) ? 1 : 0;
    rcade_netplay_context = false;
    return ok;
}

int rcade_unserialize(const void *data, size_t size) {
    runloop_state_t *runloop_st = runloop_state_get_ptr();
    int ok;
    rcade_netplay_context = true;
    ok = runloop_st->current_core.retro_unserialize
        && runloop_st->current_core.retro_unserialize(data, size) ? 1 : 0;
    rcade_netplay_context = false;
    return ok;
}

/* Emulated memory (desync checks, RetroAchievements). */
void *rcade_memory_ptr(unsigned id) {
    runloop_state_t *runloop_st = runloop_state_get_ptr();
    return runloop_st->current_core.retro_get_memory_data
        ? runloop_st->current_core.retro_get_memory_data(id) : NULL;
}

size_t rcade_memory_size(unsigned id) {
    runloop_state_t *runloop_st = runloop_state_get_ptr();
    return runloop_st->current_core.retro_get_memory_size
        ? runloop_st->current_core.retro_get_memory_size(id) : 0;
}""")

edit("Makefile.emulatorjs",
     "_set_vsync,_set_video_rotation,_get_video_dimensions,EmscriptenSendCommand,EmscriptenReceiveCommandReply\n",
     "_set_vsync,_set_video_rotation,_get_video_dimensions,EmscriptenSendCommand,EmscriptenReceiveCommandReply, \\\n"
     "                     _rcade_step_mode,_rcade_grant_frames,_rcade_frame,_rcade_set_frame,_rcade_input_ptr,_rcade_rollback, \\\n"
     "                     _rcade_serialize_size,_rcade_serialize,_rcade_unserialize,_rcade_memory_ptr,_rcade_memory_size,_rcade_snapshot_ptr,_rcade_busy,_rcade_fps,_rcade_set_reload\n")
edit("runloop.c", """   current_core->retro_run();
""", """   current_core->retro_run();
#ifdef EMULATORJS
   rcade_core_runs++;   /* RcadeStation: lets step mode see that a frame really ran */
#endif
""")
edit("runloop.c", """void core_run(void)
{""", """#ifdef EMULATORJS
unsigned rcade_core_runs = 0;
#endif
void core_run(void)
{""")
# Rollback snapshots and the states players exchange are "rollback netplay"
# saves: cores that care (FBNeo) then leave out what can't be kept in sync,
# such as hiscore.dat writes. Only during those calls, so a normal save made
# while a synced game runs stays a normal save.
edit("runloop.c", """unsigned rcade_core_runs = 0;
#endif""", """unsigned rcade_core_runs = 0;
bool rcade_netplay_context = false;
bool rcade_mute_audio = false;   /* re-run frames: their sound was already heard */
#endif""")
edit("runloop.c", """      case RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT:
      {
         int result = RETRO_SAVESTATE_CONTEXT_NORMAL;
""", """      case RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT:
      {
         int result = RETRO_SAVESTATE_CONTEXT_NORMAL;
#ifdef EMULATORJS
         extern bool rcade_netplay_context;   /* defined below, by core_run() */
         if (rcade_netplay_context)
         {
            if (data)
               *(int*)data = RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY;
            break;
         }
#endif
""")
print("patched", root)

# Re-run frames are silent (rcade_mute_audio, set in rcade_run_granted).
edit("audio/audio_driver.c", """size_t audio_driver_sample_batch(const int16_t *data, size_t frames)
{""", """size_t audio_driver_sample_batch(const int16_t *data, size_t frames)
{
#ifdef EMULATORJS
   if (rcade_mute_audio)
      return frames;
#endif""")
edit("audio/audio_driver.c", """void audio_driver_sample(int16_t left, int16_t right)
{""", """#ifdef EMULATORJS
extern bool rcade_mute_audio;
#endif
void audio_driver_sample(int16_t left, int16_t right)
{
#ifdef EMULATORJS
   if (rcade_mute_audio)
      return;
#endif""")

# CD audio (PC Engine CD, Sega CD, Saturn, PC-FX): these cores bring their own
# libchdr and must not get RetroArch's too.
# Built with HAVE_CHD=1, RetroArch links an older libchdr whose chd_* functions
# win over the core's at link time; FLAC-compressed audio hunks then fail to
# decode (chd_read_sector error=27) and CD music plays as noise. EmulatorJS
# already lists pcsx_rearmed here for the same reason (EmulatorJS issue #1248).
edit("emulatorjs/build-emulatorjs.sh",
     'noCHD=("mame2003" "mame2003_plus" "pcsx_rearmed")',
     'noCHD=("mame2003" "mame2003_plus" "pcsx_rearmed" "mednafen_pce" "genesis_plus_gx" "yabause" "mednafen_pcfx" "opera" "virtualjaguar")')


# ---------------------------------------------------------------- lean asyncify (RCADE_LEAN_ASYNC=1)
# The browser build pauses the emulator mid-call ("asyncify") when RetroArch
# sleeps, chiefly while the audio output is full. To allow a pause anywhere,
# Emscripten instruments every function that makes a pointer call, which is
# nearly all of a core's hot code (a CPU interpreter calls one per instruction).
# That costs a lot of speed for nothing: the only sleep a core can reach is the
# audio write. So, for cores built with RCADE_LEAN_ASYNC=1 (cores/build.sh):
#  - the audio a core makes during its frame is held and written out after the
#    frame returns; the core's own code is never under a sleep;
#  - a sleep asked for while a core runs is skipped (nothing in a core needs one);
#  - the link instruments only RetroArch's own path to the audio write
#    (ASYNCIFY_IGNORE_INDIRECT, with that path listed).
# Same samples in the same order, at most one frame later.
edit("Makefile.emulatorjs", """   DEFINES += -DEMSCRIPTEN_ASYNCIFY -DEMSCRIPTEN_FULL_ASYNCIFY
   LDFLAGS += -s ASYNCIFY=1 -s ASYNCIFY_STACK_SIZE=8192
""", """   DEFINES += -DEMSCRIPTEN_ASYNCIFY -DEMSCRIPTEN_FULL_ASYNCIFY
   LDFLAGS += -s ASYNCIFY=1 -s ASYNCIFY_STACK_SIZE=8192
   ifeq ($(RCADE_LEAN_ASYNC), 1)
      # RcadeStation: only RetroArch's own way to a sleep is instrumented
      DEFINES += -DRCADE_LEAN_ASYNC
      LDFLAGS += -s ASYNCIFY_IGNORE_INDIRECT=1 -s ASYNCIFY_ADD='audio_driver_flush,rcade_audio_after_core,emscripten_mainloop,dynCall_*'
   endif
""")

edit("audio/audio_driver.c", """static void audio_driver_flush(audio_driver_state_t *audio_st,
      float slowmotion_ratio,
      const int16_t *data, size_t samples,
      bool is_slowmotion, bool is_fastforward)
{""", """#ifdef RCADE_LEAN_ASYNC
/* RcadeStation: a core's audio waits here until its frame returns */
int rcade_in_core = 0;
static int rcade_audio_flushing = 0;
static int16_t *rcade_defer = NULL;
static size_t rcade_defer_len = 0, rcade_defer_cap = 0;   /* samples */

static void rcade_defer_push(const int16_t *data, size_t samples)
{
   if (rcade_defer_len + samples > rcade_defer_cap)
   {
      size_t cap = rcade_defer_cap ? rcade_defer_cap : 16384;
      int16_t *n;
      while (cap < rcade_defer_len + samples)
         cap *= 2;
      if (cap > 4 * 96000)
         return;   /* nothing is draining it (paused): drop, as a paused flush would */
      n = (int16_t *)realloc(rcade_defer, cap * sizeof(int16_t));
      if (!n)
         return;
      rcade_defer = n;
      rcade_defer_cap = cap;
   }
   memcpy(rcade_defer + rcade_defer_len, data, samples * sizeof(int16_t));
   rcade_defer_len += samples;
}
#endif

static void audio_driver_flush(audio_driver_state_t *audio_st,
      float slowmotion_ratio,
      const int16_t *data, size_t samples,
      bool is_slowmotion, bool is_fastforward)
{""")

edit("audio/audio_driver.c", """   src_data.data_out                 = NULL;
   src_data.output_frames            = 0;
   /* We'll assign a proper output to the resampler later in this function */
""", """#ifdef RCADE_LEAN_ASYNC
   if (!rcade_audio_flushing)
   {
      rcade_defer_push(data, samples);
      return;
   }
#endif

   src_data.data_out                 = NULL;
   src_data.output_frames            = 0;
   /* We'll assign a proper output to the resampler later in this function */
""")

edit("audio/audio_driver.c", """size_t audio_driver_sample_batch(const int16_t *data, size_t frames)
{""", """#ifdef RCADE_LEAN_ASYNC
/* After the core's frame: write out what it made (this may sleep; only
 * RetroArch's own functions are on the stack here). */
void rcade_audio_after_core(void)
{
   audio_driver_state_t *audio_st = &audio_driver_st;
   uint32_t runloop_flags;
   size_t off = 0;
   if (!rcade_defer_len)
      return;
   runloop_flags = runloop_get_flags();
   if (!(   (runloop_flags & RUNLOOP_FLAG_PAUSED)
         || !(audio_st->flags & AUDIO_FLAG_ACTIVE)
         || !(audio_st->output_samples_buf)))
   {
      float ratio = config_get_ptr()->floats.slowmotion_ratio;
      rcade_audio_flushing = 1;
      while (off < rcade_defer_len)
      {
         size_t n = rcade_defer_len - off;
         if (n > AUDIO_CHUNK_SIZE_NONBLOCKING)
            n = AUDIO_CHUNK_SIZE_NONBLOCKING;
         audio_driver_flush(audio_st, ratio, rcade_defer + off, n,
               (runloop_flags & RUNLOOP_FLAG_SLOWMOTION) ? true : false,
               (runloop_flags & RUNLOOP_FLAG_FASTMOTION) ? true : false);
         off += n;
      }
      rcade_audio_flushing = 0;
   }
   rcade_defer_len = 0;
}
#endif

size_t audio_driver_sample_batch(const int16_t *data, size_t frames)
{""")

edit("runloop.c", """   current_core->retro_run();
#ifdef EMULATORJS
   rcade_core_runs++;""", """#ifdef RCADE_LEAN_ASYNC
   {
      extern int rcade_in_core;
      void rcade_audio_after_core(void);
      rcade_in_core = 1;
      current_core->retro_run();
      rcade_in_core = 0;
      rcade_audio_after_core();
   }
#else
   current_core->retro_run();
#endif
#ifdef EMULATORJS
   rcade_core_runs++;""")

edit("frontend/drivers/platform_emulatorjs.c", """void retro_sleep(unsigned msec)
{""", """void retro_sleep(unsigned msec)
{
#ifdef RCADE_LEAN_ASYNC
   /* RcadeStation: a core's code is not instrumented to pause; never sleep under it */
   extern int rcade_in_core;
   if (rcade_in_core)
      return;
#endif""")

# ---------------------------------------------------------------- translation layer
# Live translation (frontend/src/player/screentext.js) draws the English into an RGBA
# layer at the core's own resolution (rcade_overlay(w, h) gives it), laid over the frame
# here, as it's handed to the video driver: the shaders (a CRT, a Game Boy LCD) then treat
# it like the rest of the picture. Off (and nothing changes) until rcade_overlay_enable(1).
# Only the picture shown changes: frame_cache_data (screenshots, the OCR's reading) keeps
# the core's own frame, and rcade_frame_info lets the page sample it without the English.
# Cores that render with the GPU hand over no pixels: the page draws above the picture then.
edit("gfx/video_driver.c", """void video_driver_frame(const void *data, unsigned width,
      unsigned height, size_t pitch)
{""", """#ifdef EMULATORJS
/* ---- RcadeStation translation layer (cores/apply_patch.py) ---- */
static uint32_t *rcade_ov;              /* RGBA as the page writes it: R | G<<8 | B<<16 | A<<24 */
static unsigned  rcade_ov_w, rcade_ov_h;
static int       rcade_ov_on;
static uint8_t  *rcade_ov_out;
static size_t    rcade_ov_cap;
static unsigned  rcade_fi[5];
static unsigned  rcade_ov_y0, rcade_ov_y1; /* the rows with anything in them (none: y0 == y1) */
void *rcade_overlay(unsigned w, unsigned h)
{
   rcade_ov_on = 0;
   uint32_t *p = (uint32_t*)realloc(rcade_ov, (size_t)w * h * 4);
   if (!p) return NULL;
   rcade_ov = p; rcade_ov_w = w; rcade_ov_h = h;
   memset(rcade_ov, 0, (size_t)w * h * 4);
   return rcade_ov;
}
/* called by the page after each change of the layer: finds the rows with anything in them once,
 * so each frame touches only those */
void rcade_overlay_enable(int on)
{
   unsigned x, y;
   rcade_ov_y0 = rcade_ov_y1 = 0;
   rcade_ov_on = 0;
   if (!on || !rcade_ov) return;
   for (y = 0; y < rcade_ov_h; y++)
   {
      const uint32_t *o = rcade_ov + (size_t)y * rcade_ov_w;
      for (x = 0; x < rcade_ov_w; x++) if (o[x] >> 24) break;
      if (x == rcade_ov_w) continue;
      if (rcade_ov_y1 == 0) rcade_ov_y0 = y;
      rcade_ov_y1 = y + 1;
   }
   rcade_ov_on = rcade_ov_y1 > rcade_ov_y0;
}
/* the core's own last frame: data pointer, width, height, pitch, pixel format (retro_pixel_format) */
void *rcade_frame_info(void)
{
   video_driver_state_t *v = &video_driver_st;
   rcade_fi[0] = (unsigned)(uintptr_t)v->frame_cache_data;
   rcade_fi[1] = v->frame_cache_width;
   rcade_fi[2] = v->frame_cache_height;
   rcade_fi[3] = (unsigned)v->frame_cache_pitch;
   rcade_fi[4] = (unsigned)v->pix_fmt;
   return rcade_fi;
}
static const void *rcade_overlay_blend(const void *data, unsigned w, unsigned h,
      size_t *pitch, bool xrgb)
{
   unsigned x, y, bpp = xrgb ? 4 : 2;
   size_t   op     = (size_t)w * bpp;
   if (rcade_ov_cap < op * h)
   {
      uint8_t *p = (uint8_t*)realloc(rcade_ov_out, op * h);
      if (!p) return data;
      rcade_ov_out = p; rcade_ov_cap = op * h;
   }
   /* a copy (the core's own buffer is never touched), its pitch width x bytes per pixel */
   for (y = 0; y < h; y++)
      memcpy(rcade_ov_out + y * op, (const uint8_t*)data + y * *pitch, op);
   for (y = rcade_ov_y0; y < rcade_ov_y1; y++)
   {
      const uint32_t *o = rcade_ov + (size_t)y * w;
      uint8_t *row      = rcade_ov_out + y * op;
      for (x = 0; x < w; x++)
      {
         uint32_t c = o[x];
         if (!(c >> 24)) continue;
         if (xrgb)
            ((uint32_t*)row)[x] = ((c & 0xff) << 16) | (c & 0xff00) | ((c >> 16) & 0xff);
         else
            ((uint16_t*)row)[x] = (uint16_t)(((c & 0xf8) << 8) | ((c >> 5) & 0x7e0) | ((c >> 19) & 0x1f));
      }
   }
   *pitch = op;
   return rcade_ov_out;
}
#endif

void video_driver_frame(const void *data, unsigned width,
      unsigned height, size_t pitch)
{""")
edit("gfx/video_driver.c", """      data                = video_st->scaler_ptr->scaler_out;
      pitch               = video_st->scaler_ptr->scaler->out_stride;
   }
""", """      data                = video_st->scaler_ptr->scaler_out;
      pitch               = video_st->scaler_ptr->scaler->out_stride;
   }
#ifdef EMULATORJS
   /* RcadeStation: the translation layer over the picture shown (not over frame_cache_data) */
   if (     rcade_ov_on && rcade_ov && data
         && data != RETRO_HW_FRAME_BUFFER_VALID
         && width == rcade_ov_w && height == rcade_ov_h)
      data = rcade_overlay_blend(data, width, height, &pitch,
            video_driver_pix_fmt == RETRO_PIXEL_FORMAT_XRGB8888);
#endif
""")
edit("Makefile.emulatorjs",
     "_rcade_snapshot_ptr,_rcade_busy,_rcade_fps,_rcade_set_reload\n",
     "_rcade_snapshot_ptr,_rcade_busy,_rcade_fps,_rcade_set_reload, \\\n"
     "                     _rcade_overlay,_rcade_overlay_enable,_rcade_frame_info,_rcade_input_desc\n")

# ---------------------------------------------------------------- the game's own button names
# The controller guide names each button by what it does in the game loaded (Street Fighter II:
# Weak Punch, not Button 1), as the core itself describes it to RetroArch (input descriptors:
# FBNeo gives every arcade game's). rcade_input_desc(port, id): the core's name for a RetroPad
# button (RETRO_DEVICE_ID_JOYPAD_*) of that port, or NULL.
edit("runloop.c", """runloop_state_t *runloop_state_get_ptr(void)
{""", """#ifdef EMULATORJS
/* RcadeStation: the core's name for a pad button (cores/apply_patch.py) */
const char *rcade_input_desc(unsigned port, unsigned id)
{
   if (port >= MAX_USERS || id >= RARCH_FIRST_META_KEY)
      return NULL;
   return runloop_state.system.input_desc_btn[port][id];
}
#endif

runloop_state_t *runloop_state_get_ptr(void)
{""")

# Pads keep working while a core takes the keyboard (Amstrad CPC: "Direct Keyboard Input",
# EmulatorJS's default for cores whose meta says useKeyboard). EmulatorJS's input driver
# then dropped every simulate_input, so the joystick was dead in solo play, and the
# rollback inputs (rcade_apply_inputs calls simulate_input too) were lost in netplay.
# Keys can't double as pad buttons without this check: EmulatorJS's own key-to-pad
# mapping (emulator.js keyChange) already stops while direct keyboard input is on, and
# rwebinput_is_pressed never reads the keyboard.
edit("input/drivers/emulatorjs_input.c", """void simulate_input(int user, int key, int down)
{
    if (keyboard_enabled) return;
""", """void simulate_input(int user, int key, int down)
{
    /* RcadeStation: pads count while the core takes the keyboard (apply_patch.py) */
""")
edit("input/drivers/emulatorjs_input.c", """    if (keyboard_enabled || id >=24) return 0;""", """    if (id >=24) return 0;""")
