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

# Disc streaming. The player starts a PSP game before its disc has downloaded:
# it writes a small stand-in file (RCADESTREAM2, then the stream id, the disc
# size and its URL, one per line) where the disc would go. The loader below
# reads the disc from memory, piece by piece (1 MB). A piece that isn't here
# yet is fetched with a blocking range request on the thread that asked. That
# is one of the core's own threads (loading, emulation, file I/O), so the page
# keeps running. Meanwhile the page downloads the rest of the disc in the
# background, starting where the game is reading, and hands each piece over
# with rcade_stream_offer(). The page must never have to answer a read: the
# main thread can be waiting on the emulation thread inside retro_run.
LD = "Core/Loaders.cpp"
edit(LD, """FileLoader *ConstructFileLoader(const Path &filename) {
	if (filename.Type() == PathType::HTTP) {""", f"""#ifdef __EMSCRIPTEN__
FileLoader *RcadeStreamLoaderFor(const Path &filename);   // {TAG}: disc streaming
#endif

FileLoader *ConstructFileLoader(const Path &filename) {{
#ifdef __EMSCRIPTEN__
	if (FileLoader *streamed = RcadeStreamLoaderFor(filename))
		return streamed;
#endif
	if (filename.Type() == PathType::HTTP) {{""")

p = root / LD
s = p.read_text()
if f"{TAG}: streamed disc" not in s:
    s += r"""
#ifdef __EMSCRIPTEN__
// RcadeStation: streamed disc (see cores/patches/ppsspp.py)
#include <emscripten/em_asm.h>
#include <emscripten/em_js.h>
#include <fcntl.h>
#include <unistd.h>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <mutex>
#include <unordered_map>
#include "Common/TimeUtil.h"

namespace {
const s64 RCS_BLOCK = 1 << 20;
const int RCS_RUN = 4;   // a game reading straight through gets up to 4 MB per request

struct RcadeStore {
	std::mutex lock;
	std::unordered_map<s64, uint8_t *> blocks;
	std::atomic<s64> cursor{0};
	std::atomic<int> waits{0};
	uint8_t *Find(s64 i) {
		std::lock_guard<std::mutex> g(lock);
		auto it = blocks.find(i);
		return it == blocks.end() ? nullptr : it->second;
	}
	// Keeps `data` (malloc'd) unless the piece is already here; returns what is stored.
	uint8_t *Put(s64 i, uint8_t *data) {
		std::lock_guard<std::mutex> g(lock);
		auto it = blocks.find(i);
		if (it != blocks.end()) {
			free(data);
			return it->second;
		}
		blocks[i] = data;
		return data;
	}
};

std::mutex g_rcsLock;
std::map<int, RcadeStore *> g_rcs;

RcadeStore *RcsGet(int id) {
	std::lock_guard<std::mutex> g(g_rcsLock);
	RcadeStore *&s = g_rcs[id];
	if (!s)
		s = new RcadeStore();
	return s;
}
}  // namespace

// A blocking range request on the calling thread. Returns the bytes written to
// dest, or -(HTTP status) / -1. Workers can ask for binary directly; the main
// thread (rare: a read made outside the core's threads) reads it as 8-bit text.
EM_JS(double, rcade_stream_fetch, (const char *url, double start, double end, uint8_t *dest), {
	try {
		var x = new XMLHttpRequest();
		x.open("GET", UTF8ToString(url), false);
		var bin = typeof window === "undefined";
		if (bin) x.responseType = "arraybuffer";
		else x.overrideMimeType("text/plain; charset=x-user-defined");
		x.setRequestHeader("Range", "bytes=" + start + "-" + end);
		x.send();
		if (x.status !== 206 && x.status !== 200) return -(x.status || 1);
		var skip = x.status === 200 ? start : 0;   // no range support: the whole file came
		var len = end - start + 1;
		var heap = GROWABLE_HEAP_U8();
		if (bin) {
			heap.set(new Uint8Array(x.response, skip, len), dest);
		} else {
			var t = x.responseText;
			for (var k = 0; k < len; k++) heap[dest + k] = t.charCodeAt(skip + k) & 255;
		}
		return len;
	} catch (e) {
		console.warn("disc stream: read failed", e);
		return -1;
	}
});

class RcadeStreamFileLoader : public FileLoader {
public:
	RcadeStreamFileLoader(const Path &path, int id, s64 size, const std::string &url)
		: path_(path), size_(size), url_(url), store_(RcsGet(id)) {}
	bool Exists() override { return true; }
	bool IsDirectory() override { return false; }
	s64 FileSize() override { return size_; }
	Path GetPath() const override { return path_; }
	size_t ReadAt(s64 pos, size_t bytes, size_t count, void *data, Flags flags = Flags::NONE) override {
		if (bytes == 0 || pos < 0 || pos >= size_)
			return 0;
		s64 n = std::min((s64)(bytes * count), size_ - pos);
		s64 done = 0;
		while (done < n) {
			s64 at = pos + done, i = at / RCS_BLOCK, from = at - i * RCS_BLOCK;
			uint8_t *b = Block(i);
			if (!b)
				break;
			s64 len = std::min(n - done, BlockLen(i) - from);
			memcpy((u8 *)data + done, b + from, (size_t)len);
			done += len;
		}
		store_->cursor = (pos + n) / RCS_BLOCK;
		return (size_t)(done / bytes);
	}

private:
	s64 BlockLen(s64 i) const { return std::min(RCS_BLOCK, size_ - i * RCS_BLOCK); }

	uint8_t *Block(s64 i) {
		if (uint8_t *b = store_->Find(i))
			return b;
		// Not here yet: fetch it, and the next few missing pieces too when the
		// game is reading straight through.
		s64 last = i;
		s64 count = (size_ + RCS_BLOCK - 1) / RCS_BLOCK;
		if (lastMiss_ == i - 1)
			while (last + 1 < count && last + 1 - i < RCS_RUN && !store_->Find(last + 1))
				last++;
		lastMiss_ = last;
		s64 start = i * RCS_BLOCK, end = std::min(size_, (last + 1) * RCS_BLOCK) - 1;
		uint8_t *buf = (uint8_t *)malloc((size_t)(end - start + 1));
		if (!buf)
			return nullptr;
		store_->waits++;
		double got = -1;
		for (int attempt = 0; attempt < 4 && got != (double)(end - start + 1); attempt++) {
			if (attempt)
				sleep_ms(500 * attempt, "rcade-stream-retry");
			got = rcade_stream_fetch(url_.c_str(), (double)start, (double)end, buf);
		}
		if (got != (double)(end - start + 1)) {
			ERROR_LOG(Log::Loader, "disc stream: piece %lld failed (%f)", (long long)i, got);
			free(buf);
			return nullptr;
		}
		uint8_t *first = nullptr;
		for (s64 k = i; k <= last; k++) {
			s64 len = BlockLen(k);
			uint8_t *piece = (uint8_t *)malloc((size_t)len);
			if (!piece)
				break;
			memcpy(piece, buf + (k - i) * RCS_BLOCK, (size_t)len);
			uint8_t *kept = store_->Put(k, piece);
			if (k == i)
				first = kept;
		}
		free(buf);
		return first;
	}

	Path path_;
	s64 size_;
	std::string url_;
	RcadeStore *store_;
	s64 lastMiss_ = -2;
};

FileLoader *RcadeStreamLoaderFor(const Path &filename) {
	if (filename.Type() != PathType::NATIVE)
		return nullptr;
	// plain POSIX calls: the libretro build redefines FILE
	int fd = open(filename.c_str(), O_RDONLY);
	if (fd < 0)
		return nullptr;
	char head[4096];
	ssize_t got = read(fd, head, sizeof(head) - 1);
	close(fd);
	if (got <= 0)
		return nullptr;
	size_t n = (size_t)got;
	head[n] = 0;
	if (n < 13 || memcmp(head, "RCADESTREAM2\n", 13) != 0)
		return nullptr;
	int id = 0;
	long long size = 0;
	char url[4000];
	if (sscanf(head + 13, "%d\n%lld\n%3999[^\n]", &id, &size, url) != 3 || size <= 0)
		return nullptr;
	INFO_LOG(Log::Loader, "disc stream %d: %lld bytes from %s", id, size, url);
	return new RcadeStreamFileLoader(filename, id, size, url);
}

// The page's side: hand over a piece it downloaded (malloc'd; the store owns it now).
extern "C" __attribute__((used, visibility("default"))) int rcade_stream_offer(int id, int index, uint8_t *data) {
	RcadeStore *s = RcsGet(id);
	return s->Put(index, data) == data;
}
extern "C" __attribute__((used, visibility("default"))) int rcade_stream_has(int id, int index) {
	return RcsGet(id)->Find(index) != nullptr;
}
// Where a piece the core holds lives (0 if none): the page copies it into its cache.
extern "C" __attribute__((used, visibility("default"))) uint8_t *rcade_stream_ptr(int id, int index) {
	return RcsGet(id)->Find(index);
}
extern "C" __attribute__((used, visibility("default"))) int rcade_stream_cursor(int id) {
	return (int)RcsGet(id)->cursor.load();
}
extern "C" __attribute__((used, visibility("default"))) int rcade_stream_waits(int id) {
	return RcsGet(id)->waits.load();
}
// Brings the page's Module.HEAPU8 up to date after the memory grew on another thread.
extern "C" __attribute__((used, visibility("default"))) void rcade_stream_views(void) {
	EM_ASM({ GROWABLE_HEAP_U8(); });
}
#endif
"""
    p.write_text(s)

