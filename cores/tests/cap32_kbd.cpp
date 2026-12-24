/* Test for the Amstrad CPC keyboard in netplay (cores/patches/cap32.py, part 2),
 * against a native build of the patched cap32:
 *
 *   make platform=unix                           (in the patched libretro-cap32)
 *   g++ -O2 -I<RetroArch>/libretro-common/include cap32_kbd.cpp -ldl -rdynamic -o cap32_kbd
 *   OPTS=... cap32_kbd <cap32_libretro.so> <game.dsk> <key frame> <frames>
 *
 * Machine A plays alone: "1" is typed at <key frame> and let go 10 frames later,
 * the ordinary way (the keyboard callback). Machine B is in netplay mode
 * (rcade_kbd.sync): its own keyboard gets junk keys that must change nothing
 * but its rcade_kbd.local, and the "1" reaches it from player 2 through the
 * input ring this program provides (rcade_input_ptr / rcade_frame, as the
 * patched RetroArch does). Both must show the same pictures and end in the same
 * state. Also checks that typing on B fills rcade_kbd.local.
 */
#include <libretro.h>
#include <dlfcn.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <fstream>
#include <string>
#include <vector>
#include <unistd.h>

static int16_t ring[64][4][24];
static unsigned cur_frame = 0;
extern "C" void *rcade_input_ptr(void) { return ring; }
extern "C" unsigned rcade_frame(void) { return cur_frame; }

static retro_keyboard_event_t kbcb = nullptr;
static uint32_t vh;
static uint32_t fnv(const void *d, size_t n, uint32_t h = 2166136261u) { auto *p = (const uint8_t*)d; while (n--) h = (h ^ *p++) * 16777619u; return h; }
static void logcb(enum retro_log_level, const char *, ...) {}
static bool env(unsigned c, void *d) {
  switch (c) {
    case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT: return true;
    case RETRO_ENVIRONMENT_SET_KEYBOARD_CALLBACK: kbcb = ((retro_keyboard_callback*)d)->callback; return true;
    case RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY: case RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY: *(const char**)d = "."; return true;
    case RETRO_ENVIRONMENT_GET_LOG_INTERFACE: ((retro_log_callback*)d)->log = logcb; return true;
    case RETRO_ENVIRONMENT_GET_VARIABLE: {
      auto *v = (retro_variable*)d; static std::string val; const char *o = getenv("OPTS"); if (!o || !v || !v->key) return false;
      std::string all = std::string(";") + o + ";", k = std::string(";") + v->key + "="; size_t at = all.find(k); if (at == std::string::npos) return false;
      at += k.size(); val = all.substr(at, all.find(';', at) - at); v->value = val.c_str(); return true; }
    default: return false;
  }
}
static void video(const void *d, unsigned w, unsigned h, size_t pitch) { if (d) vh = fnv(d, pitch * h, vh); }
static size_t audio(const int16_t *, size_t n) { return n; }
static void audio1(int16_t, int16_t) {}
static void poll() {}
static int16_t input(unsigned, unsigned, unsigned, unsigned) { return 0; }

struct Core {
  void *h; retro_keyboard_event_t kb;
  void (*init)(); bool (*load)(const retro_game_info*); void (*run)(); size_t (*ssize)(); bool (*save)(void*, size_t);
  void *(*mem)(unsigned); size_t (*memsize)(unsigned);
  Core(const char *so, const char *game) {
    static int n = 0; std::string t = "/tmp/cap32kbd-" + std::to_string(getpid()) + "-" + std::to_string(n++) + ".so";
    { std::ifstream i(so, std::ios::binary); std::ofstream o(t, std::ios::binary); o << i.rdbuf(); }
    h = dlopen(t.c_str(), RTLD_NOW | RTLD_LOCAL); remove(t.c_str()); if (!h) { puts(dlerror()); exit(1); }
    auto sym = [&](const char *s) { void *p = dlsym(h, s); if (!p) { printf("missing %s\n", s); exit(1); } return p; };
    ((void(*)(retro_environment_t))sym("retro_set_environment"))(env);
    ((void(*)(retro_video_refresh_t))sym("retro_set_video_refresh"))(video);
    ((void(*)(retro_audio_sample_batch_t))sym("retro_set_audio_sample_batch"))(audio);
    ((void(*)(retro_audio_sample_t))sym("retro_set_audio_sample"))(audio1);
    ((void(*)(retro_input_poll_t))sym("retro_set_input_poll"))(poll);
    ((void(*)(retro_input_state_t))sym("retro_set_input_state"))(input);
    init = (void(*)())sym("retro_init"); load = (bool(*)(const retro_game_info*))sym("retro_load_game");
    run = (void(*)())sym("retro_run"); ssize = (size_t(*)())sym("retro_serialize_size"); save = (bool(*)(void*, size_t))sym("retro_serialize");
    mem = (void*(*)(unsigned))sym("retro_get_memory_data"); memsize = (size_t(*)(unsigned))sym("retro_get_memory_size");
    kbcb = nullptr; init();
    retro_game_info gi = { game, nullptr, 0, nullptr };
    if (!load(&gi)) { puts("load failed"); exit(1); }
    kb = kbcb; if (!kb) { puts("no keyboard callback"); exit(1); }
  }
  std::vector<uint8_t> state() { std::vector<uint8_t> b(ssize()); save(b.data(), b.size()); return b; }
  struct Kbd { int32_t sync; uint8_t local[16]; };
  Kbd *kbd() { return memsize(0x300) == 20 ? (Kbd*)mem(0x300) : nullptr; }
};

int main(int c, char **v) {
  if (c < 5) { puts("cap32_kbd <core.so> <game> <key frame> <frames>"); return 2; }
  int K = atoi(v[3]), N = atoi(v[4]);
  Core a(v[1], v[2]), b(v[1], v[2]);
  auto *kb = b.kbd(); if (!kb) { puts("FAIL: no rcade_kbd (memory id 0x300)"); return 1; }
  kb->sync = 1;
  b.kb(true, RETROK_1, '1', 0);                     /* what player 2 types, seen on B's own keyboard for the bitmap */
  uint8_t one[16]; memcpy(one, kb->local, 16);
  b.kb(false, RETROK_1, '1', 0);
  int bits = 0; for (int i = 0; i < 16; i++) bits += __builtin_popcount(one[i]);
  printf("local bits for \"1\": %d %s\n", bits, bits == 1 ? "ok" : "FAIL");
  int diff = 0;
  for (int f = 0; f < N; f++) {
    cur_frame = f;
    if (f == K) a.kb(true, RETROK_1, '1', 0);
    if (f == K + 10) a.kb(false, RETROK_1, '1', 0);
    memset(ring[f % 64], 0, sizeof ring[0]);
    if (f >= K && f < K + 10) for (int r = 0; r < 8; r++) ring[f % 64][1][16 + r] = (int16_t)(one[r * 2] | one[r * 2 + 1] << 8);
    if (f % 37 == 5) b.kb(true, RETROK_SPACE, ' ', 0);   /* junk on B's own keyboard */
    if (f % 37 == 9) b.kb(false, RETROK_SPACE, ' ', 0);
    vh = 2166136261u; a.run(); uint32_t ha = vh;
    vh = 2166136261u; b.run(); uint32_t hb = vh;
    if (ha != hb) { if (!diff) printf("first different picture: frame %d\n", f); diff++; }
  }
  auto sa = a.state(), sb = b.state();
  printf("pictures differ on %d of %d frames; states %s\n", diff, N, sa == sb ? "SAME" : "DIFFER");
  return diff || sa != sb || bits != 1;
}
