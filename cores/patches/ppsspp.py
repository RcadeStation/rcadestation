#!/usr/bin/env python3
"""PPSSPP (PSP) fixes for the browser build.

Audio dropouts: with the OpenGL renderer the core emulates on its own thread.
That thread appends sound to the output buffer while retro_run, on the main
thread, hands the buffer to RetroArch and empties it, with no lock between
them. Samples added in between were thrown away (hundreds of audible gaps a
minute), and a buffer resize could race the upload. Both sides now take a
mutex, and the upload sends a copy made under it. The conversion loop also
read the first 1024 samples over and over for longer blocks; it now converts
every sample.

Saving: the browser's file system can report 0 bytes free, and games then
refuse to save ("not enough free space on the Memory Stick"). A reading of 0
becomes 4 GB; the simulated Memory Stick size still caps what games see.

Diagnostics: rcade_psp_vcount() exports the PSP's vblank count, so tests can
measure the real emulation speed (vblanks per second / 59.94).

Usage: python3 ppsspp.py /path/to/ppsspp
"""
import sys
from pathlib import Path

root = Path(sys.argv[1])
TAG = "RcadeStation"


def edit(rel, old, new):
    p = root / rel
    s = p.read_text()
    if new in s:
        return
    if old not in s:
        sys.exit(f"patch point not found in {rel}: {old[:60]!r}")
    p.write_text(s.replace(old, new, 1))


LR = "libretro/libretro.cpp"

edit(LR, "#define SAMPLERATE 44100", "#include <mutex>\n#include <vector>\n\n#define SAMPLERATE 44100")

edit(LR, """   static void upload_output_audio_buffer()
   {
      audio_batch_cb(output_audio_buffer.data, output_audio_buffer.size / 2);
      output_audio_buffer.size = 0;
   }""", f"""   // {TAG}: the emulation thread fills the buffer while retro_run empties it
   static std::mutex output_audio_mutex;
   static std::vector<int16_t> upload_scratch;
   static void upload_output_audio_buffer()
   {{
      {{
         std::lock_guard<std::mutex> lock(output_audio_mutex);
         upload_scratch.assign(output_audio_buffer.data, output_audio_buffer.data + output_audio_buffer.size);
         output_audio_buffer.size = 0;
      }}
      if (!upload_scratch.empty())
         audio_batch_cb(upload_scratch.data(), upload_scratch.size() / 2);
   }}""")

# replace System_AudioPushSamples as a whole
p = root / LR
s = p.read_text()
if f"{TAG}: convert every sample" not in s:
    i = s.index("void System_AudioPushSamples(")
    j = s.index("\n}\n", i) + 3
    s = s[:i] + f"""void System_AudioPushSamples(const int32_t *audio, int numSamples, float volume) {{
   // We ignore volume here, because it's handled by libretro presumably.
   // {TAG}: convert every sample, and append under the lock that
   // upload_output_audio_buffer() takes.
   int total = numSamples * 2;
   std::lock_guard<std::mutex> lock(Libretro::output_audio_mutex);
   if (output_audio_buffer.capacity - output_audio_buffer.size < total)
      Libretro::ensure_output_audio_buffer_capacity((output_audio_buffer.capacity + total) * 1.5);
   int16_t *dst = output_audio_buffer.data + output_audio_buffer.size;
   for (int i = 0; i < total; i++)
      dst[i] = Clamp16(audio[i]);
   output_audio_buffer.size += total;
}}
""" + s[j:]
    s += f"""
#ifdef __EMSCRIPTEN__
// {TAG}: the PSP's vblank count, for measuring emulation speed in tests
int __DisplayGetVCount();
extern "C" __attribute__((used, visibility("default"))) int rcade_psp_vcount(void) {{ return __DisplayGetVCount(); }}
namespace Libretro {{ extern bool rcadePipelined; }}
extern "C" __attribute__((used, visibility("default"))) int rcade_psp_pipelined(void) {{ return Libretro::rcadePipelined; }}
#endif
"""
    p.write_text(s)

edit("Core/HW/MemoryStick.cpp", 'u64 realFreeSpace = pspFileSystem.FreeDiskSpace("ms0:/");',
     f'u64 realFreeSpace = pspFileSystem.FreeDiskSpace("ms0:/");\n#ifdef __EMSCRIPTEN__\n'
     f'\tif (realFreeSpace == 0) realFreeSpace = 4ULL << 30;  // {TAG}: the browser may report 0 free\n#endif')