# The desktop app (native build): the engine hands cores its own OpenGL context, made with EGL.
# GLEW's glewInit failed there ("glewInit() failed.") and PPSSPP then made no draw context and
# crashed in DrawContext::CreatePresets. It now says why, looks the functions up regardless
# (glewExperimental, as PPSSPP's compatibility-profile context already does), and goes on when
# they loaded: libretro needs no GLX or WGL extensions.
edit("libretro/LibretroGLCoreContext.cpp", """		if (glewInit() != GLEW_OK) {
			ERROR_LOG(Log::G3D, "glewInit() failed.\\n");
			return;
		}""", """		glewExperimental = true;   // (RcadeStation: an EGL context, see ppsspp.py)
		GLenum rcadeGlew = glewInit();
		glGetError();
		if (rcadeGlew != GLEW_OK) {
			ERROR_LOG(Log::G3D, "glewInit() failed: %s\\n", (const char *)glewGetErrorString(rcadeGlew));
			if (!glCreateShader || !glGetStringi) return;
		}""")


# The desktop app, online (ad hoc): PSP wireless play goes through the RcadeStation server, not
# straight between players (who'd need open ports). The engine opens local ports that tunnel to
# the lobby's ad hoc server and relay (backend/app/adhoc.py) and names them in RCADE_PSP_ADHOC
# (an IPv4 address on the loopback, not 127.0.0.1: PPSSPP refuses a server at its own localhost
# IP unless its built-in one runs). Then Wi-Fi is on, the built-in server off, the relay
# ("aemu postoffice") always on, and RCADE_PSP_NICK names the player.
edit(LR, """   else
      g_Config.sProAdhocServer = changeProAdhocServer;
""", """   else
      g_Config.sProAdhocServer = changeProAdhocServer;

   if (const char *rcadeAdhoc = getenv("RCADE_PSP_ADHOC"))   /* (RcadeStation) see cores/patches/ppsspp.py */
   {
      if (*rcadeAdhoc)
      {
         g_Config.sProAdhocServer = rcadeAdhoc;
         g_Config.bEnableWlan = true;
         g_Config.bEnableAdhocServer = false;
         g_Config.iAdhocServerRelayMode = (int)AdhocServerRelayMode::AlwaysOn;
         if (const char *nick = getenv("RCADE_PSP_NICK"))
            if (*nick)
               g_Config.sNickName = nick;
      }
   }
""")


