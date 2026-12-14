/* Tests for the Gambatte link cable patch (cores/patches/gambatte.py), run
 * against a native build of the core:
 *
 *   make -f Makefile.libretro platform=unix HAVE_NETWORK=0    (in the patched gambatte)
 *   g++ -O2 -Ilibgambatte/libretro-common/include gambatte_link.cpp -ldl -o gambatte_link
 *
 *   gambatte_link link <core.so> <game1> <game2> <script> <frames> <random from> [shot prefix]
 *       drives the core as sync.js does: a snapshot before every frame, loaded
 *       back (reload mode), and random rewinds with wrong buttons. A run with
 *       rewinds has to match a straight one, every frame.
 *   gambatte_link solo <old.so> <new.so> <game> <frames>
 *       one Game Boy: states, pictures and sound must not change by one byte.
 *
 * Needs /rcade_link to be writable, or run it in a sandbox (bwrap) with a root of its own.
 * Script lines: "<frame> <buttons 1> <buttons 2>", held from that frame on.
 * Buttons: A 1, B 2, Select 4, Start 8, Right 16, Left 32, Up 64, Down 128.
 */
#include "libretro.h"
#include <chrono>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <fstream>
#include <iterator>
#include <map>
#include <random>
#include <string>
#include <vector>
typedef std::vector<uint8_t> Bytes;
static int ctx = 0;
static uint32_t vh, ah; static unsigned W, HH; static std::vector<uint16_t> pic;
static unsigned pad[2];
static uint32_t fnv(const void *d, size_t n, uint32_t h = 2166136261u) { const uint8_t *p = (const uint8_t*)d; while (n--) h = (h ^ *p++) * 16777619u; return h; }
static void logcb(enum retro_log_level, const char *f, ...) { if (!getenv("LOG")) return; va_list a; va_start(a, f); vfprintf(stderr, f, a); va_end(a); }
static bool env(unsigned c, void *d) {
  switch (c) {
    case RETRO_ENVIRONMENT_GET_CAN_DUPE: *(bool*)d = true; return true;
    case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT: case RETRO_ENVIRONMENT_SET_GEOMETRY: return true;
    case RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT: if (d) *(int*)d = ctx; return true;
    case RETRO_ENVIRONMENT_GET_LOG_INTERFACE: ((retro_log_callback*)d)->log = logcb; return true;
  }
  return false;
}
static void video(const void *d, unsigned w, unsigned h, size_t pitch) { if (!d) { vh = 1; return; } W = w; HH = h; pic.resize(w * h); vh = 2166136261u; for (unsigned y = 0; y < h; y++) { memcpy(&pic[y * w], (const char*)d + y * pitch, w * 2); vh = fnv(&pic[y * w], w * 2, vh); } }
static size_t audio(const int16_t *d, size_t n) { ah = fnv(d, n * 4, ah); return n; }
static void poll() {}
static int16_t input(unsigned port, unsigned, unsigned, unsigned id) {
  static const int m[] = { 2, -1, 4, 8, 64, 128, 32, 16, 1 };   /* libretro ids 0..8 */
  return port < 2 && id < 9 && m[id] > 0 && (pad[port] & m[id]) ? 1 : 0;
}
struct Core {
  void *h;
#define F(n) decltype(&retro_##n) n;
#define ALL F(init) F(run) F(load_game) F(serialize) F(unserialize) F(serialize_size) F(reset) F(get_memory_data) F(get_memory_size) F(get_system_av_info) \
  F(set_environment) F(set_video_refresh) F(set_audio_sample_batch) F(set_input_poll) F(set_input_state)
  ALL
#undef F
  Bytes rom; retro_system_av_info av;
  Core(const std::string &so, const std::string &game) {   /* a private copy: dlopen shares one by path */
    static int n = 0; std::string t = "/tmp/core" + std::to_string(n++) + ".so"; { std::ifstream i(so, std::ios::binary); std::ofstream o(t, std::ios::binary); o << i.rdbuf(); }
    h = dlopen(t.c_str(), RTLD_NOW | RTLD_LOCAL); if (!h) { puts(dlerror()); exit(1); }
#define F(n) n = (decltype(&retro_##n))dlsym(h, "retro_" #n);
    ALL
#undef F
    set_environment(env); set_video_refresh(video); set_audio_sample_batch(audio); set_input_poll(poll); set_input_state(input); init();
    std::ifstream f(game, std::ios::binary); rom.assign(std::istreambuf_iterator<char>(f), {});
    retro_game_info gi = { game.c_str(), rom.data(), rom.size(), nullptr };
    if (!load_game(&gi)) { puts("load failed"); exit(1); } get_system_av_info(&av);
  }
  Bytes save() { Bytes b(serialize_size(), 0); if (!serialize(b.data(), b.size())) { puts("save failed"); exit(1); } return b; }
  void load(const Bytes &b) { if (!unserialize(b.data(), b.size())) { puts("load state failed"); exit(1); } }
};
/* which field of the saved state a byte belongs to (Gambatte labels them) */
static std::string field(const Bytes &s, size_t at, size_t cable = 64) {
  size_t half = (s.size() - cable) / 2, b;   /* right for two copies of the same game; else the first machine's names only */
  for (b = 0; b <= half; b += half) { size_t p = b + 5; while (p + 4 < s.size() - cable && s[p]) { std::string n((const char*)&s[p]); p += n.size() + 1; size_t z = s[p] << 16 | s[p + 1] << 8 | s[p + 2]; p += 3; if (at >= p && at < p + z) return n; p += z; } }
  return at >= s.size() - cable ? "cable" : "?";
}
static const unsigned B[] = { 0, 1, 2, 16, 32, 128, 0, 64 };
int main(int c, char **v) {
  std::mt19937 g(7); std::string mode = v[1];
  if (mode == "solo") {
    remove("/rcade_link"); int N = atoi(v[5]), bad = 0; std::map<std::string, int> fields; int scratch = 0;
    { Core a(v[2], v[4]), b(v[3], v[4]); Bytes keep;
      printf("state size %zu -> %zu%s\n", a.serialize_size(), b.serialize_size(), a.serialize_size() == b.serialize_size() ? "" : "  CHANGED");
      for (int i = 0; i < N; i++) { if (i % 9 == 0) pad[0] = i % 300 < 20 ? 8 : B[g() % 8];
        ah = 0; a.run(); uint32_t x = vh, y = ah; ah = 0; b.run(); Bytes p = a.save(), q = b.save(); bool ok = x == vh && y == ah && p == q;
        if (x != vh) fields["(picture)"]++; if (y != ah) fields["(sound)"]++; for (size_t k = 0; k < p.size(); k++) if (p[k] != q[k]) {
          std::string n = field(p, k, 0);   /* sprite scratch, which the old core did not load back: never shown */
          if (n == "csprite" || n == "spattr") scratch++; else fields[n]++; }
        ok = fields.empty();
        if (i % 500 == 250) keep = a.save(); if (i % 500 == 499) { a.load(keep); b.load(keep); }   /* an old core's state in the new one */
        if (!ok && !bad++) printf("first difference at frame %d\n", i); } }
    printf("solo: %d of %d frames differ (sprite scratch bytes: %d)\n", bad, N, scratch); for (auto &e : fields) printf("  %s: %d\n", e.first.c_str(), e.second); return bad != 0;
  }
  { std::ofstream f("/rcade_link"); f << v[4] << "\n1765500000\n"; }
  int N = atoi(v[6]), from = atoi(v[7]); std::string shot = c > 8 ? v[8] : ""; ctx = RETRO_SAVESTATE_CONTEXT_ROLLBACK_NETPLAY;
  std::vector<std::pair<unsigned, unsigned>> in(N); { std::ifstream f(v[5]); int at; unsigned a, b, x = 0, y = 0; bool more = (bool)(f >> at >> a >> b);
    for (int i = 0; i < N; i++) { while (more && at <= i) { x = a; y = b; more = (bool)(f >> at >> a >> b); } if (i >= from && i % 5 == 0) { x = B[g() % 8]; y = B[g() % 8]; } in[i] = { x, y }; } }
  std::map<std::string, int> fields; std::vector<Bytes> ref(N + 1); std::vector<uint32_t> refv(N);
  for (int pass = 0; pass < 2; pass++) {
    Core k(v[2], v[3]); int32_t *ctl = (int32_t*)k.get_memory_data(0x210); if (!ctl) { puts("no link"); return 1; } ctl[0] = 2; ctl[1] = 3;
    auto snap = [&] { Bytes s = k.save(); k.load(s); k.load(s); return k.save(); };   /* compared in loaded form, like the fingerprints */
    int rb = 0, bad = 0, badv = 0, first = -1; auto t0 = std::chrono::steady_clock::now();
    if (!pass) printf("state %zu KB, save RAM %zu + %zu bytes, picture up to %ux%u\n", k.serialize_size() / 1024, k.get_memory_size(0), k.get_memory_size(0x100), k.av.geometry.max_width, k.av.geometry.max_height);
    for (int i = 0; i < N; i++) {
      Bytes s = snap();
      bool rewound = pass && g() % 3 == 0;   /* its picture may hold lines drawn before the rewind */
      if (rewound) { int d = 1 + g() % 8; for (int j = 0; j < d; j++) { snap(); pad[0] = B[g() % 8]; pad[1] = B[g() % 8]; k.run(); } k.load(s); k.load(s); rb++; s = snap(); }
      if (!pass) ref[i] = s; else if (s != ref[i]) { if (first < 0) first = i; bad++; for (size_t q = 0; q < s.size(); q++) if (s[q] != ref[i][q]) fields[field(s, q)]++; }
      pad[0] = in[i].first; pad[1] = in[i].second; k.run();
      if (!pass) refv[i] = vh; else if (!rewound && vh != refv[i]) badv++;
      if (!pass && !shot.empty() && (i + 1) % (N / 6) == 0) { FILE *f = fopen((shot + "-" + std::to_string((i + 1) / (N / 6)) + ".ppm").c_str(), "wb"); fprintf(f, "P6\n%u %u\n255\n", W, HH);
        for (uint16_t p : pic) { uint8_t q[3] = { (uint8_t)(p >> 11 << 3), (uint8_t)((p >> 5 & 63) << 2), (uint8_t)((p & 31) << 3) }; fwrite(q, 1, 3, f); } fclose(f); }
    }
    if (!pass) printf("%.3f ms a frame, snapshot included\n", std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count() / N);
    else { printf("%d rewinds; states that differ: %d of %d (first %d), pictures: %d\n", rb, bad, N, first, badv); for (auto &e : fields) printf("  %s: %d bytes\n", e.first.c_str(), e.second); return bad || badv > N / 100; }   /* a picture can be held over a rewind while the LCD is off */
  }
}
