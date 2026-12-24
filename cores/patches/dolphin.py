#!/usr/bin/env python3
"""dolphin, the GameCube and Wii core (RcadeStation desktop app).

Part 1, the Linux link: the libretro video contexts (GLContextLR) call
Common::DynamicLibrary, but only the MinGW build lists Dolphin's `common`
library after them, so GNU ld on Linux stops with undefined references.
The video contexts now name `common` themselves, on every platform.

Usage: python3 dolphin.py /path/to/dolphin
"""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def edit(rel, old, new):
    p = root / rel
    s = p.read_text(encoding="utf-8")
    if new in s:
        return
    if s.count(old) != 1:
        sys.exit(f"dolphin.py: {rel}: expected one match for {old[:60]!r}, found {s.count(old)}")
    p.write_text(s.replace(old, new), encoding="utf-8")


edit("Source/Core/DolphinLibretro/VideoContexts/CMakeLists.txt",
     """target_link_libraries(dolphin_libretro_videocontexts PRIVATE
  dolphin_libretro_common
)""",
     """target_link_libraries(dolphin_libretro_videocontexts PRIVATE
  dolphin_libretro_common
  common  # (RcadeStation: Common::DynamicLibrary, for GNU ld's one-pass order)
)""")

# Part 2, shader compiling on Windows: the libretro video context makes the extra
# OpenGL contexts Dolphin's background shader compilers need with EGL or GLX only, so
# on Windows there were none ("Failed to create shared context for shader compiling")
# and every new shader compiled in the middle of a frame: stutter whenever a game
# showed something new. Here they're made with WGL too: a context sharing the
# frontend's (wglCreateContextAttribsARB, same version and profile), made current on
# the worker's thread with the frontend's device context (a DC may be current with
# different contexts on different threads; worker contexts never draw to it).
edit("Source/Core/DolphinLibretro/VideoContexts/GLContextLR.cpp",
     """std::unique_ptr<GLContext> GLContextLR::CreateSharedContext()
{
  // Must be called on the thread the frontend's context is current on.
#if defined(HAVE_EGL)""",
     """#if defined(_WIN32)
// (RcadeStation) WGL shared contexts for the shader compiler threads
#include <windows.h>

class GLContextLRSharedWGL final : public GLContext
{
public:
  GLContextLRSharedWGL(Mode mode, HDC dc, HGLRC context) : m_dc(dc), m_context(context)
  {
    m_opengl_mode = mode;
    m_is_shared = true;
  }

  ~GLContextLRSharedWGL() override
  {
    if (wglGetCurrentContext() == m_context)
      ClearCurrent();
    wglDeleteContext(m_context);
  }

  bool IsHeadless() const override { return true; }
  bool MakeCurrent() override { return wglMakeCurrent(m_dc, m_context) == TRUE; }
  bool ClearCurrent() override { return wglMakeCurrent(nullptr, nullptr) == TRUE; }

  void* GetFuncAddress(const std::string& name) override
  {
    return reinterpret_cast<void*>(Libretro::Video::hw_render.get_proc_address(name.c_str()));
  }

private:
  HDC m_dc;
  HGLRC m_context;
};

static std::unique_ptr<GLContext> CreateSharedWGL(GLContext::Mode mode)
{
  if (mode == GLContext::Mode::OpenGLES)
    return nullptr;
  const HGLRC share = wglGetCurrentContext();
  const HDC dc = wglGetCurrentDC();
  if (!share || !dc)
    return nullptr;
  using CreateContextAttribs = HGLRC(WINAPI*)(HDC, HGLRC, const int*);
  const auto create = reinterpret_cast<CreateContextAttribs>(
      reinterpret_cast<void*>(wglGetProcAddress("wglCreateContextAttribsARB")));
  if (!create)
    return nullptr;
  const CurrentGLVersion ver = QueryCurrentGLVersion(false);
  const int attribs[] = {0x2091 /* WGL_CONTEXT_MAJOR_VERSION_ARB */, ver.major,
                         0x2092 /* WGL_CONTEXT_MINOR_VERSION_ARB */, ver.minor,
                         0x9126 /* WGL_CONTEXT_PROFILE_MASK_ARB */,
                         ver.core_profile ? 0x1 /* CORE */ : 0x2 /* COMPATIBILITY */, 0};
  const HGLRC context = create(dc, share, attribs);
  if (!context)
  {
    WARN_LOG_FMT(VIDEO, "Shared context: wglCreateContextAttribsARB failed {:#x}", GetLastError());
    return nullptr;
  }
  INFO_LOG_FMT(VIDEO, "Created WGL shared context for shader compiling");
  return std::make_unique<GLContextLRSharedWGL>(mode, dc, context);
}
#endif  // _WIN32

std::unique_ptr<GLContext> GLContextLR::CreateSharedContext()
{
  // Must be called on the thread the frontend's context is current on.
#if defined(_WIN32)
  if (auto context = CreateSharedWGL(m_opengl_mode))
    return context;
#endif
#if defined(HAVE_EGL)""")