# Input latency: lockstep (adaptive). The emulation thread used to run on as soon as it
# could, so each frame was computed from the controller as it was one or more
# screen refreshes earlier (plus up to two buffered frames). Now it waits for
# retro_run to hand it the next frame, which retro_run does right after
# reading the controller; retro_run then draws that same frame. Pausing and
# stopping the thread (save states, exit) also release it, so it can't hang.
edit(LR, """   bool useEmuThread = false;
   std::atomic<EmuThreadState> emuThreadState(EmuThreadState::DISABLED);
""", f"""   bool useEmuThread = false;
   std::atomic<EmuThreadState> emuThreadState(EmuThreadState::DISABLED);

   // {TAG}: lockstep (see EmuWaitForGo)
   static std::mutex goMutex;
   static std::condition_variable goCv;
   static bool goFrame = false;
   static std::atomic<double> emuFrameMs(0.0);   // the last EmuFrame's time
   bool rcadePipelined = false;                  // running one frame ahead (heavy games)
   static double rcadeCostMs = 0.0, rcadeDrawMs = 1.0;
   static void EmuGrantFrame()
   {{
      {{
         std::lock_guard<std::mutex> lock(goMutex);
         goFrame = true;
      }}
      goCv.notify_one();
   }}
   // Waits for retro_run's go for the next frame; false when the thread was
   // asked to pause or stop instead.
   static bool EmuWaitForGo()
   {{
      std::unique_lock<std::mutex> lock(goMutex);
      goCv.wait(lock, [] {{ return goFrame || emuThreadState != EmuThreadState::RUNNING; }});
      bool go = goFrame;
      goFrame = false;
      return go;
   }}
""")
edit(LR, """            case EmuThreadState::RUNNING:
               EmuFrame();
               break;""", f"""            case EmuThreadState::RUNNING:
               if (EmuWaitForGo()) {{   // {TAG}: one frame per go, and how long it took
                  double t = time_now_d();
                  EmuFrame();
                  emuFrameMs = (time_now_d() - t) * 1000.0;
               }}
               break;""")
edit(LR, """      emuThreadState = EmuThreadState::PAUSE_REQUESTED;

      // Is this safe?
      ctx->ThreadFrame(true); // Eat 1 frame""", f"""      emuThreadState = EmuThreadState::PAUSE_REQUESTED;
      EmuGrantFrame();   // {TAG}: let a waiting thread finish the frame eaten below

      // Is this safe?
      ctx->ThreadFrame(true); // Eat 1 frame""")
edit(LR, """      emuThreadState = EmuThreadState::QUIT_REQUESTED;
""", f"""      emuThreadState = EmuThreadState::QUIT_REQUESTED;
      EmuGrantFrame();   // {TAG}: wake a waiting thread
""")
edit(LR, """      emuThreadState = EmuThreadState::START_REQUESTED;

      if (!wasPaused)""", f"""      {{
         std::lock_guard<std::mutex> lock(goMutex);   // {TAG}: no stale go; the next
         goFrame = false;                              // retro_run gives one (lockstep)
         rcadePipelined = false;
      }}
      emuThreadState = EmuThreadState::START_REQUESTED;

      if (!wasPaused)""")
edit(LR, """      if (emuThreadState != EmuThreadState::RUNNING)
         EmuThreadStart();

      if (!ctx->ThreadFrame(true))
      {
         VsyncSwapIntervalDetect();
         return;
      }""", f"""      if (emuThreadState != EmuThreadState::RUNNING)
         EmuThreadStart();

      // {TAG}: lockstep: emulate the next frame with the input just read, then
      // draw it, both in this refresh. A game whose frame doesn't fit
      // (emulating + drawing over ~13 ms) runs one frame ahead instead: the
      // frame is emulated during the refresh before, as before this patch.
      if (!rcadePipelined)
         EmuGrantFrame();
      double rcadeT0 = time_now_d();
      if (!ctx->ThreadFrame(true))
      {{
         VsyncSwapIntervalDetect();
         return;
      }}
      {{
         double waited = (time_now_d() - rcadeT0) * 1000.0, emu = emuFrameMs.load();
         if (!rcadePipelined)
            rcadeDrawMs = rcadeDrawMs * 0.9 + std::max(0.0, waited - emu) * 0.1;
         rcadeCostMs = rcadeCostMs * 0.9 + (emu + rcadeDrawMs) * 0.1;
         if (!rcadePipelined && rcadeCostMs > 13.0)
            rcadePipelined = true;
         else if (rcadePipelined && rcadeCostMs < 10.0)
            rcadePipelined = false;
         if (rcadePipelined)
            EmuGrantFrame();   // start the next frame now
      }}""")
edit(LR, "#include <mutex>\n#include <vector>\n", "#include <condition_variable>\n#include <mutex>\n#include <vector>\n")