# Tests: RCADE_PSP_NETLOG=1 logs every wireless call and packet (sceNet at verbose).
edit(LR, """   g_logManager.SetAllLogLevels(LogLevel::LINFO);
""", """   g_logManager.SetAllLogLevels(LogLevel::LINFO);
   if (getenv("RCADE_PSP_NETLOG"))   /* (RcadeStation) see cores/patches/ppsspp.py */
      g_logManager.SetLogLevel(Log::sceNet, LogLevel::LVERBOSE);
""")


# PSP wireless through the relay: a PDP socket asked for "any port" (0, as Fat Princess's joining
# side does) was registered at the relay as port 0, so replies came back addressed to port 0,
# which the other side refuses to send to ("invalid port"): the join never finished. Without
# the relay the OS gives such a socket a free port; through the relay it now gets one the same
# way PPSSPP already picks one for PTP sockets.
edit("Core/HLE/sceNetAdhoc.cpp", """				if (serverHasRelay)
					return pdp_create_postoffice(saddr, port, bufferSize);
""", """				if (serverHasRelay) {
					if (isClient) {   /* (RcadeStation) see cores/patches/ppsspp.py */
						int tries = 0;
						do {
							port = 1024 + rand() % (65535 - 1024);
						} while (isPDPPortInUse(port) && ++tries < 1000);
					}
					return pdp_create_postoffice(saddr, port, bufferSize);
				}
""")