# (the WGL calls above come from opengl32)
edit("Source/Core/DolphinLibretro/VideoContexts/CMakeLists.txt",
     """  common  # (RcadeStation: Common::DynamicLibrary, for GNU ld's one-pass order)
)""",
     """  common  # (RcadeStation: Common::DynamicLibrary, for GNU ld's one-pass order)
)
if(WIN32)
  target_link_libraries(dolphin_libretro_videocontexts PRIVATE opengl32)  # (RcadeStation: WGL)
endif()""")

# Part 3, memory cards in online states: Dolphin keeps a memory card's contents (and its
# transfer in progress: command, position, address...) out of save states unless a movie is
# recording, so in a lockstep game (the app's sync.js) each machine kept its own card: a guest
# booted with a different card, or one formatted a second later, drifted the moment the game
# read it (Mario Party 4, two apps, 2026-12-23). States the frontend takes for rollback netplay
# (RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY: the app's step mode) now carry them, as a movie's
# do; loading follows the flag the state holds, as before.
edit("Source/Core/Core/HW/EXI/EXI_DeviceMemoryCard.cpp",
     """void CEXIMemoryCard::DoState(PointerWrap& p)
{""",
     """// (RcadeStation) set by the libretro frontend while it takes a netplay state (Main.cpp,
// where it's defined: C linkage, as Main.cpp's libretro functions have)
extern "C" bool g_rcade_netplay_state;

void CEXIMemoryCard::DoState(PointerWrap& p)
{""")
edit("Source/Core/Core/HW/EXI/EXI_DeviceMemoryCard.cpp",
     """  bool storeContents = m_system.GetMovie().IsMovieActive();""",
     """  bool storeContents = m_system.GetMovie().IsMovieActive() || g_rcade_netplay_state;""")
edit("Source/Core/DolphinLibretro/Main.cpp",
     """size_t retro_serialize_size(void)
{""",
     """// (RcadeStation) memory cards ride along in netplay states (EXI_DeviceMemoryCard.cpp)
extern "C" {
bool g_rcade_netplay_state = false;
void rcade_netplay_clock();   // (EXI_DeviceIPL.cpp)
}
static void rcade_mark_netplay_state()
{
  int ctx = RETRO_SAVESTATE_CONTEXT_NORMAL;
  g_rcade_netplay_state = Libretro::environ_cb &&
                          Libretro::environ_cb(RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT, &ctx) &&
                          ctx == RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY;
  if (g_rcade_netplay_state)
    rcade_netplay_clock();
}

size_t retro_serialize_size(void)
{
  rcade_mark_netplay_state();""")
edit("Source/Core/DolphinLibretro/Main.cpp",
     """bool retro_serialize(void* data, size_t size)
{
  Core::System& system = Core::System::GetInstance();""",
     """bool retro_serialize(void* data, size_t size)
{
  rcade_mark_netplay_state();
  Core::System& system = Core::System::GetInstance();""")
edit("Source/Core/DolphinLibretro/Main.cpp",
     """bool retro_unserialize(const void* data, size_t size)
{""",
     """bool retro_unserialize(const void* data, size_t size)
{
  rcade_mark_netplay_state();""")

# Part 4, the clock in online play (2026-12-23). When a game read the console's clock (the
# IPL's RTC: OSGetTime), Dolphin answered with the PC's own time unless a movie or Dolphin's
# netplay ran, so two machines in a lockstep game told it different seconds: Mario Party 4
# read it ~18 s after the start and the guest's RAM went its own way. From the first netplay
# state on (Main.cpp: the frontend's rollback context), the clock is a start time plus the
# emulated seconds, as in Dolphin's netplay, and netplay states carry the start time, so a
# guest that loads the host's state tells the same time.
IPL = "Source/Core/Core/HW/EXI/EXI_DeviceIPL.cpp"
edit(IPL, """void CEXIIPL::DoState(PointerWrap& p)
{""", """// (RcadeStation) the clock in online play: see rcade_netplay_clock
extern "C" bool g_rcade_netplay_state;
static bool s_rcade_netplay_clock = false;
static u64 s_rcade_clock_start = 0;

void CEXIIPL::DoState(PointerWrap& p)
{""")
edit(IPL, """u32 CEXIIPL::GetEmulatedTime(Core::System& system, u32 epoch)
{""", """
extern "C" void rcade_netplay_clock()
{
  if (s_rcade_netplay_clock)
    return;
  // carry on from the time the game sees now, then count emulated seconds
  Core::System& system = Core::System::GetInstance();
  const u64 secs = system.GetCoreTiming().GetTicks() / system.GetSystemTimers().GetTicksPerSecond();
  s_rcade_clock_start = Common::Timer::GetLocalTimeSinceJan1970() -
                        system.GetSystemTimers().GetLocalTimeRTCOffset() - secs;
  s_rcade_netplay_clock = true;
}

u32 CEXIIPL::GetEmulatedTime(Core::System& system, u32 epoch)
{""")
edit(IPL, """  else
  {
    ASSERT(!Core::WantsDeterminism());
    ltime = Common::Timer::GetLocalTimeSinceJan1970() -""", """  else if (s_rcade_netplay_clock)
  {
    ltime = s_rcade_clock_start +
            system.GetCoreTiming().GetTicks() / system.GetSystemTimers().GetTicksPerSecond();
  }
  else
  {
    ASSERT(!Core::WantsDeterminism());
    ltime = Common::Timer::GetLocalTimeSinceJan1970() -""")
edit(IPL, """  p.Do(m_fonts_loaded);
}""", """  p.Do(m_fonts_loaded);
  if (g_rcade_netplay_state)   // (RcadeStation: a netplay state, saved or loaded)
    p.Do(s_rcade_clock_start);
}""")

# Part 5, the memory card folder in online states (2026-12-23). A save's blocks ride in a
# state only once the game has read them (GCIFile::m_save_data stays empty until then; a
# machine that hadn't read them loads them lazily from the file named in the state: the
# host's path, which on another PC isn't there), and a guest that loaded the host's state
# took over the host's folder and file names, so its card writes went to the host's paths.
# Netplay states now carry every save's blocks, and loading one keeps this machine's folder:
# each save's file name moves to it.
GCD = "Source/Core/Core/HW/GCMemcard/GCMemcardDirectory.cpp"
edit(GCD, """void GCMemcardDirectory::DoState(PointerWrap& p)
{
  std::unique_lock l(m_write_mutex);
  m_last_block = -1;
  m_last_block_address = nullptr;
  p.Do(m_save_directory);""", """// (RcadeStation) a netplay state, saved or loaded (DolphinLibretro/Main.cpp)
extern "C" bool g_rcade_netplay_state;

void GCMemcardDirectory::DoState(PointerWrap& p)
{
  std::unique_lock l(m_write_mutex);
  m_last_block = -1;
  m_last_block_address = nullptr;
  const bool rcade_netplay = g_rcade_netplay_state;
  if (rcade_netplay && !p.IsReadMode())
  {
    for (auto& save : m_saves)
      save.LoadSaveBlocks();
  }
  const std::string rcade_local_directory = m_save_directory;
  p.Do(m_save_directory);
  if (rcade_netplay && p.IsReadMode())
    m_save_directory = rcade_local_directory;""")
edit(GCD, """  p.DoEachElement(m_saves, [](PointerWrap& p_, Memcard::GCIFile& save) { save.DoState(p_); });
}""", """  p.DoEachElement(m_saves, [](PointerWrap& p_, Memcard::GCIFile& save) { save.DoState(p_); });
  if (rcade_netplay && p.IsReadMode())
  {
    for (auto& save : m_saves)
    {
      if (save.m_filename.empty())
        continue;
      const size_t slash = save.m_filename.find_last_of("/\\\\");
      save.m_filename = m_save_directory +
                        (slash == std::string::npos ? save.m_filename : save.m_filename.substr(slash + 1));
    }
  }
}""")

# Part N, LAN Play (GameCube Broadband Adapter games: Mario Kart: Double Dash!!, Kirby Air
# Ride, 1080° Avalanche...): when the app has a LAN Play link for the game (RCADE_BBA, the
# app's own 127.0.0.1:port), serial port 1 gets the Broadband Adapter on Dolphin's "TAP server"
# backend, which sends each Ethernet frame to that address as u16 length + frame. The app
# carries them through the lobby (desktop xlink.rs) to everyone else's Dolphin. A new MAC in
# every game, so two players never share one (a copied config could).
edit("Source/Core/DolphinLibretro/Boot.cpp", "#include <cstdio>\n", "#include <cstdio>\n#include <cstdlib>  // (RcadeStation: getenv)\n")
edit("Source/Core/DolphinLibretro/Boot.cpp", """    Config::SetBase(Config::MAIN_SERIAL_PORT_1, device);
  }""", """    Config::SetBase(Config::MAIN_SERIAL_PORT_1, device);
    if (const char* rcade_bba = std::getenv("RCADE_BBA"); rcade_bba && *rcade_bba)
    {
      Config::SetBase(Config::MAIN_SERIAL_PORT_1, ExpansionInterface::EXIDeviceType::EthernetTapServer);
      Config::SetBase(Config::MAIN_BBA_TAPSERVER_DESTINATION, std::string(rcade_bba));
      Config::SetBase(Config::MAIN_BBA_MAC, std::string());
    }
  }""")
